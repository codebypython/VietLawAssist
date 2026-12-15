"""Replay the missed VPPL decision and counterexamples for its three independent issues."""

import pytest

from engine.tests.test_v3_chat import body, server  # noqa: F401
from engine.tests.test_v3_vppl_033 import CONTRACT
from engine.tests.test_v3_vppl_liability import AS_OF, db  # noqa: F401
from VietLawAssist_Cloud_V2.backend.vppl_liability import liability_issue


CASE = (
    "Hợp đồng mua bán vật tư có hiệu lực và đã đến hạn. Bên bán đủ năng lực, giữ lại hàng "
    "để đợi giá tăng dù biết bên mua cần đúng ngày. Bên mua thuê vật tư thay thế và có "
    "chứng từ. Phân tích cấu thành và loại vi phạm."
)
UNRELATED_CASE = (
    "Hợp đồng gia công quy định hạn trả thiết bị. Dù biết đã đến hạn, bên nhận giữ lại máy "
    "để chờ bên kia trả thêm tiền. Bên giao phải mua máy thay thế và có chứng từ. Phân tích cấu thành."
)
BLANK = "Mặt chủ quan. Lý trí. Biết lịch giao hàng. Ý chí. Vẫn giữ hàng để chờ tăng giá."
FAULT = (
    "Mặt chủ quan. Lý trí. Biết lịch giao hàng. Ý chí. Bên bán cố ý giữ hàng quá hạn "
    "để chờ tăng giá. Chưa có dữ kiện về việc chấp nhận chi phí thuê."
)


@pytest.mark.parametrize("answer", [
    BLANK,
    BLANK + " Cố ý là một hình thức lỗi theo Điều 364.",
    BLANK + " Nếu có lỗi cố ý thì áp dụng Điều 364.",
    BLANK + " Không thể kết luận bên bán có chủ ý vi phạm thời hạn.",
    BLANK + " Xem xét lỗi cố ý của bên mua khi thuê hàng.",
    BLANK + " Lỗi cố ý gián tiếp đối với thiệt hại khác.",
])
def test_explicit_choice_cannot_be_replaced_by_reciting_the_facts(answer):
    assert "ý chí đối với việc vi phạm nghĩa vụ" in liability_issue(CASE, answer, (CONTRACT,), AS_OF)


@pytest.mark.parametrize("question,answer", [
    (CASE, FAULT),
    (CASE, BLANK + " Có lỗi cố ý đối với việc không giao đúng hạn."),
    (CASE, BLANK + " Có chủ ý vi phạm nghĩa vụ giao đúng hạn."),
    (CASE, BLANK + " Hình thức lỗi: Cố ý."),
    (CASE, BLANK + " Bên bán cố ý, thể hiện qua việc giữ hàng dù biết đã đến hạn."),
    (CASE.replace("giữ lại hàng để đợi giá tăng", "quên giao hàng"), BLANK),
    (CASE + " Có hai người cùng quyết định, yêu cầu phân tích từng người.", BLANK),
    (CASE, "Có thể kết luận vi phạm dân sự. Cần đối chiếu Điều 351 BLDS."),
])
def test_preserves_supported_fault_uncertain_facts_and_other_issues(question, answer):
    assert liability_issue(question, answer, (CONTRACT,), AS_OF) is None


@pytest.mark.parametrize("question, assertion", [
    (CASE, "Việc giữ lại hàng là nguyên nhân trực tiếp, tất yếu dẫn đến việc thuê vật tư thay thế."),
    (CASE, "Quan hệ nhân quả giữa vi phạm và chi phí thuê là tất yếu."),
    (CASE, "Chứng từ chưa giải thích nguyên nhân, nhưng chi phí thuê chắc chắn do giao hàng trễ."),
    (UNRELATED_CASE, "Việc trả chậm đương nhiên làm phát sinh chi phí mua máy thay thế."),
])
def test_contract_cost_is_not_automatically_attributable(question, assertion):
    reason = liability_issue(question, assertion, (CONTRACT,), AS_OF)
    assert reason and "chứng từ" in reason and "Điều 360" in reason


@pytest.mark.parametrize("question,assertion,evidence", [
    (CASE, "Chứng từ xác lập việc thuê. Cần chứng minh chi phí thuê do việc giao hàng quá hạn gây ra.", (CONTRACT,)),
    (CASE, "Việc giao chậm không phải nguyên nhân tất yếu dẫn đến phí thuê.", (CONTRACT,)),
    (CASE, "Chưa thể kết luận việc giữ lại hàng là nguyên nhân tất yếu dẫn đến chi phí thuê.", (CONTRACT,)),
    (CASE, "Nếu chứng minh được giao trễ tất yếu dẫn đến chi phí thuê, có thể áp dụng Điều 360.", (CONTRACT,)),
    (CASE, "Nói rằng giao chậm tất yếu dẫn đến phí thuê là sai.", (CONTRACT,)),
    (CASE, "Việc giao chậm tất yếu dẫn đến chi phí thuê.", ()),
    (CASE, "Việc giao chậm tất yếu dẫn đến chi phí thuê.", (CONTRACT.model_copy(update={"is_active": False}),)),
    (CASE + " Giám định xác nhận chi phí thuê phát sinh hoàn toàn do việc giao hàng trễ.",
     "Việc giao chậm tất yếu dẫn đến chi phí thuê.", (CONTRACT,)),
    (CASE + " Hai bên xác nhận chi phí thuê phát sinh do giao hàng trễ.",
     "Việc giao chậm chắc chắn làm phát sinh chi phí thuê.", (CONTRACT,)),
    (CASE.replace("Bên mua thuê vật tư thay thế và có chứng từ.", "Đề chỉ hỏi về lỗi."),
     "Tất yếu phải phân tích lý trí và ý chí.", (CONTRACT,)),
    (CASE + " Bên mua khai rằng chi phí thuê phát sinh hoàn toàn do giao hàng trễ.",
     "Điều 360 yêu cầu chứng minh chi phí thuê do giao trễ gây ra.", (CONTRACT,)),
])
def test_causation_guard_is_limited_to_assertions_on_unproved_costs(question, assertion, evidence):
    assert liability_issue(question, assertion, evidence, AS_OF) is None


