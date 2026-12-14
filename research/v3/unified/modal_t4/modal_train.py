"""Run the owner-reviewed V2 probe or one registered arm on Modal T4."""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import file_digest, sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import sys
import time

# Isolated Python omits the script directory. Prefer the copy in the pinned image.
ROOT = Path(__file__).resolve().parent
if ROOT.joinpath("VietLawAssist_Cloud_V2").is_dir():
    sys.path.insert(0, str(ROOT))

from VietLawAssist_Cloud_V2.training.v3 import kaggle_job as job, kaggle_release as release
from VietLawAssist_Cloud_V2.training.v3 import qlora, registration
from VietLawAssist_Cloud_V2.training.v3.checkpoint import (
    _assert_no_links, _assert_safe_directory, _is_digest, canonical_json,
)
from VietLawAssist_Cloud_V2.training.v3.preflight import require_single_gpu


WORKSPACE = "vietlawassist-research"
ENVIRONMENT = "vla-v3-research"
JOB_SCHEMA = "vietlaw-modal-t4-job/1"
PROBE_SCHEMA = "vietlaw-modal-t4-probe/1"
TRAIN_SCHEMA = "vietlaw-modal-t4-train/1"
SOURCE_SHA = "58d8acec16ab903c93297ceb31b7ff83256bd08498c4f1d3b685600ff5784e23"
BUNDLE_SHA = "013900428bdf2b0205b7f4ca2b9f6ac48ca6981c63f0e19d643317341c6484a1"
LOCK_SHA = "7f3490763e65f4a829e0956a193a7a5fb45f97b15e8e16bf5b7d699d9a765fc6"
JOB_FIELDS = {
    "schema", "arm", "run_id", "phase", "bundle_sha256", "source_sha256", "lock_sha256",
    "issued_unix", "deadline_unix", "limit_seconds", "owner_tag", "workspace", "environment", "seed",
}


def pin(path):
    _assert_no_links(path)
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("require an ordinary immutable input file")
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def now():
    return int(time.time())


def read_job(path, expected_sha=None):
    _assert_no_links(path)
    if not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size > 4096:
        raise ValueError("invalid Modal admission document")
    raw = path.read_bytes()
    job_sha = sha256(raw).hexdigest()
    value = json.loads(raw)
    if (expected_sha is not None and (not _is_digest(expected_sha) or job_sha != expected_sha)
            or not isinstance(value, dict) or value.keys() != JOB_FIELDS
            or canonical_json(value) != raw):
        raise ValueError("Modal admission differs from the canonical job")
    if (value["schema"] != JOB_SCHEMA or value["workspace"] != WORKSPACE
            or value["environment"] != ENVIRONMENT
            or not isinstance(value["run_id"], str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,92}", value["run_id"])
            or not isinstance(value["owner_tag"], str)
            or not re.fullmatch(r"[a-f0-9]{32}", value["owner_tag"])
            or value["arm"] not in ("C3", "C4") or value["phase"] not in ("probe", "train")
            or value["phase"] == "probe" and value["arm"] != "C4"):
        raise ValueError("invalid Modal project, job or arm")
    if ((value["bundle_sha256"], value["source_sha256"], value["lock_sha256"], value["seed"])
            != (BUNDLE_SHA, SOURCE_SHA, LOCK_SHA, 3407) or type(value["seed"]) is not int):
        raise ValueError("Modal admission differs from the frozen V2 source, wheel lock or seed")
    issued, deadline, limit = (value[key] for key in ("issued_unix", "deadline_unix", "limit_seconds"))
    if any(type(x) is not int for x in (issued, deadline, limit)):
        raise ValueError("Modal time reservation requires integer seconds")
    minimum, maximum = (120, 3600) if value["phase"] == "probe" else (300, 43_200)
    current = now()
    if (not minimum <= limit <= maximum or issued < 0
            or not limit <= deadline - issued <= limit + 1800
            or not issued <= current < min(deadline - 60, issued + 1800)):
        raise ValueError("Modal job is stale, is not active yet, or has an invalid time reservation")
    return value, job_sha


def check_process():
    if ("ipykernel" in sys.modules or not sys.platform.startswith("linux")
            or sys.version_info[:2] != (3, 11) or os.getenv("CUDA_VISIBLE_DEVICES") != "0"
            or os.getenv("WORLD_SIZE", "1") != "1"):
        raise RuntimeError("run Modal training in one isolated Linux Python 3.11 process")
    expected = {**qlora.VERSIONS, "safetensors": "0.5.3", "numpy": "1.26.4"}
    if any(version(package) != pinned for package, pinned in expected.items()):
        raise RuntimeError("Modal wheel versions differ from the frozen training image")


def read_hardware():
    import torch

    count = torch.cuda.device_count()
    if not count == 1:
        raise RuntimeError("expected one visible CUDA device on Modal")
    require_single_gpu(visible_devices="0", detected_count=count, world_size=1)
    name = torch.cuda.get_device_name(0)
    vram = torch.cuda.get_device_properties(0).total_memory // 2**20
    cuda = torch.version.cuda
    if name not in ("Tesla T4", "NVIDIA T4") or not 14 * 1024 <= vram <= 16 * 1024 or cuda != "12.4":
        raise RuntimeError("expected a Modal T4 with 14–16 GiB and CUDA 12.4")
    return {"device": name, "visible_devices": count, "vram_mib": vram, "cuda": cuda}


