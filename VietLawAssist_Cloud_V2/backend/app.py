"""VietLawAssist Cloud V2 — FastAPI Master Backend (--workers 1 + ThreadPoolExecutor(max_workers=2))."""

from __future__ import annotations

import asyncio
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import hashlib
import json
from typing import Any, Dict, List, Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import ASGIApp, Receive, Scope, Send

from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient
from VietLawAssist_Cloud_V2.backend.metrics import TelemetryTracker
from VietLawAssist_Cloud_V2.backend.routers import (
    build_chat_router,
    build_corpus_router,
    build_curriculum_router,
    build_health_router,
    build_model_router,
    build_verifiers_router,
)
from VietLawAssist_Cloud_V2.backend.schemas import (
    ChatMessageItem,
    ChatRequest,
    CompareRequest,
    CriminalAgeVerifyRequest,
    FeedbackRequest,
    GuardrailAuditRequest,
    InheritanceVerifyRequest,
    QueryInspectRequest,
    SearchRequest,
    SwitchModelRequest,
    WakeModelRequest,
    WhatIfRequest,
)
from VietLawAssist_Cloud_V2.backend.security import (
    SecurityHeadersMiddleware,
    can_read_session_status as _can_read_status,
)
from VietLawAssist_Cloud_V2.backend.session_store import SessionStore
from VietLawAssist_Cloud_V2.backend.source_provenance import legal_fields
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainReason, format_abstain_response
from VietLawAssist_Cloud_V2.rag.dense_index import BgeM3Encoder, DenseIndex
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore, RetrievedDoc
from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle, RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.reranker import BgeRerankerV2M3

SSE_KEEPALIVE_SECONDS = 10.0

__all__ = [
    "ChatMessageItem",
    "ChatRequest",
    "CompareRequest",
    "CriminalAgeVerifyRequest",
    "FeedbackRequest",
    "GuardrailAuditRequest",
    "InheritanceVerifyRequest",
    "QueryInspectRequest",
    "SearchRequest",
    "SwitchModelRequest",
    "WakeModelRequest",
    "WhatIfRequest",
    "_build_abstain_response",
    "_can_read_status",
    "_doc_to_provenance_hit",
    "_sse_line",
    "app",
    "create_app",
]


