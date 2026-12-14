"""Schedule private staging load and verify independent Portal and worker captures."""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
import hashlib
import json
from pathlib import Path
from statistics import median
import time
from typing import Annotated, Awaitable, Callable, Literal
from uuid import uuid4

from pydantic import Field, model_validator

from . import modal_stage as stage
from .comparison_contract import Contract, LoadSample, RequestSample, SHA

EpochMs = Annotated[int, Field(gt=0)]
RequestId = Annotated[str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")]
ProcessId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
AppId = Annotated[str, Field(pattern=r"^ap-[A-Za-z0-9]{10,64}$")]
TaskId = Annotated[str, Field(pattern=r"^ta-[A-Za-z0-9]{10,64}$")]
Phase = Literal["cold", "warm", "load"]
PAIRS = 20
WAVES = 5
ACCOUNTS = 10
SCHEDULING_SPREAD_MS = 1000
MAX_SECONDS = 150
IDLE_WINDOWS = (10, 60, 120)
IdleWindow = Literal[10, 60, 120]
Part = Literal["pairs-1", "pairs-2", "pairs-3", "pairs-4", "pairs-5", "load"]
PARTS = ("pairs-1", "pairs-2", "pairs-3", "pairs-4", "pairs-5", "load")
_PAIRS_PER_PART = 4


def part_slots(part):
    if part is None:
        return range(1, PAIRS + 1), range(1, WAVES + 1)
    if part not in PARTS:
        raise ValueError("Unknown staging load part")
    if part == "load":
        return range(0), range(1, WAVES + 1)
    start = 1 + PARTS.index(part) * _PAIRS_PER_PART
    return range(start, start + _PAIRS_PER_PART), range(0)


class Capture(Contract):
    workspace: Literal["vietlawassist-research"]
    environment: Literal["vla-v3-staging"]
    app_id: AppId
    runtime_sha256: SHA
    stage_lock_sha256: SHA
    simulated: Annotated[bool, Field(strict=True)]

    @model_validator(mode="after")
    def require_live(self):
        if self.simulated:
            raise ValueError("Simulated captures cannot verify load")
        return self


class Request(Contract):
    request_id: RequestId
    phase: Phase
    number: Annotated[int, Field(ge=1, le=PAIRS)]
    account_digest: SHA


class Result(Contract):
    status_code: Annotated[int, Field(ge=100, le=599)] | None
    timed_out: bool
    final_received: bool
    persisted: bool
    model_attempted: bool
    model_revision: str | None
    adapter_id: str | None


class Sample(Request, Result):
    started_ms: EpochMs
    ended_ms: EpochMs

    @model_validator(mode="after")
    def verify_times(self):
        if self.ended_ms <= self.started_ms:
            raise ValueError("Request durations must be positive")
        return self


class PortalCapture(Capture):
    schema_id: Literal["vietlaw-stage-portal-load-v1"]
    accounts: Annotated[list[SHA], Field(min_length=ACCOUNTS, max_length=ACCOUNTS)]
    samples: Annotated[list[Sample], Field(min_length=90, max_length=90)]


class Boot(Contract):
    task_id: TaskId
    process_id: ProcessId
    task_started_ms: EpochMs
    started_ms: EpochMs
    ready_ms: EpochMs
    stopped_ms: EpochMs | None

    @model_validator(mode="after")
    def verify_times(self):
        if (not self.task_started_ms <= self.started_ms < self.ready_ms
                or (self.stopped_ms and self.stopped_ms <= self.ready_ms)):
            raise ValueError("Invalid vLLM lifecycle window")
        return self


class Admission(Contract):
    request_id: RequestId
    process_id: ProcessId
    admitted_ms: EpochMs


class WorkerCapture(Capture):
    schema_id: Literal["vietlaw-stage-worker-load-v1"]
    accelerator: Literal["L4"]
    model_revision: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    adapter_id: str | None
    boots: Annotated[list[Boot], Field(min_length=PAIRS, max_length=90)]
    admissions: Annotated[list[Admission], Field(max_length=90)]


class ShardCapture(Capture):
    part: Part
    scaledown_seconds: IdleWindow
    manifest_sha256: SHA
    observer_sha256: SHA
    retention_sha256: SHA


class PortalShard(PortalCapture, ShardCapture):
    schema_id: Literal["vietlaw-stage-portal-load-shard-v1"]
    samples: Annotated[list[Sample], Field(min_length=_PAIRS_PER_PART * 2, max_length=WAVES * ACCOUNTS)]


class WorkerShard(WorkerCapture, ShardCapture):
    schema_id: Literal["vietlaw-stage-worker-load-shard-v1"]
    boots: Annotated[list[Boot], Field(max_length=90)]


def _read(path: Path, digest: str, schema):
    with path.open("rb") as stream:
        raw = stream.read(512_001)
    if len(raw) > 512_000 or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"Wrong pinned SHA-256 for {path.name}")

    def unique_json(keys):
        result = dict(keys)
        if len(result) != len(keys):
            raise ValueError("Duplicate capture property")
        return result

    parsed = json.loads(raw, object_pairs_hook=unique_json)
    if schema is dict:
        if not isinstance(parsed, dict):
            raise ValueError(f"Expected an object in {path.name}")
        return parsed
    return schema.model_validate(parsed)


