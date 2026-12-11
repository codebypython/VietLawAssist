"""Verify conditional Article 644 allocations through AUTO without changing locked fixtures."""
from contextlib import closing
import json
import sqlite3

import pytest

from engine.tests.test_cloud_v2_inheritance_e_estate import api, ask, assert_shares, assert_will_clarification, corpus
from engine.tests.test_cloud_v2_legal_reliability import slot_cases


READY = (
    "Ông Dũng qua đời. Di sản ròng 1,5 tỷ đồng. Ông Dũng lập di chúc hợp pháp "
    "cho ông Minh hưởng 1/2 di sản, phần còn lại không định đoạt. "
)
HEIRS = "Hàng thừa kế thứ nhất chỉ còn vợ là bà Lan và con trai Hùng (19 tuổi, khỏe mạnh). "
REQUEST = "Hãy chia thừa kế của ông Dũng."


def amounts(rows):
    return {row["heir_name"]: row["amount_vnd"] for row in rows}


def assert_two_tables(body, able, unable):
    assert body["telemetry"]["answer_source"] == "symbolic"
    anchor = body["symbolic_anchor"]
    assert anchor["status"] == "CONDITIONAL"
    first, second = anchor["scenarios"]
    assert amounts(first["structured_table"]) == able
    assert amounts(second["structured_table"]) == unable
    assert anchor["primary_table_condition"] == first["condition"]
    assert anchor["structured_table"] == first["structured_table"]
    for scenario, expected in ((first, able), (second, unable)):
        assert scenario["condition"] in body["answer"]
        assert len(scenario["arithmetic_steps"]) == 5
        assert scenario["estate_conservation"]["delta_vnd"] == 0
        assert scenario["estate_conservation"]["total_distributed_vnd"] == sum(expected.values())
    assert "có khả năng lao động" in first["condition"]
    assert "không có khả năng lao động" in second["condition"]
    assert body["answer"].index(first["condition"]) < body["answer"].index("Bước 1")
    assert not body["telemetry"]["raw_llm_used"]
    return anchor


def test_w4_original_auto_and_sqlite_readback(api, slot_cases, tmp_path):
    session = "w4-inh-10-conditional"
    query = slot_cases["W4_INH_10"]["query"]
    http = api.post("/api/v1/chat", json={
        "session_id": session, "query": query, "stream": False, "archetype_mode": "AUTO",
    })
    assert http.status_code == 200
    body = http.json()
    anchor = assert_two_tables(body,
        {"Lan": 400_000_000, "Hùng": 300_000_000, "Minh": 500_000_000},
        {"Lan": 400_000_000, "Hùng": 400_000_000, "Minh": 400_000_000})
    assert any("tài sản chung" in text for text in anchor["assumptions"])
    assert any("nghĩa vụ tài sản" in text for text in anchor["assumptions"])
    assert "khỏe mạnh" in body["answer"]
    with closing(sqlite3.connect(tmp_path / "sessions.db")) as connection:
        row = connection.execute(
            "SELECT content, provenance_json FROM turns WHERE session_id = ? AND role = 'assistant'",
            (session,),
        ).fetchone()
    assert row[0] == body["answer"]
    assert json.loads(row[1])["symbolic_proof"] == anchor
    assert json.loads(row[1])["verified_parts"]["symbolic_calculation"] == "partial"


def test_changed_estate_age_and_people_keep_both_fraction_calculations(api):
    query = (READY + HEIRS + REQUEST).replace("Lan", "Thủy").replace("Hùng", "Toàn").replace("Minh", "Phúc")
    body = ask(api, query)
    anchor = assert_two_tables(body,
        {"Thủy": 500_000_000, "Toàn": 375_000_000, "Phúc": 625_000_000},
        {"Thủy": 500_000_000, "Toàn": 500_000_000, "Phúc": 500_000_000})
    assert anchor["assumptions"] == []


def test_each_sse_table_has_its_condition_in_the_same_event(api, slot_cases):
    query = slot_cases["W4_INH_10"]["query"]
    http = api.post("/api/v1/chat", json={"query": query, "stream": True, "archetype_mode": "AUTO"})
    assert http.status_code == 200
    events = [json.loads(line[6:]) for line in http.text.splitlines()
              if line.startswith("data: ") and line != "data: [DONE]"]
    proof = next(event for event in events if event["type"] == "symbolic_anchor")
    assert proof["status"] == "CONDITIONAL"
    assert len(proof["scenarios"]) == 2
    assert len({s["condition"] for s in proof["scenarios"]}) == 2
    assert all(s["structured_table"] for s in proof["scenarios"])


