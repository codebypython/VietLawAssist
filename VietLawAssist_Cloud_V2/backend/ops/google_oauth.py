"""Google OAuth 2.0 (+ PKCE S256) and ID Token claim verification helpers."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlencode

import httpx

OAUTH_STATE_COOKIE = "vietlaw_google_oauth_state"
GOOGLE_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
VALID_GOOGLE_ISSUERS = frozenset({"https://accounts.google.com", "accounts.google.com"})
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class GoogleOAuthError(Exception):
    """Structured error raised during Google OAuth flow or token verification."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _clean_env_value(raw: Optional[str]) -> str:
    val = (raw or "").strip()
    if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
        val = val[1:-1].strip()
    return val


@dataclass(frozen=True)
class GoogleOAuthConfig:
    client_id: str
    client_secret: str
    redirect_uri: str

    @classmethod
    def from_env(cls) -> "GoogleOAuthConfig":
        return cls(
            client_id=_clean_env_value(os.environ.get("GOOGLE_CLIENT_ID")),
            client_secret=_clean_env_value(os.environ.get("GOOGLE_CLIENT_SECRET")),
            redirect_uri=_clean_env_value(os.environ.get("GOOGLE_REDIRECT_URI")),
        )

    @property
    def client_id_format_valid(self) -> bool:
        cid = self.client_id
        if not cid or any(c.isspace() for c in cid) or '"' in cid or "'" in cid:
            return False
        low = cid.lower()
        if any(tok in low for tok in ("your_", "placeholder", "<", ">")):
            return False
        suffix = ".apps.googleusercontent.com"
        return low.endswith(suffix) and len(cid) > len(suffix)

    @property
    def redirect_uri_valid(self) -> bool:
        ruri = self.redirect_uri
        return (ruri.startswith("https://") or ruri.startswith("http://")) and "/api/v1/auth/google/callback" in ruri

    @property
    def is_configured(self) -> bool:
        return bool(self.client_id_format_valid and self.client_secret and self.redirect_uri_valid)

    def public_diagnostics(self) -> Dict[str, Any]:
        cid = self.client_id
        preview = ""
        if cid:
            preview = f"{cid[:8]}…{cid[-28:]}" if len(cid) > 40 else (f"{cid[:4]}…" if len(cid) > 6 else "***")
        issue_vi: Optional[str] = None
        if not cid:
            issue_vi = "Thiếu GOOGLE_CLIENT_ID trong Modal Secret."
        elif not self.client_id_format_valid:
            issue_vi = "GOOGLE_CLIENT_ID không đúng định dạng *.apps.googleusercontent.com."
        elif not self.client_secret:
            issue_vi = "Thiếu GOOGLE_CLIENT_SECRET trong Modal Secret."
        elif not self.redirect_uri_valid:
            issue_vi = "GOOGLE_REDIRECT_URI phải trỏ tới .../api/v1/auth/google/callback."
        return {
            "configured": self.is_configured,
            "client_id_format_valid": self.client_id_format_valid,
            "has_client_secret": bool(self.client_secret),
            "redirect_uri_valid": self.redirect_uri_valid,
            "client_id_preview": preview,
            "redirect_uri": self.redirect_uri,
            "issue_vi": issue_vi,
        }


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(val: str) -> bytes:
    if not val or not isinstance(val, str):
        raise ValueError("Empty base64url segment")
    pad = "=" * ((4 - len(val) % 4) % 4)
    return base64.urlsafe_b64decode(val + pad)


def generate_pkce_pair() -> Tuple[str, str]:
    """Generate a high-entropy PKCE code_verifier and S256 code_challenge."""
    code_verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    code_challenge = _b64url_encode(digest)
    return code_verifier, code_challenge


