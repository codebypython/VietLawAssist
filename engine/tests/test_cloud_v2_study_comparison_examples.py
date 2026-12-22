"""Comparison scope and ownership examples for local study answers."""

import pytest

from VietLawAssist_Cloud_V2.backend.study_concepts import (
    answer_study_concept,
    study_concept_context,
    study_concept_sources,
)


MODE = "GENERAL_THEORY"


def test_pledge_and_mortgage_examples_name_the_assets_and_who_keeps_them():
    answer = answer_study_concept(
        "So sánh cầm cố và thế chấp về việc giao tài sản và quyền sở hữu. Cho ví dụ.",
        MODE,
    )

    assert answer
    assert "Điều 309 BLDS 2015" in answer and "Điều 317 BLDS 2015" in answer
    assert "chiếc đồng hồ" in answer and "bên cho vay giữ" in answer
    assert "người vay vẫn là chủ sở hữu đồng hồ" in answer
    assert "chiếc xe máy" in answer and "Người vay vẫn sở hữu, giữ và sử dụng xe" in answer
    assert "người thứ ba giữ tài sản" in answer


@pytest.mark.parametrize(
    ("question", "terms"),
    [
        (
            "Đối chiếu thế chấp với cầm cố xét về mặt giao tài sản, "
            "về người nắm giữ tài sản cũng như quyền sở hữu. Nêu ví dụ minh họa.",
            ("Thế chấp tài sản", "Cầm cố tài sản"),
        ),
        (
            "So sánh đặt cọc với bảo lãnh theo BLDS 2015. Hãy phân biệt chủ thể, "
            "cách bảo đảm và hậu quả khi nghĩa vụ được bảo đảm không được thực hiện.",
            ("Đặt cọc", "Bảo lãnh"),
        ),
        (
            "Nêu điểm giống nhau và khác nhau giữa nghĩa vụ riêng rẽ và nghĩa vụ liên đới "
            "theo các tiêu chí: phạm vi yêu cầu và quyền hoàn trả nội bộ.",
            ("Nghĩa vụ riêng rẽ", "Nghĩa vụ liên đới"),
        ),
    ],
)
def test_theory_comparisons_accept_multiple_axes(question, terms):
    answer = answer_study_concept(question, MODE)

    assert answer
    assert f"| Tiêu chí | {terms[0]} | {terms[1]} |" in answer
    assert "**Ví dụ**" in answer


@pytest.mark.parametrize(
    "question",
    [
        "So sánh cầm cố và thế chấp về quyền sở hữu và thời hạn đăng ký.",
        "So sánh đặt cọc và bảo lãnh về chủ thể. Hãy phân biệt cơ chế bảo đảm "
        "và cho biết hợp đồng đã ký có hiệu lực không.",
        "So sánh thế chấp và cầm cố về quyền sở hữu. Ví dụ xe của tôi đã bị bán, "
        "ai có quyền đòi lại?",
    ],
)
def test_new_comparison_forms_preserve_out_of_scope_questions(question):
    assert answer_study_concept(question, MODE) is None
    assert study_concept_context(question, MODE)


def test_applied_deposit_and_guarantee_compare_keeps_both_primary_sources():
    question = (
        "So sánh đặt cọc với bảo lãnh trong tình huống chuẩn bị thuê một văn phòng. "
        "Hãy phân biệt chủ thể, cách bảo đảm và hậu quả nếu nghĩa vụ không được thực hiện."
    )

    assert answer_study_concept(question, MODE) is None
    context = study_concept_context(question, MODE)
    assert context and "cam kết thực hiện nghĩa vụ thay" in context
    assert "văn phòng" not in context
    assert study_concept_sources(question, MODE)[:2] == (("BLDS2015", 328), ("BLDS2015", 335))


def test_applied_obligation_compare_detects_each_share_and_recourse():
    question = (
        "Hai hộ gia đình góp chi phí sửa lối đi. So sánh nếu mỗi người chỉ trả phần riêng "
        "với khi họ có nghĩa vụ liên đới. Bên có quyền được đòi ai?"
    )

    assert answer_study_concept(question, MODE) is None
    context = study_concept_context(question, MODE)
    assert context and "đúng phần của người đó" in context
    assert "bất cứ ai" in context and "phần nghĩa vụ của chính người đó" in context
    assert study_concept_sources(question, MODE) == (("BLDS2015", 287), ("BLDS2015", 288))
