"""Development-only checks for V2 general-theory additions."""
from collections import Counter
from datetime import date
import json
import os
from pathlib import Path
import unicodedata

import pytest

from research.v3.unified.judge_checks import deterministic_check
from research.v3.unified.judge_schema import Case, Prediction
from research.v3.unified.judge_sources import SourceCatalog
from research.v3.unified.pilot_export import _authored_cases, bind_cases
from research.v3.unified.splits import check_cross_split
from research.v3.unified.v2_theory import CASE_ROWS


ROOT = Path(os.environ.get("VLA_V3_UNIFIED_HOME", Path.home() / ".codex/vietlaw-v3/unified"))


def test_distribution_schema_and_references():
    assert Counter(row["split"] for row in CASE_ROWS) == {"train": 36, "validation": 4}
    assert len({row["id"] for row in CASE_ROWS}) == 40
    for row in CASE_ROWS:
        assert "family_id" not in row
        assert row["id"].startswith("v2-")
        assert unicodedata.is_normalized("NFC", json.dumps(row, ensure_ascii=False))
        case = Case.model_validate({**row, "family_id": row["id"]})
        assert case.mode == "GENERAL_THEORY"
        assert case.as_of == date(2026, 12, 14)
        assert case.oracle.action == "answer"
        assert len(case.rubric) == len(set(case.rubric)) >= 3
        assert any(ref.startswith("F-LEARNING:section:") for ref in case.required_sources)
        assert all(f"[{ref}]" in case.gold for ref in case.required_sources)


def test_reservations_and_no_overlap_with_development_or_pilot():
    lock = ROOT / "dev/split.lock.json"
    d80 = ROOT / "dev/d80.jsonl"
    if not lock.is_file() or not d80.is_file():
        pytest.skip("Requires the frozen development split and original D80")
    split_lock = json.loads(lock.read_text(encoding="utf-8"))
    reserved = {"train": [], "validation": []}
    for item in split_lock["families"]:
        if (item.get("mode") == "GENERAL_THEORY" and item.get("status") == "reserved"
                and item.get("dataset_versions") == ["V2"]):
            reserved[item["split"]].append(item["id"])
    assert {split: len(families) for split, families in reserved.items()} == Counter(
        row["split"] for row in CASE_ROWS
    )
    slots = {split: iter(families) for split, families in reserved.items()}
    draft = [{**row, "family_id": next(slots[row["split"]])} for row in CASE_ROWS]
    dev = [json.loads(line) for line in d80.read_text(encoding="utf-8").splitlines()]
    v1 = bind_cases(_authored_cases(), split_lock, require_all=True)
    own_ids = {row["id"] for row in draft}
    flags = check_cross_split([*dev, *v1, *draft], include_same_split=True)
    assert not [flag for flag in flags if own_ids & {flag["left"], flag["right"]}]


def test_tier_one_with_dated_legal_and_learning_catalogs():
    paths = (ROOT / "legal-next-2/vietlaw_legal.db", ROOT / "academic/academic.sqlite")
    if not all(path.is_file() for path in paths):
        pytest.skip("Requires the legal-next-2 and academic snapshots")
    catalog = SourceCatalog.load(list(paths))
    for row in CASE_ROWS:
        case = Case.model_validate({**row, "family_id": row["id"]})
        prediction = Prediction(
            id=case.id, answer=case.gold, as_of=case.as_of,
            action="answer", citations=case.required_sources,
        )
        result = deterministic_check(case, prediction, catalog, authored=True)
        assert not result.failures and not result.unresolved, (case.id, result)
        assert result.recalled == len(case.required_sources), (case.id, result)
