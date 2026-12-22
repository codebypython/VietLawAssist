import pytest

from VietLawAssist_Cloud_V2.backend.study_deposit import deposit_guidance, deposit_issue

QUESTION = (
    "Thế nào là đặt cọc? Bên nhận cọc từ chối giao kết, không có thỏa thuận khác "
    "thì xử lý ra sao? Cho một ví dụ ngắn."
)
RULE = (
    "Đặt cọc là việc một bên giao tài sản cho bên kia trong một thời hạn để bảo đảm giao kết "
    "hoặc thực hiện hợp đồng. Nếu bên nhận cọc từ chối ký hợp đồng và không có thỏa thuận khác, "
    "bên nhận phải trả lại tài sản đặt cọc và trả thêm khoản tiền bằng giá trị tài sản đặt cọc."
)
FACTS = (
    "Ví dụ: Vy đặt cọc cho Linh 12,5 triệu đồng để bảo đảm ký hợp đồng thuê. "
    "Linh từ chối giao kết. Hai bên không có thỏa thuận khác. "
)


def test_guidance_covers_default_and_exception():
    guide = deposit_guidance(QUESTION)
    assert guide and "328" in guide and "khoản tiền tương đương" in guide
    assert "thỏa thuận khác" in guide
    assert deposit_guidance("Mình muốn xem thời gian giao hàng theo hợp đồng.") is None
    assert deposit_guidance("Bên đặt cọc từ chối giao kết thì sao?") is None


@pytest.mark.parametrize("ending", [
    "Linh chỉ cần trả lại 12,5 triệu đồng.",
    "Linh phải trả tổng cộng 12.500.000 đồng.",
    "Linh hoàn 12,5 triệu đồng và trả thêm 15 triệu đồng, tổng cộng 27,5 triệu đồng.",
    "Bên nhận cọc trả lại 15 triệu đồng và trả thêm 12,5 triệu đồng.",
    "Linh trả đủ hai khoản là 25 triệu đồng, tổng cộng 12,5 triệu đồng.",
    "Linh không phải hoàn lại tiền cọc.",
    "Linh được giữ lại tiền cọc.",
    "Vy phải hoàn cọc và trả thêm một khoản tương đương cho Linh.",
    "Linh phải hoàn trả cho Vy 12,5 triệu đồng và chỉ trả thêm khoản tương đương nếu có thỏa thuận khác.",
])
def test_catches_wrong_application_even_after_correct_rule(ending):
    assert deposit_issue(QUESTION, RULE + "\n" + FACTS + ending + "\n" + RULE)


@pytest.mark.parametrize("ending", [
    "Linh phải trả lại 12.500.000 đồng và trả thêm 12.500.000 đồng, tổng cộng 25 triệu đồng.",
    "Linh hoàn trả 12,5 triệu đồng tiền cọc và trả thêm khoản tiền tương đương.",
    "Linh phải trả tổng cộng 25 triệu đồng cho Vy.",
    "Linh không thể chỉ trả lại 12,5 triệu đồng. Phải trả tổng cộng 25 triệu đồng.",
    "Vy có quyền yêu cầu Linh trả lại 12,5 triệu đồng và trả thêm một khoản tương đương.",
    "Linh có phải chỉ trả lại 12,5 triệu đồng? Không. Linh phải trả tổng cộng 25 triệu đồng.",
    "Sai: Linh chỉ cần trả lại 12,5 triệu đồng. Linh phải trả tổng cộng 25 triệu đồng.",
])
def test_accepts_right_application_or_refuted_wrong_claim(ending):
    assert deposit_issue(QUESTION, RULE + "\n" + FACTS + ending) is None


def test_accepts_different_explicit_agreement_in_separate_example():
    answer = RULE + "\n" + FACTS + "Linh phải trả tổng cộng 25 triệu đồng.\n" + (
        "Ví dụ khác: Hạnh giao 4 triệu đồng tiền cọc cho Minh để bảo đảm giao kết. Minh từ chối ký. "
        "Hai bên có thỏa thuận khác, theo đó Minh chỉ cần hoàn trả 4 triệu đồng."
    )
    assert deposit_issue(QUESTION, answer) is None


def test_no_doubling_when_payer_refuses():
    answer = RULE + "\nVí dụ: Vy đặt cọc 6 triệu đồng cho Linh. Vy từ chối ký. Linh được giữ tiền cọc."
    assert deposit_issue(QUESTION, answer) is None


