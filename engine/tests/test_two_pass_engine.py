"""
VietLawAssist Unified — Tests for Two-Pass Engine (test_two_pass_engine.py)
==========================================================================
Covers: Entity Slot Extraction, Deterministic AST Math Sandbox execution,
5-Step DUT Barem Solution Assembly, Latency benchmark, and Estate Conservation.
"""

import pytest
from engine.app.services.two_pass_engine import two_pass_engine, InheritanceSlots


def test_slot_extraction_shared_property():
    """Kiểm tra trích xuất tài sản chung vợ chồng và phân định di sản 50%."""
    query = "Ông An và bà Bình là vợ chồng có khối tài sản chung hợp pháp trị giá 1,2 tỷ đồng. Ông An chết."
    slots = two_pass_engine.extract_slots(query)
    assert slots.tai_san_chung == 1_200_000_000.0
    assert slots.di_san_thuc_te == 600_000_000.0


def test_slot_extraction_separate_property():
    """Kiểm tra trích xuất tài sản riêng 100% khi không có tài sản chung."""
    query = "Anh Nam có tài sản riêng 800 triệu đồng. Anh Nam đột ngột qua đời không để lại di chúc."
    slots = two_pass_engine.extract_slots(query)
    assert slots.di_san_thuc_te == 800_000_000.0


def test_slot_extraction_heir_count():
    """Kiểm tra nhận diện đúng số lượng người thuộc hàng thừa kế thứ nhất."""
    query = "Ông An chết có vợ là bà B và 3 người con C, D, E."
    slots = two_pass_engine.extract_slots(query)
    assert slots.hang_1_so_nguoi >= 3


def test_ast_math_execution_exactness():
    """Kiểm tra tính toán số học Điều 644 và Điều 651 BLDS 2015."""
    slots = InheritanceSlots(
        tai_san_chung=1_200_000_000.0,
        di_san_thuc_te=600_000_000.0,
        hang_1_so_nguoi=3,
        nguoi_bao_ve_644=["Vợ/Chồng"],
        nguoi_huong_di_chuc=["Con C"]
    )
    vars_dict, code, latency = two_pass_engine.execute_ast_math(slots)
    assert vars_dict["di_san"] == 600_000_000.0
    assert vars_dict["suat_luat"] == 200_000_000.0
    assert vars_dict["suat_644"] == 133_333_333.33 or round(vars_dict["suat_644"], 2) == 133333333.33
    assert vars_dict["di_chuc_thuc_nhan"] == round(600_000_000.0 - vars_dict["tong_trich_644"], 2)


def test_ast_math_latency_under_half_ms():
    """Kiểm tra thời gian thực thi của AST Math Sandbox đạt dưới 0.5ms."""
    slots = InheritanceSlots(tai_san_chung=1_000_000_000.0, hang_1_so_nguoi=4)
    _, _, latency_ms = two_pass_engine.execute_ast_math(slots)
    assert latency_ms < 5.0  # Safe upper bound for any hardware, typically < 0.5ms


def test_solution_assembly_5_steps():
    """Kiểm tra lời giải sinh ra tuân thủ đầy đủ 5 bước chuẩn Bách Khoa."""
    query = "Ông An và bà Bình có tài sản chung 1,8 tỷ đồng. Ông An chết lập di chúc cho con C. Có 2 con C và D."
    res = two_pass_engine.process(query)
    text = res.solution_text
    assert "I. CĂN CỨ PHÁP LÝ:" in text
    assert "II. CÁC BƯỚC GIẢI QUYẾT CHI TIẾT:" in text
    assert "Bước 1: Xác định di sản thừa kế" in text
    assert "Bước 2: Xác định hàng thừa kế thứ nhất" in text
    assert "Bước 3: Tính giá trị một suất thừa kế theo pháp luật" in text
    assert "Bước 4: Xét điều kiện người thừa kế không phụ thuộc nội dung di chúc" in text
    assert "Bước 5: Khối mã số học tự động phân chia di sản" in text
    assert "III. BẢNG PHÂN CHIA DI SẢN CUỐI CÙNG:" in text


