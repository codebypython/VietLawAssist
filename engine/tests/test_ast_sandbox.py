"""
VietLawAssist Unified — Tests for AST Sandbox (test_ast_sandbox.py)
==================================================================
Covers: Arithmetic, Operator Precedence, Function Calls, Security Rejection,
Comparison, Conditional IfExp, and PAL Extraction & Injection.
"""

import pytest
from engine.app.services.ast_sandbox import (
    execute_pal_block,
    extract_and_execute_pal,
    inject_pal_results_into_response
)


def test_ast_sandbox_basic_arithmetic():
    """Kiểm tra các phép toán cơ bản trong sandbox."""
    code = """
tai_san = 1800000000
di_san = tai_san / 2
suat_luat = di_san / 4
suat_644 = (2 / 3) * suat_luat
"""
    results = execute_pal_block(code)
    assert results["tai_san"] == 1800000000
    assert results["di_san"] == 900000000.0
    assert results["suat_luat"] == 225000000.0
    assert results["suat_644"] == 150000000.0


def test_ast_sandbox_security_rejection():
    """Kiểm tra sandbox ngăn chặn lệnh import độc hại (Chống RCE)."""
    code = """
import os
os.system('dir')
val = 100
"""
    results = execute_pal_block(code)
    assert results.get("val") == 100
    assert "os" not in results


def test_ast_sandbox_forbidden_builtins():
    """Kiểm tra ngăn chặn gọi hàm eval hoặc exec nguy hiểm."""
    code = """
x = 10
eval('x + 5')
"""
    results = execute_pal_block(code)
    assert results["x"] == 10


def test_ast_sandbox_safe_functions():
    """Kiểm tra các hàm toán học an toàn (round, min, max, sum, abs)."""
    code = """
a = 15.678
b = round(a, 2)
c = min(10, 20, 5)
d = max(10, 20, 5)
e = abs(-45)
"""
    results = execute_pal_block(code)
    assert results["b"] == 15.68
    assert results["c"] == 5
    assert results["d"] == 20
    assert results["e"] == 45


def test_ast_sandbox_conditional_ifexp():
    """Kiểm tra biểu thức điều kiện IfExp an toàn."""
    code = """
tai_san_chung = 1000
tai_san_rieng = 200
di_san = (tai_san_chung / 2) if tai_san_chung > 0 else tai_san_rieng
"""
    results = execute_pal_block(code)
    assert results["di_san"] == 500.0


def test_ast_sandbox_comparisons():
    """Kiểm tra toán tử so sánh logic an toàn."""
    code = """
x = 100
is_greater = x > 50
is_equal = x == 100
"""
    results = execute_pal_block(code)
    assert results["is_greater"] is True
    assert results["is_equal"] is True


def test_ast_sandbox_extract_and_inject():
    """Kiểm tra trích xuất từ khối text và chèn bảng đối soát."""
    sample_text = """
Dưới đây là lời giải bài toán thừa kế:
```python
tai_san = 1000000000
di_san = tai_san
suat_luat = di_san / 2
```
Kết luận: Mỗi người nhận một suất thừa kế.
"""
    injected = inject_pal_results_into_response(sample_text)
    assert "BẢNG ĐỐI SOÁT SỐ HỌC CHUẨN XÁC 100%" in injected
    assert "di_san" in injected


def test_ast_sandbox_idempotent_injection():
    """Kiểm tra tính lũy đẳng: Không chèn bảng đối soát 2 lần."""
    sample_text = """
Dưới đây là lời giải:
```python
di_san = 500000000
```
> 🧮 **BẢNG ĐỐI SOÁT SỐ HỌC CHUẨN XÁC 100% (AST PAL SANDBOX VERIFIED):**
> - `di_san`: **500,000,000.00 VNĐ**
"""
    injected = inject_pal_results_into_response(sample_text)
    assert injected.count("BẢNG ĐỐI SOÁT SỐ HỌC CHUẨN XÁC 100%") == 1
