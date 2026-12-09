"""Regression cases for exact legal evidence and degraded retrieval."""

from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainReason
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


@pytest.fixture
def rag(built_dbs: dict[str, Path]):
    with CorpusStore(built_dbs["vietlaw_db"]) as store:
        yield RAGPipelineV2(store)


@pytest.mark.parametrize(
    ("query", "doc_id"),
    [
        ("Điều 12 Luật Đất đai 2024", "LDD2024_D12"),
        ("Khoản 1 Điều 7 Nghị định 282/2025/NĐ-CP", "ND2822025_D7"),
        ("Khoản 2 Điều 644 Bộ luật Dân sự 2015", "BLDS2015_D644"),
    ],
)
def test_verifies_supported_law_article_and_clause(rag: RAGPipelineV2, query: str, doc_id: str):
    result = rag.retrieve(query)
    assert result.abstain.reason == AbstainReason.PASS_EXACT
    assert result.evidence[0].doc_id == doc_id
    assert result.missing_citations == []


@pytest.mark.parametrize(
    ("query", "missing"),
    [
        ("Điều 45 Luật Đất đai 2024", "LDD2024 Điều 45"),
        ("Khoản 99 Điều 644 BLDS 2015", "BLDS2015 Khoản 99 Điều 644"),
        ("Khoản 1, 99 Điều 644 BLDS 2015", "BLDS2015 Khoản 99 Điều 644"),
        ("Điều 644 khoản 1 và 99 BLDS 2015", "BLDS2015 Khoản 99 Điều 644"),
        ("Điều 644, 999 và 1200 BLDS 2015", "BLDS2015 Điều 1200"),
        ("So sánh Điều 644 BLDS 2015, Điều 12 BLHS 2015 và Điều 45 Luật Đất đai 2024", "LDD2024 Điều 45"),
    ],
)
def test_missing_explicit_article_or_clause_cannot_be_replaced(
    rag: RAGPipelineV2, query: str, missing: str
):
    result = rag.retrieve(query)
    assert result.abstain.reason == AbstainReason.ABSTAIN_MISSING_ARTICLE
    assert missing in result.missing_citations
    assert not result.formatted_context


def test_unknown_law_is_not_hidden_by_other_valid_citation(rag: RAGPipelineV2):
    result = rag.retrieve("So sánh Điều 644 BLDS 2015 và Điều 10 Luật Đầu tư")
    assert result.abstain.reason == AbstainReason.ABSTAIN_OUT_OF_CORPUS_LAW
    assert result.abstain.has_exact_hit
    assert result.missing_citations == ["Luật Đầu tư Điều 10"]


def test_unscoped_colliding_article_requires_law(rag: RAGPipelineV2):
    result = rag.retrieve("Điều 12 quy định gì?")
    assert result.abstain.reason == AbstainReason.ABSTAIN_MISSING_ARTICLE
    assert "chưa xác định duy nhất văn bản" in result.missing_citations[0]


def test_omitted_exact_article_is_reported_when_context_is_too_small(rag: RAGPipelineV2):
    result = rag.retrieve("So sánh Điều 644 và 651 BLDS 2015", top_k=1)
    assert result.abstain.reason == AbstainReason.ABSTAIN_MISSING_ARTICLE
    assert result.missing_citations == ["BLDS2015 Điều 651 (vượt giới hạn ngữ cảnh)"]


def test_normalized_phrase_check_rejects_incidental_token_overlaps(rag: RAGPipelineV2):
    unrelated = rag.retrieve(
        "Hướng dẫn chi tiết công thức nấu phở bò Hà Nội chuẩn vị bằng nồi áp suất.",
        mode=ArchetypeMode.FREE_CHAT,
    )
    assert unrelated.abstain.reason == AbstainReason.ABSTAIN_LOW_CONFIDENCE
    assert not unrelated.formatted_context
    on_topic = rag.retrieve(
        "Giúp tôi phân biệt lỗi cố ý gián tiếp và lỗi vô ý vì quá tự tin.",
        mode=ArchetypeMode.FREE_CHAT,
    )
    assert on_topic.abstain.reason == AbstainReason.PASS_EVIDENCE


def test_explicit_current_version_does_not_also_select_obsolete_law():
    parsed = parse_legal_query("Điều 7 Luật Ban hành văn bản quy phạm pháp luật 2025")
    assert parsed.mentioned_laws == ["VBQPPL2025"]
    assert [(ref.law_code, ref.article_number) for ref in parsed.citations] == [("VBQPPL2025", 7)]


def test_age_rubric_adds_severity_and_age_provisions_without_claiming_exact_match(rag: RAGPipelineV2):
    result = rag.retrieve(
        "Một người 15 tuổi thực hiện hành vi cướp tài sản theo Điều 168 BLHS 2015. "
        "Hãy đánh giá trách nhiệm hình sự của người này.",
        mode=ArchetypeMode.CRIMINAL_AGE,
    )
    assert result.evidence[0].doc_id == "BLHS2015_D168"
    assert set(result.telemetry["rubric_context_ids"]) == {"BLHS2015_D9", "BLHS2015_D12"}
    assert [doc.doc_id for doc in result.evidence if doc.exact_match] == ["BLHS2015_D168"]
