"""Measure the locked base AWQ runtime on the open D80 development cohort."""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
from secrets import token_urlsafe
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
from uuid import uuid4

from pydantic import TypeAdapter

from . import dev_trace
from . import modal_stage as stage
from . import stage_binding as binding
from . import stage_load as load

PARTS = tuple(range(1, 9))
PART_SIZE = 10
DISPATCH_SHA = "b288c8b4faa2a3cbdc35a47834808c99e7a7a26aa417db3769e5b552549a5f77"
SCORING_SHA = "904e18f02b567d74a25cc57b71ff02ac487561a24b59a4e60bed3379e951dea8"
STAGES = ("draft", "repair", "final")
SHARD = "vietlaw-d80-base-awq-shard/1"
COLLECTION = "vietlaw-d80-base-awq/1"
HERE = Path(__file__).resolve().parent
CPU_TOOLS = ("serve_collect.py", "stage_bundle.py", "stage_binding.py", "stage_load.py",
             "stage_observer.py", "modal_stage.py", "comparison_contract.py", "dev_trace.py", "judge_schema.py")
RID = TypeAdapter(load.RequestId)
CLOCK_TOLERANCE_MS = 1000
SETUP_SECONDS = 90
REQUEST_SECONDS = 150
IDLE_SECONDS = 45


def _now_ms():
    return time.time_ns() // 1_000_000


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def select_cases(cases, part):
    _require(type(part) is int and part in PARTS and len(cases) == PART_SIZE * len(PARTS),
             "Expected the complete D80 and a registered shard number")
    start = PART_SIZE * (part - 1)
    return cases[start:start + PART_SIZE]


def minimum_lease(retention):
    from . import stage_close

    _require(retention in load.IDLE_WINDOWS, "Invalid AWQ retention")
    return SETUP_SECONDS + PART_SIZE * REQUEST_SECONDS + retention + IDLE_SECONDS + stage_close.RESERVE_SECONDS


