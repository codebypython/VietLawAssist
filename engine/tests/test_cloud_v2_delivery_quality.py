"""Regression checks for Cloud V2 terminal delivery and session cleanup."""

import json
import sqlite3
from contextlib import closing

import httpx
import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient
from VietLawAssist_Cloud_V2.backend.session_store import SessionStore
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


@pytest.fixture
def qppl_client(tmp_path):
    class OfflineModel:
        async def stream_chat(self, **kwargs):
            pytest.fail("Grounded statutory decomposition attempted to call the model")
            yield

    corpus = tmp_path / "vietlaw_v2.db"
    build_vietlaw_db(corpus)
    app = create_app(
        settings=CloudV2Settings(corpus_db_path=corpus, sessions_db_path=tmp_path / "sessions.db"),
        llm_client=OfflineModel(),
    )
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize(("number", "facts", "penalty"), [
    (173, ("2.000.000 đồng đến dưới 50.000.000 đồng", "đ) Tài sản là di vật, cổ vật."),
     "phạt cải tạo không giam giữ đến 03 năm hoặc phạt tù từ 06 tháng đến 03 năm"),
    (174, ("bằng thủ đoạn gian dối", "2.000.000 đồng đến dưới 50.000.000 đồng"),
     "phạt cải tạo không giam giữ đến 03 năm hoặc phạt tù từ 06 tháng đến 03 năm"),
    (134, ("tỷ lệ tổn thương cơ thể từ 11% đến 30%",),
     "phạt cải tạo không giam giữ đến 03 năm hoặc phạt tù từ 06 tháng đến 03 năm"),
])
def test_qppl_exact_penalty_is_preserved_in_json_and_sse(qppl_client, number, facts, penalty):
    query = f"Xác định giả định, quy định và chế tài của khoản 1 Điều {number} BLHS 2015."
    payload = {"query": query}
    response = qppl_client.post("/api/v1/chat", json={**payload, "stream": False})
    assert response.status_code == 200
    body = response.json()
    assert body["telemetry"]["answer_source"] == "symbolic"
    assert not body["telemetry"]["raw_llm_used"]
    answer = body["answer"]
    assumption, _, disposition = answer.partition("**Quy định (ngầm định)**")
    rule, _, sanction = disposition.partition("**Chế tài**")
    assert "**Giả định**" in assumption and all(fact in assumption for fact in facts)
    assert "Cấm" in rule and penalty not in rule
    assert penalty in sanction.lower()
    assert "07 năm đến 15 năm" not in answer
    assert body["symbolic_anchor"]["citations"] == [f"Khoản 1 Điều {number} BLHS 2015"]
    stream = qppl_client.post("/api/v1/chat", json=payload)
    events = [json.loads(line[6:]) for line in stream.text.splitlines()
              if line.startswith("data: ") and line != "data: [DONE]"]
    assert "data: [DONE]" in stream.text
    assert [event["content"] for event in events if event["type"] == "answer"] == [answer]


def test_qppl_missing_clause_still_abstains(qppl_client):
    result = qppl_client.post("/api/v1/chat", json={
        "query": "Xác định giả định, quy định và chế tài của khoản 99 Điều 173 BLHS 2015.",
        "stream": False,
    }).json()
    assert result["telemetry"]["outcome"] == "abstain"
    assert result["symbolic_anchor"] is None


@pytest.mark.parametrize("reference", [
    "điểm z khoản 1 Điều 173 BLHS 2015",
    "khoản 1 Điều 173 BLHS bản trước sửa đổi năm 2017",
])
def test_qppl_unverified_point_or_edition_requests_clarification(qppl_client, reference):
    response = qppl_client.post("/api/v1/chat", json={
        "query": f"Phân tích cấu trúc quy phạm pháp luật của {reference}.",
        "stream": False,
    })
    assert response.status_code == 200
    assert response.json()["telemetry"]["outcome"] == "clarification"
    assert response.json()["symbolic_anchor"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reason", "terminator"),
    [("stop", True), ("length", True), (None, False)],
)
async def test_upstream_terminal_state(reason, terminator):
    chunks = [{"choices": [{"delta": {"content": "partial"}, "finish_reason": None}]}]
    if reason is not None:
        chunks.append({"choices": [{"delta": {}, "finish_reason": reason}]})
    chunks.append({"choices": [], "usage": {"prompt_tokens": 4, "completion_tokens": 1}})
    body = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
    if terminator:
        body += "data: [DONE]\n\n"
    client = CloudLLMClient(
        "http://mock/v1",
        "test",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, text=body)),
    )

    actual = [event async for event in client.stream_chat(messages=[], temperature=0)]

    assert actual == [
        {"type": "delta", "content": "partial"},
        {"type": "usage", "prompt_tokens": 4, "completion_tokens": 1},
        {"type": "finish", "finish_reason": reason, "done": terminator},
    ]


def test_delete_session_removes_linked_feedback(tmp_path):
    store = SessionStore(tmp_path / "sessions.db")
    try:
        turn = store.append_turn("one", "user", "Synthetic example")
        store.insert_feedback(session_id="one", turn_id=turn, query="Synthetic example", mode="AUTO", rating=-1)
        store.insert_feedback(session_id="other", turn_id=turn, query="Cross-session link", mode="AUTO", rating=1)

        assert store.delete_session("one")
        assert not store.get_session_turns("one")
        with closing(sqlite3.connect(store.db_path)) as db:
            assert db.execute("SELECT COUNT(*) FROM feedback_flywheel").fetchone()[0] == 0
    finally:
        store.close()
