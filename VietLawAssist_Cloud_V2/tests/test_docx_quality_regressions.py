"""Regression tests covering all 4 audited DOCX failure modes (reasoning, routing, RAG, quick_summary)."""
from __future__ import annotations

from pathlib import Path

from VietLawAssist_Cloud_V2.backend.guided_repair import strip_malformed_citation_artifacts
from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.backend.source_provenance import build_quick_summary
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import resolve_symbolic_reply
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2

DB_PATH = Path(__file__).resolve().parents[1] / "runtime_data" / "vietlaw_v2.db"

DOCX1_QUERY = (
    "Ông A và bà B kết hôn năm 1993 và sinh được 3 người con là C sinh năm 1994, "
    "D sinh năm 1999 và E sinh năm 2001 Bà B có một người con nuôi tên là M sinh năm 1990. "
    "Năm 2013 bà B bị bệnh, tháng 2 năm 2014 Bà B chết, biết rằng tài sản chung của A và B là 2 tỷ đồng,\n"
    "Anh (chị) hãy phân chia di sản thừa kế trong các trường hợp sau:\n"
    "Bà B không để lại di chúc.\n"
    "Bà B để lại di chúc có nội dung như sau: “Toàn bộ tài sản của B được chuyển cho Q” (Q là anh ruột của B)"
)

DOCX2_QUERY = (
    "Các nhận định dưới đây đúng hay sai? Giải thích?\n"
    "1. Mọi quy tắc xử sự tồn tại trong xã hội có Nhà nước đều là pháp luật"
)

DOCX3_QUERY = "Quy phạm pháp luật là gì? Phân tích cấu trúc của quy phạm pháp luật. (lấy ví dụ minh họa)"


def test_docx1_two_scenario_inheritance_solver_and_no_blhs123():
    store = CorpusStore(DB_PATH)
    pipe = RAGPipelineV2(store=store)
    bundle = pipe.retrieve(DOCX1_QUERY, mode=ArchetypeMode.CIVIL_INHERIT)
    doc_ids = {d.doc_id for d in bundle.evidence}
    assert "BLHS2015_D123" not in doc_ids

    reply = resolve_symbolic_reply(
        ArchetypeMode.CIVIL_INHERIT,
        DOCX1_QUERY,
        db_path=DB_PATH,
        evidence=bundle.evidence,
    )
    assert reply is not None
    assert reply.source == "symbolic"
    assert reply.anchor is not None
    assert reply.anchor["status"] == "VERIFIED"
    assert len(reply.anchor["scenarios"]) == 2
    assert "200,000,000" in reply.answer
    assert "133,333,333" in reply.answer
    assert "600,000,000" in reply.answer
    assert "2005" in reply.answer  # 2014 opening note


def test_docx1_strip_malformed_citation_artifacts():
    raw = "Kết luận cuối.\n\nCăn cứ:\nBLDS25 | Điều 612\nBLDS25 | Điều 644\n[BLDS25 | Điều"
    cleaned = strip_malformed_citation_artifacts(raw)
    assert cleaned == "Kết luận cuối."


def test_docx2_pure_theory_tf_avoids_irrelevant_criminal_statutes():
    store = CorpusStore(DB_PATH)
    pipe = RAGPipelineV2(store=store)
    mode = detect_archetype_mode(DOCX2_QUERY, "AUTO")
    assert mode == ArchetypeMode.TRUE_FALSE
    bundle = pipe.retrieve(DOCX2_QUERY, mode=mode)
    doc_ids = {d.doc_id for d in bundle.evidence}
    assert "TH_CH03_SEC03_LAW_AND_MORALS" in doc_ids
    assert "BLHS2015_D3" not in doc_ids
    assert "XLVPHC2012_D3" not in doc_ids


def test_docx3_qppl_theory_routes_to_general_theory_and_retrieves_ch3_textbook():
    store = CorpusStore(DB_PATH)
    pipe = RAGPipelineV2(store=store)
    mode = detect_archetype_mode(DOCX3_QUERY, "AUTO")
    assert mode == ArchetypeMode.GENERAL_THEORY
    bundle = pipe.retrieve(DOCX3_QUERY, mode=mode)
    doc_ids = {d.doc_id for d in bundle.evidence}
    assert "TH_CH04_SEC01_QPPL_STRUCTURE" in doc_ids or "TB_CH03_3.1.1_3.1.2" in doc_ids
    assert "BLHS2015_D142" not in doc_ids
    assert "BLHS2015_D144" not in doc_ids


def test_quick_summary_skips_headings_and_trailing_colons():
    ans = "Bước 1. Xác định di sản ròng của bà B:\nDi sản ròng của bà B là 1.000.000.000 đồng."
    qs = build_quick_summary(ans, "CIVIL_INHERIT", {"verified_parts": {"source_ids": ["BLDS2015_D612"]}})
    assert qs["verdict"] == "Di sản ròng của bà B là 1.000.000.000 đồng."
