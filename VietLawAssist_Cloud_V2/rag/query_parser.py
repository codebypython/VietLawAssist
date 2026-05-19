"""Law-scoped Vietnamese legal query parser and citation extractor."""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search, normalize_nfc

# Ordered longest-alias-first at runtime to prevent prefix shadowing.
LAW_ALIAS_MAP: Dict[str, Tuple[str, ...]] = {
    "BLTTHS2015": (
        "bo luat to tung hinh su",
        "to tung hinh su",
        "bltths",
    ),
    "BLDS2015": (
        "bo luat dan su",
        "bl dan su",
        "luat dan su",
        "blds",
    ),
    "BLHS2015": (
        "bo luat hinh su",
        "bl hinh su",
        "luat hinh su",
        "blhs",
    ),
    "BLLD2019": (
        "bo luat lao dong",
        "luat lao dong",
        "blld",
    ),
    "HP2013": (
        "hien phap",
        "hp 2013",
        "hp2013",
    ),
    "HNGD2014": (
        "luat hon nhan va gia dinh",
        "hon nhan va gia dinh",
        "hon nhan gia dinh",
        "hngd",
    ),
    "XLVPHC2012": (
        "luat xu ly vi pham hanh chinh",
        "xu ly vi pham hanh chinh",
        "xlvphc",
    ),
    "VBQPPL2015": (
        "luat ban hanh van ban quy pham phap luat",
        "ban hanh van ban quy pham phap luat",
        "ban hanh vbqppl",
        "vbqppl",
    ),
    "PCTN2018": (
        "luat phong chong tham nhung",
        "phong chong tham nhung",
        "pctn",
    ),
    "ND1442021": (
        "nghi dinh 144 2021",
        "nghi dinh 144",
        "nd 144",
        "144 2021",
    ),
    "LDD2013": (
        "luat dat dai 2013",
        "dat dai 2013",
        "ldd 2013",
        "ldd2013",
    ),
}

OUT_OF_CORPUS_LAW_ALIASES: Tuple[Tuple[str, str], ...] = (
    ("luat dau tu", "Luật Đầu tư"),
    ("luat doanh nghiep", "Luật Doanh nghiệp"),
    ("luat thuong mai", "Luật Thương mại"),
    ("luat thue", "Luật Thuế"),
    ("luat giao thong", "Luật Giao thông"),
    ("bo luat hang hai", "Bộ luật Hàng hải"),
    ("luat bao hiem xa hoi", "Luật Bảo hiểm xã hội"),
    ("luat can bo cong chuc", "Luật Cán bộ, công chức"),
    ("luat vien chuc", "Luật Viên chức"),
    ("luat dat dai 2024", "Luật Đất đai 2024"),
    ("luat nha o", "Luật Nhà ở"),
    ("luat kinh doanh bat dong san", "Luật Kinh doanh bất động sản"),
    ("bo luat to tung dan su", "Bộ luật Tố tụng dân sự"),
    ("luat to tung hanh chinh", "Luật Tố tụng hành chính"),
    ("luat an ninh mang", "Luật An ninh mạng"),
    ("luat so huu tri tue", "Luật Sở hữu trí tuệ"),
)

_ALIAS_PAIRS: List[Tuple[str, str]] = sorted(
    [(alias, code) for code, aliases in LAW_ALIAS_MAP.items() for alias in aliases],
    key=lambda x: len(x[0]),
    reverse=True,
)

# Matches:
#   "khoản 2 Điều 12"
#   "Điều 12 khoản 2"
#   "Điều 644, 651 và 652"
#   "dieu 417"
_CLAUSE_BEFORE_ART_RE = re.compile(
    r"(?:khoản|khoan)\s+(\d{1,2})\s+(?:điều|dieu)\s+(\d{1,3})",
    flags=re.IGNORECASE,
)
_ART_BLOCK_RE = re.compile(
    r"(?:điều|dieu)\s+(\d{1,3}(?:\s*(?:,|;|và|va)\s*\d{1,3})*)"
    r"(?:\s+(?:khoản|khoan)\s+(\d{1,2}))?",
    flags=re.IGNORECASE,
)
_SEGMENT_SPLIT_RE = re.compile(r"[.;!?]|\b(?:và|va|với|voi|cùng|cung)\b", flags=re.IGNORECASE)

HISTORICAL_LAW_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:bo\s+luat\s+dan\s+su|bl\s+dan\s+su|blds)\s+(?:nam\s+)?2005\b"), "BLDS2005"),
    (re.compile(r"\b(?:bo\s+luat\s+dan\s+su|bl\s+dan\s+su|blds)\s+(?:nam\s+)?1995\b"), "BLDS1995"),
    (re.compile(r"\b(?:bo\s+luat\s+hinh\s+su|bl\s+hinh\s+su|blhs)\s+(?:nam\s+)?1999\b"), "BLHS1999"),
    (re.compile(r"\b(?:hien\s+phap|hp)\s+(?:nam\s+)?1992\b"), "HP1992"),
)
_QUOTED_PROVISION_RE = re.compile(
    r'["“][^"”]{25,}["”]|‘[^’]{25,}’|\'[^\']{25,}\'',
    flags=re.DOTALL,
)


class CitationRef(BaseModel):
    """Single extracted statutory article reference."""

    model_config = ConfigDict(extra="forbid")

    law_code: Optional[str] = None
    article_number: int = Field(ge=1)
    clause_number: Optional[int] = Field(default=None, ge=1)
    raw_match: str = ""


