"""Exercise the real portal against a local clock and synthetic account data."""

from __future__ import annotations

import argparse
import asyncio
from contextlib import closing
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import BadZipFile, ZIP_STORED, ZipFile, ZipInfo
import zlib

from starlette.testclient import TestClient

from VietLawAssist_Cloud_V2.backend import session_store
from VietLawAssist_Cloud_V2.deploy import campus_data, dashboard, pilot_accounts, reader_sync
from VietLawAssist_Cloud_V2.deploy.volume_snapshots import VolumeSnapshots


_DAY = 86_400
_ORIGIN = "https://storage-drill.invalid"
_HEADERS = {"Origin": _ORIGIN}
_COOKIE = "__Host-vietlaw-user"
_HISTORY = "/api/v1/conversations"
_START = int(datetime(2026, 12, 14, tzinfo=timezone.utc).timestamp())
_KEYS = ("accounts", *(f"pilot{n}" for n in range(1, 11)))
_LIMIT = 64 * 1024 * 1024
_FIRST = ("SinhVienGiaMot", "synthetic-storage-password-one")
_SECOND = ("SinhVienGiaHai", "synthetic-storage-password-two")


class Clock:
    def __init__(self):
        self.now = _START

    def time(self):
        return self.now

    def monotonic(self):
        return perf_counter()

    def perf_counter(self):
        return perf_counter()

    def iso(self):
        return datetime.fromtimestamp(self.now, timezone.utc).isoformat()


class SnapshotMap:
    """Local stand-in for Dict, with optional per-key inactivity simulation."""

    def __init__(self, records=None, *, clock=None, idle_days=None):
        self.records = dict(records or {})
        self.clock = clock
        self.idle_days = idle_days
        self.touched = {key: clock.now for key in self.records} if clock else {}
        self.get = SimpleNamespace(aio=self.read)
        self.put = SimpleNamespace(aio=self.write)

    async def read(self, key):
        if key in self.records and self.clock and self.idle_days is not None:
            if self.clock.now - self.touched[key] >= self.idle_days * _DAY:
                del self.records[key]
                self.touched.pop(key)
                return None
            self.touched[key] = self.clock.now
        return self.records.get(key)

    async def write(self, key, value):
        self.records[key] = value
        if self.clock:
            self.touched[key] = self.clock.now


class LocalVolume:
    """Keep the local mount and provider-committed bytes in distinct directories."""

    def __init__(self, root):
        self.mount = root / "mount"
        self.durable = root / "committed" / "snapshots.zip"
        self.durable.parent.mkdir(parents=True)
        self.commit = SimpleNamespace(aio=self.publish)
        self.store = VolumeSnapshots(self.mount, self)

    async def publish(self):
        source = self.mount / self.durable.name
        if source.exists():
            pending = self.durable.with_suffix(".staging")
            shutil.copyfile(source, pending)
            pending.replace(self.durable)
        else:
            self.durable.unlink(missing_ok=True)

    def committed_reader(self):
        return VolumeSnapshots(self.durable.parent, self)

    def reopen(self):
        shutil.copyfile(self.durable, self.mount / self.durable.name)
        self.store = VolumeSnapshots(self.mount, self)
        return self.store


def _require(predicate, check):
    if not predicate:
        raise RuntimeError(f"Storage drill failed: {check}")


def sha256_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _validate(records):
    if set(records) - set(_KEYS):
        raise ValueError("Unrecognized snapshot key")
    if records and "accounts" not in records:
        raise ValueError("Account snapshot is required to assign history")
    if sum(map(len, records.values())) > _LIMIT:
        raise ValueError("Backup archive is too large")
    with TemporaryDirectory(prefix="vla-storage-integrity-") as scratch:
        slots = set()
        for key in _KEYS:
            if key not in records:
                continue
            if key != "accounts" and int(key[5:]) not in slots:
                raise ValueError(f"Unassigned history for {key}")
            path = Path(scratch) / f"{key}.db"
            limit = 2 * _LIMIT
            try:
                decompressor = zlib.decompressobj()
                raw = decompressor.decompress(records[key], limit + 1)
                if not decompressor.eof or decompressor.unused_data or len(raw) > limit:
                    raise ValueError(f"Invalid SQLite framing for {key}")
                path.write_bytes(raw)
                uri = path.as_uri() + "?mode=ro&immutable=1"
                with closing(sqlite3.connect(uri, uri=True)) as db:
                    if db.execute("PRAGMA quick_check").fetchall() != [("ok",)] or db.execute(
                        "PRAGMA foreign_key_check"
                    ).fetchone():
                        raise ValueError(f"Invalid SQLite data for {key}")
                    if key == "accounts":
                        if db.execute("PRAGMA user_version").fetchone()[0] not in (0, 1, 2):
                            raise ValueError("Unsupported accounts schema")
                        slots = {slot for slot, in db.execute("SELECT slot FROM accounts")}
                    else:
                        db.execute("SELECT id FROM turns LIMIT 1").fetchone()
                        db.execute("SELECT session_id FROM sessions LIMIT 1").fetchone()
            except (sqlite3.Error, zlib.error) as exc:
                raise ValueError(f"Invalid SQLite snapshot for {key}") from exc


