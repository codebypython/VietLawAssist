"""Domain models, constants, and exceptions for VietLawAssist Ops & SaaS."""
from __future__ import annotations

import re
from datetime import timedelta, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

VN_TZ = timezone(timedelta(hours=7))
USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")
CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]")
CONTROL_CHAR_NO_NL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069]")


def sanitize_clean_text(value: Any, *, max_length: int, allow_newlines: bool = False) -> str:
    """Validate and trim user/admin text while rejecting control and bidi-override characters."""
    text = str(value if value is not None else "")
    pattern = CONTROL_CHAR_NO_NL_RE if allow_newlines else CONTROL_CHAR_RE
    if pattern.search(text):
        raise ValueError("Nội dung chứa ký tự điều khiển không hợp lệ.")
    cleaned = text.strip()
    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length].rstrip()
    return cleaned

PLAN_FREE = "FREE"
PLAN_PLUS = "PLUS"
PLAN_PRO = "PRO"
VALID_PLANS = (PLAN_FREE, PLAN_PLUS, PLAN_PRO)

MODEL_7B = "vietlaw-7b"
MODEL_14B = "vietlaw-14b"
MODEL_COMPARE = "compare"

ROLE_STUDENT = "student"
ROLE_REVIEWER = "reviewer"
ROLE_TEAM_MEMBER = "team_member"
ROLE_SUPER_ADMIN = "super_admin"
VALID_ROLES = (ROLE_STUDENT, ROLE_REVIEWER, ROLE_TEAM_MEMBER, ROLE_SUPER_ADMIN)
PORTAL_ROLES = (ROLE_REVIEWER, ROLE_TEAM_MEMBER, ROLE_SUPER_ADMIN)

PERM_VIEW_DASHBOARD = "view_dashboard"
PERM_VIEW_ANALYTICS = "view_analytics"
PERM_MANAGE_OWN_MODELS = "manage_own_models"
PERM_MANAGE_ALL_MODELS = "manage_all_models"
PERM_MANAGE_USERS = "manage_users"
PERM_MANAGE_BILLING = "manage_billing"
PERM_MANAGE_CONFIG = "manage_config"
PERM_MANAGE_ROLES = "manage_roles"
PERM_USE_TEAM_MODELS = "use_team_models"
PERM_USE_COMPARE = "use_compare"

ALL_PERMISSIONS = (
    PERM_VIEW_DASHBOARD,
    PERM_VIEW_ANALYTICS,
    PERM_MANAGE_OWN_MODELS,
    PERM_MANAGE_ALL_MODELS,
    PERM_MANAGE_USERS,
    PERM_MANAGE_BILLING,
    PERM_MANAGE_CONFIG,
    PERM_MANAGE_ROLES,
    PERM_USE_TEAM_MODELS,
    PERM_USE_COMPARE,
)

ROLE_PERMISSIONS: Dict[str, tuple[str, ...]] = {
    ROLE_STUDENT: (),
    ROLE_REVIEWER: (
        PERM_VIEW_DASHBOARD,
        PERM_VIEW_ANALYTICS,
        PERM_USE_TEAM_MODELS,
        PERM_USE_COMPARE,
    ),
    ROLE_TEAM_MEMBER: (
        PERM_VIEW_DASHBOARD,
        PERM_MANAGE_OWN_MODELS,
        PERM_USE_TEAM_MODELS,
        PERM_USE_COMPARE,
    ),
    ROLE_SUPER_ADMIN: ALL_PERMISSIONS,
}

DEFAULT_CONFIG: Dict[str, Any] = {
    "per_min_session": 6,
    "per_hour_session": 30,
    "per_hour_ip": 120,
    "global_day_limit": 300,
    "maintenance_mode": False,
    "auto_warmup_on_focus": True,
    "allow_self_register": True,
    "allow_google_login": True,
    "allow_demo_seed": False,
    "register_ip_hr_limit": 5,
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
    # Automated Billing (SePay)
    "order_expiry_minutes": 15,
    "allow_sepay_test_webhook": False,
}

CONFIG_INT_BOUNDS = {
    "per_min_session": (1, 120),
    "per_hour_session": (1, 1000),
    "per_hour_ip": (1, 5000),
    "global_day_limit": (1, 20000),
    "register_ip_hr_limit": (1, 200),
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
    "order_expiry_minutes": (5, 60),
}

INTERNAL_CONFIG_KEYS = frozenset({"demo_mode_until", "demo_started_ts"})


def _validate_strict_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Thông số '{field_name}' phải là số nguyên hợp lệ.")
    lo, hi = CONFIG_INT_BOUNDS[field_name]
    if value < lo or value > hi:
        raise ValueError(f"Thông số '{field_name}' phải nằm trong khoảng từ {lo} đến {hi}.")
    return value


def _validate_strict_bool(value: Any, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"Thông số '{field_name}' phải là giá trị đúng/sai (boolean).")
    return value


