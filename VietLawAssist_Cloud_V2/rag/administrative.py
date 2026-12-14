"""Select legally relevant excerpts without silently reactivating repealed law."""
from __future__ import annotations

from datetime import date
import re

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import CLAUSE_LINE_MARKER, ClauseNumber, parse_clause_number
from VietLawAssist_Cloud_V2.rag.effective_text import vietnam_today
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.query_parser import ParsedQuery


_POINT = re.compile(r"(?m)^[ \t]*([a-zđ])\)[ \t]+")
_EVENT = re.compile(r"(?<!\d)(\d{1,2})([./-])(\d{1,2})\2(\d{4})(?!\d)")
ORDER_LAW = "ND1442021_D7"
ORDER_SOURCES = (ORDER_LAW, "XLVPHC2012_D5", "XLVPHC2012_D2")
HELMET_SOURCES = ("TTATGTDB2024_D33", "ND1682024_D7", "XLVPHC2012_D5")


def single_incident(query: ParsedQuery) -> bool:
    """Exclude competing events before prioritizing a single-law evidence bundle."""
    return not re.search(
        r"\b(?:thuong tich|ton thuong|gay thuong|danh nguoi|danh nhau|chet nguoi|"
        r"hai hanh vi|nhieu hanh vi|hanh vi thu hai|trom cap|boi thuong|lap ho so|lap bien ban|"
        r"nam truoc|thang truoc|truoc do|sau do mot|ngay phat hien|ap dung hoi to|quy dinh moi)\b",
        query.normalized_ascii,
    )


def event_date(query: ParsedQuery) -> date | None:
    if not single_incident(query):
        return None
    matches = _EVENT.findall(query.normalized_nfc)
    if not re.search(r"^\s*(?:(?:vào|hôm)\s+)?(?:ngày\s+)?\d{1,2}[./-]", query.normalized_nfc, re.I):
        return None
    if len(matches) != 1 or len(re.findall(r"\b(?:19|20)\d{2}\b", query.normalized_ascii)) != 1:
        return None
    day, _, month, year = matches[0]
    try:
        event = date(int(year), int(month), int(day))
    except ValueError:
        return None
    return event if event <= vietnam_today() else None


def order_at_event(query: ParsedQuery) -> bool:
    if (query.mode != ArchetypeMode.VPPL_ELEMENTS or query.citations or query.out_of_corpus_law_mentioned
            or query.historical_laws or set(query.mentioned_laws) - {"ND1442021", "XLVPHC2012"}):
        return False
    norm = query.normalized_ascii
    if not (re.search(r"\b(?:ruou|bia)\b", norm) and re.search(r"\bmat trat tu\b", norm)):
        return False
    if re.search(r"\b(?:hien hanh|hien nay|bay gio|so sanh|doi chieu|luat moi|ngay xet xu)\b", norm):
        return False
    day = event_date(query)
    return bool(day and date(2022, 1, 1) <= day < date(2025, 12, 15))


def extract_points(content: str, number: ClauseNumber, points: tuple[str, ...]) -> str:
    """Return the clause lead and complete, uniquely identified points in text order."""
    clauses = list(CLAUSE_LINE_MARKER.finditer(content))
    wanted = [i for i, mark in enumerate(clauses) if parse_clause_number(mark[1]) == number]
    if len(wanted) != 1:
        return ""
    idx = wanted[0]
    end = clauses[idx+1].start() if idx+1 < len(clauses) else len(content)
    text = content[clauses[idx].end():end].strip()
    if not points:
        return f"{number}. {text}" if text else ""
    markers = list(_POINT.finditer(text))
    if not markers or any(sum(m[1] == p for m in markers) != 1 for p in points):
        return ""
    lead = text[:markers[0].start()].strip()
    if not lead:
        return ""
    parts = [f"{number}. {lead}"]
    for i, mark in enumerate(markers):
        if mark[1] in points:
            stop = markers[i+1].start() if i+1 < len(markers) else len(text)
            parts.append(text[mark.start():stop].strip())
    return "\n".join(parts)


_EXCERPTS = {
    "ND1682024_D7": (2, ("h", "i")),
    "TTATGTDB2024_D33": (2, ()),
    "XLVPHC2012_D5": (1, ("a",)),
    "XLVPHC2012_D2": (1, ()),
    ORDER_LAW: (2, ("a",)),
}


def relevant_excerpt(doc: RetrievedDoc) -> RetrievedDoc | None:
    clause, points = _EXCERPTS[doc.doc_id]
    text = extract_points(doc.content, clause, points)
    if not text:
        return None
    if doc.doc_id == "XLVPHC2012_D5" and "từ đủ 16 tuổi" not in text:
        return None
    if doc.doc_id == ORDER_LAW and (
        doc.is_active or doc.effective_date != "2022-01-01" or not doc.deprecation_warning
    ):
        return None
    return doc.model_copy(update={"content": text})


def point_in_scope(query: ParsedQuery, document: RetrievedDoc, clause: int | None, preceding: str) -> bool:
    """Enforce the actual excerpt for a scoped VPPL answer, not merely article existence."""
    if query.mode != ArchetypeMode.VPPL_ELEMENTS or query.citations or document.doc_id not in _EXCERPTS:
        return True
    norm = query.normalized_ascii
    if order_at_event(query):
        scope = ORDER_SOURCES
    elif (single_incident(query) and re.search(r"\b(?:mu bao hiem|dau tran)\b", norm)
          and re.search(r"\b(?:mo to|xe (?:gan )?may)\b", norm)
          and re.search(r"\b(?:lai xe|dieu khien)\b", norm) and re.search(r"\b202[56]\b", norm)
          and not re.search(r"\b(?:19\d\d|20[01]\d|202[0-4])\b", norm)):
        scope = HELMET_SOURCES
    else:
        return True
    if document.doc_id not in scope:
        return True
    expected, points = _EXCERPTS[document.doc_id]
    if not relevant_excerpt(document) or clause not in (None, expected):
        return False
    point = re.search(r"\bđiểm\s+([a-zđ])\)?\s*,?\s*$", preceding, re.I)
    if not point:
        return True
    mark = point[1].casefold()
    if mark == "i" and document.doc_id == "ND1682024_D7" and not re.search(
        r"\b(?:cho nguoi|cho [a-z]+ ngoi|nguoi ngoi|nguoi duoc cho|hanh khach|ngoi sau)\b", norm,
    ):
        return False
    return mark in points and clause == expected
