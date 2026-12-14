
"""Create and verify D80 retrieval evidence for a pinned staging package."""

from __future__ import annotations

import argparse
from collections import Counter
import json
from math import isfinite
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from . import stage_bundle
from .comparison import MODES
from .comparison_contract import Retrieval
from .dev_matrix import digest, object_at, read, require, table
from .dev_release import json_bytes


SCHEMA = "vietlaw-package-retrieval/1"
DISPATCH = "b288c8b4faa2a3cbdc35a47834808c99e7a7a26aa417db3769e5b552549a5f77"
QRELS = "0c286d3e9783c48cbc3ba98f38eb35b2304b061e20b3a240bb8533e2269b3141"
AS_OF = "2026-12-14"
PROMPT_PROFILE = "Qwen retrieval-only, no solver or history"
WITNESSES = {"DISPATCH": "d80.jsonl", "QRELS": "d80_corpus_qrels.jsonl"}
APP = "VietLawAssist_Cloud_V2"
MEMBERS = {
    "legal_sha256": "civil.db",
    "academic_sha256": "academic.sqlite",
    "retriever_sha256": f"{APP}/rag/unified.py",
    "topics_sha256": f"{APP}/rag/unified_topics.py",
    "packing_sha256": f"{APP}/backend/evidence_packing.py",
    "academic_index_sha256": "research/v3/unified/academic.py",
    "pipeline_sha256": f"{APP}/rag/pipeline.py",
    "legal_catalog_sha256": "research/v3/unified/legal_corpus.py",
}


def _roster(dispatch: bytes, qrels: bytes):
    cases = table(dispatch, context="registered D80")
    bindings = table(qrels, context="registered D80 source bindings")
    require(cases.keys() == bindings.keys() and len({row["family_id"] for row in cases.values()}) == 80
            and Counter(row["mode"] for row in cases.values()) == dict.fromkeys(MODES, 10),
            "D80 case roster mismatch")
    for key, case in cases.items():
        row = bindings[key]
        aliases = row["source_bindings"]
        required = case["required_sources"]
        unresolved = row["unresolved_academic_sources"]
        require(case["split"] == "development" and case["synthetic"] is True
                and row["family_id"] == case["family_id"] and row["as_of"] == case["as_of"]
                and not set(aliases).intersection(unresolved)
                and set(aliases) | set(unresolved) == set(required)
                and row["required_sources"] == list(dict.fromkeys(aliases.get(ref, ref) for ref in required)),
                "Frozen D80 qrels differ from the registered development cases")
    return cases


def _runtime(package: Path, pin: str) -> dict:
    manifest = stage_bundle.verify(package, pin)
    require(manifest.get("runtime", {}).get("neural_retrieval") is False,
            "Only the packaged lexical runtime is supported")
    return {key: manifest["files"][member]["sha256"] for key, member in MEMBERS.items()}


def _header(package: Path, pin: str) -> dict:
    return {
        "schema": SCHEMA, "package_sha256": pin, "evaluation": "D80", "arm": "lexical",
        "mode_input": "labelled", "as_of": AS_OF, "device": None, "encoder_snapshot": None,
        "reranker_snapshot": None, "max_length": None, "cases_sha256": DISPATCH, "qrels_sha256": QRELS,
        "course_sha256": None, "prompt_profile": PROMPT_PROFILE, **_runtime(package, pin),
    }


def _valid_ids(value):
    return (isinstance(value, list) and all(isinstance(key, str) and key for key in value)
            and len(value) == len(set(value)))


def _count(value):
    return type(value) is int and value >= 0


def _latency(value):
    return type(value) in (float, int) and isfinite(value) and value >= 0


def _check_row(row, case):
    from .retrieval_benchmark import _STATUTE

    expected = list(dict.fromkeys(case["required_sources"]))
    action = case["oracle"]["action"]
    require(row["mode"] == case["mode"] and row["expected_action"] == action
            and row["required_sources"] == expected, "D80 retrieval row differs from the locked case")
    top = row["top_5"]
    found, retained = row["found_at_5"], row["retained_in_prompt"]
    require(all(_valid_ids(value) for value in (top, found, retained, row["required_at_runtime"]))
            and len(top) <= 5 and set(retained) <= set(found) <= set(expected)
            and type(row["should_abstain"]) is bool and not (row["should_abstain"] and retained),
            "Inconsistent retrieval evidence or missing packed prompt measurement")
    for ref in expected:
        match = _STATUTE.fullmatch(ref)
        parent = f"{match[1]}_D{match[2]}" if match else ref
        # Top-level references have a deterministic membership check. Clause and point
        # hits also require the benchmark's exact passage check against the source text.
        observed = ref in found
        require((not observed or parent in top)
                and (match is not None and match[3] is not None or observed == (parent in top)),
                "A reported hit differs from its observed source ID")
    require(_count(row["exact_correct_edition"]) and _count(row["exact_expected"])
            and row["exact_correct_edition"] <= row["exact_expected"]
            and _latency(row["retrieval_ms"]) and row["retrieval_ms"] > 0
            and isinstance(row["stage_ms"], dict) and all(_latency(v) for v in row["stage_ms"].values()),
            "Invalid exact-edition counts or timings")


