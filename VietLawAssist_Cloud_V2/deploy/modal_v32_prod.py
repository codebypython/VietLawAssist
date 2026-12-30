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
SESSION_SECRET_NAME = "vietlaw-session-secret"
GOOGLE_OAUTH_SECRET_NAME = "vietlaw-google-oauth"
SEPAY_BILLING_SECRET_NAME = "vietlaw-sepay-billing"
EMAIL_SMTP_SECRET_NAME = "vietlaw-email-smtp"
BASE_MODEL_ID = "Qwen/Qwen2.5-14B-Instruct"
MODEL_14B_NAME = "vietlaw-m5-14b"
AWQ_14B_PATH = "/vol/checkpoints/m5_14b_awq"
MODEL_7B_NAME = "vietlaw-m4-v2"
AWQ_7B_PATH = "/vol/checkpoints/m4_v2_awq"
LORA_NAME = MODEL_14B_NAME
LORA_PATH = "/vol/checkpoints/dpo_m3"
AWQ_PATH = AWQ_14B_PATH

CONFIG_DICT_NAME = "vietlaw-v32-admin-config"
USERS_DICT_NAME = "vietlaw-v32-users"
STATS_DICT_NAME = "vietlaw-v32-stats"
SESSIONS_META_DICT_NAME = "vietlaw-v32-sessions-meta"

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
    sessions_meta_dict = modal.Dict.from_name(SESSIONS_META_DICT_NAME, create_if_missing=True)

    gpu_image = (
        modal.Image.debian_slim(python_version="3.11")
        .pip_install(
            "vllm==0.6.6.post1",
            "transformers==4.47.1",
            "httpx",
            "sentencepiece",
            "protobuf",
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
                "training/artifacts_m4",
                "training/artifacts_m5",
                "eval/runs",
                "runtime_data/sessions.db*",
                "**/__pycache__",
            ],
        )
    )

    def _build_worker_base(
        *,
        awq_path: str,
        served_name: str,
        max_num_seqs: int,
        ready_stat_keys: tuple[str, ...],
    ):
        class _BaseWorker:
            @modal.enter()
            def start_vllm(self) -> None:
                import httpx

                if Path(awq_path, "config.json").exists():
                    cmd = [
                        "python3", "-m", "vllm.entrypoints.openai.api_server",
                        "--model", awq_path,
                        "--served-model-name", served_name,
                        "--host", "127.0.0.1",
                        "--port", "8041",
                        "--quantization", "awq_marlin",
                        "--dtype", "half",
                        "--max-model-len", "8192",
                        "--max-num-seqs", str(max_num_seqs),
                        "--gpu-memory-utilization", "0.72",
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
                        "--gpu-memory-utilization", "0.72",
                        "--enable-prefix-caching",
                        "--enforce-eager",
                        "--enable-lora",
                        "--max-lora-rank", "64",
                        "--lora-modules", f"{served_name}={LORA_PATH}",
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
                            now = time.time()
                            for k in ready_stat_keys:
                                try:
                                    stats_dict[k] = now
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

            def _ensure_neural_rag(self) -> None:
                import threading

                lock = getattr(self, "_neural_lock", None)
                if lock is None:
                    lock = threading.Lock()
                    self._neural_lock = lock
                if getattr(self, "_bge_model", None) is not None and getattr(self, "_rerank_model", None) is not None:
                    return
                with lock:
                    if getattr(self, "_bge_model", None) is not None and getattr(self, "_rerank_model", None) is not None:
                        return
                    import torch
                    from transformers import AutoModel, AutoModelForSequenceClassification, AutoTokenizer

                    self._bge_tok = AutoTokenizer.from_pretrained("BAAI/bge-m3")
                    self._bge_model = AutoModel.from_pretrained("BAAI/bge-m3", torch_dtype=torch.float16).cuda()
                    self._bge_model.eval()

                    self._rerank_tok = AutoTokenizer.from_pretrained("BAAI/bge-reranker-v2-m3", use_fast=True)
                    self._rerank_model = AutoModelForSequenceClassification.from_pretrained(
                        "BAAI/bge-reranker-v2-m3", torch_dtype=torch.float16
                    ).cuda()
                    self._rerank_model.eval()

            @modal.method()
            def encode_query(self, query: str) -> List[float]:
                import threading
                import torch

                self._ensure_neural_rag()
                infer_lock = getattr(self, "_gpu_infer_lock", None)
                if infer_lock is None:
                    infer_lock = threading.Lock()
                    self._gpu_infer_lock = infer_lock
                with infer_lock, torch.inference_mode():
                    encoded = self._bge_tok(
                        [query], padding=True, truncation=True, max_length=1024, return_tensors="pt"
                    ).to("cuda")
                    outputs = self._bge_model(**encoded)
                    vec = outputs.last_hidden_state[:, 0].float()
                    vec = torch.nn.functional.normalize(vec, p=2, dim=-1)
                    return [float(x) for x in vec[0].cpu().tolist()]

            @modal.method()
            def rerank_passages(self, query: str, passages: List[str]) -> List[float]:
                import threading
                import torch

                if not passages:
                    return []
                self._ensure_neural_rag()
                infer_lock = getattr(self, "_gpu_infer_lock", None)
                if infer_lock is None:
                    infer_lock = threading.Lock()
                    self._gpu_infer_lock = infer_lock
                scores: List[float] = []
                batch_size = 16
                with infer_lock, torch.inference_mode():
                    for start in range(0, len(passages), batch_size):
                        batch = list(passages[start : start + batch_size])
                        pairs = [(query, p) for p in batch]
                        encoded = self._rerank_tok(
                            pairs, padding=True, truncation=True, max_length=512, return_tensors="pt"
                        ).to("cuda")
                        logits = self._rerank_model(**encoded).logits.view(-1).float()
                        probs = torch.sigmoid(logits).cpu().tolist()
                        scores.extend(float(p) for p in probs)
                return scores

            @modal.method()
            def ping(self) -> Dict[str, Any]:
                now = time.time()
                for k in ready_stat_keys:
                    try:
                        stats_dict[k] = now
                    except Exception:
                        pass
                return {"ready": True, "model": served_name, "ts": now}

            @modal.method()
            async def stream_chat(
                self,
                messages: List[Dict[str, str]],
                temperature: float = 0.05,
                max_tokens: int = 1400,
            ):
                import httpx

                payload = {
                    "model": served_name,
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

            @modal.method()
            def chat_sync(
                self,
                messages: List[Dict[str, str]],
                temperature: float = 0.05,
                max_tokens: int = 1400,
            ) -> str:
                import httpx

                payload = {
                    "model": served_name,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                    "frequency_penalty": 0.15,
                    "stream": False,
                }
                r = httpx.post("http://127.0.0.1:8041/v1/chat/completions", json=payload, timeout=180.0)
                r.raise_for_status()
                data = r.json()
                choices = data.get("choices") or []
                if not choices:
                    return ""
                return str((choices[0].get("message") or {}).get("content") or "")

        return _BaseWorker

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
    @modal.concurrent(max_inputs=6)
    class VietLaw14BWorker(
        _build_worker_base(
            awq_path=AWQ_14B_PATH,
            served_name=MODEL_14B_NAME,
            max_num_seqs=6,
            ready_stat_keys=("gpu_last_ready_14b_ts", "gpu_last_ready_ts"),
        )
    ):
        pass

    @app.cls(
        image=gpu_image,
        gpu="L4",
        min_containers=0,
        max_containers=1,
        buffer_containers=0,
        scaledown_window=120,
        timeout=300,
        volumes={"/vol": vol},
    )
    @modal.concurrent(max_inputs=10)
    class VietLaw7BWorker(
        _build_worker_base(
            awq_path=AWQ_7B_PATH,
            served_name=MODEL_7B_NAME,
            max_num_seqs=10,
            ready_stat_keys=("gpu_last_ready_7b_ts",),
        )
    ):
        pass

    class ModalWorkerLLMClient:
        """Adapter exposing CloudLLMClient interface over a specific Modal GPU worker."""

        def __init__(self, worker: Any, model_name: str = MODEL_14B_NAME, stat_keys: tuple[str, ...] = ("gpu_last_ready_14b_ts", "gpu_last_ready_ts")) -> None:
            self.worker = worker
            self.model_name = model_name
            self.stat_keys = stat_keys

        async def check_ready(self) -> Dict[str, Any]:
            return {
                "ready": True,
                "model": self.model_name,
                "served_models": [self.model_name],
                "detail": f"{self.model_name} (AWQ 4-bit) ready on demand.",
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
                            now = time.time()
                            for k in self.stat_keys:
                                try:
                                    stats_dict[k] = now
                                except Exception:
                                    pass
                        yield {"type": "delta", "content": chunk}
            except Exception as exc:
                raise CloudLLMError("LLM_UNREACHABLE", f"Modal GPU worker error: {exc}", retryable=True) from exc
            yield {"type": "finish", "finish_reason": "stop", "done": True}

        def chat_sync(
            self,
            messages: List[Dict[str, str]],
            *,
            temperature: float = 0.05,
            max_tokens: int = 1400,
        ) -> str:
            from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMError

            try:
                out = self.worker.chat_sync.remote(
                    messages, temperature=temperature, max_tokens=max_tokens
                )
                now = time.time()
                for k in self.stat_keys:
                    try:
                        stats_dict[k] = now
                    except Exception:
                        pass
                return str(out or "")
            except Exception as exc:
                raise CloudLLMError("LLM_UNREACHABLE", f"Modal GPU worker error: {exc}", retryable=True) from exc

    class ModalWorkerDenseEncoder:
        """Remote BGE-M3 query encoder backed by VietLawV32Worker GPU."""

        model_name = "BAAI/bge-m3"
        embedding_dim = 1024

        def __init__(self, worker: Any) -> None:
            self.worker = worker

        def encode_query(self, query: str):
            import numpy as np

            vec = self.worker.encode_query.remote(query)
            arr = np.asarray(vec, dtype=np.float32)
            norm = float(np.linalg.norm(arr))
            return arr / norm if norm > 0.0 else arr

        def encode_passages(self, texts: List[str]):
            import numpy as np

            if not texts:
                return np.zeros((0, self.embedding_dim), dtype=np.float32)
            return np.vstack([self.encode_query(t) for t in texts]).astype(np.float32)

    class ModalWorkerReranker:
        """Remote BGE-Reranker-v2-M3 backed by VietLawV32Worker GPU."""

        model_name = "BAAI/bge-reranker-v2-m3"

        def __init__(self, worker: Any) -> None:
            self.worker = worker

        def score_pairs(self, query: str, passages: List[str]) -> List[float]:
            if not passages:
                return []
            return [float(x) for x in self.worker.rerank_passages.remote(query, list(passages))]

    def _optional_secret(name: str):
        try:
            sec = modal.Secret.from_name(name)
            sec.hydrate()
            return [sec]
        except Exception:
            return []

    @app.function(
        name="web",
        image=web_image,
        cpu=(0.5, 2.0),
        memory=(768, 2048),
        min_containers=0,
        max_containers=1,
        buffer_containers=0,
        scaledown_window=180,
        timeout=240,
        secrets=[
            modal.Secret.from_name(ADMIN_SECRET_NAME),
            modal.Secret.from_name(SESSION_SECRET_NAME),
            modal.Secret.from_name(GOOGLE_OAUTH_SECRET_NAME),
            *_optional_secret(SEPAY_BILLING_SECRET_NAME),
            *_optional_secret(EMAIL_SMTP_SECRET_NAME),
        ],
    )
    @modal.concurrent(max_inputs=32)
    @modal.asgi_app(label="vietlaw")
    def web():
        sys.path.insert(0, "/app")
        from VietLawAssist_Cloud_V2.backend.app import create_app
        from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
        from VietLawAssist_Cloud_V2.backend.ops_routes import register_ops_routes
        from VietLawAssist_Cloud_V2.backend.ops_store import OpsStore
        from VietLawAssist_Cloud_V2.rag.dense_index import DenseIndex
        from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
        from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2

        worker_14b_cls = modal.Cls.from_name(APP_NAME, "VietLaw14BWorker")
        worker_7b_cls = modal.Cls.from_name(APP_NAME, "VietLaw7BWorker")
        worker_14b = worker_14b_cls()
        worker_7b = worker_7b_cls()
        settings = CloudV2Settings(
            vllm_model=MODEL_14B_NAME,
            model_first=True,
            legacy_evidence_rules=False,
            hybrid_symbolic_parser=True,
            inheritance_follow_up=True,
            v3_enabled=False,
            load_neural_models=False,
            corpus_db_path=Path("/app/VietLawAssist_Cloud_V2/runtime_data/vietlaw_v2.db"),
            sessions_db_path=Path("/tmp/vietlaw_sessions.db"),
            dense_index_dir=Path("/app/VietLawAssist_Cloud_V2/runtime_data/indices"),
            frontend_dist_dir=Path("/app/VietLawAssist_Cloud_V2/frontend/dist"),
        )
        store = CorpusStore(settings.corpus_db_path)
        dense_index = None
        try:
            emb_file = settings.dense_index_dir / "embeddings_bge_m3.npy"
            if emb_file.exists():
                dense_index = DenseIndex.load(settings.dense_index_dir, store.corpus_sha256)
        except Exception as exc:
            print(f"[web] DenseIndex load skipped: {exc}")

        rag_14b = RAGPipelineV2(
            store,
            dense_index=dense_index,
            encoder=ModalWorkerDenseEncoder(worker_14b) if dense_index is not None else None,
            reranker=ModalWorkerReranker(worker_14b),
        )
        rag_7b = RAGPipelineV2(
            store,
            dense_index=dense_index,
            encoder=ModalWorkerDenseEncoder(worker_7b) if dense_index is not None else None,
            reranker=ModalWorkerReranker(worker_7b),
        )
        llm_14b = ModalWorkerLLMClient(worker_14b, MODEL_14B_NAME, ("gpu_last_ready_14b_ts", "gpu_last_ready_ts"))
        llm_7b = ModalWorkerLLMClient(worker_7b, MODEL_7B_NAME, ("gpu_last_ready_7b_ts",))

        fastapi_app = create_app(
            settings=settings,
            corpus_store=store,
            rag_pipeline=rag_14b,
            llm_client=llm_14b,
            model_backends={
                "vietlaw-14b": {
                    "rag_pipeline": rag_14b,
                    "llm_client": llm_14b,
                    "model_name": MODEL_14B_NAME,
                    "label": "VietLaw 14B - Chuyên sâu",
                },
                "vietlaw-7b": {
                    "rag_pipeline": rag_7b,
                    "llm_client": llm_7b,
                    "model_name": MODEL_7B_NAME,
                    "label": "VietLaw 7B - Tiêu chuẩn",
                },
            },
        )

        admin_secret = os.environ.get("ADMIN_SECRET", "")
        signing_secret = os.environ.get("SESSION_SIGNING_SECRET", "")
        admin_password_hash = os.environ.get("ADMIN_PASSWORD_HASH", "")
        ops_store = OpsStore(
            config_dict,
            users_dict,
            stats_dict,
            admin_secret=admin_secret,
            signing_secret=signing_secret or None,
            admin_password_hash=admin_password_hash or None,
            sessions_meta_store=sessions_meta_dict,
        )

        def _trigger_warmup(target: str = "14b") -> None:
            try:
                if target in ("14b", "both"):
                    worker_14b.ping.spawn()
                if target in ("7b", "both"):
                    worker_7b.ping.spawn()
            except Exception:
                pass

        def _set_demo_mode(
            enabled: bool,
            _minutes: int,
            warm_14b: bool = True,
            warm_7b: bool = False,
        ) -> None:
            from concurrent.futures import ThreadPoolExecutor

            try:
                cfg = ops_store.get_config(bypass_cache=True)
                demo_win = int(cfg.get("demo_scaledown_window", 300))
                win_14b = int(cfg.get("gpu_14b_scaledown_window", 360))
                win_7b = int(cfg.get("gpu_7b_scaledown_window", 120))
                with ThreadPoolExecutor(max_workers=2) as ex:
                    if enabled:
                        f14 = ex.submit(
                            worker_14b_cls.update_autoscaler,
                            min_containers=1 if warm_14b else 0,
                            scaledown_window=demo_win if warm_14b else win_14b,
                        )
                        f7 = ex.submit(
                            worker_7b_cls.update_autoscaler,
                            min_containers=1 if warm_7b else 0,
                            scaledown_window=demo_win if warm_7b else win_7b,
                        )
                    else:
                        f14 = ex.submit(worker_14b_cls.update_autoscaler, min_containers=0, scaledown_window=win_14b)
                        f7 = ex.submit(worker_7b_cls.update_autoscaler, min_containers=0, scaledown_window=win_7b)
                    f14.result()
                    f7.result()
            except Exception:
                pass

        def _sync_scaledown_windows(cfg: Dict[str, Any]) -> None:
            from concurrent.futures import ThreadPoolExecutor

            try:
                demo_active = float(cfg.get("demo_mode_until") or 0.0) > time.time()
                demo_win = int(cfg.get("demo_scaledown_window", 300))
                win_14b = int(cfg.get("gpu_14b_scaledown_window", 360))
                win_7b = int(cfg.get("gpu_7b_scaledown_window", 120))
                warm_14b = demo_active and bool(cfg.get("demo_warm_14b", True))
                warm_7b = demo_active and bool(cfg.get("demo_warm_7b", False))
                with ThreadPoolExecutor(max_workers=2) as ex:
                    f14 = ex.submit(
                        worker_14b_cls.update_autoscaler,
                        min_containers=1 if warm_14b else 0,
                        scaledown_window=demo_win if warm_14b else win_14b,
                    )
                    f7 = ex.submit(
                        worker_7b_cls.update_autoscaler,
                        min_containers=1 if warm_7b else 0,
                        scaledown_window=demo_win if warm_7b else win_7b,
                    )
                    f14.result()
                    f7.result()
            except Exception:
                pass

        register_ops_routes(
            fastapi_app,
            ops_store,
            trigger_warmup=_trigger_warmup,
            set_demo_mode=_set_demo_mode,
            on_config_updated=_sync_scaledown_windows,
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
            for cls_name, win_key, default_win in (
                ("VietLaw14BWorker", "gpu_14b_scaledown_window", 360),
                ("VietLaw7BWorker", "gpu_7b_scaledown_window", 120),
            ):
                try:
                    w_cls = modal.Cls.from_name(APP_NAME, cls_name)
                    w_cls.update_autoscaler(
                        min_containers=0,
                        scaledown_window=int(cfg.get(win_key, default_win)),
                    )
                except Exception:
                    pass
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
