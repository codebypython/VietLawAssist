"""Offline schema-2 rollback, using the same SQLite snapshots as student mode."""
from contextlib import closing
import sqlite3
import time

import pytest

from engine.tests.test_cloud_v2_reader_sync import (
    ADMIN, CONTROL, CREDS, H, LIST, SECOND, STATE, URL, candidate, key, login, put, student,
)
from engine.tests.test_cloud_v2_v21_portal import API, MANAGE, post
from engine.tests.test_cloud_v2_student_volume import storage
from VietLawAssist_Cloud_V2.deploy.dashboard import COOKIE


def session(client):
    return {"cookie": f"{COOKIE}={client.cookies[COOKIE]}"}


def open_copy(tmp_path, previous, name):
    mount = tmp_path / name
    previous.volume.restart(mount)
    return storage(mount)


def test_admin_off_keeps_students_locks_and_new_writes(tmp_path):
    volume = storage(tmp_path / "first")
    third = dict(CREDS, username="ThirdReader")
    with candidate(tmp_path, volume, admin=True) as c:
        assert student(c).status_code == 200
        locked = session(c)
        assert student(c, SECOND).status_code == 200
        revoked = session(c)
        assert student(c, third).status_code == 200
        active = session(c)
        assert put(c, key(c)).status_code == 200
        assert post(c, {"stream": True}).text.count("[DONE]") == 1
        assert login(c, ADMIN).status_code == 200
        first_admin = session(c)
        assert login(c, ADMIN).status_code == 200
        other_admin = session(c)
        assert first_admin != other_admin
        assert c.post(MANAGE + "lock", headers=H, json={}).status_code == 200
        assert c.post(MANAGE.replace("pilot1", "pilot2") + "revoke", headers=H, json={}).status_code == 200
        assert c.get(CONTROL, headers=first_admin).status_code == 200
    off = open_copy(tmp_path, volume, "off")
    edited = dict(STATE, pdf=217)
    with candidate(tmp_path, off, admin=False) as c:
        for old in (first_admin, other_admin):
            for path in (CONTROL, API + "/me", URL, LIST, "/health"):
                assert c.get(path, headers=old).status_code == 401
            assert c.post(MANAGE + "unlock", headers={**H, **old}, json={}).status_code == 401
            assert c.get("/solve?admin=1", headers=old, follow_redirects=False).status_code == 303
        assert c.get(API + "/me", headers=active).json()["username"] == third["username"]
        assert c.get(CONTROL, headers=active).status_code == 403
        assert c.get("/health", headers=active).json()["features"]["admin_portal"] is False
        for old in (locked, revoked):
            assert c.get(LIST, headers=old).status_code == 401
        assert login(c, CREDS).status_code == 401
        assert student(c, ADMIN).status_code == 409
        assert login(c, SECOND).status_code == 200
        assert login(c, third).status_code == 200
        assert c.get(URL).json()["progress"] == STATE
        assert put(c, key(c), edited, rev=1).status_code == 200
        assert post(c, {"stream": True, "session_id": "sess_" + "b" * 64}).text.count("[DONE]") == 1
        assert len(c.get(LIST).json()["items"]) == 2
        with closing(sqlite3.connect(c.app.path("accounts"))) as db:
            assert db.execute("PRAGMA user_version").fetchone() == (2,)
            assert db.execute("SELECT count(*) FROM administrator").fetchone() == (1,)
            assert db.execute("SELECT count(*) FROM admin_sessions").fetchone() == (0,)
            assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    again = open_copy(tmp_path, off, "again")
    with candidate(tmp_path, again, admin=True) as c:
        for old in (first_admin, other_admin, revoked, locked):
            assert c.get(API + "/me", headers=old).status_code == 401
        assert c.get(URL, headers=active).json()["progress"] == edited
        assert len(c.get(LIST, headers=active).json()["items"]) == 2
        assert login(c, ADMIN).status_code == 200
        assert c.get(URL).status_code == 403
        assert c.get(LIST).status_code == 403
        assert c.get(CONTROL).json()["accounts"][0]["locked"]
        assert c.post(MANAGE + "unlock", headers=H, json={}).status_code == 200
        assert c.get(LIST, headers=locked).status_code == 401
        assert login(c, CREDS).status_code == 200


def test_off_rejects_correct_password_and_late_admin_session(tmp_path):
    volume = storage(tmp_path / "first")
    with candidate(tmp_path, volume, admin=True) as c:
        assert login(c, ADMIN).status_code == 200
    off = open_copy(tmp_path, volume, "off")
    with candidate(tmp_path, off, admin=False) as c:
        response = login(c, ADMIN)
        assert response.status_code == 401 and COOKIE not in c.cookies
        # An out-of-band token must not grant a role disabled at this Portal.
        late = c.app.store.new_session("admin", int(time.time()) + 120)
        headers = {"cookie": f"{COOKIE}={late}"}
        assert c.get(CONTROL, headers=headers).status_code == 401
        assert c.get(API + "/me", headers=headers).status_code == 401
        assert c.post(MANAGE + "lock", headers={**H, **headers}, json={}).status_code == 401


@pytest.mark.parametrize("fault", ["fail_before", "fail_after"])
def test_unconfirmed_revocation_blocks_startup_and_old_backup_replay(tmp_path, fault):
    original = storage(tmp_path / "first")
    with candidate(tmp_path, original, admin=True) as c:
        assert student(c).status_code == 200
        keep = session(c)
        assert login(c, ADMIN).status_code == 200
        old = session(c)
    broken = open_copy(tmp_path, original, "broken")
    setattr(broken.volume, fault, 10)
    with pytest.raises(RuntimeError, match="Cannot confirm admin session revocation"):
        with candidate(tmp_path, broken, admin=False):
            pytest.fail("Admitted requests despite failed revocation")
    # Even a restore of the original online image must not revive its admin cookies.
    restored = open_copy(tmp_path, original, "restored")
    with candidate(tmp_path, restored, admin=True) as c:
        assert c.get(CONTROL, headers=old).status_code == 401
        assert c.get(LIST, headers=keep).status_code == 200
        assert login(c, ADMIN).status_code == 200


def test_off_reconciliation_rejects_unconfirmed_stale_snapshot(tmp_path):
    original = storage(tmp_path / "first")
    with candidate(tmp_path, original, admin=True) as c:
        assert student(c).status_code == 200
        keep = session(c)
        assert login(c, ADMIN).status_code == 200
        old = session(c)
    with candidate(tmp_path, open_copy(tmp_path, original, "off"), admin=False) as c:
        stale = open_copy(tmp_path, original, "stale")
        stale.volume.fail_after = 10
        c.app.backing = stale
        c.app.auth_uncertain = True
        assert c.get(LIST, headers=keep).status_code == 503
        assert c.app.auth_uncertain
        assert c.post(MANAGE + "unlock", headers={**H, **old}, json={}).status_code == 503
        c.app.backing = open_copy(tmp_path, original, "reachable")
        assert c.get(CONTROL, headers=old).status_code == 401
        assert not c.app.auth_uncertain
        assert c.get(LIST, headers=keep).status_code == 200
        with closing(sqlite3.connect(c.app.path("accounts"))) as db:
            assert db.execute("SELECT count(*) FROM admin_sessions").fetchone() == (0,)
