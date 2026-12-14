"""Recover point qualifiers for the article and clause references used by audit."""

from __future__ import annotations

from collections.abc import Iterator
import re

from VietLawAssist_Cloud_V2.data.text_norm import ClauseNumber
from VietLawAssist_Cloud_V2.rag.query_parser import (
    _ART_BLOCK_RE,
    _CLAUSE_BEFORE_ART_RE,
    _SEGMENT_SPLIT_RE,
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
    if not re.search(rf"\b{_POINT_WORD}\b", parsed.normalized_nfc, re.IGNORECASE):
        return {}

    multiple_scopes = (
        len(parsed.mentioned_laws) + len(parsed.historical_laws) + bool(parsed.out_of_corpus_law_mentioned) > 1
    )
    segments = (
        (parse_legal_query(segment) for segment in _SEGMENT_SPLIT_RE.split(parsed.normalized_nfc))
        if multiple_scopes
        else (parsed,)
    )
    points_by_citation: dict[CitationKey, dict[str, None]] = {}
    for segment in segments:
        for articles, clauses, points in _point_mentions(segment.normalized_nfc):
            for citation in segment.citations:
                if citation.article_number in articles and citation.clause_number in clauses:
                    key = (citation.law_code, citation.article_number, citation.clause_number)
                    points_by_citation.setdefault(key, {}).update(dict.fromkeys(points))

    return {key: tuple(points) for key, points in points_by_citation.items()}
