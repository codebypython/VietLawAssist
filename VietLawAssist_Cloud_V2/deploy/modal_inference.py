"""Private Modal inference for the Cloud V2 pilot."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import time
from typing import TYPE_CHECKING, Any, AsyncIterator, Literal

if TYPE_CHECKING:
    import httpx


MODEL = "Qwen/Qwen2.5-7B-Instruct-AWQ"
MODEL_REVISION = "b25037543e9394b818fdfca67ab2a00ecc7dd641"
VLLM_IMAGE = "vllm/vllm-openai@sha256:8672d9356d4f4474695fd69ef56531d9e482517da3b31feb9c975689332a4fb0"
MODEL_PATH = "/opt/vietlaw/qwen-awq"
BASE_URL = "http://127.0.0.1:8041"
STARTUP_SECONDS = 220
GENERATION_SECONDS = 130
MAX_TOKENS = 2048
ON_DEMAND = "on_demand"


def serve_command() -> list[str]:
    return [
        "python3", "-m", "vllm.entrypoints.openai.api_server",
        "--model", MODEL_PATH,
        "--served-model-name", MODEL,
        "--host", "127.0.0.1",
        "--port", "8041",
        "--quantization", "awq_marlin",
        "--dtype", "half",
        "--max-model-len", "8192",
        "--max-num-seqs", "4",
        "--gpu-memory-utilization", "0.88",
        "--enable-prefix-caching",
        "--enforce-eager",
        "--disable-log-requests",
        "--disable-log-stats",
    ]


def download_command() -> str:
    """Download exactly the public model revision during the CPU image build."""
    program = (
        "from huggingface_hub import snapshot_download; "
        f"snapshot_download(repo_id={MODEL!r}, revision={MODEL_REVISION!r}, "
        f"local_dir={MODEL_PATH!r}, token=False, "
        "allow_patterns=['*.json', '*.safetensors', '*.txt', '*.model', '*.jinja'])"
    )
    return "HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_IMPLICIT_TOKEN=1 python3 -c " + shlex.quote(program)


def build_request(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Invalid model request.")
    messages = payload.get("messages")
    if not isinstance(messages, list) or not 1 <= len(messages) <= 64:
        raise ValueError("Invalid model messages.")
    chat = []
    char_count = 0
    for message in messages:
        if not isinstance(message, dict):
            raise ValueError("Invalid model message.")
        role, content = message.get("role"), message.get("content")
        if role not in ("system", "user", "assistant") or not isinstance(content, str):
            raise ValueError("Invalid model message.")
        char_count += len(content)
        if char_count > 120000:
            raise ValueError("Invalid model prompt size.")
        chat.append({"role": role, "content": content})

    max_tokens = payload.get("max_tokens", MAX_TOKENS)
    temperature = payload.get("temperature", 0.05)
    penalty = payload.get("frequency_penalty", 0.15)
    if type(max_tokens) is not int or not 1 <= max_tokens <= MAX_TOKENS:
        raise ValueError("Invalid model token count.")
    if type(temperature) not in (int, float) or not 0 <= temperature <= 2:
        raise ValueError("Invalid model temperature.")
    if type(penalty) not in (int, float) or not -2 <= penalty <= 2:
        raise ValueError("Invalid model frequency penalty.")
    return {
        "model": MODEL, "messages": chat, "stream": True, "max_tokens": max_tokens,
        "temperature": temperature, "frequency_penalty": penalty,
    }


class GenerationLengthError(RuntimeError):
    """Legacy callers treat incomplete drafts as errors without restarting vLLM."""


class LocalInference:
    """Own the loopback-only server and forward content from its SSE stream."""

    def __init__(self, expires_at: float | None):
        self.expires_at = expires_at
        self.process: subprocess.Popen | None = None

    def allowed_seconds(self, limit: float) -> float:
        if self.expires_at is None:
            return limit
        remaining = self.expires_at - time.time()
        if remaining <= 0:
            raise RuntimeError("The pilot has ended.")
        return min(remaining, limit)

    async def start(self) -> None:
        import httpx

        allowed = self.allowed_seconds(STARTUP_SECONDS)
        self.process = subprocess.Popen(
            serve_command(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            async with asyncio.timeout(allowed):
                async with httpx.AsyncClient(timeout=2, trust_env=False) as client:
                    while True:
                        status = self.process.poll()
                        if status is not None:
                            raise RuntimeError(f"The model server stopped during startup ({status}).")
                        if await self._ready(client):
                            return
                        await asyncio.sleep(0.5)
        except TimeoutError:
            await asyncio.to_thread(self.stop)
            raise RuntimeError("The model startup timed out.") from None
        except BaseException:
            await asyncio.to_thread(self.stop)
            raise

    def stop(self) -> None:
        process = self.process
        self.process = None
        if process is None:
            return
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()

    @staticmethod
    async def _ready(client: httpx.AsyncClient) -> bool:
        import httpx

        try:
            if (await client.get(BASE_URL + "/health")).status_code != 200:
                return False
            response = await client.get(BASE_URL + "/v1/models")
            return response.status_code == 200 and any(
                item.get("id") == MODEL for item in response.json().get("data", [])
                if isinstance(item, dict)
            )
        except (httpx.HTTPError, ValueError, TypeError, AttributeError):
            return False

    async def probe(self) -> bool:
        import httpx

        if self.expires_at is not None and time.time() >= self.expires_at:
            return False
        if self.process is None or self.process.poll() is not None:
            return False
        async with httpx.AsyncClient(timeout=2, trust_env=False) as client:
            return await self._ready(client)

    async def _stream(self, client: httpx.AsyncClient, payload: dict[str, Any]) -> AsyncIterator[str | dict[str, Any]]:
        import httpx

        allowed = self.allowed_seconds(GENERATION_SECONDS)
        data = build_request(payload)
        saw_content = False
        finish_reason = None
        include_finish_reason = payload.get("include_finish_reason") is True
        include_usage = include_finish_reason and payload.get("include_usage") is True
        usage = None
        if include_usage:
            data["stream_options"] = {"include_usage": True}
        try:
            async with asyncio.timeout(allowed):
                async with client.stream("POST", BASE_URL + "/v1/chat/completions", json=data) as response:
                    if response.status_code != 200:
                        raise RuntimeError(f"The model rejected the request ({response.status_code}).")
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        raw = line[5:].strip()
                        if raw == "[DONE]":
                            if finish_reason == "length" and not include_finish_reason:
                                raise GenerationLengthError("The model stream ended early at the token limit.")
                            if finish_reason == "length" or (saw_content and finish_reason == "stop"):
                                if include_finish_reason:
                                    terminal = {"finish_reason": finish_reason}
                                    if usage is not None:
                                        terminal["usage"] = usage
                                    yield terminal
                                return
                            break
                        chunk = json.loads(raw)
                        if chunk.get("error"):
                            raise RuntimeError("The model could not complete the request.")
                        if include_usage and (reported := chunk.get("usage")) is not None:
                            if (usage is not None or finish_reason not in ("stop", "length")
                                    or chunk.get("choices") != [] or not isinstance(reported, dict)):
                                raise ValueError("Invalid model token usage frame.")
                            prompt, completion = reported.get("prompt_tokens"), reported.get("completion_tokens")
                            if any(type(count) is not int or count < 0 for count in (prompt, completion)):
                                raise ValueError("Invalid model token counts.")
                            if "total_tokens" in reported and (
                                type(reported["total_tokens"]) is not int or reported["total_tokens"] != prompt + completion
                            ):
                                raise ValueError("Invalid model token total.")
                            usage = {"prompt_tokens": prompt, "completion_tokens": completion}
                            continue
                        if include_usage and finish_reason is not None:
                            raise ValueError("Data after model completion.")
                        for choice in chunk.get("choices", []):
                            if choice.get("finish_reason") is not None:
                                finish_reason = choice["finish_reason"]
                            content = choice.get("delta", {}).get("content")
                            if isinstance(content, str) and content:
                                saw_content = True
                                yield content
        except (httpx.TimeoutException, TimeoutError):
            raise RuntimeError("The model request timed out.") from None
        except (httpx.HTTPError, ValueError, TypeError, AttributeError) as exc:
            # Log a bounded type only, never the request, exception text or response body.
            kind = next((cls.__name__ for cls in (httpx.ConnectError, httpx.RemoteProtocolError,
                         httpx.ReadError, httpx.WriteError, httpx.HTTPError, ValueError, TypeError,
                         AttributeError) if isinstance(exc, cls)), "Unknown")
            raise RuntimeError(f"The model could not complete the stream ({kind}).") from None
        raise RuntimeError("The model stream ended early.")

    async def generate(self, payload: dict[str, Any]) -> AsyncIterator[str | dict[str, Any]]:
        import httpx

        timeout = httpx.Timeout(30, connect=3, read=65)
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            async for piece in self._stream(client, payload):
                yield piece


class RecoveryGate:
    """Serialize admission only. A failed generator is never replayed."""
    def __init__(self):
        self.lock = asyncio.Lock()
        self.active = 0
        self.suspect = False
        self.next_restart = 0.0

    async def enter(self, model):
        async with self.lock:
            model.allowed_seconds(GENERATION_SECONDS)
            alive = model.process is not None and model.process.poll() is None
            if not alive or self.suspect:
                if self.active:
                    raise RuntimeError("Model worker is draining.")
                healthy = alive and await model.probe()
                if not healthy and alive:
                    # A short hiccup in loopback traffic need not tear down vLLM.
                    await asyncio.sleep(.25)
                    healthy = await model.probe()
                if not healthy:
                    if time.monotonic() < self.next_restart:
                        raise RuntimeError("Model worker is in recovery cooldown.")
                    if model.allowed_seconds(STARTUP_SECONDS) < 30:
                        raise RuntimeError("Insufficient time to restart the model.")
                    self.next_restart = time.monotonic() + 120
                    self.suspect = True
                    if model.process is not None:
                        await asyncio.to_thread(model.stop)
                    await model.start()
                self.suspect = False
            self.active += 1


class _InferenceMethods:
    async def start(self):
        expiry = os.environ["VIETLAW_INFERENCE_EXPIRES_AT"]
        expires_at = None if expiry == ON_DEMAND else int(expiry)
        self.guard = RecoveryGate()
        self.inference = LocalInference(expires_at)
        await self.inference.start()

    async def stop(self):
        inference = getattr(self, "inference", None)
        if inference is not None:
            await asyncio.to_thread(inference.stop)

    async def probe(self) -> bool:
        return await self.inference.probe()

    async def generate(self, payload: dict[str, Any]) -> AsyncIterator[str | dict[str, Any]]:
        await self.guard.enter(self.inference)
        try:
            async for piece in self.inference.generate(payload):
                yield piece
        except GenerationLengthError:
            raise
        except RuntimeError:
            self.guard.suspect = True
            raise
        finally:
            self.guard.active -= 1


def _modal_worker(sdk):
    # Loaded from this module in the Python 3.12 image. The module attribute
    # holds the same class whether Modal imports it as source or registers it.
    return type("VietLawInferenceWorker", (), {
        "__module__": __name__,
        "start": sdk.enter()(_InferenceMethods.start),
        "stop": sdk.exit()(_InferenceMethods.stop),
        "probe": sdk.method()(_InferenceMethods.probe),
        "generate": sdk.method(is_generator=True)(_InferenceMethods.generate),
    })


try:
    import modal as _sdk
except ImportError:
    _sdk = None

VietLawInferenceWorker = _modal_worker(_sdk) if _sdk is not None else None


def register(app, modal, expires_at: int | Literal["on_demand"], *, scaledown_seconds: int = 10):
    """Register a private Modal class with a pilot expiry or on-demand scaling."""
    if type(expires_at) is int:
        now = time.time()
        if not now < expires_at <= now + 5 * 60 * 60:
            raise ValueError("Expected a pilot expiry within five hours.")
    elif type(expires_at) is not str or expires_at != ON_DEMAND:
        raise ValueError("Expected an absolute pilot expiry or on_demand.")

    if type(scaledown_seconds) is not int or scaledown_seconds not in (10, 60, 120):
        raise ValueError("Expected a measured idle window of 10, 60 or 120 seconds.")
    image = inference_image(modal)
    raw_worker = VietLawInferenceWorker if modal is _sdk else _modal_worker(modal)
    worker = modal.concurrent(max_inputs=4)(raw_worker)
    return app.cls(
        image=image, gpu="L4", cpu=2.0, memory=10240, serialized=False, include_source=False,
        min_containers=0, max_containers=1, buffer_containers=0, scaledown_window=scaledown_seconds, retries=0,
        timeout=150, startup_timeout=240,
        env={"VIETLAW_INFERENCE_EXPIRES_AT": str(expires_at)},
    )(worker)


def inference_image(modal, *, prepare=None):
    image = (
        modal.Image.from_registry(VLLM_IMAGE)
        .entrypoint([])
        .run_commands(download_command())
        .env({
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1",
            "PYTHONPATH": "/root",
        })
        # vLLM's Ubuntu image can expose only python3. Modal probes python on PATH.
        .run_commands(
            'set -e; if ! command -v python >/dev/null; then '
            'ln -s "$(command -v python3)" /usr/local/bin/python; fi; '
            'if ! command -v pip >/dev/null; then '
            'ln -s "$(command -v pip3)" /usr/local/bin/pip; fi; '
            'python --version; pip --version; python -c "import sys, httpx; print(sys.executable)"'
        )
    )
    if prepare is not None:
        image = prepare(image)
    return (
        image.add_local_file(
            Path(__file__),
            "/root/VietLawAssist_Cloud_V2/deploy/modal_inference.py",
        )
    )
