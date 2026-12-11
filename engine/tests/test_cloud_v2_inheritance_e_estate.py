"""AUTO regression for explicitly stated matrimonial property and estate deductions."""

from fastapi.testclient import TestClient
import pytest

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


class NoModel:
    async def stream_chat(self, **kwargs):
        pytest.fail("This AUTO request must be resolved by the deterministic route")
        yield  # pragma: no cover


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    path = tmp_path_factory.mktemp("e-inheritance") / "corpus.db"
    build_vietlaw_db(path)
    return path


@pytest.fixture
def api(corpus, tmp_path):
    settings = CloudV2Settings(
        corpus_db_path=corpus,
        sessions_db_path=tmp_path / "sessions.db",
        load_neural_models=False,
        inheritance_follow_up=True,
        inheritance_slot_pilot=False,
    )
    with TestClient(create_app(settings=settings, llm_client=NoModel())) as client:
        yield client


def ask(api, query):
    response = api.post("/api/v1/chat", json={
        "query": query, "archetype_mode": "AUTO", "stream": False,
    })
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "CIVIL_INHERIT"
    return body


def assert_shares(body, expected):
    assert body["telemetry"]["answer_source"] == "symbolic", body["answer"]
    rows = body["symbolic_anchor"]["structured_table"]
    assert {row["heir_name"]: row["amount_vnd"] for row in rows if row["amount_vnd"]} == expected


def test_joint_matrimonial_property_only_contributes_the_decedents_half(api):
    body = ask(api, "Ông Sang và bà Hạnh có tài sản chung hợp nhất trị giá 2,4 tỷ đồng. "
                    "Ông Sang mất không để lại di chúc. Hàng thừa kế thứ nhất còn vợ là bà Hạnh, "
                    "hai con đã thành niên (anh Nghĩa, chị Thu) và mẹ ruột của ông Sang là bà Sim. "
                    "Hãy chia di sản của ông Sang.")
    assert_shares(body, {"Hạnh": 300_000_000, "Nghĩa": 300_000_000,
                         "Thu": 300_000_000, "Sim": 300_000_000})


def test_named_creditor_does_not_hide_a_private_debt(api):
    body = ask(api, "Bà Hạ có tài sản riêng trị giá 930 triệu đồng, mất không để lại di chúc. "
                    "Bà Hạ còn nợ riêng ngân hàng 90 triệu đồng. Chi phí mai táng hợp lý hết 60 triệu đồng. "
                    "Hàng thừa kế thứ nhất còn chồng là ông Hoàn và hai con thành niên (Lý, Tài). "
                    "Hãy chia di sản của bà Hạ.")
    assert_shares(body, {"Hoàn": 260_000_000, "Lý": 260_000_000, "Tài": 260_000_000})


def test_zero_funeral_cost_and_full_fixed_bequest_still_leave_mandatory_shares(api):
    body = ask(api, "Ông Thuận có tài sản riêng 1,35 tỷ đồng, không có nợ và không mất chi phí mai táng. "
                    "Ông Thuận lập di chúc hợp pháp để lại toàn bộ 1,35 tỷ đồng cho bạn thân là ông Sỹ. "
                    "Khi ông Thuận mất, hàng thừa kế thứ nhất còn vợ là bà Hương và con trai "
                    "chưa thành niên là bé Phú (12 tuổi). Hãy chia di sản của ông Thuận.")
    assert_shares(body, {"Hương": 450_000_000, "Phú": 450_000_000, "Sỹ": 450_000_000})
    rows = {row["heir_name"]: row for row in body["symbolic_anchor"]["structured_table"]}
    assert rows["Hương"]["forced_heir_644_topup_vnd"] == 450_000_000
    assert rows["Phú"]["forced_heir_644_topup_vnd"] == 450_000_000
    assert rows["Sỹ"]["forced_heir_644_topup_vnd"] == 0


def test_a_bank_named_without_amount_still_requires_clarification(api):
    body = ask(api, "Ông Tầm có tài sản riêng 570 triệu đồng, mất không để lại di chúc. "
                    "Ông Tầm còn nợ riêng ngân hàng nhưng chưa biết số tiền. "
                    "Hàng thừa kế thứ nhất còn vợ là Vân và con trai Đạt. Hãy chia di sản.")
    assert body["telemetry"]["outcome"] == "clarification"
    assert body["symbolic_anchor"] is None
    assert "số tiền nợ riêng" in body["answer"]

def test_joint_property_of_two_other_people_cannot_be_the_decedents_estate(api):
    body = ask(api, "Ông Sáu mất không để lại di chúc. Ông Phi và bà Hiền có tài sản chung hợp nhất "
                    "trị giá 2,5 tỷ đồng. Hàng thừa kế thứ nhất của ông Sáu còn vợ là bà Lan. "
                    "Hãy chia di sản của ông Sáu.")
    assert body["telemetry"]["outcome"] == "clarification"
    assert body["symbolic_anchor"] is None


def test_conflicting_funeral_cost_statements_cannot_change_the_shares(api):
    body = ask(api, "Ông Sáu mất không để lại di chúc. Tài sản riêng trị giá 660 triệu đồng. "
                    "Không phát sinh chi phí mai táng. Chi phí mai táng hợp lý hết 30 triệu đồng. "
                    "Vợ là bà Lan. Hãy chia di sản của ông Sáu.")
    assert body["telemetry"]["outcome"] == "clarification"
    assert body["symbolic_anchor"] is None


def test_full_will_with_conflicting_stated_value_requires_clarification(api):
    body = ask(api, "Ông Sáng qua đời. Ông Sáng có tài sản riêng 840 triệu đồng. "
                    "Vợ là bà Lụa. Ông Sáng lập di chúc hợp pháp để lại toàn bộ 630 triệu đồng "
                    "cho người bạn thân là ông Dũng. Hãy chia di sản của ông Sáng.")
    assert body["telemetry"]["outcome"] == "clarification"
    assert body["symbolic_anchor"] is None
    assert "toàn bộ" in body["answer"]


def test_full_will_compensates_only_eligible_relatives(api):
    body = ask(api, "Ông Thuận có tài sản riêng 1,35 tỷ đồng, không có nợ và không mất chi phí mai táng. "
                    "Ông Thuận lập di chúc hợp pháp để lại toàn bộ 1,35 tỷ đồng cho ông Sỹ. "
                    "Khi ông Thuận mất, hàng thừa kế thứ nhất còn vợ là bà Hương, "
                    "con trai chưa thành niên là bé Phú (12 tuổi) và con gái là chị Tâm (29 tuổi). "
                    "Chị Tâm có khả năng lao động. Hãy chia di sản của ông Thuận.")
    assert_shares(body, {"Hương": 300_000_000, "Phú": 300_000_000, "Sỹ": 750_000_000})
