"""Optional v1 recovery returns only turn progress to the holder of a session key."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import hashlib
import secrets
import re
from pathlib import Path
import threading

import pytest
from fastapi.testclient import TestClient

from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings

HEADER = "X-VietLaw-Session-Key"


def identity():
    key = secrets.token_hex(32)
    return "sess_" + hashlib.sha256(key.encode("ascii")).hexdigest(), {HEADER: key}


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("http-status") / "corpus.db")


class BlockingGateway:
    async def stream_chat(self, **kwargs):
        self.started.set()
        assert await asyncio.to_thread(self.release.wait, 8)
        yield {"type": "delta", "content": "Tài sản theo Điều 105 BLDS 2015 gồm vật, tiền, giấy tờ có giá và quyền tài sản."}
        yield {"type": "finish", "finish_reason": "stop", "done": True}


@pytest.fixture()
def client(tmp_path, corpus):
    upstream = BlockingGateway()
    upstream.started, upstream.release = threading.Event(), threading.Event()
    config = CloudV2Settings(corpus_db_path=corpus, sessions_db_path=tmp_path/"sessions.db",
                             load_neural_models=False, inheritance_follow_up=False)
    with TestClient(create_app(settings=config, llm_client=upstream)) as http:
        yield http


@pytest.mark.parametrize("enabled", [False, True])
def test_health_advertises_configured_features(corpus, tmp_path, enabled):
    cfg = CloudV2Settings(corpus_db_path=corpus, sessions_db_path=tmp_path/"state.db",
                          load_neural_models=False, inheritance_follow_up=enabled)
    with TestClient(create_app(settings=cfg, llm_client=BlockingGateway())) as http:
        health = http.get("/health").json()
        assert health["status"] == "healthy"
        assert health["features"]["inheritance_follow_up"] is enabled
        assert health["features"]["session_status"] is True


def test_recovery_requires_matching_key_and_never_replays_content(client):
    sid, auth = identity()
    url = f"/api/v1/chat/session/{sid}/status"
    missing = {"exists": False, "last_turn_id": None, "pending": False, "state": "missing"}
    assert client.get(url, headers=auth).json() == missing
    denied = client.get(url)
    assert denied.status_code == 403 and "no-store" in denied.headers["cache-control"]
    body = client.post("/api/v1/chat", json={"query": "Xin chào", "session_id": sid, "stream": False}).json()
    for wrong in ({}, identity()[1], {HEADER: "bad"}, {HEADER: sid[5:]}):
        result = client.get(url, headers=wrong)
        assert result.status_code == denied.status_code and result.json() == denied.json()
    status = client.get(url, headers=auth)
    assert status.json() == {"exists": True, "last_turn_id": body["turn_id"], "pending": False, "state": "complete"}
    assert "no-store" in status.headers["cache-control"]
    assert auth[HEADER] not in str(body)
    store = client.app.state.session_store
    tail = store.append_turn(sid, "user", "private question")
    assert client.get(url, headers=auth).json() == {
        "exists": True, "last_turn_id": tail, "pending": False, "state": "interrupted",
    }
    assert client.delete(url.removesuffix("/status")).json()["deleted"] is True
    assert client.get(url, headers=auth).json() == missing


@pytest.mark.parametrize("stream", [True, False])
def test_pending_during_generation_is_scoped_and_ends_after_delivery(client, stream):
    sid, auth = identity()
    path = f"/api/v1/chat/session/{sid}/status"
    gateway = client.app.state.llm_client
    payload = {"query": "Hãy trình bày nội dung Điều 105 BLDS 2015 theo cách dễ hiểu.",
               "archetype_mode": "FREE_CHAT", "session_id": sid, "stream": stream}
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(client.post, "/api/v1/chat", json=payload)
        try:
            assert gateway.started.wait(5)
            current = client.get(path, headers=auth).json()
            assert current["pending"] is True and current["state"] == "pending"
            another, headers = identity()
            assert client.get(f"/api/v1/chat/session/{another}/status", headers=headers).json()["pending"] is False
        finally:
            gateway.release.set()
        response = future.result(timeout=7)
        assert response.status_code == 200
        if stream:
            assert response.text.endswith("data: [DONE]\n\n")
        done = client.get(path, headers=auth).json()
        assert done["state"] == "complete" and done["pending"] is False
        assert done["last_turn_id"] > current["last_turn_id"]


def test_status_does_not_expose_legacy_sessions(client):
    reply = client.post("/api/v1/chat", json={"query": "Xin chào", "stream": False}).json()
    url = f"/api/v1/chat/session/{reply['session_id']}/status"
    assert client.get(url, headers=identity()[1]).status_code == 403
    assert client.get("/api/v1/chat/session/không/status", headers=identity()[1]).status_code == 403



def test_demo_status_is_a_narrow_authenticated_read_only_route():
    caddy = (Path(__file__).parents[2]/"VietLawAssist_Cloud_V2/deploy/Caddyfile.demo").read_text(encoding="utf8")
    start = caddy.index("@session_status {")
    assert caddy.index("basic_auth bcrypt") < start
    rule = caddy[start:caddy.index("handle @session_status")]
    assert re.search(r"(?m)^\s*method GET\s*$", rule)
    pattern = re.search(r"path_regexp session_status (\S+)", rule)[1]
    route = "/api/v1/chat/session/sess_" + "a"*64
    assert re.search(pattern, route + "/status")
    for other in [route, route+"/history", route+"/status/", route+"0/status", route[:-1]+"/status",
                  "/api/v1/chat/session/shared/status", route.upper()+"/status"]:
        assert not re.search(pattern, other)
    assert "import cloud_v2" in caddy.split("handle @session_status {")[1].split("}")[0]
    assert not re.search(r"(?m)^\s*(log|debug)\b", caddy)
    assert "header_up -Authorization" in caddy and "X-VietLaw-Session-Key" not in caddy
