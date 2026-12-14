"""Closed Vietnamese proposition grammar for two concepts in the state theory unit."""
from dataclasses import dataclass
import hashlib
import re
import unicodedata

NATURE = "TH_CH01_SEC02_STATE_NATURE"
FUNCTIONS = "TH_CH01_SEC04_STATE_FUNCTIONS"
DIGEST = {
    NATURE: "9a23db8bda027f90ab40a8f436a4682191481bc657575acf5a20e86a5453320f",
    FUNCTIONS: "25f68daee5b5c9e15e129ed04edc20dbcf93ecbe54c966fa986caea237c03851",
}
ASPECTS = {
    "giai cap": "tính giai cấp",
    "xa hoi": "tính xã hội",
    "doi noi": "chức năng đối nội",
    "doi ngoai": "chức năng đối ngoại",
}
_REQUEST = r"(?:giai thich(?: vi sao| tai sao)?|vi sao|tai sao)(?: ngan gon)?(?: giup (?:em|minh|toi))?"
_EXAMPLE = r"(?:cho|neu|lay) (?:em |minh |toi )?(?:mot )?vi du(?: minh hoa)?"
HEADER = re.compile(
    r"^(?:hay )?(?:(?:xac dinh|cho biet|xet xem|ket luan) )?(?:(?:(?:cac|nhung) )?(?:nhan dinh|menh de|khang dinh|cau)"
    r"(?: (?:duoi day|sau day|sau|nay))? )?(?:la )?(?:dung (?:hay |hoac |va )?sai|d s)"
    rf"(?: (?:va )?(?:hay )?{_REQUEST})?(?: (?:va )?{_EXAMPLE})?(?: |$)"
)
TAIL = re.compile(
    r" (?:(?:hay )?(?:cho biet )?(?:nhan dinh|menh de|khang dinh|cau) (?:tren|nay) )?"
    r"(?:la )?(?:dung (?:hay |hoac |va )?sai|d s|co dung khong|dung khong|dung hay khong|phai khong)(?: a| nhi| vay)?"
    rf"(?: (?:va )?(?:hay )?{_REQUEST})?$"
)


def fold(text):
    text = unicodedata.normalize("NFD", text.lower().replace("Đ", "đ")).replace("đ", "d")
    return "".join(c for c in text if not unicodedata.combining(c))


def strip_prompt(raw):
    """Consume presentation syntax, never logical operators or an extra assertion."""
    text = fold(raw)
    # Treat a dash between the paired predicates as punctuation only.
    # Preserve negatives, ranges, arithmetic, and unrelated clauses verbatim.
    text = re.sub(r"\b(tinh (?:giai cap|xa hoi))\s*[–—]\s*(?=ma con\b|khong co tinh\b)",
                  r"\1, ", text)
    text = re.sub(r"(?:[.,!?]\s*|\s+)(?:(?:em|minh|toi) hieu (?:vay|the) )?"
                  r"(dung khong|co dung khong|dung hay sai) (?:a|nhi|vay)\s*[?.!]*$", r" \1", text)
    text = re.sub(r"\bmac\s*[-–]\s*le\s*nin\b", "mac le nin", text)
    text = re.sub(r"\b(dung|d)\s*[/–-]\s*(sai|s)\b", r"\1 \2", text)
    text = re.sub(r"(^|[?:.\n]\s*)\s*(?:cau\s*)?\d{1,2}[.)]\s*", r"\1 ", text, count=1)
    if re.search(r"[^a-z0-9\s.,!?():“”'\"‘’]", text):
        return ""
    text = re.sub(r"\s+(?:va )?(?:neu |chi ro |cho biet )?can cu (?:phap ly|ly luan)(?:[.!?]+)?$", "", text)
    # A question mark, period or exclamation between assertions is not a list separator.
    fragments = [" ".join(re.findall("[a-z]+|[0-9]+", part)) for part in re.split(r"[.!?]+", text)]
    claims = [f for f in fragments if f and not HEADER.fullmatch(f) and not TAIL.fullmatch(" "+f)
              and not re.fullmatch(rf"(?:va )?(?:hay )?(?:{_REQUEST}(?: va {_EXAMPLE})?|{_EXAMPLE})", f)]
    if len(claims) > 1:
        return ""
    text = " ".join(f for f in fragments if f)
    text = HEADER.sub("", text, count=1)
    text = re.sub(r"^(?:nhan dinh|menh de|khang dinh)(?: sau day| sau| nay)? ", "", text)
    text = re.sub(rf" (?:va )?(?:hay )?{_EXAMPLE}$", "", text)
    text = TAIL.sub("", text)
    return re.sub(rf" (?:hay )?{_REQUEST}$", "", text)


