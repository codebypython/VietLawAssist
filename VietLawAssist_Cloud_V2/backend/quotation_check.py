"""Check explicit statutory quotations and rule attributions against supplied passages."""

import re
import unicodedata
from collections.abc import Iterator, Sequence

from VietLawAssist_Cloud_V2.data.text_norm import (
    CLAUSE_LINE_MARKER, CLAUSE_NUMBER_PATTERN, ClauseNumber, normalize_for_search, parse_clause_number,
)
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.query_parser import LAW_ALIAS_MAP, CitationRef, parse_legal_query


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
_CLAUSE_LABEL = re.compile(rf"^(?:khoản\s+)?({CLAUSE_NUMBER_PATTERN})[.)]\s+", re.IGNORECASE)
_EXAMPLE_LABEL = re.compile(r"^(?:vi du|de bai|bai tap)\b")
_ASSERTION_WORDS = re.compile(
    r"\b(?:trich dan|nguyen van|quy dinh|nhu sau|sau day|noi dung|doan dau|"
    r"doan cuoi|trich|theo|dan|cua|tai|la)\b"
)
_MARKUP = "*_ `"


def _claims(text: str, evidence: Sequence[RetrievedDoc]) -> Iterator[tuple[str, str]]:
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
        # A quotation with an explicit lettered clause is scoped even when
        # it uses "Theo khoản 3a..." instead of the words "nguyên văn".
        lettered_quote = (
            colon and payload.strip(_MARKUP)[:1] in _QUOTES
            and any(isinstance(ref.clause_number, str) for ref in parse_legal_query(heading).citations)
        )
        if (_NON_ASSERTION.search(normalized) and not lettered_quote) or inside_example or line.endswith("?"):
            continue

        payload = payload.strip(_MARKUP)
        if not (_HEADING.match(heading) or lettered_quote):
            if colon and _literal_source_quote(heading, payload, evidence):
                yield heading, payload[1:payload.index(_QUOTES[payload[0]], 1)]
            continue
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


def _literal_source_quote(heading: str, payload: str, evidence: Sequence[RetrievedDoc]) -> bool:
    """Recognize a source-only label followed by an explicitly delimited passage."""
    if not payload or payload[0] not in _QUOTES:
        return False
    end = payload.find(_QUOTES[payload[0]], 1)
    if end < 0 or payload[end + 1:].strip(_MARKUP + ".") or len(_tokens(payload[1:end]).split()) < 8:
        return False
    if not (scope := _scope(heading, evidence)):
        return False
    reference, docs = scope
    qualifier = normalize_for_search(heading.replace(reference.raw_match, "", 1))
    qualifier = re.sub(r"^(?:(?:theo|tai|can cu(?: vao)?)\b\s*)?(?:cua\b\s*)?", "", qualifier)

    if not qualifier:
        return True
    for doc in docs:
        code = doc.law_code or ""
        aliases = {normalize_for_search(code), normalize_for_search(doc.law_name or ""),
                   *LAW_ALIAS_MAP.get(code, ())}
        if qualifier in aliases:
            return True
        year = _YEAR.search(code)
        if year and any(
            qualifier in (f"{alias} {year[0]}", f"{alias} nam {year[0]}")
            for alias in aliases if alias and not _YEAR.search(alias)
        ):
            return True
    return False


def _passages(doc: RetrievedDoc, clause: ClauseNumber | None) -> Iterator[tuple[str, bool]]:
    contents = (doc.content,) if clause is None else (doc.content, doc.comparison_content)
    for content in contents:
        if not content or not content.strip():
            continue
        content = unicodedata.normalize("NFKC", content).strip()
        starts_with_clause_label = content.casefold().startswith("khoản ")
        marks = list(CLAUSE_LINE_MARKER.finditer(content))
        if clause is None:
            excerpt = starts_with_clause_label
            if marks:
                numbers = [int(mark[1]) for mark in marks if mark[1].isdecimal()]
                excerpt = excerpt or not numbers or numbers != list(range(1, numbers[-1] + 1))
            yield f"{doc.title}\n{content}", not excerpt and _is_complete(content)
            continue
        for index, mark in enumerate(marks):
            if parse_clause_number(mark[1]) == clause:
                end = marks[index + 1].start() if index + 1 < len(marks) else len(content)
                passage = content[mark.end():end].strip()
                if passage:
                    yield passage, _is_complete(passage)


