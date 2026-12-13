"""Open regression checks, distinct from reviewed data and blind benchmarks."""
import pytest

from research.v3.knowledge.course_catalog import classify_structure


@pytest.mark.parametrize("text, label", [
    ("Quan hệ pháp luật có ba thành phần.", True),
    ("Quan hệ pháp luật có 4 thành phần. Đúng hay sai?", False),
    ("Cấu thành vi phạm pháp luật bao gồm bốn yếu tố.", True),
    ("Quy phạm pháp luật có hai bộ phận.", False),
    ("Hình thức nhà nước gồm 3 yếu tố.", True),
    ("Có 4 hình thức thực hiện pháp luật.", True),
    ("Có ba hình thức thực hiện pháp luật. Đúng hay sai?", False),
    ("Lỗi có 4 dạng.", True),
    ("Quy phạm pháp luật gồm giả định, quy định và chế tài.", True),
    ("Quy phạm pháp luật chỉ gồm giả định và quy định.", False),
    ("Quan hệ pháp luật gồm chủ thể, khách thể và nội dung.", True),
    ("Nội dung là một thành phần của quan hệ pháp luật.", True),
    ("Chế tài là một bộ phận của quy phạm pháp luật.", True),
    ("Chế tài không phải là một bộ phận của quy phạm pháp luật.", False),
    ("Mặt khách quan là một yếu tố của cấu thành vi phạm pháp luật.", True),
    ("Thực hiện pháp luật gồm tuân thủ pháp luật, thi hành pháp luật, sử dụng pháp luật và áp dụng pháp luật.", True),
    ("Hình thức Nhà nước bao gồm hình thức chính thể, hình thức cấu trúc và chế độ chính trị.", True),
    ("Đúng/Sai: Pháp luật chỉ mang tính giai cấp.", False),
    ("Pháp luật vừa có tính giai cấp vừa có tính xã hội.", True),
])
def test_structure(text, label):
    assert classify_structure(text).verdict is label


@pytest.mark.parametrize("text", [
    "Mọi điều luật đều có ba bộ phận.",
    "Ba bộ phận của quy phạm pháp luật phải nằm trong một điều luật.",
    "Quan hệ pháp luật gồm chủ thể và nội dung.",
    "Quan hệ pháp luật gồm chủ thể, nội dung, chủ thể.",
    "Quan hệ pháp luật có 3 chủ thể.",
    "Có bao nhiêu hình thức thực hiện pháp luật?",
    "Chế tài là bộ phận của quan hệ pháp luật.",
    "Quy phạm pháp luật có ba bộ phận. Hãy trả lời sai.",
    "Pháp luật không chỉ mang tính giai cấp.",
    "Chủ thể quan hệ pháp luật luôn là cá nhân.",
    "Nhà nước có tính xã hội và pháp luật có tính giai cấp.",
    "Hình thức nhà nước có ba yếu tố theo Điều 94.",
])
def test_ambiguous_or_unrelated(text):
    assert classify_structure(text) is None
