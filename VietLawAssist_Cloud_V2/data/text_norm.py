"""Vietnamese Unicode normalization, diacritic stripping, and FTS5 query escaping."""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

CLAUSE_NUMBER_PATTERN = r"[0-9]{1,4}[a-zđ]?"
CLAUSE_LINE_MARKER = re.compile(
    rf"(?:^|\n)[ \t]*(?:khoản[ \t]+)?({CLAUSE_NUMBER_PATTERN})\.[ \t]+", re.IGNORECASE,
)
ClauseNumber = int | str


def parse_clause_number(value: str) -> ClauseNumber:
    return int(value) if value.isdecimal() else value.casefold()


CLAUSE_LINE_RE = re.compile(r"(?:^|\n)\s*(\d{1,2})\.\s+")

_OLD_NEW_TONE_MAP: tuple[tuple[str, str], ...] = (
    ("hoà", "hòa"),
    ("hoá", "hóa"),
    ("hoả", "hỏa"),
    ("hoã", "hõa"),
    ("hoạ", "họa"),
    ("toà", "tòa"),
    ("toá", "tóa"),
    ("toả", "tỏa"),
    ("toã", "tõa"),
    ("toạ", "tọa"),
    ("thuỷ", "thủy"),
    ("thuý", "thúy"),
    ("thuỳ", "thùy"),
    ("thuỹ", "thũy"),
    ("thuỵ", "thụy"),
    ("quý", "quý"),
    ("quỳ", "quỳ"),
    ("quỷ", "quỷ"),
    ("quỹ", "quỹ"),
    ("quỵ", "quỵ"),
    ("luỹ", "lũy"),
    ("luỵ", "lụy"),
    ("tuỳ", "tùy"),
    ("tuý", "túy"),
    ("tuỷ", "tủy"),
    ("huỷ", "hủy"),
    ("huý", "húy"),
    ("khoá", "khóa"),
    ("khoả", "khỏa"),
    ("xoá", "xóa"),
    ("loà", "lòa"),
    ("loá", "lóa"),
    ("doạ", "dọa"),
)

_TONE_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(rf"\b{old}\b", flags=re.IGNORECASE), new)
    for old, new in _OLD_NEW_TONE_MAP
    if old != new
]

_MISPLACED_TONE_CARRIERS: dict[str, tuple[str, str]] = {
    "ò": ("o", "\u0300"),
    "ó": ("o", "\u0301"),
    "ỏ": ("o", "\u0309"),
    "õ": ("o", "\u0303"),
    "ọ": ("o", "\u0323"),
    "Ò": ("O", "\u0300"),
    "Ó": ("O", "\u0301"),
    "Ỏ": ("O", "\u0309"),
    "Õ": ("O", "\u0303"),
    "Ọ": ("O", "\u0323"),
    "ù": ("u", "\u0300"),
    "ú": ("u", "\u0301"),
    "ủ": ("u", "\u0309"),
    "ũ": ("u", "\u0303"),
    "ụ": ("u", "\u0323"),
    "Ù": ("U", "\u0300"),
    "Ú": ("U", "\u0301"),
    "Ủ": ("U", "\u0309"),
    "Ũ": ("U", "\u0303"),
    "Ụ": ("U", "\u0323"),
}

_CLOSED_OA_OE_RE = re.compile(
    r"([òóỏõọÒÓỎÕỌ])([aAeE])(?=[^\W\d_])",
    flags=re.UNICODE,
)
_CLOSED_UY_RE = re.compile(
    r"([ùúủũụÙÚỦŨỤ])([yY])(?=[^\W\d_])",
    flags=re.UNICODE,
)
_QUY_OPEN_RE = re.compile(
    r"([qQ])([ùúủũụÙÚỦŨỤ])([yY])(?![^\W\d_])",
    flags=re.UNICODE,
)

_WORD_TOKEN_RE = re.compile(r"[^\W_]+", flags=re.UNICODE)
_NON_ALNUM_RE = re.compile(r"[^\w\s]+", flags=re.UNICODE)
_HORIZ_SPACE_RE = re.compile(r"[^\S\n]+")

