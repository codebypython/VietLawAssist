"""Exercise ambiguous VPPL fault labels through both Portal review paths."""
import pytest

from VietLawAssist_Cloud_V2.backend import model_review, v3_chat


REFERENCE = """**Phần 1. Xác định vi phạm**
**Phần 2. Phân tích cấu thành**
- **Khách quan** A không thực hiện nghĩa vụ.
- **Chủ quan**
{fault}
- **Chủ thể** A.
- **Khách thể** Trật tự quản lý.
**Phần 3. Xác định loại vi phạm**
{extra}"""


def _issue(path, fault, extra=""):
    draft = REFERENCE.format(fault=fault, extra=extra)
    if path == "barem":
        return v3_chat.rubric_issue("VPPL_ELEMENTS", draft)
    return model_review.review_draft(
        mode="VPPL_ELEMENTS", question="Phân tích cấu thành vi phạm.",
        draft=draft, reference=REFERENCE.format(
            fault="Lý trí — A biết. Ý chí — A vẫn chấp nhận.", extra="",
        ), anchor=None,
    )


@pytest.mark.parametrize("path", ["barem", "reference"])
@pytest.mark.parametrize(("fault", "extra"), [
    ("Cần phân tích lý trí và ý chí.", ""),
    ("Về mặt lý trí và về ý chí, điều này thể hiện lỗi.", ""),
    ("Xét lý trí và ý chí, A không thực hiện nghĩa vụ.", ""),
    ("Lý trí (1). Ý chí (2).", ""),
    ("Lý trí: Sẽ bổ sung sau. Ý chí: Có thể trình bày sau.", ""),
    ("Lý trí: A biết trước hậu quả. Ý chí: Xem lý trí.", ""),
    ("Lý trí: A biết trước hậu quả. Ý chí: Như trên.", ""),
    ("Lý trí và ý chí: A biết trước hậu quả.", ""),
    ("Cần đánh giá lại yếu tố lỗi.", "Lý trí: A biết trước hậu quả. Ý chí: A đã chấp nhận."),
    ("Về lý trí, A biết việc giữ hàng quá hạn.", "Ý chí: A muốn hậu quả xảy ra."),
    ("Về lý trí của A. Xét về ý chí của A.", ""),
    ("Lý trí. Ý chí.\n**Hình thức lỗi**: Cố ý.", ""),
    ("Nhận thức và thái độ của A cần được xác định (lý trí, ý chí).", ""),
    ("Lý trí: Theo đề. Ý chí: Căn cứ đề.", ""),
])
def test_labels_do_not_replace_separate_analysis(path, fault, extra):
    assert model_review.VPPL_FAULT_REPAIR_GUIDANCE in _issue(path, fault, extra)


@pytest.mark.parametrize("path", ["barem", "reference"])
@pytest.mark.parametrize("fault", [
    "Việc A biết trước hậu quả thể hiện mặt lý trí của A. Sự chấp nhận hậu quả của A thuộc mặt ý chí.",
    "Xét lý trí, A chưa từng thấy cảnh báo; xét ý chí, A không muốn gây ra hậu quả.",
    "Về lý trí, A biết hạn giao vật tư, còn về ý chí, A chủ động giữ hàng.",
    "Lý trí: A biết đã quá hạn, còn ý chí: A chủ động giữ hàng vì chờ giá tăng.",
    "A hiểu hệ quả nên xét về lý trí, A đã biết rủi ro. Xét về ý chí, A tin có thể ngăn thiệt hại.",
    "Xét về lý trí của A, A hiểu rõ rủi ro. Xét về ý chí của A, A không mong muốn gây thiệt hại.",
    "Lý trí của A — không thể nhận thức khi bất tỉnh. Ý chí của A — không thể điều khiển hành vi.",
    "Lý trí: Chưa rõ A có thấy cảnh báo. Ý chí: Chưa đủ dữ kiện về thái độ của A đối với hậu quả.",
    "Lý trí — Biết lịch trực. Ý chí — Chủ động rời vị trí.",
    "Lý trí: A biết phải giao đúng hạn. Ý chí: A không muốn giao đúng hạn.\n**Hình thức lỗi**: Cố ý.",
])
def test_accepts_separate_analysis_in_varied_form(path, fault):
    assert _issue(path, fault) is None
