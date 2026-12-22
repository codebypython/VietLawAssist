"""Read the verified conditions and division method used by the inheritance writer."""

from collections.abc import Mapping
import re

from VietLawAssist_Cloud_V2.backend.inheritance_ledger import name_key
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search

_MAX_ASSUMPTIONS = 4
_MAX_LENGTH = 140
_LENGTH_BUDGET = 300
_FULLY_INTESTATE_STEP = (
    "buoc 3 ky phan bat buoc chia thuan theo phap luat khong phat sinh ky phan bat buoc"
)
_TERM = re.compile(r"[^\W\d_]+(?: [^\W\d_]+)+\Z")
_DECLARATIVE_SENTENCE = re.compile(
    r"(?m)(?P<prefix>(?:^|(?<=\.)(?=[ \t]))[ \t]*(?:[-+*][ \t]+)?)"
    r"(?P<clause>(?:[^.!?;\r\n]|\.(?=\d))+)\.(?=\s|$)"
)


def canonicalize_representation_sentences(step_four: str, proof: Mapping) -> str:
    """Recognize equivalent, complete sentences about a verified one-level branch."""
    alternatives = {}
    verified = set(proof["representation_steps"])
    for row in proof["representation_basis"]["represented"]:
        if row["parent"] != row["root"]:
            continue
        scope = f"phần của {row['root']}"
        share = f"{row['amount']} đồng trong suất {row['branch_amount']} đồng của nhánh"
        canonical = f"{row['name']} thế vị {scope}, nhận {share}."
        if canonical in verified:
            # Keep names, money notation and punctuation intact when checking the alias.
            equivalent = name_key(f"{row['name']} nhận theo thế vị {scope} là {share}")
            alternatives[equivalent] = canonical

    def replace(match: re.Match[str]) -> str:
        canonical = alternatives.get(name_key(match["clause"]))
        return match["prefix"] + canonical if canonical else match[0]

    return _DECLARATIVE_SENTENCE.sub(replace, step_four) if alternatives else step_four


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
