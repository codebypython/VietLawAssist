"""Checkpoint probe invariants. No weights or external services are needed."""
from types import SimpleNamespace
import pytest
from VietLawAssist_Cloud_V2.training.v3 import kaggle_job as job, qlora
from VietLawAssist_Cloud_V2.training.v3.dry_run import synthetic_identity


def exercise(tmp_path, monkeypatch, *, error=None):
    def row(length):
        return SimpleNamespace(input_ids=range(length), supervised_tokens=length // 3)

    recipe = qlora.Recipe("V1", 23, "T4")
    plan = qlora.schedule(160, recipe)
    data = qlora.Batches(tuple(row(i + 2) for i in range(160)), (row(3), row(55)), "a" * 64, "b" * 64)
    identity = synthetic_identity("C4")
    calls = []
    src = (tmp_path / "step-000001", "c" * 64)
    snapshot = {}

    def fresh():
        calls.append("load")
        return SimpleNamespace(name=calls.count("load"), device="cpu")

    def update(engine, rows, auth):
        assert auth() and len(rows) == 8 and len(set(map(id, rows))) == 8
        if engine.name == 1:
            assert max(len(r.input_ids) for r in rows) == 161
        else:
            assert calls[-1] == "restored"
        calls.append("update")
        return {"mean_nll": 1.7, "seconds": 2.4, "tokens": 880, "target_tokens": 152}

    def validate(engine, rows, auth):
        assert len(rows) == 1 and len(rows[0].input_ids) == 55
        calls.append("validate")
        return 2.0

    def save(engine, root, ident, step, inputs, metrics, updates):
        assert ident == identity and step.step == 1 and step.validate
        assert metrics == [{"step": 1, "mean_nll": 2.0}] and updates[0]["step"] == 1
        assert len(inputs) == 64 and inputs != data.inputs_pin
        snapshot.update(pin=inputs, step=step, updates=updates, metrics=metrics)
        calls.append("save")
        return src

    def resume(engine, source, ident, schedule, inputs):
        assert engine.name == 2 and source == src and ident == identity
        assert inputs == snapshot["pin"] and schedule[0] == snapshot["step"]
        calls.append("restored")
        if error == "corrupt":
            raise ValueError("corrupt checkpoint")
        return (2 if error == "position" else 1), [dict(snapshot["metrics"][0], manifest_sha256=src[1])], snapshot["updates"]

    for name, func in (("_update", update), ("_validate", validate), ("_save", save), ("_resume", resume)):
        monkeypatch.setattr(qlora, name, func)
    def auth():
        return not (error == "expired" and "save" in calls)
    proof = job._probe_cycle(data, plan, identity, tmp_path, auth, fresh)
    return calls, proof


def test_longest_backward_and_resume_in_a_fresh_engine(tmp_path, monkeypatch):
    calls, proof = exercise(tmp_path, monkeypatch)
    assert calls == ["load", "update", "validate", "save", "load", "restored", "update"]
    assert proof["resume_verified"] and proof["checkpoint_sha256"] == "c" * 64
    assert proof["max_train_tokens"] == 161 and proof["resumed_update"]["mean_nll"] == 1.7
    assert not proof["eligible_for_comparison"] and not proof["gpu_probe"]


@pytest.mark.parametrize("error", ["corrupt", "position", "expired"])
def test_failed_or_unauthorized_resume_is_never_accepted(tmp_path, monkeypatch, error):
    with pytest.raises(PermissionError if error == "expired" else ValueError):
        exercise(tmp_path, monkeypatch, error=error)
    assert not (tmp_path / "gpu-probe.json").exists()
