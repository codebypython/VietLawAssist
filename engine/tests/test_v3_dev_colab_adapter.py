from hashlib import sha256
from math import prod
from dataclasses import asdict
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np
import pytest
from safetensors.numpy import save

from VietLawAssist_Cloud_V2.training.v3 import kaggle_job, qlora, registration
from VietLawAssist_Cloud_V2.training.v3.checkpoint import canonical_json, write_checkpoint
from VietLawAssist_Cloud_V2.training.v3.paired_cpu import _pack_state
from research.v3.unified import dev_adapter
from research.v3.unified import dev_colab_adapter as colab


def _write(path, doc):
    raw = canonical_json(doc)
    path.write_bytes(raw)
    return sha256(raw).hexdigest()


def _row(step):
    return dict(step=step.step, epoch=step.epoch, target_tokens=15, tokens=65, mean_nll=1, gradient_norm=2.5,
                seconds=.5, tokens_per_second=130, group_norms={name: .01 for name in qlora.TARGETS},
                learning_rate=.0001, vram_peak_bytes=6_000_000_000, vram_reserved_bytes=7_000_000_000)


@pytest.fixture
def job(tmp_path, monkeypatch, request):
    arm, resume = getattr(request, "param", ("C3", False))
    root = tmp_path / "download"
    root.mkdir()
    bundle_pin, runner = "a" * 64, "b" * 64
    run_id, seed = "colab-pair", 3407
    shapes = {"tiny.lora_A.weight": (16, 2), "tiny.lora_B.weight": (3, 16)}
    monkeypatch.setattr(dev_adapter, "adapter_shapes", lambda: shapes)
    frozen = SimpleNamespace(
        recipe=qlora.Recipe("V2", seed, "T4"),
        pins={key: "1" * 64 for key in ("verification", "split", "spans", "tokenizer",
                                        "system_prompt", "train", "validation")},
        config={"inputs": {"C3": "2" * 64, "C4": "3" * 64}, "train": 448, "validation": 64},
        sha256=bundle_pin, pairs=SimpleNamespace(rows=[None] * 512), verification={"spot_checked": 80},
    )
    monkeypatch.setattr(dev_adapter.kaggle_release, "read_frozen", lambda *args: frozen)
    original = dict(schema=colab.LEASE, plan=dev_adapter.kaggle_release.PLAN, provider="colab",
                    tier="free", gpu="T4", bundle_sha256=bundle_pin, seed=seed, run_id=run_id,
                    training_source_sha256=kaggle_job.source_pin(), colab_runner_sha256=runner,
                    allocation_evidence_sha256="d" * 64, issued_unix=100, launch_before_unix=200,
                    expires_unix=1100, arm_seconds={"C3": 900, "C4": 900})
    original_path = tmp_path / "original-lease.json"
    original_pin = _write(original_path, original)
    lease = dict(original, issued_unix=400, launch_before_unix=500, expires_unix=1400) if resume else original
    active_pin = _write(root / "lease.json", lease)
    pair = colab.identities(frozen, run_id=run_id, original_lease_sha256=original_pin, colab_runner_sha256=runner)
    config = dict(base_model_name_or_path=qlora.MODEL, revision=qlora.REVISION, peft_type="LORA",
                  task_type="CAUSAL_LM", bias="none", inference_mode=True, r=16, lora_alpha=32,
                  lora_dropout=.05, target_modules=sorted(qlora.TARGETS))
    state = {"adapter_config.json": canonical_json(config), "state.json": b"{}\n",
             "adapter_model.safetensors": save({key: np.zeros(shape, dtype=np.float32) for key, shape in shapes.items()}),
             "state.safetensors": save({"test": np.array([0])})}
    plan = qlora.schedule(448, frozen.recipe)
    training = [_row(step) for step in plan]
    monkeypatch.setattr(qlora, "partition", lambda *args: SimpleNamespace(train=("a",), validation=("b",)))
    monkeypatch.setattr(qlora, "_row_pin", lambda row: row)
    input_pin = qlora.digest([["a"], ["b"], [asdict(s) for s in plan], "cuda", "torch.float16"])
    validation = [dict(step=s.step, mean_nll=loss, manifest_sha256=pin)
                  for s, loss, pin in zip((s for s in plan if s.validate), (3, 2, 1, .99),
                                          ("4"*64, "5"*64, "6"*64, "7"*64))]
    checkpoint, pin = write_checkpoint(root, pair[arm], step=84, epoch=2, state_files=state)
    validation[2]["manifest_sha256"] = pin
    proof = resume_pin = None
    if resume:
        prior = root / "prior"
        prior.mkdir()
        step = validation[0]["step"]
        updates = [colab._metrics_only(row) for row in training[:step]]
        prior_state = dict(numpy=1, python=1, torch=1, cuda=1, optimizer={}, scheduler={}, scaler={},
                           cursor=step, inputs=input_pin,
                           evaluations=[{"step": step, "mean_nll": validation[0]["mean_nll"]}], updates=updates)
        with monkeypatch.context() as scoped:
            if "torch" not in sys.modules:
                scoped.setitem(sys.modules, "torch", SimpleNamespace(Tensor=type("FixtureTensor", (), {})))
            packed = _pack_state(prior_state, {})
        for key, value in packed[1]:
            if key == "cuda":
                value[:] = ["tensor", "test"]
        _, resume_pin = write_checkpoint(prior, pair[arm], step=step, epoch=plan[step-1].epoch,
                                         state_files={**state, "state.json": canonical_json(packed)})
        validation[0]["manifest_sha256"] = resume_pin
        proof = {"step": step, "prior_finished_unix": 350, "updates": {
            name: _write(prior / name, row) for row in training[:step]
            for name in [f"update-{row['step']:06d}.json"]
        }}
        training[:step] = updates
    receipt = dict(best=validation[-1], last=validation[-1], training=training, validation=validation,
                   early_stop=False, trainable_parameters=sum(map(prod, shapes.values())),
                   run_id=pair[arm]["run_id"], arm=arm, registration_sha256=registration.registration_pin(pair),
                   config_sha256=pair[arm]["config_sha256"], dev_candidates=registration.shortlist(validation),
                   active_quota_receipt_sha256=active_pin, elapsed_seconds=160)
    done = dict(schema=colab.COMPLETION, provider="colab", tier="free", run_id=pair[arm]["run_id"], arm=arm,
                seed=seed, bundle_sha256=bundle_pin, training_source_sha256=kaggle_job.source_pin(),
                colab_runner_sha256=runner, registration_sha256=registration.registration_pin(pair),
                session_sha256="e" * 64, original_lease_sha256=original_pin, active_lease_sha256=active_pin,
                device="Tesla T4", visible_devices=1, cuda_visible_devices="0", detached_process=True,
                exit_code=0, timeout_seconds=900, started_unix=410 if resume else 110,
                finished_unix=610 if resume else 310, resume_checkpoint_sha256=resume_pin)
    readback = dict(schema=colab.READBACK, provider="colab", session_sha256=done["session_sha256"],
                    run_id=done["run_id"], shutdown_confirmed=True, active_lease_sha256=active_pin,
                    checkpoint_sha256=pin, resume_checkpoint_sha256=resume_pin, readback_unix=1200, resume=proof)
    independent = tmp_path / "readback.json"
    args = dict(artifact_root=root, readback=independent, original_lease=original_path,
                original_lease_pin=original_pin, active_lease_pin=active_pin, colab_runner_pin=runner,
                bundle=tmp_path / "frozen.gz", bundle_pin=bundle_pin, run_id=run_id, arm=arm, seed=seed,
                checkpoint_pin=pin, output=tmp_path / "adapter")
    return SimpleNamespace(args=args, root=root, done=done, readback=readback, receipt=receipt, checkpoint=checkpoint)


