"""FastAPI routes & middleware for User Auth/Wallet, GPU Warmup, and /admin Ops."""
from __future__ import annotations

import asyncio
import inspect
import json
import secrets
import time
from http.cookies import SimpleCookie
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from starlette.responses import JSONResponse, RedirectResponse

from .model_registry import validate_safe_model_url
from .ops.email_sender import (
    EmailDeliveryError,
    EmailSenderConfig,
    send_email_verification_otp_async,
)
from .ops.google_oauth import (
    OAUTH_STATE_COOKIE,
    GoogleOAuthConfig,
    GoogleOAuthError,
    build_google_authorize_url,
    exchange_code_for_google_identity,
    generate_pkce_pair,
    sign_oauth_state,
    verify_oauth_state,
)
from .ops.models import (
    ALL_PERMISSIONS,
    PERM_MANAGE_ALL_MODELS,
    PERM_MANAGE_BILLING,
    PERM_MANAGE_CONFIG,
    PERM_MANAGE_OWN_MODELS,
    PERM_MANAGE_ROLES,
    PERM_MANAGE_USERS,
    PERM_USE_TEAM_MODELS,
    PERM_VIEW_ANALYTICS,
    PERM_VIEW_DASHBOARD,
    ROLE_SUPER_ADMIN,
    AdminConfigPatch,
    sanitize_clean_text,
)
from .ops.sepay_billing import SePayConfig, SePayWebhookPayload, verify_sepay_api_key
from .ops_store import MODEL_7B, MODEL_14B, MODEL_COMPARE, OpsError, OpsStore
from .security import extract_client_ip, verify_admin_origin, verify_csrf_scope, verify_user_csrf

USER_COOKIE = "vietlaw_user_session"
ADMIN_COOKIE = "vietlaw_admin_session"
_MODEL_ADMIN_PATHS = frozenset({"/api/v1/model/wake", "/api/v1/model/switch", "/api/v1/model/stop"})


def _check_non_blank_password(value: Any, *, min_len: int = 6, max_len: int = 128) -> str:
    pw = str(value if value is not None else "")
    if not pw.strip() or len(pw) < min_len or len(pw) > max_len:
        raise ValueError(f"Mật khẩu phải dài {min_len}–{max_len} ký tự và không chỉ gồm khoảng trắng.")
    if any(ch in pw for ch in ("\x00", "\r", "\n")):
        raise ValueError("Mật khẩu chứa ký tự điều khiển không hợp lệ.")
    return pw


class AuthCredentials(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(..., min_length=3, max_length=32)
    password: str = Field(..., min_length=6, max_length=128)

    @field_validator("password", mode="before")
    @classmethod
    def _v_pw(cls, v: Any) -> str:
        return _check_non_blank_password(v, min_len=6, max_len=128)


class AdminLoginBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(..., min_length=1, max_length=256)
    username: Optional[str] = Field(default=None, max_length=32)

    @field_validator("password", mode="before")
    @classmethod
    def _v_pw(cls, v: Any) -> str:
        return _check_non_blank_password(v, min_len=1, max_len=256)


class ChangePasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: Optional[str] = Field(default=None, max_length=128)
    new_password: str = Field(..., min_length=6, max_length=128)

    @field_validator("new_password", mode="before")
    @classmethod
    def _v_new_pw(cls, v: Any) -> str:
        return _check_non_blank_password(v, min_len=6, max_len=128)


class RequestEmailCodeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=3, max_length=254)
    current_password: Optional[str] = Field(default=None, max_length=128)


class VerifyEmailCodeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    otp: str = Field(..., min_length=6, max_length=6)


class SetUserRoleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str = Field(..., pattern=r"^(student|reviewer|team_member|super_admin)$")
    permissions: Optional[list[str]] = None

    @field_validator("permissions")
    @classmethod
    def _v_perms(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        if v is None:
            return None
        if len(v) > len(ALL_PERMISSIONS):
            raise ValueError("Danh sách quyền vượt quá giới hạn cho phép.")
        bad = [p for p in v if p not in ALL_PERMISSIONS]
        if bad:
            raise ValueError(f"Quyền không hợp lệ: {', '.join(bad[:5])}.")
        return list(dict.fromkeys(v))


class AdminCreateUserBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(..., min_length=3, max_length=32)
    password: str = Field(..., min_length=6, max_length=128)
    initial_credits: int = Field(default=10, ge=0, le=10000)
    note: str = Field(default="Admin tạo tài khoản", max_length=120)

    @field_validator("password", mode="before")
    @classmethod
    def _v_pw(cls, v: Any) -> str:
        return _check_non_blank_password(v, min_len=6, max_len=128)

    @field_validator("note", mode="before")
    @classmethod
    def _v_note(cls, v: Any) -> str:
        return sanitize_clean_text(v or "Admin tạo tài khoản", max_length=120)


class TopupBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delta: int = Field(..., ge=-10000, le=10000)
    note: str = Field(default="", max_length=120)

    @field_validator("delta")
    @classmethod
    def _v_delta(cls, v: int) -> int:
        if v == 0:
            raise ValueError("Số lượt điều chỉnh phải khác 0.")
        return v

    @field_validator("note", mode="before")
    @classmethod
    def _v_note(cls, v: Any) -> str:
        return sanitize_clean_text(v or "", max_length=120)


class UpdateUserBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    locked: Optional[bool] = None
    new_password: Optional[str] = Field(default=None, min_length=6, max_length=128)

    @field_validator("new_password", mode="before")
    @classmethod
    def _v_pw(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        return _check_non_blank_password(v, min_len=6, max_len=128)

    @model_validator(mode="after")
    def _require_any_field(self) -> "UpdateUserBody":
        if self.locked is None and self.new_password is None:
            raise ValueError("Cần cung cấp ít nhất một trường cập nhật (khóa tài khoản hoặc mật khẩu mới).")
        return self


class PipelineTraceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=1, max_length=4000)
    archetype_mode: Optional[str] = Field(default="AUTO", max_length=40)
    model_keys: List[str] = Field(..., min_length=1, max_length=4)


class DemoModeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    duration_minutes: int = Field(default=60, ge=5, le=240)
    warm_14b: Optional[bool] = None
    warm_7b: Optional[bool] = None


class CreateOrderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_plan: str = Field(..., pattern=r"^(PLUS|PRO|plus|pro)$")
    payment_method: str = Field(default="vietqr_demo", max_length=40)


class ReviewOrderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: str = Field(..., pattern=r"^(approve|reject)$")
    note: str = Field(default="", max_length=160)

    @field_validator("note", mode="before")
    @classmethod
    def _v_note(cls, v: Any) -> str:
        return sanitize_clean_text(v or "", max_length=160)


class TestSepayWebhookBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount_vnd: Optional[int] = Field(default=None, ge=0, le=50_000_000)


class SetUserPlanBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan: str = Field(..., pattern=r"^(FREE|PLUS|PRO|free|plus|pro)$")
    grant_cycle_credits: bool = True
    duration_days: int = Field(default=30, ge=1, le=365)
    note: str = Field(default="Admin đổi gói", max_length=120)

    @field_validator("note", mode="before")
    @classmethod
    def _v_note(cls, v: Any) -> str:
        return sanitize_clean_text(v or "Admin đổi gói", max_length=120)


class WarmupBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_type: Optional[str] = Field(default=None, max_length=64)
    target: Optional[str] = Field(default=None, max_length=16)


def _client_ip(request: Request) -> str:
    return extract_client_ip(request)


def _cookie_kwargs(request: Request, max_age: int, *, samesite: str = "lax") -> Dict[str, Any]:
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    return {
        "httponly": True,
        "samesite": samesite,
        "secure": is_https,
        "max_age": max_age,
        "path": "/",
    }


def _raise_ops(exc: OpsError) -> None:
    raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "detail": exc.detail})