@dataclass(frozen=True)
class Claim:
    doc_id: str
    verdict: bool
    first: str
    reason: str
    illustration: str = ""

    def render(self, docs):
        matches = [d for d in docs if d.doc_id == self.doc_id]
        if len(matches) != 1:
            return None
        doc = matches[0]
        if not (doc.is_active and doc.doc_type == "textbook" and doc.chapter_number == 1
                and hashlib.sha256(" ".join(doc.content.split()).encode()).hexdigest() == DIGEST[self.doc_id]):
            return None
        label = "ĐÚNG." if self.verdict else "SAI."
        if self.doc_id == NATURE:
            basis = ("Theo lý luận Mác – Lênin, bản chất của Nhà nước thể hiện ở hai mặt cùng tồn tại."
                     "\n\n- **Tính giai cấp** thể hiện ở việc Nhà nước dùng quyền lực công để bảo vệ "
                     "lợi ích cơ bản của giai cấp nắm quyền và duy trì trật tự phù hợp với lợi ích đó."
                     "\n- **Tính xã hội** thể hiện ở việc Nhà nước tổ chức giải quyết những công việc "
                     "chung mà từng cá nhân riêng lẻ khó tự thực hiện.")
            example = ("Khi Nhà nước tổ chức phòng dịch hoặc xây dựng hệ thống đê điều, nhiều nhóm "
                       "dân cư cùng được bảo vệ. Vì vậy, nếu chỉ nhìn vào lợi ích của giai cấp nắm "
                       "quyền thì sẽ bỏ sót vai trò phục vụ cộng đồng.")
        else:
            basis = ("Xét theo phạm vi hoạt động, Nhà nước có chức năng đối nội và chức năng đối ngoại. "
                     "Đối nội là quản lý các công việc trong nước. Đối ngoại là xử lý quan hệ với "
                     "các quốc gia và tổ chức quốc tế.")
            example = ("Tổ chức phòng dịch trong nước là hoạt động đối nội. Phối hợp với nước láng giềng "
                       "để kiểm soát dịch qua biên giới là hoạt động đối ngoại.")
        section = "Bản chất của Nhà nước" if self.doc_id == NATURE else "Chức năng của Nhà nước"
        return (f"{label}\n\n**Căn cứ lý luận.** Pháp luật đại cương, Chương 1, mục {section}. {basis}\n\n"
                f"**Giải thích.** {self.reason}\n\n**Ví dụ.** {self.illustration or example}")


# Paired constructions distinguish “không chỉ ... mà còn” from negative predicates.
_PAIR = (
    (r"khong (?:chi|nhung) {a} ma (?:con )?{b}", True),
    (r"vua {a} vua {b}", True),
    (r"vua {a} vua khong {b}", False),
    (r"vua khong {a} vua {b}", False),
    (r"(?:khong the|khong) dong thoi {a} va {b}", False),
    (r"khong {a} (?:cung |va cung |va )khong {b}", False),
    (r"chi {a} (?:ma |va |chu |hoan toan |ma hoan toan )?khong {b}", False),
    (r"{a} (?:nhung |va |ma |chu )?khong {b}", False),
    (r"(?:dong thoi )?{a} (?:va |lan |dong thoi ){b}", True),
)


# A uniform degree of expression is a stronger claim than coexistence.
_SIDES = r"tinh (giai cap|xa hoi) va (?:tinh )?(giai cap|xa hoi)"
_UNIFORM = r"(?:ngang nhau|bang nhau|(?:duoc )?(?:the hien|bieu hien) o muc do (?:nhu|bang|ngang) nhau)"
_DIFFERENT = r"(?:khac nhau|(?:the hien|bieu hien) o muc do khac nhau)"
_CONTEXT = r"(?:tuy (?:vao )?(?:tung )?kieu nha nuoc)"


