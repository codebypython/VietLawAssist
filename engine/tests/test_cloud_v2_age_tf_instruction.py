"""Instruction prefixes must leave the assessed Article 12 proposition unchanged."""

import pytest

from VietLawAssist_Cloud_V2.symbolic.age_tf import Verdict, assess_age_tf


@pytest.mark.parametrize(
    ("instruction", "statement", "expected"),
    [
        (
            "Nhận định sau đúng hay sai, giải thích: ",
            "Mọi người từ đủ 13 tuổi trở lên đều phải chịu trách nhiệm hình sự về mọi tội phạm.",
            Verdict.FALSE,
        ),
        (
            "Mệnh đề sau đúng hay sai và giải thích: ",
            "Không phải mọi người dưới 16 tuổi đều không phải chịu trách nhiệm hình sự.",
            Verdict.TRUE,
        ),
        (
            "Nhận định sau đúng hay sai, nêu lý do: ",
            "Người từ đủ 16 tuổi trở lên phải chịu trách nhiệm hình sự về mọi tội phạm, "
            "trừ những tội phạm mà Bộ luật này có quy định khác.",
            Verdict.TRUE,
        ),
        (
            "Nhận định sau đúng hay sai, giải thích: ",
            "Người 15 tuổi phạm tội rất nghiêm trọng phải chịu trách nhiệm hình sự.",
            Verdict.UNKNOWN,
        ),
        (
            "Nhận định sau đúng hay sai, giải thích: ",
            "Không phải mọi người dưới 14 tuổi không phải chịu trách nhiệm hình sự; "
            "người 15 tuổi phải chịu trách nhiệm hình sự.",
            Verdict.UNKNOWN,
        ),
    ],
)
def test_instruction_preserves_verdict_and_scope(instruction, statement, expected):
    bare = assess_age_tf(statement)
    assert bare is not None and bare.verdict is expected
    assert assess_age_tf(instruction + statement) == bare


def test_text_with_a_different_genuine_law_reference_stays_unresolved():
    statement = (
        "Theo Điều 12 Hiến pháp, mọi người dưới 16 tuổi đều "
        "không phải chịu trách nhiệm hình sự."
    )
    decision = assess_age_tf("Nhận định sau đúng hay sai, giải thích: " + statement)
    assert decision is not None and decision.verdict is Verdict.UNKNOWN
    assert decision.cite_penal_code is False


def test_colon_after_non_instruction_does_not_discard_context():
    text = (
        "Chưa biết đề đang hỏi về thời điểm nào: "
        "Người dưới 14 tuổi không phải chịu trách nhiệm hình sự."
    )
    decision = assess_age_tf(text)
    assert decision is not None and decision.verdict is Verdict.UNKNOWN
