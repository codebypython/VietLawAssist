"""Account gateway and server-rendered dashboard. One ASGI worker per deployment."""
from __future__ import annotations

import asyncio
from collections import deque
from contextlib import closing
import hashlib
import re
import sqlite3
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs
import zlib

from starlette.datastructures import MutableHeaders
from starlette.requests import Request, ClientDisconnect
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse
from . import account_pages as pages
from .modal_web import Restricted, PrivateLLM, MODEL
from .pilot_accounts import AccountStore, AccountError
from .pilot_gateway import HEADERS, MAX_BODY, CLEAR
from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings

COOKIE = "__Host-vietlaw-user"
USERS = tuple(f"pilot{i}" for i in range(1,5))
WORK = {"/solve","/corpus","/curriculum","/verifiers"}
ERRORS = {
    "invalid_username":"Tên đăng nhập phải có 3–32 ký tự, bắt đầu bằng chữ hoặc số. Có thể dùng dấu chấm, gạch ngang và gạch dưới.",
    "invalid_password":"Mật khẩu cần 8–128 ký tự, không chứa ký tự điều khiển.",
    "taken":"Tên này đã được dùng. Hãy đăng nhập hoặc chọn tên khác.",
    "full":"Nhóm dùng thử đã đủ 4 tài khoản.",
}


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
    def __init__(self,root,origin,worker,expires,backing):
        self.root=root
        self.origin=origin.rstrip("/")
        self.host=origin.split("://",1)[1].strip("/")
        self.expires=expires
        self.llm=PrivateLLM(worker,expires)
        self.backing=backing
        self.lock=asyncio.Lock()
        self.history_locks={user:asyncio.Lock() for user in USERS}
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
            self.store=AccountStore(self.path("accounts"))
            self.shell=workspace(self.root)
            for user in USERS:
                settings=CloudV2Settings(corpus_db_path=self.root/"civil.db",
                    sessions_db_path=self.path(user),
                    frontend_dist_dir=self.root/"VietLawAssist_Cloud_V2/frontend/dist",
                    inheritance_follow_up=True,prefer_verified_civil=True,load_neural_models=False,
                    allowed_origins=[],vllm_model=MODEL,vllm_base_url="private-rpc",vllm_api_key="")
                self.apps[user]=create_app(settings=settings,llm_client=self.llm)
            self.inner=Restricted(self.apps)
            await self.inner(scope,receive,send)

    def path(self,key):
        if key not in USERS and key!="accounts":
            raise KeyError(key)
        return self.home/(key+".db")

    async def save(self,key):
        body=await asyncio.to_thread(snapshot,self.path(key))
        await self.backing.put(key,body)

    async def auth(self,action,token,body):
        async with self.lock:
            if action=="/auth/logout":
                self.store.logout(token)
                await self.save("accounts")
                return back_to_login()
            if self.store.resolve(token,int(time.time())):
                return RedirectResponse("/dashboard",303)
            now=time.monotonic()
            while self.attempts and now-self.attempts[0]>60:
                self.attempts.popleft()
            reg=action=="/auth/register"
            if len(self.attempts)>=20:
                return pages.entry(reg,"Vui lòng thử lại sau một phút.",429)
            self.attempts.append(now)
            try:
                fields=parse_qs(body.decode("utf8"),max_num_fields=3,keep_blank_values=True)
                if any(len(v)!=1 for v in fields.values()):
                    raise ValueError()
            except ValueError:
                return pages.entry(reg,"Biểu mẫu không hợp lệ.",422)
            name=fields.get("username",[""])[0]
            password=fields.get("password",[""])[0]
            if reg:
                if password!=fields.get("confirm",[None])[0]:
                    return pages.entry(True,"Hai mật khẩu chưa khớp.",422,name)
                try:
                    uid=await asyncio.to_thread(self.store.register,name,password)
                except AccountError as e:
                    return pages.entry(True,ERRORS[e.code],409 if e.code in ("taken","full") else 422,name)
            else:
                uid=await asyncio.to_thread(self.store.authenticate,name,password)
                if not uid:
                    return pages.entry(False,"Tên đăng nhập hoặc mật khẩu chưa đúng.",401,name)
            cookie=self.store.new_session(uid,self.expires)
            await self.save("accounts")
            out=RedirectResponse("/dashboard",303)
            out.headers["clear-site-data"]=CLEAR
            out.set_cookie(COOKIE,cookie,max_age=max(1,int(self.expires-time.time())),
                           secure=True,httponly=True,samesite="strict")
            out.delete_cookie("__Host-vietlaw-pilot",secure=True,httponly=True,samesite="strict")
            return out

    async def __call__(self,scope,receive,send):
        if scope["type"]=="lifespan":
            return await self.lifespan(scope,receive,send)
        if scope["type"]!="http":
            return await send({"type":"websocket.close","code":1008})
        req=Request(scope,receive)
        path,method=scope["path"],scope["method"]

        async def output(event):
            if event["type"]=="http.response.start":
                h=MutableHeaders(scope=event)
                h.update(HEADERS)
                h["x-robots-tag"]="noindex, nofollow"
            await send(event)

        async def finish(res):
            await res(scope,receive,output)

        async def fail(status):
            await finish(JSONResponse({"detail":"Không thể phục vụ yêu cầu này."},status))

        if req.headers.getlist("host")!=[self.host]:
            return await fail(403)
        if method not in ("GET","HEAD","POST","DELETE"):
            return await fail(405)
        if method in ("POST","DELETE") and req.headers.getlist("origin")!=[self.origin]:
            return await fail(403)
        if time.time()>=self.expires or self.suspended:
            return await finish(HTMLResponse("Buổi dùng thử đã kết thúc.",410))
        token=req.cookies.get(COOKIE,"")
        body=bytearray()
        if method in ("POST","DELETE"):
            cap=4096 if path.startswith("/auth/") else MAX_BODY
            try:
                async for chunk in req.stream():
                    if len(body)+len(chunk)>cap:
                        return await fail(413)
                    body.extend(chunk)
            except ClientDisconnect:
                return
        if path in ("/auth/login","/auth/register","/auth/logout"):
            if method!="POST":
                return await fail(405)
            if path!="/auth/logout" and not req.headers.get("content-type","").startswith("application/x-www-form-urlencoded"):
                return await fail(415)
            return await finish(await self.auth(path,token,body))
        if path in ("/pilot/login","/pilot/logout"):
            return await fail(410)
        user=self.store.resolve(token,int(time.time()))
        if path in ("/","/pilot","/login","/register","/dashboard",*WORK) or path.startswith("/review/"):
            if method not in ("GET","HEAD"):
                return await fail(405)
            if path in ("/login","/register") and not user:
                return await finish(pages.entry(path=="/register",full=self.store.count()>=4))
            if not user:
                return await finish(back_to_login() if token else RedirectResponse("/login",303))
            if path in ("/","/pilot","/login","/register"):
                return await finish(RedirectResponse("/dashboard",303))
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
            return await finish(HTMLResponse(self.shell.replace("__ACCOUNT_EPOCH__",epoch)))
        if not user:
            return await fail(401)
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
                if self.store.resolve(token,int(time.time()))!=user:
                    event=dict(event,body=b"")
            await output(event)

        try:
            await self.inner(dict(scope,headers=headers),replay if method in ("POST","DELETE") else receive,guarded)
        finally:
            if (method=="POST" and path=="/api/v1/chat") or (method=="DELETE" and path.startswith("/api/v1/chat/session/")):
                async with self.history_locks[user]:
                    await self.save(user)
