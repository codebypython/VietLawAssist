from copy import deepcopy
from datetime import date
import hashlib

import pytest

from research.v3.knowledge.intake import review_digest
from research.v3.knowledge.row_checks import VerifiedSigner, parse_rows, validate_rows


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def trial(index=1):
    scope = dict(read="ALLOWED", store="ALLOWED", train="ALLOWED", cloud="UNKNOWN",
                 distribute="UNKNOWN", proof_sha256="1" * 64, targets=["offline"])
    return dict(
        id=f"synthetic-{index}", family_id=f"family-{index}", source_group=f"origin-{index}",
        task="TRUE_FALSE", difficulty="medium", question="Mệnh đề hư cấu có đúng không?",
        facts=["Giả thiết để thử trình kiểm"], assumptions=[], missing=[], as_of="2025-07-01",
        legal_refs=[], sources=[dict(source_id="public-synthetic", version="v1", locator="fixture#1",
                                     content_sha256="2" * 64, kind="authored", rights=deepcopy(scope))],
        context=[], solver=None, label_method="manual_verified",
        rubric=[dict(item="Kết luận", weight=3.5), dict(item="Giải thích", weight=6.5)],
        answer="Sai. Đây chỉ là ngữ liệu giả.", review=dict(status="APPROVED", reviewers=["R1", "R2"],
                    receipt="3" * 64, human_reviewed=True), rights=scope, split="train",
        learning_objective="Rà trình kiểm", scenario_tags=["basic", "natural_synthetic"],
        author_id="author-fixture",
    )


def trust(kind, claim):
    if kind == "review":
        return (
            VerifiedSigner("R1", "person-fixture-1", "subject_expert", True),
            VerifiedSigner("R2", "person-fixture-2", "reviewer", True),
        )
    return True


def audit(rows, version="V1", **kwargs):
    return validate_rows(rows, version, today=date(2026, 12, 14), release=False, **kwargs)


def codes(result):
    return {item.code for item in result.issues}


def test_strict_schema_format_nfc_and_reason_only():
    row = trial()
    good = audit([row], verify_claim=trust)
    assert not good.issues and not good.ok
    for field, bad, code in (("as_of", "2025-02-29", "SCHEMA"),
                             ("id", "bad\n", "ID_FORMAT"),
                             ("answer", "Sa\u0301i", "TEXT_NFC"),
                             ("answer", "\ud800", "TEXT_UTF8"),
                             ("rubric", [{"item":"A", "weight":float("nan")}], "JSON_NUMBER"),
                             ("hidden_prompt", "DO_NOT_PRINT", "SCHEMA")):
        badrow = dict(row, **{field: bad})
        verdict = audit([badrow], verify_claim=trust)
        assert code in codes(verdict)
        assert "DO_NOT_PRINT" not in repr(verdict)


def test_signer_identity_and_bound_proofs_required():
    row = trial()
    assert {"REVIEW", "RIGHTS_PROOF", "ROW_QUALITY", "TOKEN", "ISOLATION"} <= codes(audit([row]))
    seen = {}
    def verify(kind, claim):
        seen.setdefault(kind, []).append(claim)
        return trust(kind, claim)
    assert not audit([row], verify_claim=verify).issues
    assert all(target["row_sha256"] == review_digest(row) for claims in seen.values() for target in claims)
    assert seen["review"][0]["receipt_sha256"] == row["review"]["receipt"]
    def alias(kind, claim):
        if kind == "review":
            return (VerifiedSigner("R1", "same", "subject_expert", True),
                    VerifiedSigner("R2", "same", "reviewer", True))
        return True
    assert "REVIEW" in codes(audit([row], verify_claim=alias))
    def flags(kind, claim):
        return True
    assert "REVIEW" in codes(audit([row], verify_claim=flags))


def test_distractor_needs_rights_and_span_binding():
    row = trial()
    source = deepcopy(row["sources"][0])
    source["source_id"] = "dummy-law"
    source["kind"] = "legal"
    row["sources"].append(source)
    row["context"] = [dict(source_id="dummy-law", span="0..52", role="distractor",
                           text_sha256="4" * 64)]
    row["legal_refs"] = ["dummy-law"]
    source["rights"]["train"] = "UNKNOWN"
    bad = codes(audit([row], verify_claim=trust))
    assert {"RIGHTS_ACTION", "LEGAL_REF"} <= bad
    source["rights"]["train"] = "ALLOWED"
    row["context"][0]["role"] = "support"
    seen = []
    def verify(kind, claim):
        if kind == "citation":
            seen.append(claim)
        return trust(kind, claim)
    assert not audit([row], verify_claim=verify).issues
    assert seen[0]["as_of"] == row["as_of"]
    assert seen[0]["text_sha256"] == row["context"][0]["text_sha256"]
    assert seen[0]["source"]["content_sha256"] == source["content_sha256"]
    assert "RIGHTS_ACTION" in codes(audit([row], target="cloud-locked", verify_claim=verify))


def test_overlap_across_splits_and_number_only_variants():
    row = trial()
    left = dict(row, question="Mẫu thứ 105 ở khung thứ 242 được hiểu ra sao?")
    right = dict(trial(2), question="mẫu thứ 155 ở khung thứ 832 được hiểu ra sao!",
                 split="validation", source_group=row["source_group"].upper())
    result = audit([left, right], verify_claim=trust)
    assert {"CROSS_SPLIT", "QUESTION_OVERLAP"} <= codes(result)
    assert "Mẫu thứ" not in repr(result)


