"""Source selection must preserve controlling subpoints, dates and actual mental state."""
import pytest

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from engine.tests.cloud_corpus_fixture import build_pinned_corpus

ORDER = (
    "Ngày 5/4/2023, Hòa (26 tuổi, có khả năng nhận thức và điều khiển hành vi) uống rượu "
    "rồi cố ý hò hét ở nơi công cộng. Hòa biết sẽ làm mất trật tự và mong muốn cuộc họp dừng. "
    "Cuộc họp bị gián đoạn năm phút. Không có dấu hiệu của tội gây rối trật tự công cộng. "
    "Phân tích bốn mặt cấu thành vi phạm pháp luật, xác định lỗi và loại vi phạm."
)
TRAFFIC = (
    "Ngày 03/02/2025, Thu (22 tuổi, nhận thức và điều khiển hành vi bình thường) biết phải đội mũ bảo hiểm "
    "nhưng vẫn cố ý không đội mũ bảo hiểm khi lái xe mô tô trên đường bộ. Không có thiệt hại. "
    "Phân tích bốn mặt cấu thành vi phạm pháp luật, xác định lỗi và loại vi phạm."
)


@pytest.fixture(scope="module")
def law(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("traffic") / "law.db")


def test_select_points_and_preserve_preamble():
    from VietLawAssist_Cloud_V2.rag.administrative import extract_points

    body = "1. Không cần.\n2. Mức phạt dưới đây:\na) Một;\nb) Hai;\nh) Tám\ncó đủ hai dòng;\ni) Chín, trừ cấp cứu;\nk) Mười.\n3. Hết."
    assert extract_points(body, 2, ("h", "i")) == "2. Mức phạt dưới đây:\nh) Tám\ncó đủ hai dòng;\ni) Chín, trừ cấp cứu;"
    assert not extract_points(body, 1, ("h",))
    assert not extract_points(body, 2, ("z",))
    assert not extract_points(body + "\n2. Lặp lại.\nh) Bất nhất.", 2, ("h",))
    assert not extract_points(body.replace("k)", "h)"), 2, ("h",))


@pytest.mark.parametrize("stamp,expected", [
    ("31/12/2021", False), ("01/01/2022", True), ("14/12/2025", True), ("15/12/2025", False),
    ("31/02/2024", False), ("hôm nay", False), ("3/3/2024 và 31/12/2025", False),
])
def test_time_bound_order_rule(law, stamp, expected):
    with CorpusStore(law) as db:
        q = ORDER.replace("5/4/2023", stamp)
        bundle = RAGPipelineV2(db).retrieve(q, mode=ArchetypeMode.VPPL_ELEMENTS)
    articles = {d.doc_id:d for d in bundle.evidence}
    assert ("ND1442021_D7" in articles) is expected
    if expected:
        assert not articles["ND1442021_D7"].is_active
        assert "CẢNH BÁO HIỆU LỰC" in bundle.formatted_context
        assert "gây mất trật tự công cộng" in bundle.formatted_context
        assert not any(key in articles for key in ("BLHS2015_D141", "BLHS2015_D142"))


def test_historical_lookup_never_counts_as_current(law):
    from VietLawAssist_Cloud_V2.backend.symbolic_bridge import audit_citations_against_corpus

    text = "Áp dụng điểm a khoản 2 Điều 7 Nghị định 144/2021/NĐ-CP."
    with CorpusStore(law) as db:
        def audit(q, allowed):
            return audit_citations_against_corpus(
                text, db, allowed_doc_ids=allowed, query=q, mode=ArchetypeMode.VPPL_ELEMENTS,
            )["guardrail"]["verified_count"]
        assert audit(ORDER, {"ND1442021_D7"}) == 1
        assert not audit(ORDER.replace("5/4/2023", "15/12/2025"), {"ND1442021_D7"})
        assert not audit(ORDER, set())
        assert not audit(TRAFFIC, {"ND1442021_D7"})
        assert not audit("", {"ND1442021_D7"})


