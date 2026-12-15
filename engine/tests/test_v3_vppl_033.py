"""Guard concrete VPPL claims against the facts of the exercise."""

import pytest

from engine.tests.test_v3_vppl_liability import AS_OF, DISCIPLINE, TORT
from VietLawAssist_Cloud_V2.backend.fault_review import fault_teaching_issue
from VietLawAssist_Cloud_V2.backend.vppl_liability import liability_issue

FULL_DISCIPLINE = DISCIPLINE.model_copy(update={
    "content": DISCIPLINE.content
    + "\n4. Người lao động tự ý bỏ việc 05 ngày cộng dồn trong thời hạn 30 ngày hoặc "
    "20 ngày cộng dồn trong thời hạn 365 ngày tính từ ngày đầu tiên tự ý bỏ việc "
    "mà không có lý do chính đáng."
})
FULL_TORT = TORT.model_copy(update={
    "content": TORT.content
    + "\n2. Người gây thiệt hại không phải chịu trách nhiệm bồi thường thiệt hại trong "
    "trường hợp thiệt hại phát sinh là do sự kiện bất khả kháng hoặc hoàn toàn do lỗi "
    "của bên bị thiệt hại, trừ trường hợp có thỏa thuận khác hoặc luật có quy định khác."
})
CONTRACT = TORT.model_copy(update={
    "doc_id": "BLDS2015_D360", "article_number": 360,
    "content": "Trường hợp có thiệt hại do vi phạm nghĩa vụ gây ra thì bên có nghĩa vụ "
    "phải bồi thường toàn bộ thiệt hại, trừ trường hợp có thỏa thuận khác hoặc luật có quy định khác."
})
VISITOR = (
    "Một nhân viên biết việc dỡ thanh chắn có thể khiến người đi bộ ngã. "
    "Một người đi bộ không nhìn thấy cảnh báo và bị thương. Đề loại trừ mọi căn cứ miễn trách nhiệm."
)
SHIFT = (
    "Nhân viên biết lịch trực nhưng tự ý bỏ một ca, không có lý do chính đáng. "
    "Nội quy hợp lệ quy định việc xử lý hành vi bỏ ca."
)
FORGOT = (
    "Hùng đã được hướng dẫn kiểm tra móc an toàn và có thể nhận biết nguy cơ, "
    "nhưng quên khóa móc. Hàng rơi vỡ."
)
CONSIGNMENT = (
    "Bên nhận giữ giao lại máy muộn hơn thời hạn trong hợp đồng. "
    "Chưa xác định có thiệt hại hay không. Phân tích việc vi phạm nghĩa vụ."
)


@pytest.mark.parametrize("answer", [
    "**Dấu hiệu miễn trừ**: Thiệt hại phát sinh do lỗi của bên bị thiệt hại (người đi bộ không thấy biển).",
    "Người gây thiệt hại được miễn trách nhiệm vì tai nạn hoàn toàn do lỗi của người bị hại.",
])
def test_excluded_exoneration_cannot_be_applied(answer):
    assert "miễn" in liability_issue(VISITOR, answer, (FULL_TORT,), AS_OF)


@pytest.mark.parametrize("answer", [
    "Theo khoản 2 Điều 584 BLDS 2015, nếu thiệt hại hoàn toàn do lỗi của bên bị thiệt hại "
    "thì có thể miễn trách nhiệm. Đề đã loại trừ trường hợp này.",
    "Không có căn cứ miễn trừ. Người đi bộ không nhìn thấy biển cảnh báo.",
    "Việc người đi bộ không nhìn thấy cảnh báo không đủ để kết luận lỗi của họ.",
])
def test_victim_exoneration_accepts_hypothetical_and_denial(answer):
    assert liability_issue(VISITOR, answer, (FULL_TORT,), AS_OF) is None


@pytest.mark.parametrize("answer", [
    "Người lao động sẽ bị xử lý kỷ luật sa thải theo Điều 125 BLLĐ 2019.",
    "Kết luận: Người lao động phải bị sa thải.",
    "Sa thải do tự ý nghỉ việc theo khoản 4 Điều 125 Bộ luật Lao động năm 2019.",
])
def test_isolated_shift_does_not_meet_dismissal_threshold(answer):
    assert "05 ngày" in liability_issue(SHIFT, answer, (FULL_DISCIPLINE,), AS_OF)


