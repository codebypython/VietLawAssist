"""Resolve explicit question boundaries before per-part legal interpretation.

Offsets always refer to the original input, never to a normalized copy.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .question_understanding import understand
from .study_scope import contains_message_control, _SYSTEM_CONTROL
from ..data.text_norm import normalize_for_search


_SUB_KEY = r"[a-zđ]|[1-9]\d?"
_SUB_PREFIX = r"(?:ý|phần)[ \t]+"
_PREFIXED_MARKER = rf"{_SUB_PREFIX}(?:{_SUB_KEY})[.):]"

_HEADER = re.compile(
    r"(?im)^[ \t]*(?:#{1,3}[ \t]*)?(?:\*\*)?"
    r"(?:(?:câu(?: hỏi)?|bài(?: tập)?)[ \t]+(?P<top>[1-9]\d?)"
    r"(?:[ \t]*\(\d+(?:[.,]\d+)?[ \t]*(?:điểm|đ)\))?(?:[.:)]|(?=[ \t]*\r?$))"
    rf"|(?P<sub_prefix>{_SUB_PREFIX})?(?P<sub>{_SUB_KEY})(?(sub_prefix)[.):]|[.)]))"
    r"(?:\*\*)?[ \t]*(?=\S|\r?$)"
)
_QUOTE = re.compile(r'“[^”]*”|"[^"]*"|‘[^’]*’|\x60[^\x60]*\x60')
_TASK = re.compile(r"\b(?:phan tich|tinh|xet|xac dinh|hay|chia|cho biet|dua ra|giai thich|neu|"
                   r"trinh bay|lap bang|so sanh|kiem tra|doi chieu|ket luan|giai|dung sai|"
                   r"dung hoac sai|phan biet|huong dan|tach|liet ke|nhan dinh|the nao|la gi)\b")
_DECIDE = re.compile(r"\bdung (?:hay |hoac |va |/ )?sai\b")
_RULES = (
    ("TRUE_FALSE", _DECIDE),
    ("QPPL_STRUCTURE", re.compile(r"gia dinh.{0,40}quy dinh|quy dinh.{0,35}che tai|(?:cau truc|bo phan).{0,30}quy pham")),
    ("VPPL_ELEMENTS", re.compile(r"cau thanh (?:cua )?(?:vi pham|vppl)|dau hieu.{0,32}vi pham|mat khach quan"
                                 r"|ly tri va y chi|khach the.{0,30}(?:yeu to )?loi|loai vi pham")),
    ("QHPL_STRUCTURE", re.compile(r"(?:co cau|cau truc|phan tich|chu the|cac).{0,35}quan he phap luat"
                                  r"|chu the.{0,20}khach the.{0,30}(?:quyen|noi dung)")),
    ("CRIMINAL_AGE", re.compile(r"tuoi tron|tuoi chiu|(?:chiu |tuoi )(?:trach nhiem hinh su|tnhs)|phan loai toi|khung hinh phat")),
    ("CIVIL_INHERIT", re.compile(r"di san|di chuc|chia thua ke|thua ke the vi|suat thua ke|phan huong")),
    ("GENERAL_THEORY", re.compile(r"so sanh|phan biet|dao duc|nha nuoc|co so ly luan|ban chat phap luat")),
)
_EXPLICIT = re.compile(
    r"\b(?:dua (?:vao|tren)|tu|theo|su dung|dung lai|ket qua (?:o|tai)|nhu o)\s+"
    r"(?:ket qua (?:o |tai )?)?(?:y|phan|cau|bai)\s+([a-z]|\d+)(?: (?:va )?([a-z]|\d+))?\b"
)
_COMPARE = re.compile(
    r"\b(?:(?:ca|tung|cac) (?:hai )?(?:gia thiet|truong hop|kich ban|lan)|"
    r"tong hop|(?:doi chieu|so sanh) (?:ket qua|ket luan|hai|tong)|"
    r"(?:viet|trinh bay) (?:mot )?doan ket|ket qua (?:o )?tren)\b"
)
_CONTINUATION = {
    "VPPL_ELEMENTS": r"tung (?:nguoi|hanh vi|chu the)|yeu to loi|tac dong (?:den|vao) nhan dinh",
    "CRIMINAL_AGE": r"(?:ap dung|theo|xet) dieu 12|tung nguoi|du kien phap ly con thieu|cach tiep tuc",
    "QHPL_STRUCTURE": r"vai tro|nghia vu (?:thanh toan|giao|tra)|tung nghia vu|doi voi quan he",
    "QPPL_STRUCTURE": r"ngoai le|dieu kien de ap dung|che tai|dan chieu|doan trich",
    "GENERAL_THEORY": r"minh hoa (?:cho|gioi han)|van dung|cac (?:tieu chi|nhan dinh) tren",
    "CIVIL_INHERIT": r"tinh suat|phan bat buoc|phan chenh lech|lap lai bang|cong thuc phan huong",
    "FREE_CHAT": r"luyen tap|khung ghi chu|tu kiem tra|tu ra soat",
}


def _boundaries(masked: str):
    """Recover lost line breaks at sentence boundaries without shifting source spans."""
    if not re.search(rf"(?:câu|bài)\s+\d|{_PREFIXED_MARKER}|[a-zđ\d]\)", masked, re.I):
        return masked
    marker = rf"(?:câu(?: hỏi)?|bài(?: tập)?)\s+[1-9]\d?\b|{_PREFIXED_MARKER}(?=\s)"
    # Lettered clauses inside quoted law and multiple-choice answers are not demands.
    if re.search(r"\b(?:chia di san|cac (?:truong hop|gia thiet|yeu cau|cau hoi)|"
                 r"tung (?:y|nhan dinh)|dung (?:hay )?sai|tra loi|hay (?:phan tich|giai))\b",
                 normalize_for_search(masked)):
        marker += r"|(?:[a-zđ]|[1-9]\d?)\)(?=\s)"
    return re.sub(rf"(?i)(?<=[.!?;:])[ \t](?=[ \t]*(?:{marker}))", "\n", masked)


def _dependencies(parts, mode, norm, *, top):
    """Separate cross-references requiring a result from links useful for explanation."""
    empty = (), ()
    if not parts or "doc lap" in norm:
        return empty
    mentioned = {key for pair in _EXPLICIT.findall(norm) for key in pair if key}
    if mentioned:
        refs = tuple(p.label for p in parts if p.key in mentioned)
        return refs, refs
    if top or mode == "TRUE_FALSE":
        return empty
    previous = tuple(p.label for p in parts if p.mode == mode)
    if not previous:
        return empty
    if mode == "CIVIL_INHERIT" and re.search(
        r"\blan mo thua ke (?:thu nhat|truoc)|phan (?:da |duoc )?huong tu lan", norm
    ):
        return previous[:1], previous[:1]
    if _COMPARE.search(norm) or (
        mode == "FREE_CHAT" and re.search(r"tu kiem tra|tu ra soat", norm)
    ):
        return previous, previous if mode == "CIVIL_INHERIT" else ()
    if mode == "VPPL_ELEMENTS" and re.search(r"(?:xem xet|danh gia) lai", norm):
        return previous[:1], ()
    if mode == "QPPL_STRUCTURE" and "lap bang" in norm:
        return previous[:1], ()
    if mode == "QHPL_STRUCTURE" and "he qua doi voi" in norm:
        return previous, ()
    if mode in _CONTINUATION and re.search(_CONTINUATION[mode], norm):
        return previous[-1:], ()
    return empty


@dataclass(frozen=True)
class Part:
    key: str
    label: str
    mode: str
    start: int
    end: int
    context: str
    question: str
    depends_on: tuple[str, ...]
    requires_results: tuple[str, ...] = ()
    section: str = ""

    @property
    def prompt(self) -> str:
        task = self.question
        if self.mode == "TRUE_FALSE" and not _DECIDE.search(normalize_for_search(task)):
            task = f"Nhận định đúng hay sai? Giải thích và nêu phản ví dụ nếu phù hợp.\n{task}"
        return "\n\n".join(filter(None, (self.context, task)))


@dataclass(frozen=True)
class Exam:
    parts: tuple[Part, ...]

    def as_dict(self) -> dict:
        return {"mode": self.parts[0].mode if len({p.mode for p in self.parts}) == 1 else "FREE_CHAT",
                "demands": [{"label": p.key, "mode": p.mode, "span": {"start": p.start, "end": p.end},
                             "title": p.label, "depends_on": list(p.depends_on),
                             "requires_results": list(p.requires_results)} for p in self.parts]}


def _intent(text: str) -> str | None:
    norm = normalize_for_search(text)
    return next((mode for mode, rx in _RULES if rx.search(norm)), None)


def _group(text, common, prefix, marks, stop):
    # A subpart inherits the common statement but never a sibling's hypothetical facts.
    stops = [m.start() for m in marks[1:]] + [stop]
    bodies = [text[m.end():n].strip() for m, n in zip(marks, stops)]
    if not all(bodies):
        return []
    directions = normalize_for_search(common)
    tasks = normalize_for_search(" ".join(bodies))
    if not _TASK.search(directions + " " + tasks) and "?" not in text:
        return []
    collective = "TRUE_FALSE" if _DECIDE.search(directions) else None
    dominant = collective or _intent(" ".join(bodies)) or _intent(common)
    parts = []
    for m, body, end in zip(marks, bodies, stops):
        key = (m["top"] or m["sub"]).lower()
        label = f"Câu {key}" if m["top"] else f"Ý {key}"
        if prefix:
            label = f"{prefix}.{key}" if key.isdecimal() else f"{prefix}{key}"
        norm = normalize_for_search(body)
        mode = collective or _intent(body)
        if not m["top"] and dominant and (not mode or mode == "GENERAL_THEORY"):
            mode = dominant
        if mode is None:
            mode = understand(body).mode.value
        deps, required = _dependencies(parts, mode, norm, top=bool(m["top"]))
        end = m.start() + len(text[m.start():end].rstrip())
        parts.append(Part(key, label, mode, m.start(), end, common, body, deps, required, prefix))
    return parts


def plan_exam(text: str) -> Exam | None:
    if contains_message_control(text):
        return None
    norm = normalize_for_search(text)
    if _SYSTEM_CONTROL.search(norm) or re.search(r"\b(?:chon (?:mot )?(?:dap an|phuong an)|trac nghiem)\b", norm):
        return None
    masked = _QUOTE.sub(lambda m: " " * len(m[0]), text)
    marks = list(_HEADER.finditer(_boundaries(masked)))
    if len(marks) < 2:
        return None
    tops = [m for m in marks if m["top"]]
    parts = []
    if not tops:
        parts = _group(text, text[:marks[0].start()].strip(), "", marks, len(text))
    else:
        shared = text[:tops[0].start()].strip()
        for m, stop in zip(tops, [x.start() for x in tops[1:]] + [len(text)]):
            sub = [x for x in marks if m.end() <= x.start() < stop]
            if len(sub) >= 2:
                common = "\n\n".join(filter(None, (shared, text[m.end():sub[0].start()].strip())))
                group = _group(text, common, f"Câu {m['top']}", sub, stop)
            else:
                group = _group(text, shared, "", [m], stop)
            if not group:
                return None
            parts.extend(group)
    if len(parts) < 2 or len({p.label for p in parts}) != len(parts):
        return None
    return Exam(tuple(parts))
