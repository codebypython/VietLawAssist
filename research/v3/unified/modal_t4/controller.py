"""Construct a private, bounded research job for one Modal T4."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import uuid

from VietLawAssist_Cloud_V2.training.v3 import qlora
from VietLawAssist_Cloud_V2.training.v3.checkpoint import _assert_no_links, _assert_safe_directory
from VietLawAssist_Cloud_V2.training.v3.kaggle_job import canonical_json, source_pin
from research.v3.unified import kaggle_synthetic, modal_p18

from .checkpoint_mirror import file_sha, valid_file

ROOT = Path(__file__).resolve().parent
SOURCE = Path(qlora.__file__).parent
RUNNER = ROOT / "modal_train.py"
RUNNER_PIN = "15f31d7dff97f9ff1244d95d492edbfb774afd3712c938fbd659cb40bb5bae9d"
BUNDLE_PIN = "013900428bdf2b0205b7f4ca2b9f6ac48ca6981c63f0e19d643317341c6484a1"
SOURCE_PIN = "58d8acec16ab903c93297ceb31b7ff83256bd08498c4f1d3b685600ff5784e23"
LOCK_PIN = "7f3490763e65f4a829e0956a193a7a5fb45f97b15e8e16bf5b7d699d9a765fc6"
WORKSPACE = modal_p18.WORKSPACE
ENVIRONMENT = modal_p18.ENVIRONMENT
VOLUME = "vla-v2-modal-t4-checkpoints-012"
JOB_SCHEMA = "vietlaw-modal-t4-job/1"
PROBE_SCHEMA = "vietlaw-modal-v2-probe-verified/1"
PIN = re.compile(r"[a-f0-9]{64}")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path, expected=None, *, canonical=True):
    _assert_no_links(path)
    require(path.is_file() and path.stat().st_nlink == 1 and 0 < path.stat().st_size <= 2 * 1024**2,
            "Expected an ordinary, bounded receipt file")
    raw = path.read_bytes()
    if expected is not None:
        require(PIN.fullmatch(expected) and digest(raw) == expected, "Receipt hash differs from its pin")
    value = json.loads(raw)
    require(type(value) is dict and (not canonical or canonical_json(value) == raw),
            "Receipt differs from its registered format")
    return value


def save(path, data):
    raw = canonical_json(data)
    with path.open("xb") as stream:
        stream.write(raw)
    return digest(raw)


def check_profile(profile, environment):
    require((profile, environment) == (WORKSPACE, ENVIRONMENT), "Wrong workspace or environment")


def make_job(pair, arm, phase, seconds, owner, start):
    require(re.fullmatch(r"vla-modal-[0-9]{14}", pair) and re.fullmatch(r"[a-f0-9]{32}", owner),
            "Invalid owner or run identifier")
    require(type(seconds) is int and type(start) is int and start >= 0 and
            ((phase == "probe" and arm == "C4" and 900 <= seconds <= 2700)
             or (phase == "train" and arm in ("C3", "C4") and 1800 <= seconds <= 10800)), "Unknown scope")
    return dict(schema=JOB_SCHEMA, run_id=pair, arm=arm, phase=phase, seed=3407,
                bundle_sha256=BUNDLE_PIN, source_sha256=SOURCE_PIN, lock_sha256=LOCK_PIN,
                issued_unix=start, deadline_unix=start + seconds, limit_seconds=seconds, owner_tag=owner,
                workspace=WORKSPACE, environment=ENVIRONMENT)


def verify_job(job, now):
    expected = make_job(job["run_id"], job["arm"], job["phase"], job["limit_seconds"],
                        job["owner_tag"], job["issued_unix"])
    require(canonical_json(job) == canonical_json(expected)
            and job["issued_unix"] <= now < job["deadline_unix"], "Unexpected job fields or expired lease")


def verify_gates(job, prerequisite, pin, *, bundle, wheel_lock):
    require(isinstance(pin, str) and PIN.fullmatch(pin), "Missing verified prerequisite")
    verified = read(prerequisite, pin, canonical=job["phase"] == "train")
    if job["phase"] == "probe":
        require(verified["arm"] == "Oracle" and verified["oracle_diagnostic_only"] is True
                and verified["simulation"] is False and verified["cases"] == 80,
                "Oracle run not verified or closed")
        close = read(prerequisite.parent / "close.json", verified["modal"]["close.json"], canonical=False)
        require((close["workspace"], close["environment"]) == (WORKSPACE, ENVIRONMENT)
                and close["stop_confirmed"] is True and type(close["tasks"]) is int and close["tasks"] == 0
                and close["failure"] is None, "Oracle run not verified or closed")
    else:
        estimate = verified["training_estimate"]
        scope = ("run_id", "workspace", "environment", "seed", "bundle_sha256", "source_sha256", "lock_sha256")
        require(verified["schema"] == PROBE_SCHEMA and verified["verified_v2_modal_probe"] is True
                and verified["provider"] == "modal" and verified["phase"] == "probe" and verified["arm"] == "C4"
                and verified["resume_verified"] is True and verified["training_completed"] is False
                and all(verified[key] == job[key] for key in scope)
                and estimate["admissible"] is True and estimate["probe_sha256"] == verified["probe_sha256"]
                and estimate["arms"][job["arm"]]["estimated_seconds"] <= job["limit_seconds"],
                "Missing real T4 probe or insufficient time for the registered arm")
    for path, expected in ((wheel_lock, LOCK_PIN), (bundle, BUNDLE_PIN), (RUNNER, RUNNER_PIN)):
        _assert_no_links(path)
        require(path.is_file() and path.stat().st_nlink == 1 and file_sha(path) == expected,
                f"Training input differs from its pin: {path.name}")
    require(source_pin() == SOURCE_PIN, "Training source differs from its pin")


def file_list(files):
    require(type(files) is dict and 0 < len(files) <= 220
            and len({name.casefold() for name in files if isinstance(name, str)}) == len(files),
            "Invalid artifact inventory")
    for name, pin in files.items():
        require(valid_file(name) and isinstance(pin, str) and PIN.fullmatch(pin), "Unexpected artifact or hash")


def resolve_pointer(envelope, volume, job, app_id):
    """Verify every retrieved byte against a pin returned directly over RPC."""
    require(envelope.get("schema") == "modal-t4-finished/1"
            and envelope.get("app_id") == app_id and envelope.get("owner_tag") == job["owner_tag"],
            "Unexpected training reply")
    raw = b"".join(volume.read_file(f"{job['owner_tag']}/finished.json"))
    require(0 < len(raw) < 100_000 and digest(raw) == envelope["finished_sha256"],
            "Provider result differs from RPC pin")
    import json
    from .task_process import pointer
    result = json.loads(raw)
    require(envelope == pointer(result), "Different worker or receipt")
    return result


def verify_rpc(meta, job, app_id, runner_pin):
    name = "gpu-probe.json" if job["phase"] == "probe" else "run-receipt.json"
    require(meta["success"] is True and meta["app_id"] == app_id and meta["owner_tag"] == job["owner_tag"]
            and meta["runner_sha256"] == runner_pin and meta["job_sha256"] == digest(canonical_json(job))
            and re.fullmatch(r"ta-[A-Za-z0-9_-]+", meta["task_id"]), "Incomplete or unregistered GPU response")
    file_list(meta["files"])
    require(name in meta["files"], "Missing GPU receipt")


def download(volume, prefix, target, files):
    file_list(files)
    _assert_safe_directory(target.parent)
    target.mkdir(exist_ok=True)
    _assert_safe_directory(target)
    for name, pin in files.items():
        path = target / name
        path.parent.mkdir(exist_ok=True)
        _assert_safe_directory(path.parent)
        if path.exists() or path.is_symlink():
            _assert_no_links(path)
        if not path.exists():
            partial = path.with_name(f"{path.name}.{uuid.uuid4().hex}.partial")
            try:
                with partial.open("xb") as stream:
                    volume.read_file_into_fileobj(f"{prefix}/{name}", stream)
                require(file_sha(partial) == pin, "Bad download hash")
                # Keep existing evidence immutable even if two processes retrieve the same task.
                try:
                    path.hardlink_to(partial)
                except FileExistsError:
                    pass
            finally:
                partial.unlink(missing_ok=True)
        require(path.is_file() and path.stat().st_nlink == 1 and file_sha(path) == pin,
                "Unexpected existing result")


COMPONENTS = ("task_process.py", "restart_store.py", "resume_train.py")


def component_pins():
    return {name: file_sha(ROOT / name) for name in COMPONENTS}


def attempt_prefix(reply, job, components):
    attempts = reply.get("attempts")
    require(isinstance(attempts, list) and 1 <= len(attempts) <= 3
            and reply["exit_code"] == 0 and reply["success"] is True
            and reply["output_task"] == reply["task_id"] == attempts[-1]["task_id"]
            and [r["started_unix"] for r in attempts] == sorted(r["started_unix"] for r in attempts)
            and reply["component_pins"] == components
            and len({r["task_id"] for r in attempts}) == len(attempts),
            "Invalid task history")
    for record in attempts:
        require(all(record[k] == reply[k] for k in ("owner_tag", "app_id", "job_sha256",
                                                     "runner_sha256", "component_pins"))
                and re.fullmatch("ta-[a-zA-Z0-9_-]{8,64}", record["task_id"])
                and job["issued_unix"] <= record["started_unix"] <= reply["finished_unix"] <= job["deadline_unix"],
                "Unverified task restart")
    require(min(r["started_unix"] for r in attempts) == reply["initial_start_unix"] < job["issued_unix"] + 1800
            and max(r["started_unix"] for r in attempts) == reply["started_unix"]
            and any(r["started_unix"] == reply["started_unix"] and r["task_id"] == reply["task_id"]
                    for r in attempts), "Result is not from the final task")
    return reply["output_task"] + "/"


def resources(modal, owner, seconds, *, bundle, wheel_lock):
    volume = modal.Volume.from_name(VOLUME, environment_name=ENVIRONMENT, create_if_missing=True)
    app = modal.App(f"vla-train-{owner}", include_source=False, tags={"vla-owner": owner})
    fetch = (
        "from huggingface_hub import snapshot_download;from pathlib import Path;"
        f"snapshot_download(repo_id={qlora.MODEL!r},revision={qlora.REVISION!r},"
        f"token=False,local_dir='/tmp/qwen-incoming',allow_patterns={tuple(qlora.BASE_FILES)!r});"
        "dst=Path('/opt/qwen');dst.mkdir();"
        f"[(Path('/tmp/qwen-incoming')/n).rename(dst/n) for n in {tuple(qlora.BASE_FILES)!r}]"
    )
    image = (
        modal.Image.debian_slim(python_version="3.11")
        .apt_install("libgomp1")
        .add_local_file(wheel_lock, "/opt/vla/cu124-lock.txt", copy=True)
        .run_commands(
            "python -m venv /opt/train",
            "/opt/train/bin/python -m pip install --no-cache-dir --disable-pip-version-check "
            "--only-binary=:all: --require-hashes --no-deps -r /opt/vla/cu124-lock.txt",
            "/opt/train/bin/python -m pip check",
            f'HF_HUB_DISABLE_TELEMETRY=1 /opt/train/bin/python -c "{fetch}"',
        )
    )
    for name in kaggle_synthetic.SOURCES:
        image = image.add_local_file(SOURCE / f"{name}.py", f"/opt/vla/VietLawAssist_Cloud_V2/training/v3/{name}.py")
    image = (
        image.add_local_file(RUNNER, "/opt/vla/modal_train.py")
        .add_local_file(bundle, "/opt/vla/bundle.zip")
        .add_local_file(ROOT / "checkpoint_mirror.py", "/opt/vla/checkpoint_mirror.py")
    )

    components = component_pins()
    for name in components:
        image = image.add_local_file(ROOT / name, "/opt/vla/" + name)

    @app.function(
        image=image, name="train_one", gpu="T4", cpu=(2, 2), memory=(12288, 12288),
        min_containers=0, max_containers=1, scaledown_window=5, serialized=True,
        include_source=False, retries=0, timeout=seconds, startup_timeout=600,
        volumes={"/results": volume}, block_network=True,
    )
    def train_one(job_bytes, job_pin, runner_pin, mirror_pin, expected_app):
        import hashlib
        import json
        import os
        from pathlib import Path
        import sys
        import time

        def file_pin(path):
            with path.open("rb") as stream:
                return hashlib.file_digest(stream, "sha256").hexdigest()

        job = json.loads(job_bytes)
        path = Path("/opt/vla")
        if (hashlib.sha256(job_bytes).hexdigest() != job_pin or owner != job["owner_tag"]
                or file_pin(path / "modal_train.py") != runner_pin
                or any(file_pin(path / name) != pin for name, pin in components.items())
                or file_pin(path / "checkpoint_mirror.py") != mirror_pin
                or os.environ.get("MODAL_APP_ID", expected_app) != expected_app
                or not os.environ.get("MODAL_TASK_ID")):
            raise ValueError("Unverified worker")
        if job["deadline_unix"] - time.time() - 35 < 300:
            raise TimeoutError("Insufficient time left")
        sys.path.insert(0, str(path))
        from task_process import execute, pointer

        meta = dict(job_sha256=job_pin, owner_tag=owner, app_id=expected_app, task_id=os.environ["MODAL_TASK_ID"],
                    runner_sha256=runner_pin, component_pins=components, started_unix=int(time.time()))
        return pointer(execute(job, job_bytes, meta, volume))

    return app, train_one, volume
