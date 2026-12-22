"""Regression tests for explicit statutory quotations in retrieved evidence."""

import unicodedata

import pytest

from VietLawAssist_Cloud_V2.backend.quotation_check import quotation_issue
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc


ORIGINAL = (
    "Giao dịch dân sự của người chưa đủ sáu tuổi do người đại diện theo pháp luật "
    "của người đó xác lập, thực hiện."
)
ALTERED = ORIGINAL.replace("sáu tuổi", "bảy tuổi")
REF = "khoản 2 Điều 21 BLDS 2015"


def article(content, *, number=21, law_code="BLDS2015", law_name="Bộ luật Dân sự 2015"):
    return RetrievedDoc(
        doc_id=f"{law_code}_D{number}",
        doc_type="article",
        title=f"Điều {number}. Người chưa thành niên",
        law_code=law_code,
        law_name=law_name,
        article_number=number,
        content=content,
    )


@pytest.fixture
def evidence():
    return [article(f"1. Người chưa thành niên là người chưa đủ mười tám tuổi.\n2. {ORIGINAL}")]


@pytest.mark.parametrize("text", [
    f"Trích nguyên văn {REF}: “{ALTERED}”",
    f"**{REF.capitalize()} (nguyên văn):**\n\n> {ALTERED}",
    f"Nguyên văn Điều 21 khoản 2 Bộ luật Dân sự năm 2015: \"{ALTERED}\"",
    f"Trích nguyên văn {REF}: {ALTERED}",
    f"Trích nguyên văn {REF}: “{ORIGINAL} Người này phải được đăng ký trước.”",
])
def test_explicit_altered_quotation_is_rejected(text, evidence):
    issue = quotation_issue(text, evidence)

    assert issue and "Điều 21" in issue and "khoản 2" in issue


@pytest.mark.parametrize("text", [
    f"**Trích nguyên văn {REF}:** “{ORIGINAL}”",
    unicodedata.normalize("NFD", f"Trích nguyên văn {REF}: \"{ORIGINAL.replace(', ', '  ,   ')}\""),
    f"Trích nguyên văn {REF}: “người chưa đủ sáu tuổi”",
    f"Trích nguyên văn đoạn đầu {REF}: “Giao dịch dân sự của người chưa đủ sáu tuổi […]”",
    f"Theo {REF}, “{ALTERED}” là câu nêu trong đề bài.",
    f"Ví dụ trích nguyên văn đề bài về {REF}: “{ALTERED}”",
    f"Đề bài viết: ‘Trích nguyên văn {REF}: “{ALTERED}”’",
    f"Diễn giải {REF}: “{ALTERED}”",
    f"Không phải trích nguyên văn {REF}: “{ALTERED}”",
    f"Hãy trích nguyên văn {REF}: “{ALTERED}”",
    f"Trích nguyên văn {REF} có đúng là “{ALTERED}” không?",
])
def test_matching_and_nonjudgmental_uses_are_allowed(text, evidence):
    assert quotation_issue(text, evidence) is None


@pytest.mark.parametrize("text", [
    f"Trích nguyên văn khoản 3 Điều 21 BLDS 2015: “{ALTERED}”",
    f"Trích nguyên văn khoản 2 Điều 99 BLDS 2015: “{ALTERED}”",
    f"Trích nguyên văn khoản 2 Điều 21 BLDS 2005: “{ALTERED}”",
    f"Trích nguyên văn khoản 2 Điều 21 BLHS 2015: “{ALTERED}”",
])
def test_missing_or_different_scope_is_inconclusive(text, evidence):
    assert quotation_issue(text, evidence) is None


def test_competing_laws_cannot_disambiguate_unspecified_law(evidence):
    other = article(f"2. {ALTERED}", law_code="BLHS2015", law_name="Bộ luật Hình sự 2015")
    assert quotation_issue(f"Trích nguyên văn khoản 2 Điều 21: “{ALTERED}”", [*evidence, other]) is None


def test_matching_other_clause_does_not_validate_quote(evidence):
    [doc] = evidence
    doc.content += f"\n3. {ALTERED}"
    assert quotation_issue(f"Trích nguyên văn {REF}: “{ALTERED}”", evidence)


def test_later_quote_is_checked_after_valid_quote(evidence):
    text = f"Trích nguyên văn {REF}: “{ORIGINAL}”\n\nTrích nguyên văn {REF}: “{ALTERED}”"
    assert quotation_issue(text, evidence)


def test_unlabelled_partial_evidence_does_not_confirm_clause_is_present():
    assert quotation_issue(
        f"Trích nguyên văn {REF}: “{ALTERED}”", [article(ORIGINAL)]
    ) is None

def test_wrong_article_quote_is_rejected(evidence):
    assert quotation_issue(f"Nguyên văn Điều 21 BLDS 2015: “{ALTERED}”", evidence)


def test_multiline_quote_and_repeated_whitespace(evidence):
    wrapped = ORIGINAL.replace("do người", "\ndo người")
    assert quotation_issue(f"Trích   nguyên văn {REF}: “{wrapped}”", evidence) is None
    assert quotation_issue(f"Trích   nguyên văn {REF}: “{wrapped.replace('sáu', 'bảy')}”", evidence)


