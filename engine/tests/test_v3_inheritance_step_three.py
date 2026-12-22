"""Check the reserved share statement against the verified way of dividing the estate."""
from copy import deepcopy

import pytest

from engine.tests.test_cloud_v2_model_review import ANCHOR, ESTATE, estate
from VietLawAssist_Cloud_V2.backend.composition import writer_anchor, writer_guidance


REFERENCE_STEP = "Bước 3. Kỷ phần bắt buộc: Chia thuần theo pháp luật, không phát sinh kỷ phần bắt buộc."
INTESTATE = {
    **ANCHOR,
    "mode": "CIVIL_INHERIT",
    "arithmetic_steps": [REFERENCE_STEP],
}
STEP_THREE = "**Bước 3. Kỷ phần bắt buộc:** Chia theo pháp luật."


@pytest.mark.parametrize("conclusion", [
    "Chia theo pháp luật.",
    "Vẫn áp dụng kỷ phần bắt buộc theo Điều 644.",
    "Cần trích kỷ phần bắt buộc cho người chưa thành niên.",
    "Kỷ phần bắt buộc vẫn phát sinh.",
    "Không phát sinh kỷ phần bắt buộc. Tuy nhiên, phải trích kỷ phần bắt buộc.",
    "Không phát sinh kỷ phần bắt buộc, nhưng vẫn áp dụng Điều 644.",
    "Điều 644 vẫn được áp dụng dù toàn bộ di sản chia theo pháp luật.",
])
def test_rejects_missing_or_contradictory_reserved_share_check(conclusion):
    draft = ESTATE.replace(STEP_THREE, f"**Bước 3. Kỷ phần bắt buộc:** {conclusion}")
    issue = estate(draft, INTESTATE)
    assert issue and "Bước 3" in issue and "không phát sinh kỷ phần bắt buộc" in issue


@pytest.mark.parametrize("conclusion", [
    "Chia thuần theo pháp luật, không phát sinh kỷ phần bắt buộc.",
    "Toàn bộ di sản chia theo pháp luật nên không áp dụng Điều 644.",
    "Không phải trích kỷ phần bắt buộc vì toàn bộ di sản chia theo pháp luật.",
    "Vì toàn bộ di sản chia theo pháp luật, kỷ phần bắt buộc không phát sinh.",
    "Không cần trích hai phần ba suất theo Điều 644 vì chia hoàn toàn theo pháp luật.",
])
def test_accepts_equivalent_explicit_conclusions(conclusion):
    draft = ESTATE.replace(STEP_THREE, f"**Bước 3. Kỷ phần bắt buộc:** {conclusion}")
    assert estate(draft, INTESTATE) is None


def test_cannot_reintroduce_the_reserved_share_outside_step_three():
    draft = ESTATE.replace(STEP_THREE, "**" + REFERENCE_STEP + "**")
    assert "Bước 3" in estate(draft + "\nVẫn áp dụng Điều 644 cho một người con.\n", INTESTATE)


def test_negative_statement_in_another_step_does_not_satisfy_step_three():
    assert "Bước 3" in estate(ESTATE + "\nKhông áp dụng Điều 644.\n", INTESTATE)


def test_does_not_require_no_reserved_share_for_testamentary_or_missing_solver_step():
    testate = deepcopy(INTESTATE)
    testate["arithmetic_steps"] = [
        "Bước 3. Kỷ phần bắt buộc: Có di chúc hợp pháp. Trích một phần theo Điều 644."
    ]
    assert estate(ESTATE, ANCHOR) is None
    assert estate(
        ESTATE.replace(STEP_THREE, "**Bước 3. Kỷ phần bắt buộc:** Trích một phần theo Điều 644."),
        testate,
    ) is None
    assert "compulsory_share_applies" not in writer_anchor(testate)


