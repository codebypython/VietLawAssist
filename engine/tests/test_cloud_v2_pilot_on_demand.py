import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from starlette.testclient import TestClient

from VietLawAssist_Cloud_V2.data.build_databases import load_schema_sections
from VietLawAssist_Cloud_V2.deploy import dashboard, modal_web, pilot_accounts
from engine.tests.test_cloud_v2_pilot_dashboard import Backing, CREDS, H, ORIGIN, QUESTION


VIETNAM_TZ = timezone(timedelta(hours=7))
OLD_CUTOFF = int(datetime(2030, 1, 15, 12, tzinfo=VIETNAM_TZ).timestamp())
BEFORE_NOON = OLD_CUTOFF - 1800
ONE_DAY = 24 * 60 * 60
COOKIE = "__Host-vietlaw-user"


@pytest.fixture
def clock(monkeypatch):
    clock = SimpleNamespace(now=BEFORE_NOON, monotonic=time.monotonic)
    clock.time = lambda: clock.now
    for module in (dashboard, modal_web, pilot_accounts):
        monkeypatch.setattr(module, "time", clock)
    return clock


@pytest.fixture
def portal_client(tmp_path):
    frontend = tmp_path / "VietLawAssist_Cloud_V2/frontend/dist"
    frontend.mkdir(parents=True)
    (frontend / "index.html").write_text('<div id="root"></div>', encoding="utf-8")
    with closing(sqlite3.connect(tmp_path / "civil.db")) as db, db:
        db.executescript(load_schema_sections()[0])
        db.execute("INSERT INTO corpus_metadata(key,value) VALUES('corpus_sha256','synthetic')")

    def make(backing, worker, expires=None):
        portal = dashboard.Portal(tmp_path, ORIGIN, worker, expires, backing)
        return TestClient(portal, base_url=ORIGIN)

    return make


def register(client, credentials=CREDS):
    return client.post(
        "/auth/register",
        headers=H,
        data={**credentials, "confirm": credentials["password"]},
        follow_redirects=False,
    )


def assert_day_session(response):
    assert response.status_code == 303
    assert response.headers["location"] == "/dashboard"
    cookies = SimpleCookie()
    for header in response.headers.get_list("set-cookie"):
        cookies.load(header)
    assert cookies[COOKIE]["max-age"] == str(ONE_DAY)
    return cookies[COOKIE].value


def test_on_demand_pilot_stays_available_and_keeps_history(portal_client, clock):
    backing = Backing()
    generate = Mock(side_effect=AssertionError("Passive routes must leave the model idle"))
    worker = SimpleNamespace(generate=SimpleNamespace(remote_gen=SimpleNamespace(aio=generate)))

    with portal_client(backing, worker) as client:
        token = assert_day_session(register(client))
        landing = client.get("/dashboard")
        assert landing.status_code == 200
        assert "theo nhu cầu" in landing.text
        assert "Dùng thử đến" not in landing.text
        assert client.get("/health").status_code == 200
        generate.assert_not_called()

        clock.now = OLD_CUTOFF + 60
        assert client.get("/solve").status_code == 200
        reply = client.post("/api/v1/chat", headers=H, json={"query": QUESTION, "stream": True})
        assert reply.status_code == 200
        assert reply.text.count("data: [DONE]") == 1
        assert QUESTION in client.get("/review/1").text

        clock.now = BEFORE_NOON + ONE_DAY - 1
        assert client.get("/dashboard").url.path == "/dashboard"
        clock.now += 1
        expired = client.get("/dashboard", headers={"cookie": COOKIE + "=" + token})
        assert expired.url.path == "/login"
        generate.reset_mock()

        login = client.post("/auth/login", headers=H, data=CREDS, follow_redirects=False)
        renewed_token = assert_day_session(login)
        assert renewed_token != token
        assert "Ông Mã" in client.get("/dashboard").text
        assert client.get("/health").status_code == 200
        generate.assert_not_called()

    with portal_client(backing, worker) as restarted:
        restarted.cookies.set(COOKIE, renewed_token)
        assert QUESTION in restarted.get("/review/1").text
        assert restarted.get("/health").status_code == 200
        generate.assert_not_called()

        for slot in range(2, 11):
            restarted.cookies.clear()
            assert_day_session(register(restarted, {**CREDS, "username": f"Guest{slot}"}))
        restarted.cookies.clear()
        assert "đủ 10 tài khoản" in restarted.get("/register").text
        full = register(restarted, {**CREDS, "username": "Guest11"})
        assert full.status_code == 409
        assert "đủ 10 tài khoản" in full.text
        login = restarted.post("/auth/login", headers=H, data=CREDS, follow_redirects=False)
        assert_day_session(login)
        assert QUESTION in restarted.get("/review/1").text
        generate.assert_not_called()


def test_existing_account_can_log_in_after_its_noon_session_expires(portal_client, clock):
    backing = Backing()
    with portal_client(backing, None, expires=OLD_CUTOFF) as legacy:
        response = register(legacy)
        assert response.status_code == 303
        old_token = legacy.cookies.get(COOKIE)
        assert old_token
        assert legacy.get("/dashboard").url.path == "/dashboard"

    clock.now = OLD_CUTOFF + 1
    with portal_client(backing, None) as updated:
        expired = updated.get("/dashboard", headers={"cookie": COOKIE + "=" + old_token})
        assert expired.url.path == "/login"
        login = updated.post("/auth/login", headers=H, data=CREDS, follow_redirects=False)
        assert assert_day_session(login) != old_token
        landing = updated.get("/dashboard")
        assert landing.status_code == 200
        assert "Chào TuanA!" in landing.text
        assert "Dùng thử đến" not in landing.text