@pytest.mark.parametrize("content", [
    "Khoản 2. Giao dịch dân sự của người chưa đủ sáu tuổi [...]",
    "Khoản 2. Giao dịch dân sự của người chưa đủ sáu tuổi do người",
])
def test_incomplete_passage_does_not_support_a_negative_finding(content):
    assert quotation_issue(f"Trích nguyên văn {REF}: “{ALTERED}”", [article(content)]) is None


def test_different_version_or_unidentified_law_never_uses_conflicting_evidence(evidence):
    other = article(ORIGINAL, law_code="LDD2024", law_name="Luật Đất đai 2024")
    for label in ("BLDS 2024", "Bộ luật chưa có trong corpus", "XYZ2015", "BLDS 2015 và BLHS 2015"):
        text = f"Trích nguyên văn Điều 21 {label}: “{ALTERED}”"
        assert quotation_issue(text, [*evidence, other]) is None


def test_clause_excerpt_cannot_disprove_article_quotation():
    evidence = [article(f"Khoản 2. {ORIGINAL}")]
    assert quotation_issue(f"Nguyên văn Điều 21 BLDS 2015: “{ALTERED}”", evidence) is None
    assert quotation_issue(f"Nguyên văn {REF}: “{ALTERED}”", evidence)


def test_explicit_example_heading_with_following_quote_is_ignored(evidence):
    text = f"Ví dụ trong đề bài:\n\nTrích nguyên văn {REF}: “{ALTERED}”"
    assert quotation_issue(text, evidence) is None


@pytest.mark.parametrize("label", [
    "BLDS2015, Điều 156",
    "Điều 156 BLDS 2015",
    "Bộ luật Dân sự năm 2015, khoản 1 Điều 156",
    "Điều 156 của Bộ luật Dân sự 2015",
    "Theo Điều 156 BLDS 2015",
    "Điều 156",
])
def test_reference_label_flags_literal_quote_from_different_article(label, limitation_evidence):
    issue = quotation_issue(f'- **{label}:** "{LIMITATION}"', limitation_evidence)
    assert issue and "Điều 156" in issue


LIMITATION = "Tòa án chỉ áp dụng quy định về thời hiệu theo yêu cầu áp dụng thời hiệu của một bên hoặc các bên."
UNCOUNTED = "Thời gian xảy ra sự kiện bất khả kháng không tính vào thời hiệu khởi kiện vụ án dân sự."


@pytest.fixture
def limitation_evidence():
    return [
        article(f"1. Thời hiệu là thời hạn do luật quy định.\n2. {LIMITATION}", number=149),
        article(f"1. {UNCOUNTED}", number=156),
    ]


@pytest.mark.parametrize("text", [
    f'- **Điều 149 BLDS 2015:** "{LIMITATION}"',
    f'- **BLDS2015, Điều 156:** "{UNCOUNTED}"',
    f'- **Điều 156 Bộ luật Dân sự 2005:** "{LIMITATION}"',
    f'- **Điều 156 BLDS2015 và BLHS2015:** "{LIMITATION}"',
    f'- **Điều 156 BLDS 2015, điểm a:** "{LIMITATION}"',
    f'Ví dụ:\n\n- **Điều 156 BLDS 2015:** "{LIMITATION}"',
    f'- **Điều 156 BLDS 2015:** "{LIMITATION}" là sai.',
    f'- **Điều 156 BLDS 2015:** Điều luật liệt kê thời gian không tính vào thời hiệu.',
    f'- **Điều 156 BLDS 2015 áp dụng ra sao:** "{LIMITATION}" là giả thiết.',
    f'- **Điều 156 BLDS 2015 và ngữ cảnh:** "{LIMITATION}"',
    f'- **Điều 156 Bộ luật An toàn lao động 2019:** "{LIMITATION}"',
    f'- **Điều 156:** "{LIMITATION}"?',
    '- **Điều 156 BLDS 2015:** “thời hiệu”',
])
def test_reference_label_avoids_matching_paraphrases_or_conflicting_sources(text, limitation_evidence):
    assert quotation_issue(text, limitation_evidence) is None


def test_reference_label_with_partial_or_ambiguous_evidence(limitation_evidence):
    target = '- **Điều 156:** "' + LIMITATION + '"'
    partial = article(f"Khoản 1. {UNCOUNTED} […]", number=156)
    other_law = article(UNCOUNTED, number=156, law_code="BLHS2015", law_name="Bộ luật Hình sự 2015")
    assert quotation_issue(target, [limitation_evidence[0], partial]) is None
    assert quotation_issue(target, [*limitation_evidence, other_law]) is None


def test_reference_label_override_requires_more_than_a_short_unmatched_phrase(limitation_evidence):
    text = '- **BLDS2015, Điều 156:** “Căn cứ yêu cầu”'
    assert quotation_issue(text, limitation_evidence) is None
