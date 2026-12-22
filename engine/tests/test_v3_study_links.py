"""Check that authored study references bind to the actual V3 worker prompt."""
import json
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


def add_study_note(client, monkeypatch, *, required=True, source_id=NOTE_ID):
    retriever = client.app.state.unified_rag
    original = retriever.retrieve
    note = doc(source_id)

    def retrieve(*args, **kwargs):
        bundle = original(*args, **kwargs)
        docs = [note, *(item for item in bundle.evidence if item.doc_id != note.doc_id)]
        academic = dict(bundle.telemetry.get("academic_citations", {}))
        if source_id == NOTE_ID:
            academic.update(note_metadata(note))
        return bundle.model_copy(update=dict(
            evidence=docs, formatted_context=format_unified_context(docs, academic),
            telemetry={
                **bundle.telemetry, "academic_citations": academic,
                "required_evidence_ids": [
                    *bundle.telemetry.get("required_evidence_ids", []),
                    *([note.doc_id] if required else []),
                ],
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


def test_omitted_required_note_repairs_with_exact_id(server, monkeypatch):
    client, worker = server
    add_study_note(client, monkeypatch)
    worker.drafts = [ANSWER, f"{ANSWER} (Theo {NOTE_ID}.)"]
    payload = body(QUESTION, archetype_mode="GENERAL_THEORY", as_of="2026-12-14")

    response = client.post("/api/v1/chat", json=payload).json()

    assert response["provenance"]["answer_source"] == "llm_repaired"
    assert f"Dẫn và áp dụng {NOTE_ID} trong phần giải thích." in worker.calls[0][0]["content"]
    assert NOTE_ID in worker.calls[1][-1]["content"]
    assert response["provenance"]["verified_parts"]["textbook_ids"] == [NOTE_ID]


def test_omitted_optional_note_does_not_force_repair(server, monkeypatch):
    client, worker = server
    add_study_note(client, monkeypatch, required=False)
    worker.drafts = [ANSWER]
    payload = body(QUESTION, archetype_mode="GENERAL_THEORY", as_of="2026-12-14")

    response = client.post("/api/v1/chat", json=payload).json()

    assert response["answer"] == ANSWER
    assert len(worker.calls) == 1
    assert NOTE_ID in worker.calls[0][-1]["content"]
    assert NOTE_ID not in worker.calls[0][0]["content"]
    assert response["provenance"]["verified_parts"].get("textbook_ids", []) == []


def test_model_must_cite_law_required_by_retrieval(server, monkeypatch):
    client, worker = server
    retriever = client.app.state.unified_rag
    original = retriever.retrieve
    article_id = "BLDS2015_D16"

    def retrieve(*args, **kwargs):
        bundle = original(*args, **kwargs)
        additional = retriever.store.get_doc_by_id(article_id, doc_type="article")
        docs = [additional, *(item for item in bundle.evidence if item.doc_id != article_id)]
        return bundle.model_copy(update={
            "evidence": docs,
            "formatted_context": format_unified_context(docs),
            "telemetry": {
                **bundle.telemetry,
                "required_evidence_ids": [*bundle.telemetry.get("required_evidence_ids", []), article_id],
            },
        })

    monkeypatch.setattr(retriever, "retrieve", retrieve)
    repaired = ANSWER + " Điều 16 BLDS 2015 quy định năng lực pháp luật dân sự của cá nhân."
    worker.drafts = [ANSWER, repaired]

    response = client.post("/api/v1/chat", json=body(QUESTION, archetype_mode="GENERAL_THEORY", as_of="2026-12-14")).json()

    assert response["answer"] == repaired, response["telemetry"]
    assert response["provenance"]["answer_source"] == "llm_repaired"
    assert "Điều 16 BLDS2015" in worker.calls[0][0]["content"]
    assert "Điều 16 BLDS2015" in worker.calls[1][-1]["content"]
    assert article_id in response["provenance"]["verified_parts"]["source_ids"]


LEGACY_ID = "TB_CH03_3.1.1_3.1.2"
OCR_ID = "textbook_2023:GT298_CH03_P099_L009"


@pytest.mark.parametrize("source_id", [LEGACY_ID, OCR_ID, "PR_TMU_PLDC_CH3_QPPL",
                                        "TH_CH04_SEC03_QHPL_ELEMENTS"])
def test_other_corpora_bind_exact_packed_ids(source_id):
    sources = [doc(source_id)]
    assert v3_chat.check_study_references(f"Theo [{source_id.lower()}].", sources) == ([source_id], False)
    assert v3_chat.check_study_references(source_id + ".abc", sources) == ([], True)
    assert v3_chat.check_study_references(source_id, []) == ([], True)
    assert v3_chat.check_study_references(source_id, [doc(source_id, content=" ")]) == ([], True)
    assert v3_chat.study_reference_issue(ANSWER, sources, {source_id}) is None
    assert v3_chat.study_reference_issue(ANSWER + " " + source_id, sources, {source_id}) is None
    assert v3_chat.required_citation_guidance(sources, set(), {source_id}) == ""
    assert source_id not in v3_chat.required_citation_guidance([], set(), {source_id})


@pytest.mark.parametrize("bad_code", [
    "TH_CH04_SEC03_NOT_IN_PACK",
    "TB_CH01_3.1.1_XXX",
    "PR_TMU_PLDC_FAKE",
    "textbook_2023:GT298_CH99_P009_L001",
])
def test_other_source_ids_fail_closed(bad_code):
    assert v3_chat.check_study_references(bad_code, [doc()]) == ([], True)


@pytest.mark.parametrize("source_id", [LEGACY_ID, OCR_ID])
def test_repair_cites_checked_study_source_and_keeps_it_in_final_provenance(server, monkeypatch, source_id):
    client, worker = server
    add_study_note(client, monkeypatch, source_id=source_id)
    accepted = ANSWER + f" (Theo {source_id})."
    worker.drafts = [ANSWER + " (Theo " + source_id + ".fake).", accepted]
    response = client.post("/api/v1/chat", json=body(
        QUESTION, archetype_mode="GENERAL_THEORY", as_of="2026-12-14",
    )).json()
    assert response["answer"] == accepted, response["telemetry"]
    assert response["provenance"]["answer_source"] == "llm_repaired"
    assert response["provenance"]["verified_parts"]["textbook_ids"] == [source_id]
    assert source_id in worker.calls[0][-1]["content"]
    assert source_id in worker.calls[1][-1]["content"]


def test_repair_whitelist_uses_only_packed_sources_for_non_solver_question(server, monkeypatch):
    client, worker = server
    retriever = client.app.state.unified_rag
    original_retrieve = retriever.retrieve
    article_id = "BLDS2015_D16"

    def retrieve(*args, **kwargs):
        bundle = original_retrieve(*args, **kwargs)
        # This optional source exceeds the research evidence budget.
        omitted = retriever.store.get_doc_by_id(article_id, doc_type="article")
        omitted = omitted.model_copy(update={"content": "quy định " * 3500})
        return bundle.model_copy(update={
            "evidence": [omitted, *(item for item in bundle.evidence if item.doc_id != article_id)],
        })

    monkeypatch.setattr(retriever, "retrieve", retrieve)
    dropped_citation = " Điều 16 BLDS 2015 nêu năng lực pháp luật dân sự."
    worker.drafts = [ANSWER + dropped_citation, ANSWER]
    response = client.post("/api/v1/chat", json=body(
        QUESTION, archetype_mode="GENERAL_THEORY", as_of="2026-12-14",
    )).json()
    assert article_id not in worker.calls[0][-1]["content"]
    assert response["answer"] == ANSWER and response["provenance"]["answer_source"] == "llm_repaired"
    repair = json.loads(worker.calls[1][-1]["content"])["yeu_cau_doi_chieu"]
    # The repair may mention a rejected coordinate, but it cannot be whitelisted.
    allowed = repair.partition("ngoài danh sách: ")[2].split(". Nếu thiếu căn cứ", 1)[0]
    assert allowed
    assert "BLDS2015 Điều 16" not in allowed.split("; ")
    assert article_id not in response["provenance"]["verified_parts"]["source_ids"]
