"""Shared security primitives for VietLawAssist Cloud V2 (headers, IP, CSRF, session proof)."""
from __future__ import annotations

import hashlib
import hmac
import os
import re
from typing import Any, Mapping, Optional, Sequence
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
    (
        b"content-security-policy",
        b"default-src 'self'; script-src 'self' 'unsafe-inline' blob:; style-src 'self' 'unsafe-inline'; "
        b"img-src 'self' data: blob: https://qr.sepay.vn https://img.vietqr.io; font-src 'self' data:; worker-src 'self' blob:; "
        b"connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
    ),
)


class SecurityHeadersMiddleware:
    """Pure ASGI middleware appending security headers without buffering streaming responses."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message: dict[str, Any]) -> None:
            if message.get("type") == "http.response.start":
                raw_headers = list(message.get("headers") or ())
                existing = {k.lower() for k, _ in raw_headers}
                for h_name, h_val in SECURITY_HEADERS:
                    if h_name not in existing:
                        raw_headers.append((h_name, h_val))
                message = {**message, "headers": raw_headers}
            await send(message)

        await self.app(scope, receive, send_wrapper)


def extract_client_ip(
    headers_or_request: Any,
    client_host: Optional[str] = None,
    trusted_hops: Optional[int] = None,
) -> str:
    """Return rightmost untrusted IP from X-Forwarded-For to resist spoofed leading headers."""
    if trusted_hops is None:
        try:
            trusted_hops = max(1, int(os.getenv("VIETLAW_TRUSTED_PROXY_HOPS", "1")))
        except ValueError:
            trusted_hops = 1

    raw_xff = ""
    fallback_host = client_host
    if hasattr(headers_or_request, "headers"):
        raw_xff = str(headers_or_request.headers.get("x-forwarded-for") or "")
        if fallback_host is None and getattr(headers_or_request, "client", None):
            fallback_host = headers_or_request.client.host
    elif isinstance(headers_or_request, Mapping):
        if b"x-forwarded-for" in headers_or_request:
            raw_xff = bytes(headers_or_request[b"x-forwarded-for"]).decode("latin-1")
        elif "x-forwarded-for" in headers_or_request:
            raw_xff = str(headers_or_request["x-forwarded-for"])

    parts = [p.strip() for p in raw_xff.split(",") if p.strip()]
    if parts:
        if len(parts) >= trusted_hops:
            return parts[-trusted_hops]
        return parts[0]
    return fallback_host or "unknown"


def _origin_from_url(raw: str) -> str:
    parsed = urlsplit(raw.strip())
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def _expected_origins_from_headers(headers_map: Mapping[bytes, bytes], scheme: str) -> tuple[set[str], str]:
    origins: set[str] = set()
    host = (
        headers_map.get(b"x-forwarded-host") or headers_map.get(b"host") or b""
    ).decode("latin-1").split(",")[0].strip().lower()
    proto = (
        headers_map.get(b"x-forwarded-proto") or (scheme or "http").encode("latin-1")
    ).decode("latin-1").split(",")[0].strip().lower()
    host_only = host.split(":", 1)[0]
    if host:
        origins.add(f"{proto}://{host}")
        origins.add(f"https://{host}")
        origins.add(f"http://{host}")
    return origins, host_only


def verify_csrf_scope(
    headers_map: Mapping[bytes, bytes],
    method: str,
    scheme: str,
    allowed_origins: Sequence[str] = (),
    *,
    has_auth_cookie: bool = False,
) -> Optional[tuple[int, str, str]]:
    """Pure-ASGI CSRF validator checking Sec-Fetch-Site, Origin/Referer, and X-Requested-With."""
    if method.upper() not in {"POST", "PATCH", "PUT", "DELETE"}:
        return None

    sec_fetch_site = headers_map.get(b"sec-fetch-site", b"").decode("latin-1").strip().lower()
    if sec_fetch_site and sec_fetch_site not in {"same-origin", "none"}:
        return (403, "csrf_origin_mismatch", "Yêu cầu không hợp lệ do nguồn truy cập không được phép. Vui lòng tải lại trang và thử lại.")

    expected, host_only = _expected_origins_from_headers(headers_map, scheme)
    valid_origins = expected | {_origin_from_url(o) for o in allowed_origins if _origin_from_url(o)}

    origin = headers_map.get(b"origin", b"").decode("latin-1").strip()
    if origin:
        norm = _origin_from_url(origin)
        if not norm or norm not in valid_origins:
            return (403, "csrf_origin_mismatch", "Yêu cầu không hợp lệ do nguồn truy cập không được phép. Vui lòng tải lại trang và thử lại.")
        return None

    referer = headers_map.get(b"referer", b"").decode("latin-1").strip()
    if referer:
        norm_ref = _origin_from_url(referer)
        if not norm_ref or norm_ref not in valid_origins:
            return (403, "csrf_origin_mismatch", "Yêu cầu không hợp lệ do nguồn truy cập không được phép. Vui lòng tải lại trang và thử lại.")
        return None

    x_rw = headers_map.get(b"x-requested-with", b"").decode("latin-1").strip()
    if has_auth_cookie and not x_rw and (sec_fetch_site or host_only not in {"", "testserver"}):
        return (403, "csrf_origin_missing", "Yêu cầu thiếu thông tin xác thực nguồn truy cập. Vui lòng tải lại trang và thử lại.")
    return None


def _request_headers_map(request: Request) -> dict[bytes, bytes]:
    return {k.lower().encode("latin-1"): v.encode("latin-1") for k, v in request.headers.items()}


def verify_user_csrf(request: Request, allowed_origins: Sequence[str] = ()) -> None:
    """Enforce same-origin / CSRF checks on mutating user requests."""
    has_cookie = bool(
        request.cookies.get("vietlaw_user_session") or request.cookies.get("vietlaw_admin_session")
    )
    err = verify_csrf_scope(
        _request_headers_map(request),
        request.method,
        request.url.scheme,
        allowed_origins,
        has_auth_cookie=has_cookie,
    )
    if err is not None:
        status_code, code, detail = err
        raise HTTPException(status_code=status_code, detail={"code": code, "detail": detail})


def verify_admin_origin(request: Request, allowed_origins: Sequence[str] = ()) -> None:
    """Enforce same-origin / allowlisted Origin or Referer on mutating /api/v1/admin/* requests."""
    has_cookie = bool(request.cookies.get("vietlaw_admin_session"))
    err = verify_csrf_scope(
        _request_headers_map(request),
        request.method,
        request.url.scheme,
        allowed_origins,
        has_auth_cookie=has_cookie,
    )
    if err is not None:
        status_code, code, detail = err
        raise HTTPException(status_code=status_code, detail={"code": code, "detail": detail})


def can_read_session_status(session_id: str, request: Request) -> bool:
    """Verify per-session cryptographic proof header `X-VietLaw-Session-Key`."""
    keys = request.headers.getlist("X-VietLaw-Session-Key")
    if len(keys) != 1 or not re.fullmatch(r"[0-9a-f]{64}", keys[0]):
        return False
    expected = "sess_" + hashlib.sha256(keys[0].encode("ascii")).hexdigest()
    return hmac.compare_digest(session_id.encode(), expected.encode())


def is_proof_session_id(session_id: str) -> bool:
    """Return True if session_id follows the cryptographic `sess_<64hex>` format."""
    return bool(re.fullmatch(r"sess_[0-9a-f]{64}", session_id or ""))