def _derive(document: dict, report_sha256: str, cases: dict) -> Retrieval:
    from .retrieval_benchmark import summarize

    rows = document["rows"]
    require(isinstance(rows, list) and len(rows) == len(cases)
            and all(isinstance(row, dict) and isinstance(row.get("id"), str) for row in rows)
            and [row["id"] for row in rows] == list(cases), "D80 retrieval roster or order mismatch")
    for row in rows:
        _check_row(row, cases[row["id"]])
    metrics = summarize(rows)
    mode_metrics = {mode: summarize([row for row in rows if row["mode"] == mode]) for mode in sorted(MODES)}
    require(document["summary"] == metrics and document["by_mode"] == mode_metrics,
            "RAG aggregate must match the per-case observations")
    return Retrieval(
        explicit_total=metrics["exact_correct_edition"]["expected"],
        explicit_matched=metrics["exact_correct_edition"]["found"],
        required_total=metrics["recall_at_5"]["expected"],
        top5_found=metrics["recall_at_5"]["found"],
        packed_found=metrics["prompt_retention"]["found"],
        duration_ms=[row["retrieval_ms"] for row in rows],
        report_sha256=report_sha256,
    )


def derive(path: Path, report_sha256: str, package: Path, manifest_sha256: str) -> Retrieval:
    directory = path.parent
    document = object_at(directory, path.name, report_sha256)
    header = _header(package, manifest_sha256)
    require(set(document) == set(header) | {"summary", "by_mode", "rows"}
            and all(document[k] == value for k, value in header.items()),
            "Report runtime or benchmark provenance differs from the pinned package")
    cases = _roster(read(directory, WITNESSES["DISPATCH"], DISPATCH),
                    read(directory, WITNESSES["QRELS"], QRELS))
    return _derive(document, report_sha256, cases)


def verify(path: Path, retrieval: Retrieval, package: Path, manifest_sha256: str) -> None:
    """Refuse mismatched package, retrieval rows, report hash or submitted metrics."""
    require(derive(path, retrieval.report_sha256, package, manifest_sha256) == retrieval,
            "Submitted RAG metrics differ from the pinned per-case measurements")


_BENCHMARK = r"""
from pathlib import Path
import sys
from research.v3.execution.p18_stream import local_only
import research.v3.unified

sys.addaudithook(local_only)
checkout = Path(sys.argv.pop(1)).resolve()
research.v3.unified.__path__.append(str(checkout))
from research.v3.unified import retrieval_benchmark
from VietLawAssist_Cloud_V2.backend import evidence_packing
from VietLawAssist_Cloud_V2.rag import unified, unified_topics, pipeline
from research.v3.unified import academic, legal_corpus
if any(not Path(module.__file__).resolve().is_relative_to(Path.cwd())
       for module in (unified, unified_topics, pipeline, evidence_packing, academic, legal_corpus)):
    raise RuntimeError("The benchmark imported a runtime outside the staging package")
retrieval_benchmark.main()
"""


def measure(package: Path, manifest_sha256: str, dispatch: Path, qrels: Path, output: Path) -> Retrieval:
    """Run the existing probe with package runtime imports on an offline child interpreter."""
    package = package.resolve()
    header = _header(package, manifest_sha256)
    data = read(dispatch.parent, dispatch.name, DISPATCH)
    qrel_data = read(qrels.parent, qrels.name, QRELS)
    cases = _roster(data, qrel_data)
    require(not output.exists() and not output.is_symlink(), "Use a new retrieval evidence directory")
    webroot = package / "webroot"
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix=".release-retrieval-") as temporary:
        available = Path(temporary).resolve()
        material = available / "evidence"
        material.mkdir()
        original = material / WITNESSES["DISPATCH"]
        original.write_bytes(data)
        (material / WITNESSES["QRELS"]).write_bytes(qrel_data)
        raw_report = available / "benchmark.json"
        checkout = Path(__file__).resolve().parents[3]
        env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", CUDA_VISIBLE_DEVICES="-1")
        # The audit hook resides in the checkout. Runtime imports stay on the packaged paths.
        env["PYTHONPATH"] = os.pathsep.join(filter(None, (env.get("PYTHONPATH"), str(checkout))))
        subprocess.run(
            [sys.executable, "-B", "-c", _BENCHMARK, str(Path(__file__).resolve().parent),
             "--cases", str(original), "--out", str(raw_report), "--db", str(webroot / MEMBERS["legal_sha256"]),
             "--academic-db", str(webroot / MEMBERS["academic_sha256"]), "--as-of", AS_OF,
             "--tokenizer", str(webroot / stage_bundle.TOKEN_DIR)],
            cwd=webroot, env=env, check=True, capture_output=True,
        )
        measured = json.loads(raw_report.read_bytes())
        document = {**header, **{key: measured[key] for key in ("summary", "by_mode", "rows")}}
        raw = json_bytes(document)
        pin = digest(raw)
        result = _derive(document, pin, cases)
        report = material / "retrieval.json"
        report.write_bytes(raw)
        (material / "retrieval-input.json").write_bytes(json_bytes(result.model_dump(mode="json")))
        stage_bundle.verify(package, manifest_sha256)
        material.rename(output)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for key in ("package", "dispatch", "qrels", "output"):
        parser.add_argument("--" + key, required=True, type=Path)
    parser.add_argument("--manifest-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        metrics = measure(**vars(args))
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        parser.exit(2, f"RAG report failed: {error}\n")
    print(metrics.report_sha256)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
