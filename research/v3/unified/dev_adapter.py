"""Intake Kaggle V2 exports and verify pinned V2 handoffs for D80."""
from __future__ import annotations

import argparse
from hashlib import sha256
from math import ceil, isfinite, prod
from pathlib import Path
from tempfile import TemporaryDirectory

from VietLawAssist_Cloud_V2.training.v3 import kaggle_job, kaggle_release, qlora, registration
from VietLawAssist_Cloud_V2.training.v3.checkpoint import (
    _assert_no_links, _assert_safe_directory, _is_digest, _read_file, canonical_json, read_checkpoint,
)
from . import dev_worker
from .judge_schema import strict_json


RECEIPT_NAME = "receipt.json"
RECIPES = {"C3": "SFT", "C4": "RAFT-SFT"}
WEIGHTS = "adapter_model.safetensors"
CONFIG = "adapter_config.json"
ORIGIN = "kaggle_v2_t4"
RECEIPT_PINS = {
    "bundle_sha256", "run_receipt_sha256", "checkpoint_sha256", "registration_sha256",
    "original_quota_sha256", "active_quota_receipt_sha256", "training_source_sha256",
    "adapter_sha256", "adapter_config_sha256", "tokenizer_sha256",
}
RECEIPT_FIELDS = RECEIPT_PINS | {
    "format", "plan", "origin", "arm", "seed", "training_recipe", "data_version", "repository",
    "revision", "run_id", "step", "epoch", "validation_mean_nll",
}


def _pinned_json(path: Path, pin: str, description: str) -> dict:
    raw = _read_file(path)
    if len(raw) > 2 * 1024 * 1024 or not _is_digest(pin) or sha256(raw).hexdigest() != pin:
        raise ValueError(f"{description} digest or size mismatch")
    value = strict_json(raw.decode("utf-8"))
    if not isinstance(value, dict) or canonical_json(value) != raw:
        raise ValueError(f"invalid {description} format")
    return value


def _validate_arm_seed(arm: str, seed: int) -> None:
    if arm not in RECIPES or type(seed) is not int or seed not in dev_worker.SEEDS:
        raise ValueError("unregistered D80 adapter arm or seed")


def adapter_shapes() -> dict[str, tuple[int, int]]:
    # Linear dimensions for the pinned Qwen2.5-7B-Instruct config, with LoRA rank 16.
    hidden, intermediate, kv = 3584, 18944, 512
    projections = {
        "self_attn.q_proj": (hidden, hidden), "self_attn.k_proj": (hidden, kv),
        "self_attn.v_proj": (hidden, kv), "self_attn.o_proj": (hidden, hidden),
        "mlp.gate_proj": (hidden, intermediate), "mlp.up_proj": (hidden, intermediate),
        "mlp.down_proj": (intermediate, hidden),
    }
    result = {}
    for layer in range(28):
        for projection, (in_features, out_features) in projections.items():
            path = f"base_model.model.model.layers.{layer}.{projection}"
            result[f"{path}.lora_A.weight"] = (16, in_features)
            result[f"{path}.lora_B.weight"] = (out_features, 16)
    return result


def validate_safetensors(path: Path) -> None:
    """Check the tensor inventory and metadata without allocating tensors."""
    from safetensors import SafetensorError, safe_open

    expected = adapter_shapes()
    try:
        with safe_open(str(path), framework="np") as handle:
            if set(handle.keys()) != expected.keys():
                raise ValueError("unexpected LoRA tensor inventory")
            for key, shape in expected.items():
                tensor = handle.get_slice(key)
                if tensor.get_dtype() != "F32" or tuple(tensor.get_shape()) != shape:
                    raise ValueError("unexpected LoRA tensor dtype or shape")
    except SafetensorError as exc:
        raise ValueError("invalid LoRA safetensors bytes") from exc


def _nonnegative(value: object) -> bool:
    return type(value) in (int, float) and isfinite(value) and value >= 0


def _verify_update(row: dict, *, provider: str = "Kaggle") -> None:
    norms = row.get("group_norms")
    if (
        not isinstance(norms, dict) or set(norms) != set(qlora.TARGETS)
        or not all(_nonnegative(value) and value > 0 for value in norms.values())
        or not all(_nonnegative(row.get(key)) for key in (
            "mean_nll", "gradient_norm", "seconds", "tokens_per_second", "learning_rate"
        ))
        or row["gradient_norm"] <= 0 or row["seconds"] <= 0 or row["tokens_per_second"] <= 0
    ):
        raise ValueError(f"invalid {provider} optimizer telemetry")
    if (
        any(type(row.get(key)) is not int for key in (
            "target_tokens", "tokens", "vram_peak_bytes", "vram_reserved_bytes"
        ))
        or not 0 < row["target_tokens"] <= row["tokens"]
        or not 0 < row["vram_peak_bytes"] <= row["vram_reserved_bytes"]
    ):
        raise ValueError(f"missing or invalid {provider} GPU telemetry")


