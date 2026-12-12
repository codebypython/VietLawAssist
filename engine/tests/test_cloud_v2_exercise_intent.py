"""Check AUTO on exercise instructions that don't mention a category name."""
import pytest

from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode


@pytest.mark.parametrize("query,expected", [
    ("Phân tích ba bộ phận của quy phạm liên quan đến chia di sản.", "QPPL_STRUCTURE"),
    ("Nêu từng bộ phận của quy phạm pháp luật này.", "QPPL_STRUCTURE"),
    ("Tách giả định, quy định và hậu quả pháp lý trong quy phạm đã cho.", "QPPL_STRUCTURE"),
    ("Xác định chủ thể, nội dung và khách thể của quan hệ thuê xe đạp.", "QHPL_STRUCTURE"),
    ("Phân tích quyền và nghĩa vụ, khách thể và chủ thể trong quan hệ giữa hai bên.", "QHPL_STRUCTURE"),
    ("Nêu chủ thể, khách thể và các quyền, nghĩa vụ tương ứng trong hợp đồng thuê.", "QHPL_STRUCTURE"),
    ("Dựa vào lý luận về nhà nước, giải thích vì sao cần phân chia quyền lực.", "GENERAL_THEORY"),
    ("Theo BLDS, hãy giải thích ý nghĩa của thời điểm giao hàng.", "GENERAL_THEORY"),
    ("Phân tích cấu thành vi phạm pháp luật, gồm cả chủ thể, khách thể và nội dung của lỗi.", "VPPL_ELEMENTS"),
    ("So sánh chủ thể, nội dung và khách thể giữa hai quan hệ.", "GENERAL_THEORY"),
    ("Hãy tính phần được chia của vợ, di sản 450 triệu. Chia di sản.", "CIVIL_INHERIT"),
    ("Xác định ba bộ phận của cơ quan hành chính theo ví dụ.", "FREE_CHAT"),
    ("Xin giải thích ngắn gọn Điều 20 Bộ luật Dân sự.", "FREE_CHAT"),
    ("Phân tích chủ thể, nội dung và khách thể của tác phẩm văn học.", "FREE_CHAT"),
    ("Mình nhờ bạn giải thích vì sao bầu trời màu xanh.", "FREE_CHAT"),
    ("Nhận định sau đúng hay sai? Mọi quy phạm đều có ba bộ phận trong cùng một điều.", "TRUE_FALSE"),
])
def test_auto_matches_operation_and_legal_context(query, expected):
    assert detect_archetype_mode(query) == ArchetypeMode(expected)
    assert detect_archetype_mode(query, "FREE_CHAT") == ArchetypeMode.FREE_CHAT
