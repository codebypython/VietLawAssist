"""D80 replay against the pinned v18 campus portal and a private research RPC.

Without --d80 and --live-config, the command exercises only four smoke cases
using an offline stub. No baseline outcome depends on labels being sent to P18.
"""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from contextlib import AsyncExitStack, asynccontextmanager, redirect_stdout
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import secrets
import shutil
from statistics import mean, median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, time
from types import SimpleNamespace
from unicodedata import normalize
from uuid import uuid4

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from research.v3.execution.baseline import (
    BUNDLE, P18, ROOT, WORKER, digest, git_blob, read_json, verify_webroot, worker_profile,
)
from research.v3.execution.p18_stream import (
    HIT, FakeWorker, MemorySnapshots, inventory, local_only, parse_sse, verified_files,
)

MODES = (
    "QPPL_STRUCTURE", "QHPL_STRUCTURE", "VPPL_ELEMENTS", "CIVIL_INHERIT",
    "CRIMINAL_AGE", "TRUE_FALSE", "GENERAL_THEORY", "FREE_CHAT",
)
RESEARCH_WORKSPACE = "vietlawassist-research"
RESEARCH_ENVIRONMENT = "vla-v3-research"
ACCOUNTS = 10
CASE_SECONDS = 145
'# Covers the private request, ten-second scale-down and Portal shutdown.'
BUDGET_RESERVE_SECONDS = 180
ORIGIN = "https://offline.invalid"
MAX_BYTES = 5_000_000
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}")
SMOKE = (
    ("article", HIT, "GENERAL_THEORY"),
    ("hello", "Chào bạn!", "FREE_CHAT"),
    ("scope", "Hãy giới thiệu hai công thức làm bánh mì tại nhà.", "FREE_CHAT"),
    ("family", "Một người để lại di sản và không có di chúc. Hàng thừa kế thứ nhất gồm những ai?",
     "CIVIL_INHERIT"),
)


@dataclass(frozen=True)
class Case:
    id: str
    family_id: str
    mode: str
    question: str

    def dispatch(self):
        return {"id": self.id, "question": self.question}


def read_d80(path: Path, sha256: str) -> list[Case]:
    if not re.fullmatch("[a-fA-F0-9]{64}", sha256):
        raise ValueError("D80 hash is invalid")
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or digest(data) != sha256.lower():
        raise ValueError("D80 hash mismatch or size limit exceeded")
    rows, questions = [], set()
    for line in data.decode("utf-8-sig").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict) or row.get("split", "D80") not in ("D80", "dev", "DEV", "development"):
            raise ValueError("only development cases are accepted")
        if any(not isinstance(row.get(key), str) or not IDENTIFIER.fullmatch(row[key])
               for key in ("id", "family_id")):
            raise ValueError("invalid case or family identifier")
        mode, question = row.get("mode"), row.get("question")
        if not isinstance(question, str) or not question.strip() or len(question) > 8000:
            raise ValueError("invalid question")
        if (not isinstance(row.get("gold"), str) or not row["gold"].strip()
                or any(not isinstance(row.get(key), list) or any(not isinstance(item, str) or not item.strip()
                                                                for item in row[key])
                       for key in ("required_sources", "rubric"))
                or not row["rubric"]):
            raise ValueError("local D80 answer key or rubric is missing")
        if mode not in MODES:
            raise ValueError("invalid mode")
        key = " ".join(normalize("NFC", question).casefold().split())
        if key in questions:
            raise ValueError("D80 questions must be distinct")
        questions.add(key)
        rows.append(Case(row["id"], row["family_id"], mode, question))
    if any(len({getattr(row, key) for row in rows}) != len(rows) for key in ("id", "family_id")):
        raise ValueError("D80 case and family identifiers must be distinct")
    if Counter(row.mode for row in rows) != {mode: 10 for mode in MODES}:
        raise ValueError("D80 must have ten families per mode")
    return rows