def _degree(text):
    sense = None
    m = re.fullmatch(
        rf"(?:(?:trong|o) (?:moi|tat ca cac) (?:kieu )?nha nuoc )?"
        rf"{_SIDES}(?: cua nha nuoc)? "
        rf"(luon(?: luon)?|luc nao cung|deu|khong phai luc nao cung) {_UNIFORM}", text)
    if m and "nha nuoc" in text and m[1] != m[2]:
        # “đều” alone is not necessarily a universal quantifier over states.
        if m[3] != "deu" or text.startswith(("trong ", "o ")):
            sense = m[3].startswith("khong phai")
    for form in (rf"{_CONTEXT} {_SIDES} co the {_DIFFERENT}",
                 rf"(?:muc do (?:the hien|bieu hien) cua )?{_SIDES} co the {_DIFFERENT} {_CONTEXT}"):
        if (pair := re.fullmatch(form, text)) and pair[1] != pair[2]:
            sense = True
    if sense is not None:
        return Claim(NATURE, sense, "giai cap",
                     "Cùng tồn tại chỉ có nghĩa là có cả hai mặt. Tùy kiểu nhà nước, mức độ biểu hiện "
                     "và sự ưu tiên dành cho từng mặt có thể khác nhau. Vì thế, không thể khẳng định "
                     "hai mặt luôn ngang nhau, cũng không thể suy ra chúng luôn khác nhau.",
                     "Khi tổ chức cứu trợ sau lũ cho nhiều nhóm dân cư, Nhà nước thể hiện rõ "
                     "vai trò xã hội. Khi bảo vệ lợi ích của giai cấp nắm quyền, mặt giai cấp "
                     "thể hiện rõ hơn. Không có một tỷ lệ cố định cho hai mặt.")


_FIELD = r"(doi noi|doi ngoai)"
_STATE = r"(?: cua nha nuoc)?"
_ACTIVITIES = (
    (r"(?:bao dam|giu gin|duy tri) trat tu (?:cong cong|an toan xa hoi)(?: trong nuoc)?",
     "doi noi", "Giữ gìn trật tự trong nước"),
    (r"(?:phat trien (?:giao duc|y te)|bao ve moi truong|bao dam an sinh xa hoi) trong nuoc",
     "doi noi", "Hoạt động quản lý trong nước này"),
    (r"(?:thiet lap|duy tri|phat trien) quan he ngoai giao"
     r"(?: voi (?:cac )?(?:quoc gia|nuoc) khac)?",
     "doi ngoai", "Quan hệ ngoại giao giữa các quốc gia"),
    (r"hop tac (?:kinh te|quoc te) voi (?:cac )?(?:quoc gia|nuoc) khac",
     "doi ngoai", "Hợp tác với các nước khác"),
)


