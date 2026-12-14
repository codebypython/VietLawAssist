"""Compare three Modal L4 idle windows using a fixed private AWQ workload."""
from __future__ import annotations

import argparse
import asyncio
from decimal import Decimal
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
from statistics import median
import time
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, TypeAdapter, model_validator

from . import modal_stage as stage, stage_load as load, stage_observer as observe
from .comparison_contract import Contract, SHA

WINDOWS = load.IDLE_WINDOWS
# Both sides of each configured threshold, with a margin for control-plane and
# network jitter. The first request starts as soon as the function is idle.
GAPS = (0, 4, 16, 25, 55, 65, 95, 108, 132)
SYSTEM = "Bạn hỗ trợ học Pháp luật đại cương. Trả lời ngắn bằng tiếng Việt, tối đa hai câu."
PROMPTS = tuple(query for _, query in stage.CASES) + (stage.CASES[0][1],)
GENERATION = dict(max_tokens=192, temperature=0.05, frequency_penalty=0.15, include_finish_reason=True)
COLD_LIMIT_MS = 90_000
MEDIAN_LIMIT_MS = 30_000
POLL_RESERVE = 45
# Reserve for a worst-case startup/generation, every planned gap and final idle observation.
MIN_SECONDS = sum(GAPS) + len(GAPS) * load.MAX_SECONDS + max(WINDOWS) + POLL_RESERVE
MAX_CAPTURE_BYTES = 256_000
PIN = TypeAdapter(SHA)


def payload(prompt):
    return {"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
            **GENERATION}


