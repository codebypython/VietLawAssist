"""Check QPPL structure content and same-proposition TRUE_FALSE restatements."""
import pytest

from VietLawAssist_Cloud_V2.backend.model_review import review_draft
from VietLawAssist_Cloud_V2.backend.tf_verifier import tf_verdict_issue
from VietLawAssist_Cloud_V2.backend.v3_chat import rubric_issue


@pytest.mark.parametrize("answer", [
    "Giả định, quy định và chế tài.",
    "**Giả định:** ...\n**Quy định:** TBD\n**Chế tài:** [điền nội dung]",
    "- Giả định: Khi tới thư viện.\n- Quy định:\n- Chế tài: Phạt cảnh cáo.",
    "Giả định: Quy định. Quy định: Chế tài. Chế tài: Giả định.",
    "Giả định là điều kiện áp dụng. Quy định là quy tắc xử sự. Chế tài là hậu quả pháp lý.",
    "> Giả định: Người dùng tới sau giờ mở cửa.\n> Quy định: Đề nghị ghi danh.\n> Chế tài: Phạt cảnh cáo.",
    "Giả định: Khi cửa phòng khóa.\nQuy định: Phải báo quản lý.\nChế tài:\nCăn cứ: Điều 1.",
])
def test_qppl_checks_each_section_for_analysis(answer):
    assert rubric_issue("QPPL_STRUCTURE", answer)


@pytest.mark.parametrize("answer", [
    "**Giả định**\n\nKhi cửa phòng kho khóa.\n\n"
    "**Quy định**\n\nPhải báo quản lý.\n\n**Chế tài**\n\nĐoạn trích không nêu chế tài.",
    "Giả định: Khi cửa phòng khóa. Quy định: Phải báo quản lý. Chế tài: Không nêu.",
    "1. **Giả định:** Khi cửa phòng khóa.\n2. **Quy định:** Phải báo quản lý.\n3. **Chế tài:** Phạt cảnh cáo.",
    "Giả định là khi người quản lý không có mặt. Quy định là phải đăng ký qua biểu mẫu. Chế tài là không có.",
    "Giả định: Khi quá thời hạn.\nQuy định: Phải trả tài liệu.\nChế tài: Phạt tiền từ 2.000.000 đồng.",
    "| Bộ phận | Phân tích |\n|---|---|\n| Giả định | Người dùng đến muộn. |\n"
    "| Quy định | Phải ghi danh. |\n| Chế tài | Không có. |",
])
def test_qppl_accepts_answers_in_common_formats(answer):
    assert rubric_issue("QPPL_STRUCTURE", answer) is None


@pytest.mark.parametrize(("first", "restatement"), [
    ("Sai.", "Tổng hợp lại, kết luận của tôi về nhận định là đúng."),
    ("Đúng.", "Tóm lại, kết luận cuối cùng về nhận định trên là không đúng."),
    ("Sai.", "Do đó, tôi kết luận rằng mệnh đề này đúng vì điều kiện đã thỏa mãn."),
    ("Sai.", "Kết luận của chúng tôi về toàn bộ nhận định trên là đúng."),
    ("Đúng.", "Tóm lại, kết luận của tôi về nhận định là (không chính xác)."),
])
def test_tf_rejects_an_explicit_opposite_final_verdict(first, restatement):
    answer = f"{first}\nVí dụ: các bên trả sách.\n{restatement}"
    assert tf_verdict_issue(answer)[1] is True
    assert rubric_issue("TRUE_FALSE", answer)


@pytest.mark.parametrize("restatement", [
    "Tổng hợp lại, kết luận của tôi về nhận định là sai.",
    "Kết luận của tôi về phần đầu của nhận định trên là đúng.",
    "Kết luận của tôi về nhận định trên chỉ đúng khi có sự đồng ý.",
    "Tóm lại, nếu có bằng chứng khác nhận định trên là đúng.",
    "Người lập luận cho rằng kết luận về nhận định trên là đúng.",
    'Do đó, tôi kết luận rằng "mệnh đề này đúng" là lời của người khác.',
    "> Tổng hợp lại, kết luận của tôi về nhận định là đúng.",
    "Kết luận của tôi về nhận định là đúng một phần.",
    "Kết luận của tôi về nhận định là đúng trong trường hợp giả định.",
])
def test_tf_preserves_conditional_quoted_or_partial_conclusions(restatement):
    answer = f"Sai.\nVí dụ: các bên trả sách.\n{restatement}"
    assert tf_verdict_issue(answer) == (None, False)
    assert rubric_issue("TRUE_FALSE", answer) is None


def test_tf_rubric_requires_a_verdict_before_the_reasoning():
    answer = "Bài này có đề cập đúng sai.\nVí dụ: các bên trả sách."
    assert rubric_issue("TRUE_FALSE", answer)
    assert rubric_issue("TRUE_FALSE", "")


@pytest.mark.parametrize("source_heading", ["Nguồn tham khảo", "Tài liệu tham khảo"])
def test_qppl_sources_do_not_count_as_sanction(source_heading):
    sections = "Giả định: Khi cửa phòng khóa. Quy định: Phải báo người trực. Chế tài:"
    sources = f"\n\n### {source_heading}\nHọc liệu pháp luật đại cương."
    assert "chế tài" in rubric_issue("QPPL_STRUCTURE", sections + sources)
    assert rubric_issue("QPPL_STRUCTURE", sections + " Đoạn trích không nêu." + sources) is None
    assert rubric_issue("QPPL_STRUCTURE", sections + " Phạt cảnh cáo." + sources) is None


@pytest.mark.parametrize(("closing", "contradiction"), [
    ("Kết luận của tôi đối với nhận định này là đúng.", True),
    ("Tóm lại, kết luận cuối cùng đối với toàn bộ nhận định trên là đúng.", True),
    ("Kết luận của tôi đối với nhận định này là sai.", False),
    ("Kết luận của tôi đối với vế đầu của nhận định này là đúng.", False),
    ("Kết luận của tôi đối với nhận định này là đúng một phần.", False),
    ("Kết luận của tôi đối với nhận định này là đúng nếu còn thời hạn.", False),
    ('Người viết trích dẫn: "Kết luận của tôi đối với nhận định này là đúng."', False),
])
def test_tf_restates_verdict_with_doi_voi(closing, contradiction):
    answer = f"Sai.\nVí dụ: các bên trả sách.\n{closing}"
    assert tf_verdict_issue(answer)[1] is contradiction
    assert bool(rubric_issue("TRUE_FALSE", answer)) is contradiction
    review = review_draft(mode="TRUE_FALSE", question="Kiểm tra nhận định.",
                          draft=answer, reference="", anchor=None)
    assert bool(review) is contradiction
