from __future__ import annotations

from pathlib import Path
import pytest

from VietLawAssist_Cloud_V2.backend.guided_repair import (
    inspect_answer_defects,
    sanitize_unverified_citations_with_report,
)
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import run_hybrid_symbolic_analysis
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore


def _corpus_db() -> Path:
    db = Path(__file__).resolve().parents[2] / "runtime_data" / "vietlaw_v2.db"
    if not db.exists():
        pytest.skip("vietlaw_v2.db not present")
    return db


def test_phase10a_guardrail_preserves_short_citation_in_allowed_doc_ids() -> None:
    with CorpusStore(_corpus_db()) as store:
        ans = (
            "SAI. Theo Điều 12, người từ đủ 14 tuổi đến dưới 16 tuổi chỉ phải chịu trách nhiệm hình sự "
            "về tội phạm rất nghiêm trọng hoặc đặc biệt nghiêm trọng thuộc danh mục quy định tại khoản 2."
        )
        defects = inspect_answer_defects(
            ans,
            mode="TRUE_FALSE",
            store=store,
            allowed_doc_ids=["BLHS2015_D12"],
        )
        assert defects["unverified_citations"] == []
        assert not any(i["category"] == "unverified_citation" for i in defects["defect_items"])

        cleaned, report = sanitize_unverified_citations_with_report(
            ans,
            store,
            allowed_doc_ids=["BLHS2015_D12"],
        )
        assert "Điều 12" in cleaned
        assert "quy định pháp luật liên quan trong hồ sơ" not in cleaned
        assert report["unverified_citations_removed"] == []

        # Even when two codes share Điều 12 in allowed_doc_ids, mentioning BLHS 2015 protects Điều 12
        ans_amb = ans + " Căn cứ BLHS 2015, không được mở rộng áp dụng. Ngoài ra theo Điều 999 BLHS 2015 là sai."
        cleaned_amb, rep_amb = sanitize_unverified_citations_with_report(
            ans_amb,
            store,
            allowed_doc_ids=["BLHS2015_D12", "BLDS2015_D12"],
        )
        assert "Điều 12" in cleaned_amb
        assert "Điều 999" in str(rep_amb["unverified_citations_removed"])

        # Real active DB articles (e.g. HP 2013 D27, BLDS 2015 D594, Khoản 1 Điều 19 BLDS 2015) are never replaced
        real_ans = (
            "Theo Điều 27 Hiến pháp 2013, Điều 594 BLDS 2015 và khoản 1 Điều 19 BLDS 2015, "
            "công dân có quyền bầu cử và người gây thiệt hại trong phòng vệ chính đáng không phải bồi thường."
        )
        cleaned_real, rep_real = sanitize_unverified_citations_with_report(
            real_ans,
            store,
            allowed_doc_ids=["BLHS2015_D22"],
        )
        assert "Điều 27" in cleaned_real
        assert "Điều 594" in cleaned_real
        assert "Điều 19" in cleaned_real
        assert "quy định pháp luật liên quan trong hồ sơ" not in cleaned_real
        assert rep_real["unverified_citations_removed"] == []


def test_phase10a_inheritance_adopted_child_month_year_and_unnamed_children() -> None:
    db = _corpus_db()

    # 1) Adopted child + month/year opening date + spouse variant phrasing
    q1 = (
        "Bà Hoa và chồng là anh Minh có tài sản chung là 1,2 tỷ đồng. "
        "Hai người có 1 người con đẻ là Lan (sinh năm 1995) và nhận một người con nuôi hợp pháp tên là Mai (sinh năm 1990). "
        "Tháng 2 năm 2014 bà Hoa qua đời không để lại di chúc. Hãy chia di sản thừa kế của bà Hoa."
    )
    res1 = run_hybrid_symbolic_analysis(
        ArchetypeMode.CIVIL_INHERIT,
        q1,
        db_path=db,
        allow_llm_extractor=False,
    )
    assert res1["status"] == "VERIFIED"
    v2_1 = res1["v2_result"]
    assert v2_1["net_estate_vnd"] == 600_000_000
    assert v2_1["conservation_verified"] is True
    alloc_names = {a["heir_name"] for a in v2_1["allocations"]}
    assert {"Minh", "Lan", "Mai"} <= alloc_names
    # 3 equal shares of 200M each
    for a in v2_1["allocations"]:
        if a["heir_name"] in {"Minh", "Lan", "Mai"}:
            assert a["amount_vnd"] == 200_000_000

    # 2) Unnamed joint children with spouse & no will
    q2 = (
        "Ông Hùng và vợ là bà Dung có tài sản chung là 1,8 tỷ đồng, có 2 người con chung "
        "(đều đã thành niên, có khả năng lao động). Ông Hùng qua đời không để lại di chúc. Chia thừa kế?"
    )
    res2 = run_hybrid_symbolic_analysis(
        ArchetypeMode.CIVIL_INHERIT,
        q2,
        db_path=db,
        allow_llm_extractor=False,
    )
    assert res2["status"] == "VERIFIED"
    v2_2 = res2["v2_result"]
    assert v2_2["net_estate_vnd"] == 900_000_000
    assert v2_2["conservation_verified"] is True
    names2 = {a["heir_name"] for a in v2_2["allocations"]}
    assert {"Dung", "Con chung 1", "Con chung 2"} == names2
    for a in v2_2["allocations"]:
        assert a["amount_vnd"] == 300_000_000


