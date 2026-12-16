"""Separate instructions in authored course examples from evidence for open answers."""

import json

import pytest

from engine.tests.test_v3_chat import body, db, server
from VietLawAssist_Cloud_V2.backend import v3_chat
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.unified import format_unified_context


KEY = "F-LEARNING:section:1.1.1.2"
LESSON = (
    "Tính giai cấp thể hiện qua quyền lực duy trì lợi ích của giai cấp cầm quyền. "
    "Tính xã hội thể hiện qua quản lý các công việc chung của cộng đồng."
)
SCENARIO = "Một chính sách quy định điều kiện kinh doanh và đồng thời bảo đảm an toàn nước sinh hoạt."
ASSIGNMENT = "Phân tích nhóm lợi ích chịu tác động và lý do cần quản lý công việc chung."
OTHER = "Dùng các dữ kiện trên để phân biệt quyền và nghĩa vụ của các bên."
REPLACES = (
    "Tính giai cấp thể hiện qua việc duy trì quyền lực và lợi ích của giai cấp cầm quyền. "
    "Tính xã hội thể hiện qua quản lý công việc chung. "
    "Ví dụ 1: Trong một xã hội giả định, nhà nước duy trì đặc quyền ruộng đất của địa chủ, "
    "qua đó bảo vệ lợi ích kinh tế của tầng lớp đang nắm quyền. "
    "Ví dụ 2: Một địa phương xây hệ thống xử lý nước để giảm bệnh tật cho cả cộng đồng, "
    f"qua đó thực hiện công việc chung. [{KEY}]"
)
QUESTION = (
    "Trong môn Pháp luật đại cương, vì sao nhà nước vừa có tính giai cấp vừa có tính xã hội? "
    "Hãy giải thích hai mặt bằng một ví dụ cho mỗi mặt."
)


def course(*, example=SCENARIO + " " + ASSIGNMENT, **updates):
    fields = dict(
        doc_type="textbook",
        doc_id=KEY,
        source_doc="F-LEARNING",
        verification_status="authored",
        title="Bản chất của nhà nước",
        content=f"{LESSON}\nVí dụ\n{example}",
    )
    return RetrievedDoc(**(fields | updates))


def attach_course(client, monkeypatch, note):
    retriever = client.app.state.unified_rag
    retrieve = retriever.retrieve

    def with_note(*args, **kwargs):
        bundle = retrieve(*args, **kwargs)
        docs = [note, *(item for item in bundle.evidence if item.doc_id != note.doc_id)]
        academic = {
            **bundle.telemetry.get("academic_citations", {}),
            note.doc_id: {"source_id": "F-LEARNING", "section_id": "1.1.1.2", "review_status": "authored"},
        }
        return bundle.model_copy(update={
            "evidence": docs,
            "formatted_context": format_unified_context(docs, academic),
            "telemetry": {**bundle.telemetry, "academic_citations": academic},
        })

    monkeypatch.setattr(retriever, "retrieve", with_note)


def test_projection_removes_only_assignment_and_preserves_source_identity():
    source = course()
    before = source.model_dump()
    docs, removed = v3_chat.study_examples_for_writer("GENERAL_THEORY", QUESTION, [source])
    assert source.model_dump() == before
    assert docs[0].model_dump(exclude={"content"}) == source.model_dump(exclude={"content"})
    assert docs[0].content == f"{LESSON}\nVí dụ\n{SCENARIO}"
    assert removed == {KEY: (ASSIGNMENT,)}


@pytest.mark.parametrize("example", [
    "Vẽ sơ đồ gồm người dân, Quốc hội, Chính phủ và Tòa án. Nối từng cơ quan với nhiệm vụ tiêu biểu.",
    "Nếu có tranh chấp, hãy kiểm tra thời hiệu và hợp đồng trước khi kết luận.",
    "Hãy so sánh các phương án xử lý. Dùng các dữ kiện trên để đối chiếu.",
])
def test_directive_only_separated_from_the_lesson(example):
    docs, removed = v3_chat.study_examples_for_writer("FREE_CHAT", QUESTION, [course(example=example)])
    assert docs[0].content == LESSON
    assert removed[KEY]


@pytest.mark.parametrize("source", [
    course(example="Người dân nộp giấy tờ. Cơ quan thụ lý hồ sơ theo quy định."),
    course(example="Nếu đủ điều kiện thế vị, người cháu được hưởng phần mà mẹ mình đáng lẽ được hưởng."),
    course(example="Nội dung của quan hệ gồm quyền nhận tài sản và nghĩa vụ giao tài sản."),
    course(doc_id="TH_CH02_SEC01_STATE", source_doc="Giáo trình"),
    course(doc_type="article"),
    course(verification_status="unreviewed"),
    course(source_doc="khác"),
    course(content="Phân tích quan hệ pháp luật."),
])
def test_solved_examples_and_other_evidence_are_unchanged(source):
    docs, removed = v3_chat.study_examples_for_writer("GENERAL_THEORY", QUESTION, [source])
    assert docs[0] is source and not removed


