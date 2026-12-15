"""Private Modal staging instrumentation for the V3 load contract."""
from __future__ import annotations

import asyncio
import argparse
from contextvars import ContextVar
from decimal import Decimal
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import secrets
import sys
import time
from typing import Annotated
from uuid import uuid4

from pydantic import Field, TypeAdapter

from . import modal_stage as stage
from . import stage_binding as binding
from . import stage_load as load
from .comparison_contract import Contract

_REQUEST = ContextVar("stage_load_request", default=None)
_REQUEST_ID = TypeAdapter(load.RequestId)
_TASK_ID = TypeAdapter(load.TaskId)
MOUNT = "/mnt/vla-v3-load-observer"
MAX_RECEIPT_BYTES = 128_000
IDLE_RESERVE_SECONDS = 45
SETUP_RESERVE_SECONDS = 90


def now_ms():
    return time.time_ns() // 1_000_000


def minimum_lease(part, scaledown_seconds):
    if scaledown_seconds not in load.IDLE_WINDOWS:
        raise ValueError("Unknown idle window")
    pairs, waves = load.part_slots(part)
    requests = len(pairs) * 2 + len(waves)
    idle_checks = len(pairs) + 1
    return (SETUP_RESERVE_SECONDS + requests * load.MAX_SECONDS
            + idle_checks * (scaledown_seconds + IDLE_RESERVE_SECONDS))


class WorkerReceipt(Contract):
    boots: Annotated[list[load.Boot], Field(min_length=1, max_length=90)]
    admissions: Annotated[list[load.Admission], Field(max_length=90)]


def observed_methods(gpu, publish):
    """Reuse the production model lifecycle and append metrics after clean shutdown."""
    class ObservedModel(gpu.LocalInference):
        def __init__(self, expires):
            super().__init__(expires)
            self.boots = []

        async def start(self):
            process_id = uuid4().hex
            started = now_ms()
            await super().start()
            ready = now_ms()
            self.boots.append(load.Boot(task_id=self.task_id, process_id=process_id,
                                        task_started_ms=self.task_started_ms, started_ms=started,
                                        ready_ms=ready, stopped_ms=None))

        def stop(self):
            super().stop()
            if self.boots and self.boots[-1].stopped_ms is None:
                last = self.boots[-1]
                self.boots[-1] = load.Boot(**{**last.model_dump(), "stopped_ms": now_ms()})

    class ObservedWorker(gpu._InferenceMethods):
        async def start(self):
            mark = now_ms()
            task_id = _TASK_ID.validate_python(os.environ["MODAL_TASK_ID"])
            self.guard = gpu.RecoveryGate()
            self.inference = ObservedModel(int(os.environ["VIETLAW_INFERENCE_EXPIRES_AT"]))
            self.inference.task_id = task_id
            self.inference.task_started_ms = mark
            self.admissions = {}
            await self.inference.start()

        async def generate(self, payload):
            request_id = _REQUEST_ID.validate_python(payload.get("stage_load_request_id"))
            # Keep correlation out of the vLLM payload and preserve the production gate.
            request = {name: value for name, value in payload.items() if name != "stage_load_request_id"}
            await self.guard.enter(self.inference)
            try:
                boot = self.inference.boots[-1]
                if request_id not in self.admissions:
                    if len(self.admissions) >= 90:
                        raise ValueError("Staging observation exceeded its request bound")
                    self.admissions[request_id] = load.Admission(
                        request_id=request_id, process_id=boot.process_id, admitted_ms=now_ms(),
                    )
                async for piece in self.inference.generate(request):
                    yield piece
            except gpu.GenerationLengthError:
                raise
            except RuntimeError:
                self.guard.suspect = True
                raise
            finally:
                self.guard.active -= 1

        async def stop(self):
            if not hasattr(self, "inference"):
                return
            await super().stop()
            if self.inference.boots:
                receipt = WorkerReceipt(boots=self.inference.boots, admissions=list(self.admissions.values()))
                await publish(self.inference.task_id, receipt)

    return ObservedWorker


