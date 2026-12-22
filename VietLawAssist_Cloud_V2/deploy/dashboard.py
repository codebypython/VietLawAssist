"""Account gateway and server-rendered dashboard. One ASGI worker per deployment."""
from __future__ import annotations

import asyncio
from collections import deque
from contextlib import closing
import hashlib
import hmac
import unicodedata
import json
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs
from uuid import UUID
import zlib

from anyio import CancelScope
from starlette.datastructures import MutableHeaders
from starlette.requests import Request, ClientDisconnect
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse
from . import account_pages as pages
from . import reader_sync as reader
from .modal_web import CAMPUS_REQUEST_SECONDS, Restricted, PrivateLLM, CampusLLM, MODEL
from .pilot_accounts import AccountStore, AccountError, MAX_ACCOUNTS
from .pilot_gateway import HEADERS, MAX_BODY, CLEAR
from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings

COOKIE = "__Host-vietlaw-user"
SESSION_SECONDS = 24 * 60 * 60
USERS = tuple(f"pilot{i}" for i in range(1, MAX_ACCOUNTS + 1))
NOTICE_COOKIE = "__Host-vietlaw-password-update"
CHANGE = "/auth/change-password"
ISSUE = "/auth/recovery-code"
RESET = "/auth/reset-password"
SECURITY_FORMS = {
    CHANGE: {"account_session", "current_password", "password", "confirm"},
    ISSUE: {"account_session", "current_password"},
    RESET: {"username", "recovery_code", "password", "confirm"},
}
WORK = {"/solve","/corpus","/curriculum","/verifiers"}
ERRORS = {
    "invalid_username":"Tên đăng nhập phải có 3–32 ký tự, bắt đầu bằng chữ hoặc số. Có thể dùng dấu chấm, gạch ngang và gạch dưới.",
    "invalid_password":"Mật khẩu cần 8–128 ký tự, không chứa ký tự điều khiển.",
    "taken":"Tên này đã được dùng. Hãy đăng nhập hoặc chọn tên khác.",
    "full": pages.FULL_MESSAGE,
}


SNAPSHOT_TIMEOUT = 2.0
READER_WAIT_SECONDS = 2.0
SYNC_WARNING = "Chưa xác nhận được lịch sử trên máy chủ. Hãy kiểm tra lại trong Tổng quan trước khi gửi lại bài."
SYNC_ERROR = {"type": "error", "code": "HISTORY_UNCONFIRMED", "message": SYNC_WARNING, "retryable": False}


def unavailable(message=SYNC_WARNING):
    return JSONResponse({"detail": message}, status_code=503, headers={"retry-after": "3"})


def _v3_accounts() -> frozenset[str]:
    if os.getenv("VIETLAW_V3_ENABLED") != "1":
        return frozenset()
    configured = os.getenv("VIETLAW_V3_ACCOUNTS")
    accounts = frozenset(USERS if configured is None else (slot.strip() for slot in configured.split(",")))
    if not accounts.issubset(USERS):
        raise ValueError("VIETLAW_V3_ACCOUNTS must contain valid student account slots")
    return accounts


def _replay_request_id(body: bytes) -> str | None:
    # The backend owns validation. Only a canonical UUID gets detached handling
    # and can share a gateway rate-limit entry with an earlier retry.
    try:
        payload = json.loads(body)
        request_id = payload.get("request_id") if isinstance(payload, dict) else None
        if isinstance(request_id, str) and len(request_id) == 36:
            parsed = UUID(request_id)
            if parsed.version == 4 and str(parsed) == request_id:
                return request_id
    except (ValueError, RecursionError):
        pass
    return None


class Snapshots:
    """Only this deployment writes its own private namespace. No mounted SQLite WAL."""
    def __init__(self, remote):
        self.remote=remote

    async def get(self,key):
        return await self.remote.get.aio(key)

    async def put(self,key,blob):
        await self.remote.put.aio(key,blob)


def snapshot(path):
    # SQLite's backup API includes committed WAL pages. Never copy a live database file.
    with closing(sqlite3.connect(str(path))) as src, closing(sqlite3.connect(":memory:")) as dst:
        src.backup(dst)
        return zlib.compress(dst.serialize(),3)


def history(path, rid=None):
    with closing(sqlite3.connect(str(path))) as db:
        if rid is not None:
            return db.execute("""SELECT role,content FROM turns WHERE session_id=(
                SELECT session_id FROM turns WHERE id=? AND role='user')
                AND role IN ('user','assistant') ORDER BY id""",(rid,)).fetchall()
        return db.execute("""SELECT id,substr(content,1,90),strftime('%H:%M · %d/%m',created_at,'+7 hours')
            FROM turns WHERE id IN (SELECT MAX(id) FROM turns WHERE role='user' GROUP BY session_id)
            ORDER BY id DESC LIMIT 5""").fetchall()


def back_to_login():
    out=RedirectResponse("/login",303)
    out.headers["clear-site-data"]=CLEAR
    out.delete_cookie(COOKIE,secure=True,httponly=True,samesite="strict")
    out.delete_cookie("__Host-vietlaw-pilot",secure=True,httponly=True,samesite="strict")
    return out