def read_shard(folder, app_id, portal_pin, worker_pin, reservation_pin, teardown_pin):
    portal = _read(folder / "portal.json", portal_pin, PortalShard)
    worker = _read(folder / "worker.json", worker_pin, WorkerShard)
    reservation = _read(folder / "reservation.json", reservation_pin, dict)
    teardown = _read(folder / "teardown.json", teardown_pin, dict)
    if (portal.app_id != app_id or worker.app_id != app_id
            or any(reservation.get(name) != getattr(portal, name)
                   for name in ShardCapture.model_fields if name != "simulated")):
        raise ValueError("Attached app reservation differs from its pinned captures")
    opened, expires, ended = reservation.get("opened_ms"), reservation.get("expires"), teardown.get("stopped_ms")
    if (type(opened) is not int or type(expires) is not int or type(ended) is not int or opened <= 0
            or not 0 < expires * 1000 - opened <= stage.MAX_LEASE_SECONDS * 1000):
        raise ValueError("Invalid lease boundary in the attached app receipts")
    observations = ([row.started_ms for row in portal.samples] + [row.ended_ms for row in portal.samples]
                    + [row.task_started_ms for row in worker.boots]
                    + [row.stopped_ms for row in worker.boots if row.stopped_ms is not None])
    if min(observations) < opened - 1000 or max(observations) > expires * 1000 + 1000:
        raise ValueError("Capture events are outside the recorded lease")
    from . import stage_close
    stage_close.validate(teardown, app_id, min(observations), max(observations))
    if any(reservation.get(key) != teardown[key] for key in ("opened_ms", "expires", "metered_at_open")):
        raise ValueError("Staging teardown differs from the reservation")
    return portal, worker, opened, ended


def _status(row: Sample, admission: Admission | None, worker: WorkerCapture):
    if row.status_code == 429:
        return "rate_limited"
    if row.timed_out or row.status_code in (408, 504) or row.ended_ms - row.started_ms > MAX_SECONDS * 1000:
        return "timeout"
    if (row.status_code == 200 and row.final_received and row.persisted and row.model_attempted
            and admission is not None and row.model_revision == worker.model_revision
            and row.adapter_id == worker.adapter_id):
        return "completed"
    return "error"


def _unique(rows, key):
    by_key = {getattr(row, key): row for row in rows}
    if len(by_key) != len(rows):
        raise ValueError(f"Duplicate {key}")
    return by_key


