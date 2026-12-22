"""Validate drafted legal-structure examples against source and split controls."""

from collections import Counter
from datetime import date
import json
from pathlib import Path
import re
import unicodedata

import pytest

from research.v3.unified.dev_release import CANONICAL, supported_source_ids
from research.v3.unified.judge_schema import Case
from research.v3.unified.judge_sources import Citation, SourceCatalog
from research.v3.unified.pilot_law import CASE_ROWS, CASES
from research.v3.unified.splits import check_cross_split


MODES = {"QPPL_STRUCTURE", "QHPL_STRUCTURE"}
ARTIFACTS = Path.home() / ".codex/vietlaw-v3/unified"


def test_distribution_and_schema():
    assert CASES is CASE_ROWS
    assert Counter((row["mode"], row["split"]) for row in CASES) == {
        (mode, split): size for mode in MODES for split, size in {"train": 20, "validation": 4}.items()
    }
    assert len({row["id"] for row in CASES}) == 48
    assert len({row["question"] for row in CASES}) == 48
    for row in CASES:
        case = Case.model_validate({**row, "family_id": f"candidate-{row['id']}"})
        assert case.as_of == date(2026, 12, 14)
        assert case.oracle.action == "answer"
        assert len(set(case.rubric)) == len(case.rubric) >= 3
        assert len(case.required_sources) <= 5
        assert re.fullmatch(r"v1-law-[a-z0-9-]+", case.id)
        assert unicodedata.is_normalized("NFC", case.question + case.gold)
        for source in case.required_sources:
            assert source in case.gold


def test_structure_markers_and_teaching_scope():
    for row in CASES:
        gold = row["gold"].casefold()
        if row["mode"] == "QPPL_STRUCTURE":
            assert row["required_sources"] == ["F-LEARNING:section:2.2.1"]
            assert "giả định" in gold and "quy định" in gold and "chế tài" in gold
            assert re.search(r"mô phỏng|giả định|giả sử|hư cấu|tự tạo|cho sẵn", row["question"].casefold())
        else:
            assert any(ref.startswith("BLDS2015:") for ref in row["required_sources"])
            assert any(ref.startswith("F-LEARNING:section:2.3.1") for ref in row["required_sources"])
            assert "chủ thể" in gold and "khách thể" in gold
            assert "quyền" in gold and "nghĩa vụ" in gold


def test_required_sources_are_dated_and_resolvable():
    paths = [ARTIFACTS / "legal/vietlaw_legal.db", ARTIFACTS / "academic/academic.sqlite"]
    if not all(path.is_file() for path in paths):
        pytest.skip("Requires built local legal and academic catalogs")
    catalog = SourceCatalog.load(paths)
    expected_statutes = supported_source_ids(CANONICAL)
    for source in sorted({ref for row in CASES for ref in row["required_sources"]}):
        if source.startswith("BLDS2015:"):
            assert source in expected_statutes
        checked = catalog.check(Citation(source_id=source), date(2026, 12, 14))
        assert checked.status == "verified", (source, checked)


def test_no_development_overlap():
    path = ARTIFACTS / "dev/d80_scoring.jsonl"
    if not path.is_file():
        pytest.skip("Requires open developmental scoring cohort")
    d80 = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    draft = [{**row, "family_id": row["id"], "variant_root": row["id"]} for row in CASES]
    assert not check_cross_split(draft + d80, include_same_split=True)


def test_bind_and_run_tier_one_on_authored_examples():
    from research.v3.unified.judge_checks import deterministic_check
    from research.v3.unified.judge_schema import Prediction
    from research.v3.unified.pilot_export import bind_cases

    lock_path = ARTIFACTS / "dev/split.lock.json"
    catalog_paths = [ARTIFACTS / "legal/vietlaw_legal.db", ARTIFACTS / "academic/academic.sqlite"]
    if not all(path.is_file() for path in [lock_path, *catalog_paths]):
        pytest.skip("Requires the split lock and built local catalogs")
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    catalog = SourceCatalog.load(catalog_paths)
    bound = bind_cases(CASES, lock)
    assert len({row["family_id"] for row in bound}) == 48
    for row in bound:
        case = Case.model_validate(row)
        prediction = Prediction(id=case.id, answer=case.gold, as_of=case.as_of, citations=case.required_sources)
        verdict = deterministic_check(case, prediction, catalog, authored=True)
        assert not verdict.failures and not verdict.unresolved, (case.id, verdict)
