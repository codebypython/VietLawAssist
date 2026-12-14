"""Deterministic checks for the additional V2 inheritance families."""

from collections import Counter
from pathlib import Path
import os
import unicodedata

import pytest

from research.v3.unified.dev_release import CANONICAL, compile_cases, supported_source_ids
from research.v3.unified.judge_checks import _check_arithmetic, deterministic_check
from research.v3.unified.judge_schema import Case, Prediction
from research.v3.unified.judge_sources import SourceCatalog
from research.v3.unified.pilot_export import _authored_cases
from research.v3.unified.splits import check_cross_split
from research.v3.unified.v2_civil import CASE_ROWS


def test_balanced_families_and_separation_from_v1_and_d80():
    assert Counter(row["split"] for row in CASE_ROWS) == {"train": 36, "validation": 4}
    assert len({row["id"] for row in CASE_ROWS}) == 40
    assert all(row["mode"] == "CIVIL_INHERIT" and "family_id" not in row for row in CASE_ROWS)
    combined = [dict(row, family_id=row["id"], split=row.get("split", "train")) for row in [*_authored_cases(), *CASE_ROWS]]
    assert not check_cross_split(compile_cases() + combined, include_same_split=True)


def test_required_sources_exist_in_repository():
    sources = supported_source_ids(CANONICAL)
    assert all({":".join(ref.split(":")[:2]) for ref in row["required_sources"]} <= sources
               for row in CASE_ROWS)


@pytest.mark.parametrize("row", CASE_ROWS, ids=lambda row: row["id"])
def test_five_steps_and_exact_gold(row):
    case = Case.model_validate(dict(row, family_id=row["id"]))
    assert _check_arithmetic(case, Prediction(id=case.id, answer=case.gold)) == "pass"
    assert case.as_of is not None
    for name, text in (("question", case.question), ("gold", case.gold)):
        assert unicodedata.is_normalized("NFC", text), name
    for title in ("Di sản ròng", "Suất theo pháp luật", "Phần bắt buộc",
                  "Phân chia theo di chúc", "Bảng tổng kết"):
        assert title in case.gold
    assert len(case.rubric) == 5


def test_all_citations_and_applicability_against_dated_corpus():
    path = os.getenv("VLA_V2_CIVIL_LEGAL_DB")
    if not path:
        pytest.skip("Set VLA_V2_CIVIL_LEGAL_DB to the verified dated legal corpus.")
    catalog = SourceCatalog.load([Path(path)])
    for row in CASE_ROWS:
        case = Case.model_validate(dict(row, family_id=row["id"]))
        prediction = Prediction(id=case.id, answer=case.gold, citations=case.required_sources, as_of=case.as_of)
        result = deterministic_check(case, prediction, catalog, case.as_of)
        assert not result.failures and not result.unresolved, (case.id, result)
        assert result.valid_citations == len(result.citations)
        assert result.recalled == result.required
