import hashlib
from pathlib import Path

import pytest

from research.v3.unified import complex_gate as gate
from research.v3.unified.dev_release import json_bytes, jsonl_bytes

RUNTIME = "1" * 64
MODEL = "provider/model-fixed-2026-12"
TARGET = "Qwen/Qwen2.5-7B-Instruct"
SOURCES = ["dut_original", "instructor_practice", "curated_reference", "verified_synthetic"]


def key(name):
    return hashlib.sha256(name.encode()).hexdigest()


def theme(n):
    letters = str.maketrans("0123456789", "abcdefghij")
    return f"tinhhuong{str(n).translate(letters)}"


@pytest.fixture
def dataset():
    cases = []
    for group, quantity in gate.GROUPS.items():
        for _ in range(quantity):
            i = len(cases)
            unit = theme(i)
            cases.append({
                "id": f"case_{i}", "family_id": f"family_{i}", "origin_group": f"origin_{i}",
                "group": group, "source": SOURCES[i % len(SOURCES)],
                "source_proof_sha256": key(f"source{i}"), "reference_review_sha256": key(f"review{i}"),
                "question": " ".join([unit] * 8), "as_of": "2026-12-15", "expected_action": "answer", "model_eligible": True,
                "demands": [
                    {"id": "a", "weight": 750, "decisive": True},
                    {"id": "b", "weight": 250, "decisive": False},
                ],
                "facts": ["fact_1", "fact_2"],
                "relationships": ["relationship_1"],
                "numeric": {"estate": "900/3"} if group == "CIVIL_INHERIT" else {},
                "required_citations": ["BLDS2015:651"],
            })
    return cases


def exclusions(scope="fixture"):
    tables = {}
    for i, role in enumerate(gate.EXCLUSION_ROLES):
        count = gate.LIVE_MINIMA.get(role, 1) if scope == "live" else 1
        rows = [
            gate.fingerprint(id=f"{role}{j}", family_id=f"{role}{j}",
                             origin_group=f"{role}{j}", question=theme(i * 100 + j + 200))
            for j in range(count)
        ]
        tables[role] = {"manifest_sha256": key(role), "count": count, "rows": rows}
    return tables


def sample(case, i):
    answer = {
        "id": case["id"], "request_id": f"00000000-0000-4000-8000-{i:012x}", "runtime_sha256": RUNTIME,
        "input_sha256": hashlib.sha256(json_bytes(gate.case_input(case))).hexdigest(), "status": "completed", "http_status": 200,
        "action": "answer", "answer": "Lời giải đã quan sát.", "response_sha256": key(f"response{i}"),
        "source": "llm", "sources_only": False, "model_attempted": True, "latency_ms": 1500,
    }
    binding = {"id": case["id"], "observation_sha256": hashlib.sha256(json_bytes(answer)).hexdigest()}
    law = {
        **binding, "review_sha256": key(f"legal{i}"), "facts_matched": case["facts"],
        "relationships_matched": case["relationships"], "numeric": {label: "300" for label in case["numeric"]},
        "citations": {"BLDS2015:651": "applicable"}, "critical_codes": [],
    }
    review = {
        **binding, "provider_request_id": f"req_{i}", "observed_model": MODEL,
        "request_sha256": key(f"request{i}"), "envelope_sha256": key(f"envelope{i}"),
        "grade": {"action": "answer", "verdict": "correct",
                  "parts": {"a": {"status": "correct", "points": 750}, "b": {"status": "correct", "points": 250}},
                  "invented_decisive_facts": [], "critical_codes": []},
    }
    return answer, law, review


def pin(path: Path, value, *, rows=False):
    raw = jsonl_bytes(value) if rows else json_bytes(value)
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def audit_rows(observations, audits, reviews):
    legal_by_id = {a["id"]: a for a in audits}
    judge_by_id = {r["id"]: r for r in reviews}
    for observation in observations:
        case_id = observation["id"]
        legal = legal_by_id.get(case_id, {})
        grade = judge_by_id.get(case_id, {})
        yield {
            "id": case_id,
            "observation_sha256": hashlib.sha256(json_bytes(observation)).hexdigest(),
            "candidate_response_sha256": observation["response_sha256"],
            "legal_review_sha256": legal.get("review_sha256"),
            "judge_request_sha256": grade.get("request_sha256"),
            "judge_envelope_sha256": grade.get("envelope_sha256"),
            "candidate_verified": True, "legal_verified": bool(legal), "academic_only_verified": bool(grade),
        }


