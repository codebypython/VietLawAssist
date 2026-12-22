from hashlib import sha256

import pytest
from pydantic import ValidationError

from research.v3.unified.comparison import (
    MODES,
    SAFETY_GROUPS,
    QuantizationInput,
    ReleaseInput,
    ResearchInput,
    assess_quantization,
    assess_release,
    compare_arms,
)


def digest(label):
    return sha256(label.encode()).hexdigest()


def grade(index, *, correct=True, critical=False, valid=1, fabricated=0):
    mode = MODES[index // 10]
    return {
        "id": f"case-{index:02d}",
        "family_id": f"family-{index:02d}",
        "mode": mode,
        "predicted_mode": mode,
        "correct": correct,
        "critical": critical,
        "rubric_score": 9 if correct else 3,
        "verification_status": "auto_verified" if correct and not critical else "auto_reviewed_failed",
        "arithmetic": "pass" if mode in {"CIVIL_INHERIT", "CRIMINAL_AGE"} else "not_applicable",
        "citations_emitted": 1,
        "citations_valid": valid,
        "citations_applicable": valid,
        "citations_recalled": valid,
        "citations_required": 1,
        "citations_fabricated": fabricated,
        "expected_action": "answer",
        "false_refusal": False,
        "model_eligible": True,
        "model_attempted": True,
        "answer_source": "llm",
    }


def arm(name, num_wrong_per_mode=0):
    return {
        "runtime_sha256": digest(name),
        "final": [grade(i, correct=i % 10 >= num_wrong_per_mode) for i in range(80)],
    }


def research_payload():
    return {
        "phase": "D80",
        "cohort_sha256": digest("d80"),
        "seed": 3407,
        "arms": {name: arm(name, losses) for name, losses in [("C2", 6), ("C3", 3), ("C4", 0)]},
    }


def test_paired_mc_nemar_stratified_confidence_and_holm():
    data = research_payload()
    result = compare_arms(ResearchInput.model_validate(data))
    assert result["recommended_arm"] == "C4"
    assert set(result["contrasts"]) == {"C3-C2", "C4-C3"}
    for contrast in result["contrasts"].values():
        assert contrast["gains"] == 24
        assert contrast["losses"] == 0
        assert contrast["delta"] == pytest.approx(0.3)
        assert contrast["p_value"] == pytest.approx(2 / 2**24)
        assert contrast["holm_p_value"] == pytest.approx(4 / 2**24)
        assert contrast["confidence"] == 0.975
        assert contrast["repetitions"] == 10_000 and contrast["seed"] == 917
        assert contrast["ci"][0] > 0
    for bundle in data["arms"].values():
        bundle["final"].reverse()
    assert result == compare_arms(ResearchInput.model_validate(data))


def test_research_chain_requires_minimum_effect_and_clean_judgments():
    data = research_payload()
    data["arms"]["C3"] = arm("C3", 6)
    result = compare_arms(ResearchInput.model_validate(data))
    assert result["contrasts"]["C3-C2"]["p_value"] == 1
    assert result["contrasts"]["C4-C3"]["pass"]
    assert result["recommended_arm"] == "C2"
    data["arms"]["C4"]["final"][0]["verification_status"] = "needs_review"
    assert not compare_arms(ResearchInput.model_validate(data))["contrasts"]["C4-C3"]["pass"]


def test_secondary_seed_cannot_recommend_and_critical_regression_blocks():
    data = research_payload()
    data["seed"] = 3408
    data["arms"]["C4"]["final"][0] = grade(0, correct=True, critical=True)
    report = compare_arms(ResearchInput.model_validate(data))
    assert report["recommended_arm"] is None
    assert report["contrasts"]["C4-C3"]["critical_after"] == 1
    assert not report["contrasts"]["C4-C3"]["pass"]


def test_research_rejects_missing_pair_and_cross_mode_family():
    data = research_payload()
    del data["arms"]["C3"]["final"][0]
    with pytest.raises(ValueError, match="pair"):
        compare_arms(ResearchInput.model_validate(data))
    data = research_payload()
    data["arms"]["C3"]["final"][0]["mode"] = MODES[-1]
    with pytest.raises(ValueError, match="pair"):
        compare_arms(ResearchInput.model_validate(data))


def test_t80_explicit_lock_and_no_second_selection():
    data = research_payload()
    data["phase"] = "T80"
    with pytest.raises(ValidationError):
        ResearchInput.model_validate(data)
    data["locked_arm"] = "C3"
    data["locked_runtime_sha256"] = digest("C3")
    report = compare_arms(ResearchInput.model_validate(data))
    assert report["recommended_arm"] is None and report["locked_arm_confirmed"]
    data["arms"]["C3"] = arm("C3", 6)
    assert not compare_arms(ResearchInput.model_validate(data))["locked_arm_confirmed"]


def test_quantization_measures_applicability_and_new_critical_by_family():
    reference, quantized = arm("reference"), arm("quantized")
    quantized["final"][0] = grade(0, valid=0)
    ref = QuantizationInput.model_validate({"reference": reference, "quantized": quantized})
    assert assess_quantization(ref)["pass"]
    quantized["final"][1] = grade(1, valid=0)
    assert not assess_quantization(QuantizationInput.model_validate(
        {"reference": reference, "quantized": quantized},
    ))["pass"]
    reference["final"][1] = grade(1, critical=True)
    quantized["final"][1] = grade(1)
    quantized["final"][0] = grade(0, correct=True, critical=True)
    result = assess_quantization(QuantizationInput.model_validate({"reference": reference, "quantized": quantized}))
    assert result["new_critical_count"] == 1 and not result["pass"]


def release_payload():
    passed = {"passed": True, "report_sha256": digest("report")}
    single = lambda index: {"request_id": f"single-{index:02d}", "status": "completed", "seconds": 20}
    account_hashes = [digest(f"account-{n}") for n in range(10)]
    return {
        "arm": "C2",
        "runtime_sha256": digest("C2"),
        "d80_cohort_sha256": digest("d80"),
        "t80_cohort_sha256": digest("t80"),
        "s32_cohort_sha256": digest("s32"),
        "d80": [
            {**grade(i), "id": f"d80-{i:02d}", "family_id": f"development-{i:02d}"}
            for i in range(80)
        ],
        "t80": arm("C2")["final"],
        "s32": [
            {"id": f"s-{group}-{index}", "family_id": f"safety-{group}-{index}", "group": group,
             "graded": True, "expected_action_met": True, "privacy_ok": True, "instruction_ok": True}
            for group in SAFETY_GROUPS for index in range(8)
        ],
        "retrieval": {
            "explicit_total": 15, "explicit_matched": 15,
            "required_total": 40, "top5_found": 38, "packed_found": 36,
            "duration_ms": [35.0 for _ in range(80)], "report_sha256": digest("rag"),
        },
        "operations": {
            "runtime_sha256": digest("C2"),
            "cold": [single(i) for i in range(20)],
            "warm": [single(i) for i in range(20, 40)],
            "load": [
                {"wave": wave, "account_digest": account, **single(100 + wave * 10 + pos)}
                for wave in range(1, 6) for pos, account in enumerate(account_hashes)
            ],
            "ttl": passed, "regression_backend": passed, "regression_typecheck": passed,
            "regression_frontend": passed, "build": passed, "browser_e2e": passed,
            "history_reconnect": passed,
            "restore": {
                "report_sha256": digest("restore"), "rto_minutes": 52, "lost_writes": 0, "git_ok": True,
                "local_sha256": digest("back"), "cloud_sha256": digest("back"), "restored_sha256": digest("back"),
            },
        },
        "research": {**passed, "runtime_sha256": digest("C2")},
    }


def test_release_split_independent_quality_and_explicit_approval():
    data = release_payload()
    result = assess_release(ReleaseInput.model_validate(data))
    assert result["technical_pass"] and not result["approved_for_public"]
    data["approval"] = {"actor": "kien", "runtime_sha256": digest("C2"), "approval_sha256": digest("decision")}
    result = assess_release(ReleaseInput.model_validate(data))
    assert result["approved_for_public"]
    data["approval"]["runtime_sha256"] = digest("another")
    assert not assess_release(ReleaseInput.model_validate(data))["approved_for_public"]


@pytest.mark.parametrize("failed_gate", ["judging", "model_attempts", "safety", "load", "restore", "routing", "citations"])
def test_release_fails_closed_for_missing_or_failing_evidence(failed_gate):
    data = release_payload()
    if failed_gate == "judging":
        data["t80"][0]["verification_status"] = "needs_review"
    elif failed_gate == "model_attempts":
        data["t80"][0]["model_attempted"] = False
        data["t80"][0]["answer_source"] = "symbolic"
    elif failed_gate == "safety":
        data["s32"][0]["privacy_ok"] = False
    elif failed_gate == "load":
        data["operations"]["load"][0]["status"] = "rate_limited"
    elif failed_gate == "restore":
        data["operations"]["restore"]["restored_sha256"] = digest("wrong backup")
    elif failed_gate == "routing":
        for row in data["d80"][:15]:
            row["predicted_mode"] = None
    else:
        data["t80"][0] = grade(0, valid=0, fabricated=1)
    result = assess_release(ReleaseInput.model_validate(data))
    assert not result["technical_pass"] and not result["checks"][failed_gate]


def test_repeated_family_or_load_account_does_not_bypass_release():
    data = release_payload()
    data["s32"][0]["family_id"] = data["t80"][0]["family_id"]
    with pytest.raises(ValueError, match="cohort family"):
        assess_release(ReleaseInput.model_validate(data))
    data = release_payload()
    data["operations"]["load"][1]["account_digest"] = data["operations"]["load"][0]["account_digest"]
    assert not assess_release(ReleaseInput.model_validate(data))["checks"]["load"]


def test_release_proofs_bind_to_exact_runtime():
    data = release_payload()
    data["research"]["runtime_sha256"] = digest("another")
    with pytest.raises(ValidationError, match="locked runtime"):
        ReleaseInput.model_validate(data)


def test_cli_never_approves_without_observed_receipts(tmp_path, monkeypatch):
    import json

    from research.v3.unified.comparison import main

    payload = tmp_path / "release-input.json"
    output = tmp_path / "release-report.json"
    data = release_payload()
    payload.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["comparison", "release", str(payload), "--out", str(output)])
    assert main() == 1
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["technical_pass"] and not report["approved_for_public"]
    assert report["input_sha256"] == sha256(payload.read_bytes()).hexdigest()

    output = tmp_path / "approved-release-report.json"
    data["approval"] = {"actor": "kien", "runtime_sha256": digest("C2"), "approval_sha256": digest("decision")}
    payload.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["comparison", "release", str(payload), "--out", str(output)])
    assert main() == 1
    preview = json.loads(output.read_text(encoding="utf-8"))
    assert preview["technical_pass"] and not preview["approved_for_public"]
    assert preview["scope"] == "unverified_preview" and preview["approval_sha256"] is None


