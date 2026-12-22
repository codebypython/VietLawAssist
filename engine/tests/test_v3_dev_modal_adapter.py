"""Exercise the exact Modal intake route without starting GPU or opening held-out data."""
from hashlib import sha256
from math import prod
from types import SimpleNamespace

import numpy as np
import pytest
from safetensors.numpy import save

from VietLawAssist_Cloud_V2.training.v3 import kaggle_job, qlora, registration
from VietLawAssist_Cloud_V2.training.v3.checkpoint import canonical_json, write_checkpoint
from research.v3.unified import dev_adapter as dev
from research.v3.unified import dev_modal_adapter as modal


def write_json(path, value):
    raw = canonical_json(value)
    path.write_bytes(raw)
    return sha256(raw).hexdigest()


def training_row(step):
    return dict(step=step.step, epoch=step.epoch, target_tokens=15, tokens=65, mean_nll=1, gradient_norm=2.5,
                seconds=.5, tokens_per_second=130, group_norms={name: .01 for name in qlora.TARGETS},
                learning_rate=.0001, vram_peak_bytes=6_000_000_000, vram_reserved_bytes=7_000_000_000)


def make_registration(packed):
    """Assign checkpoint identity to the submitted canonical job bytes."""
    packed.args["job_pin"] = write_json(packed.args["job"], packed.job)
    pair = kaggle_job.identities(packed.frozen, run_id="vla-modal-v2-fixture",
                                budget_sha256=packed.args["job_pin"])
    identity = pair[packed.arm]
    checkpoint, pin = write_checkpoint(packed.root, identity, step=84, epoch=2, state_files=packed.state)
    packed.args["checkpoint_pin"] = pin
    packed.receipt.update(job_sha256=packed.args["job_pin"], active_quota_receipt_sha256=packed.args["job_pin"],
                          run_id=identity["run_id"], registration_sha256=registration.registration_pin(pair),
                          config_sha256=identity["config_sha256"])
    packed.receipt["validation"][2]["manifest_sha256"] = pin
    packed.readback["job_sha256"] = packed.args["job_pin"]
    packed.checkpoint = checkpoint


@pytest.fixture
def packed(tmp_path, monkeypatch, request):
    root = tmp_path / "download"
    root.mkdir()
    arm = getattr(request, "param", "C3")
    bundle_pin = modal.BUNDLE_SHA256
    shapes = {"tiny.lora_A.weight": (16, 2), "tiny.lora_B.weight": (3, 16)}
    monkeypatch.setattr(dev, "adapter_shapes", lambda: shapes)
    frozen = SimpleNamespace(
        recipe=qlora.Recipe("V2", 3407, "T4"),
        pins={key: "1" * 64 for key in ("verification", "split", "spans", "tokenizer",
                                        "system_prompt", "train", "validation")},
        config={"inputs": {"C3": "2" * 64, "C4": "3" * 64}, "train": 448, "validation": 64},
        sha256=bundle_pin, pairs=SimpleNamespace(rows=[None] * 512), verification={"spot_checked": 102},
    )
    monkeypatch.setattr(dev.kaggle_release, "read_frozen", lambda *args: frozen)
    job = dict(schema=modal.JOB, run_id="vla-modal-v2-fixture", arm=arm, phase="train",
               bundle_sha256=bundle_pin, source_sha256=kaggle_job.source_pin(), lock_sha256=modal.LOCK_SHA256,
               issued_unix=100, deadline_unix=1100, limit_seconds=1000, owner_tag="d" * 32,
               workspace="vietlawassist-research", environment="vla-v3-research", seed=3407)
    config = dict(base_model_name_or_path=qlora.MODEL, revision=qlora.REVISION, peft_type="LORA",
                  task_type="CAUSAL_LM", bias="none", inference_mode=True, r=16, lora_alpha=32,
                  lora_dropout=.05, target_modules=sorted(qlora.TARGETS))
    state = {"adapter_config.json": canonical_json(config), "state.json": b"{}\n",
             "adapter_model.safetensors": save({k: np.zeros(s, dtype=np.float32) for k, s in shapes.items()}),
             "state.safetensors": save({"test": np.array([0])})}
    plan = qlora.schedule(448, frozen.recipe)
    training = [training_row(step) for step in plan]
    validation = [dict(step=step, mean_nll=loss, manifest_sha256=pin) for step, loss, pin
                  in zip((28, 56, 84, 112), (3, 2, 1, .99), ("4"*64, "5"*64, "6"*64, "7"*64))]
    receipt = {k: job[k] for k in ("bundle_sha256", "source_sha256", "lock_sha256", "owner_tag",
                                   "workspace", "environment", "phase", "seed", "arm")}
    receipt.update(
        schema=modal.TRAIN, provider="modal", pair_run_id=job["run_id"], device="Tesla T4", visible_devices=1,
        vram_mib=15360, cuda="12.4", started_unix=110, finished_unix=311, elapsed_seconds=200.5,
        runner_seconds=190, base_verify_seconds=5, best=validation[-1], last=validation[-1],
        training=training, validation=validation, early_stop=False, trainable_parameters=sum(map(prod, shapes.values())),
    )
    readback = dict(schema=modal.READBACK, provider="modal", workspace=job["workspace"],
                    environment=job["environment"], owner_tag=job["owner_tag"], arm=arm, run_id=job["run_id"],
                    app_id="ap-0123456789ABCDEF", task_id="ta-0123456789ABCDEF", status="completed",
                    observed_unix=332, started_unix=110, finished_unix=311, stopped_unix=331,
                    provider_state="stopped", tasks=0, billed_cost_usd="0E-8",
                    metered_start_usd="2.01919768", metered_end_usd="2.11919768")
    args = dict(job=tmp_path / "job.json", artifact_root=root, readback=tmp_path / "readback.json",
                bundle=tmp_path / "bundle.zip", bundle_pin=bundle_pin, run_id=job["run_id"],
                arm=arm, seed=3407, output=tmp_path / "adapter")
    result = SimpleNamespace(root=root, args=args, receipt=receipt, readback=readback, job=job,
                             state=state, arm=arm, frozen=frozen)
    make_registration(result)
    return result


