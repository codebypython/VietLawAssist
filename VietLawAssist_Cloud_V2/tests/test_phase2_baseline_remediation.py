"""Phase 2 regression tests for Baseline Remediation (KB, Parser, Abstain, Symbolic, Brackets, CJK)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

import pytest

from VietLawAssist_Cloud_V2.backend.guided_repair import (
    inspect_answer_defects,
    sanitize_unverified_citations,
)
from VietLawAssist_Cloud_V2.backend.hybrid_slot_extractor import extract_inheritance_slots_via_llm
from VietLawAssist_Cloud_V2.backend.prompts import build_messages
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainReason
from VietLawAssist_Cloud_V2.rag.dense_index import DenseIndex
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
from VietLawAssist_Cloud_V2.symbolic.property_crime_brackets import build_property_crime_bracket_anchor

V2_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = V2_ROOT / "runtime_data" / "vietlaw_v2.db"
INDEX_DIR = V2_ROOT / "runtime_data" / "indices"


@pytest.fixture(scope="module")
def store() -> CorpusStore:
    s = CorpusStore(DB_PATH)
    yield s
    s.close()


def test_kb_coverage_and_dense_index_integrity(store: CorpusStore) -> None:
    required_articles = [
        "BLDS2015_D601", "BLDS2015_D603", "BLDS2015_D587",
        "BLHS2015_D18", "BLHS2015_D19", "BLHS2015_D364", "BLHS2015_D389", "BLHS2015_D390",
        "HNGD2014_D14", "HNGD2014_D88", "BLLD2019_D41", "BLLD2019_D190",
        "HP2013_D33", "HP2013_D71", "LDD2024_D159", "PCTN2018_D22",
        "TTATGTDB2024_D57", "XLVPHC2012_D125", "BLTTDS2015_D85",
    ]
    for did in required_articles:
        assert store.get_doc_by_id(did, doc_type="article") is not None, f"Missing article {did}"

    for tb_id in ("TB_CH01_1.3", "TB_CH06_6.1", "TB_CH06_6.6", "TB_CH06_6.7", "TB_CH06_6.8", "TB_CH06_6.9"):
        assert store.get_doc_by_id(tb_id, doc_type="textbook") is not None, f"Missing textbook {tb_id}"

    dense = DenseIndex.load(INDEX_DIR, store.corpus_sha256)
    assert dense.doc_count == 990


def test_query_parser_and_abstain_fixes(store: CorpusStore) -> None:
    rag = RAGPipelineV2(store)

    # 1. RET_BENCH_006 / 007: VBQPPL2015 fallback when year unspecified
    b6 = rag.retrieve("Điều 152 Luật Ban hành văn bản quy phạm pháp luật quy định các trường hợp cấm áp dụng hiệu lực trở về trước nào?")
    assert not b6.abstain.should_abstain
    assert any(d.doc_id == "VBQPPL2015_D152" for d in b6.evidence)

    # 2. RET_BENCH_126 & 127: multi-law comparison in a single sentence
    b126 = rag.retrieve("So sánh nguyên tắc hiệu lực trở về trước trong Luật Ban hành văn bản quy phạm pháp luật (Điều 152) và hiệu lực về thời gian của Bộ luật Hình sự (Điều 7).")
    assert not b126.abstain.should_abstain
    assert {"VBQPPL2015_D152", "BLHS2015_D7"}.issubset({d.doc_id for d in b126.evidence})

    b127 = rag.retrieve("So sánh độ tuổi chịu trách nhiệm hành chính theo Điều 5 Luật Xử lý vi phạm hành chính và độ tuổi chịu trách nhiệm hình sự theo Điều 12 Bộ luật Hình sự 2015.")
    assert not b127.abstain.should_abstain
    assert {"XLVPHC2012_D5", "BLHS2015_D12"}.issubset({d.doc_id for d in b127.evidence})

    # 3. RET_BENCH_146: foreign law OOS must abstain
    b146 = rag.retrieve("Tu chính án thứ hai (Second Amendment) của Hiến pháp Hợp chủng quốc Hoa Kỳ quy định quyền sở hữu súng đạn tại bang Texas thế nào?")
    assert b146.abstain.should_abstain
    assert b146.abstain.reason == AbstainReason.ABSTAIN_OUT_OF_CORPUS_LAW


def test_pasted_legal_document_vs_short_oos_trap(store: CorpusStore) -> None:
    rag = RAGPipelineV2(store)

    pasted_q = (
        "Giải thích nội dung, đối tượng áp dụng và tính hiệu lực của Quyết định.\n\n"
        "ỦY BAN NHÂN DÂN TỈNH ĐỒNG THÁP\n"
        "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM\n"
        "Độc lập - Tự do - Hạnh phúc\n"
        "Số: 12/2018/QĐ-UBND\n"
        "QUYẾT ĐỊNH\n"
        "Về việc ban hành quy định hỗ trợ phát triển sản xuất nông nghiệp.\n"
        "Căn cứ Luật Tổ chức chính quyền địa phương;\n"
        "Căn cứ Luật Đầu tư năm 2014;\n"
        "Điều 1. Phạm vi điều chỉnh và đối tượng áp dụng quyết định này trên địa bàn tỉnh Đồng Tháp.\n"
        "Điều 2. Quyết định này có hiệu lực thi hành kể từ ngày ký."
    )
    b_pasted = rag.retrieve(pasted_q)
    assert not b_pasted.abstain.should_abstain
    assert b_pasted.abstain.reason == AbstainReason.PASS_USER_PROVIDED_DOCUMENT

    # Synthetic short OOS trap (FT_QLORA_1209) MUST still abstain
    short_trap = "Theo Điều 4 Thông tư giả định số 99/2026/TT-Bộ Giáo dục và Đào tạo, mức lệ phí phúc khảo bài thi học phần và thời hạn nộp đơn là bao nhiêu?"
    b_trap = rag.retrieve(short_trap)
    assert b_trap.abstain.should_abstain

    # Guardrail allows articles present in pasted doc, still catches fabricated external articles
    defects_ok = inspect_answer_defects(
        "Căn cứ Điều 1 và Điều 2 của Quyết định, phạm vi điều chỉnh áp dụng tại tỉnh Đồng Tháp và có hiệu lực kể từ ngày ký. Nội dung phân tích dựa trên văn bản do người dùng cung cấp.",
        mode="FREE_CHAT",
        store=store,
        is_user_provided_doc=True,
        user_provided_text=pasted_q,
    )
    assert defects_ok["unverified_citations"] == []

    defects_bad = inspect_answer_defects(
        "Căn cứ Điều 1 Quyết định và Điều 999 Bộ luật Dân sự 2015, nội dung này có hiệu lực thi hành ngay trên địa bàn tỉnh Đồng Tháp.",
        mode="FREE_CHAT",
        store=store,
        is_user_provided_doc=True,
        user_provided_text=pasted_q,
    )
    assert any("999" in c for c in defects_bad["unverified_citations"])


def test_hybrid_slot_extractor_no_hallucinated_debt_and_minor_age() -> None:
    class _FakeLLM:
        def chat_sync(self, msgs: List[Dict[str, str]], **kwargs: Any) -> str:
            return json.dumps({
                "deceased_name": "Ông Bình",
                "spouse_name": "Bà Dung",
                "tai_san_chung_vnd": 1_200_000_000,
                "tai_san_rieng_vnd": 0,
                "no_chung_vo_chong_vnd": 1_200_000_000,  # hallucinated debt!
                "no_rieng_vnd": 0,
                "chi_phi_mai_tang_vnd": 50_000_000,      # hallucinated funeral!
                "has_valid_will": False,
                "heirs": [
                    {"name": "Bà Dung", "relation": "SPOUSE", "status": "ALIVE"},
                    {"name": "D", "relation": "CHILD", "status": "ALIVE", "is_minor": False},
                ],
            })

    q = (
        "Ông Bình và vợ là bà Dung tạo lập được khối tài sản chung trị giá 1,2 tỷ đồng, "
        "có con là D (sinh năm 1999). Năm 2014 ông Bình qua đời không để lại di chúc."
    )
    res = extract_inheritance_slots_via_llm(q, _FakeLLM())
    assert res is not None and res["state"] is not None
    st = res["state"]
    assert st.no_chung_vo_chong_vnd == 0
    assert st.chi_phi_mai_tang_vnd == 0
    d_heir = [h for h in st.heirs if h.name == "D"][0]
    assert d_heir.is_minor is True


def test_property_crime_bracket_anchor_and_cjk_guard(store: CorpusStore) -> None:
    q1 = "Chị Lan mượn 175 triệu đồng bằng giấy tay không công chứng, nay bỏ trốn chiếm đoạt thì đi tù mấy năm theo Điều 175 BLHS?"
    anchor1 = build_property_crime_bracket_anchor(q1, ["BLHS2015_D175"])
    assert anchor1 is not None
    assert "Điểm c Khoản 2 Điều 175 BLHS 2015" in anchor1
    assert "Điều 119, Điều 463 BLDS 2015" in anchor1

    q2 = "Chị Vy giao anh Hùng vay 1 tỷ đồng giấy viết tay, bỏ trốn chiếm đoạt theo Điều 175 BLHS?"
    anchor2 = build_property_crime_bracket_anchor(q2, ["BLHS2015_D175"])
    assert anchor2 is not None
    assert "Khoản 4 Điều 175 BLHS 2015" in anchor2

    # Must NOT fire on pure civil inheritance
    assert build_property_crime_bracket_anchor("Ông A có di sản 1,2 tỷ đồng chia thừa kế cho 3 con.", ["BLDS2015_D651"]) is None

    # CJK detector & sanitizer
    cjk_draft = "Kết luận SAI. Hình phạt tối đa là 18 năm 刑法 theo quy định pháp luật hiện hành về trách nhiệm hình sự đối với người dưới 18 tuổi."
    defects = inspect_answer_defects(cjk_draft, mode="TRUE_FALSE", store=store)
    assert any("tiếng Trung" in msg for msg in defects["barem_issues"])
    cleaned, _ = sanitize_unverified_citations(cjk_draft, store)
    assert "刑" not in cleaned and "法" not in cleaned

    # GENERAL_THEORY textbook-dominant skip for repair rate tuning
    gt_defects = inspect_answer_defects(
        "Nhà nước CHXHCN Việt Nam là nhà nước pháp quyền XHCN của Nhân dân, do Nhân dân và vì Nhân dân, tổ chức theo nguyên tắc tập trung dân chủ và thống nhất quyền lực.",
        mode="GENERAL_THEORY",
        store=store,
        allowed_doc_ids=["TB_CH01_1.2.1_1.2.3", "HP2013_D2"],
    )
    assert not any("chưa viện dẫn" in msg for msg in gt_defects["barem_issues"])

    # Comma-separated article list in user-provided doc (FT_QLORA_1043) + TTATGTDB alias
    user_doc_list = "QUYẾT ĐỊNH\nCăn cứ Điều 25, 26, 27 Pháp lệnh đo lường năm 1990;\nĐiều 1. Ban hành quy định đo lường."
    list_defects = inspect_answer_defects(
        "Căn cứ Điều 25, Điều 26, Điều 27 Pháp lệnh đo lường và Điều 1 Quyết định, văn bản này quy định về công tác đo lường. Nội dung phân tích dựa trên văn bản do người dùng cung cấp.",
        mode="FREE_CHAT",
        store=store,
        is_user_provided_doc=True,
        user_provided_text=user_doc_list,
    )
    assert list_defects["unverified_citations"] == []

    p_tt = parse_legal_query("Theo Điều 57 Luật TTATGTĐB 2024, giấy phép lái xe hạng A1 lái xe dung tích bao nhiêu?")
    assert any(c.law_code == "TTATGTDB2024" and c.article_number == 57 for c in p_tt.citations)