def workspace(root):
    html=(root/"VietLawAssist_Cloud_V2/frontend/dist/index.html").read_text(encoding="utf8")
    # Add account navigation to the server shell. All product assets stay immutable.
    bar="""<div id="account-strip"><a href="/dashboard" target="_self">← Tổng quan</a>
        <span>VietLaw</span><form action="/auth/logout" method="post"><button type="submit">Đăng xuất</button></form></div>
        <style>
        #account-strip{height:34px;display:flex;align-items:center;justify-content:space-between;gap:8px;
          padding:0 16px;background:#103f36;color:#f7e6ba;font:600 13px system-ui}
        #account-strip a,#account-strip button{color:white;text-decoration:none;background:transparent;
          padding:4px 0;border:none;cursor:pointer;font:inherit}
        #account-strip form{margin:0}#account-strip a:hover,#account-strip button:hover{text-decoration:underline}
        body #root,body #root>div:first-child{max-height:calc(100dvh - 34px)}
        </style>"""
    guard="""<script>
      const epoch='__ACCOUNT_EPOCH__', key='vietlaw_login_epoch';
      function verify(){
        try { if(localStorage.getItem(key)!==epoch) location.replace('/dashboard') } catch {}
      }
      try{
        if(localStorage.getItem(key)!==epoch){
          for(const k of Object.keys(localStorage)) if(k.startsWith('vietlaw_cloud_v2_sessions'))localStorage.removeItem(k);
          localStorage.setItem(key,epoch)
        }
      }catch{}
      addEventListener('storage',e=>{ if(e.key===key || e.key===null)verify() });
      addEventListener('pageshow',e=>{ if(e.persisted)location.reload() });
      </script>"""
    return html.replace('<div id="root">',bar+guard+'<div id="root">')


