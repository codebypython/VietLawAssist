"""Regression checks for the original holiday provisions and their use limits."""

from datetime import date
import json
import os
from pathlib import Path

import pytest

from research.v3.knowledge import holiday_source


@pytest.fixture
def knowledge():
    return Path(os.environ["VLA_K05_HOME"])


@pytest.mark.parametrize(
    ("when", "relation"),
    [
        (None, "UNDATED"),
        (date(2020, 12, 31), "BEFORE_ORIGINAL_EFFECT"),
        (date(2021, 1, 1), "ON_ORIGINAL_EFFECT"),
        (date(2021, 1, 2), "AFTER_ORIGINAL_EFFECT"),
        (date(2026, 9, 2), "AFTER_ORIGINAL_EFFECT"),
    ],
)
def test_date_relation_does_not_declare_applicability(when, relation):
    assert holiday_source.original_effect_relation(when) == relation


def test_offline_snapshot_binds_distinct_points_and_scope(knowledge, monkeypatch):
    def refuse_network(*args):
        pytest.fail("unexpected verification network request")

    monkeypatch.setattr(holiday_source.special_laws, "download", refuse_network)
    assert holiday_source.verified(knowledge)
    report = json.loads((knowledge / holiday_source.SNAPSHOT).read_bytes())
    assert list(report["article_112"]) == ["1", "1.a", "1.b", "1.c", "1.d", "1.đ", "1.e", "2", "3"]
    assert report["article_112"]["1.d"]["html_id"] != report["article_112"]["1.đ"]["html_id"]
    assert report["article_112"]["1.d"]["sha256"] != report["article_112"]["1.đ"]["sha256"]
    assert report["article_111"]["target"] == {"article": 112, "clause": 1}
    assert report["article_112_schedule_scope"] == ["1.b", "1.đ"]
    assert report["article_220"]["effective_from"] == "2021-01-01"
    assert report["quarantine"]["missing_clauses"] == ["2", "3"]
    assert report["quarantine"]["status"] == "QUARANTINED"
    assert report["permissions"] == {
        "current_effect_confirmed": False,
        "human_verified": False,
        "release_eligible": False,
        "train": False,
    }
    assert set(report["article_112"]["1.b"]) == {"html_id", "sha256", "document_ordinal"}


@pytest.mark.parametrize("target", ["SNAPSHOT", "ARTICLE_112_REFERENCE", "ARTICLE_112_AUDIT"])
def test_offline_verification_rejects_tampering(tmp_path, knowledge, target):
    for key in ["SNAPSHOT", "ARTICLE_112_REFERENCE", "ARTICLE_112_AUDIT"]:
        relative = getattr(holiday_source, key)
        destination = tmp_path / relative
        destination.parent.mkdir(exist_ok=True, parents=True)
        raw = (knowledge / relative).read_bytes()
        destination.write_bytes(raw if key != target else raw + b" ")
    assert not holiday_source.verified(tmp_path)


def test_offline_verification_rejects_missing_snapshot(tmp_path):
    assert not holiday_source.verified(tmp_path)


def test_capture_wont_accept_wrong_document(knowledge):
    with pytest.raises(ValueError):
        holiday_source.capture(knowledge, "<title>wrong edition</title>")
