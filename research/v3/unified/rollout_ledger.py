"""Collect the authenticated V3 pilot's request outcomes with no student content."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hmac import compare_digest, digest
from math import isfinite
from pathlib import Path
import re
import sqlite3
from typing import Literal
from uuid import UUID

from .rollout_monitor import CostObservation, Incident, ModelTrace, RequestObservation, Wave, project_trace


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS identity (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        runtime_sha256 TEXT NOT NULL,
        key_pin BLOB NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS request (
        request_id TEXT PRIMARY KEY,
        account_digest TEXT NOT NULL,
        observed_us INTEGER NOT NULL,
        deadline_us INTEGER NOT NULL CHECK (deadline_us > observed_us),
        terminal_us INTEGER,
        status TEXT CHECK (status IN ('completed', 'timeout', 'rate_limited', 'error')),
        http_status INTEGER,
        trace_json TEXT,
        CHECK (terminal_us IS NULL OR terminal_us BETWEEN observed_us AND deadline_us),
        CHECK ((terminal_us IS NULL) = (status IS NULL))
    )""",
    "CREATE INDEX IF NOT EXISTS request_by_observed_at ON request (observed_us, request_id)",
    "CREATE TABLE IF NOT EXISTS capture_failure (observed_us INTEGER PRIMARY KEY)",
)
_ROW_FIELDS = "request_id, account_digest, observed_us, deadline_us, terminal_us, status, http_status, trace_json"