@pytest.mark.parametrize("question,answer", [
    (SHIFT, "Chưa đủ căn cứ sa thải theo khoản 4 Điều 125 BLLĐ 2019."),
    (SHIFT, "Nếu đủ 05 ngày cộng dồn trong 30 ngày thì mới xem xét sa thải."),
    (SHIFT, "Không thể kết luận người lao động sẽ bị sa thải."),
    (SHIFT, "Điều 125 BLLĐ 2019 quy định các trường hợp áp dụng sa thải."),
    (SHIFT + " Trước đó, người này tái phạm trong thời gian chưa xóa kỷ luật.",
     "Người lao động sẽ bị sa thải."),
    (SHIFT.replace("một ca", "năm ngày trong tháng"), "Người lao động sẽ bị sa thải."),
])
def test_shift_guard_respects_negation_and_other_circumstances(question, answer):
    assert liability_issue(question, answer, (FULL_DISCIPLINE,), AS_OF) is None


@pytest.mark.parametrize("answer", [
    "Lỗi vô ý vì quá tự tin. Lý trí: Hùng đã thấy trước hậu quả có thể xảy ra. "
    "Ý chí: Hùng tin hậu quả sẽ không xảy ra.",
    "Đây là lỗi cố ý gián tiếp. Hùng biết hậu quả và để mặc cho xảy ra.",
])
def test_capability_alone_does_not_establish_a_specific_state_of_mind(answer):
    assert "thấy trước" in liability_issue(FORGOT, answer, (), AS_OF)


@pytest.mark.parametrize("answer", [
    "Lý trí: Hùng có thể thấy trước hậu quả. Ý chí: Hùng quên khóa, không có dữ kiện cho thấy đã dự liệu việc hàng rơi.",
    "Vô ý do cẩu thả có thể phù hợp nếu xác định Hùng thực tế chưa lường trước hậu quả.",
    "Nếu Hùng đã thấy trước hậu quả mà tin sẽ ngăn được, mới xem xét lỗi vô ý vì quá tự tin.",
    "Đề chưa đủ căn cứ để kết luận đây là lỗi vô ý vì quá tự tin.",
])
def test_fault_guard_preserves_the_distinction_and_conditional_analysis(answer):
    assert liability_issue(FORGOT, answer, (), AS_OF) is None


@pytest.mark.parametrize("answer", [
    "Bên nhận giữ phải bồi thường thiệt hại theo Điều 360 BLDS 2015.",
    "Căn cứ Điều 360 Bộ luật Dân sự năm 2015, bên có nghĩa vụ phải bồi thường toàn bộ thiệt hại.",
])
def test_breach_alone_does_not_establish_damages(answer):
    assert "nhân quả" in liability_issue(CONSIGNMENT, answer, (CONTRACT,), AS_OF)


def test_leaving_damages_conditional_respects_unresolved_facts():
    answer = "Theo Điều 360 BLDS 2015, chỉ bồi thường nếu có thiệt hại do vi phạm nghĩa vụ gây ra."
    assert liability_issue(CONSIGNMENT, answer, (CONTRACT,), AS_OF) is None


def test_known_damages_allow_an_applicable_contractual_claim():
    question = CONSIGNMENT.replace(
        "Chưa xác định có thiệt hại hay không", "Vì giao máy chậm, bên gửi phát sinh tiền thuê máy thay thế"
    )
    answer = "Bên nhận giữ phải bồi thường thiệt hại theo Điều 360 BLDS 2015."
    assert liability_issue(question, answer, (CONTRACT,), AS_OF) is None


TEACHING = "Giúp mình phân biệt vô ý do cẩu thả và vô ý vì quá tự tin bằng hai ví dụ."
FAULT_HEADING = "1. **Lỗi vô ý vì cẩu thả:**\n"
LONG_TEACHING_FORESIGHT = (
    "- **Lý trí:** Hải thấy trước rằng hành vi của mình (không khóa van sau khi bảo dưỡng "
    "và không kiểm tra lại bộ điều áp ở khu vực cấp khí) có thể gây hậu quả nguy hiểm."
)


@pytest.mark.parametrize("answer", [
    FAULT_HEADING + LONG_TEACHING_FORESIGHT,
    FAULT_HEADING + "- Lý trí: A thấy trước rằng việc tiếp tục vận hành thiết bị kiểm tra "
    "đã xuống cấp ở khu vực thi công có thể gây hậu quả cháy nổ.",
])
def test_teaching_heading_keeps_foresight_across_details(answer):
    assert "hai tình huống" in fault_teaching_issue(TEACHING, answer, (), AS_OF)


