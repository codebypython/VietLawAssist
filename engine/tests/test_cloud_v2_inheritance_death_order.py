"""Death order gates must run through the normal inheritance chat route."""
import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


OPENING = "Bà Tường qua đời, không để lại di chúc. Tài sản riêng 654 triệu. Chồng là Huy. "
DATED_OPENING = OPENING.replace("qua đời,", "qua đời ngày 18/04/2024,")
CHILD_BRANCH = "Con trai Luân (Luân có một con là Đan). "
ASK = "Chia di sản."


class NoModel:
    async def stream_chat(self, **kwargs):
        raise AssertionError("An unresolved inheritance timeline must not reach the LLM")
        yield  # pragma: no cover


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    file = tmp_path_factory.mktemp("death-order") / "corpus.db"
    build_vietlaw_db(file)
    return file


@pytest.fixture(params=[False, True] if "inheritance_follow_up" in CloudV2Settings.model_fields else [False])
def client(corpus, tmp_path, request):
    settings = CloudV2Settings(corpus_db_path=corpus, sessions_db_path=tmp_path / "sessions.db",
                               load_neural_models=False, inheritance_follow_up=request.param)
    with TestClient(create_app(settings=settings, llm_client=NoModel())) as opened:
        yield opened


def ask(client, query, session="estate"):
    response = client.post("/api/v1/chat", json={
        "query": query, "session_id": session, "stream": False,
    })
    assert response.status_code == 200
    return response.json()


def amounts(result):
    assert result["telemetry"]["answer_source"] == "symbolic"
    return {
        row["heir_name"]: row["amount_vnd"]
        for row in result["symbolic_anchor"]["structured_table"]
        if row["amount_vnd"]
    }


@pytest.mark.parametrize("detail", [
    "Con trai Luân đã mất và có một con là Đan. ",
    "Con trai Luân. Luân đã qua đời. Luân có một con là Đan. ",
    CHILD_BRANCH + "Luân đã chết. ",
    CHILD_BRANCH + "Luân mất trước bà Thoa. ",
    CHILD_BRANCH + "Luân mất trước bà Tường. Luân mất sau bà Tường. ",
])
def test_missing_or_conflicting_order_stops_before_award(client, detail):
    result = ask(client, OPENING + detail + ASK)
    assert result["symbolic_anchor"] is None
    assert result["telemetry"]["outcome"] == "clarification"
    assert "Luân" in result["answer"]
    assert "trước" in result["answer"] and "cùng" in result["answer"] and "sau" in result["answer"]
    assert "327" not in result["answer"]


@pytest.mark.parametrize("predicate", [
    "Luân đã mất trước bà Tường. ",
    "Luân qua đời cùng thời điểm với bà Tường. ",
])
def test_predeceased_and_simultaneous_use_representation(client, predicate):
    result = ask(client, OPENING + CHILD_BRANCH + predicate + ASK)
    assert amounts(result) == {"Huy": 327_000_000, "Đan": 327_000_000}
    assert any("652" in c for c in result["symbolic_anchor"]["citations"])


def test_explicit_separate_descendant_statement_is_not_a_direct_child(client):
    result = ask(client, OPENING + "Con trai Luân. Luân mất trước bà Tường. Luân có một con là Đan. " + ASK)
    assert amounts(result) == {"Huy": 327_000_000, "Đan": 327_000_000}
    assert any("652" in c for c in result["symbolic_anchor"]["citations"])


@pytest.mark.parametrize("date_order", [("16/04/2024", True), ("18/04/2024", False)])
def test_calendar_dates_only_fix_order_when_the_days_differ(client, date_order):
    day, prior = date_order
    result = ask(client, DATED_OPENING + CHILD_BRANCH + f"Luân mất ngày {day}. " + ASK)
    if prior:
        assert amounts(result) == {"Huy": 327_000_000, "Đan": 327_000_000}
    else:
        assert result["symbolic_anchor"] is None
        assert "giờ" in result["answer"] or "cùng" in result["answer"]


def test_later_death_requests_second_estate_facts(client):
    r = ask(client, OPENING + CHILD_BRANCH + "Luân mất sau bà Tường. Chia cả hai di sản.")
    assert r["symbolic_anchor"] is None
    assert r["telemetry"]["outcome"] == "clarification"
    assert "di sản thứ hai" in r["answer"]
    assert all(word in r["answer"] for word in ("Luân", "di chúc", "nợ", "người thừa kế"))


def test_later_death_first_estate_only_keeps_his_first_share(client):
    r = ask(client, OPENING + CHILD_BRANCH + "Luân mất sau bà Tường. Chỉ chia di sản của bà Tường.")
    assert amounts(r) == {"Huy": 327_000_000, "Luân": 327_000_000}
    assert "di sản thứ hai" in r["answer"]
    assert {611, 613}.issubset({
        int(ref.split()[1]) for ref in r["symbolic_anchor"]["citations"] if ref.startswith("Điều ")
    })
    assert not any("652" in ref for ref in r["symbolic_anchor"]["citations"])


@pytest.mark.parametrize("unrelated", [
    "Chú của bà Tường là Bách, Bách đã mất. ",
    "Luân mất khả năng lao động. ",
])
def test_unrelated_death_or_lost_work_capacity_do_not_change_first_estate(client, unrelated):
    r = ask(client, OPENING + "Con trai Luân. " + unrelated + ASK)
    assert amounts(r) == {"Huy": 327_000_000, "Luân": 327_000_000}


