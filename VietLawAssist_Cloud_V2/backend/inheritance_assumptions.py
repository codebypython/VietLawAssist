"""Bounded, solver-derived conditions used by the inheritance writer and reviewer."""

from collections.abc import Mapping
import re

_MAX_ASSUMPTIONS = 4
_MAX_LENGTH = 140
_LENGTH_BUDGET = 300
_TERM = re.compile(r"[^\W\d_]+(?: [^\W\d_]+)+\Z")


def verified_assumptions(anchor: Mapping) -> tuple[str, ...]:
    """Preserve whole clauses, and fail closed on malformed or unbounded values."""
    supplied = anchor.get("assumptions")
    if (
        anchor.get("status") not in {"CONDITIONAL", "VERIFIED"}
        or not isinstance(supplied, (tuple, list))
        or not 1 <= len(supplied) <= _MAX_ASSUMPTIONS
        or any(not isinstance(term, str) or len(term) > _MAX_LENGTH or not _TERM.fullmatch(term) for term in supplied)
        or len(set(supplied)) != len(supplied)
        or sum(map(len, supplied)) > _LENGTH_BUDGET
    ):
        return ()
    return tuple(supplied)
