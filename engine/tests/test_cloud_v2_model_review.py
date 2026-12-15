"""Regression checks for claims a generated answer must preserve."""
import pytest

from VietLawAssist_Cloud_V2.backend.model_review import review_draft


def test_verdict_must_match_the_verified_rule():
    question = "Đúng hay sai? Mọi giao dịch dân sự đều phải lập thành văn bản."
    reference = "**SAI.** Căn cứ Điều 119 BLDS 2015."
    assert review_draft(mode="TRUE_FALSE", question=question, reference=reference, draft="Đúng.", anchor={"verdict": "SAI"})
    assert review_draft(mode="TRUE_FALSE", question=question, reference=reference, draft="Sai. Nhận định này là đúng.", anchor=None)
    assert review_draft(mode="TRUE_FALSE", question=question, reference=reference, draft="**Kết luận: SAI.** Có thể mua sách bằng lời nói.", anchor=None) is None


def test_collateral_conclusion_cannot_reverse_correct_explanation():
    question = "Phân biệt cầm cố và thế chấp về việc giao tài sản khi xác lập."
    explanation = "Bên cầm cố giao xe cho bên nhận cầm cố. Bên thế chấp không giao xe cho bên nhận thế chấp."
    bad = explanation + " Trong cả hai biện pháp, người giao tài sản là bên cầm cố hoặc bên thế chấp."
    assert review_draft(mode="GENERAL_THEORY", question=question, draft=bad, reference=explanation, anchor=None)
    assert review_draft(mode="GENERAL_THEORY", question=question, draft=explanation, reference=explanation, anchor=None) is None


ESTATE = """**Bước 1. Di sản ròng:** 800.000.000 đồng.
**Bước 2. Suất theo luật:** Hai suất, mỗi suất 400.000.000 đồng.
**Bước 3. Kỷ phần bắt buộc:** Chia theo pháp luật.
**Bước 4. Chia theo di chúc:** Không có di chúc.
**Bước 5. Tổng kết.**

| Người hưởng | Tỷ lệ di sản | Số tiền (đồng) |
| --- | ---: | ---: |
| Lan | 1/2 | 400,000,000 |
| Minh | 1/2 | 400,000,000 |
"""
ANCHOR = {
    "status": "VERIFIED",
    "verdict": "Di sản ròng: 800,000,000 đồng",
    "structured_table": [
        {"heir_name": "Lan", "amount_vnd": 400_000_000, "exact_fraction": "1/2"},
        {"heir_name": "Minh", "amount_vnd": 400_000_000, "exact_fraction": "1/2"},
    ],
    "state_escheat_622_vnd": 0,
}


def estate(draft, anchor=ANCHOR):
    return review_draft(mode="CIVIL_INHERIT", question="Bà Vân có 840 triệu và nợ 40 triệu. Tính chia di sản.",
                        draft=draft, reference=ESTATE, anchor=anchor)


def test_inheritance_accepts_exact_allocations_and_common_currency_notation():
    assert estate(ESTATE) is None
    assert estate(ESTATE.replace("400,000,000", "400 triệu đồng")) is None
    assert estate(ESTATE.replace("400,000,000", "0,4 tỷ đồng")) is None


@pytest.mark.parametrize("draft", [
    ESTATE.replace("800.000.000 đồng", "900.000.000 đồng"),
    ESTATE.replace("400,000,000", "410,000,000", 1),
    ESTATE.replace("400,000,000", "800,000,000", 1),
    ESTATE.replace("400,000,000", "-400,000,000", 1),
    ESTATE.replace("Minh |", "Khánh |"),
    ESTATE.replace("Minh |", "Lan |"),
    ESTATE.replace("Minh | 1/2", "Minh | 1/3"),
    ESTATE + "| Dũng | 0 | 0 |\n",
    ESTATE + "Lan nhận 300 triệu đồng.",
    ESTATE + "Lan được hưởng 800 triệu đồng.",
    ESTATE.replace("Bước 4.", "Bước 3."),
    ESTATE.replace("**Bước 2. Suất theo luật:** Hai suất, mỗi suất 400.000.000 đồng.\n", ""),
    ESTATE + "\nNhà nước nhận 400 triệu đồng.",
])
def test_rejects_inheritance_draft_that_changes_estate(draft):
    assert estate(draft)


def test_conditional_estate_discloses_the_assumptions():
    anchor = {**ANCHOR, "status": "CONDITIONAL", "assumptions": ["khoản nợ là nợ riêng"]}
    assert estate(ESTATE, anchor)
    assert estate("Kết quả chỉ áp dụng nếu khoản nợ là nợ riêng.\n" + ESTATE, anchor) is None


AGE = {"status": "VERIFIED", "subject_name": "An", "age_years": 15, "age_requirement_met": False,
       "criminal_liability_determined": False, "severity_resolved": "LESS_SERIOUS"}
