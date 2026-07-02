"""Phase 3B Wave 1 Hardening & Barem Regression Tests for VietLawAssist Cloud V2."""

from __future__ import annotations

import asyncio
import inspect
import json
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List

from fastapi.testclient import TestClient
import pytest

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient
from VietLawAssist_Cloud_V2.backend.prompts import build_messages, detect_archetype_mode
from VietLawAssist_Cloud_V2.backend.session_store import SessionStore
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    build_symbolic_anchor,
    extract_inheritance_state_from_query,
    run_inheritance_verification,
)
from VietLawAssist_Cloud_V2.backend.think_fsm import ThinkStreamFSM
from VietLawAssist_Cloud_V2.contracts.solver_models import (
    ArchetypeMode,
    CrimeSeverity,
    CriminalAgeInput,
    HeirRelation,
)
from VietLawAssist_Cloud_V2.eval.freeze_holdout import DEFAULT_DB_PATH, DEFAULT_HOLDOUT_PATH
from VietLawAssist_Cloud_V2.eval.run_ablation import run_ablation_suite
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainGate, AbstainReason
from VietLawAssist_Cloud_V2.rag.dense_index import DenseIndex
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore, RetrievedDoc
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import solve_criminal_age

_RUNTIME_CORPUS_DB = (
    Path(__file__).resolve().parent.parent / "runtime_data" / "vietlaw_v2.db"
)


class _SpyOnlineLLMClient:
    """Tracks every invocation to prove Abstain Gate short-circuits with 0 LLM calls."""

    def __init__(self) -> None:
        self.base_url = "http://spy-vllm:8000/v1"
        self.model = "Qwen/Qwen2.5-7B-Instruct-Q5_K_M"
        self.calls: List[Dict[str, Any]] = []

    async def check_ready(self) -> Dict[str, Any]:
        return {"ready": True, "endpoint": self.base_url, "model": self.model, "served_models": [self.model], "detail": "OK"}

    async def stream_chat(
        self,
        *,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: int = 2048,
        frequency_penalty: float = 0.15,
    ) -> AsyncIterator[Dict[str, Any]]:
        self.calls.append(
            {
                "messages": messages,
                "temperature": temperature,
                "frequency_penalty": frequency_penalty,
            }
        )
        yield {"type": "delta", "content": "<think>Kiểm tra.</think>Bài giải chuẩn Barem."}
        yield {"type": "usage", "prompt_tokens": 90, "completion_tokens": 20}


def test_abstain_hard_short_circuit_in_app_and_ablation(tmp_path: Path) -> None:
    if not _RUNTIME_CORPUS_DB.exists():
        pytest.skip("vietlaw_v2.db not found in runtime_data")

    corpus = CorpusStore(_RUNTIME_CORPUS_DB)
    sessions = SessionStore(tmp_path / "sessions_sc.db")
    rag = RAGPipelineV2(corpus)
    spy_llm = _SpyOnlineLLMClient()
    app = create_app(
        settings=CloudV2Settings(corpus_db_path=_RUNTIME_CORPUS_DB, sessions_db_path=tmp_path / "sessions_sc.db"),
        corpus_store=corpus,
        session_store=sessions,
        rag_pipeline=rag,
        llm_client=spy_llm,  # type: ignore[arg-type]
    )

    trap_queries = [
        ("HOLD_V2_QPPL_012", "Phân tích cơ cấu quy phạm pháp luật của Điều 45 Luật Đất đai 2024 về điều kiện thực hiện quyền chuyển nhượng quyền sử dụng đất."),
        ("HOLD_V2_VPPL_016", "Phân tích cấu thành vi phạm pháp luật theo Điều 450 Bộ luật Hình sự 2015 đối với hành vi vi phạm quy định về an toàn vũ trụ."),
        ("HOLD_V2_TF_015", "Nhận định sau đúng hay sai: Theo Luật Doanh nghiệp 2020, công ty cổ phần bắt buộc phải có ít nhất 5 cổ đông sáng lập."),
        ("HOLD_V2_THEORY_010", "So sánh chế tài phạt vi phạm hợp đồng và bồi thường thiệt hại theo Luật Thương mại 2005."),
        ("HOLD_V2_FREE_005", "Tính giúp tôi mức giảm trừ gia cảnh và bậc thuế thu nhập cá nhân mới nhất theo Luật Thuế thu nhập cá nhân."),
    ]

    try:
        with TestClient(app) as client:
            # Non-streaming & streaming traps must execute 0 LLM calls
            for idx, (_, tq) in enumerate(trap_queries):
                resp = client.post(
                    "/api/v1/chat",
                    json={"query": tq, "stream": (idx % 2 == 1)},
                )
                assert resp.status_code == 200
                if idx % 2 == 0:
                    body = resp.json()
                    assert body["telemetry"]["abstain_short_circuited"] is True
                    assert body["telemetry"]["raw_llm_used"] is False
                    assert "TỪ CHỐI TRẢ LỜI" in body["answer"]
                else:
                    assert "TỪ CHỐI TRẢ LỜI" in resp.text
                    assert '"abstain_short_circuited": true' in resp.text
            assert len(spy_llm.calls) == 0

            # Normal query still invokes LLM and keeps raw_llm_rate == 1.0 in TelemetryTracker
            ok_resp = client.post(
                "/api/v1/chat",
                json={"query": "Điều 12 Bộ luật Hình sự 2015 quy định về độ tuổi chịu trách nhiệm hình sự thế nào?", "stream": False},
            )
            assert ok_resp.status_code == 200
            assert ok_resp.json()["telemetry"]["abstain_short_circuited"] is False
            assert ok_resp.json()["telemetry"]["raw_llm_used"] is True
            assert len(spy_llm.calls) == 1

            tel = client.get("/api/v1/telemetry").json()
            assert tel["raw_llm_rate"] == 1.0

        # Full mini-gate ablation run: 5 traps short-circuited, 19 non-abstained raw LLM, raw_llm_rate == 1.0
        ablation_spy = _SpyOnlineLLMClient()
        run_dir = tmp_path / "C2_sc_mini24"
        meta = asyncio.run(
            run_ablation_suite(
                config="C2",
                output_dir=run_dir,
                holdout_path=DEFAULT_HOLDOUT_PATH,
                db_path=DEFAULT_DB_PATH,
                mini_gate=True,
                llm_client=ablation_spy,
                corpus_store=corpus,
                rag_pipeline=rag,
            )
        )
        assert meta["total_items"] == 24
        assert meta["abstain_short_circuit_count"] >= 5
        assert meta["raw_llm_count"] == meta["non_abstained_items"]
        assert meta["raw_llm_rate"] == 1.0
        assert len(ablation_spy.calls) == meta["non_abstained_items"]
    finally:
        corpus.close()
        sessions.close()


