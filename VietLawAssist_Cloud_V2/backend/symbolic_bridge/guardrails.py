"""Shared imports for symbolic_bridge package."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import calendar
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from VietLawAssist_Cloud_V2.backend.age_penalty_classification import (
    dated_offence_bracket, render_penalty_classification,
    supporting_penalty_sources, verified_penalty_brackets,
)
from VietLawAssist_Cloud_V2.backend.citation_points import cited_instrument_numbers, cited_points
from VietLawAssist_Cloud_V2.backend.inheritance_death_order import (
    DeathOrder,
    DeathOrderUnclear,
    age_at_opening,
    declares_death,
    first_estate_only,
    joint_death_pairs,
    read_death_orders,
)
from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.backend.qppl_rules import repeats_penalty_as_qppl_disposition
from VietLawAssist_Cloud_V2.backend.tf_civil_basics import basic_source, indexed_passages_match
from VietLawAssist_Cloud_V2.backend.tf_verifier import (
    civil_test_source_requirements, tf_verdict_issue, verified_civil_test,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import (
    ArchetypeMode,
    CrimeSeverity,
    CriminalAgeInput,
    HeirNode,
    HeirRelation,
    HeirStatus,
    InheritanceCaseState,
    InheritanceSolverResult,
    PatchOperation,
)
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search, normalize_nfc
from VietLawAssist_Cloud_V2.qhpl_roles import role_conflict, sale_roles
from VietLawAssist_Cloud_V2.rag.administrative import (
    ORDER_LAW, extract_points, order_at_event, point_in_scope, relevant_excerpt,
)
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore, RetrievedDoc
from VietLawAssist_Cloud_V2.rag.legal_topics import injury_articles, is_oral_will_question
from VietLawAssist_Cloud_V2.rag.query_parser import ParsedQuery, parse_legal_query
from VietLawAssist_Cloud_V2.rag.unified_topics import asks_penalty_classification
from VietLawAssist_Cloud_V2.symbolic.age_tf import Verdict, assess_age_tf
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import (
    ART_12_CLAUSE_2_CATALOG,
    StatutoryPenaltyBracket,
    completed_penalty_brackets,
    match_art_12_clause_2,
    resolve_age_art_417_bltths,
    resolve_crime_severity,
    resolve_penalty_from_corpus,
    solve_criminal_age,
)
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import (
    apply_patches, estate_money_text, settlement_explanation, solve_inheritance,
)

from .preprocess import _expand_legal_text


# Explicit claim in the audited incident: no entitlement for a surviving spouse solely because
# the will excludes them. Phrase match is limited to direct assertions and skips quoted cases.
_ART_644_SPOUSE_CONTRADICTION = re.compile(
    r"^(?:(?:theo|can cu) )?dieu 644 (?:blds 2015|bo luat dan su 2015) "
    r"(?:vo|chong|vo chong) (?:bi )?mat toan bo quyen thua ke neu di chuc khong cho huong$"
)


_TWO_WITNESSES = re.compile(r"\b(?:it nhat|toi thieu) (?:0?2|hai) nguoi lam chung\b")
_FIVE_WORKING_DAYS = re.compile(r"\b(?:0?5|nam) ngay lam viec\b")
_ORAL_WILL_CONFIRMATION = re.compile(r"\b(?:cong chung|chung thuc)\b")
_CALENDAR_DAY_LIMIT = re.compile(
    r"\b(?:0?5|nam) ngay (?:theo lich|duong lich|lien tuc|ke ca ngay nghi)\b"
)


_ORAL_WILL_ANSWER_VERDICT = re.compile(
    r"^(?:ket luan )?(?:nhan dinh(?: (?:nay|tren))? (?:la )?)?(dung|sai)\b(?! mot phan\b)"
)
_WITNESS_RECORD = re.compile(
    r"\b(?:ngay (?:sau|lap tuc)\b[^.!?]{0,125}\bghi (?:chep|lai)|ghi (?:chep(?: lai)?|lai) ngay)\b"
)
_WITNESS_SIGNATURE = re.compile(r"\b(?:ky(?: ten)?|diem chi)\b")
_WITNESS_SIGNING_ACT = re.compile(
    r"\b(?:cung|(?:ho|hai nguoi|nguoi lam chung) (?:phai|deu)) (?:ky(?: ten)?|diem chi)\b"
)
_WITNESS_SUFFICIENCY_CLAIM = re.compile(
    r"^(?:(?:di chuc mieng|di chuc bang loi noi) )?chi can\b.{0,110}"
    r"\b(?:nguoi lam chung|nhan chung)\b.{0,110}"
    r"\b(?:la du|thi du|da hop phap|la hop phap|thi hop phap|duoc coi la hop phap)\b"
)
_NEGATED_WITNESS_SUFFICIENCY = re.compile(r"\b(?:khong|chua|khong phai)\b")
_WITNESS_RULE_REFERENCE = re.compile(
    r"\bnguoi lam chung (?:da )?neu (?:trong|o) (?:nhan dinh|de(?: bai)?) "
    r"(?:la dieu kien can|(?:thi )?chua du)\b"
)


def _oral_will_verdict(query: str) -> Optional[tuple[str, str, bool]]:
    """Return verdict, repair guidance and whether the premise is about witness acts."""
    if (
        _CALENDAR_DAY_LIMIT.search(query)
        and _ORAL_WILL_CONFIRMATION.search(query)
        and not _FIVE_WORKING_DAYS.search(query)
        and not re.search(r"\b(?:khong|chua|phan biet|so sanh)\b", query)
    ):
        return "sai", "Đối chiếu 05 ngày làm việc trong khoản 5 Điều 630 BLDS với số ngày theo lịch trong đề.", False
    if (
        not _TWO_WITNESSES.search(query)
        or not _WITNESS_RECORD.search(query)
        or not _WITNESS_SIGNATURE.search(query)
        or re.search(r"\b(?:cong chung|chung thuc|khong|chua|chi mot|duoi|hai lan)\b", query)
    ):
        return None
    if re.search(r"\bchi (?:duoc coi la )?hop phap neu\b", query):
        return (
            "dung",
            "Cụm “chỉ hợp pháp nếu” nêu điều kiện cần. Kiểm tra điều kiện về người làm chứng "
            "theo khoản 5 Điều 630 BLDS. Nêu riêng yêu cầu xác nhận trong 05 ngày làm việc vì điều kiện cần "
            "vẫn đúng khi điều luật còn đặt ra điều kiện khác.",
            True,
        )
    if re.search(r"\bchi can\b", query):
        return (
            "sai",
            "Cụm “chỉ cần” khẳng định điều kiện đủ. Khoản 5 Điều 630 BLDS còn yêu cầu xác nhận "
            "chữ ký hoặc điểm chỉ của người làm chứng trong 05 ngày làm việc.",
            True,
        )
    return None


def _applies_opposite_injury_article(text: str, article: int) -> bool:
    """Detect an express application of the competing provision to the case."""
    applies = re.compile(
        rf"\b(?:ap dung|cau thanh|pham toi|bi truy cuu|dinh toi)\b.{{0,110}}\bdieu {article}\b"
    )
    for sentence in re.split(r"[\n.!?;]", text):
        normalized = normalize_for_search(sentence)
        if re.search(r"\b(?:khong|neu|so sanh|phan biet|vi du)\b", normalized):
            continue
        if applies.search(normalized):
            return True
    return False


def _asserts_witness_sufficiency(text: str) -> bool:
    # An explicit claim in one sentence is different from quoting or rejecting
    # the premise in order to explain the additional confirmation requirement.
    for sentence in re.split(r"[\n.!?;]", text):
        if re.search(r'["“”]', sentence):
            continue
        normalized = normalize_for_search(sentence)
        claim = _WITNESS_SUFFICIENCY_CLAIM.match(normalized)
        if claim and not _NEGATED_WITNESS_SUFFICIENCY.search(claim[0]):
            return True
    return False


def _grounding_issue(
    parsed: ParsedQuery, text: str, verified_refs: set[tuple[Optional[str], int | str | None]]
) -> tuple[Optional[str], bool]:
    if (
        parsed.mode == ArchetypeMode.QPPL_STRUCTURE
        and len(parsed.citations) == 1
        and parsed.citations[0].law_code == "BLHS2015"
        and repeats_penalty_as_qppl_disposition(text)
    ):
        return (
            "Phần Quy định hiện chỉ lặp lại hình phạt trong phần Chế tài. "
            "Hãy tách quy tắc xử sự (kể cả quy tắc ngầm định) và các điều kiện áp dụng "
            "khỏi phần mô tả hình phạt.",
            False,
        )
    articles = injury_articles(parsed)
    if articles:
        primary = articles[0]
        opposite = 138 if primary == 134 else 134
        contradiction = _applies_opposite_injury_article(text, opposite)
        if contradiction or not any(article_id == f"BLHS2015_D{primary}" for article_id, _ in verified_refs):
            return f"Đối chiếu dấu hiệu lỗi trong đề với Điều {primary} BLHS và nêu căn cứ đó.", contradiction
    if parsed.mode != ArchetypeMode.TRUE_FALSE:
        return None, False
    if (issue := tf_verdict_issue(text))[0]:
        return issue
    if not is_oral_will_question(parsed):
        return None, False
    rule = _oral_will_verdict(parsed.normalized_ascii)
    if rule is None:
        return None, False
    expected, repair_instruction, witness_premise = rule
    answer = normalize_for_search(text)
    verdict = _ORAL_WILL_ANSWER_VERDICT.match(answer)
    if verdict is not None and verdict.group(1) != expected:
        return repair_instruction, True
    if witness_premise and _asserts_witness_sufficiency(text):
        return (
            "Phân biệt điều kiện cần về người làm chứng với điều kiện đủ. "
            "Khoản 5 Điều 630 BLDS còn yêu cầu xác nhận chữ ký hoặc điểm chỉ của họ.",
            True,
        )
    if verdict is None or ("BLDS2015_D630", 5) not in verified_refs:
        return "Nêu kết luận đúng hoặc sai và dẫn khoản 5 Điều 630 BLDS.", False
    if witness_premise and not (
        _WITNESS_RULE_REFERENCE.search(answer)
        or all(pattern.search(answer) for pattern in (_TWO_WITNESSES, _WITNESS_RECORD, _WITNESS_SIGNING_ACT))
    ):
        return "Giải thích điều kiện về người làm chứng trong nhận định và phân biệt điều kiện cần với điều kiện đủ.", False
    if not _FIVE_WORKING_DAYS.search(answer) or not _ORAL_WILL_CONFIRMATION.search(answer):
        return (
            "Nêu điều kiện về người làm chứng và xác nhận chữ ký hoặc điểm chỉ của họ "
            "trong 05 ngày làm việc theo khoản 5 Điều 630 BLDS.", False
        )
    return None, False


def audit_citations_against_corpus(
    text: str,
    store: CorpusStore,
    *,
    allowed_doc_ids: Optional[set[str]] = None,
    allow_corpus_expansion: bool = False,
    query: Optional[str] = None,
    mode: ArchetypeMode = ArchetypeMode.AUTO,
) -> Dict[str, Any]:
    """Verify citations and check supported topic rules when a question is supplied."""
    parsed = parse_legal_query(text or "")
    points_by_citation = cited_points(parsed)
    instruments_by_citation = cited_instrument_numbers(parsed)
    citations: List[Dict[str, Any]] = []
    verified_labels: List[str] = []
    unverified_labels: List[str] = []
    expanded_docs: List[Any] = []
    seen_expanded_ids: set[str] = set()
    expanded_count = 0
    scope = parse_legal_query(query, mode=mode) if query and mode == ArchetypeMode.VPPL_ELEMENTS else None
    cursor = 0
    for cit in parsed.citations:
        label = cit.label()
        key = (cit.law_code, cit.article_number, cit.clause_number)
        points = points_by_citation.get(key, ())
        instruments = instruments_by_citation.get(key, ())
        if points:
            label = f"Điểm {', '.join(points)} {label}"
        corpus_hits = []
        reason = "UNRESOLVED_LAW"
        if cit.law_code is not None or (allowed_doc_ids is not None and not parsed.out_of_corpus_law_mentioned):
            corpus_hits = store.exact_article_lookup(
                cit.law_code, cit.article_number, clause_number=cit.clause_number
            )
            # Historical references stay limited to this provision, selected at
            # retrieval, and an unambiguous fact date within its validity period.
            if (not corpus_hits and (cit.law_code, cit.article_number, cit.clause_number) == ("ND1442021", 7, 2)
                    and query and allowed_doc_ids and ORDER_LAW in allowed_doc_ids
                    and order_at_event(parse_legal_query(query, mode=mode))):
                corpus_hits = [d for d in store.exact_article_lookup(
                    "ND1442021", 7, clause_number=2, include_inactive=True
                ) if d.doc_id == ORDER_LAW and relevant_excerpt(d)]
            reason = "MISSING_IN_CORPUS" if not corpus_hits else "OUTSIDE_CONTEXT"
            if corpus_hits and points and cit.clause_number is not None:
                corpus_hits = [d for d in corpus_hits if extract_points(d.content, cit.clause_number, points)]
                if not corpus_hits:
                    reason = "MISSING_POINT_IN_CORPUS"
            if scope and allowed_doc_ids is not None and cit.raw_match:
                offset = parsed.normalized_nfc.find(cit.raw_match, cursor)
                lead = parsed.normalized_nfc[cursor:offset] if offset >= 0 else ""
                if offset >= 0:
                    cursor = offset + len(cit.raw_match)
                original = corpus_hits
                point_leads = [f"điểm {point}" for point in points] if points else [lead]
                corpus_hits = [
                    d for d in original
                    if all(point_in_scope(scope, d, cit.clause_number, part) for part in point_leads)
                ]
                if original and not corpus_hits:
                    reason = "OUTSIDE_CONTEXT"
        hits = corpus_hits if allowed_doc_ids is None else [
            hit for hit in corpus_hits if hit.doc_id in allowed_doc_ids
        ]
        if len(hits) > 1:
            reason = "AMBIGUOUS_REFERENCE"
        hit = hits[0] if len(hits) == 1 else None
        is_expanded = False
        if (
            hit is None
            and allow_corpus_expansion
            and allowed_doc_ids is not None
            and len(corpus_hits) == 1
            and corpus_hits[0].is_active
            and not parsed.out_of_corpus_law_mentioned
            and not parsed.historical_laws
        ):
            hit = corpus_hits[0]
            is_expanded = True

        # A number written next to a citation must agree with its resolved source.
        # It can reject a hit, but never resolves ambiguity or expands the scope.
        if instruments and (
            hit is None or any(
                normalize_for_search(number) != normalize_for_search(hit.source_doc or "")
                for number in instruments
            )
        ):
            label = f"{label} (số hiệu ghi: {', '.join(instruments)})"
            if hit is not None:
                reason = "INSTRUMENT_NUMBER_MISMATCH"
            hit = None
            is_expanded = False

        if is_expanded and hit is not None:
            expanded_count += 1
            if hit.doc_id not in seen_expanded_ids:
                expanded_docs.append(hit)
                seen_expanded_ids.add(hit.doc_id)

        if hit is not None:
            verified_labels.append(label)
        else:
            unverified_labels.append(label)
        cit_status = (
            "CORPUS_VERIFIED_EXPANDED"
            if is_expanded
            else ("REFERENCE_EXISTS" if hit is not None else "UNSUPPORTED_REFERENCE")
        )
        cit_reason = "EXPANDED_FROM_CORPUS" if is_expanded else (None if hit is not None else reason)
        citations.append({
            "label": label,
            "status": cit_status,
            "reason": cit_reason,
            "verified": hit is not None,
            "is_verified": hit is not None,
            "raw_text": cit.raw_match or label,
            "details": (
                "Xác thực bổ sung từ kho pháp điển đang hoạt động."
                if is_expanded
                else (
                    "Đối chiếu mã điều, khoản và phạm vi nguồn."
                    if hit is not None
                    else ("Số hiệu ghi trong câu trả lời khác số hiệu văn bản được đối chiếu."
                          if reason == "INSTRUMENT_NUMBER_MISMATCH"
                          else "Không xác định được một căn cứ đang hoạt động trong phạm vi nguồn.")
                )
            ),
            "law_code": hit.law_code if hit is not None else cit.law_code,
            "article_id": hit.doc_id if hit is not None else None,
            "source_verification_status": hit.verification_status if hit is not None else None,
            "article_number": cit.article_number,
            "clause_number": cit.clause_number,
        })

    checked = len(citations)
    verified = len(verified_labels)
    active_644 = any(citation["article_id"] == "BLDS2015_D644" for citation in citations)
    contradiction = active_644 and any(
        _ART_644_SPOUSE_CONTRADICTION.fullmatch(normalize_for_search(sentence))
        for sentence in re.split(r"[\n.!?]", text)
        if not re.search(r'["“”]', sentence)
        and (":" in sentence or re.match(r"^\s*(?:theo|căn cứ)\s+", sentence, re.IGNORECASE))
    )
    grounding_issue, topic_contradiction = (
        _grounding_issue(
            parse_legal_query(query, mode=mode),
            text,
            {(cit["article_id"], cit["clause_number"]) for cit in citations if cit["verified"]},
        )
        if query else (None, False)
    )
    if query and mode == ArchetypeMode.QHPL_STRUCTURE and not grounding_issue:
        if roles := sale_roles(query):
            grounding_issue = role_conflict(roles, text)
    if not checked:
        status = "NO_CITATIONS"
    elif verified != checked:
        status = "UNSUPPORTED_REFERENCE"
    else:
        status = "REFERENCE_EXISTS"
    return {
        "original_text": text or "",
        "audited_text": text or "",
        "was_modified": False,
        "expanded_docs": expanded_docs,
        "guardrail": {
            "status": status,
            "claim_entailment": "CONTRADICTED" if contradiction or topic_contradiction else "NOT_CHECKED",
            **({"grounding_issue": grounding_issue} if grounding_issue else {}),
            "total_citations": checked,
            "verified_count": verified,
            "expanded_count": expanded_count,
            "precision": round(verified / checked, 4) if checked else None,
            "citations": citations,
            "verified_citations": verified_labels,
            "unverified_citations": unverified_labels,
        },
        "audit_meta": {
            "corpus_sha256": store.corpus_sha256,
            "mode": "non_destructive_v2",
        },
    }


