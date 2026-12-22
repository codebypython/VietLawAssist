"""Verify the D80 handoff from immutable Kaggle V2 checkpoint artifacts."""
import math
from hashlib import sha256
from types import SimpleNamespace

import numpy as np
import pytest
from safetensors.numpy import save

from VietLawAssist_Cloud_V2.training.v3 import kaggle_job, qlora, registration
from VietLawAssist_Cloud_V2.training.v3.checkpoint import canonical_json, write_checkpoint
from research.v3.unified import dev_adapter


def digest(data):
    return sha256(data).hexdigest()


@pytest.fixture
def kaggle_run(tmp_path, monkeypatch, request):
    arm = getattr(request, "param", "C3")
    shapes = {"tiny.lora_A.weight": (16, 2), "tiny.lora_B.weight": (3, 16)}
    monkeypatch.setattr(dev_adapter, "adapter_shapes", lambda: shapes)
    candidate = tmp_path / "downloaded-kaggle-run"
    candidate.mkdir()
    frozen = SimpleNamespace(
        recipe=qlora.Recipe("V2", 3407, "T4"),
        pins={key: "1" * 64 for key in ("verification", "split", "spans", "tokenizer",
                                        "system_prompt", "train", "validation")},
        config={"inputs": {"C3": "2" * 64, "C4": "3" * 64}, "train": 448, "validation": 64},
        sha256="b" * 64, pairs=SimpleNamespace(rows=[None] * 512), verification={"spot_checked": 80},
    )
    monkeypatch.setattr(dev_adapter.kaggle_release, "read_frozen", lambda *args: frozen)
    jobs = kaggle_job.identities(frozen, run_id="pair-run", budget_sha256="c" * 64)
    config = {
        "base_model_name_or_path": qlora.MODEL, "revision": qlora.REVISION, "peft_type": "LORA",
        "task_type": "CAUSAL_LM", "bias": "none", "inference_mode": True, "r": 16, "lora_alpha": 32,
        "lora_dropout": .05, "target_modules": sorted(qlora.TARGETS),
    }
    tensors = {key: np.zeros(shape, dtype=np.float32) for key, shape in shapes.items()}
    checkpoint, pin = write_checkpoint(candidate, jobs[arm], step=84, epoch=2, state_files={
        "adapter_config.json": canonical_json(config), "adapter_model.safetensors": save(tensors),
        "state.json": b"{}\n", "state.safetensors": save({"test": np.array([0])}),
    })
    plan = qlora.schedule(448, frozen.recipe)
    validation = [{"step": step.step, "mean_nll": loss, "manifest_sha256": hash_}
                  for step, loss, hash_ in zip((s for s in plan if s.validate), (3, 2, 1, .99),
                                             ("4" * 64, "5" * 64, pin, "6" * 64))]
    train = [{"step": step.step, "epoch": step.epoch, "target_tokens": 15, "tokens": 65,
              "mean_nll": 1, "gradient_norm": 2.5, "seconds": .5, "tokens_per_second": 130,
              "group_norms": {name: .01 for name in qlora.TARGETS}, "learning_rate": .0001,
              "vram_peak_bytes": 6_000_000_000, "vram_reserved_bytes": 7_000_000_000} for step in plan]
    receipt_path = candidate / "run-receipt.json"
    receipt = {"best": validation[-1], "last": validation[-1], "training": train,
               "validation": validation, "early_stop": False,
               "trainable_parameters": sum(map(math.prod, shapes.values())), "run_id": f"pair-run-{arm}",
               "arm": arm, "registration_sha256": registration.registration_pin(jobs),
               "config_sha256": jobs[arm]["config_sha256"], "dev_candidates": registration.shortlist(validation),
               "active_quota_receipt_sha256": "c" * 64, "elapsed_seconds": 160}
    receipt_path.write_bytes(canonical_json(receipt))
    return SimpleNamespace(
        frozen=frozen, receipt=receipt, args={
            "bundle": tmp_path / "training-bundle.json.gz", "bundle_sha256": frozen.sha256,
            "run_id": "pair-run", "original_quota_sha256": "c" * 64, "run_receipt": receipt_path,
            "run_receipt_sha256": digest(receipt_path.read_bytes()), "checkpoint": checkpoint,
            "checkpoint_sha256": pin, "arm": arm, "seed": 3407, "output": tmp_path / "immutable-adapter",
        },
    )