def _correlate(portal, worker, *, runtime_sha256, stage_lock_sha256, app_id, model_revision, adapter_id, part=None):
    identity = (runtime_sha256, stage_lock_sha256, app_id)
    for capture in (portal, worker):
        if (capture.runtime_sha256, capture.stage_lock_sha256, capture.app_id) != identity:
            raise ValueError("Capture did not bind to the independently pinned private run")
    if (worker.model_revision, worker.adapter_id) != (model_revision, adapter_id):
        raise ValueError("Capture did not bind to the independently pinned worker")

    by_id = _unique(portal.samples, "request_id")
    boots = _unique(worker.boots, "process_id")
    admissions = _unique(worker.admissions, "request_id")
    if set(admissions) - set(by_id):
        raise ValueError("Admissions contain unknown request IDs")
    accounts = set(portal.accounts)
    if len(accounts) != ACCOUNTS or {row.account_digest for row in portal.samples} - accounts:
        raise ValueError("Expected ten distinct synthetic accounts")
    pairs, waves = part_slots(part)
    expected = Counter({(phase, number): 1 for phase in ("cold", "warm") for number in pairs})
    expected.update({("load", number): ACCOUNTS for number in waves})
    if Counter((row.phase, row.number) for row in portal.samples) != expected:
        raise ValueError("Unexpected or incomplete sampling schedule")
    for request_id, admission in admissions.items():
        row = by_id[request_id]
        boot = boots.get(admission.process_id)
        if (boot is None or not row.started_ms <= admission.admitted_ms <= row.ended_ms
                or boot.ready_ms > admission.admitted_ms
                or (boot.stopped_ms is not None and boot.stopped_ms <= admission.admitted_ms)):
            raise ValueError("Admission did not occur within the request and ready worker windows")

    cold, warm, load = [], [], []
    used_tasks = set()
    previous_end = 0
    previous_boot = None

    def normalized(row, schema):
        values = dict(request_id=row.request_id, status=_status(row, admissions.get(row.request_id), worker),
                      seconds=(row.ended_ms - row.started_ms) / 1000)
        if schema is LoadSample:
            values.update(wave=row.number, account_digest=row.account_digest)
        return schema(**values).model_dump()

    for number in pairs:
        cold_rows = [row for row in portal.samples if (row.phase, row.number) == ("cold", number)]
        warm_rows = [row for row in portal.samples if (row.phase, row.number) == ("warm", number)]
        if len(cold_rows) != 1 or len(warm_rows) != 1:
            raise ValueError("Expected one ordered cold/warm pair in every slot")
        first, second = cold_rows[0], warm_rows[0]
        first_seen, second_seen = admissions.get(first.request_id), admissions.get(second.request_id)
        if (first_seen is None or second_seen is None or first_seen.process_id != second_seen.process_id
                or first.account_digest != second.account_digest):
            raise ValueError("Cold/warm pair requires observations on the same worker and account")
        boot = boots[first_seen.process_id]
        if (first.started_ms < previous_end or second.started_ms < first.ended_ms
                or not first.started_ms <= boot.task_started_ms <= boot.started_ms
                or boot.task_id in used_tasks
                or (previous_boot is not None and (previous_boot.stopped_ms is None
                                                   or previous_boot.stopped_ms > first.started_ms))):
            raise ValueError("Cold request did not start a fresh Modal task and vLLM process")
        used_tasks.add(boot.task_id)
        previous_boot = boot
        previous_end = second.ended_ms
        cold.append(normalized(first, RequestSample))
        warm.append(normalized(second, RequestSample))

    overlapped = True
    for wave in waves:
        rows = [row for row in portal.samples if (row.phase, row.number) == ("load", wave)]
        if len(rows) != ACCOUNTS or {row.account_digest for row in rows} != set(portal.accounts):
            raise ValueError("Every load wave must involve exactly the same ten accounts")
        starts = [row.started_ms for row in rows]
        if min(starts) < previous_end:
            raise ValueError("The load waves interleaved")
        overlapped &= (max(starts) - min(starts) <= SCHEDULING_SPREAD_MS
                       and max(starts) < min(row.ended_ms for row in rows))
        previous_end = max(row.ended_ms for row in rows)
        load.extend(normalized(row, LoadSample) for row in rows)
    return cold, warm, load, overlapped


def _summarize(cold, warm, load, overlapped):
    singles = cold + warm
    cold_max = max(row["seconds"] for row in cold)
    warm_p50 = median(row["seconds"] for row in warm)
    single_p50 = median(row["seconds"] for row in singles)
    statuses = Counter(row["status"] for row in load)
    return {
        "cold": cold, "warm": warm, "load": load,
        "metrics": {"cold_max_seconds": cold_max, "warm_median_seconds": warm_p50,
                    "single_median_seconds": single_p50, "load_statuses": dict(statuses),
                    "completed_ratio": statuses["completed"] / len(load), "waves_overlapped": overlapped},
        "latency_pass": (all(row["status"] == "completed" for row in singles)
                         and cold_max <= 90 and warm_p50 <= 30 and single_p50 <= 30),
        "load_pass": overlapped and statuses["completed"] * 100 >= 99 * len(load),
    }


