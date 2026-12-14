"""Use dummy grades and temporary files. No secrets or live evaluation."""
from copy import deepcopy

import pytest

from engine.tests.test_v3_comparison import digest, release_payload
from engine.tests.test_v3_serving_gate import _freeze
from research.v3.unified import sealed_evaluation as seal
from research.v3.unified.comparison_contract import ReleaseInput
from research.v3.unified.dev_release import json_bytes


def test_check_d80_controls_comparison_and_rejects_unpaired_service():
    from research.v3.unified.release_check import check_pairs
    base = {str(i): dict(id=str(i), family_id=f"f-{i}", question_sha256=digest(str(i)), mode="FREE_CHAT",
                         context_sha256=digest("c"), solver_result_sha256=digest("s"),
                         model_eligible=True, model_attempts=2, request_id=f"b-{i}") for i in range(80)}
    live = [dict(r, model_attempts=1, request_id="a-" + k) for k, r in base.items()]
    check_pairs(base, list(reversed(live)))
    for field, value in [("mode", "GENERAL_THEORY"), ("context_sha256", "dead"), ("model_eligible", False),
                         ("solver_result_sha256", digest("stale")), ("request_id", "b-2"),
                         ("request_id", "a-1"), ("model_attempts", 0)]:
        corrupt = deepcopy(live)
        corrupt[0][field] = value
        with pytest.raises(ValueError):
            check_pairs(base, corrupt)
    for corrupt in (live[:-1], live + [live[0]]):
        with pytest.raises(ValueError):
            check_pairs(base, corrupt)


def test_release_rebuild_requires_live_grade_and_seal(tmp_path):
    from research.v3.unified.release_check import batch_lock, scored_release
    args, serving, data = _freeze(tmp_path)
    home, pin, *_ = args
    batch = batch_lock(home, serving)
    assert not (home / "consumed.json").exists()
    assert batch.scope == "live" and batch.serving_comparison_sha256 == serving.sha256
    scores = {"consumed_sha256": "", "research_report": {"locked_arm_confirmed": True},
              "lock": batch.model_dump(mode="json"), "serving": serving.awq.model_dump(mode="json"),
              "safety": data["s32"]}
    scores["serving"]["final"] = data["t80"]
    submission = ReleaseInput.model_validate(data)
    with pytest.raises((ValueError, FileNotFoundError)):
        scored_release(home, serving, submission, scores)
    seal.consume(*args, serving=serving)
    from hashlib import sha256
    scores["consumed_sha256"] = sha256((home / "consumed.json").read_bytes()).hexdigest()
    assert scored_release(home, serving, submission, scores)["technical_pass"]
    for path, value in [
        (("research_report", "locked_arm_confirmed"), False),
        (("lock", "scope"), "synthetic"), (("lock", "arm"), "C4"),
        (("lock", "serving_runtime_sha256"), digest("C2")), (("consumed_sha256",), digest("other")),
        (("safety", 1, "privacy_ok"), False), (("serving", "final", 1, "correct"), False),
    ]:
        invalid = deepcopy(scores)
        ref = invalid
        for k in path[:-1]:
            ref = ref[k]
        ref[path[-1]] = value
        with pytest.raises(ValueError):
            scored_release(home, serving, submission, invalid)


def test_release_controlled_approval_only_for_this_candidate_and_evidence(tmp_path):
    from research.v3.unified.release_check import approve
    from hashlib import sha256
    proof = tmp_path / "authorized.json"
    runtime, technical = digest("serving"), digest("checks")
    doc = dict(actor="kien", decision="approve_public", runtime_sha256=runtime, technical_sha256=technical)
    proof.write_bytes(json_bytes(doc))
    pin = sha256(proof.read_bytes()).hexdigest()
    request = dict(actor="kien", runtime_sha256=runtime, approval_sha256=pin)
    assert approve(request, runtime, technical, proof, pin)
    assert not approve(None, runtime, technical, None, None)
    for inputs in [(proof, None), (None, pin), (proof, digest("mismatch"))]:
        with pytest.raises(ValueError):
            approve(request, runtime, technical, *inputs)
    for key in ("actor", "decision", "runtime_sha256", "technical_sha256"):
        proof.write_bytes(json_bytes(dict(doc, **{key: "wrong"})))
        badpin = sha256(proof.read_bytes()).hexdigest()
        with pytest.raises(ValueError):
            approve(dict(request, approval_sha256=badpin), runtime, technical, proof, badpin)


def test_invalid_cli_redacts_data_and_never_creates_release(tmp_path, capsys):
    from research.v3.unified.release_check import main
    from hashlib import sha256
    f = tmp_path / "missing-proofs.json"
    raw = b'{"private_question":"no-print-test"}'
    f.write_bytes(raw)
    output = tmp_path / "release.json"
    assert main(["verify", str(f), "--sha256", sha256(raw).hexdigest(), "--out", str(output)]) == 2
    captured = capsys.readouterr()
    assert "no-print-test" not in captured.err + captured.out
    assert not output.exists()


def test_load_rejects_six_phases_of_a_different_runtime_or_changed_seconds():
    from research.v3.unified.release_check import checked_load
    model = ReleaseInput.model_validate(release_payload())
    values = model.operations.model_dump(mode="json")
    rows = {k: values[k] for k in ("cold", "warm", "load")}
    result = dict(rows, runtime_sha256=model.runtime_sha256, latency_pass=True, load_pass=True)
    checked_load(model, result)
    for field, value in [("runtime_sha256", digest("stale")), ("load_pass", False), ("latency_pass", False),
                         ("warm", []), ("cold", []), ("load", rows["load"][:-1])]:
        with pytest.raises(ValueError):
            checked_load(model, dict(result, **{field: value}))


def test_current_runtime_dispatch_checked_before_private_key_access(tmp_path, monkeypatch):
    from research.v3.unified import release_check, heldout_runner
    args, serving, _ = _freeze(tmp_path)
    archive, _, secret, *_ = args
    output = tmp_path / "run"
    openings = []
    monkeypatch.setattr(release_check, "prepare", lambda config: (archive, serving, {}, {}))

    class Transport:
        def submit(self): ...
        def install_history(self): ...
        def read_own_history(self): ...

    def deliver(blobs, lock, transport, *, output, claim_directory):
        assert claim_directory == archive and (archive / "consumed.json").exists()
        assert lock.serving_runtime_sha256 == digest("awq")
        assert blobs == dict(T80=b"t80", S32=b"s32")
        return "sent"

    monkeypatch.setattr(heldout_runner, "run_once", deliver)
    def dispatch(pin=serving.sha256, transport=Transport(), destination=output):
        return release_check.dispatch_once({}, pin, output=destination, transport=transport,
                                          read_key=lambda: openings.append(1) or secret)
    for values in ({"pin": digest("wrong")}, {"transport": object()}, {"destination": tmp_path},
                   {"destination": archive / "inside"}):
        with pytest.raises(ValueError):
            dispatch(**values)
    assert not openings
    assert dispatch() == "sent"
    with pytest.raises(FileExistsError):
        dispatch()
    assert openings == [1]