class ParsedQuery(BaseModel):
    """Structured representation of a user query for RAG V2."""

    model_config = ConfigDict(extra="forbid")

    raw_query: str
    normalized_nfc: str
    normalized_ascii: str
    citations: List[CitationRef] = Field(default_factory=list)
    mentioned_laws: List[str] = Field(default_factory=list)
    historical_laws: List[str] = Field(default_factory=list)
    has_quoted_provision: bool = False
    include_inactive_laws: bool = False
    out_of_corpus_law_mentioned: Optional[str] = None
    mode: ArchetypeMode = ArchetypeMode.AUTO
    is_explicit_citation_query: bool = False


def _extract_historical_laws(ascii_text: str) -> Tuple[List[str], str]:
    found: List[str] = []
    masked = ascii_text
    for pat, code in HISTORICAL_LAW_PATTERNS:
        if pat.search(masked):
            if code not in found:
                found.append(code)
            masked = pat.sub(" ", masked)
    return found, re.sub(r"\s+", " ", masked).strip()


def _find_laws_in_text(ascii_text: str) -> List[str]:
    _, masked = _extract_historical_laws(ascii_text)
    found: List[str] = []
    padded = f" {masked} "
    for alias, code in _ALIAS_PAIRS:
        if f" {alias} " in padded and code not in found:
            found.append(code)
    return found


def _find_out_of_corpus_law(ascii_text: str) -> Optional[str]:
    padded = f" {ascii_text} "
    for alias, display_name in OUT_OF_CORPUS_LAW_ALIASES:
        if f" {alias} " in padded:
            return display_name
    return None


def _extract_citations_in_segment(segment_nfc: str, default_law: Optional[str]) -> List[CitationRef]:
    seg_ascii = normalize_for_search(segment_nfc)
    seg_hist, _ = _extract_historical_laws(seg_ascii)
    seg_laws = _find_laws_in_text(seg_ascii)
    if seg_laws:
        scoped_law: Optional[str] = seg_laws[0]
    elif seg_hist:
        scoped_law = seg_hist[0]
    else:
        scoped_law = default_law

    refs: List[CitationRef] = []
    seen_pairs: set[Tuple[Optional[str], int, Optional[int]]] = set()

    # Track spans consumed by "khoản X Điều Y"
    consumed_spans: List[Tuple[int, int]] = []
    for m in _CLAUSE_BEFORE_ART_RE.finditer(segment_nfc):
        clause_num = int(m.group(1))
        art_num = int(m.group(2))
        consumed_spans.append(m.span())
        key = (scoped_law, art_num, clause_num)
        if key not in seen_pairs:
            seen_pairs.add(key)
            refs.append(
                CitationRef(
                    law_code=scoped_law,
                    article_number=art_num,
                    clause_number=clause_num,
                    raw_match=m.group(0),
                )
            )

    for m in _ART_BLOCK_RE.finditer(segment_nfc):
        start, end = m.span()
        if any(cs <= start and end <= ce or (cs <= start < ce) for cs, ce in consumed_spans):
            continue
        nums = [int(n) for n in re.findall(r"\d{1,3}", m.group(1))]
        clause_num = int(m.group(2)) if m.group(2) else None
        for art_num in nums:
            key = (scoped_law, art_num, clause_num)
            if key not in seen_pairs:
                seen_pairs.add(key)
                refs.append(
                    CitationRef(
                        law_code=scoped_law,
                        article_number=art_num,
                        clause_number=clause_num,
                        raw_match=m.group(0),
                    )
                )

    return refs


def parse_legal_query(query: str, mode: ArchetypeMode = ArchetypeMode.AUTO) -> ParsedQuery:
    """Parse query into NFC/ASCII forms, law-scoped citations, and corpus guards."""
    nfc = normalize_nfc(query)
    ascii_norm = normalize_for_search(nfc)
    historical_laws, _ = _extract_historical_laws(ascii_norm)
    mentioned_laws = _find_laws_in_text(ascii_norm)
    if len(mentioned_laws) == 1:
        global_default_law: Optional[str] = mentioned_laws[0]
    elif not mentioned_laws and len(historical_laws) == 1:
        global_default_law = historical_laws[0]
    else:
        global_default_law = None
    include_inactive = "LDD2013" in mentioned_laws
    out_of_corpus = _find_out_of_corpus_law(ascii_norm)
    has_quoted_provision = bool(_QUOTED_PROVISION_RE.search(nfc))

    # Split into clauses only when multiple laws appear, so multi-article lists like
    # "Điều 644, 651 và 652 BLDS" keep all 3 articles together with BLDS2015.
    citations: List[CitationRef] = []
    if len(mentioned_laws) <= 1:
        citations = _extract_citations_in_segment(nfc, global_default_law)
    else:
        # Split on sentence/conjunction boundaries that separate distinct law scopes
        raw_segments = re.split(r"[.;!?]|\b(?:và|va)\s+(?=(?:điều|dieu|khoản|khoan)\b)", nfc, flags=re.IGNORECASE)
        for seg in raw_segments:
            seg = seg.strip()
            if not seg:
                continue
            citations.extend(_extract_citations_in_segment(seg, None))

    # Deduplicate preserving order
    deduped: List[CitationRef] = []
    seen: set[Tuple[Optional[str], int, Optional[int]]] = set()
    for c in citations:
        k = (c.law_code, c.article_number, c.clause_number)
        if k not in seen:
            seen.add(k)
            deduped.append(c)

    return ParsedQuery(
        raw_query=query,
        normalized_nfc=nfc,
        normalized_ascii=ascii_norm,
        citations=deduped,
        mentioned_laws=mentioned_laws,
        historical_laws=historical_laws,
        has_quoted_provision=has_quoted_provision,
        include_inactive_laws=include_inactive,
        out_of_corpus_law_mentioned=out_of_corpus,
        mode=mode,
        is_explicit_citation_query=len(deduped) > 0,
    )
