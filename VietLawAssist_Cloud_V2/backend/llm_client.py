"""Async OpenAI-compatible Cloud LLM client (vLLM / llama-server)."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, AsyncIterator, Dict, List, Optional

import httpx


class CloudLLMError(RuntimeError):
    """Structured error raised when the Cloud inference endpoint fails or is unreachable."""

    def __init__(self, code: str, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


class CloudLLMClient:
    """Async streaming client for OpenAI-compatible `/v1/chat/completions`."""

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        api_key: str = "",
        timeout: float = 120.0,
        ready_timeout: float = 2.5,
        wake_timeout: float = 120.0,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self.ready_timeout = ready_timeout
        self.wake_timeout = wake_timeout
        self._transport = transport

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        clean_key = (self.api_key or "").replace("\r", "").replace("\n", "").strip()
        if clean_key:
            headers["Authorization"] = f"Bearer {clean_key}"
        return headers

    @staticmethod
    def _build_timeout(read_timeout: float) -> httpx.Timeout:
        return httpx.Timeout(
            connect=min(read_timeout, 15.0),
            read=read_timeout,
            write=30.0,
            pool=10.0,
        )

    def _async_client(self, read_timeout: float) -> httpx.AsyncClient:
        kwargs: Dict[str, Any] = {"timeout": self._build_timeout(read_timeout), "follow_redirects": False}
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.AsyncClient(**kwargs)

    async def check_ready(self, *, timeout: Optional[float] = None) -> Dict[str, Any]:
        """Probe `/models` endpoint with short timeout."""
        url = f"{self.base_url}/models"
        effective_timeout = self.ready_timeout if timeout is None else timeout
        try:
            async with self._async_client(effective_timeout) as client:
                resp = await client.get(url, headers=self._headers())
            if resp.status_code == 200:
                payload = resp.json()
                ids = [m.get("id") for m in payload.get("data", []) if isinstance(m, dict)]
                model_ready = self.model in ids
                return {
                    "ready": model_ready,
                    "endpoint": self.base_url,
                    "model": self.model,
                    "served_models": ids,
                    "status_code": 200,
                    "detail": (
                        "Cloud inference server online"
                        if model_ready
                        else "Configured model is not listed by the inference server"
                    ),
                }
            return {
                "ready": False,
                "endpoint": self.base_url,
                "model": self.model,
                "served_models": [],
                "status_code": resp.status_code,
                "detail": f"HTTP {resp.status_code} from {url}",
            }
        except Exception as exc:
            return {
                "ready": False,
                "endpoint": self.base_url,
                "model": self.model,
                "served_models": [],
                "status_code": None,
                "detail": f"Unreachable: {exc}",
            }

    async def wake(
        self,
        *,
        timeout: Optional[float] = None,
        poll_interval: float = 2.0,
    ) -> Dict[str, Any]:
        """Poll `/models` across serverless cold-start until ready or deadline expires."""
        total_timeout = self.wake_timeout if timeout is None else timeout
        t_start = time.perf_counter()
        deadline = t_start + max(total_timeout, 0.1)
        attempts = 0
        last_result: Dict[str, Any] = {
            "ready": False,
            "endpoint": self.base_url,
            "model": self.model,
            "served_models": [],
            "status_code": None,
            "detail": "Wake did not complete",
        }

        while True:
            attempts += 1
            remaining = deadline - time.perf_counter()
            if remaining <= 0 and attempts > 1:
                break
            probe_timeout = min(max(remaining, 0.5), 10.0) if total_timeout > 0 else self.ready_timeout
            last_result = await self.check_ready(timeout=probe_timeout)
            if last_result.get("ready"):
                break

            status_code = last_result.get("status_code")
            if status_code in (401, 403):
                # Auth failure will not recover on retry; fail fast.
                break

            retryable_status = status_code in (502, 503, 504) or status_code is None
            if not retryable_status:
                break

            remaining_after = deadline - time.perf_counter()
            if remaining_after <= 0:
                break
            if poll_interval > 0:
                await asyncio.sleep(min(poll_interval, remaining_after))

        elapsed_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
        return {
            **last_result,
            "attempts": attempts,
            "elapsed_ms": elapsed_ms,
        }

    async def stream_chat(
        self,
        *,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: int = 2048,
        frequency_penalty: float = 0.15,
    ) -> AsyncIterator[Dict[str, Any]]:
        """Stream delta chunks and final token usage from OpenAI-compatible SSE."""
        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "frequency_penalty": frequency_penalty,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        finish_reason = None
        done = False
        try:
            async with self._async_client(self.timeout) as client:
                async with client.stream("POST", url, headers=self._headers(), json=payload) as resp:
                    if resp.status_code >= 400:
                        body = (await resp.aread()).decode("utf-8", errors="replace")
                        raise CloudLLMError(
                            f"LLM_HTTP_{resp.status_code}",
                            f"Cloud LLM returned HTTP {resp.status_code}: {body[:300]}",
                            retryable=resp.status_code >= 500 or resp.status_code == 429,
                        )

                    async for raw_line in resp.aiter_lines():
                        line = raw_line.strip()
                        if not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            done = True
                            break
                        try:
                            chunk = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue

                        if not isinstance(chunk, dict):
                            continue
                        if chunk.get("error"):
                            raise CloudLLMError("LLM_STREAM_ERROR", "Cloud LLM ended the stream with an error")
                        usage = chunk.get("usage")
                        if isinstance(usage, dict):
                            yield {
                                "type": "usage",
                                "prompt_tokens": int(usage.get("prompt_tokens") or 0),
                                "completion_tokens": int(usage.get("completion_tokens") or 0),
                            }

                        choices = chunk.get("choices") or []
                        if choices:
                            choice = choices[0]
                            reason = choice.get("finish_reason")
                            if isinstance(reason, str):
                                finish_reason = reason
                            delta = choice.get("delta") or {}
                            content = delta.get("content")
                            if content:
                                yield {"type": "delta", "content": content}
            yield {"type": "finish", "finish_reason": finish_reason, "done": done}
        except CloudLLMError:
            raise
        except httpx.TimeoutException as exc:
            raise CloudLLMError("LLM_TIMEOUT", f"Cloud LLM request timed out: {exc}", retryable=True) from exc
        except httpx.RequestError as exc:
            raise CloudLLMError(
                "LLM_UNREACHABLE",
                f"Cannot reach Cloud LLM endpoint {self.base_url}: {exc}",
                retryable=True,
            ) from exc

    def chat_sync(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float = 0.05,
        max_tokens: int = 1400,
        frequency_penalty: float = 0.15,
    ) -> str:
        """Synchronous chat completion against OpenAI-compatible `/v1/chat/completions`."""
        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "frequency_penalty": frequency_penalty,
            "stream": False,
        }
        client_kwargs: Dict[str, Any] = {"timeout": self._build_timeout(self.timeout), "follow_redirects": False}
        if isinstance(self._transport, httpx.BaseTransport):
            client_kwargs["transport"] = self._transport
        try:
            with httpx.Client(**client_kwargs) as client:
                resp = client.post(url, headers=self._headers(), json=payload)
            if resp.status_code >= 400:
                raise CloudLLMError(
                    f"LLM_HTTP_{resp.status_code}",
                    f"Cloud LLM returned HTTP {resp.status_code}: {resp.text[:300]}",
                    retryable=resp.status_code >= 500 or resp.status_code == 429,
                )
            data = resp.json()
            choices = data.get("choices") or []
            if not choices:
                return ""
            return str((choices[0].get("message") or {}).get("content") or "")
        except CloudLLMError:
            raise
        except httpx.TimeoutException as exc:
            raise CloudLLMError("LLM_TIMEOUT", f"Cloud LLM request timed out: {exc}", retryable=True) from exc
        except httpx.RequestError as exc:
            raise CloudLLMError(
                "LLM_UNREACHABLE",
                f"Cannot reach Cloud LLM endpoint {self.base_url}: {exc}",
                retryable=True,
            ) from exc