def _is_complete(passage: str) -> bool:
    return passage.rstrip(' ”’»"\')]').endswith((".", "!", "?", ";")) and not _OMISSION.search(passage)


def _unique_quote_article(
    fragments: list[str], reference: CitationRef, cited_docs: Sequence[RetrievedDoc],
    evidence: Sequence[RetrievedDoc],
) -> int | None:
    """Find a full, contiguous quotation in one other article of the same law."""
    if len(fragments) != 1 or len(fragments[0].split()) < 8:
        return None
    scopes = {(doc.law_code, doc.is_active) for doc in cited_docs}
    if len(scopes) != 1:
        return None
    law_code, is_active = next(iter(scopes))
    if not law_code:
        return None

    matches = {
        doc.article_number for doc in evidence
        if doc.doc_type == "article" and doc.law_code == law_code and doc.is_active == is_active
        and doc.article_number is not None and doc.article_number != reference.article_number
        and any(
            complete and _contains_quote(passage.removeprefix(f"{doc.title}\n"), fragments)
            for passage, complete in _passages(doc, None)
        )
    }
    return next(iter(matches)) if len(matches) == 1 else None


def quotation_issue(text: str, evidence: Sequence[RetrievedDoc]) -> str | None:
    """Report a mismatched explicit quotation only when matching evidence is present."""
    for heading, payload in _claims(text, evidence):
        if not (scope := _scope(heading, evidence)):
            continue
        reference, docs = scope
        clause = reference.clause_number
        if clause is not None and (label := _CLAUSE_LABEL.match(payload)):
            printed = parse_clause_number(label[1])
            if printed == clause:
                payload = payload[label.end():]
            elif isinstance(clause, str) or isinstance(printed, str):
                return f"Phần trích ghi khoản {printed} nhưng lại dẫn khoản {clause} Điều {reference.article_number}."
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
            issue = f"Phần tự nhận trích nguyên văn {provision} không khớp với văn bản được cung cấp."
            if (other := _unique_quote_article(fragments, reference, docs, evidence)) is not None:
                issue += f" Đoạn này xuất hiện trong Điều {other} của cùng văn bản đã cung cấp. Hãy đối chiếu nguồn trực tiếp."
            return issue
    return None

_SENTENCE_BREAK = re.compile(r"\n+|(?<=[.!?])\s+")
_RULE_LEAD = re.compile(r"^(?:theo|căn cứ(?: vào)?)\s+(?:khoản|điều)\b", re.IGNORECASE)
_RULE_VERB = re.compile(
    r"^((?:khoản|điều)\b[^:;,!?]*?)\s+(?:quy định|nêu rõ)(?:\s+rằng)?\b[\s:]+(.+)",
    re.IGNORECASE,
)
_EXAMPLE_CONTEXT = re.compile(r"^(?:vi du|phan vi du|de bai|bai tap|gia su)\b")
_REBUTTAL = re.compile(
    r"^(?:tuy nhien |thuc ra )?(?:(?:nhan dinh|menh de|cach hieu|ket luan|lap luan|"
    r"phat bieu|dieu) (?:nay|do|tren) (?:la )?)?(?:sai(?: lam)?|khong (?:dung|chinh xac))"
    r"(?:$| (?:vi|boi vi|theo|voi)\b)"
)
_POLARITY = {
    "phải": ("không phải", "không cần", "không bắt buộc"),
    "có thể": ("không thể",),
    "có quyền": ("không có quyền",),
    "có nghĩa vụ": ("không có nghĩa vụ",),
    "được phép": ("không được phép",),
    "được quyền": ("không được quyền",),
    "bao gồm": ("không bao gồm",),
    "chịu": ("không chịu",),
}
_OPPOSITES = {
    **_POLARITY,
    **{negative: (positive,) for positive, negatives in _POLARITY.items() for negative in negatives},
}
_PREDICATE = re.compile(r"\b(?:" + "|".join(sorted(_OPPOSITES, key=len, reverse=True)) + r")\b")


