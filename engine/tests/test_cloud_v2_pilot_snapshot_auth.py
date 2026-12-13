"""Offline account snapshot failures and recovery through the portal."""

from VietLawAssist_Cloud_V2.deploy.dashboard import COOKIE
from engine.tests.test_cloud_v2_pilot_dashboard import Backing, CREDS, H, make


WRITE_ERROR = "synthetic snapshot storage failure"
REGISTRATION = {**CREDS, "confirm": CREDS["password"]}


class FailingBacking(Backing):
    def __init__(self):
        super().__init__()
        self.put_attempts = 0
        self.fail_next_put = False
        self.outage = False

    async def put(self, key, value):
        self.put_attempts += 1
        if self.outage:
            raise OSError(WRITE_ERROR)
        if self.fail_next_put:
            self.fail_next_put = False
            raise OSError(WRITE_ERROR)
        await super().put(key, value)


def test_registration_retries_snapshot_and_restores_in_new_lifespan(tmp_path):
    backing = FailingBacking()
    with make(tmp_path / "first", backing) as client:
        attempts_before_registration = backing.put_attempts
        backing.fail_next_put = True

        response = client.post("/auth/register", headers=H, data=REGISTRATION)

        assert response.url.path == "/dashboard"
        assert response.status_code == 200
        assert backing.put_attempts >= attempts_before_registration + 2
        token = client.cookies.get(COOKIE)
        assert token

    with make(tmp_path / "restarted", backing) as client:
        response = client.get("/dashboard", headers={"cookie": f"{COOKIE}={token}"})
        assert response.url.path == "/dashboard"
        assert response.status_code == 200
        assert CREDS["username"] in response.text

        response = client.post("/auth/login", headers=H, data=CREDS)
        assert response.url.path == "/dashboard"
        assert client.cookies.get(COOKIE)


def test_registration_returns_503_without_cookie_and_can_be_retried(tmp_path):
    backing = FailingBacking()
    with make(tmp_path, backing) as client:
        backing.outage = True

        response = client.post(
            "/auth/register", headers=H, data=REGISTRATION, follow_redirects=False
        )

        assert response.status_code == 503
        assert client.cookies.get(COOKIE) is None
        assert WRITE_ERROR not in response.text

        backing.outage = False
        response = client.post("/auth/register", headers=H, data=REGISTRATION)
        assert response.url.path == "/dashboard"
        assert response.status_code == 200
        assert client.cookies.get(COOKIE)


def test_logout_returns_503_and_clears_browser_cookie_during_snapshot_outage(tmp_path):
    backing = FailingBacking()
    with make(tmp_path, backing) as client:
        response = client.post("/auth/register", headers=H, data=REGISTRATION)
        assert response.url.path == "/dashboard"
        assert client.cookies.get(COOKIE)

        backing.outage = True
        response = client.post("/auth/logout", headers=H, follow_redirects=False)

        assert response.status_code == 503
        assert COOKIE in response.headers.get("set-cookie", "")
        assert client.cookies.get(COOKIE) is None
        assert WRITE_ERROR not in response.text


def test_no_history_reassigned_if_account_store_disappears(tmp_path):
    import pytest
    from engine.tests.test_cloud_v2_pilot_dashboard import sign_up, QUESTION

    db = Backing()
    with make(tmp_path, db) as c:
        sign_up(c)
        reply = c.post("/api/v1/chat", headers=H, json={"query": QUESTION, "stream": True})
        assert reply.status_code == 200 and "pilot1" in db.data
    del db.data["accounts"]
    with pytest.raises(RuntimeError, match="unassigned history"):
        with make(tmp_path, db):
            pass
    assert "pilot1" in db.data and "accounts" not in db.data


def test_registration_pages_show_ten_seats():
    from VietLawAssist_Cloud_V2.deploy.account_pages import entry

    for register in (True, False):
        assert "nhóm 10 người" in entry(register).body.decode()
    assert "đủ 10 tài khoản" in entry(True, full=True).body.decode()
