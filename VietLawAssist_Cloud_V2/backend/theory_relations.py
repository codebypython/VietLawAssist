"""Minimum coverage checks for two-way explanations of the State and law."""

from __future__ import annotations

import re

from ..data.text_norm import normalize_for_search

_STATE = r"(?:nha nuoc|bo may cong quyen|quyen luc cong)"
_LAW = re.compile(r"\b(?:phap luat|luat dinh|quy dinh phap ly|theo luat)\b")
_PAIR = r"(?:nha nuoc (?:va|voi) phap luat|phap luat (?:va|voi) nha nuoc)"
_RELATION = r"(?:quan he|lien he|gan bo|tuong tac|tuong ho|tac dong|anh huong|chi phoi)"
_RECIPROCAL = r"(?:hai chieu|qua lai|lan nhau|nguoc lai|voi nhau|cho nhau)"
_TOPIC = re.compile(rf"\b(?:{_RELATION}.{{0,55}}{_PAIR}|{_PAIR}.{{0,45}}{_RELATION})\b")
_STATE_TO_LAW = re.compile(rf"\bnha nuoc.{{0,70}}{_RELATION}.{{0,90}}phap luat\b")
_LAW_TO_STATE = re.compile(rf"\bphap luat.{{0,70}}{_RELATION}.{{0,90}}nha nuoc\b")

_EXAMPLE_REQUEST = re.compile(
    r"\b(?:(?:cho|lay|neu|kem|bang|dua ra|voi|co|va) (?:mot |hai )?vi du"
    r"|(?:hay |de |can )?minh hoa|(?:mot|hai) vi du)\b"
)
_OMIT_EXAMPLE = re.compile(
    r"\b(?:khong|dung|khoi) (?:can |phai )?(?:cho |lay |neu |co |dua ra )?"
    r"(?:mot |hai )?(?:vi du|minh hoa)\b"
)
_EXAMPLE_MARKER = re.compile(
    r"\b(?:vi du|chang han|don cu|minh hoa|gia su|tinh huong gia dinh)\b"
)
_SPLIT_CLAUSES = re.compile(r"[\n.!?;]+|,\s*(?=(?:còn|ngược lại|trong khi)\b)", re.IGNORECASE)

_RULEMAKING = re.compile(r"\b(?:ban hanh|thua nhan|cong nhan|dat ra|lam ra)\b")
_IMPLEMENTATION = re.compile(
    r"\b(?:bao dam|dam bao|to chuc|cuong che|giam sat|kiem tra)"
    r"(?: \w+){0,6} (?:thuc hien|thuc thi|thi hanh|tuan thu)\b"
    r"|\bto chuc ap dung\b"
)
_POWERS = re.compile(r"\b(?:tham quyen|quyen han|nhiem vu|chuc nang|to chuc|co cau)\b")
_LIMITS = re.compile(
    r"\b(?:gioi han|rang buoc|kiem soat|pham vi|khuon kho|trinh tu|thu tuc"
    r"|phai (?:tuan theo|tuan thu)|chi duoc|(?:dung|thuoc) tham quyen|theo quy trinh|khong duoc)\b"
)
_STATE_ACTOR = re.compile(
    r"\b(?:nha nuoc|co quan (?:nha nuoc|hanh chinh|cong quyen|co tham quyen)"
    r"|chinh quyen|uy ban|toa an|quoc hoi|chinh phu)\b"
)
_CONCRETE_ACTION = re.compile(
    r"\b(?:tiep nhan|xu ly|giai quyet|phan hoi|cap|tu choi|nop|xet xu|xet duyet"
    r"|ra quyet dinh|kiem tra|xu phat|kiem dinh|quyet dinh|thu hoi|niem yet|ban hanh)\b"
)
_EXAMPLE_SUBJECT = re.compile(
    r"\b(?:ho so|yeu cau|giay phep|vu viec|vi pham|don de nghi|quyet dinh"
    r"|quy tac|van ban|co so|ngoai le|le phi|tieu chuan)\b"
)
_NEGATED_ACTION = re.compile(r"\b(?:khong|chua|chang|khong he)(?: \w+){0,3}$")


def _relation_request(question: str) -> str:
    query = normalize_for_search(question)
    if _TOPIC.search(query):
        return query
    if "nha nuoc" not in query or "phap luat" not in query:
        return ""
    if re.search(rf"\b{_RECIPROCAL}\b", query) and re.search(
        rf"\b(?:{_RELATION}|vai tro|doi voi)\b", query
    ):
        return query
    parts = [normalize_for_search(raw) for raw in _SPLIT_CLAUSES.split(question)]
    if any(
        _STATE_TO_LAW.search(a) and _LAW_TO_STATE.search(b)
        or _LAW_TO_STATE.search(a) and _STATE_TO_LAW.search(b)
        for a, b in zip(parts, parts[1:])
    ):
        return query
    return ""


