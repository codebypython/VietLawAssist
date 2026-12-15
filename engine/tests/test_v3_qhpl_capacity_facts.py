"""QHPL capacity claims preserve the subject, degree, polarity, and modality."""
import pytest

from VietLawAssist_Cloud_V2.backend.qhpl_analysis import qhpl_draft_issue
from engine.tests.test_v3_chat import body, db, server


GIFT = "An tặng Bình hai cuốn sách. Bình đã nhận sách. Phân tích quan hệ pháp luật."
SALE = "Bên bán giao bút cho bên mua và bên mua đã trả tiền. Phân tích quan hệ pháp luật."


CASES = [
    ("missing-fit", GIFT, "Bình có năng lực hành vi dân sự phù hợp với giao dịch.", True),
    ("explicit-fit", GIFT.replace("Bình đã nhận", "Bình có năng lực hành vi phù hợp với giao dịch và đã nhận"), "Bình có năng lực hành vi dân sự phù hợp với giao dịch.", False),
    ("fit-wrong-party", GIFT.replace("Bình đã nhận", "Bình có năng lực hành vi phù hợp với giao dịch và đã nhận"), "An có năng lực hành vi dân sự phù hợp với giao dịch.", True),
    ("fit-does-not-imply-full", GIFT.replace("Bình đã nhận", "Bình có năng lực hành vi phù hợp với giao dịch và đã nhận"), "Bình có năng lực hành vi dân sự đầy đủ.", True),
    ("renamed-no-age", GIFT.replace("An", "Hồng").replace("Bình", "Đức"), "Hồng và Đức đều đã đủ 18 tuổi.", True),
    ("renamed-known-age", GIFT.replace("An", "Hồng").replace("Bình", "Đức").replace("Đức đã nhận", "Đức 17 tuổi đã nhận"), "Đức 17 tuổi.", False),
    ("swapped-age", GIFT.replace("An tặng", "An 18 tuổi tặng").replace("Bình đã nhận", "Bình 17 tuổi đã nhận"), "An 17 tuổi; Bình 18 tuổi.", True),
    ("role-missing-fit", SALE, "Bên mua đủ năng lực hành vi dân sự để mua bán.", True),
    ("role-fit-given", SALE.replace("bên mua đã trả", "bên mua có năng lực hành vi dân sự phù hợp với giao dịch và đã trả"), "Bên mua đủ năng lực hành vi dân sự để mua bán.", False),
    ("role-strength-missing", SALE, "Bên bán có đủ năng lực hành vi dân sự.", True),
    ("bare-capacity", GIFT, "Bình có năng lực hành vi dân sự.", True),
    ("collective-fit", GIFT, "Hai người có năng lực hành vi dân sự phù hợp.", True),
    ("known-both", GIFT.replace("Bình đã nhận", "An và Bình đều có năng lực hành vi dân sự phù hợp với giao dịch. Bình đã nhận"), "An và Bình có năng lực hành vi phù hợp với giao dịch.", False),
    ("negated-missing", GIFT, "Bình không có năng lực hành vi dân sự phù hợp với giao dịch.", True),
    ("negated-given", GIFT.replace("Bình đã nhận", "Bình không có năng lực hành vi dân sự phù hợp với giao dịch. Bình đã nhận"), "Bình không có năng lực hành vi dân sự phù hợp với giao dịch.", False),
    ("no-unsupported-polarity", GIFT.replace("Bình đã nhận", "Bình không có năng lực hành vi dân sự phù hợp với giao dịch. Bình đã nhận"), "Bình có năng lực hành vi dân sự phù hợp với giao dịch.", True),
    ("condition-permission", GIFT, "Nếu Bình có năng lực hành vi dân sự phù hợp với giao dịch thì có thể tự mình giao kết.", False),
    ("condition-does-not-prove", GIFT.replace("Bình đã nhận", "Nếu Bình có năng lực hành vi dân sự phù hợp với giao dịch thì Bình có thể tự mình nhận. Bình đã nhận"), "Bình có năng lực hành vi dân sự phù hợp với giao dịch.", True),
    ("condition-scoped-subject", GIFT, "Nếu An đã thành niên, Bình có năng lực hành vi dân sự phù hợp với giao dịch.", False),
    ("conditional-later-clause", GIFT, "Bình có năng lực hành vi dân sự phù hợp với giao dịch nếu các điều kiện luật định được đáp ứng.", False),
    ("conditional-irrelevant-later", GIFT, "Bình đủ 18 tuổi và có năng lực hành vi dân sự phù hợp với giao dịch. Nếu tranh chấp phát sinh thì có thể hòa giải.", True),
    ("conditional-precondition-general", GIFT, "Theo Điều 117, các bên phải có năng lực hành vi dân sự phù hợp với giao dịch.", False),
    ("requirement-label", GIFT, "Bình cần có năng lực hành vi dân sự phù hợp để tự mình giao dịch.", False),
    ("unresolved", GIFT, "Chưa đủ dữ kiện để kết luận Bình có năng lực hành vi dân sự phù hợp với giao dịch.", False),
    ("not-yet-established", GIFT, "Bình chưa được xác định có năng lực hành vi dân sự phù hợp với giao dịch.", False),
    ("unknown-age-and-capacity", GIFT, "Bình chưa rõ bao nhiêu tuổi và chưa thể xác định Bình có năng lực hành vi dân sự phù hợp với giao dịch.", False),
    ("scope-next-predicate", GIFT, "Bình chưa rõ tuổi, có năng lực hành vi dân sự phù hợp với giao dịch.", True),
    ("single-party-mixed", GIFT, "An là bên tặng cho, không rõ Bình bao nhiêu tuổi. An có năng lực hành vi dân sự phù hợp với giao dịch.", True),
    ("role-block-fit", SALE, "Bên mua:\n- Năng lực hành vi dân sự: Phù hợp với giao dịch.", True),
    ("role-block-unknown", SALE, "Bên mua:\n- Năng lực hành vi dân sự: Chưa đủ dữ kiện để kết luận.", False),
    ("role-block-primary", GIFT, "Bình: Có đủ năng lực hành vi dân sự.", True),
    ("condition-while-asserting", GIFT, "Bình đủ 18 tuổi. Khi có thông tin bổ sung về năng lực hành vi dân sự, đánh giá lại hiệu lực.", True),
    ("age-no-false-source", GIFT, "Bình có đủ năng lực hành vi dân sự vì đã nhận sách.", True),
    ("age-zero", GIFT, "Bình 0 tuổi.", True),
    ("combined-star-roles", GIFT, "An và Bình đều có năng lực pháp luật và hành vi dân sự phù hợp.", True),
    ("combined-qualifier", GIFT, "Bình: Có năng lực pháp luật dân sự (người lớn) và năng lực hành vi dân sự (nhận sách) phù hợp với giao dịch.", True),
    ("causal-claim", GIFT, "Vì Bình có năng lực hành vi dân sự phù hợp, việc nhận sách hợp lệ.", True),
    ("explicit-condition", GIFT, "Bình có năng lực hành vi dân sự phù hợp với giao dịch với điều kiện đáp ứng yêu cầu luật định.", False),
    ("fact-attribution", GIFT, "Theo đề, Bình có năng lực hành vi dân sự phù hợp với giao dịch.", True),
    ("conditional-fitness-alone", GIFT, "Bình đủ 18 tuổi và có năng lực hành vi dân sự phù hợp nếu không thuộc trường hợp ngoại lệ.", True),
    ("lawful-caveated-full", GIFT.replace("Bình đã nhận", "Bình 18 tuổi đã nhận"), "Bình có năng lực hành vi dân sự đầy đủ, trừ khi thuộc trường hợp hạn chế.", False),
    ("negative-age-unsupported", GIFT, "Bình không đủ 18 tuổi.", True),
    ("negative-age-equivalent", GIFT.replace("Bình đã nhận", "Bình 16 tuổi đã nhận"), "Bình không đủ 18 tuổi.", False),
    ("third-person", GIFT + " Người làm chứng là Hà.", "Bình 32 tuổi còn An có năng lực hành vi dân sự phù hợp.", True),
]

