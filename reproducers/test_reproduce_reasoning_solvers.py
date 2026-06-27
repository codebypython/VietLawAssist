"""Reproducer Test Suite: Core Reasoning Engine, AST Sandbox & Legal Solvers.

Covers:
- E1: Điều 644 minor children and dependent parents omission
- E2: Property & debt arithmetic distortion (separate property & debt ignored)
- E3: ZeroDivisionError crash in solution assembly when heir count is 0
- E4: AST Sandbox exponentiation DoS and integer limit crash
- E5: AST Sandbox rejection/dropping of valid syntax (Subscript, AugAssign, BoolOp, Not, In, Unpack)
- E7: Guardrail criminal negligence inversion (rewriting negligence into intentional malice & property damage)
- E9: Complete absence of CRIMINAL_AGE solver (archetype detection, date math, Điều 9 & 12 BLHS)
"""

from pathlib import Path
import pytest

from engine.app.core.guardrail import citation_guardrail
from engine.app.services.ast_sandbox import execute_pal_block
from engine.app.services.model_registry import model_registry
from engine.app.services.two_pass_engine import InheritanceSlots, two_pass_engine


def test_reproduce_e1_dieu_644_minor_children_omission():
    """Reproduces E1: Two-Pass Engine omits minor children and dependent parents from Điều 644.
    
    Proves:
    Under Điều 644 BLDS 2015, minor children and parents are entitled to 2/3 of a statutory share
    regardless of will contents. The engine only checks 'Vợ/Chồng', leaving the minor child
    and mother with 0 VNĐ, giving 100% of the estate to the stranger.
    """
    query = "Ông An chết để lại di sản 900 triệu đồng. Ông An lập di chúc cho bạn thân. Ông An có mẹ già và 1 người con 10 tuổi."
    res = two_pass_engine.process(query)

    # Proof: nguoi_bao_ve_644 is empty, tong_trich_644 is 0, friend receives all 900M
    assert res.slots.nguoi_bao_ve_644 == [], f"Expected empty 644 list due to omission bug, got {res.slots.nguoi_bao_ve_644}"
    assert res.computed_vars.get("tong_trich_644") == 0.0, f"Expected 0.0 deduction, got {res.computed_vars.get('tong_trich_644')}"
    assert res.computed_vars.get("di_chuc_thuc_nhan") == 900_000_000.0, f"Expected 900M, got {res.computed_vars.get('di_chuc_thuc_nhan')}"


def test_reproduce_e2_property_and_debt_arithmetic_distortion():
    """Reproduces E2: Separate property and obligations/debts are collapsed to 0.
    
    Proves:
    When joint property is present, regex extraction ignores separate property (400M)
    and debts (200M), leading to a 200M (28.5%) arithmetic error in net estate calculation.
    """
    query = "Ông An và vợ có tài sản chung 1 tỷ đồng. Ngoài ra ông An có tài sản riêng 400 triệu đồng và nợ 200 triệu đồng. Ông An chết."
    slots = two_pass_engine.extract_slots(query)

    # Proof: tai_san_rieng and nghia_vu_tai_san are zeroed out
    assert slots.tai_san_chung == 1_000_000_000.0
    assert slots.tai_san_rieng == 0.0, f"Separate property distorted to {slots.tai_san_rieng}"
    assert slots.nghia_vu_tai_san == 0.0, f"Obligations distorted to {slots.nghia_vu_tai_san}"

    # Computed estate is 500M instead of actual ground truth 700M ((1B/2) + 400M - 200M)
    computed_estate = (slots.tai_san_chung / 2) if slots.tai_san_chung > 0 else slots.tai_san_rieng
    expected_estate = (1_000_000_000.0 / 2) + 400_000_000.0 - 200_000_000.0
    assert computed_estate == 500_000_000.0
    assert expected_estate == 700_000_000.0
    assert abs(computed_estate - expected_estate) == 200_000_000.0


def test_reproduce_e3_zero_division_error_zero_heirs():
    """Reproduces E3: Unhandled ZeroDivisionError when legal heir count is 0.
    
    Proves:
    assemble_solution eagerly evaluates di_san / slots.hang_1_so_nguoi in default argument,
    crashing the server with float division by zero when hang_1_so_nguoi == 0.
    """
    slots = InheritanceSlots(tai_san_chung=1_000_000_000.0, hang_1_so_nguoi=0)
    vars_dict, pal_code, _ = two_pass_engine.execute_ast_math(slots)

    # Calling assemble_solution crashes with ZeroDivisionError
    with pytest.raises(ZeroDivisionError) as exc_info:
        two_pass_engine.assemble_solution(slots, vars_dict, pal_code)
    assert "float division by zero" in str(exc_info.value)