def test_rubric_missing_data_solver_and_release_quota():
    row = trial()
    broken = dict(row, rubric=[dict(item="Trả lời", weight=3)])
    assert "RUBRIC" in codes(audit([broken], verify_claim=trust))
    broken = dict(row, missing=["Dữ kiện cần hỏi"])
    assert "MISSING_LABEL" in codes(audit([broken], verify_claim=trust))
    assert "MODE_QUOTA" in codes(validate_rows([row], "V1", verify_claim=trust))
    assert "SPLIT" in codes(audit([row], version="DEV", verify_claim=trust))
    solver = dict(row, label_method="solver_verified", solver=dict(
        version="v1", result={"synthetic": True}, verification_receipt="5" * 64))
    assert "SOLVER" in codes(audit([solver], verify_claim=lambda k, c: None if k == "solver" else trust(k, c)))


def test_preference_hash_and_training_parent_proof():
    standard = trial()
    row = dict(id="pref1", family_id="family-1", prompt="Mẫu kiểm thử", chosen="Đúng",
               rejected="Sai", prompt_sha256=digest("Mẫu kiểm thử"), chosen_id="ca",
               rejected_id="cb", error_type="synthetic", rights=standard["rights"],
               review=standard["review"], split="train", task="TRUE_FALSE")
    assert not audit([row], "DPO", verify_claim=trust).issues
    row["prompt_sha256"] = digest("changed")
    assert "PREFERENCE" in codes(audit([row], "DPO", verify_claim=trust))
    assert "PREFERENCE_PARENT" in codes(audit([row], "DPO"))


def test_record_framing_and_malformed_values():
    assert parse_rows(b'{"id":"sample"}\n') == [{"id": "sample"}]
    for bad in (b'{"id":1,"id":2}\n', b'{"id":1}\r\n', b'{"id":1}',
                b'\xef\xbb\xbf{"id":1}\n', b'{"id":1e500}\n',
                b'\n', b'{"id":"\xff"}\n'):
        with pytest.raises(ValueError, match=r"^JSONL_[A-Z]+$"):
            parse_rows(bad)
    assert "INPUT" in codes(validate_rows([], [], release=False))


def test_v1_coverage_clean_quota_and_shadow_family():
    from research.v3.knowledge.families import MODES

    tags = ["basic", "advanced", "natural_synthetic", "missing", "ambiguous",
            "counterfactual", "distractor", "historical", "concept_compare",
            "follow_up", "mixed", "refuse", "clarify", "injection"]
    rows = []
    for mode in MODES:
        for index in range(24):
            row = trial(len(rows))
            row["task"] = mode
            # Deterministic synthetic symbols keep prompts lexically disjoint.
            row["question"] = "toy" + chr(0x4e00 + len(rows))
            row["answer"] = "fixture" + chr(0x4e00 + len(rows))
            row["split"] = "validation" if index >= 20 else "train"
            row["scenario_tags"] = [tags[index % len(tags)]]
            if mode in {"CIVIL_INHERIT", "CRIMINAL_AGE"}:
                source = row["sources"][0]
                source["kind"] = "legal"
                row["legal_refs"] = [source["source_id"]]
                row["context"] = [dict(source_id=source["source_id"], span="0..1",
                                       role="support", text_sha256="a"*64)]
            rows.append(row)
    verdict = validate_rows(rows, "V1", verify_claim=trust)
    assert verdict.ok and verdict.counts == {"train": 160, "validation": 32,
                                           "development": 0, "test": 0}
    assert verdict.difficulty_counts["medium"] == 192
    assert len(verdict.scenario_family_counts) == len(tags)
    narrowed = [dict(x, scenario_tags=["basic"]) for x in rows]
    assert "SCENARIO_COVERAGE" in codes(validate_rows(narrowed, "V1", verify_claim=trust))
    assert "MODE_QUOTA" in codes(validate_rows(rows[:-1], "V1", verify_claim=trust))


def test_complete_dev_requires_8_ordinary_1_clarification_1_exception_each_mode():
    from research.v3.knowledge.families import MODES

    rows = []
    for mode in MODES:
        for index in range(10):
            row = trial(len(rows))
            row["task"] = mode
            row["question"] = "toy" + chr(0x4f00 + len(rows))
            row["answer"] = "fixture" + chr(0x4f00 + len(rows))
            row["split"] = "development"
            row["rights"]["train"] = "DENIED"
            row["sources"][0]["rights"]["train"] = "DENIED"
            if index == 8:
                row["missing"] = ["Dữ kiện cần thêm"]
                row["scenario_tags"] = ["clarify"]
            elif index == 9:
                row["scenario_tags"] = ["counterfactual"]
            if mode in {"CIVIL_INHERIT", "CRIMINAL_AGE"}:
                source = row["sources"][0]
                source["kind"] = "legal"
                row["legal_refs"] = [source["source_id"]]
                row["context"] = [dict(source_id=source["source_id"], span="0..1",
                                       role="support", text_sha256="a" * 64)]
            rows.append(row)
    calls = []
    def verify(kind, claim):
        if kind == "inventory_isolation":
            calls.append(claim)
        return trust(kind, claim)
    result = validate_rows(rows, "DEV", verify_claim=verify)
    assert result.ok
    assert calls[0]["row_sha256"] == [review_digest(x) for x in rows]
    rows[-1]["scenario_tags"] = ["basic"]
    assert "BENCHMARK_COVERAGE" in codes(validate_rows(rows, "DEV", verify_claim=trust))
    rows[-2]["missing"] = []
    assert "MISSING_COVERAGE" in codes(validate_rows(rows, "DEV", verify_claim=trust))