class AdminConfigPatch(BaseModel):
    """Strict schema for PATCH /api/v1/admin/config (rejects unknown/internal keys and type confusion)."""

    model_config = ConfigDict(extra="forbid")

    per_min_session: Optional[int] = None
    per_hour_session: Optional[int] = None
    per_hour_ip: Optional[int] = None
    global_day_limit: Optional[int] = None
    register_ip_hr_limit: Optional[int] = None
    signup_bonus_credits: Optional[int] = None
    demo_scaledown_window: Optional[int] = None
    default_scaledown_window: Optional[int] = None
    gpu_7b_scaledown_window: Optional[int] = None
    gpu_14b_scaledown_window: Optional[int] = None
    plus_price_vnd: Optional[int] = None
    plus_credits: Optional[int] = None
    plus_14b_cost: Optional[int] = None
    pro_price_vnd: Optional[int] = None
    pro_credits: Optional[int] = None
    pro_14b_cost: Optional[int] = None
    pro_ab_cost: Optional[int] = None
    usd_to_vnd_rate: Optional[int] = None
    free_min_limit: Optional[int] = None
    free_hr_limit: Optional[int] = None
    free_max_sessions: Optional[int] = None
    plus_min_limit: Optional[int] = None
    plus_hr_limit: Optional[int] = None
    plus_max_sessions: Optional[int] = None
    pro_min_limit: Optional[int] = None
    pro_hr_limit: Optional[int] = None
    order_expiry_minutes: Optional[int] = None

    maintenance_mode: Optional[bool] = None
    auto_warmup_on_focus: Optional[bool] = None
    allow_self_register: Optional[bool] = None
    allow_google_login: Optional[bool] = None
    allow_demo_seed: Optional[bool] = None
    allow_sepay_test_webhook: Optional[bool] = None
    enable_7b_worker: Optional[bool] = None
    enable_14b_worker: Optional[bool] = None
    enable_ab_compare: Optional[bool] = None
    demo_warm_14b: Optional[bool] = None
    demo_warm_7b: Optional[bool] = None

    @field_validator(*CONFIG_INT_BOUNDS.keys(), mode="before")
    @classmethod
    def _check_int_field(cls, value: Any, info: Any) -> Optional[int]:
        if value is None:
            raise ValueError(f"Thông số '{info.field_name}' không được để trống (null).")
        return _validate_strict_int(value, info.field_name)

    @field_validator(
        "maintenance_mode",
        "auto_warmup_on_focus",
        "allow_self_register",
        "allow_google_login",
        "allow_demo_seed",
        "allow_sepay_test_webhook",
        "enable_7b_worker",
        "enable_14b_worker",
        "enable_ab_compare",
        "demo_warm_14b",
        "demo_warm_7b",
        mode="before",
    )
    @classmethod
    def _check_bool_field(cls, value: Any, info: Any) -> Optional[bool]:
        if value is None:
            raise ValueError(f"Thông số '{info.field_name}' không được để trống (null).")
        return _validate_strict_bool(value, info.field_name)


class OpsError(Exception):
    def __init__(self, status_code: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail


class TransactionRecord(BaseModel):
    ts: str
    delta: int
    balance_after: int
    actor: str
    note: str = ""
    username: Optional[str] = None


class InvoiceRecord(BaseModel):
    order_id: str
    plan: str
    amount_vnd: int
    credits_grant: int
    issued_at: str
    expires_at: str


class UpgradeOrderRecord(BaseModel):
    order_id: str
    username: str
    from_plan: str = PLAN_FREE
    target_plan: str
    amount_vnd: int
    credits_grant: int
    duration_days: int = 30
    payment_method: str = "vietqr_demo"
    transfer_note: str = ""
    status: str = "PENDING"
    created_at: str
    created_ts: float = 0.0
    reviewed_at: Optional[str] = None
    reviewed_ts: float = 0.0
    admin_note: str = ""


class PlanCapabilitiesModel(BaseModel):
    id: str
    name: str
    badge: str
    price_vnd: int
    cycle_days: int
    cycle_credits: int
    allowed_models: List[str]
    default_model: str
    allow_compare: bool
    cost_7b: int
    cost_14b: Optional[int] = None
    cost_compare: Optional[int] = None
    min_limit: int
    hr_limit: int
    max_sessions: Optional[int] = None
    export_word_pdf: bool = True
    export_ab_report: bool = False


class UserRecord(BaseModel):
    username: str
    password_hash: str = ""
    auth_provider: str = "local"
    google_sub: Optional[str] = None
    email: Optional[str] = None
    email_verified: bool = False
    email_verified_at: Optional[str] = None
    has_password: bool = True
    role: str = ROLE_STUDENT
    permissions: List[str] = Field(default_factory=list)
    token_version: int = Field(default=1, ge=1)
    plan: str = PLAN_FREE
    plan_expires_at: float = 0.0
    credits: int = Field(default=0, ge=0)
    total_used: int = Field(default=0, ge=0)
    locked: bool = False
    created_at: Optional[str] = None
    last_active_at: Optional[str] = None
    transactions: List[Dict[str, Any]] = Field(default_factory=list)
    invoices: List[Dict[str, Any]] = Field(default_factory=list)
    _version: int = 0

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "UserRecord":
        return cls(**{k: v for k, v in raw.items() if k in cls.model_fields})

    def to_dict(self, version: int = 0) -> Dict[str, Any]:
        data = self.model_dump()
        data["_version"] = version
        return data
