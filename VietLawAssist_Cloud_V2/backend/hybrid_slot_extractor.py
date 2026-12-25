"""Hybrid Slot Extractor (LLM Structured JSON fallback) & Conditional Guidance for Layer A."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator

from VietLawAssist_Cloud_V2.contracts.solver_models import (
    CrimeSeverity,
    CriminalAgeInput,
    HeirNode,
    HeirRelation,
    HeirStatus,
    InheritanceCaseState,
)


class _LLMHeirSlot(BaseModel):
    name: str
    relation: str
    status: str = "ALIVE"
    is_minor: bool = False
    is_incapacitated: bool = False
    is_incapable_of_work: bool = False
    will_share_fraction: Optional[str] = None
    will_amount_vnd: Optional[int] = None
    children_names: List[str] = Field(default_factory=list)

    @field_validator("status", mode="before")
    @classmethod
    def _coerce_status(cls, v: Any) -> str:
        return "ALIVE" if v is None else str(v)

    @field_validator("is_minor", "is_incapacitated", "is_incapable_of_work", mode="before")
    @classmethod
    def _coerce_bools(cls, v: Any) -> bool:
        return False if v is None else bool(v)

    @field_validator("children_names", mode="before")
    @classmethod
    def _coerce_children(cls, v: Any) -> List[str]:
        return [] if v is None else list(v)


class _LLMInheritanceSlots(BaseModel):
    decedent_name: Optional[str] = None
    deceased_name: Optional[str] = None
    spouse_name: Optional[str] = None
    separate_asset_vnd: Optional[int] = None
    tai_san_rieng_vnd: Optional[int] = None
    joint_asset_vnd: Optional[int] = None
    tai_san_chung_vnd: Optional[int] = None
    no_chung_vo_chong_vnd: int = 0
    personal_debt_vnd: int = 0
    no_rieng_vnd: int = 0
    funeral_cost_vnd: int = 0
    chi_phi_mai_tang_vnd: int = 0
    stated_net_estate_vnd: Optional[int] = None
    has_will: Optional[bool] = None
    has_valid_will: Optional[bool] = None
    will_is_invalid: bool = False
    has_unborn_child: bool = False
    will_beneficiaries: List[str] = Field(default_factory=list)
    heirs: List[_LLMHeirSlot] = Field(default_factory=list)
    missing_facts: List[str] = Field(default_factory=list)

    @field_validator(
        "no_chung_vo_chong_vnd",
        "personal_debt_vnd",
        "no_rieng_vnd",
        "funeral_cost_vnd",
        "chi_phi_mai_tang_vnd",
        mode="before",
    )
    @classmethod
    def _coerce_int_zero(cls, v: Any) -> int:
        return 0 if v is None else int(v)

    @field_validator("will_is_invalid", "has_unborn_child", mode="before")
    @classmethod
    def _coerce_will_invalid(cls, v: Any) -> bool:
        return False if v is None else bool(v)

    @field_validator("will_beneficiaries", "heirs", "missing_facts", mode="before")
    @classmethod
    def _coerce_lists(cls, v: Any) -> list:
        return [] if v is None else list(v)


class _LLMCriminalAgeSlots(BaseModel):
    subject_name: str = "Chủ thể"
    age_years: Optional[float] = None
    offense_name: Optional[str] = None
    article_number: Optional[int] = None
    offense_article_blhs: Optional[int] = None
    clause_number: Optional[int] = None
    offense_clause_blhs: Optional[int] = None
    max_penalty_years: Optional[float] = None
    is_life_or_death: bool = False
    severity: Optional[str] = None
    is_intentional: Optional[bool] = None
    missing_facts: List[str] = Field(default_factory=list)

    @field_validator("subject_name", mode="before")
    @classmethod
    def _coerce_subj(cls, v: Any) -> str:
        return "Chủ thể" if v is None or not str(v).strip() else str(v)

    @field_validator("is_life_or_death", mode="before")
    @classmethod
    def _coerce_lod(cls, v: Any) -> bool:
        return False if v is None else bool(v)

    @field_validator("missing_facts", mode="before")
    @classmethod
    def _coerce_missing(cls, v: Any) -> List[str]:
        return [] if v is None else list(v)


def _extract_json_block(text: str) -> Dict[str, Any]:
    raw = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw, flags=re.DOTALL)
    if m:
        raw = m.group(1)
    else:
        s, e = raw.find("{"), raw.rfind("}")
        if s != -1 and e != -1 and e > s:
            raw = raw[s : e + 1]
    return json.loads(raw)


def _map_relation(raw: str) -> HeirRelation:
    key = (raw or "").strip().upper()
    mapping = {
        "SPOUSE": HeirRelation.SPOUSE,
        "CHILD": HeirRelation.CHILD,
        "ADOPTED_CHILD": HeirRelation.CHILD,
        "STEP_CHILD": HeirRelation.CHILD,
        "PARENT": HeirRelation.FATHER,
        "FATHER": HeirRelation.FATHER,
        "MOTHER": HeirRelation.MOTHER,
        "SIBLING": HeirRelation.SIBLING,
        "GRANDCHILD": HeirRelation.GRANDCHILD_REPRESENTATION,
        "GRANDCHILD_REPRESENTATION": HeirRelation.GRANDCHILD_REPRESENTATION,
        "OUTSIDER": HeirRelation.OTHER_WILL_BENEFICIARY,
        "OTHER_WILL_BENEFICIARY": HeirRelation.OTHER_WILL_BENEFICIARY,
    }
    return mapping.get(key, HeirRelation.OTHER_WILL_BENEFICIARY)


def _map_status(raw: str) -> HeirStatus:
    key = (raw or "").strip().upper()
    aliases = {
        "REFUSED": HeirStatus.DISCLAIMED_620,
        "DISCLAIMED": HeirStatus.DISCLAIMED_620,
        "UNWORTHY": HeirStatus.UNWORTHY_621,
    }
    if key in aliases:
        return aliases[key]
    for st in HeirStatus:
        if st.value == key:
            return st
    return HeirStatus.ALIVE


def extract_inheritance_slots_via_llm(query: str, llm_client: Any) -> Optional[Dict[str, Any]]:
    """Call LLM at temp=0.0 to extract strict InheritanceCaseState JSON without inventing missing facts."""
    if llm_client is None:
        return None
    system_prompt = (
        "Bạn là bộ trích xuất dữ kiện thừa kế JSON. "
        "QUY TẮC BẮT BUỘC:\n"
        "1. Chỉ trích xuất dữ kiện có rõ trong đề bài; trường nào đề KHÔNG nêu phải để null hoặc danh sách rỗng, "
        "TUYỆT ĐỐI KHÔNG tự suy diễn thêm vợ/chồng/con/cha mẹ nếu đề không nhắc.\n"
        "2. Nếu di chúc cho số tiền cụ thể bằng VNĐ (vd '300 triệu cho bạn X', '100 triệu cho vợ B và 800 triệu cho bạn X'), "
        "điền `will_amount_vnd` (số nguyên VNĐ) cho đúng người hưởng đó và để `will_share_fraction=null`.\n"
        "3. Nếu đề đếm người thừa kế không đặt tên (vd 'vợ và hai con', 'cha mẹ đều còn sống', 'một con đẻ và một con nuôi'), "
        "phải tạo đủ từng phần tử trong `heirs` ('Vợ', 'Con thứ nhất', 'Con thứ hai', 'Cha', 'Mẹ', 'Con đẻ', 'Con nuôi') với đúng `relation` — KHÔNG đưa vào `missing_facts`.\n"
        "4. Nếu con chết trước/chết cùng và có con ('có hai con là D và E'), đặt `status='PREDECEASED'` và `children_names=['D', 'E']`.\n"
        "5. Giữ đúng `relation='SIBLING'` cho anh/chị/em ruột và `relation='OTHER_WILL_BENEFICIARY'` cho bạn/người ngoài, KHÔNG gán thành `CHILD` hay `SPOUSE`.\n"
        "6. Nếu đề cho sẵn di sản ròng ('di sản ròng 900 triệu', '600 triệu sau khi trả nợ'), điền `stated_net_estate_vnd`.\n"
        "7. Nếu đề nêu đang mang thai / đã thành thai, đặt `has_unborn_child=true` và KHÔNG thêm thai nhi vào `heirs`.\n"
        "Trả về DUY NHẤT 1 JSON object theo mẫu:\n"
        '{"deceased_name": str, "spouse_name": str|null, "tai_san_rieng_vnd": int|null, "tai_san_chung_vnd": int|null, '
        '"no_chung_vo_chong_vnd": int, "no_rieng_vnd": int, "chi_phi_mai_tang_vnd": int, "stated_net_estate_vnd": int|null, '
        '"has_valid_will": bool|null, "has_unborn_child": bool, "will_beneficiaries": [str], '
        '"heirs": [{"name": str, "relation": "SPOUSE|CHILD|FATHER|MOTHER|SIBLING|OTHER_WILL_BENEFICIARY", '
        '"status": "ALIVE|PREDECEASED|DISCLAIMED_620|DISINHERITED|UNWORTHY_621", "is_minor": bool, "is_incapable_of_work": bool, '
        '"will_share_fraction": str|null, "will_amount_vnd": int|null, "children_names": [str]}], '
        '"missing_facts": [str]}'
    )
    try:
        raw = llm_client.chat_sync(
            [{"role": "system", "content": system_prompt}, {"role": "user", "content": query}],
            temperature=0.0,
            max_tokens=700,
        )
        parsed = _LLMInheritanceSlots.model_validate(_extract_json_block(raw))
    except Exception:
        return None

    sep_vnd = parsed.tai_san_rieng_vnd if parsed.tai_san_rieng_vnd is not None else parsed.separate_asset_vnd
    jnt_vnd = parsed.tai_san_chung_vnd if parsed.tai_san_chung_vnd is not None else parsed.joint_asset_vnd
    if sep_vnd is None and jnt_vnd is None and parsed.stated_net_estate_vnd is None:
        return {"state": None, "parsed_slots": parsed.model_dump(), "missing_facts": parsed.missing_facts or ["Giá trị di sản"]}

    if not parsed.heirs:
        return {
            "state": None,
            "parsed_slots": parsed.model_dump(),
            "missing_facts": parsed.missing_facts or [
                "Tình trạng những người thừa kế thuộc hàng thừa kế thứ nhất và nhóm hưởng kỷ phần bắt buộc theo Điều 644 BLDS 2015 (vợ/chồng, cha mẹ, con chưa thành niên hoặc không có khả năng lao động)"
            ],
        }

    has_will = bool(parsed.has_valid_will if parsed.has_valid_will is not None else parsed.has_will)
    beneficiary_names = [b.strip() for b in parsed.will_beneficiaries if b and b.strip()]
    any_explicit_will = any(
        h.will_amount_vnd is not None or bool(h.will_share_fraction)
        for h in parsed.heirs
    )
    equal_will_share = (
        f"1/{len(beneficiary_names)}"
        if (has_will and beneficiary_names and not any_explicit_will)
        else None
    )

    heirs: List[HeirNode] = []
    seen_names: set[str] = set()
    inferred_spouse: Optional[str] = parsed.spouse_name
    for idx, h in enumerate(parsed.heirs, start=1):
        rel = _map_relation(h.relation)
        if rel == HeirRelation.SPOUSE and inferred_spouse is None:
            inferred_spouse = h.name
        w_frac = h.will_share_fraction
        if w_frac is None and equal_will_share and any(b.lower() == h.name.strip().lower() for b in beneficiary_names):
            w_frac = equal_will_share
        seen_names.add(h.name.strip().lower())
        heirs.append(
            HeirNode(
                id=f"heir_{idx}",
                name=h.name,
                relation=rel,
                status=_map_status(h.status),
                is_minor=h.is_minor,
                is_incapable_of_work=bool(h.is_incapacitated or h.is_incapable_of_work),
                will_share_fraction=w_frac,
                will_amount_vnd=h.will_amount_vnd,
                children=[
                    HeirNode(
                        id=f"heir_{idx}_c{j}",
                        name=cn,
                        relation=HeirRelation.GRANDCHILD_REPRESENTATION,
                        status=HeirStatus.ALIVE,
                    )
                    for j, cn in enumerate(h.children_names, start=1)
                ],
            )
        )
    if has_will and beneficiary_names:
        for extra_idx, bname in enumerate(beneficiary_names, start=len(heirs) + 1):
            if bname.lower() not in seen_names:
                heirs.append(
                    HeirNode(
                        id=f"heir_{extra_idx}",
                        name=bname,
                        relation=HeirRelation.OTHER_WILL_BENEFICIARY,
                        status=HeirStatus.ALIVE,
                        will_share_fraction=equal_will_share,
                    )
                )

    deceased = (parsed.deceased_name or parsed.decedent_name or "Người để lại di sản").strip()
    q_low = (query or "").lower()
    has_debt_cue = bool(
        re.search(r"\b(?:nợ|vay|nghĩa\s+vụ\s+tài\s+sản|trả\s+nợ|chủ\s+nợ|tiền\s+nợ)\b", q_low)
    )
    has_funeral_cue = bool(
        re.search(r"\b(?:mai\s+táng|tang\s+lễ|chôn\s+cất|đám\s+tang)\b", q_low)
    )

    no_chung = parsed.no_chung_vo_chong_vnd if has_debt_cue else 0
    no_rieng = (parsed.no_rieng_vnd or parsed.personal_debt_vnd) if has_debt_cue else 0
    if no_chung > 0 and no_chung == no_rieng:
        if "nợ chung" not in q_low and "nợ riêng" in q_low:
            no_chung = 0
        elif "nợ riêng" not in q_low and "nợ chung" in q_low:
            no_rieng = 0
    ts_chung = jnt_vnd or 0
    ts_rieng = sep_vnd or 0
    if no_chung > 0 and no_chung == ts_chung and not re.search(r"nợ\s+chung", q_low):
        no_chung = 0
    if ts_chung > 0 and ts_chung == ts_rieng:
        if "tài sản chung" not in q_low and "tài sản riêng" in q_low:
            ts_chung = 0
        elif "tài sản riêng" not in q_low and "tài sản chung" in q_low:
            ts_rieng = 0

    # Deterministic birth-year vs death-year minor check (e.g., D born 1999, E born 2001, B died 2014 -> ages 15, 13)
    death_m = re.search(r"năm\s+(\d{4})[^.\n]{0,40}\b(?:chết|qua\s+đời|mất)\b", q_low)
    if not death_m:
        death_m = re.search(r"\b(?:chết|qua\s+đời|mất)\b[^.\n]{0,30}năm\s+(\d{4})", q_low)
    if death_m:
        death_year = int(death_m.group(1))
        for heir in heirs:
            h_name_esc = re.escape(heir.name.strip().lower())
            bm = re.search(rf"\b{h_name_esc}\b\s*\([^)]*(?:sinh\s+năm|sn)\s*(\d{{4}})", q_low)
            if not bm:
                bm = re.search(rf"\b{h_name_esc}\b[^,.;\n]{{0,20}}(?:sinh\s+năm|sn)\s*(\d{{4}})", q_low)
            if bm:
                age_at_death = death_year - int(bm.group(1))
                if 0 <= age_at_death < 18:
                    heir.is_minor = True

    chi_phi_mai_tang = (parsed.chi_phi_mai_tang_vnd or parsed.funeral_cost_vnd) if has_funeral_cue else 0

    state = InheritanceCaseState(
        deceased_name=deceased,
        spouse_name=inferred_spouse,
        tai_san_chung_vnd=ts_chung,
        tai_san_rieng_vnd=ts_rieng,
        no_chung_vo_chong_vnd=no_chung,
        no_rieng_vnd=no_rieng,
        chi_phi_mai_tang_vnd=chi_phi_mai_tang,
        stated_net_estate_vnd=parsed.stated_net_estate_vnd,
        has_valid_will=has_will,
        will_is_invalid=parsed.will_is_invalid,
        heirs=heirs,
    )
    has_unborn = bool(
        parsed.has_unborn_child
        or re.search(r"mang\s+thai|thành\s+thai|thai\s+nhi", query or "", re.IGNORECASE)
    )
    return {
        "state": state,
        "parsed_slots": parsed.model_dump(),
        "missing_facts": parsed.missing_facts,
        "has_unborn_child": has_unborn,
    }


def extract_criminal_age_slots_via_llm(query: str, llm_client: Any) -> Optional[Dict[str, Any]]:
    """Call LLM at temp=0.0 to extract strict CriminalAgeInput JSON without inventing missing facts."""
    if llm_client is None:
        return None
    system_prompt = (
        "Bạn là bộ trích xuất dữ kiện tuổi chịu trách nhiệm hình sự (JSON). "
        "QUY TẮC BẮT BUỘC: Chỉ trích xuất dữ kiện có rõ trong đề; trường nào đề KHÔNG nêu phải để null. "
        "Trả về DUY NHẤT 1 JSON object theo mẫu:\n"
        '{"subject_name": str, "age_years": float|null, "offense_name": str|null, "offense_article_blhs": int|null, '
        '"offense_clause_blhs": int|null, "max_penalty_years": int|null, "is_life_or_death": bool, "missing_facts": [str]}'
    )
    try:
        raw = llm_client.chat_sync(
            [{"role": "system", "content": system_prompt}, {"role": "user", "content": query}],
            temperature=0.0,
            max_tokens=400,
        )
        parsed = _LLMCriminalAgeSlots.model_validate(_extract_json_block(raw))
    except Exception:
        return None

    if parsed.age_years is None:
        return {"input": None, "parsed_slots": parsed.model_dump(), "missing_facts": parsed.missing_facts or ["Độ tuổi chính xác tại thời điểm thực hiện hành vi"]}

    art = parsed.offense_article_blhs if parsed.offense_article_blhs is not None else parsed.article_number
    clause = parsed.offense_clause_blhs if parsed.offense_clause_blhs is not None else parsed.clause_number
    if parsed.age_years >= 14.0 and parsed.age_years < 16.0 and parsed.max_penalty_years is None and not parsed.is_life_or_death and clause is None and parsed.severity is None:
        return {
            "input": None,
            "parsed_slots": parsed.model_dump(),
            "missing_facts": parsed.missing_facts or ["Khoản áp dụng hoặc mức cao nhất của khung hình phạt để phân loại tội phạm theo Điều 9 BLHS 2015"],
        }

    sev: Optional[CrimeSeverity] = None
    if parsed.severity:
        try:
            sev = CrimeSeverity(parsed.severity.strip().upper())
        except ValueError:
            sev = None
    if sev is None and parsed.is_life_or_death:
        sev = CrimeSeverity.EXTREMELY_SERIOUS
    max_years = int(round(parsed.max_penalty_years)) if parsed.max_penalty_years is not None else (20 if parsed.is_life_or_death else None)
    offense_label = (parsed.offense_name or (f"Tội theo Điều {art} BLHS 2015" if art else "Hành vi phạm tội")).strip()

    model_input = CriminalAgeInput(
        subject_name=parsed.subject_name,
        age_years=parsed.age_years,
        offense_name=offense_label,
        offense_article_blhs=art,
        offense_clause_blhs=clause,
        max_penalty_years=max_years,
        severity=sev,
        is_intentional=parsed.is_intentional,
    )
    return {"input": model_input, "parsed_slots": parsed.model_dump(), "missing_facts": parsed.missing_facts}


def build_conditional_guidance(
    mode: str,
    query: str,
    missing_fields: Optional[List[str]] = None,
    partial_facts: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Construct structured conditional branching (TH1 / TH2) when decisive facts are missing."""
    norm_mode = (mode or "").strip().upper()
    missing = list(missing_fields or [])
    q_low = (query or "").lower()

    if norm_mode == "CIVIL_INHERIT":
        has_will_cue = "di chúc" in q_low
        if not missing:
            missing = [
                "Tình trạng còn sống của những người thuộc diện hưởng thừa kế không phụ thuộc vào nội dung di chúc theo Điều 644 BLDS 2015 (vợ/chồng, cha đẻ, mẹ đẻ, con chưa thành niên hoặc con đã thành niên nhưng không có khả năng lao động)."
            ]
        branches = (
            [
                "Trường hợp 1 (Không có người thuộc Điều 644 BLDS 2015): Toàn bộ di sản ròng được chia đúng theo di chúc hợp pháp cho người được chỉ định.",
                "Trường hợp 2 (Có k người thuộc Điều 644 BLDS 2015): Mỗi người thuộc Điều 644 được hưởng tối thiểu 2/3 của một suất thừa kế theo pháp luật (tính trên hàng thừa kế thứ nhất theo Điều 651); phần di sản còn lại sau khi trích cho nhóm Điều 644 mới chia theo di chúc.",
            ]
            if has_will_cue
            else [
                "Trường hợp 1 (Có di chúc hợp pháp và không vi phạm Điều 644): Chia theo di chúc (Điều 659 BLDS 2015), trừ phần bắt buộc nếu có người thuộc Điều 644.",
                "Trường hợp 2 (Không có di chúc hoặc di chúc không hợp pháp): Chia đều theo pháp luật cho hàng thừa kế thứ nhất theo Điều 650, Điều 651 BLDS 2015 (kèm Điều 652 nếu có thừa kế thế vị).",
            ]
        )
        return {
            "status": "CONDITIONAL",
            "mode": "CIVIL_INHERIT",
            "known_facts": partial_facts or {},
            "missing_fields": missing,
            "branches": branches,
            "legal_basis_hints": ["BLDS2015_D612", "BLDS2015_D644", "BLDS2015_D651", "BLDS2015_D659"],
        }

    if norm_mode == "CRIMINAL_AGE":
        if not missing:
            missing = [
                "Khoản áp dụng cụ thể hoặc mức cao nhất của khung hình phạt (Điều 9 BLHS 2015) và/hoặc độ tuổi chính xác tại thời điểm phạm tội (Điều 12 BLHS 2015)."
            ]
        return {
            "status": "CONDITIONAL",
            "mode": "CRIMINAL_AGE",
            "known_facts": partial_facts or {},
            "missing_fields": missing,
            "branches": [
                "Trường hợp 1 (Nếu người thực hiện đủ 14 đến dưới 16 tuổi và tội thuộc loại ít nghiêm trọng hoặc nghiêm trọng — mức cao nhất đến 7 năm tù): KHÔNG phải chịu trách nhiệm hình sự theo khoản 2 Điều 12 BLHS 2015.",
                "Trường hợp 2 (Nếu tội thuộc loại rất nghiêm trọng hoặc đặc biệt nghiêm trọng — mức cao nhất trên 7 năm tù VÀ nằm trong danh mục khoản 2 Điều 12, hoặc người thực hiện đã đủ 16 tuổi theo khoản 1 Điều 12): PHẢI chịu trách nhiệm hình sự.",
            ],
            "legal_basis_hints": ["BLHS2015_D9", "BLHS2015_D12"],
        }

    return {
        "status": "CONDITIONAL",
        "mode": norm_mode,
        "known_facts": partial_facts or {},
        "missing_fields": missing or ["Dữ kiện pháp lý bổ sung để chốt kết luận duy nhất."],
        "branches": [],
        "legal_basis_hints": [],
    }
