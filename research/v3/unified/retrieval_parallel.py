
"""Compare sequential and parallel statutory/curriculum retrieval on the pinned D80."""
from __future__ import annotations

import argparse
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import platform
from random import Random
from statistics import median
from subprocess import CalledProcessError, TimeoutExpired, run
import sys
from threading import BoundedSemaphore
from time import perf_counter


D80_PINS = {
    "b288c8b4faa2a3cbdc35a47834808c99e7a7a26aa417db3769e5b552549a5f77",
    "904e18f02b567d74a25cc57b71ff02ac487561a24b59a4e60bed3379e951dea8",
}
SEED = 20261214


@dataclass
class _Lookahead:
    query: str
    future: Future
    used: bool = False


class SpeculativeAcademic:
    """Reuse an independent academic read only when the original gate asks for it."""

    def __init__(self, source, pool: ThreadPoolExecutor, *, capacity: int):
        self._source = source
        self._pool = pool
        self._slots = BoundedSemaphore(capacity)
        # The normal retriever and its search call run in the same request thread.
        self._active: ContextVar[_Lookahead | None] = ContextVar("academic-lookup", default=None)

    @contextmanager
    def prefetch(self, query: str, *, eligible: bool):
        pending = None
        if eligible and self._slots.acquire(blocking=False):
            try:
                future = self._pool.submit(self._source.search, query, limit=5)
            except RuntimeError:
                self._slots.release()
            else:
                future.add_done_callback(self._release)
                pending = _Lookahead(query, future)

        token = self._active.set(pending)
        try:
            yield pending
        finally:
            self._active.reset(token)
            if pending is not None and not pending.used:
                pending.future.cancel()

    def _release(self, future: Future) -> None:
        self._slots.release()

    def search(self, query: str, *, limit: int):
        pending = self._active.get()
        if pending is None or (query, limit) != (pending.query, 5):
            return self._source.search(query, limit=limit)
        pending.used = True
        return pending.future.result()


def fingerprint(bundle) -> str:
    """Compare everything the retriever returns apart from elapsed times."""
    record = bundle.model_dump(mode="json")
    record["telemetry"].pop("latency_ms", None)
    return sha256(json.dumps(
        record, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()).hexdigest()


def _measure(retriever, item, *, academic=None, eligible_modes=()):
    from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode

    question, mode = item["question"], ArchetypeMode(item["mode"])
    opts = {"mode": mode, "as_of": date.fromisoformat(item["as_of"]), "top_k": 5}
    start = perf_counter()
    pending = None
    if academic is None:
        bundle = retriever.retrieve(question, **opts)
        lookup = "sequential"
    else:
        eligible = mode in eligible_modes
        with academic.prefetch(question, eligible=eligible) as pending:
            bundle = retriever.retrieve(question, **opts)
        if pending is not None:
            lookup = "reused" if pending.used else "discarded"
        else:
            lookup = "capacity_fallback" if eligible else "skipped"
    elapsed = (perf_counter() - start) * 1000
    tail = pending.future if pending is not None and not pending.used else None
    return item["id"], elapsed, bundle, lookup, tail


def _percentiles(values: list[float]) -> dict:
    elapsed = sorted(values)
    return {"samples": len(elapsed), "p50_ms": round(median(elapsed), 3),
            "p95_ms": round(elapsed[ceil(0.95 * len(elapsed)) - 1], 3)}


def _run_pairs(webroot: Path, cases: list[dict], *, rounds: int, concurrency: int) -> dict:
    from collections import Counter
    import sqlite3

    from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
    from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
    from VietLawAssist_Cloud_V2.rag.unified import UnifiedRetriever, _COURSE_BALANCE
    from research.v3.unified.academic import AcademicIndex
    from research.v3.unified.legal_corpus import LegalCorpus

    durations = {"sequential": [], "parallel": []}
    sweep_ms = {"sequential": [], "parallel": []}
    drain_ms = {"sequential": [], "parallel": []}
    lookahead_states = Counter()
    mismatches = set()
    by_mode = {item["id"]: item["mode"] for item in cases}
    timed_by_mode = {
        arm: {mode: [] for mode in sorted(set(by_mode.values()))} for arm in durations
    }
    rng = Random(SEED)
    with (CorpusStore(webroot / "civil.db") as store,
          ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="vla-retrieval") as request_pool,
          ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="vla-academic") as academic_pool):
        indexes = {"legacy": RAGPipelineV2(store), "legal": LegalCorpus(webroot / "civil.db")}
        source = AcademicIndex(webroot / "academic.sqlite")
        lookup = SpeculativeAcademic(source, academic_pool, capacity=concurrency)
        sequential = UnifiedRetriever(**indexes, academic=source)
        parallel = UnifiedRetriever(**indexes, academic=lookup)

        def sequential_call(item):
            return _measure(sequential, item)

        def parallel_call(item):
            return _measure(parallel, item, academic=lookup, eligible_modes=_COURSE_BALANCE)

        functions = {"sequential": sequential_call, "parallel": parallel_call}
        warmup = [next(item for item in cases if item["mode"] == mode) for mode in sorted(set(by_mode.values()))]
        for measure in functions.values():
            initial = list(request_pool.map(measure, warmup))
            wait([tail for *_, tail in initial if tail is not None])

        for index in range(rounds):
            ordered = list(cases)
            rng.shuffle(ordered)
            order = ["sequential", "parallel"] if index % 2 == 0 else ["parallel", "sequential"]
            observed = {}
            for arm in order:
                start = perf_counter()
                measured = list(request_pool.map(functions[arm], ordered))
                end = perf_counter()
                wait([tail for *_, tail in measured if tail is not None])
                sweep_ms[arm].append(round((end - start) * 1000, 3))
                drain_ms[arm].append(round((perf_counter() - end) * 1000, 3))
                observed[arm] = {}
                for key, elapsed, bundle, state, _ in measured:
                    durations[arm].append(elapsed)
                    timed_by_mode[arm][by_mode[key]].append(elapsed)
                    observed[arm][key] = fingerprint(bundle)
                    if arm == "parallel":
                        lookahead_states[state] += 1
            for key in observed["sequential"]:
                if observed["sequential"][key] != observed["parallel"][key]:
                    mismatches.add(key)

    summaries = {
        arm: {**_percentiles(values), "sweep_ms": sweep_ms[arm], "drain_ms": drain_ms[arm],
              "by_mode": {mode: _percentiles(ms) for mode, ms in timed_by_mode[arm].items()}}
        for arm, values in durations.items()
    }
    return {
        "concurrent_requests": concurrency,
        "academic_workers": concurrency,
        "rounds": rounds,
        "cases": len(cases),
        "paired_comparisons": len(cases) * rounds,
        "evidence_mismatch_ids": sorted(mismatches),
        "lookahead_states": dict(lookahead_states),
        "sqlite_version": sqlite3.sqlite_version,
        **summaries,
    }


