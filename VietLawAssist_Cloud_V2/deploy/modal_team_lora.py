"""Isolated Modal Multi-LoRA Serving App for Team 3B & 7B Adapters (`pre-train` workspace).

Deploys:
  - Team3BLoRAWorker (T4 GPU, scale-to-zero min_containers=0, scaledown_window=90s):
      vLLM OpenAI server for Qwen/Qwen2.5-3B-Instruct (--dtype half --enable-lora),
      auto-mounting all LoRA adapters under /vol/checkpoints/team/lora_3b/<name>.
  - Team7BLoRAWorker (L4 GPU, scale-to-zero min_containers=0, scaledown_window=90s):
      vLLM OpenAI server for Qwen/Qwen2.5-7B-Instruct (--dtype half --enable-lora),
      auto-mounting all LoRA adapters under /vol/checkpoints/team/lora_7b/<name>.

Both expose Bearer-protected OpenAI-compatible ASGI apps:
  - https://<workspace>--vietlaw-team-3b.modal.run/v1
  - https://<workspace>--vietlaw-team-7b.modal.run/v1

Usage:
  python VietLawAssist_Cloud_V2/deploy/modal_team_lora.py --dry-run
  modal --profile pre-train deploy VietLawAssist_Cloud_V2/deploy/modal_team_lora.py
"""

import argparse
import hmac
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List

APP_NAME = "vietlaw-team-lora"
VOL_NAME = "vietlaw-v32-vol"
SECRET_NAME = "vietlaw-team-api-key"
BASE_3B_ID = "Qwen/Qwen2.5-3B-Instruct"
BASE_7B_ID = "Qwen/Qwen2.5-7B-Instruct"
LORA_3B_ROOT = "/vol/checkpoints/team/lora_3b"
LORA_7B_ROOT = "/vol/checkpoints/team/lora_7b"

try:
    import modal

    _MODAL_AVAILABLE = True
except ImportError:
    modal = None  # type: ignore[assignment]
    _MODAL_AVAILABLE = False


def discover_lora_modules(lora_root: str) -> List[str]:
    """Scan subdirectories of `lora_root` for valid PEFT adapters (`adapter_config.json`)."""
    root = Path(lora_root)
    if not root.exists():
        return []
    modules: List[str] = []
    for child in sorted(root.iterdir(), key=lambda p: p.name):
        if child.is_dir() and (child / "adapter_config.json").is_file():
            modules.append(f"{child.name}={child}")
    return modules


