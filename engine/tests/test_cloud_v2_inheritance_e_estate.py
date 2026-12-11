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


def assert_will_clarification(body):
    assert body["telemetry"]["outcome"] == "clarification", body["answer"]
    assert body["telemetry"]["answer_source"] == "clarification"
    assert body["symbolic_anchor"] is None and not body["telemetry"]["raw_llm_used"]
    fields = body["telemetry"]["extraction_missing_fields"]
    assert fields and all(field in body["answer"] for field in fields)
    return " ".join(fields).casefold()


def test_will_clarification_disclosed_multi_gap_regression(api):
    body = ask(api, "Ông Hùng mất để lại tài sản riêng 900 triệu đồng và lập di chúc cho cháu Minh "
                    "(14 tuổi) hưởng toàn bộ di sản. Hãy chia di sản thừa kế của ông Hùng.")
    fields = assert_will_clarification(body)
    assert "di chúc hợp pháp" in fields
    assert "nghĩa vụ tài sản" in fields and "chi phí mai táng" in fields
    assert "điều 644" in fields and "có hay không" in fields
    assert "tuổi của minh" not in fields and "14 tuổi" not in fields
    assert "được hưởng" not in body["answer"].casefold()


def test_will_clarification_skips_already_stated_net_and_first_order(api):
    body = ask(api, "Ông Định mất, di sản ròng 960 triệu đồng. Ông Định lập di chúc cho ông Tấn "
                    "hưởng toàn bộ di sản. Hàng thừa kế thứ nhất gồm vợ là bà Thúy và con gái "
                    "chưa thành niên là bé Lê (10 tuổi). Hãy chia di sản.")
    fields = assert_will_clarification(body)
    assert "di chúc hợp pháp" in fields
    assert "nghĩa vụ tài sản" not in fields and "mai táng" not in fields
    assert "điều 644" not in fields


def test_will_clarification_keeps_only_unknown_expense(api):
    body = ask(api, "Bà Thu mất, có tài sản riêng 840 triệu đồng và không có nợ. Bà Thu lập di chúc "
                    "cho bà Hảo hưởng toàn bộ di sản. Không còn người hàng thừa kế thứ nhất. Hãy chia di sản.")
    fields = assert_will_clarification(body)
    assert "di chúc hợp pháp" in fields and "chi phí mai táng" in fields
    assert "nghĩa vụ tài sản" not in fields and "điều 644" not in fields


def test_valid_will_without_roster_requests_relevant_facts_only(api):
    body = ask(api, "Bà Thanh mất, có tài sản riêng 870 triệu đồng và nợ riêng 90 triệu đồng. "
                    "Bà Thanh lập di chúc hợp pháp cho bà Loan hưởng toàn bộ di sản. Hãy chia di sản.")
    fields = assert_will_clarification(body)
    assert "điều 644" in fields and "chi phí mai táng" in fields
    assert "di chúc hợp pháp" not in fields and "nghĩa vụ tài sản" not in fields


def test_will_clarification_asks_only_capacity_for_stated_adult_child(api):
    body = ask(api, "Ông Quý mất, di sản ròng 960 triệu đồng. Ông Quý lập di chúc cho bà Lan "
                    "hưởng toàn bộ di sản. Hàng thừa kế thứ nhất gồm vợ là bà Linh và con trai "
                    "là anh Lâm (27 tuổi). Hãy chia di sản.")
    fields = assert_will_clarification(body)
    assert "di chúc hợp pháp" in fields
    assert "khả năng lao động của lâm" in fields and "điều 644" in fields
    assert "tuổi của lâm" not in fields and "chi phí mai táng" not in fields


def test_completed_will_clarification_still_solves_with_exact_shares(api):
    body = ask(api, "Ông Định mất, di sản ròng 960 triệu đồng. Ông Định lập di chúc hợp pháp "
                    "cho ông Tấn hưởng toàn bộ di sản. Hàng thừa kế thứ nhất gồm vợ là bà Thúy "
                    "và con gái chưa thành niên là bé Lê (10 tuổi). Hãy chia di sản.")
    assert_shares(body, {"Thúy": 320_000_000, "Lê": 320_000_000, "Tấn": 320_000_000})
    rows = body["symbolic_anchor"]["structured_table"]
    assert sum(row["amount_vnd"] for row in rows) == 960_000_000
    assert not body["telemetry"]["raw_llm_used"]




def test_will_clarification_does_not_repeat_work_ability_in_child_details(api):
    body = ask(api, "Ông Quý mất, di sản ròng 960 triệu đồng. Ông Quý lập di chúc cho bà Lan "
                    "hưởng toàn bộ di sản. Hàng thừa kế thứ nhất gồm vợ là bà Linh và con trai "
                    "là anh Lâm (27 tuổi, có khả năng lao động). Hãy chia di sản.")
    fields = assert_will_clarification(body)
    assert "di chúc hợp pháp" in fields and "khả năng lao động" not in fields


def test_will_clarification_preserves_an_explicitly_incomplete_roster(api):
    body = ask(api, "Bà Lành mất, di sản ròng 780 triệu đồng. Bà Lành lập di chúc cho ông Sơn "
                    "hưởng toàn bộ di sản. Hàng thừa kế thứ nhất gồm chồng là ông Vân, "
                    "chưa rõ cha mẹ còn sống hay không. Hãy chia di sản.")
    fields = assert_will_clarification(body)
    assert "di chúc hợp pháp" in fields
    assert "người khác thuộc diện hưởng bắt buộc theo điều 644" in fields
    assert "tên người phối ngẫu" not in fields
