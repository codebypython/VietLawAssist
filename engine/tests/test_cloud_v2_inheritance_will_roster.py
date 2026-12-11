"""AUTO controls for an unresolved kỷ phần under Article 644."""
import pytest

from engine.tests.test_cloud_v2_inheritance_e_estate import api, ask, assert_shares, assert_will_clarification, corpus


@pytest.mark.parametrize(("ability", "shares"), [
    ("", None),
    ("Anh Khoa có khả năng lao động. ", {"Tuyết": 300_000_000, "Mộc": 600_000_000}),
    ("Anh Khoa không có khả năng lao động. ", {"Tuyết": 300_000_000, "Khoa": 300_000_000, "Mộc": 300_000_000}),
    ("Bà Mộc có khả năng lao động. ", None),
])
def test_adult_child_ability_is_not_inferred_from_age_or_another_person(api, ability, shares):
    body = ask(api, "Ông Phú qua đời. Di sản ròng của ông Phú là 900 triệu đồng. "
                    "Hàng thừa kế thứ nhất chỉ còn vợ là bà Tuyết và con trai là anh Khoa (31 tuổi). "
                    "Ông Phú lập di chúc hợp pháp để lại toàn bộ di sản cho bà Mộc. "
                    + ability + "Hãy giải bài chia di sản thừa kế của ông Phú.")
    if shares is None:
        fields = assert_will_clarification(body)
        assert "khả năng lao động của khoa" in fields and "điều 644" in fields
    else:
        assert_shares(body, shares)


@pytest.mark.parametrize(("relative", "awards"), [
    ("Chưa rõ cha mẹ của ông Phú còn sống khi mở thừa kế hay không. ", None),
    ("Hàng thừa kế thứ nhất gồm vợ là bà Tuyết và bố đẻ của ông Phú là ông Sáng. ",
     {"Tuyết": 300_000_000, "Sáng": 300_000_000, "Mộc": 300_000_000}),
    ("Chưa rõ cha mẹ của bà Mộc còn sống hay không. ", {"Tuyết": 600_000_000, "Mộc": 300_000_000}),
    ("", {"Tuyết": 600_000_000, "Mộc": 300_000_000}),
])
def test_roster_uncertainty_is_about_the_person_opening_the_estate(api, relative, awards):
    body = ask(api, "Ông Phú qua đời. Di sản ròng của ông Phú là 900 triệu đồng. "
                    "Vợ là bà Tuyết. " + relative +
                    "Ông Phú lập di chúc hợp pháp để lại toàn bộ di sản cho bà Mộc. "
                    "Hãy giải bài chia di sản thừa kế của ông Phú.")
    if awards is None:
        fields = assert_will_clarification(body)
        assert "cha mẹ" in fields and "điều 644" in fields
    else:
        assert_shares(body, awards)


def test_open_roster_inside_sentence_prevents_calculation(api):
    body = ask(api, "Bà Sương mất. Di sản ròng 810 triệu đồng. Bà Sương lập di chúc hợp pháp "
                    "để lại toàn bộ di sản cho bà Nhàn. Hàng thừa kế thứ nhất gồm chồng là ông Châu "
                    "và có thể còn người khác. Hãy chia di sản.")
    fields = assert_will_clarification(body)
    assert "hàng thừa kế thứ nhất" in fields and "điều 644" in fields


def test_only_beneficiary_is_the_adult_child_and_capacity_cannot_change_share(api):
    body = ask(api, "Ông Sơn mất. Di sản ròng 510 triệu đồng. "
                    "Hàng thừa kế thứ nhất chỉ còn con gái là chị Cẩm (29 tuổi). "
                    "Ông Sơn lập di chúc hợp pháp để lại toàn bộ di sản cho chị Cẩm. Hãy chia di sản.")
    assert_shares(body, {"Cẩm": 510_000_000})


def test_intestacy_does_not_depend_on_adult_child_work_ability(api):
    body = ask(api, "Bà Hường mất, không để lại di chúc. Di sản ròng 480 triệu đồng. "
                    "Hàng thừa kế thứ nhất chỉ còn chồng là ông Dần và con gái là chị Quế (29 tuổi). Hãy chia di sản.")
    assert_shares(body, {"Dần": 240_000_000, "Quế": 240_000_000})

def test_uncertain_relatives_of_another_person_in_same_sentence_are_irrelevant(api):
    body = ask(api, "Bà Phương mất. Di sản ròng 930 triệu đồng. Bà Phương lập di chúc hợp pháp "
                    "để lại toàn bộ di sản cho ông Dũng. Hàng thừa kế thứ nhất chỉ còn chồng là ông Phát, "
                    "còn cha mẹ của ông Dũng chưa rõ còn sống hay không. Hãy chia di sản của bà Phương.")
    assert_shares(body, {"Phát": 620_000_000, "Dũng": 310_000_000})


def test_explicitly_competing_child_capacity_claims_are_not_used(api):
    body = ask(api, "Ông Lịch mất. Di sản ròng 810 triệu đồng. Ông Lịch lập di chúc hợp pháp "
                    "để lại toàn bộ di sản cho bà Huyên. Hàng thừa kế thứ nhất chỉ còn con trai Hoạt (23 tuổi). "
                    "Anh Hoạt có khả năng lao động. Anh Hoạt không có khả năng lao động. Hãy chia di sản.")
    fields = assert_will_clarification(body)
    assert "thống nhất" in fields and "khả năng lao động của hoạt" in fields