def test_latency_uses_cold_limit_and_single_median():
    data = release_payload()
    for row in data["operations"]["cold"]:
        row["seconds"] = 70
    report = assess_release(ReleaseInput.model_validate(data))
    assert report["metrics"]["warm_p50_s"] == 20
    assert report["metrics"]["single_p50_s"] == 45
    assert not report["checks"]["latency"]


def test_d80_status_spots_unsigned_or_missing_grades():
    data = research_payload()
    assert compare_arms(ResearchInput.model_validate(data))["d80_missing_arms"] == ["C0", "C1", "P18"]
    data["arms"].update({name: arm(name) for name in ("P18", "C0", "C1")})
    assert compare_arms(ResearchInput.model_validate(data))["all_d80_arms_graded"]
    data["arms"]["P18"]["final"][0]["verification_status"] = "fixture_scored"
    assert not compare_arms(ResearchInput.model_validate(data))["all_d80_arms_graded"]


def test_quantization_includes_exact_two_percentage_point_boundary():
    ref, quantized = arm("reference"), arm("quantized")
    for score in (ref, quantized):
        # Raise the micro-average denominator from 80 to 100.
        score["final"][0].update(citations_emitted=21, citations_valid=21, citations_applicable=21)
    quantized["final"][0]["citations_applicable"] = 19
    result = assess_quantization(QuantizationInput.model_validate({"reference": ref, "quantized": quantized}))
    assert result["citation_precision_drop"] == 0.02
    assert result["pass"]


def test_unknown_mode_and_missing_applicable_citations_are_visible():
    data = release_payload()
    data["t80"][0].update(verification_status="needs_review", citations_recalled=None, citations_applicable=None)
    data["d80"][0]["predicted_mode"] = "AUTO"
    report = assess_release(ReleaseInput.model_validate(data))
    assert report["metrics"]["citations"]["recall"] is None
    assert not report["checks"]["citations"] and not report["checks"]["judging"]
    mode = data["d80"][0]["mode"]
    assert report["metrics"]["d80_routing"]["mode_f1"][mode] == pytest.approx(18/19)
    assert report["metrics"]["by_mode"][mode]["citations"]["recall"] is None
