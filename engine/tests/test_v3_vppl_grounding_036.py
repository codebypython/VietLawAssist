"""Distinct states of mind and non-automatic damages in the VPPL review path."""

import pytest

from engine.tests.test_v3_chat import body, server  # noqa: F401
from engine.tests.test_v3_vppl_033 import CONTRACT, EMPLOYER, WORK
from engine.tests.test_v3_vppl_liability import AS_OF, db  # noqa: F401
from VietLawAssist_Cloud_V2.backend.vppl_liability import liability_issue


PREVENTION = (
    "Một kỹ thuật viên tháo tấm che trong lúc bảo dưỡng. "
    "Người này biết khách có thể vấp ngã nhưng tin vạch sơn đủ ngăn. "
    "Khách không thấy vạch và bị ngã. Phân tích cấu thành."
)
DELIBERATE = (
    "Hợp đồng gia công quy định hạn trả thiết bị. "
    "Dù biết đã đến hạn, bên nhận giữ lại máy để chờ bên kia trả thêm tiền. "
    "Họ giao trả nguyên trạng ba ngày sau. Phân tích vi phạm."
)


@pytest.mark.parametrize("answer", [
    "Lý trí: Có thể thấy trước việc khách bị ngã. Ý chí: Kỹ thuật viên chấp nhận hậu quả có thể xảy ra.",
    "Kỹ thuật viên thấy trước rủi ro. Người này mong muốn hậu quả xảy ra.",
    "Lỗi vô ý vì quá tự tin. Lý trí: Người này thực tế không thấy trước hậu quả có thể xảy ra.",
    "Kỹ thuật viên có lỗi vô ý do quá tự tin vì chấp nhận để mặc hậu quả gây thương tích.",
    "Không mong muốn hậu quả, nhưng kỹ thuật viên chấp nhận hậu quả có thể xảy ra.",
])
def test_prevention_belief_conflicts_with_foreseen_harm_accepted_or_desired(answer):
    issue = liability_issue(PREVENTION, answer, (), AS_OF)
    assert issue and "quá tự tin" in issue


@pytest.mark.parametrize("answer", [
    "Lỗi vô ý vì quá tự tin. Lý trí: Đã thấy trước nguy cơ. Ý chí: Tin sẽ ngăn được hậu quả.",
    "Kỹ thuật viên không mong muốn hậu quả và không chấp nhận hậu quả xảy ra.",
    "Kỹ thuật viên mong muốn hoàn thành bảo dưỡng sớm, đồng thời tin tiệm có thể ngăn hậu quả.",
    "Không thể kết luận kỹ thuật viên chấp nhận hậu quả có thể xảy ra.",
    "Giả sử có căn cứ cho thấy kỹ thuật viên để mặc hậu quả thì mới xem xét lỗi cố ý gián tiếp.",
    "Người này biết khách có thể ngã, nhưng không thấy trước mức độ chính xác của thương tích.",
    "Lý trí: Có thể thấy trước rủi ro. Ý chí: Mong muốn hoàn thành việc đã giao.",
    "Bác nhận định kỹ thuật viên chấp nhận hậu quả có thể xảy ra.",
    "Nhận định kỹ thuật viên mong muốn hậu quả xảy ra là sai.",
])
def test_prevention_allows_negations_other_intentions_and_counterfactuals(answer):
    assert liability_issue(PREVENTION, answer, (), AS_OF) is None


@pytest.mark.parametrize("answer", [
    "Bên nhận có lỗi vô ý vì quá tự tin trong việc giao trễ.",
    "Mặt chủ quan: Người giữ có lỗi vô ý do cẩu thả khi không trả đúng hạn.",
    "Ý chí: Người giữ mong muốn hậu quả (bên thuê bị mất doanh thu) xảy ra.",
    "Bên giữ không mong muốn hậu quả, nhưng chấp nhận hậu quả bên thuê mất thu nhập.",
])
def test_deliberate_omission_differs_from_fault_toward_later_harm(answer):
    issue = liability_issue(DELIBERATE, answer, (), AS_OF)
    assert issue and "nghĩa vụ" in issue


@pytest.mark.parametrize("question,answer", [
    (DELIBERATE, "Có lỗi cố ý đối với việc giữ thiết bị quá hạn để đòi thêm tiền. "
                 "Chưa đủ dữ kiện kết luận bên giữ mong muốn bên kia mất doanh thu."),
    (DELIBERATE, "Có lỗi cố ý đối với việc giữ thiết bị quá hạn. "
                 "Đối với việc thiết bị hỏng về sau, nếu người giữ thực tế thấy trước nguy cơ "
                 "nhưng tin có thể ngăn, mới xem xét lỗi vô ý vì quá tự tin đối với việc hỏng máy."),
    (DELIBERATE, "Đối với hậu quả mất doanh thu, chưa thể kết luận lỗi vô ý vì quá tự tin."),
    (DELIBERATE + " Bên nhận còn tuyên bố mong muốn bên thuê mất doanh thu để phải đóng cửa.",
     "Ý chí: Bên nhận mong muốn hậu quả bên thuê mất doanh thu."),
    (DELIBERATE.replace("giữ lại máy để chờ bên kia trả thêm tiền", "quên trả máy"),
     "Người giữ có lỗi vô ý do cẩu thả khi không trả đúng hạn."),
    ("Người mua nhận biết có thể làm rơi hàng nhưng tin bao bì đủ bảo vệ. Hai người cùng bốc hàng. "
     "Người thứ hai thấy trước nguy cơ và để mặc hậu quả.",
     "Người thứ hai chấp nhận hậu quả xảy ra."),
])
def test_scoped_fault_preserves_separate_facts_and_faults(question, answer):
    assert liability_issue(question, answer, (), AS_OF) is None