def test_old_unreliable_numbers_are_not_passed_as_helmet_rules(law):
    with CorpusStore(law) as db:
        bundle = RAGPipelineV2(db).retrieve(TRAFFIC, mode=ArchetypeMode.VPPL_ELEMENTS)
    assert "khoản 1 Điều 7" not in bundle.formatted_context
    assert not any(d.doc_id=="ND1682024_D7" and "h) Không đội" not in d.content for d in bundle.evidence)
    assert {"TTATGTDB2024_D33", "ND1682024_D7", "XLVPHC2012_D5"} <= {d.doc_id for d in bundle.evidence}
    assert "i) Chở người" in bundle.formatted_context and "đi cấp cứu" in bundle.formatted_context
    assert "từ đủ 16 tuổi" in bundle.formatted_context and "a) Người từ đủ 14 tuổi" in bundle.formatted_context
    assert "Tổ chức bị xử phạt" not in bundle.formatted_context
    assert len(bundle.formatted_context) <= 6500


def test_present_day_questions_cannot_authorize_historical_article(law):
    with CorpusStore(law) as db:
        for q in [ORDER + " Nếu áp dụng pháp luật hiện hành thì sao?", ORDER.replace("hò hét", "đi bộ").replace("mất trật tự", "mệt")]:
            bundle = RAGPipelineV2(db).retrieve(q, mode=ArchetypeMode.VPPL_ELEMENTS)
            assert "ND1442021_D7" not in {d.doc_id for d in bundle.evidence}


@pytest.mark.parametrize("case,citation,valid", [
    (ORDER, "điểm z khoản 2 Điều 7 Nghị định 144/2021/NĐ-CP", False),
    (ORDER, "điểm b khoản 2 Điều 7 Nghị định 144/2021/NĐ-CP", False),
    (TRAFFIC, "điểm z khoản 2 Điều 7 Nghị định 168/2024/NĐ-CP", False),
    (TRAFFIC, "khoản 1 Điều 7 Nghị định 168/2024/NĐ-CP", False),
    (TRAFFIC, "điểm i khoản 2 Điều 7 Nghị định 168/2024/NĐ-CP", False),
    (TRAFFIC, "điểm h khoản 2 Điều 7 Nghị định 168/2024/NĐ-CP", True),
    (TRAFFIC, "điểm b khoản 1 Điều 5 Luật Xử lý vi phạm hành chính", False),
    (TRAFFIC, "điểm a khoản 1 Điều 5 Luật Xử lý vi phạm hành chính", True),
])
def test_references_outside_retrieved_points(law, case, citation, valid):
    from VietLawAssist_Cloud_V2.backend.symbolic_bridge import audit_citations_against_corpus
    with CorpusStore(law) as db:
        bundle = RAGPipelineV2(db).retrieve(case, mode=ArchetypeMode.VPPL_ELEMENTS)
        audit = audit_citations_against_corpus(
            citation, db, allowed_doc_ids={d.doc_id for d in bundle.evidence},
            query=case, mode=ArchetypeMode.VPPL_ELEMENTS, allow_corpus_expansion=True,
        )["guardrail"]
        assert audit["total_citations"] == 1
        assert audit["verified_count"] == int(valid)


@pytest.mark.parametrize("query", [
    "Nhân viên vô ý gây thiệt hại tài sản người khác khi dùng xe đẩy hàng, trị giá 125 triệu đồng. Đối chiếu căn cứ hình sự.",
    "Kho hàng cháy do vô ý làm hỏng tài sản người khác, thiệt hại 130 triệu đồng. Điều luật nào xử lý việc vô ý gây thiệt hại tài sản?",
])
def test_oversized_traffic_noise_cannot_evict_property_law(law, query):
    with CorpusStore(law) as db:
        result = RAGPipelineV2(db).retrieve(query,mode=ArchetypeMode.GENERAL_THEORY)
        assert "BLHS2015_D180" in {d.doc_id for d in result.evidence}
        assert len(result.formatted_context) <= 6500
