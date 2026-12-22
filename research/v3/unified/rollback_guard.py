"""Block replay-aware chat requests before a v18 fallback can admit them."""

from __future__ import annotations

import json

from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from VietLawAssist_Cloud_V2.deploy.pilot_gateway import HEADERS, MAX_BODY


_CHAT_ROUTES = ("/api/v1/chat", "/api/v1/chat/")
_V3_FIELDS = {"request_id", "as_of"}
_SESSION_COOKIE = "__Host-vietlaw-user"


class RollbackGuard:
    """Wrap StudentWeb for the HTTPS fallback on the existing portal origin."""

    def __init__(self, app):
        self.app = app
        self.host = app.host
        self.origin = "https://" + app.host

    @staticmethod
    def _stale_tab():
        return JSONResponse(
            {
                "code": "request_interrupted",
                "detail": "Phiên bản web đã thay đổi. Hãy tải lại trang và kiểm tra lịch sử trước khi gửi lại.",
            },
            status_code=409,
            headers=HEADERS,
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if (scope["type"] != "http" or scope["method"] != "POST"
                or scope["path"] not in _CHAT_ROUTES):
            return await self.app(scope, receive, send)

        request = Request(scope, receive)
        # Leave admission to StudentWeb and Portal. Preserve their normal
        # rejections when the basic origin and session requirements are absent.
        if (request.headers.getlist("host") != [self.host]
                or request.headers.getlist("origin") != [self.origin]
                or not request.cookies.get(_SESSION_COOKIE)):
            return await self.app(scope, receive, send)

        if len(scope["query_string"]) > MAX_BODY:
            return await JSONResponse(
                {"detail": "Đường dẫn yêu cầu quá dài."}, status_code=414, headers=HEADERS,
            )(scope, receive, send)
        if _V3_FIELDS.intersection(request.query_params):
            return await self._stale_tab()(scope, receive, send)

        body = bytearray()
        try:
            async for chunk in request.stream():
                if len(body) + len(chunk) > MAX_BODY:
                    return await JSONResponse(
                        {"detail": "Không thể phục vụ yêu cầu này."}, status_code=413, headers=HEADERS,
                    )(scope, receive, send)
                body.extend(chunk)
        except ClientDisconnect:
            return

        try:
            payload = json.loads(body)
        except (ValueError, RecursionError):
            # The old application still owns validation of the chat payload.
            payload = None
        if isinstance(payload, dict) and _V3_FIELDS.intersection(payload):
            return await self._stale_tab()(scope, receive, send)

        # Pass through the original bytes once. Forward later receives to the
        # transport so the legacy SSE handler still observes disconnection.
        forwarded = False

        async def replay():
            nonlocal forwarded
            if not forwarded:
                forwarded = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        return await self.app(scope, replay, send)
