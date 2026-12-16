"""Keep individual academic names and source IDs bound to the same packed passage."""
import pytest

from VietLawAssist_Cloud_V2.backend.academic_attribution import academic_attribution_issue
from VietLawAssist_Cloud_V2.backend.v3_chat import check_study_references
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2


def passage(code, title, chapter, number, book="Giáo trình Pháp luật nhập môn", content="Căn cứ đã cấp."):
    return RetrievedDoc(
        doc_id=code, doc_type="textbook", title=title, chapter=chapter,
        chapter_number=number, source_doc=book, content=content,
    )


ACT = passage("F-LEARNING:section:2.4.3", "Nghĩa vụ giao vật", "Giao dịch và đại diện", 2)
TERM = passage("TH_CH03_SEC02_TERM", "Thời hạn thực hiện", "Nghĩa vụ, hợp đồng", 3)
EXTRA = passage("TH_CH02_SEC08_REPRESENTATION", "Thời điểm đại diện", ACT.chapter, ACT.chapter_number)
CROSS_BOOK = passage("TH_CH05_SEC02_REGISTRATION", "Nghĩa vụ đăng ký", "Thủ tục đăng ký", 5,
                     book="Giáo trình Luật hành chính")
SAME_NAME = passage("TH_CH07_SEC11_SAME_NAME", ACT.title, "Giao vật theo mẫu", 7)
OTHER_ACCENT = passage("TH_CH08_SEC02_ACCENT", "Nghĩa vụ giáo vật", "Quy định so sánh", 8)


def packed_header(doc):
    return RAGPipelineV2._format_context([doc]).splitlines()[0].removeprefix("[1] ")


@pytest.mark.parametrize("doc", [ACT, TERM])
@pytest.mark.parametrize("template", ["[{code}]", "({code})", "{code}"])
def test_packed_header_accepts_exact_label_and_own_code(doc, template):
    code = template.format(code=doc.doc_id)
    response = f"Theo {packed_header(doc)} {code}, xác định điều kiện theo đề bài."
    sources = [ACT, TERM]
    assert academic_attribution_issue(response, sources) is None
    assert check_study_references(response, sources) == ([doc.doc_id], False)


@pytest.mark.parametrize("template", ["[{code}]", "({code})", "{code}"])
def test_packed_header_rejects_other_packed_code(template):
    text = f"Theo {packed_header(TERM)} {template.format(code=ACT.doc_id)}, đây là căn cứ cho điều kiện."
    assert academic_attribution_issue(text, [ACT, TERM])


@pytest.mark.parametrize("text", [
    f"Theo {packed_header(ACT)}, đây là căn cứ cho điều kiện.",
    f"Theo {packed_header(ACT).replace(' | ', ' - ')} [{ACT.doc_id}], đây là căn cứ.",
    f"Theo {packed_header(ACT).replace('Chương 2', 'Chương 22')} [{ACT.doc_id}], đây là căn cứ.",
    f"Theo {packed_header(ACT).replace('Giao dịch', 'Giao-dịch')} [{ACT.doc_id}], đây là căn cứ.",
    f"Theo {packed_header(ACT).replace('Giao dịch và đại diện', 'Giao dịch')}, đây là căn cứ.",
    f"Theo {packed_header(ACT).replace('Giao dịch và đại diện', 'Giao dịch')} [{ACT.doc_id}], đây là căn cứ.",
    f"Theo {packed_header(ACT)}. {ACT.doc_id}",
    f"Theo học liệu «{ACT.title}» [{TERM.doc_id}], đây là căn cứ.",
    f"Theo học liệu «{TERM.title}» ({ACT.doc_id}), đây là căn cứ.",
    f"Theo học liệu «{TERM.title}» {ACT.doc_id}, đây là căn cứ.",
    f"Theo học liệu «{ACT.title}» [{ACT.doc_id}] [{TERM.doc_id}], đây là căn cứ.",
    f"Theo {ACT.source_doc} [{CROSS_BOOK.doc_id}], đây là căn cứ.",
    f"Nguồn học liệu: Học liệu {TERM.title} [{ACT.doc_id}].",
    f"Theo Điều 20 BLDS, học liệu {TERM.title} [{ACT.doc_id}], đây là căn cứ.",
    f"Theo học liệu {ACT.title} [{ACT.doc_id}] và học liệu {TERM.title} [{ACT.doc_id}], đây là căn cứ.",
    f"Theo học liệu {TERM.title} [{ACT.doc_id}] và học liệu {ACT.title} [{ACT.doc_id}], đây là căn cứ.",
])
def test_rejects_other_identity_and_partial_or_unattached_header(text):
    assert academic_attribution_issue(text, [ACT, TERM, CROSS_BOOK])


