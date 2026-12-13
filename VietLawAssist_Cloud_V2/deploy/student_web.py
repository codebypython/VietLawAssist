"""Fast public landing page, with single, lazy startup of the student portal."""
from __future__ import annotations

import asyncio
from functools import lru_cache
import gzip
import re
import time
from urllib.parse import urlsplit

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import HTMLResponse, Response

from .pilot_gateway import HEADERS


_CACHEABLE = re.compile(r"/assets/[\w.-]+-[A-Za-z0-9_-]{8,}\.(?:js|css|woff2?|svg|webp|png)")


_SCRIPT_TYPES = {"text/css", "text/javascript", "application/javascript"}
_QUALITY = re.compile(r"q\s*=\s*(0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?)")


def _accepts_gzip(headers):
    """Explicit gzip preferences override the wildcard, including q=0."""
    weights = {}
    for line in headers.getlist("accept-encoding"):
        for item in line.lower().split(","):
            coding, sep, params = item.strip().partition(";")
            coding = coding.strip()
            if coding not in ("gzip", "identity", "*"):
                continue
            match = _QUALITY.fullmatch(params.strip())
            weight = float(match[1]) if match else (0 if sep else 1)
            weights[coding] = min(weights.get(coding, 1), weight)
    weight = weights.get("gzip", weights.get("*", 0))
    return weight > 0 and weight >= weights.get("identity", 0)


@lru_cache(maxsize=10)
def _compress(data):
    # Cache only immutable build bytes. The gateway authorizes every request.
    return gzip.compress(data, compresslevel=6, mtime=0)


def _asset_sender(req, send):
    """Buffer only bounded, successful static responses, never an API stream."""
    start = None
    chunks = []

    async def output(event):
        nonlocal start
        if event["type"] == "http.response.start":
            headers = MutableHeaders(scope=event)
            mime = headers.get("content-type", "").split(";")[0].lower()
            if event["status"] == 304:
                headers.add_vary_header("Accept-Encoding")
            if (event["status"] == 200 and mime in _SCRIPT_TYPES and "set-cookie" not in headers
                    and "content-range" not in headers and "content-encoding" not in headers):
                headers.add_vary_header("Accept-Encoding")
                length = headers.get("content-length", "")
                if (length.isdigit() and 512 <= int(length) <= 2_000_000
                        and "range" not in req.headers and _accepts_gzip(req.headers)):
                    start = event
                    return
        elif start is not None and event["type"] == "http.response.body":
            chunks.append(event.get("body", b""))
            if event.get("more_body"):
                return
            headers = MutableHeaders(scope=start)
            headers["content-encoding"] = "gzip"
            if "accept-ranges" in headers:
                del headers["accept-ranges"]
            if headers.get("etag", "").startswith('"'):
                headers["etag"] = "W/" + headers["etag"]
            if req.method == "HEAD":
                del headers["content-length"]
                data = b""
            else:
                data = await asyncio.to_thread(_compress, b"".join(chunks))
                headers["content-length"] = str(len(data))
            await send(start)
            return await send({"type": "http.response.body", "body": data})
        await send(event)

    return output


def _import_portal():
    # No account lookup, lifespan, database access or worker construction.
    from importlib import import_module
    import_module(".dashboard", __package__)


def _public_html(req, response):
    """Compress fixed, non-reflecting pages only. Keep all HTML out of caches."""
    response.headers["vary"] = "Cookie, Accept-Encoding"
    if (len(response.body) >= 512 and "range" not in req.headers
            and "cookie" not in req.headers and "authorization" not in req.headers
            and _accepts_gzip(req.headers)):
        response.body = _compress(response.body)
        response.headers["content-encoding"] = "gzip"
        response.headers["content-length"] = str(len(response.body))
    return response


