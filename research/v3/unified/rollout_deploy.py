"""Bind a verified pilot to the Portal and reconcile two private admission stores."""
from __future__ import annotations

import asyncio
from collections.abc import Iterable, Sequence
from contextlib import closing
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from hmac import compare_digest, digest
import logging
from math import isfinite
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from typing import Literal, Protocol

from pydantic import AwareDatetime, Field, ValidationError
from starlette.responses import Response

from VietLawAssist_Cloud_V2.backend.app import ChatRequest
from VietLawAssist_Cloud_V2.deploy.dashboard import Portal, USERS, _v3_accounts
from VietLawAssist_Cloud_V2.deploy.volume_snapshots import VolumeSnapshots

from .comparison_contract import Contract, ReleaseApproval, SHA
from .judge_schema import strict_json
from .rollout_ingress import PilotIngress
from .rollout_ledger import PilotLedger, _account_bytes, _micros, _request_bytes
from .rollout_monitor import CostObservation, Incident, Wave


KEY = "pilot_sqlite"
_MAX_BYTES = 32 * 1024 * 1024
_ERRORS = (OSError, sqlite3.Error, RuntimeError, ValueError, TimeoutError)
_log = logging.getLogger(__name__)


class SnapshotStore(Protocol):
    async def get(self, key: str) -> bytes | None: ...
    async def put(self, key: str, blob: bytes) -> None: ...


def _read_pinned(path: Path, pin: str) -> bytes:
    with path.open("rb") as stream:
        raw = stream.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES or sha256(raw).hexdigest() != pin:
        raise ValueError("Pilot evidence exceeds the size limit or its SHA-256 changed.")
    return raw


@dataclass(frozen=True, slots=True)
class PilotApproval:
    approval: ReleaseApproval
    verification_sha256: str

    @classmethod
    def verify(cls, report: Path, pin: str, *, runtime_sha256: str, approval_sha256: str) -> PilotApproval:
        data = strict_json(_read_pinned(report, pin).decode("utf-8"))
        if (not isinstance(data, dict) or data.get("scope") != "bound_evidence"
                or data.get("technical_pass") is not True or data.get("approved_for_public") is not True
                or data.get("automatic_promotion") is not False
                or data.get("runtime_sha256") != runtime_sha256 or data.get("approval_sha256") != approval_sha256):
            raise ValueError("Pilot requires the independently pinned release approval and runtime.")
        return cls(ReleaseApproval(actor="kien", runtime_sha256=runtime_sha256,
                                   approval_sha256=approval_sha256), pin)


class Coverage(Contract):
    schema_version: Literal["vietlaw-v3-pilot-coverage/1"] = Field(alias="schema")
    runtime_sha256: SHA
    approval_sha256: SHA
    opens_at: AwareDatetime
    observed_until: AwareDatetime
    cohort_size: Literal[2, 10]
    complete: bool


class _Admissions:
    """Persist independent, cohort-scoped ingress before outcome capture begins."""

    def __init__(self, path: Path, state: PilotState, *, create: bool):
        self.path = path
        self.secret = state.secret
        self.accounts = {slot: digest(self.secret, b"vietlaw-v3-pilot/1/account\0" + _account_bytes(slot),
                                      "sha256") for slot in state.account_ids}
        approved = state.approved.approval
        runtime = bytes.fromhex(approved.runtime_sha256)
        approval = bytes.fromhex(approved.approval_sha256)
        self.pin = digest(self.secret, b"vietlaw-v3-pilot/1/independent-ingress\0" + runtime + approval, "sha256")
        if create:
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE identity (pin BLOB NOT NULL)")
                db.execute("INSERT INTO identity VALUES (?)", (self.pin,))
                db.execute("""CREATE TABLE admissions (
                    request_id TEXT PRIMARY KEY,
                    account_digest TEXT NOT NULL,
                    observed_us INTEGER NOT NULL
                )""")
        with closing(self._connect()) as db:
            self._verify(db)

    def _connect(self, *, write=False):
        mode = "rw" if write else "ro"
        return sqlite3.connect(self.path.as_uri() + f"?mode={mode}", uri=True, timeout=3.0)

    def _verify(self, db):
        rows = db.execute("SELECT pin FROM identity").fetchall()
        if len(rows) != 1 or not isinstance(rows[0][0], bytes) or not compare_digest(rows[0][0], self.pin):
            raise ValueError("Independent pilot admissions identity changed.")

    def record(self, account_id: str, request_id: str, at: datetime) -> bool:
        account = self.accounts[account_id]
        fingerprint = digest(self.secret, b"vietlaw-v3-pilot/1/request\0" + account + _request_bytes(request_id),
                             "sha256").hex()
        with closing(self._connect(write=True)) as db, db:
            self._verify(db)
            return db.execute("INSERT OR IGNORE INTO admissions VALUES (?, ?, ?)",
                              (fingerprint, account.hex(), _micros(at))).rowcount == 1

    def select(self, opens_at: datetime, observed_until: datetime) -> set[tuple[str, str, int]]:
        accounts = [value.hex() for value in self.accounts.values()]
        placeholders = ",".join("?" for _ in accounts)
        with closing(self._connect()) as db:
            self._verify(db)
            return set(db.execute(
                f"""SELECT request_id, account_digest, observed_us FROM admissions
                    WHERE observed_us >= ? AND observed_us < ? AND account_digest IN ({placeholders})""",
                (_micros(opens_at), _micros(observed_until), *accounts),
            ))


