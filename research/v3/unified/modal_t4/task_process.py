"""Bound replay of one registered, time-limited training invocation on Modal."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

BINDING = ("owner_tag", "app_id", "job_sha256", "runner_sha256", "component_pins")


def write_record(path, data):
    with path.open("x", encoding="utf8") as stream:
        json.dump(data, stream, ensure_ascii=False, sort_keys=True, allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())


def pointer(record):
    """Only return the small checksum envelope. The full inventory stays on the private Volume."""
    raw = json.dumps(record, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
    name = "run-receipt.json" if "run-receipt.json" in record["files"] else "gpu-probe.json"
    return dict(schema="modal-t4-finished/1", owner_tag=record["owner_tag"], app_id=record["app_id"],
                task_id=record["task_id"], job_sha256=record["job_sha256"],
                finished_sha256=hashlib.sha256(raw).hexdigest(), artifact_sha256=record["files"][name])


def begin(prefix, meta, issued):
    """Only an exact replay of this job/app may enter an existing directory."""
    task = meta["task_id"]
    if not re.fullmatch("ta-[a-zA-Z0-9_-]{8,64}", task) or meta["started_unix"] < issued:
        raise ValueError("Unrecognized provider task or clock")
    start = prefix / "start.json"
    attempts = prefix / "attempts"
    if prefix.is_symlink():
        raise ValueError("Unsafe job directory")
    if not start.exists():
        if prefix.exists() or meta["started_unix"] >= issued + 1800:
            raise ValueError("Unknown directory or expired startup window")
        prefix.mkdir()
        attempts.mkdir()
        write_record(start, meta)
    first = json.loads(start.read_bytes())
    if (not issued <= first["started_unix"] < issued + 1800
            or first["started_unix"] > meta["started_unix"]
            or any(first[k] != meta[k] for k in BINDING)):
        raise ValueError("Different app, input or code on restart")
    final = prefix / "finished.json"
    if final.exists():
        reply = json.loads(final.read_bytes())
        if (any(reply[k] != meta[k] for k in BINDING)
                or not re.fullmatch("ta-[a-zA-Z0-9_-]{8,64}", reply["task_id"])
                or not (attempts / (reply["task_id"] + ".json")).is_file()
                or reply["success"] is not True or reply["exit_code"] != 0
                or not first["started_unix"] <= reply["finished_unix"] <= meta["started_unix"]):
            raise ValueError("Unconfirmed earlier result")
        return first["started_unix"], reply
    stamp = attempts / (task + ".json")
    if stamp.exists() or len(list(attempts.glob("*.json"))) >= 3:
        raise ValueError("Duplicate task or preemption limit reached")
    write_record(stamp, meta)
    return first["started_unix"], None


def execute(job, job_bytes, meta, volume, *, path=Path("/opt/vla"), mount=Path("/results")):
    from checkpoint_mirror import publish
    from restart_store import snapshot, recover

    prefix = mount.resolve(strict=True) / meta["owner_tag"]
    initial, reply = begin(prefix, meta, job["issued_unix"])
    if reply is not None:
        return reply
    volume.commit()
    scratch = Path(tempfile.mkdtemp(prefix="training-", dir="/tmp")).resolve(strict=True)
    location = Path(job["run_id"]) / f"{job['arm']}-{job['phase']}"
    destination = scratch / location
    destination.parent.mkdir()
    job_file = scratch / "vla-job.json"
    job_file.write_bytes(job_bytes)
    resume = scratch / "resume"
    training = job["phase"] == "train"
    marker = prefix / "progress"
    cursor = recover(marker, resume, meta["job_sha256"]) if training else 0
    print("Verified training cursor", cursor, "task", meta["task_id"], flush=True)
    env = {key: value for key, value in os.environ.items() if key in (
        "LANG", "PATH", "LD_LIBRARY_PATH", "NVIDIA_DRIVER_CAPABILITIES", "NVIDIA_VISIBLE_DEVICES", "HOME",
    )}
    env.update(CUDA_VISIBLE_DEVICES="0", WORLD_SIZE="1", PYTHONUTF8="1", OMP_NUM_THREADS="2",
               HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    runner = "resume_train.py" if training else "modal_train.py"
    args = ["/opt/train/bin/python", "-I", "-B", str(path / runner), "--job", str(job_file),
            "--job-sha", meta["job_sha256"], "--base", "/opt/qwen", "--output", str(destination)]
    if training:
        args.extend(["--resume-root", str(resume), "--initial-start", str(initial)])
    with subprocess.Popen(args, env=env, cwd=path) as process:
        try:
            while process.poll() is None:
                remaining = job["deadline_unix"] - time.time() - 60
                if remaining < 1:
                    raise TimeoutError("End of T4 reservation")
                try:
                    process.wait(timeout=min(remaining, 12))
                except subprocess.TimeoutExpired:
                    if training and destination.is_dir():
                        new = snapshot(destination, marker, meta["job_sha256"], meta["task_id"])
                        if cursor < new:
                            volume.commit()
                            cursor = new
                            print("Checkpoint and telemetry committed", cursor, flush=True)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    if process.returncode != 0:
        raise RuntimeError(f"GPU runner exited with code {process.returncode}")
    if training:
        new = snapshot(destination, marker, meta["job_sha256"], meta["task_id"])
        if new > cursor:
            volume.commit()
        receipt = json.loads((destination / "run-receipt.json").read_bytes())
        if new != len(receipt["training"]):
            raise RuntimeError("Training result differs from last durable checkpoint")
    result = prefix / meta["task_id"] / location
    files = publish(destination, result)
    meta.update(success=True, exit_code=0, files=files, finished_unix=int(time.time()),
                initial_start_unix=initial, attempts=sorted(
                    (json.loads(p.read_bytes()) for p in (prefix / "attempts").glob("*.json")),
                    key=lambda item: (item["started_unix"], item["task_id"] == meta["task_id"]),
                ), output_task=meta["task_id"])
    write_record(prefix / "finished.json", meta)
    volume.commit()
    return meta
