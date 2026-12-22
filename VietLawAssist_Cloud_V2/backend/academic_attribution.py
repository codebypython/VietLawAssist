"""Validate explicit claims of academic authority against packed study passages."""

from collections import defaultdict
from collections.abc import Iterator, Sequence
import re

from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search, normalize_nfc
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc


_KIND = r"(?:giao trinh|hoc lieu|tai lieu (?:hoc tap|giang day|tham khao)|sach (?:giao khoa|chuyen khao|tham khao))"
_MATERIAL = re.compile(rf"\b{_KIND}\b")
_LEAD = r"(?:theo(?: nhu)?|can cu(?: vao)?|dua (?:tren|vao)|trich(?: dan| nguyen van)? tu|tham chieu(?: den)?|doi chieu(?: voi)?)"
_PRECEDING = re.compile(rf"\b{_LEAD}(?: (?:mot|cac|nhung))?(?: (?:doan(?: trich)?|phan trich))? ?$")
_COORDINATED = re.compile(rf"^{_LEAD}\b.+ (?:va|cung voi|hoac|ket hop voi) $")
_LEGAL_FIRST = re.compile(rf"^{_LEAD} (?:dieu|khoan|diem|bo luat|luat|nghi dinh)\b")
_ABSENT = re.compile(
    r"^(?:chua the|khong the|chua du can cu de|khong co can cu de) "
    r"(?:trich|doi chieu|kiem tra|xac minh|ket luan|khang dinh)\b"
)
_PREDICATE = re.compile(
    r"\b(?:cho rang|viet rang|giai thich rang|neu rang|khang dinh|dinh nghia|quy dinh rang|chi ra)\b"
)
_TITLE_END = re.compile(
    rf" (?:thi\b|(?:va|hoac|cung voi) (?={_KIND}\b|(?:dieu|khoan|diem|bo luat|luat so|nghi dinh)\b))"
)
_SOURCE_LABELS = {"nguon", "nguon hoc lieu", "nguon tham khao", "trich dan", "tai lieu tham khao"}
_CONTEXTUAL = {"", "nay", "di kem", "kem theo", "da cap", "da cung cap", "duoc cung cap"}
_QUOTED = r'“[^”\n]*”|‘[^’\n]*’|«[^»\n]*»|"[^"\n]*"'
_PACKED_HEADER = r"\[giáo trình \| chương [^|\]\n]+ \| [^\]\n]+\]"
_OTHER_TOKEN = r"\[[^\]\n]*\]|(?P<sep>[!?;\n]|[.,:](?!\d))"
_WORD = re.compile(r"[^\W_]+")


def _tokens(ids: set[str]) -> re.Pattern[str]:
    # Protect the punctuation of known codes, including a bare F-LEARNING ID.
    # Other IDs still go through the independent study-reference allow-list.
    known = "|".join(re.escape(code) for code in sorted(ids, key=lambda code: (-len(code), code)))
    attachment = (
        rf"|(?P<code>\[\s*(?:{known})\s*\]|\(\s*(?:{known})\s*\)|"
        rf"(?<![\w:.-])(?:{known})(?![\w:-]|\.(?=[\w.-])))"
        if known else ""
    )
    return re.compile(rf"{_QUOTED}|(?P<header>{_PACKED_HEADER}){attachment}|{_OTHER_TOKEN}", re.IGNORECASE)


def _accented(text: str) -> str:
    return " ".join(_WORD.findall(normalize_nfc(text).lower()))


def _indexed_part(text: str, tokens: list[re.Match[str]], start: int, end: int):
    """Keep positions of the exact headings and adjacent IDs in normalized text."""
    folded = []
    accented = []
    length = 0
    links = defaultdict(set)
    headers = {}

    def add(raw: str) -> None:
        nonlocal length
        part = normalize_for_search(raw)
        if part:
            folded.append(part)
            accented.append(_accented(raw))
            length += len(part) + (len(folded) > 1)

    for token in tokens:
        add(text[start:token.start()])
        raw = token[0]
        if token.lastgroup == "header":
            # Include the bracketed header in the same mention grammar, but
            # keep the exact extent of its original chapter label.
            offset = length + bool(folded)
            add(raw)
            headers[offset] = (length, normalize_nfc(raw).casefold())
        else:
            links[length].add(raw.strip("[]()").strip().casefold())
        start = token.end()
    add(text[start:end])
    return " ".join(folded), " ".join(accented), links, headers


