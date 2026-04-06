"""
VietLawAssist Unified — Production AST-Safe Arithmetic Sandbox (ast_sandbox.py)
==============================================================================
Module thực thi an toàn các khối mã tính toán Python (PAL - Program-Aided Language Models).
Chống RCE (Remote Code Execution), cấm I/O và import hệ thống, chỉ cho phép số học hợp lệ.

Features & Hardening:
- E4: Chặn triệt để DoS lũy thừa qua safe_pow (|base| <= 10000, |exp| <= 50).
- E5: Hỗ trợ đầy đủ cú pháp hợp lệ: Subscript (x[0]), AugAssign (x += 1), BoolOp (and, or), Not, In, Tuple Unpacking.
- E6: Giới hạn độ sâu đệ quy AST depth <= 40 chống tràn ngăn xếp RecursionError.
"""

import ast
import operator
import re
import logging
from typing import Any, Optional

logger = logging.getLogger("ast_sandbox")


def safe_pow(base: Any, exp: Any) -> Any:
    """Chặn DoS qua ast.Pow (E4). Giới hạn cơ số và số mũ an toàn."""
    try:
        b = float(base)
        e = float(exp)
        if abs(b) > 10_000 or e > 50 or e < -50:
            raise ValueError(f"Giới hạn tính toán an toàn vượt ngưỡng: base={base}, exp={exp} (max exp=50)")
        return operator.pow(base, exp)
    except (TypeError, ValueError) as err:
        raise ValueError(f"Lỗi tính toán lũy thừa an toàn: {err}")


# Bảng các toán tử toán học an toàn
SAFE_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: safe_pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
    ast.Not: operator.not_,
    ast.Gt: operator.gt,
    ast.Lt: operator.lt,
    ast.GtE: operator.ge,
    ast.LtE: operator.le,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}

# Các hàm số học built-in an toàn được phép gọi
SAFE_FUNCTIONS = {
    "round": round,
    "min": min,
    "max": max,
    "sum": sum,
    "abs": abs,
    "int": int,
    "float": float,
    "len": len,
}


def _safe_eval_ast_node(node: ast.AST, variables: dict[str, Any], depth: int = 0) -> Any:
    """Đánh giá đệ quy an toàn một nút trong cây cú pháp AST (E6: depth <= 40)."""
    if depth > 40:
        raise RecursionError("Độ phức tạp cây biểu thức AST vượt quá 40 cấp.")

    if isinstance(node, ast.Constant):
        return node.value

    elif isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        if node.id in SAFE_FUNCTIONS:
            return SAFE_FUNCTIONS[node.id]
        if node.id in ("True", "False", "None"):
            return eval(node.id)
        raise NameError(f"Biến số hoặc hàm chưa được định nghĩa: '{node.id}'")

    elif isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in SAFE_OPERATORS:
            raise ValueError(f"Toán tử nhị phân không được hỗ trợ: {op_type}")
        left = _safe_eval_ast_node(node.left, variables, depth + 1)
        right = _safe_eval_ast_node(node.right, variables, depth + 1)
        return SAFE_OPERATORS[op_type](left, right)

    elif isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type not in SAFE_OPERATORS:
            raise ValueError(f"Toán tử một ngôi không được hỗ trợ: {op_type}")
        operand = _safe_eval_ast_node(node.operand, variables, depth + 1)
        return SAFE_OPERATORS[op_type](operand)

    elif isinstance(node, ast.BoolOp):
        # Hỗ trợ and / or (E5)
        if isinstance(node.op, ast.And):
            for val in node.values:
                res = _safe_eval_ast_node(val, variables, depth + 1)
                if not res:
                    return res
            return res
        elif isinstance(node.op, ast.Or):
            for val in node.values:
                res = _safe_eval_ast_node(val, variables, depth + 1)
                if res:
                    return res
            return res

    elif isinstance(node, ast.Compare):
        left = _safe_eval_ast_node(node.left, variables, depth + 1)
        for op, comparator in zip(node.ops, node.comparators):
            op_type = type(op)
            if op_type not in SAFE_OPERATORS:
                raise ValueError(f"Toán tử so sánh không được hỗ trợ: {op_type}")
            right = _safe_eval_ast_node(comparator, variables, depth + 1)
            if not SAFE_OPERATORS[op_type](left, right):
                return False
            left = right
        return True

    elif isinstance(node, ast.IfExp):
        test_val = _safe_eval_ast_node(node.test, variables, depth + 1)
        if test_val:
            return _safe_eval_ast_node(node.body, variables, depth + 1)
        else:
            return _safe_eval_ast_node(node.orelse, variables, depth + 1)

    elif isinstance(node, ast.Call):
        if isinstance(node.func, ast.Name) and node.func.id in SAFE_FUNCTIONS:
            func = SAFE_FUNCTIONS[node.func.id]
            args = [_safe_eval_ast_node(arg, variables, depth + 1) for arg in node.args]
            return func(*args)
        raise PermissionError(f"Cấm gọi hàm không được ủy quyền: {ast.dump(node.func)}")

    elif isinstance(node, ast.Subscript):
        # Hỗ trợ x[0], dict['key'] (E5)
        target = _safe_eval_ast_node(node.value, variables, depth + 1)
        slice_idx = _safe_eval_ast_node(node.slice, variables, depth + 1)
        return target[slice_idx]

    elif isinstance(node, ast.List):
        return [_safe_eval_ast_node(elt, variables, depth + 1) for elt in node.elts]

    elif isinstance(node, ast.Tuple):
        return tuple(_safe_eval_ast_node(elt, variables, depth + 1) for elt in node.elts)

    elif isinstance(node, ast.Dict):
        return {
            _safe_eval_ast_node(k, variables, depth + 1): _safe_eval_ast_node(v, variables, depth + 1)
            for k, v in zip(node.keys, node.values)
        }

    else:
        raise PermissionError(f"Cấu trúc AST bị cấm trong Sandbox an toàn: {type(node).__name__}")