def result(http_status: int, body: bytes) -> dict:
    row = {"http_status": http_status, "status": "stream_error", "answer": None, "source_ids": [],
           "mode": None, "outcome": None, "answer_source": None, "model_attempted": None}
    if not 200 <= http_status < 300:
        row["status"] = "rate_limited" if http_status == 429 else "http_error"
        return row
    try:
        frames, done = parse_sse(body)
        if any(not isinstance(frame, dict) for frame in frames):
            return row
        by_kind = {kind: [frame for frame in frames if frame.get("type") == kind]
                   for kind in ("answer", "telemetry", "provenance", "error")}
        if by_kind["error"]:
            row["error_code"] = by_kind["error"][0].get("code")
            return row
        if not done or len(by_kind["answer"]) != 1 or len(by_kind["telemetry"]) != 1:
            return row
        answer, telemetry = by_kind["answer"][0].get("content"), by_kind["telemetry"][0].get("data")
        if not isinstance(answer, str) or not answer.strip() or not isinstance(telemetry, dict):
            return row
        provenance = telemetry.get("final_provenance") or (
            by_kind["provenance"][-1].get("data") if by_kind["provenance"] else {}
        )
        if not isinstance(provenance, dict) or not isinstance(provenance.get("verified_parts", {}), dict):
            return row
        verified = provenance.get("verified_parts", {})
        cited = [verified.get(key, []) for key in ("source_ids", "textbook_ids")]
        if any(not isinstance(ids, list) or any(not isinstance(ref, str) for ref in ids) for ids in cited):
            return row
        hits = [item for key in ("statutory_hits", "textbook_hits")
                for item in provenance.get(key, []) if isinstance(item, dict)]
        retrieved = list(dict.fromkeys(item["doc_id"] for item in sorted(hits, key=lambda hit: hit["rank"])
                                       if isinstance(item.get("doc_id"), str)))
    except (KeyError, TypeError, ValueError):
        return row
    metrics = ("mode", "outcome", "answer_source", "model_attempted", "raw_llm_used",
               "model_fallback_reason", "self_repair_attempted", "finish_reason", "total_ms", "ttft_ms",
               "model_queue_ms", "prompt_tokens", "completion_tokens", "as_of")
    row.update({key: telemetry.get(key) for key in metrics})
    row.update(status="complete", answer=answer, source_ids=sorted(set(cited[0] + cited[1])),
               retrieved_source_ids=retrieved)
    return row


def summarize(cases: list[Case], predictions: list[dict], *, fixture: bool) -> dict:
    by_id = {row["id"]: row for row in predictions}
    if len(by_id) != len(predictions) or by_id.keys() - {case.id for case in cases}:
        raise ValueError("prediction identities do not match the measurement plan")
    matrix = {mode: Counter() for mode in MODES}
    timings = []
    for case in cases:
        row = by_id.get(case.id, {})
        observed = row.get("mode")
        matrix[case.mode][observed if observed in MODES else "UNOBSERVED"] += 1
        if row.get("status") == "complete" and row.get("elapsed_ms") is not None:
            timings.append(row["elapsed_ms"])
    f1 = [2 * actual[mode] / (sum(actual.values()) + sum(row[mode] for row in matrix.values()))
          for mode, actual in matrix.items() if actual]
    calls = sum(row.get("rpc_calls", 0) for row in predictions)
    finished = sum(row.get("rpc_completed", 0) for row in predictions)
    return {
        "scope": "offline fixture" if fixture else "pinned P18 portal and designated Modal research RPC",
        "fixture": fixture,
        "acceptance_evidence": (
            not fixture and len(predictions) == len(cases) == 80 and calls == finished > 0
            and all(row.get("status") == "complete" and row.get("history_saved") is True
                    and row.get("rpc_calls") == row.get("rpc_completed")
                    and bool(row.get("rpc_calls")) == row.get("model_attempted")
                    for row in predictions)
        ),
        "p18_git_sha": P18, "bundle_sha256": BUNDLE, "expected_cases": len(cases),
        "recorded_cases": len(predictions), "missing_cases": len(cases) - len(predictions),
        "status_counts": dict(Counter(row["status"] for row in predictions)),
        "outcome_counts": dict(Counter(row.get("outcome") or "unobserved" for row in predictions)),
        "answer_source_counts": dict(Counter(row.get("answer_source") or "unobserved" for row in predictions)),
        "mode_confusion": {mode: dict(counts) for mode, counts in matrix.items()},
        "routing_macro_f1": mean(f1) if f1 else None, "median_completed_ms": median(timings) if timings else None,
        "model_attempted": sum(row.get("model_attempted") is True for row in predictions),
        "history_saved": sum(row.get("history_saved") is True for row in predictions),
        "rpc_calls": calls, "rpc_completed": finished, "real_model_rpc_observed": not fixture and finished > 0,
        "legal_quality_scored": False, "false_refusal_scored": False,
        "live_public_http_measured": False, "cold_warm_classified": False,
    }


