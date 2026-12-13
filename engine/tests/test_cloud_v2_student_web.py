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


def test_failure_is_closed_and_does_not_disclose_exception():
    def bad():
        raise RuntimeError("private")
    with TestClient(StudentWeb(ORIGIN, HOME, bad),base_url=ORIGIN) as c:
        assert c.get("/").status_code == 200
        r = c.get("/solve")
        assert r.status_code == 503 and "private" not in r.text
        assert c.get("/").content == HOME
