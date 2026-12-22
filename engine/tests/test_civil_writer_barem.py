from VietLawAssist_Cloud_V2.backend.composition import writer_guidance
from VietLawAssist_Cloud_V2.backend.prompts import ArchetypeMode, _MODE_RUBRICS


def test_inheritance_writer_follows_verified_barem_order():
    policy = _MODE_RUBRICS[ArchetypeMode.CIVIL_INHERIT]
    assert "Bước 3**: Kiểm tra người thừa kế" in policy
    assert "Bước 4**: Chia theo di chúc" in policy


def test_inheritance_writer_requests_the_guarded_conditional_preface():
    guidance = writer_guidance("CIVIL_INHERIT")
    assert "trước Bước 1" in guidance
    assert "Bảng chia dưới đây chỉ áp dụng nếu" in guidance
    assert "toàn bộ các mệnh đề đã đối chiếu" in guidance
    assert "representation_steps ở Bước 4" in guidance
    for other_mode in ("CRIMINAL_AGE", "TRUE_FALSE", "VPPL_ELEMENTS"):
        assert "Bảng chia dưới đây chỉ áp dụng nếu" not in writer_guidance(other_mode)
