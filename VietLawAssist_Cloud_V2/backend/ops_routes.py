"""FastAPI routes & middleware for User Auth/Wallet, GPU Warmup, and /admin Ops."""
from __future__ import annotations

import json
import time
from http.cookies import SimpleCookie
from typing import Any, Callable, Dict, Optional

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse

from .ops_store import MODEL_7B, MODEL_14B, MODEL_COMPARE, OpsError, OpsStore

USER_COOKIE = "vietlaw_user_session"
ADMIN_COOKIE = "vietlaw_admin_session"


class AuthCredentials(BaseModel):
    username: str = Field(..., min_length=3, max_length=32)
    password: str = Field(..., min_length=6, max_length=128)


class AdminLoginBody(BaseModel):
    password: str = Field(..., min_length=1, max_length=256)


class AdminCreateUserBody(BaseModel):
    username: str = Field(..., min_length=3, max_length=32)
    password: str = Field(..., min_length=6, max_length=128)
    initial_credits: int = Field(default=10, ge=0, le=10000)
    note: str = Field(default="Admin tạo tài khoản", max_length=120)


class TopupBody(BaseModel):
    delta: int = Field(..., ge=-10000, le=10000)
    note: str = Field(default="", max_length=120)


class UpdateUserBody(BaseModel):
    locked: Optional[bool] = None
    new_password: Optional[str] = Field(default=None, min_length=6, max_length=128)


class DemoModeBody(BaseModel):
    enabled: bool
    duration_minutes: int = Field(default=60, ge=5, le=240)
    warm_14b: Optional[bool] = None
    warm_7b: Optional[bool] = None


class CreateOrderBody(BaseModel):
    target_plan: str = Field(..., pattern=r"^(PLUS|PRO|plus|pro)$")
    payment_method: str = Field(default="vietqr_demo", max_length=40)


class ReviewOrderBody(BaseModel):
    action: str = Field(..., pattern=r"^(approve|reject)$")
    note: str = Field(default="", max_length=160)


class SetUserPlanBody(BaseModel):
    plan: str = Field(..., pattern=r"^(FREE|PLUS|PRO|free|plus|pro)$")
    grant_cycle_credits: bool = True
    duration_days: int = Field(default=30, ge=1, le=365)
    note: str = Field(default="Admin đổi gói", max_length=120)


class WarmupBody(BaseModel):
    model_type: Optional[str] = None
    target: Optional[str] = None


def _client_ip(request: Request) -> str:
    fwd = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    return fwd or (request.client.host if request.client else "unknown")


