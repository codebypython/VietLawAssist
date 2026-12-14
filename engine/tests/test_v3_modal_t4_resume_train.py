import json
from itertools import count
from types import SimpleNamespace

import pytest

from research.v3.unified.modal_t4 import resume_train as runner

m = runner.m


def mock_job(tmp_path):
    value = dict(schema=m.JOB_SCHEMA, run_id="vla-retry-ci", arm="C3", phase="train",
                 bundle_sha256=m.BUNDLE_SHA, source_sha256=m.SOURCE_SHA, lock_sha256=m.LOCK_SHA,
                 issued_unix=100, deadline_unix=3400, limit_seconds=2700, owner_tag="a" * 32,
                 workspace=m.WORKSPACE, environment=m.ENVIRONMENT, seed=3407)
    path = tmp_path / "job.json"
    path.write_bytes(m.canonical_json(value))
    return value, path, m.pin(path)


def test_initial_start_controls_admission_after_restart(tmp_path):
    value, path, pin = mock_job(tmp_path)
    assert runner.read_admission(path, pin, initial_start=110, observed=2500) == (value, 2810)
    for start, now in [(1900, 2500), (99, 2500), (110, 2810), (2500, 2400), (True, 2500)]:
        with pytest.raises(ValueError):
            runner.read_admission(path, pin, initial_start=start, observed=now)
    with pytest.raises(ValueError):
        runner.read_admission(path, "0" * 64, initial_start=110, observed=200)


def test_job_cannot_change_kind_and_pins(tmp_path):
    value, path, _ = mock_job(tmp_path)
    for update in (dict(phase="probe"), dict(source_sha256="b"*64), dict(arm="C2"),
                   dict(limit_seconds=True), dict(owner_tag="../escape"), dict(deadline_unix=7000)):
        path.write_bytes(m.canonical_json(value | update))
        with pytest.raises(ValueError):
            runner.read_admission(path, m.pin(path), initial_start=110, observed=200)


FIELDS = dict(mean_nll=1.0, learning_rate=.0002, gradient_norm=2.0,
              group_norms={name: 1.0 for name in m.qlora.TARGETS},
              target_tokens=12, tokens=30)


def log_row(step):
    return dict(FIELDS, step=step, epoch=1, seconds=.5, tokens_per_second=60.,
                vram_peak_bytes=15, vram_reserved_bytes=20)


def new_prefix(tmp_path, monkeypatch):
    root = tmp_path / "resume"
    root.mkdir()
    for step in (1, 2):
        folder = root / f"step-{step:06d}"
        folder.mkdir()
        (folder / "MANIFEST.json").write_bytes(f"manifest{step}".encode())
        (root / f"update-{step:06d}.json").write_bytes(m.canonical_json(log_row(step)))
    digests = [m.pin(root / f"step-{step:06d}/MANIFEST.json") for step in (1, 2)]
    epochs = [SimpleNamespace(step=step, epoch=1, validate=True) for step in range(1, 4)]
    state = [dict(step=step, epoch=1, **FIELDS) for step in (1, 2)]
    evaluations = [dict(step=1, mean_nll=1.0, manifest_sha256=digests[0]), dict(step=2, mean_nll=.9)]
    original = dict(cursor=2, updates=state, evaluations=evaluations)

    def restore(path, identity, *, expected_manifest_sha256):
        assert identity == {"arm": "C3"} and path == root / "step-000002"
        assert expected_manifest_sha256 == digests[1]
        return SimpleNamespace(step=2, epoch=1, state_files={
            "state.json": b"[]", "state.safetensors": b"fake", "adapter_config.json": b"fake",
            "adapter_model.safetensors": b"fake"})

    monkeypatch.setattr(runner, "read_checkpoint", restore)
    monkeypatch.setattr(runner, "read_history", lambda raw: original)
    return root, epochs, digests, original


def test_recovered_prefix_matches_checkpoint_and_keeps_original_metrics(tmp_path, monkeypatch):
    root, schedule, digests, state = new_prefix(tmp_path, monkeypatch)
    result = runner.recover_prefix(root, {"arm":"C3"}, schedule, 1024)
    assert result.checkpoint == (root / "step-000002", digests[1])
    assert result.rows == [log_row(1), log_row(2)]
    assert result.validation[1] == dict(step=2, mean_nll=.9, manifest_sha256=digests[1])
    output = tmp_path / "output"
    output.mkdir()
    runner.copy_prefix(result, output)
    assert (output/"step-000001/MANIFEST.json").read_bytes() == b"manifest1"
    assert json.loads((output/"update-000002.json").read_bytes()) == log_row(2)
    assert state["evaluations"][-1].get("manifest_sha256") is None