def _sse_line(payload: Dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _build_abstain_response(bundle: EvidenceBundle) -> str:
    return format_abstain_response(bundle.abstain, bundle.missing_citations)


def _doc_to_provenance_hit(doc: RetrievedDoc, rank: int, as_of=None) -> Dict[str, Any]:
    return {
        "rank": rank,
        "doc_id": doc.doc_id,
        "doc_type": doc.doc_type,
        "article_id": doc.doc_id,
        "law_code": doc.law_code,
        "law_name": doc.law_name,
        "article_number": doc.article_number,
        "chapter": doc.chapter,
        "chapter_number": doc.chapter_number,
        "title": doc.title,
        "content": doc.content,
        "exact_match": doc.exact_match,
        "fts_score": round(doc.fts_score, 4),
        "dense_score": round(doc.dense_score, 4),
        "rrf_score": round(doc.rrf_score, 6),
        "rerank_score": round(doc.rerank_score, 4),
        "deprecation_warning": doc.deprecation_warning,
        **(legal_fields(doc, as_of) if as_of is not None and doc.doc_type == "article" else {}),
    }


def _build_default_rag(settings: CloudV2Settings, store: CorpusStore) -> RAGPipelineV2:
    dense_index = None
    encoder = None
    reranker = None
    if settings.load_neural_models:
        emb_file = settings.dense_index_dir / "embeddings_bge_m3.npy"
        if emb_file.exists():
            dense_index = DenseIndex.load(settings.dense_index_dir, store.corpus_sha256)
            encoder = BgeM3Encoder()
        reranker = BgeRerankerV2M3()
    return RAGPipelineV2(store, dense_index=dense_index, encoder=encoder, reranker=reranker)


_COURSE_REVISIONS = {
    "TH_CH01_SEC05_STATE_FORMS": (1, "8072ed37f5ac86ca4837a9846d06e7da5176967fc80eeccfb99e8ea504bf3fdc"),
    "TH_CH03_SEC04_LAW_SOURCES": (3, "ce95170d88aee80e33d190d744999648c31ffd63c5146473f95979c0e659bb60"),
}


def _course_reference(store: CorpusStore, doc_id: str) -> RetrievedDoc | None:
    """Verify the revision used to write a course rule, independently of search rank."""
    if doc_id not in _COURSE_REVISIONS:
        return None
    chapter, digest = _COURSE_REVISIONS[doc_id]
    doc = store.get_doc_by_id(doc_id, doc_type="textbook")
    if (
        doc is None
        or doc.doc_id != doc_id
        or not doc.is_active
        or doc.doc_type != "textbook"
        or doc.chapter_number != chapter
    ):
        return None
    content = " ".join(doc.content.split()).encode()
    return doc if hashlib.sha256(content).hexdigest() == digest else None


def _concept_bundle(
    bundle: EvidenceBundle,
    note: str,
    references: List[RetrievedDoc],
    budget: int,
) -> EvidenceBundle:
    """Budget concept outlines together with actual extracts, preserving cited provisions."""
    weak = bundle.abstain.reason in {
        AbstainReason.ABSTAIN_EMPTY_RESULTS,
        AbstainReason.ABSTAIN_LOW_CONFIDENCE,
    }
    if bundle.abstain.should_abstain and (not weak or not references):
        return bundle
    outline = (
        "\n\n[ĐỐI CHIẾU KHÁI NIỆM]\n"
        + note
        + "\nÁp dụng vào từng dữ kiện và trả lời đủ các ý trong đề. "
        "Khi so sánh, nêu điểm chung rồi đặt hai bên trên cùng tiêu chí, chỉ rõ căn cứ từng bên. "
        "Khi giải thích, chỉ rõ điều kiện, ngoại lệ và minh họa. "
        "Không biến ví dụ giả định thành sự kiện của đề."
    )
    keep: List[RetrievedDoc] = []
    seen = set()
    primary = list(bundle.evidence) if bundle.abstain.has_exact_hit else []
    for doc in [*primary, *references[:2], *bundle.evidence, *references[2:]]:
        if doc.doc_id in seen:
            continue
        if len(RAGPipelineV2._format_context([*keep, doc])) + len(outline) > budget:
            if doc in primary or doc in references[:2]:
                return bundle
            continue
        keep.append(doc)
        seen.add(doc.doc_id)
    if not keep:
        return bundle
    context = RAGPipelineV2._format_context(keep) + outline
    decision = bundle.abstain
    if weak:
        decision = decision.model_copy(
            update={
                "reason": AbstainReason.PASS_EVIDENCE,
                "should_abstain": False,
                "message_vi": "Đã đối chiếu nguồn của khái niệm trong kho luật.",
            }
        )
    return bundle.model_copy(
        update={
            "formatted_context": context,
            "abstain": decision,
            "evidence": keep,
            "telemetry": {
                **bundle.telemetry,
                "original_gate": bundle.abstain.reason.value,
                "concept_context_chars": len(context),
                "prompt_document_ids": [d.doc_id for d in keep],
                "concept_article_ids": [d.doc_id for d in references],
            },
        }
    )


class _TrackChat:
    """One worker. Stay active through the last SSE send and clean up on disconnect."""

    def __init__(self, app: ASGIApp, active: Counter[str]):
        self.app = app
        self.active = active

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        finally:
            session_id = scope.pop("vietlaw.chat_session", None)
            if session_id is not None:
                self.active[session_id] -= 1
                if not self.active[session_id]:
                    del self.active[session_id]


def create_app(
    *,
    settings: Optional[CloudV2Settings] = None,
    corpus_store: Optional[CorpusStore] = None,
    session_store: Optional[SessionStore] = None,
    rag_pipeline: Optional[RAGPipelineV2] = None,
    llm_client: Optional[CloudLLMClient] = None,
    model_backends: Optional[Dict[str, Dict[str, Any]]] = None,
    textbook298=None,
) -> FastAPI:
    """Application factory for VietLawAssist Cloud V2 (--workers 1)."""
    cfg = settings or CloudV2Settings()
    if cfg.v3_enabled:
        from . import v3_chat
        from .evidence_packing import load_qwen_tokenizer
        from .request_replay import ChatRequestReplay
        from ..rag.unified import UnifiedRetriever

        cfg = cfg.model_copy(
            update={
                "strict_study_scope": True,
                "model_first": True,
                "corpus_db_path": cfg.v3_legal_db or cfg.corpus_db_path,
            }
        )

    academic = textbook298 is not None and textbook298.mode in {"offline", "private_modal"}
    if academic and textbook298.mode == "private_modal":
        from ..deploy.research_client import SealedCampus
        if type(llm_client) is not SealedCampus or not cfg.strict_study_scope or not cfg.model_first:
            raise ValueError("A private study requires the authenticated research client")

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        owns_corpus = corpus_store is None
        owns_sessions = session_store is None
        c_store = corpus_store or CorpusStore(cfg.corpus_db_path)
        s_store = session_store or SessionStore(cfg.sessions_db_path)
        rag = rag_pipeline or _build_default_rag(cfg, c_store)
        llm = llm_client or CloudLLMClient(
            base_url=cfg.vllm_base_url,
            model=cfg.vllm_model,
            api_key=cfg.vllm_api_key,
            timeout=cfg.request_timeout_sec,
            ready_timeout=cfg.ready_timeout_sec,
            wake_timeout=cfg.wake_timeout_sec,
        )
        executor = ThreadPoolExecutor(max_workers=cfg.thread_pool_workers)
        app_instance.state.unified_rag = app_instance.state.tokenizer = app_instance.state.chat_replay = None
        try:
            app_instance.state.settings = cfg
            app_instance.state.allowed_origins = list(cfg.allowed_origins)
            app_instance.state.corpus_store = c_store
            app_instance.state.session_store = s_store
            app_instance.state.rag_pipeline = rag
            app_instance.state.llm_client = llm
            app_instance.state.model_backends = dict(model_backends or {})
            app_instance.state.executor = executor
            app_instance.state.metrics = TelemetryTracker()
            if cfg.v3_enabled:
                academic_index = editions = None
                if cfg.v3_academic_db:
                    try:
                        from research.v3.unified.academic import AcademicIndex
                    except ModuleNotFoundError as exc:
                        raise RuntimeError(
                            "VIETLAW_V3_ENABLED=1 requires archived research.v3 modules (see tag v1-legacy-archive)."
                        ) from exc
                    academic_index = AcademicIndex(cfg.v3_academic_db, expected_sha256=cfg.v3_academic_sha256)
                if cfg.v3_legal_db:
                    try:
                        from research.v3.unified.legal_corpus import LegalCorpus
                    except ModuleNotFoundError as exc:
                        raise RuntimeError(
                            "VIETLAW_V3_ENABLED=1 requires archived research.v3 modules (see tag v1-legacy-archive)."
                        ) from exc
                    editions = LegalCorpus(cfg.v3_legal_db, expected_sha256=cfg.v3_legal_sha256)
                asset_times = tuple(
                    asset.stat().st_mtime_ns if asset.exists() else None
                    for asset in (
                        cfg.v3_tokenizer_path / "tokenizer.json",
                        cfg.v3_tokenizer_path / "tokenizer_config.json",
                    )
                )
                app_instance.state.tokenizer = v3_chat.shared_tokenizer(
                    load_qwen_tokenizer,
                    cfg.v3_tokenizer_path,
                    asset_times,
                )
                app_instance.state.unified_rag = UnifiedRetriever(rag, academic=academic_index, legal=editions)
                app_instance.state.chat_replay = ChatRequestReplay(s_store.db_path)

            yield
        finally:
            if app_instance.state.chat_replay is not None:
                await app_instance.state.chat_replay.close()
            executor.shutdown(wait=True, cancel_futures=False)
            if owns_corpus and c_store is not None:
                c_store.close()
            if owns_sessions and s_store is not None:
                s_store.close()

    app = FastAPI(
        title="VietLawAssist Cloud V2 API",
        version="2.0.0",
        description="Hybrid Master V2: FastAPI (--workers 1) + RAG V2 + Neuro-Symbolic V2 + 8-Event SSE V2",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )
    app.state.allowed_origins = list(cfg.allowed_origins)

    active_chats: Counter[str] = Counter()
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(_TrackChat, active=active_chats)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset"],
    )

    async def _run_blocking(fn, *args, **kwargs):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(app.state.executor, lambda: fn(*args, **kwargs))

    app.include_router(build_health_router(cfg))
    chat_router, answer_fn = build_chat_router(
        fastapi_app=app,
        cfg=cfg,
        active_chats=active_chats,
        run_blocking=_run_blocking,
        sse_line=_sse_line,
        build_abstain_response=_build_abstain_response,
        doc_to_provenance_hit=_doc_to_provenance_hit,
        course_reference=_course_reference,
        concept_bundle=_concept_bundle,
        textbook298=textbook298,
    )
    app.include_router(chat_router)
    app.include_router(build_model_router(cfg))
    app.include_router(build_corpus_router(cfg, _run_blocking, _doc_to_provenance_hit))
    app.include_router(build_curriculum_router(textbook298, _run_blocking))
    app.include_router(build_verifiers_router(cfg, answer_fn))

    # -----------------------------------------------------------------------
    # Frontend SPA Static Serving
    # -----------------------------------------------------------------------

    dist_dir = cfg.frontend_dist_dir
    if (dist_dir / "assets").exists():
        app.mount("/assets", StaticFiles(directory=str(dist_dir / "assets")), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        if (
            full_path.startswith("api/")
            or full_path.startswith("health")
            or full_path.startswith("docs")
            or full_path.startswith("redoc")
            or full_path.startswith("openapi.json")
        ):
            return JSONResponse(status_code=404, content={"detail": "Not Found"})
        if dist_dir.exists():
            dist_root = dist_dir.resolve()
            candidate = (dist_root / full_path).resolve()
            if full_path and candidate.is_file() and candidate.is_relative_to(dist_root):
                return FileResponse(str(candidate))
            index_file = dist_root / "index.html"
            if index_file.exists():
                return FileResponse(str(index_file))
        return JSONResponse(status_code=404, content={"detail": "Frontend build index.html not found"})

    return app


app = create_app()