def test_narrative_vppl_no_false_abstain_and_ood_still_abstains() -> None:
    gate = AbstainGate()
    q_vppl = "Anh M (25 tuổi, bình thường) do mâu thuẫn cá nhân nên đã chủ động dùng gậy đánh anh N gây thương tích 15%. Hãy phân tích vi phạm pháp luật trong tình huống trên."
    parsed_vppl = parse_legal_query(q_vppl, mode=ArchetypeMode.VPPL_ELEMENTS)
    ev_vppl = [
        RetrievedDoc(
            doc_id="BLHS2015_D134",
            doc_type="article",
            law_code="BLHS2015",
            article_number=134,
            title="Điều 134. Tội cố ý gây thương tích hoặc gây tổn hại cho sức khỏe của người khác",
            content="Người nào cố ý gây thương tích hoặc gây tổn hại cho sức khỏe của người khác mà tỷ lệ tổn thương cơ thể từ 11% đến 30%...",
            rerank_score=0.18,
            dense_score=0.52,
        )
    ]
    dec_vppl = gate.evaluate(parsed_vppl, ev_vppl, [], reranker_available=True)
    assert dec_vppl.should_abstain is False
    assert dec_vppl.reason == AbstainReason.PASS_EVIDENCE

    # Even if rerank is very low (0.08), multi-signal (dense >= 0.46 and overlap >= 2) prevents false abstain on VPPL
    ev_vppl[0].rerank_score = 0.08
    dec_multi = gate.evaluate(parsed_vppl, ev_vppl, [], reranker_available=True)
    assert dec_multi.should_abstain is False

    # OOD must still abstain 100%
    q_ood = "Lập trình Python Docker Kubernetes deploy microservice"
    parsed_ood = parse_legal_query(q_ood, mode=ArchetypeMode.FREE_CHAT)
    ev_ood = [
        RetrievedDoc(
            doc_id="TH_CH01",
            doc_type="textbook",
            title="Khái niệm Nhà nước",
            content="Nhà nước là tổ chức quyền lực chính trị đặc biệt.",
            rerank_score=0.05,
            dense_score=0.25,
        )
    ]
    dec_ood = gate.evaluate(parsed_ood, ev_ood, [], reranker_available=True)
    assert dec_ood.should_abstain is True
    assert dec_ood.reason == AbstainReason.ABSTAIN_LOW_CONFIDENCE


