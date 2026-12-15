"""Validate explicit claims of academic authority against packed study passages."""

from collections.abc import Iterator, Sequence
import re

from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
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
_BOUNDARY = re.compile(r'“[^”\n]*”|‘[^’\n]*’|«[^»\n]*»|"[^"\n]*"|\[[^\]\n]*\]|(?P<sep>[!?;\n]|[.,:](?!\d))')
_BRACKETED = re.compile(r"\[([\w:.-]+)\]")


def _statements(text: str) -> Iterator[list[tuple[str, str]]]:
    """Keep punctuation inside quoted titles and bracketed source IDs."""
    parts = []
    start = 0
    for match in _BOUNDARY.finditer(text):
        if not (separator := match["sep"]):
            continue
        parts.append((text[start:match.start()], separator))
        start = match.end()
        if separator not in {",", ":"}:
            if separator != "?":
                yield parts
            parts = []
    parts.append((text[start:], ""))
    yield parts


def academic_attribution_issue(text: str, evidence: Sequence[RetrievedDoc]) -> str | None:
    """Require an explicit academic attribution to identify material in the prompt."""
    study = [doc for doc in evidence if doc.doc_type == "textbook" and doc.content.strip()]
    ids = {doc.doc_id.casefold() for doc in study}
    book_titles = {normalize_for_search(doc.source_doc) for doc in study if doc.source_doc}
    section_titles = {normalize_for_search(doc.title) for doc in study if doc.title}
    for parts in _statements(text):
        previous = ("", "")
        for raw, separator in parts:
            raw = _BRACKETED.sub(lambda link: "" if link[1].casefold() in ids else link[0], raw)
            part = normalize_for_search(raw)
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
                title = _TITLE_END.split(after, maxsplit=1)[0]
                title = _PREDICATE.split(title, maxsplit=1)[0].strip()
                full_title = f"{mention[0]} {title}".strip()
                if (
                    (study and title in _CONTEXTUAL)
                    or full_title in book_titles or full_title in section_titles
                    or (mention[0] != "giao trinh" and title in section_titles)
                ):
                    continue
                return (
                    "Chỉ quy nhận định cho học liệu có trong căn cứ đã cấp. "
                    "Bỏ tên nguồn chưa được xác minh hoặc dùng đúng tên và mã học liệu đã cấp."
                )
    return None
