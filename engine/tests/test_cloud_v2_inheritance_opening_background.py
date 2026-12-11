"""Preserve an estate owner across bounded background clauses."""
import pytest

from engine.tests.test_cloud_v2_inheritance_e_estate import api, ask, assert_will_clarification, corpus
from engine.tests.test_cloud_v2_legal_reliability import slot_cases


BACKGROUND = "Bà Sương sống độc thân, cha mẹ đều đã mất, không có con"
NO_HEIRS = "không còn bất kỳ người thân thích nào thuộc ba hàng thừa kế"
PROPERTY = "để lại tài sản riêng 500 triệu đồng"


def assert_escheat(body, amount):
    assert body["telemetry"]["answer_source"] == "symbolic", body["answer"]
    anchor = body["symbolic_anchor"]
    assert anchor["status"] == "VERIFIED"
    assert anchor["structured_table"] == []
    assert anchor["state_escheat_622_vnd"] == amount
    assert "Điều 622" in body["answer"]


def test_suong_original_fixture_over_auto(api, slot_cases):
    query = slot_cases["W4_INH_09"]["query"]
    assert_escheat(ask(api, query), 500_000_000)


def test_same_subject_different_name_and_death_verb(api):
    body = ask(api, "Anh Lâm đã ly hôn, cha mẹ đều mất, không có con, "
               + NO_HEIRS + ", để lại tài sản riêng 540 triệu đồng và tử vong mà không lập di chúc.")
    assert_escheat(body, 540_000_000)


def test_same_subject_without_a_closed_roster_asks_for_heirs(api):
    body = ask(api, BACKGROUND + ", " + PROPERTY + " và chết không để lại di chúc.")
    assert "danh sách người thừa kế" in assert_will_clarification(body)


@pytest.mark.parametrize("ending", [
    "còn bà Mai chết không lập di chúc.",
    "còn bà Mai lập di chúc hợp pháp cho bà Tuyết hưởng toàn bộ di sản.",
    "và chết, còn bà Mai lập di chúc hợp pháp cho bà Tuyết hưởng toàn bộ di sản.",
    "và chết, bà Mai chăm sóc người thân từ trước nên không lập di chúc.",
    "và chết, Mai chăm sóc người thân từ trước nên không lập di chúc.",
])
def test_does_not_attach_a_second_subjects_actions_to_the_first_estate(api, ending):
    query = BACKGROUND + ", " + NO_HEIRS + ", " + PROPERTY + " " + ending + " Hãy chia di sản của bà Sương."
    assert "di chúc" in assert_will_clarification(ask(api, query))
