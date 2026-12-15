"""Disallow unsupported juridical-person claims from party labels or contract provisions."""
import pytest

from VietLawAssist_Cloud_V2.backend.qhpl_analysis import qhpl_draft_issue

QUESTION = "Một trung tâm giao phòng học cho nhóm sinh viên trong sáu buổi có trả tiền. Phân tích quan hệ này."


@pytest.mark.parametrize("claim", [
    "Bên cho thuê là trung tâm giao phòng. Có tư cách pháp nhân theo Điều 472 BLDS 2015.",
    "Trung tâm là một pháp nhân vì đã ký hợp đồng cho thuê.",
    "Nhóm sinh viên là pháp nhân.",
    "Bên cho thuê có tư cách pháp nhân theo Điều 472 Bộ luật Dân sự.",
    "Theo Điều 472 BLDS, trung tâm có tư cách pháp nhân.",
    "Trung tâm là pháp nhân theo Điều 74 BLDS.",
    "Bên thuê là nhóm sinh viên. Có tư cách pháp nhân.",
])
def test_rental_contract_does_not_establish_legal_personhood(claim):
    assert "pháp nhân" in (qhpl_draft_issue(QUESTION, claim) or "")


@pytest.mark.parametrize("claim", [
    "Trung tâm cho thuê phòng. Chưa đủ dữ kiện để xác định tư cách pháp nhân.",
    "Nếu trung tâm là pháp nhân, cần kiểm tra điều kiện đại diện.",
    "Trung tâm chưa có đủ căn cứ để kết luận là pháp nhân.",
    "Hợp đồng thuê tài sản được quy định ở Điều 472 BLDS 2015.",
    "Căn cứ Điều 74 BLDS 2015 để xem xét các điều kiện công nhận pháp nhân.",
    "Không thể suy ra trung tâm có tư cách pháp nhân từ Điều 472 BLDS.",
    "Nếu đủ điều kiện theo Điều 74, một tổ chức có thể được công nhận là pháp nhân.",
    "Chủ thể là trung tâm và nhóm sinh viên. Cần làm rõ người ký thay.",
])
def test_reservations_and_hypotheses_remain_permitted(claim):
    assert qhpl_draft_issue(QUESTION, claim) is None


def test_personhood_of_one_party_cannot_confer_status_on_the_other():
    facts = "Trung tâm M có tư cách pháp nhân. Trung tâm M cho một nhóm sinh viên thuê phòng học."
    assert not qhpl_draft_issue(facts, "Trung tâm M là pháp nhân theo dữ kiện đề bài.")
    assert qhpl_draft_issue(facts, "Nhóm sinh viên có tư cách pháp nhân.")
    assert qhpl_draft_issue(facts, "Trung tâm M có tư cách pháp nhân theo Điều 472 BLDS.")


def test_distinguish_capacity_from_accepting_obligations():
    facts = "Hai trung tâm thuê thiết bị trả tiền. Chưa rõ tư cách từng bên."
    assert not qhpl_draft_issue(facts, "Các bên có quyền thỏa thuận. Phải kiểm tra tư cách người ký.")
    assert qhpl_draft_issue(facts, "Hai trung tâm đương nhiên là pháp nhân.")
