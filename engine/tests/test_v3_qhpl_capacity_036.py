"""Ground statements about parties and the remedies for wrong-kind delivery."""
import pytest

from VietLawAssist_Cloud_V2.backend.qhpl_analysis import qhpl_draft_issue
from engine.tests.test_v3_chat import body, db, server


GIFT = (
    "Hương tặng Tín mấy quyển sách thường và Tín đã nhận. "
    "Nêu sự kiện pháp lý và chủ thể trong giao dịch."
)
SALE = (
    "Minh mua 4 chai nước cam, người giao đem 4 chai nước táo. "
    "Hợp đồng ghi đúng loại hàng và Minh chưa đồng ý thay. "
    "Minh có những lựa chọn nào?"
)


@pytest.mark.parametrize(("question", "draft"), [
    (GIFT, "**Hương**: Có đầy đủ năng lực hành vi dân sự."),
    (GIFT, "Tín là người trưởng thành, trên mười tám tuổi."),
    (GIFT, "Cả hai bên đều đã đủ 18 tuổi."),
    (GIFT, "Hương và Tín đều là người thành niên."),
    (GIFT, "Bên được tặng cho là cá nhân có năng lực pháp luật và năng lực hành vi dân sự đầy đủ."),
    (GIFT, "- **Tín**:\n  - **Năng lực hành vi**: Đủ 18 tuổi, có khả năng nhận thức."),
    (GIFT, "Hương là bên tặng cho, có năng lực hành vi dân sự đầy đủ."),
    (GIFT, "Khác với Tín, Hương vừa đủ 18 tuổi."),
    (GIFT, "Tín là bên nhận, Hương có năng lực hành vi dân sự đầy đủ."),
    (GIFT.replace("Tín đã nhận", "Tín 17 tuổi đã nhận"),
     "Tín đã đủ 18 tuổi."),
    (GIFT.replace("Tín đã nhận", "Tín 19 tuổi đã nhận"),
     "Hương 19 tuổi."),
    (GIFT.replace("Tín đã nhận", "Tín có đầy đủ năng lực hành vi dân sự và đã nhận"),
     "Hương có đầy đủ năng lực hành vi dân sự."),
])
def test_rejects_unsupported_age_or_capacity_for_case_parties(question, draft):
    assert "độ tuổi" in (qhpl_draft_issue(question, draft) or "")


@pytest.mark.parametrize(("question", "draft"), [
    (GIFT, "Hương là bên tặng cho và Tín là bên được tặng cho."),
    (GIFT, "Nếu Tín đã đủ 18 tuổi và không thuộc ngoại lệ luật định thì có năng lực hành vi dân sự đầy đủ."),
    (GIFT, "Không thể xác định Tín đã đủ 18 tuổi từ dữ kiện đã cho."),
    (GIFT, "Đề không nêu Hương có năng lực hành vi dân sự đầy đủ hay không."),
    (GIFT, "Theo Điều 20, người từ đủ mười tám tuổi trở lên là người thành niên."),
    (GIFT, "Theo Điều 117, các bên cần có năng lực hành vi dân sự phù hợp với giao dịch."),
    (GIFT, "Bên được tặng cho có thể là người chưa thành niên."),
    (GIFT, "Hương nhận lại sách sau nhiều năm, khi món đồ đã mười tám tuổi."),
    (GIFT, "Sau khi nêu ví dụ chung, Hương có thể là người đã đủ 18 tuổi."),
    (GIFT.replace("Hương tặng", "Hương 19 tuổi tặng"), "Hương đã đủ mười tám tuổi."),
    (GIFT.replace("Tín đã nhận", "Tín 19 tuổi đã nhận"), "Tín 19 tuổi và là người thành niên."),
    (GIFT.replace("Tín đã nhận", "Tín 17 tuổi đã nhận"), "Tín 17 tuổi."),
    (GIFT.replace("Tín đã nhận", "Tín có đầy đủ năng lực hành vi dân sự và đã nhận"),
     "Tín có năng lực hành vi dân sự đầy đủ."),
    (GIFT.replace("Tín đã nhận", "Tín 19 tuổi đã nhận"),
     "Hương và Tín nhận quà. Xét theo giả định Tín đã đủ 18 tuổi thì Tín là người thành niên."),
    ("Bên mua 21 tuổi đã giao đủ tiền. Nêu chủ thể.", "Bên mua đã đủ 18 tuổi."),
])
def test_accepts_stated_facts_and_general_conditions(question, draft):
    assert qhpl_draft_issue(question, draft) is None


