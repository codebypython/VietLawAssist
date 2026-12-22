"""Optional, in-process guest gate around the restricted four-store pilot.

Mount on a dedicated HTTPS origin with one ASGI worker. Only the host operator
can call invite(), revoke() and close(). Tokens expire with the event. The
inner ASGI dispatcher must isolate guest stores and allowlist public routes.
"""
from __future__ import annotations

import hashlib
import re
import secrets
import time
from collections import deque
from urllib.parse import parse_qs, urlsplit

from starlette.datastructures import MutableHeaders
from starlette.requests import ClientDisconnect, Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

COOKIE = "__Host-vietlaw-pilot"
MAX_BODY = 128 * 1024
HEADERS = {
    "cache-control": "no-store",
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "same-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
}
CLEAR = '"cache", "storage"'
PAGES = {"/", "/corpus", "/curriculum", "/verifiers"}
PAGE = """<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>VietLaw · Dùng thử</title>
<style>
body{font:1rem/1.6 system-ui;color:#13332e;background:#f3f7f6;margin:0}
main{margin:8vh auto;padding:1.6rem;max-width:28rem;background:white;border-top:4px solid #18735d}
h1{font-size:1.65rem;margin:.5rem 0}p{margin:.6rem 0 1rem}
input,button,a{box-sizing:border-box;width:100%;padding:.75rem;border-radius:.5rem;font:inherit}
input{border:1px solid #748882}button,a{display:block;text-align:center;border:0;margin:.7rem 0;
background:#125847;color:white;font-weight:600;cursor:pointer;text-decoration:none}
.exit{color:#125847;background:#e6f1ee}
</style>
<main><strong>VietLaw Cloud V2</strong><h1>Buổi dùng thử</h1>
<p>Tra cứu BLDS 2015 và giải một số dạng bài theo quy tắc. Giáo trình, mô hình sinh và gửi phản hồi đều tắt trong buổi thử.
Hãy đối chiếu căn cứ trước khi dùng lời giải.</p>
<p>Chỉ nhập tình huống giả định. Dùng hồ sơ trình duyệt riêng.
Lịch sử có thể lưu trên thiết bị. Máy chủ giữ bài trong buổi thử, tối đa hai giờ.</p>
"""
FORM = """<form action="/pilot/login" method="post" autocomplete="off">
<label>Mã mời dùng một lần<input type="password" name="code" required maxlength="80"
autocomplete="off" spellcheck="false"></label><button>Vào buổi thử</button></form>"""
ACCOUNT = """<p>Giữ trang này để đăng xuất. Đóng các thẻ làm bài trước khi kết thúc.</p>
<a href="/" target="_blank" rel="noopener">Mở VietLaw</a>
<form action="/pilot/logout" method="post"><button class="exit">Đăng xuất</button></form>"""


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def _page(active=False, status=200, notice=""):
    res = HTMLResponse(PAGE + notice + (ACCOUNT if active else FORM) + "</main></html>", status)
    res.headers["content-security-policy"] = (
        "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'"
    )
    return res


def _reset():
    res = RedirectResponse("/pilot", 303)
    res.headers["clear-site-data"] = CLEAR
    res.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict")
    return res


