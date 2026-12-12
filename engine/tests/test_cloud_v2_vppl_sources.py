"""Verify the effective Article 341 text and due-care curriculum in the SQLite seed."""
from hashlib import sha256
import json
from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.backend.vppl_analysis import inspect_vppl
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2

SEED = Path(__file__).resolve().parents[2] / "VietLawAssist_Cloud_V2/data/canonical_2026"
ACT_2017 = "https://datafiles.chinhphu.vn/cpp/files/vbpq/2017/07/12.signed.pdf"


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    path = tmp_path_factory.mktemp("vppl_sources") / "vietlaw_v2.db"
    metadata = build_vietlaw_db(path)
    manifest = json.loads((SEED / "seed_manifest.json").read_bytes())
    assert metadata["corpus_sha256"] == manifest["corpus_logical_sha256"]
    with CorpusStore(path) as instance:
        yield instance


def test_official_amended_article_and_numbered_clauses(store):
    article, = store.exact_article_lookup("BLHS2015", 341)
    assert article.doc_id == "BLHS2015_D341"
    assert article.is_active and article.effective_date == "2018-01-01"
    assert article.source_doc == "100/2015/QH13"
    assert article.verification_status == "verified_official"
    assert "Khoản 126 Điều 1" in article.verification_source
    assert "Điều 3" in article.verification_source
    assert ACT_2017 in article.verification_source
    assert "86/2025/QH15" in article.verification_source
    clauses = {doc.clause_id: doc.content for doc in store.get_clauses_for_article(article.doc_id)}
    assert "sử dụng con dấu, tài liệu hoặc giấy tờ giả thực hiện hành vi trái pháp luật" in clauses["BLHS2015_D341_K1"]
    assert "30.000.000 đồng đến 100.000.000 đồng" in clauses["BLHS2015_D341_K1"]
    assert "phạt tù từ 06 tháng đến 02 năm" in clauses["BLHS2015_D341_K1"]
    assert "Tái phạm nguy hiểm" in clauses["BLHS2015_D341_K2_Pe"]
    assert "06 con dấu" in clauses["BLHS2015_D341_K3_Pa"]
    assert "5.000.000 đồng đến 50.000.000 đồng" in clauses["BLHS2015_D341_K4"]


def test_exact_341_criminal_article_reaches_context_and_wrong_clause_abstains(store):
    pipeline = RAGPipelineV2(store)
    query = "Năm 2023, hãy phân tích cấu thành hành vi sử dụng giấy tờ giả theo khoản 1 Điều 341 Bộ luật Hình sự 2015 đã sửa đổi năm 2017."
    bundle = pipeline.retrieve(query, mode=ArchetypeMode.VPPL_ELEMENTS)
    assert bundle.evidence[0].doc_id == "BLHS2015_D341"
    assert not bundle.abstain.should_abstain
    assert "giấy tờ giả thực hiện hành vi trái pháp luật" in bundle.formatted_context
    assert not bundle.missing_citations
    missing = pipeline.retrieve(query.replace("khoản 1", "khoản 5"), mode=ArchetypeMode.VPPL_ELEMENTS)
    assert missing.abstain.should_abstain and missing.missing_citations


def test_curriculum_explains_negligence_and_conditional_fault(store):
    unit = store.get_doc_by_id("TH_CH05_SEC04_ERROR_CLASSIFICATION", doc_type="textbook")
    assert unit and "Khoản 2 Điều 11 BLHS 2015" in unit.content
    section = unit.content.split("4. LỖI VÔ Ý DO CẨU THẢ:", 1)[1].split("Điểm cốt lõi:", 1)[0]
    recognition = section.split("- Về lý trí: ", 1)[1].splitlines()[0]
    volition = section.split("- Về ý chí: ", 1)[1].splitlines()[0]
    assert all(text in recognition for text in ("không thấy trước", "phải thấy trước", "có thể thấy trước"))
    assert "thiếu thận trọng" in volition.lower()
    assert "muốn hoặc để mặc" in volition
    assert "luôn là Lỗi Cố ý gián tiếp" not in unit.content
    assert "chỉ khi" in unit.content


def test_manifest_digests_cover_both_sources():
    manifest = json.loads((SEED / "seed_manifest.json").read_bytes())
    for key, filename in (
        ("statutes_sha256", "canonical_statutes_2026.json"),
        ("curriculum_sha256", "canonical_curriculum_2026.json"),
    ):
        assert manifest[key] == sha256((SEED / filename).read_bytes()).hexdigest()


def test_341_assessment_guides_analysis_without_deciding_unknown_facts(store):
    query = (
        "Năm 2024, B bị phát hiện có giấy chứng nhận giả trong hồ sơ. "
        "Chưa rõ B có biết giấy giả, đã sử dụng giấy hay chưa và nhằm làm việc gì. "
        "Phân tích bốn mặt theo khoản 1 Điều 341 BLHS 2015 sửa đổi năm 2017."
    )
    bundle = RAGPipelineV2(store).retrieve(query, mode=ArchetypeMode.VPPL_ELEMENTS)
    result = inspect_vppl(query, bundle.evidence)
    assert result and result.reason == "document_use_article_341" and result.answer is None
    assert result.source_ids == ("BLHS2015_D341",)
    assert "thực hiện hành vi trái pháp luật" in result.guidance
    assert "biết" in result.guidance and "đã sử dụng" in result.guidance
    assert "không đặt thiệt hại vật chất" in result.guidance
    assert "năng lực" in result.guidance
    assert inspect_vppl(query, []) is None
    assert inspect_vppl(query.replace("Năm 2024", "Năm 2017"), bundle.evidence) is None
    assert inspect_vppl(query.replace("khoản 1", "khoản 2"), bundle.evidence) is None
