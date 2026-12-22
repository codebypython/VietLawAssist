"""Regressions for the Cloud V2 legal facts, rendering and citation boundary."""

import json
from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    audit_citations_against_corpus,
    resolve_symbolic_reply,
    run_criminal_age_verification,
    run_inheritance_verification,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode, CriminalAgeInput, InheritanceCaseState
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import solve_criminal_age
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import solve_inheritance


@pytest.fixture(scope="module")
def canonical_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("legal_reliability") / "corpus.db"
    build_vietlaw_db(path)
    return path


@pytest.fixture(scope="module")
def slot_cases() -> dict:
    root = Path(__file__).resolve().parents[2]
    data = json.loads((root / "VietLawAssist_Cloud_V2/eval/slot_json_benchmark_33.json").read_text(encoding="utf-8"))
    return {row["id"]: row for row in data["cases"]}


def test_no_heirs_explicit_means_escheat_and_conservation(slot_cases: dict) -> None:
    query = slot_cases["W4_INH_09"]["query"]
    reply = resolve_symbolic_reply(ArchetypeMode.CIVIL_INHERIT, query)
    assert reply is not None and reply.source == "symbolic" and reply.anchor
    assert reply.anchor["structured_table"] == []
    assert reply.anchor["state_escheat_622_vnd"] == 500_000_000
    assert "Điều 622" in reply.answer
    assert reply.answer.index("Bước 3") < reply.answer.index("Bước 4") < reply.answer.index("Bước 5")
    assert run_inheritance_verification(query=query)["estate_conservation"]["delta_vnd"] == 0


def test_people_keep_their_specific_testamentary_allocations(slot_cases: dict) -> None:
    reply = resolve_symbolic_reply(ArchetypeMode.CIVIL_INHERIT, slot_cases["W4_INH_10"]["query"])
    assert reply is not None and reply.anchor
    allocations = {row["heir_name"]: row["amount_vnd"] for row in reply.anchor["structured_table"]}
    assert allocations == {"Lan": 400_000_000, "Hùng": 300_000_000, "Minh": 500_000_000}


@pytest.mark.parametrize("query", [
    "Chia di sản riêng 500 triệu đồng của ông A. Ông A không để lại di chúc.",
    "Ông A có tài sản riêng 500 triệu đồng, vợ là bà B, có di chúc hợp pháp. Hãy chia di sản.",
])
def test_missing_inheritance_facts_never_generate_allocation(query: str) -> None:
    reply = resolve_symbolic_reply(ArchetypeMode.CIVIL_INHERIT, query)
    assert reply is not None and reply.source == "clarification" and reply.anchor is None
    assert reply.missing_fields


def test_ambiguous_quang_is_not_given_a_family_role(slot_cases: dict) -> None:
    reply = resolve_symbolic_reply(ArchetypeMode.CIVIL_INHERIT, slot_cases["W4_INH_02"]["query"])
    assert reply is not None and reply.source == "clarification" and reply.anchor is None


@pytest.mark.parametrize(("case_id", "liable", "article_417"), [
    ("W4_CRM_01", True, False),
    ("W4_CRM_02", False, False),
    ("V3_CRM_06", True, True),
    ("HOLD_V2_AGE_001", False, False),
])
def test_age_route_uses_the_right_age_and_penalty(
    slot_cases: dict, canonical_db: Path, case_id: str, liable: bool, article_417: bool,
) -> None:
    case = slot_cases[case_id]
    reply = resolve_symbolic_reply(ArchetypeMode.CRIMINAL_AGE, case["query"], db_path=canonical_db)
    assert reply is not None and reply.source == "symbolic" and reply.anchor
    assert reply.anchor["liable_for_criminal_responsibility"] is liable
    assert reply.anchor["art_417_applied"] is article_417


def test_structured_age_and_metadata_match(slot_cases: dict, canonical_db: Path) -> None:
    case = slot_cases["V3_CRM_06"]
    inp = CriminalAgeInput.model_validate(case["reference_slots"])
    result = run_criminal_age_verification(structured_input=inp, db_path=canonical_db)
    assert result["art_417_applied"] is result["v2_result"]["art_417_applied"] is True
    assert "2010-06-30" in result["v2_result"]["art_417_rule"]
    with pytest.raises(ValueError, match="ngày thực hiện hành vi"):
        solve_criminal_age(inp.model_copy(update={"offense_date": None}), db_path=canonical_db)


@pytest.mark.parametrize("query", [
    "Nam thực hiện hành vi giết người theo Điều 123 BLHS 2015.",
    "Nam (15 tuổi) thực hiện hành vi cướp giật tài sản theo Điều 171 BLHS 2015.",
    "Nam (15 tuổi) thực hiện hành vi cướp giật tài sản theo Khoản 9 Điều 171 BLHS 2015.",
])
def test_missing_criminal_facts_never_generate_verdict(query: str, canonical_db: Path) -> None:
    reply = resolve_symbolic_reply(ArchetypeMode.CRIMINAL_AGE, query, db_path=canonical_db)
    assert reply is not None and reply.source == "clarification" and reply.anchor is None


def test_duplicate_heir_ids_are_invalid(slot_cases: dict) -> None:
    state = InheritanceCaseState.model_validate(slot_cases["W4_INH_01"]["reference_slots"])
    state.heirs[1].id = state.heirs[0].id
    with pytest.raises(ValueError, match="duy nhất"):
        solve_inheritance(state)