@pytest.mark.parametrize(("case_id", "question", "draft", "reject"), CASES, ids=[c[0] for c in CASES])
def test_capacity_claims_follow_case_facts(case_id, question, draft, reject):
    issue = qhpl_draft_issue(question, draft)
    assert ("độ tuổi" in (issue or "")) == reject, (case_id, issue)


def test_portal_requests_repair_for_capacity_fitness_claim(server):
    client, worker = server
    question = (
        "Minh mua 4 chai nước cam, người bán đã giao 4 chai nước táo. "
        "Hợp đồng mua bán có hiệu lực. Người bán giao sai chủng loại, Minh chưa đồng ý thay "
        "và yêu cầu giao đúng chủng loại để tiếp tục hợp đồng. "
        "Phân tích quan hệ pháp luật, đối chiếu Điều 430 và 439 BLDS 2015."
    )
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
    worker.drafts = [grounded + "\nMinh có năng lực hành vi dân sự phù hợp với giao dịch.", grounded]
    response = client.post("/api/v1/chat", json=body(question, as_of="2026-12-14"))
    assert response.status_code == 200, response.text
    assert len(worker.calls) == 2
    assert "Chỉ nêu độ tuổi" in worker.calls[1][-1]["content"]
    assert response.json()["provenance"]["answer_source"] == "llm_repaired"
    assert response.json()["answer"] == grounded