def verify(portal: PortalCapture, worker: WorkerCapture, *, runtime_sha256: str, stage_lock_sha256: str,
           app_id: str, model_revision: str, adapter_id: str | None) -> dict:
    identity = dict(runtime_sha256=runtime_sha256, stage_lock_sha256=stage_lock_sha256, app_id=app_id)
    normalized = _correlate(portal, worker, **identity, model_revision=model_revision, adapter_id=adapter_id)
    return {"schema": "vietlaw-stage-load-report-v1", **identity, **_summarize(*normalized)}


def verify_shards(shards, *, app_ids, runtime_sha256, stage_lock_sha256, model_revision, adapter_id,
                  scaledown_seconds, manifest_sha256, observer_sha256, retention_sha256):
    if set(app_ids) != set(PARTS) or len(set(app_ids.values())) != len(PARTS):
        raise ValueError("Every load part needs its independently pinned attached app")
    by_part = _unique([portal for portal, _ in shards], "part")
    if set(by_part) != set(PARTS):
        raise ValueError("Exactly one capture of each load part is required")
    workers = {portal.part: worker for portal, worker in shards}
    shared = dict(scaledown_seconds=scaledown_seconds, manifest_sha256=manifest_sha256,
                  observer_sha256=observer_sha256, retention_sha256=retention_sha256)
    cold, warm, loads, overlapped = [], [], [], True
    previous_end = 0
    seen_requests, seen_processes, seen_tasks = set(), set(), set()
    for part in PARTS:
        portal, worker = by_part[part], workers[part]
        if any(capture.part != part or any(getattr(capture, name) != value for name, value in shared.items())
               for capture in (portal, worker)):
            raise ValueError("Part and retention metadata differ from the pinned staging load")
        if (any(boot.stopped_ms is None for boot in worker.boots)
                or min(row.started_ms for row in portal.samples) < previous_end
                or any(boot.task_started_ms < previous_end for boot in worker.boots)):
            raise ValueError("Staging load parts must have complete and sequential worker lifecycles")
        previous_end = max([row.ended_ms for row in portal.samples] + [boot.stopped_ms for boot in worker.boots])
        requests = {row.request_id for row in portal.samples}
        processes = {boot.process_id for boot in worker.boots}
        tasks = {boot.task_id for boot in worker.boots}
        if seen_requests & requests or seen_processes & processes or seen_tasks & tasks:
            raise ValueError("Request or worker identity was reused across attached apps")
        seen_requests.update(requests)
        seen_processes.update(processes)
        seen_tasks.update(tasks)
        part_cold, part_warm, part_load, part_overlapped = _correlate(
            portal, worker, runtime_sha256=runtime_sha256, stage_lock_sha256=stage_lock_sha256,
            app_id=app_ids[part], model_revision=model_revision, adapter_id=adapter_id, part=part,
        )
        cold.extend(part_cold)
        warm.extend(part_warm)
        loads.extend(part_load)
        overlapped &= part_overlapped
    return {"schema": "vietlaw-stage-load-shards-report-v1", "app_ids": app_ids,
            "runtime_sha256": runtime_sha256, "stage_lock_sha256": stage_lock_sha256,
            **shared, **_summarize(cold, warm, loads, overlapped)}