async def write_backup(snapshots, destination):
    """Back up a quiescent local Dict generation."""
    records = snapshots.records.copy()
    _validate(records)
    with destination.open("xb") as stream, ZipFile(stream, "w", compression=ZIP_STORED) as archive:
        for key, value in sorted(records.items()):
            archive.writestr(ZipInfo(key, date_time=(1980, 1, 1, 0, 0, 0)), value)
    return sha256_file(destination)


def _verified_records(source, expected_sha):
    if not re.fullmatch("[a-f0-9]{64}", expected_sha):
        raise ValueError("Expected a SHA-256 digest")
    if source.stat().st_size > _LIMIT + 65536:
        raise ValueError("Backup archive is too large")
    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha:
        raise ValueError("Backup SHA-256 mismatch")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            files = archive.infolist()
            names = {info.filename for info in files}
            if len(names) != len(files) or names - set(_KEYS):
                raise ValueError("Backup archive contains invalid or duplicate keys")
            if any(info.compress_type != ZIP_STORED for info in files) or sum(
                info.file_size for info in files
            ) > _LIMIT:
                raise ValueError("Backup archive has unsupported compression or size")
            records = {info.filename: archive.read(info) for info in files}
    except (BadZipFile, OSError) as exc:
        raise ValueError("Failed to read verified backup") from exc
    _validate(records)
    return records


async def restore_backup(source, expected_sha, target):
    """Replace a simulated Dict generation after all checks pass."""
    records = _verified_records(source, expected_sha)
    target.records = records
    target.touched = {key: target.clock.now for key in records} if target.clock else {}


def _make_runtime(path, corpus):
    frontend = path / "VietLawAssist_Cloud_V2/frontend/dist"
    frontend.mkdir(parents=True)
    (frontend / "index.html").write_text('<html><div id="root"></div></html>', encoding="utf-8")
    if corpus:
        shutil.copyfile(corpus, path / "civil.db")
    else:
        from VietLawAssist_Cloud_V2.data.build_databases import load_schema_sections

        with closing(sqlite3.connect(path / "civil.db")) as db, db:
            db.executescript(load_schema_sections()[0])
            db.execute("INSERT INTO corpus_metadata(key,value) VALUES('corpus_sha256','storage-fixture')")


def _client(path, backing):
    app = dashboard.Portal(
        path, _ORIGIN, None, None, backing, campus=True, public_guide=True, reader_sync=True,
    )
    return TestClient(app, base_url=_ORIGIN, follow_redirects=False)


def _auth(client, user, *, register=False):
    client.cookies.clear()
    username, password = user
    fields = {"username": username, "password": password}
    if register:
        fields["confirm"] = password
    response = client.post("/auth/register" if register else "/auth/login", headers=_HEADERS, data=fields)
    _require(response.status_code == 303, "authenticated registration or login")
    token = client.cookies.get(_COOKIE)
    _require(bool(token), "auth acknowledgment delivered cookie")
    return token


def _greet(client, session, *, stream):
    response = client.post(
        "/api/v1/chat", headers=_HEADERS,
        json={"session_id": session, "query": "Xin chào", "stream": stream},
    )
    _require(response.status_code == 200, "acknowledged chat HTTP 200")
    if not stream:
        answer = response.json()["answer"]
    else:
        data = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
        _require(data and data[-1] == "[DONE]", "stream ended with a terminal event")
        events = [json.loads(item) for item in data[:-1]]
        _require(not any(event["type"] == "error" for event in events), "terminal without storage error")
        replies = [event["content"] for event in events if event["type"] == "answer"]
        _require(len(replies) == 1, "exactly one acknowledged answer")
        answer = replies[0]
    _require(bool(answer), "acknowledged answer was nonempty")
    return answer


