import pytest

from VietLawAssist_Cloud_V2.backend.academic_attribution import academic_attribution_issue
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc


PACKED = RetrievedDoc(
    doc_id="F-LEARNING:section:2.3",
    doc_type="textbook",
    source_doc="Giáo trình Pháp luật Đại cương",
    title="Năng lực hành vi dân sự",
    chapter="Quan hệ pháp luật",
    content="Năng lực hành vi là khả năng xác lập và thực hiện quyền, nghĩa vụ.",
)


@pytest.mark.parametrize("draft", [
    "Căn cứ vào điều luật và giáo trình luật thương mại, hợp đồng có hiệu lực.",
    "Theo **Giáo trình Luật ngân hàng**, nghĩa vụ này phát sinh.",
    "Căn cứ Điều 1, giáo trình Luật ngân hàng và học liệu kèm theo, nghĩa vụ này phát sinh.",
    "Theo «Giáo trình Luật ngân hàng», nghĩa vụ này phát sinh.",
    "Giáo trình Luật ngân hàng cho rằng đây là nghĩa vụ dân sự.",
    "**Nguồn tham khảo:** Giáo trình Luật ngân hàng.",
    "Theo Giáo trình Pháp luật Đại cương và Giáo trình Luật ngân hàng, nghĩa vụ này phát sinh.",
    "Theo Giáo trình Pháp luật Đại cương của Nguyễn An, nghĩa vụ này phát sinh.",
    "Theo giáo trình, quyền phải được thực hiện đúng thời hạn.",
])
def test_rejects_attribution_to_academic_source_absent_from_prompt(draft):
    evidence = [PACKED] if draft != "Theo giáo trình, quyền phải được thực hiện đúng thời hạn." else []
    issue = academic_attribution_issue(draft, evidence)
    assert issue and "mã học liệu" in issue


@pytest.mark.parametrize("draft", [
    "Theo **Giáo trình Pháp luật Đại cương**, chủ thể có năng lực hành vi.",
    "Theo học liệu «Năng lực hành vi dân sự» [F-LEARNING:section:2.3], chủ thể có năng lực hành vi.",
    "Theo đoạn học liệu đã cung cấp, chủ thể có năng lực hành vi.",
    "Theo Giáo trình Pháp luật Đại cương và Điều 20 BLDS, chủ thể có năng lực hành vi.",
    "**Nguồn:** Giáo trình Pháp luật Đại cương.",
])
def test_allows_attribution_to_study_evidence_or_its_exact_title(draft):
    assert academic_attribution_issue(draft, [PACKED]) is None


@pytest.mark.parametrize("draft", [
    "Tình huống xảy ra tại Trường Đại học Luật trong giờ học Pháp luật đại cương.",
    "Theo Luật Hôn nhân và Gia đình, hai bên có các quyền tương ứng.",
    "Theo Nguyễn An, người làm chứng trong tình huống, giao dịch diễn ra vào sáng thứ Hai.",
    "Sinh viên có thể đọc giáo trình luật thương mại để củng cố kiến thức.",
    "Giáo trình là một loại tài liệu học tập.",
    "Theo tài liệu của cơ quan điều tra, An ký giấy nhận tiền.",
    "Theo đề bài, giáo trình là tài sản được chuyển giao.",
    "Chưa thể trích từ Giáo trình Luật ngân hàng vì chưa có đoạn trích.",
    "Theo Giáo trình Luật ngân hàng thì điều này có đúng không?",
    "Không có căn cứ để kết luận theo Giáo trình Luật ngân hàng.",
])
def test_ordinary_context_does_not_assert_academic_authority(draft):
    assert academic_attribution_issue(draft, []) is None


@pytest.mark.parametrize("sources", [
    [PACKED.model_copy(update={"content": " "})],
    [PACKED.model_copy(update={"doc_type": "article"})],
])
def test_title_requires_nonempty_packed_academic_passage(sources):
    assert academic_attribution_issue("Theo Giáo trình Pháp luật Đại cương, kết luận được xác định.", sources)



def test_allows_full_source_identity_in_packed_title():
    edition = PACKED.model_copy(update={
        "title": "Giáo trình Lý luận, Pháp luật",
        "source_doc": "textbook_catalog",
    })
    assert academic_attribution_issue("Theo «Giáo trình Lý luận, Pháp luật», đây là nghĩa vụ.", [edition]) is None
