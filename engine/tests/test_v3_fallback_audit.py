from fractions import Fraction
import pytest

from research.v3.unified.fallback_audit import match_amounts, match_age


def test_rounding_cannot_hide_an_incorrect_fraction_or_an_unbalanced_total():
    samples = {"Lan": Fraction(10, 3), "Minh": Fraction(20, 3)}
    body = "| Lan | 1/3 | 3 |\n| Minh | 2/3 | 7 |"
    assert match_amounts(body, samples, 10) == {"Lan": 3, "Minh": 7}
    for text in [body.replace("1/3", "1/4"), body.replace("| 7 |", "| 6 |"),
                 body + "\n| Lan | 1/3 | 3 |", body + "\n| An | 1 | 10 |"]:
        with pytest.raises(ValueError):
            match_amounts(text, samples, 10)


def test_zero_needs_a_row_or_explicit_exclusion():
    amounts = {"Hà": Fraction(2000), "Ninh": Fraction(0)}
    body = "| Hà | 1 | 2,000 |"
    with pytest.raises(ValueError):
        match_amounts(body, amounts, 2000)
    body += "\nNinh qua đời cùng thời điểm với Phương và không nhận trực tiếp di sản."
    assert match_amounts(body, amounts, 2000)["Ninh"] == 0


def test_age_is_taken_only_from_the_reported_age():
    assert match_age("**Tuổi:** 13 tuổi 11 tháng 30 ngày. Điều 12.", 13) == 13
    with pytest.raises(ValueError):
        match_age("**Tuổi:** 14 tuổi. Tuổi cần so sánh là 13 tuổi.", 13)