async def collect(accounts: list[str], *, expires_at: float,
                  wait_idle: Callable[[], Awaitable[None]],
                  execute: Callable[[Request], Awaitable[Result]], part: Part | None = None) -> list[Sample]:
    """Drive a reserved private Portal through authenticated, observer-instrumented callbacks."""
    if not time.time() < expires_at <= time.time() + stage.MAX_LEASE_SECONDS:
        raise ValueError("Expected a bounded private stage reservation")
    if len(accounts) != ACCOUNTS or len(set(accounts)) != ACCOUNTS:
        raise ValueError("Expected ten isolated synthetic accounts")
    # Validate all account digests before making an RPC.
    for digest in accounts:
        Request(request_id="00000000-0000-4000-8000-000000000000", phase="load", number=1, account_digest=digest)

    def remaining():
        left = expires_at - time.time()
        if left <= 0:
            raise TimeoutError("Private stage reservation expired")
        return left

    async def send(phase: Phase, number: int, account: str, barrier: asyncio.Event | None = None):
        request = Request(request_id=str(uuid4()), phase=phase, number=number, account_digest=account)
        if barrier is not None:
            await barrier.wait()
        started = time.time_ns() // 1_000_000
        try:
            result = await asyncio.wait_for(execute(request), min(remaining(), MAX_SECONDS))
        except TimeoutError:
            result = Result(status_code=None, timed_out=True, final_received=False, persisted=False,
                            model_attempted=False, model_revision=None, adapter_id=None)
        ended = time.time_ns() // 1_000_000
        return Sample(**request.model_dump(), **result.model_dump(), started_ms=started, ended_ms=max(ended, started + 1))

    pairs, waves = part_slots(part)
    samples = []
    for number in pairs:
        await asyncio.wait_for(wait_idle(), remaining())
        account = accounts[(number - 1) % ACCOUNTS]
        samples.append(await send("cold", number, account))
        samples.append(await send("warm", number, account))
    for wave in waves:
        remaining()
        barrier = asyncio.Event()
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(send("load", wave, account, barrier)) for account in accounts]
            barrier.set()
        samples.extend(task.result() for task in tasks)
    return samples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("runtime-sha256", "stage-lock-sha256", "model-revision"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--adapter-id")
    for name in ("portal", "worker", "retention", "runtime-binding", "package", "lock", "linux-requirements"):
        parser.add_argument("--" + name, type=Path)
    for name in ("portal-sha256", "worker-sha256", "app-id", "manifest-sha256", "observer-sha256", "retention-sha256"):
        parser.add_argument("--" + name)
    parser.add_argument("--part", nargs=6, action="append", metavar=(
        "FOLDER", "APP_ID", "PORTAL_SHA", "WORKER_SHA", "RESERVATION_SHA", "TEARDOWN_SHA",
    ))
    args = parser.parse_args()
    legacy = (args.portal, args.worker, args.portal_sha256, args.worker_sha256, args.app_id)
    shard_only = (args.retention, args.manifest_sha256, args.observer_sha256, args.retention_sha256,
                  args.runtime_binding, args.package, args.lock, args.linux_requirements)
    identity = dict(runtime_sha256=args.runtime_sha256, stage_lock_sha256=args.stage_lock_sha256,
                    model_revision=args.model_revision, adapter_id=args.adapter_id)
    if args.part:
        from . import stage_binding as binding

        if any(legacy) or not all(shard_only) or len(args.part) != len(PARTS):
            parser.error("Provide six independently pinned parts, the retention report and its staging pins")
        if (args.model_revision, args.adapter_id) != (stage.GPU_REVISION, None):
            parser.error("Only the locked base AWQ worker supports observed shards")
        runtime, _ = binding.verify(args.runtime_binding, args.runtime_sha256, package=args.package,
                                    manifest_sha256=args.manifest_sha256, lock=args.lock,
                                    lock_sha256=args.stage_lock_sha256, requirements=args.linux_requirements,
                                    retention=args.retention, retention_sha256=args.retention_sha256)
        if runtime["observer_sha256"] != args.observer_sha256:
            raise ValueError("Independent observer pin differs from the verified runtime binding")
        scaledown = runtime["scaledown_seconds"]
        verified = [read_shard(Path(folder), *pins) for folder, *pins in args.part]
        by_part = {portal.part: (opened, ended) for portal, _, opened, ended in verified}
        if set(by_part) != set(PARTS) or any(by_part[a][1] > by_part[b][0] for a, b in zip(PARTS, PARTS[1:])):
            raise ValueError("Complete and stop each attached app before starting the next part")
        result = verify_shards(
            [(portal, worker) for portal, worker, _, _ in verified],
            app_ids={portal.part: pins[1] for (portal, _, _, _), pins in zip(verified, args.part)},
            manifest_sha256=args.manifest_sha256, observer_sha256=args.observer_sha256,
            retention_sha256=args.retention_sha256, scaledown_seconds=scaledown, **identity,
        )
        result["capture_sha256"] = {
            portal.part: dict(zip(("portal", "worker", "reservation", "teardown"), pins[2:]))
            for (portal, _, _, _), pins in zip(verified, args.part)
        }
        result["runtime_binding_verified"] = True
    else:
        if not all(legacy) or any(shard_only):
            parser.error("Provide both legacy captures, their pins and the attached app ID")
        portal = _read(args.portal, args.portal_sha256, PortalCapture)
        worker = _read(args.worker, args.worker_sha256, WorkerCapture)
        result = verify(portal, worker, app_id=args.app_id, **identity)
        result["capture_sha256"] = {"portal": args.portal_sha256, "worker": args.worker_sha256}
        result["runtime_binding_verified"] = False
        result["acceptance_evidence"] = False
    stage.record(args.out, result)
    return 0 if result["latency_pass"] and result["load_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
