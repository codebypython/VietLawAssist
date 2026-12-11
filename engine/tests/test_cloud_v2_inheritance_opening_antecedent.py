"""Check estate-opening anchors, child-of-heir ownership, and dated ages."""
import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


OPEN = "Ông Sử qua đời ngày 7 tháng 2 năm 2024, không để lại di chúc. Vợ là Yến. "
ROSTER = "Ông Sử có hai người con là Khôi và Hạnh, cả hai còn sống lúc mở thừa kế. "
FIRST = "Chỉ chia di sản của ông Sử."
NET = "Di sản ròng là 915 triệu đồng. "
LATER_INLINE = "Vài tháng sau đó, Khôi qua đời và để lại hai người con là Bông và Vũ. "
LATER_PRONOUN = "Khôi mất ngày 8 tháng 6 năm 2024. Người con này có hai con là Bông và Vũ. "
WILL_PREFIX = "Ông Nhân qua đời ngày 10 tháng 5 năm 2024. Vợ là Bích. Tài sản riêng 630 triệu đồng. "
WILL = "Ông Nhân lập di chúc hợp pháp cho ông Lâm hưởng toàn bộ di sản. Chia di sản."


class NoModel:
    async def stream_chat(self, **kwargs):
        raise AssertionError("Expected deterministic inheritance handling")
        yield  # pragma: no cover


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    path = tmp_path_factory.mktemp("inheritance-antecedent") / "law.db"
    build_vietlaw_db(path)
    return path


@pytest.fixture(params=[False, True])
def client(corpus, tmp_path, request):
    config = CloudV2Settings(
        corpus_db_path=corpus, sessions_db_path=tmp_path / "sessions.db", load_neural_models=False,
        inheritance_follow_up=request.param,
    )
    with TestClient(create_app(settings=config, llm_client=NoModel())) as c:
        yield c


def ask(client, q):
    r = client.post("/api/v1/chat", json={"query": q, "stream": False})
    assert r.status_code == 200
    return r.json()


def awards(out):
    assert out["telemetry"]["answer_source"] == "symbolic"
    return {
        row["heir_name"]: (row["exact_fraction"], row["amount_vnd"])
        for row in out["symbolic_anchor"]["structured_table"] if row["amount_vnd"]
    }


@pytest.mark.parametrize("following", [LATER_INLINE, LATER_PRONOUN])
def test_first_opening_preserves_each_live_child_and_excludes_their_children(client, following):
    out = ask(client, OPEN + NET + ROSTER + following + FIRST)
    assert awards(out) == {name: ("1/3", 305_000_000) for name in ("Yến", "Khôi", "Hạnh")}
    assert out["symbolic_anchor"]["scope"] == "first_estate_only"
    assert not any("652" in cite for cite in out["symbolic_anchor"]["citations"])


@pytest.mark.parametrize("reverse_net", [
    "915 triệu đồng di sản ròng. ",
    "915 triệu đồng (di sản ròng). ",
    "915 triệu đồng, di sản ròng của ông Sử. ",
])
def test_reverse_appositive_keeps_the_stated_net_amount(client, reverse_net):
    out = ask(client, OPEN + reverse_net + "Con gái Hạnh. Chia di sản.")
    assert awards(out) == {"Yến": ("1/2", 457_500_000), "Hạnh": ("1/2", 457_500_000)}
    assert out["symbolic_anchor"]["estate_input"]["amount_vnd"] == 915_000_000


def test_unresolved_second_estate_reports_named_first_shares_only(client):
    out = ask(client, OPEN + NET + ROSTER + LATER_PRONOUN + "Cuối cùng ai được hưởng cả hai di sản?")
    assert out["telemetry"]["answer_source"] == "clarification"
    assert out["symbolic_anchor"] is None
    progress = out["provenance"]["inheritance_progress"]
    assert progress["pending_second_estates"] == ["Khôi"]
    assert {row["heir_name"]: row["amount_vnd"] for row in progress["first_estate_shares"]} == {
        name: 305_000_000 for name in ("Yến", "Khôi", "Hạnh")
    }
    assert all(word in out["answer"] for word in ("di sản thứ hai", "di chúc", "nợ", "người thừa kế"))
    assert all(word + ":" not in out["answer"] for word in ("Bông", "Vũ"))


def test_relative_delay_without_opening_antecedent_does_not_determine_order(client):
    out = ask(client, OPEN + NET + ROSTER + "Bác Chí nhập viện. " + LATER_INLINE + FIRST)
    assert out["symbolic_anchor"] is None
    assert out["telemetry"]["outcome"] == "clarification"
    assert "Khôi" in out["answer"] and all(t in out["answer"] for t in ("trước", "cùng", "sau"))


def test_stated_group_survival_conflicts_with_a_preopening_death_date(client):
    out = ask(client, OPEN + NET + ROSTER + "Khôi mất ngày 5 tháng 2 năm 2024. Chia di sản.")
    assert out["symbolic_anchor"] is None
    assert out["telemetry"]["answer_source"] == "clarification"
    assert "Khôi" in out["answer"] and "còn sống" in out["answer"]


@pytest.mark.parametrize("birth,minor", [("11 tháng 5 năm 2006", True), ("10 tháng 5 năm 2006", False)])
def test_age_is_measured_at_the_opening_not_by_year_subtraction(client, birth, minor):
    detail = ("Con trai Yên. Yên sinh ngày " + birth + ". "
              + ("" if minor else "Yên có khả năng lao động. "))
    out = ask(client, WILL_PREFIX + detail + WILL)
    actual = {k: v for k, (_, v) in awards(out).items()}
    assert actual == ({"Bích": 210_000_000, "Yên": 210_000_000, "Lâm": 210_000_000}
                      if minor else {"Bích": 210_000_000, "Lâm": 420_000_000})


def test_stated_age_conflicting_with_birth_and_opening_date_stops_award(client):
    out = ask(client, WILL_PREFIX + "Con trai Yên (18 tuổi). Yên sinh ngày 11/05/2006. " + WILL)
    assert out["symbolic_anchor"] is None
    assert out["telemetry"]["answer_source"] == "clarification"
    assert "Yên" in out["answer"] and "tuổi" in out["answer"]



def test_second_member_with_honorific_is_not_a_new_owner_for_the_first_estate(client):
    out = ask(client, OPEN + "915 triệu đồng, di sản ròng của ông Sử. " + ROSTER
              + "Chị Hạnh qua đời ngày 8 tháng 6 năm 2024. Người con này có hai con là Bông và Vũ. " + FIRST)
    assert awards(out) == {name: ("1/3", 305_000_000) for name in ("Yến", "Khôi", "Hạnh")}


def test_named_opening_owner_can_state_reverse_net_in_the_same_sentence(client):
    out = ask(client, OPEN + "Ông Sử để lại 915 triệu đồng di sản ròng. Con gái Hạnh. Chia di sản.")
    assert awards(out)["Hạnh"] == ("1/2", 457_500_000)


def test_ordinary_debt_close_to_the_net_label_is_not_used_as_stated_net(client):
    out = ask(client, OPEN + "Nợ riêng 60 triệu đồng. Tài sản riêng 660 triệu đồng. "
              "Con gái Hạnh. Tính di sản ròng và chia di sản.")
    assert awards(out) == {"Yến": ("1/2", 300_000_000), "Hạnh": ("1/2", 300_000_000)}
    assert "estate_input" not in out["symbolic_anchor"]
