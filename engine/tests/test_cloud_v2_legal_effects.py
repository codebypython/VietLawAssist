"""Keep decisive legal qualifications in the answer, even after a correct first sentence."""
import pytest

from VietLawAssist_Cloud_V2.backend.qhpl_analysis import inspect_qhpl
from VietLawAssist_Cloud_V2.backend.qppl_rules import QPPLDecision, reward_grounding_issue
from VietLawAssist_Cloud_V2.backend.vppl_analysis import inspect_vppl
from engine.tests.test_cloud_v2_qhpl_analysis import GIFT, PRE_GIFT, SALE
from engine.tests.test_cloud_v2_vppl_analysis import HYPOTHETICAL_QUESTION
from engine.tests.test_cloud_v2_issue_context import engine, search


@pytest.mark.parametrize(("extra", "wrong"), [
    ("Tuy nhiên, có chế tài ngầm định là cấm người khác nhận thưởng.", True),
    ("Nhưng ngầm định rằng không được thực hiện trái quy định này.", True),
    ("Từ đó có thể suy ra chế tài gián tiếp.", True),
    ("Không có căn cứ suy ra chế tài ngầm định.", False),
    ("Không thể suy ra một chế tài gián tiếp.", False),
    ("Không có khoản tiền nhưng có chế tài ngầm định.", True),
    ("Đây là quyền hưởng thưởng, không phải một chế tài.", False),
])
def test_entitlement_must_not_turn_into_a_hidden_penalty(extra, wrong):
    rule = QPPLDecision("answer", "Quy định về trả thưởng", "reward_entitlement")
    draft = "Nếu làm độc lập, người hoàn thành đầu tiên được nhận thưởng. Không có chế tài trực tiếp. "
    assert bool(reward_grounding_issue(rule, draft + extra)) == wrong


def test_donation_is_not_a_sale_even_when_performance_is_required(engine):
    decision = inspect_qhpl(GIFT, search(engine, GIFT).evidence)
    assert "không yêu cầu đền bù" in decision.answer
    assert "giá mua" in decision.answer


def test_fault_is_specific_to_knowledge_of_the_obligation_and_deadline():
    example = inspect_vppl(HYPOTHETICAL_QUESTION, ())
    assert "thời hạn" in example.fault.awareness
    assert "cam kết" in example.answer
    other = HYPOTHETICAL_QUESTION.replace("biết nghĩa vụ và thời hạn", "biết nghĩa vụ nhưng không biết thời hạn")
    incomplete = inspect_vppl(other, ())
    assert not (incomplete and incomplete.answer)

@pytest.mark.parametrize("query", [GIFT, PRE_GIFT])
def test_gift_checks_both_limits_of_a_condition(engine, query):
    decision = inspect_qhpl(query, search(engine, query).evidence)
    assert "điều cấm của luật" in decision.answer and "đạo đức xã hội" in decision.answer
    bad = query.replace("Điều kiện hợp pháp", "Điều kiện hợp pháp nhưng trái đạo đức xã hội")
    guarded = inspect_qhpl(bad, search(engine, bad).evidence)
    assert not (guarded and guarded.answer)


def test_mismatch_right_to_decline_substitution_without_termination(engine):
    decision = inspect_qhpl(SALE, search(engine, SALE).evidence)
    assert "từ chối nhận" in decision.answer and "rèm nhựa" in decision.answer
    assert "tiếp tục" in decision.answer


def test_hypothetical_binds_deadline_to_event_and_person():
    query = HYPOTHETICAL_QUESTION.replace("Bà Liên 44", "Ông Duy 52").replace(
        "Hạn gửi đã hết.", "Hội chợ đã mở đúng ngày. Hạn gửi đã hết."
    )
    decision = inspect_vppl(query, ())
    assert "Ông Duy" in decision.answer and "52 tuổi" in decision.answer
    assert "đã mở đúng ngày" in decision.answer
    original = inspect_vppl(HYPOTHETICAL_QUESTION, ())
    assert "đã mở" not in original.answer
