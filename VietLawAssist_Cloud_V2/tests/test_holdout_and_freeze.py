"""Tests for 100-item holdout_v2.json and freeze_holdout.py integrity gates."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.eval.freeze_holdout import (
    DEFAULT_DB_PATH,
    DEFAULT_HOLDOUT_PATH,
    EXPECTED_STRATIFIED_TARGETS,
    freeze_holdout,
    load_db_valid_ids,
    validate_holdout,
    verify_freeze,
)


def test_holdout_v2_has_100_items_and_exact_stratification() -> None:
    report = validate_holdout(
        DEFAULT_HOLDOUT_PATH,
        DEFAULT_DB_PATH,
        require_human_verified=False,
    )
    assert report["valid"] is True, f"Validation errors: {report['errors']}"
    assert report["total_items"] == 100
    assert report["mode_counts"] == EXPECTED_STRATIFIED_TARGETS
    assert report["abstain_trap_count"] >= 5
    assert report["human_verified_count"] + report["unverified_count"] == 100


def test_holdout_v2_citations_match_vietlaw_v2_db() -> None:
    article_ids, textbook_ids, corpus_sha = load_db_valid_ids(DEFAULT_DB_PATH)
    assert len(corpus_sha) == 64
    valid_ids = article_ids | textbook_ids

    data = json.loads(DEFAULT_HOLDOUT_PATH.read_text(encoding="utf-8"))
    for item in data["items"]:
        for cid in item["expected_citations"]:
            assert cid in valid_ids, f"{item['id']} cites unknown ID {cid}"


def test_freeze_holdout_refuses_unverified_unless_marked(tmp_path: Path) -> None:
    data = json.loads(DEFAULT_HOLDOUT_PATH.read_text(encoding="utf-8"))
    for it in data["items"]:
        it["human_verified"] = False
    tmp_holdout = tmp_path / "holdout_v2.json"
    tmp_holdout.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    tmp_sha = tmp_path / "holdout_v2.sha256"

    with pytest.raises(ValueError, match="human_verified=false"):
        freeze_holdout(tmp_holdout, DEFAULT_DB_PATH, tmp_sha, mark_verified=False)

    res = freeze_holdout(tmp_holdout, DEFAULT_DB_PATH, tmp_sha, mark_verified=True)
    assert res["human_verified_count"] == 100
    assert res["unverified_count"] == 0
    assert tmp_sha.exists()

    verified = verify_freeze(tmp_holdout, tmp_sha)
    assert verified["matched"] is True

    # Tamper detection
    tmp_holdout.write_text(tmp_holdout.read_text(encoding="utf-8") + " ", encoding="utf-8")
    tampered = verify_freeze(tmp_holdout, tmp_sha)
    assert tampered["matched"] is False


def test_freeze_rejects_hallucinated_citation_id(tmp_path: Path) -> None:
    data = json.loads(DEFAULT_HOLDOUT_PATH.read_text(encoding="utf-8"))
    data["items"][0]["expected_citations"] = ["FAKE_LAW_D999"]
    bad_holdout = tmp_path / "bad_holdout.json"
    bad_holdout.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    rep = validate_holdout(bad_holdout, DEFAULT_DB_PATH)
    assert rep["valid"] is False
    assert any("FAKE_LAW_D999" in err for err in rep["errors"])
