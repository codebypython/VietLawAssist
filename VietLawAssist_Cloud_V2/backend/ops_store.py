"""Operations, User Wallet ("Quán Net"), Rate-Limit & Admin Config Store.

Uses an abstract DictBackend so production runs on Modal Dict (atomic across
web containers without SQLite WAL lock issues) while tests/local dev use in-memory dicts.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, List, Optional, Tuple

VN_TZ = timezone(timedelta(hours=7))
USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")

DEFAULT_CONFIG: Dict[str, Any] = {
    "per_min_session": 6,
    "per_hour_session": 30,
    "per_hour_ip": 120,
    "global_day_limit": 300,
    "maintenance_mode": False,
    "auto_warmup_on_focus": True,
    "allow_self_register": True,
    "signup_bonus_credits": 5,
    "demo_mode_until": 0.0,
    "demo_started_ts": 0.0,
    "demo_scaledown_window": 300,
    "default_scaledown_window": 360,
}

CONFIG_INT_BOUNDS = {
    "per_min_session": (1, 120),
    "per_hour_session": (1, 1000),
    "per_hour_ip": (1, 5000),
    "global_day_limit": (1, 20000),
    "signup_bonus_credits": (0, 500),
    "demo_scaledown_window": (60, 1800),
    "default_scaledown_window": (60, 1800),
}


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


class OpsError(Exception):
    def __init__(self, status_code: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail


class OpsStore:
    """Thread-safe / multi-container-safe store backed by modal.Dict or plain dict."""

    def __init__(
        self,
        config_store: Any,
        users_store: Any,
        stats_store: Any,
        admin_secret: str,
    ) -> None:
        self._config = config_store
        self._users = users_store
        self._stats = stats_store
        self._secret = (admin_secret or "").encode("utf-8")
        self._cfg_cache: Optional[Dict[str, Any]] = None
        self._cfg_cache_ts: float = 0.0
        # Per-container sliding windows for short burst limits
        self._session_min_hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._session_hr_hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._ip_hr_hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._admin_login_fails: Dict[str, Deque[float]] = defaultdict(deque)

    # ------------------------------------------------------------------
    # Safe KV helpers (works with both dict and modal.Dict)
    # ------------------------------------------------------------------
    def _get(self, store: Any, key: str, default: Any = None) -> Any:
        try:
            return store[key]
        except KeyError:
            return default

    def _set(self, store: Any, key: str, val: Any) -> None:
        store[key] = val

    def _keys(self, store: Any) -> List[str]:
        return list(store.keys())

    # ------------------------------------------------------------------
    # Config (5s RAM TTL cache)
    # ------------------------------------------------------------------
    def get_config(self, bypass_cache: bool = False) -> Dict[str, Any]:
        now = time.monotonic()
        if not bypass_cache and self._cfg_cache is not None and (now - self._cfg_cache_ts) < 5.0:
            return dict(self._cfg_cache)
        stored = self._get(self._config, "settings", None)
        merged = dict(DEFAULT_CONFIG)
        if isinstance(stored, dict):
            merged.update(stored)
        self._cfg_cache = merged
        self._cfg_cache_ts = now
        return dict(merged)

    def update_config(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        cfg = self.get_config(bypass_cache=True)
        for k, v in patch.items():
            if k not in DEFAULT_CONFIG:
                continue
            if k in CONFIG_INT_BOUNDS:
                lo, hi = CONFIG_INT_BOUNDS[k]
                iv = int(v)
                if iv < lo or iv > hi:
                    raise OpsError(422, "invalid_config", f"Giá trị {k} phải nằm trong khoảng {lo}..{hi}.")
                cfg[k] = iv
            elif k in ("demo_mode_until", "demo_started_ts"):
                cfg[k] = max(0.0, float(v))
            elif isinstance(DEFAULT_CONFIG[k], bool):
                cfg[k] = bool(v)
        self._set(self._config, "settings", cfg)
        self._cfg_cache = dict(cfg)
        self._cfg_cache_ts = time.monotonic()
        return dict(cfg)

    # ------------------------------------------------------------------
    # HMAC Tokens & Admin Auth
    # ------------------------------------------------------------------
    def verify_admin_password(self, password: str, ip: str = "unknown") -> None:
        now = time.monotonic()
        q = self._admin_login_fails[ip]
        while q and now - q[0] > 900.0:
            q.popleft()
        if len(q) >= 5:
            raise OpsError(429, "admin_login_locked", "Quá nhiều lần nhập sai mật khẩu quản trị. Vui lòng thử lại sau 15 phút.")
        if not self._secret or not hmac.compare_digest(password.encode("utf-8"), self._secret):
            q.append(now)
            raise OpsError(401, "invalid_admin_password", "Mật khẩu quản trị không đúng.")
        q.clear()

    def sign_token(self, role: str, subject: str, ttl_sec: int = 86400 * 7) -> str:
        exp = int(time.time()) + ttl_sec
        payload = f"{role}|{subject}|{exp}".encode("utf-8")
        sig = hmac.new(self._secret, payload, hashlib.sha256).hexdigest()
        return f"{role}|{subject}|{exp}|{sig}"

    def verify_token(self, token: Optional[str], expected_role: Optional[str] = None) -> Optional[Tuple[str, str]]:
        if not token or not self._secret:
            return None
        try:
            role, subject, exp_s, sig = token.split("|", 3)
            if expected_role and role != expected_role:
                return None
            if int(exp_s) < int(time.time()):
                return None
            payload = f"{role}|{subject}|{exp_s}".encode("utf-8")
            expected_sig = hmac.new(self._secret, payload, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(sig, expected_sig):
                return None
            return role, subject
        except Exception:
            return None

    # ------------------------------------------------------------------
    # User Accounts & Wallet ("Quán Net")
    # ------------------------------------------------------------------
    def _public_user(self, record: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "username": record["username"],
            "credits": int(record.get("credits", 0)),
            "total_used": int(record.get("total_used", 0)),
            "locked": bool(record.get("locked", False)),
            "created_at": record.get("created_at"),
            "last_active_at": record.get("last_active_at"),
            "transactions": list(record.get("transactions") or [])[-20:],
        }

    def _validate_credentials(self, username: str, password: str) -> str:
        uname = (username or "").strip().lower()
        if not USERNAME_RE.match(uname):
            raise OpsError(
                422,
                "invalid_username",
                "Tên tài khoản phải dài 3–32 ký tự và chỉ gồm chữ, số, '.', '_', '-'.",
            )
        if not password or len(password) < 6:
            raise OpsError(422, "invalid_password", "Mật khẩu phải có ít nhất 6 ký tự.")
        return uname

    def register_user(self, username: str, password: str) -> Dict[str, Any]:
        cfg = self.get_config()
        if not cfg.get("allow_self_register", True):
            raise OpsError(403, "register_disabled", "Admin đã tạm tắt tính năng tự đăng ký. Vui lòng liên hệ Admin cấp tài khoản.")
        uname = self._validate_credentials(username, password)
        if self._get(self._users, uname, None) is not None:
            raise OpsError(409, "username_exists", "Tên tài khoản này đã tồn tại.")
        bonus = int(cfg.get("signup_bonus_credits", 5))
        now_iso = datetime.now(tz=VN_TZ).isoformat(timespec="seconds")
        txns = []
        if bonus > 0:
            txns.append({
                "ts": now_iso,
                "delta": bonus,
                "balance_after": bonus,
                "actor": "system",
                "note": "Quà tặng đăng ký mới",
            })
        record = {
            "username": uname,
            "password_hash": hash_password(password),
            "credits": bonus,
            "total_used": 0,
            "locked": False,
            "created_at": now_iso,
            "last_active_at": now_iso,
            "transactions": txns,
        }
        self._set(self._users, uname, record)
        return self._public_user(record)

    def create_user_by_admin(
        self, username: str, password: str, initial_credits: int = 10, note: str = "Admin tạo tài khoản"
    ) -> Dict[str, Any]:
        uname = self._validate_credentials(username, password)
        if self._get(self._users, uname, None) is not None:
            raise OpsError(409, "username_exists", "Tên tài khoản này đã tồn tại.")
        credits = max(0, int(initial_credits))
        now_iso = datetime.now(tz=VN_TZ).isoformat(timespec="seconds")
        txns = [{
            "ts": now_iso,
            "delta": credits,
            "balance_after": credits,
            "actor": "admin",
            "note": note or "Admin tạo tài khoản",
        }]
        record = {
            "username": uname,
            "password_hash": hash_password(password),
            "credits": credits,
            "total_used": 0,
            "locked": False,
            "created_at": now_iso,
            "last_active_at": None,
            "transactions": txns,
        }
        self._set(self._users, uname, record)
        return self._public_user(record)

    def authenticate_user(self, username: str, password: str) -> Dict[str, Any]:
        uname = (username or "").strip().lower()
        record = self._get(self._users, uname, None)
        if record is None or not verify_password(password, record.get("password_hash", "")):
            raise OpsError(401, "invalid_credentials", "Sai tên tài khoản hoặc mật khẩu.")
        if record.get("locked"):
            raise OpsError(403, "account_locked", "Tài khoản này đã bị khóa bởi quản trị viên.")
        return self._public_user(record)

    def get_user(self, username: str) -> Optional[Dict[str, Any]]:
        uname = (username or "").strip().lower()
        record = self._get(self._users, uname, None)
        return self._public_user(record) if record is not None else None

    def list_users(self, query: str = "") -> List[Dict[str, Any]]:
        q = (query or "").strip().lower()
        out: List[Dict[str, Any]] = []
        for k in self._keys(self._users):
            if q and q not in str(k).lower():
                continue
            rec = self._get(self._users, k, None)
            if isinstance(rec, dict):
                out.append(self._public_user(rec))
        out.sort(key=lambda r: (r.get("last_active_at") or r.get("created_at") or ""), reverse=True)
        return out

    def adjust_credits(self, username: str, delta: int, actor: str = "admin", note: str = "") -> Dict[str, Any]:
        uname = (username or "").strip().lower()
        record = self._get(self._users, uname, None)
        if record is None:
            raise OpsError(404, "user_not_found", f"Không tìm thấy tài khoản '{uname}'.")
        old_bal = int(record.get("credits", 0))
        new_bal = max(0, old_bal + int(delta))
        actual_delta = new_bal - old_bal
        now_iso = datetime.now(tz=VN_TZ).isoformat(timespec="seconds")
        txn = {
            "ts": now_iso,
            "username": uname,
            "delta": actual_delta,
            "balance_after": new_bal,
            "actor": actor,
            "note": (note or ("Nạp lượt" if actual_delta >= 0 else "Trừ lượt")).strip()[:120],
        }
        txns = list(record.get("transactions") or [])
        txns.append(txn)
        record["credits"] = new_bal
        record["transactions"] = txns[-30:]
        self._set(self._users, uname, record)

        ledger = list(self._get(self._stats, "recent_txns", []))
        ledger.append(txn)
        self._set(self._stats, "recent_txns", ledger[-200:])
        return self._public_user(record)

    def consume_credit(self, username: str) -> Dict[str, Any]:
        uname = (username or "").strip().lower()
        record = self._get(self._users, uname, None)
        if record is None:
            raise OpsError(401, "auth_required", "Phiên đăng nhập không còn hợp lệ. Vui lòng đăng nhập lại.")
        if record.get("locked"):
            raise OpsError(403, "account_locked", "Tài khoản của bạn đã bị khóa.")
        bal = int(record.get("credits", 0))
        if bal < 1:
            raise OpsError(
                402,
                "insufficient_credits",
                "Ví lượt hỏi đã hết (0 lượt). Vui lòng liên hệ Admin để nạp thêm lượt.",
            )
        now_iso = datetime.now(tz=VN_TZ).isoformat(timespec="seconds")
        record["credits"] = bal - 1
        record["total_used"] = int(record.get("total_used", 0)) + 1
        record["last_active_at"] = now_iso
        self._set(self._users, uname, record)
        return self._public_user(record)

    def refund_credit(self, username: str, note: str = "Hoàn lượt do lỗi hệ thống") -> None:
        uname = (username or "").strip().lower()
        record = self._get(self._users, uname, None)
        if record is None:
            return
        record["credits"] = int(record.get("credits", 0)) + 1
        record["total_used"] = max(0, int(record.get("total_used", 0)) - 1)
        txns = list(record.get("transactions") or [])
        txns.append({
            "ts": datetime.now(tz=VN_TZ).isoformat(timespec="seconds"),
            "delta": 1,
            "balance_after": record["credits"],
            "actor": "system",
            "note": note,
        })
        record["transactions"] = txns[-30:]
        self._set(self._users, uname, record)

    def update_user(
        self, username: str, *, locked: Optional[bool] = None, new_password: Optional[str] = None
    ) -> Dict[str, Any]:
        uname = (username or "").strip().lower()
        record = self._get(self._users, uname, None)
        if record is None:
            raise OpsError(404, "user_not_found", f"Không tìm thấy tài khoản '{uname}'.")
        if locked is not None:
            record["locked"] = bool(locked)
        if new_password is not None:
            if len(new_password) < 6:
                raise OpsError(422, "invalid_password", "Mật khẩu mới phải có ít nhất 6 ký tự.")
            record["password_hash"] = hash_password(new_password)
        self._set(self._users, uname, record)
        return self._public_user(record)

    # ------------------------------------------------------------------
    # Rate Limiting (NAT-friendly + persisted global daily cap)
    # ------------------------------------------------------------------
    def check_and_hit_rate_limit(self, ip: str, session_key: str) -> None:
        cfg = self.get_config()
        today = vn_today_str()
        day_key = f"day:{today}"
        day_stats = dict(self._get(self._stats, day_key, None) or {"queries": 0, "errors_429": 0, "errors_500": 0, "ips": [], "users": []})
        if int(day_stats.get("queries", 0)) >= int(cfg["global_day_limit"]):
            raise OpsError(
                429,
                "global_day_limit",
                f"Hệ thống đã đạt trần {cfg['global_day_limit']} lượt/ngày. Vui lòng quay lại vào ngày mai.",
            )

        now = time.monotonic()
        s_min = self._session_min_hits[session_key]
        while s_min and now - s_min[0] > 60.0:
            s_min.popleft()
        if len(s_min) >= int(cfg["per_min_session"]):
            raise OpsError(
                429,
                "rate_limit_minute",
                f"Bạn đang gửi quá nhanh (tối đa {cfg['per_min_session']} câu/phút). Vui lòng đợi vài giây.",
            )

        s_hr = self._session_hr_hits[session_key]
        while s_hr and now - s_hr[0] > 3600.0:
            s_hr.popleft()
        if len(s_hr) >= int(cfg["per_hour_session"]):
            raise OpsError(
                429,
                "rate_limit_session_hour",
                f"Phiên của bạn đã đạt giới hạn {cfg['per_hour_session']} lượt/giờ.",
            )

        ip_hr = self._ip_hr_hits[ip]
        while ip_hr and now - ip_hr[0] > 3600.0:
            ip_hr.popleft()
        if len(ip_hr) >= int(cfg["per_hour_ip"]):
            raise OpsError(
                429,
                "rate_limit_ip_hour",
                f"Địa chỉ mạng này đã đạt giới hạn {cfg['per_hour_ip']} lượt/giờ.",
            )

        s_min.append(now)
        s_hr.append(now)
        ip_hr.append(now)

    # ------------------------------------------------------------------
    # Telemetry, Daily Stats & Error Ring Buffer
    # ------------------------------------------------------------------
    def record_query(self, username: Optional[str], ip: str) -> None:
        today = vn_today_str()
        day_key = f"day:{today}"
        day = dict(self._get(self._stats, day_key, None) or {"queries": 0, "errors_429": 0, "errors_500": 0, "ips": [], "users": []})
        day["queries"] = int(day.get("queries", 0)) + 1
        ips = list(day.get("ips") or [])
        if ip and ip not in ips and len(ips) < 500:
            ips.append(ip)
        users = list(day.get("users") or [])
        if username and username not in users and len(users) < 500:
            users.append(username)
        day["ips"] = ips
        day["users"] = users
        self._set(self._stats, day_key, day)

    def record_error(self, status_code: int, path: str, ip: str, username: Optional[str], detail: str) -> None:
        today = vn_today_str()
        day_key = f"day:{today}"
        day = dict(self._get(self._stats, day_key, None) or {"queries": 0, "errors_429": 0, "errors_500": 0, "ips": [], "users": []})
        if status_code == 429:
            day["errors_429"] = int(day.get("errors_429", 0)) + 1
        elif status_code >= 500:
            day["errors_500"] = int(day.get("errors_500", 0)) + 1
        self._set(self._stats, day_key, day)

        errors = list(self._get(self._stats, "recent_errors", []))
        errors.append({
            "ts": datetime.now(tz=VN_TZ).isoformat(timespec="seconds"),
            "status": status_code,
            "path": path,
            "ip": ip,
            "username": username or "guest",
            "detail": detail[:220],
        })
        self._set(self._stats, "recent_errors", errors[-100:])

    def mark_gpu_warmup(self) -> None:
        self._set(self._stats, "gpu_last_warmup_ts", time.time())

    def mark_gpu_ready(self) -> None:
        self._set(self._stats, "gpu_last_ready_ts", time.time())

    def get_gpu_status(self) -> Dict[str, Any]:
        cfg = self.get_config()
        now = time.time()
        demo_until = float(cfg.get("demo_mode_until") or 0.0)
        demo_started = float(cfg.get("demo_started_ts") or 0.0)
        demo_active = demo_until > now
        window = int(cfg.get("demo_scaledown_window", 300)) if demo_active else int(cfg.get("default_scaledown_window", 360))
        last_ready = float(self._get(self._stats, "gpu_last_ready_ts", 0.0) or 0.0)
        last_warm = float(self._get(self._stats, "gpu_last_warmup_ts", 0.0) or 0.0)
        warm_window_ok = last_ready > 0 and (now - last_ready) <= window
        demo_booted_ok = demo_active and last_ready > 0 and (last_ready >= demo_started or warm_window_ok)
        if warm_window_ok or demo_booted_ok:
            state = "ready"
        elif last_warm > 0 and (now - last_warm) <= 180.0:
            state = "warming"
        else:
            state = "sleeping"
        return {
            "state": state,
            "demo_active": demo_active,
            "demo_remaining_sec": max(0, int(demo_until - now)) if demo_active else 0,
            "warming_elapsed_sec": max(0, int(now - last_warm)) if state == "warming" else 0,
            "last_ready_ts": last_ready,
        }

    def get_daily_series(self, days: int = 14) -> List[Dict[str, Any]]:
        now = datetime.now(tz=VN_TZ)
        series: List[Dict[str, Any]] = []
        for offset in range(days - 1, -1, -1):
            d_str = (now - timedelta(days=offset)).strftime("%Y-%m-%d")
            day = self._get(self._stats, f"day:{d_str}", None) or {}
            q = int(day.get("queries", 0))
            series.append({
                "date": d_str,
                "queries": q,
                "estimated_gpu_usd": round(q * 0.0012, 4),
                "unique_ips": len(day.get("ips") or []),
                "unique_users": len(day.get("users") or []),
                "errors_429": int(day.get("errors_429", 0)),
                "errors_500": int(day.get("errors_500", 0)),
            })
        return series

    def get_dashboard_data(self) -> Dict[str, Any]:
        cfg = self.get_config(bypass_cache=True)
        series = self.get_daily_series(14)
        today = series[-1]
        users = self.list_users()
        return {
            "config": cfg,
            "gpu": self.get_gpu_status(),
            "today": today,
            "daily_series": series,
            "recent_errors": list(reversed(self._get(self._stats, "recent_errors", [])))[:40],
            "recent_txns": list(reversed(self._get(self._stats, "recent_txns", [])))[:40],
            "user_summary": {
                "total_users": len(users),
                "active_users": sum(1 for u in users if not u["locked"]),
                "total_credits_remaining": sum(u["credits"] for u in users),
            },
        }

    def export_snapshot(self) -> str:
        return json.dumps(
            {
                "exported_at": datetime.now(tz=VN_TZ).isoformat(timespec="seconds"),
                "dashboard": self.get_dashboard_data(),
                "users": self.list_users(),
            },
            ensure_ascii=False,
            indent=2,
        )
