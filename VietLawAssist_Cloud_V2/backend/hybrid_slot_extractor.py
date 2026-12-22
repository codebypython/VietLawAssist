"""Hybrid Slot Extractor (LLM Structured JSON fallback) & Conditional Guidance for Layer A."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from VietLawAssist_Cloud_V2.contracts.solver_models import (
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
    children_names: List[str] = Field(default_factory=list)


class _LLMInheritanceSlots(BaseModel):
    decedent_name: str = "Người để lại di sản"
    separate_asset_vnd: Optional[int] = None
    joint_asset_vnd: Optional[int] = None
    personal_debt_vnd: int = 0
    funeral_cost_vnd: int = 0
    has_will: Optional[bool] = None
    will_beneficiaries: List[str] = Field(default_factory=list)
    heirs: List[_LLMHeirSlot] = Field(default_factory=list)
    missing_facts: List[str] = Field(default_factory=list)


class _LLMCriminalAgeSlots(BaseModel):
    subject_name: str = "Chủ thể"
    age_years: Optional[float] = None
    article_number: Optional[int] = None
    clause_number: Optional[int] = None
    max_penalty_years: Optional[float] = None
    is_life_or_death: bool = False
    missing_facts: List[str] = Field(default_factory=list)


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
        "PARENT": HeirRelation.PARENT,
        "ADOPTED_CHILD": HeirRelation.ADOPTED_CHILD,
        "STEP_CHILD": HeirRelation.STEP_CHILD,
        "GRANDCHILD": HeirRelation.GRANDCHILD,
        "OUTSIDER": HeirRelation.OUTSIDER,
    }
    return mapping.get(key, HeirRelation.OUTSIDER)


def _map_status(raw: str) -> HeirStatus:
    key = (raw or "").strip().upper()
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
        "QUY TẮC BẮT BUỘC: Chỉ trích xuất dữ kiện có rõ trong đề bài; trường nào đề KHÔNG nêu phải để null hoặc danh sách rỗng, "
        "TUYỆT ĐỐI KHÔNG tự suy diễn thêm vợ/chồng/con/cha mẹ nếu đề không nhắc. "
        "Trả về DUY NHẤT 1 JSON object theo mẫu:\n"
        '{"decedent_name": str, "separate_asset_vnd": int|null, "joint_asset_vnd": int|null, '
        '"personal_debt_vnd": int, "funeral_cost_vnd": int, "has_will": bool|null, '
        '"will_beneficiaries": [str], "heirs": [{"name": str, "relation": "SPOUSE|CHILD|PARENT|OUTSIDER", '
        '"status": "ALIVE|PREDECEASED|REFUSED|DISINHERITED", "is_minor": bool, "is_incapacitated": bool, "children_names": [str]}], '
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

    if parsed.separate_asset_vnd is None and parsed.joint_asset_vnd is None:
        return {"state": None, "parsed_slots": parsed.model_dump(), "missing_facts": parsed.missing_facts or ["Giá trị di sản"]}

    if not parsed.heirs:
        return {
            "state": None,
            "parsed_slots": parsed.model_dump(),
            "missing_facts": parsed.missing_facts or [
                "Tình trạng những người thừa kế thuộc hàng thừa kế thứ nhất và nhóm hưởng kỷ phần bắt buộc theo Điều 644 BLDS 2015 (vợ/chồng, cha mẹ, con chưa thành niên hoặc không có khả năng lao động)"
            ],
        }

    heirs: List[HeirNode] = []
    for h in parsed.heirs:
        heirs.append(
            HeirNode(
                name=h.name,
                relation=_map_relation(h.relation),
                status=_map_status(h.status),
                is_minor=h.is_minor,
                is_incapacitated=h.is_incapacitated,
                children=[
                    HeirNode(name=cn, relation=HeirRelation.GRANDCHILD, status=HeirStatus.ALIVE)
                    for cn in h.children_names
                ],
            )
        )
    will_alloc = {}
    if parsed.has_will and parsed.will_beneficiaries:
        share = 1.0 / len(parsed.will_beneficiaries)
        will_alloc = {b: share for b in parsed.will_beneficiaries}

    state = InheritanceCaseState(
        decedent_name=parsed.decedent_name,
        separate_asset_vnd=parsed.separate_asset_vnd or 0,
        joint_asset_vnd=parsed.joint_asset_vnd or 0,
        personal_debt_vnd=parsed.personal_debt_vnd,
        funeral_cost_vnd=parsed.funeral_cost_vnd,
        has_effective_will=bool(parsed.has_will),
        will_allocations=will_alloc,
        heirs=heirs,
    )
    return {"state": state, "parsed_slots": parsed.model_dump(), "missing_facts": parsed.missing_facts}


def extract_criminal_age_slots_via_llm(query: str, llm_client: Any) -> Optional[Dict[str, Any]]:
    """Call LLM at temp=0.0 to extract strict CriminalAgeInput JSON without inventing missing facts."""
    if llm_client is None:
        return None
    system_prompt = (
        "Bạn là bộ trích xuất dữ kiện tuổi chịu trách nhiệm hình sự (JSON). "
        "QUY TẮC BẮT BUỘC: Chỉ trích xuất dữ kiện có rõ trong đề; trường nào đề KHÔNG nêu phải để null. "
        "Trả về DUY NHẤT 1 JSON object theo mẫu:\n"
        '{"subject_name": str, "age_years": float|null, "article_number": int|null, '
        '"clause_number": int|null, "max_penalty_years": float|null, "is_life_or_death": bool, "missing_facts": [str]}'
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

    if parsed.age_years >= 14.0 and parsed.age_years < 16.0 and parsed.max_penalty_years is None and not parsed.is_life_or_death and parsed.clause_number is None:
        return {
            "input": None,
            "parsed_slots": parsed.model_dump(),
            "missing_facts": parsed.missing_facts or ["Khoản áp dụng hoặc mức cao nhất của khung hình phạt để phân loại tội phạm theo Điều 9 BLHS 2015"],
        }

    model_input = CriminalAgeInput(
        subject_name=parsed.subject_name,
        age_years=parsed.age_years,
        article_number=parsed.article_number,
        clause_number=parsed.clause_number,
        max_penalty_years=parsed.max_penalty_years,
        is_life_or_death=parsed.is_life_or_death,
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