def _results(client):
    response = client.get(_HISTORY)
    _require(response.status_code == 200, "history list loaded")
    results = {}
    for item in response.json()["items"]:
        detail = client.get(f"{_HISTORY}/{item['id']}")
        _require(detail.status_code == 200, "history item loaded")
        results[item["session_id"]] = detail.json()
    return results


def _put_reader_note(client, token):
    proof = hashlib.sha256(token.encode()).hexdigest()[:24]
    response = client.put(
        reader_sync.PATH,
        headers={**_HEADERS, reader_sync.HEADER: proof},
        json={
            "edition": reader_sync.PDF_SHA, "revision": 0,
            "progress": {"id": "1", "pdf": 16, "marks": ["1"], "notes": {"1": "Ghi chú giả"}},
        },
    )
    _require(response.status_code == 200 and response.json()["revision"] == 1, "reader note acknowledged")
    return response.json()


def _attached_rows(path, session, answer_id):
    with closing(sqlite3.connect(path)) as db:
        checks = (
            ("SELECT count(*) FROM sessions WHERE session_id=?", session),
            ("SELECT count(*) FROM turns WHERE session_id=?", session),
            ("SELECT count(*) FROM feedback_flywheel WHERE session_id=?", session),
            ("SELECT count(*) FROM reports WHERE turn=?", answer_id),
        )
        return sum(db.execute(query, (value,)).fetchone()[0] for query, value in checks)


def _save_feedback(client, session):
    detail = _results(client)[session]
    cid = detail["id"]
    response = client.post(
        "/api/v1/feedback", headers=_HEADERS,
        json={"conversation_id": cid, "turn_index": 0, "message": "Phản hồi giả", "share_content": False},
    )
    _require(response.status_code == 200, "feedback acknowledged")
    # Seed a legacy standalone-API feedback row to exercise migration-era data.
    with closing(sqlite3.connect(client.app.path("pilot1"))) as db, db:
        db.execute(
            "INSERT INTO feedback_flywheel(session_id,query,mode,rating,created_at) VALUES(?,?,?,?,?)",
            (session, "Fixture", "FREE_CHAT", 1, datetime.fromtimestamp(_START, timezone.utc).isoformat()),
        )
    return cid, detail["turns"][0]["telemetry"]["turn_id"]


def _provider_ttl(path, clock):
    snapshots = SnapshotMap(clock=clock, idle_days=7)
    backing = dashboard.Snapshots(snapshots)
    clock.now = _START
    session = "sess_" + "d" * 64
    with _client(path, backing) as client:
        _auth(client, _FIRST, register=True)
        info = client.get("/api/v1/me").json()
        _greet(client, session, stream=True)
        saved_id = _results(client)[session]["id"]
    clock.now += (7 * _DAY) - 1
    asyncio.run(snapshots.read("accounts"))
    clock.now += 1
    with _client(path, backing) as client:
        _auth(client, _FIRST)
        lost_status = client.get(f"{_HISTORY}/{saved_id}").status_code
    _require(info["idle_expiry_days"] == 7 and lost_status == 404, "idle key expired before app cutoff")

    snapshots = SnapshotMap(clock=clock, idle_days=7)
    backing = dashboard.Snapshots(snapshots)
    with _client(path, backing) as client:
        _auth(client, _FIRST, register=True)
        _greet(client, session, stream=False)
    clock.now += (7 * _DAY) - 1
    asyncio.run(snapshots.read("pilot1"))
    clock.now += 1
    try:
        with _client(path, backing):
            raise AssertionError("orphan fixture unexpectedly admitted")
    except RuntimeError as exc:
        _require("unassigned history" in str(exc), "startup rejects orphaned history")
    return {
        "reported_idle_days": info["idle_expiry_days"],
        "idle_history_before_application_cutoff": lost_status,
        "orphan_startup_rejected": True,
    }