def _attributed_rules(text: str) -> Iterator[tuple[str, str, bool]]:
    """Return direct attributions, excluding quoted and explicitly rejected statements."""
    parts = []
    follows_example_heading = False
    for paragraph in re.split(r"\n[ \t]*\n", unicodedata.normalize("NFKC", text)):
        sentences = [
            _MARKDOWN_PREFIX.sub("", sentence).replace("**", "").strip(_MARKUP)
            for sentence in _SENTENCE_BREAK.split(paragraph)
            if sentence.strip()
        ]
        if not sentences:
            continue
        example = _EXAMPLE_CONTEXT.match(normalize_for_search(sentences[0]))
        parts.extend((sentence, bool(example) or follows_example_heading) for sentence in sentences)
        follows_example_heading = bool(example) and len(sentences) == 1 and sentences[0].endswith(":")

    for index, (sentence, in_example) in enumerate(parts):
        if (
            in_example or sentence.endswith("?") or sentence.startswith(">")
            or any(quote in sentence for quote in (*_QUOTES, *_QUOTES.values()))
            or (index + 1 < len(parts) and _REBUTTAL.match(normalize_for_search(parts[index + 1][0])))
        ):
            continue
        if (lead := _RULE_VERB.match(sentence)):
            heading, rule = lead.groups()
            yield heading, rule, True
        elif _RULE_LEAD.match(sentence):
            fields = re.split(r"[,:]", sentence, maxsplit=1)
            if len(fields) == 2:
                yield fields[0], fields[1], False


def _complete_source_sentences(docs: Sequence[RetrievedDoc], clause: ClauseNumber | None) -> set[str]:
    passages = [
        (passage.removeprefix(f"{doc.title}\n"), complete)
        for doc in docs for passage, complete in _passages(doc, clause)
    ]
    if not passages or not all(complete for _, complete in passages):
        return set()
    return {
        words
        for passage, _ in passages
        for sentence in _SENTENCE_BREAK.split(passage)
        if (words := _tokens(_CLAUSE_LABEL.sub("", sentence)))
    }


def _different_provision(
    statement: str, reference: CitationRef, original: RetrievedDoc,
    evidence: Sequence[RetrievedDoc], source_sentences: set[str],
) -> str | None:
    candidates = set()
    for doc in evidence:
        if doc.doc_type != "article" or doc.law_code != original.law_code or doc.is_active != original.is_active:
            continue
        if doc.article_number != reference.article_number:
            alternatives = ((None, f"Điều {doc.article_number}"),)
        elif reference.clause_number is not None:
            alternatives = (
                (number, f"khoản {number} Điều {doc.article_number}")
                for mark in CLAUSE_LINE_MARKER.finditer(doc.content)
                if (number := parse_clause_number(mark[1])) != reference.clause_number
            )
        else:
            continue
        for clause, label in alternatives:
            cross_reference = _tokens(label if clause is None else f"khoản {clause}")
            if (
                statement in _complete_source_sentences([doc], clause)
                and not any(f" {cross_reference} " in f" {source} " for source in source_sentences)
            ):
                candidates.add(label)
    return next(iter(candidates)) if len(candidates) == 1 else None


def source_context_issue(text: str, evidence: Sequence[RetrievedDoc]) -> str | None:
    """Detect a reversed predicate or misplaced statutory text in direct attributions."""
    for heading, rule, direct_text_claim in _attributed_rules(text):
        if re.search(r"\bdiem [a-z]\b", normalize_for_search(heading)) or not (scope := _scope(heading, evidence)):
            continue
        reference, docs = scope
        statement = _tokens(rule)
        if len(statement.split()) < 8:
            continue
        source = _complete_source_sentences(docs, reference.clause_number)
        if not source or statement in source:
            continue

        provision = f"Điều {reference.article_number}"
        if reference.clause_number is not None:
            provision = f"khoản {reference.clause_number} {provision}"
        for match in _PREDICATE.finditer(statement):
            if any(
                statement[:match.start()] + opposite + statement[match.end():] in source
                for opposite in _OPPOSITES[match.group()]
            ):
                return f"Mệnh đề gán cho {provision} đảo nghĩa so với nội dung nguồn được cung cấp."
        if direct_text_claim and (other := _different_provision(statement, reference, docs[0], evidence, source)):
            return f"Mệnh đề gán cho {provision} trùng nội dung {other}. Hãy đối chiếu lại căn cứ trực tiếp."
    return None
