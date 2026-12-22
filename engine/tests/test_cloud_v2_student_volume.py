"""Offline integration of student and admin authorization on a single-writer volume."""

import asyncio
from contextlib import closing
from datetime import datetime, timedelta, timezone
import sqlite3

from engine.tests.test_cloud_v2_v21_portal import (
    ADMIN, API, CONTROL, CREDS, H, LIST, MANAGE, QUESTION, login, portal, post, student,
)
from engine.tests.test_cloud_v2_v21_volume import FakeVolume
from VietLawAssist_Cloud_V2.deploy.volume_snapshots import VolumeSnapshots


def storage(path):
    remote = FakeVolume(path)
    return VolumeSnapshots(path, remote)


def test_volume_exposes_explicit_storage_on_auth_and_me(tmp_path):
    backing = storage(tmp_path / "mount")
    with portal(tmp_path, backing) as c:
        for url in ("/login", "/register", "/"):
            html = c.get(url).text
            assert "30 ngày" in html and "7 ngày" not in html
        rejected = c.post("/auth/login", headers=H, data=CREDS)
        assert rejected.status_code == 401 and "7 ngày" not in rejected.text
        assert student(c).status_code == 200
        for creds, role in ((CREDS, "student"), (ADMIN, "admin")):
            login(c, creds)
            identity = c.get(API + "/me").json()
            assert identity["storage_backend"] == "volume"
            assert identity["role"] == role and identity["retention_days"] == 30
            assert "idle_expiry_days" not in identity


def test_ten_accounts_consent_delete_lock_and_restore(tmp_path):
    backing = storage(tmp_path / "mount")
    people = [{**CREDS, "username": f"LocalLearner{i:02d}"} for i in range(10)]
    cookies = []
    cookie = "__Host-vietlaw-user"
    with portal(tmp_path, backing) as c:
        for i, person in enumerate(people):
            assert student(c, person).status_code == 200
            cookies.append({cookie: c.cookies.get(cookie)})
            assert c.get(CONTROL).status_code == 403
            assert c.get("/solve?admin=1").status_code == 403
            assert not c.get(LIST).json()["items"]
            response = post(c, {"stream": True})
            assert response.text.count("data: [DONE]") == 1
            detail = c.get(LIST + "/1").json()
            assert detail["turns"][0]["query"] == QUESTION
            args = dict(conversation_id=1, turn_index=0, message=f"Private-{i}", share_content=False)
            assert c.post(API + "/feedback", headers=H, json=args).status_code == 200
            if i == 0:
                args.update(share_content=True, message="Public-example")
                assert c.post(API + "/feedback", headers=H, json=args).status_code == 409
                args.update(turn_id=detail["turns"][0]["telemetry"]["turn_id"],
                            last_turn_id=detail["last_turn_id"])
                assert c.post(API + "/feedback", headers=H, json=args).status_code == 200
        assert student(c, CREDS).status_code == 409
        assert login(c, ADMIN).status_code == 200
        assert c.get(LIST).status_code == 403 and post(c, {}).status_code == 403
        overview = c.get(CONTROL)
        assert len(overview.json()["accounts"]) == 10 and "Private-" not in overview.text
        assert [r["message"] for r in overview.json()["reports"]] == ["Public-example"]
        assert c.post(MANAGE + "lock", headers=H, json={}).status_code == 200
        assert c.post(MANAGE.replace("pilot1", "pilot2") + "revoke", headers=H, json={}).status_code == 200
        assert c.post(MANAGE + "delete", headers=H, json={}).status_code == 404
        c.cookies.clear()
        c.cookies.update(cookies[0])
        assert c.get(LIST).status_code == 401
    backup = tmp_path / "checkpoint.zip"
    asyncio.run(backing.write_backup(backup))
    restored = storage(tmp_path / "restored")
    asyncio.run(restored.restore_backup(backup))
    with portal(tmp_path, restored) as c:
        for i, session in enumerate(cookies):
            c.cookies.clear()
            c.cookies.update(session)
            assert c.get(LIST + "/1").status_code == (401 if i < 2 else 200)
        assert login(c, people[0]).status_code == 401
        assert login(c, ADMIN).status_code == 200
        overview = c.get(CONTROL).json()
        assert len(overview["accounts"]) == 10 and overview["accounts"][0]["locked"]
        assert len(overview["reports"]) == 1
        assert c.post(MANAGE + "unlock", headers=H, json={}).status_code == 200
        assert login(c, people[0]).status_code == 200
        assert c.delete(LIST + "/1", headers=H).status_code == 200
        assert c.get(LIST + "/1").status_code == 404
        login(c, ADMIN)
        assert c.get(CONTROL).json()["reports"] == []
    mount = tmp_path / "after-restart"
    restored.volume.restart(mount)
    with portal(tmp_path, storage(mount)) as c:
        login(c, people[0])
        assert c.get(LIST).json()["items"] == []
        login(c, people[1])
        assert len(c.get(LIST).json()["items"]) == 1
        login(c, ADMIN)
        assert not c.get(CONTROL).json()["reports"]


def test_exact_30_day_boundary_for_history_with_feedback(tmp_path):
    with portal(tmp_path, storage(tmp_path / "mount")) as c:
        student(c)
        post(c, {"stream": True})
        detail = c.get(LIST + "/1").json()
        args = dict(conversation_id=1, turn_index=0, message="note", share_content=True,
                    last_turn_id=detail["last_turn_id"], turn_id=detail["turns"][0]["telemetry"]["turn_id"])
        assert c.post(API + "/feedback", headers=H, json=args).status_code == 200
        end = datetime(2030, 1, 1, tzinfo=timezone.utc)
        then = end - timedelta(days=30)
        repo = c.app.repos["pilot1"]
        with closing(sqlite3.connect(repo.path)) as db, db:
            db.execute("UPDATE sessions SET updated_at=?", (then.isoformat(),))
        repo.purge(end.timestamp() - 1)
        assert len(repo.items()) == len(repo.shared(1)) == 1
        assert repo.purge(end.timestamp())
        assert not repo.items() and not repo.shared(1)