class OpsGateMiddleware:
    """Pure ASGI middleware enforcing login, SaaS plan entitlements, multi-credit wallet, maintenance, and rate limits without buffering SSE."""

    def __init__(self, app: Any, ops_store: OpsStore) -> None:
        self.app = app
        self.ops = ops_store

    async def __call__(self, scope: Dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method") or "GET").upper()
        path = scope.get("path", "")
        is_chat = method == "POST" and path == "/api/v1/chat"
        is_compare = method == "POST" and path == "/api/v1/chat/compare"
        is_what_if = method == "POST" and path == "/api/v1/chat/what-if"
        is_verify = method == "POST" and path.startswith("/api/v1/verify/")
        is_search = path == "/api/v1/search" and method in ("GET", "POST")
        is_model_admin = method == "POST" and path in _MODEL_ADMIN_PATHS
        is_delete_session = method == "DELETE" and path.startswith("/api/v1/chat/session/")
        if not (is_chat or is_compare or is_what_if or is_verify or is_search or is_model_admin or is_delete_session):
            await self.app(scope, receive, send)
            return

        headers_map: Dict[bytes, bytes] = {}
        for k, v in scope.get("headers") or ():
            headers_map[k.lower()] = v

        client = scope.get("client")
        ip = extract_client_ip(headers_map, client_host=(client[0] if client else None))
        app_obj = scope.get("app")
        allowed = getattr(getattr(app_obj, "state", None), "allowed_origins", ()) or ()
        raw_cookie = headers_map.get(b"cookie", b"").decode("latin-1")
        user_tok: Optional[str] = None
        admin_tok: Optional[str] = None
        if raw_cookie:
            jar = SimpleCookie()
            try:
                jar.load(raw_cookie)
                if USER_COOKIE in jar:
                    user_tok = jar[USER_COOKIE].value
                if ADMIN_COOKIE in jar:
                    admin_tok = jar[ADMIN_COOKIE].value
            except Exception:
                user_tok = None
                admin_tok = None

        if not (is_verify or is_search):
            csrf_err = verify_csrf_scope(
                headers_map,
                method,
                str(scope.get("scheme") or "http"),
                allowed,
                has_auth_cookie=bool(user_tok or admin_tok),
            )
            if csrf_err is not None:
                c_status, c_code, c_detail = csrf_err
                resp = JSONResponse(status_code=c_status, content={"code": c_code, "detail": c_detail})
                await resp(scope, receive, send)
                return

        if is_delete_session:
            await self.app(scope, receive, send)
            return

        if is_verify or is_search:
            try:
                self.ops.check_verify_ip_limit(ip, limit_per_min=30)
            except OpsError as exc:
                self.ops.record_error(exc.status_code, path, ip, None, exc.detail)
                resp = JSONResponse(
                    status_code=exc.status_code,
                    headers={"Retry-After": "30"},
                    content={"code": exc.code, "detail": exc.detail},
                )
                await resp(scope, receive, send)
                return
            await self.app(scope, receive, send)
            return

        if is_model_admin:
            portal_actor = self.ops.verify_portal_token(admin_tok)
            if not portal_actor or PERM_MANAGE_CONFIG not in portal_actor.get("permissions", []):
                resp = JSONResponse(
                    status_code=401 if not portal_actor else 403,
                    content={
                        "code": "admin_auth_required" if not portal_actor else "insufficient_permissions",
                        "detail": "Chỉ quản trị viên có quyền cấu hình mới được phép điều khiển worker mô hình.",
                    },
                )
                await resp(scope, receive, send)
                return
            await self.app(scope, receive, send)
            return

        cfg = self.ops.get_config()
        if cfg.get("maintenance_mode"):
            resp = JSONResponse(
                status_code=503,
                content={
                    "code": "maintenance_mode",
                    "detail": "Hệ thống AI đang tạm bảo trì theo cấu hình quản trị. Vui lòng thử lại sau.",
                },
            )
            await resp(scope, receive, send)
            return

        user_rec = self.ops.verify_user_token(user_tok)
        username = user_rec["username"] if user_rec else None
        if not username:
            resp = JSONResponse(
                status_code=401,
                content={
                    "code": "auth_required",
                    "detail": "Vui lòng đăng nhập hoặc đăng ký tài khoản để sử dụng trợ lý AI.",
                },
            )
            await resp(scope, receive, send)
            return

        if is_what_if:
            effective_plan = str(user_rec.get("plan") or "FREE")
            try:
                self.ops.check_and_hit_rate_limit(ip, f"user:{username}", plan=effective_plan)
            except OpsError as exc:
                self.ops.record_error(exc.status_code, path, ip, username, exc.detail)
                resp = JSONResponse(
                    status_code=exc.status_code,
                    headers={"Retry-After": "30"},
                    content={"code": exc.code, "detail": exc.detail},
                )
                await resp(scope, receive, send)
                return
            state = scope.setdefault("state", {})
            state["ops_username"] = username
            state["ops_plan"] = effective_plan
            state["ops_ip"] = ip
            state["ops_store"] = self.ops
            await self.app(scope, receive, send)
            return

        requested_action: Optional[str] = MODEL_COMPARE if is_compare else None
        requested_session_id: Optional[str] = None
        app_receive = receive
        if is_chat or is_compare:
            chunks = []
            while True:
                msg = await receive()
                if msg.get("type") == "http.request":
                    body_part = msg.get("body", b"")
                    if body_part:
                        chunks.append(body_part)
                    if not msg.get("more_body", False):
                        break
                elif msg.get("type") == "http.disconnect":
                    break
            body_bytes = b"".join(chunks)
            if body_bytes:
                try:
                    parsed_body = json.loads(body_bytes.decode("utf-8"))
                    if isinstance(parsed_body, dict):
                        if is_chat:
                            requested_action = parsed_body.get("model_type")
                        sid_val = parsed_body.get("session_id")
                        if isinstance(sid_val, str) and sid_val.strip():
                            requested_session_id = sid_val.strip()
                except Exception:
                    pass

            sent_body = False

            async def replay_receive() -> Dict[str, Any]:
                nonlocal sent_body
                if not sent_body:
                    sent_body = True
                    return {"type": "http.request", "body": body_bytes, "more_body": False}
                return await receive()

            app_receive = replay_receive

        if requested_session_id:
            try:
                self.ops.bind_session_owner(requested_session_id, username)
            except OpsError as exc:
                self.ops.record_error(exc.status_code, path, ip, username, exc.detail)
                resp = JSONResponse(status_code=exc.status_code, content={"code": exc.code, "detail": exc.detail})
                await resp(scope, app_receive, send)
                return

        try:
            portal_actor = self.ops.verify_portal_token(admin_tok)
            is_admin = bool(portal_actor and PERM_USE_TEAM_MODELS in portal_actor.get("permissions", []))
            effective_plan, cost, resolved_action = self.ops.resolve_action_cost(
                username, requested_action, is_admin=is_admin
            )
        except OpsError as exc:
            self.ops.record_error(exc.status_code, path, ip, username, exc.detail)
            resp = JSONResponse(
                status_code=exc.status_code,
                content={
                    "code": exc.code,
                    "detail": exc.detail,
                    "required_plan": "PRO" if requested_action == MODEL_COMPARE else "PLUS",
                },
            )
            await resp(scope, app_receive, send)
            return

        session_key = f"user:{username}"
        try:
            self.ops.check_and_hit_rate_limit(ip, session_key, plan=effective_plan)
        except OpsError as exc:
            self.ops.record_error(exc.status_code, path, ip, username, exc.detail)
            resp = JSONResponse(
                status_code=exc.status_code,
                headers={"Retry-After": "30"},
                content={"code": exc.code, "detail": exc.detail},
            )
            await resp(scope, app_receive, send)
            return

        charged_user: Optional[str] = None
        action_label = (
            "So sánh nhiều mô hình"
            if resolved_action == MODEL_COMPARE
            else ("Hỏi đáp VietLaw 7B" if resolved_action == MODEL_7B else "Hỏi đáp VietLaw 14B")
        )
        try:
            self.ops.consume_credit(username, cost=cost, note=action_label)
            charged_user = username
        except OpsError as exc:
            resp = JSONResponse(
                status_code=exc.status_code,
                content={"code": exc.code, "detail": exc.detail, "required_credits": cost},
            )
            await resp(scope, app_receive, send)
            return

        state = scope.setdefault("state", {})
        state["resolved_model_type"] = resolved_action
        state["ops_username"] = username
        state["ops_plan"] = effective_plan
        state["ops_is_admin"] = is_admin

        status_code = 200

        async def send_wrapper(message: Dict[str, Any]) -> None:
            nonlocal status_code
            if message.get("type") == "http.response.start":
                status_code = int(message.get("status", 200))
            await send(message)

        try:
            await self.app(scope, app_receive, send_wrapper)
        except Exception as exc:
            if charged_user:
                self.ops.refund_credit(charged_user, cost=cost, note="Hoàn lượt do lỗi máy chủ")
            self.ops.record_error(500, path, ip, username, str(exc))
            raise

        model_bucket = "compare" if resolved_action == MODEL_COMPARE else ("7b" if resolved_action == MODEL_7B else "14b")
        if status_code >= 500 or state.get("ops_refund_reason"):
            if charged_user:
                self.ops.refund_credit(charged_user, cost=cost, note="Hoàn lượt do hệ thống gặp sự cố trong quá trình xử lý")
            self.ops.record_error(status_code, path, ip, username, f"HTTP {status_code}")
        else:
            self.ops.record_query(username or "admin", ip, model_bucket=model_bucket)


def register_ops_routes(
    fastapi_app: FastAPI,
    ops_store: OpsStore,
    *,
    trigger_warmup: Optional[Callable[..., Any]] = None,
    set_demo_mode: Optional[Callable[..., Any]] = None,
    on_config_updated: Optional[Callable[[Dict[str, Any]], Any]] = None,
) -> None:
    """Attach User Auth/Wallet, SaaS Billing, Warmup, and /admin Ops endpoints + Middleware."""

    fastapi_app.state.ops_store = ops_store
    fastapi_app.add_middleware(OpsGateMiddleware, ops_store=ops_store)
    last_warmup_ts: Dict[str, float] = {"7b": 0.0, "14b": 0.0, "both": 0.0}

    def _require_portal(request: Request, required_perm: Optional[str] = None) -> Dict[str, Any]:
        actor = ops_store.verify_portal_token(request.cookies.get(ADMIN_COOKIE))
        if not actor:
            raise HTTPException(status_code=401, detail={"code": "admin_auth_required", "detail": "Yêu cầu đăng nhập quản trị."})
        verify_admin_origin(request, getattr(fastapi_app.state, "allowed_origins", ()))
        if required_perm and required_perm not in actor.get("permissions", []):
            raise HTTPException(
                status_code=403,
                detail={"code": "insufficient_permissions", "detail": f"Vai trò '{actor.get('role')}' không có quyền '{required_perm}'."},
            )
        return actor

    def _require_admin(request: Request) -> str:
        return _require_portal(request, None)["username"]

    def _current_user(request: Request) -> Optional[Dict[str, Any]]:
        return ops_store.verify_user_token(request.cookies.get(USER_COOKIE))

    def _fire_warmup(target: str = "14b", *, force: bool = False) -> bool:
        t = target if target in ("7b", "14b", "both") else "14b"
        now = time.monotonic()
        if not force and (now - last_warmup_ts.get(t, 0.0)) < 30.0:
            return False
        last_warmup_ts[t] = now
        ops_store.mark_gpu_warmup(worker=t)
        if trigger_warmup is not None:
            try:
                trigger_warmup(t)
            except TypeError:
                trigger_warmup()
        return True

    # ------------------------------------------------------------------
    # User Auth, Wallet & SaaS Billing Routes
    # ------------------------------------------------------------------
    @fastapi_app.get("/api/v1/auth/me", tags=["OpsAuth"])
    async def auth_me(request: Request) -> Dict[str, Any]:
        cfg = ops_store.get_config()
        user = _current_user(request)
        portal_actor = ops_store.verify_portal_token(request.cookies.get(ADMIN_COOKIE))
        is_admin = bool(portal_actor and PERM_USE_TEAM_MODELS in portal_actor.get("permissions", []))
        pending_orders = (
            len(ops_store.list_orders(username=user["username"], status="PENDING"))
            if user is not None
            else 0
        )
        available_models = ops_store.list_visible_models(
            plan=(user or {}).get("plan"),
            is_admin=is_admin,
            permissions=(user or {}).get("permissions"),
            builtin_backends=getattr(fastapi_app.state, "model_backends", None),
        )
        g_cfg = GoogleOAuthConfig.from_env()
        e_cfg = EmailSenderConfig.from_env()
        sepay_cfg = SePayConfig.from_env()
        return {
            "ops_enabled": True,
            "authenticated": user is not None,
            "is_admin": is_admin,
            "user": user,
            "plans": ops_store.get_plan_catalog(cfg),
            "available_models": available_models,
            "features": {
                "enable_7b_worker": bool(cfg.get("enable_7b_worker", True)),
                "enable_14b_worker": bool(cfg.get("enable_14b_worker", True)),
                "enable_ab_compare": bool(cfg.get("enable_ab_compare", True)),
            },
            "pending_orders_count": pending_orders,
            "allow_self_register": bool(cfg.get("allow_self_register", True)),
            "google_oauth_enabled": bool(cfg.get("allow_google_login", True)) and g_cfg.is_configured,
            "google_oauth_configured": g_cfg.is_configured,
            "email_verification_enabled": e_cfg.is_configured or (getattr(fastapi_app.state, "email_otp_sender", None) is not None),
            "billing": sepay_cfg.public_bank_info(),
            "order_expiry_minutes": int(cfg.get("order_expiry_minutes", 15)),
            "signup_bonus_credits": int(cfg.get("signup_bonus_credits", 5)),
            "auto_warmup_on_focus": bool(cfg.get("auto_warmup_on_focus", True)),
            "maintenance_mode": bool(cfg.get("maintenance_mode", False)),
            "gpu": ops_store.get_gpu_status(),
        }

    @fastapi_app.get("/api/v1/billing/plans", tags=["Billing"])
    async def billing_plans() -> Dict[str, Any]:
        cfg = ops_store.get_config()
        return {
            "plans": ops_store.get_plan_catalog(cfg),
            "benchmark": {
                "7b": {"label": "VietLaw 7B - Tiêu chuẩn", "qa50_mean": 7.41, "qa50_pass_pct": 50.0, "eval140_pass_pct": 57.9},
                "14b": {
                    "label": "VietLaw 14B - Chuyên sâu",
                    "qa50_mean": 9.44,
                    "qa50_pass_pct": 94.0,
                    "eval140_pass_pct": 90.0,
                    "inherit_pass": "10/10",
                    "hallucinations": 0,
                    "hard145_mean": 8.32,
                    "hard145_conclusion_pct": 93.8,
                },
                "retrieval": {
                    "hit_at_5_pct": 99.26,
                    "recall_at_5_pct": 88.68,
                    "abstain_f1": 1.0,
                },
            },
        }

    @fastapi_app.get("/api/v1/billing/orders", tags=["Billing"])
    async def billing_my_orders(request: Request) -> Dict[str, Any]:
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail={"code": "auth_required", "detail": "Vui lòng đăng nhập."})
        return {
            "orders": ops_store.list_orders(username=user["username"]),
            "invoices": user.get("invoices") or [],
            "billing": SePayConfig.from_env().public_bank_info(),
        }

    @fastapi_app.post("/api/v1/billing/orders", tags=["Billing"])
    async def billing_create_order(body: CreateOrderBody, request: Request) -> Dict[str, Any]:
        verify_user_csrf(request, getattr(fastapi_app.state, "allowed_origins", ()))
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail={"code": "auth_required", "detail": "Vui lòng đăng nhập."})
        try:
            order = ops_store.create_upgrade_order(user["username"], body.target_plan, body.payment_method)
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "order": order, "billing": SePayConfig.from_env().public_bank_info()}

    @fastapi_app.post("/api/v1/billing/orders/{order_id}/cancel", tags=["Billing"])
    async def billing_cancel_order(order_id: str, request: Request) -> Dict[str, Any]:
        verify_user_csrf(request, getattr(fastapi_app.state, "allowed_origins", ()))
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail={"code": "auth_required", "detail": "Vui lòng đăng nhập."})
        try:
            order = ops_store.cancel_order(order_id, user["username"])
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "order": order}

    @fastapi_app.post("/api/v1/billing/webhook/sepay", tags=["Billing"])
    async def billing_sepay_webhook(payload: SePayWebhookPayload, request: Request) -> Dict[str, Any]:
        sepay_cfg = SePayConfig.from_env()
        if not sepay_cfg.is_webhook_configured:
            raise HTTPException(
                status_code=503,
                detail={"code": "sepay_not_configured", "detail": "Webhook SePay chưa được cấu hình."},
            )
        auth_header = request.headers.get("authorization")
        if not verify_sepay_api_key(auth_header, sepay_cfg.webhook_api_key):
            ops_store.record_error(
                401,
                "/api/v1/billing/webhook/sepay",
                _client_ip(request),
                None,
                "Webhook SePay bị từ chối do sai API Key.",
            )
            raise HTTPException(
                status_code=401,
                detail={"code": "invalid_webhook_key", "detail": "API Key SePay không hợp lệ."},
            )
        try:
            res = ops_store.process_sepay_webhook(payload, is_test=False, actor="sepay_webhook")
        except OpsError as exc:
            _raise_ops(exc)
        return {"success": True, **res}

    @fastapi_app.post("/api/v1/auth/register", tags=["OpsAuth"])
    async def auth_register(body: AuthCredentials, request: Request, response: Response) -> Dict[str, Any]:
        verify_user_csrf(request, getattr(fastapi_app.state, "allowed_origins", ()))
        try:
            user = ops_store.register_user(body.username, body.password, ip=_client_ip(request))
        except OpsError as exc:
            _raise_ops(exc)
        tok = ops_store.sign_user_token(user["username"])
        response.set_cookie(USER_COOKIE, tok, **_cookie_kwargs(request, 86400 * 7))
        return {"ok": True, "user": user}

    @fastapi_app.post("/api/v1/auth/login", tags=["OpsAuth"])
    async def auth_login(body: AuthCredentials, request: Request, response: Response) -> Dict[str, Any]:
        verify_user_csrf(request, getattr(fastapi_app.state, "allowed_origins", ()))
        try:
            user = ops_store.authenticate_user(body.username, body.password, ip=_client_ip(request))
        except OpsError as exc:
            _raise_ops(exc)
        tok = ops_store.sign_user_token(user["username"])
        response.set_cookie(USER_COOKIE, tok, **_cookie_kwargs(request, 86400 * 7))
        return {"ok": True, "user": user}

    @fastapi_app.post("/api/v1/auth/logout", tags=["OpsAuth"])
    async def auth_logout(request: Request, response: Response) -> Dict[str, Any]:
        verify_user_csrf(request, getattr(fastapi_app.state, "allowed_origins", ()))
        user = _current_user(request)
        if user is not None:
            ops_store.revoke_user_sessions(user["username"], actor=user["username"], note="Đăng xuất")
        response.delete_cookie(USER_COOKIE, path="/")
        return {"ok": True}

    @fastapi_app.post("/api/v1/auth/logout-all", tags=["OpsAuth"])
    async def auth_logout_all(request: Request, response: Response) -> Dict[str, Any]:
        verify_user_csrf(request, getattr(fastapi_app.state, "allowed_origins", ()))
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail={"code": "auth_required", "detail": "Vui lòng đăng nhập."})
        ops_store.revoke_user_sessions(user["username"], actor=user["username"], note="Đăng xuất mọi thiết bị")
        response.delete_cookie(USER_COOKIE, path="/")
        return {"ok": True}

    @fastapi_app.post("/api/v1/auth/change-password", tags=["OpsAuth"])
    async def auth_change_password(
        body: ChangePasswordBody, request: Request, response: Response
    ) -> Dict[str, Any]:
        verify_user_csrf(request, getattr(fastapi_app.state, "allowed_origins", ()))
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail={"code": "auth_required", "detail": "Vui lòng đăng nhập."})
        try:
            updated = ops_store.change_user_password(
                user["username"], body.current_password, body.new_password
            )
        except OpsError as exc:
            _raise_ops(exc)
        tok = ops_store.sign_user_token(updated["username"])
        response.set_cookie(USER_COOKIE, tok, **_cookie_kwargs(request, 86400 * 7))
        return {"ok": True, "user": updated}

    @fastapi_app.post("/api/v1/auth/email/request-code", tags=["OpsAuth"])
    async def auth_request_email_code(body: RequestEmailCodeBody, request: Request) -> Dict[str, Any]:
        verify_user_csrf(request, getattr(fastapi_app.state, "allowed_origins", ()))
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail={"code": "auth_required", "detail": "Vui lòng đăng nhập."})
        custom_sender = getattr(fastapi_app.state, "email_otp_sender", None)
        e_cfg = EmailSenderConfig.from_env()
        if custom_sender is None and not e_cfg.is_configured:
            raise HTTPException(
                status_code=503,
                detail={"code": "email_not_configured", "detail": "Hệ thống chưa cấu hình cổng gửi email xác thực."},
            )
        ip = _client_ip(request)
        try:
            otp, meta = ops_store.request_email_verification(
                user["username"],
                body.email,
                current_password=body.current_password,
                ip=ip,
            )
        except OpsError as exc:
            _raise_ops(exc)

        try:
            if custom_sender is not None:
                res = custom_sender(to_email=meta["pending_email"], username=user["username"], otp=otp)
                if inspect.isawaitable(res):
                    await res
            else:
                await send_email_verification_otp_async(
                    e_cfg,
                    to_email=meta["pending_email"],
                    username=user["username"],
                    otp=otp,
                    ttl_minutes=10,
                )
        except EmailDeliveryError as exc:
            ops_store.clear_pending_email_otp(user["username"])
            ops_store.record_error(502, "/api/v1/auth/email/request-code", ip, user["username"], exc.detail)
            raise HTTPException(status_code=502, detail={"code": exc.code, "detail": exc.detail}) from exc
        except Exception as exc:
            ops_store.clear_pending_email_otp(user["username"])
            ops_store.record_error(502, "/api/v1/auth/email/request-code", ip, user["username"], str(exc))
            raise HTTPException(
                status_code=502,
                detail={"code": "email_send_failed", "detail": "Không thể gửi email xác thực lúc này."},
            ) from exc

        return {"ok": True, **meta}

    @fastapi_app.post("/api/v1/auth/email/verify-code", tags=["OpsAuth"])
    async def auth_verify_email_code(body: VerifyEmailCodeBody, request: Request) -> Dict[str, Any]:
        verify_user_csrf(request, getattr(fastapi_app.state, "allowed_origins", ()))
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail={"code": "auth_required", "detail": "Vui lòng đăng nhập."})
        try:
            updated = ops_store.confirm_email_verification(user["username"], body.otp)
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "user": updated}

    def _google_redirect_error(code: str, *, clear_state: bool = True) -> RedirectResponse:
        resp = RedirectResponse(url=f"/?auth_error={quote(code, safe='')}", status_code=302)
        if clear_state:
            resp.delete_cookie(OAUTH_STATE_COOKIE, path="/")
        return resp

    @fastapi_app.get("/api/v1/auth/google/login", tags=["OpsAuth"])
    async def auth_google_login(request: Request) -> RedirectResponse:
        cfg = ops_store.get_config()
        if not bool(cfg.get("allow_google_login", True)):
            return _google_redirect_error("google_login_disabled", clear_state=False)
        g_cfg = GoogleOAuthConfig.from_env()
        if not g_cfg.is_configured:
            return _google_redirect_error("google_not_configured", clear_state=False)

        state = secrets.token_urlsafe(24)
        nonce = secrets.token_urlsafe(24)
        code_verifier, code_challenge = generate_pkce_pair()
        try:
            cookie_val = sign_oauth_state(
                ops_store._signing_secret,
                state=state,
                nonce=nonce,
                code_verifier=code_verifier,
                ttl_sec=600,
            )
        except GoogleOAuthError as exc:
            ops_store.record_error(500, "/api/v1/auth/google/login", _client_ip(request), None, exc.detail)
            return _google_redirect_error(exc.code, clear_state=False)

        auth_url = build_google_authorize_url(
            g_cfg,
            state=state,
            nonce=nonce,
            code_challenge=code_challenge,
        )
        resp = RedirectResponse(url=auth_url, status_code=302)
        resp.set_cookie(OAUTH_STATE_COOKIE, cookie_val, **_cookie_kwargs(request, 600, samesite="lax"))
        return resp

    @fastapi_app.get("/api/v1/auth/google/callback", tags=["OpsAuth"])
    async def auth_google_callback(request: Request) -> RedirectResponse:
        ip = _client_ip(request)
        oauth_err = (request.query_params.get("error") or "").strip()
        if oauth_err:
            code = "access_denied" if oauth_err == "access_denied" else "google_auth_failed"
            return _google_redirect_error(code, clear_state=True)

        cfg = ops_store.get_config()
        if not bool(cfg.get("allow_google_login", True)):
            return _google_redirect_error("google_login_disabled", clear_state=True)
        g_cfg = GoogleOAuthConfig.from_env()
        if not g_cfg.is_configured:
            return _google_redirect_error("google_not_configured", clear_state=True)

        code = (request.query_params.get("code") or "").strip()
        state = (request.query_params.get("state") or "").strip()
        if not code or not state:
            return _google_redirect_error("oauth_state_invalid", clear_state=True)

        try:
            state_payload = verify_oauth_state(
                ops_store._signing_secret,
                request.cookies.get(OAUTH_STATE_COOKIE),
                expected_state=state,
            )
            exchanger = getattr(fastapi_app.state, "google_token_exchanger", None)
            if exchanger is not None:
                res = exchanger(
                    g_cfg,
                    code=code,
                    code_verifier=str(state_payload["code_verifier"]),
                    expected_nonce=str(state_payload["nonce"]),
                )
                ident = await res if inspect.isawaitable(res) else res
            else:
                ident = await exchange_code_for_google_identity(
                    g_cfg,
                    code=code,
                    code_verifier=str(state_payload["code_verifier"]),
                    expected_nonce=str(state_payload["nonce"]),
                )
        except GoogleOAuthError as exc:
            ops_store.record_error(401, "/api/v1/auth/google/callback", ip, None, exc.detail)
            return _google_redirect_error(exc.code, clear_state=True)
        except Exception as exc:
            ops_store.record_error(500, "/api/v1/auth/google/callback", ip, None, str(exc))
            return _google_redirect_error("google_exchange_failed", clear_state=True)

        try:
            user, is_new = ops_store.authenticate_or_register_google_user(
                google_sub=str(ident.get("sub") or ""),
                email=str(ident.get("email") or ""),
                display_name=str(ident.get("name") or ""),
                ip=ip,
            )
        except OpsError as exc:
            ops_store.record_error(exc.status_code, "/api/v1/auth/google/callback", ip, None, exc.detail)
            return _google_redirect_error(exc.code, clear_state=True)

        tok = ops_store.sign_user_token(user["username"])
        dest = "/?auth_google=registered" if is_new else "/?auth_google=signed_in"
        resp = RedirectResponse(url=dest, status_code=302)
        resp.delete_cookie(OAUTH_STATE_COOKIE, path="/")
        resp.set_cookie(USER_COOKIE, tok, **_cookie_kwargs(request, 86400 * 7, samesite="lax"))
        return resp

    @fastapi_app.post("/api/v1/warmup", tags=["OpsAuth"])
    async def user_warmup(request: Request, body: Optional[WarmupBody] = None) -> Dict[str, Any]:
        cfg = ops_store.get_config()
        if not cfg.get("auto_warmup_on_focus", True):
            return {"triggered": False, "reason": "disabled"}
        if cfg.get("maintenance_mode"):
            return {"triggered": False, "reason": "maintenance"}
        user = _current_user(request)
        if user is None:
            return {"triggered": False, "reason": "unauthenticated"}
        req_m = (body.model_type if body else None) or user["plan_capabilities"]["default_model"]
        target = "14b" if (req_m == MODEL_14B and MODEL_14B in user["plan_capabilities"]["allowed_models"]) else "7b"
        triggered = _fire_warmup(target=target)
        return {"triggered": triggered, "target": target, "gpu": ops_store.get_gpu_status()}

    # ------------------------------------------------------------------
    # Admin Ops Routes
    # ------------------------------------------------------------------
    @fastapi_app.post("/api/v1/admin/login", tags=["AdminOps"])
    async def admin_login(body: AdminLoginBody, request: Request, response: Response) -> Dict[str, Any]:
        verify_admin_origin(request, getattr(fastapi_app.state, "allowed_origins", ()))
        try:
            actor = ops_store.authenticate_portal_user(body.username, body.password, ip=_client_ip(request))
        except OpsError as exc:
            _raise_ops(exc)
        tok = ops_store.sign_portal_token(
            actor["role"],
            actor["username"],
            token_version=int(actor.get("token_version") or 1),
            ttl_sec=86400,
        )
        response.set_cookie(ADMIN_COOKIE, tok, **_cookie_kwargs(request, 86400, samesite="strict"))
        return {"ok": True, "actor": actor}

    @fastapi_app.post("/api/v1/admin/logout", tags=["AdminOps"])
    async def admin_logout(request: Request, response: Response) -> Dict[str, Any]:
        verify_admin_origin(request, getattr(fastapi_app.state, "allowed_origins", ()))
        actor = ops_store.verify_portal_token(request.cookies.get(ADMIN_COOKIE))
        if actor is not None:
            if actor.get("is_break_glass"):
                ops_store.bump_admin_token_version()
            else:
                ops_store.revoke_user_sessions(actor["username"], actor=actor["username"], note="Đăng xuất cổng quản trị")
        response.delete_cookie(ADMIN_COOKIE, path="/")
        return {"ok": True}

    @fastapi_app.get("/api/v1/admin/me", tags=["AdminOps"])
    async def admin_me(request: Request) -> Dict[str, Any]:
        actor = _require_portal(request, PERM_VIEW_DASHBOARD)
        return {"authenticated": True, "actor": actor}

    _BENCHMARK_SUMMARY: Dict[str, Any] = {
        "7b": {
            "label": "VietLaw 7B - Tiêu chuẩn",
            "qa50_mean": 7.41,
            "qa50_pass_pct": 50.0,
            "eval140_pass_pct": 57.9,
        },
        "14b": {
            "label": "VietLaw 14B - Chuyên sâu",
            "qa50_mean": 9.44,
            "qa50_pass_pct": 94.0,
            "eval140_pass_pct": 90.0,
            "inherit_pass": "10/10",
            "hallucinations": 0,
            "hard145_mean": 8.32,
            "hard145_conclusion_pct": 93.8,
        },
        "retrieval": {
            "hit_at_5_pct": 99.26,
            "recall_at_5_pct": 88.68,
            "abstain_f1": 1.0,
        },
        "beta": {
            "models": ["VietLaw 3B - beta", "VietLaw 7B - beta"],
            "method": "QLoRA r=16",
            "prompt_format": "Chuẩn 4 mục (nhóm PBL6)",
        },
    }

    def _safe_feedback_summary() -> Dict[str, int]:
        s_store = getattr(fastapi_app.state, "session_store", None)
        if s_store is not None and hasattr(s_store, "get_feedback_summary"):
            try:
                raw = s_store.get_feedback_summary() or {}
                return {
                    "total": int(raw.get("total", 0)),
                    "positive": int(raw.get("positive", 0)),
                    "negative": int(raw.get("negative", 0)),
                }
            except Exception:
                pass
        return {"total": 0, "positive": 0, "negative": 0}

    @fastapi_app.get("/api/v1/admin/feedback-summary", tags=["AdminOps"])
    async def admin_feedback_summary(request: Request) -> Dict[str, Any]:
        _require_portal(request, PERM_VIEW_DASHBOARD)
        return {"feedback_summary": _safe_feedback_summary()}

    @fastapi_app.post("/api/v1/admin/pipeline-trace", tags=["AdminOps"])
    async def admin_pipeline_trace(body: PipelineTraceRequest, request: Request) -> Dict[str, Any]:
        verify_user_csrf(request, getattr(fastapi_app.state, "allowed_origins", ()))
        actor = _require_portal(request, PERM_VIEW_DASHBOARD)

        from VietLawAssist_Cloud_V2.backend.pipeline_trace import run_pipeline_trace

        cfg = ops_store.get_config()
        keys = [str(k or "").strip() for k in body.model_keys if str(k or "").strip()]
        if not keys or len(keys) > 4:
            raise HTTPException(status_code=422, detail="Cần chọn từ 1 đến 4 mô hình hợp lệ.")

        if len(keys) >= 2:
            cost = int(cfg.get("pro_ab_cost", 3) or 3)
        elif keys[0] == "vietlaw-14b":
            cost = int(cfg.get("pro_14b_cost", 1) or 1)
        else:
            custom = ops_store.get_custom_model(keys[0])
            cost = int(custom.get("credit_cost", 1)) if custom else 1

        charged = 0
        credits_remaining: Optional[int] = None
        actor_uname = str(actor.get("username") or "").strip().lower()
        is_break_glass = bool(actor.get("is_break_glass"))

        if not is_break_glass and actor_uname:
            try:
                user_after = ops_store.consume_credit(
                    actor_uname,
                    cost,
                    note=f"Kiểm tra luồng ({len(keys)} mô hình)",
                )
                charged = cost
                credits_remaining = int(user_after.get("credits", 0))
            except OpsError as exc:
                _raise_ops(exc)

        async def _run_blocking(fn: Any, *args: Any, **kwargs: Any) -> Any:
            return await asyncio.to_thread(fn, *args, **kwargs)

        try:
            trace_res = await run_pipeline_trace(
                fastapi_app,
                query=body.query,
                archetype_mode=body.archetype_mode,
                model_keys=keys,
                run_blocking=_run_blocking,
            )
        except Exception:
            if charged > 0 and actor_uname:
                ops_store.refund_credit(actor_uname, charged, note="Hoàn lượt do lỗi kiểm tra luồng")
                charged = 0
            raise

        results = trace_res.get("results") or []
        if charged > 0 and actor_uname and results and all(r.get("status") == "error" for r in results):
            ops_store.refund_credit(actor_uname, charged, note="Hoàn lượt do tất cả nhánh kiểm tra luồng bị lỗi")
            charged = 0
            u_now = ops_store.get_user(actor_uname)
            if u_now is not None:
                credits_remaining = int(u_now.get("credits", 0))

        return {
            **trace_res,
            "credits_charged": charged,
            "credits_remaining": credits_remaining,
        }

    @fastapi_app.get("/api/v1/admin/dashboard", tags=["AdminOps"])
    async def admin_dashboard(request: Request) -> Dict[str, Any]:
        actor = _require_portal(request, PERM_VIEW_DASHBOARD)
        perms = set(actor.get("permissions") or [])
        dash = ops_store.get_dashboard_data()
        dash["actor"] = actor
        dash["feedback_summary"] = _safe_feedback_summary()
        dash["benchmark"] = _BENCHMARK_SUMMARY
        if PERM_MANAGE_CONFIG in perms or PERM_VIEW_ANALYTICS in perms:
            dash["google_oauth_status"] = GoogleOAuthConfig.from_env().public_diagnostics()
            dash["email_smtp_status"] = EmailSenderConfig.from_env().public_diagnostics()
        if PERM_MANAGE_ALL_MODELS not in perms and PERM_VIEW_ANALYTICS not in perms:
            dash["custom_models"] = [
                m for m in dash.get("custom_models", [])
                if (m.get("owner_username") or "").lower() == actor["username"].lower()
            ]
        if PERM_VIEW_ANALYTICS not in perms:
            dash["users"] = []
            dash["orders"] = []
            dash["recent_errors"] = []
            dash["recent_txns"] = []
            dash.pop("business_analytics", None)
        return dash

    @fastapi_app.patch("/api/v1/admin/config", tags=["AdminOps"])
    async def admin_update_config(patch: AdminConfigPatch, request: Request) -> Dict[str, Any]:
        _require_portal(request, PERM_MANAGE_CONFIG)
        patch_dict = patch.model_dump(exclude_unset=True)
        try:
            cfg = ops_store.update_config(patch_dict, allow_internal=False)
        except OpsError as exc:
            _raise_ops(exc)
        if on_config_updated is not None:
            try:
                on_config_updated(cfg)
            except Exception:
                pass
        return {"ok": True, "config": cfg}

    @fastapi_app.post("/api/v1/admin/demo-mode", tags=["AdminOps"])
    async def admin_demo_mode(body: DemoModeBody, request: Request) -> Dict[str, Any]:
        _require_portal(request, PERM_MANAGE_CONFIG)
        now = time.time()
        until = now + (body.duration_minutes * 60) if body.enabled else 0.0
        started = now if body.enabled else 0.0
        patch: Dict[str, Any] = {"demo_mode_until": until, "demo_started_ts": started}
        if body.warm_14b is not None:
            patch["demo_warm_14b"] = bool(body.warm_14b)
        if body.warm_7b is not None:
            patch["demo_warm_7b"] = bool(body.warm_7b)
        cfg = ops_store.update_config(patch, allow_internal=True)
        warm_14b = bool(cfg.get("demo_warm_14b", True))
        warm_7b = bool(cfg.get("demo_warm_7b", False))
        if set_demo_mode is not None:
            try:
                set_demo_mode(body.enabled, body.duration_minutes, warm_14b, warm_7b)
            except TypeError:
                set_demo_mode(body.enabled, body.duration_minutes)
        if body.enabled:
            if warm_14b and warm_7b:
                _fire_warmup("both", force=True)
            elif warm_14b:
                _fire_warmup("14b", force=True)
            elif warm_7b:
                _fire_warmup("7b", force=True)
        return {"ok": True, "config": cfg, "gpu": ops_store.get_gpu_status()}

    @fastapi_app.post("/api/v1/admin/warmup", tags=["AdminOps"])
    async def admin_warmup(request: Request, body: Optional[WarmupBody] = None) -> Dict[str, Any]:
        _require_portal(request, PERM_MANAGE_CONFIG)
        target = (body.target if body and body.target in ("7b", "14b", "both") else "14b")
        triggered = _fire_warmup(target=target, force=True)
        return {"ok": True, "triggered": triggered, "target": target, "gpu": ops_store.get_gpu_status()}

    @fastapi_app.get("/api/v1/admin/orders", tags=["AdminOps"])
    async def admin_list_orders(request: Request, status: str = "") -> Dict[str, Any]:
        actor = _require_portal(request, PERM_VIEW_DASHBOARD)
        perms = set(actor.get("permissions") or [])
        if PERM_MANAGE_BILLING not in perms and PERM_VIEW_ANALYTICS not in perms:
            raise HTTPException(status_code=403, detail={"code": "insufficient_permissions", "detail": "Không có quyền xem đơn hàng."})
        return {"orders": ops_store.list_orders(status=status or None)}

    @fastapi_app.post("/api/v1/admin/orders/{order_id}/review", tags=["AdminOps"])
    async def admin_review_order(order_id: str, body: ReviewOrderBody, request: Request) -> Dict[str, Any]:
        actor = _require_portal(request, PERM_MANAGE_BILLING)
        try:
            res = ops_store.review_order(order_id, body.action, admin_note=body.note, actor=actor["username"])
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, **res}

    @fastapi_app.post("/api/v1/admin/orders/{order_id}/test-sepay-webhook", tags=["AdminOps"])
    async def admin_test_sepay_webhook(
        order_id: str, body: TestSepayWebhookBody, request: Request
    ) -> Dict[str, Any]:
        actor = _require_portal(request, PERM_MANAGE_BILLING)
        if actor.get("role") != ROLE_SUPER_ADMIN and not actor.get("is_break_glass"):
            raise HTTPException(
                status_code=403,
                detail={"code": "super_admin_required", "detail": "Chỉ Quản trị viên cấp cao mới được chạy kiểm thử Webhook SePay."},
            )
        cfg = ops_store.get_config(bypass_cache=True)
        if not bool(cfg.get("allow_sepay_test_webhook", False)):
            raise HTTPException(
                status_code=403,
                detail={"code": "test_webhook_disabled", "detail": "Chức năng kiểm thử Webhook SePay đang tắt trong cấu hình."},
            )
        orders = ops_store.list_orders()
        target = next((o for o in orders if o.get("order_id") == order_id), None)
        if target is None:
            raise HTTPException(status_code=404, detail={"code": "order_not_found", "detail": f"Không tìm thấy đơn hàng '{order_id}'."})
        amount = int(body.amount_vnd) if body.amount_vnd is not None else int(target.get("amount_vnd") or 0)
        synthetic = SePayWebhookPayload(
            id=f"TEST-{secrets.token_hex(4).upper()}",
            gateway="SePay-Test",
            transactionDate=time.strftime("%Y-%m-%d %H:%M:%S"),
            accountNumber=str(target.get("account_number") or "TEST"),
            content=f"MBVCB.TEST.{target.get('transfer_note') or order_id}.CT",
            transferType="in",
            transferAmount=amount,
            referenceCode=f"FT{secrets.token_hex(4).upper()}",
        )
        try:
            res = ops_store.process_sepay_webhook(synthetic, is_test=True, actor=actor["username"])
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, **res}

    @fastapi_app.post("/api/v1/admin/users/{username}/plan", tags=["AdminOps"])
    async def admin_set_user_plan(username: str, body: SetUserPlanBody, request: Request) -> Dict[str, Any]:
        actor = _require_portal(request, PERM_MANAGE_USERS)
        try:
            user = ops_store.set_user_plan(
                username,
                body.plan,
                grant_cycle_credits=body.grant_cycle_credits,
                duration_days=body.duration_days,
                note=body.note,
                actor=actor["username"],
            )
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "user": user}

    @fastapi_app.post("/api/v1/admin/users/{username}/role", tags=["AdminOps"])
    async def admin_set_user_role(username: str, body: SetUserRoleBody, request: Request) -> Dict[str, Any]:
        actor = _require_portal(request, PERM_MANAGE_ROLES)
        try:
            user = ops_store.set_user_role(
                username, body.role, actor=actor["username"], permissions=body.permissions
            )
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "user": user}

    @fastapi_app.post("/api/v1/admin/seed-demo-accounts", tags=["AdminOps"])
    async def admin_seed_demo_accounts(request: Request) -> Dict[str, Any]:
        actor = _require_portal(request, PERM_MANAGE_USERS)
        try:
            accounts = ops_store.seed_demo_accounts(actor=actor["username"])
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "accounts": accounts}

    @fastapi_app.get("/api/v1/admin/users", tags=["AdminOps"])
    async def admin_list_users(request: Request, q: str = "") -> Dict[str, Any]:
        actor = _require_portal(request, PERM_VIEW_DASHBOARD)
        perms = set(actor.get("permissions") or [])
        if PERM_MANAGE_USERS not in perms and PERM_VIEW_ANALYTICS not in perms:
            raise HTTPException(status_code=403, detail={"code": "insufficient_permissions", "detail": "Không có quyền xem danh sách người dùng."})
        return {"users": ops_store.list_users(query=q)}

    @fastapi_app.post("/api/v1/admin/users", tags=["AdminOps"])
    async def admin_create_user(body: AdminCreateUserBody, request: Request) -> Dict[str, Any]:
        actor = _require_portal(request, PERM_MANAGE_USERS)
        try:
            user = ops_store.create_user_by_admin(
                body.username, body.password, initial_credits=body.initial_credits, note=body.note, actor=actor["username"]
            )
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "user": user}

    @fastapi_app.post("/api/v1/admin/users/{username}/topup", tags=["AdminOps"])
    async def admin_topup_user(username: str, body: TopupBody, request: Request) -> Dict[str, Any]:
        actor = _require_portal(request, PERM_MANAGE_USERS)
        try:
            user = ops_store.adjust_credits(username, body.delta, actor=actor["username"], note=body.note)
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "user": user}

    @fastapi_app.patch("/api/v1/admin/users/{username}", tags=["AdminOps"])
    async def admin_update_user(username: str, body: UpdateUserBody, request: Request) -> Dict[str, Any]:
        actor = _require_portal(request, PERM_MANAGE_USERS)
        try:
            user = ops_store.update_user(
                username, locked=body.locked, new_password=body.new_password, actor=actor["username"]
            )
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "user": user}

    @fastapi_app.post("/api/v1/admin/users/{username}/revoke-sessions", tags=["AdminOps"])
    async def admin_revoke_user_sessions(username: str, request: Request) -> Dict[str, Any]:
        actor = _require_portal(request, PERM_MANAGE_USERS)
        try:
            user = ops_store.revoke_user_sessions(
                username, actor=actor["username"], note="Quản trị viên thu hồi mọi phiên đăng nhập"
            )
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "user": user}

    @fastapi_app.delete("/api/v1/admin/users/{username}", tags=["AdminOps"])
    async def admin_delete_user(username: str, request: Request) -> Dict[str, Any]:
        actor = _require_portal(request, PERM_MANAGE_USERS)
        target = ops_store.get_user(username)
        if target is not None and target.get("role") == ROLE_SUPER_ADMIN and PERM_MANAGE_ROLES not in actor.get("permissions", []):
            raise HTTPException(
                status_code=403,
                detail={"code": "insufficient_permissions", "detail": "Chỉ Quản trị viên có quyền phân quyền mới được xóa tài khoản Quản trị viên."},
            )
        try:
            result = ops_store.delete_user(
                username,
                actor=actor["username"],
                actor_is_break_glass=bool(actor.get("is_break_glass")),
            )
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, **result}

    @fastapi_app.get("/api/v1/admin/models", tags=["AdminOps"])
    async def admin_list_models(request: Request) -> Dict[str, Any]:
        actor = _require_portal(request, PERM_VIEW_DASHBOARD)
        perms = set(actor.get("permissions") or [])
        builtin = ops_store.list_visible_models(
            plan="PRO",
            is_admin=True,
            builtin_backends=getattr(fastapi_app.state, "model_backends", None),
        )
        builtin_only = [m for m in builtin if not m.get("is_custom")]
        custom = ops_store.list_custom_models(include_secrets=False)
        if PERM_MANAGE_ALL_MODELS not in perms and PERM_VIEW_ANALYTICS not in perms:
            custom = [
                m for m in custom
                if (m.get("owner_username") or "").lower() == actor["username"].lower()
            ]
        return {
            "builtin": builtin_only,
            "custom_models": custom,
        }

    @fastapi_app.post("/api/v1/admin/models", tags=["AdminOps"])
    async def admin_upsert_model(payload: Dict[str, Any], request: Request) -> Dict[str, Any]:
        actor = _require_portal(request)
        perms = set(actor.get("permissions") or [])
        if PERM_MANAGE_ALL_MODELS not in perms and PERM_MANAGE_OWN_MODELS not in perms:
            raise HTTPException(status_code=403, detail={"code": "insufficient_permissions", "detail": "Không có quyền quản lý mô hình."})
        data = dict(payload or {})
        mid = str(data.get("id") or "").strip().lower()
        existing = ops_store.get_custom_model(mid, include_secrets=False) if mid else None
        if PERM_MANAGE_ALL_MODELS not in perms:
            if existing is not None and (existing.get("owner_username") or "").lower() != actor["username"].lower():
                raise HTTPException(status_code=403, detail={"code": "model_ownership_conflict", "detail": "Bạn chỉ được chỉnh sửa mô hình do mình sở hữu."})
            data["owner_username"] = actor["username"]
            if str(data.get("visibility") or "pro_admin") == "all":
                raise HTTPException(
                    status_code=403,
                    detail={"code": "invalid_model_visibility", "detail": "Thành viên nhóm chỉ được đặt phạm vi 'Gói PRO & Quản trị' hoặc 'Chỉ Quản trị viên'."},
                )
            try:
                cost_val = int(data.get("credit_cost", 1))
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=422, detail={"code": "invalid_credit_cost", "detail": "Chi phí lượt hỏi phải là số nguyên từ 1 đến 5."}) from exc
            if cost_val < 1 or cost_val > 5:
                raise HTTPException(status_code=422, detail={"code": "invalid_credit_cost", "detail": "Thành viên nhóm chỉ được đặt chi phí lượt hỏi từ 1 đến 5."})
        try:
            saved = ops_store.upsert_custom_model(data)
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "model": saved}

    @fastapi_app.delete("/api/v1/admin/models/{model_id}", tags=["AdminOps"])
    async def admin_delete_model(model_id: str, request: Request) -> Dict[str, Any]:
        actor = _require_portal(request)
        perms = set(actor.get("permissions") or [])
        if PERM_MANAGE_ALL_MODELS not in perms and PERM_MANAGE_OWN_MODELS not in perms:
            raise HTTPException(status_code=403, detail={"code": "insufficient_permissions", "detail": "Không có quyền xóa mô hình."})
        if PERM_MANAGE_ALL_MODELS not in perms:
            existing = ops_store.get_custom_model(model_id, include_secrets=False)
            if existing is not None and (existing.get("owner_username") or "").lower() != actor["username"].lower():
                raise HTTPException(status_code=403, detail={"code": "model_ownership_conflict", "detail": "Bạn chỉ được xóa mô hình do mình sở hữu."})
        try:
            ops_store.delete_custom_model(model_id)
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "deleted": model_id}

    @fastapi_app.post("/api/v1/admin/models/{model_id}/probe", tags=["AdminOps"])
    async def admin_probe_model(model_id: str, request: Request) -> Dict[str, Any]:
        actor = _require_portal(request)
        perms = set(actor.get("permissions") or [])
        if PERM_MANAGE_ALL_MODELS not in perms and PERM_MANAGE_OWN_MODELS not in perms:
            raise HTTPException(status_code=403, detail={"code": "insufficient_permissions", "detail": "Không có quyền kiểm tra kết nối mô hình."})
        spec = ops_store.get_custom_model(model_id, include_secrets=True)
        if spec is None:
            raise HTTPException(status_code=404, detail={"code": "model_not_found", "detail": f"Không tìm thấy mô hình '{model_id}'."})
        if PERM_MANAGE_ALL_MODELS not in perms and (spec.get("owner_username") or "").lower() != actor["username"].lower():
            raise HTTPException(status_code=403, detail={"code": "model_ownership_conflict", "detail": "Bạn chỉ được kiểm tra kết nối mô hình do mình sở hữu."})
        base_url = str(spec.get("base_url") or "").strip()
        if not base_url:
            raise HTTPException(status_code=422, detail={"code": "missing_base_url", "detail": "Mô hình chưa được cấu hình địa chỉ máy chủ."})
        try:
            base_url = validate_safe_model_url(base_url, check_dns=True)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail={"code": "unsafe_model_url", "detail": str(exc)}) from exc
        from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient

        client = CloudLLMClient(
            base_url=base_url,
            model=str(spec.get("served_model_name") or model_id),
            api_key=str(spec.get("api_key") or ""),
            timeout=15.0,
            ready_timeout=15.0,
        )
        t0 = time.perf_counter()
        res = await client.check_ready(timeout=15.0)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return {"ok": bool(res.get("ready")), "latency_ms": latency_ms, **res}

    @fastapi_app.get("/api/v1/admin/export", tags=["AdminOps"])
    async def admin_export(request: Request) -> Response:
        _require_portal(request, PERM_MANAGE_CONFIG)
        payload = ops_store.export_snapshot()
        return Response(
            content=payload,
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="vietlaw-ops-export.json"'},
        )

    # Ensure SPA catch-all route stays last so newly added /api/v1/* GET routes match first
    routes = fastapi_app.router.routes
    spa_routes = [r for r in routes if getattr(r, "path", None) == "/{full_path:path}"]
    if spa_routes:
        other_routes = [r for r in routes if getattr(r, "path", None) != "/{full_path:path}"]
        fastapi_app.router.routes[:] = [*other_routes, *spa_routes]
