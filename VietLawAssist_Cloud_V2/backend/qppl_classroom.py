"""Parse one explicit rule in a classroom quotation."""

from __future__ import annotations

from dataclasses import dataclass
import re

from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


_QUOTE = re.compile(r'“([^”\r\n]+)”|"([^"\r\n]+)"|‘([^’\r\n]+)’')
_FRAME = re.compile(
    r"\b(?:de(?: bai)?|van ban|quy pham|quy tac|quy dinh|dieu khoan|cau|dieu \d+) (?:gia dinh|mo phong)\b"
)
_TASK = re.compile(r"\b(?:gia dinh|quy dinh|che tai|bo phan|phan nao|cau truc|co cau)\b")
_OUTSIDE_SCOPE = re.compile(
    r"\b(?:tra(?: cuu)? (?:nguon|van ban|dieu luat)|nguyen van|so hieu van ban|thuoc van ban nao|nguon chinh thuc|"
    r"dang co hieu luc|hieu luc hien nay|so sanh|doi chieu|lien he|tinh huong|ap dung (?:vao|cho)|"
    r"vi du|minh hoa|gia su|gia du|bao nhieu|cho biet them|ngoai ra|thuc te)\b"
)
_MODALITY = (
    r"(?:không được|không phải|chỉ được|phải|có nghĩa vụ|có trách nhiệm|có quyền|"
    r"được phép|được quyền|được (?=ủy quyền\b|đề nghị\b|lựa chọn\b|đăng ký\b|nộp\b|sử dụng\b|tham gia\b))"
)
# This grammar is restricted to one actor phrase and one main verb.
_OPERATIVE = re.compile(
    rf"(?P<actor>[^,;.!?:]+?)\s+(?P<modal>{_MODALITY})\s*(?P<action>[^,;.!?:]+?)(?:\.)?\Z",
    re.IGNORECASE,
)
# Bare 'được' retains its whitespace for the look-ahead in _OPERATIVE.
_NESTED_SCOPE = re.compile(
    r"\b(?:không được|không phải|phải|có quyền|có thể|được phép|được quyền|"
    r"được (?:ủy quyền|đề nghị|lựa chọn|đăng ký|nộp|sử dụng|tham gia)|"
    r"nếu|trường hợp|thì|nhưng|tuy nhiên|bị (?:phạt|xử lý)|buộc|trừ)\b", re.IGNORECASE,
)
_ACTOR = re.compile(r"^(?:người|cá nhân|cơ sở|cơ quan|tổ chức|đơn vị|doanh nghiệp|chủ thể|bên|nhân viên)\b", re.I)
_EXCEPTION = re.compile(r"^(?P<main>[^,]+),\s*trừ (?:trường hợp|khi)\s+(?P<excluded>[^,;.!?:]+?)\.?$", re.I)
_DELEGATION = re.compile(r"\b(?:uy quyen|giao quyen|giao cho|nho (?:nguoi|ben) khac)\b")
_DENIAL = re.compile(r"\b(?:khong thuoc|khong phai la|khong nam trong|khong tinh vao) (?:phan )?gia dinh\b")
_EXPLICIT_PERFORMER = re.compile(r"\b(?:nguoi|ben) .{1,70}\b(?:duoc phep|co quyen|co the)\b")
_EXCEPTION_REVERSED = (
    r"(?:quy tac(?: nay)? |quy dinh(?: nay)? |nghia vu(?: nay)? |"
    r"nghia vu .{1,64}? )?khong (?:duoc )?ap dung|khong (?:con )?bat buoc"
)


@dataclass(frozen=True)
class ClassroomClause:
    actor: str
    modal: str
    action: str
    excluded: str | None

    @property
    def permission(self) -> bool:
        return normalize_for_search(self.modal) in {"duoc", "duoc phep", "duoc quyen", "co quyen", "chi duoc"}

    @property
    def delegation(self) -> bool:
        return self.permission and normalize_for_search(self.action).startswith("uy quyen ")

    def scope_issue(self, conditions: list[str], dispositions: list[str]) -> str | None:
        action = normalize_for_search(self.action)
        modal = normalize_for_search(self.modal)
        if self.delegation:
            operatives = r"(?:duoc(?: phep| quyen)?|co (?:the|quyen)) (?:uy quyen|giao quyen|nho)"
        else:
            operatives = re.escape(f"{modal} {action}")
        for condition in conditions:
            if any(
                re.search(rf"\b{operatives}\b", normalized) and not _DENIAL.search(normalized)
                for piece in re.split(r"[.!?;\n]+", condition)
                if (normalized := normalize_for_search(piece))
            ):
                return "Giữ phần Giả định ở chủ thể và điều kiện. Chuyển cách xử sự theo câu trích sang phần Quy định."
        if self.delegation and any(_EXPLICIT_PERFORMER.search(part) for part in dispositions) and not any(
            _DELEGATION.search(part) for part in dispositions
        ):
            return "Nêu quyền lựa chọn của người có thể ủy quyền. Việc người khác thực hiện thay là hành vi được giao."
        if self.excluded:
            exception = re.escape(normalize_for_search(self.excluded))
            if any(re.search(
                rf"\btru (?:truong hop|khi) {exception} (?:thi )?(?:{_EXCEPTION_REVERSED})\b", part
            ) for part in dispositions):
                return "Nêu cách xử sự áp dụng trong trường hợp thông thường. Chỉ loại đúng trường hợp ngoại lệ nêu trong câu."
        return None


def classroom_clause(query: str) -> ClassroomClause | None:
    """Recognize a simple self-contained exercise without treating its numbering as law."""
    quotes = list(_QUOTE.finditer(query))
    if len(quotes) != 1 or len(query) > 1600:
        return None
    quote = quotes[0]
    frame = normalize_for_search(query[:quote.start()])
    task = normalize_for_search(query[quote.end():])
    if not _FRAME.search(frame) or not _TASK.search(task) or _OUTSIDE_SCOPE.search(frame + " " + task):
        return None
    outside = query[:quote.start()] + " " + query[quote.end():]
    if re.search(r"\bnếu\b", outside, re.IGNORECASE):
        return None
    parsed = parse_legal_query(outside)
    if parsed.out_of_corpus_law_mentioned or any(ref.law_code for ref in parsed.citations):
        return None
    text = " ".join(next(value for value in quote.groups() if value).split())
    if not text or len(text) > 360 or "..." in text or "…" in text:
        return None
    if exception := _EXCEPTION.fullmatch(text):
        text, excluded = exception["main"], exception["excluded"]
    else:
        excluded = None
    match = _OPERATIVE.fullmatch(text)
    if match is None or not _ACTOR.match(match["actor"]):
        return None
    if match["modal"].casefold() == "không phải" and re.match(r"là\b", match["action"], re.I):
        return None
    if any(_NESTED_SCOPE.search(part) for part in (match["actor"], match["action"], excluded or "")):
        return None
    return ClassroomClause(match["actor"], match["modal"].strip(), match["action"].strip(), excluded)