def _submit(job):
    job.done["run_receipt_sha256"] = _write(job.root / "run-receipt.json", job.receipt)
    job.readback["run_receipt_sha256"] = job.done["run_receipt_sha256"]
    done_pin = _write(job.root / "completion.json", job.done)
    job.readback["completion_sha256"] = done_pin
    read_pin = _write(job.args["readback"], job.readback)
    return colab.intake(**job.args, completion_pin=done_pin, readback_pin=read_pin)


@pytest.mark.parametrize("job", [("C3", False), ("C4", False), ("C3", True), ("C4", True)], indirect=True)
def test_valid_colab_handoff(job):
    pin = _submit(job)
    out = job.args["output"]
    assert {p.name for p in out.iterdir()} == {"receipt.json", "adapter_config.json", "adapter_model.safetensors"}
    proof = dev_adapter._pinned_json(out / "receipt.json", pin, "adapter receipt")
    assert colab.verify_exported_receipt(out, proof, arm=job.args["arm"], seed=3407) == proof
    assert proof["origin"] == colab.ORIGIN and proof["resume_checkpoint_sha256"] == job.done["resume_checkpoint_sha256"]
    assert dev_adapter.verify_adapter_receipt(out / "receipt.json", pin, arm=job.args["arm"], seed=3407) == proof
    with pytest.raises(ValueError, match="already exists"):
        _submit(job)


