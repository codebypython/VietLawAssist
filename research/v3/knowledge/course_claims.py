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
_REQUEST = r"(?:giai thich(?: vi sao| tai sao)?|vi sao|tai sao)(?: ngan gon)?"
_EXAMPLE = r"(?:cho|neu|lay) (?:mot )?vi du(?: minh hoa)?"
HEADER = re.compile(
    r"^(?:hay )?(?:(?:xac dinh|cho biet) )?(?:(?:(?:cac|nhung) )?(?:nhan dinh|menh de|khang dinh|cau)"
    r"(?: (?:duoi day|sau day|sau|nay))? )?(?:la )?(?:dung (?:hay |hoac |va )?sai|d s)"
    rf"(?: (?:va )?(?:hay )?{_REQUEST})?(?: (?:va )?{_EXAMPLE})?(?: |$)"
)
TAIL = re.compile(
    r" (?:(?:hay )?(?:cho biet )?(?:nhan dinh|menh de|khang dinh|cau) (?:tren|nay) )?"
    r"(?:la )?(?:dung (?:hay |hoac |va )?sai|d s|co dung khong|dung khong|dung hay khong)"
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
    text = re.sub(rf" (?:va )?{_EXAMPLE}$", "", text)
    text = TAIL.sub("", text)
    return re.sub(rf" (?:hay )?{_REQUEST}$", "", text)


@dataclass(frozen=True)
class Claim:
    doc_id: str
    verdict: bool
    first: str
    reason: str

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
                f"**Giải thích.** {self.reason}\n\n**Ví dụ.** {example}")


# Paired constructions distinguish “không chỉ ... mà còn” from negative predicates.
_PAIR = (
    (r"khong (?:chi|nhung) {a} ma (?:con )?{b}", True),
    (r"vua {a} vua {b}", True),
    (r"(?:khong the|khong) dong thoi {a} va {b}", False),
    (r"khong {a} (?:cung |va cung |va )khong {b}", False),
    (r"chi {a} (?:ma |va |chu |hoan toan |ma hoan toan )?khong {b}", False),
    (r"{a} (?:nhung |va |ma )?khong {b}", False),
    (r"(?:dong thoi )?{a} (?:va |lan |dong thoi ){b}", True),
)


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
                     + ("Cả hai mặt của bản chất Nhà nước cùng tồn tại." if claim.doc_id == NATURE
                        else "Nhà nước thực hiện cả chức năng đối nội và đối ngoại."))
    if text.startswith("co phai ") and text.endswith(" khong"):
        text = text[8:-6]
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
        (NATURE, ("giai cap", "xa hoi"), r"(?:tinh|ban chat)", r"(?:co|mang|the hien|bao gom|gom|la)"),
        (FUNCTIONS, ("doi noi", "doi ngoai"), "chuc nang", r"(?:co|thuc hien|bao gom|gom|la)"),
    ]:
        if topic and (topic == "ban chat") != (doc == NATURE):
            continue
        if doc == NATURE:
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
            if re.fullmatch(a, pred) or re.fullmatch(rf"co {noun} {first} khong", pred):
                return Claim(doc, True, first, f"Nhận định đúng khi xác định {one} mà không phủ nhận {two}.")
    return None