def test_phase10a_criminal_age_barehanded_art134_and_blds586_anchor() -> None:
    db = _corpus_db()
    q = (
        "A (15 tuổi) thực hiện hành vi cố ý gây thương tích bằng tay chân không, không có hung khí, "
        "gây tỷ lệ tổn thương cơ thể 15% cho nạn nhân. Hỏi A có phải chịu trách nhiệm hình sự không "
        "và trách nhiệm dân sự bồi thường thiệt hại được giải quyết thế nào?"
    )
    res = run_hybrid_symbolic_analysis(
        ArchetypeMode.CRIMINAL_AGE,
        q,
        db_path=db,
        allow_llm_extractor=False,
    )
    assert res["status"] == "VERIFIED"
    v2 = res["v2_result"]
    assert v2["severity_resolved"] == "LESS_SERIOUS"
    assert v2["liable_for_criminal_responsibility"] is False
    assert v2["matched_article_blhs"] == 134
    assert "civil_liability_anchor" in v2
    assert v2["civil_liability_anchor"]["article"] == "BLDS2015_D586"
    assert v2["civil_liability_anchor"]["clause"] == 2
    assert any("586" in art for art in v2["applicable_articles"])


def test_phase10e_married_pair_spouse_without_wife_husband_noun() -> None:
    db = _corpus_db()
    qb = (
        "Ông A và bà B kết hôn năm 1993, có 2 người con chung là C và D (đều đã thành niên, có khả năng lao động) "
        "và nhận một người con nuôi hợp pháp là E. Tháng 5 năm 2020 bà B qua đời không để lại di chúc. "
        "Tài sản chung của ông A và bà B là 2 tỷ đồng. Hãy chia thừa kế di sản của bà B."
    )
    rb = run_hybrid_symbolic_analysis(
        ArchetypeMode.CIVIL_INHERIT,
        qb,
        db_path=db,
        allow_llm_extractor=False,
    )
    assert rb["status"] == "VERIFIED"
    v2 = rb["v2_result"]
    assert v2["net_estate_vnd"] == 1_000_000_000
    assert v2["conservation_verified"] is True
    alloc_map = {a["heir_name"]: a["amount_vnd"] for a in v2["allocations"]}
    assert set(alloc_map.keys()) == {"A", "C", "D", "E"}
    assert all(v == 250_000_000 for v in alloc_map.values())

    # Divorce negative case: former spouse must not inherit
    q_div = (
        "Ông A và bà B kết hôn năm 1993, năm 2010 hai người đã ly hôn. "
        "Bà B qua đời không để lại di chúc, có tài sản riêng là 600 triệu đồng, có 2 người con là C và D. Chia thừa kế?"
    )
    r_div = run_hybrid_symbolic_analysis(
        ArchetypeMode.CIVIL_INHERIT,
        q_div,
        db_path=db,
        allow_llm_extractor=False,
    )
    assert r_div["status"] == "VERIFIED"
    div_alloc = {a["heir_name"]: a["amount_vnd"] for a in r_div["v2_result"]["allocations"]}
    assert "A" not in div_alloc
    assert div_alloc == {"C": 300_000_000, "D": 300_000_000}


def test_phase10e_criminal_age_rag_retains_blhs_d9_with_d134_and_blds_d586() -> None:
    from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2

    with CorpusStore(_corpus_db()) as store:
        rag = RAGPipelineV2(store=store)
        q1 = (
            "Nam 15 tuổi cố ý gây thương tích bằng tay chân không, tỷ lệ tổn thương cơ thể 15% theo khoản 1 Điều 134 BLHS 2015. "
            "Căn cứ Điều 12 BLHS 2015, Nam có phải chịu trách nhiệm hình sự không? Trách nhiệm dân sự ra sao?"
        )
        q2 = (
            "Nam 15 tuổi cố ý gây thương tích bằng tay chân không, tỷ lệ tổn thương cơ thể 15% theo khoản 1 Điều 134 BLHS 2015. "
            "Căn cứ Điều 12 BLHS 2015, Nam có phải chịu trách nhiệm hình sự không? Trách nhiệm dân sự theo BLDS 2015 ra sao?"
        )
        for q in (q1, q2):
            bundle = rag.retrieve(q, mode=ArchetypeMode.CRIMINAL_AGE)
            doc_ids = {d.doc_id for d in bundle.evidence}
            assert {"BLHS2015_D9", "BLHS2015_D12", "BLHS2015_D134", "BLDS2015_D586"} <= doc_ids
            assert len(bundle.evidence) <= 5
