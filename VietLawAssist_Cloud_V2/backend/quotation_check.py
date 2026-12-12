"""Check explicit statutory quotations against the supplied RAG passages."""

import re
import unicodedata
from collections.abc import Iterator, Sequence

from VietLawAssist_Cloud_V2.data.text_norm import CLAUSE_LINE_RE, normalize_for_search
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.query_parser import CitationRef, parse_legal_query


_HEADING = re.compile(
    r"^(?:(?:theo |dẫn |trích (?:dẫn )?)?nguyên\s+văn\b|"
    r"(?:theo |tại )?(?:khoản|điều)\b.*\bnguyên\s+văn\b)",
    re.IGNORECASE,
)
_NON_ASSERTION = re.compile(
    r"\b(?:vi du|de bai|bai tap|dien giai|gia su|neu|khong phai|khong trich|"
    r"co dung|co phai|hay khong|dung khong|sua doi|bo sung|hop nhat|phien ban|ban goc|diem [a-z])\b"
)
_MARKDOWN_PREFIX = re.compile(r"^\s*(?:#{1,6}\s+|[-*+]\s+|\d+[.)]\s+)")
_QUOTES = {"“": "”", "‘": "’", "«": "»", '"': '"', "'": "'"}
_OMISSION = re.compile(r"\[\s*\.{3}\s*\]|\(\s*\.{3}\s*\)|\.{3,}")
_WORD = re.compile(r"\d+(?:[.,]\d+)+|[^\W_]+")
_YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
_CLAUSE_LABEL = re.compile(r"^(?:khoản\s+)?(\d+)[.)]\s+", re.IGNORECASE)
_EXAMPLE_LABEL = re.compile(r"^(?:vi du|de bai|bai tap)\b")
_ASSERTION_WORDS = re.compile(
    r"\b(?:trich dan|nguyen van|quy dinh|nhu sau|sau day|noi dung|doan dau|"
    r"doan cuoi|trich|theo|dan|cua|tai|la)\b"
)
_MARKUP = "*_ `"


def _claims(text: str) -> Iterator[tuple[str, str]]:
    lines = unicodedata.normalize("NFKC", text).splitlines()
    prior = ""
    for index, line in enumerate(lines):
        line = _MARKDOWN_PREFIX.sub("", line).strip().strip(_MARKUP)
        if not line:
            continue
        heading, colon, payload = line.partition(":")
        heading = " ".join(heading.strip(_MARKUP).split())
        normalized = normalize_for_search(heading)
        inside_example = _EXAMPLE_LABEL.match(prior)
        prior = normalized
        if (
            not _HEADING.match(heading)
            or _NON_ASSERTION.search(normalized)
            or inside_example
            or line.endswith("?")
        ):
            continue

        payload = payload.strip(_MARKUP)
        quote_lines = []
        if not payload:
            for following in lines[index + 1:]:
                following = following.strip()
                if following.startswith(">"):
                    quote_lines.append(following[1:].strip())
                elif quote_lines:
                    break
                elif following:
                    if following[0] in _QUOTES:
                        quote_lines.append(following)
                    break
            payload = "\n".join(quote_lines)
        if not payload or (not colon and not quote_lines):
            continue
        if payload[0] in _QUOTES:
            delimiter = _QUOTES[payload[0]]
            close = payload.find(delimiter, 1)
            if close < 0 and not quote_lines:
                for following in lines[index + 1:]:
                    if not following.strip():
                        break
                    payload += "\n" + following.strip()
                    close = payload.find(delimiter, 1)
                    if close >= 0:
                        break
            if close < 0:
                continue
            payload = payload[1:close]
        yield heading, payload


