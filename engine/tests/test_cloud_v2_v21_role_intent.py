"""AUTO routing of legal roles when the exercise omits the topic name."""

import pytest

from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.backend.study_scope import classify_strict_scope
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode as Mode


@pytest.mark.parametrize("query", [
    "Bình gửi xe đạp ở bãi thu phí. Xét chủ thể, khách thể, nội dung và sự kiện pháp lý.",
    "Oanh gửi bưu kiện qua hãng vận chuyển. Xét chủ thể, khách thể, nội dung và sự kiện pháp lý.",
    "Phúc ủy quyền cho Thủy nhận tài liệu. Hãy xác định sự kiện pháp lý, nội dung, chủ thể và khách thể.",
    "Nêu khách thể, chủ thể, sự biến pháp lý, quyền và nghĩa vụ của các bên.",
    "Xét chủ thể, khách thể và nội dung của quan hệ gửi giữ xe.",
])
def test_auto_routes_relationship_structure(query):
    assert classify_strict_scope(query).kind == "default"
    assert detect_archetype_mode(query) == Mode.QHPL_STRUCTURE


@pytest.mark.parametrize("query", [
    "Khi người đi xe mở cửa làm người khác ngã, cần phân tích bốn mặt cấu thành nào?",
    "Khi doanh nghiệp giao hàng thiếu khối lượng, cần phân tích bốn mặt cấu thành nào?",
    "Khi người dùng máy khoan vào giờ nghỉ, cần phân tích bốn mặt cấu thành nào?",
    "Xét 4 mặt cấu thành trong vụ việc này.",
    "Hãy nêu bốn mặt cấu thành của hành vi trên. Cho ví dụ.",
])
def test_auto_routes_violation_elements(query):
    assert classify_strict_scope(query).kind == "default"
    assert detect_archetype_mode(query) == Mode.VPPL_ELEMENTS


@pytest.mark.parametrize("query", [
    "Khi giặt áo, bốn mặt cấu thành của máy giặt là gì?",
    "Hãy liệt kê bốn mặt cấu thành của bộ truyền động.",
    "Hướng dẫn lập trình Python rồi phân tích bốn mặt cấu thành của một biểu thức.",
])
def test_counted_components_of_unrelated_subjects_stay_outside_scope(query):
    assert classify_strict_scope(query).kind == "off_topic"
    assert detect_archetype_mode(query) == Mode.FREE_CHAT


@pytest.mark.parametrize(("query", "expected"), [
    ("Nhận định đúng hay sai? Mọi vi phạm đều phải xác định bốn mặt cấu thành.", Mode.TRUE_FALSE),
    ("Nhận định đúng hay sai? Chỉ có một chủ thể, khách thể, nội dung và sự kiện pháp lý.", Mode.TRUE_FALSE),
    ("Phân tích giả định, quy định và chế tài của Điều 16 BLDS 2015.", Mode.QPPL_STRUCTURE),
    ("So sánh chủ thể, khách thể, nội dung và sự kiện pháp lý của hai quan hệ.", Mode.GENERAL_THEORY),
    ("Phân tích chủ thể, khách thể, nội dung của tác phẩm văn học.", Mode.FREE_CHAT),
])
def test_existing_exercise_precedence_and_modes(query, expected):
    assert detect_archetype_mode(query) == expected
    assert detect_archetype_mode(query, "FREE_CHAT") == Mode.FREE_CHAT