VIETNAMESE_LEGAL_STOPWORDS: frozenset[str] = frozenset(
    {
        "là",
        "của",
        "và",
        "các",
        "những",
        "một",
        "có",
        "không",
        "được",
        "trong",
        "cho",
        "về",
        "với",
        "theo",
        "tại",
        "từ",
        "đến",
        "khi",
        "nào",
        "như",
        "thế",
        "này",
        "đó",
        "hay",
        "hoặc",
        "nếu",
        "thì",
        "mà",
        "bị",
        "bởi",
        "vào",
        "ra",
        "lên",
        "xuống",
        "gì",
        "ai",
        "sao",
        "để",
        "phải",
        "nên",
        "cần",
        "trên",
        "dưới",
        "giữa",
        "sau",
        "trước",
        "cũng",
        "đã",
        "đang",
        "sẽ",
        "rằng",
        "la",
        "cua",
        "va",
        "cac",
        "nhung",
        "mot",
        "co",
        "khong",
        "duoc",
        "trong",
        "cho",
        "ve",
        "voi",
        "theo",
        "tai",
        "tu",
        "den",
        "khi",
        "nao",
        "nhu",
        "the",
        "nay",
        "do",
        "hay",
        "hoac",
        "neu",
        "thi",
        "ma",
        "bi",
        "boi",
        "vao",
        "gi",
        "de",
        "phai",
        "nen",
    }
)


def _match_case_replace(match: re.Match[str], replacement: str) -> str:
    src = match.group(0)
    if src.isupper():
        return replacement.upper()
    if src[0].isupper():
        return replacement[0].upper() + replacement[1:]
    return replacement


def _shift_diphthong_tone(match: re.Match[str]) -> str:
    carrier, second = match.group(1), match.group(2)
    base, tone = _MISPLACED_TONE_CARRIERS[carrier]
    return unicodedata.normalize("NFC", f"{base}{second}{tone}")


def _shift_quy_tone(match: re.Match[str]) -> str:
    q_ch, carrier, y_ch = match.group(1), match.group(2), match.group(3)
    base, tone = _MISPLACED_TONE_CARRIERS[carrier]
    return unicodedata.normalize("NFC", f"{q_ch}{base}{y_ch}{tone}")


def fix_vietnamese_diphthong_tones(text: str) -> str:
    """Fix misplaced tone marks on Vietnamese oa/oe/uy diphthongs while preserving case."""
    if not text:
        return ""
    norm = unicodedata.normalize("NFC", text)
    norm = _CLOSED_OA_OE_RE.sub(_shift_diphthong_tone, norm)
    norm = _CLOSED_UY_RE.sub(_shift_diphthong_tone, norm)
    norm = _QUY_OPEN_RE.sub(_shift_quy_tone, norm)
    return norm


def normalize_nfc(text: str) -> str:
    """Normalize text to NFC, fix diphthong tones, and standardize newlines and spaces."""
    if not text:
        return ""
    norm = unicodedata.normalize("NFC", text)
    norm = norm.replace("\r\n", "\n").replace("\r", "\n")
    for pattern, repl in _TONE_REPLACEMENTS:
        norm = pattern.sub(lambda m, r=repl: _match_case_replace(m, r), norm)
    norm = fix_vietnamese_diphthong_tones(norm)
    lines = [_HORIZ_SPACE_RE.sub(" ", line).strip() for line in norm.split("\n")]
    return "\n".join(lines).strip()


def strip_vietnamese_diacritics(text: str) -> str:
    """Strip Vietnamese diacritics cleanly, mapping đ/Đ to d/D."""
    if not text:
        return ""
    nfc = unicodedata.normalize("NFC", text)
    mapped = nfc.replace("đ", "d").replace("Đ", "D")
    nfd = unicodedata.normalize("NFD", mapped)
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return unicodedata.normalize("NFC", stripped)


def normalize_for_search(text: str) -> str:
    """Return lowercase ASCII-folded search string for content_norm and accent-free matching."""
    if not text:
        return ""
    folded = strip_vietnamese_diacritics(normalize_nfc(text)).lower()
    cleaned = _NON_ALNUM_RE.sub(" ", folded).replace("_", " ")
    return " ".join(cleaned.split())


def extract_word_tokens(text: str, *, drop_stopwords: bool = True) -> list[str]:
    """Extract Unicode alphanumeric word tokens, preserving fallback if all are stopwords."""
    nfc = normalize_nfc(text)
    tokens = _WORD_TOKEN_RE.findall(nfc)
    if not tokens:
        return []
    if not drop_stopwords:
        return tokens
    filtered = [tok for tok in tokens if tok.lower() not in VIETNAMESE_LEGAL_STOPWORDS]
    return filtered if filtered else tokens


def escape_fts5_query(
    query: str,
    *,
    mode: Literal["and", "or"] = "or",
    drop_stopwords: bool = True,
) -> str:
    """Safely quote every token for SQLite FTS5 MATCH so operators cannot inject or crash."""
    tokens = extract_word_tokens(query, drop_stopwords=drop_stopwords)
    if not tokens:
        return ""
    deduped: list[str] = []
    seen: set[str] = set()
    for tok in tokens:
        key = tok.lower()
        if key not in seen:
            seen.add(key)
            escaped = tok.replace('"', '""')
            deduped.append(f'"{escaped}"')
    joiner = " AND " if mode == "and" else " OR "
    return joiner.join(deduped)