def submit(packed, *, receipt_pin=None, readback_pin=None):
    packed.receipt["dev_candidates"] = registration.shortlist(packed.receipt["validation"])
    expected = write_json(packed.root / "run-receipt.json", packed.receipt)
    packed.readback["run_receipt_sha256"] = expected if receipt_pin is None else receipt_pin
    pin = write_json(packed.args["readback"], packed.readback)
    return modal.intake(**packed.args, readback_pin=pin if readback_pin is None else readback_pin)


@pytest.mark.parametrize("packed", ["C3", "C4"], indirect=True)
def test_imports_adapter_using_standard_collector_entrypoint(packed):
    pin = submit(packed)
    output = packed.args["output"]
    assert {p.name for p in output.iterdir()} == {"receipt.json", dev.WEIGHTS, dev.CONFIG}
    handoff = dev.verify_adapter_receipt(output / "receipt.json", pin, arm=packed.arm, seed=3407)
    assert handoff["origin"] == "modal_v2_t4"
    assert handoff["modal_readback_sha256"] == sha256(packed.args["readback"].read_bytes()).hexdigest()
    assert handoff["modal_job_sha256"] == packed.args["job_pin"]
    assert handoff["run_id"] == packed.job["run_id"] + "-" + packed.arm
    with pytest.raises(ValueError, match="already exists"):
        submit(packed)


@pytest.mark.parametrize(("field", "value"), [
    ("schema", "vietlaw-kaggle-v2-launch/1"),
    ("phase", "probe"), ("run_id", "../modal"), ("source_sha256", "z" * 64),
    ("deadline_unix", 2901), ("limit_seconds", True), ("owner_tag", "x" * 32),
    ("workspace", "production"), ("environment", "main"),
])
def test_refuses_wrong_job_scope(packed, field, value):
    packed.job[field] = value
    packed.args["job_pin"] = write_json(packed.args["job"], packed.job)
    with pytest.raises(ValueError):
        submit(packed)
    assert not packed.args["output"].exists()


@pytest.mark.parametrize(("field", "value"), [
    ("provider", "colab"), ("task_id", "fc-1234567890ABCDEF"),
    ("app_id", "ta-1234567890ABCDEF"), ("status", "failed"), ("provider_state", "stopping"),
    ("tasks", False), ("tasks", 1), ("observed_unix", 330), ("stopped_unix", 310),
    ("billed_cost_usd", "0.01"), ("metered_end_usd", "NaN"), ("metered_end_usd", "21.02"),
    ("metered_start_usd", "16.808"), ("metered_end_usd", "1.9"), ("run_id", "different"),
])
def test_refuses_unconfirmed_modal_teardown_and_wrong_cost(packed, field, value):
    packed.readback[field] = value
    with pytest.raises(ValueError):
        submit(packed)
    assert not packed.args["output"].exists()


@pytest.mark.parametrize(("field", "value"), [
    ("device", "NVIDIA L4"), ("cuda", "12.8"), ("visible_devices", 2), ("vram_mib", 23500),
    ("finished_unix", 1101), ("started_unix", 99), ("runner_seconds", 1001), ("base_verify_seconds", 201),
    ("job_sha256", "f" * 64), ("elapsed_seconds", 202.01), ("active_quota_receipt_sha256", "f" * 64),
])
def test_refuses_mismatched_runtime(packed, field, value):
    packed.receipt[field] = value
    with pytest.raises(ValueError):
        submit(packed)
    assert not packed.args["output"].exists()