def _micros(at: datetime) -> int:
    if not isinstance(at, datetime) or at.utcoffset() is None:
        raise ValueError("observation requires an aware timestamp")
    delta = at.astimezone(timezone.utc) - _EPOCH
    return (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds


def _datetime(value: int) -> datetime:
    return _EPOCH + timedelta(microseconds=value)


def _account_bytes(account_id: str) -> bytes:
    if not isinstance(account_id, str) or not 1 <= len(account_id) <= 512:
        raise ValueError("invalid internal account identifier")
    return account_id.encode("utf-8")


def _request_bytes(request_uuid: str) -> bytes:
    if not isinstance(request_uuid, str) or len(request_uuid) != 36:
        raise ValueError("request requires a canonical UUID")
    parsed = UUID(request_uuid)
    if str(parsed) != request_uuid:
        raise ValueError("request requires a canonical UUID")
    return parsed.bytes


@dataclass(frozen=True, slots=True)
class Admission:
    request_id: str
    account_digest: str
    observed_at: datetime
    deadline: datetime
    state: Literal["new", "pending", "terminal"]


class PilotLedger:
    """A managed pilot cohort and its request records on the local SQLite writer."""

    def __init__(
        self, path: Path, *, secret: bytes, runtime_sha256: str, account_ids: Iterable[str]
    ) -> None:
        if not isinstance(secret, bytes) or len(secret) < 32:
            raise ValueError("pilot HMAC key must contain at least 32 bytes")
        if not isinstance(runtime_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", runtime_sha256):
            raise ValueError("invalid pilot runtime SHA-256")
        self._path = Path(path).absolute()
        self._secret = secret
        self._runtime_sha256 = runtime_sha256
        accounts = [self._account_digest(account_id) for account_id in account_ids]
        if len(accounts) not in (2, 10) or len(set(accounts)) != len(accounts):
            raise ValueError("pilot cohort must contain two or ten distinct internal accounts")
        self._accounts = frozenset(accounts)
        self._key_pin = digest(secret, b"vietlaw-v3-pilot/1/ledger\0" + runtime_sha256.encode("ascii"), "sha256")
        with self._transaction(write=True, create=True) as db:
            for statement in _SCHEMA:
                db.execute(statement)
            db.execute("INSERT OR IGNORE INTO identity (singleton, runtime_sha256, key_pin) VALUES (1, ?, ?)",
                       (runtime_sha256, self._key_pin))
            self._verify_identity(db)

    def _verify_identity(self, db: sqlite3.Connection) -> None:
        row = db.execute("SELECT runtime_sha256, key_pin FROM identity WHERE singleton = 1").fetchone()
        if (row is None or row["runtime_sha256"] != self._runtime_sha256
                or not isinstance(row["key_pin"], bytes) or not compare_digest(row["key_pin"], self._key_pin)):
            raise ValueError("ledger HMAC key or runtime does not match the recorded identity")

    @contextmanager
    def _transaction(self, *, write: bool = False, create: bool = False):
        # URI rw/ro modes prevent accidental recreation if the live file disappears after startup.
        if create:
            db = sqlite3.connect(self._path, timeout=3.0, isolation_level=None)
        else:
            mode = "rw" if write else "ro"
            db = sqlite3.connect(self._path.as_uri() + f"?mode={mode}", uri=True,
                                 timeout=3.0, isolation_level=None)
        try:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if not create:
                self._verify_identity(db)
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def _account_digest(self, account_id: str) -> str:
        return digest(self._secret, b"vietlaw-v3-pilot/1/account\0" + _account_bytes(account_id), "sha256").hex()

    def begin(self, account_id: str, request_uuid: str, *, at: datetime,
              timeout_seconds: float) -> Admission | None:
        """Return the first admission, a reconnect, or no observation for an account outside the cohort."""
        account = self._account_digest(account_id)
        if account not in self._accounts:
            return None
        observed = _micros(at)
        if type(timeout_seconds) not in (int, float) or not isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("request timeout must be finite and positive")
        try:
            deadline = _micros(_datetime(observed) + timedelta(seconds=timeout_seconds))
        except OverflowError as exc:
            raise ValueError("request deadline exceeds the timestamp range") from exc
        if deadline == observed:
            raise ValueError("request timeout is below clock precision")
        request_id = digest(
            self._secret, b"vietlaw-v3-pilot/1/request\0" + bytes.fromhex(account) + _request_bytes(request_uuid),
            "sha256",
        ).hex()
        with self._transaction(write=True) as db:
            added = db.execute(
                "INSERT OR IGNORE INTO request (request_id, account_digest, observed_us, deadline_us) VALUES (?, ?, ?, ?)",
                (request_id, account, observed, deadline),
            ).rowcount
            if added:
                return Admission(request_id, account, _datetime(observed), _datetime(deadline), "new")
            row = self._row(db, request_id)
            terminal = row["status"] is not None
            if not terminal and observed >= row["deadline_us"]:
                self._expire(db, row)
                terminal = True
            return Admission(
                request_id, account, _datetime(row["observed_us"]), _datetime(row["deadline_us"]),
                "terminal" if terminal else "pending",
            )

    @staticmethod
    def _row(db: sqlite3.Connection, request_id: str) -> sqlite3.Row | None:
        return db.execute(f"SELECT {_ROW_FIELDS} FROM request WHERE request_id = ?", (request_id,)).fetchone()

    @staticmethod
    def _expire(db: sqlite3.Connection, row: sqlite3.Row) -> None:
        db.execute("UPDATE request SET terminal_us = deadline_us, status = 'timeout' WHERE request_id = ?",
                   (row["request_id"],))

    def finish(
        self, admission: Admission, *, at: datetime,
        status: Literal["completed", "timeout", "rate_limited", "error"],
        http_status: int | None, trace: Mapping[str, object] | ModelTrace | None = None,
    ) -> bool:
        """Record the first observed terminal outcome. Return false for duplicate or late outcomes."""
        terminal = _micros(at)
        with self._transaction(write=True) as db:
            row = self._row(db, admission.request_id)
            if (row is None or row["account_digest"] not in self._accounts
                    or row["account_digest"] != admission.account_digest
                    or row["observed_us"] != _micros(admission.observed_at)
                    or row["deadline_us"] != _micros(admission.deadline)):
                raise ValueError("terminal outcome does not match a persisted pilot admission")
            if row["status"] is not None:
                return False
            if terminal < row["observed_us"]:
                raise ValueError("terminal outcome precedes the start of the request")
            if terminal >= row["deadline_us"]:
                self._expire(db, row)
                return False
            if isinstance(trace, ModelTrace):
                trace = trace.model_dump()
            observation = RequestObservation(
                request_id=row["request_id"], account_digest=row["account_digest"],
                observed_at=_datetime(row["observed_us"]), status=status, http_status=http_status,
                seconds=(terminal - row["observed_us"]) / 1_000_000,
                trace=project_trace(trace) if trace is not None else None,
            )
            db.execute(
                "UPDATE request SET terminal_us = ?, status = ?, http_status = ?, trace_json = ? WHERE request_id = ?",
                (terminal, observation.status, observation.http_status,
                 observation.trace.model_dump_json() if observation.trace is not None else None,
                 admission.request_id),
            )
            return True

    def mark_capture_failed(self, *, at: datetime) -> None:
        """Remember a gap at the first observation time when it is known."""
        with self._transaction(write=True) as db:
            db.execute("INSERT OR IGNORE INTO capture_failure (observed_us) VALUES (?)", (_micros(at),))

    def build_wave(
        self, *, opens_at: datetime, observed_until: datetime, now: datetime, ingress_count: int | None,
        incidents_reviewed: bool, incidents: Sequence[Incident], cost: CostObservation | None,
    ) -> Wave:
        """Validate a deterministic export against a separately reconciled unique ingress count."""
        opens, closes, current = _micros(opens_at), _micros(observed_until), _micros(now)
        if not opens < closes <= current:
            raise ValueError("pilot observation requires a closed window")
        if ingress_count is not None and (type(ingress_count) is not int or ingress_count < 0):
            raise ValueError("ingress count must be a nonnegative integer")
        accounts = sorted(self._accounts)
        placeholders = ", ".join("?" for _ in accounts)
        with self._transaction() as db:
            rows = db.execute(
                f"""SELECT {_ROW_FIELDS} FROM request
                    WHERE observed_us >= ? AND observed_us < ? AND account_digest IN ({placeholders})
                    ORDER BY observed_us, request_id""",
                [opens, closes, *accounts],
            ).fetchall()
            failure = db.execute(
                "SELECT 1 FROM capture_failure WHERE observed_us >= ? AND observed_us < ? LIMIT 1",
                (opens, closes),
            ).fetchone()
        observations = []
        for row in rows:
            expired = row["status"] is None
            terminal_us = row["deadline_us"] if expired else row["terminal_us"]
            if current < terminal_us:
                continue
            observations.append(RequestObservation(
                request_id=row["request_id"], account_digest=row["account_digest"],
                observed_at=_datetime(row["observed_us"]), status="timeout" if expired else row["status"],
                http_status=row["http_status"], seconds=(terminal_us - row["observed_us"]) / 1_000_000,
                trace=ModelTrace.model_validate_json(row["trace_json"]) if row["trace_json"] is not None else None,
            ))
        return Wave(
            cohort_size=len(accounts), opens_at=_datetime(opens), observed_until=_datetime(closes),
            runtime_sha256=self._runtime_sha256, account_digests=accounts,
            capture_complete=failure is None and len(observations) == len(rows) == ingress_count,
            incidents_reviewed=incidents_reviewed, incidents=list(incidents), cost=cost, requests=observations,
        )
