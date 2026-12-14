"""Verify Modal lease admission and receipt production with the GPU stubbed."""
from dataclasses import replace
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from research.v3.unified.modal_t4 import modal_train as m


@pytest.fixture
def inputs(tmp_path, monkeypatch):
    job = dict(schema=m.JOB_SCHEMA, run_id="vla-t4-ci", arm="C4", phase="probe",
               bundle_sha256=m.BUNDLE_SHA, source_sha256=m.SOURCE_SHA, lock_sha256=m.LOCK_SHA,
               issued_unix=100, deadline_unix=3100, limit_seconds=2700, owner_tag="a"*32,
               workspace=m.WORKSPACE, environment=m.ENVIRONMENT, seed=3407)
    layout = tmp_path / "source"
    layout.mkdir()
    lock = layout / "cu124-lock.txt"
    lock.write_bytes(b"test wheels")
    job["lock_sha256"] = m.LOCK_SHA
    base = tmp_path / "base"
    base.mkdir()
    path = tmp_path / "job.json"
    output = tmp_path / job["run_id"] / "C4-probe"
    monkeypatch.setattr(m, "ROOT", layout)
    file_pin = m.pin
    monkeypatch.setattr(m, "pin", lambda p: m.LOCK_SHA if p == lock else file_pin(p))
    monkeypatch.setattr(m, "now", lambda: 101)
    monkeypatch.setattr(m, "check_process", Mock())
    monkeypatch.setattr(m.job, "source_pin", lambda: m.SOURCE_SHA)
    return job, path, base, output


def write_job(value, path):
    raw = m.canonical_json(value)
    path.write_bytes(raw)
    return m.sha256(raw).hexdigest()


@pytest.mark.parametrize("edit", [
    dict(provider="kaggle"),
    dict(schema="wrong"),
    dict(workspace="main"),
    dict(environment="main"),
    dict(run_id="../escape"),
    dict(owner_tag=""),
    dict(phase="probe", arm="C3"),
    dict(phase="other"),
    dict(deadline_unix=99),
    dict(deadline_unix=100+2700-1),
    dict(seed=True),
    dict(limit_seconds=True),
    dict(limit_seconds=3601),
    dict(bundle_sha256="0"*64),
    dict(source_sha256="0"*64),
    dict(lock_sha256="0"*64),
])
def test_unregistered_job_refused(inputs, edit):
    value, path, _, _ = inputs
    digest = write_job({**value, **edit}, path)
    with pytest.raises(ValueError):
        m.read_job(path, digest)


@pytest.mark.parametrize("changed", ["space", "hash", "expired", "future", "too_late"])
def test_bad_lease_bytes_or_time_refused(inputs, monkeypatch, changed):
    value, path, _, _ = inputs
    digest = write_job(value, path)
    if changed == "space":
        path.write_bytes(b" " + path.read_bytes())
        digest = m.sha256(path.read_bytes()).hexdigest()
    if changed == "hash":
        digest = "0"*64
    if changed == "expired":
        monkeypatch.setattr(m, "now", lambda: 3100)
    if changed == "future":
        monkeypatch.setattr(m, "now", lambda: 0)
    if changed == "too_late":
        monkeypatch.setattr(m, "now", lambda: 1900)
    with pytest.raises(ValueError):
        m.read_job(path, digest)


def setup_job(monkeypatch, inputs):
    value, path, base, output = inputs
    write_job(value, path)
    recipe = m.qlora.Recipe("V2", 3407, "T4")
    frozen = SimpleNamespace(recipe=recipe, verification={"spot_checked": 102}, pairs=SimpleNamespace(
        rows=[SimpleNamespace(split=split) for split, size in (("train", 448), ("validation", 64))
              for _ in range(size)]))
    identities = {arm: {"arm": arm, "run_id": f"{value['run_id']}-{arm}"} for arm in ("C3", "C4")}
    monkeypatch.setattr(m.release, "read_frozen", Mock(return_value=frozen))
    monkeypatch.setattr(m.job, "identities", Mock(return_value=identities))
    monkeypatch.setattr(m.registration, "registration_pin", lambda i: "c"*64)
    monkeypatch.setattr(m.qlora, "verify_base", Mock())
    monkeypatch.setattr(m.job, "ensure_disk", Mock())
    hardware = {"device": "Tesla T4", "visible_devices": 1, "vram_mib": 15102, "cuda": "12.4"}
    monkeypatch.setattr(m, "read_hardware", lambda: hardware)
    return frozen, value, path, base, output


