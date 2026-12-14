"""Check the V2 criminal-age split, arithmetic, citations and statutory ranges."""
from collections import Counter
from datetime import date
from pathlib import Path
import os
import re
import unicodedata

import pytest

from research.v3.unified.dev_release import compile_cases
from research.v3.unified.judge_checks import _check_age_verdict, _check_arithmetic, deterministic_check
from research.v3.unified.judge_schema import Case, Citation, Prediction
from research.v3.unified.judge_sources import SourceCatalog
from research.v3.unified.pilot_export import _authored_cases
from research.v3.unified.splits import check_cross_split
from research.v3.unified.v2_age import CASE_ROWS


def test_v2_age_has_distinct_reserved_split_counts():
    assert Counter(row["split"] for row in CASE_ROWS) == {"train": 36, "validation": 4}
    assert all(row["mode"] == "CRIMINAL_AGE" and row["id"].startswith("v2-") for row in CASE_ROWS)
    assert all("family_id" not in row for row in CASE_ROWS)
    assert {"liable", "not_liable", None} == {row["oracle"].get("age_verdict") for row in CASE_ROWS}
    assert {"less_serious", "serious", "very_serious", "particularly_serious", None} == {
        row["oracle"].get("offense_class") for row in CASE_ROWS
    }
    authored = [dict(row, family_id=row["id"], split=row.get("split", "train"))
                for row in [*_authored_cases(), *CASE_ROWS]]
    assert not check_cross_split(compile_cases() + authored, include_same_split=True)


@pytest.fixture(scope="module")
def legal_catalog():
    default = Path.home() / ".codex/vietlaw-v3/unified/legal-next-2/vietlaw_legal.db"
    path = Path(os.environ.get("VLA_V2_AGE_CORPUS", str(default)))
    if not path.is_file():
        pytest.skip("Set VLA_V2_AGE_CORPUS to the verified dated legal SQLite artifact.")
    return SourceCatalog.load([path])


@pytest.mark.parametrize("row", CASE_ROWS, ids=lambda row: row["id"])
def test_authored_age_matches_dates_and_barem(row):
    case = Case.model_validate(dict(row, family_id=row["id"]))
    prediction = Prediction(id=case.id, answer=case.gold)
    for field in ("question", "gold"):
        assert unicodedata.is_normalized("NFC", row[field])
    for article in (9, 12):
        assert f"Điều {article} BLHS 2015" in case.gold
    if case.oracle.action == "answer":
        dates = [date(int(year), int(month), int(day))
                 for day, month, year in re.findall(r"(\d{2})/(\d{2})/(\d{4})", case.question)]
        born, event = sorted(dates)[:2]
        assert case.as_of == event
        age = event.year - born.year
        if event < born.replace(year=event.year):
            age -= 1
        assert case.oracle.numeric[0].fraction == age
        assert _check_arithmetic(case, prediction) == "pass"
        failures = []
        unresolved = []
        _check_age_verdict(case, case.gold, failures, unresolved)
        assert failures == unresolved == []
    else:
        assert case.oracle.action == "clarify"
        assert _check_arithmetic(case, prediction) == "not_applicable"


def _applicable(catalog, case, source_id):
    result = catalog.check(Citation(source_id=source_id), case.as_of)
    assert result.status == "verified", (case.id, source_id, result.status)
    return result.source


@pytest.mark.parametrize("row", CASE_ROWS, ids=lambda row: row["id"])
def test_dated_sources_cover_every_authored_claim(row, legal_catalog):
    case = Case.model_validate(dict(row, family_id=row["id"]))
    prediction = Prediction(id=case.id, answer=case.gold, action=case.oracle.action)
    checks = deterministic_check(case, prediction, legal_catalog, authored=True)
    assert checks.failures == (), (case.id, checks)
    assert checks.unresolved == (), (case.id, checks)
    assert checks.recalled == checks.required, (case.id, checks)

    if case.oracle.action == "clarify":
        return
    offense_ref = case.required_sources[-1]
    offense = _applicable(legal_catalog, case, offense_ref)
    clause_header = offense.text.partition("\n")[0]
    gold = case.gold.splitlines()[1].casefold()
    if "mức cao nhất là tù chung thân" in gold:
        assert "tù chung thân" in clause_header and "tử hình" not in clause_header
    elif "mức cao nhất là cải tạo không giam giữ" in gold:
        maximum = int(re.search(r"đến (\d+) năm", gold)[1])
        assert f"cải tạo không giam giữ đến {maximum:02} năm" in clause_header
        assert "phạt tù" not in clause_header
    else:
        maximum = int(re.search(r"mức cao nhất là (\d+) năm tù", gold)[1])
        numbers = [int(x) for x in re.findall(r"đến (\d+) năm", clause_header.split("phạt tù")[-1])]
        assert numbers and numbers[0] == maximum
