"""Unit tests for Mốc 2: Hybrid Slot Extractor & Conditional Guidance."""
from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("VIETLAW_V3_ENABLED", "0")
os.environ.setdefault("VIETLAW_LOAD_NEURAL_MODELS", "0")

from VietLawAssist_Cloud_V2.backend.hybrid_slot_extractor import (
    build_conditional_guidance,
    extract_criminal_age_slots_via_llm,
    extract_inheritance_slots_via_llm,
)
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import run_hybrid_symbolic_analysis
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "VietLawAssist_Cloud_V2" / "runtime_data" / "vietlaw_v2.db"


class _FakeLLMClient:
    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def chat_sync(self, messages, *, temperature: float = 0.0, max_tokens: int = 500) -> str:
        return json.dumps(self._payload, ensure_ascii=False)


def test_conditional_guidance_for_incomplete_inheritance_probe07():
    q = "Ông Hòa có tài sản riêng 2,4 tỷ đồng, trước khi mất ông lập di chúc hợp pháp để lại toàn bộ cho người bạn thân là ông Tâm. Hãy chia di sản thừa kế của ông Hòa."
    res = run_hybrid_symbolic_analysis(
        ArchetypeMode.CIVIL_INHERIT,
        q,
        db_path=DB_PATH,
        llm_client=None,
        allow_llm_extractor=False,
    )
    assert res["status"] == "CONDITIONAL"
    guidance = res["conditional_guidance"]
    assert len(guidance["branches"]) == 2
    assert "644" in guidance["branches"][0]
    assert "644" in guidance["branches"][1]
    assert res["missing_fields"]


def test_conditional_guidance_for_incomplete_criminal_age():
    q = "Minh (15 tuổi) thực hiện hành vi trộm cắp tài sản theo Điều 173 BLHS 2015 nhưng đề chưa nêu khoản áp dụng. Hỏi Minh có phải chịu TNHS không?"
    guidance = build_conditional_guidance("CRIMINAL_AGE", q)
    assert guidance["status"] == "CONDITIONAL"
    assert len(guidance["branches"]) == 2
    assert "14 đến dưới 16" in guidance["branches"][0]


def test_llm_slot_extractor_refuses_to_invent_missing_heirs():
    fake_incomplete = _FakeLLMClient({
        "decedent_name": "Ông Hòa",
        "separate_asset_vnd": 2400000000,
        "joint_asset_vnd": None,
        "personal_debt_vnd": 0,
        "funeral_cost_vnd": 0,
        "has_will": True,
        "will_beneficiaries": ["Ông Tâm"],
        "heirs": [],
        "missing_facts": ["Không rõ còn người thuộc Điều 644 BLDS 2015 hay không"],
    })
    out = extract_inheritance_slots_via_llm("Ông Hòa để lại 2,4 tỷ cho ông Tâm", fake_incomplete)
    assert out is not None
    assert out["state"] is None
    assert out["missing_facts"]

    fake_age = _FakeLLMClient({
        "subject_name": "Minh",
        "age_years": 15.0,
        "article_number": 173,
        "clause_number": None,
        "max_penalty_years": None,
        "is_life_or_death": False,
        "missing_facts": [],
    })
    out_age = extract_criminal_age_slots_via_llm("Minh 15 tuổi trộm cắp", fake_age)
    assert out_age is not None
    assert out_age["input"] is None
    assert out_age["missing_facts"]
