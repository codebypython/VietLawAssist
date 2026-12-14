"""Observe the opted-in pilot at the authenticated, in-process Portal boundary."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import logging
import math
import sqlite3
from typing import TYPE_CHECKING

from pydantic import ValidationError

from VietLawAssist_Cloud_V2.backend.app import ChatRequest
from .rollout_monitor import ModelTrace, project_trace

if TYPE_CHECKING:
    from .rollout_ledger import Admission, PilotLedger


_log = logging.getLogger(__name__)
_LEDGER_FAILURE = (OSError, sqlite3.Error, ValueError)
_MAX_RESPONSE_BYTES = 4 * 1024 * 1024
_COMPLETED_OUTCOMES = {"answer", "clarification", "abstain", "fallback"}


class PilotIngress:
    """Record metadata after actual Portal authentication and before rate limits."""

    def __init__(self, ledger: PilotLedger, *, timeout_seconds: float, clock=None):
        if (type(timeout_seconds) not in (int, float)
                or not math.isfinite(timeout_seconds) or timeout_seconds <= 0):
            raise ValueError("Pilot deadline must be positive and finite.")
        self.ledger = ledger
        self.timeout_seconds = timeout_seconds
        self.clock = clock if clock is not None else lambda: datetime.now(timezone.utc)
        self.capture_failures = 0

    async def _capture_failed(self, at: datetime) -> None:
        self.capture_failures += 1
        try:
            await asyncio.to_thread(self.ledger.mark_capture_failed, at=at)
        except _LEDGER_FAILURE:
            _log.error("Pilot observation incomplete and could not persist its failure marker.")
        else:
            _log.warning("Pilot observation recorded a capture failure.")

    async def start(self, account_id: str, body: bytes, content_type: str) -> _ResponseObservation | None:
        media = content_type.split(";", 1)[0].strip().lower()
        # FastAPI accepts JSON with no Content-Type, application/json, or
        # an application media type with the +json suffix.
        if content_type and not (media == "application/json"
                                 or (media.startswith("application/") and media.endswith("+json"))):
            return None
        try:
            request = ChatRequest.model_validate_json(body)
        except ValidationError:
            return None
        if not request.request_id or not request.query.strip():
            return None
        now = self.clock()
        try:
            admission = await asyncio.to_thread(
                self.ledger.begin, account_id, request.request_id,
                at=now, timeout_seconds=self.timeout_seconds,
            )
        except _LEDGER_FAILURE:
            await self._capture_failed(now)
            return None
        if admission is None or admission.state == "terminal":
            return None
        return _ResponseObservation(self, admission, request.request_id)

    async def finish(
        self, admission: Admission, status: str, http_status: int | None, trace: ModelTrace | None,
    ) -> None:
        now = self.clock()
        try:
            await asyncio.to_thread(
                self.ledger.finish, admission, at=now, status=status, http_status=http_status, trace=trace,
            )
        except _LEDGER_FAILURE:
            await self._capture_failed(admission.observed_at)


def _object(raw: bytes) -> dict:
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


class _ResponseObservation:
    """Inspect forwarded frames transiently and write only projected metadata."""

    def __init__(self, ingress: PilotIngress, admission: Admission, request_uuid: str):
        self.ingress = ingress
        self.admission = admission
        self.request_uuid = request_uuid
        self.http_status = None
        self.media = ""
        self.buffer = bytearray()
        self.trace = None
        self.answer_seen = self.error_seen = self.done_seen = self.finished = False
        self.overflow = False

    def _trace(self, data) -> ModelTrace | None:
        if isinstance(data, dict) and data.get("request_id") == self.request_uuid:
            try:
                return project_trace(data)
            except ValidationError:
                pass
        return None

    def _stream_event(self, frame: bytes) -> None:
        if not frame.startswith(b"data: "):
            return
        payload = frame[6:]
        if payload == b"[DONE]":
            self.done_seen = True
            return
        data = _object(payload)
        kind = data.get("type")
        if kind == "error":
            self.error_seen = True
        elif kind == "answer":
            content = data.get("content")
            self.answer_seen = isinstance(content, str) and bool(content.strip())
        elif kind == "telemetry":
            self.trace = self._trace(data.get("data"))

    def _append(self, chunk: bytes) -> None:
        # Backend always emits LF-delimited frames. Retain at most one bounded
        # frame across sends and ignore extra data after the V3 terminal marker.
        cursor = max(0, len(self.buffer) - 1)
        self.buffer.extend(chunk)
        if self.media == "text/event-stream":
            while not self.done_seen:
                end = self.buffer.find(b"\n\n", cursor)
                if end == -1:
                    break
                self._stream_event(bytes(self.buffer[:end]))
                del self.buffer[:end + 2]
                cursor = 0
            if self.done_seen:
                self.buffer.clear()

    async def _finish(self) -> None:
        self.finished = True
        if self.media == "application/json" and self.buffer:
            data = _object(self.buffer)
            if data.get("request_id") == self.request_uuid:
                self.trace = self._trace(data.get("telemetry"))
                self.answer_seen = isinstance(data.get("answer"), str) and bool(data["answer"].strip())
                self.done_seen = True
                self.error_seen = data.get("error") is not None
        self.buffer.clear()
        status = "error"
        if self.http_status == 429:
            status = "rate_limited"
        elif (self.http_status == 200 and self.done_seen and self.answer_seen and not self.error_seen
              and self.trace is not None and self.trace.outcome in _COMPLETED_OUTCOMES
              and self.trace.answer_source != "unavailable"):
            status = "completed"
        # A reconnect can finish a pending request that lost its transport.
        # A failure on the retry (including 429) may belong to the retry alone.
        if status == "completed" or self.admission.state == "new":
            await self.ingress.finish(self.admission, status, self.http_status, self.trace)

    async def observe(self, event) -> None:
        """Call after forwarding each ASGI response event successfully."""
        if self.finished:
            return
        if event["type"] == "http.response.start":
            self.http_status = event["status"]
            kind = dict(event.get("headers", ())).get(b"content-type", b"")
            self.media = kind.split(b";", 1)[0].strip().lower().decode("ascii", errors="ignore")
            return
        if event["type"] != "http.response.body":
            return
        chunk = event.get("body", b"")
        if self.media in ("application/json", "text/event-stream") and not self.overflow:
            if len(self.buffer) + len(chunk) <= _MAX_RESPONSE_BYTES:
                self._append(chunk)
            else:
                self.overflow = self.error_seen = True
                self.buffer.clear()
        if self.done_seen or not event.get("more_body", False):
            await self._finish()
