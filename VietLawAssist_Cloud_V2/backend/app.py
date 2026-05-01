"""VietLawAssist Cloud V2 — FastAPI Master Backend (--workers 1 + ThreadPoolExecutor(max_workers=2))."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import json
import time
import uuid
from typing import Any, AsyncIterator, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient, CloudLLMError
from VietLawAssist_Cloud_V2.backend.metrics import TelemetryTracker
from VietLawAssist_Cloud_V2.backend.prompts import (
    build_messages,
    detect_archetype_mode,
    resolve_temperature,
)
from VietLawAssist_Cloud_V2.backend.session_store import SessionStore
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    audit_citations_against_corpus,
    build_symbolic_anchor,
    preprocess_query_report,
    run_criminal_age_verification,
    run_inheritance_verification,
)
from VietLawAssist_Cloud_V2.backend.think_fsm import ThinkStreamFSM
from VietLawAssist_Cloud_V2.contracts.solver_models import (
    ArchetypeMode,
    CriminalAgeInput,
    InheritanceCaseState,
    PatchOperation,
)
from VietLawAssist_Cloud_V2.data.text_norm import escape_fts5_query
from VietLawAssist_Cloud_V2.rag.abstain_gate import format_abstain_response
from VietLawAssist_Cloud_V2.rag.dense_index import BgeM3Encoder, DenseIndex
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore, RetrievedDoc
from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle, RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.reranker import BgeRerankerV2M3


# ---------------------------------------------------------------------------
# Request Schemas (V1 compatible + V2 upgrades)
# ---------------------------------------------------------------------------

class ChatMessageItem(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    query: str
    session_id: Optional[str] = None
    messages: List[ChatMessageItem] = Field(default_factory=list)
    model_type: Optional[str] = "cloud-v2"
    archetype_mode: Optional[str] = "AUTO"
    stream: bool = True


class SearchRequest(BaseModel):
    query: str
    top_k: int = Field(default=5, ge=1, le=50)
    dense_mode: Optional[str] = "auto"


class SwitchModelRequest(BaseModel):
    model_type: str


class WakeModelRequest(BaseModel):
    model_type: Optional[str] = "cloud-v2"


class QueryInspectRequest(BaseModel):
    query: str


class InheritanceVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    query: Optional[str] = ""
    slots_override: Optional[Dict[str, Any]] = None
    case_state: Optional[InheritanceCaseState] = None
    patches: Optional[List[PatchOperation]] = None


class CriminalAgeVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    query: Optional[str] = ""
    structured_input: Optional[CriminalAgeInput] = None


class GuardrailAuditRequest(BaseModel):
    text: str
    query: Optional[str] = ""
    archetype: Optional[str] = ""


class FeedbackRequest(BaseModel):
    session_id: Optional[str] = None
    turn_id: Optional[int] = None
    query: str = Field(..., min_length=1)
    mode: str = Field(default="AUTO")
    rating: int = Field(..., ge=-1, le=1)
    error_category: Optional[str] = None
    correction_note: Optional[str] = None


def _sse_line(payload: Dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _build_abstain_response(bundle: EvidenceBundle) -> str:
    return format_abstain_response(bundle.abstain, bundle.missing_citations)


def _doc_to_provenance_hit(doc: RetrievedDoc, rank: int) -> Dict[str, Any]:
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


def create_app(
    *,
    settings: Optional[CloudV2Settings] = None,
    corpus_store: Optional[CorpusStore] = None,
    session_store: Optional[SessionStore] = None,
    rag_pipeline: Optional[RAGPipelineV2] = None,
    llm_client: Optional[CloudLLMClient] = None,
) -> FastAPI:
    """Application factory for VietLawAssist Cloud V2 (--workers 1)."""
    cfg = settings or CloudV2Settings()
    owns_corpus = corpus_store is None
    owns_sessions = session_store is None

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        executor = ThreadPoolExecutor(max_workers=cfg.thread_pool_workers, thread_name_prefix="vla-v2")
        c_store = corpus_store or CorpusStore(cfg.corpus_db_path)
        s_store = session_store or SessionStore(cfg.sessions_db_path)
        rag = rag_pipeline or _build_default_rag(cfg, c_store)
        llm = llm_client or CloudLLMClient(
            cfg.vllm_base_url,
            cfg.vllm_model,
            api_key=cfg.vllm_api_key,
            timeout=cfg.request_timeout_sec,
        )

        app_instance.state.settings = cfg
        app_instance.state.executor = executor
        app_instance.state.corpus_store = c_store
        app_instance.state.session_store = s_store
        app_instance.state.rag_pipeline = rag
        app_instance.state.llm_client = llm
        app_instance.state.metrics = TelemetryTracker()

        try:
            yield
        finally:
            executor.shutdown(wait=True, cancel_futures=False)
            if owns_corpus:
                c_store.close()
            if owns_sessions:
                s_store.close()

    app = FastAPI(
        title="VietLawAssist Cloud V2 API",
        version="2.0.0",
        description="Hybrid Master V2: FastAPI (--workers 1) + RAG V2 + Neuro-Symbolic V2 + 8-Event SSE V2",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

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

    # -----------------------------------------------------------------------
    # Health Routes (3)
    # -----------------------------------------------------------------------

    @app.get("/health", tags=["Health"])
    async def health_compat() -> Dict[str, Any]:
        store: CorpusStore = app.state.corpus_store
        return {
            "status": "healthy",
            "service": "VietLawAssist Cloud V2",
            "version": "2.0.0",
            "corpus_sha256": store.corpus_sha256,
            "docs": "/docs",
        }

    @app.get("/health/live", tags=["Health"])
    async def health_live() -> Dict[str, Any]:
        return {"status": "alive", "service": "VietLawAssist Cloud V2", "version": "2.0.0"}

    @app.get("/health/ready", tags=["Health"])
    async def health_ready() -> Dict[str, Any]:
        store: CorpusStore = app.state.corpus_store
        s_store: SessionStore = app.state.session_store
        llm: CloudLLMClient = app.state.llm_client

        corpus_ok = True
        corpus_sha = ""
        try:
            corpus_sha = store.corpus_sha256
        except Exception:
            corpus_ok = False

        wal_ok, wal_mode = s_store.check_wal_ready()
        llm_status = await llm.check_ready()
        ready = corpus_ok and wal_ok
        return {
            "ready": ready,
            "corpus_db": {"ok": corpus_ok, "mode": "ro", "corpus_sha256": corpus_sha},
            "sessions_db": {"ok": wal_ok, "journal_mode": wal_mode},
            "cloud_llm": llm_status,
        }

    # -----------------------------------------------------------------------
    # Chat & Session Routes (2)
    # -----------------------------------------------------------------------

    @app.post("/api/v1/chat", tags=["Chat"])
    async def chat_v2(req: ChatRequest, response: Response):
        store: CorpusStore = app.state.corpus_store
        s_store: SessionStore = app.state.session_store
        rag: RAGPipelineV2 = app.state.rag_pipeline
        llm: CloudLLMClient = app.state.llm_client
        tracker: TelemetryTracker = app.state.metrics

        session_id = (req.session_id or "").strip() or f"sess_{uuid.uuid4().hex[:12]}"
        resolved_mode = detect_archetype_mode(req.query, req.archetype_mode)
        temperature = resolve_temperature(resolved_mode)

        prep_report = preprocess_query_report(req.query)
        bundle: EvidenceBundle = await _run_blocking(rag.retrieve, req.query, mode=resolved_mode)
        anchor = None if bundle.abstain.should_abstain else build_symbolic_anchor(resolved_mode, req.query)

        statutory_hits = [
            _doc_to_provenance_hit(d, idx)
            for idx, d in enumerate(bundle.evidence, start=1)
            if d.doc_type == "article"
        ]
        textbook_hits = [
            _doc_to_provenance_hit(d, idx)
            for idx, d in enumerate(bundle.evidence, start=1)
            if d.doc_type == "textbook"
        ]
        provenance_payload = {
            "session_id": session_id,
            "mode": resolved_mode.value,
            "temperature": temperature,
            "corpus_sha256": bundle.corpus_sha256,
            "abstain": bundle.abstain.model_dump(mode="json"),
            "missing_citations": bundle.missing_citations,
            "preprocessing": prep_report,
            "statutory_hits": statutory_hits,
            "textbook_hits": textbook_hits,
            "retrieval_telemetry": bundle.telemetry,
        }

        history = [{"role": m.role, "content": m.content} for m in req.messages]
        llm_messages = build_messages(
            query=req.query,
            mode=resolved_mode,
            evidence_bundle=bundle,
            symbolic_anchor=anchor,
            history=history,
        )

        s_store.append_turn(session_id, "user", req.query, mode=resolved_mode.value)

        if not req.stream:
            t0 = time.perf_counter()
            if bundle.abstain.should_abstain:
                refusal_text = _build_abstain_response(bundle)
                total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                tel = {
                    "raw_llm_used": False,
                    "abstain_short_circuited": True,
                    "ttft_ms": 0.0,
                    "total_ms": total_ms,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "eval_tps": 0.0,
                    "temperature": temperature,
                    "mode": resolved_mode.value,
                }
                tracker.record_chat(raw_llm_used=False, ttft_ms=None, abstained=True)
                turn_id = s_store.append_turn(
                    session_id,
                    "assistant",
                    refusal_text,
                    mode=resolved_mode.value,
                    provenance=provenance_payload,
                    telemetry=tel,
                )
                return {
                    "session_id": session_id,
                    "turn_id": turn_id,
                    "mode": resolved_mode.value,
                    "provenance": provenance_payload,
                    "symbolic_anchor": None,
                    "think": "",
                    "answer": refusal_text,
                    "telemetry": tel,
                }

            raw_parts: List[str] = []
            prompt_tokens = 0
            completion_tokens = 0
            raw_llm_used = True
            try:
                async for item in llm.stream_chat(messages=llm_messages, temperature=temperature):
                    if item["type"] == "delta":
                        raw_parts.append(item["content"])
                    elif item["type"] == "usage":
                        prompt_tokens = item["prompt_tokens"]
                        completion_tokens = item["completion_tokens"]
            except CloudLLMError as exc:
                raw_llm_used = False
                if anchor is None:
                    raise HTTPException(status_code=503, detail=exc.message) from exc
                raw_parts.append(f"**Kết luận tất định:** {anchor['verdict']}")

            full_text = "".join(raw_parts)
            fsm = ThinkStreamFSM()
            think_parts: List[str] = []
            answer_parts: List[str] = []
            for ch, text in fsm.feed(full_text) + fsm.flush():
                (think_parts if ch == "think" else answer_parts).append(text)
            total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            tel = {
                "raw_llm_used": raw_llm_used,
                "abstain_short_circuited": False,
                "ttft_ms": total_ms,
                "total_ms": total_ms,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "eval_tps": round(completion_tokens / max(total_ms / 1000.0, 0.001), 2),
                "temperature": temperature,
                "mode": resolved_mode.value,
            }
            tracker.record_chat(raw_llm_used=raw_llm_used, ttft_ms=total_ms, abstained=bundle.abstain.should_abstain)
            turn_id = s_store.append_turn(
                session_id,
                "assistant",
                "".join(answer_parts),
                mode=resolved_mode.value,
                provenance=provenance_payload,
                telemetry=tel,
            )
            return {
                "session_id": session_id,
                "turn_id": turn_id,
                "mode": resolved_mode.value,
                "provenance": provenance_payload,
                "symbolic_anchor": anchor,
                "think": "".join(think_parts),
                "answer": "".join(answer_parts),
                "telemetry": tel,
            }

        async def event_stream() -> AsyncIterator[str]:
            t_start = time.perf_counter()
            ttft_ms: Optional[float] = None
            fsm = ThinkStreamFSM()
            think_acc: List[str] = []
            answer_acc: List[str] = []
            prompt_tokens = 0
            completion_tokens = 0
            raw_llm_used = False
            abstain_short_circuited = False

            # 1. Provenance
            yield _sse_line({"type": "provenance", "data": provenance_payload})

            if bundle.abstain.should_abstain:
                abstain_short_circuited = True
                refusal_text = _build_abstain_response(bundle)
                answer_acc.append(refusal_text)
                ttft_ms = 0.0
                yield _sse_line({"type": "answer", "content": refusal_text})
            else:
                # 2. Optimistic Symbolic Anchor BEFORE first LLM token
                if anchor is not None:
                    yield _sse_line({"type": "symbolic_anchor", **anchor})

                # 3. Stream Cloud LLM through ThinkStreamFSM
                try:
                    async for item in llm.stream_chat(messages=llm_messages, temperature=temperature):
                        if item["type"] == "usage":
                            prompt_tokens = item["prompt_tokens"]
                            completion_tokens = item["completion_tokens"]
                            continue
                        delta = item.get("content", "")
                        if not delta:
                            continue
                        raw_llm_used = True
                        if ttft_ms is None:
                            ttft_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
                        for ch, seg in fsm.feed(delta):
                            if ch == "think":
                                think_acc.append(seg)
                                yield _sse_line({"type": "think", "content": seg})
                            else:
                                answer_acc.append(seg)
                                yield _sse_line({"type": "answer", "content": seg})

                    for ch, seg in fsm.flush():
                        if ch == "think":
                            think_acc.append(seg)
                            yield _sse_line({"type": "think", "content": seg})
                        else:
                            answer_acc.append(seg)
                            yield _sse_line({"type": "answer", "content": seg})

                except CloudLLMError as exc:
                    yield _sse_line(
                        {
                            "type": "error",
                            "code": exc.code,
                            "message": exc.message,
                            "retryable": exc.retryable,
                        }
                    )
                    if anchor is not None and not answer_acc:
                        fallback = f"**Kết luận tất định (Symbolic Anchor):** {anchor['verdict']}"
                        answer_acc.append(fallback)
                        yield _sse_line({"type": "answer", "content": fallback})

            total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
            gen_sec = max((total_ms - (ttft_ms or 0.0)) / 1000.0, 0.001)
            tel_payload = {
                "raw_llm_used": raw_llm_used,
                "abstain_short_circuited": abstain_short_circuited,
                "ttft_ms": ttft_ms if ttft_ms is not None else total_ms,
                "total_ms": total_ms,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "eval_tps": round(completion_tokens / gen_sec, 2) if completion_tokens else 0.0,
                "temperature": temperature,
                "mode": resolved_mode.value,
            }
            tracker.record_chat(
                raw_llm_used=raw_llm_used,
                ttft_ms=None if abstain_short_circuited else ttft_ms,
                abstained=bundle.abstain.should_abstain,
            )
            turn_id = s_store.append_turn(
                session_id,
                "assistant",
                "".join(answer_acc),
                mode=resolved_mode.value,
                provenance=provenance_payload,
                telemetry=tel_payload,
            )
            tel_payload["turn_id"] = turn_id
            yield _sse_line({"type": "telemetry", "data": tel_payload})
            yield "data: [DONE]\n\n"

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.delete("/api/v1/chat/session/{session_id}", tags=["Chat"])
    async def delete_chat_session(session_id: str) -> Dict[str, Any]:
        s_store: SessionStore = app.state.session_store
        deleted = s_store.delete_session(session_id)
        return {"deleted": deleted, "session_id": session_id}

    # -----------------------------------------------------------------------
    # Model & Telemetry Routes (5)
    # -----------------------------------------------------------------------

    @app.get("/api/v1/model/status", tags=["Model"])
    async def get_model_status() -> Dict[str, Any]:
        store: CorpusStore = app.state.corpus_store
        llm: CloudLLMClient = app.state.llm_client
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

    @app.post("/api/v1/model/switch", tags=["Model"])
    async def switch_model_compat(req: SwitchModelRequest) -> Dict[str, Any]:
        return {
            "active_model": cfg.vllm_model,
            "requested": req.model_type,
            "compat_shim": True,
            "message": "Cloud V2 sử dụng mô hình hợp nhất trên vLLM / llama-server; cấu hình qua biến môi trường VLLM_MODEL.",
        }

    @app.post("/api/v1/model/wake", tags=["Model"])
    async def wake_model_compat(req: WakeModelRequest) -> Dict[str, Any]:
        llm: CloudLLMClient = app.state.llm_client
        ready_info = await llm.check_ready()
        return {
            "success": ready_info["ready"],
            "endpoint": cfg.vllm_base_url,
            "active_model": cfg.vllm_model,
            "message": ready_info["detail"],
        }

    @app.post("/api/v1/model/stop", tags=["Model"])
    async def stop_model_compat() -> Dict[str, Any]:
        return {
            "stopped": False,
            "compat_shim": True,
            "message": "Cloud V2 là API stateless; dừng GPU Pod trực tiếp qua RunPod / Kaggle Runbook.",
        }

    @app.get("/api/v1/telemetry", tags=["Telemetry"])
    async def get_telemetry() -> Dict[str, Any]:
        store: CorpusStore = app.state.corpus_store
        s_store: SessionStore = app.state.session_store
        llm: CloudLLMClient = app.state.llm_client
        tracker: TelemetryTracker = app.state.metrics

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

    # -----------------------------------------------------------------------
    # Search Routes (2: GET + POST /api/v1/search)
    # -----------------------------------------------------------------------

    def _format_search_response(bundle: EvidenceBundle) -> Dict[str, Any]:
        return {
            "query": bundle.query,
            "mode": bundle.mode.value,
            "corpus_sha256": bundle.corpus_sha256,
            "abstain": bundle.abstain.model_dump(mode="json"),
            "missing_citations": bundle.missing_citations,
            "latency_ms": bundle.telemetry.get("latency_ms", {}).get("total", 0.0),
            "sparse_engine": "SQLite FTS5 (unicode61 remove_diacritics 0)",
            "dense_engine": "BAAI/bge-m3" if not bundle.telemetry.get("dense_degraded") else "FTS5-Only (Neural Off)",
            "results": [_doc_to_provenance_hit(d, i) for i, d in enumerate(bundle.evidence, start=1)],
        }

    @app.post("/api/v1/search", tags=["Search"])
    async def search_post(req: SearchRequest) -> Dict[str, Any]:
        rag: RAGPipelineV2 = app.state.rag_pipeline
        tracker: TelemetryTracker = app.state.metrics
        tracker.record_search()
        bundle = await _run_blocking(rag.retrieve, req.query, top_k=req.top_k)
        return _format_search_response(bundle)

    @app.get("/api/v1/search", tags=["Search"])
    async def search_get(
        q: str = Query(..., min_length=1),
        top_k: int = Query(5, ge=1, le=50),
        dense_mode: str = Query("auto"),
    ) -> Dict[str, Any]:
        rag: RAGPipelineV2 = app.state.rag_pipeline
        tracker: TelemetryTracker = app.state.metrics
        tracker.record_search()
        bundle = await _run_blocking(rag.retrieve, q, top_k=top_k)
        return _format_search_response(bundle)

    # -----------------------------------------------------------------------
    # Corpus Routes (4)
    # -----------------------------------------------------------------------

    @app.get("/api/v1/corpus/codes", tags=["Corpus"])
    async def corpus_codes() -> Dict[str, Any]:
        store: CorpusStore = app.state.corpus_store
        rows = store._conn.execute(
            """
            SELECT law_code,
                   MAX(law_name) AS law_name,
                   COUNT(*) AS article_count,
                   MIN(article_number) AS min_article,
                   MAX(article_number) AS max_article
            FROM articles
            GROUP BY law_code
            ORDER BY article_count DESC, law_code ASC
            """
        ).fetchall()
        codes = [dict(r) for r in rows]
        return {
            "total_codes": len(codes),
            "total_articles": sum(int(r["article_count"]) for r in codes),
            "corpus_sha256": store.corpus_sha256,
            "codes": codes,
        }

    @app.get("/api/v1/corpus/articles", tags=["Corpus"])
    async def corpus_articles(
        law_code: Optional[str] = Query(None),
        q: Optional[str] = Query(None),
        limit: int = Query(40, ge=1, le=250),
        offset: int = Query(0, ge=0),
    ) -> Dict[str, Any]:
        store: CorpusStore = app.state.corpus_store
        conditions: List[str] = []
        params: List[Any] = []
        if law_code and law_code.strip():
            conditions.append("law_code = ?")
            params.append(law_code.strip().upper())
        if q and q.strip():
            qc = q.strip()
            if qc.isdigit():
                conditions.append("(article_number = ? OR title LIKE ? OR content LIKE ?)")
                params.extend([int(qc), f"%{qc}%", f"%{qc}%"])
            else:
                pat = f"%{qc}%"
                conditions.append("(title LIKE ? OR content LIKE ? OR id LIKE ? OR law_name LIKE ?)")
                params.extend([pat, pat, pat, pat])
        where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        total = int(store._conn.execute(f"SELECT COUNT(*) FROM articles {where_sql}", params).fetchone()[0])
        rows = store._conn.execute(
            f"""
            SELECT id, id AS article_id, law_code, law_name, article_number,
                   title, content, chapter, is_active, effective_date, source_doc
            FROM articles
            {where_sql}
            ORDER BY law_code ASC, article_number ASC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        ).fetchall()
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "items": [dict(r) for r in rows],
        }

    @app.get("/api/v1/corpus/articles/{article_id}", tags=["Corpus"])
    async def corpus_article_by_id(article_id: str) -> Dict[str, Any]:
        store: CorpusStore = app.state.corpus_store
        row = store._conn.execute(
            """
            SELECT id, id AS article_id, law_code, law_name, article_number,
                   title, content, chapter, is_active, effective_date, source_doc
            FROM articles WHERE id = ?
            """,
            (article_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail=f"Article not found: {article_id}")
        return dict(row)

    @app.get("/api/v1/corpus/lookup", tags=["Corpus"])
    async def corpus_lookup(
        article_number: int = Query(..., ge=1, le=2500),
        law_code: Optional[str] = Query(None),
        context: Optional[str] = Query(None),
    ) -> Dict[str, Any]:
        store: CorpusStore = app.state.corpus_store
        lc = law_code.strip().upper() if law_code and law_code.strip() else None
        hits = store.exact_article_lookup(lc, article_number, include_inactive=True)
        if not hits and lc is not None:
            hits = store.exact_article_lookup(None, article_number, include_inactive=True)
        if not hits:
            raise HTTPException(status_code=404, detail=f"Điều {article_number} không tồn tại trong kho dữ liệu.")
        top = hits[0]
        return {
            "article_id": top.doc_id,
            "law_code": top.law_code,
            "law_name": top.law_name,
            "article_number": top.article_number,
            "title": top.title,
            "content": top.content,
            "chapter": top.chapter,
            "effective_date": top.effective_date,
            "is_active": top.is_active,
            "deprecation_warning": top.deprecation_warning,
        }

    # -----------------------------------------------------------------------
    # Curriculum Routes (2)
    # -----------------------------------------------------------------------

    @app.get("/api/v1/curriculum/chapters", tags=["Curriculum"])
    async def curriculum_chapters() -> Dict[str, Any]:
        store: CorpusStore = app.state.corpus_store
        rows = store._conn.execute(
            """
            SELECT chunk_id, chapter_number, chapter_title, section_title, content, keywords
            FROM textbook_chunks
            ORDER BY chapter_number ASC, chunk_id ASC
            """
        ).fetchall()
        chapters_map: Dict[int, Dict[str, Any]] = {}
        total_barem = 0
        for r in rows:
            ch_num = int(r["chapter_number"])
            if ch_num not in chapters_map:
                chapters_map[ch_num] = {
                    "chapter_number": ch_num,
                    "chapter_title": r["chapter_title"],
                    "barem_sections": [],
                    "theory_units": [],
                }
            unit = {
                "chunk_id": r["chunk_id"],
                "section_title": r["section_title"],
                "content": r["content"],
                "keywords": r["keywords"] or "",
            }
            if "barem" in str(r["chunk_id"]).lower() or "barem" in str(r["section_title"]).lower():
                chapters_map[ch_num]["barem_sections"].append(unit)
                total_barem += 1
            else:
                chapters_map[ch_num]["theory_units"].append(unit)

        return {
            "total_chapters": len(chapters_map),
            "total_barem_sections": total_barem,
            "chapters": list(chapters_map.values()),
        }

    @app.get("/api/v1/curriculum/search", tags=["Curriculum"])
    async def curriculum_search(
        q: str = Query(..., min_length=1),
        top_k: int = Query(5, ge=1, le=30),
    ) -> Dict[str, Any]:
        store: CorpusStore = app.state.corpus_store
        escaped = escape_fts5_query(q)
        docs = store.search_fts_textbook(q, top_k=top_k) if escaped else []
        return {
            "query": q,
            "total": len(docs),
            "results": [
                {
                    "chunk_id": d.doc_id,
                    "chapter_number": d.chapter_number,
                    "chapter_title": d.chapter,
                    "section_title": d.title,
                    "content": d.content,
                    "keywords": d.keywords,
                    "fts_score": round(d.fts_score, 4),
                }
                for d in docs
            ],
        }

    # -----------------------------------------------------------------------
    # Symbolic Verifiers Routes (4)
    # -----------------------------------------------------------------------

    @app.post("/api/v1/verify/preprocess", tags=["Verifiers"])
    async def verify_preprocess(req: QueryInspectRequest) -> Dict[str, Any]:
        return preprocess_query_report(req.query)

    @app.post("/api/v1/verify/inheritance", tags=["Verifiers"])
    async def verify_inheritance(req: InheritanceVerifyRequest) -> Dict[str, Any]:
        try:
            return run_inheritance_verification(
                query=req.query,
                slots_override=req.slots_override,
                case_state=req.case_state,
                patches=req.patches,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/verify/criminal-age", tags=["Verifiers"])
    async def verify_criminal_age(req: CriminalAgeVerifyRequest) -> Dict[str, Any]:
        try:
            return run_criminal_age_verification(
                query=req.query,
                structured_input=req.structured_input,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/verify/guardrail", tags=["Verifiers"])
    async def verify_guardrail(req: GuardrailAuditRequest) -> Dict[str, Any]:
        store: CorpusStore = app.state.corpus_store
        return audit_citations_against_corpus(req.text, store)

    # -----------------------------------------------------------------------
    # Feedback Flywheel Route (1)
    # -----------------------------------------------------------------------

    @app.post("/api/v1/feedback", tags=["Feedback"])
    async def submit_feedback(req: FeedbackRequest) -> Dict[str, Any]:
        if req.rating not in (-1, 1):
            raise HTTPException(status_code=422, detail="rating must be -1 or 1")
        s_store: SessionStore = app.state.session_store
        fb_id = s_store.insert_feedback(
            session_id=req.session_id,
            turn_id=req.turn_id,
            query=req.query,
            mode=req.mode,
            rating=req.rating,
            error_category=req.error_category,
            correction_note=req.correction_note,
        )
        return {"status": "recorded", "feedback_id": fb_id}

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
