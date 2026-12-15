"""Authenticated, single-replica ASGI frontend to the private model worker."""
from __future__ import annotations

import asyncio
import collections
import contextvars
import hashlib
import json
import re
import tempfile
import time
from contextlib import AsyncExitStack
from pathlib import Path

from starlette.responses import HTMLResponse, JSONResponse
from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMError
from .pilot_gateway import ACCOUNT, FORM, PAGE, PilotGate

MODEL = "Qwen/Qwen2.5-7B-Instruct-AWQ"
# The web runtime ships without modal_inference.py. The transport test checks both caps.
CAMPUS_MAX_TOKENS = 2048
request_deadline = contextvars.ContextVar("request_deadline", default=float("inf"))


class PrivateLLM:
    """Status reads never allocate GPUs. Record successful remote completions."""
    include_finish_reason = False

    def __init__(self, worker, expires_at, *, v3_usage=False):
        self.worker = worker
        self.expires_at = expires_at
        self.last_success = 0.0
        self.v3_usage = v3_usage

    def stream_v3_chat(self, **kwargs):
        if self.v3_usage:
            return self.stream_chat(include_usage=True, **kwargs)
        return self.stream_chat(**kwargs)

    async def check_ready(self, **kwargs):
        available = self.expires_at is None or time.time() < self.expires_at
        ready = available and bool(self.last_success) and time.monotonic() - self.last_success < 10
        return dict(ready=ready, model=MODEL, served_models=[MODEL] if ready else [],
                    detail="Qwen vừa trả lời thành công." if ready else
                    "Qwen chạy theo yêu cầu. Lượt đầu sau khi nghỉ có thể cần chờ khởi động GPU.")

    async def stream_chat(self, *, messages, temperature, max_tokens=1600, frequency_penalty=.15,
                          include_usage=False):
        remaining = min(request_deadline.get() - time.monotonic(), 130)
        if self.expires_at is not None:
            remaining = min(remaining, self.expires_at - time.time())
        if remaining <= 0:
            raise CloudLLMError("LLM_TIMEOUT", "Đã hết thời gian chờ.")
        data = dict(messages=messages, temperature=temperature, max_tokens=max_tokens,
                    frequency_penalty=frequency_penalty)
        check_finish = self.include_finish_reason or include_usage
        if check_finish:
            data["include_finish_reason"] = True
        if include_usage:
            data["include_usage"] = True
        finish_reason = None
        usage = None
        produced = False
        try:
            async with asyncio.timeout(remaining):
                async for chunk in self.worker.generate.remote_gen.aio(data):
                    if check_finish:
                        if finish_reason is not None:
                            raise ValueError("Data after model completion.")
                        if isinstance(chunk, dict):
                            reason = chunk.get("finish_reason")
                            if reason not in ("stop", "length"):
                                raise ValueError("Invalid model completion.")
                            if include_usage and chunk.keys() == {"finish_reason", "usage"}:
                                usage = chunk["usage"]
                                if (not isinstance(usage, dict)
                                        or usage.keys() != {"prompt_tokens", "completion_tokens"}
                                        or any(type(count) is not int or count < 0 for count in usage.values())):
                                    raise ValueError("Invalid model token usage.")
                            elif chunk.keys() != {"finish_reason"}:
                                raise ValueError("Invalid model completion.")
                            finish_reason = reason
                            continue
                    if not isinstance(chunk, str) or not chunk:
                        continue
                    produced = True
                    yield {"type": "delta", "content": chunk}
                if not produced and finish_reason != "length":
                    raise ValueError("Empty stream")
        except TimeoutError:
            self.last_success = 0.0
            raise CloudLLMError("LLM_TIMEOUT", "Qwen chưa hoàn tất trong thời gian chờ.") from None
        except Exception:
            self.last_success = 0.0
            raise CloudLLMError("LLM_UNREACHABLE", "Chưa nhận được luồng trả lời hoàn chỉnh.") from None
        # Legacy RPC workers deliver text only and raise on incomplete output.
        finish_reason = finish_reason or "stop"
        if finish_reason == "stop":
            self.last_success = time.monotonic()
        if usage is not None:
            yield {"type": "usage", **usage}
        yield {"type": "finish", "finish_reason": finish_reason, "done": True}