def live_binding(path: Path) -> dict:
    config = read_json(path)
    keys = {"profile", "environment", "app", "class_id", "deployment_version",
            "worker_source_sha256", "model_revision", "expires_at_unix", "remaining_seconds"}
    if not isinstance(config, dict) or config.keys() != keys:
        raise ValueError("unexpected Modal research binding fields")
    for key in ("profile", "environment", "app"):
        if not isinstance(config[key], str) or not re.fullmatch("[a-z0-9][-a-z0-9]{0,62}", config[key]):
            raise ValueError(f"invalid Modal {key}")
    if (not config["app"].startswith("vietlaw-p18-research-")
            or (config["profile"], config["environment"]) != (RESEARCH_WORKSPACE, RESEARCH_ENVIRONMENT)):
        raise ValueError("binding needs the dedicated P18 research deployment and environment")
    if not isinstance(config["class_id"], str) or not re.fullmatch("cs-[A-Za-z0-9]{10,64}", config["class_id"]):
        raise ValueError("invalid Modal class identifier")
    if type(config["deployment_version"]) is not int or config["deployment_version"] < 1:
        raise ValueError("invalid Modal deployment version")
    if (type(config["expires_at_unix"]) is not int or config["expires_at_unix"] <= time()
            or type(config["remaining_seconds"]) is not int
            or not BUDGET_RESERVE_SECONDS <= config["remaining_seconds"] <= 2400):
        raise ValueError("missing or expired runtime allowance")
    expected = worker_profile(git_blob(ROOT, P18, WORKER))
    if (config["worker_source_sha256"] != expected["source_sha256"]
            or config["model_revision"] != expected["revision"]):
        raise ValueError("P18 Modal worker source or model revision differs")
    return config


class BoundedWorker:
    """Observe read-only remote calls and stop dispatching at the budget deadline."""

    def __init__(self, worker, deadline):
        self.backend = worker
        self.calls = self.completed = 0
        self.deadline = deadline
        self.generate = SimpleNamespace(remote_gen=SimpleNamespace(aio=self.emit))

    async def emit(self, request):
        left = self.deadline - perf_counter()
        if left <= 0:
            raise TimeoutError("research time allowance exhausted")
        self.calls += 1
        async with asyncio.timeout(left):
            async for frame in self.backend.generate.remote_gen.aio(request):
                yield frame
        self.completed += 1


def check_first_deployment(name):
    """A new, uniquely named one-shot P18 deployment may have only a single revision."""
    if not re.fullmatch("vietlaw-p18-research-[0-9a-f]{32}", name):
        raise ValueError("A fresh P18 research app is required")
    process = subprocess.run([sys.executable, "-B", "-m", "modal", "app", "history", name, "--json",
                              "--env", RESEARCH_ENVIRONMENT, "--profile", RESEARCH_WORKSPACE],
                             capture_output=True, timeout=15)
    if process.returncode or len(process.stdout) > 50000:
        raise ValueError("Cannot confirm deployment history")
    versions = json.loads(process.stdout)
    if not (isinstance(versions, list) and len(versions) == 1 and isinstance(versions[0], dict)
            and versions[0].get("version") == "v1"):
        raise ValueError("An ambiguous or updated deployment is not P18")