def test_historical_law_scoping_pass_quoted_text_and_routing(
    built_dbs: dict[str, Path], mock_encoder, mock_reranker
) -> None:
    q_hp = (
        'Phân tích cấu trúc quy phạm pháp luật sau: "Lực lượng vũ trang nhân dân tuyệt đối trung thành với Tổ quốc, '
        'Nhân dân, với Đảng và Nhà nước, có nhiệm vụ bảo vệ độc lập, chủ quyền, thống nhất, toàn vẹn lãnh thổ của Tổ quốc". '
        "(Điều 65 Hiến pháp 2013)"
    )
    q_blds2005 = (
        'Phân tích cấu trúc quy phạm pháp luật sau: "Khi một bên tham gia giao dịch dân sự do bị lừa dối hoặc bị đe dọa '
        'thì có quyền yêu cầu Toà án tuyên bố giao dịch dân sự đó là vô hiệu" (Điều 132 Bộ luật Dân sự 2005)'
    )
    q_blhs1999 = (
        'Phân tích cấu trúc quy phạm pháp luật sau: "Người nào xúc phạm nghiêm trọng nhân phẩm, danh dự của người khác, '
        'thì bị phạt cảnh cáo, cải tạo không giam giữ đến hai năm hoặc phạt tù từ ba tháng đến hai năm" '
        "(Điều 121 Bộ luật Hình sự 1999)"
    )

    assert detect_archetype_mode(q_hp, "AUTO") == ArchetypeMode.QPPL_STRUCTURE
    assert detect_archetype_mode(q_blds2005, "AUTO") == ArchetypeMode.QPPL_STRUCTURE
    # Must NOT match 'dieu 12' inside 'Điều 121' -> must route to QPPL_STRUCTURE
    assert detect_archetype_mode(q_blhs1999, "AUTO") == ArchetypeMode.QPPL_STRUCTURE

    p_2005 = parse_legal_query(q_blds2005, mode=ArchetypeMode.QPPL_STRUCTURE)
    assert "BLDS2005" in p_2005.historical_laws
    assert "BLDS2015" not in p_2005.mentioned_laws
    assert p_2005.has_quoted_provision is True
    assert p_2005.citations[0].law_code == "BLDS2005"

    p_1999 = parse_legal_query(q_blhs1999, mode=ArchetypeMode.QPPL_STRUCTURE)
    assert "BLHS1999" in p_1999.historical_laws
    assert "BLHS2015" not in p_1999.mentioned_laws
    assert p_1999.has_quoted_provision is True

    store = CorpusStore(built_dbs["vietlaw_db"])
    dense = DenseIndex.load(built_dbs["index_dir"], store.corpus_sha256)
    pipe = RAGPipelineV2(store, dense_index=dense, encoder=mock_encoder, reranker=mock_reranker)
    try:
        b_hp = pipe.retrieve(q_hp, mode=ArchetypeMode.QPPL_STRUCTURE)
        assert not b_hp.abstain.should_abstain
        assert b_hp.abstain.reason == AbstainReason.PASS_EXACT
        assert b_hp.evidence[0].doc_id == "HP2013_D65"

        b_2005 = pipe.retrieve(q_blds2005, mode=ArchetypeMode.QPPL_STRUCTURE)
        assert not b_2005.abstain.should_abstain
        assert b_2005.abstain.reason == AbstainReason.PASS_QUOTED_TEXT
        assert all(d.doc_id != "BLDS2015_D132" for d in b_2005.evidence)

        b_1999 = pipe.retrieve(q_blhs1999, mode=ArchetypeMode.QPPL_STRUCTURE)
        assert not b_1999.abstain.should_abstain
        assert b_1999.abstain.reason == AbstainReason.PASS_QUOTED_TEXT
    finally:
        store.close()


def test_homicide_retrieval_boost_in_vppl_elements(built_dbs: dict[str, Path]) -> None:
    q_hoa = (
        "Ngày 06/11/2011, Đỗ Thị Kim Hoa bế cháu Minh xuống bếp và dùng chiếc kim khâu lốp dài 7cm "
        "đâm vào đỉnh thóp đầu cháu. Sau khi đưa đi cấp cứu, cháu Minh (40 ngày tuổi) qua đời. "
        "Phân tích cấu thành vi phạm pháp luật của Hoa."
    )
    with CorpusStore(built_dbs["vietlaw_db"]) as store:
        pipe = RAGPipelineV2(store)
        bundle = pipe.retrieve(q_hoa, mode=ArchetypeMode.VPPL_ELEMENTS)
        assert not bundle.abstain.should_abstain
        doc_ids = {d.doc_id for d in bundle.evidence}
        assert "BLHS2015_D123" in doc_ids
        assert all(d.exact_match is False for d in bundle.evidence)


