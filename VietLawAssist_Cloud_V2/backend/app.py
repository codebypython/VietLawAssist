"""VietLawAssist Cloud V2 — FastAPI Master Backend (--workers 1 + ThreadPoolExecutor(max_workers=2))."""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import date
import hashlib
import hmac
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import json
import time
import uuid
from typing import Any, AsyncIterator, Dict, List, Literal, Optional, Tuple

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import ASGIApp, Receive, Scope, Send
from pydantic import BaseModel, ConfigDict, Field

from VietLawAssist_Cloud_V2.backend.fault_review import fault_teaching_issue
from VietLawAssist_Cloud_V2.backend.requested_clause import requested_clause_issue
from VietLawAssist_Cloud_V2.backend.composition import (
    REPAIR_GUIDANCE, failure_reason, reference_bundle, source_review, writer_anchor, writer_guidance,
)
from VietLawAssist_Cloud_V2.backend.academic_attribution import academic_attribution_issue
from VietLawAssist_Cloud_V2.backend import academic_scope
from VietLawAssist_Cloud_V2.backend.quotation_check import quotation_issue, source_context_issue
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.inheritance_continuation import (
    FollowUpPlan,
    clarify_representation_timing,
    continuation_sources,
    normalize_explicit_assets,
    pending_marker,
    plan_follow_up,
)
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient, CloudLLMError
from VietLawAssist_Cloud_V2.backend.qppl_roles import role_scope_only
from VietLawAssist_Cloud_V2.backend.qppl_classroom import classroom_clause
from VietLawAssist_Cloud_V2.backend.qppl_rules import (
    VALIDITY_REPAIR_GUIDANCE,
    civil_grounding_issue,
    civil_structure_scope,
    inspect_qppl,
    matches_exact_qppl_answer,
    requests_clause_structure_only,
    requests_qppl_application,
    reward_grounding_issue,
    states_validity_conditions_as_prohibition,
)
from VietLawAssist_Cloud_V2.backend.metrics import TelemetryTracker
from VietLawAssist_Cloud_V2.backend.prompts import (
    build_messages,
    detect_archetype_mode,
    encode_prompt_data,
    resolve_temperature,
)
from VietLawAssist_Cloud_V2.backend.session_store import SessionStore, SessionTurnConflict
from VietLawAssist_Cloud_V2.backend.qhpl_analysis import inspect_qhpl, qhpl_draft_issue
from VietLawAssist_Cloud_V2.backend.qhpl_gift import GIFT_LAWS, gift_fallback
from VietLawAssist_Cloud_V2.backend.tf_civil_basics import indexed_sources_match
from VietLawAssist_Cloud_V2.backend.tf_doctrine import course_proposition
from VietLawAssist_Cloud_V2.backend.tf_verifier import (
    sublease_citation_error, sublease_decision, sublease_draft_issue, sublease_loan_issue,
)
from VietLawAssist_Cloud_V2.backend.labor_propositions import disciplinary_example_issue, labor_answer
from VietLawAssist_Cloud_V2.backend.public_propositions import (
    classify as public_proposition,
    constitutional_powers,
    explain as public_explanation,
)
from VietLawAssist_Cloud_V2.backend.vppl_analysis import inspect_vppl, single_tort_task, vppl_draft_conflict
from VietLawAssist_Cloud_V2.backend.vppl_liability import liability_issue, property_timeline_guidance
from VietLawAssist_Cloud_V2.backend.traffic_signals import elements_lesson, signal_fallback, signal_guidance
from VietLawAssist_Cloud_V2.backend.civil_applications import (
    civil_application_articles,
    inspect_civil_application,
)
from VietLawAssist_Cloud_V2.backend.collateral import (
    delivery_comparison, delivery_conflict, delivery_example, delivery_sources_match,
)
from VietLawAssist_Cloud_V2.backend.study_concepts import (
    answer_study_concept,
    civil_comparison,
    civil_definition,
    verified_civil_source,
    grounded_theory_answer,
    study_concept_context,
    study_concept_sources,
    theory_application_source,
)
from VietLawAssist_Cloud_V2.backend.source_provenance import (
    build_quick_summary, claim_links, legal_fields, review_warnings,
)
from VietLawAssist_Cloud_V2.backend.study_scope import (
    LOCAL_REPLIES, STRICT_REFUSAL, STRICT_SCOPE_KINDS, StudyScope, LocalReply,
    classify_scope, classify_strict_scope, contains_message_control, linked_seed, model_identity,
)
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    SymbolicReply,
    audit_citations_against_corpus,
    preprocess_query_report,
    resolve_symbolic_reply,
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
from VietLawAssist_Cloud_V2.data.text_norm import escape_fts5_query, parse_clause_number
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainDecision, AbstainReason, format_abstain_response
from VietLawAssist_Cloud_V2.rag.dense_index import BgeM3Encoder, DenseIndex
from VietLawAssist_Cloud_V2.rag.effective_text import UnclearEventDate, vietnam_today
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
    request_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
    as_of: date | None = None
    inheritance_case_action: Literal["auto", "continue", "new"] = "auto"
    messages: List[ChatMessageItem] = Field(default_factory=list)
    model_type: Optional[str] = "cloud-v2"
    archetype_mode: Optional[str] = "AUTO"
    stream: bool = True
    follow_up_mode: Literal["none", "why_true_false", "what_if"] = "none"


class CompareRequest(BaseModel):
    query: str = Field(..., min_length=1)
    archetype_mode: Optional[str] = "AUTO"
    session_id: Optional[str] = None


class WhatIfRequest(BaseModel):
    session_id: Optional[str] = None
    base_query: str
    modified_query: str
    mode: Optional[str] = "AUTO"
    as_of: Optional[date] = None
    base_summary: Optional[Dict[str, Any]] = None
    patches: List[PatchOperation] = Field(default_factory=list)


class SearchRequest(BaseModel):
    query: str
    top_k: int = Field(default=5, ge=1, le=50)
    dense_mode: Optional[str] = "auto"
    as_of: Optional[date] = None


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


SSE_KEEPALIVE_SECONDS = 10.0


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
    if (doc is None or doc.doc_id != doc_id or not doc.is_active or doc.doc_type != "textbook"
            or doc.chapter_number != chapter):
        return None
    content = " ".join(doc.content.split()).encode()
    return doc if hashlib.sha256(content).hexdigest() == digest else None


def _concept_bundle(
    bundle: EvidenceBundle, note: str, references: List[RetrievedDoc], budget: int,
) -> EvidenceBundle:
    """Budget concept outlines together with actual extracts, preserving cited provisions."""
    weak = bundle.abstain.reason in {
        AbstainReason.ABSTAIN_EMPTY_RESULTS, AbstainReason.ABSTAIN_LOW_CONFIDENCE,
    }
    if bundle.abstain.should_abstain and (not weak or not references):
        return bundle
    outline = (
        "\n\n[ĐỐI CHIẾU KHÁI NIỆM]\n" + note
        + "\nÁp dụng vào từng dữ kiện và trả lời đủ các ý trong đề. "
        "Khi so sánh, nêu điểm chung rồi đặt hai bên trên cùng tiêu chí, chỉ rõ căn cứ từng bên. "
        "Khi giải thích, chỉ rõ điều kiện, ngoại lệ và minh họa. "
        "Không biến ví dụ giả định thành sự kiện của đề."
    )
    keep: List[RetrievedDoc] = []
    seen = set()
    # Preserve the pipeline's complete original context on exact requests.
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
        decision = decision.model_copy(update={
            "reason": AbstainReason.PASS_EVIDENCE, "should_abstain": False,
            "message_vi": "Đã đối chiếu nguồn của khái niệm trong kho luật.",
        })
    return bundle.model_copy(update={
        "formatted_context": context, "abstain": decision, "evidence": keep,
        "telemetry": {
            **bundle.telemetry, "original_gate": bundle.abstain.reason.value,
            "concept_context_chars": len(context), "prompt_document_ids": [d.doc_id for d in keep],
            "concept_article_ids": [d.doc_id for d in references],
        },
    })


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


