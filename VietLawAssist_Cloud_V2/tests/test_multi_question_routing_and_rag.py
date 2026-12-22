"""Tests for multi-question AUTO routing, max-penalty vs CRIMINAL_AGE, and LHT2014 retrieval."""
from __future__ import annotations

from pathlib import Path

from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode, build_messages
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import audit_citations_against_corpus
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.query_parser import split_independent_questions

DB_PATH = Path(__file__).resolve().parents[1] / "runtime_data" / "vietlaw_v2.db"

USER_MULTI_QUERY = (
    "Việc kết hôn giữa công dân Việt Nam với nhau tại Việt Nam được đăng ký tại đâu?\n"
    "Hình phạt cao nhất áp dụng cho người 15 tuổi phạm tội đặc biệt nghiêm trọng?\n"
    "Người bắt đầu có năng lực hành vi dân sự là bao nhiêu tuổi?"
)


def test_split_independent_questions_and_auto_routing():
    sub_qs = split_independent_questions(USER_MULTI_QUERY)
    assert len(sub_qs) == 3

    mode = detect_archetype_mode(USER_MULTI_QUERY, "AUTO")
    assert mode == ArchetypeMode.GENERAL_THEORY


def test_max_penalty_minor_does_not_hijack_to_criminal_age():
    q = "Hình phạt cao nhất áp dụng cho người 15 tuổi phạm tội đặc biệt nghiêm trọng?"
    assert detect_archetype_mode(q, "AUTO") == ArchetypeMode.GENERAL_THEORY

    # Standard CRIMINAL_AGE question must still route to CRIMINAL_AGE
    q_age = (
        "Trần Văn An sinh ngày 25/09/2010. Ngày 20/08/2025, An thực hiện hành vi "
        "trộm cắp tài sản theo Khoản 1 Điều 173 Bộ luật Hình sự 2015. "
        "Hỏi An có phải chịu trách nhiệm hình sự không?"
    )
    assert detect_archetype_mode(q_age, "AUTO") == ArchetypeMode.CRIMINAL_AGE


def test_multi_question_rag_retrieves_all_three_governing_statutes():
    store = CorpusStore(DB_PATH)
    pipe = RAGPipelineV2(store=store)
    bundle = pipe.retrieve(USER_MULTI_QUERY, mode=ArchetypeMode.GENERAL_THEORY)
    doc_ids = {d.doc_id for d in bundle.evidence}
    assert "LHT2014_D17" in doc_ids, f"Missing LHT2014_D17 in {doc_ids}"
    assert "BLHS2015_D101" in doc_ids, f"Missing BLHS2015_D101 in {doc_ids}"
    assert "BLDS2015_D21" in doc_ids, f"Missing BLDS2015_D21 in {doc_ids}"

    msgs = build_messages(
        query=USER_MULTI_QUERY,
        mode=ArchetypeMode.GENERAL_THEORY,
        evidence_bundle=bundle,
        symbolic_anchor=None,
    )
    assert "ĐỀ NHIỀU CÂU ĐỘC LẬP" in msgs[0]["content"]


def test_lht2014_d17_citation_guardrail_verifies():
    store = CorpusStore(DB_PATH)
    res = audit_citations_against_corpus(
        "Theo khoản 1 Điều 17 Luật Hộ tịch năm 2014, UBND cấp xã thực hiện đăng ký kết hôn.",
        store,
        allowed_doc_ids={"LHT2014_D17"},
        query="Việc kết hôn được đăng ký tại đâu?",
        mode=ArchetypeMode.GENERAL_THEORY,
    )
    assert res["guardrail"]["unverified_citations"] == []
    assert len(res["guardrail"]["verified_citations"]) >= 1
