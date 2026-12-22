"""Production Modal Deployment for VietLawAssist V3.3 (AWQ 4-bit + Ops Wallet + /admin).

Deploys:
  - VietLawV32Worker (L4 GPU, scale-to-zero min_containers=0, scaledown_window=360s):
      vLLM OpenAI server auto-selecting AWQ 4-bit (/vol/checkpoints/dpo_m3_awq) with awq_marlin
      (fallback to Qwen2.5-7B-Instruct FP16 + LoRA /vol/checkpoints/dpo_m3 if AWQ missing).
  - web (CPU container, min_containers=0, scaledown_window=20s, label="vietlaw-v32-web"):
      FastAPI Cloud V2 + OpsStore (modal.Dict) + User Wallet/Auth + /admin Dashboard + React SPA.
  - check_demo_mode_expiry (5-min cron):
      Resets VietLawV32Worker autoscaler back to min_containers=0 when Demo Mode timer expires.

Usage:
  python VietLawAssist_Cloud_V2/deploy/modal_v32_prod.py --dry-run
  modal --profile kien1152005 deploy VietLawAssist_Cloud_V2/deploy/modal_v32_prod.py
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List

APP_NAME = "vietlaw-v32-prod"
VOL_NAME = "vietlaw-v32-vol"
ADMIN_SECRET_NAME = "vietlaw-admin-secret"
BASE_MODEL_ID = "Qwen/Qwen2.5-7B-Instruct"
LORA_NAME = "vietlaw-dpo-m3"
LORA_PATH = "/vol/checkpoints/dpo_m3"
AWQ_PATH = "/vol/checkpoints/dpo_m3_awq"

CONFIG_DICT_NAME = "vietlaw-v32-admin-config"
USERS_DICT_NAME = "vietlaw-v32-users"
STATS_DICT_NAME = "vietlaw-v32-stats"

try:
    import modal
    _MODAL_AVAILABLE = True
except ImportError:
    modal = None  # type: ignore[assignment]
    _MODAL_AVAILABLE = False


if _MODAL_AVAILABLE:
    app = modal.App(APP_NAME)
    vol = modal.Volume.from_name(VOL_NAME, create_if_missing=True)
    config_dict = modal.Dict.from_name(CONFIG_DICT_NAME, create_if_missing=True)
    users_dict = modal.Dict.from_name(USERS_DICT_NAME, create_if_missing=True)
    stats_dict = modal.Dict.from_name(STATS_DICT_NAME, create_if_missing=True)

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
        scaledown_window=360,
        timeout=300,
        volumes={"/vol": vol},
    )
    class VietLawV32Worker:
        @modal.enter()
        def start_vllm(self) -> None:
            import httpx

            use_awq = Path(AWQ_PATH, "config.json").exists()
            if use_awq:
                cmd = [
                    "python3", "-m", "vllm.entrypoints.openai.api_server",
                    "--model", AWQ_PATH,
                    "--served-model-name", LORA_NAME,
                    "--host", "127.0.0.1",
                    "--port", "8041",
                    "--quantization", "awq_marlin",
                    "--dtype", "half",
                    "--max-model-len", "8192",
                    "--max-num-seqs", "12",
                    "--gpu-memory-utilization", "0.90",
                    "--enable-prefix-caching",
                    "--enforce-eager",
                    "--disable-log-requests",
                    "--disable-log-stats",
                ]
            else:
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
                            stats_dict["gpu_last_ready_ts"] = time.time()
                        except Exception:
                            pass
                        return
                except Exception:
                    pass
                time.sleep(1.5)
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
        def ping(self) -> Dict[str, Any]:
            now = time.time()
            try:
                stats_dict["gpu_last_ready_ts"] = now
            except Exception:
                pass
            return {"ready": True, "ts": now}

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
                "detail": "VietLawV32Worker (AWQ 4-bit / DPO-M3) ready on demand.",
            }

        async def stream_chat(
            self,
            *,
            messages: List[Dict[str, str]],
            temperature: float = 0.05,
            max_tokens: int = 1400,
        ) -> AsyncIterator[Dict[str, Any]]:
            from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMError

            marked_ready = False
            try:
                async for chunk in self.worker.stream_chat.remote_gen.aio(
                    messages, temperature=temperature, max_tokens=max_tokens
                ):
                    if isinstance(chunk, str) and chunk:
                        if not marked_ready:
                            marked_ready = True
                            try:
                                stats_dict["gpu_last_ready_ts"] = time.time()
                            except Exception:
                                pass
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
        secrets=[modal.Secret.from_name(ADMIN_SECRET_NAME)],
    )
    @modal.concurrent(max_inputs=32)
    @modal.asgi_app(label="vietlaw")
    def web():
        sys.path.insert(0, "/app")
        from VietLawAssist_Cloud_V2.backend.app import create_app
        from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
        from VietLawAssist_Cloud_V2.backend.ops_routes import register_ops_routes
        from VietLawAssist_Cloud_V2.backend.ops_store import OpsStore

        worker_cls = modal.Cls.from_name(APP_NAME, "VietLawV32Worker")
        worker = worker_cls()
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

        admin_secret = os.environ.get("ADMIN_SECRET", "")
        ops_store = OpsStore(config_dict, users_dict, stats_dict, admin_secret=admin_secret)

        def _trigger_warmup() -> None:
            try:
                worker.ping.spawn()
            except Exception:
                pass

        def _set_demo_mode(enabled: bool, _minutes: int) -> None:
            try:
                cfg = ops_store.get_config(bypass_cache=True)
                if enabled:
                    worker_cls.update_autoscaler(
                        min_containers=1,
                        scaledown_window=int(cfg.get("demo_scaledown_window", 300)),
                    )
                else:
                    worker_cls.update_autoscaler(
                        min_containers=0,
                        scaledown_window=int(cfg.get("default_scaledown_window", 360)),
                    )
            except Exception:
                pass

        register_ops_routes(
            fastapi_app,
            ops_store,
            trigger_warmup=_trigger_warmup,
            set_demo_mode=_set_demo_mode,
        )
        return fastapi_app

    @app.function(
        name="check_demo_mode_expiry",
        schedule=modal.Period(minutes=5),
        timeout=60,
    )
    def check_demo_mode_expiry() -> Dict[str, Any]:
        cfg = dict(config_dict.get("settings") or {})
        until = float(cfg.get("demo_mode_until") or 0.0)
        if until > 0.0 and time.time() >= until:
            worker_cls = modal.Cls.from_name(APP_NAME, "VietLawV32Worker")
            worker_cls.update_autoscaler(
                min_containers=0,
                scaledown_window=int(cfg.get("default_scaledown_window", 360)),
            )
            cfg["demo_mode_until"] = 0.0
            config_dict["settings"] = cfg
            return {"expired_and_reset": True}
        return {"expired_and_reset": False, "demo_mode_until": until}


def main_cli() -> None:
    parser = argparse.ArgumentParser(description="VietLawAssist V3.3 Production Modal Deploy CLI")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.dry_run:
        print(json.dumps({
            "app_name": APP_NAME,
            "volume_name": VOL_NAME,
            "awq_path": AWQ_PATH,
            "lora_fallback": LORA_PATH,
            "gpu": "L4 (min_containers=0, scaledown_window=360s, awq_marlin max_num_seqs=12)",
            "web_label": "vietlaw",
            "model_first": True,
            "hf_cache": "/vol/hf_cache",
            "rate_limit": "hot-configurable via modal.Dict (default 6/min session, 120/hr IP, 300/day global)",
            "admin_secret": ADMIN_SECRET_NAME,
            "dicts": [CONFIG_DICT_NAME, USERS_DICT_NAME, STATS_DICT_NAME],
        }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main_cli()
