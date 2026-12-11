"""C0 development cases for qualified net amounts, SSE and simultaneous deaths."""
import json

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


OPEN = "Bà Đào qua đời, không lập di chúc. Chồng là Cường. "
LATER = "Con trai Thắng (Thắng có một con là Quyên). Thắng mất sau bà Đào. "
NO_LATER = "Con trai Thắng. "
SAME = (
    "Nhật và Minh là hai người con của bà Sáu. Bà Sáu và Nhật qua đời cùng thời điểm. "
    "Nhật có một con là Linh. Bà Sáu không có di chúc. Di sản ròng 840 triệu đồng. "
    "Chia di sản của bà Sáu."
)


class NoModel:
    async def stream_chat(self, **kwargs):
        raise AssertionError("Inheritance must use the solver or a bounded clarification.")
        yield  # pragma: no cover


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    db = tmp_path_factory.mktemp("inh-c0-candidate") / "corpus.db"
    assert build_vietlaw_db(db)["corpus_sha256"] == "f6f419e4a4245d468ac60d22badfa05d8c4a73c4232c951a2bdfb6d01cf4f562"
    return db


@pytest.fixture(params=[False, True])
def client(corpus, tmp_path, request):
    cfg = CloudV2Settings(corpus_db_path=corpus, sessions_db_path=tmp_path / "sessions.db",
                          load_neural_models=False, inheritance_follow_up=request.param)
    with TestClient(create_app(settings=cfg, llm_client=NoModel())) as c:
        yield c


def send(client, q, *, stream=False):
    response = client.post("/api/v1/chat", json={"query": q, "stream": stream})
    assert response.status_code == 200
    if not stream:
        return response.json()
    assert "data: [DONE]" in response.text
    return [json.loads(line[6:]) for line in response.text.splitlines()
            if line.startswith("data: ") and line != "data: [DONE]"]


def shares(body):
    assert body["telemetry"]["answer_source"] == "symbolic"
    return {h["heir_name"]: h["amount_vnd"] for h in body["symbolic_anchor"]["structured_table"] if h["amount_vnd"]}


@pytest.mark.parametrize("cash", [
    "924 triệu đồng được xác định là di sản ròng sau khi thanh toán các khoản nợ. ",
    "924 triệu đồng. Đây là di sản ròng đã xác định. ",
])
def test_amount_before_net_phrase_is_not_requested_again(client, cash):
    body = send(client, OPEN + cash + NO_LATER + "Chia di sản.")
    assert shares(body) == {"Cường": 462_000_000, "Thắng": 462_000_000}
    basis = body["symbolic_anchor"]["estate_input"]
    assert basis["amount_vnd"] == 924_000_000 and basis["source"] == "user_query"


def test_sse_visible_clarification_contains_known_first_shares(client):
    events = send(client, OPEN + "924 triệu đồng được xác định là di sản ròng. " + LATER
                  + "Cuối cùng ai nhận cả hai di sản?", stream=True)
    answer = next(e["content"] for e in events if e["type"] == "answer")
    telemetry = next(e["data"] for e in events if e["type"] == "telemetry")
    assert telemetry["outcome"] == "clarification"
    assert all(word in answer for word in ("Thắng", "Cường", "462", "di sản thứ hai", "di chúc", "tài sản"))
    assert "Quyên:" not in answer
    assert all(e["type"] != "symbolic_anchor" for e in events)


@pytest.mark.parametrize("text", [
    SAME,
    ("Minh và Nhật là hai người con của bà Sáu. Nhật và bà Sáu mất cùng một thời điểm. "
     "Nhật có một con là Linh. Bà Sáu không có di chúc. 840 triệu đồng di sản ròng. Chia di sản của bà Sáu."),
])
def test_owned_roster_and_simultaneous_death_keep_descendant_in_correct_branch(client, text):
    body = send(client, text)
    assert shares(body) == {"Linh": 420_000_000, "Minh": 420_000_000}
    assert any("652" in ref for ref in body["symbolic_anchor"]["citations"])


def test_same_day_is_not_same_time(client):
    text = SAME.replace("qua đời cùng thời điểm", "mất cùng ngày")
    body = send(client, text)
    assert body["symbolic_anchor"] is None
    assert body["telemetry"]["outcome"] == "clarification"


def test_previous_sentence_with_nongross_amount_does_not_supply_net(client):
    body = send(client, OPEN + "Chi phí mai táng 80 triệu. Đây là chi phí cần trừ khỏi di sản ròng. "
                + NO_LATER + "Chia di sản.")
    assert body["symbolic_anchor"] is None
    assert "di sản ròng" in body["answer"]
