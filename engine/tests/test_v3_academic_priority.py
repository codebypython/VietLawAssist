"""Authored references should survive ranked legal and textbook candidates."""
from hashlib import sha256

import pytest

from engine.tests.test_v3_retrieval import AS_OF, Legacy, article
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.unified import UnifiedRetriever


NOTES = "F-LEARNING:section:"


class Academic:
    def __init__(self):
        self.requested = []

    def search(self, query, *, limit):
        return []

    def get(self, doc_id):
        self.requested.append(doc_id)
        text = "Học liệu do bộ môn biên soạn để trình bày khái niệm và ví dụ."
        return {
            "doc_id": doc_id, "source_id": "F-LEARNING", "section_id": doc_id.removeprefix(NOTES),
            "title": "Khái niệm và ví dụ", "content": text, "review_status": "authored",
            "content_sha256": sha256(text.encode()).hexdigest(), "eligible": 1,
        }


def ids(bundle):
    return [d.doc_id for d in bundle.evidence]


def test_authored_note_before_nontopical_candidate():
    index = Academic()
    low_rank = RetrievedDoc(doc_id="TB_GENERIC", title="Lý luận", content="Tài liệu khác", doc_type="textbook")
    result = UnifiedRetriever(Legacy([low_rank]), academic=index).retrieve(
        "Hãy phân tích cấu trúc quy phạm khi hội đủ điều kiện được thưởng.",
        mode=ArchetypeMode.QPPL_STRUCTURE, top_k=1, as_of=AS_OF,
    )
    key = NOTES + "2.2.1"
    assert ids(result) == [key]
    assert index.requested == [key]
    assert result.telemetry["academic_citations"][key]["section_id"] == "2.2.1"
    assert result.telemetry["academic_citations"][key]["is_current_law"] is False
    assert result.evidence[0].content == index.get(key)["content"]


def test_explicit_and_protected_statutes_stay_when_top_k_is_full():
    index = Academic()
    law = article(237)
    result = UnifiedRetriever(Legacy([law], rubric=[law.doc_id]), academic=index).retrieve(
        "Phân tích điều kiện áp dụng Điều 237 BLDS 2015.",
        mode=ArchetypeMode.QPPL_STRUCTURE, top_k=1, as_of=AS_OF,
    )
    assert ids(result) == [law.doc_id]
    assert not index.requested


def test_exact_note_demands_authored_provenance_and_scope():
    index = Academic()
    real_get = index.get

    def unpublished(doc_id):
        return dict(real_get(doc_id), review_status="pending", eligible=0)
    index.get = unpublished
    result = UnifiedRetriever(Legacy([]), academic=index).retrieve(
        "Phân tích các mặt của vi phạm pháp luật.",
        mode=ArchetypeMode.VPPL_ELEMENTS, as_of=AS_OF,
    )
    assert ids(result) == []
    assert not result.telemetry["academic_citations"]


@pytest.mark.parametrize(
    ("mode", "query", "sections"),
    [
        (ArchetypeMode.FREE_CHAT, "Ôn QPPL, QHPL và VPPL", {"2.2.1", "2.3.1", "2.4.1.2"}),
        (ArchetypeMode.FREE_CHAT, "Đọc hiệu lực theo thời gian của văn bản pháp luật như thế nào?", {"2.2.2"}),
        (ArchetypeMode.GENERAL_THEORY, "Bản chất của nhà nước trên phương diện tính giai cấp là gì?", {"1.1.1", "1.1.1.2"}),
        (ArchetypeMode.QHPL_STRUCTURE, "Một trận lũ làm thay đổi quan hệ pháp luật. Phân tích sự biến pháp lý.", {"2.3.1.5"}),
        (ArchetypeMode.QHPL_STRUCTURE, "Bên cho mượn yêu cầu giao lại sách khi hết hạn. Nêu quyền và nghĩa vụ.", {"2.3.1"}),
    ],
)
def test_authored_topics_match_course_concepts(mode, query, sections):
    from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
    from VietLawAssist_Cloud_V2.rag.unified_topics import authored_study_topics

    assert {key.removeprefix(NOTES) for key in authored_study_topics(parse_legal_query(query, mode=mode))} == sections



def test_detailed_curriculum_passages_take_precedence_over_short_note():
    index = Academic()
    legacy = Legacy([])
    course_doc = RetrievedDoc(
        doc_id="TH_CH01_SEC05_STATE_FORMS", title="Hình thức nhà nước",
        content="X" * (legacy.max_context_chars + 1), doc_type="textbook",
    )
    legacy.store.get_doc_by_id = lambda doc_id, *, doc_type: course_doc if doc_id == course_doc.doc_id else None
    result = UnifiedRetriever(legacy, academic=index).retrieve(
        "Phân biệt chính thể và cấu trúc lãnh thổ của nhà nước.",
        mode=ArchetypeMode.GENERAL_THEORY, as_of=AS_OF,
    )
    assert ids(result) == [course_doc.doc_id]
    assert not index.requested


def test_governing_articles_precede_notes_and_weak_statutory_candidates():
    index = Academic()
    docs = [article(n) for n in [101, 103, 463, 466]]
    legacy = Legacy(docs)
    legacy.store.get_doc_by_id = lambda doc_id, *, doc_type: next(
        (doc for doc in docs if doc.doc_id == doc_id and doc.doc_type == doc_type), None
    )
    result = UnifiedRetriever(legacy, academic=index).retrieve(
        "Bên cho vay yêu cầu người vay trả theo hợp đồng vay. Nêu quyền và nghĩa vụ mỗi bên.",
        mode=ArchetypeMode.QHPL_STRUCTURE, as_of=AS_OF, top_k=3,
    )
    assert ids(result) == ["BLDS2015_D463", "BLDS2015_D466", NOTES + "2.3.1"]
