"""Check the grounds for an affirmative finding of careless negligence after a mistake."""
from datetime import date
import json

import pytest

from engine.tests.test_v3_chat import body, db, server  # noqa: F401
from VietLawAssist_Cloud_V2.backend.vppl_liability import liability_issue

AS_OF = date(2026, 12, 14)
QUESTION = (
    "Huy đủ năng lực, mang nhầm cái máy tính xách tay giống hệt của Nam vì tưởng là của mình. "
    "Khi phát hiện nhầm, Huy đã trả lại nguyên vẹn."
)
REQUEST = " Có đủ cấu thành tội trộm cắp không?"
DUTY = "Trước khi mang, Huy có nghĩa vụ đối chiếu nhãn tài sản."
CAPACITY = "Khi mang, Huy có thể đọc được tên chủ sở hữu trên nhãn."
FAULT = "Lỗi. Vô ý do cẩu thả."
CHECKED = (
    "Phần 1. Xác định vi phạm pháp luật\n"
    "Huy mang nhầm máy tính xách tay và có năng lực trách nhiệm pháp lý theo đề. "
    "Dữ kiện chưa xác lập lỗi vô ý do cẩu thả.\n"
    "Phần 2. Phân tích cấu thành\n"
    "Khách quan — Sau khi biết nhầm, Huy trả lại tài sản nguyên vẹn. "
    "Chủ quan — Lý trí: khi mang Huy tưởng tài sản là của mình. "
    "Ý chí: không có mục đích chiếm đoạt. Chủ thể là Huy. Khách thể liên quan quyền sở hữu.\n"
    "Phần 3. Xác định loại vi phạm\n"
    "Đối chiếu Điều 173 BLHS 2015, chưa đủ căn cứ kết luận tội trộm cắp."
)


@pytest.mark.parametrize(("extra_fact", "claim"), [
    ("", FAULT + " Huy không thấy trước việc lấy nhầm có thể gây thiệt hại."),
    ("", "5. Lỗi. Vô ý do cẩu thả. Người lấy không thể thấy trước việc lấy nhầm."),
    ("", "Huy có lỗi vô ý do cẩu thả."),
    ("", "**Mặt chủ quan**\n- **Lỗi:** Vô ý do cẩu thả."),
    ("", "Huy đã vô ý do cẩu thả."),
    ("", "Huy có thể kiểm tra nhưng Huy có lỗi vô ý do cẩu thả vì không làm."),
    ("", "Lỗi vô ý do cẩu thả chỉ vì không nhìn lại nhãn."),
    (DUTY, FAULT),
    (CAPACITY, FAULT),
    (DUTY + " Khi mang, Huy không thể đọc được tên trên nhãn.", FAULT),
    (DUTY + " Sau đó, Huy có thể đọc được tên chủ sở hữu trên nhãn.", FAULT),
    (DUTY + " Nếu nhãn không rách thì Huy có thể đọc tên chủ sở hữu.", FAULT),
    ("Huy không có nghĩa vụ đối chiếu nhãn trước khi mang. " + CAPACITY, FAULT),
])
def test_careless_negligence_requires_facts_for_duty_and_capacity(extra_fact, claim):
    issue = liability_issue(f"{QUESTION} {extra_fact}{REQUEST}", claim, (), AS_OF)
    assert issue and "phải và có thể thấy trước" in issue


@pytest.mark.parametrize(("question", "claim"), [
    (QUESTION, "Huy không có lỗi vô ý do cẩu thả theo dữ kiện đã nêu."),
    (QUESTION, "Huy không rơi vào trường hợp có lỗi vô ý do cẩu thả."),
    (QUESTION, "Huy có lỗi vô ý do cẩu thả hay không còn tùy vào tình tiết bổ sung."),
    (QUESTION, "Lỗi vô ý do cẩu thả theo khoản 2 Điều 11 đòi hỏi khả năng thấy trước."),
    (QUESTION, "Không thể kết luận Huy có lỗi vô ý do cẩu thả."),
    (QUESTION, "Chưa đủ dữ kiện xác định Huy có lỗi vô ý do cẩu thả."),
    (QUESTION, "Nếu Huy phải và có thể thấy trước hậu quả thì mới có thể xác định lỗi vô ý do cẩu thả."),
    (QUESTION, "Huy có thể có lỗi vô ý do cẩu thả nếu có nghĩa vụ và khả năng thấy trước hậu quả."),
    (QUESTION, "Lỗi vô ý do cẩu thả có thể được xem xét nếu xác lập thêm các dữ kiện đó."),
    (QUESTION, "Lỗi vô ý do cẩu thả là trường hợp không thấy trước mặc dù phải và có thể thấy trước."),
    (QUESTION, "Lỗi vô ý do cẩu thả chỉ đặt ra khi chủ thể phải và có thể thấy trước hậu quả."),
    (QUESTION, FAULT + " Nhận định đó thiếu căn cứ."),
    (QUESTION, "Ví dụ trong vụ khác, một người có lỗi vô ý do cẩu thả."),
    (QUESTION, "Nam có lỗi vô ý do cẩu thả khi để tài sản ở nơi không phù hợp."),
    ("Nếu " + QUESTION, FAULT),
    (QUESTION.replace("mang nhầm", "định mang nhầm"), FAULT),
    (QUESTION + " " + DUTY + " " + CAPACITY, FAULT),
    (QUESTION + " Huy phải và có thể thấy trước nguy cơ mất dữ liệu nếu mang nhầm.", FAULT),
])
def test_allows_negative_hypothetical_doctrinal_and_supported_claims(question, claim):
    assert liability_issue(question + REQUEST, claim, (), AS_OF) is None


@pytest.mark.parametrize("repaired", [True, False])
def test_chat_reviews_one_retry_for_unsupported_negligence(server, repaired):
    client, worker = server
    unsupported = CHECKED.replace("Dữ kiện chưa xác lập lỗi vô ý do cẩu thả.", FAULT)
    worker.drafts = [unsupported, CHECKED if repaired else unsupported]
    response = client.post("/api/v1/chat", json=body(
        QUESTION + REQUEST, archetype_mode="VPPL_ELEMENTS", as_of=AS_OF.isoformat()
    ))
    assert response.status_code == 200
    assert len(worker.calls) == 2
    feedback = json.loads(worker.calls[-1][-1]["content"])["yeu_cau_doi_chieu"]
    assert "phải và có thể thấy trước" in feedback
    assert "Kiểm tra dữ kiện gốc theo hai mốc" in feedback
    payload = response.json()
    assert payload["telemetry"]["answer_source"] == ("llm_repaired" if repaired else "evidence_only")
    if repaired:
        assert payload["answer"] == CHECKED
    assert FAULT not in payload["answer"]
