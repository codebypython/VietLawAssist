"""V3 open answers must distinguish study cross-references from supplied statutes."""
import json

import pytest

from engine.tests.test_v3_chat import body, db, server
from engine.tests.test_v3_study_links import doc
from VietLawAssist_Cloud_V2.backend import v3_chat
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.unified import format_unified_context

NOTE_ID = "F-LEARNING:section:1.1.1.3"
QUESTION = "Giải thích đặc trưng quyền lực công cộng đặc biệt của Nhà nước theo lý luận."
ANSWER = (
    "Nhà nước có bộ máy chuyên trách thực hiện quyền lực công. "
    "Bộ máy ấy quản lý xã hội và bảo đảm thực hiện các quyết định chung."
)


@pytest.mark.parametrize("mode", ["GENERAL_THEORY", "FREE_CHAT"])
@pytest.mark.parametrize("fixed", [True, False])
def test_study_only_statute_restarts_without_rejected_claim(server, monkeypatch, mode, fixed):
    client, worker = server
    retriever = client.app.state.unified_rag
    original = retriever.retrieve
    source_text = (
        f"{ANSWER} (nguyên tắc thượng tôn pháp luật theo Điều 8 Hiến pháp 2013)\n"
        "Căn cứ pháp lý: Hiến pháp 2013 (Điều 2, Điều 8), Giáo trình Pháp luật đại cương (tr. 39–42)\n"
        "Đọc thêm Điều 4 Hiến pháp 2013."
    )
    note = doc(NOTE_ID, content=source_text)
    note.title = "Quyền lực công cộng đặc biệt"

    def retrieve(*args, **kwargs):
        bundle = original(*args, **kwargs)
        academic = {NOTE_ID: {"source_id": "F-LEARNING", "section_id": "1.1.1.3", "review_status": "authored"}}
        return bundle.model_copy(update={
            "evidence": [note],
            "formatted_context": format_unified_context([note], academic),
            "telemetry": {
                **bundle.telemetry, "academic_citations": academic, "required_evidence_ids": [NOTE_ID],
            },
        })

    monkeypatch.setattr(retriever, "retrieve", retrieve)
    valid = f"{ANSWER} [{NOTE_ID}]"
    invalid = f"Theo Điều 8 Hiến pháp năm 2013, {valid}"
    worker.drafts = [invalid, valid if fixed else invalid]
    payload = body(QUESTION, archetype_mode=mode, as_of="2026-12-15")
    result = client.post("/api/v1/chat", json=payload).json()
    assert len(worker.calls) == 2
    assert worker.calls[1][:-1] == worker.calls[0]
    first = worker.calls[0][0]["content"]
    evidence = json.loads(worker.calls[0][-1]["content"])["can_cu_truy_xuat"]
    assert ANSWER in evidence
    assert "nguyên tắc thượng tôn pháp luật" in evidence
    assert "Giáo trình Pháp luật đại cương (tr. 39–42)" in evidence
    assert "Hiến pháp 2013" not in evidence
    assert note.content == source_text
    assert "Không dẫn số điều" in first
    assert "Dẫn đúng điều, khoản và tên luật." not in first
    repair = json.loads(worker.calls[1][-1]["content"])
    assert not repair["ban_nhap_can_sua"]
    assert "Điều 8" not in str(repair)
    assert f"[{NOTE_ID}]" in repair["yeu_cau_doi_chieu"]
    assert "Không dẫn điều luật khi chỉ có học liệu" in repair["yeu_cau_doi_chieu"]
    assert "Điều 8" not in result["answer"]
    if fixed:
        assert result["answer"] == valid
        assert result["provenance"]["answer_source"] == "llm_repaired"
    else:
        assert result["provenance"]["answer_source"] not in {"llm", "llm_repaired"}


def test_scope_follows_current_packed_documents():
    note = doc(NOTE_ID, content="Đọc thêm Điều 8 Hiến pháp 2013 trước buổi thảo luận.")
    article = doc("HP2013_D8", doc_type="article", content="Nhà nước được tổ chức và hoạt động theo Hiến pháp và pháp luật.")
    article.article_number = "8"
    assert v3_chat.study_only("GENERAL_THEORY", [note])
    assert v3_chat.study_only("FREE_CHAT", [note, doc(doc_type="article", content=" ")])
    assert not v3_chat.study_only("GENERAL_THEORY", [note, article])
    assert not v3_chat.study_only("FREE_CHAT", [])
    assert not v3_chat.study_only("GENERAL_THEORY", [doc(content=" ")])
    assert not v3_chat.study_only("VPPL_ELEMENTS", [note])
    for docs in ([], [article], [note, article]):
        assert not v3_chat.study_repair_from_evidence(
            mode="GENERAL_THEORY", question=QUESTION, draft=f"{ANSWER} [{NOTE_ID}]" if note in docs else ANSWER,
            issue=None, allowed_titles="HP2013 Điều 8", sources=docs, required=set(), invalid_reference=True,
        )


def test_model_context_preserves_primary_law_and_textbook_quotes():
    text = (
        'Ví dụ cơ quan giải quyết hồ sơ (Điều 8 Hiến pháp 2013).\n'
        'Người học đọc ví dụ (Điều 8 Hiến pháp 2013: “Nội dung trích nguyên văn”).\n'
        'Ví dụ lúc 8 giờ (hồ sơ số 12).\n'
    )
    note = doc(NOTE_ID, content=text)
    article = RetrievedDoc(
        doc_id="HP2013_D8", doc_type="article", article_number=8, law_code="HP2013",
        title="Điều 8", content="Nhà nước được tổ chức và hoạt động theo Hiến pháp và pháp luật.",
    )
    academic = {NOTE_ID: {"spans": [{"pdf": 42, "printed": 39}]}}
    projected = v3_chat.study_context_for_model("GENERAL_THEORY", [note], academic)
    assert "Ví dụ cơ quan giải quyết hồ sơ (quy định được học liệu dẫn chiếu)." in projected
    assert 'Điều 8 Hiến pháp 2013: “Nội dung trích nguyên văn”' in projected
    assert "8 giờ (hồ sơ số 12)" in projected
    assert f"Nguồn {NOTE_ID} | PDF 42, trang in 39" in projected
    assert note.content == text
    assert v3_chat.study_context_for_model(
        "GENERAL_THEORY", [note, article], academic,
    ) == format_unified_context([note, article], academic)
    assert v3_chat.study_context_for_model(
        "VPPL_ELEMENTS", [note], academic,
    ) == format_unified_context([note], academic)
