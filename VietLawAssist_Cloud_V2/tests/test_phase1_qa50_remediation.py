"""Phase 1 QA-50 Remediation Regression Tests."""
from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("VIETLAW_V3_ENABLED", "0")
os.environ.setdefault("VIETLAW_LOAD_NEURAL_MODELS", "0")

from VietLawAssist_Cloud_V2.backend.guided_repair import inspect_answer_defects, sanitize_unverified_citations
from VietLawAssist_Cloud_V2.backend.hybrid_slot_extractor import (
    extract_criminal_age_slots_via_llm,
    extract_inheritance_slots_via_llm,
)
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import run_hybrid_symbolic_analysis
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.deploy import modal_v32_prod
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainGate, AbstainReason
from VietLawAssist_Cloud_V2.rag.dense_index import DenseIndex
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "VietLawAssist_Cloud_V2" / "runtime_data" / "vietlaw_v2.db"
INDEX_DIR = ROOT / "VietLawAssist_Cloud_V2" / "runtime_data" / "indices"


class _FakeSyncLLMClient:
    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def chat_sync(self, messages, *, temperature: float = 0.0, max_tokens: int = 500) -> str:
        return json.dumps(self._payload, ensure_ascii=False)


def test_12_core_articles_and_dense_index_sha_match() -> None:
    store = CorpusStore(DB_PATH)
    expected_ids = [
        "BLDS2015_D119",
        "BLDS2015_D230",
        "BLDS2015_D466",
        "BLDS2015_D594",
        "BLHS2015_D75",
        "BLHS2015_D76",
        "BLHS2015_D200",
        "BLLD2019_D14",
        "BLLD2019_D18",
        "BLLD2019_D124",
        "BLLD2019_D145",
        "BLLD2019_D162",
    ]
    for doc_id in expected_ids:
        doc = store.get_doc_by_id(doc_id, doc_type="article")
        assert doc is not None, f"Missing article {doc_id}"
        assert doc.is_active is True

    dense_idx = DenseIndex.load(INDEX_DIR, store.corpus_sha256)
    assert dense_idx.doc_count == 990
    assert dense_idx.embedding_dim == 1024


def test_hybrid_slot_extractor_real_schemas_and_solver() -> None:
    fake_inh = _FakeSyncLLMClient({
        "deceased_name": "Ông A",
        "spouse_name": "Bà B",
        "tai_san_chung_vnd": 2_000_000_000,
        "tai_san_rieng_vnd": 200_000_000,
        "no_chung_vo_chong_vnd": 0,
        "no_rieng_vnd": 0,
        "chi_phi_mai_tang_vnd": 0,
        "has_valid_will": False,
        "heirs": [
            {"name": "Bà B", "relation": "SPOUSE", "status": "ALIVE"},
            {"name": "Con C", "relation": "CHILD", "status": "ALIVE"},
        ],
    })
    res_inh = run_hybrid_symbolic_analysis(
        ArchetypeMode.CIVIL_INHERIT,
        "Ông A và bà B có tài sản chung với nhau là 2 tỷ, ông A có tài sản riêng 200 triệu.",
        db_path=DB_PATH,
        llm_client=fake_inh,
        allow_llm_extractor=True,
    )
    assert res_inh["status"] == "VERIFIED"
    v2_inh = res_inh["v2_result"]
    assert v2_inh["conservation_verified"] is True
    assert v2_inh["net_estate_vnd"] == 1_200_000_000
    assert v2_inh["verdict"]
    assert len(v2_inh["structured_table"]) == 2

    fake_age = _FakeSyncLLMClient({
        "subject_name": "Tùng",
        "age_years": 15.0,
        "offense_name": "Tội cố ý gây thương tích",
        "offense_article_blhs": 134,
        "offense_clause_blhs": 1,
        "max_penalty_years": 3,
        "is_life_or_death": False,
    })
    res_age = run_hybrid_symbolic_analysis(
        ArchetypeMode.CRIMINAL_AGE,
        "Tùng 15 tuổi phạm tội theo khoản 1 Điều 134 BLHS 2015.",
        db_path=DB_PATH,
        llm_client=fake_age,
        allow_llm_extractor=True,
    )
    assert res_age["status"] == "VERIFIED"
    assert res_age["v2_result"]["liable_for_criminal_responsibility"] is False
    assert "KHÔNG phải chịu" in res_age["v2_result"]["verdict"]


def test_guided_repair_catches_criminal_age_and_civil_inherit_mismatches() -> None:
    store = CorpusStore(DB_PATH)
    res_q23 = inspect_answer_defects(
        "Theo Điều 12 BLHS 2015, Tùng phải chịu trách nhiệm hình sự về hành vi trên vì đã đủ tuổi theo quy định pháp luật hiện hành.",
        mode="CRIMINAL_AGE",
        store=store,
        symbolic_anchor={"liable_for_criminal_responsibility": False},
    )
    assert any("KHÔNG phải chịu TNHS" in d for d in res_q23["barem_issues"])

    res_inh = inspect_answer_defects(
        "Theo Điều 651 BLDS 2015, di sản thừa kế của ông A được chia đều cho các đồng thừa kế, mỗi người nhận được 100.000.000 đồng.",
        mode="CIVIL_INHERIT",
        store=store,
        symbolic_anchor={
            "conservation_verified": True,
            "structured_table": [{"heir_name": "Bà B", "amount_vnd": 600_000_000}],
        },
    )
    assert any("600.000.000" in d for d in res_inh["barem_issues"])

    cleaned, removed = sanitize_unverified_citations(
        "Theo Điều 999 BLDS 2015, hành vi này vi phạm pháp luật.",
        store,
    )
    assert "Điều 999" not in cleaned
    assert removed


