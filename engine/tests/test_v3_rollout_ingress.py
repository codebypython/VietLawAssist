"""Verify that the authenticated Portal emits only pilot observation metadata."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import sqlite3
from uuid import uuid4

import pytest
from starlette.responses import JSONResponse
from starlette.testclient import TestClient

from engine.tests.test_cloud_v2_pilot_dashboard import Backing, CREDS, H, ORIGIN, make
from VietLawAssist_Cloud_V2.deploy.dashboard import COOKIE, Portal
from research.v3.unified.rollout_ingress import PilotIngress
from research.v3.unified.rollout_ledger import PilotLedger


PATH = "/api/v1/chat"
QUERY = "Bạn là ai?"
SENSITIVE = "never-store-this-question-token"
TRACE = {
    "model_eligible": False, "model_attempted": False, "model_authored": False,
    "self_repair_attempted": False, "self_repair_succeeded": False, "model_fallback": False,
    "answer_source": "scope_greeting", "outcome": "answer",
}
START = datetime(2026, 12, 14, tzinfo=timezone.utc)


@dataclass
class Admission:
    state: str
    request_id: str
    deadline: datetime
    observed_at: datetime


class Clock:
    now = START

    def __call__(self):
        return self.now


class Ledger:
    def __init__(self):
        self.admissions = {}
        self.begins = []
        self.results = []
        self.fail = None
        self.failures = []

    def begin(self, account_id, request_uuid, *, at, timeout_seconds):
        if self.fail == "begin":
            raise sqlite3.OperationalError(SENSITIVE)
        if account_id not in {"pilot1", "pilot2"}:
            return None
        self.begins.append(account_id)
        prior = self.admissions.get((account_id, request_uuid))
        admission = Admission(
            "new" if prior is None else prior.state,
            request_uuid,
            at + timedelta(seconds=timeout_seconds) if prior is None else prior.deadline,
            at if prior is None else prior.observed_at,
        )
        if prior is None:
            self.admissions[(account_id, request_uuid)] = Admission("pending", request_uuid, admission.deadline, at)
        return admission

    def finish(self, admission, *, at, status, http_status, trace=None):
        if self.fail == "finish":
            raise sqlite3.OperationalError(SENSITIVE)
        self.results.append((admission.request_id, at, status, http_status, trace))
        for row in self.admissions.values():
            if row.request_id == admission.request_id:
                row.state = "terminal"
        return True

    def mark_capture_failed(self, *, at):
        self.failures.append(at)


def register(client, name):
    client.cookies.clear()
    response = client.post("/auth/register", headers=H, data={
        **CREDS, "username": name, "confirm": CREDS["password"],
    })
    assert response.status_code == 200
    return client.cookies.get(COOKIE)


@pytest.fixture
def portal(tmp_path, monkeypatch):
    from VietLawAssist_Cloud_V2.backend import evidence_packing

    monkeypatch.setenv("VIETLAW_V3_ENABLED", "1")
    monkeypatch.setenv("VIETLAW_V3_ACCOUNTS", "pilot1,pilot2,pilot3")
    monkeypatch.setattr(evidence_packing, "load_qwen_tokenizer", lambda _: object())
    backing = Backing()
    make(tmp_path, backing)
    clock = Clock()
    ledger = Ledger()
    observer = PilotIngress(ledger, timeout_seconds=10, clock=clock)
    app = Portal(tmp_path, ORIGIN, None, None, backing, campus=True, chat_observer=observer)
    with TestClient(app, base_url=ORIGIN) as client:
        yield client, ledger, clock, observer


def submit(client, request_id=None, **updates):
    payload = {"query": QUERY, "request_id": str(uuid4()) if request_id is None else request_id}
    return client.post(PATH, headers=H, json={**payload, **updates})


def test_only_authenticated_cohort_and_valid_chat_are_counted(portal):
    client, ledger, _, _ = portal
    request_id = str(uuid4())
    assert submit(client, request_id, stream=False).status_code == 401
    register(client, "SinhVien1")
    assert client.post(PATH, json={"query": QUERY, "request_id": request_id}).status_code == 403
    assert client.get("/health").status_code == 200
    assert submit(client, request_id, query=" ").status_code == 422
    assert submit(client, request_id.upper()).status_code == 422
    assert submit(client, request_id, messages=[{}]).status_code == 422
    assert client.post(PATH, headers=H, content=b"{").status_code == 422
    assert client.post(PATH, headers={**H, "content-type": "text/plain"},
                       content=json.dumps({"query": QUERY, "request_id": request_id})).status_code == 422
    assert client.post(PATH, headers=H, json={"query": QUERY, "stream": False}).status_code == 200
    assert ledger.begins == []
    register(client, "SinhVien2")
    register(client, "SinhVien3")
    assert submit(client, request_id, stream=False).status_code == 200
    assert ledger.begins == []


@pytest.mark.parametrize("stream", [True, False])
def test_real_portal_success_and_replay_share_one_terminal_result(portal, stream):
    client, ledger, _, _ = portal
    register(client, "SinhVien1")
    request_id = str(uuid4())
    headers = {**H, "x-vietlaw-pilot-login": "pilot3"}
    payload = {"query": QUERY, "request_id": request_id, "stream": stream}
    response = client.post(PATH, json=payload, headers=headers)
    assert response.status_code == 200
    if stream:
        assert '"type": "answer"' in response.text and "data: [DONE]" in response.text
    else:
        assert response.json()["telemetry"]["request_id"] == request_id
    assert ledger.begins == ["pilot1"]
    assert len(ledger.results) == 1
    _, observed_at, state, http, trace = ledger.results[0]
    assert (observed_at, state, http) == (START, "completed", 200)
    assert trace.answer_source == "model_identity"
    assert set(trace.model_dump()) == set(TRACE)
    assert client.post(PATH, json=payload, headers=headers).status_code == 200
    assert len(ledger.results) == 1


def test_rate_limit_counts_each_independent_request_once(portal):
    client, ledger, _, _ = portal
    register(client, "SinhVien1")
    first_ids = [str(uuid4()) for _ in range(8)]
    for request_id in first_ids:
        assert submit(client, request_id, stream=False).status_code == 200
    limited_id = str(uuid4())
    for _ in range(2):
        assert submit(client, limited_id, stream=False).status_code == 429
    assert submit(client, first_ids[-1], stream=False).status_code == 200
    assert [row[2] for row in ledger.results] == ["completed"] * 8 + ["rate_limited"]
    assert ledger.results[-1][3:] == (429, None)


def test_pending_reconnect_rate_limit_does_not_overwrite_initial_request(portal):
    client, ledger, clock, _ = portal
    token = register(client, "SinhVien1")
    request_id = str(uuid4())

    async def exercise():
        gate = asyncio.Event()
        app = client.app
        entered = asyncio.Event()
        payload = {"query": QUERY, "request_id": request_id, "stream": False}
        headers = [(b"host", b"vietlaw.test"), (b"origin", ORIGIN.encode()),
                   (b"cookie", f"{COOKIE}={token}".encode()), (b"content-type", b"application/json")]

        async def backend(scope, receive, send):
            await receive()
            entered.set()
            await gate.wait()
            await JSONResponse({
                "answer": SENSITIVE, "request_id": request_id,
                "telemetry": {**TRACE, "request_id": request_id, "query": SENSITIVE},
            })(scope, receive, send)

        app.apps["pilot1"] = backend

        async def run(messages):
            scope = {
                "type": "http", "method": "POST", "path": PATH, "scheme": "https",
                "query_string": b"", "server": ("vietlaw.test", 443), "root_path": "",
                "asgi": {"version": "3.0", "spec_version": "2.4"}, "headers": headers,
            }

            async def receive():
                return {"type": "http.request", "body": json.dumps(payload).encode(), "more_body": False}

            async def send(event):
                messages.append(event)

            await app(scope, receive, send)

        first, second = [], []
        ongoing = asyncio.create_task(run(first))
        try:
            await asyncio.wait_for(entered.wait(), timeout=2)
            clock.now += timedelta(seconds=2)
            await asyncio.wait_for(run(second), timeout=2)
            assert second[0]["status"] == 429
            assert not ledger.results
        finally:
            gate.set()
            await asyncio.wait_for(ongoing, timeout=4)
        assert first[0]["status"] == 200
        [row] = ledger.results
        assert row[:4] == (request_id, START + timedelta(seconds=2), "completed", 200)
        assert SENSITIVE not in repr(row)

    client.portal.call(exercise)


def sse(kind, **updates):
    return b"data: " + json.dumps({"type": kind, **updates}).encode() + b"\n\n"


@pytest.mark.parametrize(("variant", "expected"), [
    ("success", "completed"), ("early_eof", "error"), ("sse_error", "error"),
    ("foreign_trace", "error"), ("missing_answer", "error"), ("invalid_outcome", "error"),
])
def test_sse_requires_answer_trace_and_done(variant, expected):
    request_id = str(uuid4())
    ledger = Ledger()
    ingress = PilotIngress(ledger, timeout_seconds=10, clock=Clock())
    body = json.dumps({"query": SENSITIVE, "request_id": request_id}).encode()

    async def exercise():
        observer = await ingress.start("pilot1", body, "application/json")
        await observer.observe({"type": "http.response.start", "status": 200, "headers": [
            (b"content-type", b"text/event-stream; charset=utf-8"),
        ]})
        data = {**TRACE, "request_id": request_id, "student_data": SENSITIVE}
        if variant == "foreign_trace":
            data["request_id"] = str(uuid4())
        if variant == "invalid_outcome":
            data["outcome"] = "truncated"
        chunks = [b": keepalive\n\n", sse("telemetry", data=data)]
        if variant != "missing_answer":
            chunks.append(sse("answer", content=SENSITIVE))
        if variant == "sse_error":
            chunks.append(sse("error", message=SENSITIVE))
        if variant != "early_eof":
            chunks.append(b"data: [DONE]\n\n")
        payload = b"".join(chunks)
        for index in range(0, len(payload), 9):
            await observer.observe({
                "type": "http.response.body", "body": payload[index:index + 9],
                "more_body": index + 9 < len(payload),
            })

    asyncio.run(exercise())
    [row] = ledger.results
    assert row[2:4] == (expected, 200)
    assert SENSITIVE not in repr(row)


@pytest.mark.parametrize("where", ["begin", "finish"])
def test_ledger_failure_records_capture_gap_and_preserves_portal_response(portal, caplog, where):
    client, ledger, clock, observer = portal
    register(client, "SinhVien1")
    ledger.fail = where
    assert submit(client, stream=False).status_code == 200
    assert ledger.failures == [clock.now]
    assert observer.capture_failures == 1
    assert SENSITIVE not in caplog.text


@pytest.mark.parametrize("retry", [True, False])
def test_disconnected_sse_uses_original_deadline_and_persists_only_hmac_metadata(
    portal, tmp_path, retry,
):
    client, _, clock, observer = portal
    ledger_path = tmp_path / "pilot-monitor.sqlite"
    observer.ledger = PilotLedger(
        ledger_path, secret=b"fixture-pilot-key-only-for-tests!", runtime_sha256="e" * 64,
        account_ids=["pilot1", "pilot2"],
    )
    token = register(client, "NeverStoreStudentName")
    request_id = str(uuid4())
    req = {"query": QUERY, "request_id": request_id, "stream": True}

    async def interrupted_stream():
        async def receive():
            return {
                "type": "http.request", "body": json.dumps(req).encode(), "more_body": False,
            }

        async def send(event):
            if b'"type": "answer"' in event.get("body", b""):
                raise OSError("fixture closed transport")

        scope = {
            "type": "http", "method": "POST", "path": PATH, "scheme": "https",
            "query_string": b"", "server": ("vietlaw.test", 443), "root_path": "",
            "asgi": {"version": "3.0", "spec_version": "2.4"},
            "headers": [
                (b"host", b"vietlaw.test"), (b"origin", ORIGIN.encode()),
                (b"cookie", f"{COOKIE}={token}".encode()), (b"content-type", b"application/json"),
            ],
        }
        await client.app(scope, receive, send)

    client.portal.call(interrupted_stream)
    clock.now += timedelta(seconds=2)
    wave_options = {
        "opens_at": START, "observed_until": START + timedelta(seconds=1),
        "ingress_count": 1, "incidents_reviewed": False, "incidents": [], "cost": None,
    }
    pending = observer.ledger.build_wave(now=clock.now, **wave_options)
    assert pending.requests == [] and not pending.capture_complete
    if retry:
        response = submit(client, request_id, stream=True)
        assert response.status_code == 200 and "data: [DONE]" in response.text
    clock.now += timedelta(seconds=10)
    wave = observer.ledger.build_wave(now=clock.now, **wave_options)
    assert wave.capture_complete
    [row] = wave.requests
    assert row.observed_at == START
    assert row.status == ("completed" if retry else "timeout")
    assert row.seconds == (2.0 if retry else 10.0)
    assert row.http_status == (200 if retry else None)
    assert (row.trace is not None) == retry
    blob = ledger_path.read_bytes()
    for value in ("pilot1", "NeverStoreStudentName", request_id, QUERY, token):
        assert value.encode() not in blob