def _functions(text):
    if m := re.fullmatch(rf"moi hoat dong cua nha nuoc deu (?:thuoc|la) chuc nang {_FIELD}", text):
        other = "doi noi" if m[1] == "doi ngoai" else "doi ngoai"
        return Claim(FUNCTIONS, False, m[1],
                     f"Từ “mọi” loại bỏ {ASPECTS[other]}. Chỉ cần một hoạt động thuộc nhóm đó "
                     "là đủ để bác bỏ nhận định.")
    if m := re.fullmatch(
            rf"(?:hai )?(?:chuc nang )?{_FIELD} va (?:chuc nang )?{_FIELD}{_STATE} (.+)", text):
        if m[1] == m[2]:
            return None
        if re.fullmatch(r"la (?:hai mat (?:cua )?)?ban chat (?:cua )?nha nuoc", m[3]):
            return Claim(FUNCTIONS, False, m[1],
                         "Đối nội và đối ngoại phân loại những việc Nhà nước làm theo phạm vi "
                         "hoạt động. Nhận định đã nhầm chức năng với bản chất của Nhà nước.")
        linked = re.fullmatch(r"(?:co moi quan he mat thiet|gan bo mat thiet)(?: voi nhau)?"
                              r"|tac dong qua lai(?: lan nhau)?", m[3])
        separate = re.fullmatch(r"(?:hoan toan )?doc lap(?: voi nhau)?|khong lien quan den nhau", m[3])
        if linked or separate:
            return Claim(FUNCTIONS, bool(linked), m[1],
                         "Đối nội và đối ngoại gắn bó với nhau. Nhu cầu trong nước định hướng "
                         "hoạt động đối ngoại. Hợp tác quốc tế lại hỗ trợ các nhiệm vụ trong nước.")
    if m := re.fullmatch(rf"chuc nang {_FIELD}{_STATE} (khong )?(?:giu vai tro )?"
                         rf"quyet dinh (?:doi voi )?chuc nang {_FIELD}{_STATE}", text):
        if m[1] != m[3]:
            return Claim(FUNCTIONS, (m[1] == "doi noi") != bool(m[2]), m[1],
                         "Theo cách phân loại trong học phần, chức năng đối nội giữ vai trò "
                         "quyết định đối với chức năng đối ngoại. Đối ngoại tạo điều kiện thuận lợi "
                         "cho đối nội. Tác động qua lại không có nghĩa là có thể đảo chiều quan hệ này.")
    for activity, actual, subject in _ACTIVITIES:
        m = re.fullmatch(
            rf"(?:viec )?{activity} (khong )?(?:la (?:mot )?hoat dong (?:thuoc chuc nang )?"
            rf"|(?:thuoc|la) chuc nang |phai la chuc nang ){_FIELD}{_STATE}", text)
        if m and (" phai la " not in text or m[1]):
            reason = ("giải quyết công việc trong phạm vi một quốc gia" if actual == "doi noi"
                      else "gắn với quan hệ giữa Nhà nước và các chủ thể quốc tế")
            return Claim(FUNCTIONS, (m[2] == actual) != bool(m[1]), actual,
                         f"{subject} {reason}, nên thuộc {ASPECTS[actual]}. "
                         "Tiêu chí phân loại là phạm vi quan hệ mà hoạt động hướng tới.")
    return None


_NATURE_SUBJECT = r"(?:ban chat (?:cua )?)?nha nuoc"
_ASPECT = r"tinh (giai cap|xa hoi)"
_PAIR_REASON = ("Tính giai cấp và tính xã hội cùng tồn tại trong bản chất của Nhà nước. "
                "Việc thừa nhận một mặt không loại trừ mặt kia.")


def _judgment(text):
    """Evaluate the inner proposition first. Only one explicit judgment is allowed."""
    deny = re.fullmatch(rf"(?:khong the noi (?:rang )?|khong dung khi cho rang )({_NATURE_SUBJECT} .+)", text)
    report = re.fullmatch(rf"noi (?:rang )?({_NATURE_SUBJECT} .+) la (dung|sai)", text)
    if not (deny or report):
        return None
    inner = (deny or report)[1]
    # Restrict the quoted predicate to nature. No further wrappers or open conditions.
    if not re.fullmatch(rf"{_NATURE_SUBJECT} (?:chi |vua |co |mang |dong thoi ).+", inner):
        return None
    claim = _predicate(inner, inner)
    if not claim or claim.doc_id != NATURE:
        return None
    rejects = bool(deny or report[2] == "sai")
    action = "bác bỏ" if rejects else "tán thành"
    inner_truth = "đúng" if claim.verdict else "sai"
    why = (f"Mệnh đề bên trong {inner_truth}. {claim.reason} "
           f"Nhận định được hỏi {action} mệnh đề đó.")
    return Claim(NATURE, claim.verdict != rejects, claim.first, why)


