"""Review affirmative fault and preserve the facts of a mistaken taking."""
from datetime import date
import json

import pytest

from VietLawAssist_Cloud_V2.backend.vppl_liability import liability_issue
from engine.tests.test_v3_chat import body, db, server  # noqa: F401

AS_OF = date(2026, 12, 14)
SCENARIO = (
    "Trí đủ năng lực, lấy nhầm chiếc vali giống hệt của Đức vì tưởng là của mình. "
    "Khi biết nhầm, Trí đã trả lại nguyên vẹn."
)
REQUEST = " Từ các dữ kiện này có đủ cấu thành tội trộm cắp không?"
OVERCONFIDENT = "5. Dấu hiệu lỗi — Vô ý vì quá tự tin."
FULL = (
    "Phần 1. Xác định vi phạm pháp luật\n"
    "Trí lấy nhầm chiếc vali và có năng lực trách nhiệm theo đề.\n"
    "Phần 2. Phân tích cấu thành\n"
    "Mặt khách quan: sau khi biết nhầm, Trí đã trả lại nguyên vẹn. "
    "Mặt chủ quan: Lý trí. Trí tưởng chiếc vali là của mình khi lấy. "
    "Ý chí: dữ kiện chưa xác lập ý định chiếm đoạt. "
    "Chủ thể là Trí. Khách thể liên quan quyền sở hữu tài sản.\n"
    "Phần 3. Xác định loại vi phạm\n"
    "Đối chiếu Điều 173 BLHS 2015, chưa đủ căn cứ kết luận tội trộm cắp."
)


@pytest.mark.parametrize("answer", [
    OVERCONFIDENT,
    "Trí có lỗi vô ý do quá tự tin vì cứ lấy vali đi.",
    "Trí thuộc dạng lỗi vô ý vì quá tự tin.",
    "Lỗi được xác định là vô ý vì quá tự tin.",
])
def test_case_specific_assertion_requires_foresight_and_prevention(answer):
    issue = liability_issue(SCENARIO + REQUEST, answer, (), AS_OF)
    assert issue and "đã thấy trước" in issue and "tin hậu quả" in issue


@pytest.mark.parametrize("detail", [
    "Trước khi lấy, Trí đã thấy trước nguy cơ làm vali hỏng.",
    "Khi lấy, Trí tin có thể ngăn hậu quả.",
    "Trước khi lấy, Trí đã thấy trước nguy cơ làm vali hỏng. Sau đó Trí tin có thể ngăn hậu quả.",
    "Trước khi lấy, Trí đã thấy trước nguy cơ làm vali hỏng. Đức tin có thể ngăn hậu quả.",
    "Trước khi lấy, Trí không thấy trước nguy cơ làm vali hỏng nhưng tin có thể ngăn hậu quả.",
    "Trước khi lấy, Trí đã thấy trước nguy cơ làm vali hỏng nhưng không tin có thể ngăn hậu quả.",
])
def test_single_or_later_fact_does_not_support_overconfidence(detail):
    issue = liability_issue(SCENARIO + " " + detail + REQUEST, OVERCONFIDENT, (), AS_OF)
    assert issue and "đã thấy trước" in issue


def test_initial_belief_and_subsequent_discovery_are_kept_separate():
    answer = FULL.replace("Trí tưởng chiếc vali là của mình khi lấy.",
                          "Trí biết chiếc vali không phải của mình.")
    issue = liability_issue(SCENARIO + REQUEST, answer, (), AS_OF)
    assert issue and "tại thời điểm lấy" in issue


@pytest.mark.parametrize(("content", "warning"), [
    ("Trí cầm chiếc vali.", "đã trả nguyên trạng"),
    ("Trí đã trả lại nguyên vẹn.", "mốc nhận ra nhầm"),
    ("Trí biết nhầm trước khi lấy và đã trả lại nguyên vẹn.", "mốc nhận ra nhầm"),
    ("Sau khi biết nhầm, Trí dự định trả lại nguyên vẹn.", "đã trả nguyên trạng"),
    ("Sau khi biết nhầm, Đức đã trả lại nguyên vẹn.", "đã trả nguyên trạng"),
    ("Sau khi biết nhầm, Trí đã trả chiếc móc nguyên vẹn.", "đã trả nguyên trạng"),
    ("Nếu biết nhầm, Trí sẽ trả lại nguyên vẹn.", "đã trả nguyên trạng"),
])
def test_full_analysis_requires_explicit_established_timeline(content, warning):
    answer = FULL.replace("sau khi biết nhầm, Trí đã trả lại nguyên vẹn.", content)
    issue = liability_issue(SCENARIO + REQUEST, answer, (), AS_OF)
    assert issue and warning in issue