def test_contradiction_requires_content_about_refusal():
    answer = RULE + "\nVí dụ: Vy đặt cọc 6 triệu đồng cho Linh. Linh chưa từ chối ký. Linh hoàn lại 6 triệu đồng."
    assert deposit_issue(QUESTION, answer) is None


def test_unknown_roles_do_not_tie_outcome_to_unrelated_cash_amount():
    answer = RULE + (
        "\nVí dụ: Bên nhận từ chối ký. Giá mua là 12 triệu đồng. Chưa biết số tiền đặt cọc. "
        "Bên nhận phải hoàn lại khoản cọc và trả thêm một khoản tương đương khi không có thỏa thuận khác."
    )
    assert deposit_issue(QUESTION, answer) is None


def test_question_facts_support_named_outcome_without_example_marker():
    question = (
        "Ngọc giao cho Tâm 18 triệu đồng tiền đặt cọc để ký hợp đồng. "
        "Tâm từ chối giao kết và hai bên không có thỏa thuận khác. Tâm xử lý tiền cọc thế nào?"
    )
    assert deposit_guidance(question)
    assert deposit_issue(question, "Tâm chỉ cần hoàn trả 18 triệu đồng.")
    assert deposit_issue(question, "Tâm hoàn trả 18 triệu đồng và trả thêm 18 triệu đồng.") is None


def test_unrelated_topic_never_applies_this_guard():
    assert deposit_issue("Kiểm tra chi phí thuê kho", FACTS + "Linh chỉ cần trả lại 12,5 triệu đồng.") is None


def test_markdown_example_with_transfer_to_holder_before_amount():
    text = RULE + (
        "\n### Ví dụ\nGiả định: Thảo và Sang dự định ký hợp đồng. Để bảo đảm giao kết, "
        "Thảo đã đặt cọc cho Sang một khoản tiền là 70 triệu đồng. "
        "Sau đó, Sang từ chối giao kết hợp đồng mà không có thỏa thuận khác.\n"
        "- **Kết quả**: Sang phải trả cho Thảo số tiền 70 triệu đồng (tài sản đặt cọc) "
        "và một khoản tiền tương đương giá trị tài sản đặt cọc (nếu có thỏa thuận khác). "
        "Trong trường hợp này, không có thỏa thuận khác nên Sang chỉ cần trả lại 70 triệu đồng."
        "\n### Kết luận\n"
    ) + RULE
    assert deposit_issue(QUESTION, text)


def test_other_partys_refusal_rule_stays_separate_when_facts_are_in_question():
    question = (
        "Ngọc giao cho Tâm 18 triệu đồng tiền đặt cọc để ký hợp đồng. "
        "Tâm từ chối giao kết và hai bên không có thỏa thuận khác. Tâm xử lý tiền cọc thế nào?"
    )
    answer = (
        "Nếu bên đặt cọc từ chối ký hợp đồng thì bên nhận được giữ tiền cọc. "
        "Tâm phải hoàn trả 18 triệu đồng và trả thêm 18 triệu đồng."
    )
    assert deposit_issue(question, answer) is None


def test_unrelated_transfer_does_not_create_cash_basis():
    answer = RULE + (
        "\nVí dụ: Vy giao 30 triệu đồng cho Linh tiền thuê kho. Vy đặt cọc một xe đạp. "
        "Linh từ chối giao kết. Bên nhận phải trả chiếc xe đạp và thêm 2 triệu đồng, giả sử xe đáng giá 2 triệu đồng."
    )
    assert deposit_issue(QUESTION, answer) is None


def test_wrong_extra_even_when_limit_is_explicitly_refuted():
    assert deposit_issue(
        QUESTION, RULE + "\n" + FACTS + "Linh không chỉ hoàn trả 12,5 triệu đồng mà còn phải trả thêm 3 triệu đồng."
    )


def test_separate_obligation_is_not_a_cash_deposit_remedy():
    assert deposit_issue(
        QUESTION, RULE + "\n" + FACTS + "Linh phải hoàn trả 2 triệu đồng tiền thuê kho cho Vy. "
        "Linh phải trả lại 12,5 triệu đồng tiền cọc và trả thêm 12,5 triệu đồng."
    ) is None


def test_conflicting_facts_do_not_establish_refusal():
    answer = RULE + "\n" + FACTS + "Linh chưa từ chối ký hợp đồng. Linh chỉ cần hoàn trả 12,5 triệu đồng."
    assert deposit_issue(QUESTION, answer) is None
