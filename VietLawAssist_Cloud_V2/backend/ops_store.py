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
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, List, Optional, Tuple

VN_TZ = timezone(timedelta(hours=7))
USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")

PLAN_FREE = "FREE"
PLAN_PLUS = "PLUS"
PLAN_PRO = "PRO"
VALID_PLANS = (PLAN_FREE, PLAN_PLUS, PLAN_PRO)

MODEL_7B = "vietlaw-7b"
MODEL_14B = "vietlaw-14b"
MODEL_COMPARE = "compare"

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
    # SaaS Worker & Feature Toggles
    "enable_7b_worker": True,
    "enable_14b_worker": True,
    "enable_ab_compare": True,
    "demo_warm_14b": True,
    "demo_warm_7b": False,
    "gpu_7b_scaledown_window": 120,
    "gpu_14b_scaledown_window": 360,
    # SaaS Pricing, Credits & Costs
    "plus_price_vnd": 30000,
    "plus_credits": 60,
    "plus_14b_cost": 2,
    "pro_price_vnd": 60000,
    "pro_credits": 200,
    "pro_14b_cost": 1,
    "pro_ab_cost": 3,
    "usd_to_vnd_rate": 25500,
    # Tier Rate Limits & History Caps
    "free_min_limit": 3,
    "free_hr_limit": 15,
    "free_max_sessions": 10,
    "plus_min_limit": 8,
    "plus_hr_limit": 60,
    "plus_max_sessions": 50,
    "pro_min_limit": 15,
    "pro_hr_limit": 150,
}