@pytest.mark.parametrize(("query", "mode"), [
    ("Nhận định đúng/sai: Mọi hành vi vi phạm pháp luật đều trái pháp luật.", ArchetypeMode.TRUE_FALSE),
    ("Phân tích cơ cấu quan hệ pháp luật hôn nhân trong ví dụ.", ArchetypeMode.QHPL_STRUCTURE),
    ("Phân tích cấu trúc quy phạm pháp luật tại Điều 644 BLDS 2015.", ArchetypeMode.QPPL_STRUCTURE),
    ("K sinh quý 2 năm 2010, phạm tội giết người ngày 15/7/2025.", ArchetypeMode.CRIMINAL_AGE),
    ("Điều 12 Luật Đất đai 2024 quy định gì?", ArchetypeMode.FREE_CHAT),
    ("Điều 644 BLDS 2015 quy định gì?", ArchetypeMode.FREE_CHAT),
])
def test_router_respects_task_intent(query: str, mode: ArchetypeMode) -> None:
    assert detect_archetype_mode(query) == mode


@pytest.mark.parametrize(
    ("query", "mode"),
    [
        ("Hãy phân tích chủ thể, khách thể và nội dung của quan hệ pháp luật giữa hai bên thuê nhà.",
         ArchetypeMode.QHPL_STRUCTURE),
        ("Xác định quan hệ pháp luật phát sinh và sự kiện pháp lý làm phát sinh quan hệ đó.",
         ArchetypeMode.QHPL_STRUCTURE),
        ("Phân biệt sự biến pháp lý với hành vi pháp lý trong quan hệ pháp luật bảo hiểm.",
         ArchetypeMode.QHPL_STRUCTURE),
        ("Phân tích liệu có đủ dấu hiệu của vi phạm pháp luật trong tình huống trên.",
         ArchetypeMode.VPPL_ELEMENTS),
        ("Hãy phân tích mặt khách quan của vi phạm pháp luật trong bài tập này.",
         ArchetypeMode.VPPL_ELEMENTS),
        ("Nêu khái niệm vi phạm pháp luật trong giáo trình.", ArchetypeMode.GENERAL_THEORY),
        ("So sánh các loại lỗi trong mặt chủ quan của vi phạm pháp luật.", ArchetypeMode.GENERAL_THEORY),
        ("Nhận định sau đúng hay sai: chủ thể và khách thể của quan hệ pháp luật là một.",
         ArchetypeMode.TRUE_FALSE),
    ],
)
def test_router_recognizes_barem_terms_across_sentence_structure(query, mode):
    assert detect_archetype_mode(query) == mode
    if mode == ArchetypeMode.TRUE_FALSE:
        assert resolve_symbolic_reply(mode, query) is None


def test_citation_audit_explains_missing_and_omitted_sources(canonical_db: Path) -> None:
    with CorpusStore(canonical_db) as store:
        audit = audit_citations_against_corpus(
            "Điều 651 BLDS 2015. Khoản 99 Điều 644 BLDS 2015.",
            store,
            allowed_doc_ids={"BLDS2015_D644"},
        )["guardrail"]
    assert audit["verified_count"] == 0
    assert {item["article_number"]: item["reason"] for item in audit["citations"]} == {
        651: "OUTSIDE_CONTEXT",
        644: "MISSING_IN_CORPUS",
    }


@pytest.mark.parametrize("reference", [
    "Điều 173 BLHS 2015",
    "Khoản 2 Điều 173 BLHS 2015",
    "Khoản 1 Điều 173 và khoản 1 Điều 174 BLHS 2015",
    "Khoản 1 Điều 644 BLDS 2015",
    "Khoản 1 Điều 175 BLHS 2015",
    "Khoản 1 Điều 173 BLHS 2015 và phân tích hình phạt bổ sung",
])
def test_qppl_schema_does_not_guess_outside_supported_clause(canonical_db, reference):
    mode = ArchetypeMode.QPPL_STRUCTURE
    query = f"Xác định giả định, quy định và chế tài của {reference}."
    with CorpusStore(canonical_db) as store:
        evidence = RAGPipelineV2(store).retrieve(query, mode=mode).evidence
        assert resolve_symbolic_reply(mode, query, evidence=evidence) is None


def test_citation_checks_scope_clause_and_known_contradiction(canonical_db: Path) -> None:
    def check(text: str, allowed_doc_ids: set[str] | None = None) -> dict:
        with CorpusStore(canonical_db) as store:
            return audit_citations_against_corpus(text, store, allowed_doc_ids=allowed_doc_ids)["guardrail"]

    assert check("Không dẫn nguồn.")["precision"] is None
    assert check("Điều 644 BLDS 2015.", {"BLDS2015_D651"})["status"] == "UNSUPPORTED_REFERENCE"
    assert check("Khoản 99 Điều 644 BLDS 2015.")["status"] == "UNSUPPORTED_REFERENCE"
    assert check("Khoản 1 Điều 644 BLDS 2015.")["citations"][0]["article_id"] == "BLDS2015_D644"
    assert check("Khoản 1 Điều 644.")["status"] == "UNSUPPORTED_REFERENCE"
    assert check("Khoản 1 Điều 644.", {"BLDS2015_D644"})["status"] == "REFERENCE_EXISTS"
    wrong = "Điều 644 BLDS 2015: vợ bị mất toàn bộ quyền thừa kế nếu di chúc không cho hưởng."
    assert check(wrong)["claim_entailment"] == "CONTRADICTED"
    assert check(f'Nhận định cần kiểm tra: "{wrong[:-1]}".')["claim_entailment"] == "NOT_CHECKED"
