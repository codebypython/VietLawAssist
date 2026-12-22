"""Identify a supplementary comparison for the statutory independent-work rule."""
from __future__ import annotations

import re

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.rag.query_parser import ParsedQuery


_PRIMARY = ("BLDS2015", 572, 2)
_COMPARISON = ("BLDS2015", 572, 3)
_QUOTES = re.compile(r'“[^”]*”|"[^"]*"|‘[^’]*’')
_PRIMARY_TEXT = re.compile(r"\b(?:khoan 2 dieu 572|dieu 572 khoan 2)\b")
_DISABLE = re.compile(r"\b(?:khong can|khong yeu cau|khong phai) (?:doi chieu|so sanh|neu them|luu y)\b")
_OTHER_CLAUSE = re.compile(r"\bkhoan (?![23]\b)\d+\b")
_EXPLICIT = re.compile(
    r"\b(?:doi chieu|so sanh|tham chieu|lien he|luu y) (?:them )?(?:voi |theo |den )?khoan 3\b"
)
_TIE = re.compile(
    r"\bhoan thanh (?:cong viec )?(?:(?:tai|vao) )?"
    r"(?:cung luc|dong thoi|cung (?:mot )?thoi diem)\b"
)
_TIE_REQUEST = re.compile(
    r"\b(?:neu|luu y|doi chieu|so sanh|giai thich|phan biet|truong hop|chia (?:phan )?thuong|the nao)\b"
)
_SECOND_ANALYSIS = re.compile(r"\b(?:phan tich|tach|xac dinh) (?:rieng |ca )?khoan 3\b")


def reward_contrast(parsed: ParsedQuery) -> bool:
    """Keep comparison of a tie outside the analysis of clause 2."""
    if (
        parsed.mode != ArchetypeMode.QPPL_STRUCTURE
        or parsed.historical_laws
        or parsed.out_of_corpus_law_mentioned
        or set(parsed.mentioned_laws) != {"BLDS2015"}
    ):
        return False
    refs = tuple((r.law_code, r.article_number, r.clause_number) for r in parsed.citations)
    if refs not in {(_PRIMARY,), (_PRIMARY, _COMPARISON)}:
        return False

    question = normalize_for_search(_QUOTES.sub(" ", parsed.normalized_nfc))
    primary = _PRIMARY_TEXT.search(question)
    if primary is None:
        return False
    tail = question[primary.end():]
    if _DISABLE.search(tail) or _OTHER_CLAUSE.search(tail) or _SECOND_ANALYSIS.search(tail):
        return False
    if _EXPLICIT.search(tail):
        return True
    return bool(_TIE.search(tail) and _TIE_REQUEST.search(tail))
