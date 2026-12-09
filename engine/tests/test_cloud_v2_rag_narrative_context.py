from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainReason
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2


@pytest.fixture(scope="module")
def narrative_corpus(tmp_path_factory) -> Path:
    db = tmp_path_factory.mktemp("narrative-rag") / "corpus.db"
    build_vietlaw_db(db)
    return db


@pytest.mark.parametrize(
    "mode, query, guide, article",
    [
        (
            ArchetypeMode.QHPL_STRUCTURE,
            "Bà Bình cho cháu vay tiền mua bàn, hai bên thống nhất ngày hoàn trả. Phân tích cơ cấu quan hệ pháp luật.",
            "TH_CH04_SEC03_QHPL_ELEMENTS",
            "BLDS2015_D463",
        ),
        (
            ArchetypeMode.VPPL_ELEMENTS,
            "Chủ cửa hàng giữ bản chính giấy tờ tùy thân của nhân viên khi giao kết hợp đồng. "
            "Xác định vi phạm pháp luật và phân tích mặt khách quan.",
            "TH_CH05_SEC03_VPPL_FOUR_ELEMENTS",
            "BLLD2019_D17",
        ),
    ],
)
def test_narrative_context_separates_framework_and_statute(narrative_corpus, mode, query, guide, article):
    with CorpusStore(narrative_corpus) as store:
        result = RAGPipelineV2(store).retrieve(query, mode=mode)
    assert not result.abstain.should_abstain
    assert guide in result.telemetry["rubric_context_ids"]
    by_id = {doc.doc_id: doc for doc in result.evidence}
    assert by_id[guide].doc_type == "textbook"
    assert by_id[article].doc_type == "article"
    assert not by_id[article].exact_match


def test_narrative_context_cannot_override_missing_statute(narrative_corpus):
    with CorpusStore(narrative_corpus) as store:
        result = RAGPipelineV2(store).retrieve(
            "Phân tích cơ cấu quan hệ pháp luật vay tài sản theo Khoản 99 Điều 463 BLDS.",
            mode=ArchetypeMode.QHPL_STRUCTURE,
        )
    assert result.abstain.reason == AbstainReason.ABSTAIN_MISSING_ARTICLE
    assert result.formatted_context == ""


def test_explicit_law_scope_blocks_topic_expansion_across_laws(narrative_corpus):
    with CorpusStore(narrative_corpus) as store:
        result = RAGPipelineV2(store).retrieve(
            "Theo Điều 13 Bộ luật Lao động, phân tích quan hệ pháp luật phát sinh từ hợp đồng vay tài sản.",
            mode=ArchetypeMode.QHPL_STRUCTURE,
            top_k=2,
        )
    assert result.evidence[0].doc_id == "BLLD2019_D13"
    assert result.evidence[0].exact_match
    assert all(doc.doc_id != "BLDS2015_D463" for doc in result.evidence)


class InheritanceReranker:
    def score_pairs(self, query, passages):
        return [
            0.95 if "phân chia di sản theo di chúc" in passage.lower() else 0.30
            for passage in passages
        ]


@pytest.mark.parametrize(
    ("query", "required", "excluded_from_rubric"),
    [
        (
            "Bà Thư mất, để lại nhà riêng và không có di chúc. Chia di sản theo pháp luật.",
            {"BLDS2015_D612", "BLDS2015_D651"},
            {"BLDS2015_D644", "BLDS2015_D659"},
        ),
        (
            "Ông Lân để lại di sản 340 triệu đồng, có nợ riêng 30 triệu đồng. "
            "Ông không lập di chúc. Hãy chia di sản.",
            {"BLDS2015_D612", "BLDS2015_D615", "BLDS2015_D651", "BLDS2015_D658"},
            {"BLDS2015_D644"},
        ),
        (
            "Chia phần di sản của bà Thu. Hãy xem quyền thừa kế thế vị của cháu My.",
            {"BLDS2015_D612", "BLDS2015_D652"},
            {"BLDS2015_D644"},
        ),
    ],
)
def test_inheritance_rerank_retains_sources_for_the_issues_asked(
    narrative_corpus, query, required, excluded_from_rubric,
):
    with CorpusStore(narrative_corpus) as store:
        result = RAGPipelineV2(store, reranker=InheritanceReranker()).retrieve(
            query, mode=ArchetypeMode.CIVIL_INHERIT,
        )
    assert not result.abstain.should_abstain
    rubric_ids = set(result.telemetry["rubric_context_ids"])
    assert required <= rubric_ids
    assert excluded_from_rubric.isdisjoint(rubric_ids)
    assert all(not doc.exact_match for doc in result.evidence if doc.doc_id in required)


