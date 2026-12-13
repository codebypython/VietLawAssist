"""Exercise actual portal snapshots including WAL-marked SQLite pages and rollback."""
import sqlite3
import zlib
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import AsyncMock
import asyncio

from engine.tests.test_cloud_v2_pilot_dashboard import Backing, make, CREDS, H, QUESTION
from engine.tests.test_cloud_v2_v21_portal import login, student, post, portal, ADMIN, LIST
from VietLawAssist_Cloud_V2.deploy.volume_snapshots import VolumeSnapshots


def test_migrate_real_legacy_wal_to_volume_and_restore(tmp_path):
    source = Backing()
    with make(tmp_path, source) as old:
        student(old)
        assert post(old, {"stream":False}).status_code == 200
    # Generate a schema v1 database with v4's exact account columns.
    # The seed uses fresh fake passwords only.
    ab = tmp_path / "student.sqlite"
    ab.write_bytes(zlib.decompress(source.data["accounts"]))
    with closing(sqlite3.connect(ab)) as db, db:
        db.execute("DROP TABLE locked_accounts")
        db.execute("DROP TABLE admin_sessions")
        db.execute("DELETE FROM sessions")
        db.execute("DROP TABLE sessions")
        db.execute("DROP TABLE administrator")
        db.execute("CREATE TABLE sessions(token_digest BLOB PRIMARY KEY NOT NULL,account_slot INTEGER NOT NULL "
                   "REFERENCES accounts(slot),expires_at INTEGER NOT NULL)")
        db.execute("PRAGMA user_version=1")
    source.data["accounts"] = zlib.compress(ab.read_bytes())
    previous = dict(source.data)
    volume = SimpleNamespace(commit=SimpleNamespace(aio=AsyncMock()))
    target = VolumeSnapshots(tmp_path / "mounted", volume)
    assert asyncio.run(target.migrate_from(source))
    backup = tmp_path / "private-backup.zip"
    asyncio.run(target.write_backup(backup))
    with portal(tmp_path, target) as mounted:
        assert login(mounted,CREDS).status_code == 200
        assert mounted.get(LIST+"/1").json()["turns"][0]["query"] == QUESTION
        assert mounted.delete(LIST+"/1",headers=H).status_code == 200
    target = VolumeSnapshots(tmp_path / "mounted", volume)
    assert not asyncio.run(target.migrate_from(source))
    with portal(tmp_path,target) as mounted:
        assert login(mounted,CREDS).status_code == 200
        assert not mounted.get(LIST).json()["items"]
        assert login(mounted,ADMIN).status_code == 200
    asyncio.run(target.restore_backup(backup))
    assert all(asyncio.run(target.get(k))==v for k,v in previous.items())
    assert source.data==previous
    with portal(tmp_path,VolumeSnapshots(tmp_path/"mounted",volume)) as recovered:
        assert login(recovered,CREDS).status_code == 200
        assert recovered.get(LIST+"/1").json()["turns"][0]["query"] == QUESTION


def test_v21_withholds_success_on_unconfirmed_snapshot(tmp_path):
    class Broken(Backing):
        async def put(self,k,blob):
            if k=="pilot1":
                raise OSError("Simulated remote storage outage")
            return await super().put(k,blob)

    with portal(tmp_path,Broken()) as c:
        student(c)
        response=post(c,{"stream":True})
        assert "HISTORY_UNCONFIRMED" in response.text
        assert '"type": "answer"' not in response.text
        assert c.get(LIST).status_code==503