def _verify_run(receipt: dict, frozen, pair: dict, arm: str, checkpoint_sha256: str,
                *, provider: str = "Kaggle") -> dict:
    expected_fields = {
        "best", "last", "training", "validation", "early_stop", "trainable_parameters", "run_id", "arm",
        "registration_sha256", "config_sha256", "dev_candidates", "active_quota_receipt_sha256", "elapsed_seconds",
    }
    if (
        set(receipt) != expected_fields or not _is_digest(receipt["active_quota_receipt_sha256"])
        or not _nonnegative(receipt["elapsed_seconds"]) or receipt["elapsed_seconds"] <= 0
    ):
        raise ValueError(f"invalid completed {provider} run receipt")
    identity = pair[arm]
    if (
        (receipt["arm"], receipt["run_id"], receipt["registration_sha256"], receipt["config_sha256"])
        != (arm, identity["run_id"], registration.registration_pin(pair), identity["config_sha256"])
    ):
        raise ValueError(f"{provider} run registration differs from the pinned training inputs")
    plan = qlora.schedule(frozen.config["train"], frozen.recipe)
    training, validation = receipt["training"], receipt["validation"]
    if not isinstance(training, list) or not all(isinstance(row, dict) for row in training):
        raise ValueError(f"invalid {provider} training steps")
    if (
        not 1 <= len(training) <= len(plan)
        or [(row.get("step"), row.get("epoch")) for row in training]
        != [(step.step, step.epoch) for step in plan[:len(training)]]
    ):
        raise ValueError(f"{provider} training steps differ from the registered schedule")
    for row in training:
        _verify_update(row, provider=provider)
    if (
        not isinstance(validation, list) or not validation
        or not all(isinstance(row, dict) and set(row) == {"step", "mean_nll", "manifest_sha256"}
                   for row in validation)
        or [row["step"] for row in validation] != [s.step for s in plan[:len(training)] if s.validate]
        or validation[-1]["step"] != len(training)
    ):
        raise ValueError(f"missing or invalid validation boundaries in {provider} run")
    shortlist = registration.shortlist(validation)
    losses = [row["mean_nll"] for row in validation]
    best_index, early_stop = qlora.selection(losses)
    if (
        receipt["best"] != validation[best_index] or receipt["last"] != validation[-1]
        or receipt["early_stop"] is not early_stop
        or (len(training) < len(plan) and not early_stop)
        or any(qlora.selection(losses[:size])[1] for size in range(1, len(losses)))
        or type(receipt["trainable_parameters"]) is not int
        or receipt["trainable_parameters"] != sum(map(prod, adapter_shapes().values()))
    ):
        raise ValueError(f"{provider} receipt does not match the registered stopping condition or parameters")
    matching = [row for row in shortlist if row["manifest_sha256"] == checkpoint_sha256]
    if receipt["dev_candidates"] != shortlist or len(matching) != 1:
        raise ValueError("checkpoint is missing from the registered validation shortlist")
    return matching[0]


def _verify_serving_files(root: Path, data: dict) -> None:
    config = _pinned_json(root / CONFIG, data["adapter_config_sha256"], "adapter configuration")
    if (
        type(config.get("r")) is not int or config["r"] != 16
        or config.get("lora_dropout") != .05
    ):
        raise ValueError("adapter configuration differs from the registered recipe")
    _assert_no_links(root / WEIGHTS)
    if (root / WEIGHTS).stat().st_nlink != 1:
        raise ValueError("invalid linked adapter weights")
    dev_worker.verify_adapter(root, data["adapter_sha256"], data["adapter_config_sha256"])


def verify_adapter_receipt(receipt_path: Path, receipt_sha256: str, *, arm: str, seed: int) -> dict:
    """Verify the separately pinned handoff and every file the research worker receives."""
    _validate_arm_seed(arm, seed)
    root = _assert_safe_directory(receipt_path.parent)
    if receipt_path.name != RECEIPT_NAME or {p.name for p in root.iterdir()} != {RECEIPT_NAME, WEIGHTS, CONFIG}:
        raise ValueError("unexpected D80 adapter inventory")
    data = _pinned_json(receipt_path, receipt_sha256, "D80 adapter receipt")
    if (data.get("arm"), data.get("seed")) != (arm, seed) or type(data.get("seed")) is not int:
        raise ValueError("D80 adapter receipt differs from the requested arm or seed")
    if data.get("origin") == "colab_v2_t4":
        from .dev_colab_adapter import verify_exported_receipt

        return verify_exported_receipt(root, data, arm=arm, seed=seed)
    if data.get("origin") == "modal_v2_t4":
        from .dev_modal_adapter import verify_exported_receipt

        return verify_exported_receipt(root, data, arm=arm, seed=seed)
    plan = qlora.schedule(448, qlora.Recipe("V2", seed, "T4"))
    allowed = {(s.step, s.epoch) for s in plan if s.validate}
    if (
        set(data) != RECEIPT_FIELDS or type(data["format"]) is not int or data["format"] != 1
        or (data["plan"], data["origin"], data["training_recipe"], data["data_version"],
            data["repository"], data["revision"]) != (
                kaggle_release.PLAN, ORIGIN, RECIPES[arm], "V2", qlora.MODEL, qlora.REVISION
            )
        or not all(_is_digest(data.get(key)) for key in RECEIPT_PINS)
        or not isinstance(data["run_id"], str) or not data["run_id"].endswith("-" + arm)
        or type(data["step"]) is not int or type(data["epoch"]) is not int
        or (data["step"], data["epoch"]) not in allowed
        or not _nonnegative(data["validation_mean_nll"])
    ):
        raise ValueError("invalid D80 adapter provenance")
    _verify_serving_files(root, data)
    return data


