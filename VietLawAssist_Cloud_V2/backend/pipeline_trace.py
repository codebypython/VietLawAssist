"""Admin Pipeline Trace Runner for single or 2-4 model comparison with 7-step telemetry."""
from __future__ import annotations

import asyncio
import time
from typing import Any, Callable, Dict, List, Optional

from fastapi import FastAPI, HTTPException

from VietLawAssist_Cloud_V2.backend.guided_repair import (
    build_self_repair_messages,
    inspect_answer_defects,
    sanitize_unverified_citations,
)
from VietLawAssist_Cloud_V2.backend.model_registry import (
    ModelProfile,
    build_profiled_messages,
    slice_evidence_bundle,
    strip_reasoning_blocks,
)
from VietLawAssist_Cloud_V2.backend.routers.chat import _resolve_backend_entry
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    audit_citations_against_corpus,
    run_hybrid_symbolic_analysis,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode, resolve_temperature
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle, RAGPipelineV2


def _make_step(
    step_id: str,
    title_vi: str,
    status: str,
    latency_ms: float,
    summary_vi: str,
    details: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    return {
        "id": step_id,
        "title_vi": title_vi,
        "status": status,
        "latency_ms": round(latency_ms, 2),
        "summary_vi": summary_vi,
        "details": details or {},
    }


async def run_pipeline_trace(
    fastapi_app: FastAPI,
    *,
    query: str,
    archetype_mode: Optional[str],
    model_keys: List[str],
    run_blocking: Callable[..., Any],
) -> Dict[str, Any]:
    store: CorpusStore = fastapi_app.state.corpus_store

    selected_keys: List[str] = []
    for k in model_keys:
        kn = str(k or "").strip()
        if kn and kn not in selected_keys:
            selected_keys.append(kn)
    if not selected_keys or len(selected_keys) > 4:
        raise HTTPException(status_code=422, detail="Cần chọn từ 1 đến 4 mô hình hợp lệ.")

    resolved_entries: List[tuple[str, Dict[str, Any]]] = []
    for key in selected_keys:
        entry = _resolve_backend_entry(fastapi_app, key)
        if entry is None:
            if key in ("vietlaw-7b", "vietlaw-14b"):
                entry = {
                    "rag_pipeline": fastapi_app.state.rag_pipeline,
                    "llm_client": fastapi_app.state.llm_client,
                    "model_name": key,
                    "label": "VietLaw 7B - Tiêu chuẩn" if key == "vietlaw-7b" else "VietLaw 14B - Chuyên sâu",
                }
            else:
                raise HTTPException(status_code=404, detail=f"Mô hình '{key}' chưa được đăng ký hoặc đang tắt.")
        resolved_entries.append((key, entry))

    t_pre0 = time.perf_counter()
    mode = detect_archetype_mode(query, archetype_mode)
    t_pre_ms = (time.perf_counter() - t_pre0) * 1000.0

    resolved_map = dict(resolved_entries)
    if "vietlaw-14b" in resolved_map and resolved_map["vietlaw-14b"].get("rag_pipeline") is not None:
        primary_rag: RAGPipelineV2 = resolved_map["vietlaw-14b"]["rag_pipeline"]
    elif "vietlaw-7b" in resolved_map and resolved_map["vietlaw-7b"].get("rag_pipeline") is not None:
        primary_rag = resolved_map["vietlaw-7b"]["rag_pipeline"]
    else:
        primary_rag = RAGPipelineV2(store)

    t_rag0 = time.perf_counter()
    shared_bundle: EvidenceBundle = await run_blocking(primary_rag.retrieve, query, mode=mode, top_k=6)
    t_rag_ms = (time.perf_counter() - t_rag0) * 1000.0

    async def _trace_branch(branch_key: str, b: Dict[str, Any]) -> Dict[str, Any]:
        t_branch0 = time.perf_counter()
        b_llm: Any = b.get("llm_client") or fastapi_app.state.llm_client
        b_label = str(b.get("label") or branch_key)
        profile: ModelProfile = b.get("profile") or ModelProfile()
        steps: List[Dict[str, Any]] = []

        steps.append(
            _make_step(
                "preprocess",
                "1. Đọc & phân loại đề",
                "ok",
                t_pre_ms,
                f"Nhận diện dạng đề: {mode.value} ({len(query)} ký tự).",
                {"requested_mode": archetype_mode or "AUTO", "resolved_mode": mode.value, "query_length": len(query)},
            )
        )

        try:
            t_slice0 = time.perf_counter()
            branch_bundle = slice_evidence_bundle(
                shared_bundle,
                top_k=profile.rag_top_k,
                max_chars=profile.rag_max_context_chars,
                use_rag=profile.use_rag,
            )
            t_slice_ms = (time.perf_counter() - t_slice0) * 1000.0

            rag_sources = [
                {
                    "doc_id": d.doc_id,
                    "doc_type": d.doc_type,
                    "title": d.title,
                    "law_code": d.law_code,
                    "article_number": d.article_number,
                    "score": round(float(getattr(d, "rerank_score", getattr(d, "fts_score", 0.0))), 4),
                }
                for d in branch_bundle.evidence
            ]
            steps.append(
                _make_step(
                    "rag_retrieve",
                    "2. Truy xuất RAG (FTS5 + Dense)",
                    "ok" if profile.use_rag else "skipped",
                    t_rag_ms + t_slice_ms,
                    f"Thu được {len(branch_bundle.evidence)} nguồn cho hồ sơ {b_label}."
                    if profile.use_rag
                    else "Hồ sơ mô hình tắt truy xuất RAG.",
                    {
                        "use_rag": profile.use_rag,
                        "top_k": profile.rag_top_k,
                        "dense_degraded": bool(shared_bundle.telemetry.get("dense_degraded")),
                        "sources": rag_sources,
                    },
                )
            )

            abstained = bool(profile.abstain_on_missing_rag and branch_bundle.abstain.should_abstain)
            steps.append(
                _make_step(
                    "rerank_abstain",
                    "3. Reranker & Cổng phạm vi",
                    "warning" if abstained else "ok",
                    float(shared_bundle.telemetry.get("latency_ms", {}).get("rerank", 0.0)),
                    f"Cổng phạm vi từ chối: {branch_bundle.abstain.reason.value}"
                    if abstained
                    else f"Đủ ngữ cảnh pháp lý ({len(branch_bundle.missing_citations)} trích dẫn thiếu).",
                    {
                        "should_abstain": abstained,
                        "reason": branch_bundle.abstain.reason.value,
                        "missing_citations": branch_bundle.missing_citations,
                    },
                )
            )

            # 4. Symbolic
            t_sym0 = time.perf_counter()
            symbolic_anchor = None
            conditional_guidance = None
            symbolic_status = "NOT_APPLICABLE"
            if (
                profile.slot_extractor != "disabled"
                and (not branch_bundle.abstain.should_abstain or not profile.abstain_on_missing_rag)
                and mode in {ArchetypeMode.CIVIL_INHERIT, ArchetypeMode.CRIMINAL_AGE}
            ):
                ext_llm = (
                    fastapi_app.state.llm_client
                    if profile.slot_extractor == "shared_primary"
                    else b_llm
                )
                allow_ext = profile.slot_extractor != "regex_only" and bool(
                    ext_llm is not None and hasattr(ext_llm, "chat_sync")
                )
                hyb = await run_blocking(
                    run_hybrid_symbolic_analysis,
                    mode,
                    query,
                    db_path=store.db_path,
                    llm_client=ext_llm,
                    allow_llm_extractor=allow_ext,
                )
                symbolic_status = str(hyb.get("status") or "NOT_APPLICABLE")
                if symbolic_status == "VERIFIED":
                    symbolic_anchor = hyb.get("v2_result")
                elif symbolic_status == "CONDITIONAL":
                    conditional_guidance = hyb.get("conditional_guidance")
            t_sym_ms = (time.perf_counter() - t_sym0) * 1000.0
            sym_ran = symbolic_status != "NOT_APPLICABLE"
            steps.append(
                _make_step(
                    "symbolic",
                    "4. Tách dữ kiện & Bộ giải tất định",
                    "ok" if symbolic_status == "VERIFIED" else ("warning" if sym_ran else "skipped"),
                    t_sym_ms,
                    f"Trạng thái bộ giải: {symbolic_status}."
                    if sym_ran
                    else f"Không áp dụng bộ giải tất định cho dạng {mode.value}.",
                    {
                        "symbolic_status": symbolic_status,
                        "slot_extractor": profile.slot_extractor,
                        "symbolic_anchor": symbolic_anchor,
                        "conditional_guidance": conditional_guidance,
                    },
                )
            )

            # 5. LLM Generate
            t_llm0 = time.perf_counter()
            repaired = False
            draft = ""
            msgs: List[Dict[str, str]] = []
            used_symbolic_override = False
            if abstained:
                final_ans = branch_bundle.abstain.message_vi
                status = "abstain"
                steps.append(
                    _make_step(
                        "llm_generate",
                        "5. Sinh nháp từ mô hình LLM",
                        "skipped",
                        0.0,
                        "Bỏ qua gọi LLM do Cổng phạm vi đã từ chối câu hỏi ngoài kho.",
                        {},
                    )
                )
            elif (
                profile.use_symbolic_override
                and mode == ArchetypeMode.CIVIL_INHERIT
                and isinstance(symbolic_anchor, dict)
                and symbolic_anchor.get("status") == "VERIFIED"
                and symbolic_anchor.get("rendered_5step_answer")
            ):
                final_ans = str(symbolic_anchor["rendered_5step_answer"])
                draft = final_ans
                used_symbolic_override = True
                status = "answer"
                steps.append(
                    _make_step(
                        "llm_generate",
                        "5. Sinh nháp từ mô hình LLM",
                        "ok",
                        (time.perf_counter() - t_llm0) * 1000.0,
                        "Dùng lời giải tất định 5 bước đã xác minh từ Bộ giải Thừa kế.",
                        {"override": True, "draft_preview": final_ans[:600]},
                    )
                )
            else:
                msgs = build_profiled_messages(
                    query=query,
                    mode=mode,
                    evidence_bundle=branch_bundle,
                    symbolic_anchor=symbolic_anchor if profile.use_symbolic_override else None,
                    profile=profile,
                    conditional_guidance=conditional_guidance if profile.use_symbolic_override else None,
                )
                temp = (
                    float(profile.temperature_override)
                    if profile.temperature_override is not None
                    else resolve_temperature(mode)
                )
                max_toks = min(int(profile.max_tokens), 800) if mode == ArchetypeMode.TRUE_FALSE else int(profile.max_tokens)
                raw_draft = await run_blocking(b_llm.chat_sync, msgs, temperature=temp, max_tokens=max_toks)
                draft = strip_reasoning_blocks(str(raw_draft or ""), profile)
                final_ans = draft
                status = "answer"
                steps.append(
                    _make_step(
                        "llm_generate",
                        "5. Sinh nháp từ mô hình LLM",
                        "ok",
                        (time.perf_counter() - t_llm0) * 1000.0,
                        f"Sinh bản nháp {len(draft)} ký tự (temp={temp}, max_tokens={max_toks}).",
                        {"temperature": temp, "max_tokens": max_toks, "draft_text": draft},
                    )
                )

            # 6. Guardrail & Self-Repair
            t_guard0 = time.perf_counter()
            defects: Dict[str, Any] = {}
            has_defects = False
            if not abstained and not used_symbolic_override and profile.enable_guided_repair and status == "answer":
                allowed_ids = [d.doc_id for d in branch_bundle.evidence]
                is_user_doc = branch_bundle.abstain.reason.value == "PASS_USER_PROVIDED_DOCUMENT"
                user_doc_text = query if is_user_doc else None
                defects = inspect_answer_defects(
                    draft,
                    mode=mode.value,
                    store=store,
                    symbolic_anchor=symbolic_anchor,
                    abstained=False,
                    allowed_doc_ids=allowed_ids,
                    is_user_provided_doc=is_user_doc,
                    user_provided_text=user_doc_text,
                )
                has_defects = bool(defects.get("unverified_citations") or defects.get("barem_issues"))
                if has_defects:
                    try:
                        repair_msgs = build_self_repair_messages(
                            msgs,
                            draft,
                            defects,
                            allowed_doc_ids=allowed_ids,
                        )
                        repaired_raw = await run_blocking(
                            b_llm.chat_sync,
                            repair_msgs,
                            temperature=0.0,
                            max_tokens=profile.max_tokens,
                        )
                        repaired_text = strip_reasoning_blocks(str(repaired_raw or ""), profile)
                        if repaired_text.strip() and len(repaired_text) >= 80:
                            final_ans = repaired_text
                            repaired = True
                    except Exception:
                        pass
                if profile.enable_citation_sanitize:
                    sanitized, _ = sanitize_unverified_citations(
                        final_ans,
                        store,
                        user_provided_text=user_doc_text,
                    )
                    if sanitized and len(sanitized) >= 80:
                        final_ans = sanitized
            t_guard_ms = (time.perf_counter() - t_guard0) * 1000.0
            steps.append(
                _make_step(
                    "guardrail_repair",
                    "6. Hậu kiểm & Tự sửa trích dẫn",
                    "warning" if has_defects else ("ok" if profile.enable_guided_repair else "skipped"),
                    t_guard_ms,
                    f"Phát hiện lỗi trích dẫn và đã tự sửa={repaired}."
                    if has_defects
                    else ("Không phát hiện lỗi trích dẫn." if profile.enable_guided_repair else "Hồ sơ tắt tự sửa trích dẫn."),
                    {"repaired": repaired, "defects": defects},
                )
            )

            audit = audit_citations_against_corpus(final_ans, store)["guardrail"]
            citations = list(audit.get("citations") or [])
            total_ms = (time.perf_counter() - t_branch0) * 1000.0
            steps.append(
                _make_step(
                    "final_output",
                    "7. Kết quả đầu ra cuối cùng",
                    "ok" if status == "answer" else "warning",
                    0.0,
                    f"Hoàn tất trong {round(total_ms)} ms · {len(citations)} trích dẫn hợp lệ.",
                    {"status": status, "citations": citations, "answer_chars": len(final_ans)},
                )
            )
            return {
                "model_key": branch_key,
                "model_label": b_label,
                "status": status,
                "answer": final_ans,
                "total_ms": round(total_ms, 1),
                "citations": citations,
                "steps": steps,
            }
        except Exception as exc:
            total_ms = (time.perf_counter() - t_branch0) * 1000.0
            err_msg = str(exc) or "Lỗi xử lý mô hình"
            while len(steps) < 6:
                idx = len(steps) + 1
                steps.append(
                    _make_step(f"step_{idx}", f"Bước {idx}", "error", 0.0, f"Dừng do lỗi: {err_msg}", {"error": err_msg})
                )
            steps.append(
                _make_step("final_output", "7. Kết quả đầu ra cuối cùng", "error", 0.0, f"Lỗi: {err_msg}", {"error": err_msg})
            )
            return {
                "model_key": branch_key,
                "model_label": b_label,
                "status": "error",
                "answer": f"Lỗi khi chạy mô hình {b_label}: {err_msg}",
                "total_ms": round(total_ms, 1),
                "citations": [],
                "steps": steps,
            }

    results = await asyncio.gather(*[_trace_branch(k, e) for k, e in resolved_entries])
    return {
        "query": query,
        "mode": mode.value,
        "results": results,
    }
