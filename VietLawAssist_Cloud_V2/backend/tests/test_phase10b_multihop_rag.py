from __future__ import annotations

from pathlib import Path
import pytest

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.query_parser import split_retrieval_subqueries


def _corpus_db() -> Path:
    db = Path(__file__).resolve().parents[2] / "runtime_data" / "vietlaw_v2.db"
    if not db.exists():
        pytest.skip("vietlaw_v2.db not present")
    return db


def test_phase10b_split_retrieval_subqueries_comparison_and_scenario() -> None:
    cmp_q = "So sánh Thời hiệu khởi kiện vụ án dân sự theo BLDS 2015 với Thời hiệu truy cứu TNHS theo BLHS 2015."
    parts_cmp = split_retrieval_subqueries(cmp_q)
    assert len(parts_cmp) == 2
    assert "dân sự" in parts_cmp[0].lower()
    assert "tnhs" in parts_cmp[1].lower()

    scen_q = (
        "Bị cáo 15 tuổi cố ý gây thương tích bằng tay chân không, tỷ lệ tổn thương cơ thể 15%. "
        "Hỏi trách nhiệm hình sự và trách nhiệm dân sự bồi thường thiệt hại được giải quyết thế nào?"
    )
    parts_scen = split_retrieval_subqueries(scen_q)
    assert len(parts_scen) == 2


def test_phase10b_cross_domain_articles_protected_in_top5() -> None:
    with CorpusStore(_corpus_db()) as store:
        rag = RAGPipelineV2(store)

        # 1) Juvenile injury + civil compensation -> BLDS2015_D586 in top 5
        b1 = rag.retrieve(
            "Người 15 tuổi đánh bạn gây thương tích 15%, không dùng hung khí. "
            "Hỏi có chịu TNHS không và trách nhiệm dân sự bồi thường thiệt hại ra sao?",
            mode=ArchetypeMode.CRIMINAL_AGE,
            top_k=5,
        )
        ids1 = {d.doc_id for d in b1.evidence}
        assert "BLDS2015_D586" in ids1

        # 2) Concealing / non-reporting crime -> BLHS2015_D18, D19, D389, D390 in top 5
        b2 = rag.retrieve(
            "Sau khi gây án, người thân biết chuyện nhưng cho tron và im lang khong bao cong an. "
            "Phân tích tội che giấu tội phạm và không tố giác tội phạm.",
            mode=ArchetypeMode.AUTO,
            top_k=5,
        )
        ids2 = {d.doc_id for d in b2.evidence}
        assert {"BLHS2015_D18", "BLHS2015_D19", "BLHS2015_D389", "BLHS2015_D390"} & ids2

        # 3) Emergency necessity -> BLHS2015_D23 and BLDS2015_D595 in top 5
        b3 = rag.retrieve(
            "Để ngăn đám cháy rừng lan vào khu dân cư, đội cứu hỏa cho ủi sập nhà kho gần đó trong tình thế cấp thiết.",
            mode=ArchetypeMode.AUTO,
            top_k=5,
        )
        ids3 = {d.doc_id for d in b3.evidence}
        assert "BLHS2015_D23" in ids3
        assert "BLDS2015_D595" in ids3

        # 4) Out-of-corpus law still abstains cleanly
        b4 = rag.retrieve(
            "Theo Điều 10 Luật Thuế thu nhập doanh nghiệp 2020, thuế suất ưu đãi là bao nhiêu?",
            mode=ArchetypeMode.AUTO,
            top_k=5,
        )
        assert b4.abstain.should_abstain is True
