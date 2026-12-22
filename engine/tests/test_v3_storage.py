"""Deterministic account, history, TTL and rollback tests for V3."""

import asyncio

import pytest

from research.v3.unified.storage_drill import (
    SnapshotMap,
    restore_backup,
    run_storage_drill,
    write_backup,
)


@pytest.fixture(autouse=True)
def _standalone_storage(monkeypatch):
    monkeypatch.setenv("VIETLAW_V3_ENABLED", "0")


def test_volume_restore_keeps_every_live_acknowledged_answer(tmp_path):
    result = run_storage_drill(tmp_path, "volume")
    assert result["transport"] == "volume"
    assert result["account_session"]["status_at_24h"] == 401
    assert result["history_ttl"]["status_1s_before_day_30"] == 200
    assert result["history_ttl"]["status_at_day_30"] == 404
    assert result["history_ttl"]["dependent_rows_remaining"] == 0
    assert result["restore"]["student_count"] == 2
    assert result["restore"]["acknowledged_answers_restored"] == 2
    assert result["restore"]["acknowledged_reader_notes_restored"] == 1
    assert result["restore"]["expired_content_restored"] == 0
    assert result["restore"]["previous_image_live_answers"] == 0
    assert result["restore"]["lost_acknowledged_live_writes"] == 0
    assert result["restore"]["artifact_sha256_matches"]
    assert result["restore"]["rto_seconds"] < 60 * 60


def test_dict_idle_key_expires_earlier_and_orphan_fails_closed(tmp_path):
    result = run_storage_drill(tmp_path, "dict")
    assert result["transport"] == "dict"
    assert result["history_ttl"]["status_1s_before_day_30"] == 200
    assert result["history_ttl"]["status_at_day_30"] == 404
    assert result["provider_ttl"] == {
        "reported_idle_days": 7,
        "idle_history_before_application_cutoff": 404,
        "orphan_startup_rejected": True,
    }
    assert result["restore"]["lost_acknowledged_live_writes"] == 0


def test_hash_mismatch_and_wrong_digest_never_modify_the_target(tmp_path):
    path = tmp_path / "stored.db.zip"
    path.write_bytes(b"synthetic backup")
    target = SnapshotMap({"accounts": b"prior generation"})

    async def attempt():
        with pytest.raises(ValueError, match="SHA-256"):
            await restore_backup(path, "0" * 64, target)

    asyncio.run(attempt())
    assert target.records == {"accounts": b"prior generation"}


def test_backup_requires_supported_account_keys_and_new_path(tmp_path):
    target = tmp_path / "first.zip"
    bogus = SnapshotMap({"../other": b"x"})
    with pytest.raises(ValueError, match="key"):
        asyncio.run(write_backup(bogus, target))
    assert not target.exists()
    target.write_bytes(b"existing evidence")
    with pytest.raises(FileExistsError):
        asyncio.run(write_backup(SnapshotMap(), target))
    assert target.read_bytes() == b"existing evidence"



def test_matching_digest_does_not_admit_invalid_sqlite_records(tmp_path):
    from zipfile import ZIP_STORED, ZipFile

    from research.v3.unified.storage_drill import sha256_file

    source = tmp_path / "invalid.zip"
    with ZipFile(source, "x", compression=ZIP_STORED) as archive:
        archive.writestr("accounts", b"synthetic incorrect zlib")
    target = SnapshotMap({"accounts": b"previous"})
    with pytest.raises(ValueError, match="Invalid SQLite snapshot"):
        asyncio.run(restore_backup(source, sha256_file(source), target))
    assert target.records == {"accounts": b"previous"}


def test_portal_history_expiry_retires_replay_payload_and_keeps_only_id(tmp_path):
    from contextlib import closing
    import sqlite3
    from unittest.mock import patch
    import zlib

    from VietLawAssist_Cloud_V2.backend.request_replay import ChatRequestReplay, ReplayResult
    from VietLawAssist_Cloud_V2.deploy import dashboard, pilot_accounts
    from research.v3.unified.storage_drill import (
        Clock, _auth, _client, _FIRST, _greet, _HISTORY, _make_runtime, _results, _START, _DAY,
    )

    runtime = tmp_path / "runtime"
    _make_runtime(runtime, None)
    backing = SnapshotMap()
    clock = Clock()
    session = "sess_" + "f" * 64
    request_id = "21111111-1111-4111-a111-111111111111"
    answer = "SYNTHETIC_REPLAY_ONLY_CANARY"

    async def seed_journal(path):
        replay = ChatRequestReplay(path, clock=clock.time)

        async def producer():
            return ReplayResult({"answer": answer})

        ticket = await replay.start(request_id, session, "1" * 64, producer)
        assert (await ticket.result()).payload["answer"] == answer
        await replay.close()

    with patch.object(dashboard, "time", clock), patch.object(pilot_accounts, "time", clock):
        with _client(runtime, dashboard.Snapshots(backing)) as client:
            _auth(client, _FIRST, register=True)
            _greet(client, session, stream=False)
            cid = _results(client)[session]["id"]
            history_path = client.app.path("pilot1")
            asyncio.run(seed_journal(history_path))
            with closing(sqlite3.connect(history_path)) as db, db:
                db.execute("UPDATE sessions SET updated_at=? WHERE session_id=?", (clock.iso(), session))
            clock.now = _START + 30 * _DAY
            _auth(client, _FIRST)
            assert client.get(f"{_HISTORY}/{cid}").status_code == 404
        raw = zlib.decompress(backing.records["pilot1"])
        assert answer.encode() not in raw
        restored = tmp_path / "restored.db"
        restored.write_bytes(raw)
        with closing(sqlite3.connect(restored)) as db:
            row = db.execute(
                "SELECT request_id,state,session_id,fingerprint,outcome FROM chat_requests_v3"
            ).fetchone()
        assert row == (request_id, "retired", None, None, None)
