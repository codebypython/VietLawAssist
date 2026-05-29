"""
VietLawAssist Unified — Deterministic Symbolic Verifiers & Citation Audit Endpoints (verifiers.py)
==================================================================================================
Cung cấp các công cụ kiểm chứng độc lập phục vụ sinh viên, giảng viên và hội đồng đánh giá:
1. Tiền xử lý OCR, mở rộng thuật ngữ viết tắt, tách đề đa câu và bóc tách lượng từ logic.
2. Động cơ chia thừa kế 2 lượt (Two-Pass Slot Extractor + Python AST Sandbox PAL).
3. Bộ tính tuổi chịu trách nhiệm hình sự chính xác đến từng ngày (Điều 9 & Điều 12 BLHS 2015).
4. Bộ kiểm toán trích dẫn pháp lý chống ảo giác (Citation Guardrail & Semantic Contradiction Auditor).
"""

from typing import Optional
from fastapi import APIRouter
from pydantic import BaseModel, Field
from engine.app.core.guardrail import citation_guardrail
from engine.app.core.query_preprocessor import query_preprocessor, LEGAL_ABBREVIATIONS
from engine.app.services.model_registry import model_registry
from engine.app.services.solvers.criminal_age_solver import criminal_age_solver
from engine.app.services.two_pass_engine import two_pass_engine, InheritanceSlots

router = APIRouter()


class QueryInspectRequest(BaseModel):
    query: str = Field(..., description="Văn bản đề thi hoặc truy vấn cần phân tích tiền xử lý")


class InheritanceVerifyRequest(BaseModel):
    query: str = Field(..., description="Đề bài tình huống chia di sản thừa kế dân sự")
    slots_override: Optional[dict] = Field(
        None,
        description="Tham số What-If ghi đè trực tiếp lên InheritanceSlots",
    )


class CriminalAgeVerifyRequest(BaseModel):
    query: str = Field(..., description="Đề bài tình huống xác định độ tuổi chịu trách nhiệm hình sự")


class GuardrailAuditRequest(BaseModel):
    text: str = Field(..., description="Nội dung câu trả lời pháp lý cần kiểm toán trích dẫn")
    query: Optional[str] = Field("", description="Đề bài gốc để đối chiếu độ lệch ngữ cảnh")
    archetype: Optional[str] = Field("", description="Dạng bài thi nếu cần kiểm tra chuẩn Barem")


@router.post("/verify/preprocess")
def verify_query_preprocessing(req: QueryInspectRequest):
    """Phân tích chi tiết quá trình sửa lỗi OCR, chuẩn hóa viết tắt, bóc tách lượng từ và phân rã câu hỏi."""
    raw = req.query or ""
    normalized = query_preprocessor.rewrite_legal_query(raw)
    flags = query_preprocessor.extract_quantifier_and_polarity_flags(normalized)
    sub_questions = query_preprocessor.split_multi_questions(raw)
    archetype = model_registry.detect_archetype(normalized) if normalized.strip() else "THEORY_CONCEPT"

    raw_lower = raw.lower()
    expanded_terms = [
        {"abbr": abbr, "expansion": exp}
        for abbr, exp in LEGAL_ABBREVIATIONS
        if abbr in raw_lower and exp in normalized.lower() and exp not in raw_lower
    ]

    return {
        "raw_query": raw,
        "normalized_query": normalized,
        "was_modified": raw.strip() != normalized.strip(),
        "detected_archetype": archetype,
        "expanded_abbreviations": expanded_terms,
        "quantifier_polarity_flags": flags.model_dump(),
        "sub_questions_count": len(sub_questions),
        "sub_questions": [
            {
                "index": idx,
                "question": sq,
                "archetype": model_registry.detect_archetype(sq),
            }
            for idx, sq in enumerate(sub_questions, 1)
        ],
    }