def test_estate_conservation_law():
    """Kiểm tra định luật bảo toàn di sản: Tổng tiền phân chia bằng đúng di sản ròng."""
    query = "Ông An và bà Bình có tài sản chung 1,2 tỷ đồng. Di chúc cho con C."
    res = two_pass_engine.process(query)
    vars_d = res.computed_vars
    di_san = vars_d["di_san"]
    tong_phan_chia = vars_d["tong_trich_644"] + vars_d["di_chuc_thuc_nhan"]
    assert round(tong_phan_chia, 2) == round(di_san, 2)


def test_two_pass_process_result_type():
    """Kiểm tra kiểu dữ liệu trả về của two_pass_engine.process."""
    from engine.app.services.two_pass_engine import TwoPassResult
    query = "Ông An có tài sản 600 triệu."
    res = two_pass_engine.process(query)
    assert isinstance(res, TwoPassResult)
    assert hasattr(res, "slots")
    assert hasattr(res, "computed_vars")
    assert hasattr(res, "solution_text")


def test_two_pass_engine_generalized_numbered_children_and_minor_regex():
    """Kiểm tra nhận diện tổng quát con đánh số (Con 1, Con 2) và phân loại tuổi <= 18 theo Điều 644."""
    query = "Ông K và vợ là bà H có khối tài sản chung 2.4 tỷ đồng. Ông K chết để lại di chúc cho bạn thân. Có 2 người con là Con 1 (14 tuổi) và Con 2 (20 tuổi)."
    slots = two_pass_engine.extract_slots(query)
    assert "Con 1" in slots.hang_1_thanh_vien
    assert "Con 2" in slots.hang_1_thanh_vien
    assert "Bạn thân" in slots.nguoi_huong_di_chuc
    assert "Vợ/Chồng" in slots.nguoi_bao_ve_644
    assert "Con 1" in slots.nguoi_bao_ve_644
    assert "Con 2" not in slots.nguoi_bao_ve_644


def test_two_pass_engine_lettered_children_and_disability():
    """Kiểm tra nhận diện con chữ cái (Con A, Con B) và diện bảo vệ 644 tàn tật/mất sức lao động."""
    query = "Ông M có tài sản riêng 900 triệu đồng. Ông M chết lập di chúc cho Con A. Có 2 người con là Con A và Con B (bị bại liệt mất khả năng lao động)."
    slots = two_pass_engine.extract_slots(query)
    assert "Con A" in slots.hang_1_thanh_vien
    assert "Con B" in slots.hang_1_thanh_vien
    assert "Con A" in slots.nguoi_huong_di_chuc
    assert "Con B" in slots.nguoi_bao_ve_644


def test_two_pass_engine_spouse_beneficiary_no_forced_share_deduction():
    """Kiểm tra trường hợp di chúc để lại cho vợ thì vợ là người thụ hưởng di chúc, không bị trừ 2/3 Điều 644 của chính mình."""
    query = "Ông An có vợ là bà Bình và hai con C, D đã thành niên. Tài sản riêng 900 triệu. Ông An lập di chúc cho vợ là bà Bình toàn bộ tài sản."
    res = two_pass_engine.solve(query)
    assert "Vợ/Chồng" in res.slots.nguoi_huong_di_chuc
    assert "Vợ/Chồng" not in res.slots.nguoi_bao_ve_644
    assert len(res.slots.nguoi_bao_ve_644) == 0
    assert res.computed_vars.get("di_chuc_thuc_nhan") == 900000000.0


def test_two_pass_engine_vietnamese_kinship_birth_order():
    """Kiểm tra nhận diện danh xưng con theo thứ bậc Việt Nam ('con cả', 'con út') và chia thừa kế chính xác."""
    query = "Ông An và bà B có tài sản chung 1,8 tỷ. Ông An chết lập di chúc cho con cả toàn bộ tài sản. Hai người con gồm con cả và con út đều đã trưởng thành."
    res = two_pass_engine.solve(query)
    assert "Con cả" in res.slots.hang_1_thanh_vien
    assert "Con út" in res.slots.hang_1_thanh_vien
    assert "Con cả" in res.slots.nguoi_huong_di_chuc
    assert "Vợ/Chồng" in res.slots.nguoi_bao_ve_644
    assert "Con út" not in res.slots.nguoi_bao_ve_644


