"""Contract, isolation and cited evidence checks for the new V2 true/false families."""
from collections import Counter
from datetime import date
import json
import os
from pathlib import Path
import re

import pytest

from research.v3.unified.judge_checks import deterministic_check
from research.v3.unified.judge_schema import Case, Citation, Prediction, digest_file, require_nfc
from research.v3.unified.judge_sources import ARTICLE_ALIAS, SourceCatalog
from research.v3.unified.pilot_export import _authored_cases
from research.v3.unified.splits import check_cross_split, family_id
from research.v3.unified.v2_tf import CASE_ROWS


def with_test_families(rows):
    return [
        {**row, "family_id": family_id(row["mode"], row["id"])}
        for row in rows
    ]


def test_v2_tf_artifact_schema():
    assert Counter(row["split"] for row in CASE_ROWS) == {"train": 36, "validation": 4}
    assert all("family_id" not in row for row in CASE_ROWS)
    assert len({row["id"] for row in CASE_ROWS}) == len(CASE_ROWS)
    for row in with_test_families(CASE_ROWS):
        require_nfc(row)
        case = Case.model_validate(row)
        assert case.id.startswith("v2-tf-")
        assert case.mode == "TRUE_FALSE"
        assert case.as_of and case.as_of <= date(2026, 12, 14)
        assert case.oracle.action == "answer"
        assert case.oracle.tf_verdict in {"true", "false"}
        positive = case.oracle.tf_verdict == "true"
        verdict, rule, illustration = case.gold.split("\n\n")
        assert verdict == ("Đúng." if positive else "Sai.")
        assert rule.startswith("Căn cứ và giải thích\n")
        assert illustration.startswith("Ví dụ\n" if positive else "Phản ví dụ\n")
        assert len(case.rubric) == 3
        assert case.required_sources
        for source in case.required_sources:
            match = ARTICLE_ALIAS.fullmatch(source)
            assert match is not None, source
            assert re.search(rf"\bĐiều {match.group(2)}\b", rule), (case.id, source)


def test_each_split_contains_both_answers_and_v2_phrasings_are_distinct():
    for split in ("train", "validation"):
        labels = {row["oracle"]["tf_verdict"] for row in CASE_ROWS if row["split"] == split}
        assert labels == {"true", "false"}
    assert check_cross_split(with_test_families(CASE_ROWS), include_same_split=True) == []


@pytest.fixture(scope="module")
def evidence_home():
    home = os.environ.get("VLA_V3_DATA_HOME")
    if home is None:
        pytest.skip("Set VLA_V3_DATA_HOME to the V3 evidence workspace.")
    return Path(home) / "unified"


def test_no_variant_overlap_with_full_pilot_and_locked_d80(evidence_home):
    development = evidence_home / "dev" / "d80.jsonl"
    assert digest_file(development) == "b288c8b4faa2a3cbdc35a47834808c99e7a7a26aa417db3769e5b552549a5f77"
    d80 = [json.loads(line) for line in development.read_text(encoding="utf-8").splitlines()]
    pilot = [
        {**row, "split": "train"}
        for row in _authored_cases()
    ]
    flags = check_cross_split(
        [*d80, *with_test_families([*pilot, *CASE_ROWS])],
        include_same_split=True,
    )
    new_ids = {row["id"] for row in CASE_ROWS}
    assert not [flag for flag in flags if {flag["left"], flag["right"]} & new_ids]


def test_all_v2_tf_sources_and_gold_resolve_in_verified_edition(evidence_home):
    catalog = SourceCatalog.load([evidence_home / "legal-next-3" / "vietlaw_legal.db"])
    for row in with_test_families(CASE_ROWS):
        case = Case.model_validate(row)
        citations = [Citation(source_id=source) for source in case.required_sources]
        for citation in citations:
            assert catalog.check(citation, case.as_of).status == "verified", (case.id, citation)
        authored = Prediction(id=case.id, answer=case.gold, citations=citations)
        result = deterministic_check(case, authored, catalog, authored=True)
        assert not result.failures, (case.id, result.failures)
        assert not result.unresolved, (case.id, result.unresolved)
