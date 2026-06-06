"""Async OpenAI-compatible Cloud LLM client (vLLM / llama-server)."""

from __future__ import annotations

import json
from typing import Any, AsyncIterator, Dict, List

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
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def check_ready(self) -> Dict[str, Any]:
        """Probe `/models` endpoint with short timeout."""
        url = f"{self.base_url}/models"
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                resp = await client.get(url, headers=self._headers())
            if resp.status_code == 200:
                payload = resp.json()
                ids = [m.get("id") for m in payload.get("data", []) if isinstance(m, dict)]
                return {
                    "ready": True,
                    "endpoint": self.base_url,
                    "model": self.model,
                    "served_models": ids,
                    "detail": "Cloud inference server online",
                }
            return {
                "ready": False,
                "endpoint": self.base_url,
                "model": self.model,
                "served_models": [],
                "detail": f"HTTP {resp.status_code} from {url}",
            }
        except Exception as exc:
            return {
                "ready": False,
                "endpoint": self.base_url,
                "model": self.model,
                "served_models": [],
                "detail": f"Unreachable: {exc}",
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
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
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
                        if not line or not line.startswith("data: "):
                            continue
                        data_str = line[6:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue

                        usage = chunk.get("usage")
                        if isinstance(usage, dict):
                            yield {
                                "type": "usage",
                                "prompt_tokens": int(usage.get("prompt_tokens") or 0),
                                "completion_tokens": int(usage.get("completion_tokens") or 0),
                            }

                        choices = chunk.get("choices") or []
                        if choices:
                            delta = choices[0].get("delta") or {}
                            content = delta.get("content")
                            if content:
                                yield {"type": "delta", "content": content}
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
