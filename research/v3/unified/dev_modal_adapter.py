"""Verify Modal T4 V2 exports and stage immutable C3/C4 adapters for D80."""
from __future__ import annotations

import argparse
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from math import ceil
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from VietLawAssist_Cloud_V2.training.v3 import kaggle_job, kaggle_release, qlora
from VietLawAssist_Cloud_V2.training.v3.checkpoint import (
    _assert_safe_directory, _is_digest, canonical_json, read_checkpoint,
)
from . import dev_adapter as dev


ORIGIN = "modal_v2_t4"
JOB = "vietlaw-modal-t4-job/1"
TRAIN = "vietlaw-modal-t4-train/1"
READBACK = "vietlaw-modal-t4-readback/1"
WORKSPACE = "vietlawassist-research"
ENVIRONMENT = "vla-v3-research"
LOCK_SHA256 = "7f3490763e65f4a829e0956a193a7a5fb45f97b15e8e16bf5b7d699d9a765fc6"
BUNDLE_SHA256 = "013900428bdf2b0205b7f4ca2b9f6ac48ca6981c63f0e19d643317341c6484a1"
SEED = 3407
MAX_JOB_SECONDS = 12 * 3600
MAX_START_DELAY = 1800
MAX_METERED_USD = Decimal("21.01")
STOP_NEW_USD = Decimal("16.808")
RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,92}\Z")
STATE_FILES = {dev.WEIGHTS, dev.CONFIG, "state.json", "state.safetensors"}
JOB_FIELDS = {
    "schema", "run_id", "arm", "phase", "bundle_sha256", "source_sha256", "lock_sha256", "issued_unix",
    "deadline_unix", "limit_seconds", "owner_tag", "workspace", "environment", "seed",
}
RUN_EXTRA = {
    "schema", "provider", "job_sha256", "pair_run_id", "bundle_sha256", "source_sha256", "lock_sha256",
    "owner_tag", "workspace", "environment", "phase", "seed", "device", "visible_devices", "vram_mib",
    "cuda", "started_unix", "finished_unix", "runner_seconds", "base_verify_seconds",
}
HANDOFF_PINS = {"modal_job_sha256", "modal_readback_sha256", "modal_lock_sha256"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(raw):
    return sha256(raw).hexdigest()


def read_job(value, *, bundle_pin, run_id, arm, seed):
    require(
        value.keys() == JOB_FIELDS
        and all(type(value[k]) is int for k in ("seed", "issued_unix", "deadline_unix", "limit_seconds"))
        and (value["schema"], value["run_id"], value["arm"], value["phase"], value["bundle_sha256"],
             value["source_sha256"], value["lock_sha256"], value["workspace"], value["environment"], value["seed"])
        == (JOB, run_id, arm, "train", bundle_pin, kaggle_job.source_pin(), LOCK_SHA256, WORKSPACE, ENVIRONMENT, seed)
        and bundle_pin == BUNDLE_SHA256 and seed == SEED
        and isinstance(run_id, str) and RUN_ID.fullmatch(run_id)
        and isinstance(value["owner_tag"], str) and re.fullmatch("[0-9a-f]{32}", value["owner_tag"])
        and 0 <= value["issued_unix"]
        and 300 <= value["limit_seconds"] <= MAX_JOB_SECONDS
        and value["limit_seconds"] <= value["deadline_unix"] - value["issued_unix"]
        <= value["limit_seconds"] + MAX_START_DELAY,
        "Modal job scope or time limit differs from this registered training run",
    )
    return value


def cost(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{1,3}(?:\.\d{1,18}|[Ee]-\d{1,2})?", value):
        raise ValueError("Invalid Modal billing amount")
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("Invalid Modal billing amount") from exc
    require(amount.is_finite() and amount >= 0, "Invalid Modal billing amount")
    return amount


def read_operator(value, job, job_pin):
    expected = dict(
        schema=READBACK, provider="modal", workspace=WORKSPACE, environment=ENVIRONMENT,
        owner_tag=job["owner_tag"], job_sha256=job_pin, arm=job["arm"], run_id=job["run_id"],
        status="completed", provider_state="stopped", tasks=0,
    )
    fields = {"app_id", "task_id", "run_receipt_sha256", "observed_unix", "started_unix", "finished_unix",
              "stopped_unix", "metered_start_usd", "metered_end_usd", "billed_cost_usd"}
    require(
        value.keys() == expected.keys() | fields
        and all(type(value[k]) is type(expected[k]) and value[k] == expected[k] for k in expected)
        and isinstance(value["app_id"], str) and re.fullmatch("ap-[A-Za-z0-9_-]{8,64}", value["app_id"])
        and isinstance(value["task_id"], str) and re.fullmatch("ta-[A-Za-z0-9_-]{8,64}", value["task_id"])
        and _is_digest(value["run_receipt_sha256"])
        and all(type(value[k]) is int for k in ("started_unix", "finished_unix", "stopped_unix", "observed_unix"))
        and job["issued_unix"] <= value["started_unix"]
        < min(job["issued_unix"] + MAX_START_DELAY, job["deadline_unix"] - 60)
        and value["started_unix"] < value["finished_unix"] <= job["deadline_unix"]
        and value["finished_unix"] <= value["stopped_unix"] <= value["observed_unix"],
        "Modal provider readback does not confirm completion and teardown for this job",
    )
    start, end, billed = (cost(value[k]) for k in ("metered_start_usd", "metered_end_usd", "billed_cost_usd"))
    require(billed == 0 and start < STOP_NEW_USD and start <= end <= MAX_METERED_USD,
            "Modal billing exceeds the authorized research scope")
    return value


def _training_result(value, job, job_pin, operator, frozen, pair, checkpoint_pin):
    binding = {
        **{k: job[k] for k in ("arm", "phase", "seed", "workspace", "environment", "owner_tag", "bundle_sha256",
                               "source_sha256", "lock_sha256")},
        "schema": TRAIN, "provider": "modal", "pair_run_id": job["run_id"],
        "job_sha256": job_pin, "active_quota_receipt_sha256": job_pin,
        "started_unix": operator["started_unix"], "finished_unix": operator["finished_unix"],
        "visible_devices": 1, "cuda": "12.4",
    }
    require(all(type(value.get(k)) is type(expected) and value[k] == expected for k, expected in binding.items())
            and RUN_EXTRA <= value.keys()
            and value["device"] in ("Tesla T4", "NVIDIA T4")
            and type(value["vram_mib"]) is int and 14 * 1024 <= value["vram_mib"] <= 16 * 1024,
            "Training receipt differs from the pinned Modal T4 runtime")
    duration = value["finished_unix"] - value["started_unix"] + 1
    elapsed = value.get("elapsed_seconds")
    runner, verify_base = value["runner_seconds"], value["base_verify_seconds"]
    require(all(dev._nonnegative(v) for v in (elapsed, runner, verify_base))
            and 0 < runner and 0 < verify_base and runner + verify_base <= elapsed + .001
            and 0 < elapsed <= min(job["limit_seconds"] + .001, duration),
            "Modal training elapsed time exceeds its registered lease")
    core = {k: v for k, v in value.items() if k not in RUN_EXTRA}
    candidate = dev._verify_run(core, frozen, pair, job["arm"], checkpoint_pin, provider="Modal")
    require(all(row["vram_reserved_bytes"] <= value["vram_mib"] * (1024**2) for row in core["training"]),
            "Modal training memory telemetry exceeds reported T4 capacity")
    return candidate


def verify_exported_receipt(root, data, *, arm, seed):
    """Check the separately pinned inference-only handoff consumed by dev_collect."""
    dev._validate_arm_seed(arm, seed)
    allowed = {(s.step, s.epoch) for s in qlora.schedule(448, qlora.Recipe("V2", seed, "T4")) if s.validate}
    require(data.keys() == dev.RECEIPT_FIELDS | HANDOFF_PINS
            and type(data["format"]) is int and data["format"] == 1 and type(data["seed"]) is int
            and (data["plan"], data["origin"], data["arm"], data["seed"], data["training_recipe"],
                 data["data_version"], data["repository"], data["revision"])
            == (kaggle_release.PLAN, ORIGIN, arm, seed, dev.RECIPES[arm], "V2", qlora.MODEL, qlora.REVISION)
            and all(_is_digest(data[k]) for k in dev.RECEIPT_PINS | HANDOFF_PINS)
            and isinstance(data["run_id"], str) and data["run_id"].endswith("-" + arm)
            and RUN_ID.fullmatch(data["run_id"][:-3])
            and type(data["step"]) is int and type(data["epoch"]) is int
            and (data["step"], data["epoch"]) in allowed and dev._nonnegative(data["validation_mean_nll"])
            and data["original_quota_sha256"] == data["active_quota_receipt_sha256"] == data["modal_job_sha256"]
            and data["training_source_sha256"] == kaggle_job.source_pin()
            and data["modal_lock_sha256"] == LOCK_SHA256
            and data["bundle_sha256"] == BUNDLE_SHA256 and seed == SEED,
            "Invalid Modal D80 adapter provenance")
    dev._verify_serving_files(root, data)
    return data


def intake(*, artifact_root: Path, readback: Path, readback_pin: str, job: Path, job_pin: str,
           bundle: Path, bundle_pin: str, run_id: str, arm: str, seed: int, checkpoint_pin: str,
           output: Path) -> str:
    """Validate externally pinned evidence and publish only weights, config and serving receipt."""
    dev._validate_arm_seed(arm, seed)
    require(not output.exists() and not output.is_symlink(), "Adapter output already exists")
    require(all(_is_digest(pin) for pin in (readback_pin, job_pin, bundle_pin, checkpoint_pin)),
            "Every Modal artifact requires an independent SHA-256")
    root = _assert_safe_directory(artifact_root)
    require(not output.resolve().is_relative_to(root.resolve()) and output.resolve() not in (job.resolve(), readback.resolve()),
            "Keep the inference output outside the downloaded artifacts and operator evidence")
    job_location, operator_location = (path.resolve(strict=True) for path in (job, readback))
    require(job_location != operator_location
            and not any(path.is_relative_to(root.resolve()) for path in (job_location, operator_location)),
            "Modal job and operator readback must be stored outside the downloaded artifacts")
    job_scope = read_job(dev._pinned_json(job, job_pin, "Modal job"), bundle_pin=bundle_pin,
                         run_id=run_id, arm=arm, seed=seed)
    operator = read_operator(dev._pinned_json(readback, readback_pin, "Modal operator readback"), job_scope, job_pin)
    run_pin = operator["run_receipt_sha256"]
    result = dev._pinned_json(root / "run-receipt.json", run_pin, "Modal run receipt")
    frozen = kaggle_release.read_frozen(bundle, bundle_pin, kaggle_job.QWEN_EOS_ID)
    require((frozen.recipe.version, frozen.recipe.seed, frozen.recipe.gpu, frozen.recipe.rank,
             frozen.config["train"], frozen.config["validation"]) == ("V2", seed, "T4", 16, 448, 64)
            and frozen.verification["spot_checked"] >= ceil(.15 * len(frozen.pairs.rows)),
            "V2 bundle differs from the registered T4 recipe or owner review")
    pair = kaggle_job.identities(frozen, run_id=run_id, budget_sha256=job_pin)
    identity = pair[arm]
    chosen = _training_result(result, job_scope, job_pin, operator, frozen, pair, checkpoint_pin)
    restored = read_checkpoint(root / f"step-{chosen['step']:06d}", identity, expected_manifest_sha256=checkpoint_pin)
    require(restored.state_files.keys() == STATE_FILES and restored.step == chosen["step"]
            and restored.epoch == qlora.schedule(448, frozen.recipe)[restored.step - 1].epoch,
            "Checkpoint differs from the registered validation candidate")
    data = dict(
        format=1, plan=kaggle_release.PLAN, origin=ORIGIN, arm=arm, seed=seed, training_recipe=dev.RECIPES[arm],
        data_version="V2", repository=qlora.MODEL, revision=qlora.REVISION, run_id=identity["run_id"],
        step=restored.step, epoch=restored.epoch, validation_mean_nll=chosen["mean_nll"], bundle_sha256=bundle_pin,
        run_receipt_sha256=run_pin, checkpoint_sha256=checkpoint_pin, registration_sha256=result["registration_sha256"],
        original_quota_sha256=job_pin, active_quota_receipt_sha256=job_pin, training_source_sha256=identity["code_sha"],
        tokenizer_sha256=identity["tokenizer_sha256"], adapter_sha256=digest(restored.state_files[dev.WEIGHTS]),
        adapter_config_sha256=digest(restored.state_files[dev.CONFIG]), modal_job_sha256=job_pin,
        modal_readback_sha256=readback_pin, modal_lock_sha256=job_scope["lock_sha256"],
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    parent = _assert_safe_directory(output.parent)
    reservation = parent / f".{output.name}.modal-intake.lock"
    reservation.mkdir()
    try:
        with TemporaryDirectory(dir=parent) as temporary:
            publishing = Path(temporary) / "adapter"
            publishing.mkdir()
            for name in (dev.WEIGHTS, dev.CONFIG):
                (publishing / name).write_bytes(restored.state_files[name])
            dev.validate_safetensors(publishing / dev.WEIGHTS)
            raw = canonical_json(data)
            pin = digest(raw)
            receipt = publishing / dev.RECEIPT_NAME
            receipt.write_bytes(raw)
            dev.verify_adapter_receipt(receipt, pin, arm=arm, seed=seed)
            require(not output.exists() and not output.is_symlink(), "Adapter output already exists")
            publishing.rename(output)
    finally:
        reservation.rmdir()
    return pin


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ("artifact-root", "job", "readback", "bundle", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    for name in ("job-pin", "readback-pin", "bundle-pin", "checkpoint-pin", "run-id"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--arm", choices=tuple(dev.RECIPES), required=True)
    parser.add_argument("--seed", type=int, required=True)
    try:
        print(intake(**vars(parser.parse_args())))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
