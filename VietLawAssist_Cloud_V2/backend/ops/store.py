"""Operations, User Wallet, Rate-Limit, SaaS Billing & Admin Config Store."""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta
from typing import Any, Deque, Dict, List, Optional, Tuple

from .analytics import build_business_analytics, build_daily_series, build_gpu_status
from .sepay_billing import (
    SePayConfig,
    SePayWebhookPayload,
    extract_transfer_notes,
    generate_transfer_note,
    normalize_digits,
)
from .models import (
    ALL_PERMISSIONS,
    CONFIG_INT_BOUNDS,
    DEFAULT_CONFIG,
    INTERNAL_CONFIG_KEYS,
    MODEL_7B,
    MODEL_14B,
    MODEL_COMPARE,
    PERM_USE_COMPARE,
    PERM_USE_TEAM_MODELS,
    PLAN_FREE,
    PLAN_PLUS,
    PLAN_PRO,
    PORTAL_ROLES,
    ROLE_PERMISSIONS,
    ROLE_STUDENT,
    ROLE_SUPER_ADMIN,
    USERNAME_RE,
    VALID_PLANS,
    VALID_ROLES,
    VN_TZ,
    OpsError,
    UserRecord,
    sanitize_clean_text,
)
from .security import (
    check_and_hit_register_limit,
    check_user_login_lockout,
    hash_password,
    record_user_login_result,
    sign_token_v2,
    verify_admin_password_persistent,
    verify_password,
    verify_token_v2,
    vn_today_str,
)
from .storage import AtomicKVStore
from ..model_registry import RegisteredModelSpec


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _normalize_verified_email(raw: Any) -> str:
    val = str(raw or "").strip().lower()
    if not val or len(val) > 254 or any(ch in val for ch in ("\x00", "\r", "\n")) or not _EMAIL_RE.match(val):
        raise OpsError(422, "invalid_email", "Địa chỉ email không hợp lệ.")
    return val


