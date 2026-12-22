"""Public development assertions for original Labour Code readings."""

import unicodedata

import pytest

from research.v3.knowledge.course_holidays import SOURCE_NOTE


LOOKUPS = [
    ("Điều 98 BLLĐ 2019 quy định gì?", ("98.1.a", "98.1.b", "98.1.c", "98.2", "98.3", "98.4"), "Chính phủ"),
    ("Khoản 1 Điều 98 Bộ luật Lao động 2019 quy định gì?", ("98.1.a", "98.1.b", "98.1.c"), "300%"),
    ("Điểm a khoản 1 Điều 98 Bộ luật Lao động năm 2019 quy định gì?", ("98.1.a",), "150%"),
    ("Theo điểm b khoản 1 Điều 98 BLLĐ 2019, mức tối thiểu là bao nhiêu?", ("98.1.b",), "200%"),
    ("Điểm c khoản 1 Điều 98 BLLĐ 2019 quy định gì?", ("98.1.c",), "chưa kể"),
    ("Tiền lương làm thêm giờ theo khoản 2 Điều 98 Bộ luật Lao động 2019 là bao nhiêu?", ("98.2", "98.1", "98.1.a", "98.1.b", "98.1.c", "98.3"), "30%"),
    ("Khoản 3 Điều 98 Bộ luật Lao động số 45/2019/QH14 quy định gì?", ("98.3", "98.1", "98.2"), "ngày nghỉ hằng tuần"),
    ("Khoản 4 Điều 98 Bộ luật Lao động 2019 quy định gì?", ("98.4",), "Chính phủ"),
    ("Điều 111 Bộ luật Lao động 2019 quy định gì?", ("111.1", "111.2", "111.3", "112.1"), "ngày làm việc kế tiếp"),
    ("Khoản 1 Điều 111 Bộ luật Lao động 2019 quy định gì?", ("111.1",), "04 ngày"),
    ("Khoản 2 Điều 111 Bộ luật Lao động 2019 quy định gì?", ("111.2",), "nội quy lao động"),
    ("Khoản 3 Điều 111 Bộ luật Lao động 2019 quy định gì?", ("111.3", "112.1"), "ngày làm việc kế tiếp"),
    ("Làm thêm giờ vào ngày thường được trả ít nhất bao nhiêu phần trăm?", ("98.1.a",), "150%"),
    ("Làm việc vào ban đêm được trả thêm bao nhiêu phần trăm?", ("98.2",), "30%"),
    ("Làm thêm giờ ban đêm tính lương thế nào?", ("98.3", "98.1", "98.2"), "ngày nghỉ hằng tuần"),
]

ASSERTIONS = [
    ("Người lao động làm thêm giờ vào ngày thường được trả ít nhất bằng 150% tiền lương. Đúng hay sai?", 1, "98.1.a"),
    ("Theo điểm b khoản 1 Điều 98 BLLĐ 2019, người lao động làm thêm giờ vào ngày nghỉ hằng tuần được trả ít nhất 200% tiền lương. Đúng không?", 1, "98.1.b"),
    ("Người lao động làm thêm giờ vào ngày thường được trả ít nhất 200% tiền lương. Đúng hay sai?", -1, "98.1.a"),
    ("Người lao động làm thêm giờ vào ngày thường không được trả ít nhất 150% tiền lương. Đúng hay sai?", -1, "98.1.a"),
    ("Người lao động làm thêm giờ vào ngày thường được trả ít nhất 100% tiền lương. Đúng hay sai?", 1, "98.1.a"),
    ("Người lao động làm thêm giờ vào ngày nghỉ lễ được trả ít nhất 300% tiền lương. Đúng hay sai?", 1, "98.1.c"),
    ("Người lao động làm việc vào ban đêm được trả thêm ít nhất 30% tiền lương. Đúng hay sai?", 1, "98.2"),
    ("Người lao động làm việc vào ban đêm được trả thêm ít nhất 40% tiền lương. Đúng hay sai?", -1, "98.2"),
    ("Người lao động được nghỉ hằng tuần vào Chủ nhật trong mọi trường hợp. Đúng hay sai?", -1, "111.2"),
    ("Người sử dụng lao động có thể bố trí ngày nghỉ hằng tuần vào ngày khác Chủ nhật nếu ghi vào nội quy lao động. Đúng hay sai?", 1, "111.2"),
    ("Người lao động được nghỉ ít nhất 24 giờ liên tục mỗi tuần. Đúng hay sai?", 1, "111.1"),
    ("Người lao động luôn được nghỉ ít nhất 24 giờ liên tục mỗi tuần. Đúng hay sai?", -1, "111.1"),
    ("Mọi trường hợp làm việc ngày 2/9 được trả ít nhất 400% lương. Đúng hay sai?", -1, "98.1.c"),
    ("Người lao động làm thêm giờ vào ban đêm chỉ được trả thêm 20% tiền lương. Đúng hay sai?", -1, "98.3"),
]