class Portal:
    def __init__(self,root,origin,worker,expires,backing,*,campus=False,admin=None,textbook298=None,
                 public_guide=False,reader_sync=False,account_security=False,chat_observer=None):
        self.v3_accounts = _v3_accounts()
        self.chat_observer = chat_observer
        self.replay_tasks: set[asyncio.Task] = set()
        self.account_security = bool(account_security and campus
                                     and getattr(pages, "security_available", lambda: False)())
        self.account_type = AccountStore
        if self.account_security:
            from .student_credentials import SecuredAccountStore
            self.account_type = SecuredAccountStore
        self.entry_assets = pages.entry_assets(root) if self.account_security else ("", "")
        self.security_attempts = deque()
        self.password_notices = {}
        if reader_sync and not public_guide:
            raise ValueError("Reading progress requires the study catalog")
        self.reader_sync = reader_sync
        if public_guide and (not campus or textbook298 is not None):
            raise ValueError("Public reader requires a separate campus with no academic backend")
        self.public_guide = public_guide
        if textbook298 is not None and (not campus or textbook298.mode != "catalog"):
            raise ValueError("Portal can only use academic metadata")
        self.textbook298 = textbook298
        self.campus = campus
        self.admin = admin if campus and admin else None
        self.root=root
        self.origin=origin.rstrip("/")
        self.host=origin.split("://",1)[1].strip("/")
        self.expires=expires
        v3_usage = bool(self.v3_accounts) and os.getenv("VIETLAW_V3_RPC_USAGE") == "1"
        self.llm = (CampusLLM(worker, v3_usage=v3_usage) if campus
                    else PrivateLLM(worker, expires, v3_usage=v3_usage))
        self.backing=backing
        self.lock=asyncio.Lock()
        self.history_locks={user:asyncio.Lock() for user in USERS}
        self.unsynced = set()
        self.saving_chat = set()
        self.reader_writes: dict[str, asyncio.Event] = {}
        self.waiting_chats: set[str] = set()
        self.auth_uncertain = False
        self.attempts=deque()
        self.apps={}
        self.suspended=False

    async def lifespan(self,scope,receive,send):
        with tempfile.TemporaryDirectory(prefix="vietlaw-accounts-") as tmp:
            self.home=Path(tmp)
            async def restore(key):
                saved=await self.backing.get(key)
                if saved:
                    self.path(key).write_bytes(zlib.decompress(saved))
            await asyncio.gather(*(restore(k) for k in ("accounts",*USERS)))
            self.store=self.account_type(self.path("accounts"))
            if self.campus:
                from .campus_data import ConversationRepository, AdminService
                self.repos = {uid: ConversationRepository(self.path(uid)) for uid in USERS}
                self.admin_service = AdminService(self.root/"civil.db")
            # Account and history snapshots can expire independently. Never let
            # a new registration inherit a previous user's unassigned history.
            for user in USERS:
                if self.path(user).exists():
                    try:
                        self.store.username(user)
                    except KeyError:
                        raise RuntimeError("Cannot restore unassigned history") from None
            if self.admin:
                self.store.ensure_admin(*self.admin)
            # Restored snapshots can predate a switch to student-only mode.
            # Require fresh admin login on every boot, including after rollback.
            if self._revoke_admin_sessions(self.store):
                if not await self.save("accounts"):
                    raise RuntimeError("Cannot confirm admin session revocation")
            elif self.admin and not await self.save("accounts"):
                raise RuntimeError("Cannot confirm admin storage")
            self.shell=workspace(self.root)
            for user in USERS:
                settings=CloudV2Settings(corpus_db_path=self.root/"civil.db",
                    sessions_db_path=self.path(user),
                    frontend_dist_dir=self.root/"VietLawAssist_Cloud_V2/frontend/dist",
                    inheritance_follow_up=True,prefer_verified_civil=True,load_neural_models=False,
                    allowed_origins=[],vllm_model=MODEL,vllm_base_url="private-rpc",vllm_api_key="",
                    v3_enabled=user in self.v3_accounts)
                if self.campus:
                    settings = settings.model_copy(update={"strict_study_scope": True, "model_first": True, "request_timeout_sec": CAMPUS_REQUEST_SECONDS + 2})
                if user in self.v3_accounts:
                    settings = settings.model_copy(update={
                        "strict_study_scope": True, "model_first": True,
                    })
                self.apps[user]=create_app(settings=settings,llm_client=self.llm,**({"textbook298":self.textbook298} if self.textbook298 is not None else {}))
                if self.campus:
                    self.apps[user].state.campus_features = True
            self.inner=Restricted(self.apps)
            if self.campus:
                original = send
                async def send(event):
                    if event["type"] == "lifespan.startup.complete":
                        for uid, repo in self.repos.items():
                            repo.initialize()
                            if not await self.purge_history(uid):
                                raise RuntimeError("Cannot confirm retention cleanup")
                    await original(event)
            async def lifecycle_receive():
                event = await receive()
                if event["type"] == "lifespan.shutdown" and self.replay_tasks:
                    # The account snapshot must close after the mutations it protects.
                    await asyncio.gather(*tuple(self.replay_tasks), return_exceptions=True)
                return event

            await self.inner(scope, lifecycle_receive, send)

    def path(self,key):
        if key not in USERS and key!="accounts":
            raise KeyError(key)
        return self.home/(key+".db")

    async def save(self, key, source=None):
        """Write one immutable SQLite snapshot. Retry only that write, never the model call."""
        try:
            blob = await asyncio.to_thread(snapshot, source or self.path(key))
        except (OSError, sqlite3.Error):
            return False
        # The web handler has a 150 s limit, with at most 135 s for inference.
        # A lost acknowledgement can follow a successful write.
        for _ in range(2):
            try:
                async with asyncio.timeout(12.0 if self.campus else SNAPSHOT_TIMEOUT):
                    await self.backing.put(key, blob)
                return True
            except Exception:
                pass
        if self.campus:
            # A local read of the Volume mount cannot prove a remote commit.
            return False
        try:
            async with asyncio.timeout(SNAPSHOT_TIMEOUT):
                return await self.backing.get(key) == blob
        except Exception:
            return False

    async def sync_history(self, user):
        # Called with the per-user mutation lock held. Dirty remains set if
        # cancellation or a storage outage prevents a confirmed write.
        self.unsynced.add(user)
        with CancelScope(shield=True):
            if await self.save(user):
                self.unsynced.discard(user)
                return True
        return False

    @staticmethod
    def _revoke_admin_sessions(store):
        # The pinned schema-1 student package has neither administrator table.
        # A schema-2 store without the matching revocation method must fail startup.
        return hasattr(store, "ensure_admin") and store.revoke_admin_sessions()

    def _resolve_user(self, token):
        user = self.store.resolve(token, int(time.time()))
        return None if user == "admin" and not self.admin else user

    async def reconcile_accounts(self):
        if not self.auth_uncertain:
            return True
        try:
            async with asyncio.timeout(SNAPSHOT_TIMEOUT):
                value = await self.backing.get("accounts")
            if value is not None:
                # This store uses rollback journaling and no long-lived handles.
                target = self.path("accounts")
                staged = target.with_suffix(".restore")
                staged.write_bytes(zlib.decompress(value))
                restored = AccountStore(staged)
                # A lost acknowledgement can lead back to an older snapshot.
                # Keep the authentication gate closed until the purge is durable.
                if self._revoke_admin_sessions(restored) and not await self.save("accounts", staged):
                    return False
                staged.replace(target)
            elif self.store.count():
                return False
        except Exception:
            return False
        self.auth_uncertain = False
        return True

    async def recoverable_chat(self, scope, receive, send, user):
        """Finish one admitted turn under the account mutation lock after disconnect."""
        emit = True

        async def send_if_connected(event):
            nonlocal emit
            if emit:
                try:
                    await send(event)
                except (OSError, ClientDisconnect):
                    emit = False

        # Only this task can write the registered account's history during the
        # generation. The request's body was already drained from the socket.
        task = asyncio.create_task(self.mutate_history(scope, receive, send_if_connected, user))
        self.replay_tasks.add(task)

        def completed(done):
            self.replay_tasks.discard(done)
            if not done.cancelled():
                # The caller still receives a failure while connected.
                done.exception()

        task.add_done_callback(completed)
        try:
            await asyncio.shield(task)
        finally:
            emit = False

    async def mutate_history(self, scope, receive, send, user):
        """Keep status requests independent while serializing chat and delete per user."""
        lock = self.history_locks[user]
        if lock.locked():
            status = 429 if scope["method"] == "POST" else 409
            return await JSONResponse({"detail": "Đang lưu lượt trước."}, status)(scope, receive, send)

        streaming = attempted = replaced = False

        if user in self.v3_accounts and scope.get("vietlaw.account_namespace") == user:
            async def persist_claim():
                nonlocal attempted
                confirmed = await self.sync_history(user)
                attempted = not confirmed
                return confirmed

            async def persist_result():
                nonlocal attempted
                # The backend commits the final journal entry before calling
                # this callback and handles a failed snapshot confirmation.
                attempted = True
                return await self.sync_history(user)

            scope.update({
                "vietlaw.persist_replay_claim": persist_claim,
                "vietlaw.persist_replay_result": persist_result,
            })

        async def before_delivery(event):
            nonlocal streaming, attempted, replaced
            if replaced:
                return
            if event["type"] == "http.response.start":
                content_type = dict(event.get("headers", ())).get(b"content-type", b"")
                streaming = content_type.startswith(b"text/event-stream")
                if not streaming and not attempted and (event["status"] < 300 or event["status"] == 503):
                    attempted = True
                    if not await self.sync_history(user):
                        replaced = True
                        return await unavailable()(scope, receive, send)
            elif streaming and not attempted and event["type"] == "http.response.body":
                # At this in-process boundary Starlette sends one ASGI body per
                # yield of backend.app.event_stream, before network chunking.
                chunk = event.get("body", b"")
                if chunk.startswith(b"data: {"):
                    kind = json.loads(chunk[6:]).get("type")
                    if kind in ("answer", "error"):
                        attempted = True
                        if not await self.sync_history(user) and kind != "error":
                            warning = "data: " + json.dumps(SYNC_ERROR, ensure_ascii=False) + "\n\n"
                            await send(dict(event, body=warning.encode("utf8"), more_body=True))
                            if self.campus:
                                replaced = True
                                return await send(dict(event, body=b"data: [DONE]\n\n", more_body=False))
            await send(event)

        async with lock:
            if scope["method"] == "POST":
                self.saving_chat.add(user)
            try:
                await self.inner(scope, receive, before_delivery)
            finally:
                self.saving_chat.discard(user)
                # A disconnect may leave only the user turn. Preserve it for
                # recovery even when no terminal response reached the browser.
                if not attempted:
                    await self.sync_history(user)

    @property
    def uses_volume(self):
        if not self.campus:
            return False
        from .volume_snapshots import VolumeSnapshots
        return isinstance(self.backing, VolumeSnapshots)

    def entry(self, *args, **kwargs):
        if self.account_security:
            kwargs.update(account_security=True, assets=self.entry_assets)
        return pages.entry(*args, volume=self.uses_volume, **kwargs)

    def auth_failure(self, action):
        if action == "/auth/logout":
            out = self.entry(False, "Đã xóa phiên trên thiết bị. Máy chủ chưa xác nhận đăng xuất.", 503)
            out.headers["clear-site-data"] = CLEAR
            out.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict")
            out.delete_cookie("__Host-vietlaw-pilot", secure=True, httponly=True, samesite="strict")
            return out
        return self.entry(action == "/auth/register", "Chưa xác nhận được tài khoản. Hãy thử đăng nhập lại sau.", 503)

    @staticmethod
    def expired_response():
        return HTMLResponse("Buổi dùng thử đã kết thúc.", 410)

    def unavailable_now(self):
        return self.suspended or (self.expires is not None and time.time() >= self.expires)

    def session_seconds_left(self, session_end=None):
        # Keep server and cookie lifetimes bounded even when the service is open.
        if self.suspended:
            return 0
        end = self.expires if session_end is None else session_end
        return SESSION_SECONDS if end is None else max(0, int(end - time.time()))

    async def auth(self,action,token,body):
        async with self.lock:
            if action != "/auth/logout" and not self.session_seconds_left():
                return self.expired_response()
            ready = await self.reconcile_accounts()
            if action != "/auth/logout" and not self.session_seconds_left():
                return self.expired_response()
            if not ready:
                return self.auth_failure(action)
            if action=="/auth/logout":
                self.store.logout(token)
                self.unsynced.add("accounts")
                with CancelScope(shield=True):
                    if not await self.save("accounts"):
                        return self.auth_failure(action)
                self.unsynced.discard("accounts")
                return back_to_login()
            if self._resolve_user(token):
                return RedirectResponse("/dashboard",303)
            now=time.monotonic()
            while self.attempts and now-self.attempts[0]>60:
                self.attempts.popleft()
            reg=action=="/auth/register"
            if len(self.attempts)>=20:
                return self.entry(reg,"Vui lòng thử lại sau một phút.",429)
            self.attempts.append(now)
            try:
                fields=parse_qs(body.decode("utf8"),max_num_fields=3,keep_blank_values=True)
                if any(len(v)!=1 for v in fields.values()):
                    raise ValueError()
            except ValueError:
                return self.entry(reg,"Biểu mẫu không hợp lệ.",422)
            if self.campus and set(fields) - ({"username","password","confirm"} if reg else {"username","password"}):
                return self.entry(reg,"Biểu mẫu không hợp lệ.",422)
            name=fields.get("username",[""])[0]
            password=fields.get("password",[""])[0]
            # One auth lock, no shared connection. Do not consume a slot or
            # publish a session until the candidate has a durable acknowledgement.
            target = self.path("accounts")
            staged = target.with_suffix(".candidate")
            shutil.copyfile(target, staged)
            candidate = AccountStore(staged)
            if reg:
                if password!=fields.get("confirm",[None])[0]:
                    return self.entry(True,"Hai mật khẩu chưa khớp.",422,name)
                try:
                    uid=await asyncio.to_thread(candidate.register,name,password)
                except AccountError as e:
                    if not self.session_seconds_left():
                        return self.expired_response()
                    return self.entry(True,ERRORS[e.code],409 if e.code in ("taken","full") else 422,name)
            else:
                uid=await asyncio.to_thread(candidate.authenticate,name,password)
            # Hashing a password or waiting on another login can cross the deadline.
            if not self.session_seconds_left():
                return self.expired_response()
            if not uid or (uid == "admin" and not self.admin):
                return self.entry(False,"Tên đăng nhập hoặc mật khẩu chưa đúng.",401,name)
            session_end = self.expires
            if session_end is None:
                session_end = int(time.time()) + SESSION_SECONDS
            try:
                cookie = candidate.new_session(uid, session_end)
            except ValueError:
                if not self.session_seconds_left():
                    return self.expired_response()
                raise
            if not self.session_seconds_left():
                return self.expired_response()
            self.auth_uncertain = True
            with CancelScope(shield=True):
                if not await self.save("accounts", staged):
                    if not self.session_seconds_left():
                        return self.expired_response()
                    return self.auth_failure(action)
                # A committed snapshot must stay consistent with local storage
                # even when the acknowledgement arrives after the pilot ends.
                staged.replace(target)
                self.auth_uncertain = False
            lifetime = self.session_seconds_left(session_end)
            if not lifetime:
                return self.expired_response()
            out=RedirectResponse("/dashboard",303)
            out.headers["clear-site-data"]=CLEAR
            out.set_cookie(COOKIE,cookie,max_age=lifetime,
                           secure=True,httponly=True,samesite="strict")
            out.delete_cookie("__Host-vietlaw-pilot",secure=True,httponly=True,samesite="strict")
            return out

    def _guards(self, user, token):
        # A successful rotation invalidates every outstanding issue form, even
        # after a restart. No session token or recovery digest leaves the server.
        revision = self.store.recovery_revision(user)
        return {
            ISSUE: hmac.digest(token.encode(), ISSUE.encode() + revision, "sha256").hex(),
            CHANGE: hmac.digest(token.encode(), CHANGE.encode(), "sha256").hex(),
        }

    def _password_changed(self, action):
        out = back_to_login()
        now = time.monotonic()
        self.password_notices = {k: v for k, v in self.password_notices.items() if v[0] > now}
        ticket = secrets.token_urlsafe(24)
        notice = "Đã đổi mật khẩu." if action == CHANGE else "Đã đặt lại mật khẩu."
        self.password_notices[ticket] = (now + 60, notice + " Hãy đăng nhập bằng mật khẩu mới.")
        out.set_cookie(NOTICE_COOKIE, ticket, max_age=60, secure=True, httponly=True, samesite="strict")
        return out

    def _login_notice(self, ticket):
        expiry, message = self.password_notices.pop(ticket, (0, ""))
        out = self.entry(notice=message if expiry > time.monotonic() else "")
        out.delete_cookie(NOTICE_COOKIE, secure=True, httponly=True, samesite="strict")
        return out

    def security_form(self, user, token, **kwargs):
        if user:
            kwargs.update(name=self.store.username(user), guards=self._guards(user, token))
        return pages.security(assets=self.entry_assets, **kwargs)

    def _security_throttled(self, action, identity):
        now = time.monotonic()
        attempts = self.security_attempts
        while attempts and now - attempts[0][0] >= 60:
            attempts.popleft()
        name = unicodedata.normalize("NFC", identity.strip().casefold())
        key = (action, name)
        if len(attempts) >= 20 or sum(k == key for _, k in attempts) >= 5:
            return True
        attempts.append((now, key))
        return False

    async def security_request(self, path, method, req, token, body):
        def fail(status):
            return HTMLResponse("Không thể thực hiện yêu cầu. Hãy mở lại trang.", status)

        if not self.account_security:
            return fail(404)
        if path in SECURITY_FORMS:
            if method != "POST":
                return fail(405)
            if req.headers.get("content-type", "").split(";")[0].strip().lower() != "application/x-www-form-urlencoded":
                return fail(415)
        elif method not in ("GET", "HEAD"):
            return fail(405)
        async with self.lock:
            if "accounts" in self.unsynced or not await self.reconcile_accounts():
                return fail(503)
            if self.unavailable_now():
                return self.expired_response()
            user = self._resolve_user(token)
            if user == "admin":
                return fail(403)
            if path == "/forgot":
                return RedirectResponse("/security", 303) if user else self.security_form(None, token)
            if path == "/security":
                return self.security_form(user, token) if user else RedirectResponse("/login", 303)
            if path == RESET and user:
                return fail(403)
            if path != RESET and not user:
                return fail(401)

            def problem(message, status):
                return self.security_form(user, token, error=message, status=status)

            try:
                values = parse_qs(body.decode("utf8"), max_num_fields=4, keep_blank_values=True,
                                  strict_parsing=True, errors="strict")
                if set(values) != SECURITY_FORMS[path] or any(len(v) != 1 for v in values.values()):
                    raise ValueError()
                fields = {k: v[0] for k, v in values.items()}
            except ValueError:
                return problem("Biểu mẫu không hợp lệ.", 422)
            if user and not hmac.compare_digest(fields["account_session"].encode(),
                                                self._guards(user, token)[path].encode()):
                return fail(403)
            if self._security_throttled(path, user or fields["username"]):
                out = problem("Bạn đã thử nhiều lần. Vui lòng đợi một phút.", 429)
                out.headers["retry-after"] = "60"
                return out
            if path != ISSUE and fields["password"] != fields["confirm"]:
                return problem("Hai mật khẩu chưa khớp.", 422)

            target = self.path("accounts")
            staged = target.with_suffix(".candidate")
            code = None
            try:
                shutil.copyfile(target, staged)
                candidate = self.account_type(staged)
                if path == RESET:
                    await asyncio.to_thread(candidate.reset_student_password, fields["username"],
                                            fields["recovery_code"].strip(), fields["password"])
                else:
                    code = await asyncio.to_thread(candidate.update_student_credentials, user,
                                                   fields["current_password"], fields.get("password"))
                if self.unavailable_now():
                    return self.expired_response()
                if user and self._resolve_user(token) != user:
                    return fail(401)
                # Never reveal a new recovery code before the snapshot is confirmed.
                self.auth_uncertain = True
                with CancelScope(shield=True):
                    if not await self.save("accounts", staged):
                        return fail(503)
                    staged.replace(target)
                    self.auth_uncertain = False
            except AccountError as exc:
                if exc.code == "invalid_password":
                    return problem(ERRORS[exc.code], 422)
                return problem("Tên đăng nhập hoặc mã khôi phục không đúng." if path == RESET
                               else "Mật khẩu hiện tại không đúng.", 401)
            except (OSError, sqlite3.Error):
                return fail(503)
            if code is None:
                return self._password_changed(path)
            if self.unavailable_now() or self._resolve_user(token) != user:
                return fail(401)
            return self.security_form(user, token, code=code)

    async def manage_account(self, token, uid, action):
        async with self.lock:
            if not await self.reconcile_accounts():
                return unavailable()
            if self._resolve_user(token) != "admin":
                return JSONResponse({"detail":"Phiên quản trị đã hết hạn."},401)
            target = self.path("accounts")
            staged = target.with_suffix(".candidate")
            shutil.copyfile(target, staged)
            try:
                AccountStore(staged).manage(uid, action)
            except (ValueError, KeyError):
                return JSONResponse({"detail":"Không có tài khoản này."},404)
            self.auth_uncertain = True
            with CancelScope(shield=True):
                if not await self.save("accounts", staged):
                    return unavailable("Chưa xác nhận thay đổi tài khoản.")
                staged.replace(target)
                self.auth_uncertain = False
            return JSONResponse({"ok": True})

    async def purge_history(self, uid):
        if self.history_locks[uid].locked():
            return False
        async with self.history_locks[uid]:
            if self.repos[uid].purge(time.time()) or uid in self.unsynced:
                return await self.sync_history(uid)
        return True

    async def campus_route(self, req, user, token, body):
        path, method = req.url.path, req.method
        get = method in ("GET","HEAD")
        admin = user == "admin"

        def fail(status):
            return JSONResponse({"detail": {
                401:"Vui lòng đăng nhập lại.",403:"Bạn không có quyền thực hiện thao tác này.",
                404:"Không tìm thấy dữ liệu.",405:"Phương thức không được hỗ trợ.",
                409:"Bài làm đã thay đổi hoặc đang được lưu. Hãy mở lại trước khi tiếp tục.",
                422:"Thông tin gửi lên không hợp lệ."
            }[status]}, status)

        if path == "/api/v1/me":
            if not get:
                return fail(405)
            identity = dict(username=self.store.username(user),
                            role="admin" if admin else "student", retention_days=30)
            if self.uses_volume:
                identity["storage_backend"] = "volume"
            elif isinstance(self.backing, Snapshots):
                # An idle Dict key can expire before the application cleanup cutoff.
                identity["idle_expiry_days"] = 7
            return JSONResponse(identity)
        if path.startswith("/api/v1/admin/"):
            if not admin:
                return fail(403)
            if get and path == "/api/v1/admin/overview":
                accounts = self.store.list_students()
                for acc in accounts:
                    if not await self.purge_history(acc["id"]):
                        return fail(409)
                if self._resolve_user(token) != "admin":
                    return fail(401)
                result = self.admin_service.overview(accounts, self.repos)
                if self.textbook298 is not None:
                    result["textbook298"] = self.textbook298.info
                if self.public_guide:
                    from .public_guide import INFO
                    result["textbook298"] = INFO
                return JSONResponse(result)
            match = re.fullmatch(r"/api/v1/admin/accounts/(pilot[1-9][0-9]?)/(lock|unlock|revoke)",path)
            if not match:
                return fail(404)
            if method != "POST":
                return fail(405)
            return await self.manage_account(token,*match.groups())
        if admin:
            # Admin never gets a student app or a student history route.
            if get and (path.startswith("/assets/") or path == "/health"):
                return None
            return fail(403)
        if path == reader.PATH:
            if not self.reader_sync:
                return fail(404)
            return await reader.handle(self, req, user, token, body, fail)
        if self.public_guide and get and path.startswith("/api/v1/curriculum/"):
            from .public_guide import reader_response, SOURCE
            if path.startswith("/api/v1/curriculum/units/"):
                return fail(404)
            # Keep the legacy search for existing tabs unless the reader selects the new edition.
            default = SOURCE if path == "/api/v1/curriculum/chapters" else "legacy"
            return reader_response(path, req.query_params.get("source", default))
        if path.startswith("/api/v1/chat") and not path.endswith("/status"):
            if not self.history_locks[user].locked() and not await self.purge_history(user):
                return unavailable()
        if not (path.startswith("/api/v1/conversations") or path == "/api/v1/feedback"):
            return None
        if self.history_locks[user].locked():
            return fail(409)
        repo = self.repos[user]
        async with self.history_locks[user]:
            if repo.purge(time.time()) or user in self.unsynced:
                if not await self.sync_history(user):
                    return unavailable()
            if self._resolve_user(token) != user:
                return fail(401)
            if path == "/api/v1/feedback":
                if method != "POST":
                    return fail(405)
                try:
                    data = json.loads(body)
                except (ValueError, RecursionError):
                    return fail(422)
                from .campus_data import FeedbackService
                status = FeedbackService(repo).submit(data)
                if status != 200:
                    return fail(status)
            elif path == "/api/v1/conversations":
                return JSONResponse({"items":repo.items()}) if get else fail(405)
            else:
                match = re.fullmatch("/api/v1/conversations/([1-9][0-9]{0,15})",path)
                if not match:
                    return fail(404)
                data = repo.read(int(match[1]))
                if not data:
                    return fail(404)
                if get:
                    return JSONResponse(data)
                if method != "DELETE":
                    return fail(405)
                repo.remove(data["session_id"])
            if not await self.sync_history(user):
                return unavailable()
            return JSONResponse({"ok":True})


    async def __call__(self,scope,receive,send):
        if scope["type"]=="lifespan":
            return await self.lifespan(scope,receive,send)
        if scope["type"]!="http":
            return await send({"type":"websocket.close","code":1008})
        req=Request(scope,receive)
        path,method=scope["path"],scope["method"]
        observation = None

        async def output(event):
            if event["type"]=="http.response.start":
                h=MutableHeaders(scope=event)
                h.update(HEADERS)
                h["x-robots-tag"]="noindex, nofollow"
            await send(event)
            if observation is not None:
                await observation.observe(event)

        async def finish(res):
            await res(scope,receive,output)

        async def fail(status):
            await finish(JSONResponse({"detail":"Không thể phục vụ yêu cầu này."},status))

        if req.headers.getlist("host")!=[self.host]:
            return await fail(403)
        put_reader = method == "PUT" and path == reader.PATH and self.reader_sync
        if method not in ("GET","HEAD","POST","DELETE") and not put_reader:
            return await fail(405)
        if (method in ("POST","DELETE") or put_reader) and req.headers.getlist("origin")!=[self.origin]:
            return await fail(403)
        if self.unavailable_now():
            return await finish(self.expired_response())
        token=req.cookies.get(COOKIE,"")
        body=bytearray()
        if method in ("POST","DELETE") or put_reader:
            cap=4096 if path.startswith("/auth/") else MAX_BODY
            if put_reader:
                cap=reader.MAX_BYTES
            try:
                async for chunk in req.stream():
                    if len(body)+len(chunk)>cap:
                        return await fail(413)
                    body.extend(chunk)
            except ClientDisconnect:
                return
        if self.unavailable_now():
            return await finish(self.expired_response())
        if "accounts" in self.unsynced:
            async with self.lock:
                if "accounts" in self.unsynced:
                    if not await self.save("accounts"):
                        if path.startswith("/auth/"):
                            return await finish(self.auth_failure(path))
                        return await fail(503)
                    self.unsynced.discard("accounts")
            if self.unavailable_now():
                return await finish(self.expired_response())
        if path in SECURITY_FORMS or path in ("/security", "/forgot"):
            return await finish(await self.security_request(path, method, req, token, body))
        if path in ("/auth/login","/auth/register","/auth/logout"):
            if method!="POST":
                return await fail(405)
            if path!="/auth/logout" and not req.headers.get("content-type","").startswith("application/x-www-form-urlencoded"):
                return await fail(415)
            return await finish(await self.auth(path,token,body))
        if path in ("/pilot/login","/pilot/logout"):
            return await fail(410)
        if self.campus and self.auth_uncertain:
            async with self.lock:
                if not await self.reconcile_accounts():
                    return await fail(503)
        user=self._resolve_user(token)
        if (self.chat_observer is not None and user in self.v3_accounts
                and method == "POST" and path == "/api/v1/chat"):
            observation = await self.chat_observer.start(user, body, req.headers.get("content-type", ""))
        if self.reader_sync and user in USERS and method == "POST" and path == "/api/v1/chat":
            # Reserve a single submission, only behind a reader snapshot already in flight.
            # Never queue behind a previous chat or retry a model call.
            if user in self.waiting_chats:
                return await fail(429)
            pending = self.reader_writes.get(user)
            if pending is not None:
                self.waiting_chats.add(user)
                try:
                    async with asyncio.timeout(READER_WAIT_SECONDS):
                        await pending.wait()
                except TimeoutError:
                    return await fail(429)
                finally:
                    self.waiting_chats.discard(user)
                if self.unavailable_now():
                    return await finish(self.expired_response())
                if self.auth_uncertain or "accounts" in self.unsynced:
                    return await finish(unavailable())
                if self._resolve_user(token) != user:
                    return await fail(401)
                if user in self.unsynced:
                    return await finish(unavailable())
        # Status is read by FastAPI while its active-chat tracker is still
        # set. Never wait behind a running generation or block unrelated reads.
        history_route = path == "/dashboard" or path.startswith(("/review/", "/api/v1/chat"))
        checking_active = user in self.saving_chat and path.endswith("/status")
        if user in self.unsynced and history_route and not checking_active:
            lock = self.history_locks[user]
            if lock.locked():
                if method in ("POST", "DELETE"):
                    return await fail(429 if method == "POST" else 409)
                return await finish(unavailable())
            async with lock:
                if user in self.unsynced and not await self.sync_history(user):
                    return await finish(unavailable())
            if self._resolve_user(token) != user:
                return await fail(401)
        if path in ("/","/pilot","/login","/register","/dashboard",*WORK) or path.startswith("/review/"):
            if method not in ("GET","HEAD"):
                return await fail(405)
            if self.account_security and not user and method == "GET" and path == "/login" and NOTICE_COOKIE in req.cookies:
                return await finish(self._login_notice(req.cookies[NOTICE_COOKIE]))
            if path in ("/login","/register") and not user:
                return await finish(self.entry(path=="/register",full=self.store.count() >= MAX_ACCOUNTS))
            if self.campus and not user and path == "/":
                return await finish(pages.landing(volume=self.uses_volume))
            if not user:
                return await finish(back_to_login() if token else RedirectResponse("/login",303))
            if self.campus and path == "/":
                target = "/solve?admin=1" if user == "admin" else "/solve?overview=1"
                return await finish(RedirectResponse(target,303))
            if path in ("/","/pilot","/login","/register"):
                return await finish(RedirectResponse("/dashboard",303))
            if self.campus:
                if path == "/dashboard":
                    target = "/solve?admin=1" if user == "admin" else "/solve?overview=1"
                    return await finish(RedirectResponse(target,303))
                if user == "admin" and (path != "/solve" or req.query_params.get("admin") != "1"):
                    return await fail(403)
                if path == "/solve" and "admin" in req.query_params and user != "admin":
                    return await fail(403)
                if path.startswith("/review/"):
                    if not re.fullmatch(r"/review/[1-9][0-9]{0,12}",path):
                        return await fail(404)
                    if not await self.purge_history(user):
                        return await fail(409)
                    if not self.repos[user].read(int(path.split("/")[-1])):
                        return await fail(404)
                    return await finish(RedirectResponse("/solve?review="+path.split("/")[-1],303))
            name=self.store.username(user)
            if path=="/dashboard":
                rows=await asyncio.to_thread(history,self.path(user))
                return await finish(pages.dashboard(name,rows,self.expires))
            if path.startswith("/review/"):
                if not re.fullmatch(r"/review/[1-9][0-9]{0,12}",path):
                    return await fail(404)
                turns=await asyncio.to_thread(history,self.path(user),int(path.split("/")[-1]))
                if not turns:
                    return await fail(404)
                return await finish(pages.review(name,turns))
            epoch=hashlib.sha256(token.encode()).hexdigest()[:24]
            shell=self.shell.replace("__ACCOUNT_EPOCH__",epoch)
            if self.account_security and user in USERS:
                shell = shell.replace("<span>VietLaw</span>", '<a href="/security">Bảo mật</a>', 1)
            if self.reader_sync and user != "admin":
                shell=shell.replace('<div id="account-strip">',
                                    f'<div id="account-strip" data-reader-session="{epoch}">',1)
            return await finish(HTMLResponse(shell))
        if not user:
            return await fail(401)
        if self.campus:
            response = await self.campus_route(req, user, token, body)
            if response is not None:
                return await finish(response)
            if user == "admin":
                # Send only explicitly allowlisted, shared public resources to the read-only dispatcher.
                if path == "/health":
                    return await finish(JSONResponse({"status":"healthy","version":"2.1.0",
                        "service":"VietLawAssist Cloud V2","features":{
                          "account_history":True,"admin_portal":True,"feedback":False}}))
                if path.startswith("/assets/") and re.fullmatch(r"/assets/[A-Za-z0-9_.-]+\.(?:js|css|woff2?|ttf|svg|png|webp)",path):
                    from starlette.responses import FileResponse
                    target=self.root/"VietLawAssist_Cloud_V2/frontend/dist"/path[1:]
                    return await finish(FileResponse(target)) if target.is_file() else await fail(404)
                return await fail(403)
            if self._resolve_user(token)!=user:
                return await fail(401)
            if path == "/health" and method == "GET":
                app = self.apps[user]
                return await finish(JSONResponse({"status":"healthy","version":"2.1.0",
                    "service":"VietLawAssist Cloud V2","docs":"/docs",
                    "corpus_sha256":app.state.corpus_store.corpus_sha256,
                    "features":{"inheritance_follow_up":True,"session_status":True,
                                "account_history":True,"admin_portal":bool(self.admin),"feedback":True,
                                "reader_sync":self.reader_sync,
                                **({"request_replay": True} if user in self.v3_accounts else {}),
                                **({"account_security": True} if self.account_security else {})}}))
        if path=="/api/v1/feedback":
            return await fail(403)
        blocked={b"cookie",b"authorization",b"x-vietlaw-pilot-login"}
        headers=[(k,v) for k,v in scope["headers"] if k.lower() not in blocked]
        headers.append((b"x-vietlaw-pilot-login",user.encode()))
        sent=False

        async def replay():
            nonlocal sent
            if not sent:
                sent=True
                return {"type":"http.request","body":bytes(body),"more_body":False}
            return await receive()

        async def guarded(event):
            if event["type"]=="http.response.body" and path=="/api/v1/chat":
                if self._resolve_user(token)!=user:
                    event=dict(event,body=b"")
            await output(event)

        inner_scope = dict(scope, headers=headers)
        chat = method == "POST" and path == "/api/v1/chat"
        if chat and user in self.v3_accounts:
            inner_scope["vietlaw.account_namespace"] = user
            request_id = _replay_request_id(body)
            if request_id:
                inner_scope["vietlaw.replay_request_id"] = request_id
            detached = asyncio.Event()

            async def replay_body():
                if not sent:
                    return await replay()
                # Starlette waits for a transport disconnect on ASGI 2.3.
                # Only the completed response ends this internal stream.
                await detached.wait()

            return await self.recoverable_chat(inner_scope, replay_body, guarded, user)
        if chat or (
            method == "DELETE" and path.startswith("/api/v1/chat/session/")
        ):
            return await self.mutate_history(inner_scope, replay, guarded, user)
        await self.inner(inner_scope, replay if method in ("POST", "DELETE") else receive, guarded)