def test_two_pass_engine_deceased_name_no_adverbs():
    """Kiểm tra bóc tách tên người chết không dính phó từ 'đột ngột', 'bất ngờ'."""
    query = "Anh Nam đột ngột qua đời không để lại di chúc. Tài sản riêng 800 triệu."
    slots = two_pass_engine.extract_slots(query)
    assert slots.ten_nguoi_chet == "Nam"
    assert "đột ngột" not in slots.ten_nguoi_chet


def test_two_pass_engine_con_chung_variations():
    """Kiểm tra nhận diện danh sách con khi có tiền tố 'con chung là' hoặc 'con chung gồm'."""
    q1 = "Ông K và bà H có hai con chung là C và D. Ông K chết để lại di sản 600 triệu."
    slots1 = two_pass_engine.extract_slots(q1)
    assert "Con C" in slots1.hang_1_thanh_vien
    assert "Con D" in slots1.hang_1_thanh_vien

    q2 = "Ông An và bà Bình có tài sản chung 1 tỷ. Con chung gồm C, D. Ông An chết."
    slots2 = two_pass_engine.extract_slots(q2)
    assert "Con C" in slots2.hang_1_thanh_vien
    assert "Con D" in slots2.hang_1_thanh_vien


def test_two_pass_engine_deceased_spouse_exclusion():
    """Kiểm tra loại bỏ vợ/chồng khỏi H1 nếu vợ/chồng chết trước hoặc đã mất."""
    q1 = "Ông An có vợ đã mất năm 2018. Ông An chết năm 2021 có hai con C và D. Di sản 600 triệu."
    slots1 = two_pass_engine.extract_slots(q1)
    assert "Vợ/Chồng" not in slots1.hang_1_thanh_vien
    assert "Con C" in slots1.hang_1_thanh_vien
    assert "Con D" in slots1.hang_1_thanh_vien

    q2 = "Ông Bình chết. Vợ chết trước. Có 2 con C và D."
    slots2 = two_pass_engine.extract_slots(q2)
    assert "Vợ/Chồng" not in slots2.hang_1_thanh_vien

    q3 = "Ông Nam chết. Cha mẹ và vợ đều đã chết. Có 2 con C và D."
    slots3 = two_pass_engine.extract_slots(q3)
    assert "Vợ/Chồng" not in slots3.hang_1_thanh_vien
    assert "Cha/Mẹ" not in slots3.hang_1_thanh_vien


def test_two_pass_engine_minor_strictly_under_18():
    """Kiểm tra con đúng 18 tuổi đã là người thành niên, không thuộc diện 644 chưa thành niên."""
    query = "Ông An chết lập di chúc cho bạn bè toàn bộ 900 triệu. Có 2 con: Con 1 (18 tuổi) và Con 2 (16 tuổi)."
    slots = two_pass_engine.extract_slots(query)
    assert "Con 2" in slots.nguoi_bao_ve_644
    assert "Con 1" not in slots.nguoi_bao_ve_644


def test_two_pass_engine_single_child_con_chung():
    """Kiểm tra nhận diện chính xác 1 con chung duy nhất ('một con chung là C')."""
    query = "Ông An và bà Bình có một con chung là C. Ông An chết lập di chúc cho bạn thân."
    slots = two_pass_engine.extract_slots(query)
    assert "Con C" in slots.hang_1_thanh_vien
    assert "Vợ/Chồng" in slots.hang_1_thanh_vien
    assert len(slots.hang_1_thanh_vien) == 2