@pytest.mark.parametrize(("sentence", "expected"), [
    ("Hùng có khả năng lao động. ", {"Lan": 500_000_000, "Hùng": 375_000_000, "Minh": 625_000_000}),
    ("Hùng không có khả năng lao động. ", {"Lan": 500_000_000, "Hùng": 500_000_000, "Minh": 500_000_000}),
    ("Hùng không còn khả năng lao động. ", {"Lan": 500_000_000, "Hùng": 500_000_000, "Minh": 500_000_000}),
])
def test_explicit_ability_or_negation_resolves_one_table(api, sentence, expected):
    body = ask(api, READY + HEIRS + sentence + REQUEST)
    assert_shares(body, expected)
    assert "scenarios" not in body["symbolic_anchor"]


@pytest.mark.parametrize("heirs", [
    "Hàng thừa kế thứ nhất chỉ còn vợ là bà Lan (38 tuổi, khỏe mạnh) và con trai Hùng (19 tuổi). ",
    HEIRS.replace("khỏe mạnh", "không khỏe mạnh"),
    HEIRS.replace("khỏe mạnh", "chưa rõ có khả năng lao động"),
    HEIRS.replace(" và con trai", ", còn chưa rõ cha mẹ đẻ của ông Dũng còn sống không, và con trai"),
    HEIRS.replace(").", ") và có thể còn người khác."),
    HEIRS.replace(").", ") và con gái Ngọc (22 tuổi, khỏe mạnh)."),
])
def test_no_two_tables_when_the_health_or_roster_evidence_is_ambiguous(api, heirs):
    assert "điều 644" in assert_will_clarification(ask(api, READY + heirs + REQUEST))


def test_underage_healthy_child_is_always_a_protected_heir(api):
    body = ask(api, READY + HEIRS.replace("19 tuổi", "17 tuổi") + REQUEST)
    assert_shares(body, {"Lan": 500_000_000, "Hùng": 500_000_000, "Minh": 500_000_000})
    assert "scenarios" not in body["symbolic_anchor"]


def test_unquantified_mentioned_debt_still_prevents_both_calculations(api):
    query = READY.replace("Di sản ròng 1,5 tỷ đồng.", "Tài sản riêng 1,5 tỷ đồng. Ông Dũng còn nợ riêng chưa rõ số tiền.")
    assert "số tiền nợ riêng" in assert_will_clarification(ask(api, query + HEIRS + REQUEST))



@pytest.mark.parametrize("phrase", [
    "không có khả năng lao động",
    "không còn khả năng lao động",
    "mất khả năng lao động",
])
def test_w4_parenthetical_inability_preserves_the_complete_predicate(api, slot_cases, phrase):
    query = slot_cases["W4_INH_10"]["query"].replace("khỏe mạnh", phrase)
    body = ask(api, query)
    assert_shares(body, {"Lan": 400_000_000, "Hùng": 400_000_000, "Minh": 400_000_000})
    assert body["symbolic_anchor"]["status"] == "VERIFIED"
    assert "scenarios" not in body["symbolic_anchor"]


@pytest.mark.parametrize("phrase", [
    "có khả năng lao động, không có khả năng lao động",
    "không còn khả năng lao động nhưng vẫn có khả năng lao động",
    "có khả năng lao động; mất khả năng lao động",
])
def test_conflicting_assertions_inside_one_parenthesis_require_clarification(api, phrase):
    fields = assert_will_clarification(ask(api, READY + HEIRS.replace("khỏe mạnh", phrase) + REQUEST))
    assert "thống nhất" in fields and "khả năng lao động của hùng" in fields


@pytest.mark.parametrize("question", [
    "Hùng có khả năng lao động hay không?",
    "Hùng có khả năng lao động?",
    "Hùng có khả năng lao động, đúng không?",
])
def test_a_work_ability_question_is_not_an_assertion(api, question):
    body = ask(api, READY + HEIRS + question + " " + REQUEST)
    assert_two_tables(body,
        {"Lan": 500_000_000, "Hùng": 375_000_000, "Minh": 625_000_000},
        {"Lan": 500_000_000, "Hùng": 500_000_000, "Minh": 500_000_000})


@pytest.mark.parametrize("heirs,sentence", [
    (HEIRS.replace("khỏe mạnh", "không mất khả năng lao động"), ""),
    (HEIRS, "Hùng không mất khả năng lao động. "),
    ("Hàng thừa kế thứ nhất chỉ còn vợ là bà Lan (38 tuổi, không có khả năng lao động) và con trai Hùng (19 tuổi). ", ""),
])
def test_denial_of_loss_and_ability_of_another_person_do_not_fix_the_child_status(api, heirs, sentence):
    body = ask(api, READY + heirs + sentence + REQUEST)
    if body["symbolic_anchor"] is None:
        assert "khả năng lao động của hùng" in assert_will_clarification(body)
    else:
        assert_two_tables(body,
            {"Lan": 500_000_000, "Hùng": 375_000_000, "Minh": 625_000_000},
            {"Lan": 500_000_000, "Hùng": 500_000_000, "Minh": 500_000_000})