@pytest.mark.parametrize("damage", ["update", "wrong-step", "wrong-vram", "evaluation", "unfinished", "missing-row",
                                    "bad-timing", "bad-inventory", "strict-types", "linked"])
def test_recovery_stops_on_inconsistent_prefix(tmp_path, monkeypatch, damage):
    root, schedule, _, state = new_prefix(tmp_path, monkeypatch)
    file = root / "update-000002.json"
    edits = {
        "update": dict(target_tokens=11), "wrong-step": dict(epoch=2), "wrong-vram": dict(vram_reserved_bytes=2000),
        "bad-timing": dict(seconds=0), "bad-inventory": dict(extra=1), "strict-types": dict(mean_nll=True),
    }
    if damage in edits:
        file.write_bytes(m.canonical_json(log_row(2) | edits[damage]))
    elif damage == "linked":
        import os
        os.link(file, root / "untrusted-hardlink")
    elif damage == "evaluation":
        state["evaluations"][0]["manifest_sha256"] = "b"*64
    elif damage == "unfinished":
        (root/"update-000003.json").touch()
    else:
        file.unlink()
    with pytest.raises((OSError, ValueError)):
        runner.recover_prefix(root, {"arm":"C3"}, schedule, 1024)


def fake_live(tmp_path, monkeypatch, schedule):
    import os
    from unittest.mock import Mock
    value, job_path, pin = mock_job(tmp_path)
    output = tmp_path / value["run_id"] / "C3-train"
    base = tmp_path / "base"
    base.mkdir()
    layout = tmp_path / "root"
    layout.mkdir()
    lock = layout / "cu124-lock.txt"
    lock.write_bytes(b"test wheels")
    fingerprint = m.pin
    monkeypatch.setattr(m, "ROOT", layout)
    monkeypatch.setattr(m, "pin", lambda path: m.LOCK_SHA if path == lock else fingerprint(path))
    # The replacement can arrive later than the initial task admission window.
    wall_clock, monotonic_clock = iter([2500.1, 2559.9]), count(40.)
    monkeypatch.setattr(runner, "time", SimpleNamespace(time=lambda: next(wall_clock), monotonic=lambda: next(monotonic_clock)))
    monkeypatch.setattr(m, "now", lambda: 2501)
    monkeypatch.setattr(m, "check_process", Mock())
    monkeypatch.setattr(m.job, "source_pin", lambda: m.SOURCE_SHA)
    monkeypatch.setattr(m.job, "ensure_disk", Mock())
    frozen = SimpleNamespace(pairs=object(), recipe=m.qlora.Recipe("V2", 3407, "T4"))
    monkeypatch.setattr(m.release, "read_frozen", Mock(return_value=frozen))
    monkeypatch.setattr(m, "verify_frozen", Mock())
    monkeypatch.setattr(m.qlora, "schedule", Mock(return_value=schedule))
    monkeypatch.setattr(m.qlora, "verify_base", Mock())
    identity = dict(arm="C3", run_id="vla-retry-ci-C3", config_sha256="c"*64)
    monkeypatch.setattr(m.job, "identities", Mock(return_value={"C3": identity}))
    monkeypatch.setattr(m.registration, "registration_pin", lambda pair: "b"*64)
    monkeypatch.setattr(m, "read_hardware", lambda: dict(device="Tesla T4", visible_devices=1,
                                                         vram_mib=15102, cuda="12.4"))
    for key in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "TOKENIZERS_PARALLELISM"):
        monkeypatch.setenv(key, os.getenv(key, ""))
    return job_path, output, base, pin, identity