AGE_REFERENCE = "Tuổi là 15 tuổi 1 tháng. Tội phạm ít nghiêm trọng. An không đáp ứng điều kiện tuổi chịu trách nhiệm hình sự."
AGE_GOOD = "An 15 tuổi 1 tháng khi thực hiện hành vi. Đây là tội phạm ít nghiêm trọng. An không đáp ứng điều kiện tuổi chịu trách nhiệm hình sự."


def review_age(draft, anchor=AGE, reference=AGE_REFERENCE):
    return review_draft(mode="CRIMINAL_AGE", question="Xác định độ tuổi của An theo Điều 12 BLHS 2015.",
                        draft=draft, reference=reference, anchor=anchor)


def test_age_allows_separate_statutory_thresholds():
    assert review_age(AGE_GOOD + " Điều 12 quy định mốc từ đủ 14 tuổi đến dưới 16 tuổi.") is None


@pytest.mark.parametrize("draft", [
    AGE_GOOD.replace("15 tuổi", "16 tuổi"),
    AGE_GOOD.replace("1 tháng", "2 tháng"),
    AGE_GOOD.replace("ít nghiêm trọng", "nghiêm trọng"),
    AGE_GOOD.replace("không đáp ứng", "đáp ứng"),
    AGE_GOOD + " Kết luận: An đáp ứng điều kiện tuổi.",
    AGE_GOOD + " An chắc chắn phải chịu trách nhiệm hình sự.",
])
def test_age_rejects_changed_age_classification_or_conclusion(draft):
    assert review_age(draft)


def test_age_requirement_alone_cannot_establish_criminal_liability():
    anchor = {**AGE, "age_requirement_met": True}
    answer = AGE_GOOD.replace("không đáp ứng", "đáp ứng")
    assert review_age(answer, anchor) is None
    assert review_age(answer + " Do đó, An có tội.", anchor)


def test_estate_total_cannot_be_replaced_by_an_amount_in_the_question():
    changed = ESTATE.replace("800.000.000 đồng.", "đối chiếu 800 triệu đồng, di sản ròng còn 840 triệu đồng.")
    assert estate(changed)


def test_vppl_verified_structure_must_be_preserved():
    ref = """**Phần 1. Xác định vi phạm**
**Phần 2. Phân tích cấu thành**
Mặt khách quan, mặt chủ quan, chủ thể, khách thể. Lý trí và ý chí.
**Phần 3. Xác định loại vi phạm**
"""
    params = {"mode": "VPPL_ELEMENTS", "question": "Phân tích vi phạm", "reference": ref, "anchor": None}
    # A pair of empty labels is no longer a complete fault analysis.
    assert review_draft(**params, draft=ref)
    assert review_draft(**params, draft=ref.replace("Lý trí và ý chí.", "Chủ quan."))
    complete = ref.replace(
        "Lý trí và ý chí.",
        "\nLý trí: Chưa đủ dữ kiện để biết người thực hiện có thấy trước hậu quả hay không."
        "\nÝ chí: Chưa đủ dữ kiện để kết luận người thực hiện mong muốn hoặc để mặc hậu quả.",
    )
    assert review_draft(**params, draft=complete) is None


def test_age_threshold_does_not_count_as_the_persons_age():
    assert review_age("Điều 12 có ngưỡng dưới 15 tuổi 1 tháng. Tội phạm ít nghiêm trọng. An không đáp ứng điều kiện tuổi.")
    assert review_age(AGE_GOOD + " Khung hình phạt chưa đạt mức rất nghiêm trọng.") is None


def test_age_calendar_months_use_rendered_fact_instead_of_decimal_years():
    actual = {**AGE, "age_years": 15.0849}
    assert review_age(AGE_GOOD, actual) is None
    assert review_age(AGE_GOOD.replace("1 tháng", "2 tháng"), actual)
    assert review_age(AGE_GOOD.replace("15 tuổi", "16 tuổi"), actual)
    assert review_age(AGE_GOOD.replace("15 tuổi 1 tháng", "15 tuổi"), actual)
    assert review_age(AGE_GOOD + " An đủ điều kiện tuổi.", actual)


def test_age_rejects_spelling_out_guilt_for_unnamed_subject():
    assert review_age(AGE_GOOD + " A phải chịu TNHS.", {**AGE, "subject_name": "Chủ thể"})


def test_vppl_sections_do_not_substitute_for_analysis():
    ref = "**Phần 1. Vi phạm**\n**Phần 2. Cấu thành**\nKhách quan, chủ quan, chủ thể, khách thể. Lý trí và ý chí.\n**Phần 3. Loại**"
    assert review_draft(mode="VPPL_ELEMENTS", question="", reference=ref, anchor=None,
                        draft=ref.replace("Khách quan, ", ""))
