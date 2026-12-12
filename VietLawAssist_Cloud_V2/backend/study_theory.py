"""Recognize self-contained applications of concepts to classroom premises."""

from __future__ import annotations

import re
from dataclasses import dataclass

from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search, normalize_nfc, strip_vietnamese_diacritics


_SENTENCES = re.compile(r"[.!?;\n]+|,\s*(?=(?:còn|trong khi|ngược lại)\s)", re.IGNORECASE)
_HEAD = r"(?:nguyen thu(?: quoc gia)?|nguoi dung dau(?: nha nuoc| quoc gia)?|tong thong)"
_ELECTED_HEAD = re.compile(
    rf"\b{_HEAD} (?:(?:do|duoc)(?: (?:nguoi dan|dan|nhan dan|cu tri|quoc hoi))? |la nguoi )?"
    r"bau(?: ra| chon)? (?:theo|voi|trong)(?: mot)? nhiem ky\b"
)
_HEREDITARY_HEAD = re.compile(
    rf"\b{_HEAD} (?:len ngoi|ke vi|nam quyen|duoc chon) "
    r"(?:theo (?:nguyen tac )?)?(?:the tap|cha truyen con noi|thua ke)\b"
)
_INFER = re.compile(r"\b(?:giai thich|vi sao|tai sao|co du|suy ra|ket luan|xac dinh)\b")
_STRUCTURE_FACT = re.compile(
    r"\b(?:co (?:cac |nhung )?(?:bang|nha nuoc|tieu bang) thanh vien"
    r"|(?:don vi(?: lanh tho)?|dia phuong|(?:tieu )?bang) (?:co|duoc|chi la) "
    r"(?:dia vi|tham quyen|quyen|dia phuong|don vi hanh chinh|hien phap rieng)"
    r"|(?:hien phap|trung uong) (?:bao dam|phan (?:quyen|dinh|chia|cap))"
    r"|chinh quyen (?:lien bang|(?:tieu )?bang))\b"
)
_REVERSE_INFERENCE = re.compile(r"\b(?:suy ra|ket luan|xac dinh) (?:rang )?(?:ai|cach|nguyen thu|nguoi dung dau|tong thong)\b")
_SPECIFIC_REMEDY = re.compile(r"\b(?:cua toi|cho toi biet toi|khieu nai|khoi kien|khieu kien|huy bo|vo hieu)\b")

_STATE_SUBJECT = r"(?:nuoc|quoc gia) (?P<state>[a-z]+(?: [a-z]+){0,3})"
_HYPOTHETICAL = r"(?:(?:gia su|gia dinh) )?"
_FEDERAL_LEVEL = r"(?:chinh quyen|cap) lien bang"
_MEMBER_LEVEL = r"(?:(?:chinh quyen|cap) )?(?:cac )?(?:tieu )?bang(?: thanh vien)?"
_LEVELS = rf"(?:{_FEDERAL_LEVEL} va {_MEMBER_LEVEL}|{_MEMBER_LEVEL} va {_FEDERAL_LEVEL})"
_SEPARATE_POWERS = re.compile(
    r"moi cap (?:deu )?co tham quyen rieng|tham quyen cua moi cap duoc (?:phan dinh|quy dinh) rieng"
)
_CONSTITUTION = rf"{_HYPOTHETICAL}hien phap(?: cua)? {_STATE_SUBJECT}"
_CONSTITUTIONAL_LAYOUT = re.compile(
    rf"{_CONSTITUTION} (?:thiet lap|xac lap|to chuc) (?:ca )?(?:hai cap )?{_LEVELS}"
    rf"(?: (?P<powers>{_SEPARATE_POWERS.pattern}))?"
)
_CONSTITUTIONAL_ALLOCATION = re.compile(
    rf"{_CONSTITUTION} (?:phan (?:dinh|chia)|quy dinh) tham quyen rieng (?:giua|cho) {_LEVELS}"
)
_ELECTED_OPENING = re.compile(rf"{_HYPOTHETICAL}{_STATE_SUBJECT} co {_ELECTED_HEAD.pattern}")
_STRUCTURE_REQUEST = re.compile(
    r"(?:(?:hay )?(?:giai thich(?: vi sao| tai sao)?|xac dinh(?: xem)?|cho biet) )?"
    rf"(?:{_STATE_SUBJECT}|day) (?:co phai la|la|thuoc) "
    r"(?:nha nuoc )?(?:don nhat hay (?:nha nuoc )?lien bang|lien bang hay (?:nha nuoc )?don nhat)"
)
_GROUNDED_SENTENCES = re.compile(r"(?<=[.!?;\n])\s+")
_UNCERTAIN_PREMISE = re.compile(r"\b(?:neu|hoac|co the|du kien|de xuat|khong|chua|chang)\b")


