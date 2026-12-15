"""Read official, dated provisions for principal and supplementary penalties."""

from dataclasses import replace
from datetime import date
import re
from typing import Sequence

from ..data.text_norm import CLAUSE_LINE_MARKER, normalize_for_search, parse_clause_number
from ..rag.fts_search import RetrievedDoc
from ..symbolic.criminal_age_v2 import StatutoryPenaltyBracket, statutory_penalty_bracket
from .source_provenance import _verbatim_excerpt, applicability


_SUPPLEMENT_CLAUSE = re.compile(r"^(?:\d+ )?nguoi pham toi con co the bi\b")
_PENALTY_REGIMEN = re.compile(r"^(?:2 )?hinh phat bo sung bao gom\b")
_PRINCIPAL_REGIMEN = re.compile(r"^(?:1 )?hinh phat chinh bao gom\b")


def _active_blhs_articles(evidence: Sequence[RetrievedDoc], as_of: date, article: int):
    return (
        doc for doc in evidence
        if doc.doc_type == "article"
        and doc.doc_id == f"BLHS2015_D{article}"
        and doc.law_code == "BLHS2015"
        and doc.article_number == article
        and applicability(doc, as_of) == "active_in_snapshot"
    )


def dated_offence_bracket(
    evidence: Sequence[RetrievedDoc], as_of: date, article: int, clause: int,
) -> StatutoryPenaltyBracket | None:
    """Bind the stated clause and offence heading to the same checked edition."""
    candidates = {
        (doc.effective_date, doc.verification_source, doc.content, doc.title, doc.source_doc)
        for doc in _active_blhs_articles(evidence, as_of, article)
    }
    if len(candidates) != 1:
        return None
    _, _, content, heading, edition = candidates.pop()
    passage = _verbatim_excerpt(content, clause, None)
    bracket = statutory_penalty_bracket(article, clause, f"BLHS2015_D{article}_K{clause}", passage)
    if bracket is None:
        return None
    title = re.fullmatch(rf"Điều\s+{article}\.\s+(Tội\s+[^\r\n]+)", heading, flags=re.I)
    instruments = re.fullmatch(r"\d+/\d{4}/QH\d+(?:,\s*\d+/\d{4}/QH\d+)*", edition or "")
    return replace(bracket, resolution=bracket.resolution.model_copy(update={
        "offense_title": title[1].strip() if title else None,
        "offense_instrument": instruments[0] if instruments else None,
    }))


def supporting_penalty_sources(evidence: Sequence[RetrievedDoc], as_of: date, article: int) -> dict[int, str]:
    """Require one verified version per relevant article from the active edition at as_of."""
    result = {}
    for number in (9, 12, 32, article):
        candidates = {
            (doc.effective_date, doc.verification_source, doc.content)
            for doc in _active_blhs_articles(evidence, as_of, number)
        }
        if len(candidates) == 1:
            _, _, result[number] = candidates.pop()
    return result


def verified_penalty_brackets(sources: dict[int, str], article: int) -> tuple[
    dict[int, StatutoryPenaltyBracket], dict[int, str],
]:
    """Use exact numbered clauses in the checked article. Point subunits never set a bracket."""
    if set(sources) != {9, 12, 32, article}:
        return {}, {}
    principal_rule = normalize_for_search(_verbatim_excerpt(sources[32], 1, None))
    supplement_rule = normalize_for_search(_verbatim_excerpt(sources[32], 2, None))
    if not (
        _PRINCIPAL_REGIMEN.search(principal_rule)
        and _PENALTY_REGIMEN.search(supplement_rule)
        and "muc cao nhat cua khung hinh phat" in normalize_for_search(sources[9])
        and "tu du 16 tuoi" in normalize_for_search(_verbatim_excerpt(sources[12], 1, None))
    ):
        return {}, {}
    source = sources[article]
    principal = {}
    supplements = {}
    for marker in CLAUSE_LINE_MARKER.finditer(source):
        number = parse_clause_number(marker[1])
        if type(number) is not int:
            continue
        clause = _verbatim_excerpt(source, number, None)
        if _SUPPLEMENT_CLAUSE.search(normalize_for_search(clause)):
            supplements[number] = clause
        elif bracket := statutory_penalty_bracket(article, number, f"BLHS2015_D{article}_K{number}", clause):
            principal[number] = bracket
    return principal, supplements


def render_penalty_classification(proof: dict) -> str:
    article = proof["article_number"]
    principal = proof["principal_clause"]
    supplement = proof["supplemental_clause"]
    statement = proof["supplemental_text"]
    return (
        "**Vai trò của hình phạt bổ sung.** "
        f"Khoản {supplement} Điều {article} BLHS 2015 quy định hình phạt bổ sung theo khoản 2 Điều 32 BLHS 2015. "
        f"Quy định ghi “{statement}” "
        f"Để phân loại theo Điều 9 BLHS 2015, dùng mức cao nhất của khung hình phạt chính "
        f"tại khoản {principal} Điều {article} BLHS 2015 là {proof['principal_maximum']}. "
        "Hình phạt bổ sung không làm thay đổi loại tội. "
        "Việc áp dụng hình phạt cụ thể cần căn cứ riêng, đặc biệt đối với người dưới 18 tuổi."
    )
