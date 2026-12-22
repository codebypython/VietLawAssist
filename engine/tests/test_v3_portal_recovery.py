"""Verify request recovery through the authenticated campus gateway."""
import asyncio
from contextlib import closing
import json
import sqlite3
import uuid
import zlib

import pytest
from starlette.responses import JSONResponse, StreamingResponse
from starlette.testclient import TestClient

from engine.tests.test_cloud_v2_pilot_dashboard import Backing, CREDS, H, ORIGIN, make
from VietLawAssist_Cloud_V2.deploy.dashboard import COOKIE, Portal


@pytest.fixture(autouse=True)
def _fake_tokenizer(monkeypatch):
    from VietLawAssist_Cloud_V2.backend import evidence_packing

    monkeypatch.delenv("VIETLAW_V3_ACCOUNTS", raising=False)
    # These locally handled turns never reach an LLM. Tokenizer/template
    # behavior has its own tests with the verified Qwen assets.
    monkeypatch.setattr(evidence_packing, "load_qwen_tokenizer", lambda _: object())


def _register(client, name=CREDS["username"]):
    result = client.post(
        "/auth/register",
        data={**CREDS, "username": name, "confirm": CREDS["password"]},
        headers=H,
    )
    assert result.status_code == 200
    return client.cookies.get(COOKIE)


def _write_fixture(path, phase):
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("CREATE TABLE IF NOT EXISTS recovery_fixture (phase TEXT)")
        connection.execute("INSERT INTO recovery_fixture VALUES (?)", (phase,))


def _saved_fixture(backing, slot, path):
    path.write_bytes(zlib.decompress(backing.data[slot]))
    with closing(sqlite3.connect(path)) as connection:
        return [row[0] for row in connection.execute("SELECT phase FROM recovery_fixture ORDER BY rowid")]


@pytest.mark.parametrize("enabled", [False, True])
def test_forwards_v3_fields_with_authenticated_scope_and_keeps_legacy_mode(
    tmp_path, monkeypatch, enabled,
):
    monkeypatch.setenv("VIETLAW_V3_ENABLED", "1" if enabled else "0")
    backing = Backing()
    with make(tmp_path, backing) as client:
        first = _register(client)
        client.cookies.clear()
        second = _register(client, "BanHai")
        observed = []

        async def backend(scope, receive, send):
            body = json.loads((await receive())["body"])
            observed.append({
                "body": body,
                "slot": dict(scope["headers"])[b"x-vietlaw-pilot-login"].decode(),
                "namespace": scope.get("vietlaw.account_namespace"),
                "claim": callable(scope.get("vietlaw.persist_replay_claim")),
                "result": callable(scope.get("vietlaw.persist_replay_result")),
            })
            await JSONResponse({"received": True})(scope, receive, send)

        client.app.apps.update(pilot1=backend, pilot2=backend)
        payload = {
            "query": "Giải thích cấp dưỡng",
            "request_id": str(uuid.uuid4()),
            "as_of": "2026-12-14",
            "account_namespace": "pilot10",
        }
        for slot, token in [("pilot1", first), ("pilot2", second)]:
            response = client.post(
                "/api/v1/chat",
                headers={**H, "cookie": f"{COOKIE}={token}", "x-vietlaw-pilot-login": "pilot10"},
                json=payload,
            )
            assert response.status_code == 200
            assert observed[-1] == {
                "body": payload, "slot": slot, "namespace": slot if enabled else None,
                "claim": enabled, "result": enabled,
            }
        client.cookies.clear()
        assert client.post("/api/v1/chat", headers=H, json=payload).status_code == 401
        assert len(observed) == 2