def _can_read_status(session_id: str, request: Request) -> bool:
    keys = request.headers.getlist("X-VietLaw-Session-Key")
    if len(keys) != 1 or not re.fullmatch(r"[0-9a-f]{64}", keys[0]):
        return False
    expected = "sess_" + hashlib.sha256(keys[0].encode("ascii")).hexdigest()
    return hmac.compare_digest(session_id.encode(), expected.encode())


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
        from .evidence_packing import load_qwen_tokenizer, pack_evidence, PackingError, count_prompt_tokens
        from .request_replay import ChatRequestReplay
        from .question_understanding import understand
        from ..rag.unified import UnifiedRetriever
        cfg = cfg.model_copy(update={
            "strict_study_scope": True, "model_first": True,
            "corpus_db_path": cfg.v3_legal_db or cfg.corpus_db_path,
            "inheritance_follow_up": True, "prefer_verified_civil": True,
        })
    if textbook298 is not None and textbook298.mode == "offline":
        from .textbook298 import OfflineQwen
        if type(llm_client) is not OfflineQwen or not cfg.strict_study_scope:
            raise ValueError("Local research requires a dedicated loopback client and strict scope")
    academic = textbook298 is not None and textbook298.mode in {"offline","private_modal"}
    if academic and textbook298.mode == "private_modal":
        from ..deploy.research_client import SealedCampus
        if type(llm_client) is not SealedCampus or not cfg.strict_study_scope or not cfg.model_first:
            raise ValueError("A private study requires the authenticated research client")
    owns_corpus = corpus_store is None
    owns_sessions = session_store is None

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        executor = ThreadPoolExecutor(max_workers=cfg.thread_pool_workers, thread_name_prefix="vla-v2")
        c_store, s_store = corpus_store, session_store
        app_instance.state.chat_replay = None
        try:
            c_store = corpus_store or CorpusStore(cfg.corpus_db_path)
            s_store = session_store or SessionStore(cfg.sessions_db_path)
            rag = rag_pipeline or _build_default_rag(cfg, c_store)
            llm = llm_client or CloudLLMClient(
                cfg.vllm_base_url,
                cfg.vllm_model,
                api_key=cfg.vllm_api_key,
                timeout=cfg.request_timeout_sec,
                ready_timeout=cfg.ready_timeout_sec,
                wake_timeout=cfg.wake_timeout_sec,
            )

            app_instance.state.settings = cfg
            app_instance.state.executor = executor
            app_instance.state.corpus_store = c_store
            app_instance.state.session_store = s_store
            app_instance.state.rag_pipeline = rag
            app_instance.state.llm_client = llm
            app_instance.state.model_backends = model_backends or {}
            app_instance.state.metrics = TelemetryTracker()
            if cfg.v3_enabled:
                asset_times = tuple(
                    asset.stat().st_mtime_ns if asset.exists() else None
                    for asset in (cfg.v3_tokenizer_path / "tokenizer.json", cfg.v3_tokenizer_path / "tokenizer_config.json")
                )
                app_instance.state.tokenizer = v3_chat.shared_tokenizer(
                    load_qwen_tokenizer, cfg.v3_tokenizer_path, asset_times,
                )
                academic_index = editions = None
                if cfg.v3_academic_db:
                    from research.v3.unified.academic import AcademicIndex
                    academic_index = AcademicIndex(cfg.v3_academic_db, expected_sha256=cfg.v3_academic_sha256)
                if cfg.v3_legal_db:
                    from research.v3.unified.legal_corpus import LegalCorpus
                    editions = LegalCorpus(cfg.v3_legal_db, expected_sha256=cfg.v3_legal_sha256)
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

    active_chats: Counter[str] = Counter()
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
            "features": {"inheritance_follow_up": cfg.inheritance_follow_up, "session_status": True,
                         **({"request_replay": True} if cfg.v3_enabled else {})},
        }

    @app.get("/health/live", tags=["Health"])
    async def health_live() -> Dict[str, Any]:
        return {"status": "alive", "service": "VietLawAssist Cloud V2", "version": "2.0.0"}

    @app.get("/health/ready", tags=["Health"])
    async def health_ready(response: Response) -> Dict[str, Any]:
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
        ready = corpus_ok and wal_ok and bool(llm_status["ready"])
        if not ready:
            response.status_code = 503
        return {
            "ready": ready,
            "corpus_db": {"ok": corpus_ok, "mode": "ro", "corpus_sha256": corpus_sha},
            "sessions_db": {"ok": wal_ok, "journal_mode": wal_mode},
            "cloud_llm": llm_status,
        }

    # -----------------------------------------------------------------------
    # Chat & Session Routes (3)
    # -----------------------------------------------------------------------

    @app.post("/api/v1/chat/compare", tags=["Chat"])
    async def chat_compare(req: CompareRequest, request: Request) -> Dict[str, Any]:
        store: CorpusStore = app.state.corpus_store
        backends: Dict[str, Dict[str, Any]] = getattr(app.state, "model_backends", {}) or {}
        from VietLawAssist_Cloud_V2.backend.guided_repair import (
            build_self_repair_messages,
            inspect_answer_defects,
            sanitize_unverified_citations,
        )
        from VietLawAssist_Cloud_V2.backend.symbolic_bridge import run_hybrid_symbolic_analysis

        async def _run_branch(branch_key: str, default_label: str) -> Dict[str, Any]:
            t0 = time.perf_counter()
            b = backends.get(branch_key) or {}
            b_rag: RAGPipelineV2 = b.get("rag_pipeline") or app.state.rag_pipeline
            b_llm: Any = b.get("llm_client") or app.state.llm_client
            b_model_name = str(b.get("model_name") or branch_key)
            b_label = str(b.get("label") or default_label)

            mode = detect_archetype_mode(req.query, req.archetype_mode)
            bundle = await _run_blocking(b_rag.retrieve, req.query, mode=mode, top_k=6)
            symbolic_anchor = None
            conditional_guidance = None
            symbolic_status = "NOT_APPLICABLE"

            if not bundle.abstain.should_abstain and mode in {ArchetypeMode.CIVIL_INHERIT, ArchetypeMode.CRIMINAL_AGE}:
                hyb = await _run_blocking(
                    run_hybrid_symbolic_analysis,
                    mode,
                    req.query,
                    db_path=store.db_path,
                    llm_client=b_llm,
                    allow_llm_extractor=bool(b_llm is not None and hasattr(b_llm, "chat_sync")),
                )
                symbolic_status = str(hyb.get("status") or "NOT_APPLICABLE")
                if symbolic_status == "VERIFIED":
                    symbolic_anchor = hyb.get("v2_result")
                elif symbolic_status == "CONDITIONAL":
                    conditional_guidance = hyb.get("conditional_guidance")

            repaired = False
            if bundle.abstain.should_abstain:
                final_ans = bundle.abstain.message_vi
                status = "abstain"
            elif (
                mode == ArchetypeMode.CIVIL_INHERIT
                and isinstance(symbolic_anchor, dict)
                and symbolic_anchor.get("status") == "VERIFIED"
                and symbolic_anchor.get("rendered_5step_answer")
            ):
                final_ans = str(symbolic_anchor["rendered_5step_answer"])
                status = "answer"
            else:
                msgs = build_messages(
                    query=req.query,
                    mode=mode,
                    evidence_bundle=bundle,
                    symbolic_anchor=symbolic_anchor,
                    conditional_guidance=conditional_guidance,
                )
                temp = resolve_temperature(mode)
                max_toks = 800 if mode == ArchetypeMode.TRUE_FALSE else 1400
                draft = await _run_blocking(b_llm.chat_sync, msgs, temperature=temp, max_tokens=max_toks)
                draft = re.sub(r"<think>.*?</think>", "", str(draft or ""), flags=re.DOTALL).strip()
                allowed_ids = [d.doc_id for d in bundle.evidence]
                defects = inspect_answer_defects(
                    draft,
                    mode=mode.value,
                    store=store,
                    symbolic_anchor=symbolic_anchor,
                    abstained=False,
                    allowed_doc_ids=allowed_ids,
                )
                final_ans = draft
                if defects["unverified_citations"] or defects["barem_issues"]:
                    rep_msgs = build_self_repair_messages(msgs, draft, defects, allowed_doc_ids=allowed_ids)
                    rep = await _run_blocking(b_llm.chat_sync, rep_msgs, temperature=0.0, max_tokens=max_toks)
                    rep = re.sub(r"<think>.*?</think>", "", str(rep or ""), flags=re.DOTALL).strip()
                    rep_def = inspect_answer_defects(
                        rep,
                        mode=mode.value,
                        store=store,
                        symbolic_anchor=symbolic_anchor,
                        abstained=False,
                        allowed_doc_ids=allowed_ids,
                    )
                    if len(rep_def["unverified_citations"]) <= len(defects["unverified_citations"]) and len(rep) >= 80:
                        final_ans = rep
                        repaired = True
                sanitized, _ = sanitize_unverified_citations(final_ans, store)
                if sanitized and len(sanitized) >= 80:
                    final_ans = sanitized
                status = "answer"

            audit = audit_citations_against_corpus(final_ans, store)["guardrail"]
            return {
                "model_key": branch_key,
                "model_name": b_model_name,
                "model_label": b_label,
                "mode": mode.value,
                "status": status,
                "symbolic_status": symbolic_status,
                "repaired": repaired,
                "answer": final_ans,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                "verified_citations_count": int(audit.get("verified_count") or 0),
                "total_citations_count": int(audit.get("total_citations") or 0),
                "unverified_citations": list(audit.get("unverified_citations") or []),
                "citations": list(audit.get("citations") or []),
            }

        try:
            res_7b, res_14b = await asyncio.gather(
                _run_branch("vietlaw-7b", "VietLaw 7B Tiêu chuẩn (M4-v2)"),
                _run_branch("vietlaw-14b", "VietLaw 14B Chuyên sâu (M5)"),
            )
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"So sánh A/B tạm thời gián đoạn: {exc}") from exc

        return {
            "query": req.query,
            "mode": res_14b["mode"],
            "left_7b": res_7b,
            "right_14b": res_14b,
        }

    @app.post("/api/v1/chat", tags=["Chat"])
    async def chat_v2(req: ChatRequest, response: Response, request: Request):
        if cfg.v3_enabled:
            return await v3_chat.dispatch(app, req, request, _answer, _sse_line, active_chats, SSE_KEEPALIVE_SECONDS)
        return await _answer(req, response, request)

    async def _answer(req, response, request, trace=None, *, exam_part=None):
        store: CorpusStore = app.state.corpus_store
        s_store: SessionStore = app.state.session_store
        backends: Dict[str, Dict[str, Any]] = getattr(app.state, "model_backends", {}) or {}
        req_model = getattr(getattr(request, "state", None), "resolved_model_type", None) or getattr(req, "model_type", None)
        selected_backend = backends.get(req_model) if req_model else None
        rag: RAGPipelineV2 = (selected_backend or {}).get("rag_pipeline") or app.state.rag_pipeline
        llm: CloudLLMClient = (selected_backend or {}).get("llm_client") or app.state.llm_client
        served_model_label = str((selected_backend or {}).get("model_name") or cfg.vllm_model)
        tracker: TelemetryTracker = app.state.metrics
        started = time.perf_counter()

        session_id = (req.session_id or "").strip() or f"sess_{uuid.uuid4().hex[:12]}"
        if trace and exam_part is None and trace.exam is not None:
            from .exam_chat import answer_exam
            return await answer_exam(app, req, request, trace, _answer, _doc_to_provenance_hit)
        if not trace:
            request.scope["vietlaw.chat_session"] = session_id
            active_chats[session_id] += 1
        strict = cfg.strict_study_scope
        as_of = vietnam_today() if strict else None
        requested_mode = (req.archetype_mode or "AUTO").strip().upper()
        resolved_mode = detect_archetype_mode(req.query, req.archetype_mode)
        v3_seed = None
        if trace:
            retriever = app.state.unified_rag
            earlier = []
            if not exam_part and req.inheritance_case_action != "new":
                earlier = await _run_blocking(s_store.get_recent_turns, session_id, limit=8)
                v3_seed = linked_seed(list(reversed(earlier)), accept_verified_rule=True)
            question = understand(req.query, requested_mode, previous_question=v3_seed["content"] if v3_seed else None)
            trace.interpretation = question.as_dict()
            scope, resolved_mode = question.scope, question.mode
            if exam_part and scope.kind == "default":
                resolved_mode = ArchetypeMode(exam_part.mode)
                trace.interpretation["mode"] = resolved_mode.value
        elif strict:
            scope = classify_strict_scope(req.query)
        else:
            scope = classify_scope(
                req.query, ArchetypeMode.FREE_CHAT if requested_mode == "AUTO" else resolved_mode,
            )
            if cfg.inheritance_follow_up and req.inheritance_case_action != "auto":
                scope = StudyScope("default")
        route_query = (req.query if exam_part and scope.kind == "default" else
                       question.route_query if trace else scope.legal_query or req.query)
        local_scope = scope.kind in STRICT_SCOPE_KINDS
        if local_scope:
            resolved_mode = ArchetypeMode.FREE_CHAT
        elif not trace and scope.legal_query:
            resolved_mode = detect_archetype_mode(route_query, req.archetype_mode)
        if requested_mode == "AUTO" and not local_scope and scope.kind == "default" and classroom_clause(route_query):
            resolved_mode = ArchetypeMode.QPPL_STRUCTURE
        follow_up = FollowUpPlan(route_query)
        if not exam_part and cfg.inheritance_follow_up and not local_scope and (
            req.inheritance_case_action != "auto"
            or (requested_mode in {"AUTO", "CIVIL_INHERIT"}
                and detect_archetype_mode(route_query, "AUTO") != ArchetypeMode.CIVIL_INHERIT)
        ):
            follow_up = plan_follow_up(s_store, session_id, route_query, req.inheritance_case_action)
            if follow_up.case is not None or follow_up.rejection is not None:
                resolved_mode = ArchetypeMode.CIVIL_INHERIT
                if scope.kind != "mixed":
                    scope = StudyScope("default")
        if strict and scope.kind == "inheritance_delta":
            scope = StudyScope("missing_context")
            resolved_mode = ArchetypeMode.FREE_CHAT
        if not strict and resolved_mode != ArchetypeMode.FREE_CHAT and scope.kind != "mixed":
            scope = StudyScope("default")
        temperature = resolve_temperature(resolved_mode)

        solving_query = follow_up.query
        why_prior_user: Optional[Dict[str, Any]] = None
        why_prior_turn: Optional[Dict[str, Any]] = None
        if req.follow_up_mode == "why_true_false":
            if req.session_id and req.session_id.strip():
                recent = await _run_blocking(s_store.get_recent_turns, session_id, limit=6)
                for turn in reversed(recent):
                    role_t = turn.get("role")
                    content_t = (turn.get("content") or "").strip()
                    if not content_t:
                        continue
                    if role_t == "assistant" and why_prior_turn is None:
                        why_prior_turn = turn
                    elif role_t == "user" and why_prior_user is None:
                        why_prior_user = turn
            if (why_prior_turn is None or why_prior_user is None) and req.messages:
                for m in reversed(req.messages):
                    c_m = (m.content or "").strip()
                    if not c_m:
                        continue
                    if m.role == "assistant" and why_prior_turn is None:
                        why_prior_turn = {"role": "assistant", "content": c_m}
                    elif m.role == "user" and why_prior_user is None and c_m != req.query.strip():
                        why_prior_user = {"role": "user", "content": c_m}
            prior_user_excerpt = re.sub(r"\s+", " ", (why_prior_user or {}).get("content") or "").strip()[:400]
            prior_excerpt = re.sub(r"\s+", " ", (why_prior_turn or {}).get("content") or "").strip()[:500]
            solving_query = (
                f"{solving_query}\n"
                + (f"Nhận định/câu hỏi gốc: {prior_user_excerpt}\n" if prior_user_excerpt else "")
                + (f"Kết luận/lời giải trước đó: {prior_excerpt}\n" if prior_excerpt else "")
                + "Hãy giải thích rõ 3 phần: (1) Mấu chốt pháp lý quyết định kết luận Đúng/Sai; "
                "(2) Điều kiện làm đảo ngược kết luận nếu thay đổi dữ kiện; (3) Phản ví dụ ngắn."
            )
            resolved_mode = ArchetypeMode.FREE_CHAT
        if cfg.inheritance_follow_up and resolved_mode == ArchetypeMode.CIVIL_INHERIT:
            solving_query = normalize_explicit_assets(solving_query)
        scope_kind = scope.kind
        context_seed = None
        trusted_context = None
        linked_tail_id = None
        if trace and question.previous_used and v3_seed:
            context_seed = v3_seed
            linked_tail_id = earlier[0]["id"]
            trusted_context = v3_seed["content"]
        elif scope_kind == "followup":
            if not exam_part and req.session_id and req.session_id.strip():
                turns = await _run_blocking(s_store.get_recent_turns, session_id, limit=8)
                context_seed = linked_seed(list(reversed(turns)), accept_verified_rule=cfg.model_first)
                if context_seed:
                    linked_tail_id = turns[0]["id"]
            scope_kind = "linked_followup" if context_seed else "missing_context"
            if context_seed:
                seed_query = context_seed["content"]
                seed_scope = (
                    classify_strict_scope(seed_query) if strict
                    else classify_scope(seed_query, ArchetypeMode.FREE_CHAT)
                )
                if strict and seed_scope.kind in STRICT_SCOPE_KINDS:
                    scope_kind = "missing_context"
                    linked_tail_id = None
                    context_seed = None
                else:
                    trusted_context = seed_scope.legal_query or seed_query
                    solving_query = f"{trusted_context}\n{route_query}"
                    if seed_scope.evidence_hint:
                        solving_query += f"\nCăn cứ đối chiếu: {seed_scope.evidence_hint}"
        elif scope.evidence_hint:
            solving_query = f"{solving_query}\nCăn cứ đối chiếu: {scope.evidence_hint}"

        course_reply = None
        requested_course_day = None
        local_reply = LOCAL_REPLIES.get(scope_kind)
        if trace:
            tail = follow_up.case.assistant_turn_id if follow_up.case else linked_tail_id
            inherited_day = v3_chat.linked_day(earlier[0], tail) if earlier and tail is not None else None
            try:
                as_of = retriever.resolve_as_of(
                    req.query if inherited_day else solving_query, req.as_of, inherited=inherited_day,
                )
            except UnclearEventDate as exc:
                as_of = None
                if not local_reply:
                    local_reply = LocalReply("clarification", "clarification", str(exc))
            if retriever.legal and as_of is not None:
                store = v3_chat.DatedStore(store, retriever.legal, as_of)

        if trace and not local_reply and retriever.legal and cfg.v3_academic_sha256:
            topic = None
            if (scope_kind == "default" and not scope.evidence_hint and not trusted_context
                    and not follow_up.case and not follow_up.rejection
                    and resolved_mode in {ArchetypeMode.GENERAL_THEORY, ArchetypeMode.FREE_CHAT,
                                          ArchetypeMode.TRUE_FALSE}
                    and (not exam_part or not exam_part.requires_results)):
                topic = academic_scope.select(
                    exam_part.question if exam_part else req.query,
                    context=exam_part.context if exam_part else "",
                    true_false=resolved_mode == ArchetypeMode.TRUE_FALSE,
                )
            if topic is not None:
                trace.advance("retrieval")
                course_reply = await _run_blocking(
                    academic_scope.render, topic,
                    retriever.academic if cfg.v3_academic_sha256 else None,
                )
                has_material = bool(course_reply.documents)
                local_reply = LocalReply(
                    "academic_rule" if has_material else "clarification",
                    "answer" if has_material else "clarification",
                    course_reply.answer,
                )
                requested_course_day = as_of.isoformat()
                as_of = None
                trace.advance("verification")
        if trace and scope_kind == "missing_context" and question.missing_fields:
            local_reply = LocalReply("missing_context", "clarification", "Bạn bổ sung giúp mình " +
                                     ", ".join(question.missing_fields) + " nhé.")
        if strict and scope_kind == "off_topic":
            local_reply = STRICT_REFUSAL
        elif strict and scope_kind == "model_identity":
            local_reply = model_identity(cfg.vllm_model)
        prep_report = preprocess_query_report(req.query)
        if local_reply:
            off_topic = local_reply.outcome == "abstain"
            bundle = EvidenceBundle(
                query=req.query, mode=resolved_mode, corpus_sha256=store.corpus_sha256,
                evidence=list(course_reply.documents) if course_reply else [],
                telemetry={"academic_citations": course_reply.citations} if course_reply else {},
                abstain=AbstainDecision(
                    should_abstain=off_topic,
                    reason=(AbstainReason.ABSTAIN_OFF_TOPIC if off_topic
                             else AbstainReason.PASS_EVIDENCE if course_reply and course_reply.documents
                             else AbstainReason.PASS_LOCAL_SCOPE),
                    message_vi=local_reply.answer,
                ),
            )
        else:
            if trace:
                trace.advance("retrieval")
                bundle = await _run_blocking(app.state.unified_rag.retrieve, solving_query,
                                             mode=resolved_mode, as_of=as_of,
                                             focus=exam_part.question if exam_part else None)
                trace.advance("solver")
            else:
                bundle = await _run_blocking(rag.retrieve, solving_query, mode=resolved_mode)
        explicit_missing = bundle.abstain.should_abstain and (
            bool(bundle.missing_citations) or bundle.abstain.reason == AbstainReason.ABSTAIN_OUT_OF_CORPUS_LAW
        )
        qppl = inspect_qppl(solving_query, bundle.evidence) if resolved_mode == ArchetypeMode.QPPL_STRUCTURE else None
        qppl_scope_matches = qppl is not None and (
            requests_clause_structure_only(req.query) if qppl.reason == "structured_clause"
            else not requests_qppl_application(req.query)
        )
        civil_structure = qppl is not None and qppl.reason in {
            "found_property", "delayed_acceptance", "reward_entitlement",
        }
        if civil_structure:
            qppl_scope_matches = civil_structure_scope(req.query, qppl.reason)
        if qppl is not None and qppl.classroom is not None:
            qppl_scope_matches = (
                not trusted_context and scope_kind == "default"
                and inspect_qppl(req.query, ()).answer == qppl.answer
            )
        symbolic = follow_up.rejection
        if (trace and question.missing_fields and not local_reply and not context_seed
                and not follow_up.case and not symbolic):
            symbolic = SymbolicReply("clarification", "Bạn bổ sung giúp mình " +
                                     ", ".join(question.missing_fields) + " nhé.",
                                     missing_fields=question.missing_fields)
        if qppl is not None and qppl.early and not explicit_missing and local_reply is None:
            symbolic = SymbolicReply("clarification", qppl.answer, missing_fields=(qppl.reason,))
        conditional_guidance: Optional[Dict[str, Any]] = None
        if symbolic is None and not explicit_missing and local_reply is None:
            symbolic = await _run_blocking(
                resolve_symbolic_reply, resolved_mode, solving_query, db_path=store.db_path,
                evidence=bundle.evidence, as_of=as_of if trace else None,
            )
        if (
            cfg.model_first and cfg.hybrid_symbolic_parser
            and resolved_mode in {ArchetypeMode.CIVIL_INHERIT, ArchetypeMode.CRIMINAL_AGE}
            and not explicit_missing and local_reply is None
            and (symbolic is None or symbolic.source == "clarification")
        ):
            from .symbolic_bridge import run_hybrid_symbolic_analysis
            hybrid_res = await _run_blocking(
                run_hybrid_symbolic_analysis,
                resolved_mode,
                solving_query,
                db_path=store.db_path,
                llm_client=llm,
                allow_llm_extractor=bool(llm is not None and hasattr(llm, "chat_sync")),
            )
            if hybrid_res.get("status") == "VERIFIED" and hybrid_res.get("v2_result"):
                v2_anchor = hybrid_res["v2_result"]
                symbolic = SymbolicReply("symbolic", v2_anchor.get("verdict") or "", anchor=v2_anchor)
            elif hybrid_res.get("status") == "CONDITIONAL":
                conditional_guidance = hybrid_res.get("conditional_guidance")
                symbolic = None
        if cfg.inheritance_follow_up and symbolic is not None and resolved_mode == ArchetypeMode.CIVIL_INHERIT:
            symbolic = clarify_representation_timing(symbolic, solving_query)
        # A follow-up can only reuse a server-owned case. Recompute amounts and ages
        # against the current corpus, never from a submitted transcript or model prose.
        review_mode = resolved_mode
        if (cfg.model_first and strict and trusted_context and not explicit_missing
                and scope_kind == "linked_followup" and symbolic is None):
            seed_mode = detect_archetype_mode(trusted_context, "AUTO")
            if seed_mode in {ArchetypeMode.CIVIL_INHERIT, ArchetypeMode.CRIMINAL_AGE}:
                prior = await _run_blocking(
                    resolve_symbolic_reply, seed_mode, trusted_context, db_path=store.db_path,
                    evidence=bundle.evidence, as_of=as_of if trace else None,
                )
                if (prior is not None and prior.source == "symbolic" and prior.anchor
                        and prior.anchor.get("status") == "VERIFIED" and not prior.missing_fields):
                    symbolic = prior
                    review_mode = seed_mode
        rule_audit = None
        course_id = None
        soft_verifier_notes: List[str] = []
        if (cfg.legacy_evidence_rules and requested_mode == "AUTO" and qppl is not None and qppl.classroom is not None and qppl_scope_matches
                and local_reply is None and not follow_up.rejection):
            # Prioritise the text supplied by the learner. A numbered mock
            # provision does not require resolving that number in the corpus.
            checked = audit_citations_against_corpus(
                qppl.answer, store, allowed_doc_ids=set(), query=solving_query, mode=resolved_mode,
            )["guardrail"]
            if not checked["total_citations"] and not checked.get("grounding_issue"):
                symbolic = SymbolicReply("evidence_rule", qppl.answer)
                rule_audit = {**checked, "audit_target": "final_answer"}
                explicit_missing = False
        if (cfg.legacy_evidence_rules and resolved_mode == ArchetypeMode.TRUE_FALSE and symbolic is None
                and not local_reply and not explicit_missing and not trusted_context
                and scope_kind in {"default", "natural_evidence"}
                and (proposition := course_proposition(solving_query))
                and (derivation := proposition.render(bundle.evidence))):
            # A course source is not a verified statutory citation.
            checked = audit_citations_against_corpus(
                derivation, store, allowed_doc_ids=set(), query=solving_query, mode=resolved_mode,
            )["guardrail"]
            if not checked["total_citations"] and not checked.get("grounding_issue"):
                course_id = proposition.doc_id
                symbolic = SymbolicReply("evidence_rule", derivation)
                rule_audit = {**checked, "audit_target": "final_answer"}
        if (cfg.legacy_evidence_rules and symbolic is None and local_reply is None and not explicit_missing and not trusted_context
                and scope_kind in {"default", "natural_evidence"}
                and resolved_mode in {ArchetypeMode.TRUE_FALSE, ArchetypeMode.GENERAL_THEORY, ArchetypeMode.FREE_CHAT}):
            classify_issue = public_proposition if resolved_mode == ArchetypeMode.TRUE_FALSE else public_explanation
            public_rule = (
                constitutional_powers(solving_query, as_of=as_of, evidence=bundle.evidence)
                if trace and cfg.model_first and resolved_mode == ArchetypeMode.TRUE_FALSE
                else None
            ) or classify_issue(solving_query)
            if public_rule:
                conclusion = public_rule.render(bundle.evidence)
                permitted_ids = set(public_rule.references)
            else:
                conclusion = labor_answer(
                    solving_query, resolved_mode.value, bundle.evidence, explain_separate_relationship=True,
                )
                permitted_ids = {d.doc_id for d in bundle.evidence if d.law_code == "BLLD2019"}
            if conclusion:
                checked = audit_citations_against_corpus(
                    conclusion, store, allowed_doc_ids=permitted_ids, allow_corpus_expansion=False,
                    query=solving_query, mode=resolved_mode,
                )["guardrail"]
                cited = {c["article_id"] for c in checked["citations"] if c["verified"]}
                if (checked["verified_count"] == checked["total_citations"] > 0
                        and not checked.get("grounding_issue") and checked.get("claim_entailment") != "CONTRADICTED"
                        and cited and cited <= permitted_ids and (not public_rule or cited == permitted_ids)):
                    symbolic = SymbolicReply("evidence_rule", conclusion)
                    rule_audit = {**checked, "audit_target": "final_answer"}
        # A verified clause with a complete penalty schedule can be delivered
        # directly for a request confined to the clause's structure.
        if (
            cfg.legacy_evidence_rules and
            # Explicit QPPL keeps its existing draft, audit and repair contract.
            requested_mode == "AUTO" and qppl is not None
            and qppl.outcome == "answer" and qppl_scope_matches
            and symbolic is None and local_reply is None and not bundle.abstain.should_abstain
            and not explicit_missing
            and (
                (
                    qppl.reason == "structured_clause" and (
                        "không nêu chế tài trực tiếp" in qppl.answer
                        or (qppl.self_contained_penalty and not trusted_context and scope_kind != "mixed")
                    )
                )
                or (
                    civil_structure and cfg.prefer_verified_civil and not trusted_context
                    and scope_kind == "default"
                    and all(d.is_active and d.law_code == "BLDS2015" and d.source_doc == "91/2015/QH13"
                            and d.verification_status == "verified_official" and not d.deprecation_warning
                            for d in bundle.evidence if d.doc_type == "article" and d.exact_match)
                )
                or (qppl.reason == "concurrent_roles" and not trusted_context and role_scope_only(req.query))
            )
            and matches_exact_qppl_answer(solving_query, bundle.evidence, qppl.answer)
        ):
            checked = audit_citations_against_corpus(
                qppl.answer, store, allowed_doc_ids={d.doc_id for d in bundle.evidence},
                query=solving_query, mode=resolved_mode,
            )["guardrail"]
            if (checked["verified_count"] > 0 and checked["verified_count"] == checked["total_citations"]
                    and not checked.get("grounding_issue") and checked.get("claim_entailment") != "CONTRADICTED"):
                symbolic = SymbolicReply("evidence_rule", qppl.answer)
                rule_audit = {**checked, "audit_target": "final_answer"}
        # Keep the full question for applications of a concept to specific facts.
        concept_note = None
        concept_docs = []
        delivery_asset = None
        if (cfg.legacy_evidence_rules and symbolic is None and local_reply is None and not explicit_missing
                and bundle.abstain.reason not in {AbstainReason.ABSTAIN_MISSING_ARTICLE, AbstainReason.ABSTAIN_OFF_TOPIC}
                and resolved_mode in (ArchetypeMode.GENERAL_THEORY, ArchetypeMode.FREE_CHAT)
                and scope_kind in {"default", "natural_evidence"} and not trusted_context):
            application_sources = civil_application_articles(req.query, resolved_mode)
            grounded_source = None
            if application_sources:
                # A theory answer cannot substitute for applying the law to the facts.
                references = application_sources
                direct = None
            else:
                concept_note = study_concept_context(req.query, resolved_mode.value)
                direct = answer_study_concept(req.query, resolved_mode.value)
                if direct is None and (grounded := grounded_theory_answer(req.query, resolved_mode.value)):
                    direct, grounded_source = grounded
                references = study_concept_sources(req.query, resolved_mode.value) if concept_note or direct else ()
                if cfg.prefer_verified_civil and scope_kind == "default" and not grounded_source:
                    # A narrow question about a definition is best served by the text of the law.
                    delivery_asset = delivery_example(req.query)
                    if delivery_asset:
                        civil = (delivery_comparison(delivery_asset), (("BLDS2015", 309), ("BLDS2015", 317)))
                    else:
                        civil = civil_definition(req.query, store)
                    if not civil and not direct:
                        civil = civil_comparison(req.query)
                    if civil:
                        direct, references = civil
                        concept_note = None
            for law, number in references:
                hits = store.exact_article_lookup(law, number)
                if len(hits) != 1:
                    concept_note, direct, concept_docs = None, None, []
                    break
                concept_docs.append(hits[0])
            if delivery_asset and not delivery_sources_match(store, concept_docs):
                explicit_missing = True
                concept_docs, direct = [], None
            if application_sources and concept_docs:
                application = inspect_civil_application(req.query, concept_docs, resolved_mode)
                if application and application.source_ids:
                    direct = application.answer
                    concept_note = application.guidance
                else:
                    concept_docs = []
            course_doc = None
            if direct and not application_sources:
                needed = grounded_source or theory_application_source(req.query, resolved_mode.value)
                if needed:
                    course_doc = _course_reference(store, needed)
                    if not course_doc:
                        direct, concept_note, concept_docs = None, None, []
            if direct:
                # A family heading can cite a shared general provision in addition
                # to the sources of each concept. Verify it against the same database.
                checked = audit_citations_against_corpus(
                    direct, store, allowed_doc_ids={doc.doc_id for doc in concept_docs},
                    allow_corpus_expansion=not application_sources, query=req.query, mode=resolved_mode,
                )
                audit = checked["guardrail"]
                civil_ok = not cfg.prefer_verified_civil or bool(application_sources) or all(
                    verified_civil_source(doc)
                    for doc in [*concept_docs, *checked.get("expanded_docs", ())]
                    if doc.law_code == "BLDS2015"
                )
                if (civil_ok and audit["total_citations"] == audit["verified_count"]
                        and not audit.get("grounding_issue") and audit.get("claim_entailment") != "CONTRADICTED"
                        and {d.doc_id for d in concept_docs} <= {
                            c["article_id"] for c in audit["citations"] if c["verified"]
                        }):
                    if course_doc:
                        course_id = course_doc.doc_id
                        concept_docs.append(course_doc)
                    symbolic = SymbolicReply("evidence_rule", direct)
                    concept_docs.extend(checked.get("expanded_docs", ()))
                    rule_audit = {**audit, "audit_target": "final_answer"}
            if delivery_asset and symbolic is None:
                # No inferred legal conclusion if the bounded comparison failed its citation audit.
                explicit_missing = True
        if concept_note and symbolic is None:
            bundle = _concept_bundle(bundle, concept_note, concept_docs, getattr(rag, "max_context_chars", 6500))
            if "concept_context_chars" not in bundle.telemetry:
                concept_docs = []
        analysis = None
        if (symbolic is None and local_reply is None and not explicit_missing
                and scope_kind == "default" and not trusted_context
                and not bundle.abstain.should_abstain):
            if resolved_mode == ArchetypeMode.VPPL_ELEMENTS:
                analysis = inspect_vppl(solving_query, bundle.evidence)
            elif resolved_mode == ArchetypeMode.QHPL_STRUCTURE:
                analysis = inspect_qhpl(solving_query, bundle.evidence)
        # A tort requires applying the complete liability and fault context to the facts.
        # The default path still accepts a better audited draft or repair.
        tort_fallback = None
        if analysis and analysis.answer:
            audit = audit_citations_against_corpus(
                analysis.answer, store, allowed_doc_ids=set(analysis.source_ids),
                query=solving_query, mode=resolved_mode,
            )["guardrail"]
            if (audit["total_citations"] == audit["verified_count"]
                    and not audit.get("grounding_issue") and audit.get("claim_entailment") != "CONTRADICTED"
                    and set(analysis.source_ids) <= {d.doc_id for d in bundle.evidence}):
                if analysis.reason == "civil_property_damage":
                    if (audit["verified_count"] and single_tort_task(solving_query)
                            and not vppl_draft_conflict(analysis.answer, analysis)):
                        verified = {**audit, "audit_target": "final_answer"}
                        cited_ids = {c["article_id"] for c in audit["citations"] if c["verified"]}
                        if (cfg.prefer_verified_civil and requested_mode == "AUTO"
                                and cited_ids == set(analysis.source_ids)):
                            symbolic = SymbolicReply("evidence_rule", analysis.answer)
                            rule_audit = verified
                        else:
                            tort_fallback = verified
                else:
                    if cfg.legacy_evidence_rules:
                        symbolic = SymbolicReply("evidence_rule", analysis.answer)
                        rule_audit = {**audit, "audit_target": "final_answer"}
                    else:
                        tort_fallback = {**audit, "audit_target": "final_answer"}
        signal_review = trace is not None and review_mode == ArchetypeMode.VPPL_ELEMENTS
        gift_review = trace is not None and strict and review_mode == ArchetypeMode.QHPL_STRUCTURE
        defer_provenance = signal_review or qppl is not None or bool(analysis and analysis.reason == "civil_property_damage")
        anchor = symbolic.anchor if symbolic is not None else None
        missing_fields = list(symbolic.missing_fields) if symbolic is not None else []
        verified_inheritance = anchor or (symbolic.inheritance_progress if symbolic is not None else None)
        if verified_inheritance is not None:
            anchor_refs = audit_citations_against_corpus(" và ".join(verified_inheritance["citations"]), store)["guardrail"]
            if not anchor_refs["total_citations"] or anchor_refs["verified_count"] != anchor_refs["total_citations"]:
                symbolic = None
                anchor = None
                verified_inheritance = None
                missing_fields = []
                explicit_missing = True

        retrieval_decision = bundle.abstain.model_dump(mode="json")
        academic_only = []
        if (academic and scope_kind == "default" and not explicit_missing and not local_reply
                and symbolic is None and not trusted_context and not bundle.missing_citations
                and resolved_mode in {ArchetypeMode.FREE_CHAT, ArchetypeMode.GENERAL_THEORY}
                and bundle.abstain.should_abstain and not bundle.abstain.has_exact_hit
                and bundle.abstain.reason in {AbstainReason.ABSTAIN_EMPTY_RESULTS, AbstainReason.ABSTAIN_LOW_CONFIDENCE}):
            from .textbook298 import Unavailable
            try:
                academic_only = await _run_blocking(textbook298.theory, route_query)
            except Unavailable:
                pass
            if academic_only:
                bundle = bundle.model_copy(update={
                    "abstain":bundle.abstain.model_copy(update={
                        "reason": AbstainReason.PASS_EVIDENCE, "should_abstain":False,
                        "message_vi":"Có học liệu khớp khái niệm. Chỉ giải thích lý thuyết.",
                    }),
                    "evidence":[], "formatted_context":"",
                    "telemetry":{**bundle.telemetry, "theory_only":True},
                })
        abstained = symbolic is None and (explicit_missing or bundle.abstain.should_abstain)
        if local_reply:
            source = local_reply.source
        elif symbolic is not None:
            source = symbolic.source
        elif abstained:
            source = "retrieval_abstain"
        else:
            source = "llm"

        evidence = [] if delivery_asset and symbolic is not None else list(bundle.evidence)
        if concept_docs:
            known = {doc.doc_id for doc in evidence}
            evidence.extend(doc for doc in concept_docs if doc.doc_id not in known)
        if verified_inheritance is not None:
            seen = {doc.doc_id for doc in evidence}
            for citation in anchor_refs["citations"]:
                article_id = citation.get("article_id")
                if article_id and article_id not in seen:
                    refs = store.exact_article_lookup(citation["law_code"], citation["article_number"])
                    evidence.extend(doc for doc in refs if doc.doc_id == article_id)
                    seen.add(article_id)
        statutory_hits = [
            _doc_to_provenance_hit(d, idx, as_of)
            for idx, d in enumerate(evidence, start=1)
            if d.doc_type == "article"
        ]
        textbook_hits = [
            _doc_to_provenance_hit(d, idx)
            for idx, d in enumerate(evidence, start=1)
            if d.doc_type == "textbook"
        ]
        provenance_payload = {
            "session_id": session_id,
            "mode": resolved_mode.value,
            "temperature": temperature,
            "corpus_sha256": bundle.corpus_sha256,
            "abstain": {**bundle.abstain.model_dump(mode="json"), "should_abstain": abstained},
            "retrieval_decision": retrieval_decision,
            "missing_citations": bundle.missing_citations,
            "preprocessing": prep_report,
            "statutory_hits": statutory_hits,
            "textbook_hits": textbook_hits,
            "retrieval_telemetry": bundle.telemetry,
            "answer_source": source,
            "served_model": served_model_label,
            "extraction_missing_fields": missing_fields,
        }

        if as_of is not None:
            provenance_payload["as_of"] = as_of.isoformat()
        if course_reply is not None:
            provenance_payload["requested_as_of"] = requested_course_day
            provenance_payload["evidence_basis"] = academic_scope.BASIS
        if symbolic is not None and symbolic.inheritance_progress is not None:
            provenance_payload["inheritance_progress"] = symbolic.inheritance_progress
        if scope_kind != "default":
            provenance_payload["study_scope"] = scope_kind
        if context_seed:
            provenance_payload["scope_context_turn_id"] = context_seed["id"]
        expected_tail = follow_up.case.assistant_turn_id if follow_up.case else linked_tail_id
        turn_options = {"expected_tail_id": expected_tail} if expected_tail is not None else {}
        try:
            user_turn_id = None if exam_part else s_store.append_turn(
                session_id, "user", req.query, mode=resolved_mode.value, **turn_options,
            )
        except SessionTurnConflict as exc:
            raise HTTPException(409, "Phiên đã có lượt mới. Vui lòng kiểm tra câu hỏi rồi gửi lại.") from exc
        pending = None
        if cfg.inheritance_follow_up and resolved_mode == ArchetypeMode.CIVIL_INHERIT:
            pending = pending_marker(
                reply=symbolic, plan=follow_up, user_turn_id=user_turn_id, original_query=req.query,
            )
            if follow_up.case is not None and symbolic is not None and symbolic.inheritance_state is not None:
                provenance_payload["inheritance_continuation"] = continuation_sources(
                    symbolic.inheritance_state, follow_up, user_turn_id,
                )

        # Decide eligibility only after scope, follow-up ownership, missing-source and
        # symbolic checks. A partial computation is not a complete proposed answer.
        compose = bool(
            cfg.model_first and (strict or cfg.hybrid_symbolic_parser) and symbolic is not None and not local_reply
            and source in {"symbolic", "evidence_rule"} and not abstained and not explicit_missing
            and not symbolic.missing_fields and not symbolic.inheritance_progress
            and (not anchor or anchor.get("status") not in {"CONDITIONAL", "PARTIAL_EXTRACTION"})
            and (scope_kind != "mixed" or trace is not None)
        )
        if (
            resolved_mode == ArchetypeMode.CIVIL_INHERIT
            and symbolic is not None
            and symbolic.source == "symbolic"
            and anchor is not None
            and anchor.get("status") == "VERIFIED"
            and anchor.get("rendered_5step_answer")
            and not abstained
            and not explicit_missing
        ):
            rendered_ans = str(anchor["rendered_5step_answer"])
            symbolic = SymbolicReply(
                "symbolic",
                rendered_ans,
                anchor=anchor,
                inheritance_state=symbolic.inheritance_state,
            )
            rule_audit = {
                **audit_citations_against_corpus(rendered_ans, store)["guardrail"],
                "audit_target": "final_answer",
            }
            compose = False

        reference_ids = set()
        required_ids = set()
        if compose:
            reference_audit = anchor_refs if anchor is not None else rule_audit
            required_ids = {c["article_id"] for c in (reference_audit or {}).get("citations", ())
                            if c.get("verified") and c.get("article_id")}
            reference_ids = required_ids | ({course_id} if course_id else set())
            model_bundle = (bundle.model_copy(update={"evidence": evidence}) if trace
                            else reference_bundle(bundle, evidence, reference_ids))
        else:
            model_bundle = bundle

        if trace:
            reference_ids.update(bundle.telemetry.get("required_evidence_ids", []))
            if signal_review and (lesson := elements_lesson(evidence)):
                reference_ids.add(lesson)
            trace.coverage = {"available": len(evidence), "packed": 0, "required": len(reference_ids)}
            legal_ids = {doc.doc_id for doc in evidence if doc.doc_type == "article"}
            required_ids.update(ref["doc_id"] for ref in bundle.telemetry.get("resolved_explicit_refs", ()))
            if verified_inheritance is not None:
                required_ids.update(c["article_id"] for c in anchor_refs["citations"]
                                    if c.get("verified") and c.get("article_id"))
            required_ids.update(reference_ids & legal_ids)
            if not local_reply and not v3_chat.references_applicable(evidence, required_ids, as_of):
                # A calculation grounded in a later edition cannot be used as a historical answer.
                compose, abstained, source = False, True, "retrieval_abstain"
                symbolic, anchor, verified_inheritance, rule_audit = None, None, None, None
                provenance_payload["abstain"].update(
                    should_abstain=True, message_vi="Chưa đủ căn cứ đã xác minh tại ngày áp dụng."
                )
                provenance_payload.update(statutory_hits=[], textbook_hits=[])
                evidence = []
                bundle = bundle.model_copy(update={"abstain": bundle.abstain.model_copy(update={
                    "should_abstain": True, "message_vi": "Chưa đủ căn cứ đã xác minh tại ngày áp dụng.",
                })})
                trace.prompt_blocked = "source_not_applicable"

        async def finish_reply(progress_queue: Optional[asyncio.Queue] = None):
            nonlocal model_bundle
            def _emit_progress(stage: str, message: str) -> None:
                if progress_queue is not None:
                    progress_queue.put_nowait({
                        "type": "progress",
                        "data": {
                            "stage": stage,
                            "message": message,
                            "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 2),
                        },
                    })
            def _emit_delta(text: str) -> None:
                if progress_queue is not None and text:
                    progress_queue.put_nowait({"type": "delta", "content": text})
            ttft_ms = None
            answer = ""
            prompt_tokens = 0
            completion_tokens = 0
            usage_receipts = 0
            finish_reason = None
            upstream_done = False
            raw_llm_used = False
            book_material = []
            model_attempted = False
            academic_model = None
            fallback_reason = None
            fallback_used = False
            error = None
            guardrail = rule_audit
            gift_used = False
            audited_candidate_stage = None
            repair_timed_out = False
            final_qppl_audit = None
            rejected_draft_audits: List[Dict[str, Any]] = []
            removed_exercises = {}

            def record_rejection(stage: str, report: Dict[str, Any]) -> None:
                if defer_provenance:
                    rejected_draft_audits.append({"stage": stage, **report})
                elif trace:
                    # Keep diagnostics for both attempts when the final audit is replaced.
                    # Rejected text, source names and repair instructions stay private.
                    rejected_draft_audits.append({
                        "stage": stage,
                        "total_citations": report["total_citations"],
                        "verified_count": report["verified_count"],
                        "claim_entailment": report.get("claim_entailment"),
                        "grounding_issue": bool(report.get("grounding_issue")),
                    })

            def audit_answer(text: str, *, expand: bool = False) -> Dict[str, Any]:
                audit_sources = model_bundle.evidence if trace and expand else evidence
                audit_ids = {doc.doc_id for doc in audit_sources if doc.doc_type == "article"}
                result = audit_citations_against_corpus(
                    text, store, allowed_doc_ids=audit_ids, allow_corpus_expansion=expand and not trace,
                    query=route_query, mode=resolved_mode,
                )
                if (
                    qppl is not None
                    and qppl.reason == "validity_conditions"
                    and states_validity_conditions_as_prohibition(text)
                ):
                    result["guardrail"]["grounding_issue"] = VALIDITY_REPAIR_GUIDANCE
                if academic_only and result["guardrail"]["total_citations"]:
                    result["guardrail"]["grounding_issue"] = "Chỉ có căn cứ học thuật, không dẫn điều luật."
                if expand:
                    # Draft and repair see the same supplied context. Search expansion
                    # alone cannot establish what the model quoted from that context.
                    report = result["guardrail"]
                    issue = (
                        quotation_issue(text, audit_sources)
                        or source_context_issue(text, audit_sources)
                        or (academic_attribution_issue(text, audit_sources) if trace else None)
                        or requested_clause_issue(route_query, audit_sources, report["citations"])
                    )
                    if not issue and resolved_mode in {
                        ArchetypeMode.FREE_CHAT, ArchetypeMode.GENERAL_THEORY,
                    }:
                        issue = fault_teaching_issue(solving_query, text, audit_sources, as_of)
                    if issue and not report.get("grounding_issue"):
                        report["grounding_issue"] = issue
                if expand and cfg.model_first and strict:
                    report = result["guardrail"]
                    problem = source_review(report, model_bundle.evidence, as_of, required_ids=required_ids)
                    if not problem and compose:
                        from VietLawAssist_Cloud_V2.backend.model_review import review_draft
                        problem = review_draft(
                            mode=review_mode.value, question=solving_query, draft=text,
                            reference=symbolic.answer, anchor=anchor,
                        )
                    if trace and not problem and review_mode == ArchetypeMode.QHPL_STRUCTURE:
                        problem = qhpl_draft_issue(solving_query, text)
                    if trace and not problem and review_mode == ArchetypeMode.TRUE_FALSE:
                        problem = disciplinary_example_issue(solving_query, text)
                    if trace and not problem:
                        problem = v3_chat.study_reference_issue(text, model_bundle.evidence, reference_ids)
                    if trace and not problem:
                        problem = v3_chat.check_passages(text, report["citations"], model_bundle.evidence)
                    if trace and not problem and removed_exercises:
                        problem = v3_chat.copied_study_exercise(
                            text, solving_query, model_bundle.evidence, removed_exercises,
                        )
                    if trace and not problem:
                        problem = v3_chat.rubric_issue(
                            review_mode.value, text, question=solving_query,
                            evidence_text="\n".join(doc.content or "" for doc in model_bundle.evidence)
                            if review_mode in {ArchetypeMode.GENERAL_THEORY, ArchetypeMode.FREE_CHAT} else "",
                        )
                    if problem and not report.get("grounding_issue"):
                        report["grounding_issue"] = problem
                if (expand and trace and strict and review_mode == ArchetypeMode.TRUE_FALSE
                        and sublease_decision(solving_query, audit_sources, as_of)):
                    if issue := sublease_draft_issue(text):
                        result["guardrail"].update(grounding_issue=issue, claim_entailment="CONTRADICTED")
                    elif issue := sublease_loan_issue(text):
                        result["guardrail"]["grounding_issue"] = issue
                if expand and trace and review_mode == ArchetypeMode.VPPL_ELEMENTS:
                    if issue := liability_issue(solving_query, text, audit_sources, as_of):
                        # A missing rubric element must not hide a substantive
                        # liability error from the one available repair attempt.
                        current = result["guardrail"].get("grounding_issue")
                        result["guardrail"]["grounding_issue"] = " ".join(
                            dict.fromkeys(filter(None, (issue, current)))
                        )
                if expand and cfg.prefer_verified_civil:
                    if conflict := delivery_conflict(route_query, text):
                        result["guardrail"]["grounding_issue"] = conflict
                if analysis and resolved_mode == ArchetypeMode.VPPL_ELEMENTS:
                    if conflict := vppl_draft_conflict(text, analysis):
                        result["guardrail"]["grounding_issue"] = conflict
                if tort_fallback is not None:
                    cited = {c["article_id"] for c in result["guardrail"]["citations"] if c["verified"]}
                    if not set(analysis.source_ids) <= cited:
                        result["guardrail"].setdefault(
                            "grounding_issue", "Đối chiếu và dẫn căn cứ phát sinh, nguyên tắc và năng lực bồi thường."
                        )
                if qppl is not None and (issue := reward_grounding_issue(qppl, text)):
                    result["guardrail"]["grounding_issue"] = issue
                if qppl is not None and (issue := civil_grounding_issue(qppl, text)):
                    result["guardrail"]["grounding_issue"] = issue
                return result

            expanded_docs: List[RetrievedDoc] = []
            fallback_hits = []
            self_repair_attempted = False
            self_repair_succeeded = False
            answer_source = source
            status = "answer"

            async def _collect_stream(
                messages_in: List[Dict[str, str]],
                *,
                emit_deltas: bool = False,
            ) -> Tuple[str, Optional[Dict[str, Any]]]:
                nonlocal ttft_ms, prompt_tokens, completion_tokens, finish_reason, upstream_done, raw_llm_used
                nonlocal model_attempted, usage_receipts
                if trace:
                    trace.advance("repair" if model_attempted else "generation")
                model_attempted = True
                finish_reason = None
                upstream_done = False
                fsm = ThinkStreamFSM()
                repetition = v3_chat.AnswerRepetition() if trace else None
                repeated = False
                delta_count = 0
                parts: List[str] = []

                def consume(pieces):
                    nonlocal repeated
                    for channel, text in pieces:
                        if channel == "answer":
                            parts.append(text)
                            if emit_deltas:
                                _emit_delta(text)
                            if repetition and repetition.feed(text):
                                repeated = True
                                break

                stream_err: Optional[Dict[str, Any]] = None
                try:
                    timeout = max(0.0, trace.deadline - time.perf_counter()) if trace else None
                    async with asyncio.timeout(timeout):
                        stream_chat = getattr(llm, "stream_v3_chat", llm.stream_chat) if trace else llm.stream_chat
                        if trace:
                            stream = stream_chat(messages=messages_in, temperature=temperature)
                        else:
                            single_tf = (
                                review_mode == ArchetypeMode.TRUE_FALSE
                                and not exam_part
                                and len(solving_query.strip()) <= 450
                                and solving_query.count("?") <= 1
                                and "\n1." not in solving_query
                                and "\n2." not in solving_query
                            )
                            gen_max_tokens = 800 if single_tf else 1400
                            stream = stream_chat(
                                messages=messages_in,
                                temperature=temperature,
                                max_tokens=gen_max_tokens,
                            )
                        async for item in stream:
                            kind = item["type"]
                            if trace and kind == "error":
                                stream_err = {
                                    "type": "error", "code": "LLM_UNAVAILABLE",
                                    "message": "Mô hình tạm thời chưa thể soạn lời giải.",
                                    "retryable": True,
                                }
                                break
                            if kind == "usage":
                                counts = item.get("prompt_tokens"), item.get("completion_tokens")
                                if all(type(count) is int and count >= 0 for count in counts):
                                    prompt_tokens += counts[0]
                                    completion_tokens += counts[1]
                                    usage_receipts += 1
                            elif kind == "finish":
                                finish_reason = item["finish_reason"]
                                upstream_done = item["done"]
                            elif kind == "delta" and item.get("content"):
                                raw_llm_used = True
                                if ttft_ms is None:
                                    ttft_ms = round((time.perf_counter() - started) * 1000.0, 2)
                                    _emit_progress("answering", "Mô hình đang đưa ra câu trả lời...")
                                delta_count += 1
                                consume(fsm.feed(item["content"]))
                                if repeated and delta_count > 1:
                                    # A single RPC delta may still have a terminal usage receipt.
                                    # Stop an actual stream before it consumes the request budget.
                                    if hasattr(stream, "aclose"):
                                        await stream.aclose()
                                    break
                        consume(fsm.flush())
                except (TimeoutError, ConnectionError) as exc:
                    stream_err = {
                        "type": "error",
                        "code": "LLM_TIMEOUT" if isinstance(exc, TimeoutError) else "LLM_UNREACHABLE",
                        "message": "Không nhận được lời giải từ mô hình trong thời hạn.",
                        "retryable": True,
                    }
                except CloudLLMError as exc:
                    stream_err = {
                        "type": "error",
                        "code": exc.code,
                        "message": "Mô hình chưa trả được câu trả lời. Bạn có thể thử lại.",
                        "retryable": exc.retryable,
                    }
                if trace:
                    trace.advance("verification")
                if repeated and not stream_err:
                    return "", {"type": "error", "code": "LLM_REPETITION", "retryable": False}
                return "".join(parts).strip(), stream_err

            if local_reply:
                answer, status = local_reply.answer, local_reply.outcome
                if course_reply and course_reply.emphasis and app.state.tokenizer is not None:
                    from types import SimpleNamespace
                    from .exam_verified import present

                    verified_text, question_label = course_reply.emphasis
                    refined, academic_model = await present(
                        app, SimpleNamespace(label=trace.part_label, question=question_label),
                        {"answer": verified_text, "status": status}, trace,
                    )
                    answer = answer.replace(verified_text, refined, 1)
                    model_attempted = academic_model["model_attempted"]
                    raw_llm_used = model_attempted
                    prompt_tokens = academic_model["prompt_tokens"]
                    completion_tokens = academic_model["completion_tokens"]
                    usage_receipts = academic_model["usage_receipts"]
            elif symbolic is not None and not compose:
                answer = symbolic.answer
                if source == "clarification":
                    status = "clarification"
            elif abstained:
                answer = (
                    _build_abstain_response(bundle)
                    if bundle.abstain.should_abstain
                    else "Chưa xác minh được căn cứ cần thiết để kết luận."
                )
                status = "abstain"
            else:
                guidance = analysis.guidance if analysis and analysis.guidance else ""
                if compose:
                    guidance = symbolic.answer
                    answer_source = "llm"
                def render_messages(context_bundle):
                    llm_messages = build_messages(
                        query=route_query if strict else (solving_query if req.follow_up_mode == "why_true_false" else req.query),
                        mode=review_mode,
                        evidence_bundle=context_bundle,
                        symbolic_anchor=writer_anchor(anchor) if compose else None,
                        history=(
                            [{"role": "user", "content": trusted_context}] if trusted_context
                            else [] if strict
                            else [{"role": m.role, "content": m.content} for m in req.messages]
                        ),
                        separate_untrusted_data=strict,
                        case_guidance="\n".join(filter(None, (
                            guidance, signal_guidance(solving_query, context_bundle.evidence, as_of)
                            if signal_review else "",
                        ))),
                        v3_rubric=trace is not None,
                        conditional_guidance=conditional_guidance,
                    )
                    if compose:
                        llm_messages[0]["content"] += writer_guidance(review_mode.value)
                    if not strict and analysis and analysis.guidance:
                        llm_messages[0]["content"] += "\n\n[KIỂM TRA DỮ KIỆN]\n" + analysis.guidance
                    if scope_kind == "mixed":
                        llm_messages[0]["content"] += (
                            "\n\n[PHẠM VI YÊU CẦU] Chỉ giải đáp phần thuộc Pháp luật Đại cương. "
                            "Nêu ngắn giới hạn đối với phần ngoài môn."
                        )
                    if trace:
                        llm_messages[0]["content"] += REPAIR_GUIDANCE
                        llm_messages[0]["content"] += v3_chat.study_exercise_guidance(
                            context_bundle.evidence, removed_exercises,
                        )
                        llm_messages[0]["content"] += v3_chat.study_guidance(review_mode.value, solving_query, as_of)
                        if v3_chat.study_only(review_mode.value, context_bundle.evidence):
                            llm_messages[0]["content"] += (
                                "\nBài này chỉ có học liệu. Không dẫn số điều, khoản hoặc điểm, kể cả khi "
                                "học liệu có nhắc đến chúng. Giải thích nguyên tắc bằng lời của mình. "
                                "Nếu đề cần căn cứ pháp lý cụ thể, nêu rõ phần còn phải đối chiếu. "
                            )
                        else:
                            llm_messages[0]["content"] += "Dẫn đúng điều, khoản và tên luật. "
                        llm_messages[0]["content"] += (
                            "Khi dùng học liệu, ghi nguyên mã nguồn "
                            "đã cấp ngay sau ý được căn cứ đó giải thích. "
                            "Giữ nguyên điều kiện và ngoại lệ, nêu rõ các giả định."
                        )
                        llm_messages[0]["content"] += v3_chat.required_citation_guidance(
                            context_bundle.evidence, required_ids, reference_ids,
                        )
                        llm_messages[0]["content"] += v3_chat.supporting_citation_guidance(
                            context_bundle.evidence, question=solving_query, mode=review_mode,
                            as_of=as_of, required=reference_ids,
                            topic_ids=context_bundle.telemetry.get("selected_study_topic_ids", ()),
                        )
                        if question.assumptions:
                            data = json.loads(llm_messages[-1]["content"])
                            data["gia_dinh"] = list(question.assumptions)
                            llm_messages[-1]["content"] = encode_prompt_data(data)
                    return llm_messages

                if trace:
                    trace.advance("packing")
                    packed_sources, removed_exercises = v3_chat.study_examples_for_writer(
                        review_mode.value, solving_query, model_bundle.evidence,
                    )
                    if removed_exercises:
                        model_bundle = model_bundle.model_copy(update={"evidence": packed_sources})
                    try:
                        packed = await _run_blocking(
                            pack_evidence, app.state.tokenizer, model_bundle,
                            required_ids=reference_ids, render=render_messages, reserve_tokens=2048,
                            context_for_model=lambda docs, citations: v3_chat.study_context_for_model(
                                review_mode.value, docs, citations,
                            ),
                            solver_law_ids=(
                                {c["article_id"] for c in anchor_refs["citations"]
                                 if c.get("verified") and c.get("article_id")}
                                if compose and anchor is not None else ()
                            ),
                        )
                        model_bundle = packed.bundle
                        trace.coverage.update(packed.coverage())
                        trace.coverage["packed"] = len(packed.kept_ids)
                        llm_messages = packed.messages
                    except PackingError as exc:
                        trace.prompt_blocked = exc.code
                        trace.coverage["missing_ids"] = list(exc.missing_ids)
                        llm_messages = []
                else:
                    llm_messages = render_messages(model_bundle)
                if not trace and academic and scope_kind in {"default","natural_evidence","linked_followup"}:
                    from .textbook298 import GUIDE, Unavailable
                    try:
                        book_material = academic_only or await _run_blocking(textbook298.select, solving_query)
                    except Unavailable:
                        book_material = []
                    if book_material:
                        data = json.loads(llm_messages[-1]["content"])
                        data["hoc_lieu_298"] = [{"doc_id":m["doc_id"], "text":t} for m,t in book_material]
                        llm_messages[-1]["content"] = encode_prompt_data(data)
                        llm_messages[0]["content"] += GUIDE
                        if academic_only:
                            llm_messages[0]["content"] += " Chỉ giải thích khái niệm. Không viện dẫn điều luật hoặc kết luận hiệu lực."
                if trace and trace.prompt_blocked:
                    fallback_reason = trace.prompt_blocked
                    candidate = ""
                else:
                    _emit_progress("analyzing", "Mô hình đang phân tích và đối chiếu điều luật...")
                    candidate, error = await _collect_stream(
                        llm_messages,
                        emit_deltas=(progress_queue is not None and not trace),
                    )

                if trace and trace.prompt_blocked:
                    status = "fallback"
                elif error and error.get("code") == "LLM_REPETITION":
                    status, fallback_reason, error = "fallback", "repetition", None
                elif error is not None:
                    answer_source = "unavailable"
                    status = "error"
                elif finish_reason == "length":
                    status = "truncated"
                elif not upstream_done or finish_reason != "stop":
                    status = "error"
                    error = {
                        "type": "error",
                        "code": "LLM_INCOMPLETE_STREAM",
                        "message": "Luồng câu trả lời kết thúc trước khi được xác nhận.",
                        "retryable": True,
                    }
                elif not candidate:
                    status = "empty"
                elif book_material and textbook298.copies_reference(candidate, book_material):
                    status = 'fallback'
                elif strict and contains_message_control(candidate):
                    status = "fallback"
                else:
                    audit_res = audit_answer(candidate, expand=True)
                    guardrail = audit_res["guardrail"]
                    audited_candidate_stage = "draft"
                    expanded_docs = audit_res.get("expanded_docs", [])
                    invalid_reference = guardrail["verified_count"] < guardrail["total_citations"]
                    missing_reference = bundle.abstain.has_exact_hit and not guardrail["total_citations"]
                    contradicted = guardrail.get("claim_entailment") == "CONTRADICTED"
                    if cfg.model_first and not guardrail.get("grounding_issue"):
                        from VietLawAssist_Cloud_V2.backend.guided_repair import inspect_answer_defects
                        m1_check = inspect_answer_defects(
                            candidate,
                            mode=review_mode.value,
                            store=store,
                            symbolic_anchor=anchor,
                            abstained=abstained,
                        )
                        if m1_check["barem_issues"]:
                            guardrail["grounding_issue"] = " ".join(m1_check["barem_issues"])
                    elif review_mode == ArchetypeMode.VPPL_ELEMENTS and not guardrail.get("grounding_issue"):
                        from VietLawAssist_Cloud_V2.backend.guided_repair import inspect_answer_defects
                        vppl_check = inspect_answer_defects(candidate, mode=review_mode.value, store=store)
                        if vppl_check["barem_issues"]:
                            guardrail["grounding_issue"] = " ".join(vppl_check["barem_issues"])

                    if invalid_reference or missing_reference or contradicted or guardrail.get("grounding_issue"):
                        record_rejection("draft", guardrail)
                        bad_refs = ", ".join(guardrail.get("unverified_citations", []))
                        _emit_progress("verifying", "Đang kiểm tra và chuẩn hóa trích dẫn điều luật...")
                        repair_detail = " ".join(filter(None, (bad_refs, guardrail.get("grounding_issue"))))
                        repair_detail = repair_detail or "trích dẫn mâu thuẫn hoặc thiếu căn cứ"
                        allowed_titles = "; ".join(
                            f"{d.law_code} Điều {d.article_number}"
                            for d in (model_bundle.evidence if trace or compose else evidence)
                            if d.doc_type == "article" and d.article_number
                        ) or "chỉ dùng các điều luật có trong ngữ cảnh"
                        repair_messages = [
                            *llm_messages,
                            {"role": "assistant", "content": candidate},
                            {
                                "role": "user",
                                "content": (
                                    f"Bản nháp trên có lỗi kiểm chứng căn cứ. {repair_detail} "
                                    f"Hãy viết lại câu trả lời ngắn gọn, chính xác, tuyệt đối không bịa điều luật ngoài danh sách: {allowed_titles}. "
                                    "Nếu thiếu căn cứ, hãy nêu rõ phần không thể khẳng định."
                                ),
                            },
                        ]
                        if strict:
                            # Keep the first prompt intact. For a verified calculation, rewrite
                            # from the checked facts instead of repeating a rejected derivation.
                            rewrite = bool(
                                trace and compose and anchor and anchor.get("status") == "VERIFIED"
                                and review_mode in {ArchetypeMode.CRIMINAL_AGE, ArchetypeMode.CIVIL_INHERIT}
                            )
                            restart_exam = trace is not None and review_mode in {
                                ArchetypeMode.QHPL_STRUCTURE, ArchetypeMode.VPPL_ELEMENTS,
                            }
                            study_restart = ""
                            if trace and not rewrite and not restart_exam:
                                study_restart = v3_chat.study_repair_from_evidence(
                                    mode=review_mode.value, question=solving_query, draft=candidate,
                                    issue=guardrail.get("grounding_issue"), allowed_titles=allowed_titles,
                                    sources=model_bundle.evidence, required=reference_ids,
                                    removed_exercises=removed_exercises, invalid_reference=invalid_reference,
                                )
                            law_restart = ""
                            if trace and invalid_reference and not (study_restart or rewrite or restart_exam):
                                law_restart = v3_chat.partial_law_retry(review_mode.value, guardrail, allowed_titles)
                            if law_restart:
                                correction = law_restart + v3_chat.study_repair_reminder(
                                    model_bundle.evidence, reference_ids,
                                )
                                if guardrail.get("grounding_issue"):
                                    correction += " " + guardrail["grounding_issue"]
                            elif study_restart:
                                correction = study_restart
                            elif restart_exam:
                                correction = v3_chat.exam_repair_from_evidence(
                                    review_mode.value,
                                    issue=guardrail.get("grounding_issue"),
                                    citation_issue=invalid_reference or missing_reference or contradicted,
                                    allowed_titles=allowed_titles,
                                    sources=model_bundle.evidence,
                                    required=reference_ids,
                                )
                                if review_mode == ArchetypeMode.VPPL_ELEMENTS:
                                    if timeline := property_timeline_guidance(solving_query):
                                        correction += " " + timeline
                            elif rewrite:
                                feedback = guardrail.get("grounding_issue") or "Kiểm tra lại các căn cứ."
                                correction = (
                                    "Viết lại từ du_kien_doi_chieu và ket_qua_bo_giai trong tin đầu. "
                                    "Giữ đúng kết quả và giải thích từng bước. "
                                    f"{feedback} Chỉ viện dẫn căn cứ đã cấp trong bài."
                                )
                            else:
                                correction = repair_messages[-1]["content"]
                                if trace:
                                    correction += v3_chat.study_repair_reminder(model_bundle.evidence, reference_ids)
                            repair_messages = [
                                *llm_messages,
                                {"role": "user", "content": encode_prompt_data({
                                    "cau_hoi": route_query,
                                    "ban_nhap_can_sua": "" if rewrite or restart_exam or study_restart or law_restart else candidate,
                                    "yeu_cau_doi_chieu": correction,
                                })},
                            ]
                        repair_block = None
                        if trace:
                            try:
                                if count_prompt_tokens(app.state.tokenizer, repair_messages) + 2048 > 8192:
                                    repair_block = "repair_token_budget"
                            except PackingError as exc:
                                repair_block = exc.code
                            if trace.deadline - time.perf_counter() < 1.0:
                                repair_block = "repair_deadline"
                        if repair_block:
                            fallback_reason = repair_block
                            status = "fallback"
                            repaired_candidate, repair_err = "", None
                        else:
                            self_repair_attempted = True
                            repaired_candidate, repair_err = await _collect_stream(repair_messages)
                        if (repair_err is None and upstream_done and finish_reason == "stop" and repaired_candidate
                                and not (book_material and textbook298.copies_reference(repaired_candidate, book_material))
                                and not (strict and contains_message_control(repaired_candidate))):
                            repaired_audit = audit_answer(repaired_candidate, expand=True)
                            guardrail = repaired_audit["guardrail"]
                            audited_candidate_stage = "repair"
                            expanded_docs = repaired_audit.get("expanded_docs", [])
                            r_invalid = guardrail["verified_count"] < guardrail["total_citations"]
                            r_missing = bundle.abstain.has_exact_hit and not guardrail["total_citations"]
                            r_contra = guardrail.get("claim_entailment") == "CONTRADICTED"
                            if not (r_invalid or r_missing or r_contra or guardrail.get("grounding_issue")):
                                self_repair_succeeded = True
                                answer = repaired_candidate
                                answer_source = "llm_repaired"
                            else:
                                record_rejection("repair", guardrail)
                                status = "fallback"
                        else:
                            status = "fallback"
                            if repair_block:
                                pass
                            elif repair_err:
                                repair_timed_out = repair_err["code"] == "LLM_TIMEOUT"
                                fallback_reason = failure_reason(repair_err, status)
                            elif not upstream_done or finish_reason != "stop":
                                fallback_reason = "incomplete"
                            elif not repaired_candidate:
                                fallback_reason = "empty"
                    else:
                        answer = candidate
                answer = re.sub(r"\[([^\]]+)\]\(SYMBOLIC_ANCHOR\)", r"\1", answer)

                if cfg.model_first and status != "answer" and not fallback_reason:
                    fallback_reason = failure_reason(error, status)
                if compose and status != "answer":
                    # Never send the rejected candidate, its citations, or a stale error to the client.
                    answer, answer_source, status = symbolic.answer, source, "answer"
                    guardrail = rule_audit
                    expanded_docs = []
                    error = None
                    fallback_used = True
                    final_qppl_audit = None
                if status == "fallback" and tort_fallback is not None:
                    expanded_docs = []
                    status, answer_source, answer = "answer", "evidence_rule", analysis.answer
                    guardrail = tort_fallback
                repair_rejected = audited_candidate_stage == "repair"
                signal_repair_timed_out = signal_review and repair_timed_out and audited_candidate_stage == "draft"
                if (status == "fallback" and (signal_review or gift_review) and self_repair_attempted
                        and (repair_rejected or signal_repair_timed_out) and not symbolic and not analysis):
                    # A verified derivation can follow a rejected repair, or a confirmed
                    # repair timeout for the restricted traffic case. Audit against packed sources.
                    if signal_review:
                        alternative = signal_fallback(solving_query, model_bundle.evidence, as_of)
                        expected = {"TTATGTDB2024_D11", "XLVPHC2012_D2"}
                    else:
                        alternative = gift_fallback(solving_query, model_bundle.evidence, as_of)
                        expected = GIFT_LAWS
                    if alternative:
                        checked = audit_answer(alternative, expand=True)["guardrail"]
                        cited = {c["article_id"] for c in checked["citations"] if c["verified"]}
                        if (cited == expected and checked["verified_count"] == checked["total_citations"]
                                and checked["claim_entailment"] != "CONTRADICTED"
                                and not checked.get("grounding_issue")):
                            status, answer_source, answer = "answer", "evidence_rule", alternative
                            expanded_docs = []
                            guardrail = checked
                            gift_used = gift_review
                if (
                    status == "fallback" and trace and strict and review_mode == ArchetypeMode.TRUE_FALSE
                    and self_repair_attempted and repair_rejected and not symbolic and not analysis
                    and guardrail["claim_entailment"] != "CONTRADICTED"
                    and (
                        sublease_citation_error(guardrail["citations"], model_bundle.evidence)
                        or sublease_loan_issue(repaired_candidate)
                    )
                ):
                    decision = sublease_decision(solving_query, model_bundle.evidence, as_of)
                    if decision and indexed_sources_match(store, decision.required_sources):
                        alternative = decision.render(counterexample=True)
                        checked = audit_answer(alternative, expand=True)["guardrail"]
                        if (
                            checked["verified_count"] == checked["total_citations"] == 1
                            and checked["citations"][0]["article_id"] == "BLDS2015_D475"
                            and checked["claim_entailment"] != "CONTRADICTED"
                            and not checked.get("grounding_issue")
                        ):
                            status, answer_source, answer = "answer", "evidence_rule", alternative
                            expanded_docs = []
                            guardrail = checked


                if status == "fallback" and qppl is not None:
                    expanded_docs = []
                    if qppl.outcome == "answer" and qppl_scope_matches:
                        proposed_audit = audit_answer(qppl.answer)["guardrail"]
                        citation_coverage_ok = (
                            proposed_audit["total_citations"] == 0 if qppl.classroom is not None else
                            proposed_audit["total_citations"] > 0
                            and proposed_audit["verified_count"] == proposed_audit["total_citations"]
                        )
                        if (
                            citation_coverage_ok
                            and proposed_audit["claim_entailment"] != "CONTRADICTED"
                            and not proposed_audit.get("grounding_issue")
                            and matches_exact_qppl_answer(solving_query, bundle.evidence, qppl.answer)
                        ):
                            status, answer_source, answer = "answer", "evidence_rule", qppl.answer
                            final_qppl_audit = proposed_audit
                    elif qppl.outcome == "clarification":
                        status, answer_source, answer = "clarification", "clarification", qppl.answer
                        missing_fields[:] = [qppl.reason]

                if (
                    not strict
                    and status == "fallback"
                    and not compose
                    and guardrail.get("claim_entailment") != "CONTRADICTED"
                    and not guardrail.get("grounding_issue")
                    and guardrail.get("verified_count", 0) < guardrail.get("total_citations", 0)
                ):
                    base_text = (repaired_candidate or candidate or "").strip()
                    if base_text:
                        from .guided_repair import sanitize_unverified_citations

                        sanitized_text, _removed = sanitize_unverified_citations(base_text, store)
                        if sanitized_text and len(sanitized_text) >= 120:
                            sanitized_audit_res = audit_answer(sanitized_text, expand=True)
                            sanitized_guardrail = sanitized_audit_res["guardrail"]
                            if (
                                sanitized_guardrail.get("verified_count", 0) == sanitized_guardrail.get("total_citations", 0)
                                and sanitized_guardrail.get("claim_entailment") != "CONTRADICTED"
                                and not sanitized_guardrail.get("grounding_issue")
                            ):
                                status = "answer"
                                answer = sanitized_text
                                answer_source = "llm_sanitized"
                                guardrail = sanitized_guardrail
                                expanded_docs = sanitized_audit_res.get("expanded_docs", [])

                if status not in {"answer", "clarification"}:
                    if status != "error":
                        answer_source = "evidence_only"
                    elif trace:
                        answer_source = "unavailable"
                    expanded_docs = []
                    if trace and answer_source == "evidence_only":
                        references = v3_chat.fallback_references(
                            bundle, question=solving_query, mode=resolved_mode, as_of=as_of,
                        )
                        sources = [doc.title for doc in references]
                        fallback_hits = [doc.doc_id for doc in references if doc.doc_type == "article"]
                    else:
                        sources = [doc.title for doc in bundle.evidence[:3]]
                    answer = "Chưa kiểm chứng được câu trả lời đầy đủ."
                    if sources:
                        answer += "\n\nNguồn có thể đối chiếu:\n" + "\n".join(f"- {title}" for title in sources)

            if qppl is not None:
                if status == "answer" and answer_source in {"llm", "llm_repaired"}:
                    # Only an accepted LLM answer keeps the audit and expansion of its own text.
                    final_qppl_audit = guardrail
                if final_qppl_audit is None:
                    final_qppl_audit = audit_answer(answer)["guardrail"]
                guardrail = {
                    **final_qppl_audit,
                    "audit_target": "final_answer",
                    "citation_scope": "corpus_references",
                }
            elif guardrail is not None and (
                signal_review or gift_used or resolved_mode == ArchetypeMode.TRUE_FALSE or tort_fallback is not None
            ):
                guardrail = {
                    **guardrail,
                    "audit_target": "final_answer" if status == "answer" else "rejected_candidate",
                    "candidate_stage": "rule" if answer_source == "evidence_rule" else audited_candidate_stage,
                }

            if strict and scope_kind == "mixed" and status == "answer":
                answer += "\n\n" + (
                    "Phần yêu cầu còn lại nằm ngoài phạm vi môn Pháp luật đại cương."
                    if trace else STRICT_REFUSAL.answer
                )

            if trace and not exam_part:
                trace.advance("saving")
            total_ms = round((time.perf_counter() - started) * 1000.0, 2)
            generated_sec = max((total_ms - (ttft_ms or 0.0)) / 1000.0, 0.001)
            telemetry = {
                "raw_llm_used": raw_llm_used,
                "abstain_short_circuited": abstained,
                "ttft_ms": ttft_ms or 0.0,
                "first_answer_ms": total_ms,
                "total_ms": total_ms,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                **({"usage_receipts": usage_receipts} if trace else {}),
                "eval_tps": round(completion_tokens / generated_sec, 2),
                "temperature": temperature,
                "mode": resolved_mode.value,
                "answer_source": answer_source,
                "outcome": status,
                "finish_reason": finish_reason,
                "extraction_missing_fields": missing_fields,
                "self_repair_attempted": self_repair_attempted,
                "self_repair_succeeded": self_repair_succeeded,
                **({"case_analysis": analysis.reason, "case_sources": list(analysis.source_ids)}
                   if analysis else {}),
                **({"qppl_evidence_status": qppl.reason} if qppl is not None else {}),
                "expanded_citations_count": guardrail.get("expanded_count", 0) if guardrail else 0,
            }
            model_info = {}
            if cfg.model_first:
                fallback_used = fallback_used or bool(
                    model_attempted and status == "answer" and answer_source in {"symbolic", "evidence_rule"}
                )
                model_info = {
                    "model_attempted": model_attempted,
                    "model_fallback": fallback_used,
                    "model_fallback_reason": (fallback_reason or "rejected") if fallback_used else None,
                }
                if trace:
                    model_info.update(trace.metadata(
                        cfg, attempted=model_attempted,
                        repaired=academic_model["repaired"] if academic_model else self_repair_succeeded,
                        fallback=(academic_model["fallback_reason"] if academic_model and academic_model["model_fallback"]
                                  else fallback_reason if status != "answer" or fallback_used else None),
                        eligible=academic_model["model_eligible"] if academic_model else compose or source == "llm",
                        source=answer_source,
                    ))
                    if academic_model:
                        model_info.update(
                            model_fallback=academic_model["model_fallback"],
                            model_fallback_reason=academic_model.get("fallback_reason"),
                            model_contribution=academic_model.get("model_contribution"),
                        )
                telemetry.update(model_info)
            if pending is not None:
                telemetry["inheritance_pending"] = pending
            if guardrail is not None:
                telemetry["guardrail"] = guardrail
            if rejected_draft_audits:
                telemetry["rejected_draft_audits"] = rejected_draft_audits
            if not exam_part:
                tracker.record_chat(raw_llm_used=raw_llm_used, ttft_ms=ttft_ms, abstained=abstained)
            final_provenance = {
                **provenance_payload, **model_info, "answer_source": answer_source, "user_turn_id": user_turn_id,
            }
            if trace:
                if fallback_hits:
                    # Keep the raw retrieval ranks for audit. Open the controlling laws first.
                    hit_by_id = {hit["doc_id"]: hit for hit in statutory_hits}
                    final_provenance["statutory_hits"] = [
                        *[hit_by_id[key] for key in fallback_hits],
                        *[hit for hit in statutory_hits if hit["doc_id"] not in fallback_hits],
                    ]
                academic_meta = bundle.telemetry.get("academic_citations", {})
                final_provenance["textbook_hits"] = [
                    {**hit, **academic_meta.get(hit["doc_id"], {})} for hit in textbook_hits
                ]
            if textbook298 is not None:
                from .textbook298 import Unavailable
                supported = status == "answer" and answer_source in {"llm","llm_repaired"}
                try:
                    final_provenance["textbook298"] = await _run_blocking(
                        textbook298.trace, book_material, answer if supported else "")
                except Unavailable:
                    final_provenance["textbook298"] = textbook298.trace(book_material,"")
            verified_citations = (
                anchor_refs["citations"] if verified_inheritance is not None and not (
                    compose and answer_source in {"llm", "llm_repaired"}
                )
                else (guardrail or {}).get("citations", ()) if status == "answer" else ()
            )
            source_ids = sorted({c["article_id"] for c in verified_citations
                                 if c.get("verified") and c.get("article_id")})
            calculation = "none"
            if symbolic is not None and symbolic.inheritance_progress is not None:
                calculation = "partial"
            elif anchor is not None:
                calculation = "partial" if anchor.get("status") in {"PARTIAL_EXTRACTION", "CONDITIONAL"} else "complete"
                if strict or anchor.get("status") == "CONDITIONAL":
                    final_provenance["symbolic_proof"] = anchor
            final_provenance["verified_parts"] = {"source_ids": source_ids, "symbolic_calculation": calculation}
            course_refs = []
            if course_reply is not None and status == "answer":
                course_refs = [doc.doc_id for doc in course_reply.documents]
            if course_id and status == "answer" and (answer_source == "evidence_rule" or compose):
                course_refs = [course_id]
            if trace and status == "answer" and (
                answer_source in {"llm", "llm_repaired"}
                or ((signal_review or gift_used) and answer_source == "evidence_rule")
            ):
                # Count only study passages actually cited in the final, verified answer.
                study_refs, _ = v3_chat.check_study_references(answer, model_bundle.evidence)
                course_refs.extend(study_refs)
            if course_refs:
                final_provenance["verified_parts"]["textbook_ids"] = list(dict.fromkeys(course_refs))
            if expanded_docs:
                expanded_hits = [
                    _doc_to_provenance_hit(d, idx, as_of)
                    for idx, d in enumerate(expanded_docs, start=len(bundle.evidence) + 1)
                ]
                final_provenance["expanded_evidence"] = expanded_hits
                telemetry["expanded_evidence"] = expanded_hits
                if strict:
                    final_provenance["statutory_hits"] = [*statutory_hits, *expanded_hits]
            available_docs = [*evidence, *expanded_docs]
            final_provenance["claim_links"] = claim_links(answer, list(verified_citations), available_docs)
            if as_of is not None:
                if symbolic is not None and symbolic.inheritance_progress is not None and anchor is None:
                    final_provenance["symbolic_proof"] = symbolic.inheritance_progress
                warnings = review_warnings(
                    outcome=status, source=answer_source, source_ids=source_ids, docs=available_docs,
                    as_of=as_of, scope=scope_kind, guardrail=guardrail, missing_fields=missing_fields,
                    calculation=calculation, verified_textbook=bool(final_provenance["verified_parts"].get("textbook_ids")),
                )
                if trace and req.as_of is None and resolved_mode == ArchetypeMode.CIVIL_INHERIT:
                    from VietLawAssist_Cloud_V2.rag.unified import estate_reference_year
                    reference_year = estate_reference_year(req.query if inherited_day else solving_query)
                    if reference_year and reference_year == as_of.year:
                        warnings.append(
                            f"Đề chỉ nêu năm {reference_year}. Ngày {as_of:%d/%m/%Y} là mốc tra cứu văn bản. "
                            "Cần biết ngày mất thực tế nếu có thay đổi pháp luật trong năm."
                        )
                if trace and (final_provenance.get("statutory_hits") or expanded_docs):
                    final_provenance.update(v3_chat.legal_freshness(retriever.legal, as_of))
                final_provenance["warnings"] = warnings
                telemetry["warnings"] = warnings
                if callable(getattr(llm, "queue_ms", None)):
                    telemetry["model_queue_ms"] = llm.queue_ms()
                telemetry["as_of"] = as_of.isoformat()
                if "symbolic_proof" in final_provenance:
                    telemetry["symbolic_proof"] = final_provenance["symbolic_proof"]
            if req.follow_up_mode == "why_true_false" and status != "answer":
                prior_prov = (why_prior_turn or {}).get("provenance") or {}
                prior_qs = prior_prov.get("quick_summary") or {}
                prior_verdict = prior_qs.get("verdict") or "Kết luận ở lượt trước"
                basis_list = prior_qs.get("legal_basis") or [
                    h.get("doc_id") for h in (final_provenance.get("statutory_hits") or []) if h.get("doc_id")
                ][:4]
                basis_text = ", ".join(basis_list) if basis_list else "các căn cứ pháp lý đã trích xuất trong kho"
                answer = (
                    f"### 1. Mấu chốt pháp lý quyết định kết luận\n"
                    f"- Kết luận hiện tại: **{prior_verdict}**.\n"
                    f"- Điểm quyết định dựa trực tiếp vào: {basis_text}.\n\n"
                    f"### 2. Điều kiện đảo ngược kết luận\n"
                    f"- Nếu thay đổi dữ kiện cốt lõi (như độ tuổi, lỗi, năng lực hành vi, di chúc hợp pháp hoặc người thừa kế thuộc Điều 644 BLDS 2015), điều kiện áp dụng quy phạm sẽ chuyển sang trường hợp khác và kết luận có thể đảo ngược.\n\n"
                    f"### 3. Phản ví dụ ngắn\n"
                    f"- Bạn có thể bấm **Thử đổi dữ kiện (What-if)** ngay bên dưới để thay trực tiếp một dữ kiện (tuổi, tài sản, di chúc, lỗi) và đối chiếu bảng Trước → Sau."
                )
                status = "answer"
                error = None
                answer_source = "why_guided_fallback"
                final_provenance["claim_links"] = claim_links(answer, list(verified_citations), available_docs)
            from VietLawAssist_Cloud_V2.backend.guided_repair import strip_malformed_citation_artifacts
            if answer:
                answer = strip_malformed_citation_artifacts(answer)
            final_provenance["quick_summary"] = build_quick_summary(
                answer, resolved_mode.value, final_provenance, anchor or final_provenance.get("symbolic_proof"),
            )
            turn_id = None if exam_part else s_store.append_turn(
                session_id, "assistant", answer, mode=resolved_mode.value,
                provenance=final_provenance, telemetry=telemetry,
            )
            final_provenance["assistant_turn_id"] = turn_id
            telemetry["turn_id"] = turn_id
            telemetry["final_provenance"] = final_provenance
            return {
                "session_id": session_id,
                "turn_id": turn_id,
                "mode": resolved_mode.value,
                "provenance": final_provenance,
                "symbolic_anchor": anchor,
                "think": "",
                "answer": answer,
                "telemetry": telemetry,
            }, error

        if trace:
            return await finish_reply()

        if not req.stream:
            payload, error = await finish_reply()
            if error is not None:
                response.status_code = 503
                payload["error"] = error
                payload["detail"] = error["message"]
            return payload

        async def event_stream() -> AsyncIterator[str]:
            if not defer_provenance:
                initial = provenance_payload
                if compose:
                    initial = {**provenance_payload, "answer_source": "llm"}
                yield _sse_line({"type": "provenance", "data": initial})
            if anchor is not None:
                yield _sse_line({"type": "symbolic_anchor", **anchor})
            if compose or source == "llm":
                # Stream progress and verified non-think deltas immediately; final `answer` commits audited text.
                yield _sse_line({
                    "type": "progress",
                    "data": {
                        "stage": "retrieval",
                        "message": "Đang truy xuất kho dữ liệu pháp luật...",
                        "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 2),
                    },
                })
                p_queue: asyncio.Queue = asyncio.Queue()
                task = asyncio.create_task(finish_reply(p_queue))
                try:
                    while not task.done():
                        get_task = asyncio.create_task(p_queue.get())
                        done, pending_tasks = await asyncio.wait(
                            (task, get_task),
                            timeout=SSE_KEEPALIVE_SECONDS,
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        if get_task in done:
                            item = get_task.result()
                            yield _sse_line(item if isinstance(item, dict) and "type" in item else {"type": "progress", "data": item})
                        else:
                            get_task.cancel()
                            await asyncio.gather(get_task, return_exceptions=True)
                            if not done:
                                yield ": pending\n\n"
                        while not p_queue.empty():
                            item = p_queue.get_nowait()
                            yield _sse_line(item if isinstance(item, dict) and "type" in item else {"type": "progress", "data": item})
                    payload, error = task.result()
                finally:
                    if not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
            else:
                payload, error = await finish_reply()
            if defer_provenance:
                yield _sse_line({"type": "provenance", "data": payload["provenance"]})
            if error is not None:
                yield _sse_line(error)
            yield _sse_line({"type": "answer", "content": payload["answer"]})
            yield _sse_line({"type": "telemetry", "data": payload["telemetry"]})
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

    @app.get("/api/v1/chat/session/{session_id}/status", tags=["Chat"])
    async def get_session_status(session_id: str, request: Request, response: Response) -> Dict[str, Any]:
        headers = {"Cache-Control": "no-store"}
        if not _can_read_status(session_id, request):
            raise HTTPException(403, "Không có quyền xem trạng thái phiên.", headers=headers)
        response.headers.update(headers)
        tail = app.state.session_store.session_tail(session_id)
        pending = active_chats[session_id] > 0
        state = "missing"
        if pending:
            state = "pending"
        elif tail:
            state = "complete" if tail[1] == "assistant" else "interrupted"
        return {"exists": tail is not None, "last_turn_id": tail[0] if tail else None,
                "pending": pending, "state": state}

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

    def _format_search_response(bundle: EvidenceBundle, *, day: Optional[date] = None) -> Dict[str, Any]:
        results = [_doc_to_provenance_hit(d, i, day) for i, d in enumerate(bundle.evidence, start=1)]
        if day is not None:
            for row in results:
                if row["doc_type"] == "article":
                    row["as_of"] = day.isoformat()
        return {
            "query": bundle.query,
            "mode": bundle.mode.value,
            "corpus_sha256": bundle.corpus_sha256,
            "abstain": bundle.abstain.model_dump(mode="json"),
            "missing_citations": bundle.missing_citations,
            "latency_ms": bundle.telemetry.get("latency_ms", {}).get("total", 0.0),
            "sparse_engine": "SQLite FTS5 (unicode61 remove_diacritics 0)",
            "dense_engine": "BAAI/bge-m3" if not bundle.telemetry.get("dense_degraded") else "FTS5-Only (Neural Off)",
            "results": results,
        }

    def _dated_catalog():
        return getattr(getattr(app.state, "unified_rag", None), "legal", None)

    def _fill_dated_search(bundle: EvidenceBundle, dated, query: str, day: date, top_k: int) -> EvidenceBundle:
        # The portal ranks its current projection first. The dated index can
        # also find terms that are unique to an older or newly effective text.
        if len(bundle.evidence) >= top_k or bundle.missing_citations:
            return bundle
        if bundle.abstain.reason == AbstainReason.ABSTAIN_OUT_OF_CORPUS_LAW:
            return bundle
        documents = {doc.doc_id: doc for doc in bundle.evidence}
        for hit in dated.search(query, day, limit=top_k):
            key = hit["master_id"]
            if key not in documents and (doc := dated.get_article(key, day)) is not None:
                documents[key] = doc
            if len(documents) >= top_k:
                break
        return bundle.model_copy(update={"evidence": list(documents.values())})

    async def _search(query: str, top_k: int, as_of: Optional[date]) -> Dict[str, Any]:
        app.state.metrics.record_search()
        dated = _dated_catalog()
        if dated is not None:
            unified = app.state.unified_rag
            try:
                day = unified.resolve_as_of(query, as_of)
            except UnclearEventDate as exc:
                return _format_search_response(EvidenceBundle(
                    query=query, mode=ArchetypeMode.AUTO, corpus_sha256=unified.store.corpus_sha256,
                    abstain=AbstainDecision(should_abstain=True, reason=AbstainReason.ABSTAIN_EVENT_DATE,
                                            message_vi=str(exc)),
                ))
            bundle = await _run_blocking(unified.retrieve, query, as_of=day,
                                         top_k=min(top_k, unified.candidate_limit))
            bundle = await _run_blocking(_fill_dated_search, bundle, dated, query, day, top_k)
            return {
                **_format_search_response(bundle, day=day), "as_of": day.isoformat(),
                **v3_chat.legal_freshness(dated, day),
            }
        bundle = await _run_blocking(app.state.rag_pipeline.retrieve, query, top_k=top_k)
        return _format_search_response(bundle)

    @app.post("/api/v1/search", tags=["Search"])
    async def search_post(req: SearchRequest) -> Dict[str, Any]:
        return await _search(req.query, req.top_k, req.as_of)

    @app.get("/api/v1/search", tags=["Search"])
    async def search_get(
        q: str = Query(..., min_length=1),
        top_k: int = Query(5, ge=1, le=50),
        dense_mode: str = Query("auto"),
        as_of: Optional[date] = Query(None),
    ) -> Dict[str, Any]:
        return await _search(q, top_k, as_of)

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
        as_of: Optional[date] = Query(None),
    ) -> Dict[str, Any]:
        dated = _dated_catalog()
        if dated is not None:
            day = as_of or vietnam_today()
            total, rows = await _run_blocking(dated.list_articles, day, law_code=law_code, q=q, limit=limit, offset=offset)
            items = [{
                **row, "article_id": row["id"], "as_of": day.isoformat(),
                **legal_fields(CorpusStore._row_to_article(row), day),
            } for row in rows]
            return {
                "total": total, "limit": limit, "offset": offset, "as_of": day.isoformat(),
                "items": items, **v3_chat.legal_freshness(dated, day),
            }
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
                   title, content, chapter, is_active, effective_date, source_doc,
                   verification_status, verification_source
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
    async def corpus_article_by_id(article_id: str, as_of: Optional[date] = Query(None)) -> Dict[str, Any]:
        dated = _dated_catalog()
        if dated is not None:
            day = as_of or vietnam_today()
            doc = await _run_blocking(dated.get_article, article_id, day)
            if doc is None:
                raise HTTPException(status_code=404, detail=f"Article not found: {article_id}")
            return {
                "id": doc.doc_id, "article_id": doc.doc_id, "law_code": doc.law_code,
                "law_name": doc.law_name, "article_number": doc.article_number, "title": doc.title,
                "chapter": doc.chapter, "content": doc.content, "as_of": day.isoformat(),
                **legal_fields(doc, day), **v3_chat.legal_freshness(dated, day),
            }
        store: CorpusStore = app.state.corpus_store
        row = store._conn.execute(
            """
            SELECT id, id AS article_id, law_code, law_name, article_number,
                   title, content, chapter, is_active, effective_date, source_doc,
                   verification_status, verification_source
            FROM articles WHERE id = ?
            """,
            (article_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail=f"Article not found: {article_id}")
        article = dict(row)
        if cfg.strict_study_scope:
            as_of = vietnam_today()
            article.update(legal_fields(store._row_to_article(row), as_of), as_of=as_of.isoformat())
        return article

    @app.get("/api/v1/corpus/lookup", tags=["Corpus"])
    async def corpus_lookup(
        article_number: int = Query(..., ge=1, le=2500),
        law_code: Optional[str] = Query(None),
        clause_number: Optional[str] = Query(None, pattern=r"^[0-9]{1,4}[A-Za-zĐđ]?$"),
        context: Optional[str] = Query(None),
        as_of: Optional[date] = Query(None),
        point: Optional[str] = Query(None, pattern=r"^[A-Za-zĐđ]$"),
    ) -> Dict[str, Any]:
        store: CorpusStore = app.state.corpus_store
        lc = law_code.strip().upper() if law_code and law_code.strip() else None
        clause = parse_clause_number(clause_number) if clause_number is not None else None
        if clause is not None and int(re.match(r"\d+", str(clause))[0]) < 1:
            raise HTTPException(status_code=422, detail="Số khoản phải lớn hơn 0.")
        if point is not None and clause is None:
            raise HTTPException(status_code=422, detail="Cần nêu khoản đi cùng điểm.")
        unified = getattr(app.state, "unified_rag", None)
        dated = getattr(unified, "legal", None)
        use_dated = dated is not None or as_of is not None or isinstance(clause, str) or point is not None
        day = as_of or vietnam_today()
        if use_dated:
            if dated is None or ((isinstance(clause, str) or point is not None) and lc is None):
                hits = []
            else:
                hits = v3_chat.DatedStore(store, dated, day).exact_article_lookup(lc, article_number, clause)
                if clause is not None:
                    hits = [doc.model_copy(update={"content": unit["unit_content"]})
                            for doc in hits if (unit := dated.lookup(
                                doc.doc_id, day, clause=str(clause), point=point.casefold() if point else None,
                            ))]
        else:
            hits = store.exact_article_lookup(
                lc, article_number, clause_number=clause, include_inactive=lc is not None
            )
        if not hits:
            label = f"Điều {article_number}" + (f" ({lc})" if lc else "")
            if clause_number is not None:
                label = f"Khoản {clause_number} {label}"
            raise HTTPException(status_code=404, detail=f"{label} không có trong kho dữ liệu.")

        def as_article(doc: RetrievedDoc) -> Dict[str, Any]:
            return {
                "article_id": doc.doc_id,
                "law_code": doc.law_code,
                "law_name": doc.law_name,
                "article_number": doc.article_number,
                "title": doc.title,
                "content": doc.content,
                "chapter": doc.chapter,
                "effective_date": doc.effective_date,
                "source_doc": doc.source_doc,
                "verification_status": doc.verification_status,
                "verification_source": doc.verification_source,
                "is_active": doc.is_active,
                "deprecation_warning": doc.deprecation_warning,
                **(legal_fields(doc, day) | v3_chat.legal_freshness(dated, day) | {
                    "as_of": day.isoformat(), "clause_number": clause,
                    "edition_id": dated.lookup(doc.doc_id, day)["edition_id"],
                } if use_dated else {}),
                **({"point": point.casefold()} if point else {}),
            }

        if len(hits) > 1:
            return {"article": None, "alternatives": [as_article(doc) for doc in hits]}
        return as_article(hits[0])

    # -----------------------------------------------------------------------
    # Curriculum Routes (2)
    # -----------------------------------------------------------------------

    async def book_call(method,*args):
        if textbook298 is None:
            raise HTTPException(404, "Disabled")
        from .textbook298 import Unavailable
        try:
            result=await _run_blocking(getattr(textbook298,method),*args)
        except Unavailable:
            raise HTTPException(503, "Academic index unavailable") from None
        if result is None:
            raise HTTPException(404,"Reference not found")
        return result

    @app.get("/api/v1/curriculum/units/{doc_id}", tags=["Curriculum"])
    async def book_unit(doc_id: str):
        return await book_call("unit",doc_id)

    @app.get("/api/v1/curriculum/chapters", tags=["Curriculum"])
    async def curriculum_chapters(source: Optional[Literal["legacy","textbook_2023"]]=None) -> Dict[str, Any]:
        if source=="textbook_2023" or (source is None and textbook298 is not None):
            return await book_call("chapters")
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
        source: Optional[Literal["legacy","textbook_2023"]]=None,
    ) -> Dict[str, Any]:
        if source=="textbook_2023":
            results=await book_call("search",q,top_k)
            return dict(query=q,total=len(results),results=results,textbook298=textbook298.info)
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
                db_path=app.state.corpus_store.db_path,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/verify/guardrail", tags=["Verifiers"])
    async def verify_guardrail(req: GuardrailAuditRequest) -> Dict[str, Any]:
        store: CorpusStore = app.state.corpus_store
        return audit_citations_against_corpus(req.text, store)

    @app.post("/api/v1/chat/what-if", tags=["Chat"])
    async def chat_what_if(req: WhatIfRequest, response: Response, request: Request) -> Dict[str, Any]:
        """Re-evaluate a query with modified facts and return a structured Before/After diff."""
        from pathlib import Path
        resolved = detect_archetype_mode(req.modified_query or req.base_query, req.mode or "AUTO")
        before_summary: Dict[str, Any] = dict(req.base_summary or {})
        after_answer = ""
        after_provenance: Dict[str, Any] = {}
        after_anchor: Optional[Dict[str, Any]] = None
        diff_lines: List[str] = []

        if resolved == ArchetypeMode.CIVIL_INHERIT:
            try:
                before_res = run_inheritance_verification(query=req.base_query)
                after_res = run_inheritance_verification(
                    query=req.modified_query,
                    patches=req.patches or None,
                )
                before_v2 = before_res.get("v2_result") or before_res.get("result") or {}
                after_v2 = after_res.get("v2_result") or after_res.get("result") or {}
                before_alloc_list = before_v2.get("allocations") or []
                after_alloc_list = after_v2.get("allocations") or []
                before_verdict = str(
                    before_v2.get("verdict")
                    or "; ".join(
                        f"{a.get('heir_name') or a.get('name')}: {int(a.get('amount_vnd', 0)):,} đ ({a.get('exact_fraction', '')})"
                        for a in before_alloc_list
                        if a.get("heir_name") or a.get("name")
                    )
                )
                after_verdict = str(
                    after_v2.get("verdict")
                    or "; ".join(
                        f"{a.get('heir_name') or a.get('name')}: {int(a.get('amount_vnd', 0)):,} đ ({a.get('exact_fraction', '')})"
                        for a in after_alloc_list
                        if a.get("heir_name") or a.get("name")
                    )
                )
                before_steps = list(before_v2.get("steps") or before_v2.get("arithmetic_steps") or [])
                after_steps = list(after_v2.get("steps") or after_v2.get("arithmetic_steps") or [])
                if not before_summary:
                    before_summary = {
                        "verdict": before_verdict,
                        "conclusion_type": "symbolic",
                        "key_points": before_steps[:4],
                        "legal_basis": list(before_v2.get("citations") or [])[:6],
                    }
                after_summary = {
                    "verdict": after_verdict,
                    "conclusion_type": "symbolic",
                    "key_points": after_steps[:4],
                    "legal_basis": list(after_v2.get("citations") or [])[:6],
                }
                before_alloc = {
                    (a.get("heir_name") or a.get("name")): a.get("amount_vnd")
                    for a in before_alloc_list
                    if (a.get("heir_name") or a.get("name"))
                }
                after_alloc = {
                    (a.get("heir_name") or a.get("name")): a.get("amount_vnd")
                    for a in after_alloc_list
                    if (a.get("heir_name") or a.get("name"))
                }
                for person in sorted(set(before_alloc) | set(after_alloc)):
                    b_amt = before_alloc.get(person)
                    a_amt = after_alloc.get(person)
                    if b_amt != a_amt:
                        diff_lines.append(
                            f"{person}: {b_amt:,} đ → {a_amt:,} đ"
                            if isinstance(b_amt, int) and isinstance(a_amt, int)
                            else f"{person}: {b_amt} → {a_amt}"
                        )
                after_answer = after_res.get("solution_text") or "\n".join(after_steps or [after_verdict])
                after_anchor = after_v2
                before_cits = set(before_summary.get("legal_basis") or [])
                after_cits = set(after_summary.get("legal_basis") or [])
                changed_cits = sorted(before_cits ^ after_cits)
                return {
                    "mode": resolved.value,
                    "before_summary": before_summary,
                    "after_summary": after_summary,
                    "changed": bool(diff_lines) or (before_summary.get("verdict") != after_summary.get("verdict")),
                    "diff_lines": diff_lines or (
                        [f"Kết luận: {before_summary.get('verdict')} → {after_summary.get('verdict')}"]
                        if before_summary.get("verdict") != after_summary.get("verdict")
                        else ["Kết luận và mức chia thừa kế không thay đổi."]
                    ),
                    "changed_citations": changed_cits,
                    "after_answer": after_answer,
                    "after_provenance": {"quick_summary": after_summary},
                    "after_symbolic_anchor": after_anchor,
                }
            except Exception:
                pass

        if resolved == ArchetypeMode.CRIMINAL_AGE:
            try:
                db_path = getattr(app.state.corpus_store, "db_path", None) or Path(cfg.db_path)
                before_age = run_criminal_age_verification(query=req.base_query, db_path=db_path)
                after_age = run_criminal_age_verification(query=req.modified_query, db_path=db_path)
                before_verdict = str(before_age.get("conclusion") or "")
                after_verdict = str(after_age.get("conclusion") or "")
                if not before_summary:
                    before_summary = {
                        "verdict": before_verdict,
                        "conclusion_type": "symbolic",
                        "key_points": [
                            x for x in (
                                f"Độ tuổi: {before_age.get('age_str')}",
                                f"Phân loại tội: {before_age.get('severity')}",
                                f"Đáp ứng điều kiện tuổi: {'Có' if before_age.get('is_liable') else 'Không'}",
                            ) if not x.endswith("None")
                        ],
                        "legal_basis": list(before_age.get("applicable_articles") or [])[:6],
                    }
                after_summary = {
                    "verdict": after_verdict,
                    "conclusion_type": "symbolic",
                    "key_points": [
                        x for x in (
                            f"Độ tuổi: {after_age.get('age_str')}",
                            f"Phân loại tội: {after_age.get('severity')}",
                            f"Đáp ứng điều kiện tuổi: {'Có' if after_age.get('is_liable') else 'Không'}",
                        ) if not x.endswith("None")
                    ],
                    "legal_basis": list(after_age.get("applicable_articles") or [])[:6],
                }
                if before_age.get("age_str") != after_age.get("age_str"):
                    diff_lines.append(f"Độ tuổi: {before_age.get('age_str')} → {after_age.get('age_str')}")
                if before_age.get("is_liable") != after_age.get("is_liable"):
                    diff_lines.append(
                        f"Trách nhiệm hình sự: {'Đáp ứng điều kiện tuổi' if before_age.get('is_liable') else 'Không đủ tuổi'} → "
                        f"{'Đáp ứng điều kiện tuổi' if after_age.get('is_liable') else 'Không đủ tuổi'}"
                    )
                if before_verdict != after_verdict and not diff_lines:
                    diff_lines.append(f"Kết luận: {before_verdict} → {after_verdict}")
                before_cits = set(before_summary.get("legal_basis") or [])
                after_cits = set(after_summary.get("legal_basis") or [])
                changed_cits = sorted(before_cits ^ after_cits)
                return {
                    "mode": resolved.value,
                    "before_summary": before_summary,
                    "after_summary": after_summary,
                    "changed": bool(diff_lines) or (before_verdict != after_verdict),
                    "diff_lines": diff_lines or ["Kết luận tuổi chịu TNHS không thay đổi."],
                    "changed_citations": changed_cits,
                    "after_answer": after_age.get("solution_text") or after_verdict,
                    "after_provenance": {"quick_summary": after_summary},
                    "after_symbolic_anchor": after_age.get("v2_result"),
                }
            except Exception:
                pass

        if not before_summary:
            base_chat = ChatRequest(
                query=req.base_query,
                session_id=f"whatif-base-{uuid.uuid4().hex[:10]}",
                as_of=req.as_of,
                archetype_mode=req.mode or "AUTO",
                stream=False,
            )
            base_payload, _ = await _answer(base_chat, response, request, trace=None)
            before_summary = (base_payload.get("provenance") or {}).get("quick_summary") or {
                "verdict": (base_payload.get("answer") or "").splitlines()[0] if base_payload.get("answer") else "",
                "conclusion_type": "analysis",
                "key_points": [],
                "legal_basis": [],
            }

        mod_chat = ChatRequest(
            query=req.modified_query,
            session_id=f"whatif-mod-{uuid.uuid4().hex[:10]}",
            as_of=req.as_of,
            archetype_mode=req.mode or "AUTO",
            stream=False,
        )
        mod_payload, _ = await _answer(mod_chat, response, request, trace=None)
        after_provenance = mod_payload.get("provenance") or {}
        after_summary = after_provenance.get("quick_summary") or {
            "verdict": (mod_payload.get("answer") or "").splitlines()[0] if mod_payload.get("answer") else "",
            "conclusion_type": "analysis",
            "key_points": [],
            "legal_basis": [],
        }
        after_answer = mod_payload.get("answer") or ""
        after_anchor = mod_payload.get("symbolic_anchor")
        before_verdict = str(before_summary.get("verdict") or "").strip()
        after_verdict = str(after_summary.get("verdict") or "").strip()
        changed = before_verdict != after_verdict
        if changed:
            diff_lines.append(f"Kết luận: {before_verdict} → {after_verdict}")
        else:
            diff_lines.append("Kết luận chính giữ nguyên; kiểm tra chi tiết lập luận bên dưới.")
        before_cits = set(before_summary.get("legal_basis") or [])
        after_cits = set(after_summary.get("legal_basis") or [])
        changed_cits = sorted(before_cits ^ after_cits)
        if changed_cits:
            diff_lines.append(f"Căn cứ thay đổi: {', '.join(changed_cits)}")
        return {
            "mode": mod_payload.get("mode") or resolved.value,
            "before_summary": before_summary,
            "after_summary": after_summary,
            "changed": changed or bool(changed_cits),
            "diff_lines": diff_lines,
            "changed_citations": changed_cits,
            "after_answer": after_answer,
            "after_provenance": after_provenance,
            "after_symbolic_anchor": after_anchor,
        }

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