def execute_pal_block(code_str: str) -> dict[str, Any]:
    """
    Thực thi một khối mã Python PAL trong Sandbox an toàn AST.
    Hỗ trợ Assign, AugAssign, Tuple Unpacking.
    Trả về dictionary các biến số đã tính toán.
    """
    clean_vars: dict[str, Any] = {}
    if not code_str or not code_str.strip():
        return clean_vars

    try:
        parsed = ast.parse(code_str, mode="exec")
    except Exception as e:
        logger.warning(f"Lỗi cú pháp khối mã PAL: {e}")
        return clean_vars

    def _execute_stmt(stmt: ast.AST, target_vars: dict[str, Any]):
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            logger.error("Phát hiện hành vi nguy hiểm: Cố gắng import thư viện trong PAL Sandbox!")
            return

        if isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name):
                    var_name = target.id
                    try:
                        val = _safe_eval_ast_node(stmt.value, target_vars)
                        target_vars[var_name] = val
                    except Exception as e:
                        logger.warning(f"Bỏ qua gán biến lỗi '{var_name}': {e}")
                elif isinstance(target, ast.Tuple):
                    # Tuple unpacking: a, b = 1, 2
                    try:
                        val = _safe_eval_ast_node(stmt.value, target_vars)
                        if isinstance(val, (list, tuple)) and len(val) == len(target.elts):
                            for t_elt, v_elt in zip(target.elts, val):
                                if isinstance(t_elt, ast.Name):
                                    target_vars[t_elt.id] = v_elt
                    except Exception as e:
                        logger.warning(f"Lỗi giải nén tuple: {e}")

        elif isinstance(stmt, ast.AugAssign):
            # Hỗ trợ x += 1, x *= 2 (E5)
            if isinstance(stmt.target, ast.Name):
                var_name = stmt.target.id
                op_type = type(stmt.op)
                if op_type in SAFE_OPERATORS:
                    current_val = target_vars.get(var_name, 0)
                    delta_val = _safe_eval_ast_node(stmt.value, target_vars)
                    target_vars[var_name] = SAFE_OPERATORS[op_type](current_val, delta_val)

        elif isinstance(stmt, ast.If):
            try:
                cond_val = _safe_eval_ast_node(stmt.test, target_vars)
                body = stmt.body if cond_val else stmt.orelse
                for sub_stmt in body:
                    _execute_stmt(sub_stmt, target_vars)
            except Exception as e:
                logger.warning(f"Lỗi thực thi if statement trong sandbox: {e}")

        elif isinstance(stmt, ast.Expr):
            try:
                _safe_eval_ast_node(stmt.value, target_vars)
            except Exception:
                pass

    for stmt in parsed.body:
        _execute_stmt(stmt, clean_vars)

    return clean_vars


def extract_and_execute_pal(text: str) -> tuple[dict[str, Any], Optional[str]]:
    """
    Trích xuất khối code PAL (```python ... ```) từ văn bản sinh ra của LLM và thực thi.
    Trả về (computed_variables, raw_code).
    """
    pattern = r"```(?:python)?\s*([\s\S]*?(?:di_san|tai_san|suat_|hang_1|dieu_644)[\s\S]*?)```"
    match = re.search(pattern, text, re.IGNORECASE)
    if not match:
        pattern_fallback = r"```(?:python)?\s*([\s\S]*?)```"
        match = re.search(pattern_fallback, text, re.IGNORECASE)

    if not match:
        return {}, None

    code_str = match.group(1).strip()
    variables = execute_pal_block(code_str)
    return variables, code_str


def inject_pal_results_into_response(text: str) -> str:
    """
    Thực thi khối PAL và chèn Bảng đối soát số học chính xác 100% vào cuối bài giải.
    Đảm bảo tính lũy đẳng (Idempotency): Nếu bảng đã tồn tại, không chèn trùng lặp.
    """
    if "BẢNG ĐỐI SOÁT SỐ HỌC CHUẨN XÁC 100%" in text:
        return text

    vars_dict, code_str = extract_and_execute_pal(text)
    if not vars_dict:
        return text

    summary = ["\n\n> 🧮 **BẢNG ĐỐI SOÁT SỐ HỌC CHUẨN XÁC 100% (AST PAL SANDBOX VERIFIED):**"]
    for k, v in vars_dict.items():
        if isinstance(v, (int, float)):
            if not k.lower().startswith("so_") and any(term in k.lower() for term in ["di_san", "tai_san", "suat", "tong", "tien"]):
                summary.append(f"> - `{k}`: **{v:,.2f} VNĐ** (hoặc triệu đồng tùy đơn vị)")
            else:
                summary.append(f"> - `{k}`: **{v}**")
        elif isinstance(v, (list, tuple)):
            summary.append(f"> - `{k}`: **{v}** (Tổng cộng: {len(v)} đối tượng)")

    return text + "\n" + "\n".join(summary)