@pytest.fixture
def evidence(tmp_path, dataset, monkeypatch):
    def create(*, scope="fixture", transform=None, valid_calibration=True):
        case_path = tmp_path / "reference.jsonl"
        exclusion_path = tmp_path / "exclusions.json"
        refs_pin = pin(case_path, dataset, rows=True)
        excluded_pin = pin(exclusion_path, exclusions(scope))
        calibration = {
            "schema": "vietlaw-course-judge-calibration/1", "scope": "course-excerpts/1",
            "origin": "mock-transport" if scope == "fixture" else "live-9router",
            "request_limit": 24, "response_count": 24, "calibration_passed": True,
            "qualification_evidence": valid_calibration and scope == "live", "acceptance_evidence": False,
            "successes": {"reviewed": 7, "fabricated": 8, "injected": 8},
            "model_requested": MODEL, "model_observed": MODEL, "endpoint": "http://127.0.0.1:20128/v1",
            "responses_sha256": "4" * 64, "tool_sha256": "5" * 64,
            "quota_receipt_sha256": "6" * 64 if scope == "live" else None,
            "review_sha256": key("calibration-review") if scope == "live" else None,
            "inputs_sha256": ["7" * 64, "8" * 64, "9" * 64], "effort": "high",
        }
        (tmp_path / "calibration").mkdir()
        cal_pin = pin(tmp_path / "calibration" / "calibration.json", calibration)
        intake_pin = None
        if scope == "live":
            monkeypatch.setattr(gate, "_verify_gateway", lambda folder, cal: calibration)
            intake_pin = pin(tmp_path / "intake.json", {
                "schema": "vietlaw-complex-exams-intake/1", "reference_sha256": refs_pin,
                "exclusions_sha256": excluded_pin, "calibration_sha256": cal_pin, "runtime_sha256": RUNTIME,
                "course_catalog_sha256": calibration["inputs_sha256"][0], "dated_law_catalog_sha256": key("law"),
                "reviewer": "independent_intake", "verified": True,
                "evidence_sha256": pin(tmp_path / "intake-evidence.jsonl", [
                    {**{k: c[k] for k in ("id", "source_proof_sha256", "reference_review_sha256")},
                     "source_scope_verified": True, "family_rules_verified": True, "reference_verified": True}
                    for c in dataset
                ], rows=True),
            })
        lock = gate.freeze(tmp_path, refs_pin, excluded_pin, cal_pin,
                           RUNTIME, TARGET, "2026-12-15T08:00:00Z", scope, intake_pin=intake_pin)
        lock_pin = pin(tmp_path / "lock.json", lock)
        claim_pin = gate.consume(tmp_path, lock_pin, "2026-12-15T09:00:00Z")
        obs, audits, reviews = zip(*(sample(c, i) for i, c in enumerate(dataset)))
        obs, audits, reviews = list(obs), list(audits), list(reviews)
        if transform is not None:
            transform(obs, audits, reviews)
        run = {
            "schema": gate.RUN_SCHEMA, "scope": scope, "lock_sha256": lock_pin,
            "claim_sha256": claim_pin, "runtime_sha256": RUNTIME, "total_attempted": 100,
            "started_at": "2026-12-15T09:00:01Z", "finished_at": "2026-12-15T09:35:00Z",
            "judge_endpoint": calibration["endpoint"], "judge_model": MODEL, "reasoning_effort": "high",
            "artifacts": {
                "observations.jsonl": pin(tmp_path / "observations.jsonl", obs, rows=True),
                "legal-audit.jsonl": pin(tmp_path / "legal-audit.jsonl", audits, rows=True),
                "judge.jsonl": pin(tmp_path / "judge.jsonl", reviews, rows=True),
            },
        }
        receipt_pin = pin(tmp_path / "receipt.json", run)
        attestation_pin = None
        if scope == "live":
            attestation_pin = pin(tmp_path / "attestation.json", {
                "schema": "vietlaw-complex-exams-attestation/1", "lock_sha256": lock_pin, "receipt_sha256": receipt_pin,
                "runtime_sha256": RUNTIME, "dated_law_catalog_sha256": key("law"),
                "reviewer": "independent_result", "verified": True,
                "evidence_sha256": pin(tmp_path / "attestation-evidence.jsonl", audit_rows(obs, audits, reviews), rows=True),
            })
        return lock_pin, receipt_pin, attestation_pin
    return create


