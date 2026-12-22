"""FastAPI routes & middleware for User Auth/Wallet, GPU Warmup, and /admin Ops."""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, Optional

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from .ops_store import OpsError, OpsStore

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


class OpsGateMiddleware(BaseHTTPMiddleware):
    """Enforces login, wallet credits, maintenance mode, and NAT-safe rate limits on POST /api/v1/chat."""

    def __init__(self, app: Any, ops_store: OpsStore) -> None:
        super().__init__(app)
        self.ops = ops_store

    async def dispatch(self, request: Request, call_next: Any) -> Response:
        if request.method != "POST" or request.url.path != "/api/v1/chat":
            return await call_next(request)

        ip = _client_ip(request)
        cfg = self.ops.get_config()
        if cfg.get("maintenance_mode"):
            return JSONResponse(
                status_code=503,
                content={
                    "code": "maintenance_mode",
                    "detail": "Hệ thống AI đang tạm bảo trì theo cấu hình quản trị. Vui lòng thử lại sau.",
                },
            )

        user_tok = request.cookies.get(USER_COOKIE)
        user_claims = self.ops.verify_token(user_tok, "user")
        username = user_claims[1] if user_claims else None

        if not username:
            return JSONResponse(
                status_code=401,
                content={
                    "code": "auth_required",
                    "detail": "Vui lòng đăng nhập hoặc đăng ký tài khoản để sử dụng trợ lý AI.",
                },
            )

        session_key = f"user:{username}"
        try:
            self.ops.check_and_hit_rate_limit(ip, session_key)
        except OpsError as exc:
            self.ops.record_error(exc.status_code, request.url.path, ip, username, exc.detail)
            return JSONResponse(
                status_code=exc.status_code,
                headers={"Retry-After": "30"},
                content={"code": exc.code, "detail": exc.detail},
            )

        charged_user: Optional[str] = None
        try:
            self.ops.consume_credit(username)
            charged_user = username
        except OpsError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"code": exc.code, "detail": exc.detail},
            )

        try:
            resp = await call_next(request)
        except Exception as exc:
            if charged_user:
                self.ops.refund_credit(charged_user, "Hoàn lượt do lỗi máy chủ")
            self.ops.record_error(500, request.url.path, ip, username, str(exc))
            raise

        if resp.status_code >= 500:
            if charged_user:
                self.ops.refund_credit(charged_user, f"Hoàn lượt do lỗi HTTP {resp.status_code}")
            self.ops.record_error(resp.status_code, request.url.path, ip, username, f"HTTP {resp.status_code}")
        else:
            self.ops.record_query(username or "admin", ip)
        return resp


def register_ops_routes(
    fastapi_app: FastAPI,
    ops_store: OpsStore,
    *,
    trigger_warmup: Optional[Callable[[], Any]] = None,
    set_demo_mode: Optional[Callable[[bool, int], Any]] = None,
) -> None:
    """Attach User Auth/Wallet, Warmup, and /admin Ops endpoints + Middleware."""

    fastapi_app.add_middleware(OpsGateMiddleware, ops_store=ops_store)
    last_warmup_ts = {"val": 0.0}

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

    def _fire_warmup() -> bool:
        now = time.monotonic()
        if (now - last_warmup_ts["val"]) < 30.0:
            return False
        last_warmup_ts["val"] = now
        ops_store.mark_gpu_warmup()
        if trigger_warmup is not None:
            trigger_warmup()
        return True

    # ------------------------------------------------------------------
    # User Auth & Wallet Routes
    # ------------------------------------------------------------------
    @fastapi_app.get("/api/v1/auth/me", tags=["OpsAuth"])
    async def auth_me(request: Request) -> Dict[str, Any]:
        cfg = ops_store.get_config()
        user = _current_user(request)
        return {
            "ops_enabled": True,
            "authenticated": user is not None,
            "user": user,
            "allow_self_register": bool(cfg.get("allow_self_register", True)),
            "signup_bonus_credits": int(cfg.get("signup_bonus_credits", 5)),
            "auto_warmup_on_focus": bool(cfg.get("auto_warmup_on_focus", True)),
            "maintenance_mode": bool(cfg.get("maintenance_mode", False)),
            "gpu": ops_store.get_gpu_status(),
        }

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
    async def user_warmup(request: Request) -> Dict[str, Any]:
        cfg = ops_store.get_config()
        if not cfg.get("auto_warmup_on_focus", True):
            return {"triggered": False, "reason": "disabled"}
        if cfg.get("maintenance_mode"):
            return {"triggered": False, "reason": "maintenance"}
        if _current_user(request) is None:
            return {"triggered": False, "reason": "unauthenticated"}
        triggered = _fire_warmup()
        return {"triggered": triggered, "gpu": ops_store.get_gpu_status()}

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
        cfg = ops_store.update_config({"demo_mode_until": until, "demo_started_ts": started})
        if set_demo_mode is not None:
            set_demo_mode(body.enabled, body.duration_minutes)
        if body.enabled:
            last_warmup_ts["val"] = 0.0
            _fire_warmup()
        return {"ok": True, "config": cfg, "gpu": ops_store.get_gpu_status()}

    @fastapi_app.post("/api/v1/admin/warmup", tags=["AdminOps"])
    async def admin_warmup(request: Request) -> Dict[str, Any]:
        _require_admin(request)
        last_warmup_ts["val"] = 0.0  # Allow explicit admin warmup immediately
        triggered = _fire_warmup()
        return {"ok": True, "triggered": triggered, "gpu": ops_store.get_gpu_status()}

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
