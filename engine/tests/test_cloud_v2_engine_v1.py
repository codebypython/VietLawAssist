"""Freeze public v1 behavior used by the product without needing an online model."""
import json

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMError
from engine.tests.cloud_corpus_fixture import build_pinned_corpus


class OfflineUpstream:
    async def check_ready(self):
        return {"ready": False, "detail": "offline", "served_models": []}

    async def stream_chat(self, **kwargs):
        raise CloudLLMError("LLM_UNAVAILABLE", "internal diagnostic")
        yield  # pragma: no cover


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    folder = tmp_path_factory.mktemp("transport")
    settings = CloudV2Settings(corpus_db_path=build_pinned_corpus(folder / "corpus.db"),
                               sessions_db_path=folder / "sessions.db", load_neural_models=False,
                               inheritance_follow_up=True, frontend_dist_dir=folder / "empty")
    with TestClient(create_app(settings=settings, llm_client=OfflineUpstream())) as http:
        yield http


def frames(response):
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    data = response.text.split("\n\n")
    assert data[-2:] == ["data: [DONE]", ""]
    assert all(frame.startswith("data: ") for frame in data[:-2])
    return [json.loads(frame[6:]) for frame in data[:-2]]


def test_session_turn_ids_feedback_and_health(client):
    assert client.get("/health/live").json()["status"] == "alive"
    assert client.get("/health/ready").status_code == 503
    assert client.get("/api/v1/model/status").json()["is_server_online"] is False
    query = "Xin chào"
    items = frames(client.post("/api/v1/chat", json={"query": query}))
    assert [item["type"] for item in items] == ["provenance", "answer", "telemetry"]
    session = items[0]["data"]["session_id"]
    stats = items[-1]["data"]
    last = stats["final_provenance"]
    assert session and session == last["session_id"]
    assert isinstance(stats["turn_id"], int) and stats["turn_id"] == last["assistant_turn_id"]
    assert isinstance(last["user_turn_id"], int) and last["user_turn_id"] != stats["turn_id"]
    assert stats["outcome"] == "answer" and stats["raw_llm_used"] is False
    assert items[-2]["content"] == client.app.state.session_store.get_session_turns(session)[-1]["content"]
    params = dict(query=query, turn_id=stats["turn_id"], session_id=session)
    assert client.post("/api/v1/feedback", json={**params, "rating": 0}).status_code == 422
    feedback = client.post("/api/v1/feedback", json={**params, "rating": -1}).json()
    assert feedback["status"] == "recorded" and isinstance(feedback["feedback_id"], int)
    assert client.delete(f"/api/v1/chat/session/{session}").json() == {"session_id": session, "deleted": True}


def test_error_is_not_terminal_or_a_successful_answer(client):
    request = {"query": "Hãy trình bày nội dung Điều 105 BLDS 2015 theo cách dễ hiểu.",
               "archetype_mode": "FREE_CHAT"}
    frames_seen = frames(client.post("/api/v1/chat", json=request))
    assert [item["type"] for item in frames_seen] == ["provenance", "error", "answer", "telemetry"]
    error = frames_seen[1]
    assert error["code"] == "LLM_UNAVAILABLE" and error["retryable"] is True
    assert "internal diagnostic" not in error["message"]
    assert frames_seen[-1]["data"]["outcome"] == "error"
    response = client.post("/api/v1/chat", json={**request, "stream": False})
    assert response.status_code == 503
    result = response.json()
    assert result["error"] == error and result["detail"] == error["message"]
    assert result["answer"] == frames_seen[-2]["content"]


def test_inline_symbolic_anchor_and_json_agree(client):
    request = {"query": "Người 15 tuổi thực hiện hành vi quy định tại khoản 1 Điều 123 BLHS 2015 có phải chịu trách nhiệm hình sự không?",
               "archetype_mode": "CRIMINAL_AGE"}
    events = frames(client.post("/api/v1/chat", json=request))
    assert [e["type"] for e in events] == ["provenance", "symbolic_anchor", "answer", "telemetry"]
    anchor = {k: v for k, v in events[1].items() if k != "type"}
    assert anchor["citations"] and anchor["status"] == "VERIFIED"
    body = client.post("/api/v1/chat", json={**request, "stream": False}).json()
    assert body["answer"] == events[2]["content"]
    assert body["symbolic_anchor"]["verdict"] == anchor["verdict"]
    assert body["provenance"] == body["telemetry"]["final_provenance"]
    assert body["turn_id"] == body["telemetry"]["turn_id"]


def test_legacy_request_and_explicit_continuation(client):
    data = {"query": "Xin chào", "session_id": "  contract-case ", "stream": False}
    assert client.post("/api/v1/chat", json={**data, "inheritance_case_action": "replace"}).status_code == 422
    reply = client.post("/api/v1/chat", json={**data, "inheritance_case_action": "continue"}).json()
    assert reply["session_id"] == "contract-case" and reply["mode"] == "CIVIL_INHERIT"
    assert reply["telemetry"]["outcome"] == "clarification"
    assert reply["symbolic_anchor"] is None and reply["think"] == ""