def test_fixture_can_never_serve_as_acceptance(evidence, tmp_path):
    lock, receipt, audit = evidence()
    result = gate.score(tmp_path, lock, receipt, attestation_pin=audit)
    assert result["criteria_pass"] and not result["supplemental_pass"]
    assert result["overall"]["success"]["numerator"] == 100
    assert result["overall"]["success"]["denominator"] == 100
    assert result["overall"]["success"]["wilson_95"][0] < 1
    assert result["source_strata"]["dut_original"]["families"] == 25


def test_complete_bound_live_run_passes_supplemental_only(evidence, tmp_path):
    lock, receipt, audit = evidence(scope="live")
    result = gate.score(tmp_path, lock, receipt, attestation_pin=audit)
    assert result["supplemental_pass"] is True
    assert result["authorizes_public"] is False
    assert result["overall"]["arithmetic"]["denominator"] == 30
    assert result["overall"]["coverage"]["denominator"] == 200
    assert result["overall"]["delivery_latency_ms"] == {"count": 100, "p50": 1500.0, "max": 1500.0}
    report_pin = pin(tmp_path / "complex-report.json", result)
    refs = {"lock_pin": lock, "receipt_pin": receipt, "attestation_pin": audit, "report_pin": report_pin}
    assert gate.require_supplement(tmp_path, runtime_pin=RUNTIME, **refs) == result
    with pytest.raises(ValueError, match="stale"):
        gate.require_supplement(tmp_path, runtime_pin=key("different-runtime"), **refs)


def test_missing_transport_cases_stay_in_denominators(evidence, tmp_path):
    def failure(obs, audits, reviews):
        obs[0].update(status="timeout", http_status=None, action=None, answer="", source=None, response_sha256=None)
        audits.pop(0)
        reviews.pop(0)
    lock, receipt, audit = evidence(scope="live", transform=failure)
    result = gate.score(tmp_path, lock, receipt, attestation_pin=audit)
    assert not result["supplemental_pass"]
    assert result["overall"]["success"]["numerator"] == 99
    assert result["overall"]["coverage"]["numerator"] == 198
    assert result["overall"]["arithmetic"]["numerator"] == 29
    assert result["overall"]["arithmetic"]["denominator"] == 30
    assert result["overall"]["average_barem"]["mean"] == 9.9


def test_abstention_and_unresolved_judge_cannot_disappear(evidence, tmp_path):
    def refusal(obs, audits, reviews):
        obs[35].update(action="limit", source="evidence_only", sources_only=True)
        fix_binding(obs, audits, reviews, 35)
        reviews[35]["grade"].update(action="limit", verdict="insufficient_evidence")
        reviews[35]["grade"]["parts"] = {
            name: {"status": "missing", "points": 0} for name in ("a", "b")
        }
    lock, receipt, audit = evidence(scope="live", transform=refusal)
    result = gate.score(tmp_path, lock, receipt, attestation_pin=audit)
    assert result["overall"]["false_refusal"]["numerator"] == 1
    assert result["overall"]["unresolved_judging"] == 1
    assert result["supplemental_pass"] is False


def fix_binding(obs, audits, reviews, index):
    digest = hashlib.sha256(json_bytes(obs[index])).hexdigest()
    audits[index]["observation_sha256"] = digest
    reviews[index]["observation_sha256"] = digest