class _RequestRelay:
    """Add a synthetic UUID to the existing private RPC call without modifying Portal."""
    def __init__(self, worker):
        self._gpu_generate = worker.generate
        self.decoding_mismatch = False
        self.generate = self
        self.remote_gen = self

    def aio(self, payload):
        request_id = _REQUEST_ID.validate_python(_REQUEST.get())
        try:
            binding.check_payload(payload)
        except ValueError:
            self.decoding_mismatch = True
            raise
        return self._gpu_generate.remote_gen.aio({**payload, "stage_load_request_id": request_id})


async def _publish(task_id, receipt):
    import modal

    nonce = os.environ["VIETLAW_STAGE_OBSERVER_NONCE"]
    if not re.fullmatch(r"[0-9a-f]{12}", nonce):
        raise ValueError("Invalid private observer namespace")
    directory = Path(MOUNT) / "load-observer" / nonce
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / (task_id + ".json")).open("x", encoding="utf-8") as stream:
        stream.write(receipt.model_dump_json())
    volume = modal.Volume.from_name(os.environ["VIETLAW_STAGE_OBSERVER_VOLUME"], environment_name=stage.ENVIRONMENT,
                                    create_if_missing=False)
    await volume.commit.aio()


def _modal_worker(sdk):
    from VietLawAssist_Cloud_V2.deploy import modal_inference as gpu

    methods = observed_methods(gpu, _publish)
    return type("ObservedInferenceWorker", (methods,), {
        "__module__": __name__,
        "start": sdk.enter()(methods.start),
        "stop": sdk.exit()(methods.stop),
        "generate": sdk.method(is_generator=True)(methods.generate),
    })


try:
    import modal as _sdk
except ImportError:
    _sdk = None

ObservedInferenceWorker = (
    _modal_worker(_sdk) if _sdk is not None and os.environ.get("VLA_STAGE_CPU_OBSERVER") != "1" else None
)


