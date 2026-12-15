from contextlib import closing
from datetime import date
from pathlib import Path
from types import SimpleNamespace
import os
import sqlite3

import pytest

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.unified import UnifiedRetriever
from research.v3.unified import legal_corpus, legal_final
from research.v3.unified.legal_corpus import LegalCorpus, _hash, _load_additional_editions, normal


def _receipt_row(law="HP2013", article="1", end=None):
    body = "1. Dòng chứng minh thử nghiệm.\na) Một điểm khác."
    return {
        "law": law, "article": article, "title": f"Điều {article}",
        "start": "2014-01-01", "end": end, "content": body,
        "instrument": "instrument for test", "method": "test fixture",
        "url": "https://vbpl.vn/van-ban/chi-tiet/", "evidence_journal": "test fixture",
        "locator": {"article": article}, "text_sha256": _hash(normal(body)),
    }


def _stub_provider(monkeypatch, key, row):
    monkeypatch.setattr(legal_corpus, "import_module", lambda _: SimpleNamespace(
        load_editions=lambda path: {key: [row]},
    ))


def test_additional_provider_locked_to_assigned_laws_and_seed(monkeypatch, tmp_path):
    path = tmp_path / "example.json"
    path.write_bytes(b"fixture receipt")
    with pytest.raises(ValueError, match="Unknown official receipt provider"):
        _load_additional_editions({"unknown": path}, set(), set())
    _stub_provider(monkeypatch, ("HP2013", "1"), _receipt_row())
    with pytest.raises(ValueError, match="unexpected article"):
        _load_additional_editions({"law_public": path}, set(), set())
    with pytest.raises(ValueError, match="unexpected article"):
        _load_additional_editions({"law_family": path}, {("HP2013", "1")}, set())
    with pytest.raises(ValueError, match="duplicate official receipt"):
        _load_additional_editions({"law_public": path}, {("HP2013", "1")}, {("HP2013", "1")})


def test_additional_provider_requires_integrity_and_valid_interval(monkeypatch, tmp_path):
    path = tmp_path / "example.json"
    path.write_bytes(b"fixture receipt")
    key = ("HP2013", "1")
    for change, match in [
        ({"article": "2"}, "mismatched edition identity"),
        ({"end": "2013-12-31"}, "Invalid edition interval"),
        ({"start": "2027-01-01", "end": "2027-01-01"}, "Invalid edition interval"),
        ({"url": "https://vbpl.vn.evil.test/"}, "integrity check failed"),
        ({"text_sha256": "0" * 64}, "integrity check failed"),
    ]:
        _stub_provider(monkeypatch, key, _receipt_row() | change)
        with pytest.raises(ValueError, match=match):
            _load_additional_editions({"law_public": path}, {key}, set())


def test_moj_gateway_restricted_to_published_document_path():
    root = "https://vbpl-bientap-gateway.moj.gov.vn"
    assert legal_corpus._official_url(root + "/api/qtdc/public/doc/96122")
    assert not legal_corpus._official_url(root + "/api/qtdc/public/doc")
    assert not legal_corpus._official_url(root + "/api/qtdc/public/doc/96122?key=value")
    assert not legal_corpus._official_url(root + "/api/qtdc/admin/doc/96122")
    assert not legal_corpus._official_url(root + ".example.org/api/qtdc/public/doc/96122")


@pytest.fixture(scope="module")
def release_data():
    if not (location := os.environ.get("VLA_V3_DATA_HOME")):
        pytest.skip("Set VLA_V3_DATA_HOME to verify against real pinned V3 inputs")
    workspace = Path(__file__).resolve().parents[2]
    return workspace, Path(location)


def test_locked_d80_source_coverage_on_reproducible_baseline(release_data, tmp_path):
    workspace, home = release_data
    unified = home / "unified"
    expected = unified / "legal-next-3/vietlaw_legal.db"
    coverage = legal_final.prove_d80_sources(unified / "dev/d80.jsonl", [
        expected, unified / "academic/academic.sqlite", workspace / legal_corpus.COURSE,
    ])
    assert coverage["corpus_sha256"] == legal_final.BASELINE_SHA256
    assert coverage["required_judgments"] == coverage["available_judgments"] == 200
    assert coverage["distinct_legal_sources"] == 76
    assert coverage["distinct_curriculum_sources"] == 23
    assert coverage["unresolved"] == []
    tampered = tmp_path / "d80.jsonl"
    tampered.write_bytes((unified / "dev/d80.jsonl").read_bytes() + b"\n")
    with pytest.raises(ValueError, match="Input SHA256 changed"):
        legal_final.prove_d80_sources(tampered, [])