class Relay:
    """Tag each actual Portal-to-worker call for the worker journal."""

    def __init__(self, invoke, visible):
        self.generate = self.remote_gen = self
        self.invoke = invoke
        self.visible = visible
        self.begin(None)

    def begin(self, request_id):
        self.request_id = request_id
        self.attempts = []
        self.context = ""
        self.solver_result = None
        self.failure = None

    async def aio(self, payload):
        try:
            _require(self.request_id is not None and len(self.attempts) < 2, "Missing request or too many attempts")
            binding.check_payload(payload)
            context, solver = dev_trace.packed_data(payload["messages"])
            if self.attempts:
                _require((context, solver) == (self.context, self.solver_result),
                         "Repair changed the evidence or solver result")
            else:
                self.context, self.solver_result = context, solver
            messages = json.dumps(payload["messages"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            rpc_id = str(uuid4())
            attempt = dict(attempt=len(self.attempts) + 1, rpc_id=rpc_id, temperature=payload["temperature"],
                           max_tokens=payload["max_tokens"], prompt_sha256=sha256(messages.encode()).hexdigest(),
                           started_ms=_now_ms(), ended_ms=None, text=None, finish_reason=None, error=None)
            self.attempts.append(attempt)
        except (ValueError, TypeError, KeyError) as error:
            self.failure = error
            raise

        pieces = []
        finish_reason = None
        try:
            async for chunk in self.invoke({**payload, "stage_load_request_id": rpc_id}):
                if finish_reason is not None:
                    raise ValueError("Unexpected data after the private model completion")
                if isinstance(chunk, dict) and chunk.keys() == {"finish_reason"}:
                    finish_reason = chunk["finish_reason"]
                    _require(finish_reason in ("stop", "length"), "Unexpected private model finish reason")
                else:
                    _require(isinstance(chunk, str) and chunk, "Invalid private model stream chunk")
                    pieces.append(chunk)
                    _require(len(pieces) <= 4096, "Private model stream exceeded the chunk limit")
                yield chunk
            _require(finish_reason is not None and (pieces or finish_reason == "length"),
                     "Private model stream ended without completion")
            attempt.update(finish_reason=finish_reason, text=self.visible("".join(pieces)).strip() or None)
        except ValueError as error:
            self.failure = error
            raise
        except (asyncio.CancelledError, TimeoutError):
            attempt["error"] = "timeout"
            raise
        except GeneratorExit:
            attempt["error"] = "disconnected"
            raise
        except Exception:
            attempt["error"] = "worker_error"
            raise
        finally:
            attempt["ended_ms"] = max(_now_ms(), attempt["started_ms"] + 1)


def run_cases(package, manifest_sha, cases, invoke, *, state, expires, volume=None):
    """Use the packaged Portal with real routing, model transport and postcheck."""
    from starlette.testclient import TestClient

    cases = dev_trace.validate_cases(cases)
    _require(len(cases) <= PART_SIZE, "The Portal allows ten separate student accounts")
    _require(not state.exists() and not state.is_symlink() and time.time() < expires <= time.time() + stage.MAX_LEASE_SECONDS,
             "A fresh Portal state and remaining lease are required")
    manifest = stage.stage_bundle.verify(package, manifest_sha)
    runtime = package.resolve() / "webroot"
    env = {key: str(runtime / value.removeprefix("/root/")) if value.startswith("/root/") else value
           for key, value in manifest["runtime"]["env"].items()}
    env.update(VIETLAW_V3_ACCOUNTS=",".join(f"pilot{i}" for i in range(1, len(cases) + 1)), VIETLAW_V3_MODEL_REVISION=stage.GPU_REVISION if volume else "")
    rows = []
    with dev_trace.package_environment(runtime, env):
        from VietLawAssist_Cloud_V2.backend.think_fsm import ThinkStreamFSM
        from VietLawAssist_Cloud_V2.deploy.dashboard import COOKIE, Portal
        from VietLawAssist_Cloud_V2.deploy.volume_snapshots import VolumeSnapshots

        if not Path(sys.modules[Portal.__module__].__file__).resolve().is_relative_to(runtime):
            raise ValueError("Expected Portal from the verified package")

        def visible(text):
            fsm = ThinkStreamFSM()
            return "".join(piece for channel, piece in fsm.feed(text) + fsm.flush() if channel == "answer")

        relay = Relay(invoke, visible)
        portal = Portal(runtime, stage.ORIGIN, relay, expires,
                        VolumeSnapshots(state, volume if volume is not None else stage._LocalCommit()), campus=True)
        with TestClient(portal, base_url=stage.ORIGIN, raise_server_exceptions=False) as client:
            headers = {"origin": stage.ORIGIN}
            sessions = []
            for slot, _ in enumerate(cases, 1):
                client.cookies.clear()
                password = token_urlsafe(24)
                registration = client.post("/auth/register", headers=headers,
                                           data=dict(username=f"ResearchStudent{slot}", password=password, confirm=password))
                cookie = client.cookies.get(COOKIE)
                _require(registration.status_code == 200 and cookie
                         and client.get("/health").json()["features"]["request_replay"] is True,
                         "Synthetic account did not enter the staged V3 Portal")
                sessions.append(cookie)
            client.cookies.clear()
            _require(len(set(sessions)) == len(sessions), "Synthetic account sessions must be independent")

            for case, session in zip(cases, sessions, strict=True):
                _require(expires - time.time() > REQUEST_SECONDS, "Research lease is too short for the next request")
                request_id = str(uuid4())
                relay.begin(request_id)
                response = client.post("/api/v1/chat", headers={**headers, "cookie": f"{COOKIE}={session}"}, json={
                    "request_id": request_id, "query": case["question"], "as_of": case["as_of"],
                    "archetype_mode": "AUTO", "stream": False,
                })
                if relay.failure:
                    raise ValueError("The Portal attempted generation outside its runtime binding") from relay.failure
                try:
                    payload = response.json()
                except ValueError:
                    if response.status_code < 400:
                        raise
                    payload = {}
                _require(isinstance(payload, dict) and payload.get("request_id", request_id) == request_id,
                         "The Portal did not return the same request")
                row = dev_trace.observation(case, request_id, response.status_code, payload,
                                            relay.attempts, relay.context, relay.solver_result)
                observed = row["telemetry"].get("model_attempted")
                _require(observed is None or observed is bool(relay.attempts),
                         "Backend and worker disagree on attempted generation")
                rows.append(row)
    return rows



async def _worker_evidence(worker, volume, nonce, traces, retention, expires):
    from . import stage_observer

    calls = [SimpleNamespace(request_id=a["rpc_id"]) for row in traces for a in row["attempt_receipts"]]
    if not calls:
        return {"boots": [], "admissions": []}
    until = min(expires, time.time() + retention + IDLE_SECONDS)
    expected = {call.request_id for call in calls}
    async with asyncio.timeout(max(0, until - time.time())):
        await stage_observer.await_idle(worker)
        while True:
            boots, admissions = await stage_observer.read_worker(volume, nonce, calls)
            if expected == {item.request_id for item in admissions}:
                return {"boots": [row.model_dump() for row in boots],
                        "admissions": [row.model_dump() for row in admissions]}
            await asyncio.sleep(1)


def _worker_calls(worker, calls):
    boots = [load.Boot.model_validate(row) for row in worker["boots"]]
    admissions = [load.Admission.model_validate(row) for row in worker["admissions"]]
    processes = {row.process_id: row for row in boots}
    requests = {row.request_id: row for row in admissions}
    _require(len(processes) == len(boots) and len(requests) == len(admissions)
             and set(requests) == {row["rpc_id"] for row in calls},
             "Missing, duplicate or unexpected worker admissions")
    result = {}
    for call in calls:
        admitted = requests[call["rpc_id"]]
        boot = processes.get(admitted.process_id)
        _require(boot is not None and boot.stopped_ms is not None and
                 boot.ready_ms <= admitted.admitted_ms < boot.stopped_ms
                 and call["started_ms"] - CLOCK_TOLERANCE_MS <= admitted.admitted_ms
                 <= call["ended_ms"] + CLOCK_TOLERANCE_MS,
                 "Worker admission does not fit the observed call and model lifecycle")
        result[call["rpc_id"]] = boot.task_id, boot.process_id
    return result


def _attempts(rows):
    calls = []
    for row in rows:
        attempts = row["attempt_receipts"] if "attempt_receipts" in row else row["attempts"]
        _require(len(attempts) <= 2, "More than one repair in an AWQ observation")
        for ordinal, attempt in enumerate(attempts, 1):
            RID.validate_python(attempt["rpc_id"])
            _require(type(attempt["attempt"]) is int and attempt["attempt"] == ordinal
                     and type(attempt["max_tokens"]) is int and attempt["max_tokens"] == 2048
                     and type(attempt["temperature"]) is float and attempt["temperature"] in (.05, .4)
                     and re.fullmatch(stage.SHA, attempt["prompt_sha256"])
                     and all(type(attempt[key]) is int and attempt[key] > 0 for key in ("started_ms", "ended_ms"))
                     and attempt["ended_ms"] > attempt["started_ms"]
                     and attempt["finish_reason"] in (None, "stop", "length")
                     and attempt["error"] in (None, "timeout", "disconnected", "worker_error")
                     and ((attempt["finish_reason"] is None) != (attempt["error"] is None)),
                     "Malformed final receipt for a private AWQ call")
            calls.append(attempt)
    _require(len(calls) == len({a["rpc_id"] for a in calls}), "A private AWQ call was counted twice")
    return calls


def project(cases, traces, worker, *, runtime_sha256, simulation):
    """Project observations and independently gradeable predictions while discarding prompts."""
    from . import dev_collect, dev_matrix
    from .judge_schema import Prediction

    _require(type(simulation) is bool and
             (runtime_sha256 is None and worker is None if simulation else
              isinstance(runtime_sha256, str) and re.fullmatch(stage.SHA, runtime_sha256) and worker is not None),
             "Cannot mix simulated and actual evidence")
    calls = _attempts(traces)
    tasks = {} if simulation else _worker_calls(worker, calls)
    rows = []
    predictions = {name: [] for name in STAGES}
    request_ids = set()
    for case, trace in zip(cases, traces, strict=True):
        _require(all(case[name] == trace[name] for name in ("id", "family_id", "mode", "as_of")),
                 "The Portal request order differs from D80")
        rid = RID.validate_python(trace["request_id"])
        _require(rid not in request_ids, "Duplicate Portal request ID")
        request_ids.add(rid)
        attempts = trace["attempt_receipts"]
        _require(not trace["draft"] or bool(attempts), "Missing accepted AWQ draft call")
        _require(not trace["repair"] or len(attempts) == 2, "Missing accepted AWQ repair call")
        row = {key: trace.get(key) for key in ("id", "family_id", "mode", "as_of", "request_id", "http",
                                               "status", "error", "model_eligible", "answer_source", "predicted_mode")}
        row.update(origin="offline" if simulation else "modal_l4", simulation=simulation,
                   runtime_sha256=runtime_sha256, question_sha256=dev_matrix.digest(case["question"].encode("utf8")),
                   context_sha256=dev_collect.pin(trace["context"]), solver_result_sha256=dev_collect.pin(trace["solver_result"]),
                   model_attempts=len(attempts), draft=bool(trace["draft"]), repair=bool(trace["repair"]),
                   observed_adapter_sha256=None, observed_adapter_config_sha256=None,
                   observed_revision=stage.GPU_REVISION if attempts and not simulation else None,
                   worker_container_id=tasks[attempts[0]["rpc_id"]][0] if attempts and not simulation else None)
        row["attempts"] = []
        for attempt in attempts:
            task_id, process_id = tasks.get(attempt["rpc_id"], (None, None))
            row["attempts"].append({**attempt, "worker_container_id": task_id, "model_process_id": process_id})
        for name in STAGES:
            pred = dev_collect.prediction({**trace, "model_attempts": len(attempts)}, name)
            if pred is not None:
                pred["model_revision"] = None if simulation else stage.GPU_REVISION
                prediction = Prediction.model_validate(pred).model_dump(mode="json")
                predictions[name].append(prediction)
                row[name + "_sha256"] = dev_collect.pin(prediction)
        rows.append(row)
    return rows, predictions


def _write_rows(folder, rows, predictions):
    from .dev_collect import save
    from .dev_release import jsonl_bytes

    files = {"observations.jsonl": save(folder, "observations.jsonl", jsonl_bytes(rows))}
    for name, items in predictions.items():
        if items:
            fname = name + ".predictions.jsonl"
            files[fname] = save(folder, fname, jsonl_bytes(items))
    return files



def _register(app, modal, volume, package, requirements, lock, manifest_sha, expires, nonce, retention):
    from . import stage_observer

    worker_cls = stage_observer.register(app, modal, volume, lock, expires, nonce, scaledown_seconds=retention)
    digest = lock["linux_requirements_sha256"]
    image = (modal.Image.from_registry(lock["cpu_image"])
             .add_local_file(requirements, "/opt/vla-stage/linux-requirements.txt", copy=True)
             .run_commands(f"printf '%s  %s\\n' {digest} /opt/vla-stage/linux-requirements.txt | sha256sum -c -",
                           "python -m pip install --disable-pip-version-check --require-hashes "
                           "--only-binary=:all: --index-url https://pypi.org/simple -r /opt/vla-stage/linux-requirements.txt",
                           "python -m pip check")
             .env({"PYTHONPATH": f"{stage.REMOTE_PACKAGE}/webroot:{stage.REMOTE_TOOLS}",
                   "PYTHONDONTWRITEBYTECODE": "1", "VLA_STAGE_CPU_OBSERVER": "1"})
             .add_local_dir(package, stage.REMOTE_PACKAGE))
    for name in CPU_TOOLS:
        image = image.add_local_file(HERE / name, f"{stage.REMOTE_TOOLS}/research/v3/unified/{name}")

    @app.function(name="measure_base_awq", image=image, serialized=True, include_source=False,
                  volumes={stage.MOUNT: volume}, cpu=1, memory=2048, min_containers=0, max_containers=1,
                  scaledown_window=10, buffer_containers=0, retries=0, timeout=stage.MAX_LEASE_SECONDS)
    def trial(cases, generate):
        from types import SimpleNamespace

        import asyncio
        from pathlib import Path

        from research.v3.unified.serve_collect import _worker_evidence, run_cases

        worker = SimpleNamespace(generate=generate)
        traces = run_cases(Path("/opt/vla-stage/package"), manifest_sha, cases, worker.generate.remote_gen.aio,
                           state=Path("/mnt/vla-v3-private-stage") / nonce, expires=expires, volume=volume)
        observed = asyncio.run(_worker_evidence(worker, volume, nonce, traces, retention, expires))
        return traces, observed

    return trial, worker_cls


def _live(args, cases, manifest):
    from . import stage_close

    _require((os.getenv("MODAL_PROFILE"), os.getenv("MODAL_ENVIRONMENT")) == (stage.WORKSPACE, stage.ENVIRONMENT),
             "Use the isolated staging workspace and environment")
    runtime, lock = binding.verify(args.runtime_binding, args.runtime_sha256, package=args.package,
                                   manifest_sha256=args.manifest_sha256, lock=args.lock, lock_sha256=args.lock_sha256,
                                   requirements=args.linux_requirements, retention=args.retention,
                                   retention_sha256=args.retention_sha256)
    _require(manifest["source"]["worktree_dirty"] is False, "The staged web package must come from a clean commit")
    import modal

    _require(version("modal") == "1.7.0", "The private runner requires Modal SDK 1.7.0")
    workspace = modal.Workspace.from_context()
    workspace.hydrate()
    _require(workspace.name == stage.WORKSPACE, "Authenticated research workspace differs from the runtime")
    metered = workspace.billing.summary().metered_cost
    seconds = stage.lease_seconds(metered, args.credits_left)
    retention = runtime["scaledown_seconds"]
    minimum = minimum_lease(retention)
    _require(seconds >= minimum, "Available research lease cannot cover ten D80 requests and shutdown")
    volume = modal.Volume.from_name(lock["volume"], environment_name=stage.ENVIRONMENT, create_if_missing=False)
    volume.hydrate()
    _require(volume.object_id == lock["volume_id"], "Incorrect isolated staging Volume")
    nonce = uuid4().hex[:12]
    app = modal.App("vietlaw-d80-awq-" + nonce, include_source=False)
    opened, spend = _now_ms(), metered
    expires = int(time.time()) + seconds
    trial, worker_cls = _register(app, modal, volume, args.package, args.linux_requirements, lock,
                      args.manifest_sha256, expires - stage_close.RESERVE_SECONDS, nonce, retention)
    entered = False
    try:
        with app.run(detach=False, interactive=False, environment_name=stage.ENVIRONMENT):
            entered = True
            try:
                spend = workspace.billing.summary().metered_cost
                balance = Decimal(str(args.credits_left)) - max(Decimal(0), Decimal(str(spend)) - Decimal(str(metered)))
                available = stage.lease_seconds(spend, balance)
                _require(minimum - SETUP_SECONDS <= expires - time.time() <= available,
                         "Research lease no longer fits the staging budget")
                stage.record(args.out / "reservation.json", {
                    "app_id": app.app_id, "workspace": stage.WORKSPACE, "environment": stage.ENVIRONMENT,
                    "manifest_sha256": args.manifest_sha256, "stage_lock_sha256": args.lock_sha256,
                    "runtime_sha256": args.runtime_sha256, "retention_sha256": args.retention_sha256,
                    "collector_sha256": stage.sha256(Path(__file__)), "part": args.part, "nonce": nonce,
                    "expires": expires, "opened_ms": opened, "metered_at_open": str(spend),
                })
                traces, worker = trial.remote(cases, worker_cls().generate.hydrate())
                stage.record(args.out / "worker.json", worker)
            finally:
                stage_close.finish(app, workspace, args.out, True, expires, opened, spend)
    finally:
        if not entered:
            stage_close.finish(app, workspace, args.out, False, expires, opened, spend)
    return traces, worker


def _roster(home):
    from . import dev_matrix as matrix

    path = home / "unified"
    roster = matrix.roster(matrix.read(path / "dev", "d80.jsonl", DISPATCH_SHA),
                           matrix.read(path / "regrade-legal-final-003", "d80_scoring_errata_3.jsonl", SCORING_SHA))
    return roster, dev_trace.validate_cases([row.model_dump(mode="json", include=dev_trace.DISPATCH_FIELDS)
                                             for row in roster.values()])


def collect(args):
    from . import dev_collect

    roster, cases = _roster(args.home)
    manifest = stage.stage_bundle.verify(args.package, args.manifest_sha256)
    live = args.command == "live"
    baseline = dev_collect.check_baseline(args.p18_results, roster) if live else None
    selected = select_cases(cases, args.part)
    args.out.mkdir(parents=True, exist_ok=False)
    if live:
        traces, worker = _live(args, selected, manifest)
    else:
        async def fake(_data):
            yield "Lời đáp giả cho thí nghiệm. Không dùng nội dung này để giải bài."
            yield {"finish_reason": "stop"}

        with TemporaryDirectory(prefix="vla-awq-trace-") as scratch:
            traces = run_cases(args.package, args.manifest_sha256, selected, fake,
                               state=Path(scratch) / "portal", expires=int(time.time()) + stage.MAX_LEASE_SECONDS)
        worker = None
    runtime = args.runtime_sha256 if live else None
    rows, predictions = project(selected, traces, worker, runtime_sha256=runtime, simulation=not live)
    stage.stage_bundle.verify(args.package, args.manifest_sha256)
    files = _write_rows(args.out, rows, predictions)
    if live:
        files.update({name: stage.sha256(args.out / name) for name in ("worker.json", "reservation.json", "teardown.json")})
    receipt = {"schema": SHARD, "simulation": not live, "arm": "C2", "model_revision": stage.GPU_REVISION if live else None,
               "acceptance_evidence": False, "runtime_sha256": runtime, "manifest_sha256": args.manifest_sha256,
               "cohort_sha256": SCORING_SHA, "dispatch_sha256": DISPATCH_SHA, "part": args.part,
               "p18": baseline, "files": files, "cases": len(rows),
               "attempts": sum(row["model_attempts"] for row in rows),
               "http": dict(Counter(str(row["http"]) for row in rows))}
    stage.record(args.out / "shard.json", receipt)
    return stage.sha256(args.out / "shard.json")



def _checked_rows(folder, files, selected, runtime_sha256):
    from . import dev_collect, dev_matrix as matrix
    from .judge_schema import Prediction

    rows = matrix.table(matrix.read(folder, "observations.jsonl", files["observations.jsonl"]), context="base AWQ")
    _require(list(rows) == [case["id"] for case in selected], "AWQ observations differ from the pinned roster")
    predictions = {name: {} for name in STAGES}
    expected_files = {"observations.jsonl"}
    for name in STAGES:
        fname = name + ".predictions.jsonl"
        if fname in files:
            predictions[name] = matrix.table(matrix.read(folder, fname, files[fname]), context=name)
            expected_files.add(fname)
        expected = [case["id"] for case in selected if name == "final" or rows[case["id"]][name] is True]
        _require(list(predictions[name]) == expected, "AWQ prediction stages differ from observed generation")
    request_ids = set()
    for case in selected:
        row = rows[case["id"]]
        rid = RID.validate_python(row["request_id"])
        _require(rid not in request_ids and all(row[name] == case[name] for name in ("family_id", "mode", "as_of"))
                 and row["question_sha256"] == matrix.digest(case["question"].encode("utf8"))
                 and row["origin"] == "modal_l4" and row["simulation"] is False and row["runtime_sha256"] == runtime_sha256
                 and type(row["model_attempts"]) is int and row["model_attempts"] == len(row["attempts"])
                 and type(row["draft"]) is bool and type(row["repair"]) is bool
                 and (not row["draft"] or row["model_attempts"] > 0) and (not row["repair"] or row["model_attempts"] == 2)
                 and row["observed_adapter_sha256"] is None and row["observed_adapter_config_sha256"] is None
                 and row["observed_revision"] == (stage.GPU_REVISION if row["model_attempts"] else None)
                 and all(re.fullmatch(stage.SHA, row[name]) for name in ("context_sha256", "solver_result_sha256")),
                 "AWQ row does not belong to this runtime or case")
        request_ids.add(rid)
        for name in STAGES:
            pred = predictions[name].get(case["id"])
            if pred is not None:
                checked = Prediction.model_validate(pred)
                _require(dev_collect.pin(pred) == row[name + "_sha256"] and checked.as_of.isoformat() == case["as_of"]
                         and checked.model_revision == stage.GPU_REVISION
                         and checked.model_attempted is bool(row["model_attempts"]),
                         "AWQ prediction differs from the observed row")
    return list(rows.values()), {name: list(rows.values()) for name, rows in predictions.items()}, expected_files


def _read_shard(folder, pin, selected, part, runtime_sha256, manifest_sha256):
    from . import dev_matrix as matrix, stage_close

    receipt = matrix.object_at(folder, "shard.json", pin)
    _require(receipt["schema"] == SHARD and receipt["simulation"] is False and receipt["arm"] == "C2"
             and receipt["model_revision"] == stage.GPU_REVISION and receipt["runtime_sha256"] == runtime_sha256
             and receipt["manifest_sha256"] == manifest_sha256 and receipt["dispatch_sha256"] == DISPATCH_SHA
             and receipt["cohort_sha256"] == SCORING_SHA and receipt["cases"] == len(selected)
             and type(receipt["part"]) is int and receipt["part"] == part,
             "Staged AWQ shard differs from the frozen experiment")
    files = receipt["files"]
    auxiliary = {"reservation.json", "worker.json", "teardown.json"}
    rows, predictions, expected_files = _checked_rows(folder, files, selected, runtime_sha256)
    _require(files.keys() == expected_files | auxiliary, "Staged AWQ shard has unexpected source receipts")
    calls = _attempts(rows)
    worker = matrix.object_at(folder, "worker.json", files["worker.json"])
    tasks = _worker_calls(worker, calls)
    for row in rows:
        for call in row["attempts"]:
            _require((call["worker_container_id"], call["model_process_id"]) == tasks[call["rpc_id"]],
                     "AWQ row differs from the actual worker journal")
        _require(row["worker_container_id"] == (row["attempts"][0]["worker_container_id"] if row["attempts"] else None),
                 "AWQ row differs from its first generation call")
    reserve = matrix.object_at(folder, "reservation.json", files["reservation.json"])
    close = matrix.object_at(folder, "teardown.json", files["teardown.json"])
    app_id = TypeAdapter(load.AppId).validate_python(reserve["app_id"])
    _require(reserve["runtime_sha256"] == runtime_sha256 and reserve["manifest_sha256"] == manifest_sha256
             and reserve["part"] == part and reserve["workspace"] == stage.WORKSPACE
             and reserve["environment"] == stage.ENVIRONMENT and all(close[k] == reserve[k] for k in
                 ("expires", "opened_ms", "metered_at_open"))
             and all(re.fullmatch(stage.SHA, reserve[k]) for k in
                     ("stage_lock_sha256", "retention_sha256", "collector_sha256")),
             "The AWQ app reservation does not match the shard")
    first = min((row["started_ms"] for row in calls), default=reserve["opened_ms"])
    last = max((row["ended_ms"] for row in calls), default=reserve["opened_ms"])
    stage_close.validate(close, app_id, first, last)
    return rows, predictions, reserve, receipt["p18"]


def _assemble_verified(cases, shards, *, runtime_sha256, manifest_sha256):
    from . import dev_matrix as matrix

    _require(set(shards) == set(PARTS) and all(re.fullmatch(stage.SHA, value) for value in
             (runtime_sha256, manifest_sha256)), "Eight source shards and frozen runtime pins are required")
    rows, predictions = [], {name: [] for name in STAGES}
    reservations = []
    baseline = None
    expected_p18 = matrix.P18_RESULTS.keys() | matrix.P18_RECEIPTS.keys()
    for part in PARTS:
        folder, pin = shards[part]
        chunk, scores, reserve, p18_pins = _read_shard(
            folder, pin, select_cases(cases, part), part, runtime_sha256, manifest_sha256,
        )
        _require(isinstance(p18_pins, dict) and p18_pins.keys() == expected_p18 and
                 all(re.fullmatch(stage.SHA, value) for value in p18_pins.values()),
                 "Source shard lacks the six verified P18 pins")
        if baseline is None:
            baseline = p18_pins
        _require(baseline == p18_pins, "P18 evidence changed between AWQ shards")
        reservations.append(reserve)
        rows.extend(chunk)
        for name in STAGES:
            predictions[name].extend(scores[name])
    _require(len({row["request_id"] for row in rows}) == len(rows), "AWQ requests cross shard boundaries")
    _attempts(rows)
    _require(len({row["app_id"] for row in reservations}) == len(PARTS)
             and all(len({row[key] for row in reservations}) == 1 for key in
                     ("stage_lock_sha256", "retention_sha256", "collector_sha256")),
             "AWQ shards reused one app or changed the staged configuration")
    _require(bool(predictions["draft"]), "No actual AWQ draft was observed")
    return rows, predictions, baseline


def assemble(home, shards, out, *, runtime_sha256, manifest_sha256):
    """Copy every original receipt beside the reconstructed comparison inputs."""
    from . import dev_matrix as matrix

    _require(not out.exists() and not out.is_symlink(), "AWQ output already exists")
    _, cases = _roster(home)
    rows, predictions, baseline = _assemble_verified(cases, shards, runtime_sha256=runtime_sha256,
                                                      manifest_sha256=manifest_sha256)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as temporary:
        prepared = Path(temporary) / "comparison"
        prepared.mkdir()
        files = _write_rows(prepared, rows, predictions)
        shard_pins = {}
        for part, (source, pin) in shards.items():
            folder = prepared / str(part)
            folder.mkdir()
            receipt = matrix.object_at(source, "shard.json", pin)
            for name, digest in {"shard.json": pin, **receipt["files"]}.items():
                (folder / name).write_bytes(matrix.read(source, name, digest))
            shard_pins[str(part)] = pin
        value = dict(schema=COLLECTION, runtime_sha256=runtime_sha256, manifest_sha256=manifest_sha256,
                     dispatch_sha256=DISPATCH_SHA, cohort_sha256=SCORING_SHA, precision="awq", arm="C2",
                     simulation=False, model_revision=stage.GPU_REVISION, p18=baseline,
                     files=files, shards=shard_pins, cases=len(rows), acceptance_evidence=False)
        stage.record(prepared / "collection.json", value)
        checksum = stage.sha256(prepared / "collection.json")
        verify_collection(prepared, checksum, home=home, runtime_sha256=runtime_sha256, manifest_sha256=manifest_sha256)
        prepared.rename(out)
    return checksum



def verify_collection(folder, collection_sha256, *, home, runtime_sha256, manifest_sha256):
    """Return the collection and observations after checking all original source shards."""
    from . import dev_matrix as matrix

    _, cases = _roster(home)
    doc = matrix.object_at(folder, "collection.json", collection_sha256)
    _require(doc["schema"] == COLLECTION and doc["runtime_sha256"] == runtime_sha256
             and doc["manifest_sha256"] == manifest_sha256 and doc["simulation"] is False
             and doc["dispatch_sha256"] == DISPATCH_SHA and doc["cohort_sha256"] == SCORING_SHA
             and doc["model_revision"] == stage.GPU_REVISION and doc["precision"] == "awq"
             and doc["arm"] == "C2" and doc["cases"] == len(cases), "AWQ collection scope differs")
    _require(set(doc["shards"]) == {str(part) for part in PARTS}, "Incomplete AWQ source shard pins")
    shards = {part: (folder / str(part), doc["shards"][str(part)]) for part in PARTS}
    rows, predictions, baseline = _assemble_verified(cases, shards, runtime_sha256=runtime_sha256,
                                                      manifest_sha256=manifest_sha256)
    projected, emitted, files = _checked_rows(folder, doc["files"], cases, runtime_sha256)
    _require(projected == rows and emitted == predictions and doc["p18"] == baseline
             and doc["files"].keys() == files, "AWQ merged observations differ from the worker shards")
    return doc, projected


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = parser.add_subparsers(dest="command", required=True)
    for name in ("offline", "live", "assemble"):
        cmd = actions.add_parser(name, allow_abbrev=False)
        cmd.add_argument("--out", type=Path, required=True)
        cmd.add_argument("--home", type=Path, required=True)
        cmd.add_argument("--manifest-sha256", required=True)
        if name in ("offline", "live"):
            cmd.add_argument("--package", type=Path, required=True)
            cmd.add_argument("--part", choices=PARTS, type=int, required=True)
        if name in ("assemble", "live"):
            cmd.add_argument("--runtime-sha256", required=True)
        if name == "live":
            for path in ("lock", "linux-requirements", "runtime-binding", "retention", "p18-results"):
                cmd.add_argument("--" + path, type=Path, required=True)
            for value in ("lock-sha256", "retention-sha256", "credits-left"):
                cmd.add_argument("--" + value, required=True)
        if name == "assemble":
            cmd.add_argument("--shard", nargs=3, action="append", metavar=("PART", "DIR", "SHA256"), required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "assemble":
            shards = {int(part): (Path(folder), pin) for part, folder, pin in args.shard}
            _require(len(shards) == len(args.shard) == len(PARTS), "Exactly eight distinct source shards are required")
            digest = assemble(args.home, shards, args.out, runtime_sha256=args.runtime_sha256,
                              manifest_sha256=args.manifest_sha256)
        else:
            digest = collect(args)
        print(digest)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()