def intake(
    *, bundle: Path, bundle_sha256: str, run_id: str, original_quota_sha256: str, run_receipt: Path,
    run_receipt_sha256: str, checkpoint: Path, checkpoint_sha256: str, arm: str, seed: int, output: Path,
) -> str:
    """Verify Kaggle readback and publish only immutable inference artifacts."""
    _validate_arm_seed(arm, seed)
    if output.exists() or output.is_symlink():
        raise ValueError("adapter output already exists")
    if not _is_digest(original_quota_sha256) or not _is_digest(checkpoint_sha256):
        raise ValueError("original quota receipt and checkpoint digests are required")
    frozen = kaggle_release.read_frozen(bundle, bundle_sha256, kaggle_job.QWEN_EOS_ID)
    if (frozen.recipe.version, frozen.recipe.seed, frozen.recipe.gpu, frozen.recipe.rank) != ("V2", seed, "T4", 16):
        raise ValueError("V2 training bundle differs from the registered D80 arm or seed")
    if frozen.verification["spot_checked"] < ceil(.15 * len(frozen.pairs.rows)):
        raise ValueError("training bundle lacks the required spot-check sample")
    pair = kaggle_job.identities(frozen, run_id=run_id, budget_sha256=original_quota_sha256)
    completed = _pinned_json(run_receipt, run_receipt_sha256, "Kaggle run receipt")
    chosen = _verify_run(completed, frozen, pair, arm, checkpoint_sha256)
    identity = pair[arm]
    restored = read_checkpoint(checkpoint, identity, expected_manifest_sha256=checkpoint_sha256)
    if (
        set(restored.state_files) != {WEIGHTS, CONFIG, "state.json", "state.safetensors"}
        or restored.step != chosen["step"]
        or restored.epoch != qlora.schedule(frozen.config["train"], frozen.recipe)[restored.step - 1].epoch
    ):
        raise ValueError("checkpoint state or counters differ from the validation shortlist")
    data = {
        "format": 1, "plan": kaggle_release.PLAN, "origin": ORIGIN, "arm": arm, "seed": seed,
        "training_recipe": RECIPES[arm], "data_version": "V2", "repository": qlora.MODEL, "revision": qlora.REVISION,
        "run_id": completed["run_id"], "step": restored.step, "epoch": restored.epoch,
        "validation_mean_nll": chosen["mean_nll"], "bundle_sha256": bundle_sha256,
        "run_receipt_sha256": run_receipt_sha256, "checkpoint_sha256": checkpoint_sha256,
        "registration_sha256": completed["registration_sha256"],
        "original_quota_sha256": original_quota_sha256,
        "active_quota_receipt_sha256": completed["active_quota_receipt_sha256"],
        "training_source_sha256": identity["code_sha"], "tokenizer_sha256": identity["tokenizer_sha256"],
        "adapter_sha256": sha256(restored.state_files[WEIGHTS]).hexdigest(),
        "adapter_config_sha256": sha256(restored.state_files[CONFIG]).hexdigest(),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    parent = _assert_safe_directory(output.parent)
    with TemporaryDirectory(dir=parent) as scratch:
        publishing = Path(scratch) / "adapter"
        publishing.mkdir()
        for filename in (WEIGHTS, CONFIG):
            (publishing / filename).write_bytes(restored.state_files[filename])
        validate_safetensors(publishing / WEIGHTS)
        raw = canonical_json(data)
        pin = sha256(raw).hexdigest()
        receipt = publishing / RECEIPT_NAME
        receipt.write_bytes(raw)
        verify_adapter_receipt(receipt, pin, arm=arm, seed=seed)
        publishing.rename(output)
    return pin


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("bundle", "run-receipt", "checkpoint", "output"):
        parser.add_argument("--" + option, required=True, type=Path)
    for option in ("bundle-sha256", "run-id", "original-quota-sha256", "run-receipt-sha256", "checkpoint-sha256"):
        parser.add_argument("--" + option, required=True)
    parser.add_argument("--arm", choices=tuple(RECIPES), required=True)
    parser.add_argument("--seed", choices=sorted(dev_worker.SEEDS), type=int, required=True)
    args = parser.parse_args()
    try:
        pin = intake(**vars(args))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(pin)


if __name__ == "__main__":
    main()
