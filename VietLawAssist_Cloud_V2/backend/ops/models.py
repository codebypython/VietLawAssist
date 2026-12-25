"""Domain models, constants, and exceptions for VietLawAssist Ops & SaaS."""
from __future__ import annotations

import re
from datetime import timedelta, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

VN_TZ = timezone(timedelta(hours=7))
USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")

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
}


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
    password_hash: str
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
