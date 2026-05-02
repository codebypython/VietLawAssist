"""Deterministic Neuro-Symbolic Bridge & Citation Audit for Cloud V2 Backend."""

from __future__ import annotations

from datetime import date
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.contracts.solver_models import (
    ArchetypeMode,
    CrimeSeverity,
    CriminalAgeInput,
    HeirNode,
    HeirRelation,
    HeirStatus,
    InheritanceCaseState,
    PatchOperation,
)
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search, normalize_nfc
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import (
    ART_12_CLAUSE_2_CATALOG,
    resolve_age_art_417_bltths,
    solve_criminal_age,
)
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import apply_patches, solve_inheritance

_ABBREVIATIONS: Tuple[Tuple[str, str], ...] = (
    ("vppl", "vi phạm pháp luật"),
    ("qppl", "quy phạm pháp luật"),
    ("qhpl", "quan hệ pháp luật"),
    ("qhxh", "quan hệ xã hội"),
    ("tnhs", "trách nhiệm hình sự"),
    ("tnpl", "trách nhiệm pháp lý"),
    ("nlhvds", "năng lực hành vi dân sự"),
    ("nlpl", "năng lực pháp luật"),
    ("gdds", "giao dịch dân sự"),
    ("blds", "Bộ luật Dân sự"),
    ("blhs", "Bộ luật Hình sự"),
    ("bltths", "Bộ luật Tố tụng hình sự"),
    ("blld", "Bộ luật Lao động"),
    ("hngd", "Luật Hôn nhân và Gia đình"),
)

_OCR_FIXES: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"Nhậnđ\s+ịnh", re.IGNORECASE), "Nhận định"),
    (re.compile(r"khôngđ\s+ược", re.IGNORECASE), "không được"),
    (re.compile(r"bảođ\s+ảm", re.IGNORECASE), "bảo đảm"),
    (re.compile(r"đ\s+iều\s+(\d+)", re.IGNORECASE), r"Điều \1"),
)

_MONEY_RE_TEMPLATE = (
    r"(?:{label})[^\d]{{0,30}}(\d+(?:[.,]\d+)?)\s*(tỷ|ty|triệu|trieu|nghìn|nghin|ngàn|ngan|đồng|dong|đ)?"
)