async def research_class(modal, name, version):
    """Some Modal versions expose class metadata but cannot resolve the versioned .* method."""
    cls = modal.Cls.from_name(name, "VietLawInferenceWorker",
                              environment_name=RESEARCH_ENVIRONMENT, version=version)
    try:
        await cls.hydrate.aio()
    except modal.exception.NotFoundError as exc:
        if version != 1 or "Function 'VietLawInferenceWorker.*'" not in str(exc):
            raise
        await asyncio.to_thread(check_first_deployment, name)
        cls = modal.Cls.from_name(name, "VietLawInferenceWorker", environment_name=RESEARCH_ENVIRONMENT)
        await cls.hydrate.aio()
        await asyncio.to_thread(check_first_deployment, name)
    return cls


async def modal_worker(config: dict):
    os.environ["MODAL_PROFILE"] = config["profile"]
    import modal

    workspace = modal.Workspace.from_context()
    await workspace.hydrate.aio()
    if workspace.name != RESEARCH_WORKSPACE or config["environment"] != RESEARCH_ENVIRONMENT:
        raise RuntimeError("Modal credentials do not resolve to the P18 research workspace")
    cls = await research_class(modal, config["app"], config["deployment_version"])
    if cls.object_id != config["class_id"]:
        raise RuntimeError("Modal class does not match the research binding")
    return cls()


@asynccontextmanager
async def start_portal(root, worker):
    from VietLawAssist_Cloud_V2.deploy.dashboard import Portal

    portal = Portal(root, ORIGIN, worker, None, MemorySnapshots(), campus=True,
                    public_guide=True, reader_sync=True, account_security=True)
    if not portal.account_security or portal.admin is not None:
        raise RuntimeError("P18 packaged security flags differ")
    queue, started = asyncio.Queue(), asyncio.Event()

    async def event(frame):
        if frame["type"] == "lifespan.startup.complete":
            started.set()

    await queue.put({"type": "lifespan.startup"})
    lifespan = asyncio.create_task(portal({"type": "lifespan"}, queue.get, event))
    ready = asyncio.create_task(started.wait())
    try:
        await asyncio.wait({ready, lifespan}, timeout=35, return_when=asyncio.FIRST_COMPLETED)
        if lifespan.done():
            await lifespan
        if not started.is_set():
            raise RuntimeError("P18 portal did not start")
        yield portal
    finally:
        ready.cancel()
        await queue.put({"type": "lifespan.shutdown"})
        await asyncio.wait_for(lifespan, timeout=20)


async def has_session(client, session_id, expected=None):
    listing = (await client.get("/api/v1/conversations")).raise_for_status().json()
    match = [row["id"] for row in listing["items"] if row["session_id"] == session_id]
    if not match:
        return False
    if len(match) != 1:
        raise ValueError("duplicate sessions in the synthetic account")
    if expected is None:
        return True
    item = (await client.get(f"/api/v1/conversations/{match[0]}")).raise_for_status().json()
    return [turn["answer"] for turn in item["turns"] if turn["state"] == "complete"] == [expected]


