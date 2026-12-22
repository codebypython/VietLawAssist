"""Cloud-only AST verification of the integer identities used by the estate solver."""
import ast
from fractions import Fraction


def check_sum(total: int, parts: list[int]) -> bool:
    """Evaluate a sum of VND integers with no names, function calls or user expressions."""
    if any(type(n) is not int or n < 0 for n in (total, *parts)):
        return False
    tree = ast.parse("+".join(map(str, parts)) or "0", mode="eval")
    value = 0
    pending = [tree.body]
    while pending:
        node = pending.pop()
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            pending.extend((node.left, node.right))
        elif isinstance(node, ast.Constant) and type(node.value) is int:
            value += node.value
        else:
            return False
    return value == total



def check_fraction_identity(total: Fraction, products: list[tuple[Fraction, Fraction]]) -> bool:
    """Check an identity by interpreting only integer constants, +, * and /."""
    if type(total) is not Fraction or not 1 <= len(products) <= 30:
        return False
    if any(type(a) is not Fraction or type(b) is not Fraction or a < 0 or b < 0 for a, b in products):
        return False
    expression = "+".join(
        f"({a.numerator}/{a.denominator})*({b.numerator}/{b.denominator})"
        for a, b in products
    )

    def evaluate(node: ast.expr) -> Fraction:
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return Fraction(node.value)
        if isinstance(node, ast.BinOp):
            left, right = evaluate(node.left), evaluate(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div) and right:
                return left / right
        raise ValueError("Unsupported AST node in an estate arithmetic identity.")

    return evaluate(ast.parse(expression, mode="eval").body) == total