model_wait = contextvars.ContextVar("model_wait", default=None)


# Leave at least 35 seconds of the web function lifetime for two durable
# snapshot attempts, authentication checks and the last response frames.
CAMPUS_REQUEST_SECONDS = 115.0


class CampusLLM(PrivateLLM):
    """One queue per web worker with at most four concurrent model inputs."""
    include_finish_reason = True

    def __init__(self, worker, *, budget=78.0, v3_usage=False):
        super().__init__(worker, None, v3_usage=v3_usage)
        self.capacity = asyncio.Semaphore(4)
        self.budget = budget

    @staticmethod
    def queue_ms():
        sample = model_wait.get()
        return round(sample[0], 2) if sample else 0.0

    async def stream_chat(self, **kwargs):
        kwargs.setdefault("max_tokens", CAMPUS_MAX_TOKENS)
        started = time.monotonic()
        # A request queued behind a cold model still needs time to finish.
        # Queue, first attempt and repair share one absolute request deadline.
        deadline = request_deadline.get()
        left = self.budget if deadline == float("inf") else min(CAMPUS_REQUEST_SECONDS, deadline - started)
        sample = model_wait.get()
        admitted = False
        try:
            async with asyncio.timeout(left):
                async with self.capacity:
                    admitted = True
                    if sample is not None:
                        sample[0] += (time.monotonic() - started) * 1000
                    async with asyncio.timeout(self.budget):
                        async for chunk in super().stream_chat(**kwargs):
                            yield chunk
        except TimeoutError:
            if not admitted and sample is not None:
                sample[0] += (time.monotonic() - started) * 1000
            self.last_success = 0.0
            raise CloudLLMError("LLM_TIMEOUT", "Đã hết thời gian chờ mô hình.") from None


class LiveGate(PilotGate):
    """Opaque per-guest passcodes in a private secret. Cookies are per login."""
    def __init__(self, app, origin, hashes, expires_at):
        if len(hashes) != 4 or set(hashes.values()) != {f"pilot{i}" for i in range(1,5)}:
            raise ValueError("Expected four independent users")
        remaining = expires_at - time.time()
        if remaining > 5*3600:
            raise ValueError("Deployment deadline invalid")
        super().__init__(app, origin, lifetime=min(7200, max(1, remaining)))
        self.end = self.clock() + remaining
        self.hashes = dict(hashes)
        self.expires_at = expires_at

    def page(self, active=False, status=200, notice=""):
        intro = PAGE.split("<p>",1)[0]
        cutoff = time.strftime("%H:%M ngày %d/%m",time.gmtime(self.expires_at+7*3600))
        body = f"""<p>Giải đề với Qwen2.5-7B và bộ quy tắc. Lượt đầu có thể cần chờ GPU khởi động.
        Hãy đối chiếu căn cứ trước khi sử dụng kết quả.</p>
        <p>Kho 713 điều có đủ Bộ luật Dân sự 2015. Ba văn bản khác chỉ có một số điều
        về hình sự, lao động và ban hành văn bản quy phạm pháp luật. Chưa mở giáo trình và gửi phản hồi.</p>
        <p>Dùng tình huống giả định và hồ sơ trình duyệt riêng. Bài lưu trên thiết bị và tạm thời
        trên máy chủ. Đăng xuất sẽ yêu cầu trình duyệt xóa dữ liệu trang.</p>
        <p><strong>Buổi thử kết thúc lúc {cutoff} (GMT+7).</strong></p>"""
        if self.clock() >= self.end:
            controls = "<strong>Buổi thử đã kết thúc.</strong>"
        else:
            controls = ACCOUNT if active else FORM.replace("Mã mời dùng một lần","Mã truy cập cá nhân")
        return HTMLResponse(intro+body+notice+controls+"</main></html>", status,
            headers={"Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"})

    def _login(self, req, body, guest):
        self.pending = dict(self.hashes)
        try:
            return super()._login(req, body, guest)
        finally:
            self.pending.clear()


