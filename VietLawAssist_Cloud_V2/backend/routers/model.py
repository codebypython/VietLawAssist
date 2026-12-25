"""Model control & Telemetry routes for VietLawAssist Cloud V2."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Request

from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient
from VietLawAssist_Cloud_V2.backend.metrics import TelemetryTracker
from VietLawAssist_Cloud_V2.backend.schemas import SwitchModelRequest, WakeModelRequest
from VietLawAssist_Cloud_V2.backend.session_store import SessionStore
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore


def build_model_router(cfg: CloudV2Settings) -> APIRouter:
    router = APIRouter()

    @router.get("/api/v1/model/status", tags=["Model"])
    async def get_model_status(request: Request) -> Dict[str, Any]:
        store: CorpusStore = request.app.state.corpus_store
        llm: CloudLLMClient = request.app.state.llm_client
        ready_info = await llm.check_ready()
        return {
            "active_model": cfg.vllm_model,
            "endpoint": cfg.vllm_base_url,
            "is_server_online": ready_info["ready"],
            "served_models": ready_info.get("served_models", []),
            "detail": ready_info.get("detail", ""),
            "deployment_tier": "cloud_v2",
            "corpus_sha256": store.corpus_sha256,
            "temperature_policy": {"exam_modes": 0.05, "FREE_CHAT": 0.4},
        }

    @router.post("/api/v1/model/switch", tags=["Model"])
    async def switch_model_compat(req: SwitchModelRequest) -> Dict[str, Any]:
        return {
            "active_model": cfg.vllm_model,
            "requested": req.model_type,
            "compat_shim": True,
            "message": "Cloud V2 sử dụng mô hình hợp nhất trên vLLM / llama-server; cấu hình qua biến môi trường VLLM_MODEL.",
        }

    @router.post("/api/v1/model/wake", tags=["Model"])
    async def wake_model_compat(req: WakeModelRequest, request: Request) -> Dict[str, Any]:
        llm: CloudLLMClient = request.app.state.llm_client
        ready_info = await llm.wake() if hasattr(llm, "wake") else await llm.check_ready()
        payload: Dict[str, Any] = {
            "success": ready_info["ready"],
            "endpoint": cfg.vllm_base_url,
            "active_model": cfg.vllm_model,
            "message": ready_info["detail"],
        }
        if "attempts" in ready_info:
            payload["attempts"] = ready_info["attempts"]
        if "elapsed_ms" in ready_info:
            payload["elapsed_ms"] = ready_info["elapsed_ms"]
        return payload

    @router.post("/api/v1/model/stop", tags=["Model"])
    async def stop_model_compat() -> Dict[str, Any]:
        return {
            "stopped": False,
            "compat_shim": True,
            "message": "Cloud V2 là API stateless; dừng GPU Pod trực tiếp qua RunPod / Kaggle Runbook.",
        }

    @router.get("/api/v1/telemetry", tags=["Telemetry"])
    async def get_telemetry(request: Request) -> Dict[str, Any]:
        store: CorpusStore = request.app.state.corpus_store
        s_store: SessionStore = request.app.state.session_store
        llm: CloudLLMClient = request.app.state.llm_client
        tracker: TelemetryTracker = request.app.state.metrics

        ready_info = await llm.check_ready()
        wal_ok, wal_mode = s_store.check_wal_ready()
        fb_summary = s_store.get_feedback_summary()
        snap = tracker.snapshot()
        meta = store.get_metadata()

        art_count = store._conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
        tb_count = store._conn.execute("SELECT COUNT(*) FROM textbook_chunks").fetchone()[0]

        return {
            "version": "2.0.0",
            "vllm_ready": ready_info["ready"],
            "vllm_endpoint": cfg.vllm_base_url,
            "vllm_model": cfg.vllm_model,
            "corpus_sha256": store.corpus_sha256,
            "corpus_metadata": meta,
            "raw_llm_rate": snap["raw_llm_rate"],
            "ttft_p50_ms": snap["ttft_p50_ms"],
            "abstain_rate": snap["abstain_rate"],
            "total_chat_requests": snap["total_chat_requests"],
            "total_search_requests": snap["total_search_requests"],
            "feedback_summary": fb_summary,
            "database": {
                "corpus_mode": "ro",
                "articles_count": int(art_count),
                "textbook_chunks_count": int(tb_count),
                "sessions_wal": wal_ok,
                "sessions_journal_mode": wal_mode,
            },
            "neural_models_loaded": cfg.load_neural_models,
        }

    return router