_DOCUMENT_NAMES = {
    "van ban": "Văn bản",
    "quyet dinh": "Quyết định",
    "nghi quyet": "Nghị quyết",
    "chi thi": "Chỉ thị",
    "thong tu": "Thông tư",
}
_DOCUMENT = rf"(?P<kind>{'|'.join(_DOCUMENT_NAMES)}) (?P<label>[a-z]|i{{1,3}}|[1-9]\d?)\b"
_DOCUMENT_SUBJECT = re.compile(rf"(?:con |trong khi |nguoc lai |trong do )?{_DOCUMENT} (?P<effect>.+)")
_STATUS_ACTION = r"(?:thu hoi|dinh chi(?: thi hanh)?|bai bo)"
_DOCUMENT_STATUS = (
    re.compile(
        rf"\b{_DOCUMENT} (?:(?:da|dang|se|tam thoi) )*"
        r"(?:het hieu luc|ngung hieu luc|chua (?:tung )?co hieu luc|khong (?:con|co) hieu luc"
        rf"|(?:bi|duoc) (?:tam thoi )?{_STATUS_ACTION})\b"
    ),
    re.compile(rf"\b{_STATUS_ACTION} (?:hieu luc cua )?{_DOCUMENT}"),
)
_CLASSROOM = re.compile(r"\b(?:gia su|gia dinh|bai tap|tinh huong gia dinh|vi du minh hoa)\b")
_DOC_REQUEST = re.compile(r"\b(?:phan biet|so sanh|doi chieu|khac biet|khac nhau)\b")
_SET_RULE = re.compile(
    r"\b(?:dat(?: ra)?|quy dinh|ban hanh|thiet lap|chua(?: dung)?) "
    r"(?:mot )?(?:quy tac (?:xu su )?chung|quy pham phap luat)\b"
)
_REPEAT = re.compile(r"\b(?:ap dung|van dung) (?:lap lai|lap di lap lai|nhieu lan|moi lan)\b")
_OPEN_CLASS = re.compile(r"\b(?:tat ca|moi|bat ky|cac) (?:ca nhan|to chuc|doanh nghiep|nguoi|chu the|ho so|truong hop)\b")
_BASIS_VERB = r"(?:can cu|dua (?:vao|tren)|ap dung|van dung|chieu theo)"
_RULE_REFERENCE = rf"{_BASIS_VERB} (?:(?:theo )?{_DOCUMENT}|(?P<bare>[a-z]|i{{1,3}}|[1-9]\d?)\b)"
_RESOLVE_CASE = r"(?:giai quyet|xu ly|chap thuan|tu choi|cap phep|xac dinh|cong nhan)"
_DECISION_LINK = re.compile(rf"{_RULE_REFERENCE} (?:de )?(?P<case>{_RESOLVE_CASE} .+)")
_FIXED_CASE = re.compile(
    r"\b(?:duy nhat|dich danh|cu the|doi tuong (?:da )?xac dinh)\b"
    r"|\b(?:mot |tung )?(?:vu viec|ho so|truong hop|yeu cau) (?:[\w ]{1,65} )?cua\b"
)
_NEGATION = re.compile(r"\b(?:khong|chua|chang|khong phai|khong he)\b")


@dataclass(frozen=True)
class TheoryApplication:
    concepts: tuple[str, ...]
    conclusion: str
    roles: tuple[str, ...] = ()
    decision_case: str = ""


def _parts(question: str) -> list[str]:
    return [part for raw in _SENTENCES.split(question) if (part := normalize_for_search(raw))]


def _state_application(parts: list[str]) -> TheoryApplication | None:
    for index, part in enumerate(parts):
        indicator = _ELECTED_HEAD.search(part)
        detail = ""
        if indicator is None:
            indicator = _HEREDITARY_HEAD.search(part)
            detail = " Việc nguyên thủ kế vị theo nguyên tắc thế tập gợi dấu hiệu của chính thể quân chủ."
        if indicator is None or re.search(r"\b(?:khong|chua|chang)\b", part[:indicator.start()]):
            continue
        # Use the premise before the proposed inference. A territorial premise
        # or a question going in the opposite direction needs its own analysis.
        inquiry = " ".join((part[indicator.end():], *parts[index + 1:]))
        if not ("don nhat" in inquiry and "lien bang" in inquiry and _INFER.search(inquiry)):
            continue
        if _REVERSE_INFERENCE.search(inquiry) or any(_STRUCTURE_FACT.search(other) for other in parts):
            return None
        return TheoryApplication(
            ("stateOverview",),
            f"**Chưa đủ dữ kiện để xác định cấu trúc nhà nước.**{detail}",
        )
    return None