def test_abstain_gate_quoted_qppl_unspecified_law_and_pipeline_noise_suppression() -> None:
    store = CorpusStore(DB_PATH)
    pipeline = RAGPipelineV2(store)
    gate = AbstainGate()

    q44 = (
        'Phân tích cơ cấu của quy phạm pháp luật sau: '
        '"Khoản 1 Điều 19: Người thành niên là người từ đủ mười tám tuổi trở lên."'
    )
    parsed = parse_legal_query(q44, mode=ArchetypeMode.QPPL_STRUCTURE)
    tb = store.get_doc_by_id("TB_CH03_3.1.1_3.1.2", doc_type="textbook")
    assert tb is not None
    decision = gate.evaluate(parsed, [tb], ["Khoản 1 Điều 19 (chưa xác định duy nhất văn bản)"])
    assert decision.should_abstain is False
    assert decision.reason == AbstainReason.PASS_QUOTED_TEXT

    bundle_230 = pipeline.retrieve("Anh A nhặt được chiếc ví do người khác đánh rơi bỏ quên thì phải làm gì?")
    ids_230 = {d.doc_id for d in bundle_230.evidence}
    assert "BLDS2015_D230" in ids_230
    assert "BLHS2015_D142" not in ids_230
    assert "BLHS2015_D353" not in ids_230

    bundle_ld = pipeline.retrieve("Hợp đồng lao động dưới 01 tháng có được giao kết bằng lời nói không?")
    ids_ld = {d.doc_id for d in bundle_ld.evidence}
    assert "BLLD2019_D14" in ids_ld


def test_modal_worker_llm_client_chat_sync_is_synchronous() -> None:
    import inspect

    assert not inspect.iscoroutinefunction(modal_v32_prod.ModalWorkerLLMClient.chat_sync)


def test_hybrid_slot_extractor_coerces_explicit_json_nulls() -> None:
    fake_null_inh = _FakeSyncLLMClient({
        "deceased_name": "Ông A",
        "spouse_name": "Bà B",
        "tai_san_chung_vnd": 1_200_000_000,
        "tai_san_rieng_vnd": 300_000_000,
        "no_chung_vo_chong_vnd": None,
        "no_rieng_vnd": None,
        "chi_phi_mai_tang_vnd": None,
        "has_valid_will": None,
        "will_is_invalid": None,
        "will_beneficiaries": None,
        "missing_facts": None,
        "heirs": [
            {"name": "Bà B", "relation": "SPOUSE", "status": None, "is_minor": None, "is_incapable_of_work": None, "children_names": None},
            {"name": "Con C", "relation": "CHILD", "status": "ALIVE", "is_minor": False, "is_incapable_of_work": False, "children_names": []},
        ],
    })
    out_inh = extract_inheritance_slots_via_llm("Ông A...", fake_null_inh)
    assert out_inh is not None and out_inh["state"] is not None
    assert out_inh["state"].no_rieng_vnd == 0

    fake_null_age = _FakeSyncLLMClient({
        "subject_name": None,
        "age_years": 15.0,
        "offense_article_blhs": 173,
        "offense_clause_blhs": 1,
        "max_penalty_years": 3,
        "is_life_or_death": None,
        "missing_facts": None,
    })
    out_age = extract_criminal_age_slots_via_llm("B 15 tuổi...", fake_null_age)
    assert out_age is not None and out_age["input"] is not None
    assert out_age["input"].subject_name == "Chủ thể"


def test_hybrid_slot_extractor_prevents_duplicate_debt_double_counting() -> None:
    fake_dup = _FakeSyncLLMClient({
        "deceased_name": "Ông A",
        "spouse_name": "Bà B",
        "tai_san_chung_vnd": 1_200_000_000,
        "tai_san_rieng_vnd": 300_000_000,
        "no_chung_vo_chong_vnd": 90_000_000,
        "no_rieng_vnd": 90_000_000,
        "chi_phi_mai_tang_vnd": 0,
        "has_valid_will": False,
        "heirs": [
            {"name": "Bà B", "relation": "SPOUSE", "status": "ALIVE"},
            {"name": "C", "relation": "CHILD", "status": "ALIVE"},
            {"name": "D", "relation": "CHILD", "status": "ALIVE"},
        ],
    })
    res = run_hybrid_symbolic_analysis(
        ArchetypeMode.CIVIL_INHERIT,
        "Ông A chết không để lại di chúc. Tài sản chung với vợ B là 1,2 tỷ đồng, mỗi người một nửa. "
        "A còn 300 triệu đồng tài sản riêng và nợ riêng 90 triệu đồng. Cha mẹ A đã mất, A có hai con C và D.",
        db_path=DB_PATH,
        llm_client=fake_dup,
        allow_llm_extractor=True,
    )
    assert res["status"] == "VERIFIED"
    assert res["v2_result"]["net_estate_vnd"] == 810_000_000
    assert all(a["amount_vnd"] == 270_000_000 for a in res["v2_result"]["structured_table"])
