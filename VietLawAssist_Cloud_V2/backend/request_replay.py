"""Replay chat requests in a single process with one SQLite DB per account.

The caller owns authentication, authorizes the conversation, and starts the
coordinator after creating SessionStore. The same SQLite snapshot carries both
turns and the journal. Serverless callers must confirm the claim in that
snapshot before starting inference and confirm the final snapshot before
acknowledging a saved answer.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from contextlib import closing
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time
from typing import Any


_SCHEMA = """
CREATE TABLE IF NOT EXISTS chat_requests_v3 (
    request_id TEXT PRIMARY KEY,
    session_id TEXT,
    fingerprint TEXT,
    state TEXT NOT NULL CHECK (state IN ('running','complete','interrupted','retired')),
    outcome TEXT,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS chat_requests_v3_retention ON chat_requests_v3(state, updated_at);
CREATE INDEX IF NOT EXISTS chat_requests_v3_session ON chat_requests_v3(session_id);
"""

_DELETE_TRIGGER = """
CREATE TRIGGER IF NOT EXISTS retire_chat_requests_v3_on_session_delete
AFTER DELETE ON sessions
BEGIN
    UPDATE chat_requests_v3
       SET state = 'retired', session_id = NULL, fingerprint = NULL, outcome = NULL
     WHERE session_id = OLD.session_id;
END;
"""

_REQUEST_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
_DIGEST = re.compile(r"[0-9a-f]{64}")


class ReplayError(RuntimeError):
    code = "replay_error"
    status_code = 409


class ReplayConflict(ReplayError):
    code = "request_id_conflict"


class ReplayExpired(ReplayError):
    code = "request_id_expired"
    status_code = 410


class ReplayInterrupted(ReplayError):
    code = "request_interrupted"


class ReplayBusy(ReplayError):
    code = "request_in_progress"
    status_code = 429


class ReplayUnconfirmed(ReplayError):
    code = "request_storage_unconfirmed"
    status_code = 503


@dataclass(frozen=True)
class ReplayResult:
    payload: dict[str, Any]
    error: dict[str, Any] | None = None


def request_fingerprint(request: Mapping[str, Any]) -> str:
    """Hash the validated request, including generation options and session."""
    payload = {key: val for key, val in request.items() if key not in ("request_id", "stream")}
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ReplayTicket:
    replayed: bool
    _result: asyncio.Future[ReplayResult]

    @property
    def done(self) -> bool:
        return self._result.done()

    async def result(self) -> ReplayResult:
        """Cancelling any subscriber leaves generation and storage running."""
        result = await asyncio.shield(self._result)
        # Avoid shared mutation when the HTTP adapter adds transport-specific fields.
        return deepcopy(result)


class ChatRequestReplay:
    def __init__(
        self,
        db_path: Path,
        *,
        ttl_seconds: float = 1800,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if not 0 < ttl_seconds <= 86400:
            raise ValueError("Invalid replay TTL")
        self._path = db_path
        self._ttl = ttl_seconds
        self._clock = clock
        self._lock = asyncio.Lock()
        self._running: tuple[str, asyncio.Task[ReplayResult]] | None = None
        self._closed = False
        with closing(self._connect()) as db:
            db.executescript(_SCHEMA)
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sessions'").fetchone():
                db.executescript(_DELETE_TRIGGER)
            with db:
                self._prune_expired(db, self._clock())

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._path, timeout=5)

    def _prune_expired(self, db: sqlite3.Connection, now: float) -> int:
        # Keep only the random ID after expiry or history deletion. A late retry
        # must never start a second generation for the same request ID.
        return db.execute(
            """UPDATE chat_requests_v3
                  SET state = 'retired', session_id = NULL, fingerprint = NULL, outcome = NULL
                WHERE (state IN ('complete', 'interrupted') AND updated_at <= ?)
                   OR (state = 'running' AND updated_at <= ?)""",
            (now - self._ttl, now - 86400),
        ).rowcount

    def _prune(self) -> int:
        with closing(self._connect()) as db, db:
            return self._prune_expired(db, self._clock())

    async def prune(self) -> int:
        return await asyncio.to_thread(self._prune)

    def _inspect_or_claim(
        self, request_id: str, session_id: str, fingerprint: str, *, can_start: bool,
    ) -> tuple[str, str | None]:
        now = self._clock()
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._prune_expired(db, now)
            row = db.execute(
                "SELECT session_id, fingerprint, state, outcome FROM chat_requests_v3 WHERE request_id = ?",
                (request_id,),
            ).fetchone()
            if row is None:
                if not can_start:
                    return "busy", None
                db.execute(
                    """INSERT INTO chat_requests_v3
                       (request_id, session_id, fingerprint, state, updated_at)
                       VALUES (?, ?, ?, 'running', ?)""",
                    (request_id, session_id, fingerprint, now),
                )
                return "claimed", None
            if row[2] == "retired":
                return "retired", None
            if row[:2] != (session_id, fingerprint):
                return "conflict", None
            return row[2], row[3]

    def _record(self, request_id: str, state: str, outcome: str | None = None) -> bool:
        with closing(self._connect()) as db, db:
            return db.execute(
                """UPDATE chat_requests_v3
                      SET state = ?, outcome = ?, updated_at = ?
                    WHERE request_id = ? AND state = 'running'""",
                (state, outcome, self._clock(), request_id),
            ).rowcount == 1

    async def _produce(
        self,
        request_id: str,
        producer: Callable[[], Awaitable[ReplayResult]],
        persist_claim: Callable[[], Awaitable[bool]] | None,
        persist_result: Callable[[], Awaitable[bool]] | None,
    ) -> ReplayResult:
        try:
            if persist_claim is not None and not await self._confirmed(persist_claim):
                raise ReplayInterrupted("Không thể xác nhận lưu mã yêu cầu. Chưa gửi tới mô hình.")
            result = await producer()
            wire = json.dumps(
                {"payload": result.payload, "error": result.error},
                ensure_ascii=False, separators=(",", ":"), allow_nan=False,
            )
            if not await asyncio.to_thread(self._record, request_id, "complete", wire):
                raise ReplayExpired("Hội thoại đã bị xóa.")
        except (Exception, asyncio.CancelledError):
            try:
                await asyncio.to_thread(self._record, request_id, "interrupted")
            except sqlite3.Error:
                # A failed status update leaves the claim in place and blocks reuse.
                pass
            raise
        # A failed remote acknowledgement must leave the committed local result
        # available for a later retry to sync. It must never re-enter producer.
        return await self._confirm_result(result, persist_result)

    @staticmethod
    async def _confirmed(persist: Callable[[], Awaitable[bool]]) -> bool:
        try:
            return await persist() is True
        except Exception:
            return False

    @staticmethod
    async def _confirm_result(
        result: ReplayResult, persist_result: Callable[[], Awaitable[bool]] | None,
    ) -> ReplayResult:
        if persist_result is not None and not await ChatRequestReplay._confirmed(persist_result):
            raise ReplayUnconfirmed("Chưa xác nhận được kết quả đã lưu. Hãy nối lại bằng cùng mã yêu cầu.")
        return result

    @staticmethod
    def _consume_exception(task: asyncio.Future) -> None:
        if not task.cancelled():
            task.exception()

    def _forget_task(self, task: asyncio.Task[ReplayResult]) -> None:
        self._consume_exception(task)
        if self._running and self._running[1] is task:
            self._running = None

    async def _start(
        self,
        request_id: str,
        session_id: str,
        fingerprint: str,
        producer: Callable[[], Awaitable[ReplayResult]],
        persist_claim: Callable[[], Awaitable[bool]] | None,
        persist_result: Callable[[], Awaitable[bool]] | None,
    ) -> ReplayTicket:
        async with self._lock:
            if self._closed:
                raise ReplayInterrupted("Dịch vụ đang đóng.")
            live = self._running if self._running and not self._running[1].done() else None
            state, outcome = await asyncio.to_thread(
                self._inspect_or_claim, request_id, session_id, fingerprint, can_start=live is None,
            )
            if state == "claimed":
                task = asyncio.create_task(self._produce(request_id, producer, persist_claim, persist_result))
                self._running = (request_id, task)
                task.add_done_callback(self._forget_task)
                return ReplayTicket(False, task)
            if state == "complete" and outcome is not None:
                if live is not None and live[0] == request_id:
                    return ReplayTicket(True, live[1])
                cached = asyncio.create_task(self._confirm_result(ReplayResult(**json.loads(outcome)), persist_result))
                cached.add_done_callback(self._consume_exception)
                return ReplayTicket(True, cached)
            if state == "running" and live is not None and live[0] == request_id:
                return ReplayTicket(True, live[1])
            if state == "conflict":
                raise ReplayConflict("Mã yêu cầu đã được dùng cho nội dung khác.")
            if state == "retired":
                raise ReplayExpired("Mã yêu cầu đã hết hạn hoặc hội thoại đã bị xóa.")
            if state == "busy":
                raise ReplayBusy("Đang xử lý lượt trước.")
            raise ReplayInterrupted("Lượt trước bị gián đoạn. Vui lòng kiểm tra lịch sử.")

    async def start(
        self,
        request_id: str,
        session_id: str,
        fingerprint: str,
        producer: Callable[[], Awaitable[ReplayResult]],
        *,
        persist_claim: Callable[[], Awaitable[bool]] | None = None,
        persist_result: Callable[[], Awaitable[bool]] | None = None,
    ) -> ReplayTicket:
        if not _REQUEST_ID.fullmatch(request_id) or not session_id or not _DIGEST.fullmatch(fingerprint):
            raise ValueError("A canonical UUIDv4, session ID and SHA-256 fingerprint are required")
        # Once admitted, create the producer even if the client disconnects while
        # SQLite is writing the initial claim.
        admission = asyncio.create_task(
            self._start(request_id, session_id, fingerprint, producer, persist_claim, persist_result)
        )
        admission.add_done_callback(self._consume_exception)
        return await asyncio.shield(admission)

    async def close(self) -> None:
        async with self._lock:
            self._closed = True
            if self._running and not self._running[1].done():
                task = self._running[1]
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