def test_disambiguates_same_title_by_supplied_identifier():
    text = f"Theo học liệu {ACT.title} [{SAME_NAME.doc_id}], đây là một nghĩa vụ."
    assert academic_attribution_issue(text, [ACT, SAME_NAME]) is None
    assert academic_attribution_issue(text, [ACT])


def test_distinguishes_titles_with_different_marks_under_one_folded_name():
    text = f"Theo học liệu {ACT.title} [{OTHER_ACCENT.doc_id}], đây là một nghĩa vụ."
    assert academic_attribution_issue(text, [ACT, OTHER_ACCENT])
    text = f"Theo học liệu Nghia vu giao vat [{OTHER_ACCENT.doc_id}], đây là một nghĩa vụ."
    assert academic_attribution_issue(text, [ACT, OTHER_ACCENT])
    assert academic_attribution_issue(text, [OTHER_ACCENT]) is None


def test_shared_chapter_heading_accepts_identifier_compatible_with_header():
    assert packed_header(ACT) == packed_header(EXTRA)
    text = f"Theo {packed_header(ACT)} [{EXTRA.doc_id}], căn cứ có nội dung đã cấp."
    assert academic_attribution_issue(text, [ACT, EXTRA]) is None


@pytest.mark.parametrize("evidence", [[], [TERM], [ACT.model_copy(update={"content": " "})],
                                      [ACT.model_copy(update={"doc_type": "article"})]])
def test_requires_nonempty_packed_study_passage(evidence):
    assert academic_attribution_issue(f"Theo {packed_header(ACT)} [{ACT.doc_id}], đây là căn cứ.", evidence)


@pytest.mark.parametrize("text", [
    f"Theo học liệu «{ACT.title}» [{ACT.doc_id}] và học liệu «{TERM.title}» ({TERM.doc_id}), đây là căn cứ.",
    f"Theo học liệu «{ACT.title}» thì đối chiếu với điều luật khác. [{TERM.doc_id}]",
    f"Đoạn văn trong đề có nhắc tới {ACT.source_doc}.",
    f"Theo {ACT.source_doc} ({ACT.doc_id}), đây là căn cứ.",
    f"Theo {ACT.source_doc}, phần giải thích cần lập luận rõ.",
    f"Theo đoạn học liệu đã cung cấp ({ACT.doc_id}), giải thích nghĩa vụ.",
    f"Nguồn học liệu: Học liệu {TERM.title}.",
    f"Không thể xác minh theo học liệu {ACT.title} [{TERM.doc_id}].",
    f"Theo {packed_header(TERM)} [{ACT.doc_id}] thì điều này đúng không?",
])
def test_preserves_independent_mentions_and_non_assertions(text):
    assert academic_attribution_issue(text, [ACT, TERM]) is None


def test_unpacked_study_code_remains_subject_to_allow_list():
    text = f"Theo học liệu {ACT.title} [{TERM.doc_id}], đây là căn cứ."
    assert check_study_references(text, [ACT]) == ([], True)
    assert academic_attribution_issue(text, [ACT])


def test_exact_chapter_header_can_contain_coordinated_title_and_trailing_text():
    chapter = ACT.model_copy(update={"chapter": "Luật dân sự và luật số 12/2024"})
    text = f"Theo {packed_header(chapter)} [{chapter.doc_id}] thì các nghĩa vụ được nêu trong đề."
    assert academic_attribution_issue(text, [chapter]) is None
