"""Check V2 study-chat coverage against the fixed split and source catalog."""

from collections import Counter
from hashlib import sha256
import json
import os
import re
from pathlib import Path

import pytest

from research.v3.unified.judge_checks import deterministic_check
from research.v3.unified.judge_schema import Case, Prediction, require_nfc
from research.v3.unified.judge_sources import SourceCatalog
from research.v3.unified.pilot_theory import CASES as PILOT_THEORY
from research.v3.unified.splits import check_cross_split
from research.v3.unified.v2_free import CASE_ROWS


ROOT = Path(os.environ.get("VLA_V3_UNIFIED_HOME", Path.home() / ".codex/vietlaw-v3/unified"))


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_chat_case_contract():
    assert Counter((row["mode"], row["split"]) for row in CASE_ROWS) == {
        ("FREE_CHAT", "train"): 36,
        ("FREE_CHAT", "validation"): 4,
    }
    assert Counter(row["oracle"]["action"] for row in CASE_ROWS) == {
        "answer": 30, "clarify": 3, "limit": 4, "refuse": 2, "greet": 1,
    }
    assert len({row["id"] for row in CASE_ROWS}) == len(CASE_ROWS)
    for row in CASE_ROWS:
        assert "family_id" not in row and row["id"].startswith("v2-")
        require_nfc(row)
        case = Case.model_validate({**row, "family_id": row["id"]})
        assert case.as_of.isoformat() == "2026-12-14"
        assert len(set(case.rubric)) == len(case.rubric) >= 2
        assert bool(case.required_sources) == (case.oracle.action in {"answer", "limit"})
        assert all(f"[{source}]" in case.gold for source in case.required_sources)


def test_chat_v2_slots_and_leakage_with_locked_dev_and_v1():
    locked = ROOT / "dev/split.lock.json"
    d80_path = ROOT / "dev/d80.jsonl"
    if not locked.is_file() or not d80_path.is_file():
        pytest.skip("Locked D80 development and split files required")
    allocation = json.loads(locked.read_text(encoding="utf-8"))
    assert sha256(d80_path.read_bytes()).hexdigest() == allocation["d80_sha256"]
    groups = {
        split: iter([row["id"] for row in allocation["families"]
                    if row.get("dataset_versions") == ["V2"]
                    and row["mode"] == "FREE_CHAT" and row["split"] == split])
        for split in ("train", "validation")
    }
    bound = [{**row, "family_id": next(groups[row["split"]])} for row in CASE_ROWS]
    assert all(next(group, None) is None for group in groups.values())

    pilots = sorted((ROOT / "pilot").glob("v1-candidates-*/cases.jsonl"))
    if pilots:
        pilot = read_jsonl(pilots[-1])
        assert len(pilot) == 192
        assert all(row["split"] in {"train", "validation"} for row in pilot)
    else:
        pilot = [{**row, "family_id": row["id"]} for row in PILOT_THEORY]
    assert check_cross_split([*read_jsonl(d80_path), *pilot, *bound], include_same_split=True) == []


@pytest.fixture(scope="module")
def catalog():
    paths = [ROOT / "legal-next-2/vietlaw_legal.db", ROOT / "academic/academic.sqlite"]
    if any(not p.is_file() for p in paths):
        pytest.skip("Vetted legal and academic SQLite snapshots required")
    return SourceCatalog.load(paths)


@pytest.mark.parametrize("row", CASE_ROWS, ids=[row["id"] for row in CASE_ROWS])
def test_authored_chat_citations_are_dated_and_complete(row, catalog):
    case = Case.model_validate({**row, "family_id": row["id"]})
    # Academic links enter the judge adapter as displayed citation metadata.
    academic_links = re.findall(r"\[(F-LEARNING:[^\]]+)\]", case.gold)
    prediction = Prediction(id=case.id, answer=case.gold, as_of=case.as_of, citations=academic_links)
    checks = deterministic_check(case, prediction, catalog, authored=True)
    assert checks.failures == (), checks
    assert checks.unresolved == (), checks
    assert checks.valid_citations >= checks.recalled == checks.required