@pytest.mark.parametrize("answer", [
    "Có thể tự động ấn định bồi thường nếu có thiệt hại thực tế.",
    "Chỉ cần vi phạm nghĩa vụ là đương nhiên phải bồi thường.",
    "Bên giữ phải tự động bồi thường thiệt hại theo Điều 360 BLDS 2015.",
    "Theo Điều 360 BLDS 2015, mức bồi thường được tự động ấn định.",
])
def test_contractual_damages_require_more_than_breach_or_loss_alone(answer):
    issue = liability_issue(DELIBERATE, answer, (CONTRACT,), AS_OF)
    assert issue and "Điều 360" in issue and "nhân quả" in issue


@pytest.mark.parametrize("question,answer,evidence", [
    (DELIBERATE, "Không thể tự động ấn định bồi thường nếu chỉ có việc trả trễ.", (CONTRACT,)),
    (DELIBERATE, "Không được tự động ấn định mức bồi thường theo Điều 360 BLDS 2015.", (CONTRACT,)),
    (DELIBERATE, "Nếu chứng minh chi phí thuê máy phát sinh từ việc trả trễ, bên giữ phải bồi thường theo Điều 360.", (CONTRACT,)),
    (DELIBERATE, "Bên giữ phải thực hiện nghĩa vụ bồi thường thiệt hại theo điều kiện luật định.", (CONTRACT,)),
    (DELIBERATE, "Có thể tự động ấn định bồi thường.", ()),
    (DELIBERATE, "Nếu hai bên đã có thỏa thuận khác về bồi thường, xem nội dung thỏa thuận.", (CONTRACT,)),
    (DELIBERATE, "Có thể tự động ấn định bồi thường không?", (CONTRACT,)),
    (DELIBERATE + " Hai bên thỏa thuận trước mức bồi thường 500.000 đồng cho mỗi ngày chậm.",
     "Mức bồi thường đã ấn định theo thỏa thuận.", (CONTRACT,)),
    (DELIBERATE, "Bác nhận định có thể tự động ấn định bồi thường.", (CONTRACT,)),
])
def test_automatic_damages_control_preserves_scope(question, answer, evidence):
    assert liability_issue(question, answer, evidence, AS_OF) is None


def test_api_repair_does_not_publish_contradictory_fault(server):
    client, worker = server
    common = (
        "**Phần 1. Xác định vi phạm pháp luật**\n"
        "Kỹ thuật viên tháo tấm che và khách bị ngã. Chủ thể có năng lực trách nhiệm pháp lý. "
        "Hành vi xâm phạm sức khỏe trong quan hệ dân sự.\n"
        "**Phần 2. Phân tích cấu thành**\n"
        "Mặt khách quan. Tháo tấm che ở khu bảo dưỡng, khách vấp ngã. "
        "Mặt chủ quan. Lỗi vô ý vì quá tự tin. Lý trí. Biết nguy cơ ngã. "
    )
    ending = (
        " Chủ thể là kỹ thuật viên. Khách thể là sức khỏe của khách.\n"
        "**Phần 3. Xác định loại vi phạm**\nVi phạm dân sự. "
        "Xác định trách nhiệm trên cơ sở hành vi, thiệt hại và quan hệ nhân quả."
    )
    bad = common + "Ý chí. Kỹ thuật viên chấp nhận hậu quả có thể xảy ra." + ending
    good = common + "Ý chí. Kỹ thuật viên tin vạch sơn sẽ ngăn hậu quả." + ending
    worker.drafts = [bad, good]
    response = client.post(
        "/api/v1/chat",
        json=body(PREVENTION, archetype_mode="VPPL_ELEMENTS", as_of=AS_OF.isoformat()),
    )
    assert response.status_code == 200
    assert len(worker.calls) == 2
    assert response.json()["telemetry"]["answer_source"] == "llm_repaired"
    assert response.json()["answer"] == good
    assert "Tách ý định thực hiện thao tác" in worker.calls[-1][-1]["content"]

@pytest.mark.parametrize("answer", [
    "Nhân viên phải chịu trách nhiệm bồi thường thiệt hại cho khách.",
    "Nhân viên phải chịu trách nhiệm trực tiếp bồi thường thiệt hại cho khách.",
    "Nhân viên phải trực tiếp chịu trách nhiệm bồi thường thiệt hại cho khách.",
    "Nhân viên phải trực tiếp bồi thường thiệt hại cho khách.",
])
def test_worker_payment_word_order_retains_employer_rule(answer):
    issue = liability_issue(WORK, answer, (EMPLOYER,), AS_OF)
    assert issue and "Điều 600" in issue


@pytest.mark.parametrize("answer", [
    "Nhân viên không phải chịu trách nhiệm bồi thường thiệt hại cho khách.",
    "Nhân viên không phải chịu trách nhiệm trực tiếp bồi thường thiệt hại cho khách.",
    "Nhân viên không phải trực tiếp chịu trách nhiệm bồi thường thiệt hại cho khách.",
    "Theo Điều 600 BLDS 2015, nếu nhân viên làm việc riêng thì có thể phải chịu trách nhiệm bồi thường.",
    "Nhân viên phải hoàn trả khoản tiền cho người sử dụng lao động theo quy định.",
    "Công ty phải bồi thường thiệt hại do nhân viên gây ra khi thực hiện công việc được giao.",
])
def test_worker_rule_preserves_negation_conditions_and_reimbursement(answer):
    assert liability_issue(WORK, answer, (EMPLOYER,), AS_OF) is None
