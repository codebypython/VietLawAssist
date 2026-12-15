"""Recover point qualifiers for the article and clause references used by audit."""

from __future__ import annotations

from collections.abc import Iterator
import re

from VietLawAssist_Cloud_V2.data.text_norm import ClauseNumber, normalize_for_search
from VietLawAssist_Cloud_V2.rag.query_parser import (
    _ART_BLOCK_RE,
    _CLAUSE_BEFORE_ART_RE,
    _DOTTED_PROVISION_RE,
    _citation_segments,
    _dotted_reference,
    ParsedQuery,
    clause_numbers,
    parse_legal_query,
)


_POINT_WORD = r"(?:điểm|diem)"
_POINT_LETTER = r"(?<!\w)\(?([a-zđ])\)?(?!\w)"
_LIST_SEPARATOR = r"\s*(?:,\s*(?:(?:và|va|hoặc|hoac)\s+)?|\b(?:và|va|hoặc|hoac)\s+)"
_POINT_LIST = rf"\b{_POINT_WORD}\s+{_POINT_LETTER}(?:{_LIST_SEPARATOR}(?:{_POINT_WORD}\s+)?{_POINT_LETTER})*"
_POINT_PREFIX = re.compile(rf"({_POINT_LIST})\s*,?\s*$", re.IGNORECASE)
_POINT_SUFFIX = re.compile(rf"\s*,?\s*({_POINT_LIST})", re.IGNORECASE)
_POINT_TOKEN = re.compile(_POINT_LETTER, re.IGNORECASE)
_VIEWPOINT = re.compile(r"\bquan\s+$", re.IGNORECASE)
_NEXT_PROVISION = re.compile(r"\s*,?\s*(?:khoản|khoan|điều|dieu)\s+\d", re.IGNORECASE)

_NUMBERED_INSTRUMENT = re.compile(
    r"\b(?:bộ luật|bo luat|luật|luat|nghị định|nghi dinh|nghị quyết|nghi quyet|"
    r"quyết định|quyet dinh|thông tư|thong tu)"
    r"(?:[ 	]+(?:[^\W\d_]+[ 	]+){0,12}(?:số|so))?"
    r"[ 	]+(?P<number>[0-9]{1,4}[ 	]*/[ 	]*[0-9]{4}[ 	]*/[ 	]*"
    r"[a-zđ][a-zđ0-9]*(?:[-–][a-zđ][a-zđ0-9]*)*)\b",
    re.IGNORECASE,
)


CitationKey = tuple[str | None, int, ClauseNumber | None]


def _point_mentions(segment: str) -> Iterator[tuple[tuple[int, ...], tuple[ClauseNumber, ...], tuple[str, ...]]]:
    # Keep character positions while treating Markdown emphasis as spacing.
    segment = re.sub(r"[*_\x60]", " ", segment)
    clause_first = list(_CLAUSE_BEFORE_ART_RE.finditer(segment))
    article_first = [
        match for match in _ART_BLOCK_RE.finditer(segment)
        if match[2] and not any(clause.start() <= match.start() < clause.end() for clause in clause_first)
    ]
    for match in (*clause_first, *article_first):
        prefix = _POINT_PREFIX.search(segment, 0, match.start())
        if prefix and _VIEWPOINT.search(segment, 0, prefix.start()):
            prefix = None
        suffix = _POINT_SUFFIX.match(segment, match.end())
        if suffix and _NEXT_PROVISION.match(segment, suffix.end()):
            # The point phrase introduces the following provision.
            suffix = None
        if not (prefix or suffix):
            continue

        clause_list, article_list = match.groups() if match.re is _CLAUSE_BEFORE_ART_RE else reversed(match.groups())
        points = tuple(
            token.casefold()
            for qualifier in (prefix, suffix)
            if qualifier
            for token in _POINT_TOKEN.findall(qualifier[1])
        )
        yield (
            tuple(map(int, re.findall(r"\d+", article_list))),
            tuple(clause_numbers(clause_list)),
            points,
        )


def cited_points(parsed: ParsedQuery) -> dict[CitationKey, tuple[str, ...]]:
    """Preserve point qualifiers even if the parser deduplicated their parent citations."""
    points_by_citation: dict[CitationKey, dict[str, None]] = {}
    for match in _DOTTED_PROVISION_RE.finditer(parsed.normalized_nfc):
        if match["point"] is not None:
            ref = _dotted_reference(match)
            key = (ref.law_code, ref.article_number, ref.clause_number)
            points_by_citation.setdefault(key, {})[match["point"].strip().casefold()] = None
    if not re.search(rf"\b{_POINT_WORD}\b", parsed.normalized_nfc, re.IGNORECASE):
        return {key: tuple(points) for key, points in points_by_citation.items()}

    multiple_scopes = (
        len(parsed.mentioned_laws) + len(parsed.historical_laws) + bool(parsed.out_of_corpus_law_mentioned) > 1
    )
    segments = (
        (parse_legal_query(segment) for segment in _citation_segments(parsed.normalized_nfc))
        if multiple_scopes
        else (parsed,)
    )
    for segment in segments:
        for articles, clauses, points in _point_mentions(segment.normalized_nfc):
            for citation in segment.citations:
                if citation.article_number in articles and citation.clause_number in clauses:
                    key = (citation.law_code, citation.article_number, citation.clause_number)
                    points_by_citation.setdefault(key, {}).update(dict.fromkeys(points))

    return {key: tuple(points) for key, points in points_by_citation.items()}


def cited_instrument_numbers(parsed: ParsedQuery) -> dict[CitationKey, tuple[str, ...]]:
    """Retain an explicit instrument number from a single citation scope for audit."""
    if "/" not in parsed.normalized_nfc:
        return {}

    global_scopes = parsed.mentioned_laws + parsed.historical_laws
    one_global_scope = len(global_scopes) == 1 and not parsed.out_of_corpus_law_mentioned
    numbers_by_citation: dict[CitationKey, dict[str, str]] = {}
    for line in parsed.normalized_nfc.splitlines():
        for segment in _citation_segments(line):
            numbers = {
                normalize_for_search(match["number"]): match["number"]
                for match in _NUMBERED_INSTRUMENT.finditer(segment)
            }
            if len(numbers) != 1:
                continue
            for ref in parse_legal_query(segment).citations:
                law_code = ref.law_code
                if law_code is None and one_global_scope:
                    law_code = global_scopes[0]
                key = (law_code, ref.article_number, ref.clause_number)
                numbers_by_citation.setdefault(key, {}).update(numbers)
    return {key: tuple(numbers.values()) for key, numbers in numbers_by_citation.items()}
