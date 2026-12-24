"""Unit and integration tests for Phase 5A (M5) deterministic symbolic, RAG, and guardrail fixes."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

import pytest

from VietLawAssist_Cloud_V2.backend.guided_repair import inspect_answer_defects
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    audit_citations_against_corpus,
    run_hybrid_symbolic_analysis,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainReason
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2

DB_PATH = Path("VietLawAssist_Cloud_V2/runtime_data/vietlaw_v2.db")


class _MockSlotLLM:
    def __init__(self, payload: Dict[str, Any]) -> None:
        self._payload = payload

    def chat_sync(self, messages: List[Dict[str, str]], **_: Any) -> str:
        return json.dumps(self._payload, ensure_ascii=False)


@pytest.fixture(scope="module")
def store() -> CorpusStore:
    s = CorpusStore(DB_PATH)
    yield s
    s.close()


@pytest.mark.parametrize(
    "case_id,query,slot_json,expected_amounts,extra_substrings",
    [
        (
            "QA50_11",
            "Ông A chết không để lại di chúc. Tài sản chung với vợ B là 1,2 tỷ đồng, mỗi người một nửa. A còn 300 triệu đồng tài sản riêng và nợ riêng 90 triệu đồng. Cha mẹ A đã mất, A có hai con C và D. Hãy chia thừa kế theo BLDS 2015, tách riêng phần của B.",
            {
                "deceased_name": "Ông A",
                "spouse_name": "Bà B",
                "tai_san_chung_vnd": 1_200_000_000,
                "tai_san_rieng_vnd": 300_000_000,
                "no_chung_vo_chong_vnd": 0,
                "no_rieng_vnd": 90_000_000,
                "chi_phi_mai_tang_vnd": 0,
                "has_valid_will": False,
                "heirs": [
                    {"name": "Bà B", "relation": "SPOUSE", "status": "ALIVE"},
                    {"name": "C", "relation": "CHILD", "status": "ALIVE"},
                    {"name": "D", "relation": "CHILD", "status": "ALIVE"},
                ],
                "missing_facts": [],
            },
            {"Bà B": 270_000_000, "C": 270_000_000, "D": 270_000_000},
            ["810.000.000", "600.000.000", "870.000.000", "Điều 615", "Điều 658"],
        ),
        (
            "QA50_12",
            "Ông M chết, di sản ròng 900 triệu đồng, di chúc hợp pháp để toàn bộ cho bạn P. M có vợ H, con K 12 tuổi và con L 25 tuổi có khả năng lao động. Cha mẹ M đã mất.",
            {
                "deceased_name": "Ông M",
                "spouse_name": "H",
                "stated_net_estate_vnd": 900_000_000,
                "has_valid_will": True,
                "will_beneficiaries": ["P"],
                "heirs": [
                    {"name": "H", "relation": "SPOUSE", "status": "ALIVE"},
                    {"name": "K", "relation": "CHILD", "status": "ALIVE", "is_minor": True},
                    {"name": "L", "relation": "CHILD", "status": "ALIVE"},
                    {"name": "P", "relation": "OTHER_WILL_BENEFICIARY", "status": "ALIVE", "will_share_fraction": "1"},
                ],
                "missing_facts": [],
            },
            {"H": 200_000_000, "K": 200_000_000, "L": 0, "P": 500_000_000},
            ["Điều 644"],
        ),
        (
            "QA50_13",
            "Bà A góa chồng, cha mẹ đều mất, không có di chúc, để lại 600 triệu đồng sau khi trả nợ. A có hai con B và C. B chết trước A, có hai con là D và E. C còn sống.",
            {
                "deceased_name": "Bà A",
                "stated_net_estate_vnd": 600_000_000,
                "has_valid_will": False,
                "heirs": [
                    {"name": "B", "relation": "CHILD", "status": "PREDECEASED", "children_names": ["D", "E"]},
                    {"name": "C", "relation": "CHILD", "status": "ALIVE"},
                ],
                "missing_facts": [],
            },
            {"C": 300_000_000, "D": 150_000_000, "E": 150_000_000},
            ["Điều 652"],
        ),
        (
            "QA50_14",
            "Ông T chưa kết hôn, không có con, cha mẹ đều còn sống. Ông để lại di sản ròng 1,2 tỷ đồng và di chúc hợp pháp cho em gái toàn bộ.",
            {
                "deceased_name": "Ông T",
                "stated_net_estate_vnd": 1_200_000_000,
                "has_valid_will": True,
                "will_beneficiaries": ["Em gái"],
                "heirs": [
                    {"name": "Cha", "relation": "FATHER", "status": "ALIVE"},
                    {"name": "Mẹ", "relation": "MOTHER", "status": "ALIVE"},
                    {"name": "Em gái", "relation": "SIBLING", "status": "ALIVE", "will_share_fraction": "1"},
                ],
                "missing_facts": [],
            },
            {"Cha": 400_000_000, "Mẹ": 400_000_000, "Em gái": 400_000_000},
            ["không thuộc hàng thừa kế thứ nhất", "Điều 644"],
        ),
        (
            "QA50_15",
            "Bà Lan mất không có di chúc, chồng và cha mẹ đã mất. Bà để lại 480 triệu đồng di sản ròng, một con đẻ và một con nuôi hợp pháp đều còn sống. Em ruột bà cũng đòi chia.",
            {
                "deceased_name": "Bà Lan",
                "stated_net_estate_vnd": 480_000_000,
                "has_valid_will": False,
                "heirs": [
                    {"name": "Con đẻ", "relation": "CHILD", "status": "ALIVE"},
                    {"name": "Con nuôi", "relation": "CHILD", "status": "ALIVE"},
                    {"name": "Em ruột", "relation": "SIBLING", "status": "ALIVE"},
                ],
                "missing_facts": [],
            },
            {"Con đẻ": 240_000_000, "Con nuôi": 240_000_000, "Em ruột": 0},
            ["480.000.000"],
        ),
        (
            "QA50_16",
            "Ông A để lại 900 triệu đồng di sản ròng. Di chúc hợp pháp định đoạt 300 triệu cho bạn X và không nói gì về phần còn lại. Vợ và cha mẹ A đã mất, chỉ có hai con thành niên B và C đều có khả năng lao động.",
            {
                "deceased_name": "Ông A",
                "stated_net_estate_vnd": 900_000_000,
                "has_valid_will": True,
                "will_beneficiaries": ["X"],
                "heirs": [
                    {"name": "B", "relation": "CHILD", "status": "ALIVE"},
                    {"name": "C", "relation": "CHILD", "status": "ALIVE"},
                    {"name": "X", "relation": "OTHER_WILL_BENEFICIARY", "status": "ALIVE", "will_amount_vnd": 300_000_000},
                ],
                "missing_facts": [],
            },
            {"X": 300_000_000, "B": 300_000_000, "C": 300_000_000},
            ["Điều 659", "Điều 660"],
        ),
        (
            "QA50_17",
            "Ông N mất không di chúc, có tài sản riêng 700 triệu đồng, nợ ngân hàng 200 triệu và chi phí mai táng hợp lý 50 triệu đồng chưa thanh toán. Chỉ có vợ và hai con, cha mẹ đã mất.",
            {
                "deceased_name": "Ông N",
                "spouse_name": "Vợ",
                "tai_san_rieng_vnd": 700_000_000,
                "no_rieng_vnd": 200_000_000,
                "chi_phi_mai_tang_vnd": 50_000_000,
                "has_valid_will": False,
                "heirs": [
                    {"name": "Vợ", "relation": "SPOUSE", "status": "ALIVE"},
                    {"name": "Con thứ nhất", "relation": "CHILD", "status": "ALIVE"},
                    {"name": "Con thứ hai", "relation": "CHILD", "status": "ALIVE"},
                ],
                "missing_facts": [],
            },
            {"Vợ": 150_000_000, "Con thứ nhất": 150_000_000, "Con thứ hai": 150_000_000},
            ["450.000.000", "Điều 658"],
        ),
        (
            "QA50_19",
            "Ông A để lại di sản ròng 900 triệu đồng, di chúc hợp pháp cho vợ B 100 triệu và bạn X 800 triệu. Cha mẹ A đã mất, A có hai con đã thành niên có khả năng lao động.",
            {
                "deceased_name": "Ông A",
                "spouse_name": "B",
                "stated_net_estate_vnd": 900_000_000,
                "has_valid_will": True,
                "will_beneficiaries": ["B", "X"],
                "heirs": [
                    {"name": "B", "relation": "SPOUSE", "status": "ALIVE", "will_amount_vnd": 100_000_000},
                    {"name": "Con thứ nhất", "relation": "CHILD", "status": "ALIVE"},
                    {"name": "Con thứ hai", "relation": "CHILD", "status": "ALIVE"},
                    {"name": "X", "relation": "OTHER_WILL_BENEFICIARY", "status": "ALIVE", "will_amount_vnd": 800_000_000},
                ],
                "missing_facts": [],
            },
            {"B": 200_000_000, "X": 700_000_000, "Con thứ nhất": 0, "Con thứ hai": 0},
            ["Điều 644", "100.000.000"],
        ),
        (
            "QA50_20",
            "Bà M có tài sản chung 2 tỷ đồng với chồng N, mỗi người một nửa. Bà mất không để lại di chúc, không có nợ, còn mẹ ruột, chồng và hai người con. Cha bà đã mất. Hãy chia thừa kế và cho biết tổng tài sản N có sau khi chia.",
            {
                "deceased_name": "Bà M",
                "spouse_name": "Chồng N",
                "tai_san_chung_vnd": 2_000_000_000,
                "has_valid_will": False,
                "heirs": [
                    {"name": "Chồng N", "relation": "SPOUSE", "status": "ALIVE"},
                    {"name": "Mẹ ruột", "relation": "MOTHER", "status": "ALIVE"},
                    {"name": "Con thứ nhất", "relation": "CHILD", "status": "ALIVE"},
                    {"name": "Con thứ hai", "relation": "CHILD", "status": "ALIVE"},
                ],
                "missing_facts": [],
            },
            {"Chồng N": 250_000_000, "Mẹ ruột": 250_000_000, "Con thứ nhất": 250_000_000, "Con thứ hai": 250_000_000},
            ["1.000.000.000", "1.250.000.000"],
        ),
    ],
)
def test_qa50_inheritance_deterministic_5step(
    store: CorpusStore,
    case_id: str,
    query: str,
    slot_json: Dict[str, Any],
    expected_amounts: Dict[str, int],
    extra_substrings: List[str],
) -> None:
    res = run_hybrid_symbolic_analysis(
        ArchetypeMode.CIVIL_INHERIT,
        query,
        db_path=DB_PATH,
        llm_client=_MockSlotLLM(slot_json),
        allow_llm_extractor=True,
    )
    assert res["status"] == "VERIFIED", f"{case_id} did not verify"
    v2 = res["v2_result"]
    assert v2["conservation_verified"] is True
    alloc_map = {a["heir_name"]: a["amount_vnd"] for a in v2["allocations"]}
    for name, amt in expected_amounts.items():
        assert alloc_map.get(name) == amt, f"{case_id} mismatch for {name}: {alloc_map}"

    rendered = v2.get("rendered_5step_answer") or ""
    assert rendered, f"{case_id} missing rendered_5step_answer"
    for sub in extra_substrings:
        assert sub in rendered, f"{case_id} missing '{sub}' in rendered answer"

    audit = audit_citations_against_corpus(rendered, store)
    assert audit["guardrail"]["unverified_citations"] == [], f"{case_id} unverified: {audit['guardrail']['unverified_citations']}"


def test_qa50_18_unborn_child_two_case_split(store: CorpusStore) -> None:
    query = (
        "Anh A chết để lại 600 triệu đồng tài sản riêng, không nợ và không di chúc. "
        "Cha mẹ A đều mất trước đó. Vợ A đang mang thai con chung đã thành thai trước khi A mất, "
        "ngoài ra có một con gái 5 tuổi. Chia thừa kế thế nào nếu em bé sinh ra còn sống và nếu thai chết trước khi sinh?"
    )
    slot_json = {
        "deceased_name": "Anh A",
        "spouse_name": "Vợ A",
        "tai_san_rieng_vnd": 600_000_000,
        "has_valid_will": False,
        "has_unborn_child": True,
        "heirs": [
            {"name": "Vợ A", "relation": "SPOUSE", "status": "ALIVE"},
            {"name": "Con gái 5 tuổi", "relation": "CHILD", "status": "ALIVE", "is_minor": True},
        ],
        "missing_facts": [],
    }
    res = run_hybrid_symbolic_analysis(
        ArchetypeMode.CIVIL_INHERIT,
        query,
        db_path=DB_PATH,
        llm_client=_MockSlotLLM(slot_json),
        allow_llm_extractor=True,
    )
    assert res["status"] == "VERIFIED"
    rendered = res["v2_result"]["rendered_5step_answer"]
    assert "Điều 613" in rendered
    assert "khoản 1 Điều 660" in rendered
    assert "200.000.000" in rendered
    assert "300.000.000" in rendered
    audit = audit_citations_against_corpus(rendered, store)
    assert audit["guardrail"]["unverified_citations"] == []


def test_unnumbered_article_clause_trap_passes_while_invalid_clause_abstains(store: CorpusStore) -> None:
    rag = RAGPipelineV2(store)
    q_d19 = (
        "Phân tích các bộ phận của quy phạm pháp luật tại khoản 1 Điều 19 BLDS 2015: "
        "“Năng lực hành vi dân sự của cá nhân là khả năng của cá nhân bằng hành vi của mình xác lập, thực hiện quyền, nghĩa vụ dân sự.”"
    )
    bundle_d19 = rag.retrieve(q_d19, mode=ArchetypeMode.QPPL_STRUCTURE, top_k=6)
    assert bundle_d19.abstain.should_abstain is False
    assert any(d.doc_id == "BLDS2015_D19" for d in bundle_d19.evidence)
    assert "không chia khoản" in bundle_d19.formatted_context

    q_fake_clause = "Phân tích quy phạm tại Khoản 9 Điều 12 BLHS 2015."
    bundle_fake = rag.retrieve(q_fake_clause, mode=ArchetypeMode.QPPL_STRUCTURE, top_k=6)
    assert bundle_fake.abstain.should_abstain is True
    assert bundle_fake.abstain.reason == AbstainReason.ABSTAIN_MISSING_ARTICLE


def test_guided_repair_checks_qhpl_and_zero_citations(store: CorpusStore) -> None:
    d1 = inspect_answer_defects(
        "Quan hệ này có chủ thể là A và B cùng khách thể là chiếc xe đạp trị giá 2 triệu đồng.",
        mode="QHPL_STRUCTURE",
        store=store,
        allowed_doc_ids=["BLDS2015_D430"],
    )
    assert d1["needs_repair"] is True
    assert any("Nội dung" in msg for msg in d1["barem_issues"])
    assert any("chưa viện dẫn điều luật" in msg for msg in d1["barem_issues"])
