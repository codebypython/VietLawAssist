"""Admin Pipeline Trace Runner for single or 2-4 model comparison with 7-step telemetry."""
from __future__ import annotations

import asyncio
import time
from typing import Any, Callable, Dict, List, Optional

from fastapi import FastAPI, HTTPException

from VietLawAssist_Cloud_V2.backend.guided_repair import (
    build_self_repair_messages,
    inspect_answer_defects,
    sanitize_unverified_citations_with_report,
)
from VietLawAssist_Cloud_V2.backend.model_registry import (
    ModelProfile,
    build_profiled_messages,
    slice_evidence_bundle,
    strip_reasoning_blocks,
)
from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode, resolve_temperature
from VietLawAssist_Cloud_V2.backend.routers.chat import _resolve_backend_entry
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    audit_citations_against_corpus,
    run_hybrid_symbolic_analysis,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle, RAGPipelineV2


def _make_step(
    step_id: str,
    title_vi: str,
    status: str,
    latency_ms: float,
    summary_vi: str,
    details: Optional[Dict[str, Any]] = None,
    *,
    input_vi: str = "",
    process_vi: str = "",
    output_vi: str = "",
    input_data: Optional[Dict[str, Any]] = None,
    output_data: Optional[Dict[str, Any]] = None,
    detected_issues: Optional[List[Dict[str, Any]]] = None,
    repair_actions: Optional[List[Dict[str, Any]]] = None,
    post_check: Optional[Dict[str, Any]] = None,
    before_after: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    return {
        "id": step_id,
        "title_vi": title_vi,
        "status": status,
        "latency_ms": round(latency_ms, 2),
        "summary_vi": summary_vi,
        "input_vi": input_vi,
        "process_vi": process_vi,
        "output_vi": output_vi,
        "input_data": input_data or {},
        "output_data": output_data or {},
        "detected_issues": detected_issues or [],
        "repair_actions": repair_actions or [],
        "post_check": post_check,
        "before_after": before_after,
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

        # 1. Preprocess
        pre_in = {
            "query_preview": query[:300],
            "query_length": len(query),
            "requested_mode": archetype_mode or "AUTO",
        }
        pre_out = {
            "resolved_mode": mode.value,
            "use_rag": profile.use_rag,
            "rag_top_k": profile.rag_top_k,
            "slot_extractor": profile.slot_extractor,
            "enable_guided_repair": profile.enable_guided_repair,
        }
        steps.append(
            _make_step(
                "preprocess",
                "1. Đọc & phân loại đề",
                "ok",
                t_pre_ms,
                f"Nhận diện dạng đề: {mode.value} ({len(query)} ký tự).",
                {**pre_in, **pre_out},
                input_vi=f"Câu hỏi gốc ({len(query)} ký tự), chế độ yêu cầu: {archetype_mode or 'AUTO'}.",
                process_vi=f"Phân tích từ khóa/cấu trúc đề để nhận diện dạng bài và ánh xạ hồ sơ mô hình {b_label}.",
                output_vi=(
                    f"Chốt dạng đề {mode.value}; cấu hình nhánh: use_rag={profile.use_rag}, "
                    f"top_k={profile.rag_top_k}, slot_extractor={profile.slot_extractor}, "
                    f"guided_repair={profile.enable_guided_repair}."
                ),
                input_data=pre_in,
                output_data=pre_out,
            )
        )

        try:
            # 2. RAG Retrieve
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
            scores = [s["score"] for s in rag_sources]
            max_score = max(scores) if scores else 0.0
            min_score = min(scores) if scores else 0.0
            rag_in = {
                "query_preview": query[:240],
                "mode": mode.value,
                "top_k": profile.rag_top_k,
                "max_context_chars": profile.rag_max_context_chars,
            }
            rag_out = {
                "use_rag": profile.use_rag,
                "dense_degraded": bool(shared_bundle.telemetry.get("dense_degraded")),
                "source_count": len(rag_sources),
                "max_score": max_score,
                "min_score": min_score,
                "sources": rag_sources,
            }
            steps.append(
                _make_step(
                    "rag_retrieve",
                    "2. Truy xuất RAG (FTS5 + Dense)",
                    "ok" if profile.use_rag else "skipped",
                    t_rag_ms + t_slice_ms,
                    f"Thu được {len(branch_bundle.evidence)} nguồn cho hồ sơ {b_label}."
                    if profile.use_rag
                    else "Hồ sơ mô hình tắt truy xuất RAG.",
                    rag_out,
                    input_vi=f"Truy vấn ({len(query)} ký tự), dạng đề {mode.value}, giới hạn top_k={profile.rag_top_k}.",
                    process_vi=(
                        f"Truy xuất kết hợp SQLite FTS5 + Dense BGE-M3 (dense_degraded={rag_out['dense_degraded']}) "
                        f"và cắt lát ngữ cảnh tối đa {profile.rag_max_context_chars} ký tự."
                        if profile.use_rag
                        else "Bỏ qua truy xuất RAG theo cấu hình hồ sơ mô hình."
                    ),
                    output_vi=(
                        f"Thu được {len(rag_sources)} điều luật/giáo trình (điểm cao nhất {max_score}, thấp nhất {min_score})."
                        if rag_sources
                        else "Không có nguồn RAG nào được đưa vào ngữ cảnh."
                    ),
                    input_data=rag_in,
                    output_data=rag_out,
                )
            )

            # 3. Rerank & Abstain Gate
            abstained = bool(profile.abstain_on_missing_rag and branch_bundle.abstain.should_abstain)
            packed_chars = sum(len(d.content or "") for d in branch_bundle.evidence)
            rerank_ms = float(shared_bundle.telemetry.get("latency_ms", {}).get("rerank", 0.0))
            rerank_in = {
                "raw_source_count": len(shared_bundle.evidence),
                "branch_source_count": len(branch_bundle.evidence),
                "abstain_on_missing_rag": profile.abstain_on_missing_rag,
            }
            rerank_out = {
                "should_abstain": abstained,
                "reason": branch_bundle.abstain.reason.value,
                "packed_context_chars": packed_chars,
                "missing_citations": branch_bundle.missing_citations,
            }
            step3_issues: List[Dict[str, Any]] = []
            if abstained:
                step3_issues.append(
                    {
                        "category": "abstain_gate",
                        "severity": "warning",
                        "title_vi": f"Cổng phạm vi từ chối ({branch_bundle.abstain.reason.value})",
                        "detail_vi": branch_bundle.abstain.message_vi,
                        "evidence_snippet": ", ".join(branch_bundle.missing_citations[:5]) if branch_bundle.missing_citations else "",
                    }
                )
            elif branch_bundle.missing_citations:
                step3_issues.append(
                    {
                        "category": "missing_corpus_citations",
                        "severity": "warning",
                        "title_vi": f"Thiếu {len(branch_bundle.missing_citations)} trích dẫn yêu cầu trong kho",
                        "detail_vi": "Một số điều luật được nhắc trong câu hỏi chưa có bản ghi khớp trong kho văn bản.",
                        "evidence_snippet": ", ".join(branch_bundle.missing_citations[:5]),
                    }
                )
            steps.append(
                _make_step(
                    "rerank_abstain",
                    "3. Reranker & Cổng phạm vi",
                    "warning" if (abstained or branch_bundle.missing_citations) else "ok",
                    rerank_ms,
                    f"Cổng phạm vi từ chối: {branch_bundle.abstain.reason.value}"
                    if abstained
                    else f"Đủ ngữ cảnh pháp lý ({len(branch_bundle.missing_citations)} trích dẫn thiếu).",
                    rerank_out,
                    input_vi=f"{len(branch_bundle.evidence)} nguồn đã lọc và danh sách trích dẫn kiểm tra.",
                    process_vi="Chấm điểm Cross-Encoder Reranker và đối chiếu điều kiện Cổng phạm vi (Abstain Gate).",
                    output_vi=(
                        f"Quyết định: {'TỪ CHỐI' if abstained else 'CHO QUA'} ({branch_bundle.abstain.reason.value}); "
                        f"độ dài ngữ cảnh {packed_chars} ký tự; thiếu {len(branch_bundle.missing_citations)} trích dẫn."
                    ),
                    input_data=rerank_in,
                    output_data=rerank_out,
                    detected_issues=step3_issues,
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
            sym_in = {
                "mode": mode.value,
                "slot_extractor": profile.slot_extractor,
                "query_preview": query[:240],
            }
            sym_out = {
                "symbolic_status": symbolic_status,
                "symbolic_anchor": symbolic_anchor,
                "conditional_guidance": conditional_guidance,
            }
            step4_issues: List[Dict[str, Any]] = []
            if symbolic_status == "CONDITIONAL" or conditional_guidance:
                step4_issues.append(
                    {
                        "category": "symbolic_conditional",
                        "severity": "warning",
                        "title_vi": "Dữ kiện bài toán chưa đủ để giải tất định hoàn toàn",
                        "detail_vi": "Bộ giải chuyển sang hướng dẫn có điều kiện để LLM giải thích các trường hợp.",
                        "evidence_snippet": str(conditional_guidance or "")[:180],
                    }
                )
            steps.append(
                _make_step(
                    "symbolic",
                    "4. Tách dữ kiện & Bộ giải tất định",
                    "ok" if symbolic_status == "VERIFIED" else ("warning" if sym_ran else "skipped"),
                    t_sym_ms,
                    f"Trạng thái bộ giải: {symbolic_status}."
                    if sym_ran
                    else f"Không áp dụng bộ giải tất định cho dạng {mode.value}.",
                    sym_out,
                    input_vi=f"Đề bài dạng {mode.value}, cấu hình slot_extractor={profile.slot_extractor}.",
                    process_vi=(
                        "Trích xuất thực thể/slot (regex + LLM extractor nếu bật) và chạy bộ giải tất định (BLDS 2015 / BLHS 2015)."
                        if sym_ran
                        else "Bỏ qua bộ giải tất định do dạng đề hoặc cấu hình hồ sơ không áp dụng."
                    ),
                    output_vi=(
                        f"Trạng thái {symbolic_status}; đã có kết quả tính toán tất định."
                        if symbolic_status == "VERIFIED"
                        else f"Trạng thái {symbolic_status} (không dùng ghi đè tất định)."
                    ),
                    input_data=sym_in,
                    output_data=sym_out,
                    detected_issues=step4_issues,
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
                        input_vi="Không gửi prompt vì đã kích hoạt từ chối ở Bước 3.",
                        process_vi="Bỏ qua gọi LLM để tránh suy diễn ngoài phạm vi.",
                        output_vi=f"Trả về thông báo từ chối chuẩn ({len(final_ans)} ký tự).",
                        input_data={"abstained": True},
                        output_data={"abstain_message": final_ans},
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
                llm_ms = (time.perf_counter() - t_llm0) * 1000.0
                steps.append(
                    _make_step(
                        "llm_generate",
                        "5. Sinh nháp từ mô hình LLM",
                        "ok",
                        llm_ms,
                        "Dùng lời giải tất định 5 bước đã xác minh từ Bộ giải Thừa kế.",
                        {"override": True, "draft_preview": final_ans[:600]},
                        input_vi=f"Kết quả tất định VERIFIED từ Bước 4 (ngữ cảnh RAG {packed_chars} ký tự).",
                        process_vi="Dùng trực tiếp lời giải 5 bước đã xác minh từ Bộ giải Thừa kế (use_symbolic_override=True).",
                        output_vi=f"Bản nháp tất định {len(draft)} ký tự.",
                        input_data={"use_symbolic_override": True, "context_chars": packed_chars},
                        output_data={"override": True, "draft_length": len(draft), "draft_preview": draft[:600]},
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
                llm_ms = (time.perf_counter() - t_llm0) * 1000.0
                llm_in = {
                    "message_count": len(msgs),
                    "temperature": temp,
                    "max_tokens": max_toks,
                    "context_chars": packed_chars,
                    "has_symbolic_anchor": bool(symbolic_anchor and profile.use_symbolic_override),
                }
                llm_out = {
                    "draft_length": len(draft),
                    "draft_preview": draft[:600],
                    "draft_text": draft,
                }
                steps.append(
                    _make_step(
                        "llm_generate",
                        "5. Sinh nháp từ mô hình LLM",
                        "ok",
                        llm_ms,
                        f"Sinh bản nháp {len(draft)} ký tự (temp={temp}, max_tokens={max_toks}).",
                        {"temperature": temp, "max_tokens": max_toks, "draft_text": draft},
                        input_vi=(
                            f"{len(msgs)} thông điệp prompt, temp={temp}, max_tokens={max_toks}, "
                            f"ngữ cảnh RAG {packed_chars} ký tự."
                        ),
                        process_vi=f"Gọi đồng bộ mô hình {b_label} và lọc bỏ khối suy luận nội bộ.",
                        output_vi=f"Bản nháp câu trả lời {len(draft)} ký tự.",
                        input_data=llm_in,
                        output_data=llm_out,
                    )
                )

            # 6. Guardrail & Self-Repair
            t_guard0 = time.perf_counter()
            defects: Dict[str, Any] = {}
            initial_issues: List[Dict[str, Any]] = []
            repair_actions: List[Dict[str, Any]] = []
            post_check: Optional[Dict[str, Any]] = None
            before_after: Optional[Dict[str, Any]] = None
            has_defects = False
            allowed_ids = [d.doc_id for d in branch_bundle.evidence]
            should_run_guardrail = bool(
                not abstained and not used_symbolic_override and profile.enable_guided_repair and status == "answer"
            )
            if should_run_guardrail:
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
                initial_issues = list(defects.get("defect_items") or [])
                has_defects = bool(initial_issues or defects.get("unverified_citations") or defects.get("barem_issues"))
                if has_defects:
                    t_rep0 = time.perf_counter()
                    repair_instruction = str(defects.get("repair_instruction") or "")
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
                        rep_ms = round((time.perf_counter() - t_rep0) * 1000.0, 2)
                        if repaired_text.strip() and len(repaired_text) >= 80:
                            final_ans = repaired_text
                            repaired = True
                            repair_actions.append(
                                {
                                    "stage": "llm_self_repair",
                                    "title_vi": "Gọi LLM tự sửa 1 bước (Guided Repair)",
                                    "status": "applied",
                                    "latency_ms": rep_ms,
                                    "detail_vi": f"LLM đã viết lại câu trả lời ({len(repaired_text)} ký tự) theo chỉ dẫn sửa lỗi.",
                                    "prompt_instruction": repair_instruction,
                                    "items_affected": [i.get("title_vi", "") for i in initial_issues[:6]],
                                }
                            )
                        else:
                            repair_actions.append(
                                {
                                    "stage": "llm_self_repair",
                                    "title_vi": "Gọi LLM tự sửa 1 bước (Guided Repair)",
                                    "status": "rejected",
                                    "latency_ms": rep_ms,
                                    "detail_vi": f"Bản sửa từ LLM quá ngắn hoặc rỗng ({len(repaired_text)} ký tự) nên bị từ chối.",
                                    "prompt_instruction": repair_instruction,
                                    "items_affected": [],
                                }
                            )
                    except Exception as rep_exc:
                        rep_ms = round((time.perf_counter() - t_rep0) * 1000.0, 2)
                        repair_actions.append(
                            {
                                "stage": "llm_self_repair",
                                "title_vi": "Gọi LLM tự sửa 1 bước (Guided Repair)",
                                "status": "error",
                                "latency_ms": rep_ms,
                                "detail_vi": f"Lỗi khi gọi LLM tự sửa: {str(rep_exc)[:200]}",
                                "prompt_instruction": repair_instruction,
                                "items_affected": [],
                            }
                        )

                if profile.enable_citation_sanitize:
                    t_san0 = time.perf_counter()
                    sanitized, san_report = sanitize_unverified_citations_with_report(
                        final_ans,
                        store,
                        allowed_doc_ids=allowed_ids,
                        user_provided_text=user_doc_text,
                    )
                    san_ms = round((time.perf_counter() - t_san0) * 1000.0, 2)
                    items_affected: List[str] = []
                    if san_report.get("cjk_chars_removed", 0) > 0:
                        items_affected.append(f"Xóa {san_report['cjk_chars_removed']} ký tự CJK")
                    if san_report.get("malformed_artifacts_removed", 0) > 0:
                        items_affected.append(f"Xóa {san_report['malformed_artifacts_removed']} token trích dẫn lỗi")
                    for u_cite in san_report.get("unverified_citations_removed") or []:
                        items_affected.append(f"Xử lý trích dẫn chưa xác minh: {u_cite}")
                    if sanitized and len(sanitized) >= 80 and san_report.get("changed"):
                        final_ans = sanitized
                        repair_actions.append(
                            {
                                "stage": "deterministic_sanitize",
                                "title_vi": "Bộ lọc tất định (CJK & trích dẫn chưa xác minh)",
                                "status": "applied",
                                "latency_ms": san_ms,
                                "detail_vi": f"Đã chuẩn hóa văn bản ({len(items_affected)} hạng mục).",
                                "prompt_instruction": "",
                                "items_affected": items_affected,
                            }
                        )
                    else:
                        repair_actions.append(
                            {
                                "stage": "deterministic_sanitize",
                                "title_vi": "Bộ lọc tất định (CJK & trích dẫn chưa xác minh)",
                                "status": "noop",
                                "latency_ms": san_ms,
                                "detail_vi": "Không cần chỉnh sửa thêm ở bộ lọc tất định.",
                                "prompt_instruction": "",
                                "items_affected": [],
                            }
                        )

                post_defects = inspect_answer_defects(
                    final_ans,
                    mode=mode.value,
                    store=store,
                    symbolic_anchor=symbolic_anchor,
                    abstained=False,
                    allowed_doc_ids=allowed_ids,
                    is_user_provided_doc=is_user_doc,
                    user_provided_text=user_doc_text,
                )
                remaining_issues = list(post_defects.get("defect_items") or [])
                initial_count = len(initial_issues)
                remaining_count = len(remaining_issues)
                resolved_count = max(0, initial_count - remaining_count)
                if initial_count == 0 and remaining_count == 0:
                    post_summary = "Không có lỗi nào cần sửa."
                elif remaining_count == 0:
                    post_summary = f"Đã khắc phục toàn bộ {initial_count}/{initial_count} lỗi sau tái kiểm tra."
                else:
                    post_summary = (
                        f"Đã xử lý {resolved_count}/{initial_count} lỗi; còn {remaining_count} lỗi chưa được giải quyết triệt để."
                    )
                post_check = {
                    "resolved_count": resolved_count,
                    "remaining_count": remaining_count,
                    "remaining_issues": remaining_issues,
                    "summary_vi": post_summary,
                }
                if has_defects or final_ans != draft:
                    before_after = {
                        "before_text": draft,
                        "after_text": final_ans,
                        "before_chars": len(draft),
                        "after_chars": len(final_ans),
                        "changed": final_ans != draft,
                    }

            t_guard_ms = (time.perf_counter() - t_guard0) * 1000.0
            audit = audit_citations_against_corpus(
                final_ans,
                store,
                allowed_doc_ids=set(allowed_ids) if allowed_ids else None,
                allow_corpus_expansion=True,
            )["guardrail"]
            citations = list(audit.get("citations") or [])
            defect_cnt = len(initial_issues) if initial_issues else (
                len(defects.get("unverified_citations") or []) + len(defects.get("barem_issues") or [])
            )
            remaining_cnt = int((post_check or {}).get("remaining_count") or 0)
            guard_status = (
                "error"
                if remaining_cnt > 0
                else ("warning" if has_defects else ("ok" if should_run_guardrail else "skipped"))
            )
            guard_in = {
                "draft_length": len(draft),
                "allowed_doc_ids": allowed_ids,
                "enable_guided_repair": profile.enable_guided_repair,
            }
            guard_out = {
                "initial_defect_count": defect_cnt,
                "repaired": repaired,
                "defects": defects,
                "post_check": post_check,
                "verified_citations": citations,
            }
            defect_titles = [str(i.get("title_vi") or "") for i in initial_issues if i.get("title_vi")]
            if not should_run_guardrail:
                guard_process_vi = "Bỏ qua hậu kiểm tự sửa theo trạng thái từ chối/ghi đè tất định hoặc cấu hình hồ sơ."
                guard_output_vi = f"Giữ nguyên đầu ra ({len(citations)} trích dẫn đã đối chiếu)."
            elif has_defects:
                guard_process_vi = (
                    f"Phát hiện {defect_cnt} lỗi ({', '.join(defect_titles[:4])}); "
                    f"đã chạy {len(repair_actions)} bước sửa & tái kiểm tra."
                )
                guard_output_vi = (
                    f"{(post_check or {}).get('summary_vi', '')} Còn {len(citations)} trích dẫn đã đối chiếu."
                ).strip()
            else:
                guard_process_vi = "Chạy inspect_answer_defects kiểm tra trích dẫn/CJK/barem và bộ lọc tất định."
                guard_output_vi = f"Bản nháp sạch (0 lỗi); còn {len(citations)} trích dẫn đã đối chiếu."

            steps.append(
                _make_step(
                    "guardrail_repair",
                    "6. Hậu kiểm & Tự sửa trích dẫn",
                    guard_status,
                    t_guard_ms,
                    guard_output_vi,
                    {"repaired": repaired, "defects": defects, "post_check": post_check},
                    input_vi=f"Bản nháp ({len(draft)} ký tự) và {len(allowed_ids)} mã điều luật hợp lệ.",
                    process_vi=guard_process_vi,
                    output_vi=guard_output_vi,
                    input_data=guard_in,
                    output_data=guard_out,
                    detected_issues=initial_issues,
                    repair_actions=repair_actions,
                    post_check=post_check,
                    before_after=before_after,
                )
            )

            total_ms = (time.perf_counter() - t_branch0) * 1000.0
            final_in = {
                "answer_length": len(final_ans),
                "citation_count": len(citations),
            }
            final_out = {
                "status": status,
                "total_ms": round(total_ms, 1),
                "answer_chars": len(final_ans),
                "citations": citations,
            }
            steps.append(
                _make_step(
                    "final_output",
                    "7. Kết quả đầu ra cuối cùng",
                    "ok" if status == "answer" else "warning",
                    0.0,
                    f"Hoàn tất trong {round(total_ms)} ms · {len(citations)} trích dẫn hợp lệ.",
                    final_out,
                    input_vi=f"Văn bản sau hậu kiểm ({len(final_ans)} ký tự) và {len(citations)} trích dẫn.",
                    process_vi=f"Tổng hợp trạng thái nhánh ({status}) và tính tổng thời gian thực thi {round(total_ms)} ms.",
                    output_vi=f"Đầu ra hoàn chỉnh {len(final_ans)} ký tự, {len(citations)} trích dẫn hợp lệ trong {round(total_ms)} ms.",
                    input_data=final_in,
                    output_data=final_out,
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
                    _make_step(
                        f"step_{idx}",
                        f"Bước {idx}",
                        "error",
                        0.0,
                        f"Dừng do lỗi: {err_msg}",
                        {"error": err_msg},
                        input_vi="Dữ liệu từ bước trước.",
                        process_vi="Thực thi bước bị gián đoạn do ngoại lệ.",
                        output_vi=f"Lỗi: {err_msg}",
                        input_data={},
                        output_data={"error": err_msg},
                    )
                )
            steps.append(
                _make_step(
                    "final_output",
                    "7. Kết quả đầu ra cuối cùng",
                    "error",
                    0.0,
                    f"Lỗi: {err_msg}",
                    {"error": err_msg},
                    input_vi="Trạng thái lỗi từ nhánh thực thi.",
                    process_vi="Ghi nhận lỗi nhánh và kích hoạt cơ chế hoàn lượt nếu toàn bộ nhánh lỗi.",
                    output_vi=f"Thất bại trong {round(total_ms)} ms: {err_msg}",
                    input_data={},
                    output_data={"status": "error", "error": err_msg, "total_ms": round(total_ms, 1)},
                )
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