@pytest.mark.parametrize(("area", "key", "bad"), [
    ("done", "device", "NVIDIA A100"),
    ("done", "provider", "kaggle-free"),
    ("done", "visible_devices", True),
    ("done", "exit_code", 124),
    ("done", "detached_process", False),
    ("done", "timeout_seconds", 1000),
    ("done", "started_unix", 200),
    ("done", "finished_unix", 1020),
    ("done", "registration_sha256", "f" * 64),
    ("readback", "shutdown_confirmed", False),
    ("readback", "session_sha256", "f" * 64),
    ("receipt", "elapsed_seconds", 500),
    ("receipt", "active_quota_receipt_sha256", "f" * 64),
    ("receipt", "run_id", "unrelated-C3"),
    ("args", "seed", 3408),
    ("args", "run_id", "other"),
    ("args", "checkpoint_pin", "f" * 64),
])
def test_reject_invalid_colab_evidence(job, area, key, bad):
    getattr(job, area)[key] = bad
    with pytest.raises(ValueError):
        _submit(job)
    assert not job.args["output"].exists()


def test_duplicate_and_moved_artifacts_fail_closed(job):
    job.args["readback"] = job.root / "fake-witness.json"
    with pytest.raises(ValueError, match="outside"):
        _submit(job)
    alias = job.root.parent / "alias"
    alias.mkdir()
    job.args["readback"] = alias / ".." / job.root.name / "fake-witness.json"
    with pytest.raises(ValueError, match="outside"):
        _submit(job)
    job.args["readback"] = job.root.parent / "real-witness.json"
    job.checkpoint.rename(job.checkpoint.with_name("step-000085"))
    with pytest.raises(ValueError, match="unavailable"):
        _submit(job)


@pytest.mark.parametrize("job", [("C3", True)], indirect=True)
@pytest.mark.parametrize("problem", ["missing_history", "changed_state", "stale_lease", "overlap", "checkpoint_mutation", "wrong_inputs"])
def test_reject_unattested_resume(job, problem, monkeypatch):
    proof = job.readback["resume"]
    if problem == "missing_history":
        proof["updates"].pop("update-000001.json")
    elif problem == "changed_state":
        job.receipt["training"][0]["gradient_norm"] = 22
    elif problem == "stale_lease":
        job.args["active_lease_pin"] = job.args["original_lease_pin"]
    elif problem == "wrong_inputs":
        monkeypatch.setattr(qlora, "_row_pin", lambda row: "other")
    elif problem == "overlap":
        proof["prior_finished_unix"] = 401
    else:
        (job.root / "prior" / f"step-{proof['step']:06d}" / "state.safetensors").write_bytes(b"changed")
    with pytest.raises(ValueError):
        _submit(job)
    assert not job.args["output"].exists()
