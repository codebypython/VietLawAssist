"""Require explicit analysis of knowledge and intent in VPPL repairs."""
import unittest

from VietLawAssist_Cloud_V2.backend import model_review, v3_chat


class RubricRecovery(unittest.TestCase):
    def test_vppl_repair_uses_two_distinct_items_and_prohibits_unsupported_fault(self):
        repair = v3_chat.rubric_issue(
            "VPPL_ELEMENTS", "Khách quan. Chủ quan. Chủ thể. Khách thể."
        )
        self.assertIn("Lý trí —", repair)
        self.assertIn("Ý chí —", repair)
        self.assertIn("thấy trước", repair)
        self.assertIn("mong muốn, chấp nhận", repair)
        self.assertIn("chưa đủ dữ kiện", repair)
        self.assertIn("không suy đoán lỗi", repair)
        self.assertIn("không có lỗi", repair)

    def test_keeps_checking_uncovered_components_and_rejects_partial_answer(self):
        repair = v3_chat.rubric_issue("VPPL_ELEMENTS", "Lý trí — không thể nhận thức trước.")
        self.assertIn("khách quan, chủ quan, chủ thể, khách thể, ý chí", repair)
        self.assertIsNotNone(v3_chat.rubric_issue("VPPL_ELEMENTS", "Tiêu đề"))
        self.assertIsNone(v3_chat.rubric_issue(
            "VPPL_ELEMENTS", "Khách quan. Chủ quan. Chủ thể. Khách thể. "
            "Lý trí — chưa đủ dữ kiện về khả năng nhận thức. "
            "Ý chí — chưa đủ dữ kiện về mong muốn hay chấp nhận hậu quả."
        ))

    def test_resolved_reference_gets_same_specific_instruction(self):
        reference = (
            "**Phần 1. Xác định hành vi**\n"
            "**Phần 2. Phân tích cấu thành**\n"
            "Khách quan. Chủ quan. Chủ thể. Khách thể. Lý trí. Ý chí.\n"
            "**Phần 3. Xác định loại vi phạm**"
        )
        reason = model_review.review_draft(
            mode="VPPL_ELEMENTS", question="Phân tích cấu thành.", anchor=None,
            reference=reference, draft=reference.replace("Lý trí. Ý chí.", "Có lỗi.")
        )
        self.assertIn("Lý trí —", reason)
        self.assertIn("Ý chí —", reason)
        self.assertIn("chưa đủ dữ kiện", reason)

    def test_other_modes_remain_unchanged(self):
        self.assertEqual(
            v3_chat.rubric_issue("CRIMINAL_AGE", "Người thực hiện đã đủ mười sáu tuổi."),
            "Cần phân tích rõ Điều 9, Điều 12.",
        )
        self.assertIsNone(v3_chat.rubric_issue("QHPL_STRUCTURE", "Chủ thể, khách thể, quyền, nghĩa vụ."))

if __name__ == "__main__":
    unittest.main()