@pytest.mark.parametrize("case", ["in-tree-readback", "unexpected-readback-pin", "unexpected-run-receipt-pin",
                                  "truncated", "group-gradient", "oversize-memory", "wrong-shortlist", "state-mutation"])
def test_refuses_missing_or_inconsistent_evidence(packed, case):
    kwargs = {}
    if case == "in-tree-readback":
        packed.args["readback"] = packed.root / "not-independent.json"
    elif case == "unexpected-readback-pin":
        kwargs["readback_pin"] = "b"*64
    elif case == "unexpected-run-receipt-pin":
        kwargs["receipt_pin"] = "b"*64
    elif case == "truncated":
        packed.receipt["training"].pop()
    elif case == "group-gradient":
        packed.receipt["training"][20]["group_norms"].pop("q_proj")
    elif case == "oversize-memory":
        packed.receipt["training"][21]["vram_reserved_bytes"] = 17*2**30
    elif case == "wrong-shortlist":
        packed.args["checkpoint_pin"] = "4"*64
    else:
        (packed.checkpoint / "state.json").write_bytes(b"tampered")
    with pytest.raises(ValueError):
        submit(packed, **kwargs)
    assert not packed.args["output"].exists()


@pytest.mark.parametrize("packed", ["C3","C4"], indirect=True)
def test_modal_pair_exports_both_checkpoints_atomically(packed, tmp_path):
    from research.v3.unified import dev_modal_pair as pair

    scope = packed.args
    identity = kaggle_job.identities(packed.frozen, run_id=packed.job["run_id"],
                                     budget_sha256=scope["job_pin"])[packed.arm]
    _, last_pin = write_checkpoint(packed.root, identity, step=112, epoch=2, state_files=packed.state)
    packed.receipt["validation"][-1]["manifest_sha256"] = last_pin
    packed.receipt["dev_candidates"] = registration.shortlist(packed.receipt["validation"])
    directory = tmp_path / "run"
    directory.mkdir()
    packed.root.rename(directory / "result")
    scope["job"].rename(directory / "job.json")
    result_pin = write_json(directory / "result/run-receipt.json", packed.receipt)
    packed.readback["run_receipt_sha256"] = result_pin
    proof_pin = write_json(directory / "readback.json", packed.readback)
    log = tmp_path / "controller.log"
    log.write_text(f"Lease 100 1100 {scope['job_pin']}\nReadback {proof_pin} artifact {result_pin}\n")
    app_id = packed.readback["app_id"]
    after = dict(schema="vietlaw-modal-t4-funding/1", phase="after", purpose="train", status="closed",
                 workspace=modal.WORKSPACE, environment=modal.ENVIRONMENT, active_apps=0, review=[],
                 observed_unix=331, app=dict(app_id=app_id, description="vla-train-" + packed.job["owner_tag"],
                                            state="stopped", tasks=0),
                 budget=dict(metered_cost_usd="2.11919768", applied_credits_usd="2.11", billed_cost_usd="0",
                             effective_spend_usd="2.81919768", hard_cap_usd="21.01", new_start_brake_usd="16.808",
                             next_d80_usd="2.45", unmetered_reserve_usd="0.2", outstanding_reservation_usd="0.5"))
    write_json(directory / "after.json", after)
    files = {"run-receipt.json": result_pin, "step-000112/MANIFEST.json": last_pin}
    rpc = dict(success=True, exit_code=0, job_sha256=scope["job_pin"], app_id=app_id, files=files,
               owner_tag=packed.job["owner_tag"], task_id=packed.readback["task_id"])
    write_json(directory / "rpc.json", rpc)
    args = dict(directory=directory, log=log, output=scope["output"], bundle=scope["bundle"],
                expected_job_pin=scope["job_pin"], arm=packed.arm, run_id=packed.job["run_id"], app_id=app_id)
    with pytest.raises(ValueError, match="RPC checkpoint"):
        pair.export_shortlist(**args)
    assert not scope["output"].exists()
    files["step-000084/MANIFEST.json"] = scope["checkpoint_pin"]
    write_json(directory / "rpc.json", rpc)
    report, pin = pair.export_shortlist(**args)
    assert sha256((scope["output"] / "shortlist.json").read_bytes()).hexdigest() == pin
    assert report["reserve_usd"] == "0.700000"
    assert report["acceptance_evidence"] is False
    assert [c["step"] for c in report["candidates"]] == [112, 84]
    for c in report["candidates"]:
        data = dev.verify_adapter_receipt(scope["output"] / c["receipt"], c["receipt_sha256"],
                                          arm=packed.arm, seed=3407)
        assert data["step"] == c["step"]
    with pytest.raises(ValueError, match="separate"):
        pair.export_shortlist(**args)
