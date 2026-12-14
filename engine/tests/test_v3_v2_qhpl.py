"""Check the original V2 legal-relation samples before dataset binding."""

from collections import Counter
from datetime import date
import json
from pathlib import Path
import re
import unicodedata

import pytest

from research.v3.unified.judge_checks import deterministic_check
from research.v3.unified.judge_schema import Case, Prediction
from research.v3.unified.judge_sources import Citation, SourceCatalog
from research.v3.unified.pilot_export import _authored_cases, bind_cases
from research.v3.unified.splits import check_cross_split
from research.v3.unified.v2_qhpl import CASE_ROWS


_ARTIFACTS = Path.home() / ".codex/vietlaw-v3/unified"
_AS_OF = date(2026, 12, 14)


def _candidate_rows():
    return [{**row, "family_id": row["id"]} for row in CASE_ROWS]


def test_authored_samples_have_the_requested_split_and_structure():
    assert Counter(row["split"] for row in CASE_ROWS) == {"train": 36, "validation": 4}
    assert len({row["id"] for row in CASE_ROWS}) == len(CASE_ROWS)
    assert len({row["question"] for row in CASE_ROWS}) == len(CASE_ROWS)
    for row in CASE_ROWS:
        assert "family_id" not in row
        assert re.fullmatch(r"v2-qhpl-[a-z0-9-]+", row["id"])
        assert row["synthetic"] and row["verification_status"] == "pending_two_tier"
        assert unicodedata.is_normalized("NFC", row["question"] + row["gold"])
        case = Case.model_validate({**row, "family_id": row["id"]})
        assert case.mode == "QHPL_STRUCTURE" and case.as_of == _AS_OF
        assert case.oracle.action == "answer"
        assert [part.partition(" — ")[0] for part in case.rubric] == [
            "Sự kiện pháp lý", "Chủ thể", "Khách thể", "Quyền và nghĩa vụ",
        ]
        assert 2 <= len(case.required_sources) <= 5
        assert "F-LEARNING:section:2.3.1" in case.required_sources
        assert all(source in case.gold for source in case.required_sources)


def test_no_family_or_text_overlap_with_pilot_or_development():
    development = _ARTIFACTS / "dev/d80.jsonl"
    lock_path = _ARTIFACTS / "dev/split.lock.json"
    if not (development.is_file() and lock_path.is_file()):
        pytest.skip("Requires frozen D80 and its split lock")
    earlier = [json.loads(line) for line in development.read_text(encoding="utf-8").splitlines()]
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    earlier.extend(bind_cases(_authored_cases(), lock, require_all=True))
    candidates = _candidate_rows()
    own = {row["id"] for row in candidates}
    flags = check_cross_split([*earlier, *candidates], include_same_split=True)
    assert not [flag for flag in flags if flag["left"] in own or flag["right"] in own]


def test_all_authored_answers_pass_dated_source_and_rubric_checks():
    legal = _ARTIFACTS / "legal-next-2/vietlaw_legal.db"
    academic = _ARTIFACTS / "academic/academic.sqlite"
    if not (legal.is_file() and academic.is_file()):
        pytest.skip("Requires the verified V3 law and academic catalogs")
    catalog = SourceCatalog.load([legal, academic])
    for row in _candidate_rows():
        case = Case.model_validate(row)
        for source in case.required_sources:
            assert catalog.check(Citation(source_id=source), case.as_of).status == "verified", (case.id, source)
        prediction = Prediction(
            id=case.id, answer=case.gold, action=case.oracle.action,
            as_of=case.as_of, citations=case.required_sources,
        )
        verdict = deterministic_check(case, prediction, catalog, authored=False)
        assert not verdict.failures and not verdict.unresolved, (case.id, verdict)
        assert verdict.recalled == len(case.required_sources)
