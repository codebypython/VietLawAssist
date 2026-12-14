"""Verify source and split boundaries for the V2-only legal norm examples."""

from collections import Counter
from datetime import date
import json
from pathlib import Path
import unicodedata

import pytest

from research.v3.unified.judge_checks import deterministic_check
from research.v3.unified.judge_schema import Case, Prediction
from research.v3.unified.judge_sources import SourceCatalog, canonical
from research.v3.unified.pilot_export import _authored_cases, bind_cases
from research.v3.unified.splits import check_cross_split
from research.v3.unified.v2_qppl import CASE_ROWS


ARTIFACTS = Path.home() / ".codex/vietlaw-v3/unified"
COURSE_SOURCE = "F-LEARNING:section:2.2.1"


def _candidate(row: dict) -> dict:
    return {**row, "family_id": row["id"], "variant_root": row["id"]}


def test_counts_and_authored_schema():
    assert Counter(row["split"] for row in CASE_ROWS) == {"train": 36, "validation": 4}
    assert len({row["id"] for row in CASE_ROWS}) == 40
    assert len({row["question"] for row in CASE_ROWS}) == 40
    statutory_sources = []
    for row in CASE_ROWS:
        assert "family_id" not in row
        assert row["verification_status"] == "pending_two_tier"
        case = Case.model_validate(_candidate(row))
        assert case.id.startswith("v2-qppl-")
        assert case.mode == "QPPL_STRUCTURE"
        assert case.as_of == date(2026, 12, 14)
        assert case.oracle.action == "answer"
        assert len(case.rubric) == 3
        assert all(criterion in case.gold for criterion in case.rubric)
        assert unicodedata.is_normalized("NFC", case.question + case.gold)
        assert case.required_sources[-1] == COURSE_SOURCE
        assert all(source in case.gold for source in case.required_sources)
        statutory_sources.extend(canonical(source).split("_k")[0] for source in case.required_sources[:-1])
    assert len(set(statutory_sources)) == 40


def test_authored_answers_pass_tier_one_on_dated_sources():
    paths = [
        ARTIFACTS / "legal-next-2/vietlaw_legal.db",
        ARTIFACTS / "academic/academic.sqlite",
    ]
    if not all(path.is_file() for path in paths):
        pytest.skip("Requires the dated legal and academic catalogs")
    catalog = SourceCatalog.load(paths)
    for row in CASE_ROWS:
        case = Case.model_validate(_candidate(row))
        proposed = Prediction(
            id=case.id, answer=case.gold, as_of=case.as_of, citations=case.required_sources,
        )
        verdict = deterministic_check(case, proposed, catalog, authored=True)
        assert not verdict.failures and not verdict.unresolved, (case.id, verdict)


def test_no_near_duplicate_with_open_development_or_v1():
    path = ARTIFACTS / "dev/d80.jsonl"
    lock_path = path.with_name("split.lock.json")
    if not path.is_file() or not lock_path.is_file():
        pytest.skip("Requires the locked development cohort and split registry")
    d80 = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    assert len(d80) == 80 and all(row["split"] == "development" for row in d80)
    v1 = bind_cases(_authored_cases(), json.loads(lock_path.read_text(encoding="utf-8")))
    assert len(v1) == 192
    v2_ids = {row["id"] for row in CASE_ROWS}
    flags = check_cross_split(
        [*d80, *v1, *map(_candidate, CASE_ROWS)],
        include_same_split=True,
    )
    assert not [flag for flag in flags if v2_ids & {flag["left"], flag["right"]}]
