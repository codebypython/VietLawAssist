"""Regression tests for actionable feedback on a misattributed legal quotation."""

import pytest

from VietLawAssist_Cloud_V2.backend.quotation_check import quotation_issue
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc


SHORT_QUOTE = (
    "Tòa án chỉ áp dụng quy định về thời hiệu theo yêu cầu áp dụng thời hiệu "
    "của một bên hoặc các bên"
)
FULL_QUOTE = (
    SHORT_QUOTE + " với điều kiện yêu cầu này phải được đưa ra trước khi Tòa án "
    "cấp sơ thẩm ra bản án, quyết định giải quyết vụ, việc."
)
CLAIM = "- **BLDS2015, Điều 156:** “{}”"
SUPPORT = "Đoạn này xuất hiện trong Điều 149"
REJECTION = "Phần tự nhận trích nguyên văn Điều 156 không khớp"


def article(number, content, **overrides):
    return RetrievedDoc(
        **({
            "doc_id": f"BLDS2015_D{number}",
            "doc_type": "article",
            "title": f"Điều {number}",
            "law_code": "BLDS2015",
            "article_number": number,
            "content": content,
        } | overrides)
    )


@pytest.fixture
def evidence():
    return [
        article(149, "1. Thời hiệu là thời hạn do luật quy định.\n2. " + FULL_QUOTE),
        article(156, "1. Thời gian xảy ra sự kiện bất khả kháng không tính vào thời hiệu."),
    ]


@pytest.mark.parametrize("text", [SHORT_QUOTE + ".", FULL_QUOTE])
def test_wrong_article_keeps_rejection_and_names_unique_contiguous_match(text, evidence):
    issue = quotation_issue(CLAIM.format(text), evidence)
    assert issue and REJECTION in issue and SUPPORT in issue
    assert text not in issue


def test_correct_reference_still_passes(evidence):
    assert quotation_issue(CLAIM.format(SHORT_QUOTE + ".").replace("156", "149"), evidence) is None


@pytest.mark.parametrize("alternative", [
    None,
    article(149, FULL_QUOTE, law_code="BLDS2005"),
    article(149, FULL_QUOTE, is_active=False),
    article(149, "Khoản 2. " + FULL_QUOTE.rstrip(".") + " […]"),
    article(149, FULL_QUOTE, doc_type="textbook"),
    article(149, "Nội dung khác.", title=FULL_QUOTE),
    article(149, FULL_QUOTE.replace("yêu cầu áp dụng", "đề nghị áp dụng")),
])
def test_missing_incompatible_incomplete_or_inexact_evidence_keeps_generic_rejection(alternative, evidence):
    sources = [evidence[1]] + ([alternative] if alternative else [])
    issue = quotation_issue(CLAIM.format(SHORT_QUOTE + "."), sources)
    assert issue and REJECTION in issue and SUPPORT not in issue


def test_multiple_articles_with_same_passage_keep_generic_rejection(evidence):
    issue = quotation_issue(CLAIM.format(FULL_QUOTE), [*evidence, article(150, FULL_QUOTE)])
    assert issue and REJECTION in issue and SUPPORT not in issue
    assert "Điều 150" not in issue


def test_duplicate_evidence_for_same_article_keeps_one_candidate(evidence):
    issue = quotation_issue(CLAIM.format(FULL_QUOTE), [*evidence, evidence[0].model_copy()])
    assert issue and SUPPORT in issue


@pytest.mark.parametrize("text", [
    "Tòa án chỉ áp dụng quy định về thời hiệu [...] của một bên hoặc các bên.",
    "thời hiệu theo yêu cầu áp dụng",
])
def test_noncontiguous_and_short_material_cannot_name_another_article(text, evidence):
    issue = quotation_issue(f"Trích nguyên văn Điều 156 BLDS 2015: “{text}”", evidence)
    assert issue and REJECTION in issue and SUPPORT not in issue
