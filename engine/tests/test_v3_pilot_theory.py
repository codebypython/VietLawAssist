"""Check pilot writing cases against their corpus, split and judge contracts."""
from collections import Counter
import json
import os
from pathlib import Path
import sqlite3
import unicodedata

import pytest

from research.v3.unified.judge_schema import Case
from research.v3.unified.pilot_theory import CASES
from research.v3.unified.splits import check_cross_split


ROOT = Path(os.environ.get("VLA_V3_UNIFIED_HOME", Path.home() / ".codex/vietlaw-v3/unified"))


def test_case_contract_and_distribution():
    assert Counter((r["mode"], r["split"]) for r in CASES) == {
        ("FREE_CHAT", "train"): 20,
        ("FREE_CHAT", "validation"): 4,
        ("GENERAL_THEORY", "train"): 20,
        ("GENERAL_THEORY", "validation"): 4,
    }
    assert len({r["id"] for r in CASES}) == len(CASES)
    for row in CASES:
        assert row["id"].startswith("v1-")
        assert row["as_of"] == "2026-12-14"
        assert len(row["rubric"]) >= 2
        assert row["gold"] not in row["rubric"]
        assert unicodedata.is_normalized("NFC", json.dumps(row, ensure_ascii=False))
        case = Case.model_validate({**row, "family_id": row["id"]})
        source_free = not case.required_sources
        assert source_free == (case.oracle.action in {"refuse", "clarify", "greet"})
        for source in case.required_sources:
            assert f"[{source}]" in case.gold


def test_free_chat_action_coverage():
    actions = Counter(row["oracle"]["action"] for row in CASES if row["mode"] == "FREE_CHAT")
    assert actions["answer"] >= 10
    assert actions["limit"] >= 3
    assert actions["refuse"] >= 2
    assert actions["clarify"] >= 2
    assert actions["greet"] >= 1
    assert all(row["oracle"]["action"] == "answer" for row in CASES if row["mode"] == "GENERAL_THEORY")


def test_locked_family_inventory_and_d80_overlap():
    lock_path = ROOT / "dev/split.lock.json"
    dev_path = ROOT / "dev/d80.jsonl"
    if not lock_path.is_file() or not dev_path.is_file():
        pytest.skip("Pinned development manifests required for family verification")
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    family_list = next(
        value for value in lock.values() if isinstance(value, list)
        and value and isinstance(value[0], dict) and "mode" in value[0]
    )
    family_map = {}
    for entry in family_list:
        if "V1" in entry.get("dataset_versions", []):
            family_map.setdefault((entry["mode"], entry["split"]), []).append(entry["id"])
    assert all(len(family_map[key]) == n for key, n in Counter(
        (r["mode"], r["split"]) for r in CASES
    ).items())
    bound = [{**r, "family_id": family_map[(r["mode"], r["split"])].pop(0)} for r in CASES]
    development = [json.loads(line) for line in dev_path.read_text(encoding="utf-8").splitlines()]
    assert check_cross_split([*bound, *development], include_same_split=True) == []


def test_academic_sources_have_content_and_page():
    db_path = ROOT / "academic/academic.sqlite"
    if not db_path.is_file():
        pytest.skip("Pinned academic SQLite required for source verification")
    sql = """
        SELECT d.title, d.content, d.content_sha256, s.pdf_start
        FROM document AS d JOIN section AS s ON d.section_id=s.section_id
        WHERE d.doc_id=?
    """
    with sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True) as db:
        for source in {source for row in CASES for source in row["required_sources"]}:
            result = db.execute(sql, (source,)).fetchone()
            assert result and result[0] and len(result[1]) > 100, source
            assert len(result[2]) == 64 and result[3] > 0, source
