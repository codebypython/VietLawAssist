"""Checks at the V3 boundary for classroom explanations and examples."""
from datetime import date

import pytest

from engine.tests.test_v31_academic_scope import app_parts, candidate
from engine.tests.test_v3_chat import body
from VietLawAssist_Cloud_V2.backend import v3_chat
from VietLawAssist_Cloud_V2.backend.study_deposit import deposit_guidance, deposit_issue
from VietLawAssist_Cloud_V2.backend.study_norm import norm_guidance, norm_issue
from VietLawAssist_Cloud_V2.backend.study_fault import fault_guidance, fault_issue


DEPOSIT = (
    "Giải thích điều 328 BLDS 2015, đặt cọc là gì? Cho ví dụ khi bên nhận đặt cọc "
    "từ chối giao kết hợp đồng và không có thỏa thuận khác."
)
RULE = (
    "Theo khoản 2 Điều 328 BLDS 2015, nếu bên nhận cọc từ chối giao kết hợp đồng "
    "thì phải hoàn tiền cọc và trả thêm một khoản tiền tương đương giá trị cọc, "
    "trừ trường hợp có thỏa thuận khác. "
)
FACTS = (
    "Ví dụ giả định, A đặt cọc 35 triệu đồng cho B. "
    "B từ chối giao kết hợp đồng và không có thỏa thuận khác. "
)
BAD = RULE + FACTS + "B chỉ phải trả lại 35 triệu đồng."
GOOD = RULE + FACTS + (
    "B phải trả lại 35 triệu đồng tiền cọc và trả thêm 35 triệu đồng. Tổng cộng 70 triệu đồng."
)
QUIZ = "Tạo tình huống để mình tự phân biệt vô ý vì quá tự tin và vô ý do cẩu thả trước khi xem đáp án."
NORM = "Hướng dẫn cách gạch dưới cấu trúc QPPL, cho ví dụ ngắn."


@pytest.mark.parametrize("mode", ["GENERAL_THEORY", "FREE_CHAT"])
@pytest.mark.parametrize("q, wrong, guide, review", [
    (DEPOSIT, BAD, deposit_guidance, deposit_issue),
    (QUIZ, "Đáp án là vô ý do cẩu thả vì đã có thiệt hại.", fault_guidance, fault_issue),
    (NORM, "Ví dụ giả định. Chế tài: Cấm đỗ xe trên lối đi bộ.", norm_guidance, norm_issue),
])
def test_teaching_checks_reach_both_generation_and_review(mode, q, wrong, guide, review):
    hint = guide(q)
    assert hint and hint in v3_chat.study_guidance(mode, q, date(2026, 12, 15))
    problem = review(q, wrong)
    assert problem
    assert problem in v3_chat.rubric_issue(mode, wrong, question=q)
    feedback = v3_chat.study_repair_from_evidence(
        mode=mode, question=q, draft=wrong, issue=problem,
        allowed_titles="", sources=[], required=set(),
    )
    assert problem in feedback and wrong not in feedback


def test_study_topics_do_not_replace_specialist_modes():
    hint = v3_chat.study_guidance("VPPL_ELEMENTS", QUIZ, date(2026, 12, 15))
    assert fault_guidance(QUIZ) not in (hint or "")
    assert deposit_issue(DEPOSIT, GOOD) is None
    assert not v3_chat.rubric_issue("FREE_CHAT", GOOD, question=DEPOSIT)


@pytest.mark.parametrize("repaired", [True, False])
def test_default_deposit_wrong_example_never_reaches_the_student(app_parts, monkeypatch, repaired):
    client, _ = app_parts
    worker = client.app.state.llm_client
    calls = []

    async def generate(**kwargs):
        calls.append(kwargs["messages"])
        answer = GOOD if repaired and len(calls) == 2 else BAD
        yield {"type": "delta", "content": answer}
        yield {"type": "finish", "done": True, "finish_reason": "stop"}

    monkeypatch.setattr(worker, "stream_chat", generate)
    request = body(DEPOSIT, archetype_mode="FREE_CHAT", as_of="2026-12-15")
    response = client.post("/api/v1/chat", json=request)
    assert response.status_code == 200
    data = response.json()
    assert len(calls) == 2
    assert BAD not in str(calls[1])
    assert "B chỉ phải" not in data["answer"]
    if repaired:
        assert data["provenance"]["answer_source"] == "llm_repaired"
        assert "70 triệu" in data["answer"]
    else:
        assert data["provenance"]["answer_source"] not in {"llm", "llm_repaired"}
    turns = client.app.state.session_store.get_session_turns(data["session_id"])
    assert "B chỉ phải" not in str(turns)

@pytest.mark.parametrize("label", [
    "Minh họa giả định:", "**Ví dụ giả định**:", "Ví dụ 2:", "### Ví dụ: ", "### Minh họa giả định\n",
])
def test_wrong_cash_flow_is_rejected_with_different_example_headings(label):
    assert deposit_issue(DEPOSIT, BAD.replace("Ví dụ giả định,", label))
    assert not deposit_issue(DEPOSIT, GOOD.replace("Ví dụ giả định,", label))