class StudentWeb:
    """Only the bundled, cookie-independent HTML can bypass account resolution."""

    def __init__(self, origin, homepage, factory, *, guest_login=False,
                 account_security=False, account_root=None):
        # Opt in only for the always-available campus Dict deployment. Timed
        # pilots, maintenance and Volume have different admission/retention rules.
        self.guest_login = guest_login
        self.account_security = False
        self.entry_options = {}
        if account_security:
            from .pilot_accounts import AccountStore
            from . import account_pages
            if hasattr(AccountStore, "reset_student_password") and hasattr(account_pages, "entry_assets"):
                self.account_security = True
                self.entry_options = dict(account_security=True, assets=account_pages.entry_assets(account_root))
        self.importing = None
        self.host = urlsplit(origin).netloc
        self.factory = factory
        self.homepage = homepage
        self.started = None
        self.runtime = None
        self.inbox = None
        self.headers = {
            **HEADERS, "x-robots-tag": "noindex, nofollow", "vary": "Cookie",
            "content-security-policy": "default-src 'none'; style-src 'unsafe-inline'; "
                                       "img-src data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        }

    async def _wait_for_import(self):
        if self.importing is not None:
            # A speculative import can fail. The real factory retries on demand.
            await asyncio.gather(self.importing, return_exceptions=True)

    async def _start(self):
        await self._wait_for_import()
        app = self.factory()
        # The store may fail before reading startup. Never let an unread
        # message from that attempt reach the next portal's lifespan.
        inbox = asyncio.Queue()
        ready = asyncio.Event()

        async def report(message):
            if message["type"] == "lifespan.startup.complete":
                ready.set()
            elif message["type"].endswith(".failed"):
                raise RuntimeError("Could not initialize account service")

        async def run():
            try:
                await app({"type": "lifespan", "asgi": {"version": "3.0"}, "state": {}},
                          inbox.get, report)
            finally:
                ready.set()

        inbox.put_nowait({"type": "lifespan.startup"})
        self.inbox = inbox
        self.runtime = asyncio.create_task(run())
        await ready.wait()
        if self.runtime.done():
            self.runtime.result()
            raise RuntimeError("Account service ended during startup")
        return app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            await receive()
            await send({"type": "lifespan.startup.complete"})
            await receive()
            await self._wait_for_import()
            if self.started is not None:
                await asyncio.gather(self.started, return_exceptions=True)
            if self.runtime is not None:
                if not self.runtime.done():
                    self.inbox.put_nowait({"type": "lifespan.shutdown"})
                await asyncio.gather(self.runtime, return_exceptions=True)
            return await send({"type": "lifespan.shutdown.complete"})
        if scope["type"] != "http":
            return await send({"type": "websocket.close", "code": 1008})
        req = Request(scope)
        if req.headers.getlist("host") != [self.host]:
            return await Response(status_code=403, headers=HEADERS)(scope, receive, send)
        path = scope["path"]
        home = path == "/" and req.method in ("GET", "HEAD")
        if home and not req.cookies.get("__Host-vietlaw-user"):
            page = _public_html(req, HTMLResponse(self.homepage, headers=self.headers))
            return await page(scope, receive, send)

        if (self.guest_login and path == "/login" and req.method in ("GET", "HEAD")
                and self.started is None and "cookie" not in req.headers
                and "authorization" not in req.headers):
            # Registration needs the real count. Login has no user-specific
            # state until the form is submitted. Keep its form-action 'self'.
            from .account_pages import entry
            form = entry(**self.entry_options)
            form.headers.update(HEADERS)
            form.headers["x-robots-tag"] = "noindex, nofollow"
            await _public_html(req, form)(scope, receive, send)
            if req.method == "GET" and self.importing is None and self.started is None:
                self.importing = asyncio.get_running_loop().run_in_executor(None, _import_portal)
            return

        if self.started is None:
            self.started = asyncio.create_task(self._start())
        started = self.started
        try:
            portal = await asyncio.shield(started)
            if self.runtime.done():
                raise RuntimeError("Account service stopped")
        except Exception:
            # Other waiters may still be unwinding a previous failed attempt.
            if self.started is started and (self.runtime is None or self.runtime.done()):
                self.started = None
            return await Response("Tạm thời chưa mở được phiên. Vui lòng thử lại.",
                                  status_code=503, headers={**HEADERS, "retry-after": "3"})(scope, receive, send)

        async def output(event):
            if event["type"] == "http.response.start" and event["status"] == 200:
                h = MutableHeaders(scope=event)
                if home:
                    h.update(self.headers)
                elif req.method in ("GET", "HEAD") and _CACHEABLE.fullmatch(path) and "set-cookie" not in h:
                    h["cache-control"] = "private, max-age=31536000, immutable"
            await send(event)

        if home:
            # A stale cookie must not turn a landing-page visit into a login redirect.
            user = portal.store.resolve(req.cookies.get("__Host-vietlaw-user", ""), int(time.time()))
            if not user and not portal.auth_uncertain:
                return await HTMLResponse(self.homepage, headers=self.headers)(scope, receive, send)
        if req.method in ("GET", "HEAD") and _CACHEABLE.fullmatch(path) and path.endswith((".js", ".css")):
            # A FileResponse must send ordinary body chunks for gzip negotiation.
            extensions = dict(scope.get("extensions", {}))
            extensions.pop("http.response.pathsend", None)
            scope = dict(scope, extensions=extensions)
            return await portal(scope, receive, _asset_sender(req, output))
        return await portal(scope, receive, output)