class OpsStore:
    """Thread-safe / multi-container-safe store backed by modal.Dict or plain dict."""

    def __init__(
        self,
        config_store: Any,
        users_store: Any,
        stats_store: Any,
        admin_secret: str,
        *,
        signing_secret: Optional[str] = None,
        admin_password_hash: Optional[str] = None,
        sessions_meta_store: Optional[Any] = None,
    ) -> None:
        self._kv = AtomicKVStore(config_store, users_store, stats_store)
        self._config = config_store
        self._users = users_store
        self._stats = stats_store
        self._sessions_meta = sessions_meta_store if sessions_meta_store is not None else {}
        self._admin_secret = (admin_secret or "").encode("utf-8")
        self._admin_password_hash = (admin_password_hash or "").strip()
        self._signing_secret = (signing_secret or admin_secret or "").encode("utf-8")
        self._secret = self._signing_secret
        # Per-container sliding windows for short burst limits
        self._session_min_hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._session_hr_hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._ip_hr_hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._verify_ip_min_hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._custom_models_cache: Optional[Dict[str, Dict[str, Any]]] = None
        self._custom_models_cache_ts: float = 0.0

    # ------------------------------------------------------------------
    # Safe KV helpers (delegating to AtomicKVStore)
    # ------------------------------------------------------------------
    def _get(self, store: Any, key: str, default: Any = None) -> Any:
        return self._kv.get(store, key, default)

    def _set(self, store: Any, key: str, val: Any) -> None:
        self._kv.set(store, key, val)

    def _keys(self, store: Any) -> List[str]:
        return self._kv.keys(store)

    def _parallel_get(self, store: Any, keys: List[str], default: Any = None) -> Dict[str, Any]:
        return self._kv.parallel_get(store, keys, default)

    # ------------------------------------------------------------------
    # Config (2s RAM TTL cache)
    # ------------------------------------------------------------------
    def get_config(self, bypass_cache: bool = False) -> Dict[str, Any]:
        now = time.monotonic()
        if not bypass_cache and self._kv.cfg_cache is not None and (now - self._kv.cfg_cache_ts) < 2.0:
            return dict(self._kv.cfg_cache)
        stored = self._get(self._config, "settings", None)
        merged = dict(DEFAULT_CONFIG)
        if isinstance(stored, dict):
            merged.update(stored)
        self._kv.cfg_cache = merged
        self._kv.cfg_cache_ts = now
        return dict(merged)

    def update_config(self, patch: Dict[str, Any], *, allow_internal: bool = False) -> Dict[str, Any]:
        if not isinstance(patch, dict):
            raise OpsError(422, "invalid_config", "Dữ liệu cấu hình phải là một đối tượng JSON hợp lệ.")

        for k in patch.keys():
            if k not in DEFAULT_CONFIG:
                raise OpsError(422, "unknown_config_key", f"Khóa cấu hình không hợp lệ: '{k}'.")
            if k in INTERNAL_CONFIG_KEYS and not allow_internal:
                raise OpsError(422, "readonly_config_key", f"Không được phép chỉnh sửa trực tiếp thông số nội bộ '{k}'.")

        def _mutate(current: Any) -> Dict[str, Any]:
            cfg = dict(DEFAULT_CONFIG)
            if isinstance(current, dict):
                cfg.update(current)
            for k, v in patch.items():
                if k in CONFIG_INT_BOUNDS:
                    lo, hi = CONFIG_INT_BOUNDS[k]
                    if isinstance(v, bool) or not isinstance(v, int):
                        raise OpsError(422, "invalid_config", f"Thông số '{k}' phải là số nguyên hợp lệ.")
                    if v < lo or v > hi:
                        raise OpsError(422, "invalid_config", f"Thông số '{k}' phải nằm trong khoảng từ {lo} đến {hi}.")
                    cfg[k] = v
                elif k in INTERNAL_CONFIG_KEYS:
                    if isinstance(v, bool) or not isinstance(v, (int, float)):
                        raise OpsError(422, "invalid_config", f"Thông số '{k}' phải là số hợp lệ.")
                    fv = float(v)
                    if not math.isfinite(fv) or fv < 0.0 or fv > 4_102_444_800.0:
                        raise OpsError(422, "invalid_config", f"Giá trị thời gian '{k}' vượt ngoài ngưỡng hợp lệ.")
                    cfg[k] = fv
                elif isinstance(DEFAULT_CONFIG[k], bool):
                    if not isinstance(v, bool):
                        raise OpsError(422, "invalid_config", f"Thông số '{k}' phải là giá trị đúng/sai (boolean).")
                    cfg[k] = v

            # Cross-field consistency invariants
            if int(cfg["per_min_session"]) > int(cfg["per_hour_session"]):
                raise OpsError(422, "invalid_config_relation", "Giới hạn lượt/phút (chung) không được lớn hơn lượt/giờ (chung).")
            if int(cfg["per_hour_session"]) > int(cfg["per_hour_ip"]):
                raise OpsError(422, "invalid_config_relation", "Giới hạn lượt/giờ (chung) không được lớn hơn lượt/giờ/IP.")
            if int(cfg["per_min_session"]) > int(cfg["global_day_limit"]):
                raise OpsError(422, "invalid_config_relation", "Giới hạn lượt/phút (chung) không được lớn hơn trần lượt/ngày.")
            if int(cfg["free_min_limit"]) > int(cfg["free_hr_limit"]):
                raise OpsError(422, "invalid_config_relation", "Gói FREE: lượt/phút không được lớn hơn lượt/giờ.")
            if int(cfg["plus_min_limit"]) > int(cfg["plus_hr_limit"]):
                raise OpsError(422, "invalid_config_relation", "Gói PLUS: lượt/phút không được lớn hơn lượt/giờ.")
            if int(cfg["pro_min_limit"]) > int(cfg["pro_hr_limit"]):
                raise OpsError(422, "invalid_config_relation", "Gói PRO: lượt/phút không được lớn hơn lượt/giờ.")
            if not (bool(cfg.get("enable_7b_worker", True)) or bool(cfg.get("enable_14b_worker", True))):
                raise OpsError(422, "invalid_config_relation", "Phải bật ít nhất một mô hình nền (VietLaw 7B hoặc VietLaw 14B).")
            return cfg

        updated = self._kv.atomic_update(
            self._config, "config", "settings", _mutate, default_factory=lambda: dict(DEFAULT_CONFIG)
        )
        self._kv.cfg_cache = dict(updated)
        self._kv.cfg_cache_ts = time.monotonic()
        return dict(updated)

    # ------------------------------------------------------------------
    # HMAC Tokens (v2 with token_version) & Persistent Admin/Portal Auth
    # ------------------------------------------------------------------
    def get_admin_token_version(self) -> int:
        val = self._get(self._config, "admin_token_version", 1)
        try:
            return max(1, int(val))
        except Exception:
            return 1

    def bump_admin_token_version(self) -> int:
        def _mutate(cur: Any) -> int:
            try:
                return max(1, int(cur or 1)) + 1
            except Exception:
                return 2

        next_tv = self._kv.atomic_update(
            self._config, "config", "admin_token_version", _mutate, default_factory=lambda: 1
        )
        return int(next_tv)

    def verify_admin_password(self, password: str, ip: str = "unknown") -> None:
        lk = self._kv.key_lock("stats", f"admin_fails:{ip or 'unknown'}")
        with lk:
            verify_admin_password_persistent(
                secret=self._admin_secret,
                password=password,
                ip=ip,
                read_fails=lambda k: list(self._get(self._stats, k, []) or []),
                write_fails=lambda k, vals: self._set(self._stats, k, vals),
                password_hash=self._admin_password_hash,
            )

    def sign_user_token(self, username: str, ttl_sec: int = 86400 * 7) -> str:
        uname = (username or "").strip().lower()
        rec = self._get(self._users, uname, None) or {}
        tv = max(1, int(rec.get("token_version", 1)))
        return sign_token_v2(self._signing_secret, "user", uname, token_version=tv, ttl_sec=ttl_sec)

    def sign_portal_token(self, role: str, subject: str, token_version: int = 1, ttl_sec: int = 86400) -> str:
        return sign_token_v2(self._signing_secret, role, subject, token_version=token_version, ttl_sec=ttl_sec)

    def sign_token(self, role: str, subject: str, ttl_sec: int = 86400 * 7) -> str:
        if role == "user":
            return self.sign_user_token(subject, ttl_sec=ttl_sec)
        tv = self.get_admin_token_version() if subject == "admin" else 1
        return sign_token_v2(self._signing_secret, role, subject, token_version=tv, ttl_sec=ttl_sec)

    def verify_user_token(self, token: Optional[str]) -> Optional[Dict[str, Any]]:
        parsed = verify_token_v2(self._signing_secret, token, expected_roles=("user",))
        if parsed is None:
            return None
        _, subject, tv = parsed
        rec = self._get(self._users, subject.lower(), None)
        if not isinstance(rec, dict) or rec.get("locked"):
            return None
        if max(1, int(rec.get("token_version", 1))) != tv:
            return None
        return self._public_user(rec)

    def verify_portal_token(self, token: Optional[str]) -> Optional[Dict[str, Any]]:
        parsed = verify_token_v2(self._signing_secret, token, expected_roles=(*PORTAL_ROLES, "admin"))
        if parsed is None:
            return None
        _, subject, tv = parsed
        if subject == "admin":
            if tv != self.get_admin_token_version():
                return None
            return {
                "username": "admin",
                "role": ROLE_SUPER_ADMIN,
                "permissions": list(ROLE_PERMISSIONS[ROLE_SUPER_ADMIN]),
                "is_break_glass": True,
                "token_version": tv,
            }
        rec = self._get(self._users, subject.lower(), None)
        if not isinstance(rec, dict) or rec.get("locked"):
            return None
        role = str(rec.get("role") or ROLE_STUDENT)
        if role not in PORTAL_ROLES:
            return None
        if max(1, int(rec.get("token_version", 1))) != tv:
            return None
        return {
            "username": rec["username"],
            "auth_provider": str(rec.get("auth_provider") or "local"),
            "email": rec.get("email") or None,
            "has_password": bool(rec.get("has_password", bool(rec.get("password_hash")))),
            "role": role,
            "permissions": self._effective_permissions(rec),
            "is_break_glass": False,
            "token_version": tv,
        }

    def verify_token(self, token: Optional[str], expected_role: Optional[str] = None) -> Optional[Tuple[str, str]]:
        if expected_role == "user":
            user = self.verify_user_token(token)
            return ("user", user["username"]) if user is not None else None
        if expected_role == "admin":
            actor = self.verify_portal_token(token)
            return (actor["role"], actor["username"]) if actor is not None else None
        parsed = verify_token_v2(self._signing_secret, token, expected_roles=(expected_role,) if expected_role else None)
        return (parsed[0], parsed[1]) if parsed is not None else None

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
                "badge": "Chuyên sâu / Pro",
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

    def _apply_expiry_in_memory(self, record: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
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
        return record, changed

    def _normalize_and_check_expiry(self, record: Dict[str, Any]) -> Dict[str, Any]:
        record, changed = self._apply_expiry_in_memory(record)
        if changed and record.get("username"):
            uname = str(record["username"]).lower()
            with self._kv.key_lock("users", uname):
                self._set(self._users, uname, record)
        return record

    def _effective_permissions(self, rec: Dict[str, Any]) -> List[str]:
        role = str(rec.get("role") or ROLE_STUDENT)
        if role not in VALID_ROLES:
            role = ROLE_STUDENT
        base = list(ROLE_PERMISSIONS.get(role, ()))
        extra = [str(p) for p in (rec.get("permissions") or []) if p]
        return list(dict.fromkeys([*base, *extra]))

    def _public_user(self, record: Dict[str, Any]) -> Dict[str, Any]:
        rec = self._normalize_and_check_expiry(record)
        plan = str(rec.get("plan") or PLAN_FREE)
        role = str(rec.get("role") or ROLE_STUDENT)
        if role not in VALID_ROLES:
            role = ROLE_STUDENT
        exp = float(rec.get("plan_expires_at") or 0.0)
        exp_iso = (
            datetime.fromtimestamp(exp, tz=VN_TZ).isoformat(timespec="seconds")
            if exp > 0.0
            else None
        )
        caps = self.get_plan_catalog().get(plan, self.get_plan_catalog()[PLAN_FREE])
        uname = str(rec["username"]).lower()
        provider = str(rec.get("auth_provider") or "local")
        email_val = rec.get("email") or None
        is_verified = bool(rec.get("email_verified", False)) or (provider == "google" and bool(email_val))
        pending_email: Optional[str] = None
        otp_rec = self._get(self._stats, f"email_otp:{uname}", None)
        if isinstance(otp_rec, dict) and float(otp_rec.get("exp") or 0.0) > time.time():
            pe = str(otp_rec.get("pending_email") or "").strip().lower()
            if pe:
                pending_email = pe
        return {
            "username": rec["username"],
            "auth_provider": provider,
            "email": email_val,
            "email_verified": is_verified,
            "email_verified_at": rec.get("email_verified_at") or None,
            "pending_email": pending_email,
            "has_password": bool(rec.get("has_password", bool(rec.get("password_hash")))),
            "role": role,
            "permissions": self._effective_permissions(rec),
            "token_version": max(1, int(rec.get("token_version", 1))),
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
        if not password or not password.strip() or len(password) < 6 or len(password) > 128:
            raise OpsError(422, "invalid_password", "Mật khẩu phải dài 6–128 ký tự và không chỉ gồm khoảng trắng.")
        if any(ch in password for ch in ("\x00", "\r", "\n")):
            raise OpsError(422, "invalid_password", "Mật khẩu chứa ký tự điều khiển không hợp lệ.")
        return uname

    def register_user(self, username: str, password: str, *, ip: str = "unknown") -> Dict[str, Any]:
        cfg = self.get_config()
        if not cfg.get("allow_self_register", True):
            raise OpsError(403, "register_disabled", "Admin đã tạm tắt tính năng tự đăng ký. Vui lòng liên hệ Admin cấp tài khoản.")
        uname = self._validate_credentials(username, password)
        if ip and ip != "unknown":
            with self._kv.key_lock("stats", f"register_ip:{ip}"):
                check_and_hit_register_limit(
                    ip=ip,
                    limit_per_hour=int(cfg.get("register_ip_hr_limit", 5)),
                    read_hits=lambda k: list(self._get(self._stats, k, []) or []),
                    write_hits=lambda k, vals: self._set(self._stats, k, vals),
                )
        with self._kv.key_lock("users", uname):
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
            record = UserRecord(
                username=uname,
                password_hash=hash_password(password),
                role=ROLE_STUDENT,
                permissions=[],
                token_version=1,
                plan=PLAN_FREE,
                plan_expires_at=0.0,
                credits=bonus,
                total_used=0,
                locked=False,
                created_at=now_iso,
                last_active_at=now_iso,
                transactions=txns,
                invoices=[],
            ).to_dict(version=1)
            self._set(self._users, uname, record)
            return self._public_user(record)

    def create_user_by_admin(
        self,
        username: str,
        password: str,
        initial_credits: int = 10,
        note: str = "Admin tạo tài khoản",
        *,
        actor: str = "admin",
        role: str = ROLE_STUDENT,
    ) -> Dict[str, Any]:
        uname = self._validate_credentials(username, password)
        if role not in VALID_ROLES:
            raise OpsError(422, "invalid_role", "Vai trò được chọn không hợp lệ. Vui lòng chọn Học viên, Giảng viên đánh giá, Thành viên nhóm hoặc Quản trị viên.")
        try:
            clean_note = sanitize_clean_text(note or "Admin tạo tài khoản", max_length=120) or "Admin tạo tài khoản"
        except ValueError as exc:
            raise OpsError(422, "invalid_note", str(exc)) from exc
        with self._kv.key_lock("users", uname):
            if self._get(self._users, uname, None) is not None:
                raise OpsError(409, "username_exists", "Tên tài khoản này đã tồn tại.")
            credits = max(0, min(10000, int(initial_credits)))
            now_iso = datetime.now(tz=VN_TZ).isoformat(timespec="seconds")
            txns = [{
                "ts": now_iso,
                "delta": credits,
                "balance_after": credits,
                "actor": actor,
                "note": clean_note,
            }]
            record = UserRecord(
                username=uname,
                password_hash=hash_password(password),
                role=role,
                permissions=[],
                token_version=1,
                plan=PLAN_FREE,
                plan_expires_at=0.0,
                credits=credits,
                total_used=0,
                locked=False,
                created_at=now_iso,
                last_active_at=None,
                transactions=txns,
                invoices=[],
            ).to_dict(version=1)
            self._set(self._users, uname, record)
            return self._public_user(record)

    def authenticate_user(self, username: str, password: str, *, ip: str = "unknown") -> Dict[str, Any]:
        uname = (username or "").strip().lower()
        lk = self._kv.key_lock("stats", f"login_bf:{ip or 'unknown'}")
        with lk:
            check_user_login_lockout(
                username=uname,
                ip=ip,
                read_fails=lambda k: list(self._get(self._stats, k, []) or []),
                write_fails=lambda k, vals: self._set(self._stats, k, vals),
            )
            record = self._get(self._users, uname, None)
            if record is None or not verify_password(password, record.get("password_hash", "")):
                record_user_login_result(
                    username=uname,
                    ip=ip,
                    success=False,
                    read_fails=lambda k: list(self._get(self._stats, k, []) or []),
                    write_fails=lambda k, vals: self._set(self._stats, k, vals),
                )
                raise OpsError(401, "invalid_credentials", "Sai tên tài khoản hoặc mật khẩu.")
            if record.get("locked"):
                raise OpsError(403, "account_locked", "Tài khoản này đã bị khóa bởi quản trị viên.")
            record_user_login_result(
                username=uname,
                ip=ip,
                success=True,
                read_fails=lambda k: list(self._get(self._stats, k, []) or []),
                write_fails=lambda k, vals: self._set(self._stats, k, vals),
            )
            return self._public_user(record)

    def authenticate_portal_user(
        self, username: Optional[str], password: str, *, ip: str = "unknown"
    ) -> Dict[str, Any]:
        uname = (username or "").strip().lower()
        if uname:
            user = self.authenticate_user(uname, password, ip=ip)
            role = str(user.get("role") or ROLE_STUDENT)
            if role not in PORTAL_ROLES:
                raise OpsError(
                    403,
                    "portal_access_denied",
                    "Tài khoản này không có quyền truy cập bảng quản trị/nghiên cứu.",
                )
            return {
                "username": user["username"],
                "role": role,
                "permissions": list(user.get("permissions") or []),
                "is_break_glass": False,
                "token_version": int(user.get("token_version") or 1),
            }
        self.verify_admin_password(password, ip=ip)
        return {
            "username": "admin",
            "role": ROLE_SUPER_ADMIN,
            "permissions": list(ROLE_PERMISSIONS[ROLE_SUPER_ADMIN]),
            "is_break_glass": True,
            "token_version": self.get_admin_token_version(),
        }

    def authenticate_or_register_google_user(
        self,
        *,
        google_sub: str,
        email: str,
        display_name: str = "",
        ip: str = "unknown",
    ) -> Tuple[Dict[str, Any], bool]:
        """Authenticate existing Google user by google_sub or register a strictly isolated new account."""
        _ = display_name  # Reserved for future profile metadata; never trusted for username/merge.
        sub = (google_sub or "").strip()
        clean_email = (email or "").strip().lower()
        if not sub or not clean_email or "@" not in clean_email:
            raise OpsError(422, "invalid_google_identity", "Thông tin định danh Google không hợp lệ.")

        sub_key = f"google_sub:{sub}"
        with self._kv.key_lock("stats", sub_key):
            existing_uname = self._get(self._stats, sub_key, None)
            if isinstance(existing_uname, str) and existing_uname.strip():
                uname = existing_uname.strip().lower()
                existing_rec = self._get(self._users, uname, None)
                if isinstance(existing_rec, dict):
                    if existing_rec.get("locked"):
                        raise OpsError(403, "account_locked", "Tài khoản này đã bị khóa bởi quản trị viên.")

                    def _touch(cur: Any) -> Dict[str, Any]:
                        if cur is None:
                            raise OpsError(404, "user_not_found", f"Không tìm thấy tài khoản '{uname}'.")
                        now_iso = datetime.now(tz=VN_TZ).isoformat(timespec="seconds")
                        cur["last_active_at"] = now_iso
                        cur["email"] = clean_email
                        cur["email_verified"] = True
                        if not cur.get("email_verified_at"):
                            cur["email_verified_at"] = now_iso
                        cur["auth_provider"] = str(cur.get("auth_provider") or "google")
                        cur["google_sub"] = sub
                        return cur

                    updated = self._kv.atomic_update(self._users, "users", uname, _touch)
                    with self._kv.key_lock("stats", f"email_owner:{clean_email}"):
                        self._set(self._stats, f"email_owner:{clean_email}", uname)
                    return self._public_user(updated), False

            cfg = self.get_config()
            if not cfg.get("allow_self_register", True):
                raise OpsError(
                    403,
                    "register_disabled",
                    "Admin đã tạm tắt tính năng tự đăng ký. Vui lòng liên hệ Admin cấp tài khoản.",
                )

            if ip and ip != "unknown":
                with self._kv.key_lock("stats", f"register_ip:{ip}"):
                    check_and_hit_register_limit(
                        ip=ip,
                        limit_per_hour=int(cfg.get("register_ip_hr_limit", 5)),
                        read_hits=lambda k: list(self._get(self._stats, k, []) or []),
                        write_hits=lambda k, vals: self._set(self._stats, k, vals),
                    )

            prefix = clean_email.split("@", 1)[0].lower()
            base = re.sub(r"[^a-z0-9_.-]+", "_", prefix)
            base = re.sub(r"_+", "_", base).strip("_.-")
            if len(base) < 3:
                sub_tail = re.sub(r"[^a-z0-9]", "", sub.lower())[:6] or "acc"
                base = f"{base or 'user'}_{sub_tail}"
            base = base[:24].strip("_.-")
            if not USERNAME_RE.match(base):
                base = f"guser_{secrets.token_hex(4)}"

            bonus = int(cfg.get("signup_bonus_credits", 5))
            now_iso = datetime.now(tz=VN_TZ).isoformat(timespec="seconds")
            txns = []
            if bonus > 0:
                txns.append({
                    "ts": now_iso,
                    "delta": bonus,
                    "balance_after": bonus,
                    "actor": "system",
                    "note": "Quà tặng đăng ký mới qua Google",
                })

            for suffix_idx in range(1, 200):
                if suffix_idx == 1:
                    candidate = base
                else:
                    suffix = f"_{suffix_idx}"
                    candidate = f"{base[: 32 - len(suffix)]}{suffix}"
                if not USERNAME_RE.match(candidate):
                    continue
                with self._kv.key_lock("users", candidate):
                    if self._get(self._users, candidate, None) is not None:
                        continue
                    record = UserRecord(
                        username=candidate,
                        password_hash="",
                        auth_provider="google",
                        google_sub=sub,
                        email=clean_email,
                        email_verified=True,
                        email_verified_at=now_iso,
                        has_password=False,
                        role=ROLE_STUDENT,
                        permissions=[],
                        token_version=1,
                        plan=PLAN_FREE,
                        plan_expires_at=0.0,
                        credits=bonus,
                        total_used=0,
                        locked=False,
                        created_at=now_iso,
                        last_active_at=now_iso,
                        transactions=txns,
                        invoices=[],
                    ).to_dict(version=1)
                    self._set(self._users, candidate, record)
                    self._set(self._stats, sub_key, candidate)
                    return self._public_user(record), True

            raise OpsError(409, "username_exists", "Không thể tạo tên tài khoản tự động. Vui lòng thử lại.")

    def change_user_password(self, username: str, current_password: Optional[str], new_password: str) -> Dict[str, Any]:
        uname = (username or "").strip().lower()
        if not new_password or not new_password.strip() or len(new_password) < 6 or len(new_password) > 128:
            raise OpsError(422, "invalid_password", "Mật khẩu mới phải dài 6–128 ký tự và không chỉ gồm khoảng trắng.")
        if any(ch in new_password for ch in ("\x00", "\r", "\n")):
            raise OpsError(422, "invalid_password", "Mật khẩu mới chứa ký tự điều khiển không hợp lệ.")

        def _mutate(record: Any) -> Dict[str, Any]:
            if record is None:
                raise OpsError(404, "user_not_found", f"Không tìm thấy tài khoản '{uname}'.")
            currently_has_password = bool(record.get("has_password", bool(record.get("password_hash")))) and bool(record.get("password_hash"))
            if currently_has_password:
                if not current_password or not verify_password(current_password, record.get("password_hash", "")):
                    raise OpsError(401, "invalid_credentials", "Mật khẩu hiện tại không đúng.")
                if current_password == new_password:
                    raise OpsError(422, "same_password", "Mật khẩu mới phải khác mật khẩu hiện tại.")
                note = "Đổi mật khẩu (thu hồi mọi phiên cũ)"
            else:
                note = "Thiết lập mật khẩu nội bộ lần đầu"
            record["password_hash"] = hash_password(new_password)
            record["has_password"] = True
            record["token_version"] = max(1, int(record.get("token_version", 1))) + 1
            now_iso = datetime.now(tz=VN_TZ).isoformat(timespec="seconds")
            txns = list(record.get("transactions") or [])
            txns.append({
                "ts": now_iso,
                "delta": 0,
                "balance_after": int(record.get("credits", 0)),
                "actor": uname,
                "note": note,
            })
            record["transactions"] = txns[-30:]
            return record

        updated = self._kv.atomic_update(self._users, "users", uname, _mutate)
        return self._public_user(updated)

    def _find_verified_email_owner(self, clean_email: str) -> Optional[str]:
        eo_key = f"email_owner:{clean_email}"
        owner = str(self._get(self._stats, eo_key, "") or "").strip().lower()
        if owner:
            rec = self._get(self._users, owner, None)
            if isinstance(rec, dict) and str(rec.get("email") or "").strip().lower() == clean_email:
                is_v = bool(rec.get("email_verified", False)) or (str(rec.get("auth_provider") or "local") == "google")
                if is_v:
                    return owner
        for k in self._keys(self._users):
            rec = self._get(self._users, k, None)
            if not isinstance(rec, dict):
                continue
            if str(rec.get("email") or "").strip().lower() == clean_email:
                is_v = bool(rec.get("email_verified", False)) or (str(rec.get("auth_provider") or "local") == "google")
                if is_v:
                    return str(rec.get("username") or k).strip().lower()
        return None

    def _hash_email_otp(self, uname: str, clean_email: str, otp: str) -> str:
        msg = f"email_otp:v1:{uname}:{clean_email}:{otp}".encode("utf-8")
        return hmac.new(self._signing_secret, msg, hashlib.sha256).hexdigest()

    def request_email_verification(
        self,
        username: str,
        new_email: str,
        *,
        current_password: Optional[str] = None,
        ip: str = "unknown",
        now_ts: Optional[float] = None,
    ) -> Tuple[str, Dict[str, Any]]:
        uname = (username or "").strip().lower()
        clean_email = _normalize_verified_email(new_email)
        now = float(now_ts) if now_ts is not None else time.time()

        rec = self._get(self._users, uname, None)
        if not isinstance(rec, dict):
            raise OpsError(404, "user_not_found", f"Không tìm thấy tài khoản '{uname}'.")
        if rec.get("locked"):
            raise OpsError(403, "account_locked", "Tài khoản này đã bị khóa.")

        provider = str(rec.get("auth_provider") or "local")
        if provider == "google":
            raise OpsError(400, "google_email_managed", "Tài khoản Google sử dụng email từ Google và không thể đổi tại đây.")

        cur_email = str(rec.get("email") or "").strip().lower()
        is_verified = bool(rec.get("email_verified", False))
        if is_verified and cur_email == clean_email:
            raise OpsError(400, "email_already_verified", "Email này đã được xác thực trên tài khoản của bạn.")

        has_pw = bool(rec.get("has_password", bool(rec.get("password_hash"))))
        if is_verified and has_pw:
            pw = current_password or ""
            if not pw or not verify_password(pw, str(rec.get("password_hash") or "")):
                raise OpsError(401, "invalid_password", "Mật khẩu hiện tại không đúng. Vui lòng nhập mật khẩu để đổi email đã xác thực.")

        owner = self._find_verified_email_owner(clean_email)
        if owner and owner != uname:
            raise OpsError(409, "email_in_use", "Email này đã được xác thực và gắn với một tài khoản khác.")

        otp_key = f"email_otp:{uname}"
        with self._kv.key_lock("stats", otp_key):
            prev = self._get(self._stats, otp_key, None)
            if isinstance(prev, dict):
                last_sent = float(prev.get("last_sent_ts") or 0.0)
                if now - last_sent < 60.0:
                    wait_s = max(1, int(round(60.0 - (now - last_sent))))
                    raise OpsError(429, "otp_cooldown", f"Vui lòng đợi {wait_s} giây trước khi yêu cầu gửi lại mã OTP.")

            with self._kv.key_lock("stats", f"email_otp_hits:u:{uname}"):
                u_hits = [float(t) for t in (self._get(self._stats, f"email_otp_hits:u:{uname}", []) or []) if now - float(t) < 3600.0]
                if len(u_hits) >= 5:
                    raise OpsError(429, "otp_rate_limited", "Bạn đã gửi quá 5 yêu cầu mã OTP trong 1 giờ. Vui lòng thử lại sau.")
                u_hits.append(now)
                self._set(self._stats, f"email_otp_hits:u:{uname}", u_hits)

            if ip and ip != "unknown":
                with self._kv.key_lock("stats", f"email_otp_hits:ip:{ip}"):
                    ip_hits = [float(t) for t in (self._get(self._stats, f"email_otp_hits:ip:{ip}", []) or []) if now - float(t) < 3600.0]
                    if len(ip_hits) >= 10:
                        raise OpsError(429, "otp_rate_limited", "Quá nhiều yêu cầu gửi mã OTP từ địa chỉ mạng này. Vui lòng thử lại sau.")
                    ip_hits.append(now)
                    self._set(self._stats, f"email_otp_hits:ip:{ip}", ip_hits)

            otp = f"{secrets.randbelow(1_000_000):06d}"
            self._set(
                self._stats,
                otp_key,
                {
                    "pending_email": clean_email,
                    "otp_hash": self._hash_email_otp(uname, clean_email, otp),
                    "exp": now + 600.0,
                    "last_sent_ts": now,
                    "attempts": 0,
                    "max_attempts": 5,
                },
            )
        return otp, {"pending_email": clean_email, "expires_in_sec": 600, "cooldown_sec": 60}

    def clear_pending_email_otp(self, username: str) -> None:
        uname = (username or "").strip().lower()
        with self._kv.key_lock("stats", f"email_otp:{uname}"):
            try:
                del self._stats[f"email_otp:{uname}"]
            except KeyError:
                pass

    def confirm_email_verification(
        self,
        username: str,
        otp: str,
        *,
        now_ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        uname = (username or "").strip().lower()
        code = (otp or "").strip()
        if not re.match(r"^\d{6}$", code):
            raise OpsError(422, "invalid_otp", "Mã OTP phải gồm đúng 6 chữ số.")
        now = float(now_ts) if now_ts is not None else time.time()

        otp_key = f"email_otp:{uname}"
        with self._kv.key_lock("stats", otp_key):
            rec_otp = self._get(self._stats, otp_key, None)
            if not isinstance(rec_otp, dict) or float(rec_otp.get("exp") or 0.0) < now:
                try:
                    del self._stats[otp_key]
                except KeyError:
                    pass
                raise OpsError(400, "otp_expired", "Mã OTP không tồn tại hoặc đã hết hạn. Vui lòng yêu cầu gửi lại mã mới.")

            attempts = int(rec_otp.get("attempts") or 0)
            max_attempts = int(rec_otp.get("max_attempts") or 5)
            if attempts >= max_attempts:
                try:
                    del self._stats[otp_key]
                except KeyError:
                    pass
                raise OpsError(429, "otp_too_many_attempts", "Bạn đã nhập sai mã OTP quá 5 lần. Vui lòng yêu cầu gửi mã mới.")

            pending_email = str(rec_otp.get("pending_email") or "").strip().lower()
            expected_hash = str(rec_otp.get("otp_hash") or "")
            actual_hash = self._hash_email_otp(uname, pending_email, code)
            if not expected_hash or not hmac.compare_digest(actual_hash, expected_hash):
                attempts += 1
                if attempts >= max_attempts:
                    try:
                        del self._stats[otp_key]
                    except KeyError:
                        pass
                    raise OpsError(429, "otp_too_many_attempts", "Bạn đã nhập sai mã OTP 5 lần. Mã hiện tại đã bị hủy, vui lòng gửi lại mã mới.")
                rec_otp["attempts"] = attempts
                self._set(self._stats, otp_key, rec_otp)
                rem = max_attempts - attempts
                raise OpsError(400, "invalid_otp", f"Mã OTP không đúng (còn {rem} lần thử).")

            with self._kv.key_lock("stats", f"email_owner:{pending_email}"):
                owner = self._find_verified_email_owner(pending_email)
                if owner and owner != uname:
                    raise OpsError(409, "email_in_use", "Email này vừa được xác thực trên một tài khoản khác.")

                old_email_captured = ""

                def _mutate_user(cur: Any) -> Dict[str, Any]:
                    nonlocal old_email_captured
                    if cur is None:
                        raise OpsError(404, "user_not_found", f"Không tìm thấy tài khoản '{uname}'.")
                    old_email_captured = str(cur.get("email") or "").strip().lower()
                    now_iso = datetime.now(tz=VN_TZ).isoformat(timespec="seconds")
                    cur["email"] = pending_email
                    cur["email_verified"] = True
                    cur["email_verified_at"] = now_iso
                    txns = list(cur.get("transactions") or [])
                    txns.append({
                        "ts": now_iso,
                        "delta": 0,
                        "balance_after": int(cur.get("credits", 0)),
                        "actor": uname,
                        "note": "Xác thực email thành công",
                    })
                    cur["transactions"] = txns[-30:]
                    return cur

                updated = self._kv.atomic_update(self._users, "users", uname, _mutate_user)
                self._set(self._stats, f"email_owner:{pending_email}", uname)
                if old_email_captured and old_email_captured != pending_email:
                    old_eo_key = f"email_owner:{old_email_captured}"
                    if str(self._get(self._stats, old_eo_key, "") or "").strip().lower() == uname:
                        try:
                            del self._stats[old_eo_key]
                        except KeyError:
                            pass

            try:
                del self._stats[otp_key]
            except KeyError:
                pass
            return self._public_user(updated)

    def revoke_user_sessions(
        self, username: str, *, actor: str = "user", note: str = "Đăng xuất mọi thiết bị"
    ) -> Dict[str, Any]:
        uname = (username or "").strip().lower()

        def _mutate(record: Any) -> Dict[str, Any]:
            if record is None:
                raise OpsError(404, "user_not_found", f"Không tìm thấy tài khoản '{uname}'.")
            record["token_version"] = max(1, int(record.get("token_version", 1))) + 1
            now_iso = datetime.now(tz=VN_TZ).isoformat(timespec="seconds")
            txns = list(record.get("transactions") or [])
            txns.append({
                "ts": now_iso,
                "delta": 0,
                "balance_after": int(record.get("credits", 0)),
                "actor": actor,
                "note": note[:120],
            })
            record["transactions"] = txns[-30:]
            return record

        updated = self._kv.atomic_update(self._users, "users", uname, _mutate)
        return self._public_user(updated)

    def set_user_role(
        self,
        username: str,
        role: str,
        *,
        actor: str = "admin",
        permissions: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        uname = (username or "").strip().lower()
        norm_role = (role or "").strip().lower()
        if norm_role not in VALID_ROLES:
            raise OpsError(422, "invalid_role", "Vai trò được chọn không hợp lệ. Vui lòng chọn Học viên, Giảng viên đánh giá, Thành viên nhóm hoặc Quản trị viên.")
        clean_perms: Optional[List[str]] = None
        if permissions is not None:
            invalid_p = [str(p) for p in permissions if str(p) not in ALL_PERMISSIONS]
            if invalid_p:
                raise OpsError(422, "invalid_permission", f"Quyền không hợp lệ: {', '.join(invalid_p[:5])}.")
            clean_perms = list(dict.fromkeys(str(p) for p in permissions))

        def _mutate(record: Any) -> Dict[str, Any]:
            if record is None:
                raise OpsError(404, "user_not_found", f"Không tìm thấy tài khoản '{uname}'.")
            record["role"] = norm_role
            if clean_perms is not None:
                record["permissions"] = clean_perms
            record["token_version"] = max(1, int(record.get("token_version", 1))) + 1
            now_iso = datetime.now(tz=VN_TZ).isoformat(timespec="seconds")
            txns = list(record.get("transactions") or [])
            txns.append({
                "ts": now_iso,
                "delta": 0,
                "balance_after": int(record.get("credits", 0)),
                "actor": actor,
                "note": f"Cập nhật vai trò -> {norm_role}",
            })
            record["transactions"] = txns[-30:]
            return record

        updated = self._kv.atomic_update(self._users, "users", uname, _mutate)
        return self._public_user(updated)

    def get_user(self, username: str) -> Optional[Dict[str, Any]]:
        uname = (username or "").strip().lower()
        record = self._get(self._users, uname, None)
        return self._public_user(record) if record is not None else None

    def list_users(self, query: str = "") -> List[Dict[str, Any]]:
        q = (query or "").strip().lower()
        now = time.monotonic()
        if self._kv.users_cache is not None and (now - self._kv.users_cache_ts) < 4.0:
            all_users = self._kv.users_cache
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
            self._kv.users_cache = all_users
            self._kv.users_cache_ts = now
        if not q:
            return list(all_users)
        return [
            u
            for u in all_users
            if q in str(u.get("username") or "").lower()
            or q in str(u.get("email") or "").lower()
        ]

    def _append_recent_txn(self, txn: Dict[str, Any]) -> None:
        def _mutate_ledger(ledger: Any) -> List[Dict[str, Any]]:
            items = list(ledger or [])
            items.append(txn)
            return items[-200:]

        self._kv.atomic_update(
            self._stats, "stats", "recent_txns", _mutate_ledger, default_factory=list
        )

    def adjust_credits(self, username: str, delta: int, actor: str = "admin", note: str = "") -> Dict[str, Any]:
        uname = (username or "").strip().lower()
        delta_int = int(delta)
        if delta_int == 0:
            raise OpsError(422, "invalid_delta", "Số lượt điều chỉnh phải khác 0.")
        try:
            clean_note = sanitize_clean_text(note, max_length=120)
        except ValueError as exc:
            raise OpsError(422, "invalid_note", str(exc)) from exc
        captured_txn: Optional[Dict[str, Any]] = None

        def _mutate(record: Any) -> Dict[str, Any]:
            nonlocal captured_txn
            if record is None:
                raise OpsError(404, "user_not_found", f"Không tìm thấy tài khoản '{uname}'.")
            old_bal = int(record.get("credits", 0))
            new_bal = max(0, old_bal + delta_int)
            actual_delta = new_bal - old_bal
            now_iso = datetime.now(tz=VN_TZ).isoformat(timespec="seconds")
            captured_txn = {
                "ts": now_iso,
                "username": uname,
                "delta": actual_delta,
                "balance_after": new_bal,
                "actor": actor,
                "note": (clean_note or ("Nạp lượt" if actual_delta >= 0 else "Trừ lượt"))[:120],
            }
            txns = list(record.get("transactions") or [])
            txns.append(captured_txn)
            record["credits"] = new_bal
            record["transactions"] = txns[-30:]
            return record

        updated = self._kv.atomic_update(self._users, "users", uname, _mutate)
        if captured_txn is not None:
            self._append_recent_txn(captured_txn)
        return self._public_user(updated)

    def resolve_action_cost(
        self,
        username: str,
        requested_action: Optional[str],
        *,
        is_admin: bool = False,
    ) -> Tuple[str, int, str]:
        uname = (username or "").strip().lower()
        record = self._get(self._users, uname, None)
        if record is None:
            raise OpsError(401, "auth_required", "Phiên đăng nhập không còn hợp lệ. Vui lòng đăng nhập lại.")
        if record.get("locked"):
            raise OpsError(403, "account_locked", "Tài khoản của bạn đã bị khóa.")

        rec = self._normalize_and_check_expiry(record)
        plan = str(rec.get("plan") or PLAN_FREE)
        perms = set(self._effective_permissions(rec))
        cfg = self.get_config()
        catalog = self.get_plan_catalog(cfg)
        caps = catalog[plan]

        raw = (requested_action or "").strip().lower()
        if raw in ("", "auto", "cloud-v2", "default"):
            action = str(caps["default_model"])
            if action == MODEL_14B and not cfg.get("enable_14b_worker", True) and cfg.get("enable_7b_worker", True):
                action = MODEL_7B
        elif raw in ("7b", "vietlaw-7b", "vietlaw-m4-v2", "m4"):
            action = MODEL_7B
        elif raw in ("14b", "vietlaw-14b", "vietlaw-m5-14b", "m5"):
            action = MODEL_14B
        elif raw in ("compare", "ab", "a/b"):
            action = MODEL_COMPARE
        else:
            custom_spec = self.get_custom_model(raw, include_secrets=False)
            if custom_spec is None:
                raise OpsError(422, "invalid_model_type", "Mô hình hoặc chế độ bạn chọn hiện không khả dụng.")
            if not custom_spec.get("enabled", True):
                raise OpsError(503, "model_disabled", f"Mô hình '{custom_spec.get('label', raw)}' đang tạm tắt bởi quản trị viên.")
            vis = str(custom_spec.get("visibility") or "pro_admin")
            can_team = is_admin or (PERM_USE_TEAM_MODELS in perms)
            if vis == "admin_only" and not is_admin:
                raise OpsError(
                    403,
                    "plan_upgrade_required",
                    "Mô hình này chỉ dành cho quản trị viên.",
                )
            if vis == "pro_admin" and not (can_team or plan == PLAN_PRO):
                raise OpsError(
                    403,
                    "plan_upgrade_required",
                    "Mô hình nghiên cứu của nhóm chỉ mở cho tài khoản PRO hoặc Quản trị viên. Vui lòng nâng cấp gói PRO.",
                )
            return plan, max(1, int(custom_spec.get("credit_cost", 1))), str(custom_spec["id"])

        if action == MODEL_7B and not cfg.get("enable_7b_worker", True):
            raise OpsError(503, "model_disabled", "Mô hình 7B Tiêu chuẩn đang tạm tắt bởi quản trị viên.")
        if action == MODEL_14B and not cfg.get("enable_14b_worker", True):
            raise OpsError(503, "model_disabled", "Mô hình 14B Chuyên sâu đang tạm tắt bởi quản trị viên.")
        if action == MODEL_COMPARE:
            if not cfg.get("enable_ab_compare", True) or not cfg.get("enable_7b_worker", True) or not cfg.get("enable_14b_worker", True):
                raise OpsError(503, "model_disabled", "Tính năng So sánh A/B 7B vs 14B đang tạm tắt bởi quản trị viên.")

        if action == MODEL_14B and MODEL_14B not in caps["allowed_models"] and (PERM_USE_COMPARE not in perms):
            raise OpsError(
                403,
                "plan_upgrade_required",
                "Gói FREE chỉ hỗ trợ VietLaw 7B Tiêu chuẩn. Vui lòng nâng cấp PLUS hoặc PRO để dùng VietLaw 14B Chuyên sâu.",
            )
        if action == MODEL_COMPARE and not (caps["allow_compare"] or (PERM_USE_COMPARE in perms)):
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
        cost_int = max(1, int(cost))

        def _mutate(record: Any) -> Dict[str, Any]:
            if record is None:
                raise OpsError(401, "auth_required", "Phiên đăng nhập không còn hợp lệ. Vui lòng đăng nhập lại.")
            if record.get("locked"):
                raise OpsError(403, "account_locked", "Tài khoản của bạn đã bị khóa.")
            record, _ = self._apply_expiry_in_memory(record)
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
            return record

        updated = self._kv.atomic_update(self._users, "users", uname, _mutate)
        return self._public_user(updated)

    def refund_credit(self, username: str, cost: int = 1, note: str = "Hoàn lượt do lỗi hệ thống") -> None:
        uname = (username or "").strip().lower()
        cost_int = max(1, int(cost))

        def _mutate(record: Any) -> Any:
            if record is None:
                return None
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
            return record

        with self._kv.key_lock("users", uname):
            if self._get(self._users, uname, None) is None:
                return
            self._kv.atomic_update(self._users, "users", uname, _mutate)

    def update_user(
        self,
        username: str,
        *,
        locked: Optional[bool] = None,
        new_password: Optional[str] = None,
        actor: str = "admin",
    ) -> Dict[str, Any]:
        uname = (username or "").strip().lower()

        def _mutate(record: Any) -> Dict[str, Any]:
            if record is None:
                raise OpsError(404, "user_not_found", f"Không tìm thấy tài khoản '{uname}'.")
            bump_tv = False
            if locked is not None:
                record["locked"] = bool(locked)
                if locked:
                    bump_tv = True
            if new_password is not None:
                if not new_password.strip() or len(new_password) < 6 or len(new_password) > 128:
                    raise OpsError(422, "invalid_password", "Mật khẩu mới phải dài 6–128 ký tự và không chỉ gồm khoảng trắng.")
                if any(ch in new_password for ch in ("\x00", "\r", "\n")):
                    raise OpsError(422, "invalid_password", "Mật khẩu mới chứa ký tự điều khiển không hợp lệ.")
                record["password_hash"] = hash_password(new_password)
                record["has_password"] = True
                bump_tv = True
            if bump_tv:
                record["token_version"] = max(1, int(record.get("token_version", 1))) + 1
                now_iso = datetime.now(tz=VN_TZ).isoformat(timespec="seconds")
                txns = list(record.get("transactions") or [])
                txns.append({
                    "ts": now_iso,
                    "delta": 0,
                    "balance_after": int(record.get("credits", 0)),
                    "actor": actor,
                    "note": "Thu hồi phiên đăng nhập (khóa/đặt lại mật khẩu)",
                })
                record["transactions"] = txns[-30:]
            return record

        updated = self._kv.atomic_update(self._users, "users", uname, _mutate)
        return self._public_user(updated)

    def delete_user(
        self,
        username: str,
        *,
        actor: str = "admin",
        actor_is_break_glass: bool = False,
    ) -> Dict[str, Any]:
        uname = (username or "").strip().lower()
        actor_norm = (actor or "").strip().lower()
        if not uname:
            raise OpsError(422, "invalid_username", "Tên tài khoản không hợp lệ.")
        if uname == actor_norm:
            raise OpsError(400, "cannot_delete_self", "Không thể tự xóa tài khoản đang đăng nhập.")

        prev_plan = PLAN_FREE
        prev_credits = 0
        with self._kv.key_lock("users", uname):
            record = self._get(self._users, uname, None)
            if not isinstance(record, dict):
                raise OpsError(404, "user_not_found", f"Không tìm thấy tài khoản '{uname}'.")
            if str(record.get("role") or ROLE_STUDENT) == ROLE_SUPER_ADMIN and not actor_is_break_glass:
                all_keys = [str(k) for k in self._keys(self._users)]
                raw_map = self._parallel_get(self._users, all_keys, None)
                active_admins = sum(
                    1
                    for rec in raw_map.values()
                    if isinstance(rec, dict)
                    and str(rec.get("role") or ROLE_STUDENT) == ROLE_SUPER_ADMIN
                    and not rec.get("locked")
                )
                if active_admins <= 1:
                    raise OpsError(400, "last_super_admin", "Không thể xóa Quản trị viên hoạt động cuối cùng.")

            prev_plan = str(record.get("plan") or PLAN_FREE)
            prev_credits = int(record.get("credits", 0))
            google_sub = str(record.get("google_sub") or "").strip()
            old_email = str(record.get("email") or "").strip().lower()
            try:
                del self._users[uname]
            except KeyError as exc:
                raise OpsError(404, "user_not_found", f"Không tìm thấy tài khoản '{uname}'.") from exc
            with self._kv._lock:
                self._kv.users_cache = None

        if google_sub:
            sub_key = f"google_sub:{google_sub}"
            with self._kv.key_lock("stats", sub_key):
                try:
                    del self._stats[sub_key]
                except KeyError:
                    pass
        if old_email:
            eo_key = f"email_owner:{old_email}"
            with self._kv.key_lock("stats", eo_key):
                if str(self._get(self._stats, eo_key, "") or "").strip().lower() == uname:
                    try:
                        del self._stats[eo_key]
                    except KeyError:
                        pass
        with self._kv.key_lock("stats", f"email_otp:{uname}"):
            try:
                del self._stats[f"email_otp:{uname}"]
            except KeyError:
                pass

        # Clean up durable session ownership entries for this user
        try:
            for sid in list(self._keys(self._sessions_meta)):
                meta = self._get(self._sessions_meta, sid, None)
                if isinstance(meta, dict) and str(meta.get("owner") or "").strip().lower() == uname:
                    try:
                        del self._sessions_meta[sid]
                    except KeyError:
                        pass
        except Exception:
            pass

        # Reject pending upgrade orders while keeping historical approved/rejected records
        now_ts = time.time()
        now_iso = datetime.now(tz=VN_TZ).isoformat(timespec="seconds")
        with self._kv.key_lock("stats", "upgrade_orders"):
            orders = list(self._get(self._stats, "upgrade_orders", []) or [])
            changed_orders = False
            for o in orders:
                if isinstance(o, dict) and o.get("username") == uname and o.get("status") == "PENDING":
                    o["status"] = "REJECTED"
                    o["reviewed_at"] = now_iso
                    o["reviewed_ts"] = now_ts
                    o["admin_note"] = "Tài khoản đã bị xóa"
                    changed_orders = True
            if changed_orders:
                self._set(self._stats, "upgrade_orders", orders[-300:])

        self._append_recent_txn({
            "ts": now_iso,
            "username": uname,
            "delta": 0,
            "balance_after": 0,
            "actor": actor,
            "note": f"Xóa tài khoản {uname} (gói {prev_plan}, còn {prev_credits} lượt)"[:120],
        })
        return {
            "username": uname,
            "deleted": True,
            "previous_plan": prev_plan,
            "previous_credits": prev_credits,
        }

    # ------------------------------------------------------------------
    # Upgrade Orders, Invoices & Demo Seeding
    # ------------------------------------------------------------------
    @staticmethod
    def _expire_stale_orders_in_list(orders: List[Dict[str, Any]], now_ts: float) -> bool:
        changed = False
        now_iso = datetime.fromtimestamp(now_ts, tz=VN_TZ).isoformat(timespec="seconds")
        for idx, raw in enumerate(orders):
            if raw.get("status") != "PENDING":
                continue
            expires_ts = float(raw.get("expires_ts") or 0.0)
            if expires_ts > 0.0 and now_ts >= expires_ts:
                updated = dict(raw)
                updated["status"] = "EXPIRED"
                updated["reviewed_at"] = now_iso
                updated["reviewed_ts"] = now_ts
                if not updated.get("admin_note"):
                    updated["admin_note"] = "Đơn hết hạn thanh toán"
                orders[idx] = updated
                changed = True
        return changed

    @staticmethod
    def enrich_order_payment_view(
        order: Dict[str, Any], sepay_cfg: Optional[SePayConfig] = None
    ) -> Dict[str, Any]:
        out = dict(order)
        cfg = sepay_cfg or SePayConfig.from_env()
        out["auto_confirm_enabled"] = cfg.is_fully_configured
        if out.get("status") == "PENDING" and cfg.is_qr_configured:
            amount_vnd = int(out.get("amount_vnd") or 0)
            note = str(out.get("transfer_note") or out.get("order_id") or "")
            out["qr_url"] = cfg.build_qr_url(amount_vnd, note)
            out["qr_fallback_url"] = cfg.build_vietqr_fallback_url(amount_vnd, note)
            out["bank_code"] = cfg.bank_code
            out["account_number"] = cfg.account_number
            out["account_name"] = cfg.account_name
        else:
            out.setdefault("qr_url", None)
            out.setdefault("qr_fallback_url", None)
            out.setdefault("bank_code", cfg.bank_code if cfg.is_qr_configured else None)
            out.setdefault("account_number", cfg.account_number if cfg.is_qr_configured else None)
            out.setdefault("account_name", cfg.account_name if cfg.is_qr_configured else None)
        return out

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
        expiry_minutes = max(5, min(60, int(cfg.get("order_expiry_minutes") or 15)))
        sepay_cfg = SePayConfig.from_env()

        created_order: Optional[Dict[str, Any]] = None

        def _mutate_orders(raw_orders: Any) -> List[Dict[str, Any]]:
            nonlocal created_order
            orders = list(raw_orders or [])
            now_ts = time.time()
            self._expire_stale_orders_in_list(orders, now_ts)

            for existing in orders:
                if (
                    existing.get("username") == uname
                    and existing.get("target_plan") == plan_upper
                    and existing.get("status") == "PENDING"
                ):
                    created_order = dict(existing)
                    return orders[-300:]

            now_dt = datetime.fromtimestamp(now_ts, tz=VN_TZ)
            expires_ts = now_ts + expiry_minutes * 60.0
            expires_dt = datetime.fromtimestamp(expires_ts, tz=VN_TZ)
            order_id = f"VLA-{now_dt.strftime('%Y%m%d')}-{secrets.token_hex(2).upper()}"
            existing_notes = {
                str(o.get("transfer_note") or "").strip().upper()
                for o in orders
            }
            transfer_note = generate_transfer_note()
            while transfer_note in existing_notes:
                transfer_note = generate_transfer_note()

            resolved_method = (
                "sepay_vietqr"
                if sepay_cfg.is_qr_configured
                else (payment_method or "vietqr_demo").strip()[:40]
            )
            order = {
                "order_id": order_id,
                "username": uname,
                "from_plan": str(record.get("plan") or PLAN_FREE),
                "target_plan": plan_upper,
                "amount_vnd": int(plan_info["price_vnd"]),
                "credits_grant": int(plan_info["cycle_credits"]),
                "duration_days": 30,
                "payment_method": resolved_method,
                "transfer_note": transfer_note,
                "status": "PENDING",
                "created_at": now_dt.isoformat(timespec="seconds"),
                "created_ts": now_ts,
                "expires_at": expires_dt.isoformat(timespec="seconds"),
                "expires_ts": expires_ts,
                "reviewed_at": None,
                "reviewed_ts": 0.0,
                "admin_note": "",
                "approval_source": None,
                "external_txn_id": None,
                "reference_code": None,
                "paid_amount_vnd": None,
                "payment_gateway": None,
                "payment_events": [],
            }
            orders.append(order)
            created_order = dict(order)
            return orders[-300:]

        self._kv.atomic_update(
            self._stats, "stats", "upgrade_orders", _mutate_orders, default_factory=list
        )
        return self.enrich_order_payment_view(created_order or {}, sepay_cfg)

    def list_orders(
        self,
        *,
        username: Optional[str] = None,
        status: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        orders = list(self._get(self._stats, "upgrade_orders", []))
        now_ts = time.time()
        has_expired = any(
            o.get("status") == "PENDING"
            and float(o.get("expires_ts") or 0.0) > 0.0
            and now_ts >= float(o.get("expires_ts") or 0.0)
            for o in orders
        )
        if has_expired:
            with self._kv.key_lock("stats", "upgrade_orders"):
                orders = list(self._get(self._stats, "upgrade_orders", []))
                if self._expire_stale_orders_in_list(orders, time.time()):
                    self._set(self._stats, "upgrade_orders", orders[-300:])

        sepay_cfg = SePayConfig.from_env()
        u_filter = (username or "").strip().lower()
        s_filter = (status or "").strip().upper()
        out = [
            self.enrich_order_payment_view(o, sepay_cfg)
            for o in orders
            if (not u_filter or o.get("username") == u_filter)
            and (not s_filter or str(o.get("status") or "").upper() == s_filter)
        ]
        out.sort(key=lambda o: float(o.get("created_ts") or 0.0), reverse=True)
        return out

    def cancel_order(self, order_id: str, username: str) -> Dict[str, Any]:
        uname = (username or "").strip().lower()
        if not uname:
            raise OpsError(401, "auth_required", "Vui lòng đăng nhập.")
        with self._kv.key_lock("stats", "upgrade_orders"):
            orders = list(self._get(self._stats, "upgrade_orders", []))
            now_ts = time.time()
            changed_exp = self._expire_stale_orders_in_list(orders, now_ts)
            target_idx = next((i for i, o in enumerate(orders) if o.get("order_id") == order_id), -1)
            if target_idx < 0:
                if changed_exp:
                    self._set(self._stats, "upgrade_orders", orders[-300:])
                raise OpsError(404, "order_not_found", f"Không tìm thấy đơn hàng '{order_id}'.")
            order = dict(orders[target_idx])
            if str(order.get("username") or "").strip().lower() != uname:
                if changed_exp:
                    self._set(self._stats, "upgrade_orders", orders[-300:])
                raise OpsError(403, "order_forbidden", "Bạn không có quyền hủy đơn hàng này.")
            if order.get("status") != "PENDING":
                if changed_exp:
                    self._set(self._stats, "upgrade_orders", orders[-300:])
                status_vi = {
                    "APPROVED": "đã duyệt",
                    "REJECTED": "đã từ chối",
                    "CANCELLED": "đã hủy",
                    "EXPIRED": "đã hết hạn",
                }.get(str(order.get("status") or ""), "đã xử lý")
                raise OpsError(409, "order_already_reviewed", f"Đơn '{order_id}' đã được xử lý ({status_vi}).")

            now_iso = datetime.fromtimestamp(now_ts, tz=VN_TZ).isoformat(timespec="seconds")
            order["status"] = "CANCELLED"
            order["reviewed_at"] = now_iso
            order["reviewed_ts"] = now_ts
            order["admin_note"] = "Người dùng tự hủy đơn"
            orders[target_idx] = order
            self._set(self._stats, "upgrade_orders", orders[-300:])
            return self.enrich_order_payment_view(order)

    def _activate_order_for_user(
        self,
        order: Dict[str, Any],
        *,
        now_ts: float,
        now_iso: str,
        actor: str,
        txn_note: str,
        approval_source: str,
        external_txn_id: Optional[str] = None,
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        uname = str(order["username"]).lower()
        order_id = str(order["order_id"])
        captured_txn: Optional[Dict[str, Any]] = None

        def _mutate_user(record: Any) -> Dict[str, Any]:
            nonlocal captured_txn
            if record is None:
                raise OpsError(404, "user_not_found", f"Không tìm thấy tài khoản '{uname}'.")
            record, _ = self._apply_expiry_in_memory(record)
            new_plan = str(order["target_plan"])
            grant = int(order["credits_grant"])
            days = int(order.get("duration_days") or 30)
            old_exp = float(record.get("plan_expires_at") or 0.0)
            base_ts = old_exp if (record.get("plan") == new_plan and old_exp > now_ts) else now_ts
            record["plan"] = new_plan
            record["plan_expires_at"] = base_ts + days * 86400.0
            record["credits"] = int(record.get("credits", 0)) + grant

            captured_txn = {
                "ts": now_iso,
                "username": uname,
                "delta": grant,
                "balance_after": record["credits"],
                "actor": actor,
                "note": txn_note,
            }
            txns = list(record.get("transactions") or [])
            txns.append(captured_txn)
            record["transactions"] = txns[-30:]

            invoices = list(record.get("invoices") or [])
            invoices.append({
                "order_id": order_id,
                "plan": new_plan,
                "amount_vnd": int(order["amount_vnd"]),
                "credits_grant": grant,
                "issued_at": now_iso,
                "expires_at": datetime.fromtimestamp(record["plan_expires_at"], tz=VN_TZ).isoformat(timespec="seconds"),
                "approval_source": approval_source,
                "external_txn_id": external_txn_id,
            })
            record["invoices"] = invoices[-20:]
            return record

        updated_rec = self._kv.atomic_update(self._users, "users", uname, _mutate_user)
        return self._public_user(updated_rec), (captured_txn or {})

    def review_order(
        self, order_id: str, action: str, admin_note: str = "", *, actor: str = "admin"
    ) -> Dict[str, Any]:
        act = (action or "").strip().lower()
        if act not in ("approve", "reject"):
            raise OpsError(422, "invalid_order_action", "Thao tác xử lý đơn không hợp lệ.")

        result_order: Optional[Dict[str, Any]] = None
        updated_user: Optional[Dict[str, Any]] = None
        captured_txn: Optional[Dict[str, Any]] = None

        with self._kv.key_lock("stats", "upgrade_orders"):
            orders = list(self._get(self._stats, "upgrade_orders", []))
            now_ts = time.time()
            changed_exp = self._expire_stale_orders_in_list(orders, now_ts)
            target_idx = next((i for i, o in enumerate(orders) if o.get("order_id") == order_id), -1)
            if target_idx < 0:
                if changed_exp:
                    self._set(self._stats, "upgrade_orders", orders[-300:])
                raise OpsError(404, "order_not_found", f"Không tìm thấy đơn hàng '{order_id}'.")
            order = dict(orders[target_idx])
            if order.get("status") != "PENDING":
                if changed_exp:
                    self._set(self._stats, "upgrade_orders", orders[-300:])
                status_vi = {
                    "APPROVED": "đã duyệt",
                    "REJECTED": "đã từ chối",
                    "CANCELLED": "đã hủy",
                    "EXPIRED": "đã hết hạn",
                }.get(str(order.get("status") or ""), "đã xử lý")
                raise OpsError(409, "order_already_reviewed", f"Đơn '{order_id}' đã được xử lý ({status_vi}).")

            now_iso = datetime.fromtimestamp(now_ts, tz=VN_TZ).isoformat(timespec="seconds")
            order["reviewed_at"] = now_iso
            order["reviewed_ts"] = now_ts
            order["admin_note"] = (admin_note or "").strip()[:160]

            if act == "approve":
                new_plan = str(order["target_plan"])
                grant = int(order["credits_grant"])
                updated_user, captured_txn = self._activate_order_for_user(
                    order,
                    now_ts=now_ts,
                    now_iso=now_iso,
                    actor=actor,
                    txn_note=f"Duyệt đơn {order_id} -> gói {new_plan} (+{grant} lượt)",
                    approval_source="admin_manual",
                )
                order["status"] = "APPROVED"
                order["approval_source"] = "admin_manual"
            else:
                order["status"] = "REJECTED"

            orders[target_idx] = order
            self._set(self._stats, "upgrade_orders", orders[-300:])
            result_order = self.enrich_order_payment_view(order)

        if captured_txn:
            self._append_recent_txn(captured_txn)
        return {"order": result_order, "user": updated_user}

    def process_sepay_webhook(
        self,
        payload: SePayWebhookPayload,
        *,
        is_test: bool = False,
        actor: str = "sepay_webhook",
    ) -> Dict[str, Any]:
        transfer_type = str(payload.transferType or "").strip().lower()
        if transfer_type != "in":
            return {"ok": True, "outcome": "ignored_outgoing"}

        sepay_cfg = SePayConfig.from_env()
        ext_id = str(payload.id).strip() if payload.id is not None and str(payload.id).strip() else ""
        ref_code = str(payload.referenceCode or "").strip()
        if ext_id:
            txn_key = f"sepay_txn:{ext_id}"
        elif ref_code:
            txn_key = f"sepay_ref:{ref_code}"
        else:
            raw_sig = f"{payload.gateway}|{payload.transactionDate}|{payload.transferAmount}|{payload.content}|{payload.description}"
            txn_key = f"sepay_hash:{hashlib.sha256(raw_sig.encode('utf-8')).hexdigest()[:24]}"

        if not is_test and sepay_cfg.is_qr_configured:
            incoming_acc = normalize_digits(payload.accountNumber)
            expected_acc = normalize_digits(sepay_cfg.account_number)
            if incoming_acc and expected_acc and incoming_acc != expected_acc:
                self.record_error(
                    422,
                    "/api/v1/billing/webhook/sepay",
                    "sepay",
                    None,
                    f"Webhook SePay sai số tài khoản nhận ({incoming_acc}).",
                )
                return {"ok": True, "outcome": "account_mismatch_ignored", "txn_key": txn_key}

        codes = extract_transfer_notes(
            payload.content or "",
            payload.description or "",
            payload.code or "",
        )
        paid_vnd = int(round(float(payload.transferAmount or 0)))
        gateway = (payload.gateway or ("SePay Test" if is_test else "SePay")).strip()[:60]
        external_txn_id = ext_id or ref_code or txn_key.split(":", 1)[-1]

        captured_txn: Optional[Dict[str, Any]] = None
        pending_error: Optional[Tuple[int, Optional[str], str]] = None
        result: Dict[str, Any] = {"ok": True, "outcome": "unknown", "txn_key": txn_key}

        with self._kv.key_lock("stats", "upgrade_orders"):
            existing_txn = self._get(self._stats, txn_key, None)
            if existing_txn is not None:
                return {
                    "ok": True,
                    "outcome": "duplicate_ignored",
                    "txn_key": txn_key,
                    "previous_outcome": existing_txn.get("outcome"),
                    "order_id": existing_txn.get("order_id"),
                }

            orders = list(self._get(self._stats, "upgrade_orders", []))
            now_ts = time.time()
            now_iso = datetime.fromtimestamp(now_ts, tz=VN_TZ).isoformat(timespec="seconds")
            changed_exp = self._expire_stale_orders_in_list(orders, now_ts)

            target_idx = -1
            if codes:
                code_set = set(codes)
                for idx in range(len(orders) - 1, -1, -1):
                    cand = orders[idx]
                    note_norm = str(cand.get("transfer_note") or "").strip().upper()
                    id_norm = re.sub(r"[^A-Z0-9]", "", str(cand.get("order_id") or "").upper())
                    if note_norm in code_set or (id_norm and id_norm in code_set):
                        target_idx = idx
                        break

            if target_idx < 0:
                if changed_exp:
                    self._set(self._stats, "upgrade_orders", orders[-300:])
                self._set(
                    self._stats,
                    txn_key,
                    {"outcome": "order_not_found", "ts": now_iso, "amount_vnd": paid_vnd},
                )
                pending_error = (
                    422,
                    None,
                    f"SePay nhận {paid_vnd:,}đ ({gateway}, GD {external_txn_id}) nhưng không khớp mã đơn nào.",
                )
                result = {"ok": True, "outcome": "order_not_found", "txn_key": txn_key, "codes": codes}
            else:
                order = dict(orders[target_idx])
                order_id = str(order["order_id"])
                uname = str(order["username"])
                expected_vnd = int(order["amount_vnd"])
                events = list(order.get("payment_events") or [])
                events.append({
                    "ts": now_iso,
                    "external_txn_id": external_txn_id,
                    "reference_code": ref_code or None,
                    "amount_vnd": paid_vnd,
                    "gateway": gateway,
                    "is_test": is_test,
                })
                order["payment_events"] = events[-10:]

                if order.get("status") != "PENDING":
                    orders[target_idx] = order
                    self._set(self._stats, "upgrade_orders", orders[-300:])
                    self._set(
                        self._stats,
                        txn_key,
                        {"outcome": "order_not_pending", "order_id": order_id, "ts": now_iso, "amount_vnd": paid_vnd},
                    )
                    pending_error = (
                        409,
                        uname,
                        f"SePay nhận {paid_vnd:,}đ cho đơn {order_id} đang ở trạng thái {order.get('status')} (GD {external_txn_id}).",
                    )
                    result = {
                        "ok": True,
                        "outcome": "order_not_pending",
                        "txn_key": txn_key,
                        "order_id": order_id,
                        "order_status": order.get("status"),
                    }
                elif paid_vnd < expected_vnd:
                    order["admin_note"] = (
                        f"Chuyển thiếu: nhận {paid_vnd:,}đ / cần {expected_vnd:,}đ (GD {external_txn_id})"
                    )[:160]
                    orders[target_idx] = order
                    self._set(self._stats, "upgrade_orders", orders[-300:])
                    self._set(
                        self._stats,
                        txn_key,
                        {"outcome": "underpaid", "order_id": order_id, "ts": now_iso, "amount_vnd": paid_vnd},
                    )
                    pending_error = (
                        422,
                        uname,
                        f"Đơn {order_id} chuyển thiếu: nhận {paid_vnd:,}đ / cần {expected_vnd:,}đ (GD {external_txn_id}).",
                    )
                    result = {
                        "ok": True,
                        "outcome": "underpaid",
                        "txn_key": txn_key,
                        "order_id": order_id,
                        "paid_amount_vnd": paid_vnd,
                        "expected_amount_vnd": expected_vnd,
                    }
                else:
                    approval_source = "sepay_test_webhook" if is_test else "sepay_webhook"
                    new_plan = str(order["target_plan"])
                    grant = int(order["credits_grant"])
                    updated_user, captured_txn = self._activate_order_for_user(
                        order,
                        now_ts=now_ts,
                        now_iso=now_iso,
                        actor=actor,
                        txn_note=(
                            f"Tự động kích hoạt đơn {order_id} qua {gateway} "
                            f"(GD {external_txn_id}, {paid_vnd:,}đ) -> gói {new_plan} (+{grant} lượt)"
                        ),
                        approval_source=approval_source,
                        external_txn_id=external_txn_id,
                    )
                    order["status"] = "APPROVED"
                    order["reviewed_at"] = now_iso
                    order["reviewed_ts"] = now_ts
                    order["approval_source"] = approval_source
                    order["external_txn_id"] = external_txn_id
                    order["reference_code"] = ref_code or None
                    order["paid_amount_vnd"] = paid_vnd
                    order["payment_gateway"] = gateway
                    order["admin_note"] = (
                        f"Test Webhook SePay ({paid_vnd:,}đ · GD {external_txn_id})"
                        if is_test
                        else f"Tự động qua SePay ({gateway} · {paid_vnd:,}đ · GD {external_txn_id})"
                    )[:160]
                    orders[target_idx] = order
                    self._set(self._stats, "upgrade_orders", orders[-300:])
                    self._set(
                        self._stats,
                        txn_key,
                        {"outcome": "approved", "order_id": order_id, "ts": now_iso, "amount_vnd": paid_vnd},
                    )
                    result = {
                        "ok": True,
                        "outcome": "approved",
                        "txn_key": txn_key,
                        "order": self.enrich_order_payment_view(order, sepay_cfg),
                        "user": updated_user,
                    }

        if pending_error is not None:
            st_code, err_user, err_msg = pending_error
            self.record_error(st_code, "/api/v1/billing/webhook/sepay", "sepay", err_user, err_msg)
        if captured_txn:
            self._append_recent_txn(captured_txn)
        return result

    def set_user_plan(
        self,
        username: str,
        plan: str,
        *,
        grant_cycle_credits: bool = True,
        duration_days: int = 30,
        note: str = "Admin đổi gói",
        actor: str = "admin",
    ) -> Dict[str, Any]:
        uname = (username or "").strip().lower()
        plan_upper = (plan or "").strip().upper()
        if plan_upper not in VALID_PLANS:
            raise OpsError(422, "invalid_plan", "Gói tài khoản phải là FREE, PLUS hoặc PRO.")

        catalog = self.get_plan_catalog()
        captured_txn: Optional[Dict[str, Any]] = None

        def _mutate(record: Any) -> Dict[str, Any]:
            nonlocal captured_txn
            if record is None:
                raise OpsError(404, "user_not_found", f"Không tìm thấy tài khoản '{uname}'.")
            now_ts = time.time()
            now_iso = datetime.fromtimestamp(now_ts, tz=VN_TZ).isoformat(timespec="seconds")
            record["plan"] = plan_upper
            if plan_upper == PLAN_FREE:
                record["plan_expires_at"] = 0.0
                delta = 0
            else:
                record["plan_expires_at"] = now_ts + max(1, int(duration_days)) * 86400.0
                delta = int(catalog[plan_upper]["cycle_credits"]) if grant_cycle_credits else 0
                if delta > 0:
                    record["credits"] = int(record.get("credits", 0)) + delta

            captured_txn = {
                "ts": now_iso,
                "username": uname,
                "delta": delta,
                "balance_after": int(record.get("credits", 0)),
                "actor": actor,
                "note": f"{note}: {plan_upper}"[:120],
            }
            txns = list(record.get("transactions") or [])
            txns.append(captured_txn)
            record["transactions"] = txns[-30:]
            return record

        updated = self._kv.atomic_update(self._users, "users", uname, _mutate)
        if captured_txn is not None:
            self._append_recent_txn(captured_txn)
        return self._public_user(updated)

    def seed_demo_accounts(self, *, actor: str = "admin") -> List[Dict[str, Any]]:
        cfg = self.get_config(bypass_cache=True)
        if not cfg.get("allow_demo_seed", False):
            raise OpsError(
                403,
                "demo_seed_disabled",
                "Tính năng tạo bộ tài khoản mẫu đang tắt. Hãy bật tùy chọn tương ứng trong mục Cấu hình khi cần sử dụng.",
            )
        catalog = self.get_plan_catalog(cfg)
        specs = [
            ("demo_free", "DemoFree#2026", PLAN_FREE, int(cfg.get("signup_bonus_credits", 5)), 0.0),
            ("demo_plus", "DemoPlus#2026", PLAN_PLUS, int(catalog[PLAN_PLUS]["cycle_credits"]), time.time() + 30 * 86400.0),
            ("demo_pro", "DemoPro#2026", PLAN_PRO, int(catalog[PLAN_PRO]["cycle_credits"]), time.time() + 30 * 86400.0),
        ]
        now_iso = datetime.now(tz=VN_TZ).isoformat(timespec="seconds")
        seeded: List[Dict[str, Any]] = []
        for uname, pwd, plan, credits, exp_ts in specs:
            def _mutate_seed(rec: Any, *, _uname=uname, _pwd=pwd, _plan=plan, _credits=credits, _exp=exp_ts) -> Dict[str, Any]:
                if rec is None:
                    return {
                        "username": _uname,
                        "password_hash": hash_password(_pwd),
                        "plan": _plan,
                        "plan_expires_at": _exp,
                        "credits": _credits,
                        "total_used": 0,
                        "locked": False,
                        "created_at": now_iso,
                        "last_active_at": now_iso,
                        "transactions": [{
                            "ts": now_iso,
                            "delta": _credits,
                            "balance_after": _credits,
                            "actor": "admin",
                            "note": f"Tài khoản mẫu ({_plan})",
                        }],
                        "invoices": [],
                    }
                rec["password_hash"] = hash_password(_pwd)
                rec["plan"] = _plan
                rec["plan_expires_at"] = _exp
                rec["credits"] = max(int(rec.get("credits", 0)), _credits)
                rec["locked"] = False
                return rec

            updated = self._kv.atomic_update(
                self._users, "users", uname, _mutate_seed, default_factory=lambda: None
            )
            seeded.append({**self._public_user(updated), "demo_password": pwd})
        return seeded

    # ------------------------------------------------------------------
    # Rate Limiting (Tier-aware + /verify/* IP limit)
    # ------------------------------------------------------------------
    def check_verify_ip_limit(self, ip: str, limit_per_min: int = 30) -> None:
        now = time.monotonic()
        with self._kv._lock:
            q = self._verify_ip_min_hits[ip or "unknown"]
            while q and now - q[0] > 60.0:
                q.popleft()
            if len(q) >= limit_per_min:
                raise OpsError(
                    429,
                    "verify_rate_limited",
                    f"Bạn đang gửi quá nhanh (tối đa {limit_per_min} lượt kiểm chứng/phút). Vui lòng đợi vài giây.",
                )
            q.append(now)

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
        with self._kv._lock:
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
        bucket = model_bucket if model_bucket in ("7b", "14b", "compare") else "14b"

        def _mutate_day(day: Any) -> Dict[str, Any]:
            d = dict(day or {})
            d["queries"] = int(d.get("queries", 0)) + 1
            d[f"queries_{bucket}"] = int(d.get(f"queries_{bucket}", 0)) + 1
            ips = list(d.get("ips") or [])
            if ip and ip not in ips and len(ips) < 500:
                ips.append(ip)
            users = list(d.get("users") or [])
            if username and username not in users and len(users) < 500:
                users.append(username)
            d["ips"] = ips
            d["users"] = users
            return d

        def _mutate_usage(usage: Any) -> Dict[str, Any]:
            u = dict(usage or {"7b": 0, "14b": 0, "compare": 0})
            u[bucket] = int(u.get(bucket, 0)) + 1
            return u

        self._kv.atomic_update(
            self._stats,
            "stats",
            day_key,
            _mutate_day,
            default_factory=lambda: {"queries": 0, "queries_7b": 0, "queries_14b": 0, "queries_compare": 0, "errors_429": 0, "errors_500": 0, "ips": [], "users": []},
        )
        self._kv.atomic_update(
            self._stats,
            "stats",
            "model_usage",
            _mutate_usage,
            default_factory=lambda: {"7b": 0, "14b": 0, "compare": 0},
        )

    @staticmethod
    def humanize_error_detail(status_code: int, detail: str) -> str:
        raw = (detail or "").strip()
        low = raw.lower()
        if not raw:
            if status_code == 429:
                return "Vượt giới hạn tốc độ truy cập"
            if status_code in (401, 403):
                return "Không có quyền truy cập hoặc chưa đăng nhập"
            return "Lỗi xử lý yêu cầu"
        if "unhandled errors in a taskgroup" in low or "taskgroup" in low:
            return "Lỗi xử lý đồng thời trên máy chủ"
        if "readtimeout" in low or "connecttimeout" in low or "timed out" in low:
            return "Hết thời gian phản hồi từ máy chủ AI"
        if "connection refused" in low or "connecterror" in low or "failed to establish" in low:
            return "Không kết nối được tới máy chủ mô hình"
        if "rate limit" in low or "too many requests" in low:
            return "Vượt giới hạn tốc độ truy cập"
        if "unauthorized" in low:
            return "Chưa đăng nhập hoặc phiên hết hạn"
        if "forbidden" in low:
            return "Không đủ quyền thực hiện thao tác"
        if "bad gateway" in low:
            return "Cổng kết nối máy chủ AI gặp sự cố"
        if "service unavailable" in low:
            return "Máy chủ AI tạm thời quá tải hoặc đang khởi động"
        return raw[:140]

    def record_error(self, status_code: int, path: str, ip: str, username: Optional[str], detail: str) -> None:
        today = vn_today_str()
        day_key = f"day:{today}"
        clean_detail = self.humanize_error_detail(status_code, detail)

        def _mutate_day(day: Any) -> Dict[str, Any]:
            d = dict(day or {})
            if status_code == 429:
                d["errors_429"] = int(d.get("errors_429", 0)) + 1
            elif status_code >= 500:
                d["errors_500"] = int(d.get("errors_500", 0)) + 1
            return d

        def _mutate_errors(errors: Any) -> List[Dict[str, Any]]:
            items = list(errors or [])
            items.append({
                "ts": datetime.now(tz=VN_TZ).isoformat(timespec="seconds"),
                "status": status_code,
                "path": path,
                "ip": ip,
                "username": username or "guest",
                "detail": clean_detail,
            })
            return items[-100:]

        self._kv.atomic_update(
            self._stats,
            "stats",
            day_key,
            _mutate_day,
            default_factory=lambda: {"queries": 0, "errors_429": 0, "errors_500": 0, "ips": [], "users": []},
        )
        self._kv.atomic_update(
            self._stats, "stats", "recent_errors", _mutate_errors, default_factory=list
        )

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

    def get_gpu_status(self) -> Dict[str, Any]:
        cfg = self.get_config()
        gpu_keys = [
            "gpu_last_ready_14b_ts",
            "gpu_last_warmup_14b_ts",
            "gpu_last_ready_ts",
            "gpu_last_warmup_ts",
            "gpu_last_ready_7b_ts",
            "gpu_last_warmup_7b_ts",
        ]
        stats_map = self._parallel_get(self._stats, gpu_keys, 0.0)
        return build_gpu_status(cfg, stats_map)

    def get_daily_series(self, days: int = 14) -> List[Dict[str, Any]]:
        now_mono = time.monotonic()
        if days == 14 and self._kv.series_cache is not None and (now_mono - self._kv.series_cache_ts) < 3.0:
            return list(self._kv.series_cache)
        now = datetime.now(tz=VN_TZ)
        dates = [(now - timedelta(days=offset)).strftime("%Y-%m-%d") for offset in range(days - 1, -1, -1)]
        day_keys = [f"day:{d}" for d in dates]
        raw_days = self._parallel_get(self._stats, day_keys, None)
        series = build_daily_series(raw_days, dates)
        if days == 14:
            self._kv.series_cache = list(series)
            self._kv.series_cache_ts = now_mono
        return series

    # ------------------------------------------------------------------
    # Custom / Team Model Registry (stored in config dict under "custom_models")
    # ------------------------------------------------------------------
    def _load_custom_models_map(self, *, bypass_cache: bool = False) -> Dict[str, Dict[str, Any]]:
        now = time.monotonic()
        if not bypass_cache and self._custom_models_cache is not None and (now - self._custom_models_cache_ts) < 2.0:
            return dict(self._custom_models_cache)
        raw = self._get(self._config, "custom_models", None)
        out: Dict[str, Dict[str, Any]] = {}
        if isinstance(raw, dict):
            for k, v in raw.items():
                if k == "_version" or not isinstance(v, dict):
                    continue
                out[str(k)] = dict(v)
        self._custom_models_cache = dict(out)
        self._custom_models_cache_ts = now
        return out

    def _normalize_team_model_authors(self, raw_map: Dict[str, Any]) -> Dict[str, Any]:
        author_fixes = {
            "team-pbl6e-3b": ("nhtphmm56mm", "nhatpham"),
            "team-thanh-7b": ("huybong", "phuthanh"),
        }
        changed = False
        updated_map = dict(raw_map)
        for mid, (old_author_low, new_author) in author_fixes.items():
            row = updated_map.get(mid)
            if isinstance(row, dict) and str(row.get("author") or "").strip().lower() == old_author_low:
                row_copy = dict(row)
                row_copy["author"] = new_author
                updated_map[mid] = row_copy
                changed = True
        if changed:
            with self._kv.key_lock("config", "custom_models"):
                self._set(self._config, "custom_models", updated_map)
                self._custom_models_cache = dict(updated_map)
                self._custom_models_cache_ts = time.monotonic()
        return updated_map

    def list_custom_models(self, *, include_secrets: bool = False) -> List[Dict[str, Any]]:
        raw_map = self._normalize_team_model_authors(self._load_custom_models_map())
        items: List[Dict[str, Any]] = []
        for mid in sorted(raw_map.keys()):
            try:
                spec = RegisteredModelSpec(**raw_map[mid])
                items.append(spec.model_dump() if include_secrets else spec.to_public_dict())
            except Exception:
                continue
        return items

    def get_custom_model(self, model_id: str, *, include_secrets: bool = False) -> Optional[Dict[str, Any]]:
        mid = (model_id or "").strip().lower()
        raw_map = self._load_custom_models_map()
        raw = raw_map.get(mid)
        if not isinstance(raw, dict):
            return None
        try:
            spec = RegisteredModelSpec(**raw)
            return spec.model_dump() if include_secrets else spec.to_public_dict()
        except Exception:
            return None

    def upsert_custom_model(self, raw_spec: Dict[str, Any]) -> Dict[str, Any]:
        payload = dict(raw_spec or {})
        clear_api_key = bool(payload.pop("clear_api_key", False))
        mid_key = str(payload.get("id") or "").strip().lower()
        existing = self._load_custom_models_map(bypass_cache=True).get(mid_key) if mid_key else None
        if clear_api_key:
            payload["api_key"] = ""
        elif ("api_key" not in payload or payload.get("api_key") in (None, "")) and isinstance(existing, dict):
            payload["api_key"] = str(existing.get("api_key") or "")

        try:
            spec = RegisteredModelSpec(**payload)
        except Exception as exc:
            raise OpsError(422, "invalid_model_spec", str(exc)) from exc

        stored_dict = spec.model_dump()

        def _mutate(current: Any) -> Dict[str, Any]:
            m = dict(current or {}) if isinstance(current, dict) else {}
            m[spec.id] = stored_dict
            return m

        self._kv.atomic_update(
            self._config, "config", "custom_models", _mutate, default_factory=dict
        )
        self._custom_models_cache = None
        return spec.to_public_dict()

    def delete_custom_model(self, model_id: str) -> bool:
        mid = (model_id or "").strip().lower()
        existed = False

        def _mutate(current: Any) -> Dict[str, Any]:
            nonlocal existed
            m = dict(current or {}) if isinstance(current, dict) else {}
            if mid in m:
                existed = True
                del m[mid]
            return m

        self._kv.atomic_update(
            self._config, "config", "custom_models", _mutate, default_factory=dict
        )
        self._custom_models_cache = None
        if not existed:
            raise OpsError(404, "model_not_found", f"Không tìm thấy mô hình '{mid}'.")
        return True

    def list_visible_models(
        self,
        *,
        plan: Optional[str],
        is_admin: bool,
        permissions: Optional[List[str]] = None,
        builtin_backends: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        cfg = self.get_config()
        norm_plan = str(plan or PLAN_FREE).upper()
        perms_set = set(permissions or [])
        can_team = is_admin or (PERM_USE_TEAM_MODELS in perms_set)
        catalog = self.get_plan_catalog(cfg)
        caps = catalog.get(norm_plan, catalog[PLAN_FREE])
        items: List[Dict[str, Any]] = []

        if cfg.get("enable_7b_worker", True):
            b7 = (builtin_backends or {}).get(MODEL_7B) or {}
            items.append({
                "id": MODEL_7B,
                "label": str(b7.get("label") or "VietLaw 7B - Tiêu chuẩn"),
                "author": "VietLawAssist",
                "base_model": "Qwen/Qwen2.5-7B-Instruct",
                "is_custom": False,
                "visibility": "all",
                "credit_cost": int(caps.get("cost_7b") or 1),
                "prompt_format": "vietlaw_barem",
            })
        if cfg.get("enable_14b_worker", True):
            b14 = (builtin_backends or {}).get(MODEL_14B) or {}
            items.append({
                "id": MODEL_14B,
                "label": str(b14.get("label") or "VietLaw 14B - Chuyên sâu"),
                "author": "VietLawAssist",
                "base_model": "Qwen/Qwen2.5-14B-Instruct",
                "is_custom": False,
                "visibility": "plus_pro",
                "credit_cost": int(caps.get("cost_14b") or 2),
                "prompt_format": "vietlaw_barem",
            })

        for cm in self.list_custom_models(include_secrets=False):
            if not cm.get("enabled", True):
                continue
            vis = str(cm.get("visibility") or "pro_admin")
            if vis == "admin_only" and not is_admin:
                continue
            if vis == "pro_admin" and not (can_team or norm_plan == PLAN_PRO):
                continue
            prof = cm.get("profile") or {}
            items.append({
                "id": cm["id"],
                "label": cm["label"],
                "author": cm.get("author") or "",
                "base_model": cm.get("base_model") or "",
                "is_custom": True,
                "visibility": vis,
                "credit_cost": int(cm.get("credit_cost") or 1),
                "prompt_format": str(prof.get("prompt_format") or "vietlaw_barem"),
            })
        return items

    # ------------------------------------------------------------------
    # Durable Session Ownership (IDOR protection across /tmp restarts)
    # ------------------------------------------------------------------
    def bind_session_owner(self, session_id: str, username: str) -> str:
        sid = (session_id or "").strip()
        uname = (username or "").strip().lower()
        if not sid or not uname:
            return uname
        with self._kv.key_lock("sessions_meta", sid):
            existing = self._get(self._sessions_meta, sid, None)
            if isinstance(existing, dict) and existing.get("owner"):
                owner = str(existing["owner"]).strip().lower()
                if owner != uname:
                    raise OpsError(403, "session_ownership_conflict", "Phiên làm việc này thuộc về tài khoản khác.")
                return owner
            self._set(self._sessions_meta, sid, {"owner": uname, "bound_at": time.time()})
            return uname

    def get_session_owner(self, session_id: str) -> Optional[str]:
        sid = (session_id or "").strip()
        if not sid:
            return None
        existing = self._get(self._sessions_meta, sid, None)
        if isinstance(existing, dict) and existing.get("owner"):
            return str(existing["owner"]).strip().lower()
        return None

    def delete_session_owner(self, session_id: str) -> None:
        sid = (session_id or "").strip()
        if not sid:
            return
        with self._kv.key_lock("sessions_meta", sid):
            try:
                del self._sessions_meta[sid]
            except KeyError:
                pass

    def get_dashboard_data(self) -> Dict[str, Any]:
        if isinstance(self._stats, dict):
            cfg = self.get_config(bypass_cache=True)
            series = self.get_daily_series(14)
            users = self.list_users()
            orders = self.list_orders()
            gpu_status = self.get_gpu_status()
            stats_tail = self._parallel_get(self._stats, ["model_usage", "recent_errors", "recent_txns"], None)
        else:
            f_cfg = self._kv.executor.submit(self.get_config, True)
            f_series = self._kv.executor.submit(self.get_daily_series, 14)
            f_users = self._kv.executor.submit(self.list_users)
            f_orders = self._kv.executor.submit(self.list_orders)
            f_gpu = self._kv.executor.submit(self.get_gpu_status)
            f_tail = self._kv.executor.submit(self._parallel_get, self._stats, ["model_usage", "recent_errors", "recent_txns"], None)
            cfg = f_cfg.result()
            series = f_series.result()
            users = f_users.result()
            orders = f_orders.result()
            gpu_status = f_gpu.result()
            stats_tail = f_tail.result()

        today = series[-1]
        return {
            "config": cfg,
            "gpu": gpu_status,
            "today": today,
            "daily_series": series,
            "recent_errors": list(reversed(stats_tail.get("recent_errors") or []))[:40],
            "recent_txns": list(reversed(stats_tail.get("recent_txns") or []))[:40],
            "plans": self.get_plan_catalog(cfg),
            "custom_models": self.list_custom_models(include_secrets=False),
            "orders": orders[:60],
            "users": users,
            "user_summary": {
                "total_users": len(users),
                "active_users": sum(1 for u in users if not u["locked"]),
                "total_credits_remaining": sum(u["credits"] for u in users),
            },
            "business_analytics": build_business_analytics(cfg, users, orders, stats_tail),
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