def register(app, modal, volume, lock: dict, expires: int, nonce: str, *, scaledown_seconds=10):
    """Attach a private CPU caller to an observed copy of the already pinned AWQ worker."""
    from VietLawAssist_Cloud_V2.deploy import modal_inference as gpu

    if scaledown_seconds not in load.IDLE_WINDOWS:
        raise ValueError("Unknown idle window")
    gpu_pin = lock["gpu"]
    if (not re.fullmatch(r"[0-9a-f]{12}", nonce) or not time.time() < expires <= time.time() + stage.MAX_LEASE_SECONDS
            or (lock["workspace"], lock["environment"]) != (stage.WORKSPACE, stage.ENVIRONMENT)
            or (os.environ.get("MODAL_PROFILE"), os.environ.get("MODAL_ENVIRONMENT")) != (stage.WORKSPACE, stage.ENVIRONMENT)
            or volume.object_id != lock["volume_id"]
            or (gpu.MODEL, gpu.MODEL_REVISION, gpu.VLLM_IMAGE) != (gpu_pin["model"], gpu_pin["revision"], gpu_pin["image"])
            or gpu_pin["adapter_id"] is not None
            or hashlib.sha256(Path(gpu.__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest() != gpu_pin["worker_sha256"]):
        raise ValueError("Unpinned or expired private stage")
    source_root = Path(__file__).parent

    worker_type = ObservedInferenceWorker if modal is _sdk else _modal_worker(modal)
    image = gpu.inference_image(modal)
    for name in ("stage_observer.py", "stage_binding.py", "stage_load.py", "modal_stage.py",
                 "stage_bundle.py", "comparison_contract.py"):
        image = image.add_local_file(source_root / name, "/root/research/v3/unified/" + name)
    worker = modal.concurrent(max_inputs=4)(worker_type)
    return app.cls(image=image, gpu="L4", cpu=2.0, memory=10240, serialized=False, include_source=False,
                   min_containers=0, max_containers=1, buffer_containers=0,
                   scaledown_window=scaledown_seconds, retries=0,
                   timeout=150, startup_timeout=240, volumes={MOUNT: volume},
                   env={"VIETLAW_INFERENCE_EXPIRES_AT": str(expires),
                        "VIETLAW_STAGE_OBSERVER_NONCE": nonce, "VIETLAW_STAGE_OBSERVER_VOLUME": lock["volume"]})(worker)


def sse_result(response, request_id):
    code = response.status_code
    if code != 200 or not response.headers.get("content-type", "").startswith("text/event-stream"):
        return load.Result(status_code=code, timed_out=False, final_received=False, persisted=False,
                           model_attempted=False, model_revision=None, adapter_id=None)
    telemetry = None
    answered = done = error = timed_out = False
    for line in response.iter_lines():
        if not line.startswith("data: "):
            continue
        if done:
            error = True
            break
        if line == "data: [DONE]":
            done = True
            continue
        try:
            item = json.loads(line[6:])
        except (TypeError, ValueError):
            error = True
            continue
        if not isinstance(item, dict):
            error = True
            continue
        kind = item.get("type")
        if kind == "answer":
            if answered or not isinstance(item.get("content"), str) or not item["content"].strip():
                error = True
            answered = True
        elif kind == "telemetry":
            data = item.get("data")
            if telemetry is not None or not isinstance(data, dict) or data.get("request_id") != request_id:
                error = True
            else:
                telemetry = data
        elif kind == "error" or "code" in item:
            error = True
            timed_out |= item.get("code") in {"LLM_TIMEOUT", "TIMEOUT"}
    telemetry = telemetry or {}
    timed_out |= telemetry.get("fallback_reason") in {"timeout", "repair_deadline"}
    complete = answered and done and not error and bool(telemetry)
    # V3 replay dispatch sends the answer only after durable history confirmation.
    return load.Result(status_code=code, timed_out=timed_out, final_received=complete, persisted=complete,
                       model_attempted=telemetry.get("model_attempted") is True,
                       model_revision=telemetry.get("model_revision"), adapter_id=telemetry.get("adapter_id"))


async def await_idle(worker, *, poll=1.0):
    """Use control-plane counters. Calling the GPU probe would start a cold worker."""
    while True:
        stats = await worker.generate.get_current_stats.aio()
        if stats.num_total_runners == stats.num_running_inputs == stats.backlog == 0:
            return
        await asyncio.sleep(poll)


async def read_worker(volume, nonce, samples):
    """Read completed journals by Volume RPC without touching or reloading the Portal mount."""
    from modal.exception import NotFoundError

    directory = "/load-observer/" + nonce
    allowed = {row.request_id for row in samples}
    try:
        entries = await volume.listdir.aio(directory)
    except NotFoundError:
        entries = []
    receipts = []
    if len(entries) > 90:
        raise ValueError("Staging worker receipt count exceeded its request bound")
    for entry in entries:
        filename = Path(entry.path).name
        task_id = _TASK_ID.validate_python(Path(filename).stem)
        if filename != task_id + ".json":
            raise ValueError("Unexpected private worker receipt name")
        raw = bytearray()
        async for piece in volume.read_file.aio(f"{directory}/{filename}"):
            raw.extend(piece)
            if len(raw) > MAX_RECEIPT_BYTES:
                raise ValueError("Oversized private worker receipt")
        receipt = WorkerReceipt.model_validate_json(bytes(raw))
        if (any(boot.task_id != task_id or boot.stopped_ms is None for boot in receipt.boots)
                or any(admission.request_id not in allowed for admission in receipt.admissions)):
            raise ValueError("Worker journal contained unknown or incomplete events")
        receipts.append(receipt)
    boots = [boot for receipt in receipts for boot in receipt.boots]
    admissions = {}
    for admission in sorted((item for receipt in receipts for item in receipt.admissions),
                            key=lambda row: row.admitted_ms):
        admissions.setdefault(admission.request_id, admission)
    return boots, list(admissions.values())


async def worker_evidence(worker, volume, nonce, rows, *, deadline):
    """Account for the gap between control-plane scale-down and Volume visibility."""
    expected = {row.request_id for row in rows if row.status_code == 200 and row.persisted
                and row.final_received and row.model_attempted and not row.timed_out}
    async with asyncio.timeout(max(0, deadline - time.time())):
        await await_idle(worker)
        while True:
            boots, admissions = await read_worker(volume, nonce, rows)
            if expected <= {row.request_id for row in admissions}:
                return boots, admissions
            await asyncio.sleep(1)


def exercise(package, manifest_sha, state, expires, worker, volume, nonce, app_id,
             runtime_sha256, stage_lock_sha256, *, shard=None):
    """Measure the locked package in the attached private CPU function."""
    import httpx
    from starlette.testclient import TestClient

    if (not re.fullmatch(r"[0-9a-f]{12}", nonce) or state.exists() or state.is_symlink()
            or not time.time() < expires <= time.time() + stage.MAX_LEASE_SECONDS):
        raise ValueError("Expected an active lease and fresh state namespace")
    runtime = stage.use_package(package, stage.stage_bundle.verify(package, manifest_sha), live=True)
    from VietLawAssist_Cloud_V2.deploy.dashboard import COOKIE, Portal
    from VietLawAssist_Cloud_V2.deploy.volume_snapshots import VolumeSnapshots

    if not Path(sys.modules[Portal.__module__].__file__).resolve().is_relative_to(runtime.resolve()):
        raise ValueError("Expected Portal from the pinned package")
    identity = dict(workspace=stage.WORKSPACE, environment=stage.ENVIRONMENT, app_id=app_id,
                    runtime_sha256=runtime_sha256, stage_lock_sha256=stage_lock_sha256, simulated=False)
    if shard is not None:
        identity.update(shard)
        load.ShardCapture(**identity)
    else:
        load.Capture(**identity)
    relay = _RequestRelay(worker)
    app = Portal(runtime, stage.ORIGIN, relay, expires, VolumeSnapshots(state, volume), campus=True)
    sessions = {}
    with TestClient(app, base_url=stage.ORIGIN) as client:
        for index in range(load.ACCOUNTS):
            client.cookies.clear()
            password = secrets.token_urlsafe(24)
            reply = client.post("/auth/register", headers={"origin": stage.ORIGIN},
                                data={"username": f"StageLoad{index + 1}", "password": password, "confirm": password})
            cookie = client.cookies.get(COOKIE)
            if reply.status_code != 200 or not cookie or not client.get("/health").json()["features"]["request_replay"]:
                raise ValueError("Synthetic account could not open the V3 Portal")
            sessions[secrets.token_hex(32)] = cookie
        client.cookies.clear()
        if len(set(sessions.values())) != load.ACCOUNTS:
            raise ValueError("Synthetic sessions were not isolated")

        async def execute(request):
            offset = (request.number - 1 + account_slots[request.account_digest]) % len(stage.CASES)
            mode, query = stage.CASES[offset]
            token = _REQUEST.set(request.request_id)
            try:
                reply = await asyncio.to_thread(
                    client.post, "/api/v1/chat", headers={"origin": stage.ORIGIN,
                    "cookie": f"{COOKIE}={sessions[request.account_digest]}"},
                    json={"query": query, "archetype_mode": mode, "stream": True, "request_id": request.request_id},
                )
                return sse_result(reply, request.request_id)
            except httpx.TimeoutException:
                raise TimeoutError("Private Portal request timed out") from None
            except httpx.HTTPError:
                return load.Result(status_code=None, timed_out=False, final_received=False, persisted=False,
                                   model_attempted=False, model_revision=None, adapter_id=None)
            finally:
                _REQUEST.reset(token)

        async def measure():
            seconds = identity.get("scaledown_seconds", 10) + IDLE_RESERVE_SECONDS
            part = identity.get("part")
            if part and expires - time.time() < minimum_lease(part, identity["scaledown_seconds"]) - SETUP_RESERVE_SECONDS:
                raise TimeoutError("Remaining lease cannot cover the full staging load part")

            async def idle():
                await asyncio.wait_for(await_idle(worker), seconds)

            rows = await load.collect(list(sessions), expires_at=expires, wait_idle=idle, execute=execute, part=part)
            boots, admissions = await worker_evidence(worker, volume, nonce, rows,
                                                       deadline=min(expires, time.time() + seconds))
            return rows, boots, admissions

        account_slots = {digest: index for index, digest in enumerate(sessions)}
        samples, boots, admissions = asyncio.run(measure())
        if relay.decoding_mismatch:
            raise ValueError("Load run attempted decoding outside the pinned AWQ binding")

    if shard is not None:
        return (
            load.PortalShard(schema_id="vietlaw-stage-portal-load-shard-v1", accounts=list(sessions),
                             samples=samples, **identity).model_dump(),
            load.WorkerShard(schema_id="vietlaw-stage-worker-load-shard-v1", accelerator="L4",
                             model_revision=stage.GPU_REVISION, adapter_id=None,
                             boots=boots, admissions=admissions, **identity).model_dump(),
        )
    return (
        load.PortalCapture(schema_id="vietlaw-stage-portal-load-v1", accounts=list(sessions),
                           samples=samples, **identity).model_dump(),
        load.WorkerCapture(schema_id="vietlaw-stage-worker-load-v1", accelerator="L4",
                           model_revision=stage.GPU_REVISION, adapter_id=None,
                           boots=boots, admissions=admissions, **identity).model_dump(),
    )


def register_trial(app, modal, volume, package, requirements, manifest_sha, lock_sha, runtime_sha, lock,
                   expires, nonce, *, shard=None):
    """Attach the observer to the same isolated Linux package used for private staging."""
    worker_cls = register(app, modal, volume, lock, expires, nonce,
                          scaledown_seconds=shard["scaledown_seconds"] if shard else 10)
    lock_digest = lock["linux_requirements_sha256"]
    source_root = Path(__file__).parent
    image = (
        modal.Image.from_registry(lock["cpu_image"])
        .add_local_file(requirements, "/opt/vla-stage/linux-requirements.txt", copy=True)
        .run_commands(f"printf '%s  %s\n' {lock_digest} /opt/vla-stage/linux-requirements.txt | sha256sum -c -",
                      "python -m pip install --disable-pip-version-check --require-hashes "
                      "--only-binary=:all: --index-url https://pypi.org/simple "
                      "-r /opt/vla-stage/linux-requirements.txt", "python -m pip check")
        .env({"PYTHONPATH": f"{stage.REMOTE_PACKAGE}/webroot:{stage.REMOTE_TOOLS}",
              "PYTHONDONTWRITEBYTECODE": "1", "VLA_STAGE_CPU_OBSERVER": "1"})
        .add_local_dir(package, stage.REMOTE_PACKAGE)
    )
    for name in ("stage_observer.py", "stage_binding.py", "stage_load.py", "modal_stage.py",
                 "stage_bundle.py", "comparison_contract.py"):
        image = image.add_local_file(source_root / name, f"{stage.REMOTE_TOOLS}/research/v3/unified/{name}")
    @app.function(name="observed_stage_trial", image=image, serialized=True, include_source=False,
                  volumes={stage.MOUNT: volume}, cpu=1, memory=2048, min_containers=0, max_containers=1,
                  buffer_containers=0, scaledown_window=10, retries=0, timeout=stage.MAX_LEASE_SECONDS)
    def trial(app_id: str, generate):
        from types import SimpleNamespace

        from research.v3.unified.stage_observer import exercise
        return exercise(Path("/opt/vla-stage/package"), manifest_sha, Path("/mnt/vla-v3-private-stage") / nonce,
                        expires, SimpleNamespace(generate=generate), volume, nonce, app_id, runtime_sha,
                        lock_sha, shard=shard)

    return trial, worker_cls


def launch(args):
    if (os.environ.get("MODAL_PROFILE"), os.environ.get("MODAL_ENVIRONMENT")) != (stage.WORKSPACE, stage.ENVIRONMENT):
        raise ValueError("Use the dedicated staging profile and environment")
    if not re.fullmatch(stage.SHA, args.runtime_sha256) or args.out.exists() or args.out.is_symlink():
        raise ValueError("Expected pinned runtime and a fresh output directory")
    runtime, lock = binding.verify(args.runtime_binding, args.runtime_sha256, package=args.package,
                                   manifest_sha256=args.sha256, lock=args.lock, lock_sha256=args.lock_sha256,
                                   requirements=args.linux_requirements, retention=args.retention,
                                   retention_sha256=args.retention_sha256)
    observer_sha = runtime["observer_sha256"]
    scaledown = runtime["scaledown_seconds"]
    shard = dict(part=args.part, scaledown_seconds=scaledown, manifest_sha256=args.sha256,
                 observer_sha256=observer_sha, retention_sha256=args.retention_sha256)
    from . import stage_close
    minimum = minimum_lease(args.part, scaledown) + stage_close.RESERVE_SECONDS
    import modal
    if version("modal") != "1.7.0":
        raise ValueError("Observed staging requires Modal SDK 1.7.0")
    workspace = modal.Workspace.from_context()
    workspace.hydrate()
    if workspace.name != stage.WORKSPACE:
        raise ValueError("Authenticated Modal workspace differs from staging lock")
    metered = workspace.billing.summary().metered_cost
    seconds = stage.lease_seconds(metered, args.credits_left)
    if seconds <= minimum:
        raise ValueError("Available lease cannot cover the staging load part")
    volume = modal.Volume.from_name(lock["volume"], environment_name=stage.ENVIRONMENT, create_if_missing=False)
    volume.hydrate()
    if volume.object_id != lock["volume_id"]:
        raise ValueError("Wrong private staging Volume")
    nonce = uuid4().hex[:12]
    app = modal.App("vietlaw-v3-observed-" + nonce, include_source=False)
    expires = int(time.time()) + seconds
    trial, worker_cls = register_trial(app, modal, volume, args.package, args.linux_requirements, args.sha256, args.lock_sha256,
                           args.runtime_sha256, lock, expires - stage_close.RESERVE_SECONDS, nonce, shard=shard)
    args.out.mkdir(parents=True, exist_ok=False)
    entered = False
    opened, current = now_ms(), metered
    try:
        with app.run(detach=False, interactive=False, environment_name=stage.ENVIRONMENT):
            entered = True
            try:
                current = workspace.billing.summary().metered_cost
                balance = Decimal(str(args.credits_left)) - max(Decimal(0), Decimal(str(current)) - Decimal(str(metered)))
                available = stage.lease_seconds(current, balance)
                if not minimum < expires - time.time() <= available:
                    raise ValueError("Remaining lease does not fit current research billing")
                stage.record(args.out / "reservation.json", {
                    "app_id": app.app_id, "workspace": stage.WORKSPACE, "environment": stage.ENVIRONMENT,
                    "runtime_sha256": args.runtime_sha256, "stage_lock_sha256": args.lock_sha256, **shard,
                    "nonce": nonce, "expires": expires, "opened_ms": opened, "metered_at_open": str(current),
                })
                portal, worker = trial.remote(app.app_id, worker_cls().generate.hydrate())
                stage.record(args.out / "portal.json", portal)
                stage.record(args.out / "worker.json", worker)
            finally:
                stage_close.finish(app, workspace, args.out, True, expires, opened, current)
    finally:
        if not entered:
            stage_close.finish(app, workspace, args.out, False, expires, opened, current)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("package", "lock", "linux-requirements", "retention", "runtime-binding", "out"):
        cli.add_argument("--" + name, type=Path, required=True)
    for name in ("sha256", "lock-sha256", "runtime-sha256", "retention-sha256", "credits-left"):
        cli.add_argument("--" + name, required=True)
    cli.add_argument("--part", choices=load.PARTS, required=True)
    args = cli.parse_args()
    launch(args)
    for file in ("reservation.json", "portal.json", "worker.json", "teardown.json"):
        print(file, stage.sha256(args.out / file))


if __name__ == "__main__":
    from research.v3.unified.stage_observer import main as _canonical_main

    _canonical_main()
