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

from .types import _ABBREVIATIONS, _OCR_FIXES

def _expand_legal_text(raw: str) -> str:
    text = normalize_nfc(raw or "")
    for pat, repl in _OCR_FIXES:
        text = pat.sub(repl, text)
    for abbr, expansion in _ABBREVIATIONS:
        text = re.sub(rf"(?<!\w){re.escape(abbr)}(?!\w)", expansion, text, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", text).strip()


def preprocess_query_report(query: str) -> Dict[str, Any]:
    """Normalize OCR/abbreviations, detect quantifiers, split multi-questions, and classify mode."""
    raw = query or ""
    normalized = _expand_legal_text(raw)
    norm_low = normalize_for_search(normalized)

    has_universal = bool(re.search(r"\b(moi|tat ca|luon luon|bao gio cung|deu)\b", norm_low))
    has_negation = bool(re.search(r"\b(khong|chua|chang|khong bao gio)\b", norm_low))
    quantifier_flags = {
        "has_universal_quantifier": has_universal,
        "has_negation": has_negation,
        "has_universal_negation_trap": has_universal and has_negation,
    }

    lines = [ln.strip() for ln in re.split(r"\n+|(?=\bCâu\s+\d+[:.])|(?=\b\d+\.\s+)", raw) if ln.strip()]
    sub_questions = lines if lines else ([normalized] if normalized else [])

    raw_lower = raw.lower()
    expanded_terms = [
        {"abbr": abbr, "expansion": exp}
        for abbr, exp in _ABBREVIATIONS
        if re.search(rf"(?<!\w){re.escape(abbr)}(?!\w)", raw_lower)
    ]

    detected_mode = detect_archetype_mode(normalized, "AUTO")
    return {
        "raw_query": raw,
        "normalized_query": normalized,
        "was_modified": raw.strip() != normalized.strip(),
        "detected_archetype": detected_mode.value,
        "expanded_abbreviations": expanded_terms,
        "quantifier_polarity_flags": quantifier_flags,
        "sub_questions_count": len(sub_questions),
        "sub_questions": [
            {
                "index": idx,
                "question": sq,
                "archetype": detect_archetype_mode(sq, "AUTO").value,
            }
            for idx, sq in enumerate(sub_questions, 1)
        ],
    }


