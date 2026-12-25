"""Password hashing, HMAC token signing, and persistent admin brute-force protection."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from datetime import datetime
from typing import Any, Callable, List, Optional, Tuple

from .models import VN_TZ, OpsError

ADMIN_BRUTE_WINDOW_SEC = 900.0
ADMIN_BRUTE_MAX_ATTEMPTS = 5


def vn_today_str(now: Optional[float] = None) -> str:
    dt = datetime.fromtimestamp(now if now is not None else time.time(), tz=VN_TZ)
    return dt.strftime("%Y-%m-%d")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
    return f"pbkdf2_sha256$120000${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters_s, salt_hex, dk_hex = stored.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iters = int(iters_s)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iters)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def sign_token(secret: bytes, role: str, subject: str, ttl_sec: int = 86400 * 7) -> str:
    exp = int(time.time()) + ttl_sec
    payload = f"{role}|{subject}|{exp}".encode("utf-8")
    sig = hmac.new(secret, payload, hashlib.sha256).hexdigest()
    return f"{role}|{subject}|{exp}|{sig}"


def verify_token(secret: bytes, token: Optional[str], expected_role: Optional[str] = None) -> Optional[Tuple[str, str]]:
    if not token or not secret:
        return None
    try:
        role, subject, exp_s, sig = token.split("|", 3)
        if expected_role and role != expected_role:
            return None
        if int(exp_s) < int(time.time()):
            return None
        payload = f"{role}|{subject}|{exp_s}".encode("utf-8")
        expected_sig = hmac.new(secret, payload, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return None
        return role, subject
    except Exception:
        return None


def verify_admin_password_persistent(
    *,
    secret: bytes,
    password: str,
    ip: str,
    read_fails: Callable[[str], List[float]],
    write_fails: Callable[[str, List[float]], None],
) -> None:
    """Verify admin password with lockout state persisted in stats store across restarts."""
    now = time.time()
    key = f"admin_fails:{ip or 'unknown'}"
    attempts = [float(ts) for ts in read_fails(key) if (now - float(ts)) <= ADMIN_BRUTE_WINDOW_SEC]
    if len(attempts) >= ADMIN_BRUTE_MAX_ATTEMPTS:
        write_fails(key, attempts)
        raise OpsError(
            429,
            "admin_login_locked",
            "Quá nhiều lần nhập sai mật khẩu quản trị. Vui lòng thử lại sau 15 phút.",
        )
    if not secret or not hmac.compare_digest(password.encode("utf-8"), secret):
        attempts.append(now)
        write_fails(key, attempts)
        raise OpsError(401, "invalid_admin_password", "Mật khẩu quản trị không đúng.")
    if attempts:
        write_fails(key, [])
