"""Production Modal Deployment for VietLawAssist V3.2 (Model-First + DPO-M3 LoRA on kien1152005).

Deploys:
  - VietLawV32Worker (L4 GPU, scale-to-zero min_containers=0, scaledown_window=90s):
      vLLM OpenAI server serving Qwen2.5-7B-Instruct + LoRA adapter /vol/checkpoints/dpo_m3
  - web (CPU container, min_containers=0, scaledown_window=60s, label="vietlaw-v32-web"):
      FastAPI Cloud V2 (model_first=True, legacy_evidence_rules=False, hybrid_symbolic_parser=True)
      + built React frontend (frontend/dist) + CPU Fast-Path for StatuteDrawer/What-If/History.

Usage:
  python VietLawAssist_Cloud_V2/deploy/modal_v32_prod.py --dry-run
  modal --profile kien1152005 deploy VietLawAssist_Cloud_V2/deploy/modal_v32_prod.py
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List

APP_NAME = "vietlaw-v32-prod"
VOL_NAME = "vietlaw-v32-vol"
BASE_MODEL_ID = "Qwen/Qwen2.5-7B-Instruct"
LORA_NAME = "vietlaw-dpo-m3"
LORA_PATH = "/vol/checkpoints/dpo_m3"

try:
    import modal
    _MODAL_AVAILABLE = True
except ImportError:
    modal = None  # type: ignore[assignment]
    _MODAL_AVAILABLE = False


if _MODAL_AVAILABLE:
    app = modal.App(APP_NAME)
    vol = modal.Volume.from_name(VOL_NAME, create_if_missing=True)

    gpu_image = (
        modal.Image.debian_slim(python_version="3.11")
        .pip_install(
            "vllm==0.6.6.post1",
            "transformers==4.47.1",
            "httpx",
        )
        .env({
            "HF_HOME": "/vol/hf_cache",
            "HUGGINGFACE_HUB_CACHE": "/vol/hf_cache/hub",
        })
    )

    web_image = (
        modal.Image.debian_slim(python_version="3.11")
        .pip_install(
            "fastapi==0.115.6",
            "uvicorn==0.34.0",
            "pydantic==2.10.4",
            "httpx==0.28.1",
            "numpy==2.1.3",
            "pyvi",
            "rank-bm25",
        )
        .env({"PYTHONPATH": "/app", "PYTHONDONTWRITEBYTECODE": "1"})
        .add_local_dir(
            "VietLawAssist_Cloud_V2",
            remote_path="/app/VietLawAssist_Cloud_V2",
            ignore=[
                "frontend/node_modules",
                "frontend/src",
                "training/artifacts",
                "training/artifacts_v21",
                "training/artifacts_v22",
                "training/artifacts_v32",
                "training/artifacts_m3",
                "eval/runs",
                "runtime_data/sessions.db*",
                "**/__pycache__",
            ],
        )
    )

    @app.cls(
        image=gpu_image,
        gpu="L4",
        min_containers=0,
        max_containers=1,
        buffer_containers=0,
        scaledown_window=60,
        timeout=300,
        volumes={"/vol": vol},
    )
    class VietLawV32Worker:
        @modal.enter()
        def start_vllm(self) -> None:
            import httpx

            cmd = [
                "python3", "-m", "vllm.entrypoints.openai.api_server",
                "--model", BASE_MODEL_ID,
                "--served-model-name", BASE_MODEL_ID,
                "--host", "127.0.0.1",
                "--port", "8041",
                "--dtype", "half",
                "--max-model-len", "8192",
                "--max-num-seqs", "4",
                "--gpu-memory-utilization", "0.90",
                "--enable-prefix-caching",
                "--enforce-eager",
                "--enable-lora",
                "--max-lora-rank", "64",
                "--lora-modules", f"{LORA_NAME}={LORA_PATH}",
                "--disable-log-requests",
                "--disable-log-stats",
            ]
            self._proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
            deadline = time.time() + 240
            while time.time() < deadline:
                if self._proc.poll() is not None:
                    raise RuntimeError(f"vLLM exited early with code {self._proc.returncode}")
                try:
                    r = httpx.get("http://127.0.0.1:8041/health", timeout=2.0)
                    if r.status_code == 200:
                        try:
                            vol.commit()
                        except Exception:
                            pass
                        return
                except Exception:
                    pass
                time.sleep(2.0)
            raise RuntimeError("vLLM server startup timed out")

        @modal.exit()
        def stop_vllm(self) -> None:
            proc = getattr(self, "_proc", None)
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except Exception:
                    proc.kill()

        @modal.method()
        async def stream_chat(
            self,
            messages: List[Dict[str, str]],
            temperature: float = 0.05,
            max_tokens: int = 1400,
        ):
            import httpx

            payload = {
                "model": LORA_NAME,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "frequency_penalty": 0.15,
                "stream": True,
            }
            async with httpx.AsyncClient(timeout=180.0) as client:
                async with client.stream("POST", "http://127.0.0.1:8041/v1/chat/completions", json=payload) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        raw = line[5:].strip()
                        if raw == "[DONE]":
                            break
                        try:
                            obj = json.loads(raw)
                        except Exception:
                            continue
                        choices = obj.get("choices") or []
                        if choices:
                            delta = (choices[0].get("delta") or {}).get("content")
                            if delta:
                                yield delta

    class ModalWorkerLLMClient:
        """Adapter exposing CloudLLMClient interface over Modal GPU VietLawV32Worker."""

        def __init__(self, worker: Any) -> None:
            self.worker = worker

        async def check_ready(self) -> Dict[str, Any]:
            return {
                "ready": True,
                "model": LORA_NAME,
                "served_models": [LORA_NAME],
                "detail": "VietLawV32Worker (DPO-M3 LoRA) ready on demand.",
            }

        async def stream_chat(
            self,
            *,
            messages: List[Dict[str, str]],
            temperature: float = 0.05,
            max_tokens: int = 1400,
        ) -> AsyncIterator[Dict[str, Any]]:
            from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMError

            try:
                async for chunk in self.worker.stream_chat.remote_gen.aio(
                    messages, temperature=temperature, max_tokens=max_tokens
                ):
                    if isinstance(chunk, str) and chunk:
                        yield {"type": "delta", "content": chunk}
            except Exception as exc:
                raise CloudLLMError("LLM_UNREACHABLE", f"Modal GPU worker error: {exc}", retryable=True) from exc
            yield {"type": "finish", "finish_reason": "stop", "done": True}

    @app.function(
        name="web",
        image=web_image,
        cpu=(0.5, 2.0),
        memory=(768, 2048),
        min_containers=0,
        max_containers=1,
        buffer_containers=0,
        scaledown_window=20,
        timeout=180,
    )
    @modal.concurrent(max_inputs=32)
    @modal.asgi_app(label="vietlaw-v32-web")
    def web():
        from collections import defaultdict, deque
        from starlette.middleware.base import BaseHTTPMiddleware
        from starlette.responses import JSONResponse

        sys.path.insert(0, "/app")
        from VietLawAssist_Cloud_V2.backend.app import create_app
        from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings

        worker = modal.Cls.from_name(APP_NAME, "VietLawV32Worker")()
        settings = CloudV2Settings(
            vllm_model=LORA_NAME,
            model_first=True,
            legacy_evidence_rules=False,
            hybrid_symbolic_parser=True,
            v3_enabled=False,
            load_neural_models=False,
            corpus_db_path=Path("/app/VietLawAssist_Cloud_V2/runtime_data/vietlaw_v2.db"),
            sessions_db_path=Path("/tmp/vietlaw_sessions.db"),
            dense_index_dir=Path("/app/VietLawAssist_Cloud_V2/runtime_data/indices"),
            frontend_dist_dir=Path("/app/VietLawAssist_Cloud_V2/frontend/dist"),
        )
        fastapi_app = create_app(settings=settings, llm_client=ModalWorkerLLMClient(worker))

        ip_min_hits: Dict[str, deque] = defaultdict(deque)
        ip_hr_hits: Dict[str, deque] = defaultdict(deque)
        global_day_hits: deque = deque()

        class _PublicRateLimitMiddleware(BaseHTTPMiddleware):
            async def dispatch(self, request, call_next):
                if request.method == "POST" and request.url.path in {"/api/v1/chat", "/api/v1/chat/what-if"}:
                    now = time.monotonic()
                    fwd = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
                    ip = fwd or (request.client.host if request.client else "unknown")

                    while global_day_hits and now - global_day_hits[0] > 86400.0:
                        global_day_hits.popleft()
                    if len(global_day_hits) >= 250:
                        return JSONResponse(
                            status_code=429,
                            headers={"Retry-After": "3600"},
                            content={"detail": "Hệ thống đã đạt giới hạn lượt hỏi công khai trong ngày (250 lượt/ngày). Vui lòng thử lại sau."},
                        )

                    q_min = ip_min_hits[ip]
                    while q_min and now - q_min[0] > 60.0:
                        q_min.popleft()
                    if len(q_min) >= 4:
                        return JSONResponse(
                            status_code=429,
                            headers={"Retry-After": "30"},
                            content={"detail": "Bạn đang gửi quá nhanh (tối đa 4 câu/phút). Vui lòng đợi vài giây."},
                        )

                    q_hr = ip_hr_hits[ip]
                    while q_hr and now - q_hr[0] > 3600.0:
                        q_hr.popleft()
                    if len(q_hr) >= 20:
                        return JSONResponse(
                            status_code=429,
                            headers={"Retry-After": "600"},
                            content={"detail": "Bạn đã đạt giới hạn 20 lượt/giờ cho mỗi địa chỉ IP. Vui lòng quay lại sau."},
                        )

                    q_min.append(now)
                    q_hr.append(now)
                    global_day_hits.append(now)
                return await call_next(request)

        fastapi_app.add_middleware(_PublicRateLimitMiddleware)
        return fastapi_app


def main_cli() -> None:
    parser = argparse.ArgumentParser(description="VietLawAssist V3.2 Production Modal Deploy CLI")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.dry_run:
        print(json.dumps({
            "app_name": APP_NAME,
            "volume_name": VOL_NAME,
            "base_model": BASE_MODEL_ID,
            "lora_name": LORA_NAME,
            "lora_path": LORA_PATH,
            "gpu": "L4 (min_containers=0, scaledown_window=60s)",
            "web_label": "vietlaw-v32-web",
            "model_first": True,
            "hf_cache": "/vol/hf_cache",
            "rate_limit": "4/min, 20/hr per IP, 250/day global",
        }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main_cli()