if _MODAL_AVAILABLE:
    app = modal.App(APP_NAME)
    vol = modal.Volume.from_name(VOL_NAME, create_if_missing=True)

    gpu_image = (
        modal.Image.debian_slim(python_version="3.11")
        .pip_install(
            "vllm==0.6.6.post1",
            "transformers==4.47.1",
            "fastapi==0.115.6",
            "uvicorn==0.34.0",
            "httpx==0.28.1",
            "sentencepiece",
            "protobuf",
        )
        .env({
            "HF_HOME": "/vol/hf_cache",
            "HUGGINGFACE_HUB_CACHE": "/vol/hf_cache/hub",
        })
    )

    def _build_lora_asgi_worker(
        *,
        base_model_id: str,
        lora_root: str,
        asgi_label: str,
        max_model_len: int = 4096,
        max_num_seqs: int = 8,
        gpu_mem_util: float = 0.85,
    ):
        class _MultiLoRAWorker:
            @modal.enter()
            def start_vllm(self) -> None:
                import httpx

                self._log_path = Path("/tmp/vllm_team_server.log")
                self._log_file = open(self._log_path, "w", encoding="utf-8")
                lora_modules = discover_lora_modules(lora_root)
                cmd = [
                    "python3", "-m", "vllm.entrypoints.openai.api_server",
                    "--model", base_model_id,
                    "--served-model-name", base_model_id,
                    "--host", "127.0.0.1",
                    "--port", "8041",
                    "--dtype", "half",
                    "--max-model-len", str(max_model_len),
                    "--max-num-seqs", str(max_num_seqs),
                    "--gpu-memory-utilization", str(gpu_mem_util),
                    "--enable-prefix-caching",
                    "--enforce-eager",
                    "--disable-log-requests",
                    "--disable-log-stats",
                ]
                if lora_modules:
                    cmd.extend([
                        "--enable-lora",
                        "--max-lora-rank", "64",
                        "--lora-modules", *lora_modules,
                    ])

                self._proc = subprocess.Popen(cmd, stdout=self._log_file, stderr=subprocess.STDOUT)
                deadline = time.time() + 360
                while time.time() < deadline:
                    if self._proc.poll() is not None:
                        tail = self._log_path.read_text(encoding="utf-8", errors="replace")[-1200:]
                        raise RuntimeError(f"vLLM exited early ({self._proc.returncode}): {tail}")
                    try:
                        r = httpx.get("http://127.0.0.1:8041/health", timeout=2.0)
                        if r.status_code == 200:
                            return
                    except Exception:
                        pass
                    time.sleep(1.5)
                tail = self._log_path.read_text(encoding="utf-8", errors="replace")[-1200:]
                raise RuntimeError(f"vLLM startup timed out after 360s: {tail}")

            @modal.exit()
            def stop_vllm(self) -> None:
                proc = getattr(self, "_proc", None)
                if proc is not None and proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except Exception:
                        proc.kill()
                lf = getattr(self, "_log_file", None)
                if lf is not None:
                    try:
                        lf.close()
                    except Exception:
                        pass

            @modal.asgi_app(label=asgi_label)
            def serve(self):
                import httpx
                from fastapi import Body, FastAPI, Header, HTTPException
                from fastapi.responses import JSONResponse, StreamingResponse

                api = FastAPI(title=f"VietLaw Team Multi-LoRA ({base_model_id})")

                def _check_bearer(authorization: str) -> None:
                    expected = os.environ.get("TEAM_API_KEY", "").strip()
                    if not expected:
                        raise HTTPException(status_code=503, detail="TEAM_API_KEY not configured on worker.")
                    auth = authorization or ""
                    if not auth.lower().startswith("bearer "):
                        raise HTTPException(status_code=401, detail="Missing Bearer token.")
                    token = auth[7:].strip()
                    if not hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8")):
                        raise HTTPException(status_code=403, detail="Invalid Bearer token.")

                @api.get("/health")
                async def health() -> Dict[str, Any]:
                    async with httpx.AsyncClient(timeout=5.0) as client:
                        r = await client.get("http://127.0.0.1:8041/health")
                        if r.status_code != 200:
                            raise HTTPException(status_code=503, detail="vLLM unhealthy")
                    return {"ok": True, "base_model": base_model_id, "adapters": discover_lora_modules(lora_root)}

                @api.get("/v1/models")
                async def list_models(authorization: str = Header(default="")):
                    _check_bearer(authorization)
                    async with httpx.AsyncClient(timeout=15.0) as client:
                        r = await client.get("http://127.0.0.1:8041/v1/models")
                        return JSONResponse(status_code=r.status_code, content=r.json())

                @api.post("/v1/chat/completions")
                async def chat_completions(
                    body: Dict[str, Any] = Body(...),
                    authorization: str = Header(default=""),
                ):
                    _check_bearer(authorization)
                    is_stream = bool(body.get("stream", False))
                    if not is_stream:
                        async with httpx.AsyncClient(timeout=180.0) as client:
                            r = await client.post("http://127.0.0.1:8041/v1/chat/completions", json=body)
                            return JSONResponse(status_code=r.status_code, content=r.json())

                    async def _stream_proxy():
                        async with httpx.AsyncClient(timeout=180.0) as client:
                            async with client.stream(
                                "POST", "http://127.0.0.1:8041/v1/chat/completions", json=body
                            ) as resp:
                                async for chunk in resp.aiter_bytes():
                                    if chunk:
                                        yield chunk

                    return StreamingResponse(_stream_proxy(), media_type="text/event-stream")

                return api

        return _MultiLoRAWorker

    @app.cls(
        image=gpu_image,
        gpu="T4",
        min_containers=0,
        max_containers=1,
        buffer_containers=0,
        scaledown_window=90,
        timeout=300,
        startup_timeout=600,
        volumes={"/vol": vol},
        secrets=[modal.Secret.from_name(SECRET_NAME)],
    )
    class Team3BLoRAWorker(
        _build_lora_asgi_worker(
            base_model_id=BASE_3B_ID,
            lora_root=LORA_3B_ROOT,
            asgi_label="vietlaw-team-3b",
            max_model_len=4096,
            max_num_seqs=8,
            gpu_mem_util=0.85,
        )
    ):
        pass

    @app.cls(
        image=gpu_image,
        gpu=["L4", "A10G"],
        min_containers=0,
        max_containers=1,
        buffer_containers=0,
        scaledown_window=90,
        timeout=300,
        startup_timeout=600,
        volumes={"/vol": vol},
        secrets=[modal.Secret.from_name(SECRET_NAME)],
    )
    class Team7BLoRAWorker(
        _build_lora_asgi_worker(
            base_model_id=BASE_7B_ID,
            lora_root=LORA_7B_ROOT,
            asgi_label="vietlaw-team-7b",
            max_model_len=4096,
            max_num_seqs=8,
            gpu_mem_util=0.85,
        )
    ):
        pass


def main_cli() -> None:
    parser = argparse.ArgumentParser(description="VietLaw Team Multi-LoRA Modal Deploy CLI")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.dry_run:
        print(
            json.dumps(
                {
                    "app_name": APP_NAME,
                    "volume_name": VOL_NAME,
                    "secret_name": SECRET_NAME,
                    "workers": {
                        "3b": {"gpu": "T4", "base": BASE_3B_ID, "lora_root": LORA_3B_ROOT, "label": "vietlaw-team-3b"},
                        "7b": {"gpu": "L4", "base": BASE_7B_ID, "lora_root": LORA_7B_ROOT, "label": "vietlaw-team-7b"},
                    },
                    "scaledown_window": 90,
                },
                indent=2,
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    main_cli()
