"""Check that authored study references bind to the actual V3 worker prompt."""
import pytest

from engine.tests.test_v3_chat import body, db, server
from VietLawAssist_Cloud_V2.backend import v3_chat
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.unified import format_unified_context

NOTE_ID = "F-LEARNING:section:2.3.1"
OTHER_ID = "F-LEARNING:section:2.3.10"
NOTE_TEXT = "Quan hệ pháp luật gồm chủ thể, khách thể và nội dung quyền, nghĩa vụ."
QUESTION = "Hãy giải thích chủ thể và khách thể của quan hệ pháp luật theo lý luận."
ANSWER = (
    "Chủ thể của quan hệ pháp luật là cá nhân, tổ chức tham gia và có quyền, nghĩa vụ pháp lý. "
    "Khách thể là lợi ích mà các chủ thể hướng tới trong quan hệ đó."
)


def doc(doc_id=NOTE_ID, doc_type="textbook", content=NOTE_TEXT):
    return RetrievedDoc(doc_id=doc_id, doc_type=doc_type, title="Quan hệ pháp luật", content=content)


def note_metadata(note):
    return {note.doc_id: {"source_id": "F-LEARNING", "section_id": "2.3.1", "review_status": "authored"}}


def test_exact_refs_are_canonical_ordered_and_deduplicated():
    text = f"Đối chiếu {NOTE_ID.lower()}, tiếp theo ({OTHER_ID}), rồi {NOTE_ID}."
    assert v3_chat.check_study_references(text, [doc(), doc(OTHER_ID)]) == ([NOTE_ID, OTHER_ID], False)


@pytest.mark.parametrize("text", [
    f"Theo {OTHER_ID}.",
    f"Theo {NOTE_ID}.abc.",
    f"[Theo]({OTHER_ID})",
    f"Theo `{OTHER_ID}`.",
])
def test_unknown_or_partial_ref_is_a_grounding_error(text):
    assert v3_chat.check_study_references(text, [doc()]) == ([], True)


def test_no_source_can_be_verified_from_an_empty_or_mistyped_block():
    assert v3_chat.check_study_references(NOTE_ID, [doc(content="  ")]) == ([], True)
    assert v3_chat.check_study_references(NOTE_ID, [doc(doc_type="article")]) == ([], True)
    assert v3_chat.check_study_references("Mục 2.3.1.", [doc()]) == ([], False)


def add_study_note(client, monkeypatch):
    retriever = client.app.state.unified_rag
    original = retriever.retrieve
    note = doc()

    def retrieve(*args, **kwargs):
        bundle = original(*args, **kwargs)
        docs = [note, *(item for item in bundle.evidence if item.doc_id != note.doc_id)]
        academic = {**bundle.telemetry.get("academic_citations", {}), **note_metadata(note)}
        return bundle.model_copy(update=dict(
            evidence=docs, formatted_context=format_unified_context(docs, academic),
            telemetry={
                **bundle.telemetry, "academic_citations": academic,
                "required_evidence_ids": [*bundle.telemetry.get("required_evidence_ids", []), note.doc_id],
            },
        ))

    monkeypatch.setattr(retriever, "retrieve", retrieve)


def test_bad_note_id_repairs_once_and_saved_provenance_matches_final(server, monkeypatch):
    client, worker = server
    add_study_note(client, monkeypatch)
    worker.drafts = [f"{ANSWER}\nNguồn {OTHER_ID}.", f"{ANSWER}\nNguồn {NOTE_ID}."]
    payload = body(QUESTION, archetype_mode="GENERAL_THEORY", as_of="2026-12-14")
    response = client.post("/api/v1/chat", json=payload).json()
    assert response["answer"].endswith(NOTE_ID + "."), response["telemetry"]
    assert len(worker.calls) == 2
    assert NOTE_ID in worker.calls[0][-1]["content"]
    assert response["telemetry"]["self_repair_succeeded"]
    assert response["provenance"]["verified_parts"]["textbook_ids"] == [NOTE_ID]
    assert any(hit.get("source_id") == "F-LEARNING" and hit["doc_id"] == NOTE_ID
               for hit in response["provenance"]["textbook_hits"])
    replay = client.post("/api/v1/chat", json=payload).json()
    assert replay["provenance"] == response["provenance"]


def test_rejected_citations_are_not_published_when_repair_also_fails(server, monkeypatch):
    client, worker = server
    add_study_note(client, monkeypatch)
    worker.drafts = [f"{ANSWER}\nNguồn {OTHER_ID}."] * 2
    payload = body(QUESTION, archetype_mode="GENERAL_THEORY", as_of="2026-12-14")
    response = client.post("/api/v1/chat", json=payload).json()
    assert OTHER_ID not in response["answer"]
    assert NOTE_ID not in response["provenance"]["verified_parts"].get("textbook_ids", [])
    assert len(worker.calls) == 2
