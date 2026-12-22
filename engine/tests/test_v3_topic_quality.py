"""Regression coverage for topic-based dated evidence retrieval."""
import pytest

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
from VietLawAssist_Cloud_V2.rag.unified_topics import course_topics, governing_articles


@pytest.mark.parametrize(("mode", "question", "expected"), [
    (ArchetypeMode.CIVIL_INHERIT,
     "Bố mất trước ông nội. Tôi có được hưởng phần của bố khi chia thừa kế không?",
     {"BLDS2015_D651", "BLDS2015_D652"}),
    (ArchetypeMode.CIVIL_INHERIT,
     "Con gái từ chối bằng văn bản. Chia thừa kế theo pháp luật thế nào?",
     {"BLDS2015_D620", "BLDS2015_D650", "BLDS2015_D651"}),
    (ArchetypeMode.QHPL_STRUCTURE,
     "Chủ cửa hàng ủy quyền cho B giao kết hợp đồng mua xe. Ai có nghĩa vụ thanh toán?",
     {"BLDS2015_D138", "BLDS2015_D139", "BLDS2015_D141", "BLDS2015_D430"}),
    (ArchetypeMode.QHPL_STRUCTURE,
     "Người mua nhận hàng khác với loại đã ghi trong hợp đồng mua bán. Nêu quyền của người mua.",
     {"BLDS2015_D430", "BLDS2015_D439"}),
    (ArchetypeMode.QHPL_STRUCTURE,
     "Cho nhóm sử dụng hội trường 3 tiếng và thu phí theo hợp đồng. Phân tích quan hệ.",
     {"BLDS2015_D472"}),
    (ArchetypeMode.CRIMINAL_AGE,
     "A đã đủ 16 tuổi. Khi xếp loại tội phạm từ khung phạt tù, có được dựa vào mức phạt tiền để thay đổi loại tội không?",
     {"BLHS2015_D9", "BLHS2015_D12", "BLHS2015_D32"}),
    (ArchetypeMode.TRUE_FALSE,
     "Bên thuê có thể cho thuê lại kho mà không cần bên cho thuê đồng ý. Đúng hay sai?",
     {"BLDS2015_D475"}),
    (ArchetypeMode.TRUE_FALSE,
     "Cắt lương thay cho kỷ luật lao động được phép khi nội quy quy định. Đúng hay sai?",
     {"BLLD2019_D127"}),
    (ArchetypeMode.TRUE_FALSE,
     "Theo Điều 317 BLDS, phân biệt thế chấp và cầm cố có cần bàn giao tài sản không?",
     {"BLDS2015_D309", "BLDS2015_D317"}),
    (ArchetypeMode.VPPL_ELEMENTS,
     "Người lái ô tô không chấp hành tín hiệu đèn, đi qua khi đang đỏ. Phân tích vi phạm.",
     {"XLVPHC2012_D2"}),
    (ArchetypeMode.VPPL_ELEMENTS,
     "Giao hàng trễ hạn theo hợp đồng, bên mua yêu cầu bồi thường thiệt hại. Phân tích vi phạm.",
     {"BLDS2015_D351", "BLDS2015_D360", "BLDS2015_D364"}),
    (ArchetypeMode.VPPL_ELEMENTS,
     "Một chiếc chậu bất ngờ rơi làm vỡ kính xe của người đi đường. Chưa rõ ai gây ra. Phân tích vi phạm.",
     {"BLDS2015_D364", "BLDS2015_D584", "BLDS2015_D589"}),
])
def test_topic_candidates_retrieve_relevant_articles(mode, question, expected):
    parsed = parse_legal_query(question, mode=mode)
    assert expected <= set(governing_articles(parsed))


@pytest.mark.parametrize("question", [
    "Theo Bộ luật Lao động 2019, thỏa ước hạn chế quyền chuyển nhượng vốn thế nào?",
    "Tóm tắt thẩm quyền tài phán về thuê kho theo Bộ luật Dân sự 2005.",
    "Hợp đồng vay có nội dung gì theo Điều 121 Bộ luật Dân sự 2015?",
])
def test_topic_inference_respects_an_explicit_law_or_unrelated_citation(question):
    parsed = parse_legal_query(question, mode=ArchetypeMode.QHPL_STRUCTURE)
    assert not governing_articles(parsed)


def test_comparing_subjects_retrieves_one_primary_guide_per_subject():
    parsed = parse_legal_query(
        "Ôn quy phạm pháp luật, quan hệ pháp luật và vi phạm pháp luật. Phân biệt ba dạng.",
        mode=ArchetypeMode.FREE_CHAT,
    )
    assert set(course_topics(parsed)[:3]) == {
        "TH_CH04_SEC01_QPPL_STRUCTURE",
        "TH_CH04_SEC03_QHPL_ELEMENTS",
        "PR_GT_PLDC_VPPL_ELEMENTS",
    }


def test_generic_legal_event_does_not_imply_inheritance():
    parsed = parse_legal_query("Sự biến pháp lý là gì?", mode=ArchetypeMode.FREE_CHAT)
    assert course_topics(parsed)[0] == "TH_CH04_SEC04_LEGAL_EVENTS"
    assert governing_articles(parsed) == []

def test_school_rules_do_not_trigger_labor_discipline():
    parsed = parse_legal_query(
        "Sinh viên tự ý bỏ ca trực thư viện, vi phạm nội quy trường. Phân tích vi phạm.",
        mode=ArchetypeMode.VPPL_ELEMENTS,
    )
    assert not any(article.startswith("BLLD2019_") for article in governing_articles(parsed))
