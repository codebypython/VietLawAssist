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
from .security import extract_client_ip, verify_admin_origin

USER_COOKIE = "vietlaw_user_session"
ADMIN_COOKIE = "vietlaw_admin_session"
_MODEL_ADMIN_PATHS = frozenset({"/api/v1/model/wake", "/api/v1/model/switch", "/api/v1/model/stop"})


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
        if scope.get("type") != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        is_chat = path == "/api/v1/chat"
        is_compare = path == "/api/v1/chat/compare"
        is_what_if = path == "/api/v1/chat/what-if"
        is_verify = path.startswith("/api/v1/verify/")
        is_model_admin = path in _MODEL_ADMIN_PATHS
        if not (is_chat or is_compare or is_what_if or is_verify or is_model_admin):
            await self.app(scope, receive, send)
            return

        headers_map: Dict[bytes, bytes] = {}
        for k, v in scope.get("headers") or ():
            headers_map[k.lower()] = v

        client = scope.get("client")
        ip = extract_client_ip(headers_map, client_host=(client[0] if client else None))

        if is_verify:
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

        if is_model_admin:
            admin_claims = self.ops.verify_token(admin_tok, "admin")
            if not admin_claims:
                resp = JSONResponse(
                    status_code=401,
                    content={"code": "admin_auth_required", "detail": "Chỉ quản trị viên mới được phép điều khiển worker mô hình."},
                )
                await resp(scope, receive, send)
                return
            origin = headers_map.get(b"origin", b"").decode("latin-1").strip()
            referer = headers_map.get(b"referer", b"").decode("latin-1").strip()
            check_url = origin or referer
            if check_url:
                from urllib.parse import urlsplit
                parsed = urlsplit(check_url)
                req_origin = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}" if parsed.scheme and parsed.netloc else ""
                host_hdr = (
                    headers_map.get(b"x-forwarded-host") or headers_map.get(b"host") or b""
                ).decode("latin-1").split(",")[0].strip().lower()
                proto_hdr = headers_map.get(b"x-forwarded-proto", b"http").decode("latin-1").split(",")[0].strip().lower()
                valid = {f"{proto_hdr}://{host_hdr}", f"https://{host_hdr}", f"http://{host_hdr}"} if host_hdr else set()
                app_obj = scope.get("app")
                allowed = getattr(getattr(app_obj, "state", None), "allowed_origins", ()) or ()
                for o in allowed:
                    po = urlsplit(o.strip())
                    if po.scheme and po.netloc:
                        valid.add(f"{po.scheme.lower()}://{po.netloc.lower()}")
                if not req_origin or req_origin not in valid:
                    resp = JSONResponse(
                        status_code=403,
                        content={"code": "csrf_origin_mismatch", "detail": "Yêu cầu quản trị bị từ chối do sai nguồn Origin/CSRF."},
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

        if is_what_if:
            user_rec = self.ops.get_user(username)
            if user_rec is None:
                resp = JSONResponse(
                    status_code=401,
                    content={"code": "auth_required", "detail": "Phiên đăng nhập không còn hợp lệ. Vui lòng đăng nhập lại."},
                )
                await resp(scope, receive, send)
                return
            if user_rec.get("locked"):
                resp = JSONResponse(
                    status_code=403,
                    content={"code": "account_locked", "detail": "Tài khoản của bạn đã bị khóa."},
                )
                await resp(scope, receive, send)
                return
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
            is_admin = bool(self.ops.verify_token(admin_tok, "admin"))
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

    fastapi_app.state.ops_store = ops_store
    fastapi_app.add_middleware(OpsGateMiddleware, ops_store=ops_store)
    last_warmup_ts: Dict[str, float] = {"7b": 0.0, "14b": 0.0, "both": 0.0}

    def _require_admin(request: Request) -> str:
        claims = ops_store.verify_token(request.cookies.get(ADMIN_COOKIE), "admin")
        if not claims:
            raise HTTPException(status_code=401, detail={"code": "admin_auth_required", "detail": "Yêu cầu đăng nhập quản trị."})
        verify_admin_origin(request, getattr(fastapi_app.state, "allowed_origins", ()))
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
        is_admin = bool(ops_store.verify_token(request.cookies.get(ADMIN_COOKIE), "admin"))
        pending_orders = (
            len(ops_store.list_orders(username=user["username"], status="PENDING"))
            if user is not None
            else 0
        )
        available_models = ops_store.list_visible_models(
            plan=(user or {}).get("plan"),
            is_admin=is_admin,
            builtin_backends=getattr(fastapi_app.state, "model_backends", None),
        )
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
        verify_admin_origin(request, getattr(fastapi_app.state, "allowed_origins", ()))
        try:
            ops_store.verify_admin_password(body.password, _client_ip(request))
        except OpsError as exc:
            _raise_ops(exc)
        tok = ops_store.sign_token("admin", "admin", ttl_sec=86400)
        response.set_cookie(ADMIN_COOKIE, tok, **_cookie_kwargs(request, 86400, samesite="strict"))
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

    @fastapi_app.get("/api/v1/admin/models", tags=["AdminOps"])
    async def admin_list_models(request: Request) -> Dict[str, Any]:
        _require_admin(request)
        builtin = ops_store.list_visible_models(
            plan="PRO",
            is_admin=True,
            builtin_backends=getattr(fastapi_app.state, "model_backends", None),
        )
        builtin_only = [m for m in builtin if not m.get("is_custom")]
        return {
            "builtin": builtin_only,
            "custom_models": ops_store.list_custom_models(include_secrets=False),
        }

    @fastapi_app.post("/api/v1/admin/models", tags=["AdminOps"])
    async def admin_upsert_model(payload: Dict[str, Any], request: Request) -> Dict[str, Any]:
        _require_admin(request)
        try:
            saved = ops_store.upsert_custom_model(payload)
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "model": saved}

    @fastapi_app.delete("/api/v1/admin/models/{model_id}", tags=["AdminOps"])
    async def admin_delete_model(model_id: str, request: Request) -> Dict[str, Any]:
        _require_admin(request)
        try:
            ops_store.delete_custom_model(model_id)
        except OpsError as exc:
            _raise_ops(exc)
        return {"ok": True, "deleted": model_id}

    @fastapi_app.post("/api/v1/admin/models/{model_id}/probe", tags=["AdminOps"])
    async def admin_probe_model(model_id: str, request: Request) -> Dict[str, Any]:
        _require_admin(request)
        spec = ops_store.get_custom_model(model_id, include_secrets=True)
        if spec is None:
            raise HTTPException(status_code=404, detail={"code": "model_not_found", "detail": f"Không tìm thấy mô hình '{model_id}'."})
        base_url = str(spec.get("base_url") or "").strip()
        if not base_url:
            raise HTTPException(status_code=422, detail={"code": "missing_base_url", "detail": "Mô hình chưa cấu hình base_url."})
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
