from copy import deepcopy
from datetime import date
from hashlib import sha256

import pytest

from research.v3.knowledge.academic import (
    build_catalog,
    build_release_index,
    check_citation,
    link_as_of,
    lookup,
    open_catalog,
    review_duplicate,
)


def fixture():
    return {
        "source": [{"id": "F", "sha256": "a" * 64, "revision": "r1", "source_type": "academic",
                    "review": "PENDING", "rights": {
                        action: {"status": "ALLOWED", "scope": ["inventory_metadata"],
                                 "evidence_ids": ["synthetic-scope"], "valid_from": None,
                                 "valid_until_exclusive": None} for action in ("read","store")}}],
        "edition": [{"id": "E", "source_id": "F", "page_count": 2, "pdf_sha256": "b" * 64}],
        "page": [{"edition_id": "E", "pdf": 1, "printed": None, "folio": "absent", "width": 100,
                  "height": 200}],
        "node": [
            {"id": "N", "source_id": "F", "kind": "section", "key": "5.1", "title": "Năng lực",
             "locator": "/sections/0", "row_sha256": "c" * 64},
            {"id": "M", "source_id": "F", "kind": "concept", "key": "test", "title": "Mốc tuổi",
             "locator": "/concepts/0", "row_sha256": "d" * 64},
        ],
        "edge": [{"from_id": "N", "to_id": "M", "relation": "teaching_reference"}],
        "law": [{"from_id": "N", "target": "BLDS2015:21", "relation": "teaching_reference",
                 "status": "PENDING", "evidence_sha256": "e" * 64,
                 "effective_from": "2017-01-01", "effective_to": None}],
        "note": [],
    }


def test_sqlite_lookup_identity_and_relationship(tmp_path):
    path = tmp_path / "catalog.sqlite"
    build_catalog(path, fixture())
    with open_catalog(path) as db:
        assert [item["id"] for item in lookup(db, "nang luc")] == ["N"]
        assert [item["id"] for item in lookup(db, "MỐC")] == ["M"]
        assert db.execute("SELECT from_id FROM link_to_law WHERE target = ?", ("BLDS2015:21",)).fetchone()[0] == "N"
        assert db.execute("SELECT to_id FROM link_from_node WHERE from_id = ?", ("N",)).fetchone()[0] == "M"
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    with pytest.raises(FileExistsError):
        build_catalog(path, fixture())


def test_catalog_rejects_duplicate_id_and_wrong_page(tmp_path):
    payload = fixture()
    payload["node"].append(deepcopy(payload["node"][0]))
    with pytest.raises(ValueError):
        build_catalog(tmp_path / "duplicate.sqlite", payload)
    payload = fixture()
    payload["page"][0]["pdf"] = 3
    with pytest.raises(ValueError):
        build_catalog(tmp_path / "outside.sqlite", payload)


def test_citation_does_not_promote_unreviewed_paragraph():
    location = dict(edition_id="E", pdf_sha256="b" * 64, pdf=1, printed=None,
                    bbox=[1, 2, 80, 199], review="PENDING", source_type="academic")
    payload = fixture()
    assert check_citation(location, payload)["level"] == "section"
    for patch in (dict(edition_id="wrong"), dict(pdf_sha256="c" * 64),
                  dict(pdf=2), dict(printed="12"), dict(bbox=[0, 0, 101, 200]),
                  dict(bbox=[1, 50, 5, 40]), dict(source_type="law")):
        assert check_citation(dict(location, **patch), payload)["level"] == "none"
    # Setting a status locally cannot manufacture either proof.
    assert check_citation(dict(location, review="APPROVED"), payload)["level"] == "section"


def test_law_link_scope_and_exclusive_end():
    link = fixture()["law"][0] | {"effective_to": "2026-01-01", "status": "VERIFIED"}
    assert link_as_of(link, date(2017, 1, 1), verified=lambda _: True)
    assert not link_as_of(link, date(2016, 12, 31), verified=lambda _: True)
    assert not link_as_of(link, date(2026, 1, 1), verified=lambda _: True)
    assert not link_as_of(link, date(2025, 1, 1))
    assert not link_as_of(dict(link, relation="legal_basis"), date(2025, 1, 1), verified=lambda _: True)


def test_release_requires_rights_and_human_receipt(tmp_path):
    sample = {"id": "trial", "origin": "original_study", "definition": "Nội dung.",
              "illustration": "Tình huống giả lập.", "counterexample": "Phép đối chiếu độc lập.",
              "study_guidance": "Xác định thời điểm.", "review": "PENDING",
              "review_receipt": None}
    with pytest.raises(ValueError):
        build_release_index(tmp_path / "blocked.sqlite", [sample])
    with pytest.raises(ValueError):
        build_release_index(tmp_path / "fake.sqlite", [sample | {"review": "APPROVED"}])


def test_similarity_fixture():
    a = "Người giao tài sản vẫn giữ quyền sở hữu trong thời hạn mượn vật"
    assert review_duplicate(a, ["người giao tài sản vẫn giữ quyền sở hữu trong thời hạn mượn vật."]) == ["EXACT", "NEAR"]
    assert review_duplicate(a, ["một nội dung hoàn toàn khác"]) == []


def test_false_draft_reference_is_rejected(tmp_path):
    sample = {"id": "trial", "origin": "original_study", "review": "PENDING",
              "metadata_refs": ["unknown"], "legal_refs": []}
    payload = fixture()
    payload["note"] = [sample]
    with pytest.raises(ValueError):
        build_catalog(tmp_path / "unknown.sqlite", payload)
    sample["metadata_refs"] = ["N"]
    bad = sample | {"legal_refs": ["http://example.test/"]}; payload["note"] = [bad]
    with pytest.raises(ValueError):
        build_catalog(tmp_path / "invalid-law.sqlite", payload)
    payload["note"] = [sample | {"legal_refs": ["BLDS2015:21"]}]
    path = tmp_path / "draft.sqlite"
    build_catalog(path, payload)
    with open_catalog(path) as db:
        assert db.execute("SELECT note_id FROM draft_node_reference WHERE node_id = 'N'").fetchone()[0] == "trial"
        assert db.execute("SELECT status FROM draft_law_reference WHERE target = 'BLDS2015:21'").fetchone()[0] == "PENDING"


def test_ocr_authorizer_forbids_text(tmp_path):
    import sqlite3
    from research.v3.knowledge.academic import metadata_authorizer
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE pages(pdf INTEGER,raw_text TEXT)")
        db.execute("INSERT INTO pages VALUES (3,'sensitive')")
        db.commit()
        db.set_authorizer(metadata_authorizer)
        assert db.execute("SELECT pdf,COUNT(*) FROM pages").fetchall() == [(3, 1)]
        for sql in ("SELECT raw_text FROM pages", "SELECT * FROM pages", "DELETE FROM pages"):
            with pytest.raises(sqlite3.DatabaseError):
                db.execute(sql)


def test_approved_folio_remains_nullable():
    verified = lambda loc: loc["pdf"] == 1
    location = dict(edition_id="E", pdf_sha256="b" * 64, pdf=1, printed=None,
                    review="APPROVED", source_type="academic")
    assert check_citation(location, fixture(), confirmed=verified) == {"level": "page", "pdf": 1}