@pytest.mark.parametrize("answer", [
    FAULT_HEADING + LONG_TEACHING_FORESIGHT.replace("Hải thấy trước", "Hải không thấy trước"),
    FAULT_HEADING + LONG_TEACHING_FORESIGHT.replace("Hải thấy trước", "Hải phải và có thể thấy trước"),
    FAULT_HEADING.replace("cẩu thả", "quá tự tin") + LONG_TEACHING_FORESIGHT,
    FAULT_HEADING + "- Hải đã thấy trước ngày thay ca trên lịch. "
    "Người khác đã phát hiện việc rò khí sẽ gây hậu quả.",
])
def test_teaching_review_preserves_negation_duty_and_different_subjects(answer):
    assert fault_teaching_issue(TEACHING, answer, (), AS_OF) is None


EMPLOYER = TORT.model_copy(update={
    "doc_id": "BLDS2015_D600", "article_number": 600,
    "content": "Cá nhân, pháp nhân phải bồi thường thiệt hại do người làm công, người học nghề "
    "gây ra trong khi thực hiện công việc được giao và có quyền yêu cầu người làm công, người học "
    "nghề có lỗi trong việc gây thiệt hại phải hoàn trả một khoản tiền theo quy định của pháp luật."
})
WORK = (
    "Hòa là nhân viên bảo dưỡng. Trong khi thực hiện công việc được doanh nghiệp giao, "
    "Hòa làm đổ dụng cụ vào khách và gây thương tích."
)


@pytest.mark.parametrize("answer", [
    "Nhân viên bảo dưỡng phải trực tiếp bồi thường thiệt hại cho khách.",
    "Theo Điều 584 BLDS 2015, nhân viên phải bồi thường thiệt hại cho khách.",
])
def test_employers_liability_is_distinct_from_employees_reimbursement(answer):
    assert "Điều 600" in liability_issue(WORK, answer, (FULL_TORT, EMPLOYER), AS_OF)


@pytest.mark.parametrize("question,answer", [
    (WORK, "Doanh nghiệp phải bồi thường thiệt hại cho khách theo Điều 600 BLDS 2015. "
     "Nếu nhân viên có lỗi, doanh nghiệp có quyền yêu cầu hoàn trả khoản tiền theo quy định."),
    (WORK, "Nhân viên phải hoàn trả khoản tiền theo quy định cho doanh nghiệp."),
    ("Nhân viên làm việc riêng ngoài giờ làm và làm hỏng xe của người khác.",
     "Nhân viên phải bồi thường thiệt hại cho chủ xe."),
])
def test_employment_guard_preserves_internal_payment_and_private_acts(question, answer):
    assert liability_issue(question, answer, (FULL_TORT, EMPLOYER), AS_OF) is None


@pytest.mark.parametrize("source", [
    FULL_DISCIPLINE.model_copy(update={"is_active": False}),
    FULL_DISCIPLINE.model_copy(update={"verification_status": "curated_unverified"}),
    DISCIPLINE,
])
def test_dismissal_requires_the_verified_threshold_text(source):
    assert liability_issue(SHIFT, "Người lao động sẽ bị sa thải.", (source,), AS_OF) is None


def test_exemption_question_does_not_supply_an_exclusion():
    question = "Khách hàng bị ngã. Có đúng là không có căn cứ miễn trách nhiệm?"
    answer = "Người gây thiệt hại được miễn trách nhiệm vì tai nạn hoàn toàn do lỗi của người bị hại."
    assert liability_issue(question, answer, (FULL_TORT,), AS_OF) is None


def test_dismissal_check_distinguishes_the_employers_past_act_from_a_legal_conclusion():
    question = SHIFT + " Công ty đã áp dụng hình thức sa thải với nhân viên."
    answer = "Công ty đã áp dụng hình thức sa thải với nhân viên. " \
        "Tuy nhiên, một ca vắng mặt chưa đủ căn cứ kỷ luật sa thải theo khoản 4 Điều 125 BLLĐ 2019."
    assert liability_issue(question, answer, (FULL_DISCIPLINE,), AS_OF) is None


def test_employer_check_preserves_an_explicit_denial_of_employee_payment():
    answer = "Nhân viên không có nghĩa vụ trực tiếp bồi thường thiệt hại cho khách theo Điều 600 BLDS 2015."
    assert liability_issue(WORK, answer, (EMPLOYER,), AS_OF) is None


def test_contract_check_preserves_divisible_losses():
    question = "Giao máy trễ làm bên mua mất tiền thuê máy, nhưng không có thiệt hại về năng suất."
    answer = "Bên bán phải bồi thường thiệt hại theo Điều 360 BLDS 2015."
    assert liability_issue(question + " Hợp đồng đã đến hạn.", answer, (CONTRACT,), AS_OF) is None