def _coexistence(text):
    """Keep the same subject on both sides and require two distinct aspects."""
    m = re.fullmatch(rf"{_ASPECT}(?: cua nha nuoc)? (khong (?:he )?)?loai tru "
                     rf"{_ASPECT}(?: cua nha nuoc)?", text)
    if m and "cua nha nuoc" in text and m[1] != m[3]:
        return Claim(NATURE, bool(m[2]), m[1], _PAIR_REASON)

    m = re.fullmatch(rf"{_NATURE_SUBJECT} khong (?:co|mang) {_ASPECT} (?:ma|nhung) "
                     rf"van (?:co|mang) {_ASPECT}", text)
    if m and m[1] != m[2]:
        return Claim(NATURE, False, m[1],
                     f"Vế đầu phủ nhận {ASPECTS[m[1]]}. " + _PAIR_REASON)

    # A premise asserting one aspect cannot prove the other absent.
    premise = rf"{_NATURE_SUBJECT} (?:co|mang) {_ASPECT}"
    m = re.fullmatch(rf"(?:(?:vi|do) )?{premise} nen {_NATURE_SUBJECT} "
                     rf"(chi|khong(?: con)?) (?:co|mang) {_ASPECT}", text)
    if m and (m[2] == "chi" or m[1] != m[3]):
        return Claim(NATURE, False, m[1],
                     f"Vế đầu đúng khi ghi nhận {ASPECTS[m[1]]}. "
                     "Sai ở bước suy ra Nhà nước chỉ có một mặt. " + _PAIR_REASON)

    m = re.fullmatch(rf"(?:tuy )?{_NATURE_SUBJECT} (?:tuy )?(?:co|mang) {_ASPECT} nhung "
                     rf"(?:{_NATURE_SUBJECT} )?(van|khong(?: con)?) (?:co|mang) {_ASPECT}", text)
    if m and m[1] != m[3]:
        return Claim(NATURE, m[2] == "van", m[1], _PAIR_REASON)

    m = re.fullmatch(rf"{_NATURE_SUBJECT} khong (?:chi|nhung) (?:co|mang) {_ASPECT} ma "
                     rf"(?:no|nha nuoc) con (?:co|mang) {_ASPECT}", text)
    if m and m[1] != m[2]:
        return Claim(NATURE, True, m[1], _PAIR_REASON)
    return None


def parse_state(raw):
    text = strip_prompt(raw)
    text = re.sub(r"^theo (?:quan diem|hoc thuyet) (?:cua )?(?:chu nghia )?mac (?:le nin|lenin) ", "", text)
    if pair := re.fullmatch(
            r"ban chat (?:cua )?nha nuoc (?:co|gom) (?:dong thoi )?(?:hai|2) mat "
            r"(?:mot mat |mot mat la )?(?:tinh )?(giai cap|xa hoi) va "
            r"(?:mot mat |mot mat la )?(?:tinh )?(giai cap|xa hoi)",text):
        if pair[1]!=pair[2]:
            return Claim(NATURE,True,pair[1],"Hai mặt này cùng tồn tại trong bản chất của Nhà nước.")
    if re.fullmatch(r"nha nuoc co tinh xa hoi vi (?:phai )?(?:lo|giai quyet) (?:cong )?viec chung "
                    r"(?:nen|do do|vi vay) (?:ve ban chat )?nha nuoc chi co tinh xa hoi", text):
        return Claim(NATURE,False,"xa hoi","Việc lo công việc chung thể hiện tính xã hội. "
                     "Từ đó không thể suy ra Nhà nước chỉ có tính xã hội vì còn mặt giai cấp.")
    if m := re.fullmatch(r"khong co nha nuoc nao chi (?:co|mang) tinh (giai cap|xa hoi)", text):
        return Claim(NATURE, True, m[1],
                     "Câu này phủ định khả năng một nhà nước chỉ có duy nhất một mặt. "
                     "Tính giai cấp và tính xã hội luôn cùng tồn tại.")
    if text.startswith("khong phai "):
        positive = text.removeprefix("khong phai ")
        if positive.startswith(("khong phai ", "co phai ")) or " khong " in positive:
            return None
        claim = parse_state(positive)
        if not claim:
            return None
        return Claim(claim.doc_id, not claim.verdict, claim.first,
                     "Cụm “không phải” phủ định toàn bộ mệnh đề phía sau. "
                     + ("Mệnh đề đó đúng, nên phủ định của nó sai. " if claim.verdict
                        else "Mệnh đề đó sai, nên phủ định của nó đúng. ")
                     + claim.reason, claim.illustration)
    if text.startswith("co phai ") and text.endswith(" khong"):
        text = text[8:-6]
    if result := _degree(text) or _functions(text) or _judgment(text) or _coexistence(text):
        return result
    if m := re.fullmatch(
            r"tinh (giai cap|xa hoi) va tinh (giai cap|xa hoi) "
            r"(la hai mat cua ban chat (?:cua )?nha nuoc|cua nha nuoc (?:khong loai tru nhau|loai tru nhau|co loai tru nhau khong))", text):
        if m[1] == m[2]:
            return None
        return Claim(NATURE, m[3].startswith("la ") or "khong loai tru" in m[3], m[1],
                     "Tính giai cấp và tính xã hội cùng tồn tại trong bản chất của Nhà nước.")
    if m := re.fullmatch(r"chuc nang (doi noi|doi ngoai) va chuc nang (doi noi|doi ngoai) "
                         r"cua nha nuoc loai tru nhau", text):
        if m[1] == m[2]:
            return None
        return Claim(FUNCTIONS, False, m[1], "Hai chức năng có thể bổ trợ cho nhau trong cùng một vấn đề.")
    text = re.sub(r"^(?:(?:moi|tat ca cac) nha nuoc deu|(?:bat (?:ky|cu) )?nha nuoc nao cung) ", "nha nuoc ", text)
    return _predicate(text, raw)