def test_probe_runs_in_empty_scope_and_writes_canonical_receipt(inputs, monkeypatch, capsys):
    frozen, value, path, base, output = setup_job(monkeypatch, inputs)
    data = SimpleNamespace(train=[None] * 448, validation=[None] * 64)
    monkeypatch.setattr(m.qlora, "partition", Mock(return_value=data))
    mock_run = Mock(return_value=dict(gpu_probe=True, arm="C4", resume_verified=True,
                                    eligible_for_comparison=False))
    monkeypatch.setattr(m.job, "_probe_cycle", mock_run)
    _, receipt_pin = m.run(path, base, output, m.pin(path))
    raw = (output / "gpu-probe.json").read_bytes()
    assert m.canonical_json(json.loads(raw)) == raw
    proof = json.loads(raw)
    assert (proof["schema"], proof["provider"], proof["device"]) == (m.PROBE_SCHEMA, "modal", "Tesla T4")
    assert proof["job_sha256"] == m.pin(path) and proof["run_id"] == value["run_id"]
    assert receipt_pin in capsys.readouterr().out
    assert mock_run.call_args.args[2]["arm"] == "C4"
    assert mock_run.call_args.args[4]() is True
    m.job.identities.assert_called_once_with(frozen, run_id=value["run_id"], budget_sha256=m.pin(path))
    assert not (output / "run-receipt.json").exists()


def test_training_uses_registered_runner_and_retains_receipt(inputs, monkeypatch):
    _, value, path, base, output = setup_job(monkeypatch, inputs)
    value.update(phase="train", arm="C3")
    digest = write_job(value, path)
    output = output.with_name("C3-train")
    mock_train = Mock(return_value=dict(arm="C3", run_id="vla-t4-ci-C3", best={"step": 28}))
    monkeypatch.setattr(m.registration, "run_arm", mock_train)
    proof, _ = m.run(path, base, output, digest)
    assert proof["pair_run_id"] == "vla-t4-ci"
    assert proof["run_id"] == "vla-t4-ci-C3"
    assert proof["active_quota_receipt_sha256"] == digest
    assert proof["schema"] == m.TRAIN_SCHEMA
    assert (output / "run-receipt.json").is_file()
    authorize = mock_train.call_args.kwargs["authorize"]
    assert authorize("c"*64, "C3") is True
    assert authorize("f"*64, "C3") is False
    assert authorize("c"*64, "C4") is False


def test_lease_loss_during_probe_writes_no_receipt(inputs, monkeypatch):
    _, _, path, base, output = setup_job(monkeypatch, inputs)
    data = SimpleNamespace(train=[None] * 448, validation=[None] * 64)
    monkeypatch.setattr(m.qlora, "partition", lambda *a: data)

    def lose_lease(*args):
        monkeypatch.setattr(m, "now", lambda: 3100)
        return dict(gpu_probe=True)

    monkeypatch.setattr(m.job, "_probe_cycle", lose_lease)
    with pytest.raises(RuntimeError):
        m.run(path, base, output, m.pin(path))
    assert not list(output.iterdir())


def test_verify_permissions_and_stale_dirs_before_gpu(inputs, monkeypatch):
    _, _, path, base, output = setup_job(monkeypatch, inputs)
    output.mkdir(parents=True)
    with pytest.raises(FileExistsError):
        m.run(path, base, output, m.pin(path))
    m.qlora.verify_base.assert_not_called()
    with pytest.raises(ValueError):
        m.run(path, base, output.with_name("wrong"), m.pin(path))
    m.qlora.verify_base.assert_not_called()


@pytest.mark.parametrize("name,count,vram,cuda", [
    ("Tesla K80", 1, 15102, "12.4"),
    ("Tesla T4", 2, 15102, "12.4"),
    ("Tesla T4", 1, 512, "12.4"),
    ("Tesla T4", 1, 15102, "12.6"),
])
def test_hardware_capsule_is_exact(monkeypatch, name, count, vram, cuda):
    mtorch = SimpleNamespace(cuda=SimpleNamespace(
        device_count=lambda: count, get_device_name=lambda _: name,
        get_device_properties=lambda _: SimpleNamespace(total_memory=vram * 2**20),
    ), version=SimpleNamespace(cuda=cuda))
    monkeypatch.setitem(m.sys.modules, "torch", mtorch)
    with pytest.raises(RuntimeError):
        m.read_hardware()


def test_real_bundle_exact_default_inputs():
    location = os.environ.get("VLA_MODAL_T4_TEST_BUNDLE")
    if not location:
        pytest.skip("set VLA_MODAL_T4_TEST_BUNDLE to enable the owner-reviewed replay")
    bundle = Path(location)
    assert m.job.source_pin() == m.SOURCE_SHA
    frozen = m.release.read_frozen(bundle, m.BUNDLE_SHA, m.job.QWEN_EOS_ID)
    m.verify_frozen(frozen)
    assert len(m.qlora.schedule(448, frozen.recipe)) == 112
    with pytest.raises(ValueError):
        m.verify_frozen(replace(frozen, verification={"spot_checked": 0}))
