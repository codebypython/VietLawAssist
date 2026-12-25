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

_ABBREVIATIONS: Tuple[Tuple[str, str], ...] = (
    ("vppl", "vi phạm pháp luật"),
    ("qppl", "quy phạm pháp luật"),
    ("qhpl", "quan hệ pháp luật"),
    ("qhxh", "quan hệ xã hội"),
    ("tnhs", "trách nhiệm hình sự"),
    ("tnpl", "trách nhiệm pháp lý"),
    ("nlhvds", "năng lực hành vi dân sự"),
    ("nlpl", "năng lực pháp luật"),
    ("gdds", "giao dịch dân sự"),
    ("blds", "Bộ luật Dân sự"),
    ("blhs", "Bộ luật Hình sự"),
    ("bltths", "Bộ luật Tố tụng hình sự"),
    ("blld", "Bộ luật Lao động"),
    ("hngd", "Luật Hôn nhân và Gia đình"),
)

_OCR_FIXES: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"Nhậnđ\s+ịnh", re.IGNORECASE), "Nhận định"),
    (re.compile(r"khôngđ\s+ược", re.IGNORECASE), "không được"),
    (re.compile(r"bảođ\s+ảm", re.IGNORECASE), "bảo đảm"),
    (re.compile(r"đ\s+iều\s+(\d+)", re.IGNORECASE), r"Điều \1"),
)

_MONEY_RE_TEMPLATE = (
    r"(?:{label})(?:\s+(?:là|hết|vợ chồng|hợp lý|trị giá|phải trả))*\s*(?P<number>\d+(?:[.,]\d+)*)"
    r"\s*(?P<unit>tỷ|tỉ|ty|triệu|trieu|nghìn|nghin|ngàn|ngan|đồng|dong|đ)\b"
)
_VND_UNITS = {"ty": 10**9, "ti": 10**9, "trieu": 10**6, "nghin": 10**3, "ngan": 10**3, "dong": 1, "d": 1}


class IncompleteLegalFacts(ValueError):
    """A natural-language request is missing a legally decisive fact."""

    def __init__(self, *fields: str) -> None:
        self.fields = fields
        super().__init__("Chưa đủ dữ kiện để kết luận. Vui lòng làm rõ " + "; ".join(fields) + ".")


class _UnconfirmedWorkAbility(IncompleteLegalFacts):
    """A single open Article 644 fact with an otherwise calculable estate."""

    def __init__(self, state: InheritanceCaseState, child: HeirNode, field: str) -> None:
        super().__init__(field)
        self.state = state
        self.child = child


@dataclass(frozen=True)
class SymbolicReply:
    source: str
    answer: str
    anchor: Optional[Dict[str, Any]] = None
    missing_fields: Tuple[str, ...] = ()
    inheritance_state: Optional[InheritanceCaseState] = None
    inheritance_progress: Optional[Dict[str, Any]] = None



@dataclass(frozen=True)
class _AgePenaltyOptions:
    article_numbers: Tuple[int, ...]
    clauses: Tuple[int, ...]
    ceilings: Tuple[int, ...]

    @property
    def is_comparison(self) -> bool:
        return len(self.clauses) > 1 or len(set(self.ceilings)) > 1


_SEVERITY_VI = {
    "LESS_SERIOUS": "ít nghiêm trọng",
    "SERIOUS": "nghiêm trọng",
    "VERY_SERIOUS": "rất nghiêm trọng",
    "EXTREMELY_SERIOUS": "đặc biệt nghiêm trọng",
}