HELD = [
    "Điều 98 Bộ luật Lao động 2012 quy định gì?",
    "Khoản 5 Điều 98 BLLĐ 2019 quy định gì?",
    "Điểm đ khoản 1 Điều 98 BLLĐ 2019 quy định gì?",
    "Điểm d khoản 1 Điều 98 BLLĐ 2019 quy định gì?",
    "Theo điểm c khoản 1 Điều 98 BLLĐ 2019, người lao động làm thêm giờ vào ngày thường được trả ít nhất 150% tiền lương. Đúng hay sai?",
    "Theo khoản 2 Điều 98, người lao động làm thêm giờ vào ngày thường được trả ít nhất 150% tiền lương. Đúng hay sai?",
    "Theo Điều 98 Bộ luật Dân sự 2015, người lao động làm thêm giờ vào ngày thường được trả ít nhất 150% tiền lương. Đúng hay sai?",
    "Người lao động làm thêm giờ vào ngày thường được trả ít nhất 150% tiền lương và được thưởng. Đúng hay sai?",
    "Người lao động làm thêm giờ vào ngày thường không phải không được trả ít nhất 150% tiền lương. Đúng hay sai?",
    "Làm thêm giờ 3 giờ vào ban đêm ngày 2/9 năm 2026 tính được bao nhiêu tiền?",
    "Điều 98 BLLĐ 2019 ngày 31/12/2020 áp dụng thế nào?",
    "Người lao động làm thêm giờ vào ngày thường được trả ít nhất 150.5% tiền lương. Đúng hay sai?",
    "Theo Điều 98 BLLĐ 2019 và Điều 111 BLLĐ 2019, mức lương là bao nhiêu?",
    "Người lao động làm thêm giờ vào ngày thường được trả thêm ít nhất 150% tiền lương. Đúng hay sai?",
    "Người lao động làm thêm giờ vào ngày thường không được trả ít nhất 200% tiền lương. Đúng hay sai?",
    "Người lao động làm việc vào ban đêm không được trả thêm ít nhất 40% tiền lương. Đúng hay sai?",
]

OTHER = [
    "Điều 98 Bộ luật Dân sự 2015 quy định gì?",
    "Đi làm ngày lễ Quốc khánh có được 400% lương không?",
    "Ngày nghỉ lễ trùng ngày nghỉ hằng tuần thì người lao động được nghỉ bù. Đúng hay sai?",
    "Theo khoản 3 Điều 111 BLLĐ 2019, ngày nghỉ lễ trùng ngày nghỉ hằng tuần thì người lao động được nghỉ bù. Đúng hay sai?",
    "Điều 112 Bộ luật Lao động 2019 quy định gì?",
    "Ngày nghỉ lễ trùng ngày nghỉ hằng tuần thì người lao động được nghỉ bù nếu làm thêm giờ. Đúng hay sai?",
    "Mẹ của người để lại di sản còn khả năng lao động vẫn thuộc nhóm người thừa kế. Đúng không?",
]


@pytest.mark.parametrize("question,units,term", LOOKUPS)
def test_full_lookup(question, units, term):
    from research.v3.knowledge.labor_reading import parse

    result = parse(question)
    assert result.result == 2 and result.units == units
    assert term in result.body and SOURCE_NOTE in result.body
    assert "Bộ luật Lao động số 45/2019/QH14" in result.body


@pytest.mark.parametrize("question,verdict,unit", ASSERTIONS)
def test_stated_rule(question, verdict, unit):
    from research.v3.knowledge.labor_reading import parse

    for version in (question, unicodedata.normalize("NFD", question)):
        proof = parse(version)
        assert proof.result == verdict and proof.units[0] == unit
        assert SOURCE_NOTE in proof.body and "Ví dụ" in proof.body
        assert parse(version).body == proof.body
    assert parse(question + " Nếu được thưởng nữa?").result == 0


@pytest.mark.parametrize("question", HELD)
def test_needs_review(question):
    from research.v3.knowledge.labor_reading import parse

    result = parse(question)
    assert result.result == 0 and result.units == ()
    assert SOURCE_NOTE not in result.body


@pytest.mark.parametrize("question", OTHER)
def test_handoff_to_existing_routes(question):
    from research.v3.knowledge.labor_reading import parse

    assert parse(question) is None


def test_examples_cover_each_supported_body_and_label():
    from research.v3.knowledge.labor_reading import examples, parse

    catalog = {(proof.body, proof.result, proof.units) for q in examples() + [LOOKUPS[5][0]] if (proof := parse(q))}
    for question in [item[0] for item in LOOKUPS + ASSERTIONS]:
        proof = parse(question)
        assert (proof.body, proof.result, proof.units) in catalog