def test_a_new_case_in_the_same_session_uses_its_own_facts(client):
    ask(client, OPENING + "Con trai Luân đã mất và có một con là Đan. " + ASK)
    follow = ask(client, "Ông Nghĩa qua đời, không để lại di chúc. Tài sản riêng 606 triệu. "
                 "Vợ là Sâm, con gái Hạnh. Chia di sản.")
    assert amounts(follow) == {"Sâm": 303_000_000, "Hạnh": 303_000_000}



def test_pronominal_death_does_not_default_child_to_alive(client):
    r = ask(client, OPENING + "Con trai Luân. Người con này đã qua đời. " + ASK)
    assert r["symbolic_anchor"] is None
    assert all(word in r["answer"] for word in ("tên", "trước", "cùng", "sau"))


def test_death_order_relative_to_a_different_event_is_not_opening_order(client):
    r = ask(client, OPENING + CHILD_BRANCH + "Luân mất sau bà Tường lập di chúc. Chỉ chia di sản của bà Tường.")
    assert r["symbolic_anchor"] is None
    assert all(word in r["answer"] for word in ("Luân", "trước", "cùng", "sau"))


def test_known_living_representative_is_accepted(client):
    r = ask(client, OPENING + "Con trai Luân (Luân có một con là Đan còn sống). "
            "Luân qua đời cùng lúc với bà Tường. Chia di sản.")
    assert amounts(r) == {"Huy": 327_000_000, "Đan": 327_000_000}


def test_contradictory_distribution_scope_cannot_authorize_award(client):
    r = ask(client, OPENING + CHILD_BRANCH + "Luân mất sau bà Tường. "
            "Chỉ chia di sản của bà Tường. Chia cả hai di sản.")
    assert r["symbolic_anchor"] is None
    assert "di sản thứ hai" in r["answer"]


def test_unmapped_lowercase_child_declaration_cannot_skip_death_gate(client):
    r = ask(client, OPENING + "Con trai luân đã mất. Chia di sản.")
    assert r["symbolic_anchor"] is None
    assert all(word in r["answer"] for word in ("luân", "trước", "cùng", "sau"))


@pytest.mark.parametrize("children", [
    "Luân có hai con là Đan và Sang. ",
    "Người con này có hai người con là Đan và Sang. ",
])
def test_children_of_living_heir_are_not_direct_heirs(client, children):
    r = ask(client, OPENING + "Con trai Luân còn sống. " + children + ASK)
    assert amounts(r) == {"Huy": 327_000_000, "Luân": 327_000_000}
    assert not any("652" in ref for ref in r["symbolic_anchor"]["citations"])


def test_first_order_roster_is_bound_to_its_owner_even_if_descendant_list_comes_first(client):
    r = ask(client, OPENING + "Hạ có hai con là Đan và Sang. Bà Tường có hai con là Quân và Hạ. "
            "Hạ còn sống. Chia di sản.")
    assert amounts(r) == {"Huy": 218_000_000, "Quân": 218_000_000, "Hạ": 218_000_000}


def test_unresolved_pronoun_branch_owner_does_not_create_direct_children(client):
    r = ask(client, OPENING + "Con trai Luân. Chú của bà Tường là Bách. "
            "Người này có hai con là Đan và Sang. Chia di sản.")
    assert r["symbolic_anchor"] is None
    assert r["telemetry"]["outcome"] == "clarification"
    assert "quan hệ" in r["answer"]


def test_later_death_keeps_descendants_out_of_the_original_roster(client):
    query = (
        OPENING + "Hạ có hai con là Đan và Sang. Bà Tường có hai con là Quân và Hạ. "
        "Hạ mất ngay sau khi bà Tường qua đời. Chỉ chia di sản của bà Tường."
    )
    result = ask(client, query)
    assert amounts(result) == {"Huy": 218_000_000, "Quân": 218_000_000, "Hạ": 218_000_000}
    assert "di sản thứ hai" in result["answer"]
    assert not any("652" in ref for ref in result["symbolic_anchor"]["citations"])


def test_requests_share_at_first_opening_without_requesting_second_estate(client):
    r = ask(client, OPENING + CHILD_BRANCH + "Luân mất sau bà Tường. "
            "Xác định phần hưởng của Luân ở lần mở thừa kế đầu.")
    assert amounts(r) == {"Huy": 327_000_000, "Luân": 327_000_000}
    assert r["symbolic_anchor"]["scope"] == "first_estate_only"
    assert "di sản thứ hai" in r["answer"]


def test_final_recipients_request_reports_first_shares_but_no_second_award(client):
    r = ask(client, OPENING + CHILD_BRANCH + "Luân mất sau bà Tường. "
            "Ai là người nhận phần cuối cùng ở cả hai lần chia di sản?")
    assert r["telemetry"]["outcome"] == "clarification"
    assert r["symbolic_anchor"] is None
    progress = r["provenance"]["inheritance_progress"]
    assert progress["scope"] == "first_estate_only"
    assert progress["pending_second_estates"] == ["Luân"]
    assert {a["heir_name"]: a["amount_vnd"] for a in progress["first_estate_shares"]} == {
        "Huy": 327_000_000, "Luân": 327_000_000,
    }
    assert "di sản thứ hai" in r["answer"]
    assert "Đan:" not in r["answer"]