class PilotGate:
    page = staticmethod(_page)

    def __init__(self, app: ASGIApp, origin: str, *, lifetime=7200, clock=time.monotonic):
        parts = urlsplit(origin)
        if (parts.scheme != "https" or not parts.hostname or parts.username is not None
                or origin != "https://" + parts.netloc or not 0 < lifetime <= 7200):
            raise ValueError("Expected a dedicated HTTPS origin and a maximum two-hour event")
        self.app, self.origin, self.host = app, origin, parts.netloc
        self.clock, self.end = clock, clock() + lifetime
        self.pending: dict[bytes, str] = {}
        self.active: dict[bytes, str] = {}
        self.failed: deque[float] = deque()

    def revoke(self, guest: str) -> None:
        for store in (self.pending, self.active):
            for key, name in list(store.items()):
                if name == guest:
                    del store[key]

    def invite(self, guest: str) -> str:
        """Rotate a code for the same participant. Never recycle a store between people."""
        if not re.fullmatch("pilot[1-4]", guest):
            raise ValueError("Unknown guest")
        if self.clock() >= self.end:
            raise RuntimeError("Event ended")
        self.revoke(guest)
        code = secrets.token_urlsafe(24)
        self.pending[_digest(code)] = guest
        return code

    def close(self) -> None:
        self.end = self.clock()
        self.pending.clear()
        self.active.clear()

    def _login(self, req: Request, body: bytes, guest: str | None):
        if guest:
            return self.page(True, 409)
        now = self.clock()
        while self.failed and now - self.failed[0] >= 60:
            self.failed.popleft()
        if len(self.failed) >= 12:
            res = _page(False, 429, "<p>Hãy thử lại sau một phút.</p>")
            res.headers["retry-after"] = "60"
            return res
        code = ""
        if req.headers.get("content-type", "").split(";")[0] == "application/x-www-form-urlencoded":
            try:
                fields = parse_qs(body.decode("ascii"), max_num_fields=1, strict_parsing=True)
                code = fields.get("code", [""])[0].strip()
            except ValueError:
                pass
        guest = self.pending.pop(_digest(code), None)
        if not guest or now >= self.end:
            self.failed.append(now)
            return self.page(False, 401, "<p>Mã mời không hợp lệ hoặc đã hết hạn.</p>")
        value = secrets.token_urlsafe(32)
        self.active[_digest(value)] = guest
        res = RedirectResponse("/pilot", 303)
        res.headers["clear-site-data"] = CLEAR
        res.set_cookie(COOKIE, value, max_age=max(1, int(self.end - now)), secure=True,
                       httponly=True, samesite="strict")
        return res

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            try:
                return await self.app(scope, receive, send)
            finally:
                self.close()
        if scope["type"] != "http":
            return await send({"type": "websocket.close", "code": 1008})

        async def output(message: Message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(HEADERS)
            await send(message)

        async def finish(res):
            await res(scope, receive, output)

        def reject(code):
            return JSONResponse({"detail": "Yêu cầu chưa được cấp quyền."}, code)

        req = Request(scope, receive)
        method, path = req.method, scope["path"]
        if req.headers.getlist("host") != [self.host] or (
            req.headers.get("sec-fetch-site") == "cross-site" and path not in ("/", "/pilot")
        ):
            return await finish(reject(403))
        if method not in {"GET", "HEAD", "POST", "DELETE"}:
            return await finish(reject(405))
        if method in {"POST", "DELETE"} and req.headers.getlist("origin") != [self.origin]:
            return await finish(reject(403))

        body = bytearray()
        if method in {"POST", "DELETE"}:
            limit = 512 if path.startswith("/pilot/") else MAX_BODY
            try:
                async for chunk in req.stream():
                    if len(body) + len(chunk) > limit:
                        return await finish(reject(413))
                    body.extend(chunk)
            except ClientDisconnect:
                return

        if self.clock() >= self.end:
            self.close()
        token = req.cookies.get(COOKIE, "")
        digest = _digest(token)
        guest = self.active.get(digest)
        if path == "/pilot" and method == "GET":
            if token and not guest:
                return await finish(_reset())
            return await finish(self.page(bool(guest)))
        if path == "/pilot/login" and method == "POST":
            return await finish(self._login(req, bytes(body), guest))
        if path == "/pilot/logout" and method == "POST":
            self.active.pop(digest, None)
            return await finish(_reset())
        if path.startswith("/pilot"):
            return await finish(reject(404))
        if not guest:
            if method == "GET" and path in PAGES:
                return await finish(_reset() if token else RedirectResponse("/pilot", 303))
            return await finish(reject(401))

        if path == "/api/v1/feedback":
            return await finish(JSONResponse({"detail": "Đã tắt phản hồi trong buổi thử."}, 403))

        # Do not pass browser credentials or a caller-provided identity to the backend.
        blocked = {b"authorization", b"cookie", b"x-vietlaw-pilot-login"}
        headers = [(k, v) for k, v in scope["headers"] if k.lower() not in blocked]
        headers.append((b"x-vietlaw-pilot-login", guest.encode()))
        consumed = False

        async def replay():
            nonlocal consumed
            if not consumed:
                consumed = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        streaming = ended = False

        async def guarded(message):
            nonlocal streaming, ended
            if ended:
                return
            if message["type"] == "http.response.start":
                streaming = MutableHeaders(scope=message).get("content-type", "").startswith(
                    "text/event-stream"
                )
            if message["type"] == "http.response.body" and streaming and (
                self.active.get(digest) != guest or self.clock() >= self.end
            ):
                # The browser must treat the interrupted stream as incomplete.
                ended = True
                return await output({"type": "http.response.body", "body": b"", "more_body": False})
            await output(message)

        await self.app(dict(scope, headers=headers),
                       replay if method in {"POST", "DELETE"} else receive, guarded)
