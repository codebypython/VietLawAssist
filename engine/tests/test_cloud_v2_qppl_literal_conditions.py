"""Treat complete but explicitly fictional obligations as classroom structure exercises."""

import pytest

from VietLawAssist_Cloud_V2.backend.qppl_rules import civil_grounding_issue, inspect_qppl


def framed(rule, task):
    return f"Quy tắc mô phỏng viết “{rule}” {task}"


CONDITIONAL = (
    "Trường hợp thiết bị bị hỏng do sự cố điện, đơn vị quản lý phải đổi máy cho người có yêu cầu."
)
TIMED = (
    "Người nộp hồ sơ chậm phải gửi lại bản khai trong 7 ngày kể từ khi nhận thư nhắc."
)


def parts(decision):
    assume, prescribe = decision.answer.split("**Quy định**", 1)
    prescribe, sanction = prescribe.split("**Chế tài**", 1)
    return assume, prescribe, sanction


def test_leading_condition_keeps_subject_and_recipient():
    question = framed(CONDITIONAL, "Phần nào nêu tình huống áp dụng và phần nào nêu cách xử sự?")
    decision = inspect_qppl(question, [])
    assert decision.outcome == "answer"
    assert decision.reason == "classroom_rule"
    assume, prescribe, sanction = parts(decision)
    assert "thiết bị bị hỏng do sự cố điện" in assume
    assert "đơn vị quản lý" in assume
    assert "người có yêu cầu" in assume
    assert "Đơn vị quản lý phải đổi máy cho người có yêu cầu." in prescribe
    assert "không nêu chế tài trực tiếp" in sanction
    assert "Câu mô phỏng trong đề." in sanction


def test_identify_time_origin_and_keep_the_obligation_intact():
    question = framed(TIMED, "Tách điều kiện, mốc tính thời hạn và nghĩa vụ.")
    decision = inspect_qppl(question, [])
    assert decision.outcome == "answer"
    assume, prescribe, sanction = parts(decision)
    assert "Người nộp hồ sơ chậm" in assume
    assert "phải gửi lại bản khai trong 7 ngày kể từ khi nhận thư nhắc" in prescribe
    assert "Mốc tính thời hạn là khi nhận thư nhắc." in prescribe
    assert "không nêu chế tài trực tiếp" in sanction


@pytest.mark.parametrize(
    "question",
    [
        framed(CONDITIONAL, "Phần nào nêu điều kiện và phần nào nêu nghĩa vụ? Nêu văn bản đang có hiệu lực."),
        framed(TIMED, "Tách điều kiện, mốc tính thời hạn và nghĩa vụ. Cho biết Minh có bị xử lý không?"),
        framed(CONDITIONAL, "Tách giả định, quy định và chế tài. Áp dụng vào tình huống của An."),
        framed("Trường hợp thẻ còn hiệu lực thì cơ sở phải xử lý hồ sơ.", "Tách giả định, quy định và chế tài."),
        framed("Trường hợp chỉ khi có lệnh khác, đơn vị quản lý phải xử lý hồ sơ.",
               "Tách giả định, quy định và chế tài."),
        framed("Trường hợp thiết bị hỏng ..., đơn vị phải đổi máy.", "Tách giả định, quy định và chế tài."),
        framed("Trường hợp có yêu cầu, cơ quan phải gửi hồ sơ theo Điều 99 BLDS 2015.",
               "Tách điều kiện và nghĩa vụ."),
        framed("Trường hợp hồ sơ bị thất lạc, cơ sở phải gửi thư, trừ khi người nhận đổi địa chỉ.",
               "Tách giả định, quy định và chế tài."),
    ],
)
def test_keeps_lookup_application_and_ambiguous_inputs_outside_literal_fallback(question):
    decision = inspect_qppl(question, [])
    assert decision.reason != "classroom_rule"


def test_no_consequence_means_no_sanction_in_the_fictional_clause():
    decision = inspect_qppl(framed(CONDITIONAL, "Tách điều kiện và nghĩa vụ."), [])
    draft = """**Giả định:** Thiết bị hỏng và có người yêu cầu đổi.

**Quy định:** Đơn vị quản lý phải đổi máy cho người có yêu cầu.

**Chế tài:** Đoạn trích không nêu hậu quả nếu không thực hiện nghĩa vụ."""
    assert civil_grounding_issue(decision, draft) is None
    invented = draft + " Tuy nhiên, cơ quan bị phạt tiền nếu vi phạm."
    assert civil_grounding_issue(decision, invented)