def test_writer_keeps_the_verified_inapplicability_and_uses_values_in_the_table():
    assert writer_anchor(INTESTATE)["compulsory_share_applies"] is False
    guidance = writer_guidance("CIVIL_INHERIT")
    assert "không phát sinh kỷ phần bắt buộc" in guidance
    assert "exact_fraction" in guidance
    assert "Bước 3" in guidance and "Bước 4" in guidance
    assert "không dùng dấu gạch" in guidance
    assert "compulsory_share_applies" not in writer_anchor({**INTESTATE, "mode": "CRIMINAL_AGE"})



@pytest.mark.parametrize(("claimed", "accepted"), [("1/2", True), ("1/4", False), ("50%", True)])
def test_checks_claimed_ratio_when_the_allocations_only_store_amounts(claimed, accepted):
    anchor = deepcopy(ANCHOR)
    for row in anchor["structured_table"]:
        del row["exact_fraction"]
    draft = ESTATE.replace("Minh | 1/2", f"Minh | {claimed}")
    assert (estate(draft, anchor) is None) == accepted


def test_zero_estate_does_not_allow_a_nonzero_claimed_ratio():
    anchor = deepcopy(ANCHOR)
    anchor["verdict"] = "Di sản ròng: 0 đồng"
    for row in anchor["structured_table"]:
        del row["exact_fraction"]
        row["amount_vnd"] = 0
    draft = ESTATE.replace("800.000.000", "0").replace("400.000.000", "0").replace("400,000,000", "0")
    assert "Tỷ lệ" in estate(draft, anchor)
    assert estate(draft.replace("| 1/2 |", "| 0 |"), anchor) is None



@pytest.mark.parametrize(("ratio", "accepted"), [("1/3", True), ("1/4", False)])
def test_checks_partial_testamentary_share_using_the_total_estate(ratio, accepted):
    anchor = {
        **ANCHOR,
        "verdict": "Di sản ròng: 900,000,000 đồng",
        "structured_table": [
            {"heir_name": "An", "amount_vnd": 600_000_000},
            {"heir_name": "Thảo", "amount_vnd": 300_000_000},
        ],
    }
    draft = (
        ESTATE.split("| Người hưởng", 1)[0]
        .replace("800.000.000", "900.000.000")
        .replace("Hai suất, mỗi suất 400.000.000 đồng.", "Xác định phần chia đều theo pháp luật.")
        .replace("Không có di chúc.", "Có phần di chúc áp dụng.")
        + "| Người hưởng | Tỷ lệ di sản | Số tiền (đồng) |\n"
        + "| --- | ---: | ---: |\n"
        + "| An | 2/3 | 600,000,000 |\n"
        + f"| Thảo | {ratio} | 300,000,000 |\n"
    )
    assert (estate(draft, anchor) is None) == accepted


def test_checks_ratio_against_exact_amount_before_rounding():
    anchor = {
        **ANCHOR,
        "verdict": "Di sản ròng: 10 đồng",
        "structured_table": [
            {"heir_name": "Lan", "amount_vnd": 3, "exact_fraction": "1/3"},
            {"heir_name": "Minh", "amount_vnd": 7, "exact_fraction": "2/3"},
        ],
    }
    draft = (
        ESTATE.split("| Người hưởng", 1)[0]
        .replace("800.000.000", "10")
        .replace("Hai suất, mỗi suất 400.000.000 đồng.", "Áp dụng số tiền chính xác.")
        + "| Người hưởng | Tỷ lệ di sản | Số tiền chính xác (đồng) | Phân bổ làm tròn (đồng) |\n"
        + "| --- | ---: | ---: | ---: |\n"
        + "| Lan | 1/3 | 10/3 | 3 |\n"
        + "| Minh | 2/3 | 20/3 | 7 |\n"
    )
    assert estate(draft, anchor) is None
    assert "Tỷ lệ" in estate(draft.replace("| Lan | 1/3 |", "| Lan | 3/10 |"), anchor)
