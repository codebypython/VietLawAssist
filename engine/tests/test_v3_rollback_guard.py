"""The fallback must keep stale V3 browser requests out of the legacy API."""
import asyncio
import json

import pytest
from starlette.responses import JSONResponse
from starlette.testclient import TestClient

from research.v3.unified.rollback_guard import RollbackGuard


HOST = "rollback.invalid"
ORIGIN = "https://" + HOST
PATH = "/api/v1/chat"
SIGNED_IN = {"origin": ORIGIN, "cookie": "__Host-vietlaw-user=synthetic-test-session"}
LEGACY_BODY = {
    "query": "Nêu khái niệm hợp đồng.",
    "session_id": "sess_" + "a" * 64,
    "messages": [],
    "model_type": "cloud-v2",
    "archetype_mode": "AUTO",
    "inheritance_case_action": "auto",
    "stream": True,
}


class LegacyApp:
    host = HOST

    def __init__(self):
        self.calls = []

    async def __call__(self, scope, receive, send):
        self.calls.append(scope)
        headers = dict(scope["headers"])
        if scope["type"] != "http":
            return
        if (headers.get(b"host") != self.host.encode()
                or headers.get(b"origin") != ORIGIN.encode()):
            return await JSONResponse({}, status_code=403)(scope, receive, send)
        if b"cookie" not in headers:
            return await JSONResponse({}, status_code=401)(scope, receive, send)
        if scope["path"] != PATH or scope["method"] != "POST":
            return await JSONResponse({}, status_code=404)(scope, receive, send)
        body = bytearray()
        while True:
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            body.extend(event.get("body", b""))
            if not event.get("more_body"):
                break
        try:
            payload = json.loads(body)
        except (UnicodeError, ValueError):
            return await JSONResponse({}, status_code=422)(scope, receive, send)
        return await JSONResponse(payload)(scope, receive, send)


@pytest.fixture
def application():
    downstream = LegacyApp()
    return TestClient(RollbackGuard(downstream), base_url=ORIGIN), downstream


@pytest.mark.parametrize("stream", [True, False])
def test_legacy_browser_can_still_send_chat(application, stream):
    client, downstream = application
    expected = {**LEGACY_BODY, "stream": stream}
    response = client.post(PATH + "?view=student", json=expected, headers=SIGNED_IN)
    assert response.status_code == 200
    assert response.json() == expected
    assert downstream.calls[0]["query_string"] == b"view=student"


@pytest.mark.parametrize("suffix,raw_body", [
    ("", '{"query":"test","request_id":"e3fa2d8d-88f0-434d-987a-ecc979d1d2c7","stream":true}'),
    ("?view=student", '{"query":"test","as_of":"2026-12-14","stream":false}'),
    ("/?view=student", r'{"query":"test","\u0072equest_id":null}'),
    ("/", '{"query":"test","as_of":null}'),
    ("?request%5fid=retry", '{"query":"test","stream":true}'),
    ("/?x=a&as_of=", '{"query":"test","stream":false}'),
])
def test_stale_tab_is_told_to_reload_without_admitting_chat(application, suffix, raw_body):
    client, downstream = application
    response = client.post(PATH + suffix, content=raw_body, headers=SIGNED_IN)
    assert response.status_code == 409
    assert response.json()["code"] == "request_interrupted"
    assert "tải lại" in response.json()["detail"].lower()
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert downstream.calls == []


@pytest.mark.parametrize("headers,status", [
    ({}, 401),
    ({"origin": ORIGIN, "host": "elsewhere.invalid"}, 403),
    ({"origin": "https://elsewhere.invalid", "cookie": "unused"}, 403),
    ({"origin": "https://elsewhere.invalid"}, 403),
])
def test_existing_host_origin_and_missing_session_rejections_are_preserved(application, headers, status):
    client, downstream = application
    if not headers:
        headers = {"origin": ORIGIN}
    response = client.post(PATH, json={"request_id": "old-id"}, headers=headers)
    assert response.status_code == status
    assert len(downstream.calls) == 1


@pytest.mark.parametrize("method,path,body,status", [
    ("POST", PATH, b"{", 422),
    ("POST", PATH + "/", b'{"query":"new"}', 404),
    ("DELETE", PATH + "/session/sess_abc", b'{"request_id":"metadata"}', 404),
    ("GET", PATH + "/session/sess_abc/status?request_id=read", b"", 404),
    ("POST", "/auth/login", b'{"request_id":"unrelated"}', 404),
])
def test_unrelated_routes_and_legacy_validation_are_left_to_v18(application, method, path, body, status):
    client, downstream = application
    assert client.request(method, path, headers=SIGNED_IN, content=body).status_code == status
    assert len(downstream.calls) == 1


def exercise_frames(frames, query=b"", downstream=None):
    downstream = downstream or LegacyApp()
    scope = {
        "type": "http", "http_version": "1.1", "scheme": "https",
        "path": PATH, "method": "POST", "query_string": query,
        "headers": [(b"host", HOST.encode()), *[(k.encode(), v.encode()) for k, v in SIGNED_IN.items()]],
    }
    incoming = iter(frames)
    emitted = []

    async def receive():
        return next(incoming)

    async def send(event):
        emitted.append(event)

    asyncio.run(RollbackGuard(downstream)(scope, receive, send))
    return emitted, downstream


def test_chunked_json_reassembles_key_split_between_http_request_messages():
    events, downstream = exercise_frames([
        {"type": "http.request", "body": b'{"query":"same","req', "more_body": True},
        {"type": "http.request", "body": b'uest_id":"already-saved"}'},
    ])
    assert events[0]["status"] == 409
    assert downstream.calls == []


def test_passed_body_is_delivered_once_and_preserves_asgi_disconnect():
    observed = []

    class StreamApp(LegacyApp):
        async def __call__(self, scope, receive, send):
            observed.extend([await receive(), await receive()])

    first = b'{"query": "normal", '
    second = b'"stream": true}'
    exercise_frames([
        {"type": "http.request", "body": first, "more_body": True},
        {"type": "http.request", "body": second},
        {"type": "http.disconnect"},
    ], downstream=StreamApp())
    assert observed == [
        {"type": "http.request", "body": first + second, "more_body": False},
        {"type": "http.disconnect"},
    ]


def test_disconnect_during_upload_never_admits_partial_request():
    events, downstream = exercise_frames([
        {"type": "http.request", "body": b'{"query":"partial', "more_body": True},
        {"type": "http.disconnect"},
    ])
    assert events == []
    assert downstream.calls == []


def test_cap_applies_to_actual_body_bytes_across_chunks():
    events, downstream = exercise_frames([
        {"type": "http.request", "body": b"x" * (128 * 1024), "more_body": True},
        {"type": "http.request", "body": b"y", "more_body": True},
    ])
    assert events[0]["status"] == 413
    assert downstream.calls == []


def test_body_at_cap_keeps_exact_legacy_bytes():
    prefix, suffix = b'{"query":"', b'"}'
    fill = b"x" * (128 * 1024 - len(prefix) - len(suffix))
    events, downstream = exercise_frames([
        {"type": "http.request", "body": prefix + fill, "more_body": True},
        {"type": "http.request", "body": suffix},
    ])
    assert events[0]["status"] == 200
    assert json.loads(events[1]["body"]) == {"query": fill.decode()}
    assert len(downstream.calls) == 1


def test_oversize_query_rejects_before_body(application):
    _, downstream = application
    events, _ = exercise_frames([], query=b"x" * (128 * 1024 + 1), downstream=downstream)
    assert events[0]["status"] == 414
    assert downstream.calls == []