def _measure_staged(webroot: Path, path: Path, case_sha256: str, rounds: int, levels: list[int]) -> None:
    # Start with the staged modules available first in the child interpreter.
    sys.path.insert(0, str(webroot))
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != case_sha256 or case_sha256 not in D80_PINS:
        raise ValueError("D80 changed or was not pinned")
    cases = [json.loads(line) for line in raw.splitlines() if line]
    if len(cases) != 80 or any(row["split"] != "development" for row in cases):
        raise ValueError("Expected the complete development cohort")
    results = [_run_pairs(webroot, cases, rounds=rounds, concurrency=level) for level in levels]
    print(json.dumps(results, ensure_ascii=False, allow_nan=False))


def main() -> int:
    from . import stage_bundle

    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--package", required=True, type=Path)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--cases", required=True, type=Path)
    parser.add_argument("--cases-sha256", required=True, choices=sorted(D80_PINS))
    parser.add_argument("--rounds", type=int, choices=(2, 4, 6), default=4)
    parser.add_argument("--concurrency", nargs="+", type=int, choices=(1, 2, 4, 8), default=[1, 4])
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.out.exists() or len(args.concurrency) != len(set(args.concurrency)):
        parser.error("Use a fresh report and distinct concurrence levels")
    try:
        package = args.package.resolve(strict=True)
        manifest = stage_bundle.verify(package, args.manifest_sha256)
        cases = args.cases.resolve(strict=True)
        if args.cases_sha256 != sha256(cases.read_bytes()).hexdigest():
            raise ValueError("D80 changed before measurement")
        source = Path(__file__).resolve(strict=True)
        source_sha256 = sha256(source.read_bytes()).hexdigest()
        task = (
            "import json, runpy, sys; from pathlib import Path; "
            "fn = runpy.run_path(sys.argv[1])['_measure_staged']; "
            "fn(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], int(sys.argv[5]), json.loads(sys.argv[6]))"
        )
        result = run([
            sys.executable, "-B", "-I", "-c", task, str(source), str(package / "webroot"), str(cases),
            args.cases_sha256, str(args.rounds), json.dumps(args.concurrency),
        ], cwd=package, check=True, capture_output=True, text=True, encoding="utf-8", timeout=1800)
        profiles = json.loads(result.stdout)
        stage_bundle.verify(package, args.manifest_sha256)
        if source_sha256 != sha256(source.read_bytes()).hexdigest():
            raise ValueError("Measurement code changed during the run")
        cohort_verified = args.cases_sha256 == sha256(cases.read_bytes()).hexdigest()
        report = {
            "schema": "vietlaw-v3-d80-retrieval-parallel/1",
            "scope": "offline-development-retrieval",
            "acceptance_evidence": False,
            "manifest_sha256": args.manifest_sha256,
            "git_sha": manifest["source"]["git_revision"],
            "measurement_code_sha256": source_sha256,
            "corpora": manifest["corpora"],
            "d80_sha256": args.cases_sha256,
            "d80_reverified": cohort_verified,
            "python_version": platform.python_version(),
            "mode_input": "labelled",
            "profiles": profiles,
        }
        with args.out.open("x", encoding="utf-8", newline="\n") as sink:
            json.dump(report, sink, ensure_ascii=False, indent=2, allow_nan=False)
            sink.write("\n")
        print(json.dumps([{
            "concurrent_requests": item["concurrent_requests"],
            "paired_comparisons": item["paired_comparisons"],
            "evidence_mismatch_ids": item["evidence_mismatch_ids"],
            "sequential_p95_ms": item["sequential"]["p95_ms"],
            "parallel_p95_ms": item["parallel"]["p95_ms"],
        } for item in profiles], ensure_ascii=False))
        return int(not cohort_verified or any(item["evidence_mismatch_ids"] for item in profiles))
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))
    except CalledProcessError as exc:
        parser.error(exc.stderr.strip() or "Staged measurement failed")
    except TimeoutExpired:
        parser.error("Staged measurement timed out")


if __name__ == "__main__":
    raise SystemExit(main())