@pytest.mark.parametrize("transport_failure", ["cancelled", "closed_send"])
def test_v3_chat_drains_after_client_disconnect_and_snapshots_before_ack(
    tmp_path, monkeypatch, transport_failure,
):
    monkeypatch.setenv("VIETLAW_V3_ENABLED", "1")
    backing = Backing()
    with make(tmp_path, backing) as client:
        token = _register(client)

        async def exercise():
            portal = client.app
            request_id = str(uuid.uuid4())
            admitted = asyncio.Event()
            release = asyncio.Event()
            calls = 0

            async def backend(scope, receive, send):
                nonlocal calls
                body = json.loads((await receive())["body"])
                assert body["request_id"] == request_id
                assert scope["vietlaw.account_namespace"] == "pilot1"

                async def events():
                    nonlocal calls
                    calls += 1
                    _write_fixture(portal.path("pilot1"), "claim")
                    assert await scope["vietlaw.persist_replay_claim"]()
                    assert _saved_fixture(backing, "pilot1", tmp_path / "claim.db") == ["claim"]
                    admitted.set()
                    await release.wait()
                    _write_fixture(portal.path("pilot1"), "result")
                    assert await scope["vietlaw.persist_replay_result"]()
                    yield 'data: {"type":"answer","content":"saved"}\n\n'

                await StreamingResponse(events(), media_type="text/event-stream")(scope, receive, send)

            portal.apps["pilot1"] = backend
            scope = {
                "type": "http", "method": "POST", "path": "/api/v1/chat", "scheme": "https",
                "query_string": b"", "server": ("vietlaw.test", 443), "root_path": "",
                "asgi": {"version": "3.0", "spec_version": "2.3" if transport_failure == "cancelled" else "2.4"},
                "headers": [(b"host", b"vietlaw.test"), (b"origin", ORIGIN.encode()),
                            (b"cookie", f"{COOKIE}={token}".encode())],
            }
            writes = []
            sent = False

            async def receive():
                nonlocal sent
                if sent:
                    return {"type": "http.disconnect"}
                sent = True
                body = json.dumps({"query": "fixture", "request_id": request_id}).encode()
                return {"type": "http.request", "body": body, "more_body": False}

            async def send(event):
                if transport_failure == "closed_send":
                    raise OSError("fixture closed connection")
                writes.append(event)

            request = asyncio.create_task(portal(scope, receive, send))
            try:
                await asyncio.wait_for(admitted.wait(), timeout=2.0)
                assert portal.history_locks["pilot1"].locked()
                if transport_failure == "cancelled":
                    request.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await request
                    assert portal.history_locks["pilot1"].locked()
            finally:
                release.set()
                if portal.replay_tasks:
                    await asyncio.wait_for(asyncio.gather(*portal.replay_tasks), timeout=3.0)
            if transport_failure == "closed_send":
                await request
            assert not portal.history_locks["pilot1"].locked()
            assert calls == 1
            assert _saved_fixture(backing, "pilot1", tmp_path / "result.db") == ["claim", "result"]
            assert not any(b"saved" in event.get("body", b"") for event in writes)

        client.portal.call(exercise)



def test_v3_rate_limit_counts_new_request_ids_and_allows_recovery(tmp_path, monkeypatch):
    monkeypatch.setenv("VIETLAW_V3_ENABLED", "1")
    with make(tmp_path, Backing()) as client:
        _register(client)
        calls = []

        async def backend(scope, receive, send):
            data = json.loads((await receive())["body"])
            calls.append(data["request_id"])
            await JSONResponse({"received": True})(scope, receive, send)

        client.app.apps["pilot1"] = backend

        def submit(request_id):
            return client.post(
                "/api/v1/chat", headers=H, json={"query": "fixture", "request_id": request_id},
            )

        request_ids = [str(uuid.uuid4()) for _ in range(9)]
        for request_id in request_ids[:8]:
            assert submit(request_id).status_code == 200
        assert submit(request_ids[8]).status_code == 429
        for _ in range(3):
            assert submit(request_ids[7]).status_code == 200
        assert calls == request_ids[:8] + [request_ids[7]] * 3



@pytest.fixture
def real_portal(tmp_path, monkeypatch):
    monkeypatch.setenv("VIETLAW_V3_ENABLED", "1")
    make(tmp_path, Backing())

    def open_portal(backing):
        portal = Portal(tmp_path, ORIGIN, None, None, backing, campus=True)
        return TestClient(portal, base_url=ORIGIN)

    return open_portal


def _post(client, req, token=None, **updates):
    headers = H if token is None else {**H, "cookie": f"{COOKIE}={token}"}
    return client.post("/api/v1/chat", headers=headers, json={**req, **updates})