class Restricted:
    READ = {"/","/corpus","/curriculum","/verifiers","/health","/health/ready","/health/live",
        "/api/v1/model/status","/api/v1/search","/api/v1/corpus/codes","/api/v1/corpus/articles",
        "/api/v1/corpus/lookup","/api/v1/curriculum/chapters","/api/v1/curriculum/search"}
    POST = {"/api/v1/chat","/api/v1/search","/api/v1/verify/preprocess","/api/v1/verify/inheritance",
        "/api/v1/verify/criminal-age","/api/v1/verify/guardrail"}

    def __init__(self, apps):
        self.apps = apps
        self.busy = set()
        self.recent = {k:collections.deque() for k in apps}

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            async with AsyncExitStack() as stack:
                for app in self.apps.values():
                    await stack.enter_async_context(app.router.lifespan_context(app))
                await receive()
                await send({"type":"lifespan.startup.complete"})
                await receive()
            return await send({"type":"lifespan.shutdown.complete"})

        async def fail(status):
            return await JSONResponse({"detail":"Không thể phục vụ yêu cầu này."},status)(scope,receive,send)

        identity = dict(scope["headers"]).get(b"x-vietlaw-pilot-login",b"").decode("ascii")
        if identity not in self.apps:
            return await fail(403)
        path,method=scope["path"],scope["method"]
        if not (
            (method in ("GET","HEAD") and (
                path in self.READ or path.startswith(("/assets/","/api/v1/corpus/articles/"))
                or re.fullmatch("/api/v1/chat/session/sess_[a-f0-9]{64}/status",path)))
            or (method=="POST" and path in self.POST)
            or (method=="DELETE" and re.fullmatch(r"/api/v1/chat/session/[\w-]{1,130}",path))
        ):
            return await fail(404)
        chat=path=="/api/v1/chat"
        now=time.monotonic()
        if chat:
            history=self.recent[identity]
            while history and now - history[0][0] >= 60:
                history.popleft()
            request_id = scope.get("vietlaw.replay_request_id")
            retry = request_id is not None and any(previous == request_id for _, previous in history)
            if identity in self.busy or (not retry and len(history) >= 8):
                return await fail(429)
            self.busy.add(identity)
            if not retry:
                history.append((now, request_id))
        sample = model_wait.set([0.0])
        limit = CAMPUS_REQUEST_SECONDS if getattr(getattr(self.apps[identity], "state", None), "campus_features", False) is True else 135
        token=request_deadline.set(now+limit)
        try:
            await self.apps[identity](scope,receive,send)
        finally:
            request_deadline.reset(token)
            model_wait.reset(sample)
            if chat:
                self.busy.discard(identity)


def create_web(root: Path, origin: str, worker, guests: str, expires: int, corpus_hash: str):
    db=root/"civil.db"
    if hashlib.sha256(db.read_bytes()).hexdigest()!=corpus_hash:
        raise RuntimeError("Corpus verification failed")
    credentials={bytes.fromhex(digest):name for name,digest in json.loads(guests).items()}
    if not all(len(k)==32 for k in credentials):
        raise ValueError("Expected SHA-256 digests")
    state=tempfile.TemporaryDirectory(prefix="vl-guests-")
    llm=PrivateLLM(worker, expires)
    apps={}
    for guest in ("pilot1","pilot2","pilot3","pilot4"):
        cfg=CloudV2Settings(corpus_db_path=db, sessions_db_path=Path(state.name)/(guest+".sqlite3"),
            frontend_dist_dir=root/"VietLawAssist_Cloud_V2/frontend/dist",inheritance_follow_up=True,
            prefer_verified_civil=True, load_neural_models=False, allowed_origins=[],
            vllm_model=MODEL,vllm_base_url="private-rpc",vllm_api_key="")
        apps[guest]=create_app(settings=cfg,llm_client=llm)
    gate=LiveGate(Restricted(apps),origin,credentials,expires)

    async def serve(scope,receive,send):
        try:
            await gate(scope,receive,send)
        finally:
            if scope["type"]=="lifespan":
                state.cleanup()
    return serve