@pytest.mark.parametrize("kaggle_run", ["C3", "C4"], indirect=True)
def test_exports_only_pinned_serving_files_and_rechecks_before_worker(kaggle_run):
    args = kaggle_run.args
    pin = dev_adapter.intake(**args)
    receipt = args["output"] / "receipt.json"
    arm = args["arm"]
    proof = dev_adapter.verify_adapter_receipt(receipt, pin, arm=arm, seed=3407)
    assert proof["bundle_sha256"] == args["bundle_sha256"]
    assert proof["training_recipe"] == {"C3": "SFT", "C4": "RAFT-SFT"}[arm]
    assert proof["checkpoint_sha256"] == args["checkpoint_sha256"] and proof["step"] == 84
    assert {p.name for p in args["output"].iterdir()} == {
        "receipt.json", "adapter_config.json", "adapter_model.safetensors",
    }
    with pytest.raises(ValueError, match="arm or seed"):
        dev_adapter.verify_adapter_receipt(receipt, pin, arm=("C4" if arm == "C3" else "C3"), seed=3407)
    with pytest.raises(ValueError, match="exists"):
        dev_adapter.intake(**args)
    (args["output"] / "adapter_config.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="adapter configuration digest"):
        dev_adapter.verify_adapter_receipt(receipt, pin, arm=arm, seed=3407)


@pytest.mark.parametrize(("patch", "message"), [
    (lambda receipt: receipt.update(arm="C4"), "registration"),
    (lambda receipt: receipt.update(training=receipt["training"][:3]), "validation boundaries"),
    (lambda receipt: receipt["training"][0].update(vram_peak_bytes=None), "GPU telemetry"),
    (lambda receipt: receipt.update(dev_candidates=receipt["validation"][:2]), "shortlist"),
    (lambda receipt: receipt.update(gpu_probe=True), "Kaggle run receipt"),
    (lambda receipt: receipt.update(early_stop=True), "stopping condition"),
])
def test_reject_probe_partial_and_mismatched_job_artifacts_before_output(kaggle_run, patch, message):
    args = kaggle_run.args
    patch(kaggle_run.receipt)
    raw = canonical_json(kaggle_run.receipt)
    args["run_receipt"].write_bytes(raw)
    with pytest.raises(ValueError, match=message):
        dev_adapter.intake(**{**args, "run_receipt_sha256": digest(raw)})
    assert not args["output"].exists()


def test_reject_a_candidate_from_wrong_release_or_selected_manifest(kaggle_run):
    args = kaggle_run.args
    with pytest.raises(ValueError, match="shortlist"):
        dev_adapter.intake(**{**args, "checkpoint_sha256": "4" * 64})
    with pytest.raises(ValueError, match="arm or seed"):
        dev_adapter.intake(**{**args, "seed": 3408})
    assert not args["output"].exists()


def test_reject_replaced_checkpoint_even_if_receipt_is_valid(kaggle_run):
    args = kaggle_run.args
    (args["checkpoint"] / "adapter_model.safetensors").write_bytes(b"modified")
    with pytest.raises(ValueError, match="member digest"):
        dev_adapter.intake(**args)
    assert not args["output"].exists()


def test_full_qwen_layout_contains_every_lora_pair():
    shapes = dev_adapter.adapter_shapes()
    assert len(shapes) == 28 * 7 * 2
    assert shapes["base_model.model.model.layers.0.self_attn.k_proj.lora_B.weight"] == (512, 16)
    assert shapes["base_model.model.model.layers.27.mlp.down_proj.lora_A.weight"] == (16, 18944)


def test_safetensors_layout_requires_one_exact_tensor_for_each_expected_parameter(tmp_path, monkeypatch):
    shapes = {"layer.lora_A.weight": (16, 2), "layer.lora_B.weight": (3, 16)}
    monkeypatch.setattr(dev_adapter, "adapter_shapes", lambda: shapes)
    path = tmp_path / "weights.safetensors"
    path.write_bytes(save({key: np.zeros(shape, dtype=np.float32) for key, shape in shapes.items()}))
    dev_adapter.validate_safetensors(path)
    path.write_bytes(save({key: np.zeros(shape, dtype=np.float16) for key, shape in shapes.items()}))
    with pytest.raises(ValueError, match="tensor dtype or shape"):
        dev_adapter.validate_safetensors(path)
    path.write_bytes(save({"layer.lora_A.weight": np.zeros((16, 2), dtype=np.float32)}))
    with pytest.raises(ValueError, match="tensor inventory"):
        dev_adapter.validate_safetensors(path)
    path.write_bytes(b"damaged")
    with pytest.raises(ValueError, match="invalid LoRA safetensors"):
        dev_adapter.validate_safetensors(path)