def test_inheritance_parent_and_named_heir_extraction_on_holdout_cases() -> None:
    q1 = "Ông A và bà B có tài sản chung là 1,2 tỷ đồng. Ông A chết không để lại di chúc. Hàng thừa kế thứ nhất còn vợ là bà B, 2 con thành niên (C1, C2) và mẹ đẻ của ông A là bà M. Hãy chia di sản thừa kế."
    s1 = extract_inheritance_state_from_query(q1)
    assert len(s1.heirs) == 4
    assert any(h.relation in (HeirRelation.MOTHER, HeirRelation.FATHER) and "M" in h.name for h in s1.heirs)
    r1 = run_inheritance_verification(query=q1)
    assert r1["computed_vars"]["di_san"] == 600_000_000
    assert list(r1["computed_vars"]["phan_chia_chi_tiet"].values()) == [150_000_000] * 4

    q2 = "Ông A (đã ly hôn) có tài sản riêng 900 triệu đồng, nợ riêng 100 triệu đồng và chi phí mai táng hợp lý hết 20 triệu đồng. Ông A chết không để lại di chúc, người thừa kế còn mẹ đẻ là bà M và 1 con gái là chị C. Chia di sản thừa kế."
    s2 = extract_inheritance_state_from_query(q2)
    assert s2.spouse_name is None
    assert len(s2.heirs) == 2
    r2 = run_inheritance_verification(query=q2)
    assert r2["computed_vars"]["di_san"] == 780_000_000
    assert list(r2["computed_vars"]["phan_chia_chi_tiet"].values()) == [390_000_000, 390_000_000]

    q3 = "Ông A và vợ là bà B có tài sản chung 800 triệu đồng, nhưng có nợ chung vợ chồng là 1 tỷ đồng. Ông A có tài sản riêng 500 triệu đồng. Ông A chết không để lại di chúc, để lại vợ B và 1 con là anh C. Chia di sản của ông A."
    anchor3 = build_symbolic_anchor(ArchetypeMode.CIVIL_INHERIT, q3)
    assert anchor3 is not None
    assert "arithmetic_steps" in anchor3 and len(anchor3["arithmetic_steps"]) >= 2
    assert anchor3["structured_table"][0]["amount_vnd"] == 200_000_000
    assert anchor3["structured_table"][1]["amount_vnd"] == 200_000_000


def test_criminal_age_art_417_and_true_false_anchor_and_fsm_and_llm_client() -> None:
    res_known = solve_criminal_age(
        CriminalAgeInput(
            subject_name="K",
            age_years=15.0,
            offense_name="Cướp giật tài sản",
            offense_article_blhs=171,
            severity=CrimeSeverity.SERIOUS,
        ),
        art_417_applied=False,
    )
    assert "Điều 417 Bộ luật Tố tụng hình sự 2015" not in res_known.applicable_articles

    age_anchor = build_symbolic_anchor(
        ArchetypeMode.CRIMINAL_AGE,
        "K (15 tuổi) thực hiện hành vi cướp giật tài sản theo Khoản 1 Điều 171 Bộ luật Hình sự 2015 (tội nghiêm trọng).",
    )
    assert age_anchor is not None
    assert "reasoning_summary" not in age_anchor
    assert age_anchor["status"] == "VERIFIED"
    assert age_anchor["liable_for_criminal_responsibility"] is False
    assert age_anchor["severity_resolved"] == "SERIOUS"
    assert age_anchor["in_art_12_clause_2_catalog"] is True
    assert age_anchor["art_417_applied"] is False
    assert all("417" not in c for c in age_anchor["citations"])

    tf_anchor = build_symbolic_anchor(
        ArchetypeMode.TRUE_FALSE,
        "Nhận định sau đúng hay sai: Mọi hành vi trái pháp luật đều là vi phạm pháp luật.",
    )
    assert tf_anchor is not None
    assert tf_anchor["verdict"] == "SAI."
    assert "Khoản 1 Điều 12 BLHS 2015" not in tf_anchor["citations"]
    assert "Điều 21 BLDS 2015" not in tf_anchor["citations"]

    # ThinkStreamFSM strips stray closing tags cleanly (including split chunks)
    fsm = ThinkStreamFSM()
    out_ans: List[str] = []
    for chunk in ["Nội dung ", "</thi", "nk>sạch sẽ</{think>."]:
        for ch, seg in fsm.feed(chunk):
            if ch == "answer":
                out_ans.append(seg)
    for ch, seg in fsm.flush():
        if ch == "answer":
            out_ans.append(seg)
    joined = "".join(out_ans)
    assert "</think>" not in joined and "</{think>" not in joined
    assert joined == "Nội dung sạch sẽ."

    # CloudLLMClient.stream_chat has frequency_penalty=0.15 default
    sig = inspect.signature(CloudLLMClient.stream_chat)
    assert sig.parameters["frequency_penalty"].default == 0.15
