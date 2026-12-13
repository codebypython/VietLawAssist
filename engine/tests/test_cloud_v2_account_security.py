"""Student credentials on disposable SQLite snapshots. No external network."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import base64
import hashlib
import re
import sqlite3
import zlib

import pytest
from starlette.testclient import TestClient

from engine.tests.test_cloud_v2_admin_off import session
from engine.tests.test_cloud_v2_reader_sync import URL, STATE, key, put
from engine.tests.test_cloud_v2_v21_portal import (
    ADMIN, Backing, CREDS, H, LIST, MANAGE, ORIGIN, SECOND, login, make, post, student,
)
from VietLawAssist_Cloud_V2.deploy.dashboard import COOKIE, Portal
from VietLawAssist_Cloud_V2.deploy.student_web import StudentWeb

ISSUE = "/auth/recovery-code"
CHANGE = "/auth/change-password"
RESET = "/auth/reset-password"
UPDATED = dict(CREDS, password="replacement-for-test")
NEW = dict(password=UPDATED["password"], confirm=UPDATED["password"])


def server(root, backing, enabled=True, admin=False, guest=False):
    make(root, backing)

    def factory():
        return Portal(root, ORIGIN, None, None, backing, campus=True,
                      reader_sync=True, public_guide=True, account_security=enabled,
                      admin=tuple(ADMIN.values()) if admin else None)

    if guest:
        app = StudentWeb(ORIGIN, b"home", factory, guest_login=True,
                         account_security=enabled, account_root=root)
    else:
        app = factory()
    return TestClient(app, base_url=ORIGIN)


def form(client, action):
    html = client.get("/security").text
    body = re.search(r'<form [^>]*action="' + action + r'"[^>]*>(.*?)</form>', html, re.S)[1]
    guard = re.search(r'name="account_session" value="([0-9a-f]{64})"', body)[1]
    assert client.cookies[COOKIE] not in html
    return dict(account_session=guard, current_password=CREDS["password"])


def issue(client):
    page = client.post(ISSUE, headers=H, data=form(client, ISSUE))
    assert page.status_code == 200 and "no-store" in page.headers["cache-control"]
    code = re.search(r'<code id="recovery-code">([A-Za-z0-9_-]{43})</code>', page.text)[1]
    assert page.text.count(code) == 1 and code not in client.get("/security").text
    assert code not in str(page.headers)
    return code


def reset(client, code, name=CREDS["username"]):
    return client.post(RESET, headers=H, follow_redirects=False,
                       data=dict(username=name, recovery_code=code, **NEW))


def test_feature_disabled_by_default_and_no_guest_bypass(tmp_path):
    backing = Backing()
    with make(tmp_path, backing) as c:
        assert 'href="/forgot"' not in c.get("/login").text
        assert c.get("/forgot").status_code == 404
    with server(tmp_path, backing, enabled=False, guest=True) as c:
        assert 'href="/forgot"' not in c.get("/login").text
        assert student(c).status_code == 200
        assert 'href="/security"' not in c.get("/solve").text
        for action in (ISSUE, CHANGE, RESET):
            assert c.post(action, headers=H, data=NEW).status_code == 404


def test_change_reauthenticates_and_revokes_every_session_and_code(tmp_path):
    backing = Backing()
    with server(tmp_path, backing) as c:
        assert 'href="/forgot"' in c.get("/login").text
        assert c.get("/security", follow_redirects=False).status_code == 303
        assert student(c).status_code == 200
        assert 'href="/security"' in c.get("/solve").text
        earlier = session(c)
        assert put(c, key(c)).status_code == 200
        assert post(c, {"stream":True}).status_code == 200
        code = issue(c)
        assert login(c, CREDS).status_code == 200
        other = session(c)
        change = dict(form(c, CHANGE), **NEW)
        bad = c.post(CHANGE, headers=H, data=dict(change, current_password="wrong-test"))
        assert bad.status_code == 401 and "wrong-test" not in bad.text
        assert c.post(CHANGE, headers=H, data=dict(change, confirm="mismatch")).status_code == 422
        changed = c.post(CHANGE, headers=H, data=change, follow_redirects=False)
        assert changed.status_code == 303 and changed.headers["location"] == "/login"
        assert COOKIE not in c.cookies and "storage" in changed.headers["clear-site-data"]
    with server(tmp_path, backing) as c:
        for previous in (earlier, other):
            assert c.get(LIST, headers=previous).status_code == 401
        assert reset(c, code).status_code == 401
        assert login(c, CREDS).status_code == 401
        assert login(c, UPDATED).status_code == 200
        assert c.get(URL).json()["progress"] == STATE
        assert len(c.get(LIST).json()["items"]) == 1


def test_rotated_code_is_hashed_one_use_and_survives_rollback(tmp_path):
    b = Backing()
    with server(tmp_path, b) as c:
        student(c)
        student_session = session(c)
        assert put(c, key(c)).status_code == 200
        old = issue(c)
        code = issue(c)
        assert old != code
        blob = zlib.decompress(b.data["accounts"])
        for secret in (old, code, CREDS["password"]):
            assert secret.encode() not in blob
        assert hashlib.sha256(code.encode()).digest() in blob
    with server(tmp_path, b, enabled=False) as c:
        assert login(c, CREDS).status_code == 200
        with closing(sqlite3.connect(c.app.path("accounts"))) as db:
            assert db.execute("PRAGMA user_version").fetchone() == (2,)
    with server(tmp_path, b) as c:
        assert reset(c, old).status_code == 401
        unknown = reset(c, code, "UnknownStudent")
        assert unknown.status_code == 401 and code not in unknown.text
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = sorted(pool.map(lambda _: reset(c, code).status_code, range(2)))
        assert statuses == [303, 401]
        assert c.get(LIST, headers=student_session).status_code == 401
    with server(tmp_path, b) as c:
        assert reset(c, code).status_code == 401
        assert login(c, CREDS).status_code == 401
        assert login(c, UPDATED).status_code == 200
        assert c.get(URL).json()["progress"] == STATE


def test_session_binding_roles_origin_and_rate_limits(tmp_path):
    with server(tmp_path, Backing(), admin=True) as c:
        assert c.post(ISSUE, headers=H, data=NEW).status_code == 401
        student(c)
        params = form(c, ISSUE)
        assert c.post(ISSUE, data=params).status_code == 403
        assert c.post(ISSUE, headers=H, json=params).status_code == 415
        assert c.post(ISSUE, headers=H, data=dict(params, username="someone")).status_code == 422
        assert c.post(CHANGE, headers=H, data=dict(params, **NEW)).status_code == 403
        assert c.post(ISSUE, headers=H, data=dict(params, current_password="incorrect")).status_code == 401
        assert c.post(ISSUE, headers=H, data=dict(params, account_session="é")).status_code == 403
        assert c.post(ISSUE, headers=H, data=dict(params, current_password="a"*4500)).status_code == 413
        student(c, SECOND)
        assert c.post(ISSUE, headers=H, data=params).status_code == 403
        assert reset(c, "invalid").status_code == 403
        login(c, CREDS)
        assert c.post(ISSUE, headers=H, data=params).status_code == 403
        code = issue(c)
        login(c, ADMIN)
        assert c.get("/security").status_code == 403
        assert c.post(ISSUE, headers=H, data=params).status_code == 403
        assert c.post(MANAGE + "lock", headers=H, json={}).status_code == 200
        c.cookies.clear()
        assert reset(c, code).status_code == 401
        assert login(c, UPDATED).status_code == 401
        c.cookies.clear()
        assert reset(c, code, ADMIN["username"]).status_code == 401
        for _ in range(5):
            assert reset(c, "invalid", SECOND["username"]).status_code == 401
        assert reset(c, "invalid", SECOND["username"].swapcase()).status_code == 429


@pytest.mark.parametrize("committed", [False, True])
def test_unconfirmed_write_never_displays_code_or_reports_success(tmp_path, committed):
    class Fault(Backing):
        broken = False

        async def put(self, k, v):
            if k == "accounts" and self.broken:
                if committed:
                    await super().put(k, v)
                raise OSError("unacknowledged")
            await super().put(k, v)

    b = Fault()
    with server(tmp_path, b) as c:
        student(c)
        keep = session(c)
        params = form(c, ISSUE)
        b.broken = True
        result = c.post(ISSUE, headers=H, data=params)
        assert result.status_code == 503 and 'id="recovery-code"' not in result.text
        change = dict(form(c, CHANGE), **NEW)
        assert c.post(CHANGE, headers=H, data=change).status_code == 503
        b.broken = False
        assert c.get(LIST, headers=keep).status_code == (401 if committed else 200)
        assert login(c, UPDATED if committed else CREDS).status_code == 200


def test_guest_and_portal_use_only_bundled_scripts_with_csp(tmp_path):
    b = Backing()
    dist = tmp_path / "VietLawAssist_Cloud_V2/frontend/dist"
    dist.mkdir(parents=True)
    script = 'document.body.classList.add("enhanced");'
    (dist/"account-entry.js").write_text(script, encoding="utf8")
    (dist/"account-entry.css").write_text(".entry{color:navy}", encoding="utf8")
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    with server(tmp_path, b, guest=True) as c:
        page = c.get("/login")
        assert c.app.started is None and 'href="/forgot"' in page.text
        for response in (page, c.get("/forgot"), c.get("/register")):
            assert script in response.text and ".entry{color:navy}" in response.text
            assert f"script-src 'sha256-{digest}'" in response.headers["content-security-policy"]
            assert "no-store" in response.headers["cache-control"]
        student(c)
        assert script in c.get("/security").text


@pytest.mark.parametrize("action", [CHANGE, RESET])
def test_post_redirect_displays_only_one_server_confirmed_notice(tmp_path, action):
    with server(tmp_path, Backing(), guest=True) as c:
        student(c)
        if action == CHANGE:
            done = c.post(action, headers=H, data=dict(form(c, CHANGE), **NEW), follow_redirects=False)
        else:
            code = issue(c)
            c.cookies.clear()
            done = reset(c, code)
        assert done.status_code == 303 and done.headers["location"] == "/login"
        assert COOKIE not in c.cookies and "storage" in done.headers["clear-site-data"]
        flash = "__Host-vietlaw-password-update"
        value = c.cookies[flash]
        page = c.get("/login")
        assert 'role="status"' in page.text and 'role="alert"' not in page.text
        assert ("Đã đổi mật khẩu" if action == CHANGE else "Đã đặt lại mật khẩu") in page.text
        assert "no-store" in page.headers["cache-control"]
        assert value not in page.text and CREDS["username"] not in page.text
        assert flash not in c.cookies
        for cookie in (value, "changed"):
            assert 'role="status"' not in c.get("/login", headers={"cookie": f"{flash}={cookie}"}).text
        assert 'role="status"' not in c.get("/login?changed=1").text


def test_reloading_issuance_cannot_rotate_again_and_pagehide_clears_secret(tmp_path):
    with server(tmp_path, Backing()) as c:
        student(c)
        data = form(c, ISSUE)
        first = c.post(ISSUE, headers=H, data=data)
        code = re.search(r'<code id="recovery-code">([A-Za-z0-9_-]{43})</code>', first.text)[1]
        assert "pagehide" in first.text and "script-src 'sha256-" in first.headers["content-security-policy"]
        assert c.post(ISSUE, headers=H, data=data).status_code == 403
        c.cookies.clear()
        assert reset(c, code).status_code == 303
