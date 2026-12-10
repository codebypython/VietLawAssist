"""Identify legal issues whose decisive provisions can be retrieved by article."""

from __future__ import annotations

import re

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.query_parser import ParsedQuery


_INJURY = re.compile(
    r"\b(?:thuong tich|thuong tat|ton thuong co the|ton hai (?:cho )?suc khoe)\b"
)
_DELIBERATE_FORCE = re.compile(
    r"\bchu dong\b[^.!?]{0,75}\b(?:danh(?! gia\b)|dam|dap|tan cong)\b"
)
_NEGLIGENCE = re.compile(r"\b(?:vo y|bat can|so suat)\b")
_NEGATED_FAULT = re.compile(r"\b(?:khong|chua) (?:co y|chu dong|vo y|bat can|so suat)\b")
_SPECIAL_INJURY = re.compile(
    r"\b(?:quy tac nghe nghiep|quy tac hanh chinh|phong ve chinh dang|"
    r"tinh the cap thiet|kich dong manh|thi hanh cong vu|bat giu nguoi pham toi)\b"
)
_ORAL_WILL = re.compile(r"\bdi chuc (?:mieng|bang loi noi)\b")


def injury_articles(parsed: ParsedQuery) -> tuple[int, ...]:
    """Choose fault provisions only where the narrative gives a clear cue."""
    if (
        parsed.mode != ArchetypeMode.VPPL_ELEMENTS
        or parsed.citations
        or parsed.historical_laws
        or parsed.out_of_corpus_law_mentioned
        or set(parsed.mentioned_laws) - {"BLHS2015"}
    ):
        return ()
    query = parsed.normalized_ascii
    if not _INJURY.search(query) or _NEGATED_FAULT.search(query) or _SPECIAL_INJURY.search(query):
        return ()
    intentional = bool(re.search(r"\bco y\b", query) or _DELIBERATE_FORCE.search(query))
    negligent = bool(_NEGLIGENCE.search(query))
    if intentional == negligent:
        return ()
    return (134, 10) if intentional else (138, 11)


def is_oral_will_question(parsed: ParsedQuery) -> bool:
    if (
        parsed.mode not in {ArchetypeMode.TRUE_FALSE, ArchetypeMode.FREE_CHAT}
        or parsed.historical_laws
        or parsed.out_of_corpus_law_mentioned
        or set(parsed.mentioned_laws) - {"BLDS2015"}
        or any(
            ref.law_code not in {None, "BLDS2015"} or ref.article_number not in {629, 630}
            for ref in parsed.citations
        )
    ):
        return False
    return bool(_ORAL_WILL.search(parsed.normalized_ascii))