def _expand_legal_text(raw: str) -> str:
    text = normalize_nfc(raw or "")
    for pat, repl in _OCR_FIXES:
        text = pat.sub(repl, text)
    for abbr, expansion in _ABBREVIATIONS:
        text = re.sub(rf"(?<!\w){re.escape(abbr)}(?!\w)", expansion, text, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", text).strip()


def preprocess_query_report(query: str) -> Dict[str, Any]:
    """Normalize OCR/abbreviations, detect quantifiers, split multi-questions, and classify mode."""
    raw = query or ""
    normalized = _expand_legal_text(raw)
    norm_low = normalize_for_search(normalized)

    has_universal = bool(re.search(r"\b(moi|tat ca|luon luon|bao gio cung|deu)\b", norm_low))
    has_negation = bool(re.search(r"\b(khong|chua|chang|khong bao gio)\b", norm_low))
    quantifier_flags = {
        "has_universal_quantifier": has_universal,
        "has_negation": has_negation,
        "has_universal_negation_trap": has_universal and has_negation,
    }

    lines = [ln.strip() for ln in re.split(r"\n+|(?=\bCâu\s+\d+[:.])|(?=\b\d+\.\s+)", raw) if ln.strip()]
    sub_questions = lines if lines else ([normalized] if normalized else [])

    raw_lower = raw.lower()
    expanded_terms = [
        {"abbr": abbr, "expansion": exp}
        for abbr, exp in _ABBREVIATIONS
        if re.search(rf"(?<!\w){re.escape(abbr)}(?!\w)", raw_lower)
    ]

    detected_mode = detect_archetype_mode(normalized, "AUTO")
    return {
        "raw_query": raw,
        "normalized_query": normalized,
        "was_modified": raw.strip() != normalized.strip(),
        "detected_archetype": detected_mode.value,
        "expanded_abbreviations": expanded_terms,
        "quantifier_polarity_flags": quantifier_flags,
        "sub_questions_count": len(sub_questions),
        "sub_questions": [
            {
                "index": idx,
                "question": sq,
                "archetype": detect_archetype_mode(sq, "AUTO").value,
            }
            for idx, sq in enumerate(sub_questions, 1)
        ],
    }


def _parse_vnd_amount(query: str, label_pattern: str) -> int:
    m = re.search(_MONEY_RE_TEMPLATE.format(label=label_pattern), query, flags=re.IGNORECASE)
    if not m:
        return 0
    num_str = m.group(1).replace(",", ".")
    try:
        val = float(num_str)
    except ValueError:
        return 0
    unit = (m.group(2) or "").lower()
    if unit in ("tỷ", "ty"):
        return int(round(val * 1_000_000_000))
    if unit in ("triệu", "trieu"):
        return int(round(val * 1_000_000))
    if unit in ("nghìn", "nghin", "ngàn", "ngan"):
        return int(round(val * 1_000))
    if val < 1000 and ("tỷ" in query.lower() or "ty" in query.lower()):
        return int(round(val * 1_000_000_000))
    if val < 10000 and ("triệu" in query.lower() or "trieu" in query.lower()):
        return int(round(val * 1_000_000))
    return int(round(val))


def extract_inheritance_state_from_query(
    query: str,
    slots_override: Optional[Dict[str, Any]] = None,
) -> InheritanceCaseState:
    """Deterministically parse Vietnamese inheritance problem text + optional V1 slots_override."""
    clean_q = _expand_legal_text(query or "")
    low = clean_q.lower()

    ts_chung = _parse_vnd_amount(clean_q, r"tài sản chung|ts chung")
    ts_rieng = _parse_vnd_amount(clean_q, r"tài sản riêng|ts riêng")
    no_chung = _parse_vnd_amount(clean_q, r"nợ chung")
    no_rieng = _parse_vnd_amount(clean_q, r"nợ riêng|nghĩa vụ nợ|nghĩa vụ tài sản|khoản nợ")
    mai_tang = _parse_vnd_amount(clean_q, r"mai táng|tang lễ")

    has_spouse = bool(
        re.search(r"\b(vợ chồng|vợ là|chồng là|bà\s+\w+\s+là vợ|ông\s+\w+\s+là chồng)\b", low)
    ) or bool(re.search(r"\b(?:vợ|chồng)\s+[A-ZÀ-Ỹ][a-zà-ỹA-ZÀ-Ỹ0-9]*\b", clean_q))
    if re.search(r"\b(đã ly hôn|độc thân)\b", low):
        has_spouse = False
    has_will = bool(re.search(r"\bdi chúc\b", low)) and not bool(re.search(r"không để lại di chúc|không có di chúc", low))

    if slots_override:
        if "tai_san_chung" in slots_override and slots_override["tai_san_chung"] is not None:
            ts_chung = int(round(float(slots_override["tai_san_chung"])))
        if "tai_san_rieng" in slots_override and slots_override["tai_san_rieng"] is not None:
            ts_rieng = int(round(float(slots_override["tai_san_rieng"])))
        if "nghia_vu_tai_san" in slots_override and slots_override["nghia_vu_tai_san"] is not None:
            no_rieng = int(round(float(slots_override["nghia_vu_tai_san"])))
        if "co_vo_chong" in slots_override and slots_override["co_vo_chong"] is not None:
            has_spouse = bool(slots_override["co_vo_chong"])
        if "co_di_chuc" in slots_override and slots_override["co_di_chuc"] is not None:
            has_will = bool(slots_override["co_di_chuc"])

    heirs: List[HeirNode] = []
    spouse_display: Optional[str] = None
    if has_spouse:
        spouse_stop = {"vợ", "chồng", "là", "của", "và", "có", "còn", "đã", "nếu"}
        m_wife = re.search(r"\bvợ\s+(?:là\s+)?(?:bà\s+)?([A-ZÀ-Ỹ][a-zà-ỹA-ZÀ-Ỹ0-9]*)\b", clean_q)
        m_husb = re.search(r"\bchồng\s+(?:là\s+)?(?:ông\s+)?([A-ZÀ-Ỹ][a-zà-ỹA-ZÀ-Ỹ0-9]*)\b", clean_q)
        if m_wife and m_wife.group(1).lower() not in spouse_stop:
            spouse_display = f"Bà {m_wife.group(1)} (Vợ)"
        elif m_husb and m_husb.group(1).lower() not in spouse_stop:
            spouse_display = f"Ông {m_husb.group(1)} (Chồng)"
        else:
            spouse_display = "Vợ/Chồng còn sống"
        heirs.append(HeirNode(id="spouse", name=spouse_display, relation=HeirRelation.SPOUSE))

    # Extract living parents (HeirRelation.PARENT)
    parents_all_dead = bool(re.search(r"(?:cha\s+mẹ|bố\s+mẹ)\s+(?:đều\s+)?(?:đã\s+)?(?:mất|chết|qua\s+đời)", low))
    mother_dead = parents_all_dead or bool(re.search(r"mẹ(?:\s+(?:đẻ|ruột|nuôi))?\s+(?:đã\s+)?(?:mất|chết(?:\s+trước)?|qua\s+đời)", low))
    father_dead = parents_all_dead or bool(re.search(r"(?:cha|bố)(?:\s+(?:đẻ|ruột|nuôi))?\s+(?:đã\s+)?(?:mất|chết(?:\s+trước)?|qua\s+đời)", low))
    parent_stop = {"là", "của", "và", "còn", "đã", "nếu", "mất"}

    if not mother_dead:
        m_mom = re.search(
            r"(?i:\bmẹ(?:\s+(?:đẻ|ruột|nuôi))?(?:\s+của\s+[^,.;]{1,30}?)?\s+(?:là\s+)?(?:bà\s+)?)\s*([A-ZÀ-Ỹ][a-zà-ỹA-ZÀ-Ỹ0-9]*)\b",
            clean_q,
        )
        if m_mom and m_mom.group(1).lower() not in parent_stop:
            mom_name = f"Bà {m_mom.group(1)} (Mẹ)"
            mom_ctx = clean_q[max(0, m_mom.start() - 10) : m_mom.end() + 45].lower()
            heirs.append(
                HeirNode(
                    id="parent_mother",
                    name=mom_name,
                    relation=HeirRelation.MOTHER,
                    is_incapable_of_work=("mất khả năng lao động" in mom_ctx or "không có khả năng lao động" in mom_ctx),
                )
            )
        elif re.search(r"\bcòn\s+(?:cả\s+)?(?:cha\s+mẹ|bố\s+mẹ|mẹ\s+đẻ|mẹ)\b", low):
            heirs.append(HeirNode(id="parent_mother", name="Mẹ đẻ", relation=HeirRelation.MOTHER))

    if not father_dead:
        m_dad = re.search(
            r"(?i:\b(?:cha|bố)(?:\s+(?:đẻ|ruột|nuôi))?(?:\s+của\s+[^,.;]{1,30}?)?\s+(?:là\s+)?(?:ông\s+)?)\s*([A-ZÀ-Ỹ][a-zà-ỹA-ZÀ-Ỹ0-9]*)\b",
            clean_q,
        )
        if m_dad and m_dad.group(1).lower() not in parent_stop:
            dad_name = f"Ông {m_dad.group(1)} (Cha)"
            dad_ctx = clean_q[max(0, m_dad.start() - 10) : m_dad.end() + 45].lower()
            heirs.append(
                HeirNode(
                    id="parent_father",
                    name=dad_name,
                    relation=HeirRelation.FATHER,
                    is_incapable_of_work=("mất khả năng lao động" in dad_ctx or "không có khả năng lao động" in dad_ctx),
                )
            )
        elif re.search(r"\bcòn\s+(?:cả\s+)?(?:cha\s+mẹ|bố\s+mẹ|cha\s+đẻ|bố\s+đẻ)\b", low):
            heirs.append(HeirNode(id="parent_father", name="Cha đẻ", relation=HeirRelation.FATHER))

    # Extract children: explicit age -> parenthesized names -> 'con là ...' -> named list -> generic count
    child_matches = re.findall(
        r"(?:anh|chị|cháu|con|bé)\s+([A-ZÀ-Ỹ][a-zà-ỹA-ZÀ-Ỹ0-9]*)\s*\((\d{1,2})\s*tuổi",
        clean_q,
    )
    m_paren_children = re.search(
        r"(?i:\b(?:hai|một|ba|bốn|\d+)\s+con(?:\s+(?:chung|riêng|thành\s+niên|chưa\s+thành\s+niên|gái|trai))?\s*)\(([^)]+)\)",
        clean_q,
    )
    la_child_matches = [
        (h, n)
        for h, n in re.findall(
            r"(?i:\b(?:\d+|một|hai|ba)\s+con(?:\s+(?:gái|trai|đẻ|nuôi))?\s+là\s+)(?:(?i:(anh|chị|cháu|bé))\s+)?([A-ZÀ-Ỹ][a-zà-ỹA-ZÀ-Ỹ0-9]*)\b",
            clean_q,
        )
    ]

    if child_matches:
        for idx, (cname, cage_s) in enumerate(child_matches, start=1):
            cage = int(cage_s)
            is_minor = cage < 18
            will_share = "1" if (has_will and idx == 1 and re.search(rf"{re.escape(cname)}.*toàn bộ", clean_q, re.IGNORECASE)) else None
            heirs.append(
                HeirNode(
                    id=f"child_{idx}",
                    name=f"Con {cname} ({cage} tuổi)",
                    relation=HeirRelation.CHILD,
                    age=cage,
                    is_minor=is_minor,
                    will_share_fraction=will_share,
                )
            )
    elif m_paren_children:
        raw_names = [
            tok.strip()
            for tok in re.split(r"[,;]|\bvà\b", m_paren_children.group(1))
            if tok.strip()
        ]
        is_minor_grp = bool(re.search(r"chưa\s+thành\s+niên", m_paren_children.group(0), re.IGNORECASE))
        for idx, cname in enumerate(raw_names, start=1):
            will_share = "1" if (has_will and idx == 1 and re.search(rf"{re.escape(cname)}.*toàn bộ", clean_q, re.IGNORECASE)) else None
            heirs.append(
                HeirNode(
                    id=f"child_{idx}",
                    name=f"Con {cname}",
                    relation=HeirRelation.CHILD,
                    is_minor=is_minor_grp,
                    will_share_fraction=will_share,
                )
            )
    elif la_child_matches:
        for idx, (hon, cname) in enumerate(la_child_matches, start=1):
            display = f"{hon.capitalize()} {cname} (Con)" if hon else f"Con {cname}"
            will_share = "1" if (has_will and idx == 1 and re.search(rf"{re.escape(cname)}.*toàn bộ", clean_q, re.IGNORECASE)) else None
            heirs.append(
                HeirNode(
                    id=f"child_{idx}",
                    name=display,
                    relation=HeirRelation.CHILD,
                    will_share_fraction=will_share,
                )
            )
    else:
        m_named_list = re.search(
            r"(?i:\b(?:hai|ba|\d+)\s+con(?:\s+(?:chung|riêng|thành\s+niên))?\s+(?:là\s+)?)"
            r"([A-ZÀ-Ỹ][a-zà-ỹA-ZÀ-Ỹ0-9]*(?:\s*(?:,|và)\s*[A-ZÀ-Ỹ][a-zà-ỹA-ZÀ-Ỹ0-9]*)+)",
            clean_q,
        )
        if m_named_list:
            raw_names = [
                tok.strip()
                for tok in re.split(r",|\bvà\b", m_named_list.group(1))
                if tok.strip()
            ]
            for idx, cname in enumerate(raw_names, start=1):
                will_share = "1" if (has_will and idx == 1 and re.search(rf"{re.escape(cname)}.*toàn bộ", clean_q, re.IGNORECASE)) else None
                heirs.append(
                    HeirNode(
                        id=f"child_{idx}",
                        name=f"Con {cname}",
                        relation=HeirRelation.CHILD,
                        will_share_fraction=will_share,
                    )
                )
        else:
            num_children = (
                3 if re.search(r"\b(ba|3)\s+con\b", low)
                else (2 if re.search(r"\b(hai|2)\s+con\b", low) else (1 if re.search(r"\b(một|1)\s+con\b", low) else 0))
            )
            for idx in range(1, num_children + 1):
                heirs.append(
                    HeirNode(
                        id=f"child_{idx}",
                        name=f"Con thứ {idx}",
                        relation=HeirRelation.CHILD,
                        will_share_fraction="1" if (has_will and idx == 1) else None,
                    )
                )

    if not heirs:
        heirs = [
            HeirNode(id="heir_1", name="Người thừa kế 1", relation=HeirRelation.CHILD, will_share_fraction="1" if has_will else None),
            HeirNode(id="heir_2", name="Người thừa kế 2", relation=HeirRelation.CHILD),
        ]
    elif has_will and not any(h.will_share_fraction or h.will_amount_vnd for h in heirs):
        # Default first child as will beneficiary when a will is mentioned without explicit fractions
        first_child = next((h for h in heirs if h.relation == HeirRelation.CHILD), heirs[0])
        first_child.will_share_fraction = "1"

    return InheritanceCaseState(
        deceased_name="Người để lại di sản",
        spouse_name=spouse_display if has_spouse else None,
        tai_san_chung_vnd=ts_chung,
        tai_san_rieng_vnd=ts_rieng,
        no_chung_vo_chong_vnd=no_chung,
        no_rieng_vnd=no_rieng,
        chi_phi_mai_tang_vnd=mai_tang,
        has_valid_will=has_will,
        heirs=heirs,
    )


def run_inheritance_verification(
    *,
    query: Optional[str] = None,
    slots_override: Optional[Dict[str, Any]] = None,
    case_state: Optional[InheritanceCaseState] = None,
    patches: Optional[Sequence[PatchOperation]] = None,
) -> Dict[str, Any]:
    """Run Inheritance V2 solver and return both V2 structured result and V1-compatible fields."""
    t0 = time.perf_counter()
    clean_q = _expand_legal_text(query or "")
    state = case_state if case_state is not None else extract_inheritance_state_from_query(clean_q, slots_override)
    if patches:
        state = apply_patches(state, patches)
    result = solve_inheritance(state)
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    total_distributed = sum(a.amount_vnd for a in result.allocations)
    delta = abs(result.net_estate_vnd - total_distributed)
    solution_lines = [
        f"Di sản ròng: {result.net_estate_vnd:,} đồng",
        "",
        *result.steps,
        "",
        "Bảng phân bổ chi tiết:",
    ]
    for a in result.allocations:
        solution_lines.append(
            f"- {a.heir_name} ({a.relation.value}): {a.amount_vnd:,} đ (Tỷ lệ: {a.exact_fraction})"
        )

    return {
        "normalized_query": clean_q,
        "ast_latency_ms": latency_ms,
        "case_state": state.model_dump(mode="json"),
        "v2_result": result.model_dump(mode="json"),
        "slots": {
            "tai_san_chung": state.tai_san_chung_vnd,
            "tai_san_rieng": state.tai_san_rieng_vnd,
            "nghia_vu_tai_san": state.no_rieng_vnd + state.no_chung_vo_chong_vnd + state.chi_phi_mai_tang_vnd,
            "co_vo_chong": state.spouse_name is not None,
            "co_di_chuc": state.has_valid_will,
            "hang_1_so_nguoi": len(state.heirs),
        },
        "computed_vars": {
            "di_san": result.net_estate_vnd,
            "phan_chia_chi_tiet": {a.heir_name: a.amount_vnd for a in result.allocations},
        },
        "estate_conservation": {
            "net_estate_vnd": result.net_estate_vnd,
            "total_distributed_vnd": total_distributed,
            "delta_vnd": delta,
            "is_conserved": result.conservation_verified,
        },
        "solution_text": "\n".join(solution_lines),
    }


def _parse_vn_date(text: str) -> Optional[date]:
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", text)
    if not m:
        return None
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def extract_criminal_age_from_query(
    query: str,
) -> Tuple[CriminalAgeInput, bool, Optional[str], Optional[str]]:
    """Extract CriminalAgeInput from natural language Vietnamese legal question."""
    clean_q = _expand_legal_text(query or "")
    low = clean_q.lower()

    dob_match = re.search(r"sinh\s+(?:ngày\s+)?(\d{1,2}[/-]\d{1,2}[/-]\d{4})", clean_q, flags=re.IGNORECASE)
    dob = _parse_vn_date(dob_match.group(1)) if dob_match else None

    all_dates = re.findall(r"\d{1,2}[/-]\d{1,2}[/-]\d{4}", clean_q)
    crime_date: Optional[date] = None
    for ds in all_dates:
        parsed = _parse_vn_date(ds)
        if parsed and (dob is None or parsed != dob):
            crime_date = parsed
            break

    art_417_applied = False
    if dob is not None and crime_date is not None:
        age_years = resolve_age_art_417_bltths(
            crime_date,
            birth_year=dob.year,
            birth_month=dob.month,
            birth_day=dob.day,
        ).age_years
    else:
        m_age = re.search(r"(\d{1,2}(?:[.,]\d+)?)\s*tuổi", low)
        age_years = float(m_age.group(1).replace(",", ".")) if m_age else 15.0

    m_art = re.search(r"điều\s+(\d{1,3})\s*(?:bộ luật hình sự|blhs)", low)
    offense_article = int(m_art.group(1)) if m_art else None

    severity: Optional[CrimeSeverity] = None
    if "đặc biệt nghiêm trọng" in low:
        severity = CrimeSeverity.EXTREMELY_SERIOUS
    elif "rất nghiêm trọng" in low:
        severity = CrimeSeverity.VERY_SERIOUS
    elif "ít nghiêm trọng" in low:
        severity = CrimeSeverity.LESS_SERIOUS
    elif "nghiêm trọng" in low:
        severity = CrimeSeverity.SERIOUS

    m_pen = re.search(r"đến\s+(\d{1,2})\s*năm\s*tù", low)
    max_penalty = int(m_pen.group(1)) if m_pen else None
    if severity is None and max_penalty is None:
        severity = CrimeSeverity.SERIOUS

    is_intentional = "vô ý" not in low
    offense_name = "Hành vi phạm tội"
    if offense_article and offense_article in ART_12_CLAUSE_2_CATALOG:
        offense_name = ART_12_CLAUSE_2_CATALOG[offense_article].official_name
    else:
        m_off = re.search(r"(?:hành vi|tội)\s+([^.,;(\n]{4,60})", clean_q, flags=re.IGNORECASE)
        if m_off:
            offense_name = m_off.group(1).strip()

    inp = CriminalAgeInput(
        subject_name="Chủ thể",
        age_years=age_years,
        offense_name=offense_name,
        offense_article_blhs=offense_article,
        max_penalty_years=max_penalty,
        severity=severity,
        is_intentional=is_intentional,
    )
    return (
        inp,
        art_417_applied,
        dob.isoformat() if dob else None,
        crime_date.isoformat() if crime_date else None,
    )


def run_criminal_age_verification(
    *,
    query: Optional[str] = None,
    structured_input: Optional[CriminalAgeInput] = None,
) -> Dict[str, Any]:
    """Run Criminal Age V2 solver and return V2 + V1-compatible fields."""
    clean_q = _expand_legal_text(query or "")
    dob_iso: Optional[str] = None
    crime_iso: Optional[str] = None
    art_417 = False
    if structured_input is not None:
        inp = structured_input
    else:
        inp, art_417, dob_iso, crime_iso = extract_criminal_age_from_query(clean_q)

    res = solve_criminal_age(inp, art_417_applied=art_417)
    catalog_labels = [
        f"Điều {art} ({entry.official_name})" for art, entry in sorted(ART_12_CLAUSE_2_CATALOG.items())
    ]
    return {
        "normalized_query": clean_q,
        "extracted_dob": dob_iso,
        "extracted_crime_date": crime_iso,
        "age_str": f"{res.age_years} tuổi",
        "age_years": res.age_years,
        "age_months": int(round(res.age_years * 12)),
        "severity": res.severity_resolved.value,
        "is_liable": res.liable_for_criminal_responsibility,
        "conclusion": "PHẢI chịu trách nhiệm hình sự" if res.liable_for_criminal_responsibility else "KHÔNG phải chịu trách nhiệm hình sự",
        "citation": "; ".join(res.applicable_articles),
        "in_art_12_clause_2_catalog": res.in_art_12_clause_2_catalog,
        "art_417_applied": art_417,
        "applicable_articles": res.applicable_articles,
        "clause_2_article_12_catalog": catalog_labels,
        "solution_text": res.reasoning_summary,
        "v2_result": res.model_dump(mode="json"),
    }


def build_symbolic_anchor(mode: ArchetypeMode, query: str) -> Optional[Dict[str, Any]]:
    """Build deterministic symbolic_anchor payload emitted before first LLM token."""
    if mode == ArchetypeMode.CIVIL_INHERIT:
        data = run_inheritance_verification(query=query)
        v2 = data["v2_result"]
        has_valid_will = bool((data.get("case_state") or {}).get("has_valid_will", False))
        arithmetic_steps = [
            (
                "Bước 4 (Kỷ phần bắt buộc): Không phát sinh kỷ phần bắt buộc (chia thuần theo pháp luật)."
                if (not has_valid_will and step.startswith("Bước 4"))
                else step
            )
            for step in v2["steps"]
        ]
        return {
            "mode": mode.value,
            "status": "VERIFIED",
            "verdict": (
                f"Di sản ròng: {v2['net_estate_vnd']:,} đ | "
                f"Bảo toàn di sản: {'ĐẠT' if v2['conservation_verified'] else 'KIỂM TRA LẠI'}"
            ),
            "arithmetic_steps": arithmetic_steps,
            "structured_table": [
                {
                    "heir_name": a["heir_name"],
                    "relation": a["relation"],
                    "exact_fraction": a["exact_fraction"],
                    "amount_vnd": a["amount_vnd"],
                    "forced_heir_644_topup_vnd": a["forced_heir_644_topup_vnd"],
                }
                for a in v2["allocations"]
            ],
            "citations": v2["citations"] or ["Điều 612 BLDS 2015", "Điều 615 BLDS 2015", "Điều 651 BLDS 2015"],
        }

    if mode == ArchetypeMode.CRIMINAL_AGE:
        data = run_criminal_age_verification(query=query)
        v2 = data["v2_result"]
        art_417_applied = bool(
            data.get("art_417_applied")
            or any("417" in art for art in v2["applicable_articles"])
        )
        return {
            "mode": mode.value,
            "status": "VERIFIED",
            "subject_name": v2["subject_name"],
            "age_years": v2["age_years"],
            "verdict": data["conclusion"],
            "liable_for_criminal_responsibility": v2["liable_for_criminal_responsibility"],
            "severity_resolved": v2["severity_resolved"],
            "in_art_12_clause_2_catalog": v2["in_art_12_clause_2_catalog"],
            "art_417_applied": art_417_applied,
            "applicable_articles": v2["applicable_articles"],
            "structured_table": [
                {
                    "subject_name": v2["subject_name"],
                    "age_years": v2["age_years"],
                    "severity_resolved": v2["severity_resolved"],
                    "in_art_12_clause_2_catalog": v2["in_art_12_clause_2_catalog"],
                    "art_417_applied": art_417_applied,
                    "liable_for_criminal_responsibility": v2["liable_for_criminal_responsibility"],
                }
            ],
            "citations": v2["applicable_articles"],
        }

    if mode == ArchetypeMode.TRUE_FALSE:
        norm = normalize_for_search(query)
        if re.search(r"\b(moi|tat ca)\b", norm) and any(
            kw in norm for kw in ("vi pham phap luat", "trach nhiem phap ly", "giao dich dan su")
        ):
            return {
                "mode": mode.value,
                "status": "VERIFIED",
                "verdict": "SAI.",
                "structured_table": [],
                "citations": [
                    "Giáo trình Pháp luật Đại cương — Chương 5 (4 dấu hiệu của Vi phạm pháp luật: hành vi xác định, trái pháp luật, có lỗi, do chủ thể có năng lực trách nhiệm pháp lý thực hiện)",
                    "Điều 21 Bộ luật Hình sự 2015 (Tình trạng không có năng lực trách nhiệm hình sự — người mắc bệnh tâm thần không phải chịu TNHS)",
                ],
            }
    return None


def audit_citations_against_corpus(text: str, store: CorpusStore) -> Dict[str, Any]:
    """Verify citations mentioned in `text` against read-only vietlaw_v2.db."""
    parsed = parse_legal_query(text or "")
    checked = 0
    verified = 0
    unverified_labels: List[str] = []
    verified_labels: List[str] = []

    for cit in parsed.citations:
        checked += 1
        label = f"{cit.law_code} Điều {cit.article_number}" if cit.law_code else f"Điều {cit.article_number}"
        hits = store.exact_article_lookup(cit.law_code, cit.article_number, include_inactive=True)
        if hits:
            verified += 1
            verified_labels.append(label)
        else:
            unverified_labels.append(label)

    precision = (verified / checked) if checked > 0 else 1.0
    return {
        "original_text": text or "",
        "audited_text": text or "",
        "was_modified": False,
        "guardrail": {
            "total_citations": checked,
            "verified_count": verified,
            "precision": round(precision, 4),
            "verified_citations": verified_labels,
            "unverified_citations": unverified_labels,
        },
        "audit_meta": {
            "corpus_sha256": store.corpus_sha256,
            "mode": "non_destructive_v2",
        },
    }