def _snapshot(path: Path) -> bytes:
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(":memory:")) as target:
            source.backup(target)
            blob = target.serialize()
    if len(blob) > _MAX_BYTES:
        raise ValueError("Pilot snapshot exceeds the size limit.")
    return blob


def _restore(path: Path, blob: bytes) -> None:
    if not isinstance(blob, bytes) or not 0 < len(blob) <= _MAX_BYTES:
        raise ValueError("Invalid pilot snapshot size.")
    with path.open("xb") as out:
        out.write(blob)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("Pilot snapshot failed SQLite integrity check.")
        if db.execute("SELECT count(*) FROM identity").fetchone() != (1,):
            raise ValueError("Pilot snapshot has an invalid identity table.")


async def _persist(store: SnapshotStore, path: Path) -> None:
    raw = await asyncio.to_thread(_snapshot, path)
    try:
        await store.put(KEY, raw)
    except Exception:
        # Providers can use their own exception classes. Do not log their
        # diagnostics or intercept asyncio cancellation.
        raise OSError("Pilot snapshot store did not confirm the write.") from None


class PilotState:
    """Keep outcomes and admissions in distinct durable snapshot stores."""

    def __init__(self, outcomes: SnapshotStore, admissions: SnapshotStore, approved: PilotApproval, *,
                 secret: bytes, account_ids: Iterable[str]):
        slots = tuple(account_ids)
        if (outcomes is admissions or len(slots) not in (2, 10) or len(set(slots)) != len(slots)
                or not set(slots).issubset(USERS) or not isinstance(secret, bytes) or len(secret) < 32):
            raise ValueError("Invalid pilot cohort, key, or independent stores.")
        self.account_ids = frozenset(slots)
        self.secret = secret
        self.approved = approved
        self.outcomes = outcomes
        self.admissions = admissions

    @classmethod
    def from_modal(cls, *, outcomes_mount: Path, outcomes_volume, admissions_mount: Path, admissions_volume,
                   approved: PilotApproval, secret: bytes, account_ids: Iterable[str]) -> PilotState:
        left, right = outcomes_mount.resolve(), admissions_mount.resolve()
        first_id, second_id = outcomes_volume.object_id, admissions_volume.object_id
        if (left.is_relative_to(right) or right.is_relative_to(left) or not first_id or not second_id
                or first_id == second_id):
            raise ValueError("Use two distinct Modal Volumes and mount points for pilot telemetry.")
        return cls(VolumeSnapshots(left, outcomes_volume, keys=(KEY,)),
                   VolumeSnapshots(right, admissions_volume, keys=(KEY,)),
                   approved, secret=secret, account_ids=account_ids)

    def _open(self, directory: Path, *, create=False):
        ledger = PilotLedger(directory / "outcomes.sqlite3", secret=self.secret, account_ids=self.account_ids,
                             runtime_sha256=self.approved.approval.runtime_sha256)
        audit = _Admissions(directory / "admissions.sqlite3", self, create=create)
        return ledger, audit

    async def initialize(self) -> None:
        """Create an empty durable pair once, with both stores provisioned and quiescent."""
        if len(self.account_ids) != 2 or any(
            blob is not None for blob in await asyncio.gather(self.outcomes.get(KEY), self.admissions.get(KEY))
        ):
            raise ValueError("Pilot stores were already initialized or the first cohort is missing.")
        with TemporaryDirectory(prefix="vla-pilot-") as folder:
            directory = Path(folder)
            self._open(directory, create=True)
            await self.outcomes.put(KEY, _snapshot(directory / "outcomes.sqlite3"))
            await self.admissions.put(KEY, _snapshot(directory / "admissions.sqlite3"))

    async def restore(self, directory: Path):
        blobs = await asyncio.gather(self.outcomes.get(KEY), self.admissions.get(KEY))
        if any(blob is None for blob in blobs):
            raise ValueError("Pilot outcome or admission snapshot is missing.")
        for name, blob in zip(("outcomes.sqlite3", "admissions.sqlite3"), blobs):
            await asyncio.to_thread(_restore, directory / name, blob)
        return self._open(directory)

    async def build_wave(
        self, *, opens_at: datetime, observed_until: datetime, now: datetime,
        coverage: tuple[Path, str] | None, incidents_reviewed: bool,
        incidents: Sequence[Incident], cost: CostObservation | None,
    ) -> Wave:
        """Read a quiescent snapshot pair and set completion only after exact reconciliation."""
        reviewed = False
        if coverage is not None:
            raw = _read_pinned(*coverage)
            strict_json(raw.decode("utf-8"))
            check = Coverage.model_validate_json(raw)
            approval = self.approved.approval
            if (check.opens_at != opens_at or check.observed_until != observed_until
                    or check.runtime_sha256 != approval.runtime_sha256
                    or check.approval_sha256 != approval.approval_sha256 or check.cohort_size != len(self.account_ids)):
                raise ValueError("Coverage receipt does not describe this approved pilot window.")
            reviewed = check.complete
        with TemporaryDirectory(prefix="vla-pilot-check-") as folder:
            ledger, audit = await self.restore(Path(folder))
            expected = await asyncio.to_thread(audit.select, opens_at, observed_until)
            wave = await asyncio.to_thread(
                ledger.build_wave, opens_at=opens_at, observed_until=observed_until, now=now,
                ingress_count=len(expected) if reviewed else None,
                incidents_reviewed=incidents_reviewed, incidents=incidents, cost=cost,
            )
        actual = {(row.request_id, row.account_digest, _micros(row.observed_at)) for row in wave.requests}
        return wave.model_copy(update={"capture_complete": wave.capture_complete and expected == actual})