def verify_frozen(frozen):
    if (frozen.recipe != qlora.Recipe("V2", 3407, "T4")
            or Counter(row.split for row in frozen.pairs.rows) != {"train": 448, "validation": 64}
            or frozen.verification["spot_checked"] < 77):
        raise ValueError("Modal requires the reviewed V2 T4 recipe and roster")


def prepare_output(output, value):
    if (not output.is_absolute() or ".." in output.parts
            or output.parent.name != value["run_id"]
            or output.name not in (f"{value['arm']}-{value['phase']}",
                                   f"{value['arm'].lower()}-{value['phase']}")):
        raise ValueError("use a dedicated pair / arm-phase results directory")
    if output.exists() or output.is_symlink():
        raise FileExistsError("this Modal attempt directory already exists")
    _assert_safe_directory(output.parent.parent)
    output.parent.mkdir(exist_ok=True)
    _assert_safe_directory(output.parent)


def run(job_path, base, output, expected_job_sha=None):
    entered = time.monotonic()
    started = now()
    check_process()
    value, job_sha = read_job(job_path, expected_job_sha)
    arm, phase = value["arm"], value["phase"]
    deadline = entered + value["limit_seconds"]

    def is_live():
        return now() < value["deadline_unix"] and time.monotonic() < deadline

    if job.source_pin() != SOURCE_SHA or pin(ROOT / "cu124-lock.txt") != LOCK_SHA:
        raise ValueError("Modal image source or wheel lock has changed")
    frozen = release.read_frozen(ROOT / "bundle.zip", BUNDLE_SHA, job.QWEN_EOS_ID)
    verify_frozen(frozen)
    pair = job.identities(frozen, run_id=value["run_id"], budget_sha256=job_sha)
    pair_pin = registration.registration_pin(pair)

    def authorize(digest, requested_arm):
        return digest == pair_pin and requested_arm == arm and is_live()

    def live():
        return authorize(pair_pin, arm)

    prepare_output(output, value)
    job.ensure_disk(base, output, fetch=False)
    os.environ["HF_HUB_OFFLINE"] = os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    qlora.require_live(live)
    hardware = read_hardware()
    print("Verified device", hardware["device"], "CUDA", hardware["cuda"], flush=True)
    base_started = time.monotonic()
    qlora.verify_base(base)
    base_verify_seconds = time.monotonic() - base_started
    qlora.require_live(live)
    output.mkdir()
    runner_started = time.monotonic()
    print("Started", arm, phase, value["run_id"], flush=True)
    if phase == "probe":
        data = qlora.partition(frozen.pairs, arm, job.QWEN_EOS_ID)
        plan = qlora.schedule(len(data.train), frozen.recipe)
        if len(plan) != 112:
            raise ValueError("V2 schedule differs from the register")
        result = job._probe_cycle(data, plan, pair[arm], output, live,
                                  lambda: qlora.load_fresh(base, frozen.recipe, len(plan), live))
        if (result.get("gpu_probe") is not True or result.get("resume_verified") is not True
                or result.get("eligible_for_comparison") is not False or result["arm"] != arm):
            raise RuntimeError("Modal probe did not complete on GPU with a restored checkpoint")
        result["run_id"] = value["run_id"]
        schema, name = PROBE_SCHEMA, "gpu-probe.json"
    else:
        result = registration.run_arm(
            pairs=frozen.pairs, recipe=frozen.recipe, eos_id=job.QWEN_EOS_ID, arm=arm,
            identities=pair, expected_pin=pair_pin, authorize=authorize, root=output, base=base,
        )
        if result["run_id"] != pair[arm]["run_id"] or result["arm"] != arm:
            raise ValueError("training receipt is outside the Modal job identity")
        result.update(pair_run_id=value["run_id"], active_quota_receipt_sha256=job_sha)
        schema, name = TRAIN_SCHEMA, "run-receipt.json"

    qlora.require_live(live)
    finished = now()
    end = time.monotonic()
    result.update(
        schema=schema, provider="modal", job_sha256=job_sha, **hardware,
        **{k: value[k] for k in ("bundle_sha256", "source_sha256", "lock_sha256", "owner_tag",
                                 "workspace", "environment", "phase", "seed")},
        started_unix=started, finished_unix=finished, elapsed_seconds=end - entered,
        runner_seconds=end - runner_started, base_verify_seconds=base_verify_seconds,
    )
    raw = canonical_json(result)
    with (output / name).open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    proof_sha = sha256(raw).hexdigest()
    print("Artifact SHA-256", proof_sha, name, flush=True)
    return result, proof_sha


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("job", "base", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--job-sha")
    args = parser.parse_args(argv)
    run(args.job, args.base, args.output, args.job_sha)


if __name__ == "__main__":
    main()
