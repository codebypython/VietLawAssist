"""Exercise an asserted invalid will through AUTO and the session store."""
from contextlib import closing
import json
import sqlite3

import pytest

from engine.tests.test_cloud_v2_inheritance_e_estate import (
    api, ask, assert_shares, assert_will_clarification, corpus,
)


OPENING = "Ông Phú qua đời. "
NET = "Di sản ròng của ông Phú là 900 triệu đồng. "
ROSTER = "Hàng thừa kế thứ nhất chỉ còn vợ là bà Tuyết. "
INVALID_WILL = "Ông Phú có di chúc không hợp pháp cho bà Mộc hưởng toàn bộ di sản. "
REQUEST = "Hãy giải bài chia di sản thừa kế của ông Phú."
INVALID_GROUND = "điểm b khoản 1 điều 650"


def test_s09_auto_and_persisted_readback(api, tmp_path):
    session_id = "fixture-s09-invalid-will"
    response = api.post("/api/v1/chat", json={
        "session_id": session_id,
        "query": OPENING + NET + ROSTER + INVALID_WILL + REQUEST,
        "archetype_mode": "AUTO",
        "stream": False,
    })
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "CIVIL_INHERIT"
    assert_shares(body, {"Tuyết": 900_000_000})
    anchor = body["symbolic_anchor"]
    assert anchor["status"] == "VERIFIED"
    assert INVALID_GROUND in body["answer"].casefold()
    assert INVALID_GROUND in " ".join(anchor["citations"]).casefold()
    assert len(anchor["arithmetic_steps"]) == 5
    row, = anchor["structured_table"]
    assert row["exact_fraction"] == "1"
    assert row["forced_heir_644_topup_vnd"] == 0
    assert not body["telemetry"]["raw_llm_used"]

    with closing(sqlite3.connect(tmp_path / "sessions.db")) as reopened:
        reopened.row_factory = sqlite3.Row
        turn = reopened.execute(
            "SELECT * FROM turns WHERE session_id = ? ORDER BY turn_index DESC LIMIT 1",
            (session_id,),
        ).fetchone()
    assert turn["role"] == "assistant"
    assert turn["content"] == body["answer"]
    persisted_telemetry = json.loads(turn["telemetry_json"])
    assert persisted_telemetry["answer_source"] == "symbolic"
    assert not persisted_telemetry["raw_llm_used"]


@pytest.mark.parametrize("will", [
    INVALID_WILL + "Ông Phú lập một di chúc khác cho bà Tuyết. ",
    "Ông Phú có di chúc không hợp pháp hay không? ",
    "Ông Phú có di chúc không hợp pháp? ",
    "Ông Phú không lập di chúc không hợp pháp. ",
    "Ông Phú có thể có di chúc không hợp pháp. ",
    "Giả sử ông Phú có di chúc không hợp pháp. ",
    "Ông Phú có di chúc không hợp pháp nếu thiếu chữ ký. ",
    "Bà Tuyết có di chúc không hợp pháp cho bà Mộc hưởng toàn bộ di sản. ",
    "Ông Phú có di chúc không hợp pháp một phần. ",
    "Ông Phú có một phần di chúc không hợp pháp. ",
    "Ông Phú có di chúc hợp pháp nhưng di chúc vô hiệu một phần. ",
    "Ông Phú lập di chúc hợp pháp cho bà Mộc hưởng toàn bộ di sản. " + INVALID_WILL,
])
def test_qualified_foreign_and_conflicting_wills_do_not_trigger_intestacy(api, will):
    assert_will_clarification(ask(api, OPENING + NET + ROSTER + will + REQUEST))


@pytest.mark.parametrize(("net", "roster", "required"), [
    ("", ROSTER, "số tiền và loại tài sản"),
    ("Ông Phú có tài sản riêng trị giá 900 triệu đồng. ", ROSTER, "nghĩa vụ tài sản"),
    (NET, "", "danh sách người thừa kế"),
    (NET, "Vợ là bà Tuyết. ", "điều 651"),
    (NET, "Hàng thừa kế thứ nhất còn vợ là bà Tuyết và có thể còn người khác. ", "điều 651"),
    (NET, ROSTER + "Chưa rõ cha mẹ của ông Phú còn sống khi mở thừa kế hay không. ", "điều 651"),
])
def test_invalidity_does_not_supply_missing_estate_or_roster_facts(api, net, roster, required):
    body = ask(api, OPENING + net + roster + INVALID_WILL + REQUEST)
    fields = assert_will_clarification(body)
    assert required in fields
    assert "có để lại di chúc hợp pháp hay không" not in fields


def test_invalid_will_can_use_a_complete_gross_estate(api):
    body = ask(api, OPENING + "Ông Phú có tài sản riêng 900 triệu đồng. "
               "Ông Phú không có nợ riêng. Chi phí mai táng hợp lý là 30 triệu đồng. "
               + ROSTER + INVALID_WILL + REQUEST)
    assert_shares(body, {"Tuyết": 870_000_000})
    assert INVALID_GROUND in body["answer"].casefold()


@pytest.mark.parametrize(("will", "awards"), [
    ("Ông Phú lập di chúc hợp pháp để lại toàn bộ di sản cho bà Mộc. ",
     {"Tuyết": 600_000_000, "Mộc": 300_000_000}),
    ("Ông Phú không để lại di chúc. ", {"Tuyết": 900_000_000}),
])
def test_other_will_states_keep_their_grounds_and_awards(api, will, awards):
    body = ask(api, OPENING + NET + ROSTER + will + REQUEST)
    assert_shares(body, awards)
    assert INVALID_GROUND not in body["answer"].casefold()
