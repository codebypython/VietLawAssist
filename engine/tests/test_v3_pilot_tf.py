"""Verify the authoring and dated legal evidence for the V1 TF and VPPL cases."""
from collections import Counter
from datetime import date
import json
import os
from pathlib import Path
import re
import unicodedata

import pytest

from research.v3.unified.judge_checks import deterministic_check
from research.v3.unified.judge_schema import Case, Citation, Prediction
from research.v3.unified.judge_sources import SourceCatalog
from research.v3.unified.pilot_export import bind_cases
from research.v3.unified.pilot_tf import AS_OF, CASE_ROWS, VIOLATIONS
from research.v3.unified.splits import MODES, build_split_lock, check_cross_split, family_id


def test_case_identity_and_schema():
    by_mode = Counter(row["mode"] for row in CASE_ROWS)
    assert by_mode == {"TRUE_FALSE": 24, "VPPL_ELEMENTS": 24}
    assert len({row["id"] for row in CASE_ROWS}) == 48
    assert len({row["question"] for row in CASE_ROWS}) == 48
    for row in CASE_ROWS:
        assert row["id"].startswith(("v1-tf-", "v1-vppl-"))
        assert unicodedata.is_normalized("NFC", row["question"])
        assert unicodedata.is_normalized("NFC", row["gold"])
        assert row["required_sources"]
        assert Case.model_validate({**row, "family_id": "fixture"}).as_of == date.fromisoformat(AS_OF)


def test_true_false_conclusions_and_illustrations():
    cases = [row for row in CASE_ROWS if row["mode"] == "TRUE_FALSE"]
    assert set(row["oracle"]["tf_verdict"] for row in cases) == {"true", "false"}
    for row in cases:
        verdict = row["oracle"]["tf_verdict"]
        text = row["gold"]
        assert text.splitlines()[0] == ("Đúng." if verdict == "true" else "Sai."), row["id"]
        assert ("Ví dụ" if verdict == "true" else "Phản ví dụ") in text, row["id"]
        for source in row["required_sources"]:
            if not source.startswith("F-LEARNING:"):
                article = source.split(":")[1]
                assert re.search(rf"Điều {article}\b", text), (row["id"], source)


def test_violation_analysis_separates_components_and_negative_findings():
    cases = [row for row in CASE_ROWS if row["mode"] == "VPPL_ELEMENTS"]
    for row in cases:
        gold = row["gold"]
        assert re.findall(r"(?m)^[123]\.", gold) == ["1.", "2.", "3."], row["id"]
        assert VIOLATIONS in row["required_sources"]
        for heading in (
            "Hành vi cụ thể và dạng thức", "trái pháp luật", "Dấu hiệu lỗi", "Năng lực trách nhiệm pháp lý",
            "Mặt khách quan", "Mặt chủ quan", "Lý trí", "Ý chí", "Chủ thể", "Khách thể",
        ):
            assert heading in gold, (row["id"], heading)
    outcomes = {row["id"]: row["gold"].splitlines()[-1] for row in cases}
    assert "vi phạm hành chính" in outcomes["v1-vppl-chu-diem-lam-trai-nghia-vu-niem-yet"]
    assert "vi phạm hình sự" in outcomes["v1-vppl-van-chuyen-trai-phep-biet-ro"]
    assert "Chưa có vi phạm dân sự" in outcomes["v1-vppl-hoan-thuc-hien-do-nguy-co-mat-kha-nang"]
    missing = next(row for row in cases if row["id"].endswith("chua-ro-nguoi-quan-ly"))
    assert missing["oracle"]["action"] == "clarify"


def test_split_binding_is_deterministic_and_uses_only_reserved_v1_families():
    development = [{"id": f"{mode}-{i}", "mode": mode, "split": "development",
                    "family_id": family_id(mode, f"development-fixture-{i}")}
                   for mode in MODES for i in range(10)]
    lock = build_split_lock(development, d80_sha256="a" * 64)
    first = bind_cases(CASE_ROWS, lock)
    assert first == bind_cases(CASE_ROWS, lock)
    assert Counter((r["mode"], r["split"]) for r in first) == {
        (mode, split): count for mode in ("TRUE_FALSE", "VPPL_ELEMENTS")
        for split, count in (("train", 20), ("validation", 4))
    }
    reserved = {e["id"] for e in lock["families"] if "V1" in e.get("dataset_versions", ())}
    assert len({row["family_id"] for row in first}) == 48
    assert {row["family_id"] for row in first} <= reserved
    assert check_cross_split(first, include_same_split=True) == []


@pytest.fixture(scope="module")
def local_evidence():
    path = os.environ.get("VLA_V3_DATA_HOME")
    if path is None:
        pytest.skip("Set VLA_V3_DATA_HOME to the V3 evidence workspace.")
    unified = Path(path) / "unified"
    d80 = [json.loads(line) for line in (unified / "dev" / "d80.jsonl").read_text(encoding="utf-8").splitlines()]
    lock = json.loads((unified / "dev" / "split.lock.json").read_text(encoding="utf-8"))
    catalog = SourceCatalog.load([unified / "legal" / "vietlaw_legal.db", unified / "academic" / "academic.sqlite"])
    return d80, lock, catalog


def test_real_reservations_and_no_word_shingle_leakage_against_development(local_evidence):
    d80, lock, _ = local_evidence
    bound = bind_cases(CASE_ROWS, lock)
    assert check_cross_split([*d80, *bound], include_same_split=False) == []


def test_dated_source_ids_and_authored_deterministic_checks(local_evidence):
    _, lock, catalog = local_evidence
    for row in bind_cases(CASE_ROWS, lock):
        case = Case.model_validate(row)
        citations = [Citation(source_id=source_id) for source_id in case.required_sources]
        for citation in citations:
            result = catalog.check(citation, case.as_of)
            assert result.status == "verified", (case.id, citation.source_id, result.status)
        authored = Prediction(id=case.id, answer=case.gold, citations=citations)
        verdict = deterministic_check(case, authored, catalog, authored=True)
        assert not verdict.failures, (case.id, verdict.failures)
        assert not verdict.unresolved, (case.id, verdict.unresolved)
