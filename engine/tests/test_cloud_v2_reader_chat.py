"""Conflicting requests from tabs sharing the same account, with local ASGI and SQLite."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import threading
import time

import pytest

from engine.tests.test_cloud_v2_reader_sync import (
    Backing, CREDS, EMPTY, H, HEADER, LIST, STATE, URL, candidate, key, login, put, student,
)
from engine.tests.test_cloud_v2_v21_portal import post
from VietLawAssist_Cloud_V2.deploy import dashboard


class Gate:
    def __init__(self):
        self.entered = threading.Event()
        self.release = threading.Event()

    async def hold(self):
        self.entered.set()
        assert await asyncio.to_thread(self.release.wait, 10)


class HeldWrite(Backing):
    def __init__(self):
        super().__init__()
        self.gate = Gate()
        self.fail = False

    async def put(self, k, v):
        if k == "pilot1":
            await self.gate.hold()
            if self.fail:
                raise OSError("no acknowledgement")
        await super().put(k, v)


def track(c, gate=None):
    inner = c.app.inner
    submissions = []

    async def wrapped(scope, receive, send):
        if scope.get("path") == "/api/v1/chat" and scope["method"] == "POST":
            submissions.append(1)
            if gate is not None:
                await gate.hold()
        await inner(scope, receive, send)

    c.app.inner = wrapped
    return submissions


def wait_pending(c, future):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and not future.done():
        if "pilot1" in getattr(c.app, "waiting_chats", ()):
            return
        time.sleep(0.005)
    pytest.fail(f"chat did not wait: {future.result().status_code if future.done() else 'pending'}")


@pytest.mark.parametrize("saved", [False, True])
def test_authorized_reader_get_during_chat_only(tmp_path, saved):
    backing = Backing()
    gate = Gate()
    with candidate(tmp_path, backing) as c, ThreadPoolExecutor(1) as pool:
        student(c)
        sid = key(c)
        expected = put(c, sid).json() if saved else EMPTY
        before = dict(backing.data)
        sent = track(c, gate)
        chat = pool.submit(post, c, {"stream": True})
        try:
            assert gate.entered.wait(5)
            assert post(c, {}).status_code == 429
            assert c.get(LIST).status_code == 409
            assert put(c, sid, None, expected["revision"]).status_code == 409
            assert c.get(URL, headers={HEADER: "old"}).status_code == 403
            res = c.get(URL, headers={HEADER: sid})
            assert res.status_code == 200
            assert res.headers[HEADER] == sid and "no-store" in res.headers["cache-control"]
            assert res.json() == expected and backing.data == before
        finally:
            gate.release.set()
        assert chat.result().text.count("[DONE]") == 1 and sent == [1]
        assert len(c.get(LIST).json()["items"]) == 1
        assert c.get(URL).json() == expected


def test_reader_rejects_unconfirmed_chat_snapshot(tmp_path):
    backing = HeldWrite()
    with candidate(tmp_path, backing) as c, ThreadPoolExecutor(1) as pool:
        student(c)
        sid = key(c)
        chat = pool.submit(post, c, {"stream": True})
        try:
            assert backing.gate.entered.wait(5)
            assert c.get(URL, headers={HEADER: sid}).status_code == 409
            assert put(c, sid).status_code == 409
        finally:
            backing.gate.release.set()
        assert chat.result().text.count("[DONE]") == 1


@pytest.mark.parametrize("outcome", ["success", "logout", "failed_save", "timeout"])
def test_one_chat_may_wait_for_reader_ack(tmp_path, outcome, monkeypatch):
    backing = HeldWrite()
    if outcome == "timeout":
        monkeypatch.setattr(dashboard, "READER_WAIT_SECONDS", 0.15, raising=False)
    with candidate(tmp_path, backing) as c, ThreadPoolExecutor(2) as pool:
        student(c)
        sid = key(c)
        sent = track(c)
        write = pool.submit(put, c, sid)
        try:
            assert backing.gate.entered.wait(5)
            assert c.get(URL).status_code == 409
            assert c.get(LIST).status_code == 409
            chat = pool.submit(post, c, {"stream": True})
            wait_pending(c, chat)
            assert not sent
            if outcome == "timeout":
                assert chat.result(timeout=2).status_code == 429
            else:
                assert post(c, {}).status_code == 429
                if outcome == "logout":
                    assert c.post("/auth/logout", headers=H, follow_redirects=False).status_code == 303
                if outcome == "failed_save":
                    backing.fail = True
                assert not sent and not chat.done()
        finally:
            backing.gate.release.set()
        assert write.result().status_code == {"logout": 401, "failed_save": 503}.get(outcome, 200)
        result = chat.result(timeout=6)
        assert result.status_code == {"logout": 401, "failed_save": 503, "timeout": 429}.get(outcome, 200)
        assert sent == ([1] if outcome == "success" else [])
        assert result.text.count("[DONE]") == int(outcome == "success")
        backing.fail = False
        if outcome == "logout":
            login(c, CREDS)
        assert c.get(URL).json()["progress"] == STATE
        assert len(c.get(LIST).json()["items"]) == int(outcome == "success")
        assert not getattr(c.app, "waiting_chats", set())
    with candidate(tmp_path, backing) as c:
        login(c, CREDS)
        assert c.get(URL).json()["progress"] == STATE
        assert len(c.get(LIST).json()["items"]) == int(outcome == "success")
