"""Contract for an optional, single-worker, four-guest ASGI access gate."""
import re

import pytest
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.testclient import TestClient

from VietLawAssist_Cloud_V2.deploy.pilot_gateway import PilotGate, COOKIE

HOST = "https://demo.example.test"
VALID = {"origin": HOST}


async def echo(scope, receive, send):
    req = Request(scope, receive)
    await JSONResponse({
        "who": req.headers.getlist("x-vietlaw-pilot-login"),
        "body": (await req.body()).decode(),
        "private": any(key in req.headers for key in ("authorization", "cookie")),
    })(scope, receive, send)


@pytest.fixture
def env():
    now = [200]
    gate = PilotGate(echo, HOST, clock=lambda: now[0], lifetime=120)
    codes = [gate.invite(f"pilot{i}") for i in range(1, 5)]
    return gate, codes, now


def login(client, code):
    return client.post("/pilot/login", headers=VALID, data={"code": code}, follow_redirects=False)


def test_forbidden_by_default(env):
    gate, codes, _ = env
    assert len(set(codes)) == 4
    assert all(re.fullmatch("[A-Za-z0-9_-]{32,}", c) for c in codes)
    with pytest.raises(ValueError):
        gate.invite("pilot5")
    with pytest.raises(ValueError):
        PilotGate(echo, "http://demo.example.test")
    c = TestClient(gate, base_url=HOST)
    assert c.get("/").url.path == "/pilot"
    assert c.get("/api/v1/corpus/codes").status_code == 401
    assert c.get("/api/v1/corpus/codes", headers={"x-vietlaw-pilot-login": "pilot1"}).status_code == 401
    assert c.post("/pilot/login", data={"code": codes[0]}).status_code == 403
    assert c.get("/pilot", headers={"host": "wrong.test"}).status_code == 403
    assert login(c, "bad").status_code == 401
    assert c.get("/pilot").headers["cache-control"] == "no-store"


def test_one_use_cookie_isolation_and_logout(env):
    gate, codes, now = env
    a, b = [TestClient(gate, base_url=HOST) for _ in range(2)]
    result = login(a, codes[0])
    assert result.status_code == 303 and result.headers["location"] == "/pilot"
    assert "storage" in result.headers["clear-site-data"]
    assert all(word in result.headers["set-cookie"].lower() for word in ["httponly", "secure", "samesite=strict", "path=/"])
    token = a.cookies[COOKIE]
    assert token != codes[0]
    assert login(b, codes[0]).status_code == 401
    assert login(a, codes[1]).status_code == 409
    assert login(b, codes[1]).status_code == 303
    assert a.post("/api/v1/chat", headers={"origin": "https://other.test"}).status_code == 403
    result = a.post("/api/v1/chat", content="abc", headers={**VALID, "x-vietlaw-pilot-login": "pilot2", "authorization": "ignored"})
    assert result.json() == {"who": ["pilot1"], "body": "abc", "private": False}
    assert result.headers["cache-control"] == "no-store"
    assert a.post("/api/v1/chat", headers=VALID, content=b"x"*131073).status_code == 413
    assert a.post("/pilot/logout").status_code == 403
    assert a.get("/pilot/logout").status_code == 404
    result = a.post("/pilot/logout", headers=VALID, follow_redirects=False)
    assert "storage" in result.headers["clear-site-data"]
    assert COOKIE not in a.cookies
    assert a.get("/health", headers={"cookie": f"{COOKIE}={token}"}).status_code == 401
    assert b.get("/health").json()["who"] == ["pilot2"]
    now[0] += 120
    assert b.get("/health").status_code == 401
    assert login(a, codes[2]).status_code == 401


def test_revoke_and_rotate_only_selected_guest(env):
    gate, codes, now = env
    clients = [TestClient(gate, base_url=HOST) for _ in codes]
    for c, code in zip(clients, codes):
        assert login(c, code).status_code == 303
    gate.revoke("pilot1")
    assert clients[0].get("/api/v1/model/status").status_code == 401
    assert clients[0].get("/").url.path == "/pilot"
    assert login(clients[0], codes[0]).status_code == 401
    assert all(c.get("/health").status_code == 200 for c in clients[1:])
    replacement = gate.invite("pilot2")
    assert clients[1].get("/health").status_code == 401
    assert login(clients[1], replacement).status_code == 303
    gate.close()
    assert all(c.get("/health").status_code == 401 for c in clients)
    with pytest.raises(RuntimeError):
        gate.invite("pilot4")


def test_auth_limit_and_no_code_in_response(env):
    gate, codes, now = env
    c = TestClient(gate, base_url=HOST)
    for _ in range(12):
        assert login(c, "wrong").status_code == 401
    assert login(c, codes[0]).status_code == 429
    now[0] += 61
    assert login(c, codes[0]).status_code == 303
    body = c.get("/pilot").text
    assert all(code not in body for code in codes)
    assert "Đăng xuất" in body


def test_disabled_feedback_and_filtered_guest_banner(env):
    gate, codes, now = env
    client = TestClient(gate, base_url=HOST)
    assert login(client, codes[0]).status_code == 303
    assert "BLDS 2015" in client.get("/pilot").text
    assert client.post("/api/v1/feedback", headers=VALID, json={}).status_code == 403


def test_revoke_during_reply_stops_next_frame():
    from starlette.responses import StreamingResponse

    async def stream(scope, receive, send):
        async def frames():
            yield b"data: first\n\n"
            gate.revoke("pilot1")
            yield b"data: second\n\n"
            yield b"data: [DONE]\n\n"
        await StreamingResponse(frames(), media_type="text/event-stream")(scope, receive, send)

    gate = PilotGate(stream, HOST)
    client = TestClient(gate, base_url=HOST)
    assert login(client, gate.invite("pilot1")).status_code == 303
    result = client.post("/api/v1/chat", headers=VALID, content="test")
    assert result.text == "data: first\n\n"
    assert client.get("/health").status_code == 401
