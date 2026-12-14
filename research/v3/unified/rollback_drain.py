"""Close one portal's ASGI admission and export only a quiescent snapshot."""
from __future__ import annotations

import asyncio
import math

from starlette.responses import JSONResponse

from VietLawAssist_Cloud_V2.deploy.pilot_gateway import HEADERS


class DrainError(RuntimeError):
    """No snapshot was confirmed during the maintenance window."""


def _positive_seconds(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


class RollbackDrain:
    """Single-writer maintenance gate operated on the portal's event loop."""

    def __init__(self, app, portal, *, gpu_idle, student_web=None, poll_interval=0.05):
        if not callable(gpu_idle) or not _positive_seconds(poll_interval):
            raise ValueError("Expected a GPU idle check and a positive poll interval")
        self.app = app
        self.portal = portal
        self.student_web = student_web
        self.gpu_idle = gpu_idle
        self.poll_interval = poll_interval
        self._closed = False
        self._stopping = False
        self._http = 0
        self._export_lock = asyncio.Lock()

    @property
    def closed(self):
        return self._closed

    def close(self):
        """Reject future requests. Already admitted requests can finish."""
        self._closed = True

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, self._lifecycle_receive(receive), send)
        if scope["type"] != "http":
            if self.closed and scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 1012})
            return await self.app(scope, receive, send)
        if self.closed:
            response = JSONResponse(
                {"detail": "VietLawAssist đang tạm dừng để bảo trì. Vui lòng thử lại sau."},
                status_code=503,
                headers={**HEADERS, "cache-control": "no-store", "retry-after": "30"},
            )
            return await response(scope, receive, send)
        # Admission and accounting happen before the first await.
        self._http += 1
        try:
            return await self.app(scope, receive, send)
        finally:
            self._http -= 1

    def _lifecycle_receive(self, receive):
        async def receive_with_drain():
            event = await receive()
            if event["type"] == "lifespan.shutdown":
                self.close()
                self._stopping = True
                # Keep the portal alive until an already started copy finishes.
                async with self._export_lock:
                    pass
            return event

        return receive_with_drain

    def _blocker(self):
        if self._stopping:
            raise DrainError("Portal shutdown started before export")
        if self._http:
            return "admitted HTTP"
        if self.student_web is not None:
            startup = self.student_web.started
            if startup is not None:
                if not startup.done():
                    return "account service starting"
                if startup.cancelled() or startup.exception() is not None or startup.result() is not self.portal:
                    raise DrainError("The active StudentWeb portal could not be confirmed")
            runtime = self.student_web.runtime
            if runtime is not None and runtime.done():
                raise DrainError("StudentWeb portal has already stopped")

        portal = self.portal
        backing = portal.backing
        volume_guard = getattr(backing, "_guard", None)
        if portal.auth_uncertain or portal.unsynced:
            return "unconfirmed account snapshot or history"
        if getattr(backing, "_uncertain", False):
            return "unconfirmed Volume commit"
        if volume_guard is not None and volume_guard.locked():
            return "Volume commit in progress"
        if (getattr(portal, "replay_tasks", None) or portal.saving_chat
                or portal.reader_writes or portal.waiting_chats or portal.lock.locked()
                or any(lock.locked() for lock in portal.history_locks.values())):
            return "portal mutation in progress"
        return None

    async def export(self, write_snapshot, timeout):
        """Close admission, check local and provider state, then call an async writer."""
        if not callable(write_snapshot) or not _positive_seconds(timeout):
            raise ValueError("Expected an async snapshot writer and a positive timeout")
        self.close()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        budget = asyncio.timeout_at(deadline)
        waiting_for = "an earlier export"
        try:
            async with budget:
                async with self._export_lock:
                    while True:
                        waiting_for = self._blocker()
                        if waiting_for is None:
                            waiting_for = "GPU queue or generation"
                            try:
                                observed_idle = await self.gpu_idle()
                            except Exception:
                                raise DrainError("GPU idle check failed") from None
                            if type(observed_idle) is not bool:
                                raise DrainError("GPU idle check must return an observed boolean")
                            if observed_idle:
                                waiting_for = self._blocker()
                                if waiting_for is None:
                                    waiting_for = "snapshot write"
                                    if loop.time() >= deadline:
                                        raise DrainError("Maintenance deadline expired before snapshot")
                                    result = await write_snapshot()
                                    if loop.time() >= deadline:
                                        raise DrainError("Maintenance deadline expired during snapshot")
                                    return result
                        await asyncio.sleep(self.poll_interval)
        except TimeoutError:
            if not budget.expired():
                raise
            raise DrainError(f"Maintenance deadline expired while waiting for {waiting_for}") from None