@pytest.mark.parametrize("answer", [
    "Nếu Trí đã thấy trước nguy cơ và tin rằng có thể ngăn ngừa thì cần cân nhắc lỗi vô ý vì quá tự tin.",
    "Trí có lỗi vô ý vì quá tự tin nếu đã thấy trước nguy cơ và tin có thể ngăn ngừa.",
    "Vô ý vì quá tự tin là trường hợp thấy trước hậu quả và tin rằng có thể ngăn được.",
    "Vô ý vì quá tự tin đòi hỏi chủ thể thấy trước hậu quả và tin có thể ngăn ngừa.",
    "Trí không có lỗi vô ý vì quá tự tin.",
    "Chưa đủ căn cứ để kết luận Trí có lỗi vô ý vì quá tự tin.",
    "Ví dụ trong vụ khác, chủ thể có lỗi vô ý vì quá tự tin.",
    "Đức có lỗi vô ý vì quá tự tin khi kệ vali sát mép kệ.",
    FULL,
    FULL.replace("đã trả lại nguyên vẹn", "đã hoàn trả chiếc vali cho Đức nguyên trạng"),
    FULL.replace("đã trả lại nguyên vẹn", "đưa lại chiếc vali cho Đức, nguyên vẹn"),
    FULL.replace("Lý trí. Trí tưởng chiếc vali là của mình khi lấy.",
                 "Lý trí. Lúc lấy, Trí tưởng là của mình. Sau đó Trí biết chiếc vali không phải của mình."),
])
def test_limited_conditional_or_supported_timeline(answer):
    assert liability_issue(SCENARIO + REQUEST, answer, (), AS_OF) is None


@pytest.mark.parametrize("detail", [
    "Khi lấy, Trí đã thấy trước nguy cơ hỏng vali và tin mình có thể ngăn hậu quả.",
    "Trước khi lấy, Trí đã thấy trước nguy cơ hỏng vali. Khi lấy, Trí tin mình có thể ngăn hậu quả.",
])
def test_overconfidence_can_be_evaluated_with_explicit_facts(detail):
    assert liability_issue(SCENARIO + " " + detail + REQUEST, OVERCONFIDENT, (), AS_OF) is None


def test_complete_analysis_requires_actual_belief_even_without_numbered_headings():
    answer = "\n".join(line for line in FULL.splitlines() if not line.startswith("Phần"))
    answer = answer.replace("Trí tưởng chiếc vali là của mình khi lấy.", "Trí tự tay lấy chiếc vali.")
    issue = liability_issue(SCENARIO + REQUEST, answer, (), AS_OF)
    assert issue and "tưởng tài sản là của mình tại thời điểm lấy" in issue


def test_unstated_return_and_discovery_are_not_required():
    question = SCENARIO.split(". Khi")[0] + "."
    answer = FULL.replace("sau khi biết nhầm, Trí đã trả lại nguyên vẹn.", "Trí lấy nhầm tài sản.")
    assert liability_issue(question + REQUEST, answer, (), AS_OF) is None


@pytest.mark.parametrize("good_retry", [True, False])
def test_chat_audits_overconfidence_and_timeline_in_repair(server, good_retry):
    client, worker = server
    deficient = FULL.replace("sau khi biết nhầm, Trí đã trả lại nguyên vẹn.", "Trí cầm chiếc vali.")
    deficient += "\n" + OVERCONFIDENT
    checked = FULL.replace("Mặt khách quan:", "Khách quan —").replace(
        "Mặt chủ quan: Lý trí.", "Chủ quan — Lý trí:"
    )
    worker.drafts = [deficient, checked if good_retry else deficient]
    response = client.post("/api/v1/chat", json=body(
        SCENARIO + REQUEST, archetype_mode="VPPL_ELEMENTS", as_of=AS_OF.isoformat()
    ))
    assert response.status_code == 200
    assert len(worker.calls) == 2
    feedback = json.loads(worker.calls[-1][-1]["content"])["yeu_cau_doi_chieu"]
    assert "đã thấy trước" in feedback and "mốc nhận ra nhầm" in feedback
    assert "trả lời trực tiếp" in feedback
    telemetry = response.json()["telemetry"]
    assert telemetry["answer_source"] == (
        "llm_repaired" if good_retry else "evidence_only"
    ), telemetry