def run_storage_drill(output: Path, transport: str, *, corpus: Path | None = None) -> dict:
    if transport not in {"dict", "volume"}:
        raise ValueError("Choose dict or volume")
    output.mkdir(parents=True, exist_ok=True)
    clock = Clock()
    expired, live_a, live_b = ("sess_" + letter * 64 for letter in "abc")
    latest = output / "latest-synthetic-snapshots.zip"
    prior = output / "prior-synthetic-snapshots.zip"
    mirror = output / "mirrored-synthetic-snapshots.zip"
    path = output / "synthetic-runtime"
    _make_runtime(path, corpus)
    snapshot_map = SnapshotMap()
    primary = LocalVolume(output / "primary") if transport == "volume" else None
    target = LocalVolume(output / "replacement") if transport == "volume" else None
    backing = primary.store if primary else dashboard.Snapshots(snapshot_map)

    def backup(destination):
        if primary:
            asyncio.run(primary.committed_reader().write_backup(destination))
            return sha256_file(destination)
        return asyncio.run(write_backup(snapshot_map, destination))

    restored_map = SnapshotMap()

    def restore(source, digest):
        records = _verified_records(source, digest)
        if target:
            asyncio.run(target.store.restore_backup(source))
            _require(sha256_file(target.durable) == digest, "committed restore bytes match digest")
            return target.reopen()
        asyncio.run(restore_backup(source, digest, restored_map))
        _require(restored_map.records == records, "restored Dict values match archive exactly")
        return dashboard.Snapshots(restored_map)

    with (
        patch.object(dashboard, "time", clock),
        patch.object(pilot_accounts, "time", clock),
        patch.object(reader_sync, "time", clock),
        patch.object(session_store, "_utc_now_iso", clock.iso),
    ):
        with _client(path, backing) as client:
            first_token = _auth(client, _FIRST, register=True)
            info = client.get("/api/v1/me")
            _require(info.json()["retention_days"] == 30, "published application TTL")
            _greet(client, expired, stream=True)
            cid, old_answer_id = _save_feedback(client, expired)
            _require(
                _attached_rows(client.app.path("pilot1"), expired, old_answer_id) == 5,
                "session, turns, report and legacy feedback seeded",
            )
            old_digest = backup(prior)
            clock.now = _START + _DAY - 1
            fresh_auth = client.get("/api/v1/me").status_code
            clock.now += 1
            expired_auth = client.get("/api/v1/me").status_code
            _require(fresh_auth == 200 and expired_auth == 401, "auth session expires at 24 hours")
            _require(_auth(client, _FIRST) != first_token, "fresh login issued after expiry")

            clock.now = _START + 30 * _DAY - 1
            token = _auth(client, _FIRST)
            before_history_ttl = client.get(f"{_HISTORY}/{cid}").status_code
            _require(before_history_ttl == 200, "history visible until day 30")
            answer_a = _greet(client, live_a, stream=True)
            note = _put_reader_note(client, token)
            _auth(client, _SECOND, register=True)
            _require(_results(client) == {}, "new account started without another student's data")
            answer_b = _greet(client, live_b, stream=False)
            _auth(client, _FIRST)
            clock.now += 1
            expired_history = client.get(f"{_HISTORY}/{cid}").status_code
            _require(expired_history == 404 and live_a in _results(client), "expired history purged at day 30")
            outstanding = _attached_rows(client.app.path("pilot1"), expired, old_answer_id)
            _require(outstanding == 0, "purge cascaded to both feedback paths")

        # Save a quiescent generation, then rehearse recovery over an older copy.
        digest = backup(latest)
        with latest.open("rb") as source, mirror.open("xb") as copy:
            shutil.copyfileobj(source, copy)
            copy.flush()
            os.fsync(copy.fileno())
        with _client(path, restore(prior, old_digest)) as client:
            _auth(client, _FIRST)
            previous_live = len(set(_results(client)) & {live_a, live_b})
        _require(previous_live == 0, "prior generation predates new acknowledged answers")

        started = perf_counter()
        with _client(path, restore(mirror, digest)) as client:
            _auth(client, _FIRST)
            results = _results(client)
            _require(set(results) == {live_a}, "owner A restored without expired or foreign conversations")
            _require(results[live_a]["turns"][0]["answer"] == answer_a, "exact SSE answer restored")
            _require(client.get(reader_sync.PATH).json() == note, "reader note restored")
            _auth(client, _SECOND)
            results = _results(client)
            _require(set(results) == {live_b}, "owner B restored without foreign conversations")
            _require(results[live_b]["turns"][0]["answer"] == answer_b, "exact JSON answer restored")
        elapsed = perf_counter() - started
        provider = _provider_ttl(path, clock) if transport == "dict" else None

    return {
        "transport": transport,
        "synthetic_only": True,
        "runtime_modules": {module.__name__: sha256_file(Path(module.__file__)) for module in (
            dashboard, pilot_accounts, campus_data, reader_sync, session_store,
        )},
        "account_session": {"status_1s_before_24h": fresh_auth, "status_at_24h": expired_auth},
        "history_ttl": {
            "status_1s_before_day_30": before_history_ttl,
            "status_at_day_30": expired_history,
            "dependent_rows_remaining": outstanding,
        },
        "restore": {
            "artifact_sha256": digest,
            "artifact_sha256_matches": sha256_file(latest) == sha256_file(mirror) == digest,
            "student_count": 2,
            "acknowledged_answers_restored": 2,
            "acknowledged_reader_notes_restored": 1,
            "expired_content_restored": 0,
            "previous_image_live_answers": previous_live,
            "lost_acknowledged_live_writes": 0,
            "rto_seconds": round(elapsed, 3),
        },
        "provider_ttl": provider,
        "limits": {
            "account_password_rotation_exercised": False,
            "provider_cloud_verified": False,
            "backup_copies_share_host": True,
            "provider_idle_ttl_is_simulated": True,
        },
    }