CONFIG_INT_BOUNDS = {
    "per_min_session": (1, 120),
    "per_hour_session": (1, 1000),
    "per_hour_ip": (1, 5000),
    "global_day_limit": (1, 20000),
    "signup_bonus_credits": (0, 500),
    "demo_scaledown_window": (60, 1800),
    "default_scaledown_window": (60, 1800),
    "gpu_7b_scaledown_window": (60, 1800),
    "gpu_14b_scaledown_window": (60, 1800),
    "plus_price_vnd": (0, 10_000_000),
    "plus_credits": (1, 10000),
    "plus_14b_cost": (1, 20),
    "pro_price_vnd": (0, 10_000_000),
    "pro_credits": (1, 10000),
    "pro_14b_cost": (1, 20),
    "pro_ab_cost": (1, 20),
    "usd_to_vnd_rate": (15000, 40000),
    "free_min_limit": (1, 120),
    "free_hr_limit": (1, 1000),
    "free_max_sessions": (1, 1000),
    "plus_min_limit": (1, 120),
    "plus_hr_limit": (1, 1000),
    "plus_max_sessions": (1, 5000),
    "pro_min_limit": (1, 240),
    "pro_hr_limit": (1, 5000),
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
        self._users_cache: Optional[List[Dict[str, Any]]] = None
        self._users_cache_ts: float = 0.0
        self._series_cache: Optional[List[Dict[str, Any]]] = None
        self._series_cache_ts: float = 0.0
        self._executor = ThreadPoolExecutor(max_workers=12)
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
        if store is self._users:
            self._users_cache = None
        elif store is self._stats and (key.startswith("day:") or key in ("recent_errors", "recent_txns", "model_usage")):
            self._series_cache = None

    def _keys(self, store: Any) -> List[str]:
        return list(store.keys())

    def _parallel_get(self, store: Any, keys: List[str], default: Any = None) -> Dict[str, Any]:
        if not keys:
            return {}
        if isinstance(store, dict):
            return {k: store.get(k, default) for k in keys}
        futs = {k: self._executor.submit(self._get, store, k, default) for k in keys}
        out: Dict[str, Any] = {}
        for k, fut in futs.items():
            try:
                out[k] = fut.result()
            except Exception:
                out[k] = default
        return out

    # ------------------------------------------------------------------
    # Config (5s RAM TTL cache)
    # ------------------------------------------------------------------
    def get_config(self, bypass_cache: bool = False) -> Dict[str, Any]:
        now = time.monotonic()
        if not bypass_cache and self._cfg_cache is not None and (now - self._cfg_cache_ts) < 2.0:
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
    # SaaS Plan Catalog, User Accounts & Wallet
    # ------------------------------------------------------------------
    def get_plan_catalog(self, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Dict[str, Any]]:
        c = cfg or self.get_config()
        return {
            PLAN_FREE: {
                "id": PLAN_FREE,
                "name": "Free — Trải nghiệm",
                "badge": "Miễn phí",
                "price_vnd": 0,
                "cycle_days": 0,
                "cycle_credits": int(c.get("signup_bonus_credits", 5)),
                "allowed_models": [MODEL_7B],
                "default_model": MODEL_7B,
                "allow_compare": False,
                "cost_7b": 1,
                "cost_14b": None,
                "cost_compare": None,
                "min_limit": int(c.get("free_min_limit", 3)),
                "hr_limit": int(c.get("free_hr_limit", 15)),
                "max_sessions": int(c.get("free_max_sessions", 10)),
                "export_word_pdf": True,
                "export_ab_report": False,
            },
            PLAN_PLUS: {
                "id": PLAN_PLUS,
                "name": "Plus — Ôn thi",
                "badge": "Phổ biến",
                "price_vnd": int(c.get("plus_price_vnd", 30000)),
                "cycle_days": 30,
                "cycle_credits": int(c.get("plus_credits", 60)),
                "allowed_models": [MODEL_7B, MODEL_14B],
                "default_model": MODEL_7B,
                "allow_compare": False,
                "cost_7b": 1,
                "cost_14b": int(c.get("plus_14b_cost", 2)),
                "cost_compare": None,
                "min_limit": int(c.get("plus_min_limit", 8)),
                "hr_limit": int(c.get("plus_hr_limit", 60)),
                "max_sessions": int(c.get("plus_max_sessions", 50)),
                "export_word_pdf": True,
                "export_ab_report": False,
            },
            PLAN_PRO: {
                "id": PLAN_PRO,
                "name": "Pro — Chuyên sâu",
                "badge": "Hội đồng / Pro",
                "price_vnd": int(c.get("pro_price_vnd", 60000)),
                "cycle_days": 30,
                "cycle_credits": int(c.get("pro_credits", 200)),
                "allowed_models": [MODEL_7B, MODEL_14B],
                "default_model": MODEL_14B,
                "allow_compare": True,
                "cost_7b": 1,
                "cost_14b": int(c.get("pro_14b_cost", 1)),
                "cost_compare": int(c.get("pro_ab_cost", 3)),
                "min_limit": int(c.get("pro_min_limit", 15)),
                "hr_limit": int(c.get("pro_hr_limit", 150)),
                "max_sessions": None,
                "export_word_pdf": True,
                "export_ab_report": True,
            },
        }

    def _normalize_and_check_expiry(self, record: Dict[str, Any]) -> Dict[str, Any]:
        plan = str(record.get("plan") or PLAN_FREE).upper()
        if plan not in VALID_PLANS:
            plan = PLAN_FREE
        exp = float(record.get("plan_expires_at") or 0.0)
        changed = False
        if record.get("plan") != plan:
            record["plan"] = plan
            changed = True
        if plan in (PLAN_PLUS, PLAN_PRO) and exp > 0.0 and time.time() >= exp:
            now_iso = datetime.now(tz=VN_TZ).isoformat(timespec="seconds")
            record["plan"] = PLAN_FREE
            record["plan_expires_at"] = 0.0
            txns = list(record.get("transactions") or [])
            txns.append({
                "ts": now_iso,
                "delta": 0,
                "balance_after": int(record.get("credits", 0)),
                "actor": "system",
                "note": "Hết hạn gói — tự động chuyển về FREE (giữ nguyên lượt dư và lịch sử)",
            })
            record["transactions"] = txns[-30:]
            changed = True
        if changed and record.get("username"):
            self._set(self._users, str(record["username"]).lower(), record)
        return record

    def _public_user(self, record: Dict[str, Any]) -> Dict[str, Any]:
        rec = self._normalize_and_check_expiry(record)
        plan = str(rec.get("plan") or PLAN_FREE)
        exp = float(rec.get("plan_expires_at") or 0.0)
        exp_iso = (
            datetime.fromtimestamp(exp, tz=VN_TZ).isoformat(timespec="seconds")
            if exp > 0.0
            else None
        )
        caps = self.get_plan_catalog().get(plan, self.get_plan_catalog()[PLAN_FREE])
        return {
            "username": rec["username"],
            "plan": plan,
            "plan_expires_at": exp,
            "plan_expires_iso": exp_iso,
            "plan_capabilities": caps,
            "credits": int(rec.get("credits", 0)),
            "total_used": int(rec.get("total_used", 0)),
            "locked": bool(rec.get("locked", False)),
            "created_at": rec.get("created_at"),
            "last_active_at": rec.get("last_active_at"),
            "transactions": list(rec.get("transactions") or [])[-20:],
            "invoices": list(rec.get("invoices") or [])[-20:],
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
            "plan": PLAN_FREE,
            "plan_expires_at": 0.0,
            "credits": bonus,
            "total_used": 0,
            "locked": False,
            "created_at": now_iso,
            "last_active_at": now_iso,
            "transactions": txns,
            "invoices": [],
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
            "plan": PLAN_FREE,
            "plan_expires_at": 0.0,
            "credits": credits,
            "total_used": 0,
            "locked": False,
            "created_at": now_iso,
            "last_active_at": None,
            "transactions": txns,
            "invoices": [],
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
        now = time.monotonic()
        if self._users_cache is not None and (now - self._users_cache_ts) < 4.0:
            all_users = self._users_cache
        else:
            keys = [str(k) for k in self._keys(self._users)]
            raw_map = self._parallel_get(self._users, keys, None)
            all_users = [
                self._public_user(rec)
                for k in keys
                for rec in (raw_map.get(k),)
                if isinstance(rec, dict)
            ]
            all_users.sort(key=lambda r: (r.get("last_active_at") or r.get("created_at") or ""), reverse=True)
            self._users_cache = all_users
            self._users_cache_ts = now
        if not q:
            return list(all_users)
        return [u for u in all_users if q in str(u.get("username") or "").lower()]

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

    def resolve_action_cost(self, username: str, requested_action: Optional[str]) -> Tuple[str, int, str]:
        uname = (username or "").strip().lower()
        record = self._get(self._users, uname, None)
        if record is None:
            raise OpsError(401, "auth_required", "Phiên đăng nhập không còn hợp lệ. Vui lòng đăng nhập lại.")
        if record.get("locked"):
            raise OpsError(403, "account_locked", "Tài khoản của bạn đã bị khóa.")

        rec = self._normalize_and_check_expiry(record)
        plan = str(rec.get("plan") or PLAN_FREE)
        cfg = self.get_config()
        catalog = self.get_plan_catalog(cfg)
        caps = catalog[plan]

        raw = (requested_action or "").strip().lower()
        if raw in ("", "auto", "cloud-v2", "default"):
            action = str(caps["default_model"])
            # Fallback if default model disabled by admin
            if action == MODEL_14B and not cfg.get("enable_14b_worker", True) and cfg.get("enable_7b_worker", True):
                action = MODEL_7B
        elif raw in ("7b", "vietlaw-7b", "vietlaw-m4-v2", "m4"):
            action = MODEL_7B
        elif raw in ("14b", "vietlaw-14b", "vietlaw-m5-14b", "m5"):
            action = MODEL_14B
        elif raw in ("compare", "ab", "a/b"):
            action = MODEL_COMPARE
        else:
            raise OpsError(422, "invalid_model_type", f"Chế độ mô hình '{requested_action}' không hợp lệ.")

        if action == MODEL_7B and not cfg.get("enable_7b_worker", True):
            raise OpsError(503, "model_disabled", "Mô hình 7B Tiêu chuẩn đang tạm tắt bởi quản trị viên.")
        if action == MODEL_14B and not cfg.get("enable_14b_worker", True):
            raise OpsError(503, "model_disabled", "Mô hình 14B Chuyên sâu đang tạm tắt bởi quản trị viên.")
        if action == MODEL_COMPARE:
            if not cfg.get("enable_ab_compare", True) or not cfg.get("enable_7b_worker", True) or not cfg.get("enable_14b_worker", True):
                raise OpsError(503, "model_disabled", "Tính năng So sánh A/B 7B vs 14B đang tạm tắt bởi quản trị viên.")

        if action == MODEL_14B and MODEL_14B not in caps["allowed_models"]:
            raise OpsError(
                403,
                "plan_upgrade_required",
                "Gói FREE chỉ hỗ trợ VietLaw 7B Tiêu chuẩn. Vui lòng nâng cấp PLUS hoặc PRO để dùng VietLaw 14B Chuyên sâu.",
            )
        if action == MODEL_COMPARE and not caps["allow_compare"]:
            raise OpsError(
                403,
                "plan_upgrade_required",
                f"Gói {plan} chưa mở khóa tính năng So sánh A/B 7B vs 14B. Vui lòng nâng cấp gói PRO.",
            )

        if action == MODEL_7B:
            cost = int(caps["cost_7b"])
        elif action == MODEL_14B:
            cost = int(caps["cost_14b"] or 1)
        else:
            cost = int(caps["cost_compare"] or 3)
        return plan, max(1, cost), action

    def consume_credit(self, username: str, cost: int = 1, note: str = "") -> Dict[str, Any]:
        uname = (username or "").strip().lower()
        record = self._get(self._users, uname, None)
        if record is None:
            raise OpsError(401, "auth_required", "Phiên đăng nhập không còn hợp lệ. Vui lòng đăng nhập lại.")
        if record.get("locked"):
            raise OpsError(403, "account_locked", "Tài khoản của bạn đã bị khóa.")
        record = self._normalize_and_check_expiry(record)
        cost_int = max(1, int(cost))
        bal = int(record.get("credits", 0))
        if bal < cost_int:
            raise OpsError(
                402,
                "insufficient_credits",
                f"Số dư lượt hỏi không đủ (cần {cost_int} lượt, hiện còn {bal} lượt). Vui lòng nâng cấp gói hoặc liên hệ Admin.",
            )
        now_iso = datetime.now(tz=VN_TZ).isoformat(timespec="seconds")
        record["credits"] = bal - cost_int
        record["total_used"] = int(record.get("total_used", 0)) + cost_int
        record["last_active_at"] = now_iso
        if note:
            txns = list(record.get("transactions") or [])
            txns.append({
                "ts": now_iso,
                "delta": -cost_int,
                "balance_after": record["credits"],
                "actor": "system",
                "note": note[:120],
            })
            record["transactions"] = txns[-30:]
        self._set(self._users, uname, record)
        return self._public_user(record)

    def refund_credit(self, username: str, cost: int = 1, note: str = "Hoàn lượt do lỗi hệ thống") -> None:
        uname = (username or "").strip().lower()
        record = self._get(self._users, uname, None)
        if record is None:
            return
        cost_int = max(1, int(cost))
        record["credits"] = int(record.get("credits", 0)) + cost_int
        record["total_used"] = max(0, int(record.get("total_used", 0)) - cost_int)
        txns = list(record.get("transactions") or [])
        txns.append({
            "ts": datetime.now(tz=VN_TZ).isoformat(timespec="seconds"),
            "delta": cost_int,
            "balance_after": record["credits"],
            "actor": "system",
            "note": note[:120],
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
    # Upgrade Orders, Invoices & Demo Seeding
    # ------------------------------------------------------------------
    def create_upgrade_order(
        self,
        username: str,
        target_plan: str,
        payment_method: str = "vietqr_demo",
    ) -> Dict[str, Any]:
        uname = (username or "").strip().lower()
        record = self._get(self._users, uname, None)
        if record is None:
            raise OpsError(404, "user_not_found", f"Không tìm thấy tài khoản '{uname}'.")
        self._normalize_and_check_expiry(record)

        plan_upper = (target_plan or "").strip().upper()
        if plan_upper not in (PLAN_PLUS, PLAN_PRO):
            raise OpsError(422, "invalid_target_plan", "Chỉ hỗ trợ nâng cấp lên gói PLUS hoặc PRO.")

        cfg = self.get_config(bypass_cache=True)
        catalog = self.get_plan_catalog(cfg)
        plan_info = catalog[plan_upper]

        orders = list(self._get(self._stats, "upgrade_orders", []))
        for existing in orders:
            if (
                existing.get("username") == uname
                and existing.get("target_plan") == plan_upper
                and existing.get("status") == "PENDING"
            ):
                return dict(existing)

        now_ts = time.time()
        now_dt = datetime.fromtimestamp(now_ts, tz=VN_TZ)
        order_id = f"VLA-{now_dt.strftime('%Y%m%d')}-{secrets.token_hex(2).upper()}"
        amount_vnd = int(plan_info["price_vnd"])
        credits_grant = int(plan_info["cycle_credits"])
        order = {
            "order_id": order_id,
            "username": uname,
            "from_plan": str(record.get("plan") or PLAN_FREE),
            "target_plan": plan_upper,
            "amount_vnd": amount_vnd,
            "credits_grant": credits_grant,
            "duration_days": 30,
            "payment_method": (payment_method or "vietqr_demo").strip()[:40],
            "transfer_note": f"{order_id} {uname} {plan_upper}",
            "status": "PENDING",
            "created_at": now_dt.isoformat(timespec="seconds"),
            "created_ts": now_ts,
            "reviewed_at": None,
            "reviewed_ts": 0.0,
            "admin_note": "",
        }
        orders.append(order)
        self._set(self._stats, "upgrade_orders", orders[-300:])
        return dict(order)

    def list_orders(
        self,
        *,
        username: Optional[str] = None,
        status: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        orders = list(self._get(self._stats, "upgrade_orders", []))
        u_filter = (username or "").strip().lower()
        s_filter = (status or "").strip().upper()
        out = [
            dict(o)
            for o in orders
            if (not u_filter or o.get("username") == u_filter)
            and (not s_filter or str(o.get("status") or "").upper() == s_filter)
        ]
        out.sort(key=lambda o: float(o.get("created_ts") or 0.0), reverse=True)
        return out

    def review_order(self, order_id: str, action: str, admin_note: str = "") -> Dict[str, Any]:
        act = (action or "").strip().lower()
        if act not in ("approve", "reject"):
            raise OpsError(422, "invalid_order_action", "Hành động duyệt đơn phải là 'approve' hoặc 'reject'.")
        orders = list(self._get(self._stats, "upgrade_orders", []))
        target_idx = next((i for i, o in enumerate(orders) if o.get("order_id") == order_id), -1)
        if target_idx < 0:
            raise OpsError(404, "order_not_found", f"Không tìm thấy đơn hàng '{order_id}'.")
        order = dict(orders[target_idx])
        if order.get("status") != "PENDING":
            raise OpsError(409, "order_already_reviewed", f"Đơn '{order_id}' đã được xử lý ({order.get('status')}).")

        now_ts = time.time()
        now_iso = datetime.fromtimestamp(now_ts, tz=VN_TZ).isoformat(timespec="seconds")
        order["reviewed_at"] = now_iso
        order["reviewed_ts"] = now_ts
        order["admin_note"] = (admin_note or "").strip()[:160]

        updated_user = None
        if act == "approve":
            uname = str(order["username"]).lower()
            record = self._get(self._users, uname, None)
            if record is None:
                raise OpsError(404, "user_not_found", f"Không tìm thấy tài khoản '{uname}'.")
            self._normalize_and_check_expiry(record)
            new_plan = str(order["target_plan"])
            grant = int(order["credits_grant"])
            days = int(order.get("duration_days") or 30)
            old_exp = float(record.get("plan_expires_at") or 0.0)
            base_ts = old_exp if (record.get("plan") == new_plan and old_exp > now_ts) else now_ts
            record["plan"] = new_plan
            record["plan_expires_at"] = base_ts + days * 86400.0
            record["credits"] = int(record.get("credits", 0)) + grant

            txn = {
                "ts": now_iso,
                "username": uname,
                "delta": grant,
                "balance_after": record["credits"],
                "actor": "admin",
                "note": f"Duyệt đơn {order_id} -> gói {new_plan} (+{grant} lượt)",
            }
            txns = list(record.get("transactions") or [])
            txns.append(txn)
            record["transactions"] = txns[-30:]

            invoices = list(record.get("invoices") or [])
            invoices.append({
                "order_id": order_id,
                "plan": new_plan,
                "amount_vnd": int(order["amount_vnd"]),
                "credits_grant": grant,
                "issued_at": now_iso,
                "expires_at": datetime.fromtimestamp(record["plan_expires_at"], tz=VN_TZ).isoformat(timespec="seconds"),
            })
            record["invoices"] = invoices[-20:]
            self._set(self._users, uname, record)

            ledger = list(self._get(self._stats, "recent_txns", []))
            ledger.append(txn)
            self._set(self._stats, "recent_txns", ledger[-200:])
            order["status"] = "APPROVED"
            updated_user = self._public_user(record)
        else:
            order["status"] = "REJECTED"

        orders[target_idx] = order
        self._set(self._stats, "upgrade_orders", orders[-300:])
        return {"order": order, "user": updated_user}

    def set_user_plan(
        self,
        username: str,
        plan: str,
        *,
        grant_cycle_credits: bool = True,
        duration_days: int = 30,
        note: str = "Admin đổi gói",
    ) -> Dict[str, Any]:
        uname = (username or "").strip().lower()
        record = self._get(self._users, uname, None)
        if record is None:
            raise OpsError(404, "user_not_found", f"Không tìm thấy tài khoản '{uname}'.")
        plan_upper = (plan or "").strip().upper()
        if plan_upper not in VALID_PLANS:
            raise OpsError(422, "invalid_plan", "Gói tài khoản phải là FREE, PLUS hoặc PRO.")

        now_ts = time.time()
        now_iso = datetime.fromtimestamp(now_ts, tz=VN_TZ).isoformat(timespec="seconds")
        record["plan"] = plan_upper
        if plan_upper == PLAN_FREE:
            record["plan_expires_at"] = 0.0
            delta = 0
        else:
            record["plan_expires_at"] = now_ts + max(1, int(duration_days)) * 86400.0
            catalog = self.get_plan_catalog()
            delta = int(catalog[plan_upper]["cycle_credits"]) if grant_cycle_credits else 0
            if delta > 0:
                record["credits"] = int(record.get("credits", 0)) + delta

        txn = {
            "ts": now_iso,
            "username": uname,
            "delta": delta,
            "balance_after": int(record.get("credits", 0)),
            "actor": "admin",
            "note": f"{note}: {plan_upper}"[:120],
        }
        txns = list(record.get("transactions") or [])
        txns.append(txn)
        record["transactions"] = txns[-30:]
        self._set(self._users, uname, record)
        ledger = list(self._get(self._stats, "recent_txns", []))
        ledger.append(txn)
        self._set(self._stats, "recent_txns", ledger[-200:])
        return self._public_user(record)

    def seed_demo_accounts(self) -> List[Dict[str, Any]]:
        cfg = self.get_config(bypass_cache=True)
        catalog = self.get_plan_catalog(cfg)
        specs = [
            ("demo_free", "DemoFree#2026", PLAN_FREE, int(cfg.get("signup_bonus_credits", 5)), 0.0),
            ("demo_plus", "DemoPlus#2026", PLAN_PLUS, int(catalog[PLAN_PLUS]["cycle_credits"]), time.time() + 30 * 86400.0),
            ("demo_pro", "DemoPro#2026", PLAN_PRO, int(catalog[PLAN_PRO]["cycle_credits"]), time.time() + 30 * 86400.0),
        ]
        now_iso = datetime.now(tz=VN_TZ).isoformat(timespec="seconds")
        seeded: List[Dict[str, Any]] = []
        for uname, pwd, plan, credits, exp_ts in specs:
            rec = self._get(self._users, uname, None)
            if rec is None:
                rec = {
                    "username": uname,
                    "password_hash": hash_password(pwd),
                    "plan": plan,
                    "plan_expires_at": exp_ts,
                    "credits": credits,
                    "total_used": 0,
                    "locked": False,
                    "created_at": now_iso,
                    "last_active_at": now_iso,
                    "transactions": [{
                        "ts": now_iso,
                        "delta": credits,
                        "balance_after": credits,
                        "actor": "admin",
                        "note": f"Tài khoản Demo Hội đồng ({plan})",
                    }],
                    "invoices": [],
                }
            else:
                rec["password_hash"] = hash_password(pwd)
                rec["plan"] = plan
                rec["plan_expires_at"] = exp_ts
                rec["credits"] = max(int(rec.get("credits", 0)), credits)
                rec["locked"] = False
            self._set(self._users, uname, rec)
            seeded.append({**self._public_user(rec), "demo_password": pwd})
        return seeded

    # ------------------------------------------------------------------
    # Rate Limiting (Tier-aware + NAT-friendly + persisted global daily cap)
    # ------------------------------------------------------------------
    def check_and_hit_rate_limit(self, ip: str, session_key: str, *, plan: Optional[str] = None) -> None:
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

        if plan in VALID_PLANS:
            caps = self.get_plan_catalog(cfg)[plan]
            min_limit = int(caps["min_limit"])
            hr_limit = int(caps["hr_limit"])
        else:
            min_limit = int(cfg["per_min_session"])
            hr_limit = int(cfg["per_hour_session"])

        now = time.monotonic()
        s_min = self._session_min_hits[session_key]
        while s_min and now - s_min[0] > 60.0:
            s_min.popleft()
        if len(s_min) >= min_limit:
            raise OpsError(
                429,
                "rate_limit_minute",
                f"Bạn đang gửi quá nhanh (tối đa {min_limit} câu/phút ở gói {plan or 'hiện tại'}). Vui lòng đợi vài giây.",
            )

        s_hr = self._session_hr_hits[session_key]
        while s_hr and now - s_hr[0] > 3600.0:
            s_hr.popleft()
        if len(s_hr) >= hr_limit:
            raise OpsError(
                429,
                "rate_limit_session_hour",
                f"Phiên của bạn đã đạt giới hạn {hr_limit} lượt/giờ.",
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
    # Telemetry, Daily Stats & Business Analytics
    # ------------------------------------------------------------------
    def record_query(self, username: Optional[str], ip: str, model_bucket: str = "14b") -> None:
        today = vn_today_str()
        day_key = f"day:{today}"
        day = dict(
            self._get(self._stats, day_key, None)
            or {"queries": 0, "queries_7b": 0, "queries_14b": 0, "queries_compare": 0, "errors_429": 0, "errors_500": 0, "ips": [], "users": []}
        )
        day["queries"] = int(day.get("queries", 0)) + 1
        bucket = model_bucket if model_bucket in ("7b", "14b", "compare") else "14b"
        day[f"queries_{bucket}"] = int(day.get(f"queries_{bucket}", 0)) + 1
        ips = list(day.get("ips") or [])
        if ip and ip not in ips and len(ips) < 500:
            ips.append(ip)
        users = list(day.get("users") or [])
        if username and username not in users and len(users) < 500:
            users.append(username)
        day["ips"] = ips
        day["users"] = users
        self._set(self._stats, day_key, day)

        usage = dict(self._get(self._stats, "model_usage", None) or {"7b": 0, "14b": 0, "compare": 0})
        usage[bucket] = int(usage.get(bucket, 0)) + 1
        self._set(self._stats, "model_usage", usage)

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

    def mark_gpu_warmup(self, worker: str = "14b") -> None:
        now = time.time()
        self._set(self._stats, "gpu_last_warmup_ts", now)
        if worker in ("7b", "both"):
            self._set(self._stats, "gpu_last_warmup_7b_ts", now)
        if worker in ("14b", "both"):
            self._set(self._stats, "gpu_last_warmup_14b_ts", now)

    def mark_gpu_ready(self, worker: str = "14b") -> None:
        now = time.time()
        self._set(self._stats, "gpu_last_ready_ts", now)
        if worker in ("7b", "both"):
            self._set(self._stats, "gpu_last_ready_7b_ts", now)
        if worker in ("14b", "both"):
            self._set(self._stats, "gpu_last_ready_14b_ts", now)

    def _worker_state(
        self,
        ready_key: str,
        warm_key: str,
        window: int,
        demo_active: bool,
        demo_started: float,
        *,
        stats_map: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        now = time.time()
        if stats_map is not None:
            last_ready = float(stats_map.get(ready_key) or 0.0)
            last_warm = float(stats_map.get(warm_key) or 0.0)
        else:
            last_ready = float(self._get(self._stats, ready_key, 0.0) or 0.0)
            last_warm = float(self._get(self._stats, warm_key, 0.0) or 0.0)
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
            "warming_elapsed_sec": max(0, int(now - last_warm)) if state == "warming" else 0,
            "last_ready_ts": last_ready,
            "scaledown_window": window,
        }

    def get_gpu_status(self) -> Dict[str, Any]:
        cfg = self.get_config()
        now = time.time()
        demo_until = float(cfg.get("demo_mode_until") or 0.0)
        demo_started = float(cfg.get("demo_started_ts") or 0.0)
        demo_active = demo_until > now
        win_14b = int(cfg.get("demo_scaledown_window", 300)) if (demo_active and cfg.get("demo_warm_14b", True)) else int(cfg.get("gpu_14b_scaledown_window", 360))
        win_7b = int(cfg.get("demo_scaledown_window", 300)) if (demo_active and cfg.get("demo_warm_7b", False)) else int(cfg.get("gpu_7b_scaledown_window", 120))
        gpu_keys = [
            "gpu_last_ready_14b_ts",
            "gpu_last_warmup_14b_ts",
            "gpu_last_ready_ts",
            "gpu_last_warmup_ts",
            "gpu_last_ready_7b_ts",
            "gpu_last_warmup_7b_ts",
        ]
        stats_map = self._parallel_get(self._stats, gpu_keys, 0.0)
        w14 = self._worker_state("gpu_last_ready_14b_ts", "gpu_last_warmup_14b_ts", win_14b, demo_active and bool(cfg.get("demo_warm_14b", True)), demo_started, stats_map=stats_map)
        if w14["state"] == "sleeping":
            # Backward compatibility with legacy key gpu_last_ready_ts
            legacy_14 = self._worker_state("gpu_last_ready_ts", "gpu_last_warmup_ts", win_14b, demo_active, demo_started, stats_map=stats_map)
            if legacy_14["state"] != "sleeping":
                w14 = legacy_14
        w7 = self._worker_state("gpu_last_ready_7b_ts", "gpu_last_warmup_7b_ts", win_7b, demo_active and bool(cfg.get("demo_warm_7b", False)), demo_started, stats_map=stats_map)
        overall_state = "ready" if ("ready" in (w14["state"], w7["state"])) else ("warming" if "warming" in (w14["state"], w7["state"]) else "sleeping")
        return {
            "state": overall_state,
            "demo_active": demo_active,
            "demo_remaining_sec": max(0, int(demo_until - now)) if demo_active else 0,
            "warming_elapsed_sec": max(w14["warming_elapsed_sec"], w7["warming_elapsed_sec"]),
            "last_ready_ts": max(w14["last_ready_ts"], w7["last_ready_ts"]),
            "workers": {
                "14b": w14,
                "7b": w7,
            },
        }

    def get_daily_series(self, days: int = 14) -> List[Dict[str, Any]]:
        now_mono = time.monotonic()
        if days == 14 and self._series_cache is not None and (now_mono - self._series_cache_ts) < 3.0:
            return list(self._series_cache)
        now = datetime.now(tz=VN_TZ)
        dates = [(now - timedelta(days=offset)).strftime("%Y-%m-%d") for offset in range(days - 1, -1, -1)]
        day_keys = [f"day:{d}" for d in dates]
        raw_days = self._parallel_get(self._stats, day_keys, None)
        series: List[Dict[str, Any]] = []
        for d_str in dates:
            day = raw_days.get(f"day:{d_str}") or {}
            q = int(day.get("queries", 0))
            q7 = int(day.get("queries_7b", 0))
            q14 = int(day.get("queries_14b", 0))
            qc = int(day.get("queries_compare", 0))
            if q > 0 and (q7 + q14 + qc) == 0:
                q14 = q
            gpu_usd = round(q7 * 0.0010 + q14 * 0.0016 + qc * 0.0026, 4)
            series.append({
                "date": d_str,
                "queries": q,
                "queries_7b": q7,
                "queries_14b": q14,
                "queries_compare": qc,
                "estimated_gpu_usd": gpu_usd,
                "unique_ips": len(day.get("ips") or []),
                "unique_users": len(day.get("users") or []),
                "errors_429": int(day.get("errors_429", 0)),
                "errors_500": int(day.get("errors_500", 0)),
            })
        if days == 14:
            self._series_cache = list(series)
            self._series_cache_ts = now_mono
        return series

    def get_dashboard_data(self) -> Dict[str, Any]:
        if isinstance(self._stats, dict):
            cfg = self.get_config(bypass_cache=True)
            series = self.get_daily_series(14)
            users = self.list_users()
            orders = self.list_orders()
            gpu_status = self.get_gpu_status()
            stats_tail = self._parallel_get(self._stats, ["model_usage", "recent_errors", "recent_txns"], None)
        else:
            f_cfg = self._executor.submit(self.get_config, True)
            f_series = self._executor.submit(self.get_daily_series, 14)
            f_users = self._executor.submit(self.list_users)
            f_orders = self._executor.submit(self.list_orders)
            f_gpu = self._executor.submit(self.get_gpu_status)
            f_tail = self._executor.submit(self._parallel_get, self._stats, ["model_usage", "recent_errors", "recent_txns"], None)
            cfg = f_cfg.result()
            series = f_series.result()
            users = f_users.result()
            orders = f_orders.result()
            gpu_status = f_gpu.result()
            stats_tail = f_tail.result()
        today = series[-1]

        plan_dist = {PLAN_FREE: 0, PLAN_PLUS: 0, PLAN_PRO: 0}
        for u in users:
            p = str(u.get("plan") or PLAN_FREE)
            plan_dist[p] = plan_dist.get(p, 0) + 1

        usage = dict(stats_tail.get("model_usage") or {"7b": 0, "14b": 0, "compare": 0})
        u7 = int(usage.get("7b", 0))
        u14 = int(usage.get("14b", 0))
        uc = int(usage.get("compare", 0))
        u_total = max(1, u7 + u14 + uc)

        now_ts = time.time()
        approved_orders = [o for o in orders if o.get("status") == "APPROVED"]
        mrr_vnd = sum(
            int(o.get("amount_vnd") or 0)
            for o in approved_orders
            if (now_ts - float(o.get("reviewed_ts") or o.get("created_ts") or 0.0)) <= 30 * 86400.0
        )
        total_revenue_vnd = sum(int(o.get("amount_vnd") or 0) for o in approved_orders)
        total_gpu_usd = round(u7 * 0.0010 + u14 * 0.0016 + uc * 0.0026, 4)
        usd_rate = int(cfg.get("usd_to_vnd_rate", 25500))
        estimated_gpu_vnd = int(round(total_gpu_usd * usd_rate))
        gross_profit_vnd = total_revenue_vnd - estimated_gpu_vnd
        gross_margin_pct = round(100.0 * gross_profit_vnd / total_revenue_vnd, 1) if total_revenue_vnd > 0 else 0.0
        paying_users = plan_dist[PLAN_PLUS] + plan_dist[PLAN_PRO]

        return {
            "config": cfg,
            "gpu": gpu_status,
            "today": today,
            "daily_series": series,
            "recent_errors": list(reversed(stats_tail.get("recent_errors") or []))[:40],
            "recent_txns": list(reversed(stats_tail.get("recent_txns") or []))[:40],
            "plans": self.get_plan_catalog(cfg),
            "orders": orders[:60],
            "users": users,
            "user_summary": {
                "total_users": len(users),
                "active_users": sum(1 for u in users if not u["locked"]),
                "total_credits_remaining": sum(u["credits"] for u in users),
            },
            "business_analytics": {
                "plan_distribution": plan_dist,
                "paying_users": paying_users,
                "model_usage": {
                    "7b": u7,
                    "14b": u14,
                    "compare": uc,
                    "total": u7 + u14 + uc,
                    "pct_7b": round(100.0 * u7 / u_total, 1),
                    "pct_14b": round(100.0 * u14 / u_total, 1),
                    "pct_compare": round(100.0 * uc / u_total, 1),
                },
                "orders_summary": {
                    "pending": sum(1 for o in orders if o.get("status") == "PENDING"),
                    "approved": len(approved_orders),
                    "rejected": sum(1 for o in orders if o.get("status") == "REJECTED"),
                },
                "mrr_vnd": mrr_vnd,
                "total_revenue_vnd": total_revenue_vnd,
                "estimated_gpu_usd": total_gpu_usd,
                "estimated_gpu_vnd": estimated_gpu_vnd,
                "gross_profit_vnd": gross_profit_vnd,
                "gross_margin_pct": gross_margin_pct,
                "arpu_vnd": int(round(mrr_vnd / paying_users)) if paying_users > 0 else 0,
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
