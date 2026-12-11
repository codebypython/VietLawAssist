"""Keep the S12 numbers visibly conditional in both AUTO response formats."""
from contextlib import closing
import json
import sqlite3

import pytest

from engine.tests.test_cloud_v2_inheritance_e_estate import api, ask, assert_shares, assert_will_clarification, corpus


PREFIX = "Ông Phú mất. "
GROSS = "Ông Phú có tài sản riêng trị giá 415 triệu đồng. "
ROSTER = "Hàng thừa kế thứ nhất chỉ còn vợ là bà Tuyết. "
WILL = "Ông Phú lập di chúc hợp pháp để lại toàn bộ di sản cho bà Mộc. "
QUESTION = "Hãy giải bài chia di sản thừa kế của ông Phú."
EXPECTED = {"Tuyết": 276_666_667, "Mộc": 138_333_333}


def test_unresolved_net_uses_an_explicit_example_with_persisted_status(api, tmp_path):
    session_id = "s12-conditional"
    result = api.post("/api/v1/chat", json={
        "session_id": session_id,
        "query": PREFIX + GROSS + ROSTER + WILL + QUESTION,
        "archetype_mode": "AUTO",
        "stream": False,
    })
    assert result.status_code == 200
    body = result.json()
    assert_shares(body, EXPECTED)
    anchor = body["symbolic_anchor"]
    assert anchor["status"] == "CONDITIONAL"
    assert "điều kiện" in anchor["verdict"].casefold()
    assert "giả định" in body["answer"].splitlines()[0].casefold()
    for label in ("tài sản chung", "nghĩa vụ tài sản", "mai táng"):
        assert any(label in assumption.casefold() for assumption in anchor["assumptions"])
        assert label in body["answer"].casefold()
    assert anchor["estate_conservation"]["delta_vnd"] == 0
    assert anchor["estate_conservation"]["total_distributed_vnd"] == 415_000_000
    assert body["provenance"]["verified_parts"]["symbolic_calculation"] == "partial"
    assert not body["telemetry"]["raw_llm_used"]

    with closing(sqlite3.connect(tmp_path / "sessions.db")) as db:
        row = db.execute(
            "SELECT content, provenance_json FROM turns WHERE session_id = ? AND role = 'assistant'",
            (session_id,),
        ).fetchone()
    assert row[0] == body["answer"]
    persisted = json.loads(row[1])
    assert persisted["symbolic_proof"] == anchor
    assert persisted["verified_parts"]["symbolic_calculation"] == "partial"


def test_sse_anchor_discloses_the_condition_before_the_table_is_shown(api):
    result = api.post("/api/v1/chat", json={
        "query": PREFIX + GROSS + ROSTER + WILL + QUESTION,
        "archetype_mode": "AUTO",
        "stream": True,
    })
    assert result.status_code == 200
    events = [json.loads(line[6:]) for line in result.text.splitlines()
              if line.startswith("data: ") and line != "data: [DONE]"]
    anch = next(event for event in events if event["type"] == "symbolic_anchor")
    assert anch["status"] == "CONDITIONAL"
    assert "điều kiện" in anch["verdict"].casefold()


@pytest.mark.parametrize(("estate", "expected"), [
    ("Di sản ròng của ông Phú là 415 triệu đồng. ", EXPECTED),
    (GROSS + "Ông Phú không có nợ. Không có chi phí mai táng. ", EXPECTED),
    (GROSS + "Ông Phú còn nợ riêng 45 triệu đồng. Chi phí mai táng hợp lý là 10 triệu đồng. ",
     {"Tuyết": 240_000_000, "Mộc": 120_000_000}),
])
def test_given_net_and_complete_deductions_stay_verified(api, estate, expected):
    body = ask(api, PREFIX + estate + ROSTER + WILL + QUESTION)
    assert_shares(body, expected)
    assert body["symbolic_anchor"]["status"] == "VERIFIED"


def test_conditional_arithmetic_does_not_resolve_missing_legal_entitlement(api):
    body = ask(api, PREFIX + GROSS + "Hàng thừa kế thứ nhất còn vợ là bà Tuyết "
               "và có thể còn người khác. " + WILL + QUESTION)
    assert "điều 644" in assert_will_clarification(body)


def test_a_stated_unquantified_debt_still_requires_a_clarification(api):
    body = ask(api, PREFIX + GROSS + "Ông Phú còn nợ riêng nhưng chưa biết số tiền. "
               + ROSTER + WILL + QUESTION)
    assert "số tiền nợ riêng" in assert_will_clarification(body)
