"""Synthetic scores and a throwaway archive only. Never open the project's holdout."""
from copy import deepcopy
from hashlib import sha256
import json
import sys

import pytest

from engine.tests.test_v3_comparison import arm, digest, grade, release_payload
from research.v3.unified import comparison, sealed_evaluation as seal
from research.v3.unified.comparison_contract import ArmScores, ReleaseInput
from research.v3.unified.dev_release import json_bytes


def test_unbound_command_cannot_approve_a_self_report(tmp_path, monkeypatch, capsys):
    payload = release_payload()
    payload["approval"] = dict(actor="kien", runtime_sha256=digest("C2"), approval_sha256=digest("fake"))
    f = tmp_path / "self.json"
    f.write_bytes(json_bytes(payload))
    monkeypatch.setattr(sys, "argv", ["comparison", "release", str(f)])
    assert comparison.main() == 1
    report = json.loads(capsys.readouterr().out)
    assert report["technical_pass"] and not report["approved_for_public"]
    assert report["scope"] == "unverified_preview"


def _scores(label):
    return ArmScores.model_validate(arm(label))


@pytest.mark.parametrize("candidate", ["C2", "C3", "C4"])
def test_arm_controls_exact_comparisons(candidate):
    from research.v3.unified.serving_gate import compare_variants
    before, merged, after = map(_scores, ("reference", "merged", "awq"))
    selected = None if candidate == "C2" else merged
    report = compare_variants(candidate, before, after, merged=selected)
    assert report["pass"] and report["arm"] == candidate
    assert report["runtime_sha256"] == after.runtime_sha256
    assert (report["merged_to_awq"] is None) == (selected is None)
    assert report["reference_to_awq"]["reference_runtime_sha256"] == before.runtime_sha256
    with pytest.raises(ValueError):
        compare_variants(candidate, before, after, merged=merged if selected is None else None)
    with pytest.raises(ValueError):
        compare_variants(candidate, before, before, merged=selected)


@pytest.mark.parametrize("mutation", ["merged_pair","awq_review","new_critical","loss_reference","loss_merged"])
def test_quantization_requires_both_comparisons(mutation):
    from research.v3.unified.serving_gate import compare_variants
    before, merged, after = map(_scores, ("reference", "merged", "awq"))
    if mutation == "merged_pair":
        merged.final[0].family_id = "other"
        with pytest.raises(ValueError):
            compare_variants("C3", before, after, merged=merged)
        return
    if mutation == "awq_review":
        after.final[1].verification_status = "needs_review"
    elif mutation == "new_critical":
        after.final[2].critical = True
    else:
        for index in [1, 2]:
            after.final[index].citations_applicable = 0
            after.final[index].citations_recalled = 0
            same = merged if mutation == "loss_reference" else before
            same.final[index] = after.final[index].model_copy()
    report = compare_variants("C3", before, after, merged=merged)
    assert not report["pass"]


def _freeze(tmp_path):
    from research.v3.unified.serving_gate import ServingDecision, compare_variants
    data = release_payload()
    base = data["d80"]
    arms = {name: dict(runtime_sha256=digest(name), final=deepcopy(base))
            for name in ("P18", "C0", "C1", "C2", "C3", "C4")}
    development = dict(phase="D80", cohort_sha256=digest("d80"), seed=3407, arms=arms)
    bindings = seal.identity_bindings(base, [
        dict(id=row["id"], family_id=row["family_id"], mode=row["mode"],
             oracle=dict(action="answer", numeric=[1] if row["arithmetic"] == "pass" else []),
             required_sources=["s"]) for row in data["t80"]
    ], data["s32"])
    secret = b"f" * 32
    home = tmp_path / "fixture"
    pin = seal.write_archive(home, {"T80": b"t80", "S32": b"s32"}, secret,
                             dict(schema=seal.SCHEMA, d80_cohort_sha256=digest("d80"), **bindings))
    research = {a: digest(a) for a in ("C2", "C3", "C4")}
    runtime = digest("awq")
    awq = ArmScores(runtime_sha256=runtime, final=base)
    report = compare_variants("C2", ArmScores.model_validate(arms["C2"]), awq)
    serving = ServingDecision(development, digest("matrix"), report, awq, digest("inputs"), pin)
    data.update(runtime_sha256=runtime, quantized=True)
    data["operations"]["runtime_sha256"] = runtime
    data["research"].update(runtime_sha256=runtime, report_sha256=digest("matrix"))
    data["quantization"] = dict(passed=True, runtime_sha256=runtime, report_sha256=serving.sha256)
    return (home, pin, secret, development, "C2", research), serving, data


def test_lock_records_both_runtime_families_and_is_single_use(tmp_path):
    args, serving, data = _freeze(tmp_path)
    home, pin, *_ = args
    assert seal.consume(*args, serving=serving) == dict(T80=b"t80", S32=b"s32")
    actual = json.loads((home / "consumed.json").read_text())
    assert actual["serving_runtime_sha256"] == digest("awq")
    assert actual["frozen_runtimes"]["C2"] == digest("C2")
    assert actual["serving_comparison_sha256"] == serving.sha256
    result = seal.verify_submission(home, pin, ReleaseInput.model_validate(data), serving=serving)
    assert result["technical_pass"] and not result["approved_for_public"]
    with pytest.raises(FileExistsError):
        seal.consume(*args, serving=serving)
    with pytest.raises(ValueError):
        seal.verify_submission(home, pin, ReleaseInput.model_validate(data))


@pytest.mark.parametrize("change", ["quantized", "quantization", "research", "observed", "receipt"])
def test_no_runtime_substitution_after_consumption(tmp_path, change):
    args, serving, data = _freeze(tmp_path)
    home, pin, *_ = args
    seal.consume(*args, serving=serving)
    if change == "quantized":
        data["quantized"] = False
    elif change == "observed":
        data["d80"][0]["predicted_mode"] = "FREE_CHAT"
    elif change == "receipt":
        marker = home / "consumed.json"
        lock = json.loads(marker.read_text())
        lock["development_sha256"] = digest("stale")
        marker.write_bytes(json_bytes(lock))
    else:
        data[change]["report_sha256"] = digest("wrong")
    with pytest.raises(ValueError):
        seal.verify_submission(home, pin, ReleaseInput.model_validate(data), serving=serving)


@pytest.mark.parametrize("change", ["selection", "scores", "runtime", "seal", "report"])
def test_wrong_serving_pair_never_claims_the_archive(tmp_path, change):
    args, serving, data = _freeze(tmp_path)
    home = args[0]
    if change == "selection":
        serving.report["arm"] = "C4"
    elif change == "scores":
        serving.awq.final[0].correct = False
    elif change == "runtime":
        serving.awq.runtime_sha256 = digest("C3")
    elif change == "seal":
        args = (home, digest("other"), *args[2:])
    else:
        serving.report["pass"] = False
    with pytest.raises(ValueError):
        seal.consume(*args, serving=serving)
    assert not (home / "consumed.json").exists()