@pytest.mark.parametrize("draft", [
    "Minh có quyền yêu cầu người bán giao đúng chủng loại hoặc hủy bỏ hợp đồng và yêu cầu bồi thường.",
    "Bên mua có thể hủy hợp đồng vì bên bán giao hàng sai chủng loại.",
    "Giao sai chủng loại đương nhiên hủy bỏ hợp đồng.",
    "Bên mua có quyền hủy bỏ hợp đồng theo Điều 439 BLDS 2015.",
    "Bên mua có quyền hủy hợp đồng. Nếu sai chủng loại làm bên mua không đạt được mục đích giao kết thì có thể yêu cầu bồi thường.",
    "Chỉ cần giao sai chủng loại, bên mua được quyền hủy bỏ hợp đồng.",
])
def test_rejects_cancellation_without_statutory_condition(draft):
    assert "Điều 439" in (qhpl_draft_issue(SALE, draft) or "")


@pytest.mark.parametrize(("question", "draft"), [
    (SALE, "Nếu việc giao sai làm Minh không đạt được mục đích giao kết, Minh có quyền hủy bỏ hợp đồng."),
    (SALE, "Minh có thể hủy bỏ hợp đồng nếu giao sai làm không đạt mục đích giao kết hợp đồng."),
    (SALE, "Minh có thể yêu cầu giao đúng loại đã thỏa thuận. Quyền hủy bỏ chỉ phát sinh khi việc giao sai làm Minh không đạt được mục đích giao kết."),
    (SALE, "Chưa đủ dữ kiện để kết luận Minh có quyền hủy bỏ hợp đồng."),
    (SALE, "Minh không có quyền hủy bỏ hợp đồng chỉ vì hàng sai chủng loại."),
    (SALE, "Điều 439 quy định về quyền hủy bỏ hợp đồng."),
    (SALE, "Việc hủy bỏ hợp đồng cần được xem xét riêng."),
    (SALE, "Không thể tự động hủy bỏ hợp đồng chỉ vì sai chủng loại."),
    (SALE, "Minh có quyền hủy bỏ hợp đồng với điều kiện việc giao sai khiến Minh không đạt được mục đích giao kết."),
    (SALE.replace("Minh có", "Giao sai chủng loại làm Minh không đạt được mục đích giao kết. Minh có"),
     "Minh có quyền hủy bỏ hợp đồng."),
    ("Sơn thuê loa. Người cho thuê không giao tài sản đúng hạn. Phân tích quan hệ.",
     "Sơn có quyền hủy bỏ hợp đồng."),
])
def test_keeps_cancellation_with_a_proved_or_stated_condition(question, draft):
    assert qhpl_draft_issue(question, draft) is None


def test_repair_feedback_includes_both_defects():
    draft = "Minh đủ 18 tuổi. Bên mua có quyền hủy bỏ hợp đồng và yêu cầu bồi thường."
    issue = qhpl_draft_issue(SALE, draft) or ""
    assert "độ tuổi" in issue and "Điều 439" in issue


def test_chat_requests_single_repair_for_unproved_parties_and_remedies(server):
    client, worker = server
    grounded = (
        "**Sự kiện pháp lý:** Thỏa thuận mua bán đã xác lập quan hệ giữa bên mua Minh và bên bán. "
        "Theo Điều 430 BLDS 2015, bên bán chuyển quyền sở hữu và bên mua trả tiền.\n\n"
        "**Chủ thể:** Minh là bên mua. Bên bán là người giao kết hợp đồng mua bán với Minh.\n\n"
        "**Nội dung:** Bên bán có nghĩa vụ giao đúng loại hàng. Theo Điều 439 BLDS 2015, "
        "Minh có quyền chấp nhận hàng thay thế "
        "và thỏa thuận lại giá, hoặc yêu cầu giao đúng chủng loại và bồi thường thiệt hại. "
        "Minh chỉ được hủy bỏ hợp đồng nếu việc giao sai khiến Minh không đạt được mục đích giao kết.\n\n"
        "**Khách thể:** Lợi ích của Minh là nhận đúng hàng và lợi ích của bên bán là nhận tiền."
    )
    worker.drafts = [
        grounded + "\n\nMinh đã đủ 18 tuổi. Minh có quyền hủy bỏ hợp đồng vì người bán giao hàng sai.",
        grounded,
    ]
    question = (
        "Minh mua 4 chai nước cam, người bán đã giao 4 chai nước táo. "
        "Hợp đồng mua bán có hiệu lực. Người bán giao sai chủng loại, Minh chưa đồng ý thay "
        "và yêu cầu giao đúng chủng loại để tiếp tục hợp đồng. "
        "Phân tích quan hệ pháp luật, đối chiếu Điều 430 và 439 BLDS 2015."
    )
    resp = client.post("/api/v1/chat", json=body(question, as_of="2026-12-14"))
    assert resp.status_code == 200, resp.text[:600]
    assert len(worker.calls) == 2
    feedback = "\n".join(msg["content"] for msg in worker.calls[1])
    assert "Chỉ nêu độ tuổi" in feedback, worker.calls[1][-1]["content"][-700:]
    assert "khoản 3 Điều 439" in feedback
    assert "Minh đã đủ 18 tuổi" not in resp.json()["answer"]
    assert resp.json()["answer"] == grounded, resp.json()
