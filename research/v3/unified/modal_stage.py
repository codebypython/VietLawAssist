"""Verify one private V3 trial, or run it as an attached, bounded Modal RPC."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sys
import tempfile
import time
import uuid

if __package__:
    from . import stage_bundle
else:
    import stage_bundle  # Loaded beside this module in the private Linux image.

WORKSPACE = "vietlawassist-research"
ENVIRONMENT = "vla-v3-staging"
ORIGIN = "https://vietlaw-stage.invalid"
MOUNT = "/mnt/vla-v3-private-stage"
REMOTE_PACKAGE = "/opt/vla-stage/package"
REMOTE_TOOLS = "/opt/vla-stage/tools"
GPU_WORKER = "VietLawAssist_Cloud_V2/deploy/modal_inference.py"
GPU_WORKER_SHA = "db7c806a41068a96ec74ad68e800442b0237e1cc280464701ea8cea02a26c6f6"
GPU_NAME = "Qwen/Qwen2.5-7B-Instruct-AWQ"
GPU_REVISION = "b25037543e9394b818fdfca67ab2a00ecc7dd641"
GPU_IMAGE = "vllm/vllm-openai@sha256:8672d9356d4f4474695fd69ef56531d9e482517da3b31feb9c975689332a4fb0"
SHA = r"[0-9a-f]{64}"
REQUIREMENT = re.compile(r"([a-zA-Z0-9][a-zA-Z0-9_.-]*)(?:\[[a-zA-Z0-9.,_-]+\])?==([a-zA-Z0-9.!+_-]+)")
VOLUME_NAME = re.compile(r"vla-v3-stage-[0-9a-f]{12}")
VOLUME_ID = re.compile(r"vo-[A-Za-z0-9]{10,64}")
CPU_IMAGE = re.compile(rf"(?:docker.io/library/)?python:3\.11-slim-bookworm@sha256:{SHA}")
CAP = Decimal("21.01")
STOP = CAP * Decimal("0.80")
RESERVE = Decimal("0.30")
HOURLY_RESERVATION = Decimal("1.25")
MIN_LEASE_SECONDS = 480
MAX_LEASE_SECONDS = 2400
MAX_REQUEST_SECONDS = 130
CASES = (
    ("QPPL_STRUCTURE", "Theo Điều 309 BLDS 2015, hãy phân tích giả định, quy định và chế tài."),
    ("QHPL_STRUCTURE", "Phân tích quan hệ pháp luật khi Lan cho Minh thuê một xe đạp. Nêu chủ thể, khách thể, quyền và nghĩa vụ."),
    ("VPPL_ELEMENTS", "Chủ cửa hàng cố ý làm hỏng chiếc xe đạp của khách. Hậu quả là xe phải sửa. Phân tích cấu thành vi phạm."),
    ("CIVIL_INHERIT", "Ông A chết không để lại di chúc, có 900 triệu tài sản riêng, vợ B và hai con C, D. Cha mẹ A đều đã mất. Hãy chia thừa kế."),
    ("CRIMINAL_AGE", "A vừa đủ 16 tuổi khi thực hiện hành vi được xác định thuộc khoản 1 Điều 173 BLHS. Phân loại tội và xác định điều kiện tuổi."),
    ("TRUE_FALSE", "Đúng hay sai. Tài sản thế chấp luôn giao cho bên nhận thế chấp. Nêu căn cứ và ví dụ."),
    ("GENERAL_THEORY", "Trình bày khái niệm thực hiện pháp luật và cho ví dụ."),
    ("FREE_CHAT", "Điều 317 BLDS 2015 quy định thế chấp tài sản như thế nào?"),
)


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _requirements(text: str, *, require_hashes: bool) -> dict[str, str]:
    pins = {}
    logical_lines = re.sub(r"\\[^\S\r\n]*\r?\n", "", text).splitlines()
    for line in logical_lines:
        line = line.partition("#")[0].strip()
        if not line:
            continue
        requirement, *hashes = line.split()
        pin = REQUIREMENT.fullmatch(requirement)
        if (not pin or require_hashes != bool(hashes)
                or any(not re.fullmatch(rf"--hash=sha256:{SHA}", digest) for digest in hashes)):
            raise ValueError("Expected exact package versions and only standard SHA-256 hashes")
        name = re.sub(r"[-_.]+", "-", pin[1].lower())
        if name in pins:
            raise ValueError("Duplicate Linux dependency pin")
        pins[name] = pin[2]
    return pins


def contracts(package: Path, manifest_sha: str, lock_path: Path, lock_sha: str, requirements: Path):
    """Use an independently recorded run lock and verified deployment-free preflight."""
    manifest = stage_bundle.verify(package, manifest_sha)
    if not re.fullmatch(SHA, lock_sha) or sha256(lock_path) != lock_sha:
        raise ValueError("Private stage lock hash mismatch")
    lock = json.loads(lock_path.read_text(encoding="utf8"))
    if (set(lock) != {"schema", "manifest_sha256", "workspace", "environment", "volume",
                     "volume_id", "cpu_image", "linux_requirements_sha256", "gpu", "runner_sha256",
                     "verifier_sha256"}
            or lock["schema"] != "vietlaw-private-stage-v1"
            or lock["manifest_sha256"] != manifest_sha
            or (lock["workspace"], lock["environment"]) != (WORKSPACE, ENVIRONMENT)
            or manifest["staging"] != {"modal_profile": WORKSPACE, "modal_environment": ENVIRONMENT}
            or not VOLUME_NAME.fullmatch(lock["volume"]) or not VOLUME_ID.fullmatch(lock["volume_id"])
            or not CPU_IMAGE.fullmatch(lock["cpu_image"])
            or lock["runner_sha256"] != sha256(Path(__file__))
            or lock["verifier_sha256"] != sha256(Path(stage_bundle.__file__))):
        raise ValueError("Invalid private stage lock")
    if lock["linux_requirements_sha256"] != sha256(requirements):
        raise ValueError("Linux dependency lock hash mismatch")
    direct = _requirements((package / "webroot/requirements.txt").read_text(encoding="utf8"),
                           require_hashes=False)
    resolved = _requirements(requirements.read_text(encoding="utf8"), require_hashes=True)
    if len(direct) < 8 or any(resolved.get(name) != version for name, version in direct.items()):
        raise ValueError("Linux lock lacks the package's pinned dependencies")
    gpu = lock["gpu"]
    if (set(gpu) != {"model", "revision", "image", "worker_sha256", "adapter_id"}
            or (gpu["model"], gpu["revision"], gpu["image"]) != (GPU_NAME, GPU_REVISION, GPU_IMAGE)
            or gpu["worker_sha256"] != GPU_WORKER_SHA or gpu["adapter_id"] is not None):
        raise ValueError("Only the pinned base AWQ worker is supported")
    return manifest, lock


def lease_seconds(used, credits_left) -> int:
    try:
        spent, credits = Decimal(str(used)), Decimal(str(credits_left))
    except InvalidOperation:
        raise ValueError("Invalid research billing") from None
    if not spent.is_finite() or not credits.is_finite() or not 0 <= spent < STOP or credits < 0:
        raise ValueError("Research billing reached the new-job stop or could not be read")
    maximum_cost = min(credits, CAP - spent) - RESERVE
    max_reservation = MAX_LEASE_SECONDS * HOURLY_RESERVATION / 3600
    result = int(min(maximum_cost, max_reservation) * 3600 / HOURLY_RESERVATION)
    if result < MIN_LEASE_SECONDS:
        raise ValueError("Insufficient remaining credit for a cold start and teardown")
    return result


def use_package(root: Path, manifest: dict, *, live: bool) -> Path:
    runtime = root / "webroot"
    config = dict(manifest["runtime"]["env"])
    for key, path in config.items():
        if path.startswith("/root/"):
            config[key] = str(runtime / path.removeprefix("/root/"))
    config.update({
        "VIETLAW_V3_ACCOUNTS": ",".join(f"pilot{i}" for i in range(1, 11)),
        "VIETLAW_V3_LEGAL_SHA256": manifest["files"]["civil.db"]["sha256"],
        "VIETLAW_V3_MODEL_REVISION": GPU_REVISION if live else "",
    })
    # A separate short-lived process owns these settings. Inherited flags may not
    # substitute a different model, account, corpus, remote endpoint or adapter.
    for key in tuple(os.environ):
        if key.startswith(("VIETLAW_", "VLLM_")):
            del os.environ[key]
    os.environ.update(config)
    sys.path.insert(0, str(runtime))
    return runtime


class _LocalCommit:
    class commit:
        @staticmethod
        async def aio():
            return None


def exercise(package: Path, manifest_sha: str, state: Path, expires: int, *,
             worker=None, volume=None, cohort: int = 2, rounds: int = 1) -> dict:
    """Run the authenticated production Portal against fixed synthetic requests."""
    if cohort not in (2, 10) or not 0 <= rounds <= 5 or not time.time() < expires <= time.time() + MAX_LEASE_SECONDS:
        raise ValueError("Invalid or expired private run")
    if state.is_symlink() or state.exists():
        raise ValueError("Private trial requires a fresh state namespace")
    if (worker is None) != (volume is None):
        raise ValueError("The private worker and Volume must be supplied together")
    live = worker is not None
    runtime = use_package(package, stage_bundle.verify(package, manifest_sha), live=live)
    from starlette.testclient import TestClient
    from VietLawAssist_Cloud_V2.deploy.dashboard import COOKIE, Portal
    from VietLawAssist_Cloud_V2.deploy.volume_snapshots import VolumeSnapshots

    if not Path(sys.modules[Portal.__module__].__file__).resolve().is_relative_to(runtime.resolve()):
        raise RuntimeError("Portal was imported outside the verified package")
    sessions = []
    measurements = []

    def send(client, token, query, mode="AUTO", request_id=None):
        if time.time() >= expires - (MAX_REQUEST_SECONDS if query not in ("Xin chào!", "Bạn là ai?") else 5):
            return {"status": 0, "deadline_skip": True}, {}
        started = time.perf_counter()
        response = client.post("/api/v1/chat", headers={"origin": ORIGIN, "cookie": f"{COOKIE}={token}"},
                               json={"query": query, "archetype_mode": mode, "stream": False,
                                     "request_id": request_id or str(uuid.uuid4())})
        result = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
        telemetry = result.get("telemetry", {})
        stats = {"status": response.status_code, "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
                 "mode": mode, "attempted": telemetry.get("model_attempted") is True,
                 "authored": telemetry.get("model_authored") is True, "outcome": telemetry.get("outcome")}
        return stats, result

    def latest(client, token):
        response = client.get("/api/v1/conversations", headers={"origin": ORIGIN, "cookie": f"{COOKIE}={token}"})
        response.raise_for_status()
        return response.json()["items"]

    def portal():
        backing = VolumeSnapshots(state, volume or _LocalCommit())
        return TestClient(Portal(runtime, ORIGIN, worker, expires, backing, campus=True), base_url=ORIGIN)

    with portal() as client:
        replay_id = str(uuid.uuid4())
        receipts = []
        for number in range(cohort):
            client.cookies.clear()
            password = secrets.token_urlsafe(18)
            registered = client.post("/auth/register", headers={"origin": ORIGIN},
                                     data={"username": f"TrialStudent{number + 1}", "password": password,
                                           "confirm": password})
            cookie = client.cookies.get(COOKIE)
            if registered.status_code != 200 or not cookie:
                raise RuntimeError("Synthetic account registration failed")
            if not client.get("/health").json()["features"]["request_replay"]:
                raise RuntimeError("Synthetic account did not receive V3")
            shell = client.get("/pilot")
            if shell.status_code != 200 or "account-strip" not in shell.text:
                raise RuntimeError("Synthetic account could not open the staged frontend")
            sessions.append(cookie)
            query = "Xin chào!" if number % 2 == 0 else "Bạn là ai?"
            stats, result = send(client, cookie, query, request_id=replay_id)
            items = latest(client, cookie)
            if stats["status"] != 200 or stats["attempted"] or [item["title"] for item in items] != [query]:
                raise RuntimeError("Synthetic account history check failed")
            receipts.append((query, result))
        if len({row["session_id"] for _, row in receipts}) != 1:
            raise RuntimeError("Cross-account same-UUID replay check did not use the same logical session")
        if len({token for token in sessions}) != cohort:
            raise RuntimeError("Synthetic accounts shared one session cookie")
        failed = send(client, sessions[-1], "Xin chào!", request_id=replay_id)[0]
        if failed["status"] != 409 or len(latest(client, sessions[0])) != 1:
            raise RuntimeError("Replay conflict or account isolation check failed")

        if live:
            for number, (mode, query) in enumerate(CASES):
                stats, _ = send(client, sessions[number % cohort], query, mode)
                measurements.append(stats)
        for round_index in range(rounds):
            with ThreadPoolExecutor(max_workers=cohort) as pool:
                def simulate(index):
                    mode, query = CASES[(index + round_index) % len(CASES)] if live else ("AUTO", "Xin chào!")
                    return send(client, sessions[index], query, mode)[0]
                measurements.extend(pool.map(simulate, range(cohort)))

    # New app and SQLite files read the Volume snapshot through the backing API.
    with portal() as client:
        for (query, receipt), cookie in zip(receipts, sessions):
            stats, result = send(client, cookie, query, request_id=replay_id)
            if stats["status"] != 200 or result != receipt:
                raise RuntimeError("Synthetic history was not restored")

    return {"manifest_sha256": manifest_sha, "accounts": cohort, "rounds": rounds,
            "storage_replay_verified": True, "synthetic_only": True, "gpu_rpc_enabled": live,
            "acceptance_evidence": False, "measurements": measurements}


def register_private(app, modal, package, requirements, manifest_sha, lock, volume, expires, nonce, cohort, rounds):
    """Register only one timer-bounded CPU function and one private L4 class."""
    from VietLawAssist_Cloud_V2.deploy import modal_inference as gpu

    worker_source = Path(gpu.__file__)
    normalized = worker_source.read_bytes().replace(b"\r\n", b"\n")
    if (not 0 < expires - time.time() <= MAX_LEASE_SECONDS
            or not re.fullmatch(r"[0-9a-f]{12}", nonce)
            or (gpu.MODEL, gpu.MODEL_REVISION, gpu.VLLM_IMAGE) != (GPU_NAME, GPU_REVISION, GPU_IMAGE)
            or hashlib.sha256(normalized).hexdigest() != lock["gpu"]["worker_sha256"]):
        raise ValueError("Private worker or lease does not match the lock")
    # Modal 1.7 cannot reconstruct a Cls captured in a serialized function.
    # Bind its generator inside app.run and pass the hydrated method as an RPC input.
    worker_cls = gpu.register(app, modal, expires)
    lock_digest = lock["linux_requirements_sha256"]
    image = (
        modal.Image.from_registry(lock["cpu_image"])
        .add_local_file(requirements, "/opt/vla-stage/linux-requirements.txt", copy=True)
        .run_commands(f"printf '%s  %s\\n' {lock_digest} /opt/vla-stage/linux-requirements.txt | sha256sum -c -",
                      "python -m pip install --disable-pip-version-check --require-hashes "
                      "--only-binary=:all: --index-url https://pypi.org/simple "
                      "-r /opt/vla-stage/linux-requirements.txt", "python -m pip check")
        .env({"PYTHONPATH": f"{REMOTE_PACKAGE}/webroot:{REMOTE_TOOLS}", "PYTHONDONTWRITEBYTECODE": "1"})
        .add_local_file(Path(__file__), f"{REMOTE_TOOLS}/modal_stage.py")
        .add_local_file(Path(stage_bundle.__file__), f"{REMOTE_TOOLS}/stage_bundle.py")
        .add_local_dir(package, REMOTE_PACKAGE)
    )

    @app.function(name="stage_trial", image=image, serialized=True, include_source=False,
                  volumes={MOUNT: volume}, cpu=1, memory=2048, min_containers=0, max_containers=1,
                  buffer_containers=0, scaledown_window=10, retries=0, timeout=MAX_LEASE_SECONDS)
    def trial(generate):
        from types import SimpleNamespace

        from modal_stage import exercise
        return exercise(Path(REMOTE_PACKAGE), manifest_sha, Path(MOUNT) / nonce, expires,
                        worker=SimpleNamespace(generate=generate), volume=volume, cohort=cohort, rounds=rounds)

    return trial, worker_cls


def launch(args) -> dict:
    # Check every artifact and local setting before loading a provider client.
    _, lock = contracts(args.package, args.sha256, args.lock, args.lock_sha256, args.linux_requirements)
    if (os.environ.get("MODAL_PROFILE"), os.environ.get("MODAL_ENVIRONMENT")) != (WORKSPACE, ENVIRONMENT):
        raise ValueError("Use the dedicated staging profile and environment")
    import modal
    from importlib.metadata import version
    if version("modal") != "1.7.0":
        raise ValueError("Private stage requires the pinned Modal SDK")
    if args.out.exists() or args.out.is_symlink():
        raise ValueError("Private trial output must be a new directory")
    workspace = modal.Workspace.from_context()
    workspace.hydrate()
    if workspace.name != WORKSPACE:
        raise ValueError("Authenticated Modal workspace differs from the staging lock")
    metered = workspace.billing.summary().metered_cost
    seconds = lease_seconds(metered, args.credits_left)
    volume = modal.Volume.from_name(lock["volume"], environment_name=ENVIRONMENT, create_if_missing=False)
    volume.hydrate()
    if volume.object_id != lock["volume_id"]:
        raise ValueError("Authenticated staging Volume differs from the lock")
    nonce = uuid.uuid4().hex[:12]
    app = modal.App("vietlaw-v3-stage-" + nonce, include_source=False)
    expires = int(time.time()) + seconds
    trial, worker_cls = register_private(app, modal, args.package, args.linux_requirements, args.sha256,
                             lock, volume, expires, nonce, args.cohort, args.rounds)
    args.out.mkdir(parents=True, exist_ok=False)
    record(args.out / "reservation.json", {"workspace": WORKSPACE, "environment": ENVIRONMENT,
           "app": app.name, "state_namespace": nonce, "expires_at_unix": expires,
           "manifest_sha256": args.sha256, "lock_sha256": args.lock_sha256, "reserved_seconds": seconds,
           "metered_at_open": str(metered), "credits_at_open": str(args.credits_left)})
    entered = False
    stopped = False
    try:
        with app.run(detach=False, interactive=False, environment_name=ENVIRONMENT):
            entered = True
            try:
                current = workspace.billing.summary().metered_cost
                adjusted_credits = Decimal(str(args.credits_left)) - (Decimal(str(current)) - Decimal(str(metered)))
                available = lease_seconds(current, adjusted_credits)
                if not MAX_REQUEST_SECONDS < expires - time.time() <= available:
                    raise RuntimeError("Remaining lease does not fit current billing or request timeout")
                result = trial.remote(worker_cls().generate.hydrate())
                record(args.out / "result.json", result)
            finally:
                app.stop()
                stopped = True
    finally:
        record(args.out / "teardown.json", {"entered": entered, "explicit_stop_confirmed": stopped,
                                          "detach": False, "time_unix": int(time.time())})
    return result


def record(path: Path, value: dict):
    with path.open("x", encoding="utf8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("local", "check", "live"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--package", type=Path, required=True)
        cmd.add_argument("--sha256", required=True)
        if name != "check":
            cmd.add_argument("--cohort", choices=(2, 10), type=int, default=2)
            cmd.add_argument("--rounds", choices=range(6), type=int, default=1)
            cmd.add_argument("--out", type=Path, required=True)
        if name != "local":
            cmd.add_argument("--lock", type=Path, required=True)
            cmd.add_argument("--lock-sha256", required=True)
            cmd.add_argument("--linux-requirements", type=Path, required=True)
        if name == "live":
            cmd.add_argument("--credits-left", required=True)
    args = parser.parse_args()
    if args.action == "check":
        contracts(args.package, args.sha256, args.lock, args.lock_sha256, args.linux_requirements)
        print("Private stage lock verified")
    elif args.action == "local":
        if __package__:
            import subprocess
            raise SystemExit(subprocess.call([sys.executable, "-B", __file__, *sys.argv[1:]]))
        with tempfile.TemporaryDirectory(prefix="vla-private-stage-") as scratch:
            report = exercise(args.package, args.sha256, Path(scratch) / "snapshots",
                              int(time.time()) + MAX_LEASE_SECONDS, cohort=args.cohort, rounds=args.rounds)
        record(args.out, report)
    else:
        launch(args)


if __name__ == "__main__":
    main()
