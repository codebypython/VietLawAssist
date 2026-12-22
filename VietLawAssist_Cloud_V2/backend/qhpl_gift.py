"""Detect explicit contradictions in one simple gift of unregistered moveables."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
import re

from VietLawAssist_Cloud_V2.backend.source_provenance import applicability
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search, normalize_nfc
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc


# Keep the supported asset list explicit. For example, "xe" would include registered vehicles.
_QUANTITY = r"(?:(?:[1-9]\d{0,3}|một|hai|ba|bốn|năm|sáu|bảy|tám|chín|vài)\s+)?"
_ASSET = (
    _QUANTITY + r"(?:(?:cuốn|quyển)\s+(?:sách|truyện)(?:\s+thường)?|"
    r"(?:cây|chiếc|cái)\s+(?:bút|áo|ly|cốc|balo|ba lô)|"
    r"bộ\s+(?:bút|sách|truyện))"
)
_VIETNAMESE_UPPER = "A-ZÀÁẢÃẠĂẰẮẲẴẶÂẦẤẨẪẬĐÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢÙÚỦŨỤƯỪỨỬỮỰỲÝỶỸỴ"
_NAME_WORD = rf"[{_VIETNAMESE_UPPER}][^\W\d_]*"
_PERSON = rf"(?:(?i:anh|chị|ông|bà|bạn|em)\s+)?{_NAME_WORD}(?:\s+{_NAME_WORD}){{0,2}}"
_GIFT = re.compile(
    rf"(?P<giver>{_PERSON})\s+(?:(?i:đã)\s+)?(?i:tặng)(?:\s+(?i:cho))?\s+"
    rf"(?:(?P<direct>{_PERSON})\s+(?P<object_after>(?i:{_ASSET}))|"
    rf"(?P<object_first>(?i:{_ASSET}))\s+(?i:cho)\s+(?P<indirect>{_PERSON}))"
)
_HONORIFIC = re.compile(r"(?i)^(?:anh|chị|ông|bà|bạn|em)\s+")
_AGREEMENT_ABSENT = re.compile(
    r"(?:hai nguoi|hai ben|cac ben|ho) khong (?:co )?thoa thuan "
    r"(?:khac(?: ve thoi diem (?:co )?hieu luc)?|(?:ve )?thoi diem (?:co )?hieu luc khac)"
)
_SEGMENTS = re.compile(r"[\n;!?]+|(?<!\d)\.|\.(?!\d)")
_DRAFT_REFERENCE = re.compile(r"\[[A-Z0-9_:@.-]+\]")
_HYPOTHETICAL = re.compile(
    r"^(?:vi du|gia su|gia dinh|trong (?:vi du|tinh huong) khac|"
    r"(?:neu|truong hop) (?:co thoa thuan khac|cac ben (?:co )?thoa thuan|"
    r"(?:hai ben|ho) (?:co )?thoa thuan|dong san phai dang ky))\b"
)
_EXCEPTION = re.compile(
    r"\b(?:neu|tru|ngoai|voi) (?:truong hop |khi )?(?:(?:cac ben|hai ben|ho) )?"
    r"(?:co thoa thuan khac|thoa thuan thoi diem khac|(?:dong san|tai san) phai dang ky)\b"
)
_NON_ASSERTION = re.compile(
    r"\b(?:khong|chua) (?:the )?(?:ket luan|khang dinh|noi|coi|xac dinh|suy ra|co can cu|du co so)\b"
)
_ROLE_GIVER = r"(?:ben|nguoi) tang(?: cho)?"
_ROLE_RECEIVER = r"(?:ben|nguoi) (?:duoc tang(?: cho)?|nhan(?: qua)?)"
_EVENT = re.compile(
    r"(?:\b(?:viec|hanh vi) (?:[a-z]+ ){0,4}(?:tang|trao|giao|nhan) "
    r"(?:[a-z0-9]+ ){0,9}|\bday |\bdo )la (?:mot )?su bien phap ly\b"
)
_EVENT_NEGATION = re.compile(
    r"\b(?:khong(?: the (?:coi|goi|xem))?|chua the (?:coi|goi|xem)|"
    r"phan biet|vi du|thien tai|thien nhien|su kien tu nhien|chet)\b"
)
_EFFECT = re.compile(r"\b(?:hop dong|giao dich)(?: tang cho)? (?:chi )?co hieu luc\s+(?P<after>.+)")
_EFFECT_NEGATION = re.compile(r"\b(?:khong|chua|chang)(?: (?:the|duoc|the nao))?$")
_EARLY_EFFECT = re.compile(
    r"(?:ngay )?(?:luc |vao thoi diem |tu (?:thoi diem |luc )?|tai (?:thoi diem |luc )?|ke tu (?:thoi diem |luc )?|"
    r"ngay sau khi |khi |ngay khi |truoc (?:thoi diem |luc |khi ))"
    r"(?:(?:[a-z]+ ){0,4})?(?:ky(?: ket| hop dong| giay to)?|giao ket|de nghi tang|"
    r"de nghi giao ket|chap nhan de nghi|thoa thuan tang|"
    r"truoc khi nhan)\b"
)
_BEFORE_RECEIPT = re.compile(r"^truoc (?:khi|luc|thoi diem)\s+(?:[a-z]+ ){0,5}nhan\b")
_SIGNED_RECEIPT = re.compile(r"\bky (?:xac )?nhan\b")
_RECEIPT_EFFECT = re.compile(
    r"^(?:ngay )?(?:luc |vao thoi diem |tu (?:thoi diem |luc )?|tai (?:thoi diem |luc )?|ke tu (?:thoi diem |luc )?|"
    r"khi |ngay khi )(?:[a-z]+ ){0,5}nhan\b"
)
_REGISTRATION_RULE = re.compile(r"\b(?:khoan 2 dieu 458|tu (?:thoi diem |luc )?dang ky|tai san phai dang ky)\b")
_EFFECT_AUTHORITY = re.compile(r"\b(?:theo|can cu|ap dung) (?:(?:khoan \d+ )?dieu (?:117|457)|khoan 2 dieu 458)\b")
_RIGHT_AUTHORITY = re.compile(r"(?<!khoan 2 )\bdieu 458\b")


@dataclass(frozen=True)
class Gift:
    giver: str
    receiver: str
    asset: str
    received: bool
    default_timing: bool


def simple_gift(facts: str) -> Gift | None:
    """Recognize a single transfer. Leave registration, representation and conditions to other review."""
    facts = normalize_nfc(facts)
    sentences = [clause.strip() for clause in _SEGMENTS.split(facts) if clause.strip()]
    if not sentences or len(sentences) > 3:
        return None
    match = _GIFT.fullmatch(sentences[0])
    if match is None:
        return None
    giver, receiver = (
        _HONORIFIC.sub("", person)
        for person in (match["giver"], match["direct"] or match["indirect"])
    )
    asset = match["object_after"] or match["object_first"]
    names = (normalize_for_search(giver), normalize_for_search(receiver))
    reserved = {"va", "hoac", "cung", "cho", "neu", "hay", "nhom", "quy", "cong", "ty", "lop", "ho", "truong", "doi"}
    if names[0] == names[1] or any(reserved.intersection(name.split()) for name in names):
        return None
    received = False
    no_other_agreement = False
    description = normalize_for_search(asset).removesuffix(" thuong")
    noun = "ba lo" if description.endswith(" ba lo") else description.split()[-1]
    objects = rf"(?:{re.escape(noun)}|{re.escape(normalize_for_search(asset))}|tai san|qua)"
    for sentence in map(normalize_for_search, sentences[1:]):
        if not received and re.fullmatch(rf"{re.escape(names[1])} (?:da )?nhan(?: {objects})?", sentence):
            received = True
        elif _AGREEMENT_ABSENT.fullmatch(sentence) and not no_other_agreement:
            no_other_agreement = True
        else:
            return None
    return Gift(giver, receiver, asset, received, no_other_agreement)


def _wrong_role(clause: str, actor: str, role: str) -> bool:
    name = re.escape(actor)
    return bool(re.search(
        rf"\b{name} (?:la|chinh la|dong vai tro(?: la)?) {role}\b|^(?:\d+ )?{role} (?:la )?{name}\b",
        clause,
    ))


def gift_draft_issue(facts: str, draft: str) -> str | None:
    gift = simple_gift(facts)
    if gift is None:
        return None
    giver, receiver = map(normalize_for_search, (gift.giver, gift.receiver))
    for segment in _SEGMENTS.split(draft):
        clause = normalize_for_search(_DRAFT_REFERENCE.sub("", segment))
        if not clause or _HYPOTHETICAL.match(clause) or _NON_ASSERTION.search(clause):
            continue
        if not re.match(r"^(?:neu|khi|truong hop|khong the|chua the|khong phai)\b", clause):
            if _wrong_role(clause, receiver, _ROLE_GIVER) or _wrong_role(clause, giver, _ROLE_RECEIVER):
                return "Giữ đúng bên tặng cho và bên được tặng cho đã xác định từ đề."
        if _EVENT.search(clause) and not _EVENT_NEGATION.search(clause):
            if re.search(r"\b(?:tang|trao|giao|nhan)\b", clause):
                return "Phân loại việc chủ động tặng cho hoặc nhận tài sản là hành vi pháp lý có ý chí."
        effect = _EFFECT.search(clause)
        if effect is None or _EFFECT_NEGATION.search(clause[:effect.start()].rstrip()):
            continue
        timing = effect["after"]
        if not _EXCEPTION.search(clause) and re.match(
            r"^(?:ngay )?(?:tu |tai |ke tu |vao )?(?:thoi diem |luc |khi )?(?:hoan tat |duoc )?dang ky\b",
            timing,
        ):
            return "Phân biệt động sản thông thường với động sản mà luật quy định phải đăng ký quyền sở hữu."
        if gift.default_timing and not (_REGISTRATION_RULE.search(clause) or _EXCEPTION.search(clause)):
            premature = _EARLY_EFFECT.match(timing)
            if _BEFORE_RECEIPT.match(timing) or (
                premature and not (_SIGNED_RECEIPT.search(timing) or _RECEIPT_EFFECT.match(timing))
            ):
                return "Khi các bên không thỏa thuận khác, đối chiếu thời điểm bên được tặng cho nhận tài sản theo khoản 1 Điều 458 BLDS 2015."
        if _RECEIPT_EFFECT.match(timing) and _EFFECT_AUTHORITY.search(clause) and not _RIGHT_AUTHORITY.search(clause):
            # A marked list of separately stated rules may mention the general validity conditions.
            # Only attribute the rule to the wrong provision on a direct citation or linked assertion.
            before = clause[:effect.start()].strip()
            direct_citation = re.fullmatch(_EFFECT_AUTHORITY.pattern + r"(?: blds ?2015)?", before)
            if direct_citation or _EFFECT_AUTHORITY.search(timing):
                return (
                    "Đối chiếu mốc bên được tặng cho nhận tài sản với khoản 1 Điều 458 BLDS 2015. "
                    "Phân biệt mốc này với điều kiện chung của giao dịch và định nghĩa tặng cho."
                )
    return None


# Match both the source identity and the rule being applied. A different edition
# can still be used by the model, but cannot inherit this derivation unchecked.
GIFT_LAWS = frozenset({"BLDS2015_D117", "BLDS2015_D457", "BLDS2015_D458"})
_EVENT_LESSON = "TH_CH04_SEC04_LEGAL_EVENTS"
_SUPPORT = {
    "BLDS2015_D117": (
        "chu the co nang luc phap luat dan su nang luc hanh vi dan su phu hop voi giao dich",
        "hoan toan tu nguyen", "khong vi pham dieu cam cua luat khong trai dao duc xa hoi",
        "hinh thuc cua giao dich dan su la dieu kien co hieu luc cua giao dich dan su trong truong hop luat co quy dinh",
    ),
    "BLDS2015_D457": (
        "ben tang cho giao tai san cua minh va chuyen quyen so huu cho ben duoc tang cho "
        "ma khong yeu cau den bu ben duoc tang cho dong y nhan",
    ),
    "BLDS2015_D458": (
        "1 hop dong tang cho dong san co hieu luc ke tu thoi diem ben duoc tang cho nhan tai san "
        "tru truong hop co thoa thuan khac",
    ),
    _EVENT_LESSON: ("hanh vi phap ly la nhung su kien xay ra thong qua y chi", "su bien phap ly"),
}
_DIMENSION = (
    r"(?:su kien phap ly|chu the|khach the|noi dung|quyen(?: va nghia vu)?|nghia vu|"
    r"(?:cac thanh phan cua |cau truc |co cau )?quan he phap luat(?: dan su)?(?: phat sinh)?|"
    r"thoi diem (?:co )?hieu luc)"
)
_INQUIRY = re.compile(
    rf"(?:hay )?(?:neu|xac dinh|phan tich|chi ra|trinh bay|cho biet) {_DIMENSION}"
    rf"(?:(?: va)? {_DIMENSION}){{0,5}}(?: cua (?:giao dich|hop dong|quan he phap luat))?(?: tren| nay)?"
)
_REQUEST = re.compile(r"(?i)(?<=[.!?])\s+(?=(?:hãy )?(?:nêu|xác định|phân tích|chỉ ra|trình bày|cho biết)\b)")


def _supported(evidence: Sequence[RetrievedDoc], as_of: date) -> bool:
    for key, statements in _SUPPORT.items():
        found = [doc for doc in evidence if doc.doc_id == key]
        if len(found) != 1:
            return False
        doc = found[0]
        if key == _EVENT_LESSON:
            if doc.doc_type != "textbook":
                return False
        elif (
            doc.doc_type != "article" or doc.law_code != "BLDS2015"
            or f"BLDS2015_D{doc.article_number}" != key or doc.effective_date != "2017-01-01"
            or applicability(doc, as_of) != "active_in_snapshot"
        ):
            return False
        text = normalize_for_search(doc.content)
        if not all(part in text for part in statements):
            return False
    return True


def completed_gift(question: str) -> Gift | None:
    """A completed transfer with an ordinary request, no second case or other agreement."""
    parts = _REQUEST.split(normalize_nfc(question), maxsplit=1)
    if len(parts) != 2 or not _INQUIRY.fullmatch(normalize_for_search(parts[1])):
        return None
    gift = simple_gift(parts[0])
    return gift if gift and gift.received and gift.default_timing else None


def gift_fallback(question: str, evidence: Sequence[RetrievedDoc], as_of: date) -> str | None:
    """Derive an answer only after a rejected repair with all sources packed."""
    gift = completed_gift(question)
    if not gift or not _supported(evidence, as_of):
        return None
    giver, receiver, asset = gift.giver, gift.receiver, gift.asset
    return (
        f"**Sự kiện pháp lý.** {giver} tặng {receiver} {asset} và {receiver} đã nhận. "
        "Việc tặng và nhận đều thể hiện ý chí của các bên nên là hành vi pháp lý "
        f"[{_EVENT_LESSON}].\n\n"
        f"**Chủ thể.** {giver} là bên tặng cho, {receiver} là bên được tặng cho. "
        "Đề chưa cho biết tuổi hoặc năng lực cụ thể của từng người. Theo Điều 117 BLDS 2015, "
        "mỗi bên phải có năng lực pháp luật dân sự và năng lực hành vi dân sự phù hợp với giao dịch, "
        "đồng thời tham gia hoàn toàn tự nguyện. Mục đích và nội dung phải đáp ứng các điều kiện "
        "không vi phạm điều cấm của luật, không trái đạo đức xã hội. Hình thức là điều kiện có hiệu lực "
        "khi luật có quy định.\n\n"
        f"**Khách thể.** Lợi ích các bên hướng tới là việc chuyển quyền sở hữu đối với {asset} "
        f"từ {giver} sang {receiver}.\n\n"
        f"**Nội dung.** Theo Điều 457 BLDS 2015, {giver} có nghĩa vụ giao tài sản của mình và chuyển "
        f"quyền sở hữu cho {receiver}. {receiver} đồng ý nhận, có quyền nhận tài sản và không phải đền bù "
        f"cho {giver}.\n\n"
        "**Thời điểm có hiệu lực.** Tài sản được tặng là động sản không phải đăng ký quyền sở hữu. "
        "Hai bên không thỏa thuận khác. Nếu các điều kiện trên được đáp ứng, hợp đồng tặng cho có "
        f"hiệu lực khi {receiver} nhận {asset} theo khoản 1 Điều 458 BLDS 2015."
    )
