"""Health check routes for VietLawAssist Cloud V2."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Request, Response

from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient
from VietLawAssist_Cloud_V2.backend.session_store import SessionStore
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore


def build_health_router(cfg: CloudV2Settings) -> APIRouter:
    router = APIRouter()

    @router.get("/health", tags=["Health"])
    async def health_compat(request: Request) -> Dict[str, Any]:
        store: CorpusStore = request.app.state.corpus_store
        return {
            "status": "healthy",
            "service": "VietLawAssist Cloud V2",
            "version": "2.0.0",
            "corpus_sha256": store.corpus_sha256,
            "docs": "/docs",
            "features": {
                "inheritance_follow_up": cfg.inheritance_follow_up,
                "session_status": True,
                **({"request_replay": True} if cfg.v3_enabled else {}),
            },
        }

    @router.get("/health/live", tags=["Health"])
    async def health_live() -> Dict[str, Any]:
        return {"status": "alive", "service": "VietLawAssist Cloud V2", "version": "2.0.0"}

    @router.get("/health/ready", tags=["Health"])
    async def health_ready(request: Request, response: Response) -> Dict[str, Any]:
        store: CorpusStore = request.app.state.corpus_store
        s_store: SessionStore = request.app.state.session_store
        llm: CloudLLMClient = request.app.state.llm_client

        corpus_ok = True
        corpus_sha = ""
        try:
            corpus_sha = store.corpus_sha256
        except Exception:
            corpus_ok = False

        wal_ok, wal_mode = s_store.check_wal_ready()
        llm_status = await llm.check_ready()
        ready = corpus_ok and wal_ok and bool(llm_status["ready"])
        if not ready:
            response.status_code = 503

        corpus_stats = getattr(request.app.state, "_cached_corpus_stats", None)
        if corpus_stats is None and corpus_ok:
            try:
                art_cnt = int(store._conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0])
                code_cnt = int(store._conn.execute("SELECT COUNT(DISTINCT law_code) FROM articles").fetchone()[0])
                chunk_cnt = int(store._conn.execute("SELECT COUNT(*) FROM textbook_chunks").fetchone()[0])
                corpus_stats = {
                    "articles": art_cnt,
                    "codes": code_cnt,
                    "textbook_chunks": chunk_cnt,
                }
                request.app.state._cached_corpus_stats = corpus_stats
            except Exception:
                corpus_stats = None

        gpu_workers = None
        ops_store = getattr(request.app.state, "ops_store", None)
        if ops_store is not None:
            try:
                gpu_status = ops_store.get_gpu_status() or {}
                gpu_workers = gpu_status.get("workers") if isinstance(gpu_status, dict) else None
                if gpu_workers is None and isinstance(gpu_status, dict):
                    gpu_workers = gpu_status
            except Exception:
                gpu_workers = None

        return {
            "ready": ready,
            "corpus_db": {"ok": corpus_ok, "mode": "ro", "corpus_sha256": corpus_sha},
            "sessions_db": {"ok": wal_ok, "journal_mode": wal_mode},
            "cloud_llm": llm_status,
            "corpus_stats": corpus_stats,
            "gpu_workers": gpu_workers,
        }

    return router