def _requested_example(query: str) -> re.Match[str] | None:
    return None if _OMIT_EXAMPLE.search(query) else _EXAMPLE_REQUEST.search(query)


def _limit_example_requested(query: str, request: re.Match[str]) -> bool:
    detail = query[request.start():]
    return bool(_LIMITS.search(detail) or _POWERS.search(detail)) and bool(_STATE_ACTOR.search(detail))


def relation_guidance(question: str) -> str:
    """Return focused instructions for a two-way classroom question."""
    if not (query := _relation_request(question)):
        return ""
    guidance = (
        "Trình bày hai chiều từ học liệu đã cấp. Giải thích cách Nhà nước ban hành hoặc "
        "thừa nhận quy tắc và bảo đảm thực hiện. Giải thích cách pháp luật xác lập thẩm quyền "
        "và giới hạn việc thực thi quyền lực công. Gắn mã học liệu vào từng ý có căn cứ. "
        "Chỉ gắn tên cơ quan với thẩm quyền cụ thể hoặc dẫn số điều khi đoạn được cấp "
        "trực tiếp hỗ trợ nhận định đó."
    )
    if request := _requested_example(query):
        guidance += (
            " Nếu chưa có ví dụ trong đề hoặc nguồn, dùng một cơ quan giả định. "
            "Nêu rõ đây là ví dụ giả định, không tự gán tên cơ quan thật, số điều hay văn bản. "
            "Nêu cơ quan, việc cơ quan làm và quy tắc minh họa, dùng dữ kiện của đề nếu đã có."
        )
        if _limit_example_requested(query, request):
            guidance += " Nêu phạm vi được giao hoặc thủ tục bắt buộc và cách nó giới hạn hành động của cơ quan."
    return guidance


def _affirmed_action(pattern: re.Pattern[str], clause: str) -> bool:
    normalized = re.sub(r"\bkhong (?:chi|nhung)\b", "", clause)
    return any(
        not _NEGATED_ACTION.search(normalized[:match.start()].rstrip())
        for match in pattern.finditer(normalized)
    )


def _usable_example(example: str, *, limits: bool) -> bool:
    if not (
        _STATE_ACTOR.search(example)
        and _CONCRETE_ACTION.search(example)
        and _EXAMPLE_SUBJECT.search(example)
    ):
        return False
    return bool(_LIMITS.search(example)) if limits else bool(
        _LIMITS.search(example) or _LAW.search(example) or _RULEMAKING.search(example)
    )


def relation_issue(question: str, text: str) -> str:
    """Check that an answer covers both roles and illustrates them when asked.

    Citation and authority verification belong to the source review.
    """
    if not (query := _relation_request(question)):
        return ""
    explanation = []
    examples = []
    for raw in _SPLIT_CLAUSES.split(text):
        clause = normalize_for_search(raw)
        marker = _EXAMPLE_MARKER.search(clause)
        if marker:
            examples.append(clause[marker.end():])
            clause = clause[:marker.start()]
        elif examples and (not examples[-1].strip() or not _usable_example(examples[-1], limits=False)):
            examples[-1] += " " + clause
            continue
        explanation.append(clause)

    has_state = any(re.search(rf"\b{_STATE}\b", clause) for clause in explanation)
    if not has_state or not all(
        any(_affirmed_action(action, clause) for clause in explanation)
        for action in (_RULEMAKING, _IMPLEMENTATION)
    ):
        return (
            "Giải thích chiều Nhà nước tác động đến pháp luật, gồm việc ban hành hoặc "
            "thừa nhận quy tắc và tổ chức bảo đảm thực hiện."
        )
    law_clauses = [clause for clause in explanation if _LAW.search(clause)]
    if not (
        any(_affirmed_action(_POWERS, clause) for clause in law_clauses)
        and any(_affirmed_action(_LIMITS, clause) for clause in law_clauses)
    ):
        return (
            "Giải thích chiều pháp luật tác động đến Nhà nước, gồm căn cứ xác lập thẩm quyền "
            "và giới hạn khi cơ quan thực thi quyền lực công."
        )

    if request := _requested_example(query):
        limits = _limit_example_requested(query, request)
        if not any(_usable_example(example, limits=limits) for example in examples):
            if limits:
                return "Bổ sung ví dụ cụ thể về một việc cơ quan thực hiện trong phạm vi thẩm quyền hoặc theo thủ tục luật định."
            return "Bổ sung ví dụ cụ thể minh họa một chiều tác động giữa Nhà nước và pháp luật."
    return ""