@pytest.mark.parametrize(("mode", "query"), [
    ("TRUE_FALSE", QUESTION),
    ("VPPL_ELEMENTS", QUESTION),
    ("FREE_CHAT", "Cho bài tập về các hình thức thực hiện pháp luật, đáp án ở cuối."),
    ("GENERAL_THEORY", "Soạn bài tập tự luyện về nguồn gốc nhà nước."),
])
def test_legal_analysis_and_explicit_practice_keep_original_context(mode, query):
    source = course()
    docs, removed = v3_chat.study_examples_for_writer(mode, query, [source])
    assert docs[0] is source and not removed


def test_copy_detection_uses_only_packed_sources_and_ignores_prompted_repetition():
    removed = {KEY: (ASSIGNMENT,), "F-LEARNING:section:2.3.1": (OTHER,)}
    assert v3_chat.copied_study_exercise(REPLACES + "\n" + ASSIGNMENT, QUESTION, [course()], removed)
    assert not v3_chat.copied_study_exercise(REPLACES + "\n" + OTHER, QUESTION, [course()], removed)
    assert not v3_chat.copied_study_exercise(ASSIGNMENT, QUESTION + "\n" + ASSIGNMENT, [course()], removed)
    assert not v3_chat.copied_study_exercise(REPLACES, QUESTION, [course()], removed)


def test_worker_prompt_preserves_user_case_but_not_authored_assignment(server, monkeypatch):
    client, worker = server
    attach_course(client, monkeypatch, course())
    question = "Dựa trên ví dụ về việc bảo đảm nước sạch, hãy giải thích tính xã hội của nhà nước."
    worker.drafts = [REPLACES]
    reply = client.post("/api/v1/chat", json=body(question, archetype_mode="GENERAL_THEORY", as_of="2026-12-15")).json()
    assert worker.calls
    prompt = json.loads(worker.calls[0][-1]["content"])
    assert "bảo đảm nước sạch" in prompt["cau_hoi"]
    assert LESSON in prompt["can_cu_truy_xuat"]
    assert SCENARIO in prompt["can_cu_truy_xuat"]
    assert ASSIGNMENT not in prompt["can_cu_truy_xuat"]
    assert reply["provenance"]["answer_source"] == "llm"
    assert reply["provenance"]["verified_parts"]["textbook_ids"] == [KEY]


@pytest.mark.parametrize("fixed", [True, False])
def test_verification_retries_once_and_suppresses_persistent_copy(server, monkeypatch, fixed):
    client, worker = server
    attach_course(client, monkeypatch, course())
    bad = REPLACES + "\n" + ASSIGNMENT
    worker.drafts = [bad, REPLACES if fixed else bad]
    reply = client.post("/api/v1/chat", json=body(QUESTION, archetype_mode="GENERAL_THEORY", as_of="2026-12-15")).json()
    assert len(worker.calls) == 2
    assert worker.calls[0] == worker.calls[1][:-1]
    retry = json.loads(worker.calls[1][-1]["content"])
    assert retry["ban_nhap_can_sua"] == "" and ASSIGNMENT not in str(retry)
    assert "câu giao bài" in retry["yeu_cau_doi_chieu"]
    assert ASSIGNMENT not in reply["answer"]
    if fixed:
        assert reply["answer"] == REPLACES
        assert reply["provenance"]["answer_source"] == "llm_repaired"
    else:
        assert reply["provenance"]["answer_source"] not in {"llm", "llm_repaired"}


def test_practice_still_packs_full_example_and_key(server, monkeypatch):
    client, worker = server
    attach_course(client, monkeypatch, course())
    question = "Cho bài tập về các hình thức thực hiện pháp luật, đáp án ở cuối."
    answer = (
        "Tình huống 1: Hạnh không mở nhạc khi khu phố đã đến giờ nghỉ. "
        "Tình huống 2: Nam nộp đủ thuế theo thời hạn. "
        "Đáp án: Hạnh tuân thủ pháp luật. Nam thi hành pháp luật."
    )
    worker.drafts = [answer]
    reply = client.post("/api/v1/chat", json=body(question, archetype_mode="FREE_CHAT", as_of="2026-12-15")).json()
    assert len(worker.calls) == 1
    assert ASSIGNMENT in json.loads(worker.calls[0][-1]["content"])["can_cu_truy_xuat"]
    assert reply["answer"] == answer


def test_second_real_chapter_keeps_facts_and_explanations():
    from pathlib import Path

    rows = json.loads(Path("VietLawAssist_Cloud_V2/frontend/src/views/learning.json").read_bytes())
    sections = {s["id"]: s for chapter in rows["chapters"] for s in chapter["sections"]}
    ids = ["1.1.1.2", "1.1.1", "1.1.2.1", "2.3.1", "2.3.2", "3.2"]
    notes = [
        course(doc_id="F-LEARNING:section:" + key,
               content=sections[key]["study"] + "\nVí dụ\n" + sections[key]["example"])
        for key in ids
    ]
    docs, removed = v3_chat.study_examples_for_writer("FREE_CHAT", QUESTION, notes)
    assert sorted(removed) == ["F-LEARNING:section:" + key for key in ("1.1.1", "1.1.1.2", "3.2")]
    for doc, note, key in zip(docs, notes, ids, strict=True):
        assert doc.content.startswith(sections[key]["study"])
        if doc.doc_id in removed:
            assert len(removed[doc.doc_id]) == 1
            assert sections[key]["example"].split(". ", 1)[0] in doc.content
        else:
            assert doc is note
