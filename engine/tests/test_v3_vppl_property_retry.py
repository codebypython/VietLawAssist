"""A VPPL retry carries forward the explicit timeline and uses the full reviewer."""
from datetime import date
import json

import pytest

from engine.tests.test_v3_chat import body, db, server  # noqa: F401
from VietLawAssist_Cloud_V2.backend.vppl_liability import property_timeline_guidance

JACKET = (
    "Lan đủ năng lực, cầm nhầm chiếc áo khoác giống hệt của Mai vì tưởng đó là của mình. "
    "Khi phát hiện nhầm, Lan đã trả lại nguyên vẹn."
)
REQUEST = " Có đủ cấu thành tội trộm cắp không?"
CHECKED = (
    "Phần 1. Xác định vi phạm pháp luật\n"
    "Lan cầm nhầm chiếc áo khoác trong khi tưởng là của mình, có năng lực trách nhiệm theo đề.\n"
    "Phần 2. Phân tích cấu thành\n"
    "Khách quan — Sau khi biết nhầm, Lan trả lại chiếc áo khoác nguyên vẹn. "
    "Chủ quan — Lý trí: lúc cầm Lan tưởng là của mình. Ý chí: không có mục đích chiếm đoạt. "
    "Chủ thể là Lan. Khách thể liên quan đến quyền sở hữu tài sản.\n"
    "Phần 3. Xác định loại vi phạm\n"
    "Đối chiếu Điều 173 BLHS 2015, chưa đủ căn cứ kết luận tội trộm cắp."
)
CONTRADICTION = "\nLý trí: Khi cầm, Lan biết rõ chiếc áo khoác mình lấy là của Mai."


@pytest.mark.parametrize("question", [
    JACKET, JACKET.replace("chiếc áo khoác", "máy tính xách tay").replace("cầm", "mang"),
])
def test_reminds_the_model_about_both_confirmed_events(question):
    result = property_timeline_guidance(question + REQUEST)
    assert "Khi lấy, chủ thể tưởng tài sản là của mình" in result
    assert "thời điểm nhận ra nhầm lẫn" in result
    assert "cùng tài sản được trả nguyên trạng" in result
    assert "Chỉ phân loại lỗi khi đề đủ dữ kiện" in result


@pytest.mark.parametrize("question", [
    "Nếu " + JACKET,
    "Một nhân chứng nói " + JACKET,
    JACKET.replace("cầm nhầm", "định cầm nhầm"),
    JACKET.replace("cầm nhầm chiếc áo khoác giống hệt của Mai vì tưởng đó là của mình",
                   "cố ý lấy chiếc áo khoác của Mai"),
    JACKET + " Người quản kho cầm chiếc áo khoác đi lần nữa.",
])
def test_ambiguous_or_other_scenarios_do_not_add_facts(question):
    assert property_timeline_guidance(question + REQUEST) == ""


@pytest.mark.parametrize("sentence", [
    "Khi phát hiện nhầm, Lan chưa trả lại.",
    "Khi phát hiện nhầm, Lan trả lại nguyên vẹn chiếc móc.",
    "Khi phát hiện nhầm, Lan nói đã trả lại nguyên vẹn.",
])
def test_does_not_turn_an_unconfirmed_return_into_a_fact(sentence):
    question = JACKET.split(". ")[0] + ". " + sentence
    assert "cùng tài sản được trả nguyên trạng" not in property_timeline_guidance(question)


@pytest.mark.parametrize("checked", [True, False])
def test_single_retry_remains_subject_to_the_full_review(server, checked):
    client, worker = server
    worker.drafts = [CHECKED + CONTRADICTION, CHECKED if checked else CHECKED + CONTRADICTION]
    response = client.post("/api/v1/chat", json=body(
        JACKET + REQUEST, archetype_mode="VPPL_ELEMENTS", as_of=date(2026, 12, 14).isoformat()
    ))
    assert response.status_code == 200
    assert len(worker.calls) == 2
    repair = json.loads(worker.calls[-1][-1]["content"])
    assert repair["cau_hoi"] == JACKET + REQUEST
    assert repair["ban_nhap_can_sua"] == ""
    assert "Kiểm tra dữ kiện gốc theo hai mốc" in repair["yeu_cau_doi_chieu"]
    payload = response.json()
    assert payload["telemetry"]["answer_source"] == ("llm_repaired" if checked else "evidence_only")
    if checked:
        assert payload["answer"] == CHECKED
    assert CONTRADICTION.strip() not in payload["answer"]