def _cookie_kwargs(request: Request, max_age: int) -> Dict[str, Any]:
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    return {
        "httponly": True,
        "samesite": "lax",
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
        if scope.get("type") != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        is_chat = path == "/api/v1/chat"
        is_compare = path == "/api/v1/chat/compare"
        if not (is_chat or is_compare):
            await self.app(scope, receive, send)
            return

        headers_map: Dict[bytes, bytes] = {}
        for k, v in scope.get("headers") or ():
            headers_map[k.lower()] = v

        xff = headers_map.get(b"x-forwarded-for", b"").decode("latin-1").split(",")[0].strip()
        client = scope.get("client")
        ip = xff or (client[0] if client else "unknown")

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

        user_tok: Optional[str] = None
        raw_cookie = headers_map.get(b"cookie", b"").decode("latin-1")
        if raw_cookie:
            jar = SimpleCookie()
            try:
                jar.load(raw_cookie)
                if USER_COOKIE in jar:
                    user_tok = jar[USER_COOKIE].value
            except Exception:
                user_tok = None

        user_claims = self.ops.verify_token(user_tok, "user")
        username = user_claims[1] if user_claims else None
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

        requested_action: Optional[str] = MODEL_COMPARE if is_compare else None
        app_receive = receive
        if is_chat:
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
                        requested_action = parsed_body.get("model_type")
                except Exception:
                    requested_action = None

            sent_body = False

            async def replay_receive() -> Dict[str, Any]:
                nonlocal sent_body
                if not sent_body:
                    sent_body = True
                    return {"type": "http.request", "body": body_bytes, "more_body": False}
                return await receive()

            app_receive = replay_receive

        try:
            effective_plan, cost, resolved_action = self.ops.resolve_action_cost(username, requested_action)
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
            "So sánh A/B 7B vs 14B"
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
        if status_code >= 500:
            if charged_user:
                self.ops.refund_credit(charged_user, cost=cost, note=f"Hoàn lượt do lỗi HTTP {status_code}")
            self.ops.record_error(status_code, path, ip, username, f"HTTP {status_code}")
        else:
            self.ops.record_query(username or "admin", ip, model_bucket=model_bucket)


def register_ops_routes(
    fastapi_app: FastAPI,
    ops_store: OpsStore,
    *,
    trigger_warmup: Optional[Callable[..., Any]] = None,
    set_demo_mode: Optional[Callable[..., Any]] = None,
) -> None:
    """Attach User Auth/Wallet, SaaS Billing, Warmup, and /admin Ops endpoints + Middleware."""

    fastapi_app.add_middleware(OpsGateMiddleware, ops_store=ops_store)
    last_warmup_ts: Dict[str, float] = {"7b": 0.0, "14b": 0.0, "both": 0.0}

    def _require_admin(request: Request) -> str:
        claims = ops_store.verify_token(request.cookies.get(ADMIN_COOKIE), "admin")
        if not claims:
            raise HTTPException(status_code=401, detail={"code": "admin_auth_required", "detail": "Yêu cầu đăng nhập quản trị."})
        return claims[1]

    def _current_user(request: Request) -> Optional[Dict[str, Any]]:
        claims = ops_store.verify_token(request.cookies.get(USER_COOKIE), "user")
        if not claims:
            return None
        return ops_store.get_user(claims[1])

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
        pending_orders = (
            len(ops_store.list_orders(username=user["username"], status="PENDING"))
            if user is not None
            else 0
        )
        return {
            "ops_enabled": True,
            "authenticated": user is not None,
            "user": user,
            "plans": ops_store.get_plan_catalog(cfg),
            "features": {
                "enable_7b_worker": bool(cfg.get("enable_7b_worker", True)),
                "enable_14b_worker": bool(cfg.get("enable_14b_worker", True)),
                "enable_ab_compare": bool(cfg.get("enable_ab_compare", True)),
            },
            "pending_orders_count": pending_orders,
            "allow_self_register": bool(cfg.get("allow_self_register", True)),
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
                "7b": {"label": "VietLaw 7B (M4-v2 AWQ)", "qa50_mean": 7.41, "qa50_pass_pct": 50.0, "eval140_pass_pct": 57.9},
                "14b": {"label": "VietLaw 14B (M5 AWQ)", "qa50_mean": 9.45, "qa50_pass_pct": 92.0, "eval140_pass_pct": 90.0},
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
        }

    @fastapi_app.post("/api/v1/billing/orders", tags=["Billing"])
    async def billing_create_order(body: CreateOrderBody, request: Request) -> Dict[str, Any]:
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail={"code": "auth_required", "detail": "Vui lòng đăng nhập."})
        try:
            order = ops_store.create_upgrade_order(user["username"], body.target_plan, body.payment_method)
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "order": order}

    @fastapi_app.post("/api/v1/auth/register", tags=["OpsAuth"])
    async def auth_register(body: AuthCredentials, request: Request, response: Response) -> Dict[str, Any]:
        try:
            user = ops_store.register_user(body.username, body.password)
        except OpsError as exc:
            _raise_ops(exc)
        tok = ops_store.sign_token("user", user["username"])
        response.set_cookie(USER_COOKIE, tok, **_cookie_kwargs(request, 86400 * 7))
        return {"ok": True, "user": user}

    @fastapi_app.post("/api/v1/auth/login", tags=["OpsAuth"])
    async def auth_login(body: AuthCredentials, request: Request, response: Response) -> Dict[str, Any]:
        try:
            user = ops_store.authenticate_user(body.username, body.password)
        except OpsError as exc:
            _raise_ops(exc)
        tok = ops_store.sign_token("user", user["username"])
        response.set_cookie(USER_COOKIE, tok, **_cookie_kwargs(request, 86400 * 7))
        return {"ok": True, "user": user}

    @fastapi_app.post("/api/v1/auth/logout", tags=["OpsAuth"])
    async def auth_logout(response: Response) -> Dict[str, Any]:
        response.delete_cookie(USER_COOKIE, path="/")
        return {"ok": True}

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
        try:
            ops_store.verify_admin_password(body.password, _client_ip(request))
        except OpsError as exc:
            _raise_ops(exc)
        tok = ops_store.sign_token("admin", "admin", ttl_sec=86400)
        response.set_cookie(ADMIN_COOKIE, tok, **_cookie_kwargs(request, 86400))
        return {"ok": True}

    @fastapi_app.post("/api/v1/admin/logout", tags=["AdminOps"])
    async def admin_logout(response: Response) -> Dict[str, Any]:
        response.delete_cookie(ADMIN_COOKIE, path="/")
        return {"ok": True}

    @fastapi_app.get("/api/v1/admin/dashboard", tags=["AdminOps"])
    async def admin_dashboard(request: Request) -> Dict[str, Any]:
        _require_admin(request)
        return ops_store.get_dashboard_data()

    @fastapi_app.patch("/api/v1/admin/config", tags=["AdminOps"])
    async def admin_update_config(patch: Dict[str, Any], request: Request) -> Dict[str, Any]:
        _require_admin(request)
        try:
            cfg = ops_store.update_config(patch)
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "config": cfg}

    @fastapi_app.post("/api/v1/admin/demo-mode", tags=["AdminOps"])
    async def admin_demo_mode(body: DemoModeBody, request: Request) -> Dict[str, Any]:
        _require_admin(request)
        now = time.time()
        until = now + (body.duration_minutes * 60) if body.enabled else 0.0
        started = now if body.enabled else 0.0
        patch: Dict[str, Any] = {"demo_mode_until": until, "demo_started_ts": started}
        if body.warm_14b is not None:
            patch["demo_warm_14b"] = bool(body.warm_14b)
        if body.warm_7b is not None:
            patch["demo_warm_7b"] = bool(body.warm_7b)
        cfg = ops_store.update_config(patch)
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
        _require_admin(request)
        target = (body.target if body and body.target in ("7b", "14b", "both") else "14b")
        triggered = _fire_warmup(target=target, force=True)
        return {"ok": True, "triggered": triggered, "target": target, "gpu": ops_store.get_gpu_status()}

    @fastapi_app.get("/api/v1/admin/orders", tags=["AdminOps"])
    async def admin_list_orders(request: Request, status: str = "") -> Dict[str, Any]:
        _require_admin(request)
        return {"orders": ops_store.list_orders(status=status or None)}

    @fastapi_app.post("/api/v1/admin/orders/{order_id}/review", tags=["AdminOps"])
    async def admin_review_order(order_id: str, body: ReviewOrderBody, request: Request) -> Dict[str, Any]:
        _require_admin(request)
        try:
            res = ops_store.review_order(order_id, body.action, admin_note=body.note)
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, **res}

    @fastapi_app.post("/api/v1/admin/users/{username}/plan", tags=["AdminOps"])
    async def admin_set_user_plan(username: str, body: SetUserPlanBody, request: Request) -> Dict[str, Any]:
        _require_admin(request)
        try:
            user = ops_store.set_user_plan(
                username,
                body.plan,
                grant_cycle_credits=body.grant_cycle_credits,
                duration_days=body.duration_days,
                note=body.note,
            )
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "user": user}

    @fastapi_app.post("/api/v1/admin/seed-demo-accounts", tags=["AdminOps"])
    async def admin_seed_demo_accounts(request: Request) -> Dict[str, Any]:
        _require_admin(request)
        accounts = ops_store.seed_demo_accounts()
        return {"ok": True, "accounts": accounts}

    @fastapi_app.get("/api/v1/admin/users", tags=["AdminOps"])
    async def admin_list_users(request: Request, q: str = "") -> Dict[str, Any]:
        _require_admin(request)
        return {"users": ops_store.list_users(query=q)}

    @fastapi_app.post("/api/v1/admin/users", tags=["AdminOps"])
    async def admin_create_user(body: AdminCreateUserBody, request: Request) -> Dict[str, Any]:
        _require_admin(request)
        try:
            user = ops_store.create_user_by_admin(
                body.username, body.password, initial_credits=body.initial_credits, note=body.note
            )
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "user": user}

    @fastapi_app.post("/api/v1/admin/users/{username}/topup", tags=["AdminOps"])
    async def admin_topup_user(username: str, body: TopupBody, request: Request) -> Dict[str, Any]:
        _require_admin(request)
        try:
            user = ops_store.adjust_credits(username, body.delta, actor="admin", note=body.note)
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "user": user}

    @fastapi_app.patch("/api/v1/admin/users/{username}", tags=["AdminOps"])
    async def admin_update_user(username: str, body: UpdateUserBody, request: Request) -> Dict[str, Any]:
        _require_admin(request)
        try:
            user = ops_store.update_user(username, locked=body.locked, new_password=body.new_password)
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "user": user}

    @fastapi_app.get("/api/v1/admin/export", tags=["AdminOps"])
    async def admin_export(request: Request) -> Response:
        _require_admin(request)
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