def test_resume_passes_original_checkpoint_then_joins_real_telemetry(tmp_path, monkeypatch):
    from unittest.mock import Mock

    schedule = [SimpleNamespace(step=n, epoch=1, validate=True) for n in range(1, 4)]
    job_path, output, base, pin, identity = fake_live(tmp_path, monkeypatch, schedule)
    root = tmp_path / "resume"
    root.mkdir()
    prior = root / "step-000001"
    prior.mkdir()
    (prior / "MANIFEST.json").write_bytes(b"manifest1")
    (root / "update-000001.json").write_bytes(m.canonical_json(log_row(1)))
    prior_summary = dict(step=1, mean_nll=1.0, manifest_sha256=m.pin(prior/"MANIFEST.json"))
    runner_checkpoint = Mock(return_value=SimpleNamespace(
        step=1, epoch=1, state_files={key: b"" for key in runner.STATE_FILES}))
    monkeypatch.setattr(runner, "read_checkpoint", runner_checkpoint)
    monkeypatch.setattr(runner, "read_history", lambda raw: dict(
        cursor=1,
        updates=[{key: item for key, item in log_row(1).items() if key not in runner.TIMING}],
        evaluations=[dict(step=1, mean_nll=1.0)],
    ))

    def fit(**kwargs):
        assert not list(output.iterdir())
        assert kwargs["resume"] == (prior, prior_summary["manifest_sha256"])
        assert kwargs["authorize"]("b"*64, "C3")
        assert not kwargs["authorize"]("b"*64, "C4")
        assert not kwargs["authorize"]("c"*64, "C3")
        training = [log_row(1), log_row(2), log_row(3)]
        training[0] = {key: item for key, item in training[0].items() if key not in runner.TIMING}
        evaluation = [prior_summary]
        for row in training[1:]:
            index = row["step"]
            folder = output / f"step-{index:06d}"
            folder.mkdir()
            manifest = folder / "MANIFEST.json"
            manifest.write_text(f"manifest{index}", encoding="ascii")
            (output / f"update-{index:06d}.json").write_bytes(m.canonical_json(row))
            evaluation.append(dict(step=index, mean_nll=1.0 / index, manifest_sha256=m.pin(manifest)))
        return dict(**identity, training=training, validation=evaluation, best=evaluation[-1], last=evaluation[-1],
                    early_stop=False, registration_sha256="b"*64, trainable_parameters=40_370_176,
                    dev_candidates=m.registration.shortlist(evaluation))

    attempt = Mock(side_effect=fit)
    monkeypatch.setattr(m.registration, "run_arm", attempt)
    receipt, receipt_pin = runner.run(job_path, base, output, root, job_sha=pin, initial_start=110)
    assert attempt.call_count == 1
    assert receipt["training"] == [log_row(n) for n in range(1, 4)]
    assert receipt["validation"][0] == prior_summary
    assert receipt["started_unix"] == 110 and receipt["finished_unix"] == 2559
    assert receipt["elapsed_seconds"] == pytest.approx(2449.9)
    assert receipt["runner_seconds"] > 0 and receipt["base_verify_seconds"] == 1
    assert receipt["active_quota_receipt_sha256"] == pin
    assert receipt_pin == m.pin(output/"run-receipt.json")
    assert (output/"step-000001/MANIFEST.json").read_bytes() == b"manifest1"


def test_terminal_checkpoint_uses_observed_state_with_no_optimizer_calls(tmp_path, monkeypatch):
    from unittest.mock import Mock

    root, schedule, digests, _ = new_prefix(tmp_path, monkeypatch)
    job_path, output, base, pin, identity = fake_live(tmp_path, monkeypatch, schedule[:2])
    # Keep the strict history fixture and independently control the caller's registered identity.
    restore = runner.read_checkpoint
    monkeypatch.setattr(runner, "read_checkpoint", lambda path, ident, **opts: restore(path, {"arm": ident["arm"]}, **opts))
    mock_train = Mock(side_effect=AssertionError("terminal validation must not run another optimizer step"))
    monkeypatch.setattr(m.registration, "run_arm", mock_train)

    class Metadata:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def keys(self):
            return ["lora_tensor"]

        def get_slice(self, key):
            return SimpleNamespace(get_shape=lambda: (40_370_176,))

    import sys
    monkeypatch.setitem(sys.modules, "safetensors", SimpleNamespace(safe_open=lambda *_, **__: Metadata()))
    receipt, _ = runner.run(job_path, base, output, root, job_sha=pin, initial_start=110)
    assert not mock_train.called
    assert receipt["training"] == [log_row(1), log_row(2)]
    assert receipt["last"]["manifest_sha256"] == digests[1]
    assert receipt["best"] == receipt["last"] and receipt["early_stop"] is False
    assert receipt["trainable_parameters"] == 40_370_176


def test_history_decoder_preserves_training_fields_without_tensor_loading():
    raw = m.canonical_json(["dict", [
        ["torch", ["tensor", "t2"]],
        ["cursor", ["scalar", 5]],
        ["updates", ["list", []]],
        ["evaluations", ["list", []]],
    ]])
    assert runner.read_history(raw) == dict(cursor=5, updates=[], evaluations=[])