def _statements(text: str, tokens: re.Pattern[str]) -> Iterator[list]:
    """Keep punctuation inside quoted titles, chapter labels and study codes."""
    parts = []
    start = 0
    tracked = []
    for token in tokens.finditer(text):
        if token.lastgroup in {"code", "header"}:
            tracked.append(token)
            continue
        if not (separator := token["sep"]):
            continue
        parts.append((_indexed_part(text, tracked, start, token.start()), separator))
        start = token.end()
        tracked = []
        if separator not in {",", ":"}:
            if separator != "?":
                yield parts
            parts = []
    parts.append((_indexed_part(text, tracked, start, len(text)), ""))
    yield parts


def _index_names(study: list[RetrievedDoc], name) -> dict:
    result = defaultdict(lambda: defaultdict(set))
    for doc in study:
        if value := name(doc):
            result[normalize_for_search(value)][_accented(value)].add(doc.doc_id.casefold())
    return result


def _matching_names(index: dict, folded: str, accented: str) -> set[str]:
    matches = index.get(folded, {})
    if accented in matches:
        return matches[accented].copy()
    if accented == folded and len(matches) == 1:
        return next(iter(matches.values())).copy()
    return set()


def _accented_span(part: str, accented: str, start: int, end: int) -> str:
    start_word = len(part[:start].split())
    end_word = start_word + len(part[start:end].split())
    return " ".join(accented.split()[start_word:end_word])


_ISSUE = (
    "Chỉ quy nhận định cho học liệu có trong căn cứ đã cấp. "
    "Bỏ tên nguồn chưa được xác minh hoặc dùng đúng tên và mã học liệu đã cấp."
)


def academic_attribution_issue(text: str, evidence: Sequence[RetrievedDoc]) -> str | None:
    """Verify the cited name and any nearby code against the same packed passage."""
    study = [doc for doc in evidence if doc.doc_type == "textbook" and doc.content.strip()]
    ids = {doc.doc_id.casefold() for doc in study}
    book_titles = _index_names(study, lambda doc: doc.source_doc)
    section_titles = _index_names(study, lambda doc: doc.title)
    headings = defaultdict(set)
    for doc in study:
        if doc.chapter:
            name = f"[GIÁO TRÌNH | Chương {doc.chapter_number} | {doc.chapter}]"
            headings[normalize_nfc(name).casefold()].add(doc.doc_id.casefold())
    for parts in _statements(normalize_nfc(text), _tokens(ids)):
        previous = ("", "")
        for (part, accented, links, headers), separator in parts:
            prefix_part, preceding_separator = previous
            previous = (part, separator)
            if _ABSENT.match(part):
                continue
            for mention in _MATERIAL.finditer(part):
                before = part[:mention.start()]
                after = part[mention.end():].strip()
                predicate = _PREDICATE.search(after)
                preceding_label = not before and preceding_separator == ":" and prefix_part in _SOURCE_LABELS
                preceding_law = not before and preceding_separator == "," and _LEGAL_FIRST.match(prefix_part)
                if not (
                    _PRECEDING.search(before) or _COORDINATED.search(before)
                    or preceding_label or preceding_law or (not before and predicate)
                ):
                    continue
                if header := headers.get(mention.start()):
                    # A chapter heading can occur on several passages. Bind the
                    # exact heading to one adjacent, compatible passage code.
                    name_end, exact_header = header
                    attached = links.get(name_end, set())
                    if len(attached) == 1 and attached <= headings.get(exact_header, set()):
                        continue
                    return _ISSUE

                raw_end = _TITLE_END.split(after, maxsplit=1)[0]
                title = _PREDICATE.split(raw_end, maxsplit=1)[0].strip()
                title_start = mention.end() + bool(title)
                name_end = title_start + len(title)
                full_name = part[mention.start():name_end]
                name_accents = _accented_span(part, accented, mention.start(), name_end)
                title_accents = _accented_span(part, accented, title_start, name_end)
                attached = links.get(name_end, set())
                if study and title in _CONTEXTUAL:
                    continue
                candidates = _matching_names(book_titles, full_name, name_accents)
                candidates |= _matching_names(section_titles, full_name, name_accents)
                if mention[0] != "giao trinh":
                    candidates |= _matching_names(section_titles, title, title_accents)
                if not candidates or not attached <= candidates:
                    return _ISSUE
    return None
