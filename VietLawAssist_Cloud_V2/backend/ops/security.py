"""Password hashing, Token v2 HMAC signing/verification, and persistent brute-force protection."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from datetime import datetime
from typing import Callable, List, Optional, Sequence, Tuple

from .models import VN_TZ, OpsError

ADMIN_BRUTE_WINDOW_SEC = 900.0
ADMIN_BRUTE_MAX_ATTEMPTS = 5
USER_BRUTE_WINDOW_SEC = 900.0
USER_BRUTE_MAX_PER_USER_IP = 5
USER_BRUTE_MAX_PER_IP = 20
REGISTER_WINDOW_SEC = 3600.0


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


def sign_token_v2(
    secret: bytes,
    role: str,
    subject: str,
    token_version: int = 1,
    ttl_sec: int = 86400 * 7,
) -> str:
    """Sign a revocable v2 token: `v2|{role}|{subject}|{tv}|{exp}|{sig}`."""
    exp = int(time.time()) + int(ttl_sec)
    tv = max(1, int(token_version))
    payload = f"v2|{role}|{subject}|{tv}|{exp}".encode("utf-8")
    sig = hmac.new(secret, payload, hashlib.sha256).hexdigest()
    return f"v2|{role}|{subject}|{tv}|{exp}|{sig}"


def verify_token_v2(
    secret: bytes,
    token: Optional[str],
    expected_roles: Optional[Sequence[str]] = None,
) -> Optional[Tuple[str, str, int]]:
    """Verify v2 token signature, expiry, and role; returns `(role, subject, token_version)`."""
    if not token or not secret:
        return None
    try:
        parts = token.split("|")
        if len(parts) != 6 or parts[0] != "v2":
            return None
        _, role, subject, tv_s, exp_s, sig = parts
        if expected_roles is not None and role not in expected_roles:
            return None
        if int(exp_s) < int(time.time()):
            return None
        tv = int(tv_s)
        if tv < 1:
            return None
        payload = f"v2|{role}|{subject}|{tv}|{exp_s}".encode("utf-8")
        expected_sig = hmac.new(secret, payload, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return None
        return role, subject, tv
    except Exception:
        return None


def sign_token(secret: bytes, role: str, subject: str, ttl_sec: int = 86400 * 7, token_version: int = 1) -> str:
    return sign_token_v2(secret, role, subject, token_version=token_version, ttl_sec=ttl_sec)


def verify_token(secret: bytes, token: Optional[str], expected_role: Optional[str] = None) -> Optional[Tuple[str, str]]:
    roles = (expected_role,) if expected_role else None
    res = verify_token_v2(secret, token, expected_roles=roles)
    if res is None:
        return None
    return res[0], res[1]


def verify_admin_password_persistent(
    *,
    secret: bytes,
    password: str,
    ip: str,
    read_fails: Callable[[str], List[float]],
    write_fails: Callable[[str, List[float]], None],
    password_hash: str = "",
) -> None:
    """Verify admin password (PBKDF2 hash if configured, else secret) with persistent lockout."""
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
    if password_hash:
        ok = verify_password(password, password_hash)
    else:
        ok = bool(secret) and hmac.compare_digest(password.encode("utf-8"), secret)
    if not ok:
        attempts.append(now)
        write_fails(key, attempts)
        raise OpsError(401, "invalid_admin_password", "Mật khẩu quản trị không đúng.")
    if attempts:
        write_fails(key, [])


def check_user_login_lockout(
    *,
    username: str,
    ip: str,
    read_fails: Callable[[str], List[float]],
    write_fails: Callable[[str, List[float]], None],
) -> None:
    """Enforce persistent brute-force lockout per (username, ip) and per ip."""
    now = time.time()
    u_key = f"user_fails:{username}:{ip or 'unknown'}"
    ip_key = f"ip_fails:{ip or 'unknown'}"

    u_attempts = [float(ts) for ts in read_fails(u_key) if (now - float(ts)) <= USER_BRUTE_WINDOW_SEC]
    if len(u_attempts) >= USER_BRUTE_MAX_PER_USER_IP:
        write_fails(u_key, u_attempts)
        raise OpsError(
            429,
            "user_login_locked",
            "Tài khoản tạm khóa đăng nhập trên IP này do nhập sai quá nhiều lần. Thử lại sau 15 phút.",
        )

    ip_attempts = [float(ts) for ts in read_fails(ip_key) if (now - float(ts)) <= USER_BRUTE_WINDOW_SEC]
    if len(ip_attempts) >= USER_BRUTE_MAX_PER_IP:
        write_fails(ip_key, ip_attempts)
        raise OpsError(
            429,
            "ip_login_locked",
            "IP này đã nhập sai mật khẩu quá nhiều lần. Vui lòng thử lại sau 15 phút.",
        )


def record_user_login_result(
    *,
    username: str,
    ip: str,
    success: bool,
    read_fails: Callable[[str], List[float]],
    write_fails: Callable[[str, List[float]], None],
) -> None:
    now = time.time()
    u_key = f"user_fails:{username}:{ip or 'unknown'}"
    ip_key = f"ip_fails:{ip or 'unknown'}"
    if success:
        if read_fails(u_key):
            write_fails(u_key, [])
        return
    u_attempts = [float(ts) for ts in read_fails(u_key) if (now - float(ts)) <= USER_BRUTE_WINDOW_SEC]
    u_attempts.append(now)
    write_fails(u_key, u_attempts)

    ip_attempts = [float(ts) for ts in read_fails(ip_key) if (now - float(ts)) <= USER_BRUTE_WINDOW_SEC]
    ip_attempts.append(now)
    write_fails(ip_key, ip_attempts)


def check_and_hit_register_limit(
    *,
    ip: str,
    limit_per_hour: int,
    read_hits: Callable[[str], List[float]],
    write_hits: Callable[[str, List[float]], None],
) -> None:
    """Enforce persistent per-IP hourly registration cap."""
    now = time.time()
    key = f"register_ip:{ip or 'unknown'}"
    hits = [float(ts) for ts in read_hits(key) if (now - float(ts)) <= REGISTER_WINDOW_SEC]
    if len(hits) >= max(1, int(limit_per_hour)):
        write_hits(key, hits)
        raise OpsError(
            429,
            "register_rate_limited",
            "IP này đã tạo quá nhiều tài khoản mới trong 1 giờ qua. Vui lòng thử lại sau.",
        )
    hits.append(now)
    write_hits(key, hits)