def sign_oauth_state(
    secret: bytes,
    *,
    state: str,
    nonce: str,
    code_verifier: str,
    ttl_sec: int = 600,
    now_ts: Optional[int] = None,
) -> str:
    """Sign state, nonce, and PKCE code_verifier into an HttpOnly cookie value."""
    if not secret:
        raise GoogleOAuthError("oauth_not_configured", "Thiếu khóa ký phiên OAuth.")
    now = int(now_ts) if now_ts is not None else int(time.time())
    payload = {
        "state": state,
        "nonce": nonce,
        "code_verifier": code_verifier,
        "exp": now + int(ttl_sec),
    }
    payload_b64 = _b64url_encode(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    )
    sig = hmac.new(secret, payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"v1.{payload_b64}.{sig}"


def verify_oauth_state(
    secret: bytes,
    cookie_val: Optional[str],
    *,
    expected_state: str,
    now_ts: Optional[int] = None,
) -> Dict[str, Any]:
    """Verify HMAC signature, expiry, and constant-time state match from OAuth cookie."""
    if not secret:
        raise GoogleOAuthError("oauth_not_configured", "Thiếu khóa ký phiên OAuth.")
    if not cookie_val or not expected_state:
        raise GoogleOAuthError("oauth_state_invalid", "Phiên xác thực Google không hợp lệ hoặc đã thiếu cookie.")
    parts = cookie_val.split(".")
    if len(parts) != 3 or parts[0] != "v1":
        raise GoogleOAuthError("oauth_state_invalid", "Cookie trạng thái Google OAuth không hợp lệ.")
    _, payload_b64, sig = parts
    expected_sig = hmac.new(secret, payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        raise GoogleOAuthError("oauth_state_invalid", "Chữ ký trạng thái Google OAuth không hợp lệ.")
    try:
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception as exc:
        raise GoogleOAuthError("oauth_state_invalid", "Dữ liệu trạng thái Google OAuth bị hỏng.") from exc
    if not isinstance(payload, dict):
        raise GoogleOAuthError("oauth_state_invalid", "Dữ liệu trạng thái Google OAuth không hợp lệ.")

    now = int(now_ts) if now_ts is not None else int(time.time())
    try:
        exp = int(payload.get("exp", 0))
    except Exception as exc:
        raise GoogleOAuthError("oauth_state_invalid", "Thời hạn trạng thái Google OAuth không hợp lệ.") from exc
    if exp < now:
        raise GoogleOAuthError("oauth_state_expired", "Phiên đăng nhập Google đã hết hạn. Vui lòng thử lại.")

    stored_state = str(payload.get("state") or "")
    if not stored_state or not hmac.compare_digest(stored_state, str(expected_state)):
        raise GoogleOAuthError("oauth_state_mismatch", "Mã trạng thái Google OAuth không khớp.")

    nonce = str(payload.get("nonce") or "").strip()
    code_verifier = str(payload.get("code_verifier") or "").strip()
    if not nonce or not code_verifier:
        raise GoogleOAuthError("oauth_state_invalid", "Thiếu nonce hoặc PKCE verifier trong phiên OAuth.")
    return payload


def build_google_authorize_url(
    config: GoogleOAuthConfig,
    *,
    state: str,
    nonce: str,
    code_challenge: str,
) -> str:
    """Build the Google OAuth 2.0 Authorization Code + PKCE URL."""
    query = urlencode(
        {
            "client_id": config.client_id,
            "redirect_uri": config.redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
    )
    return f"{GOOGLE_AUTHORIZE_URL}?{query}"


def decode_and_verify_id_token_claims(
    id_token: str,
    *,
    expected_client_id: str,
    expected_nonce: str,
    now_ts: Optional[int] = None,
) -> Dict[str, Any]:
    """Decode and strictly verify Google OIDC ID Token claims (iss, aud/azp, exp, nonce, email_verified, sub, email)."""
    if not id_token or not isinstance(id_token, str):
        raise GoogleOAuthError("invalid_id_token", "Thiếu mã định danh ID Token từ Google.")
    parts = id_token.split(".")
    if len(parts) != 3 or not all(parts):
        raise GoogleOAuthError("invalid_id_token", "Định dạng ID Token từ Google không hợp lệ.")
    try:
        claims = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    except Exception as exc:
        raise GoogleOAuthError("invalid_id_token", "Không thể giải mã nội dung ID Token từ Google.") from exc
    if not isinstance(claims, dict):
        raise GoogleOAuthError("invalid_id_token", "Nội dung ID Token từ Google không hợp lệ.")

    if claims.get("iss") not in VALID_GOOGLE_ISSUERS:
        raise GoogleOAuthError("invalid_id_token", "Nguồn phát hành ID Token (iss) không hợp lệ.")

    aud = claims.get("aud")
    azp = claims.get("azp")
    if isinstance(aud, str):
        if aud != expected_client_id:
            raise GoogleOAuthError("invalid_id_token", "ID Token không dành cho ứng dụng này (aud).")
    elif isinstance(aud, list):
        if expected_client_id not in aud:
            raise GoogleOAuthError("invalid_id_token", "ID Token không chứa Client ID hợp lệ trong aud.")
        if len(aud) > 1 and azp != expected_client_id:
            raise GoogleOAuthError("invalid_id_token", "azp của ID Token không khớp Client ID.")
    else:
        raise GoogleOAuthError("invalid_id_token", "Trường aud của ID Token không hợp lệ.")

    if azp is not None and azp != expected_client_id:
        raise GoogleOAuthError("invalid_id_token", "Trường azp của ID Token không khớp Client ID.")

    now = int(now_ts) if now_ts is not None else int(time.time())
    raw_exp = claims.get("exp")
    if isinstance(raw_exp, bool) or not isinstance(raw_exp, (int, float)):
        raise GoogleOAuthError("invalid_id_token", "ID Token thiếu thời gian hết hạn (exp).")
    if int(raw_exp) <= now:
        raise GoogleOAuthError("invalid_id_token", "ID Token từ Google đã hết hạn.")

    token_nonce = claims.get("nonce")
    if not isinstance(token_nonce, str) or not expected_nonce or not hmac.compare_digest(token_nonce, expected_nonce):
        raise GoogleOAuthError("invalid_nonce", "Mã nonce của Google ID Token không khớp.")

    if claims.get("email_verified") is not True:
        raise GoogleOAuthError("email_not_verified", "Email Google của bạn chưa được xác minh.")

    raw_sub = claims.get("sub")
    if not isinstance(raw_sub, str):
        raise GoogleOAuthError("invalid_id_token", "ID Token thiếu định danh người dùng (sub).")
    sub = raw_sub.strip()
    if not sub or len(sub) > 128:
        raise GoogleOAuthError("invalid_id_token", "Định danh Google (sub) không hợp lệ.")

    raw_email = claims.get("email")
    if not isinstance(raw_email, str):
        raise GoogleOAuthError("invalid_email", "ID Token thiếu địa chỉ email.")
    email = raw_email.strip().lower()
    if not email or len(email) > 254 or not _EMAIL_RE.match(email):
        raise GoogleOAuthError("invalid_email", "Địa chỉ email từ Google không hợp lệ.")

    return {
        "sub": sub,
        "email": email,
        "name": str(claims.get("name") or "").strip()[:120],
        "picture": str(claims.get("picture") or "").strip()[:512],
        "claims": claims,
    }


async def exchange_code_for_google_identity(
    config: GoogleOAuthConfig,
    *,
    code: str,
    code_verifier: str,
    expected_nonce: str,
    now_ts: Optional[int] = None,
) -> Dict[str, Any]:
    """Exchange Google authorization code + PKCE verifier for verified Google identity claims."""
    if not config.is_configured:
        raise GoogleOAuthError("oauth_not_configured", "Google OAuth chưa được cấu hình trên máy chủ.")
    if not code or not code.strip():
        raise GoogleOAuthError("google_exchange_failed", "Thiếu mã xác thực (code) từ Google.")

    form = {
        "code": code.strip(),
        "client_id": config.client_id,
        "client_secret": config.client_secret,
        "redirect_uri": config.redirect_uri,
        "grant_type": "authorization_code",
        "code_verifier": code_verifier,
    }
    try:
        async with httpx.AsyncClient(timeout=15.0, verify=True) as client:
            resp = await client.post(GOOGLE_TOKEN_URL, data=form)
    except httpx.HTTPError as exc:
        raise GoogleOAuthError("google_exchange_failed", "Không thể kết nối máy chủ Google OAuth.") from exc

    if resp.status_code != 200:
        raise GoogleOAuthError("google_exchange_failed", f"Google từ chối đổi mã xác thực (HTTP {resp.status_code}).")
    try:
        data = resp.json()
    except Exception as exc:
        raise GoogleOAuthError("google_exchange_failed", "Phản hồi từ Google OAuth không hợp lệ.") from exc
    if not isinstance(data, dict) or not data.get("id_token"):
        raise GoogleOAuthError("google_exchange_failed", "Google không trả về ID Token hợp lệ.")

    return decode_and_verify_id_token_claims(
        str(data["id_token"]),
        expected_client_id=config.client_id,
        expected_nonce=expected_nonce,
        now_ts=now_ts,
    )
