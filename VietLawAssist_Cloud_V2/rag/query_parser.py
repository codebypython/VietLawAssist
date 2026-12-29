"""Law-scoped Vietnamese legal query parser and citation extractor."""

from __future__ import annotations

from collections.abc import Iterator
import re
from typing import Annotated, Dict, List, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import (
    CLAUSE_NUMBER_PATTERN, ClauseNumber, normalize_for_search, normalize_nfc, parse_clause_number,
)

# Ordered longest-alias-first at runtime to prevent prefix shadowing.
LAW_ALIAS_MAP: Dict[str, Tuple[str, ...]] = {
    "BLTTHS2015": (
        "bo luat to tung hinh su",
        "to tung hinh su",
        "bltths",
    ),
    "BLTTDS2015": (
        "bo luat to tung dan su",
        "to tung dan su",
        "blttds",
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
    "LHT2014": (
        "luat ho tich nam 2014",
        "luat ho tich 2014",
        "luat ho tich",
        "60 2014 qh13",
        "lht 2014",
        "lht2014",
    ),
    "XLVPHC2012": (
        "luat xu ly vi pham hanh chinh",
        "xu ly vi pham hanh chinh",
        "xlvphc",
    ),
    "VBQPPL2015": (
        "80 2015 qh13",
        "vbqppl2015",
        *(f"{title} {year}" for title in ("ban hanh van ban quy pham phap luat", "ban hanh vbqppl", "vbqppl")
          for year in ("2015", "nam 2015")),
    ),
    "VBQPPL2025": (
        "ban hanh van ban quy pham phap luat",
        "ban hanh vbqppl",
        "vbqppl",
        "ban hanh van ban quy pham phap luat nam 2025",
        "luat ban hanh van ban quy pham phap luat 2025",
        "ban hanh van ban quy pham phap luat 2025",
        "ban hanh vbqppl 2025",
        "vbqppl 2025",
        "64 2025 qh15",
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
    "LDD2024": (
        "luat dat dai 2024",
        "dat dai 2024",
        "luat dat dai",
        "ldd 2024",
        "31 2024 qh15",
    ),
    "ND2822025": (
        "nghi dinh 282 2025",
        "nghi dinh 282",
        "nd 282",
        "282 2025",
    ),
    "TTATGTDB2024": (
        "luat trat tu an toan giao thong duong bo",
        "trat tu an toan giao thong duong bo",
        "luat trat tu an toan giao thong",
        "luat ttatgtdb",
        "ttatgtdb 2024",
        "ttatgtdb",
        "ttatgt2024",
        "36 2024 qh15",
    ),
    "ND1682024": (
        "nghi dinh 168 2024",
        "nghi dinh 168",
        "nd 168",
        "168 2024",
    ),
    "TCTAND2024": (
        "luat to chuc toa an nhan dan",
        "to chuc toa an nhan dan",
        "34 2024 qh15",
    ),
}

OUT_OF_CORPUS_LAW_ALIASES: Tuple[Tuple[str, str], ...] = (
    ("32 2026 qh16", "Luật Ban hành VBQPPL 2026"),
    ("vbqppl nam 2026", "Luật Ban hành VBQPPL 2026"),
    ("vbqppl 2026", "Luật Ban hành VBQPPL 2026"),
    ("ban hanh van ban quy pham phap luat nam 2026", "Luật Ban hành VBQPPL 2026"),
    ("ban hanh van ban quy pham phap luat 2026", "Luật Ban hành VBQPPL 2026"),
    ("luat dau tu", "Luật Đầu tư"),
    ("luat doanh nghiep", "Luật Doanh nghiệp"),
    ("luat thuong mai", "Luật Thương mại"),
    ("luat thue", "Luật Thuế"),
    ("luat giao thong", "Luật Giao thông"),
    ("bo luat hang hai", "Bộ luật Hàng hải"),
    ("luat bao hiem xa hoi", "Luật Bảo hiểm xã hội"),
    ("luat can bo cong chuc", "Luật Cán bộ, công chức"),
    ("luat vien chuc", "Luật Viên chức"),
    ("luat nha o", "Luật Nhà ở"),
    ("luat kinh doanh bat dong san", "Luật Kinh doanh bất động sản"),
    ("luat to tung hanh chinh", "Luật Tố tụng hành chính"),
    ("luat an ninh mang", "Luật An ninh mạng"),
    ("luat so huu tri tue", "Luật Sở hữu trí tuệ"),
    ("hop chung quoc hoa ky", "Pháp luật Hợp chủng quốc Hoa Kỳ"),
    ("hien phap hoa ky", "Hiến pháp Hoa Kỳ"),
    ("hien phap my", "Hiến pháp Hoa Kỳ"),
    ("second amendment", "Tu chính án thứ hai Hoa Kỳ"),
    ("tu chinh an thu hai", "Tu chính án thứ hai Hoa Kỳ"),
    ("phap luat nuoc ngoai", "Pháp luật nước ngoài"),
)

_FOREIGN_LAW_MASK_RE = re.compile(
    r"\b(?:hien phap|luat|phap luat|tu chinh an[^.;\n]{0,40})\s+"
    r"(?:cua\s+)?(?:hop chung quoc hoa ky|hoa ky|my|trung quoc|nhat ban|han quoc|anh|phap|duc|nga|nuoc ngoai)\b"
    r"|\bsecond amendment\b",
    flags=re.IGNORECASE,
)

_ALIAS_PAIRS: List[Tuple[str, str]] = sorted(
    [(alias, code) for code, aliases in LAW_ALIAS_MAP.items() for alias in (*aliases, code.lower())],
    key=lambda x: len(x[0]),
    reverse=True,
)
_ALIAS_PATTERNS = [
    (re.compile(rf"(?<= ){re.escape(alias)}(?= )"), code) for alias, code in _ALIAS_PAIRS
]

# Matches:
#   "khoản 2 Điều 12"
#   "Điều 12 khoản 2"
#   "Điều 644, 651 và 652"
#   "Điều 494–496"
#   "dieu 417"
_LIST_SEPARATOR = r"\s*(?:,|;|và|va)\s*"
_NUMBER_LIST = rf"{CLAUSE_NUMBER_PATTERN}\b(?:{_LIST_SEPARATOR}{CLAUSE_NUMBER_PATTERN}\b)*"
_ARTICLE_MARKER = r"(?:điều|dieu)"
_RANGE_SEPARATOR = rf"\s*[-‐‑‒–—−]\s*(?:{_ARTICLE_MARKER}\s+)?"
_ARTICLE_ENTRY = rf"\d{{1,4}}\b(?:{_RANGE_SEPARATOR}\d+\b)*"
_ARTICLE_LIST = rf"{_ARTICLE_ENTRY}(?:{_LIST_SEPARATOR}{_ARTICLE_ENTRY})*"
_ARTICLE_ENTRY_RE = re.compile(_ARTICLE_ENTRY, flags=re.IGNORECASE)
_NON_ARTICLE_UNIT_RE = re.compile(
    r"\s+(?:tuổi|tuoi|năm|nam|tháng|thang|triệu|trieu|tỷ|ty|tỉ|ti|nghìn|nghin|"
    r"ngàn|ngan|đồng(?!\s+thời)|dong(?!\s+thoi)|vnđ|vnd)\b",
    flags=re.IGNORECASE,
)
_MAX_ARTICLE_RANGE_SIZE = 10
_CLAUSE_BEFORE_ART_RE = re.compile(
    rf"\b(?:khoản|khoan)\s+({_NUMBER_LIST})\s+{_ARTICLE_MARKER}\s+({_ARTICLE_LIST})",
    flags=re.IGNORECASE,
)
_ART_BLOCK_RE = re.compile(
    rf"\b{_ARTICLE_MARKER}\s+({_ARTICLE_LIST})"
    rf"(?:\s+(?:khoản|khoan)\s+({_NUMBER_LIST})\b)?",
    flags=re.IGNORECASE,
)
_SEGMENT_SPLIT_RE = re.compile(
    r"[.;!?]|(?:,|\b(?:và|va|với|voi|cùng|cung)\b)\s+(?=(?:điều|dieu|khoản|khoan)\b)",
    flags=re.IGNORECASE,
)


# Model-generated links can use an explicit law code and a dotted provision.
# Restrict this syntax to brackets to keep decimal and list parsing unchanged.
_DOTTED_PROVISION_RE = re.compile(
    rf"\[[ \t]*(?P<law>[a-z][a-z0-9]{{1,31}})[ \t]*\|[ \t]*{_ARTICLE_MARKER}"
    rf"[ \t]+(?P<article>[0-9]{{1,4}})[ \t]*\.[ \t]*(?P<clause>{CLAUSE_NUMBER_PATTERN})"
    r"(?:[ \t]*\.[ \t]*(?P<point>[^\[\]\r\n]*?))?[ \t]*\]",
    flags=re.IGNORECASE,
)


def _citation_segments(text: str) -> Iterator[str]:
    """Split law scopes without treating a bracketed provision's dots as boundaries."""
    matches = _DOTTED_PROVISION_RE.finditer(text)
    provision = next(matches, None)
    start = 0
    for boundary in _SEGMENT_SPLIT_RE.finditer(text):
        while provision and provision.end() <= boundary.start():
            provision = next(matches, None)
        if provision and provision.start() <= boundary.start():
            continue
        yield text[start:boundary.start()]
        start = boundary.end()
    yield text[start:]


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
    article_number: int = Field(ge=0)
    clause_number: Annotated[int, Field(ge=0)] | Annotated[str, Field(pattern=r"^[0-9]{1,4}[a-zđ]$")] | None = None
    raw_match: str = ""

    def label(self, law_name: Optional[str] = None) -> str:
        law = self.law_code or law_name
        article = f"Điều {self.article_number}"
        reference = article if self.clause_number is None else f"Khoản {self.clause_number} {article}"
        return f"{law} {reference}" if law else reference


_MC_LINE_RE = re.compile(r"^(?:[A-D]|[a-d])[.)]\s+")
_EXPLICIT_Q_PREFIX_RE = re.compile(r"^(?:câu(?:\s+hỏi)?\s+\d+|bài(?:\s+tập)?\s+\d+|\d+[.)]|[a-d][.)])\s+", re.IGNORECASE)


_COMPARE_PREFIX_RE = re.compile(
    r"^(?:hãy\s+)?(?:so\s+sánh|phân\s+biệt)\s+(?P<a>.+?)\s+(?:với|và)\s+(?P<b>.+?)(?:[.,;?]|$)",
    re.IGNORECASE,
)


def split_independent_questions(query: str) -> List[str]:
    """Split multi-question prompts into independent sub-questions (capped at 6)."""
    raw = (query or "").strip()
    if not raw:
        return []
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if len(lines) < 2:
        return [raw]
    # Ignore multiple-choice option blocks (A., B., C., D.)
    if sum(1 for ln in lines if _MC_LINE_RE.match(ln)) >= 2:
        return [raw]
    qmark_lines = [ln for ln in lines if ln.endswith("?") and len(ln) >= 12]
    prefixed_lines = [ln for ln in lines if _EXPLICIT_Q_PREFIX_RE.match(ln) and len(ln) >= 12]
    if len(qmark_lines) >= 2 or len(prefixed_lines) >= 2:
        return [ln for ln in lines if len(ln) >= 8][:6]
    return [raw]


def split_retrieval_subqueries(query: str) -> List[str]:
    """Split comparison and multi-clause scenario queries into focused retrieval sub-queries."""
    raw = (query or "").strip()
    if not raw:
        return []
    explicit = split_independent_questions(raw)
    if len(explicit) >= 2:
        return explicit

    cmp_m = _COMPARE_PREFIX_RE.match(raw)
    if cmp_m:
        part_a = cmp_m.group("a").strip(" ,;.")
        part_b = cmp_m.group("b").strip(" ,;.")
        if len(part_a) >= 8 and len(part_b) >= 8:
            return [part_a, part_b]

    # Split multi-sentence scenarios or compound clauses joined by strong conjunctions
    clauses: List[str] = []
    for sent in re.split(r"(?<=[.!?])\s+", raw):
        sent = sent.strip()
        if not sent:
            continue
        sub_parts = re.split(r"\s*(?:;\s*|,\s*(?:đồng\s+thời|mặt\s+khác)\s+)", sent, flags=re.IGNORECASE)
        for sp in sub_parts:
            sp = sp.strip()
            if len(sp) >= 18:
                clauses.append(sp)
    if len(clauses) >= 2:
        return clauses[:4]
    return [raw]


def _dotted_reference(match: re.Match[str]) -> CitationRef:
    return CitationRef(
        law_code=match["law"].upper(),
        article_number=int(match["article"]),
        clause_number=parse_clause_number(match["clause"]),
        raw_match=match.group(),
    )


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
    has_pasted_legal_document: bool = False
    include_inactive_laws: bool = False
    out_of_corpus_law_mentioned: Optional[str] = None
    mode: ArchetypeMode = ArchetypeMode.AUTO
    is_explicit_citation_query: bool = False


def _detect_pasted_legal_document(nfc: str, ascii_norm: str) -> bool:
    """Detect user-pasted full administrative/legal documents (>=250 chars + >=2 structural markers)."""
    if len(nfc.strip()) < 250:
        return False
    markers = 0
    if re.search(
        r"(?:^|\n)\s*(?:QUYẾT\s+ĐỊNH|NGHỊ\s+QUYẾT|NGHỊ\s+ĐỊNH|THÔNG\s+TƯ)\b",
        nfc,
    ):
        markers += 1
    if re.search(
        r"\b(?:uy ban nhan dan|hoi dong nhan dan|hoi dong bo truong|chinh phu|bo truong|tong cuc truong)\b",
        ascii_norm,
    ):
        markers += 1
    if "cong hoa xa hoi chu nghia viet nam" in ascii_norm:
        markers += 1
    if re.search(r"(?:^|\n)\s*can cu\s+", ascii_norm):
        markers += 1
    if re.search(r"(?:^|\n)\s*dieu\s+1\b", ascii_norm):
        markers += 1
    if re.search(r"\bso\s*:\s*\d+[/-]", ascii_norm):
        markers += 1
    if re.search(r"(?:^|\n)\s*ve viec\b", ascii_norm):
        markers += 1
    return markers >= 2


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
    masked = _FOREIGN_LAW_MASK_RE.sub(" ", masked)
    masked = re.sub(r"\b(?:ban hanh van ban quy pham phap luat|(?:ban hanh )?vbqppl) (?:nam )?2026\b", " ", masked)
    found: List[str] = []
    padded = f" {masked} "
    for pattern, code in _ALIAS_PATTERNS:
        if pattern.search(padded):
            if code not in found:
                found.append(code)
            # A year-qualified or longer alias takes priority over its unqualified prefix.
            padded = pattern.sub(lambda match: " " * len(match.group()), padded)
    return found


def _find_out_of_corpus_law(ascii_text: str) -> Optional[str]:
    padded = f" {ascii_text} "
    for alias, display_name in OUT_OF_CORPUS_LAW_ALIASES:
        if f" {alias} " in padded:
            return display_name
    return None


def _article_numbers(match: re.Match[str], group: int) -> List[int]:
    raw_articles = match.group(group)
    ends_with_unit = _NON_ARTICLE_UNIT_RE.match(match.string, match.end(group)) is not None
    numbers: List[int] = []
    for entry in _ARTICLE_ENTRY_RE.finditer(raw_articles):
        endpoints = re.findall(r"\d+", entry.group())
        first = int(endpoints[0])
        if len(endpoints) == 1:
            numbers.append(first)
            continue
        # Consume an invalid range as a whole so an isolated endpoint is not cited.
        if len(endpoints) != 2 or len(endpoints[1]) > 4:
            continue
        if ends_with_unit and entry.end() == len(raw_articles):
            continue
        last = int(endpoints[1])
        if 0 < first <= last < first + _MAX_ARTICLE_RANGE_SIZE:
            numbers.extend(range(first, last + 1))
    return numbers


def clause_numbers(text: str) -> list[ClauseNumber]:
    return [parse_clause_number(label) for label in re.findall(CLAUSE_NUMBER_PATTERN, text, re.IGNORECASE)]


def _extract_citations_in_segment(segment_nfc: str, default_law: Optional[str]) -> List[CitationRef]:
    original = segment_nfc
    compact = list(_DOTTED_PROVISION_RE.finditer(original))
    segment_nfc = _DOTTED_PROVISION_RE.sub(lambda match: " " * len(match.group()), original)
    seg_ascii = normalize_for_search(segment_nfc)
    seg_hist, _ = _extract_historical_laws(seg_ascii)
    seg_laws = _find_laws_in_text(seg_ascii)

    # Locate all law mentions with character spans in seg_ascii when multiple laws co-occur.
    law_spans: List[Tuple[int, int, str]] = []
    if len(seg_laws) + len(seg_hist) > 1:
        padded_ascii = f" {seg_ascii} "
        for pattern, code in _ALIAS_PATTERNS:
            for lm in pattern.finditer(padded_ascii):
                s_idx, e_idx = max(0, lm.start() - 1), max(0, lm.end() - 1)
                if not any(s_idx < pe and e_idx > ps for ps, pe, _ in law_spans):
                    law_spans.append((s_idx, e_idx, code))
        for pat, code in HISTORICAL_LAW_PATTERNS:
            for lm in pat.finditer(seg_ascii):
                if not any(lm.start() < pe and lm.end() > ps for ps, pe, _ in law_spans):
                    law_spans.append((lm.start(), lm.end(), code))
        law_spans.sort(key=lambda x: x[0])

    if _find_out_of_corpus_law(seg_ascii) or len(seg_laws) + len(seg_hist) > 1:
        scoped_law: Optional[str] = None
    elif seg_laws:
        scoped_law = seg_laws[0]
    elif seg_hist:
        scoped_law = seg_hist[0]
    else:
        scoped_law = default_law

    def _resolve_law_for_match(m_start: int, m_end: int) -> Optional[str]:
        if scoped_law is not None or not law_spans:
            return scoped_law
        a_start = len(normalize_for_search(segment_nfc[:m_start]))
        a_end = len(normalize_for_search(segment_nfc[:m_end]))
        # 1) Parenthesized citation right after a law name: "Luật X (Điều Y)"
        if m_start > 0 and segment_nfc[m_start - 1] in ("(", "[", " "):
            for ls, le, code in reversed(law_spans):
                if le <= a_start and a_start - le <= 6:
                    return code
        # 2) Nearest law alias immediately following the citation without crossing a conjunction/punctuation
        for ls, le, code in law_spans:
            if ls >= a_end and ls - a_end <= 100:
                between = seg_ascii[a_end:ls]
                if not re.search(r"(?:^|\s)(?:va|voi|cung|nhung|con)(?:\s|$)|[.;!?]", between):
                    return code
        # 3) Fallback: nearest law alias immediately preceding the citation
        for ls, le, code in reversed(law_spans):
            if le <= a_start and a_start - le <= 80:
                return code
        return None

    refs: List[CitationRef] = []
    seen_pairs: set[Tuple[Optional[str], int, ClauseNumber | None]] = set()

    # Track spans consumed by "khoản X Điều Y"
    consumed_spans: List[Tuple[int, int]] = []
    for m in _CLAUSE_BEFORE_ART_RE.finditer(segment_nfc):
        consumed_spans.append(m.span())
        ref_law = _resolve_law_for_match(*m.span())
        clause_nums = clause_numbers(m[1])
        for art_num in _article_numbers(m, 2):
            for clause_num in clause_nums:
                key = (ref_law, art_num, clause_num)
                if key not in seen_pairs:
                    seen_pairs.add(key)
                    refs.append(
                        CitationRef(
                            law_code=ref_law,
                            article_number=art_num,
                            clause_number=clause_num,
                            raw_match=m.group(0),
                        )
                    )

    for m in _ART_BLOCK_RE.finditer(segment_nfc):
        start, end = m.span()
        if any(cs <= start and end <= ce or (cs <= start < ce) for cs, ce in consumed_spans):
            continue
        ref_law = _resolve_law_for_match(start, end)
        clause_nums = clause_numbers(m[2]) if m[2] else [None]
        for art_num in _article_numbers(m, 1):
            for clause_num in clause_nums:
                key = (ref_law, art_num, clause_num)
                if key not in seen_pairs:
                    seen_pairs.add(key)
                    refs.append(
                        CitationRef(
                            law_code=ref_law,
                            article_number=art_num,
                            clause_number=clause_num,
                            raw_match=m.group(0),
                        )
                    )

    if compact:
        positioned = [(segment_nfc.find(ref.raw_match), ref) for ref in refs]
        positioned.extend((match.start(), _dotted_reference(match)) for match in compact)
        refs = [ref for _, ref in sorted(positioned, key=lambda item: item[0])]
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
    include_inactive = any(
        code in mentioned_laws for code in ("LDD2013", "ND1442021", "VBQPPL2015")
    )
    out_of_corpus = _find_out_of_corpus_law(ascii_norm)
    has_quoted_provision = bool(_QUOTED_PROVISION_RE.search(nfc))
    has_pasted_legal_document = _detect_pasted_legal_document(nfc, ascii_norm)

    # Split into clauses only when multiple laws appear, so multi-article lists like
    # "Điều 644, 651 và 652 BLDS" keep all 3 articles together with BLDS2015.
    citations: List[CitationRef] = []
    if len(mentioned_laws) + len(historical_laws) + bool(out_of_corpus) <= 1:
        citations = _extract_citations_in_segment(nfc, global_default_law)
    else:
        # Split on sentence/conjunction boundaries that separate distinct law scopes
        raw_segments = _citation_segments(nfc)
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
        has_pasted_legal_document=has_pasted_legal_document,
        include_inactive_laws=include_inactive,
        out_of_corpus_law_mentioned=out_of_corpus,
        mode=mode,
        is_explicit_citation_query=len(deduped) > 0,
    )