def test_inheritance_rubric_cannot_replace_missing_exact_clause(narrative_corpus):
    with CorpusStore(narrative_corpus) as store:
        result = RAGPipelineV2(store).retrieve(
            "Chia di sản không có di chúc theo khoản 99 Điều 651 BLDS 2015.",
            mode=ArchetypeMode.CIVIL_INHERIT,
        )
    assert result.abstain.reason == AbstainReason.ABSTAIN_MISSING_ARTICLE
    assert result.telemetry["rubric_context_ids"] == []
    assert result.formatted_context == ""


def test_qppl_exact_clause_shows_only_requested_provision(narrative_corpus):
    with CorpusStore(narrative_corpus) as store:
        scoped = RAGPipelineV2(store).retrieve(
            "Xác định giả định, quy định và chế tài của khoản 1 Điều 173 BLHS 2015.",
            mode=ArchetypeMode.QPPL_STRUCTURE,
        )
        whole = RAGPipelineV2(store).retrieve(
            "Xác định giả định, quy định và chế tài của Điều 173 BLHS 2015.",
            mode=ArchetypeMode.QPPL_STRUCTURE,
        )
    assert scoped.evidence[0].doc_id == whole.evidence[0].doc_id == "BLHS2015_D173"
    assert "Khoản 1" in scoped.formatted_context
    assert "từ 06 tháng đến 03 năm" in scoped.evidence[0].content
    assert "Tài sản là di vật, cổ vật." in scoped.evidence[0].content
    assert "từ 07 năm đến 15 năm" not in scoped.evidence[0].content
    assert "từ 07 năm đến 15 năm" in whole.evidence[0].content


@pytest.mark.parametrize(("mode", "query", "required"), [
    (
        ArchetypeMode.VPPL_ELEMENTS,
        "Một người cố ý gây thương tích cho hàng xóm. Phân tích cấu thành và dữ kiện còn thiếu.",
        {"BLHS2015_D10", "BLHS2015_D134", "PR_GT_PLDC_VPPL_ELEMENTS"},
    ),
    (
        ArchetypeMode.TRUE_FALSE,
        "Đúng hay sai: chỉ cần có hành vi trái pháp luật là đủ dấu hiệu của vi phạm pháp luật?",
        {"TH_CH05_SEC02_VPPL_SIGNS"},
    ),
    (
        ArchetypeMode.GENERAL_THEORY,
        "Nhà nước có những dấu hiệu đặc trưng nào so với hiệp hội nghề nghiệp?",
        {"TH_CH01_SEC03_STATE_CHARACTERISTICS"},
    ),
])
def test_curriculum_topic_keeps_relevant_sources(narrative_corpus, mode, query, required):
    with CorpusStore(narrative_corpus) as store:
        result = RAGPipelineV2(store).retrieve(query, mode=mode)
    assert required <= set(result.telemetry["rubric_context_ids"])
    assert not result.abstain.should_abstain
    assert not any(doc.exact_match for doc in result.evidence)


def test_injury_topic_does_not_assume_intent_or_override_law_scope(narrative_corpus):
    with CorpusStore(narrative_corpus) as store:
        rag = RAGPipelineV2(store)
        accidental = rag.retrieve(
            "Một người vô ý gây thương tích. Phân tích vi phạm pháp luật.",
            mode=ArchetypeMode.VPPL_ELEMENTS,
        )
        scoped = rag.retrieve(
            "Theo Điều 584 BLDS 2015, phân tích vấn đề bồi thường khi có người cố ý gây thương tích.",
            mode=ArchetypeMode.VPPL_ELEMENTS,
        )
    ids = {"BLHS2015_D10", "BLHS2015_D134"}
    assert ids.isdisjoint(accidental.telemetry["rubric_context_ids"])
    assert ids.isdisjoint(scoped.telemetry["rubric_context_ids"])
    assert scoped.evidence[0].doc_id == "BLDS2015_D584"