def test_reproduce_e4_ast_sandbox_exponentiation_dos():
    """Reproduces E4: Unbounded ast.Pow operator causes integer string conversion limit crash / DoS.
    
    Proves:
    SAFE_OPERATORS includes ast.Pow without operand bounds or timeout, allowing exponential bombs
    like 2 ** 1000000 that compute over 1,000,000 bits and crash string conversion / logging with ValueError.
    """
    bomb_code = "bomb = 2 ** 1000000"
    res = execute_pal_block(bomb_code)
    assert "bomb" in res, "ast.Pow allowed unbounded exponentiation without constraint"
    assert res["bomb"].bit_length() >= 1_000_000, f"Expected >1M bits, got {res['bomb'].bit_length()}"

    # Converting to string (e.g. in JSON serialization, logs, or UI) raises ValueError
    with pytest.raises(ValueError) as exc_info:
        _ = str(res["bomb"])
    assert "Exceeds the limit" in str(exc_info.value) or "integer string conversion" in str(exc_info.value)


def test_reproduce_e5_ast_sandbox_rejection_of_valid_syntax():
    """Reproduces E5: AST Sandbox rejects or silently drops standard Python constructs.
    
    Proves:
    1. Subscript (x[0]) is forbidden as 'Cấu trúc AST bị cấm: Subscript'.
    2. AugAssign (x += 5) is silently ignored, leaving x unchanged.
    3. BoolOp (True and True) is forbidden as 'Cấu trúc AST bị cấm: BoolOp'.
    4. UnaryOp Not (not False) is unsupported.
    5. Compare In (1 in [1, 2]) is unsupported.
    6. Tuple unpacking (a, b = 1, 2) is silently ignored.
    """
    # 1. Subscript forbidden
    res_sub = execute_pal_block("x = [1, 2]\ny = x[0]")
    assert "x" in res_sub and "y" not in res_sub, "Subscript was not rejected"

    # 2. AugAssign silently dropped
    res_aug = execute_pal_block("x = 10\nx += 5")
    assert res_aug.get("x") == 10, f"Expected x to remain 10 due to dropped AugAssign, got {res_aug.get('x')}"

    # 3. BoolOp forbidden
    res_bool = execute_pal_block("c = True and True")
    assert "c" not in res_bool, "BoolOp was not rejected"

    # 4. Unary Not unsupported
    res_not = execute_pal_block("b = not False")
    assert "b" not in res_not, "Unary Not was not rejected"

    # 5. Compare In unsupported
    res_in = execute_pal_block("a = 1 in [1, 2]")
    assert "a" not in res_in, "Compare In was not rejected"

    # 6. Tuple unpacking silently dropped
    res_unpack = execute_pal_block("a, b = 1, 2")
    assert "a" not in res_unpack and "b" not in res_unpack, "Tuple unpack was not dropped"


def test_reproduce_e7_guardrail_criminal_negligence_inversion():
    """Reproduces E7: Guardrail auto-correction rewrites medical negligence into intentional malice.
    
    Proves:
    When auditing medical negligence ('Vô ý do cẩu thả'), the guardrail injects intentional
    malice, foresight of danger, personal conflict motive, and property damage intent,
    directly violating the fundamental definition of negligence under Điều 11 BLHS.
    """
    query = "Bác sĩ A vô ý do cẩu thả quên gạc trong bụng bệnh nhân. Phân tích vi phạm pháp luật và lỗi."
    original_answer = (
        "1/ Xác định vi phạm pháp luật:\n"
        "* Mặt chủ quan:\n"
        "- Lỗi: Vô ý do cẩu thả.\n"
        "* Mặt chủ thể:\n"
        "- Bác sĩ A 40 tuổi có đầy đủ năng lực trách nhiệm pháp lý."
    )
    modified_text, res, meta = citation_guardrail.auto_correct_and_assemble(
        original_answer, query, "SITUATION_VPPL"
    )

    # Verify injected text distorts negligence into intentional malice
    assert "nhận thức rõ tính chất nguy hiểm" in modified_text or "thấy trước hậu quả" in modified_text
    assert "nhằm giải tỏa mâu thuẫn cá nhân" in modified_text
    assert "quyền sở hữu tài sản" in modified_text


def test_reproduce_e9_missing_criminal_age_solver():
    """Reproduces E9: Complete absence of CRIMINAL_AGE solver and routing.
    
    Proves:
    1. model_registry.detect_archetype maps criminal age questions to 'THEORY_CONCEPT'.
    2. No solver exists in the codebase for age liability calculation under Điều 9 and 12 BLHS.
    """
    query = "A sinh ngày 12/05/2009, phạm tội cướp giật tài sản ngày 15/06/2024 theo khoản 2 Điều 171 BLHS 2015. Hỏi A có phải chịu trách nhiệm hình sự không?"
    arch = model_registry.detect_archetype(query)

    # Proof: Returns generic THEORY_CONCEPT instead of dedicated CRIMINAL_AGE
    assert arch == "THEORY_CONCEPT", f"Expected THEORY_CONCEPT due to missing solver, got {arch}"

    # Verify that CRIMINAL_AGE is not in archetypes list
    app_code = Path("engine/app/services/model_registry.py").read_text(encoding="utf-8")
    assert "CRIMINAL_AGE" not in app_code, "CRIMINAL_AGE should be completely absent from model_registry.py"
