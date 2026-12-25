"""Operations, User Wallet, Rate-Limit, SaaS Billing & Admin Config Store."""
from __future__ import annotations

import json
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta
from typing import Any, Deque, Dict, List, Optional, Tuple

from .analytics import build_business_analytics, build_daily_series, build_gpu_status
from .models import (
    CONFIG_INT_BOUNDS,
    DEFAULT_CONFIG,
    MODEL_7B,
    MODEL_14B,
    MODEL_COMPARE,
    PLAN_FREE,
    PLAN_PLUS,
    PLAN_PRO,
    USERNAME_RE,
    VALID_PLANS,
    VN_TZ,
    OpsError,
    UserRecord,
)
from .security import (
    hash_password,
    sign_token,
    verify_admin_password_persistent,
    verify_password,
    verify_token,
    vn_today_str,
)
from .storage import AtomicKVStore
from ..model_registry import RegisteredModelSpec


class OpsStore:
    """Thread-safe / multi-container-safe store backed by modal.Dict or plain dict."""

    def __init__(
        self,
        config_store: Any,
        users_store: Any,
        stats_store: Any,
        admin_secret: str,
    ) -> None:
        self._kv = AtomicKVStore(config_store, users_store, stats_store)
        self._config = config_store
        self._users = users_store
        self._stats = stats_store
        self._secret = (admin_secret or "").encode("utf-8")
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

    def update_config(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        def _mutate(current: Any) -> Dict[str, Any]:
            cfg = dict(DEFAULT_CONFIG)
            if isinstance(current, dict):
                cfg.update(current)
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
            return cfg

        updated = self._kv.atomic_update(
            self._config, "config", "settings", _mutate, default_factory=lambda: dict(DEFAULT_CONFIG)
        )
        self._kv.cfg_cache = dict(updated)
        self._kv.cfg_cache_ts = time.monotonic()
        return dict(updated)

    # ------------------------------------------------------------------
    # HMAC Tokens & Persistent Admin Auth
    # ------------------------------------------------------------------
    def verify_admin_password(self, password: str, ip: str = "unknown") -> None:
        lk = self._kv.key_lock("stats", f"admin_fails:{ip or 'unknown'}")
        with lk:
            verify_admin_password_persistent(
                secret=self._secret,
                password=password,
                ip=ip,
                read_fails=lambda k: list(self._get(self._stats, k, []) or []),
                write_fails=lambda k, vals: self._set(self._stats, k, vals),
            )

    def sign_token(self, role: str, subject: str, ttl_sec: int = 86400 * 7) -> str:
        return sign_token(self._secret, role, subject, ttl_sec=ttl_sec)

    def verify_token(self, token: Optional[str], expected_role: Optional[str] = None) -> Optional[Tuple[str, str]]:
        return verify_token(self._secret, token, expected_role=expected_role)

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
        self, username: str, password: str, initial_credits: int = 10, note: str = "Admin tạo tài khoản"
    ) -> Dict[str, Any]:
        uname = self._validate_credentials(username, password)
        with self._kv.key_lock("users", uname):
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
            record = UserRecord(
                username=uname,
                password_hash=hash_password(password),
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
        return [u for u in all_users if q in str(u.get("username") or "").lower()]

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
        captured_txn: Optional[Dict[str, Any]] = None

        def _mutate(record: Any) -> Dict[str, Any]:
            nonlocal captured_txn
            if record is None:
                raise OpsError(404, "user_not_found", f"Không tìm thấy tài khoản '{uname}'.")
            old_bal = int(record.get("credits", 0))
            new_bal = max(0, old_bal + int(delta))
            actual_delta = new_bal - old_bal
            now_iso = datetime.now(tz=VN_TZ).isoformat(timespec="seconds")
            captured_txn = {
                "ts": now_iso,
                "username": uname,
                "delta": actual_delta,
                "balance_after": new_bal,
                "actor": actor,
                "note": (note or ("Nạp lượt" if actual_delta >= 0 else "Trừ lượt")).strip()[:120],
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
                raise OpsError(422, "invalid_model_type", f"Chế độ mô hình '{requested_action}' không hợp lệ.")
            if not custom_spec.get("enabled", True):
                raise OpsError(503, "model_disabled", f"Mô hình '{custom_spec.get('label', raw)}' đang tạm tắt bởi quản trị viên.")
            vis = str(custom_spec.get("visibility") or "pro_admin")
            if vis == "admin_only" and not is_admin:
                raise OpsError(
                    403,
                    "plan_upgrade_required",
                    "Mô hình này chỉ dành cho quản trị viên.",
                )
            if vis == "pro_admin" and not (is_admin or plan == PLAN_PRO):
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
        self, username: str, *, locked: Optional[bool] = None, new_password: Optional[str] = None
    ) -> Dict[str, Any]:
        uname = (username or "").strip().lower()

        def _mutate(record: Any) -> Dict[str, Any]:
            if record is None:
                raise OpsError(404, "user_not_found", f"Không tìm thấy tài khoản '{uname}'.")
            if locked is not None:
                record["locked"] = bool(locked)
            if new_password is not None:
                if len(new_password) < 6:
                    raise OpsError(422, "invalid_password", "Mật khẩu mới phải có ít nhất 6 ký tự.")
                record["password_hash"] = hash_password(new_password)
            return record

        updated = self._kv.atomic_update(self._users, "users", uname, _mutate)
        return self._public_user(updated)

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

        created_order: Optional[Dict[str, Any]] = None

        def _mutate_orders(raw_orders: Any) -> List[Dict[str, Any]]:
            nonlocal created_order
            orders = list(raw_orders or [])
            for existing in orders:
                if (
                    existing.get("username") == uname
                    and existing.get("target_plan") == plan_upper
                    and existing.get("status") == "PENDING"
                ):
                    created_order = dict(existing)
                    return orders[-300:]

            now_ts = time.time()
            now_dt = datetime.fromtimestamp(now_ts, tz=VN_TZ)
            order_id = f"VLA-{now_dt.strftime('%Y%m%d')}-{secrets.token_hex(2).upper()}"
            order = {
                "order_id": order_id,
                "username": uname,
                "from_plan": str(record.get("plan") or PLAN_FREE),
                "target_plan": plan_upper,
                "amount_vnd": int(plan_info["price_vnd"]),
                "credits_grant": int(plan_info["cycle_credits"]),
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
            created_order = dict(order)
            return orders[-300:]

        self._kv.atomic_update(
            self._stats, "stats", "upgrade_orders", _mutate_orders, default_factory=list
        )
        return dict(created_order or {})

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

        result_order: Optional[Dict[str, Any]] = None
        updated_user: Optional[Dict[str, Any]] = None
        captured_txn: Optional[Dict[str, Any]] = None

        with self._kv.key_lock("stats", "upgrade_orders"):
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

            if act == "approve":
                uname = str(order["username"]).lower()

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
                        "actor": "admin",
                        "note": f"Duyệt đơn {order_id} -> gói {new_plan} (+{grant} lượt)",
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
                    })
                    record["invoices"] = invoices[-20:]
                    return record

                updated_rec = self._kv.atomic_update(self._users, "users", uname, _mutate_user)
                updated_user = self._public_user(updated_rec)
                order["status"] = "APPROVED"
            else:
                order["status"] = "REJECTED"

            orders[target_idx] = order
            self._set(self._stats, "upgrade_orders", orders[-300:])
            result_order = order

        if captured_txn is not None:
            self._append_recent_txn(captured_txn)
        return {"order": result_order, "user": updated_user}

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
                "actor": "admin",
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
                            "note": f"Tài khoản Demo Hội đồng ({_plan})",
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

    def record_error(self, status_code: int, path: str, ip: str, username: Optional[str], detail: str) -> None:
        today = vn_today_str()
        day_key = f"day:{today}"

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
                "detail": detail[:220],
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

    def list_custom_models(self, *, include_secrets: bool = False) -> List[Dict[str, Any]]:
        raw_map = self._load_custom_models_map()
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
        builtin_backends: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        cfg = self.get_config()
        norm_plan = str(plan or PLAN_FREE).upper()
        catalog = self.get_plan_catalog(cfg)
        caps = catalog.get(norm_plan, catalog[PLAN_FREE])
        items: List[Dict[str, Any]] = []

        if cfg.get("enable_7b_worker", True):
            b7 = (builtin_backends or {}).get(MODEL_7B) or {}
            items.append({
                "id": MODEL_7B,
                "label": str(b7.get("label") or "VietLaw 7B Tiêu chuẩn (M4-v2)"),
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
                "label": str(b14.get("label") or "VietLaw 14B Chuyên sâu (M5)"),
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
            if vis == "pro_admin" and not (is_admin or norm_plan == PLAN_PRO):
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
