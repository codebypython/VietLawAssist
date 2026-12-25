"""Symbolic verifier, What-If simulation & Feedback routes for VietLawAssist Cloud V2."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, Optional
import uuid

from fastapi import APIRouter, HTTPException, Request, Response

from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.backend.schemas import (
    ChatRequest,
    CriminalAgeVerifyRequest,
    FeedbackRequest,
    GuardrailAuditRequest,
    InheritanceVerifyRequest,
    QueryInspectRequest,
    WhatIfRequest,
)
from VietLawAssist_Cloud_V2.backend.session_store import SessionStore
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    audit_citations_against_corpus,
    preprocess_query_report,
    run_criminal_age_verification,
    run_inheritance_verification,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore


def build_verifiers_router(
    cfg: CloudV2Settings,
    answer_fn: Callable[..., Any],
) -> APIRouter:
    router = APIRouter()

    @router.post("/api/v1/verify/preprocess", tags=["Verifiers"])
    async def verify_preprocess(req: QueryInspectRequest) -> Dict[str, Any]:
        return preprocess_query_report(req.query)

    @router.post("/api/v1/verify/inheritance", tags=["Verifiers"])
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

    @router.post("/api/v1/verify/criminal-age", tags=["Verifiers"])
    async def verify_criminal_age(req: CriminalAgeVerifyRequest, request: Request) -> Dict[str, Any]:
        try:
            return run_criminal_age_verification(
                query=req.query,
                structured_input=req.structured_input,
                db_path=request.app.state.corpus_store.db_path,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/verify/guardrail", tags=["Verifiers"])
    async def verify_guardrail(req: GuardrailAuditRequest, request: Request) -> Dict[str, Any]:
        store: CorpusStore = request.app.state.corpus_store
        return audit_citations_against_corpus(req.text, store)

    @router.post("/api/v1/chat/what-if", tags=["Chat"])
    async def chat_what_if(req: WhatIfRequest, response: Response, request: Request) -> Dict[str, Any]:
        """Re-evaluate a query with modified facts and return a structured Before/After diff."""
        resolved = detect_archetype_mode(req.modified_query or req.base_query, req.mode or "AUTO")
        before_summary: Dict[str, Any] = dict(req.base_summary or {})
        after_answer = ""
        after_anchor: Optional[Dict[str, Any]] = None
        diff_lines = []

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
                db_path = getattr(request.app.state.corpus_store, "db_path", None) or Path(cfg.corpus_db_path)
                before_age = run_criminal_age_verification(query=req.base_query, db_path=db_path)
                after_age = run_criminal_age_verification(query=req.modified_query, db_path=db_path)
                before_verdict = str(before_age.get("conclusion") or "")
                after_verdict = str(after_age.get("conclusion") or "")
                if not before_summary:
                    before_summary = {
                        "verdict": before_verdict,
                        "conclusion_type": "symbolic",
                        "key_points": [
                            x
                            for x in (
                                f"Độ tuổi: {before_age.get('age_str')}",
                                f"Phân loại tội: {before_age.get('severity')}",
                                f"Đáp ứng điều kiện tuổi: {'Có' if before_age.get('is_liable') else 'Không'}",
                            )
                            if not x.endswith("None")
                        ],
                        "legal_basis": list(before_age.get("applicable_articles") or [])[:6],
                    }
                after_summary = {
                    "verdict": after_verdict,
                    "conclusion_type": "symbolic",
                    "key_points": [
                        x
                        for x in (
                            f"Độ tuổi: {after_age.get('age_str')}",
                            f"Phân loại tội: {after_age.get('severity')}",
                            f"Đáp ứng điều kiện tuổi: {'Có' if after_age.get('is_liable') else 'Không'}",
                        )
                        if not x.endswith("None")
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

        # GPU LLM fallback: charge 1 credit in Ops mode (auto-refunded on error).
        ops_store = getattr(request.state, "ops_store", None)
        ops_user = getattr(request.state, "ops_username", None)
        ops_ip = getattr(request.state, "ops_ip", "unknown")
        charged = False
        if ops_store is not None and ops_user:
            try:
                ops_store.consume_credit(ops_user, cost=1, note="Thay đổi dữ kiện (What-If GPU)")
                charged = True
            except Exception as exc:
                status_code = getattr(exc, "status_code", 402)
                code = getattr(exc, "code", "insufficient_credits")
                detail = getattr(exc, "detail", str(exc))
                raise HTTPException(status_code=status_code, detail={"code": code, "detail": detail}) from exc

        try:
            def _unwrap_payload(res: Any) -> Dict[str, Any]:
                if isinstance(res, tuple):
                    return res[0]
                if isinstance(res, dict):
                    return res
                if hasattr(res, "body"):
                    import json as _json
                    return _json.loads(bytes(res.body).decode("utf-8"))
                return {}

            if not before_summary:
                base_chat = ChatRequest(
                    query=req.base_query,
                    session_id=f"whatif-base-{uuid.uuid4().hex[:10]}",
                    as_of=req.as_of,
                    archetype_mode=req.mode or "AUTO",
                    stream=False,
                )
                base_payload = _unwrap_payload(await answer_fn(base_chat, response, request, trace=None))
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
            mod_payload = _unwrap_payload(await answer_fn(mod_chat, response, request, trace=None))
        except Exception as exc:
            if charged and ops_store is not None and ops_user:
                ops_store.refund_credit(ops_user, cost=1, note="Hoàn lượt What-If do lỗi máy chủ")
                ops_store.record_error(500, "/api/v1/chat/what-if", ops_ip, ops_user, str(exc))
            raise

        if ops_store is not None and ops_user:
            ops_store.record_query(ops_user, ops_ip, model_bucket="14b")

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

    @router.post("/api/v1/feedback", tags=["Feedback"])
    async def submit_feedback(req: FeedbackRequest, request: Request) -> Dict[str, Any]:
        if req.rating not in (-1, 1):
            raise HTTPException(status_code=422, detail="rating must be -1 or 1")
        s_store: SessionStore = request.app.state.session_store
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

    return router
