"""Exercise snapshots with a fake durable Volume and simulated lost acknowledgements."""
from contextlib import closing
import asyncio
import sqlite3
from types import SimpleNamespace
import zlib

import pytest

from VietLawAssist_Cloud_V2.deploy.volume_snapshots import VolumeSnapshots


class FakeVolume:
    def __init__(self, root):
        self.root = root
        self.commit = SimpleNamespace(aio=self._commit)
        self.calls = 0
        self.durable = {}
        self.fail_before = 0
        self.fail_after = 0
        self.started = asyncio.Event()
        self.gate = asyncio.Event()
        self.gate.set()

    async def _commit(self):
        self.calls += 1
        self.started.set()
        await self.gate.wait()
        if self.fail_before:
            self.fail_before -= 1
            raise RuntimeError("No commit")
        self.durable = {
            path.name: path.read_bytes()
            for path in self.root.iterdir()
            if path.is_file()
        }
        if self.fail_after:
            self.fail_after -= 1
            raise RuntimeError("Commit response lost")

    def restart(self, new_root):
        new_root.mkdir()
        for name, data in self.durable.items():
            (new_root / name).write_bytes(data)


def db_blob(statement="CREATE TABLE payload (example TEXT)", initialize=None):
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute(statement)
        if initialize:
            db.execute(initialize)
            db.commit()
        return zlib.compress(db.serialize())


class LegacySource:
    def __init__(self, records):
        self.records = dict(records)
        self.reads = []

    async def get(self, key):
        self.reads.append(key)
        return self.records.get(key)

    async def put(self, key, blob):
        raise AssertionError("Never modify the v4 Dict during migration")


@pytest.mark.asyncio
async def test_atomic_migration_and_backup_roundtrip_preserve_v4_bytes(tmp_path):
    accounts = db_blob("CREATE TABLE accounts (slot INTEGER PRIMARY KEY)", "INSERT INTO accounts VALUES (10)")
    old_records = {"accounts": accounts, "pilot10": db_blob("CREATE TABLE turns (id INTEGER)")}
    legacy = LegacySource(old_records)
    mount = tmp_path / "volume"
    volume = FakeVolume(mount)
    snapshots = VolumeSnapshots(mount, volume)
    assert await snapshots.get("accounts") is None
    assert await snapshots.migrate_from(legacy) is True
    assert volume.calls == 1
    assert set(legacy.reads) == {"accounts", *(f"pilot{i}" for i in range(1, 11))}
    assert legacy.records == old_records
    legacy.reads.clear()
    assert await snapshots.migrate_from(legacy) is False
    assert legacy.reads == []

    backup = tmp_path / "v4-backup.zip"
    await snapshots.write_backup(backup)
    with pytest.raises(FileExistsError):
        await snapshots.write_backup(backup)
    changed = db_blob("CREATE TABLE accounts (username TEXT)")
    await snapshots.put("accounts", changed)
    assert await snapshots.get("accounts") == changed

    after_restart = tmp_path / "restart"
    volume.restart(after_restart)
    restarted_volume = FakeVolume(after_restart)
    restarted = VolumeSnapshots(after_restart, restarted_volume)
    assert await restarted.get("accounts") == changed
    await restarted.restore_backup(backup)
    assert await restarted.get("accounts") == old_records["accounts"]
    assert await restarted.get("pilot10") == old_records["pilot10"]
    assert await restarted.get("pilot1") is None
    assert restarted_volume.calls == 1
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(zlib.decompress(await restarted.get("pilot10")))
        assert db.execute("SELECT COUNT(*) FROM turns").fetchone() == (0,)


@pytest.mark.asyncio
async def test_corrupt_or_orphaned_legacy_store_fails_before_first_commit(tmp_path):
    for source in (
        {"accounts": b"corrupt"},
        {"accounts": zlib.compress(b"no db")},
        {"pilot3": db_blob()},
    ):
        root = tmp_path / "volume"
        volume = FakeVolume(root)
        snapshots = VolumeSnapshots(root, volume)
        with pytest.raises(ValueError):
            await snapshots.migrate_from(LegacySource(source))
        assert not volume.calls
        assert await snapshots.get("accounts") is None


@pytest.mark.asyncio
async def test_failed_commit_and_lost_ack_restore_previous_durable_state(tmp_path):
    mount = tmp_path / "volume"
    volume = FakeVolume(mount)
    snapshots = VolumeSnapshots(mount, volume)
    await snapshots.put("accounts", b"original")
    for fail in ("fail_before", "fail_after"):
        setattr(volume, fail, 1)
        with pytest.raises(RuntimeError):
            await snapshots.put("accounts", b"new unconfirmed snapshot")
        assert await snapshots.get("accounts") == b"original"
        restart = tmp_path / fail
        volume.restart(restart)
        assert await VolumeSnapshots(restart, FakeVolume(restart)).get("accounts") == b"original"
    volume.fail_before = 2
    with pytest.raises(RuntimeError):
        await snapshots.put("accounts", b"cannot confirm rollback")
    with pytest.raises(RuntimeError):
        await snapshots.get("accounts")
    with pytest.raises(RuntimeError):
        await snapshots.put("pilot9", b"cannot acknowledge new writes")


@pytest.mark.asyncio
async def test_cancelled_writer_holds_lock_until_commit_outcome_known(tmp_path):
    mount = tmp_path / "volume"
    volume = FakeVolume(mount)
    snapshots = VolumeSnapshots(mount, volume, keys=("accounts", "pilot1", "reports"))
    volume.gate.clear()
    first = asyncio.create_task(snapshots.put("pilot1", b"student one"))
    await asyncio.wait_for(volume.started.wait(), 1)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    second = asyncio.create_task(snapshots.put("reports", b"authorized reports"))
    read = asyncio.create_task(snapshots.get("pilot1"))
    await asyncio.sleep(0)
    assert not read.done() and not second.done()
    volume.gate.set()
    await asyncio.gather(read, second)
    assert await snapshots.get("pilot1") == b"student one"
    assert await snapshots.get("reports") == b"authorized reports"
    assert volume.calls == 2


@pytest.mark.asyncio
async def test_rejects_bad_keys_and_invalid_backups_without_touching_data(tmp_path):
    root = tmp_path / "volume"
    volume = FakeVolume(root)
    snapshots = VolumeSnapshots(root, volume)
    await snapshots.put("pilot10", b"valid")
    with pytest.raises(KeyError):
        await snapshots.put("../pilot10", b"invalid")
    with pytest.raises(ValueError):
        VolumeSnapshots(root, volume, keys=("accounts", "../pilot10"))
    bad = tmp_path / "invalid.zip"
    bad.write_bytes(b"not an archive")
    with pytest.raises(ValueError):
        await snapshots.restore_backup(bad)
    assert volume.calls == 1
    assert await snapshots.get("pilot10") == b"valid"


def test_unmodified_backup_bytes_survive_later_zip_rebuild(monkeypatch):
    """A delayed restore must match the immutable, separately mounted archive."""
    import time
    from VietLawAssist_Cloud_V2.deploy.volume_snapshots import VolumeSnapshots
    records = {"accounts": b"private", "pilot1": b"example"}
    before = VolumeSnapshots._encode(records)
    monkeypatch.setattr(time, "time", lambda: 1760001234.0)
    assert VolumeSnapshots._encode(records) == before
