"""Durable, immutable SQLite snapshots for one Portal and one mounted Volume."""
from __future__ import annotations

import asyncio
from contextlib import closing
from io import BytesIO
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from typing import Iterable, Protocol
from zipfile import BadZipFile, ZIP_STORED, ZipFile, ZipInfo
import zlib

from .pilot_accounts import MAX_ACCOUNTS

_DATA_FILE = "snapshots.zip"
_DEFAULT_KEYS = ("accounts", *(f"pilot{i}" for i in range(1, MAX_ACCOUNTS + 1)))
_KEY_RE = re.compile(r"[a-z][a-z0-9_]{0,39}", re.ASCII)
_MAX_BYTES = 64 * 1024 * 1024
_MAX_SQLITE_BYTES = 256 * 1024 * 1024


class SnapshotSource(Protocol):
    async def get(self, key: str) -> bytes | None: ...


class VolumeSnapshots:
    """Store a complete generation as one atomic file on a single-writer mount.

    SQLite itself runs on ephemeral local disk. The mount has exactly one
    writer across containers, including during migration, restore and deploy.
    A byte staging file is never published as a snapshot by this class.
    """

    def __init__(self, root: Path, volume, *, keys: Iterable[str] = _DEFAULT_KEYS):
        self.root = Path(root).resolve()
        self.path = self.root / _DATA_FILE
        self.volume = volume
        self.keys = tuple(keys)
        if (
            not self.keys or len(set(self.keys)) != len(self.keys)
            or any(not isinstance(key, str) or _KEY_RE.fullmatch(key) is None for key in self.keys)
        ):
            raise ValueError("Invalid snapshot names")
        self._guard = asyncio.Lock()
        self._loaded = False
        self._records: dict[str, bytes] | None = None
        self._uncertain = False

    def _check_key(self, key: str) -> None:
        if key not in self.keys:
            raise KeyError(key)

    def _load(self) -> dict[str, bytes] | None:
        if self._uncertain:
            raise RuntimeError("Snapshot rollback unconfirmed. Restart after checking the Volume.")
        if not self._loaded:
            self._records = self._decode(self.path) if self.path.exists() else None
            self._loaded = True
        return self._records

    def _decode(self, source: Path) -> dict[str, bytes]:
        try:
            if source.stat().st_size > _MAX_BYTES + 64 * 1024:
                raise ValueError("Snapshot archive too large")
            with ZipFile(source) as archive:
                files = archive.infolist()
                names = {item.filename for item in files}
                if (
                    len(files) != len(names) or not names.issubset(self.keys)
                    or any(item.compress_type != ZIP_STORED for item in files)
                    or sum(item.file_size for item in files) > _MAX_BYTES
                ):
                    raise ValueError("Invalid snapshot archive contents")
                return {item.filename: archive.read(item) for item in files}
        except (BadZipFile, OSError, KeyError) as exc:
            raise ValueError("Invalid snapshot archive") from exc

    @staticmethod
    def _encode(records: dict[str, bytes]) -> bytes:
        if sum(map(len, records.values())) > _MAX_BYTES:
            raise ValueError("Snapshot archive too large")
        out = BytesIO()
        with ZipFile(out, "w", compression=ZIP_STORED) as archive:
            for key, blob in sorted(records.items()):
                archive.writestr(ZipInfo(key, date_time=(1980, 1, 1, 0, 0, 0)), blob)
        return out.getvalue()

    def _replace(self, raw: bytes | None) -> None:
        if raw is None:
            self.path.unlink(missing_ok=True)
            return
        self.root.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".snapshot-", dir=self.root)
        staged = Path(name)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(staged, self.path)
        finally:
            staged.unlink(missing_ok=True)

    async def _publish(self, previous: dict[str, bytes] | None, records: dict[str, bytes]) -> None:
        if previous == records:
            return
        # Produce both byte images before altering the mount.
        new_blob = await asyncio.to_thread(self._encode, records)
        old_blob = await asyncio.to_thread(self._encode, previous) if previous is not None else None
        await asyncio.to_thread(self._replace, new_blob)
        try:
            await self.volume.commit.aio()
        except BaseException:
            # The request can fail after a commit. Confirm compensating writes
            # before serving the old generation or accepting another mutation.
            try:
                await asyncio.to_thread(self._replace, old_blob)
                await self.volume.commit.aio()
            except BaseException as rollback_error:
                self._uncertain = True
                raise RuntimeError("Snapshot rollback could not be confirmed") from rollback_error
            raise
        self._records = records

    @staticmethod
    async def _finish_transaction(coroutine):
        # Keep the writer alive when an HTTP caller times out. Its lock is
        # released only after commit or rollback, including during readback.
        task = asyncio.create_task(coroutine)
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            def consume(done):
                if not done.cancelled():
                    done.exception()

            task.add_done_callback(consume)
            raise

    async def get(self, key: str) -> bytes | None:
        self._check_key(key)
        async with self._guard:
            return (self._load() or {}).get(key)

    async def put(self, key: str, blob: bytes) -> None:
        self._check_key(key)
        if not isinstance(blob, bytes) or not blob or len(blob) > _MAX_BYTES:
            raise ValueError("Invalid snapshot bytes")

        async def write():
            async with self._guard:
                previous = self._load()
                records = dict(previous or {})
                records[key] = blob
                await self._publish(previous, records)

        await self._finish_transaction(write())

    @staticmethod
    def _check_database(blob: bytes, *, accounts: bool = False) -> set[int]:
        try:
            if not isinstance(blob, bytes) or not blob or len(blob) > _MAX_BYTES:
                raise ValueError("Invalid SQLite snapshot")
            decomp = zlib.decompressobj()
            db_blob = decomp.decompress(blob, max_length=_MAX_SQLITE_BYTES + 1)
            if not decomp.eof or decomp.unused_data or len(db_blob) > _MAX_SQLITE_BYTES:
                raise ValueError("Invalid SQLite snapshot framing")
            # SQLite backup() serializes WAL databases with the WAL flag. An
            # in-memory deserialize() cannot open their auxiliary files. Inspect
            # a private, read-only copy and keep the original snapshot intact.
            with tempfile.TemporaryDirectory(prefix="vl-verify-") as scratch:
                path = Path(scratch) / "snapshot.db"
                path.write_bytes(db_blob)
                uri = path.as_uri() + "?mode=ro&immutable=1"
                with closing(sqlite3.connect(uri, uri=True)) as db:
                    return VolumeSnapshots._validate_sqlite(db, accounts)
        except (sqlite3.Error, zlib.error) as exc:
            raise ValueError("Invalid legacy SQLite snapshot") from exc

    @staticmethod
    def _validate_sqlite(db: sqlite3.Connection, accounts: bool) -> set[int]:
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite quick check failed")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Invalid SQLite references")
        if accounts:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1):
                raise ValueError("Expected v4 or an earlier account snapshot")
            return {slot for (slot,) in db.execute("SELECT slot FROM accounts")}
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='turns'").fetchone() is None:
            raise ValueError("Missing SQLite history table")
        return set()

    async def migrate_from(self, source: SnapshotSource) -> bool:
        """Read v4 Dict once, after its writers are quiescent. Preserve its bytes."""
        for key in _DEFAULT_KEYS:
            self._check_key(key)

        async def migrate():
            async with self._guard:
                if self._load() is not None:
                    return False
                snapshots = await asyncio.gather(*(source.get(key) for key in _DEFAULT_KEYS))
                records = {key: blob for key, blob in zip(_DEFAULT_KEYS, snapshots) if blob is not None}
                account_blob = records.get("accounts")
                slots = self._check_database(account_blob, accounts=True) if account_blob is not None else set()
                for key, blob in records.items():
                    if key == "accounts":
                        continue
                    if int(key.removeprefix("pilot")) not in slots:
                        raise ValueError("Cannot migrate unassigned history")
                    self._check_database(blob)
                await self._publish(None, records)
                return True

        return await self._finish_transaction(migrate())

    async def write_backup(self, destination: Path) -> None:
        """Write an exclusive private backup to an operator-supplied path."""
        destination = Path(destination).resolve()
        if destination.is_relative_to(self.root):
            raise ValueError("Use a backup path outside the mounted Volume")
        async with self._guard:
            raw = await asyncio.to_thread(self._encode, self._load() or {})
            fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())

    async def restore_backup(self, source: Path) -> None:
        """Restore a verified backup while the deployment has no active traffic."""
        source = Path(source).resolve()
        if source.is_relative_to(self.root):
            raise ValueError("Use a backup path outside the mounted Volume")
        records = await asyncio.to_thread(self._decode, source)

        async def restore():
            async with self._guard:
                await self._publish(self._load(), records)

        await self._finish_transaction(restore())