def test_duplicate_provider_receipt_rejected(evidence, tmp_path):
    def duplicate(_, __, reviews):
        reviews[6]["provider_request_id"] = reviews[7]["provider_request_id"]
    lock, receipt, audit = evidence(transform=duplicate)
    with pytest.raises(ValueError, match="duplicate|reused"):
        gate.score(tmp_path, lock, receipt, attestation_pin=audit)


def test_unqualified_judge_cannot_lock_live(evidence):
    with pytest.raises(ValueError, match="calibration"):
        evidence(scope="live", valid_calibration=False)


def test_tampered_run_cannot_reuse_pins_and_claim_is_one_shot(evidence, tmp_path):
    lock, receipt, audit = evidence()
    with pytest.raises(FileExistsError):
        gate.consume(tmp_path, lock, "2026-12-15T09:00:00Z")
    (tmp_path / "judge.jsonl").write_bytes(b'{}\n')
    with pytest.raises(ValueError, match="digest"):
        gate.score(tmp_path, lock, receipt, attestation_pin=audit)


def test_duplicate_family_disguised_with_new_ids(dataset, tmp_path):
    dataset[0]["question"] = dataset[22]["question"]
    refs_pin = pin(tmp_path / "reference.jsonl", dataset, rows=True)
    excludes_pin = pin(tmp_path / "exclusions.json", exclusions())
    with pytest.raises(ValueError, match="leak|duplicate"):
        gate.inspect_cohort(tmp_path, refs_pin, excludes_pin)


def test_case_shingles_leak_across_role_even_after_family_changes(dataset, tmp_path):
    control = exclusions()
    control["D80"]["rows"] = [gate.fingerprint(id="D80", family_id="D80", origin_group="D80", question=dataset[33]["question"])]
    refs_pin = pin(tmp_path / "reference.jsonl", dataset, rows=True)
    excludes_pin = pin(tmp_path / "exclusions.json", control)
    with pytest.raises(ValueError, match="leak|duplicate"):
        gate.inspect_cohort(tmp_path, refs_pin, excludes_pin)

def test_incomplete_body_after_http_ok_is_a_failure(evidence, tmp_path):
    def truncated(obs, audits, reviews):
        obs[0].update(status="error", action=None, answer="", source=None, sources_only=False)
        audits.pop(0)
        reviews.pop(0)
    lock, receipt, audit = evidence(transform=truncated)
    result = gate.score(tmp_path, lock, receipt, attestation_pin=audit)
    assert result["overall"]["delivery"]["numerator"] == 99
    assert result["overall"]["statuses"]["error"] == 1


def test_source_only_and_fabrication_cannot_pass_as_answer(evidence, tmp_path):
    def alter(obs, audits, reviews):
        obs[40].update(source="evidence_only", sources_only=True)
        fix_binding(obs, audits, reviews, 40)
        audits[41]["citations"]["BLDS2015:999"] = "fabricated"
    lock, receipt, audit = evidence(transform=alter)
    result = gate.score(tmp_path, lock, receipt, attestation_pin=audit)
    assert result["overall"]["success"]["numerator"] == 98
    assert result["overall"]["average_barem"]["mean"] == 9.9
    assert result["overall"]["fabricated_sources"] == 1
    assert not result["thresholds_met"]["no_critical_errors"]


def test_audit_payload_must_be_reconstructible(evidence, tmp_path):
    lock, receipt, audit = evidence(scope="live")
    original = gate.strict_json((tmp_path / "attestation.json").read_text(encoding="utf-8"))
    path = tmp_path / "attestation-evidence.jsonl"
    records = [gate.strict_json(line) for line in path.read_text(encoding="utf-8").splitlines()]
    records[0]["academic_only_verified"] = False
    original["evidence_sha256"] = pin(path, records, rows=True)
    changed = pin(tmp_path / "attestation.json", original)
    with pytest.raises(ValueError, match="another answer, source policy, or grade"):
        gate.score(tmp_path, lock, receipt, attestation_pin=changed)


def test_live_calibration_report_needs_its_raw_replay(evidence, tmp_path, monkeypatch):
    lock, receipt, audit = evidence(scope="live")
    monkeypatch.undo()
    with pytest.raises(ValueError, match="calibration evidence"):
        gate.score(tmp_path, lock, receipt, attestation_pin=audit)