def test_v3_replay_restores_from_student_snapshot_and_cannot_cross_accounts(real_portal):
    backing = Backing()
    req = {
        "query": "Bạn là ai?", "request_id": str(uuid.uuid4()), "as_of": "2026-12-14",
        "stream": False,
    }
    with real_portal(backing) as client:
        first_token = _register(client)
        assert client.get("/health").json()["features"]["request_replay"]
        response = _post(client, req)
        assert response.status_code == 200, response.text
        original = response.json()
        assert original["provenance"]["as_of"] == req["as_of"]
        assert original["request_id"] == req["request_id"]
        assert _post(client, req, as_of="2026-12-13").status_code == 409
        client.cookies.clear()
        second_token = _register(client, "BanHai")
        response = _post(client, req, query="Xin chào!")
        assert response.status_code == 200, response.text
        assert response.json()["request_id"] == req["request_id"]

    with real_portal(backing) as client:
        assert _post(client, req, token=first_token).json() == original
        first_headers = {**H, "cookie": f"{COOKIE}={first_token}"}
        items = client.get("/api/v1/conversations", headers=first_headers).json()["items"]
        assert len(items) == 1
        conversation_url = "/api/v1/conversations/" + str(items[0]["id"])
        turns = client.get(conversation_url, headers=first_headers).json()["turns"]
        assert [turn["query"] for turn in turns] == [req["query"]]
        assert turns[0]["answer"] == original["answer"]
        assert client.delete(conversation_url, headers=first_headers).status_code == 200
        assert _post(client, req, token=first_token).status_code == 410
        second_headers = {**H, "cookie": f"{COOKIE}={second_token}"}
        second_items = client.get("/api/v1/conversations", headers=second_headers).json()["items"]
        assert [item["title"] for item in second_items] == ["Xin chào!"]

    with real_portal(backing) as client:
        assert _post(client, req, token=first_token).status_code == 410


def test_v3_unconfirmed_snapshot_can_retry_same_id_without_repeating_turn(real_portal):
    class InterruptedBacking(Backing):
        fail_after_claim = True
        claim_committed = False

        async def put(self, key, value):
            if key == "pilot1":
                if self.claim_committed and self.fail_after_claim:
                    raise OSError("fixture outage")
                self.claim_committed = True
            await super().put(key, value)

    backing = InterruptedBacking()
    req = {"query": "Bạn là ai?", "request_id": str(uuid.uuid4()), "stream": False}
    with real_portal(backing) as client:
        _register(client)
        response = _post(client, req)
        assert response.status_code == 503
        assert response.json()["code"] == "request_storage_unconfirmed"
        assert "answer" not in response.json()
        backing.fail_after_claim = False
        response = _post(client, req)
        assert response.status_code == 200
        items = client.get("/api/v1/conversations").json()["items"]
        assert len(items) == 1
        turns = client.get("/api/v1/conversations/" + str(items[0]["id"])).json()["turns"]
        assert len(turns) == 1 and turns[0]["answer"] == response.json()["answer"]



def test_v3_canary_only_exposes_replay_to_selected_account_slots(real_portal, monkeypatch):
    monkeypatch.setenv("VIETLAW_V3_ACCOUNTS", "pilot1,pilot2")
    with real_portal(Backing()) as client:
        for number in (1, 2, 3):
            client.cookies.clear()
            _register(client, f"SinhVien{number}")
            health = client.get("/health").json()
            assert health["features"].get("request_replay", False) is (number <= 2)
            assert client.app.apps[f"pilot{number}"].state.settings.v3_enabled is (number <= 2)


def test_invalid_canary_account_slot_fails_closed(tmp_path, monkeypatch):
    monkeypatch.setenv("VIETLAW_V3_ENABLED", "1")
    monkeypatch.setenv("VIETLAW_V3_ACCOUNTS", "pilot11")
    with pytest.raises(ValueError, match="VIETLAW_V3_ACCOUNTS"):
        Portal(tmp_path, ORIGIN, None, None, Backing(), campus=True)
