"""AUTO regression for ownership of testamentary statements."""
import pytest

from engine.tests.test_cloud_v2_inheritance_e_estate import api, ask, assert_shares, assert_will_clarification, corpus


OPENING = "Ông Tín qua đời. Di sản ròng của ông Tín là 990 triệu đồng. "
ROSTER = "Hàng thừa kế thứ nhất chỉ còn vợ là bà Nguyệt. "
OWNER_WILL = "Ông Tín lập di chúc hợp pháp để lại toàn bộ di sản cho bà San."
OTHER_WILL = "Bà Trà lập di chúc hợp pháp để lại toàn bộ di sản cho ông Nhã."
OTHER_DENIAL = "Bà Nguyệt không lập di chúc."
ASK = " Hãy chia di sản của ông Tín."


@pytest.mark.parametrize("statement", [OTHER_WILL, OTHER_DENIAL])
@pytest.mark.parametrize("before_opening", [False, True])
def test_other_persons_will_statement_never_entitles_someone_in_this_estate(api, statement, before_opening):
    query = f"{statement} {OPENING}{ROSTER}" if before_opening else f"{OPENING}{ROSTER}{statement}"
    fields = assert_will_clarification(ask(api, query + ASK))
    assert "di chúc" in fields and "người để lại di sản" in fields


@pytest.mark.parametrize("append", ["", OTHER_WILL, OTHER_DENIAL])
def test_bound_will_keeps_the_beneficiary_and_share(api, append):
    body = ask(api, f"{OPENING}{ROSTER}{OWNER_WILL} {append}{ASK}")
    assert_shares(body, {"Nguyệt": 660_000_000, "San": 330_000_000})


def test_adjacent_testators_same_sentence_are_separated(api):
    clause = OWNER_WILL.rstrip(".") + ", còn bà Trà lập di chúc hợp pháp để lại toàn bộ di sản cho ông Nhã."
    body = ask(api, f"{OPENING}{ROSTER}{clause}{ASK}")
    assert_shares(body, {"Nguyệt": 660_000_000, "San": 330_000_000})


def test_scoped_no_will_wins_over_a_foreign_will(api):
    body = ask(api, "Ông Tín qua đời, không lập di chúc. Di sản ròng 990 triệu đồng. "
                    + ROSTER + OTHER_WILL + ASK)
    assert_shares(body, {"Nguyệt": 990_000_000})


def test_ambiguous_pronoun_does_not_set_testator(api):
    body = ask(api, f"{OPENING}{ROSTER}Bà Trà trao giấy cho bà Nguyệt. "
                    f"Bà lập di chúc hợp pháp để lại toàn bộ di sản cho ông Nhã.{ASK}")
    fields = assert_will_clarification(body)
    assert any(part in fields for part in ("người lập di chúc", "người để lại di sản"))


def test_owner_and_will_validity_must_both_be_bound(api):
    body = ask(api, f"{OPENING}{ROSTER}Ông Tín lập di chúc cho bà San hưởng toàn bộ di sản. {OTHER_WILL}{ASK}")
    fields = assert_will_clarification(body)
    assert "di chúc hợp pháp" in fields


def test_conflicting_will_facts_for_same_owner_need_clarification(api):
    body = ask(api, f"{OPENING}{ROSTER}Ông Tín không lập di chúc. {OWNER_WILL}{ASK}")
    fields = assert_will_clarification(body)
    assert "di chúc" in fields

def test_another_person_of_same_title_interrupts_pronoun_reference(api):
    body = ask(api, "Bà Quỳnh mất. Di sản ròng 750 triệu đồng. Hàng thừa kế thứ nhất chỉ còn chồng là ông Hậu. "
                    "Bà Quỳnh có giấy tờ của bà Lựu. Bà lập di chúc hợp pháp cho ông Đức hưởng toàn bộ di sản. "
                    "Hãy chia di sản của bà Quỳnh.")
    fields = assert_will_clarification(body)
    assert "người lập di chúc" in fields

@pytest.mark.parametrize("detail", [
    "Di chúc hợp pháp của bà Trà để lại toàn bộ di sản cho ông Nhã.",
    "Không có di chúc của bà Trà.",
])
def test_possessive_will_of_other_person_cannot_supply_owners_will(api, detail):
    body = ask(api, f"{OPENING}{ROSTER}{detail}{ASK}")
    assert "di chúc" in assert_will_clarification(body)


def test_valid_owner_will_survives_extra_possessive_source(api):
    body = ask(api, f"{OPENING}{ROSTER}Di chúc hợp pháp của bà Trà để lại toàn bộ di sản cho ông Nhã. "
                    f"{OWNER_WILL}{ASK}")
    assert_shares(body, {"Nguyệt": 660_000_000, "San": 330_000_000})


def test_hypothetical_valid_will_does_not_commit_the_solver(api):
    body = ask(api, f"{OPENING}{ROSTER}Ông Tín có thể đã lập di chúc hợp pháp cho bà San hưởng toàn bộ di sản.{ASK}")
    assert "di chúc hợp pháp" in assert_will_clarification(body)