def _predicate(text, raw):
    match = re.fullmatch(
        r"(?:(ban chat|chuc nang)(?: cua)? )?nha nuoc (.+)", text)
    if not match:
        return None
    topic, pred = match.groups()
    if not topic and (condition := re.fullmatch(
            r"(?:da )?(?:co|mang) tinh (giai cap|xa hoi) (?:thi|nen) "
            r"(khong (?:con |co |mang |con co |con mang )?|van (?:co the )?(?:co|mang) )"
            r"tinh (giai cap|xa hoi)", pred)):
        if condition[1] == condition[3]:
            return None
        return Claim(NATURE, condition[2].startswith("van "), condition[1],
                     f"Việc Nhà nước có {ASPECTS[condition[1]]} không loại trừ {ASPECTS[condition[3]]}. "
                     "Hai mặt này cùng tồn tại.")
    pred = re.sub(r"^luon (?:luon )?", "", pred)
    for doc, keys, noun, verb in [
        (NATURE, ("giai cap", "xa hoi"), r"(?:tinh|ban chat|mat)", r"(?:co|mang|the hien|bao gom|gom|la)"),
        (FUNCTIONS, ("doi noi", "doi ngoai"), "chuc nang", r"(?:co|thuc hien|bao gom|gom|la)"),
    ]:
        if topic and (topic == "ban chat") != (doc == NATURE):
            continue
        if doc == NATURE:
            pred = re.sub(r"^chi (co|mang) duy nhat (?=tinh )", r"chi \1 ", pred)
            pred = re.sub(r"^(?:co|gom|bao gom) (?:hai|2) (?:thuoc tinh|mat) la (?=tinh (?:giai cap|xa hoi) va )", "", pred)
        if not topic and "la" in pred.split():
            continue  # a subject is not identical to one of its attributes
        for first, other in (keys, keys[::-1]):
            a = rf"(?:{verb} )?(?:ca )?{noun} {first}"
            b = rf"(?:{verb} )?(?:{noun} )?{other}"
            one, two = ASPECTS[first], ASPECTS[other]
            for pattern, both in _PAIR:
                if re.fullmatch(pattern.format(a=a, b=b), pred):
                    if both:
                        why = (f"Nhận định ghi nhận đồng thời {one} và {two}. "
                               "Hai mặt này không loại trừ nhau." if doc == NATURE
                               else f"Nhận định bao quát cả {one} và {two}.")
                    else:
                        why = f"Nhận định loại trừ khả năng cùng có {one} và {two}, trong khi cả hai cùng tồn tại."
                    return Claim(doc, both, first, why)
            if topic and re.fullmatch(rf"{noun} {first} {noun} {other}", pred) and "," in raw:
                return Claim(doc, True, first, f"Nhận định đã nêu cả {one} và {two}.")
            if re.fullmatch(rf"chi (?:duy nhat )?{a}(?: ma thoi)?", pred):
                return Claim(doc, False, first, f"Từ “chỉ” làm nhận định sai vì đã loại bỏ {two}.")
            if re.fullmatch(rf"(?:hoan toan )?khong (?:he )?{a}", pred):
                return Claim(doc, False, first, f"Nhận định phủ nhận {one}, một mặt có thật của Nhà nước.")
            # "X là Y" can be an exhaustive definition. Do not recast it as mere inclusion.
            if pred.startswith("la "):
                continue
            if re.fullmatch(a, pred) or re.fullmatch(rf"co {noun} {first} khong", pred):
                return Claim(doc, True, first, f"Nhận định đúng khi xác định {one} mà không phủ nhận {two}.")
    return None