@router.post("/verify/inheritance")
def verify_inheritance_sandbox(req: InheritanceVerifyRequest):
    """Thực thi trực tiếp Two-Pass Engine & AST Sandbox trên bài toán chia thừa kế (hỗ trợ slots_override What-If)."""
    clean_q = query_preprocessor.rewrite_legal_query(req.query or "")
    if req.slots_override and isinstance(req.slots_override, dict):
        base_slots = two_pass_engine.extract_slots(clean_q) if clean_q.strip() else InheritanceSlots()
        merged_dict = base_slots.model_dump()
        valid_fields = set(InheritanceSlots.model_fields.keys())
        for k, v in req.slots_override.items():
            if k in valid_fields and v is not None:
                merged_dict[k] = v
        # Tính lại di_san_thuc_te nếu tài sản/nợ bị ghi đè mà không truyền trực tiếp di_san_thuc_te
        if "di_san_thuc_te" not in req.slots_override and any(
            k in req.slots_override for k in ("tai_san_chung", "tai_san_rieng", "nghia_vu_tai_san", "co_vo_chong")
        ):
            ts_c = float(merged_dict.get("tai_san_chung") or 0.0)
            ts_r = float(merged_dict.get("tai_san_rieng") or 0.0)
            no_val = float(merged_dict.get("nghia_vu_tai_san") or 0.0)
            p_chung = (ts_c / 2.0) if merged_dict.get("co_vo_chong") else ts_c
            merged_dict["di_san_thuc_te"] = round(max(0.0, p_chung + ts_r - no_val), 2)
        if not merged_dict.get("co_di_chuc"):
            merged_dict["nguoi_bao_ve_644"] = []
        res = two_pass_engine.solve_with_slots(InheritanceSlots(**merged_dict))
    else:
        res = two_pass_engine.solve(clean_q)

    comp = res.computed_vars or {}
    di_san = float(comp.get("di_san", 0.0))

    phan_chia = comp.get("phan_chia_chi_tiet")
    if isinstance(phan_chia, dict) and phan_chia:
        distributed = round(sum(float(v) for v in phan_chia.values()), 2)
    elif res.slots.co_di_chuc:
        distributed = float(comp.get("tong_trich_644", 0.0)) + float(comp.get("di_chuc_thuc_nhan", 0.0)) + float(comp.get("chia_theo_phap_luat", 0.0))
    else:
        distributed = float(comp.get("chia_theo_phap_luat", 0.0))

    conservation_delta = abs(di_san - distributed)
    estate_conserved = conservation_delta <= 1.0 or (di_san > 0 and res.slots.hang_1_so_nguoi == 0 and not res.slots.co_di_chuc)

    return {
        "normalized_query": clean_q,
        "ast_latency_ms": res.ast_latency_ms,
        "slots": res.slots.model_dump(),
        "pal_code": res.pal_code,
        "computed_vars": comp,
        "estate_conservation": {
            "net_estate_vnd": di_san,
            "total_distributed_vnd": distributed,
            "delta_vnd": round(conservation_delta, 4),
            "is_conserved": estate_conserved,
        },
        "solution_text": res.solution_text,
    }


@router.post("/verify/criminal-age")
def verify_criminal_age_liability(req: CriminalAgeVerifyRequest):
    """Thực thi bộ giải tất định đối chiếu Điều 9 và Điều 12 BLHS 2015 chính xác đến từng ngày."""
    clean_q = query_preprocessor.rewrite_legal_query(req.query or "")
    dob, crime_date = criminal_age_solver.extract_dates(clean_q)
    res = criminal_age_solver.solve(clean_q)

    return {
        "normalized_query": clean_q,
        "extracted_dob": dob.isoformat() if dob else None,
        "extracted_crime_date": crime_date.isoformat() if crime_date else None,
        "age_str": res.age_str,
        "age_years": res.age_years,
        "age_months": res.age_months,
        "severity": res.severity,
        "is_liable": res.is_liable,
        "conclusion": res.conclusion,
        "citation": res.citation,
        "clause_2_article_12_catalog": sorted(criminal_age_solver.ART_12_CLAUSE_2_CATALOG),
        "solution_text": res.solution_text,
    }


@router.post("/verify/guardrail")
def verify_citation_guardrail(req: GuardrailAuditRequest):
    """Kiểm toán toàn bộ trích dẫn điều luật trong văn bản đối chiếu trực tiếp với SQLite WAL."""
    corrected_text, guardrail_res, meta = citation_guardrail.auto_correct_and_assemble(
        answer_text=req.text or "",
        query=req.query or "",
        archetype=req.archetype or "",
    )
    return {
        "original_text": req.text or "",
        "audited_text": corrected_text,
        "was_modified": (req.text or "").strip() != corrected_text.strip(),
        "guardrail": guardrail_res.model_dump(),
        "audit_meta": meta,
    }
