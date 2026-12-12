"""Cloud-only AST verification of the integer identities used by the estate solver."""
import ast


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
