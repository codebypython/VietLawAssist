"""Read the verified conditions and division method used by the inheritance writer."""

from collections.abc import Mapping
import re

from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search

_MAX_ASSUMPTIONS = 4
_MAX_LENGTH = 140
_LENGTH_BUDGET = 300
_FULLY_INTESTATE_STEP = (
    "buoc 3 ky phan bat buoc chia thuan theo phap luat khong phat sinh ky phan bat buoc"
)
_TERM = re.compile(r"[^\W\d_]+(?: [^\W\d_]+)+\Z")


def whole_estate_is_intestate(anchor: Mapping) -> bool:
    """Read the verified division method from the solver’s steps."""
    steps = anchor.get("arithmetic_steps")
    return (
        anchor.get("status") in {"VERIFIED", "CONDITIONAL"}
        and isinstance(steps, (tuple, list))
        and any(isinstance(step, str) and normalize_for_search(step) == _FULLY_INTESTATE_STEP
                for step in steps)
    )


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