class _DurableIngress(PilotIngress):
    def __init__(self, state, directory, ledger, audit, *, timeout_seconds, clock):
        self._received_at: ContextVar[datetime | None] = ContextVar("pilot_received_at", default=None)
        super().__init__(ledger, timeout_seconds=timeout_seconds, clock=lambda: self._received_at.get() or clock())
        self._state = state
        self._outcome_path = directory / "outcomes.sqlite3"
        self._audit = audit
        self._outcome_write = asyncio.Lock()
        self._admission_write = asyncio.Lock()

    async def _flush_outcomes(self, at: datetime):
        try:
            async with self._outcome_write:
                await _persist(self._state.outcomes, self._outcome_path)
        except _ERRORS:
            await self._capture_failed(at)
            _log.error("Could not persist pilot outcomes.")

    async def start(self, account_id: str, body: bytes, content_type: str):
        if account_id not in self._state.account_ids:
            return None
        media = content_type.split(";", 1)[0].strip().lower()
        if content_type and not (media == "application/json"
                                 or (media.startswith("application/") and media.endswith("+json"))):
            return None
        try:
            request = ChatRequest.model_validate_json(body)
        except ValidationError:
            return None
        if not request.request_id or not request.query.strip():
            return None
        at = self.clock()
        # Serializing the first admission and primary start also avoids a
        # reconnect overtaking the original timestamp during async persistence.
        async with self._admission_write:
            try:
                await asyncio.to_thread(self._audit.record, account_id, request.request_id, at)
                await _persist(self._state.admissions, self._audit.path)
            except _ERRORS:
                await self._capture_failed(at)
            token = self._received_at.set(at)
            try:
                observation = await super().start(account_id, body, content_type)
            finally:
                self._received_at.reset(token)
            await self._flush_outcomes(at)
        return observation

    async def finish(self, admission, status, http_status, trace):
        await super().finish(admission, status, http_status, trace)
        await self._flush_outcomes(admission.observed_at)


def build_pilot_portal(root, origin, worker, expires, backing, *, state: PilotState,
                       timeout_seconds: float, clock=None, **portal_options):
    """Build the ASGI application for an already-approved deployment."""
    if state.account_ids != _v3_accounts():
        raise ValueError("The approved observation cohort must match every V3-enabled account.")
    if (type(timeout_seconds) not in (float, int) or not isfinite(timeout_seconds) or timeout_seconds <= 0
            or "chat_observer" in portal_options):
        raise ValueError("Invalid pilot observation deadline or preconfigured observer.")
    clock = clock if clock is not None else lambda: datetime.now(timezone.utc)
    portal = None

    async def application(scope, receive, send):
        nonlocal portal
        if scope["type"] == "lifespan":
            with TemporaryDirectory(prefix="vla-pilot-live-") as folder:
                directory = Path(folder)
                ledger, audit = await state.restore(directory)
                observer = _DurableIngress(state, directory, ledger, audit, timeout_seconds=timeout_seconds,
                                           clock=clock)
                portal = Portal(root, origin, worker, expires, backing, chat_observer=observer, **portal_options)
                try:
                    await portal(scope, receive, send)
                finally:
                    portal = None
        elif portal is not None:
            await portal(scope, receive, send)
        elif scope["type"] == "http":
            await Response(status_code=503, headers={"cache-control": "no-store"})(scope, receive, send)
        elif scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1013})

    return application
