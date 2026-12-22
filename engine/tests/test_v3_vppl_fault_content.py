"""Reject empty or duplicate VPPL fault items without losing uncertainty conclusions."""
import pytest

from VietLawAssist_Cloud_V2.backend import model_review, v3_chat


REFERENCE = """**Phần 1. Xác định vi phạm**
**Phần 2. Phân tích cấu thành**
- **Khách quan** A không thực hiện nghĩa vụ.
- **Chủ quan**
{fault}
- **Chủ thể** A.
- **Khách thể** Trật tự quản lý.
**Phần 3. Xác định loại vi phạm**"""


def _issue(path, fault):
    draft = REFERENCE.format(fault=fault)
    if path == "barem":
        return v3_chat.rubric_issue("VPPL_ELEMENTS", draft)
    return model_review.review_draft(
        mode="VPPL_ELEMENTS", question="Phân tích cấu thành vi phạm.",
        draft=draft, reference=REFERENCE.format(fault="Lý trí — A biết. Ý chí — A vẫn chấp nhận."),
        anchor=None,
    )


@pytest.mark.parametrize("path", ["barem", "reference"])
@pytest.mark.parametrize("fault", [
    "Lý trí. Ý chí.",
    "Lý trí và ý chí.",
    "Về lý trí; về ý chí.",
    "- **Lý trí**\n- **Ý chí**",
    "- **Lý trí:** …\n- **Ý chí:** —",
    "Lý trí: A đã biết nhưng vẫn thực hiện. Ý chí — A đã biết nhưng vẫn thực hiện!",
    "Lý trí: Chưa đủ dữ kiện.\nÝ chí: Chưa đủ dữ kiện.",
    "Lý trí: A biết nghĩa vụ. Ý chí.",
    "Lý trí.\nÝ chí: A chấp nhận hậu quả.",
])
def test_fault_analysis_rejects_labels_and_repeated_content(path, fault):
    assert model_review.VPPL_FAULT_REPAIR_GUIDANCE in _issue(path, fault)


@pytest.mark.parametrize("path", ["barem", "reference"])
@pytest.mark.parametrize("fault", [
    "Lý trí — A biết mình phải trả tài sản. Ý chí — A vẫn chấp nhận giữ lại quá hạn.",
    "Lý trí — chưa đủ dữ kiện về khả năng nhận thức. Ý chí — chưa đủ dữ kiện về mong muốn hay chấp nhận hậu quả.",
    "Lý trí: A bất tỉnh, không thể nhận thức hành vi. Ý chí: A không thể điều khiển hành vi khi bất tỉnh. Dữ kiện xác lập A không có lỗi.",
    "- **Lý trí**\nA đã thấy trước hậu quả.\n- **Ý chí**\nA tin mình có thể ngăn được hậu quả.",
    "Về lý trí, A đã thấy trước rủi ro. Về ý chí, A tin hậu quả không đến.",
    "Lý trí: Chưa đủ dữ kiện. Đề chưa nêu A có thấy trước hậu quả. Ý chí: Chưa đủ dữ kiện. Đề chưa nói A đã muốn hay chấp nhận hậu quả.",
    "Việc A biết trước hậu quả thể hiện mặt lý trí của A. Sự chấp nhận hậu quả của A thuộc mặt ý chí.",
    "Lý trí — Chưa rõ.\nÝ chí — Không thể suy ra từ hành vi.",
])
def test_fault_analysis_preserves_explanation(path, fault):
    assert _issue(path, fault) is None