def _tokens(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    normalized = re.sub(r"(?<=\d)[ \t]*([.,])[ \t]*(?=\d)", r"\1", normalized)
    return " ".join(_WORD.findall(normalized))


def _contains_quote(passage: str, fragments: list[str]) -> bool:
    source = f" {_tokens(passage)} "
    start = 0
    for fragment in fragments:
        match = f" {fragment} "
        offset = source.find(match, start)
        if offset == -1:
            return False
        start = offset + len(match) - 1
    return True


def _scope(heading: str, evidence: Sequence[RetrievedDoc]) -> tuple[CitationRef, list[RetrievedDoc]] | None:
    parsed = parse_legal_query(heading)
    if (
        len(parsed.citations) != 1 or parsed.out_of_corpus_law_mentioned
        or len(parsed.mentioned_laws) + len(parsed.historical_laws) > 1
    ):
        return None
    reference = parsed.citations[0]
    qualifier = heading.replace(reference.raw_match, "", 1)
    years = set(_YEAR.findall(qualifier))
    candidates = [
        doc for doc in evidence
        if doc.doc_type == "article" and doc.article_number == reference.article_number
        and (reference.law_code is None or doc.law_code == reference.law_code)
    ]
    if years:
        candidates = [
            doc for doc in candidates
            if years <= set(_YEAR.findall(f"{doc.law_code or ''} {doc.law_name or ''}"))
        ]
    if reference.law_code is None:
        law_text = " ".join(_ASSERTION_WORDS.sub(" ", normalize_for_search(qualifier)).split())
        if law_text:
            candidates = [
                doc for doc in candidates
                if law_text in {normalize_for_search(doc.law_name or ""), normalize_for_search(doc.law_code or "")}
            ]
    laws = {doc.law_code or doc.law_name for doc in candidates}
    if not candidates or len(laws) != 1 or None in laws:
        return None
    return reference, candidates


def _passages(doc: RetrievedDoc, clause: int | None) -> Iterator[tuple[str, bool]]:
    contents = (doc.content,) if clause is None else (doc.content, doc.comparison_content)
    for content in contents:
        if not content or not content.strip():
            continue
        content = unicodedata.normalize("NFKC", content).strip()
        starts_with_clause_label = content.casefold().startswith("khoản ")
        content = re.sub(r"(?im)^([ \t]*)khoản[ \t]+(?=\d+[.)])", r"\1", content)
        marks = list(CLAUSE_LINE_RE.finditer(content))
        if clause is None:
            excerpt = starts_with_clause_label
            if marks:
                numbers = [int(mark.group(1)) for mark in marks]
                excerpt = excerpt or numbers != list(range(1, numbers[-1] + 1))
            yield f"{doc.title}\n{content}", not excerpt and _is_complete(content)
            continue
        for index, mark in enumerate(marks):
            if int(mark.group(1)) == clause:
                end = marks[index + 1].start() if index + 1 < len(marks) else len(content)
                passage = content[mark.end():end].strip()
                if passage:
                    yield passage, _is_complete(passage)


def _is_complete(passage: str) -> bool:
    return passage.rstrip(' ”’»"\')]').endswith((".", "!", "?", ";")) and not _OMISSION.search(passage)


def quotation_issue(text: str, evidence: Sequence[RetrievedDoc]) -> str | None:
    """Report a mismatched explicit quotation only when matching evidence is present."""
    for heading, payload in _claims(text):
        if not (scope := _scope(heading, evidence)):
            continue
        reference, docs = scope
        clause = reference.clause_number
        if clause is not None and (label := _CLAUSE_LABEL.match(payload)):
            if int(label.group(1)) == clause:
                payload = payload[label.end():]
        fragments = [words for part in _OMISSION.split(payload) if (words := _tokens(part))]
        if not fragments:
            continue
        passages = [passage for doc in docs for passage in _passages(doc, clause)]
        if passages and all(complete for _, complete in passages) and not any(
            _contains_quote(passage, fragments) for passage, _ in passages
        ):
            provision = f"Điều {reference.article_number}"
            if clause is not None:
                provision = f"khoản {clause} {provision}"
            return f"Phần tự nhận trích nguyên văn {provision} không khớp với văn bản được cung cấp."
    return None