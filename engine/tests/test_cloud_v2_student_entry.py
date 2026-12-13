"""The public entry points may serve only bundled guest content before startup."""
import gzip
import threading

import pytest
from starlette.testclient import TestClient

from VietLawAssist_Cloud_V2.deploy import account_pages, student_web
from VietLawAssist_Cloud_V2.deploy.dashboard import Portal
from engine.tests.test_cloud_v2_pilot_dashboard import Backing, CREDS, H, ORIGIN, make

HOME = b"<html>" + b"Welcome " * 150 + b"</html>"


def test_guest_login_get_prepares_code_only_while_user_types(monkeypatch):
    starts = []
    entered = threading.Event()
    release = threading.Event()
    imports = []

    def preload():
        imports.append(True)
        entered.set()
        assert release.wait(5)

    monkeypatch.setattr(student_web, "_import_portal", preload, raising=False)
    app = student_web.StudentWeb(ORIGIN, HOME, lambda: starts.append(True), guest_login=True)
    with TestClient(app, base_url=ORIGIN, follow_redirects=False) as c:
        try:
            assert c.get("/").content == HOME
            assert c.get("/login", headers={"host": "wrong.test"}).status_code == 403
            head = c.head("/login")
            assert head.status_code == 200 and not head.content and not imports
            response = c.get("/login?username=ignored")
            assert entered.wait(2)
            assert response.status_code == 200 and response.content == account_pages.entry().body
            assert response.headers["content-security-policy"] == account_pages.entry().headers["content-security-policy"]
            assert "form-action 'self'" in response.headers["content-security-policy"]
            assert "7 ngày" in response.text and "ignored" not in response.text
            assert response.headers["x-frame-options"] == "DENY"
            assert response.headers["x-robots-tag"] == "noindex, nofollow"
            assert c.get("/login").content == response.content
            assert c.get("/").content == HOME
            assert not starts and imports == [True]
        finally:
            release.set()


@pytest.mark.parametrize("path", ["/", "/login"])
def test_only_fixed_public_bytes_compressed_with_cookie_and_encoding_vary(path):
    app = student_web.StudentWeb(ORIGIN, HOME, None, guest_login=True)
    with TestClient(app, base_url=ORIGIN) as c:
        source = HOME if path == "/" else account_pages.entry().body
        with c.stream("GET", path, headers={"accept-encoding": "gzip"}) as response:
            wire = b"".join(response.iter_raw())
            assert response.headers["content-encoding"] == "gzip"
            assert gzip.decompress(wire) == source
            assert len(wire) == int(response.headers["content-length"]) < len(source)
            assert "set-cookie" not in response.headers
        assert c.head(path, headers={"accept-encoding": "gzip"}).headers["content-length"] == str(len(wire))
        plain = c.get(path, headers={"accept-encoding": "gzip;q=0, *"})
        assert plain.content == source and "content-encoding" not in plain.headers
        for res in (plain, response):
            assert res.headers["cache-control"] == "no-store"
            assert {"cookie", "accept-encoding"} <= set(res.headers["vary"].lower().replace(" ", "").split(","))


def test_no_guest_shortcut_for_session_or_capacity_check(tmp_path):
    backing = Backing()
    make(tmp_path, backing)
    starts = []

    def factory():
        starts.append(True)
        return Portal(tmp_path, ORIGIN, None, None, backing, campus=True)

    app = student_web.StudentWeb(ORIGIN, HOME, factory, guest_login=True)
    with TestClient(app, base_url=ORIGIN, follow_redirects=False) as c:
        assert c.get("/login", headers={"cookie":"__Host-vietlaw-user=expired"}).status_code == 200
        assert starts == [True]
        assert c.post("/auth/login", data=CREDS).status_code == 403
        assert c.post("/login", headers=H, data=CREDS).status_code == 405
        assert c.get("/solve").status_code == 303
        assert c.get("/api/v1/me").status_code == 401
        assert c.post("/auth/register", headers=H, data={**CREDS, "confirm":CREDS["password"]}).status_code == 303
        assert c.get("/login").status_code == c.get("/register").status_code == 303
        assert c.get("/").headers["location"] == "/solve?overview=1"
        c.cookies.clear()
        portal = app.started.result()
        portal.store.count = lambda: account_pages.MAX_ACCOUNTS
        assert account_pages.FULL_MESSAGE in c.get("/register").text
        assert "content-encoding" not in c.get("/login").headers
        portal.suspended = True
        assert c.get("/login").status_code != 200


@pytest.mark.parametrize("path,headers", [
    ("/register", {}), ("/solve", {}), ("/login", {"cookie":"unrelated=x"}),
    ("/login", {"authorization":"Bearer ignored"}), ("/api/v1/me", {}),
])
def test_startup_unavailable_is_not_hidden_for_dependent_requests(path, headers):
    def bad():
        raise RuntimeError("private error")

    with TestClient(student_web.StudentWeb(ORIGIN, HOME, bad, guest_login=True), base_url=ORIGIN) as c:
        res = c.get(path, headers=headers)
        assert res.status_code == 503 and "private error" not in res.text
        assert "content-encoding" not in res.headers and res.headers["cache-control"] == "no-store"


def test_import_failure_does_not_break_real_login_or_leave_failed_session(tmp_path, monkeypatch):
    backing = Backing()
    make(tmp_path, backing)
    attempts = []

    def broken():
        attempts.append(1)
        raise ImportError("do not disclose")

    monkeypatch.setattr(student_web, "_import_portal", broken)
    app = student_web.StudentWeb(ORIGIN, HOME,
                                 lambda: Portal(tmp_path, ORIGIN, None, None, backing, campus=True),
                                 guest_login=True)
    with TestClient(app, base_url=ORIGIN, follow_redirects=False) as c:
        assert c.get("/login").content == account_pages.entry().body
        bad = c.post("/auth/login", headers=H, data=CREDS)
        assert attempts == [1] and bad.status_code == 401 and "set-cookie" not in bad.headers
        assert "content-encoding" not in bad.headers and "do not disclose" not in bad.text
        assert c.post("/auth/register", headers=H, data={**CREDS, "confirm":CREDS["password"]}).status_code == 303
        assert c.get("/api/v1/me").json()["username"] == CREDS["username"]


def test_concurrent_first_reads_wait_for_one_import_and_share_factory(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    backing = Backing()
    make(tmp_path, backing)
    starts = []
    waiters = []
    both = threading.Event()
    release = threading.Event()

    def pause():
        assert release.wait(5)

    def factory():
        starts.append(1)
        return Portal(tmp_path, ORIGIN, None, None, backing, campus=True)

    monkeypatch.setattr(student_web, "_import_portal", pause)
    app = student_web.StudentWeb(ORIGIN, HOME, factory, guest_login=True)

    async def counted(scope, receive, send):
        if scope.get("path") in ("/register", "/api/v1/me"):
            waiters.append(scope["path"])
            if len(waiters) == 2:
                both.set()
        await app(scope, receive, send)

    with TestClient(counted, base_url=ORIGIN, follow_redirects=False) as c, ThreadPoolExecutor(2) as pool:
        c.get("/login")
        try:
            registration = pool.submit(c.get, "/register")
            identity = pool.submit(c.get, "/api/v1/me")
            assert both.wait(2)
            assert c.get("/").content == HOME and not starts
        finally:
            release.set()
        assert registration.result().status_code == 200
        assert identity.result().status_code == 401
        assert starts == [1]