def _git(repo, *args):
    result = subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, encoding="utf-8",
    )
    return result.stdout.strip()


def rehearse_git_restore(repo, output, base):
    """Restore a candidate bundle with its declared Git foundation in a fresh repo."""
    output.mkdir(parents=True)
    commit = _git(repo, "rev-parse", "HEAD")
    base_sha = _git(repo, "rev-parse", "--verify", f"{base}^{{commit}}")
    _git(repo, "merge-base", "--is-ancestor", base_sha, commit)
    original = output / "candidate.bundle"
    mirror = output / "candidate-copy.bundle"
    _git(repo, "bundle", "create", str(original), "HEAD", f"^{base_sha}")
    digest = sha256_file(original)
    shutil.copyfile(original, mirror)
    _require(sha256_file(mirror) == digest, "Git bundle digest readback")
    recover = output / "fresh-repo"
    recover.mkdir()
    _git(recover, "init", "--quiet")
    _git(recover, "fetch", "--quiet", "--no-tags", str(repo), base_sha)
    started = perf_counter()
    _git(recover, "bundle", "verify", str(mirror))
    _git(recover, "fetch", "--quiet", "--no-tags", str(mirror), "HEAD")
    restored = _git(recover, "rev-parse", "FETCH_HEAD")
    _require(restored == commit, "restored Git commit ID")
    tree = _git(recover, "rev-parse", f"{restored}^{{tree}}")
    _require(_git(repo, "rev-parse", f"{commit}^{{tree}}") == tree, "restored exact Git tree")
    _git(recover, "fsck", "--full", "--no-reflogs")
    return {
        "commit": restored, "tree": tree, "foundation_prerequisite": base_sha,
        "mirrored_bundle_sha256": digest, "fsck": "pass",
        "rto_seconds": round(perf_counter() - started, 3), "copy_location": "same_host",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New local directory for synthetic evidence")
    parser.add_argument("--transport", choices=("dict", "volume"), required=True)
    parser.add_argument("--corpus", type=Path, help="Public legal corpus for a packaged runtime")
    parser.add_argument("--expected-runtime", type=Path, help="Fail if the wrong app package is imported")
    parser.add_argument("--git-repo", type=Path)
    parser.add_argument("--git-foundation", default="44f2f5d")
    args = parser.parse_args()
    if args.expected_runtime:
        expected = args.expected_runtime.resolve()
        for module in (dashboard, pilot_accounts, campus_data, reader_sync, session_store):
            if not Path(module.__file__).resolve().is_relative_to(expected):
                parser.error(f"Module {module.__name__} is outside the requested runtime")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    evidence = run_storage_drill(output, args.transport, corpus=args.corpus)
    if args.git_repo:
        evidence["git_restore"] = rehearse_git_restore(args.git_repo.resolve(), output / "git", args.git_foundation)
    report = json.dumps(evidence, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    (output / "evidence.json").write_text(report, encoding="utf-8")
    print(report, end="")


if __name__ == "__main__":
    main()