def test_only_the_selected_edition_supplies_its_applicability_note(release_data):
    _, home = release_data
    path = home / "unified/legal-next-3/vietlaw_legal.db"
    corpus = LegalCorpus(path, expected_sha256=legal_final.BASELINE_SHA256)
    article_id = "VBQPPL2025_D54"
    original_day = date(2025, 6, 30)
    amended_day = date(2025, 7, 1)
    with CorpusStore(path) as compatibility:
        legacy = compatibility.get_doc_by_id(article_id)
        assert legacy.applicability_note is None
        original = corpus.get_article(article_id, original_day)
        amended = corpus.get_article(article_id, amended_day)
        assert original.applicability_note is None
        assert "Điều 3 Luật 87/2025/QH15" in amended.applicability_note
        assert corpus.resolve(legacy, amended_day).applicability_note == amended.applicability_note
        assert corpus.resolve(amended, original_day).applicability_note is None
        retriever = UnifiedRetriever(RAGPipelineV2(compatibility), legal=corpus)
        query = "Điều 54 Luật Ban hành văn bản quy phạm pháp luật năm 2025 quy định gì?"
        for expected, day in ((original, original_day), (amended, amended_day)):
            result = retriever.retrieve(query, mode=ArchetypeMode.FREE_CHAT, as_of=day)
            doc = next(doc for doc in result.evidence if doc.doc_id == article_id)
            assert doc.applicability_note == expected.applicability_note


def test_optional_historical_edition_joins_corpus_and_preserves_baseline(release_data, monkeypatch, tmp_path):
    workspace, home = release_data
    receipt = tmp_path / "receipt.json"
    receipt.write_bytes(b"fixture receipt")
    key = ("HP2013", "1")
    _stub_provider(monkeypatch, key, _receipt_row(end="2020-01-01"))
    output = tmp_path / "validated"
    result = legal_final.build_candidate(workspace, home, output, {"law_public": receipt})
    assert result["new_current_date_proofs"] == 0
    assert result["new_historical_only_proofs"] == 1
    assert result["remaining_research_only"] == 95
    assert result["d80_verified"] == result["d80_required"] == 200

    path = output / legal_corpus.PRODUCTION_DB
    corpus = LegalCorpus(path, expected_sha256=result["sqlite_sha256"])
    assert corpus.lookup("HP2013_D1", date(2019, 12, 31), clause="1", point="a")
    assert corpus.lookup("HP2013_D1", date(2020, 1, 1)) is None
    with pytest.raises(FileExistsError):
        legal_final.build_candidate(workspace, home, output, {"law_public": receipt})

    # A missing row is enough to fail the baseline gate.
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("DELETE FROM legal_units WHERE unit_id LIKE 'BLDS2015_D644@%'")
        connection.commit()
    with pytest.raises(ValueError, match="changed a verified prior edition"):
        legal_final.compare_baseline(home / "unified/legal-next-3", path, legal_final.strict_json(
            (output / legal_corpus.AUDIT_NAME).read_text(encoding="utf-8"),
        ))


def test_law_next_4_covers_history_and_current_authority(release_data):
    _, home = release_data
    prefix = home / "unified/legal-next-4-final"
    if not prefix.is_dir():
        pytest.skip("Build legal-next-4-final from all official receipts")
    from research.v3.unified.legal_final import strict_json

    report = strict_json((prefix / "audit.json").read_text(encoding="utf-8"))
    assert report["article_status"] == {"DATED_TEXT_MATCH": 864, "HISTORICAL_EDITION_ONLY": 18}
    proof = strict_json((prefix / "d80-source-coverage.json").read_text(encoding="utf-8"))
    assert proof["available_judgments"] == proof["required_judgments"] == 200

    corpus = LegalCorpus(prefix / "vietlaw_legal.db", expected_sha256=report["sqlite_sha256"])
    before = corpus.get_article("LDD2024_D236", date(2025, 6, 30))
    after = corpus.get_article("LDD2024_D236", date(2025, 7, 1))
    assert before.content == after.content
    assert before.applicability_note is None
    assert "Chủ tịch UBND cấp xã" in after.applicability_note
    assert "151/2025/NĐ-CP" in after.applicability_note
    clause = corpus.lookup("VBQPPL2015_D4", date(2021, 1, 1), clause="8a")
    assert clause and clause["unit_content"].startswith("8a. Thông tư liên tịch")
    assert corpus.lookup("VBQPPL2015_D4", date(2025, 4, 1), clause="8a") is None
    assert corpus.lookup("BLTTHS2015_D417", date(2025, 12, 31))
    assert corpus.lookup("BLTTHS2015_D417", date(2026, 1, 1)) is None

    pre_change = corpus.get_article("ND1682024_D7", date(2026, 8, 14))
    post_change = corpus.get_article("ND1682024_D7", date(2026, 8, 15))
    assert pre_change.content != post_change.content
    assert post_change.effective_date == "2026-08-15"
    assert pre_change.applicability_note is None
    assert "Điều 21 Nghị định 238/2026/NĐ-CP" in post_change.applicability_note
    assert corpus.lookup("ND1682024_D7", date(2026, 8, 15), clause="3", point="b")

def test_verified_promulgated_text_can_start_after_review(monkeypatch, tmp_path):
    receipt = tmp_path / "future.json"
    receipt.write_bytes(b"fixture receipt")
    key = ("HP2013", "1")
    _stub_provider(monkeypatch, key, _receipt_row() | {"start": "2027-01-01"})
    additions, _ = _load_additional_editions({"law_public": receipt}, {key}, set())
    assert additions[key].editions[0].start.isoformat() == "2027-01-01"