@pytest.mark.parametrize("assertion", [
    "Giao dịch xác lập sau ngày 01/01/2017.",
    "Giao kết hợp đồng vào tháng 3 năm 2024.",
    "Hai bên đã ký hợp đồng ngày 09-11-2021.",
    "Ngày 2021-11-09, hai bên ký kết hợp đồng.",
    "Xác lập giao dịch sau năm 2017.",
    "Giao dịch ký kết ngày 01.01.2017.",
    "Bộ luật Dân sự có hiệu lực ngày 01/01/2017. Hợp đồng được ký vào ngày 01/01/2017.",
])
def test_current_statute_does_not_supply_an_undeclared_transaction_date(assertion):
    reason = liability_issue(CASE, assertion, (CONTRACT,), AS_OF)
    assert reason and "ngày giao kết" in reason


@pytest.mark.parametrize(("additional_fact", "assertion"), [
    ("", "BLDS 2015 có hiệu lực từ ngày 01/01/2017."),
    ("", "Nếu giao dịch xác lập sau ngày 01/01/2017 thì đối chiếu luật áp dụng."),
    ("", "Đề chưa nêu giao dịch xác lập trước hay sau ngày 01/01/2017."),
    ("", "Không thể khẳng định giao dịch xác lập sau ngày 01/01/2017."),
    ("", "Cần xác minh giao dịch xác lập ngày 01/01/2017 hay không."),
    ("", "Bác nhận định giao dịch xác lập sau ngày 01/01/2017."),
    (" Hai bên ký hợp đồng ngày 01-02-2025.", "Giao dịch xác lập ngày 1 tháng 2 năm 2025."),
    (" Ngày 01/02/2025, hai bên ký hợp đồng.", "Giao dịch xác lập sau ngày 01/01/2017."),
    (" Hai bên ký hợp đồng trong tháng 2 năm 2024.", "Giao kết vào năm 2024."),
    (" Hợp đồng giao kết sau ngày 1/2/2025.", "Giao dịch ký kết sau ngày 01/01/2017."),
    ("", "Có thể xem Điều 351 nếu áp dụng được BLDS 2015."),
])
def test_preserves_statutory_dates_and_entailed_or_conditional_chronology(additional_fact, assertion):
    assert liability_issue(CASE + additional_fact, assertion, (CONTRACT,), AS_OF) is None


def test_due_date_does_not_supply_the_contract_date():
    question = CASE + " Hạn giao hàng là ngày 1/2/2025."
    assert "ngày giao kết" in liability_issue(
        question, "Giao dịch xác lập ngày 1/2/2025.", (CONTRACT,), AS_OF,
    )


def test_v3_chat_repairs_contract_chronology_and_fault_in_one_attempt(server):
    client, worker = server
    common = (
        "**Phần 1. Xác định vi phạm pháp luật**\n"
        "Hành vi giữ lại hàng đã đến hạn dù biết bên mua cần đúng ngày. Bên bán đủ năng lực.\n"
        "**Phần 2. Phân tích cấu thành**\n"
        "Mặt khách quan. Bên mua thuê vật tư thay thế và có chứng từ. {causation}\n"
        "{fault}\nChủ thể là bên bán. Khách thể là quan hệ hợp đồng và quyền nhận hàng đúng hạn.\n"
        "**Phần 3. Xác định loại vi phạm**\nVi phạm dân sự theo Điều 351 BLDS 2015. {timing}\n"
        "Vận dụng dấu hiệu nhận thức và ý chí trong học liệu [PR_GT_PLDC_VPPL_ELEMENTS]."
    )
    bad = common.format(fault=BLANK, causation="Giữ hàng tất yếu dẫn đến chi phí thuê.",
                        timing="Giao dịch xác lập sau ngày 01/01/2017.")
    good = common.format(fault=FAULT, causation="Cần chứng minh nhân quả riêng, theo Điều 360 BLDS 2015.",
                         timing="Đề chưa nêu ngày giao kết.")
    worker.drafts = [bad, good]
    response = client.post("/api/v1/chat", json=body(
        CASE + " Đối chiếu Điều 351 và Điều 360 BLDS 2015.",
        archetype_mode="VPPL_ELEMENTS", as_of=AS_OF.isoformat(),
    ))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["answer"] == good, (result, worker.calls[-1][-1]["content"])
    assert result["telemetry"]["answer_source"] == "llm_repaired"
    assert len(worker.calls) == 2
    repair = worker.calls[-1][-1]["content"]
    assert "ngày giao kết" in repair
    assert "nhân quả" in repair
    assert "có chủ ý" in repair