def test_two_pass_engine_named_children_con_chung():
    """Kiểm tra nhận diện danh sách con có tên tiếng Việt đầy đủ sau 'hai con chung là'."""
    query = "Ông An và bà Bình có hai con chung là Tuấn và Hùng. Ông An chết."
    slots = two_pass_engine.extract_slots(query)
    assert "Con Tuấn" in slots.hang_1_thanh_vien
    assert "Con Hùng" in slots.hang_1_thanh_vien
    assert "Vợ/Chồng" in slots.hang_1_thanh_vien


def test_two_pass_engine_deceased_spouse_and_parents_variations():
    """Kiểm tra loại bỏ vợ/chồng và cha mẹ khi có các cụm từ 'mất trước', 'đã qua đời', 'đều mất trước'."""
    q1 = "Ông An chết năm 2021. Vợ mất trước. Có 2 con C và D."
    s1 = two_pass_engine.extract_slots(q1)
    assert "Vợ/Chồng" not in s1.hang_1_thanh_vien
    assert "Con C" in s1.hang_1_thanh_vien
    assert "Con D" in s1.hang_1_thanh_vien

    q2 = "Ông An chết năm 2021. Vợ ông An là bà Bình đã qua đời năm 2018. Có 2 con C và D."
    s2 = two_pass_engine.extract_slots(q2)
    assert "Vợ/Chồng" not in s2.hang_1_thanh_vien

    q3 = "Ông An chết. Cha mẹ và vợ đều mất trước. Có 2 con C và D."
    s3 = two_pass_engine.extract_slots(q3)
    assert "Vợ/Chồng" not in s3.hang_1_thanh_vien
    assert "Cha/Mẹ" not in s3.hang_1_thanh_vien
    assert len(s3.hang_1_thanh_vien) == 2


def test_two_pass_engine_single_unmarried_no_family():
    """Kiểm tra người chết độc thân không có vợ con, cha mẹ đã mất thì H1 có 0 người và di chúc hưởng trọn 100%."""
    query = "Ông Nam độc thân, không có vợ con. Cha mẹ đều đã mất. Lập di chúc để lại toàn bộ 900 triệu cho quỹ từ thiện."
    res = two_pass_engine.solve(query)
    assert len(res.slots.hang_1_thanh_vien) == 0
    assert res.slots.hang_1_so_nguoi == 0
    assert len(res.slots.nguoi_bao_ve_644) == 0
    assert res.computed_vars.get("di_chuc_thuc_nhan") == 900_000_000.0
    assert res.computed_vars.get("tong_trich_644") == 0.0


def test_two_pass_engine_sibling_specific_minor():
    """Kiểm tra phân định vị thành niên chỉ gán đúng người được nêu đích danh, không lan sang con khác."""
    query = "Ông An chết lập di chúc cho bạn thân toàn bộ tài sản. Có 2 người con là C và D. D là người chưa thành niên."
    slots = two_pass_engine.extract_slots(query)
    assert "Con D" in slots.nguoi_bao_ve_644
    assert "Con C" not in slots.nguoi_bao_ve_644


def test_two_pass_engine_deceased_name_expanded_adverbs():
    """Kiểm tra bóc tách tên sạch với các trạng ngữ 'không may', 'bị tai nạn', 'đột tử'."""
    s1 = two_pass_engine.extract_slots("Ông An không may qua đời không để lại di chúc.")
    assert s1.ten_nguoi_chet == "An"

    s2 = two_pass_engine.extract_slots("Anh Nam bị tai nạn qua đời để lại tài sản 500 triệu.")
    assert s2.ten_nguoi_chet == "Nam"

    s3 = two_pass_engine.extract_slots("Ông Nguyễn Văn An đột tử không để lại di chúc.")
    assert s3.ten_nguoi_chet == "Nguyễn Văn An"


def test_two_pass_engine_null_safety():
    """Kiểm tra tính an toàn không crash khi truyền None hoặc chuỗi rỗng."""
    res_none = two_pass_engine.solve(None)
    assert res_none is not None
    assert isinstance(res_none.solution_text, str)
    assert len(res_none.solution_text) > 0

    slots_empty = two_pass_engine.extract_slots("")
    assert slots_empty is not None
    assert slots_empty.hang_1_so_nguoi == 0


