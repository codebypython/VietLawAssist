"""Only the static home page is reachable before the account gateway starts."""
import asyncio
from starlette.testclient import TestClient
from starlette.responses import Response

from VietLawAssist_Cloud_V2.deploy.student_web import StudentWeb
from VietLawAssist_Cloud_V2.deploy.dashboard import Portal
from engine.tests.test_cloud_v2_pilot_dashboard import ORIGIN, CREDS, H, Backing, make

HOME = b'<html><a href="/login">Login</a><a href="/register">Register</a></html>'


def test_home_is_immediate_and_protected_pages_stay_private(tmp_path):
    backing = Backing()
    make(tmp_path, backing)
    starts = []
    def factory():
        starts.append(True)
        return Portal(tmp_path, ORIGIN, None, None, backing, campus=True)
    with TestClient(StudentWeb(ORIGIN, HOME, factory), base_url=ORIGIN, follow_redirects=False) as c:
        assert not starts
        r = c.get("/")
        assert r.status_code == 200 and r.content == HOME
        assert "no-store" in r.headers["cache-control"] and "content-security-policy" in r.headers
        assert c.head("/").headers["content-length"] == str(len(HOME))
        assert c.get("/", headers={"host":"unknown.test"}).status_code == 403
        assert not starts
        assert c.get("/solve").headers["location"] == "/login"
        assert c.get("/api/v1/conversations").status_code == 401
        assert c.get("/login").status_code == c.get("/register").status_code == 200
        assert c.get("/", headers={"cookie":"__Host-vietlaw-user=expired"}).content == HOME
        assert c.post("/auth/register", headers=H, data={**CREDS,"confirm":CREDS["password"]}).status_code == 303
        assert c.get("/").headers["location"] == "/solve?overview=1"
        assert c.get("/solve").status_code == 200
        assert c.get("/api/v1/admin/overview").status_code == 403
        assert c.get("/api/v1/me").headers["cache-control"] == "no-store"
        assert starts == [True]


def test_first_concurrent_requests_share_startup_and_close_once():
    events = []
    async def inner(scope, receive, send):
        if scope["type"] == "lifespan":
            events.append((await receive())["type"])
            await asyncio.sleep(0.01)
            await send({"type":"lifespan.startup.complete"})
            events.append((await receive())["type"])
            return await send({"type":"lifespan.shutdown.complete"})
        return await Response("ok", headers={"cache-control":"no-store"})(scope, receive, send)
    with TestClient(StudentWeb(ORIGIN, HOME, lambda: inner),base_url=ORIGIN) as c:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=4) as pool:
            assert list(pool.map(lambda _: c.get("/login").text,range(4))) == ["ok"]*4
        assert "immutable" in c.get("/assets/index-Abcd1234.js").headers["cache-control"]
        assert "no-store" in c.get("/assets/index.js").headers["cache-control"]
        assert "no-store" in c.get("/api/v1/me").headers["cache-control"]
    assert events == ["lifespan.startup", "lifespan.shutdown"]


def test_failed_storage_startup_does_not_leak_lifespan_events_into_recovery():
    attempts = []
    events = []

    def factory():
        attempt = len(attempts) + 1
        attempts.append(attempt)

        async def inner(scope, receive, send):
            if scope["type"] == "lifespan":
                if attempt <= 2:
                    # The account store can fail before the ASGI startup is read.
                    raise RuntimeError("storage not confirmed")
                events.append((await receive())["type"])
                await send({"type": "lifespan.startup.complete"})
                events.append((await receive())["type"])
                return await send({"type": "lifespan.shutdown.complete"})
            return await Response("ready")(scope, receive, send)

        return inner

    with TestClient(StudentWeb(ORIGIN, HOME, factory), base_url=ORIGIN) as client:
        for _ in range(2):
            response = client.get("/solve")
            assert response.status_code == 503
            assert response.headers["retry-after"] == "3"
            assert "storage not confirmed" not in response.text
        assert client.get("/solve").text == "ready"
        assert client.get("/solve").text == "ready"
        assert attempts == [1, 2, 3]
        assert events == ["lifespan.startup"]
    assert events == ["lifespan.startup", "lifespan.shutdown"]


def test_failure_is_closed_and_does_not_disclose_exception():
    def bad():
        raise RuntimeError("private")
    with TestClient(StudentWeb(ORIGIN, HOME, bad),base_url=ORIGIN) as c:
        assert c.get("/").status_code == 200
        r = c.get("/solve")
        assert r.status_code == 503 and "private" not in r.text
        assert c.get("/").content == HOME


def test_idle_expiry_visible_for_modal_dict_and_account_pages(tmp_path):
    from VietLawAssist_Cloud_V2.deploy import account_pages, dashboard
    backing = Backing()
    make(tmp_path,backing)
    class MockDict(dashboard.Snapshots):
        async def put(self,key,value):
            await backing.put(key,value)
        async def get(self,key):
            return await backing.get(key)
    portal = Portal(tmp_path,ORIGIN,None,None,MockDict(None),campus=True)
    with TestClient(portal,base_url=ORIGIN,follow_redirects=False) as c:
        assert c.post("/auth/register",headers=H,data={**CREDS,"confirm":CREDS["password"]}).status_code==303
        data=c.get("/api/v1/me").json()
        assert data["retention_days"]==30 and data["idle_expiry_days"]==7
    for response in (account_pages.entry(True),account_pages.landing()):
        assert "lưu trong 30 ngày" not in response.body.decode()
        assert "7 ngày" in response.body.decode()


def test_queue_does_not_consume_generation_timer_and_total_stays_bounded():
    from VietLawAssist_Cloud_V2.deploy.modal_web import CampusLLM, CAMPUS_REQUEST_SECONDS, request_deadline
    import time
    from types import SimpleNamespace
    async def run():
        async def generate(payload):
            await asyncio.sleep(.14)
            yield "complete"
        worker = SimpleNamespace(generate=SimpleNamespace(remote_gen=SimpleNamespace(aio=generate)))
        llm = CampusLLM(worker, budget=.22)
        assert 100 <= CAMPUS_REQUEST_SECONDS <= 115
        for _ in range(4):
            await llm.capacity.acquire()
        asyncio.get_running_loop().call_later(.14, llm.capacity.release)
        guard = request_deadline.set(time.monotonic()+1)
        try:
            events = [item async for item in llm.stream_chat(messages=[],temperature=0)]
            assert events[-1]["finish_reason"] == "stop"
        finally:
            request_deadline.reset(guard)
    asyncio.run(run())


def test_queued_request_cannot_overrun_deadline_or_start_after_expiry():
    from VietLawAssist_Cloud_V2.deploy.modal_web import CampusLLM, request_deadline
    from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMError
    import time
    import pytest
    async def run():
        llm = CampusLLM(None)
        for _ in range(4):
            await llm.capacity.acquire()
        guard = request_deadline.set(time.monotonic()+.03)
        try:
            with pytest.raises(CloudLLMError) as error:
                async with asyncio.timeout(.6):
                    _ = [item async for item in llm.stream_chat(messages=[],temperature=0)]
            assert error.value.code == "LLM_TIMEOUT"
        finally:
            request_deadline.reset(guard)
    asyncio.run(run())