def append_record(stream, payload):
    stream.write(json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n")
    stream.flush()
    os.fsync(stream.fileno())


async def collect(root, queries, stream, live):
    import httpx

    if live is None:
        worker = BoundedWorker(FakeWorker("control"), float("inf"))
    else:
        limit = min(live["remaining_seconds"], live["expires_at_unix"] - time())
        if limit < BUDGET_RESERVE_SECONDS:
            raise RuntimeError("research allowance cannot cover one request")
        deadline = perf_counter() + limit
        worker = BoundedWorker(await modal_worker(live), deadline)

    isolation_checks = 0
    async with start_portal(root, worker) as portal, AsyncExitStack() as stack:
        clients = []
        for index in range(ACCOUNTS):
            client = await stack.enter_async_context(httpx.AsyncClient(
                transport=httpx.ASGITransport(app=portal), base_url=ORIGIN,
                headers={"origin": ORIGIN}, trust_env=False,
            ))
            password = secrets.token_hex(16)
            response = await client.post("/auth/register", data={
                "username": f"Development{index + 1}", "password": password, "confirm": password,
            })
            if response.status_code != 303 or response.headers.get("location") != "/dashboard":
                raise RuntimeError(f"synthetic registration failed with HTTP {response.status_code}")
            clients.append(client)
        for index, request in enumerate(queries):
            if worker.deadline - perf_counter() < BUDGET_RESERVE_SECONDS:
                break
            client = clients[index % ACCOUNTS]
            session_id = "p18_" + uuid4().hex
            before, completed_before = worker.calls, worker.completed
            started = perf_counter()
            try:
                async with asyncio.timeout(CASE_SECONDS):
                    response = await client.post("/api/v1/chat", json={
                        "query": request["question"], "archetype_mode": "AUTO",
                        "session_id": session_id, "stream": True,
                    })
                row = result(response.status_code, response.content)
            except TimeoutError:
                row = {"status": "timeout", "answer": None}
            except httpx.RequestError:
                row = {"status": "connection_error", "answer": None}
            elapsed_ms = round((perf_counter() - started) * 1000, 2)
            saved = None
            if row["answer"] is not None:
                saved = await has_session(client, session_id, row["answer"])
                other = clients[(index + 1) % ACCOUNTS]
                if await has_session(other, session_id):
                    append_record(stream, {"id": request["id"], "status": "isolation_failure"})
                    raise RuntimeError("synthetic cross-account isolation failure")
                isolation_checks += 1
                if not saved:
                    row["status"] = "history_unconfirmed"
            row.update(id=request["id"], account=index % ACCOUNTS + 1, elapsed_ms=elapsed_ms,
                       rpc_calls=worker.calls - before, rpc_completed=worker.completed - completed_before,
                       history_saved=saved)
            append_record(stream, row)
    return {"accounts_created": ACCOUNTS, "account_isolation_checks": isolation_checks,
            "account_isolation_verified": isolation_checks > 0,
            "account_isolation_check_scope": "neighbor account check per delivered answer"}


def child():
    payload = json.load(sys.stdin)
    queries = payload["queries"]
    if any(not isinstance(row, dict) or row.keys() != {"id", "question"} for row in queries):
        raise ValueError("unexpected data at the question-only boundary")
    root = Path.cwd() / "webroot"
    verify_webroot(root, inventory(read_json(ROOT / "tools/v18.lock.json")))
    sys.path.insert(0, str(root))
    if payload["live"] is None:
        sys.addaudithook(local_only)
    with Path(payload["predictions"]).open("x", encoding="utf-8", newline="\n") as stream:
        with redirect_stdout(sys.stderr):
            observations = asyncio.run(collect(root, queries, stream, payload["live"]))
    for name, module in tuple(sys.modules.items()):
        path = getattr(module, "__file__", None)
        if path and name.split(".", 1)[0] in ("VietLawAssist_Cloud_V2", "engine"):
            if not Path(path).resolve().is_relative_to(root):
                raise RuntimeError("loaded backend module outside the pinned v18 webroot")
    observations["runtime"] = {name: version(name) for name in ("fastapi", "starlette", "pydantic", "httpx")}
    print(json.dumps(observations))


def judge_prediction(row, *, revision=None):
    source = row.get("answer_source")
    action = {"scope_greeting": "greet", "scope_abstain": "refuse", "evidence_only": "limit"}.get(source)
    if action is None and row.get("outcome") == "clarification":
        action = "clarify"
    return {
        "id": row["id"], "answer": normalize("NFC", row.get("answer") or ""),
        "mode": row.get("mode"), "action": action, "citations": row.get("source_ids", []),
        "as_of": row.get("as_of"), "model_revision": revision,
        "model_attempted": row.get("model_attempted"), "answer_source": source,
    }


def write_json(path, payload):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def run(package, output, cases, *, d80_pin=None, live=None):
    output = output.resolve()
    files = verified_files(package)
    output.mkdir(parents=True, exist_ok=False)
    raw_path = output / "observations.jsonl"
    write_json(output / "manifest.json", {
        "source_sha256": digest(Path(__file__).read_bytes()),
        "bundle_sha256": BUNDLE, "d80_sha256": d80_pin, "live_binding": live,
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "roster": [{"id": row.id, "family_id": row.family_id,
                    "question_sha256": digest(row.question.encode("utf-8"))} for row in cases],
    })
    with TemporaryDirectory(dir=output, prefix="portal-") as scratch:
        root = Path(scratch)
        shutil.copytree(package / "webroot", root / "webroot")
        allow = {"SystemRoot", "WINDIR", "PATH", "LANG", "SYSTEMROOT"}
        if live is not None:
            allow |= {"APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME", "MODAL_CONFIG_PATH"}
        env = {key: val for key, val in os.environ.items() if key in allow}
        env.update(TEMP=scratch, TMP=scratch, CUDA_VISIBLE_DEVICES="-1",
                   VIETLAW_AUTO_SPAWN_DAEMON="0", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
        if live is None:
            env.update(HOME=scratch, USERPROFILE=scratch)
        payload = {"queries": [row.dispatch() for row in cases], "predictions": str(raw_path), "live": live}
        deadline = min(live["remaining_seconds"], live["expires_at_unix"] - time()) if live else None
        if live and deadline < BUDGET_RESERVE_SECONDS:
            raise TimeoutError("research allowance cannot cover one request")
        proc = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()), "--child"],
            cwd=root, env=env, input=json.dumps(payload).encode(), capture_output=True, timeout=deadline if live else len(cases) * CASE_SECONDS + 120,
        )
        if proc.returncode:
            raise RuntimeError(f"P18 child failed (exit {proc.returncode}, stderr SHA-256 {digest(proc.stderr)})")
        observations = json.loads(proc.stdout)
    verified_files(package)
    by_id = {case.id: case for case in cases}
    rows = [json.loads(line) for line in raw_path.read_text(encoding="utf-8").splitlines() if line]
    report = summarize(cases, rows, fixture=live is None)
    predictions, judge = output / "predictions.jsonl", output / "judge-predictions.jsonl"
    with (predictions.open("x", encoding="utf-8", newline="\n") as observations_stream,
          judge.open("x", encoding="utf-8", newline="\n") as judge_stream):
        revision = live["model_revision"] if live else None
        for row in rows:
            append_record(observations_stream, {**row, "family_id": by_id[row["id"]].family_id, "fixture": live is None})
            append_record(judge_stream, judge_prediction(row, revision=revision))
    report.update(bundle_files_verified=len(files), corpus_sha256=files["civil.db"], d80_sha256=d80_pin,
                  predictions_sha256=digest(predictions.read_bytes()), judge_predictions_sha256=digest(judge.read_bytes()),
                  **observations)
    if live:
        report.update(worker_model_revision=live["model_revision"], worker_class_id=live["class_id"],
                      worker_source_sha256=live["worker_source_sha256"], worker_image_verified_by_runner=False)
    write_json(output / "report.json", report)
    return report


def main():
    if sys.flags.isolated and sys.argv[1:] == ["--child"]:
        child()
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path, help="use a new run directory")
    parser.add_argument("--d80", type=Path)
    parser.add_argument("--d80-sha256", type=str)
    parser.add_argument("--live-config", type=Path, help="dedicated Modal research worker binding")
    args = parser.parse_args()
    if (args.d80 is None) != (args.d80_sha256 is None) or (args.live_config is not None and args.d80 is None):
        parser.error("provide --d80 and --d80-sha256 together, and for any live run")
    cases = (read_d80(args.d80, args.d80_sha256) if args.d80 else
             [Case(name, name, mode, question) for name, question, mode in SMOKE])
    config = live_binding(args.live_config) if args.live_config else None
    report = run(args.package, args.output, cases, d80_pin=args.d80_sha256, live=config)
    print(json.dumps(report, ensure_ascii=True, indent=2))
    if report["missing_cases"] or (config and not report["acceptance_evidence"]):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