def inspect_grounded_state_application(question: str) -> TheoryApplication | None:
    """Recognize a complete constitutional allocation asserted for the state in question."""
    raw_parts = _GROUNDED_SENTENCES.split(question.strip())
    if len(raw_parts) < 2 or any("?" in part for part in raw_parts[:-1]):
        return None
    if re.search(r"[\x22\x27“”‘’«»]", question):
        return None
    parts = [normalize_for_search(part) for part in raw_parts]
    request = _STRUCTURE_REQUEST.fullmatch(parts[-1])
    if request is None or any(_UNCERTAIN_PREMISE.search(part) for part in parts[:-1]):
        return None

    elected = _ELECTED_OPENING.fullmatch(parts[0])
    premises = parts[1:-1] if elected else parts[:-1]
    if not 1 <= len(premises) <= 2:
        return None
    constitution = _CONSTITUTIONAL_ALLOCATION.fullmatch(premises[0]) if len(premises) == 1 else None
    if constitution is None:
        constitution = _CONSTITUTIONAL_LAYOUT.fullmatch(premises[0])
        if constitution is None:
            return None
        if len(premises) == 1:
            if not constitution["powers"]:
                return None
        elif constitution["powers"] or not _SEPARATE_POWERS.fullmatch(premises[1]):
            return None

    state = constitution["state"]
    if request["state"] not in (None, state) or (elected and elected["state"] != state):
        return None
    election_note = (
        " Bầu nguyên thủ theo nhiệm kỳ cho biết cách hình thành chức vụ nguyên thủ, "
        "thuộc phương diện chính thể." if elected else ""
    )
    return TheoryApplication(
        ("federal",),
        "**Nhà nước liên bang.** Theo dữ kiện, hiến pháp xác lập cấp liên bang và cấp bang "
        "trong cùng một nhà nước, đồng thời bảo đảm thẩm quyền riêng cho mỗi cấp. "
        "Ở nhà nước đơn nhất, các địa phương có thể được phân cấp trong một hệ thống quyền lực thống nhất. "
        f"Căn cứ phân loại ở đây là địa vị và thẩm quyền hiến định của các bang.{election_note}",
    )


def _document_application(question: str, normalized: str) -> TheoryApplication | None:
    if not (_CLASSROOM.search(normalized) and _DOC_REQUEST.search(normalized)):
        return None
    parts = [part.strip() for part in _SENTENCES.split(normalize_nfc(question)) if part.strip()]
    identified = [
        (match, part) for part in parts if (match := _DOCUMENT_SUBJECT.fullmatch(normalize_for_search(part)))
    ]
    if len(identified) != 2 or identified[0][0]["label"] == identified[1][0]["label"]:
        return None
    rules, decisions = [], []
    for match, raw in identified:
        effect = match["effect"]
        if not _NEGATION.search(effect) and _SET_RULE.search(effect) and _REPEAT.search(effect) and _OPEN_CLASS.search(effect):
            rules.append(match)
        reference = _DECISION_LINK.fullmatch(effect)
        if not reference:
            continue
        case = reference["case"]
        # A question about one file may end in "có đúng hạn hay không".
        # A conditional action or a choice between different files needs more analysis.
        scope = re.sub(r" hay khong$", "", case)
        if (not _FIXED_CASE.search(scope) or _NEGATION.search(scope)
                or re.search(r"\b(?:neu|hoac|hay)\b", scope)):
            continue
        raw_words = list(re.finditer(r"[^\W_]+", raw))
        word_offset = len((" ".join((match[0][:match.start("effect")], effect[:reference.start("case")]))).split())
        if word_offset >= len(raw_words):
            continue
        original = raw[raw_words[word_offset].start():].strip()
        if (normalize_for_search(original) == case
                and re.fullmatch(r"[\w ,()/-]{1,280}", original)
                and not _SET_RULE.search(case)):
            decisions.append((match, reference, original))
    if len(rules) != 1 or len(decisions) != 1:
        return None
    rule = rules[0]
    decision, reference, original = decisions[0]
    if (rule is decision or (reference["label"] or reference["bare"]) != rule["label"]
            or reference["kind"] not in (None, "van ban", rule["kind"])):
        return None
    # The comparison describes ordinary legal effects. A change to the
    # status of either document needs an analysis of its timing and effect.
    role_labels = {rule["label"], decision["label"]}
    if any(
        status["label"] in role_labels
        for raw in parts
        for pattern in _DOCUMENT_STATUS
        for status in pattern.finditer(normalize_for_search(raw))
    ):
        return None
    roles = tuple(f"{_DOCUMENT_NAMES[match['kind']]} {match['label'].upper()}" for match in (rule, decision))
    return TheoryApplication(
        ("normDocument", "caseDecision"),
        "Nếu cùng một cơ quan ký, chữ ký cho biết chủ thể ban hành. "
        "Hãy xét nội dung và tác dụng pháp lý của từng văn bản, "
        "nhất là phạm vi áp dụng, cách xác định đối tượng và việc đặt ra hay áp dụng quy tắc.",
        roles,
        original,
    )


def inspect_theory_application(question: str, normalized: str) -> TheoryApplication | None:
    if _SPECIFIC_REMEDY.search(normalized):
        return None
    parts = _parts(question)
    return _state_application(parts) or _document_application(question, normalized)