def workload_sha256():
    packed = {"gaps_seconds": GAPS, "requests": [payload(query) for query in PROMPTS]}
    return sha256(json.dumps(packed, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class Sample(Contract):
    request_id: load.RequestId
    started_ms: load.EpochMs
    ended_ms: load.EpochMs
    elapsed_ms: Annotated[int, Field(gt=0, le=load.MAX_SECONDS * 1000 + 2_000)]
    finish: Literal["stop", "length", "incomplete", "timeout", "failed"]

    @model_validator(mode="after")
    def check_clock(self):
        if self.ended_ms <= self.started_ms or abs(self.ended_ms - self.started_ms - self.elapsed_ms) > 1000:
            raise ValueError("Unstable request clock")
        return self


class Trial(Contract):
    schema_id: Literal["vietlaw-stage-retention-v1"] = Field(alias="schema")
    window: Literal[10, 60, 120]
    app_id: load.AppId
    manifest_sha256: SHA
    stage_lock_sha256: SHA
    workload_sha256: SHA
    runner_sha256: SHA
    observer_sha256: SHA
    model_revision: Literal[stage.GPU_REVISION]
    samples: Annotated[list[Sample], Field(max_length=len(GAPS))]
    admissions: Annotated[list[load.Admission], Field(max_length=len(GAPS))]
    boots: Annotated[list[load.Boot], Field(max_length=len(GAPS))]


def index(items, key, label):
    indexed = {getattr(item, key): item for item in items}
    if len(indexed) != len(items):
        raise ValueError("Duplicate " + label)
    return indexed


def analyze(trial: Trial):
    rows = trial.samples
    if len(rows) != len(GAPS):
        raise ValueError("Missing request in the fixed schedule")
    for previous, sample, gap in zip(rows, rows[1:], GAPS[1:]):
        if not gap * 1000 - 250 <= sample.started_ms - previous.ended_ms <= gap * 1000 + 2_000:
            raise ValueError("Request did not follow the fixed schedule")
    by_request = index(rows, "request_id", "request")
    admissions = index(trial.admissions, "request_id", "admission")
    boots = index(trial.boots, "process_id", "worker process")
    observed_processes = {admission.process_id for admission in admissions.values()}
    if admissions.keys() - by_request.keys() or observed_processes - boots.keys():
        raise ValueError("Unexpected worker admission")
    if all(row.finish == "stop" for row in rows) and observed_processes != boots.keys():
        raise ValueError("Worker journal includes a boot unrelated to the fixed workload")
    ordered = sorted(boots.values(), key=lambda b: b.task_started_ms)
    if (not ordered or ordered[0].task_started_ms < rows[0].started_ms - 250
            or ordered[-1].task_started_ms > rows[-1].ended_ms + 250
            or any(b.stopped_ms is None for b in ordered)
            or any(a.stopped_ms > b.task_started_ms + 250 for a, b in zip(ordered, ordered[1:]))
            or len({b.task_id for b in ordered}) != len(ordered)):
        raise ValueError("Invalid or incomplete worker timeline")

    seen = set()
    observations = []
    cold = []
    for sample in rows:
        adm = admissions.get(sample.request_id)
        if adm is None:
            if sample.finish == "stop":
                raise ValueError("A completed request lacks a worker admission")
            observations.append("unobserved")
            continue
        boot = boots[adm.process_id]
        if not (sample.started_ms - 250 <= adm.admitted_ms <= sample.ended_ms + 250
                and boot.ready_ms <= adm.admitted_ms < boot.stopped_ms):
            raise ValueError("Worker admission outside its request or process lifetime")
        if boot.process_id not in seen:
            if boot.task_started_ms < sample.started_ms - 250:
                raise ValueError("Unattributed worker start precedes its first admission")
            seen.add(boot.process_id)
            cold.append(sample.elapsed_ms)
            observations.append("cold")
        else:
            observations.append("reused")

    completed = [row.elapsed_ms for row in rows if row.finish == "stop"]
    p50 = median(completed) if completed else None
    cold_max = max(cold) if cold else None
    eligible = (len(completed) == len(rows) and p50 <= MEDIAN_LIMIT_MS
                and cold_max is not None and cold_max <= COLD_LIMIT_MS)
    return {
        "app_id": trial.app_id, "sample_count": len(rows), "completed": len(completed),
        "reuse_count": observations.count("reused"), "cold_count": len(cold),
        "worker_lifecycle_ms": sum(b.stopped_ms - b.task_started_ms for b in ordered),
        "p50_ms": p50, "cold_max_ms": cold_max, "eligible": eligible,
        "per_gap": [{"gap_seconds": gap, "worker": label, "elapsed_ms": row.elapsed_ms, "finish": row.finish}
                    for gap, label, row in zip(GAPS, observations, rows)],
    }


def compare(trials):
    if len(trials) != len(WINDOWS) or set(trial.window for trial in trials) != set(WINDOWS):
        raise ValueError("Provide exactly one trial for each of 10, 60 and 120 seconds")
    if len({trial.app_id for trial in trials}) != len(WINDOWS):
        raise ValueError("Each arm requires a distinct attached app")
    fields = ("manifest_sha256", "stage_lock_sha256", "workload_sha256", "runner_sha256", "observer_sha256",
              "model_revision")
    identity = {field: getattr(trials[0], field) for field in fields}
    if (identity["workload_sha256"] != workload_sha256()
            or any(any(getattr(trial, field) != identity[field] for field in fields) for trial in trials)):
        raise ValueError("Trial identity differs across windows")
    arms = {trial.window: analyze(trial) for trial in trials}
    candidates = [
        (row["worker_lifecycle_ms"], row["p50_ms"], window)
        for window, row in arms.items() if row["eligible"]
    ]
    return {**identity, "schema": "vietlaw-stage-retention-selection-v1", "accelerator": "L4",
            "acceptance_evidence": False, "recommended_window_seconds": min(candidates)[2] if candidates else None,
            "arms": arms}


async def request_model(worker, request_id, prompt):
    request = {**payload(prompt), "stage_load_request_id": request_id}
    saw_text = False
    finish = None
    async for piece in worker.generate.remote_gen.aio(request):
        if finish is not None:
            return "incomplete"
        if isinstance(piece, str):
            saw_text |= bool(piece.strip())
        elif isinstance(piece, dict) and piece.get("finish_reason") in ("stop", "length"):
            finish = piece["finish_reason"]
        else:
            return "incomplete"
    return finish if saw_text and finish else "incomplete"


async def measure(worker, volume, nonce, expires):
    from modal.exception import Error

    async def idle():
        await asyncio.wait_for(observe.await_idle(worker), max(0, expires - time.time()))

    await idle()
    samples = []
    for gap, query in zip(GAPS, PROMPTS):
        if expires - time.time() < gap + load.MAX_SECONDS + POLL_RESERVE:
            raise TimeoutError("Lease cannot cover another inference and teardown")
        await asyncio.sleep(gap)
        request_id = str(uuid4())
        sent = observe.now_ms()
        clock = time.monotonic_ns()
        try:
            finish = await asyncio.wait_for(request_model(worker, request_id, query), load.MAX_SECONDS)
        except TimeoutError:
            finish = "timeout"
        except (RuntimeError, Error):
            finish = "failed"
        duration = max(1, (time.monotonic_ns() - clock) // 1_000_000)
        samples.append(Sample(request_id=request_id, started_ms=sent, ended_ms=max(sent + 1, observe.now_ms()),
                              elapsed_ms=duration, finish=finish))
    await idle()
    # Observe a clean natural scale-down before app.stop. The worker commits its
    # journal in the exit hook and that RPC may take a moment to become visible.
    while time.time() < expires:
        boots, admissions = await asyncio.wait_for(
            observe.read_worker(volume, nonce, samples), max(0, expires - time.time()),
        )
        if boots and max(boot.stopped_ms for boot in boots) >= samples[-1].ended_ms - 250:
            return samples, boots, admissions
        await asyncio.sleep(1)
    raise TimeoutError("No completed worker journal after the final request")


def run_trial(args):
    from . import stage_close
    PIN.validate_python(args.observer_sha256)
    observer_path = Path(observe.__file__)
    if stage.sha256(observer_path) != args.observer_sha256:
        raise ValueError("Observer SHA-256 mismatch")
    _, lock = stage.contracts(args.package, args.sha256, args.lock, args.lock_sha256, args.linux_requirements)
    if (os.environ.get("MODAL_PROFILE"), os.environ.get("MODAL_ENVIRONMENT")) != (stage.WORKSPACE, stage.ENVIRONMENT):
        raise ValueError("Use the dedicated staging profile and environment")
    if args.out.exists() or args.out.is_symlink() or args.window not in WINDOWS:
        raise ValueError("Use a new output directory and a supported idle window")
    if version("modal") != "1.7.0":
        raise ValueError("The retention experiment uses the pinned Modal SDK 1.7.0")
    import modal
    workspace = modal.Workspace.from_context()
    workspace.hydrate()
    if workspace.name != lock["workspace"]:
        raise ValueError("Authenticated workspace differs from the staging lock")
    metered = Decimal(str(workspace.billing.summary().metered_cost))
    lease = stage.lease_seconds(metered, args.credits_left)
    if lease <= MIN_SECONDS + stage_close.RESERVE_SECONDS:
        raise ValueError("Available lease cannot cover the fixed workload")
    volume = modal.Volume.from_name(lock["volume"], environment_name=stage.ENVIRONMENT, create_if_missing=False)
    volume.hydrate()
    if volume.object_id != lock["volume_id"]:
        raise ValueError("Authenticated staging Volume differs from the lock")

    nonce = uuid4().hex[:12]
    opened = observe.now_ms()
    expires = int(time.time()) + lease
    work_end = expires - stage_close.RESERVE_SECONDS
    app = modal.App("vietlaw-v3-retention-" + nonce, include_source=False)
    cls = observe.register(app, modal, volume, lock, work_end, nonce, scaledown_seconds=args.window)
    args.out.mkdir(parents=True, exist_ok=False)
    app_id = None
    current = metered
    try:
        with app.run(detach=False, interactive=False, environment_name=stage.ENVIRONMENT):
            app_id = app.app_id
            try:
                current = Decimal(str(workspace.billing.summary().metered_cost))
                balance = Decimal(str(args.credits_left)) - max(Decimal(0), current - metered)
                remaining = expires - time.time()
                if not MIN_SECONDS + stage_close.RESERVE_SECONDS < remaining <= stage.lease_seconds(current, balance):
                    raise ValueError("Remaining lease cannot cover the experiment within current billing")
                stage.record(args.out / "reservation.json", {"app_id": app_id, "window_seconds": args.window,
                             "nonce": nonce, "expires": expires, "metered_at_open": str(current),
                             "credits_at_open": str(args.credits_left), "workspace": stage.WORKSPACE,
                             "environment": stage.ENVIRONMENT})
                samples, boots, admissions = asyncio.run(measure(cls(), volume, nonce, work_end))
                result = Trial(schema="vietlaw-stage-retention-v1", window=args.window, app_id=app_id,
                               manifest_sha256=args.sha256, stage_lock_sha256=args.lock_sha256,
                               workload_sha256=workload_sha256(), runner_sha256=stage.sha256(Path(__file__)),
                               observer_sha256=args.observer_sha256, model_revision=stage.GPU_REVISION,
                               samples=samples, boots=boots, admissions=admissions)
                analyze(result)
                stage.record(args.out / "trial.json", result.model_dump(by_alias=True))
            finally:
                stage_close.finish(app, workspace, args.out, True, expires, opened, current)
    finally:
        if app_id is None:
            stage_close.finish(app, workspace, args.out, False, expires, opened, current)
    return result


def load_capture(path, pin):
    PIN.validate_python(pin)
    with path.open("rb") as stream:
        raw = stream.read(MAX_CAPTURE_BYTES + 1)
    if len(raw) > MAX_CAPTURE_BYTES or sha256(raw).hexdigest() != pin:
        raise ValueError(f"Capture SHA-256 mismatch for {path.name}")
    return raw


def selected_window(path, pin, manifest_sha256, stage_lock_sha256, observer_sha256):
    """Bind a retention selection to the staging bytes and current observer."""
    report = json.loads(load_capture(path, pin))
    expected = {
        "schema": "vietlaw-stage-retention-selection-v1", "accelerator": "L4",
        "manifest_sha256": manifest_sha256, "stage_lock_sha256": stage_lock_sha256,
        "observer_sha256": observer_sha256, "model_revision": stage.GPU_REVISION,
        "workload_sha256": workload_sha256(),
    }
    if not isinstance(report, dict) or any(report.get(name) != value for name, value in expected.items()):
        raise ValueError("Retention result differs from the current staging lock or observer")
    window = report.get("recommended_window_seconds")
    if type(window) is not int or window not in WINDOWS:
        raise ValueError("Retention sweep has no eligible idle window")
    required = {str(window) for window in WINDOWS}
    inputs = report.get("input_sha256s")
    arms = report.get("arms")
    if (not isinstance(inputs, dict) or inputs.keys() != required
            or not isinstance(arms, dict) or arms.keys() != required):
        raise ValueError("Retention sweep must pin all three windows")
    if any(not isinstance(row, dict) or set(row) != {"trial", "teardown"} for row in inputs.values()):
        raise ValueError("Retention sweep must pin every trial and teardown")
    for row in inputs.values():
        PIN.validate_python(row["trial"])
        PIN.validate_python(row["teardown"])
    arm = arms[str(window)]
    if not isinstance(arm, dict) or arm.get("eligible") is not True:
        raise ValueError("Retention choice is ineligible")
    return window


def read_trial(folder, trial_pin, teardown_pin):
    raw = load_capture(folder / "trial.json", trial_pin)
    trial = Trial.model_validate_json(raw)
    teardown = json.loads(load_capture(folder / "teardown.json", teardown_pin))
    from . import stage_close
    observed = [t for s in trial.samples for t in (s.started_ms, s.ended_ms)]
    observed += [t for b in trial.boots for t in (b.task_started_ms, b.stopped_ms) if t is not None]
    if not observed:
        raise ValueError("Missing retention observations")
    stage_close.validate(teardown, trial.app_id, min(observed), max(observed))
    return trial


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = cli.add_subparsers(dest="action", required=True)
    run = actions.add_parser("live", allow_abbrev=False)
    for option in ("package", "lock", "linux-requirements", "out"):
        run.add_argument("--" + option, type=Path, required=True)
    for option in ("sha256", "lock-sha256", "observer-sha256", "credits-left"):
        run.add_argument("--" + option, required=True)
    run.add_argument("--window", type=int, choices=WINDOWS, required=True)
    select = actions.add_parser("select", allow_abbrev=False)
    select.add_argument("--trial", nargs=3, action="append", required=True,
                        metavar=("DIRECTORY", "TRIAL_SHA256", "TEARDOWN_SHA256"))
    select.add_argument("--out", type=Path, required=True)
    args = cli.parse_args(argv)
    try:
        if args.action == "live":
            run_trial(args)
            for name in ("trial.json", "teardown.json"):
                print(name, stage.sha256(args.out / name))
        else:
            trials = [read_trial(Path(folder), capture, teardown) for folder, capture, teardown in args.trial]
            report = compare(trials)
            report["input_sha256s"] = {trial.window: {"trial": pins[1], "teardown": pins[2]}
                                        for trial, pins in zip(trials, args.trial)}
            stage.record(args.out, report)
            print(stage.sha256(args.out))
            return 0 if report["recommended_window_seconds"] is not None else 3
    except (OSError, ValueError) as exc:
        cli.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
