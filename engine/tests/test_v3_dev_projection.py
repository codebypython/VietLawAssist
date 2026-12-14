import hashlib
import json
import sqlite3

import pytest

from research.v3.unified.dev_projection import academic_inventory, projection_files, scoring_annotations
from research.v3.unified.dev_release import compile_cases, jsonl_bytes


def test_d80_ages_and_verdict_are_pinned_to_principal_ranges():
    rows = scoring_annotations(compile_cases())
    age = {row["family_key"]: row["oracle"] for row in rows if row["mode"] == "CRIMINAL_AGE"}
    assert age["moc-bay-nam-lay-muc-cao-nhat"]["offense_class"] == "serious"
    assert age["moc-muoi-lam-nam"]["offense_class"] == "very_serious"
    assert age["moc-muoi-lam-nam"]["age_verdict"] == "liable"
    assert age["khung-cao-ngoai-danh-sach"]["offense_class"] == "particularly_serious"
    assert age["khung-cao-ngoai-danh-sach"]["age_verdict"] == "not_liable"
    assert age["hinh-phat-bo-sung-khong-phan-loai"]["offense_class"] == "less_serious"
    assert "age_verdict" not in age["thieu-khoan-ap-dung"]
    truth = [row["oracle"] for row in rows if row["mode"] == "TRUE_FALSE"]
    assert len([item for item in truth if "tf_verdict" in item]) == 9
    assert {item["tf_verdict"] for item in truth if "tf_verdict" in item} == {"true", "false"}


def test_corpus_projection_requires_proven_existing_documents_and_frozen_cases(tmp_path):
    data = jsonl_bytes(compile_cases())
    cases = tmp_path / "d80.jsonl"
    cases.write_bytes(data)
    database = tmp_path / "academic.sqlite"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE document(doc_id, content_sha256, eligible)")
        connection.executemany("INSERT INTO document VALUES(?, ?, ?)", [
            ("F-LEARNING:section:2.2.1", "a" * 64, 1),
            ("F-LEARNING:section:2.3.1", "b" * 64, 0),
        ])
    assert list(academic_inventory(database)) == ["F-LEARNING:section:2.2.1"]
    with pytest.raises(ValueError, match="digest"):
        projection_files(cases, "0" * 64, database)
    files = projection_files(cases, hashlib.sha256(data).hexdigest(), database)
    by_key = {row["id"]: row for row in map(json.loads, files["d80_corpus_qrels.jsonl"].splitlines())}
    assert by_key["d80-go-thong-tin-tre-em"]["required_sources"] == ["F-LEARNING:section:2.2.1"]
    assert by_key["d80-go-thong-tin-tre-em"]["academic_source_sha256"] == {
        "F-LEARNING:section:2.2.1": "a" * 64,
    }
    assert by_key["d80-vay-tai-san-den-han"]["unresolved_academic_sources"] == ["TH_CH04_SEC03_QHPL_ELEMENTS"]
    for old, new in zip(map(json.loads, data.splitlines()),
                        map(json.loads, files["d80_scoring.jsonl"].splitlines()), strict=True):
        assert all(old[key] == new[key] for key in ("id", "family_id", "mode", "question", "gold", "rubric"))
