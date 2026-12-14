"""Derive the private base-AWQ runtime identity from independently pinned inputs."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from . import modal_stage as stage


SCHEMA = "vietlaw-stage-awq-runtime-v1"
MAX_BYTES = 16384
DECODING_FILES = (
    "VietLawAssist_Cloud_V2/backend/app.py",
    "VietLawAssist_Cloud_V2/backend/prompts.py",
    "VietLawAssist_Cloud_V2/deploy/modal_web.py",
)
DECODING = {
    "max_tokens": 2048,
    "exam_temperature": 0.05,
    "free_chat_temperature": 0.4,
    "frequency_penalty": 0.15,
    "include_finish_reason": True,
    "seed": None,
}


def check_payload(payload):
    """Check every Portal-to-worker draft or repair without retaining prompt data."""
    if (set(payload) != {"messages", "temperature", "max_tokens", "frequency_penalty", "include_finish_reason"}
            or type(payload["max_tokens"]) is not int or payload["max_tokens"] != DECODING["max_tokens"]
            or type(payload["temperature"]) is not float
            or payload["temperature"] not in (DECODING["exam_temperature"], DECODING["free_chat_temperature"])
            or type(payload["frequency_penalty"]) is not float
            or payload["frequency_penalty"] != DECODING["frequency_penalty"]
            or payload["include_finish_reason"] is not True):
        raise ValueError("Observed Portal decoding differs from the base AWQ runtime binding")


def _checked_identity(*, package, manifest_sha256, lock, lock_sha256, requirements, retention, retention_sha256):
    # Import here so the CPU and worker can import payload validation without a cycle.
    from . import stage_load, stage_observer, stage_retention

    manifest, linux = stage.contracts(package, manifest_sha256, lock, lock_sha256, requirements)
    gpu = linux["gpu"]
    expected = dict(model=stage.GPU_NAME, revision=stage.GPU_REVISION, image=stage.GPU_IMAGE,
                    worker_sha256=stage.GPU_WORKER_SHA, adapter_id=None)
    if gpu != expected:
        raise ValueError("The operational binding supports only the pinned base AWQ worker")
    files = manifest["files"]
    needed = {stage.GPU_WORKER, *DECODING_FILES}
    if needed - files.keys():
        raise ValueError("The package lacks the pinned AWQ worker or decoding implementation")
    source = (package / "webroot" / stage.GPU_WORKER).read_bytes().replace(b"\r\n", b"\n")
    if sha256(source).hexdigest() != stage.GPU_WORKER_SHA:
        raise ValueError("The packaged and locked AWQ worker sources differ")
    observer_sha = stage.sha256(Path(stage_observer.__file__))
    window = stage_retention.selected_window(retention, retention_sha256, manifest_sha256, lock_sha256, observer_sha)
    result = {
        "schema": SCHEMA, "arm": "C2", "precision": "awq",
        "manifest_sha256": manifest_sha256, "stage_lock_sha256": lock_sha256,
        "linux_requirements_sha256": linux["linux_requirements_sha256"],
        "binding_checker_sha256": stage.sha256(Path(__file__)),
        "observer_sha256": observer_sha, "load_runner_sha256": stage.sha256(Path(stage_load.__file__)),
        "retention_sha256": retention_sha256, "scaledown_seconds": window,
        "worker": {**gpu, "packaged_source_sha256": files[stage.GPU_WORKER]["sha256"],
                   "accelerator": "L4", "min_containers": 0, "concurrency": 4},
        "decoding": dict(DECODING, source_sha256={name: files[name]["sha256"] for name in DECODING_FILES}),
    }
    return result, linux


def _bytes(document):
    return (json.dumps(document, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode()


def prepare(path, **inputs):
    identity, _ = _checked_identity(**inputs)
    encoded = _bytes(identity)
    with path.open("xb") as handle:
        handle.write(encoded)
    return sha256(encoded).hexdigest()


def verify(path, runtime_sha256, **inputs):
    if not re.fullmatch(stage.SHA, runtime_sha256):
        raise ValueError("Malformed runtime binding SHA-256")
    with path.open("rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES or sha256(raw).hexdigest() != runtime_sha256:
        raise ValueError("Runtime binding SHA-256 mismatch")
    expected, linux = _checked_identity(**inputs)
    if raw != _bytes(expected):
        raise ValueError("Runtime binding differs from the pinned package, worker, decoding or retention")
    return expected, linux


def register_verified_worker(app, modal, expires_at, path, runtime_sha256, **inputs):
    """Register the private AWQ class using the same retention choice as the measured runtime."""
    from VietLawAssist_Cloud_V2.deploy import modal_inference as gpu

    binding, _ = verify(path, runtime_sha256, **inputs)
    worker = binding["worker"]
    local = Path(gpu.__file__).read_bytes().replace(b"\r\n", b"\n")
    if ((gpu.MODEL, gpu.MODEL_REVISION, gpu.VLLM_IMAGE) != (worker["model"], worker["revision"], worker["image"])
            or sha256(local).hexdigest() != worker["worker_sha256"]):
        raise ValueError("Local AWQ worker differs from the verified runtime")
    return gpu.register(app, modal, expires_at, scaledown_seconds=binding["scaledown_seconds"])


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ("package", "lock", "requirements", "retention", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    for name in ("manifest-sha256", "lock-sha256", "retention-sha256"):
        parser.add_argument("--" + name, required=True)
    options = vars(parser.parse_args())
    output = options.pop("out")
    print(prepare(output, **options))


if __name__ == "__main__":
    main()
