"""Evidence-gated analyses for selected Vietnamese VPPL exercises."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
import hashlib
import re
from datetime import date
from typing import Literal

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search, normalize_nfc, strip_vietnamese_diacritics
from VietLawAssist_Cloud_V2.rag.administrative import HELMET_SOURCES, ORDER_LAW, ORDER_SOURCES, event_date, order_at_event
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.legal_topics import third_party_negligence
from VietLawAssist_Cloud_V2.rag.query_parser import ParsedQuery, parse_legal_query

FaultKind = Literal["direct_intent", "indirect_intent", "intentional_omission", "overconfidence", "carelessness"]
Category = Literal["civil", "administrative", "criminal"]
Action = Literal["action", "omission"]


@dataclass(frozen=True)
class FaultAssessment:
    kind: FaultKind
    label: str
    awareness: str
    volition: str
    source_text: str
    motive: str | None = None


@dataclass(frozen=True)
class VPPLAssessment:
    answer: str | None
    guidance: str
    source_ids: tuple[str, ...]
    fault: FaultAssessment | None
    reason: str
    category: Category | None = None
    conduct: Action | None = None


def _plain(text: str) -> str:
    # The folded text has the same character offsets as its NFC counterpart.
    return strip_vietnamese_diacritics(text).lower()


_OMISSION = r"(?:quyet dinh|co tinh|chu dong|nhat quyet|lua chon) khong"
_KNOWN_DUTY = r"(?:biet(?: ro)?(?: ve)? (?:nghia vu|trach nhiem|da den han|den han)|nhan thong bao nghia vu)"
_UNCERTAIN = re.compile(
    r"\b(?:chua ro|chua xac dinh|khong ro|khong biet lieu|chua biet|nghi ngo|co the la)\b"
)
_CONDITIONAL = re.compile(r"(?:^|[.!?;])\s*(?:neu|gia su|gia dinh rang)\b")
_UNSEEN = r"\bkhong (?:he )?(?:thay truoc|nghi|luong truoc|nhan ra|biet)\b"
_FORESEEN = r"\b(?<!khong )(?<!chua )(?:thay truoc|luong truoc)\b"
_DUTY_TO_FORESEE = r"\b(?<!khong )phai (?:biet|thay truoc|luong truoc)\b"
_CAN_FORESEE = r"\b(?<!khong )co the (?:biet|thay truoc|luong truoc)\b"
_KNOWS_DANGER = r"\b(?:nhan thuc|biet)(?: ro)? [^.!?;]{0,48}(?:nguy hiem|gay hai)\b"
_MOTIVE = re.compile(r"\bde (?P<goal>[^,.!?;\n]{4,90})")
_INCONSISTENT_ACTORS = re.compile(
    r"\b(?:hai nguoi|nguoi thu hai|nguoi con lai|moi nguoi|tung nguoi|tung chu the|doi voi ca hai)\b"
)


def _make_fault(kind: FaultKind, source_text: str) -> FaultAssessment:
    labels: dict[FaultKind, tuple[str, str, str]] = {
        "direct_intent": (
            "cố ý trực tiếp",
            "Nhận thức được tính nguy hiểm và thấy trước hậu quả.",
            "Mong muốn hậu quả xảy ra.",
        ),
        "indirect_intent": (
            "cố ý gián tiếp",
            "Nhận thức được tính nguy hiểm và thấy trước hậu quả có thể xảy ra.",
            "Không mong muốn hậu quả nhưng có ý thức để mặc hậu quả xảy ra.",
        ),
        "intentional_omission": (
            "cố ý đối với việc bỏ nghĩa vụ",
            "Biết mình có nghĩa vụ và có khả năng thực hiện.",
            "Chủ động lựa chọn không thực hiện nghĩa vụ.",
        ),
        "overconfidence": (
            "vô ý vì quá tự tin",
            "Thấy trước hậu quả có thể xảy ra.",
            "Tin hậu quả sẽ không xảy ra hoặc mình có thể ngăn ngừa được.",
        ),
        "carelessness": (
            "vô ý do cẩu thả",
            "Thực tế không thấy trước hậu quả dù trong hoàn cảnh đó phải và có thể thấy trước.",
            "Thiếu sự thận trọng cần thiết. Dữ kiện ấy không đủ để gán ý chí mong muốn hay để mặc hậu quả.",
        ),
    }
    return FaultAssessment(kind, *labels[kind], source_text)


def _fault_kinds(statement: str) -> set[FaultKind]:
    kinds: set[FaultKind] = set()
    unseen = re.search(_UNSEEN, statement)
    # Foreseeability in the duty or capability clause does not describe actual foresight.
    actual = re.split(r"\b(?:mac du|tuy nhien|nhung trong|du trong)\b", statement, maxsplit=1)[0]
    foreseen = re.search(_FORESEEN, actual)
    if unseen and re.search(_DUTY_TO_FORESEE, statement) and re.search(_CAN_FORESEE, statement):
        if not re.search(r"\b(?:khong phai|khong the|khong co kha nang) (?:biet|thay truoc|luong truoc)\b", statement):
            kinds.add("carelessness")
    if foreseen and not unseen:
        lets_happen = re.search(r"\b(?<!khong )(?<!chua )de mac\b", statement)
        wants = re.search(r"\b(?<!khong )(?<!chua )mong muon\b", statement)
        believes = re.search(
            r"\b(?<!khong )(?<!chua )(?:tin|cho)(?: rang)? "
            r"(?:(?:hau qua )?(?:se )?khong xay ra|"
            r"(?:(?:minh|ban than) )?(?:co the )?(?:ngan ngua|ngan chan|kiem soat) duoc)\b",
            statement,
        )
        if re.search(_KNOWS_DANGER, statement):
            if lets_happen and re.search(r"\bkhong mong muon\b", statement):
                kinds.add("indirect_intent")
            if wants:
                kinds.add("direct_intent")
        if believes:
            kinds.add("overconfidence")
    if re.search(_KNOWN_DUTY, statement) and re.search(rf"\b{_OMISSION}\b", statement):
        if re.search(r"\b(?:co kha nang|co the|du kha nang|du dieu kien)\b", statement) and not re.search(
            r"\b(?:khong|chua) (?:co kha nang|co the|du kha nang|du dieu kien)\b", statement
        ):
            kinds.add("intentional_omission")
    return kinds


def classify_fault(question: str) -> FaultAssessment | None:
    """Classify stated facts where the necessary recognition and volition cues co-occur."""
    text = normalize_nfc(question)
    plain = _plain(text)
    if _INCONSISTENT_ACTORS.search(plain):
        return None
    matches: dict[FaultKind, str] = {}
    for raw in re.split(r"[.!?;\n]", text):
        statement = _plain(raw.strip())
        if not statement or _UNCERTAIN.search(statement) or _CONDITIONAL.search(statement):
            continue
        for kind in _fault_kinds(statement):
            matches[kind] = raw.strip()
    if len(matches) != 1:
        return None
    kind, source = next(iter(matches.items()))
    return _make_fault(kind, source)



_FORESEEABILITY_WITH_OMISSION = re.compile(
    r"\b(?:co the|co kha nang) (?:nhan biet|nhan ra|thay truoc|luong truoc|du lieu)"
    r" (?:duoc )?(?:hau qua|rui ro|nguy co)\b.{0,85}\b(?:nhung|song) (?:lai )?quen\b"
)
_ACTUAL_FORESIGHT_FACT = re.compile(
    r"\b(?:nhan biet|nhan ra|thay truoc|luong truoc|du lieu|biet)"
    r" (?:duoc |rang )?[^.!?;]{0,44}\b"
    r"(?:hau qua|nguy co|rui ro|co the (?:bi |gay |se )?(?:nga|roi|vo|hong|bi thuong|gay hai))\b"
)
_FAULT_DOUBT = re.compile(
    r"\b(?:neu|gia su|gia dinh|lieu|hay khong|co the la|chua (?:du|xac dinh|the)|"
    r"khong (?:the|du|chac|co du|co can cu)|theo loi khai|"
    r"vi du|noi rang|cho rang|khong phai|la sai|la chua chinh xac)\b"
)
_SUGGESTED_ACTUAL_FAULT = re.compile(
    r"^(?:(?:phan loai )?loi |ket luan |(?:day|do) la )?"
    r"(?:co y (?:truc|gian) tiep|vo y (?:(?:vi|do) )?qua tu tin)\b"
    r"|\b(?:(?:mac|co) loi|loi (?:nay )?la|thuoc (?:dang|loai)|day la)"
    r" (?:loi )?(?:co y (?:truc|gian) tiep|vo y (?:(?:vi|do) )?qua tu tin)\b"
)


def _foresight_in_facts(clause: str) -> bool:
    for match in _ACTUAL_FORESIGHT_FACT.finditer(clause):
        if not re.search(
            r"\b(?:khong|chua|can|phai|nen|co the|co kha nang)(?: (?:he|bao gio))?\s*$", clause[:match.start()]
        ):
            return True
    return False


def vppl_inferred_foresight_issue(question: str, answer: str) -> str | None:
    """Guard the upgrade from an express ability to foresee and a lapse to actual foresight."""
    facts = normalize_for_search(question)
    if _INCONSISTENT_ACTORS.search(facts):
        return None
    clauses = [normalize_for_search(part) for part in re.split(r"[.!?;\n]", question)]
    if not any(
        _FORESEEABILITY_WITH_OMISSION.search(clause) and not _CONDITIONAL.search(clause)
        and not _UNCERTAIN.search(clause)
        for clause in clauses
    ) or any(map(_foresight_in_facts, clauses)):
        return None
    for raw in re.split(r"(?<=[.!?])\s+|[\n;]+", answer):
        if re.search(r"""[?“”"'\x60]|^\s*>""", raw):
            continue
        claim = normalize_for_search(raw)
        if _FAULT_DOUBT.search(claim) or re.search(r"\b(?:khong|chua) (?:mac|co) loi\b", claim):
            continue
        if _SUGGESTED_ACTUAL_FAULT.search(claim) or _foresight_in_facts(claim):
            return (
                "Đề chỉ xác lập khả năng thấy trước nguy cơ và việc quên thao tác. "
                "Hãy phân biệt có thể thấy trước với đã thấy trước, cùng việc chấp nhận, "
                "mong muốn hoặc tin mình ngăn được hậu quả. Nếu dữ kiện còn thiếu thì nêu "
                "điều kiện phân loại lỗi thay vì khẳng định trạng thái tâm lý."
            )
    return None


_ADULT = re.compile(r"\b(?:(?:da )?thanh nien|(?:[2-9]\d|1[89]) tuoi|tu du 18 tuoi|nguoi truong thanh)\b")
_MINOR = re.compile(r"\b(?:chua thanh nien|chua du 18 tuoi|(?:[1-9]|1[0-7]) tuoi)\b")
_CAPACITY = re.compile(r"\b(?:day )?du nang luc\b")
_NO_CAPACITY = re.compile(r"\b(?:khong|chua) (?:co )?(?:day )?du nang luc\b")
_PAST_DEADLINE = re.compile(
    r"\b(?:han|thoi han)(?: [a-z]+){0,4} (?:da |vua )?(?:het|qua)\b"
    r"|\b(?:het|qua) (?:han|thoi han)\b"
    r"|\b(?:cho|hoi cho|phien cho|su kien|trien lam) da mo\b"
)
_DEADLINE_UNCONFIRMED = re.compile(
    r"\b(?:chua den han|chua het han|(?:han|thoi han)(?: [a-z]+){0,3} (?:van con|chua het)|chua den ngay)\b"
)
_OTHER_ACTOR = re.compile(
    r"\b(?:khach tham du|khach den|nguoi tham quan|nguoi quan sat|ben mua [^.!?;]*biet ro nghia vu)\b"
)
_PAST_CAPACITY = re.compile(r"\b(?:mat nang luc|han che nang luc|kho khan trong nhan thuc)\b")
_EXCEPTION = re.compile(
    r"\b(?:khong co|khong do|khong xay ra) (?:su kien )?bat kha khang"
    r" (?:hay|hoac|va) (?:hoan toan do )?loi cua (?:chu (?:do|tai san|vat)|nguoi bi thiet hai|ben bi thiet hai)\b"
)
_CIVIL_SALE = re.compile(
    r"\b(?:hop dong (?:mua ban )?dan su hop phap|hop dong mua ban (?:hop phap|co hieu luc))\b"
)
_SELLER = re.compile(r"\b(?:ben ban|nguoi ban)\b")
_WARRANTY_DEADLINE_PASSED = re.compile(
    r"\b(?:han|thoi han) sua(?: chua)? (?:da |vua )?(?:het|qua)\b"
    r"|\b(?:da )?(?:het|qua) (?:han|thoi han) sua(?: chua)?\b"
)
_SALE_BREACH = re.compile(rf"\b{_OMISSION} sua(?: chua)?\b")
_WARRANTY_TRIGGER = re.compile(r"\b(?:thuoc (?:pham vi|dien|trach nhiem) bao hanh|da xac nhan [^.!?;]{0,40}bao hanh)\b")
_WARRANTY_BAR = re.compile(
    r"\b(?:ngoai (?:pham vi|dien) bao hanh|chua (?:yeu cau|thong bao)|"
    r"hop dong (?:vo hieu|chua co hieu luc)|tiep tuc gia han|duoc mien (?:sua|bao hanh))\b"
)
_HYPOTHETICAL = re.compile(r"\b(?:quy pham (?:gia dinh|da cho)|(?:bai|de|tinh huong) gia dinh)\b")
_SUBMISSION = r"(?:gui|nop|chuyen|bao cao|khai bao|thong bao|dang ky|niem yet|ban giao)"
_HYP_DUTY = re.compile(
    rf"\b(?:buoc|yeu cau) (?P<role>nguoi [^.!?;]{{2,48}}?) "
    rf"(?P<verb>{_SUBMISSION}) (?P<object>[^.!?;]{{3,90}}?) "
    rf"(?P<deadline>truoc (?:ngay|khi|moc) [^.!?;,]{{2,58}}?)(?=,|\.| va (?:quy dinh|xu phat)|$)"
)
_HYP_SANCTION = re.compile(
    r"\b(?:quy dinh [^.!?;]{0,75}(?:xu phat hanh chinh|bi xu phat hanh chinh)|"
    rf"xu phat hanh chinh [^.!?;]{{0,75}}(?:ca nhan|nguoi))[^.!?;]{{0,65}}"
    rf"\bco y khong (?P<verb>{_SUBMISSION})\b"
    r"(?P<object>[^.!?;,]{0,68}?)\s+(?:dung han|truoc (?:ngay|khi|moc))\b"
)
_HYP_OMISSION = re.compile(rf"\b{_OMISSION} (?P<verb>{_SUBMISSION})\b(?P<object>[^,.!?;]{{0,100}})")
_OMITTED_TASK = re.compile(
    r"\bkhong (?!(?:nghi|biet|thay|luong|nhan|co|phai|the|du|muon)\b)"
    r"(?P<task>[^,.!?;]{2,70}?)(?=\s+(?:du|mac du|khi|vi|de|va co the)\b|[,.;!?]|$)"
)
_DAMAGE_EVENT = re.compile(
    r"\b(?P<cause>[^,.!?;\n]{1,90}?(?:truc tiep )?lam (?:hu|hong|vo|nut|mop|me|rach|be)"
    r"(?: [^,.!?;\n]{2,100}))"
)
_UNRELATED_CATEGORIES = re.compile(r"\b(?:toi danh|pham toi|trach nhiem hinh su|xu phat hanh chinh|ky luat)\b")


def _assured_adult(plain: str) -> bool:
    return bool(
        _ADULT.search(plain)
        and _CAPACITY.search(plain)
        and not (_MINOR.search(plain) or _NO_CAPACITY.search(plain) or _PAST_CAPACITY.search(plain))
    )


def _official_articles(evidence: Sequence[RetrievedDoc], numbers: tuple[int, ...]) -> tuple[str, ...]:
    present = {
        doc.article_number: doc.doc_id for doc in evidence
        if doc.doc_type == "article"
        and doc.law_code == "BLDS2015"
        and doc.source_doc == "91/2015/QH13"
        and doc.effective_date == "2017-01-01"
        and doc.verification_status == "verified_official"
        and doc.is_active
        and doc.content.strip()
    }
    return tuple(present[number] for number in numbers) if all(n in present for n in numbers) else ()


_DATED_EVENT = re.compile(
    r"\b(?:ngay \d{1,2}/\d{1,2}/|(?:vao |tu |trong |thang \d{1,2} )?nam )"
    r"((?:19|20)\d{2})\b"
)


def _explicit_event_before(parsed: ParsedQuery, first_year: int) -> bool:
    text = _plain(parsed.normalized_nfc)
    # An enactment or amendment year names the source and does not date the event.
    text = re.sub(
        r"\b(?:(?:blds|blhs|bo luat dan su|bo luat hinh su)(?: nam)?|"
        r"(?:da )?sua doi(?: bo sung)? nam) \d{4}\b",
        "",
        text,
    )
    return any(int(match[1]) < first_year for match in _DATED_EVENT.finditer(text))


def _civil_scope(parsed: ParsedQuery) -> bool:
    return not (
        parsed.historical_laws
        or parsed.out_of_corpus_law_mentioned
        or _explicit_event_before(parsed, 2017)
        or set(parsed.mentioned_laws) - {"BLDS2015"}
    )


def _motivation(fault: FaultAssessment) -> str:
    if fault.motive:
        return f"Động cơ được nêu trong đề là {fault.motive}."
    if fault.kind == "intentional_omission" and (match := _MOTIVE.search(_plain(fault.source_text))):
        goal = fault.source_text[match.start("goal"):match.end("goal")].strip()
        return f"Động cơ được nêu trong đề là {goal}."
    return "Đề chưa nêu động cơ riêng."


def _answer(
    *,
    category: Category,
    conduct: Action,
    act: str,
    rule: str,
    objective: str,
    fault: FaultAssessment,
    actor: str,
    interest: str,
    consequence: str,
) -> str:
    action = "không hành động" if conduct == "omission" else "hành động"
    label = {"civil": "dân sự", "administrative": "hành chính", "criminal": "hình sự"}[category]
    return (
        "**Phần 1. Xác định vi phạm pháp luật**\n"
        f"- **Hành vi** {act} Đây là dạng {action}.\n"
        f"- **Tính trái pháp luật** {rule}\n"
        f"- **Lỗi** Chủ thể có lỗi {fault.label}.\n"
        f"- **Năng lực trách nhiệm pháp lý** {actor}\n\n"
        "**Phần 2. Phân tích cấu thành**\n"
        f"- **Khách quan** {objective}\n"
        f"- **Chủ quan** Lý trí — {fault.awareness} Ý chí — {fault.volition} {_motivation(fault)}\n"
        f"- **Chủ thể** {actor}\n"
        f"- **Khách thể** {interest}\n\n"
        "**Phần 3. Xác định loại vi phạm**\n"
        f"Đây là vi phạm {label}. {consequence}"
    )


def _warranty(plain: str, fault: FaultAssessment | None, evidence: Sequence[RetrievedDoc]) -> VPPLAssessment | None:
    if "bao hanh" not in plain or not _SELLER.search(plain):
        return None
    guidance = (
        "Đối chiếu hiệu lực thỏa thuận bảo hành, khuyết tật thuộc diện bảo hành, yêu cầu hoặc nghĩa vụ "
        "sửa đã phát sinh, thời hạn sửa chữa và khả năng thực hiện của bên bán. "
        "Việc đã biết và chủ động bỏ nghĩa vụ là dữ kiện về lỗi. "
        "Chỉ xác định biện pháp dân sự trong phạm vi có căn cứ và điều kiện."
    )
    sources = _official_articles(evidence, (351, 446, 447, 448))
    seller_facts = _plain(fault.source_text) if fault else ""
    facts_proved = (
        _CIVIL_SALE.search(plain) and _WARRANTY_TRIGGER.search(plain) and _SALE_BREACH.search(seller_facts)
        and _SELLER.search(seller_facts) and _assured_adult(seller_facts) and _WARRANTY_DEADLINE_PASSED.search(plain)
        and not (_WARRANTY_BAR.search(plain) or _DEADLINE_UNCONFIRMED.search(plain)
                 or _OTHER_ACTOR.search(plain) or _UNRELATED_CATEGORIES.search(plain))
        and re.search(r"\b(?:loi|khuyet tat) [^.!?;]{0,70}duoc xac nhan\b", plain)
        and re.search(r"\b(?:thoi han bao hanh|tuan thu|thang thu)\b", plain)
    )
    if not (sources and fault and fault.kind == "intentional_omission" and facts_proved):
        return VPPLAssessment(None, guidance, sources, fault, "warranty_conditions_unproved")
    return VPPLAssessment(
        _answer(
            category="civil", conduct="omission",
            act="Bên bán đã không sửa vật thuộc diện bảo hành khi hết hạn sửa.",
            rule="Điều 351 và các điều từ Điều 446 đến Điều 448 BLDS 2015 điều chỉnh nghĩa vụ bảo hành đã thỏa thuận và trách nhiệm khi không thực hiện.",
            objective="Khuyết tật thuộc phạm vi bảo hành được xác nhận. Thời hạn sửa đã hết mà bên bán vẫn bỏ việc sửa, làm bên mua không được thực hiện quyền bảo hành.",
            fault=fault,
            actor="Bên bán là người thành niên có đầy đủ năng lực theo dữ kiện.",
            interest="Quan hệ hợp đồng mua bán và lợi ích được bảo hành của bên mua.",
            consequence="Bên mua có thể yêu cầu biện pháp theo Điều 447 và khoản 3 Điều 448 phù hợp điều kiện của vụ việc. Đề chưa cho căn cứ định lượng thiệt hại.",
        ),
        guidance, sources, fault, "contractual_warranty", "civil", "omission",
    )


def single_tort_task(query: str) -> bool:
    """Only cover a single adult's own omission and the resulting property damage."""
    plain = _plain(normalize_nfc(query))
    if re.search(
        r"\b(?:nguoi su dung lao dong|ben su dung lao dong|nhan vien|cong ty|thue|giao viec|"
        r"phap nhan|lien doi|dong pham|ben thu ba|nguoi thu ba|nguoi khac cung|"
        r"muc boi thuong|tinh so tien|tinh tien|bao nhieu|chia deu|trieu dong|"
        r"thuong tich|chet nguoi|hinh su|hanh chinh|ky luat|thoi hieu|khoi kien|"
        r"(?:khong|chua|chang) (?:he )?(?:co |du |co du )?(?:nghia vu|dieu kien|kha nang)|"
        r"khong phai do|khong truc tiep|khong lien quan|chua xac dinh|nguon nguy hiem)\b",
        plain,
    ):
        return False
    # A different named actor or a second age may refer to a different duty.
    names = re.findall(r"\b(?i:anh|chị|ông|bà)\s+([A-ZĐÀ-Ỹ][^\W\d_]*)\b", normalize_nfc(query))
    if len(set(names)) > 1 or len(_ADULT.findall(plain)) != 1:
        return False
    return bool(
        len(_OMITTED_TASK.findall(plain)) == 1 and len(_DAMAGE_EVENT.findall(plain)) == 1
        and re.search(r"\b(?:nghia vu|yeu cau|phai lam)\b", plain)
        and re.search(r"\b(?:du|co) dieu kien\b", plain)
        and re.search(r"\btruc tiep\b", plain)
        and re.search(r"\bcau thanh (?:cua )?(?:hanh vi )?vi pham\b", plain)
    )


_TORT_CAPACITY = re.compile(r"^[)\s,]*(?:va )?(?:co )?(?:day )?du nang luc\b")
_TORT_ACTOR_TITLES = {"anh", "chi", "ong", "ba", "co", "chu"}
_TORT_SELF_REPORT = re.compile(r"\s+(?:khai|trinh bay|cho biet)(?: rang)?$")


def _tort_actor_before(text: str, offset: int) -> str:
    prefix = text[:offset].rstrip(" ,(\t")
    clause = re.split(r"[,.!?;\n]", prefix)[-1].strip()
    return re.sub(r"(?:\s+(?:da|van|lai|so suat|vo y))+$", "", clause, flags=re.I)


def _tort_fault_for_actor(
    text: str, plain: str, omission: re.Match[str], fault: FaultAssessment,
) -> FaultAssessment | None:
    adult = _ADULT.search(plain)
    if adult is None or not _TORT_CAPACITY.match(plain[adult.end():]):
        return None
    actor = _tort_actor_before(text, adult.start())
    if not actor:
        return None
    aliases = {_plain(actor)}
    title, *name = actor.split()
    if _plain(title) in _TORT_ACTOR_TITLES and name and all(part[0].isupper() for part in name):
        aliases.add(_plain(title))

    # An omission may share the subject of an immediately preceding age and capacity phrase.
    between = plain[adult.end():omission.start()].rstrip(" ,\t")
    if not (_TORT_CAPACITY.fullmatch(between) or _tort_actor_before(plain, omission.start()) in aliases):
        return None

    fault_text = _plain(fault.source_text)
    unseen = re.search(_UNSEEN, fault_text)
    if unseen is None:
        return None
    fault_subject = _tort_actor_before(fault_text, unseen.start())
    attributed_subject = _TORT_SELF_REPORT.sub("", fault_subject)
    if attributed_subject not in aliases:
        return None
    if fault_subject != attributed_subject:
        return replace(
            fault,
            awareness=(
                "Theo lời trình bày của chủ thể trong đề, người này không thấy trước hậu quả. "
                "Hoàn cảnh được nêu cho thấy chủ thể phải và có thể thấy trước."
            ),
        )
    return fault


def _tort(text: str, parsed: ParsedQuery, fault: FaultAssessment | None, evidence: Sequence[RetrievedDoc]) -> VPPLAssessment | None:
    if not third_party_negligence(parsed):
        return None
    plain = _plain(text)
    damage = _DAMAGE_EVENT.search(plain)
    omission = _OMITTED_TASK.search(plain)
    guidance = (
        "Kiểm tra tài sản thuộc người khác, hành vi gây thiệt hại thực tế, "
        "quan hệ nhân quả, các trường hợp loại trừ và năng lực bồi thường. "
        "Hậu quả không quyết định thay cho phân tích lỗi."
    )
    sources = _official_articles(evidence, (584, 585, 586))
    bound_fault = (
        _tort_fault_for_actor(text, plain, omission, fault)
        if fault and fault.kind == "carelessness" and omission else None
    )
    if not (sources and bound_fault and damage and _assured_adult(plain) and _EXCEPTION.search(plain)):
        return VPPLAssessment(None, guidance, sources, bound_fault, "tort_conditions_unproved")
    omission_text = text[omission.start():omission.end()].strip()
    conduct = f"Chủ thể {omission_text} khi thực hiện công việc, bỏ biện pháp thận trọng cần thiết."
    if single_tort_task(text):
        conduct += " Theo đề, người này có nghĩa vụ và có điều kiện thực tế để thực hiện biện pháp đó."
    damage_text = text[damage.start("cause"):damage.end("cause")].strip()
    return VPPLAssessment(
        _answer(
            category="civil", conduct="omission",
            act=conduct,
            rule="Khoản 1 Điều 584 BLDS 2015 đặt căn cứ bồi thường khi xâm phạm tài sản người khác và gây thiệt hại.",
            objective=f"Đề mô tả hậu quả trực tiếp. {damage_text[:1].upper() + damage_text[1:]}. Thiệt hại tài sản thực tế gắn với việc bỏ biện pháp thận trọng.",
            fault=bound_fault,
            actor="Người trực tiếp thực hiện là người thành niên, đủ năng lực và tự chịu trách nhiệm bồi thường theo khoản 1 Điều 586 BLDS 2015.",
            interest="Quan hệ xã hội bảo vệ quyền sở hữu và lợi ích hợp pháp đối với tài sản của người khác.",
            consequence="Phát sinh trách nhiệm bồi thường ngoài hợp đồng. Xác định mức bồi thường theo thiệt hại thực tế và Điều 585 BLDS 2015; đề không cho cơ sở để ấn định một số tiền.",
        ),
        guidance, sources, bound_fault, "civil_property_damage", "civil", "omission",
    )


def _same_submission(left: str, right: str) -> bool:
    return left == right or {left, right} <= {"nop", "gui", "chuyen"}


def _same_stipulated_object(duty: str, candidate: str) -> bool:
    # An omitted repeated noun may refer to the sole duty just given in the question.
    object_facts = re.split(
        r"(?:^|\s+)(?:de|vi|cho nen|boi vi)\b", candidate.strip(), maxsplit=1
    )[0]
    return not object_facts or object_facts == duty or duty.startswith(object_facts + " ")


_SKIPPED = re.compile(
    r"\b(?:co tinh|chu y|chu dong|co y) bo (?:qua )?(?P<task>[^,.!?;]{2,55}?)"
    r"(?= de | vi |[.!?;,]|$)"
)
_DOUBTFUL_OMISSION = re.compile(
    r"\b(?:(?:khong|chua) (?:co y|co tinh|chu y|chu dong|biet|lam duoc|cam ket|du kha nang|du dieu kien)"
    r"|khong the|khong co kha nang|bat kha khang|duoc mien|gia han|da thuc hien dung|bi ep buoc"
    r"|khong phai nguoi|khong thuoc doi tuong|chua co hieu luc)\b"
)


def _deliberate_skip(text: str) -> FaultAssessment | None:
    plain = _plain(text)
    if (
        not _assured_adult(plain) or _INCONSISTENT_ACTORS.search(plain) or _UNCERTAIN.search(plain)
        or _DOUBTFUL_OMISSION.search(plain) or _CONDITIONAL.search(plain)
        or _DEADLINE_UNCONFIRMED.search(plain) or _OTHER_ACTOR.search(plain)
    ):
        return None
    for sentence in re.split(r"[.!?;\n]", text):
        line = _plain(sentence)
        if re.search(_KNOWN_DUTY, line) and re.search(r"\b(?:lam duoc|du kha nang thuc hien|co the thuc hien)\b", line):
            if _SKIPPED.search(line) or re.search(r"\b(?:co tinh|chu y|chu dong|co y) bo qua(?: de | vi |$)", line):
                return _make_fault("intentional_omission", sentence.strip())
    return None


def _contract_omission(text: str, evidence: Sequence[RetrievedDoc]) -> VPPLAssessment | None:
    """Separate a missed contractual act from the subsequent question of damages."""
    plain = _plain(text)
    if (
        not re.search(r"\bchi (?:xet|phan tich) vi pham hop dong\b", plain)
        or not re.search(r"\b(?:khong|chua) (?:co |gay (?:ra )?)?thiet hai\b", plain)
        or re.search(r"\b(?:lao dong|vo hieu|chua co hieu luc|khong co hieu luc|hoan toan do loi|bao hanh)\b", plain)
        or _UNRELATED_CATEGORIES.search(plain) or plain.count("cam ket") != 1
    ):
        return None
    duty = re.search(
        r"\bcam ket phai (?!khong\b)(?P<action>[^,.!?;]{3,65}?) (?P<time>truoc khi [^,.!?;]{3,65}|"
        r"(?:truoc|luc) \d{1,2} gio(?: \d{1,2} phut)?)\b", plain,
    )
    fault = _deliberate_skip(text)
    if not (duty and fault and re.search(r"\b(?:co tinh|chu y|chu dong|co y) bo qua(?: de | vi |$)",
                                         _plain(fault.source_text))):
        return None
    refs = _official_articles(evidence, (351,))
    if not refs or not any(
        d.doc_id in refs and "khong thuc hien nghia vu dung thoi han" in normalize_for_search(d.content)
        for d in evidence
    ):
        return None
    act = text[duty.start("action"):duty.end("time")]
    age = _ADULT.search(plain)
    actor = f"Người nhận việc ({text[age.start():age.end()]}) có đủ năng lực trách nhiệm pháp lý theo đề."
    rule = ("Theo khoản 1 Điều 351 BLDS 2015, không thực hiện đúng hạn hoặc không đúng nội dung "
            "nghĩa vụ đã cam kết là vi phạm nghĩa vụ dân sự.")
    answer = _answer(
        category="civil", conduct="omission", act=f"Người nhận việc cố ý bỏ qua việc {act}.",
        rule=rule, fault=fault, actor=actor,
        objective=f"Đối chiếu cam kết phải {act} với việc bỏ qua công việc khi phải thực hiện. "
                  "Vi phạm nghĩa vụ đã xảy ra dù chưa có thiệt hại. Không có hậu quả thiệt hại để xét quan hệ nhân quả.",
        interest=f"Quyền và lợi ích hợp pháp của bên thuê trong việc bên nhận thực hiện đúng cam kết {act}.",
        consequence="Chỉ xét trách nhiệm trong hợp đồng theo yêu cầu. Chưa có thiệt hại thực tế để yêu cầu bồi thường.",
    )
    return VPPLAssessment(answer, rule, refs, fault, "contract_omission", "civil", "omission")


def _stipulated_deadline(text: str) -> VPPLAssessment | None:
    """Match an expressly stipulated formal violation even when the duty has no separate object."""
    plain = _plain(text)
    norm = re.search(
        rf"\b(?:bat )?buoc (?P<role>nguoi [^.!?,;]{{2,45}}?) (?P<task>{_SUBMISSION}) "
        r"(?P<due>truoc ngay \d{1,2}(?:/\d{1,2})?) va coi (?:viec )?co y khong (?P=task) "
        r"dung han la vi pham hanh chinh,? khong can thiet hai\b", plain,
    )
    if not norm or "khong co hieu luc" in plain:
        return None
    fault = _deliberate_skip(text)
    late = re.search(
        rf"\b(?:het|qua) han van (?:khong|chua) (?P<task>{_SUBMISSION})\b", plain[norm.end():],
    )
    if not fault or not late or not (
        _same_submission(norm["task"], late["task"])
        or (norm["task"] == "bao cao" and late["task"] in {"gui", "nop"})
    ):
        return None
    omission = _SKIPPED.search(_plain(fault.source_text))
    if not omission or omission["task"] != norm["task"] or "thoi han" not in _plain(fault.source_text):
        return None
    subject = re.search(
        r"(?:^|[.!?])\s*([A-ZÀ-ỸĐ][^\W\d_]*(?:\s+[A-ZÀ-ỸĐ][^\W\d_]*){0,3},?\s+"
        r"(?:1[89]|[2-9]\d)\s+tuổi),?\s+(?:có )?đủ năng lực", text[norm.end():],
    )
    if not subject:
        return None
    role = text[norm.start("role"):norm.end("role")]
    duty = text[norm.start("task"):norm.end("due")]
    rule = f"Quy phạm hành chính giả định trong đề buộc {role} {duty} và coi việc cố ý bỏ nghĩa vụ đúng hạn là vi phạm."
    fault = FaultAssessment(fault.kind, fault.label, "Biết nghĩa vụ và thời hạn, có khả năng thực hiện.",
                            fault.volition, fault.source_text)
    answer = _answer(
        category="administrative", conduct="omission", act=f"{subject[1]} đã bỏ nghĩa vụ {duty}.",
        rule=rule, fault=fault, actor=f"{subject[1]} là người có nghĩa vụ theo giả thiết, đã thành niên và đủ năng lực.",
        objective=f"Phải {duty} nhưng hết hạn vẫn không thực hiện. Theo đề, thiệt hại thực tế và "
                  "quan hệ nhân quả với thiệt hại không phải dấu hiệu bắt buộc.",
        interest=f"Trật tự quản lý hành chính trong việc yêu cầu {role} {duty}.",
        consequence="Kết luận theo quy phạm giả định. Đề không quy định hình thức và mức phạt cụ thể.",
    )
    return VPPLAssessment(answer, rule, (), fault, "stipulated_administrative_omission", "administrative", "omission")


def _hypothetical(text: str, parsed: ParsedQuery, fault: FaultAssessment | None) -> VPPLAssessment | None:
    plain = _plain(text)
    if not _HYPOTHETICAL.search(plain) or parsed.citations or parsed.mentioned_laws or parsed.out_of_corpus_law_mentioned:
        return None
    guidance = (
        "Lấy quy phạm giả định do đề cho làm căn cứ. Đối chiếu người có nghĩa vụ, hành vi, "
        "thời hạn, lỗi và điều kiện xử phạt đã nêu. Không gán mức phạt thực tế cho tình huống này."
    )
    if direct := _stipulated_deadline(text):
        return direct
    duty = _HYP_DUTY.search(plain)
    sanction = _HYP_SANCTION.search(plain)
    omission = _HYP_OMISSION.search(plain)
    if not (
        duty and sanction and omission and duty.end() <= sanction.start() < omission.start()
        and fault and fault.kind == "intentional_omission"
        and _assured_adult(plain) and _PAST_DEADLINE.search(plain)
        and not (_OTHER_ACTOR.search(plain) or _DEADLINE_UNCONFIRMED.search(plain)
                 or re.search(r"\b(?:chua|khong) quy dinh (?:viec )?xu phat\b", plain))
        and _same_submission(duty["verb"], omission["verb"])
        and _same_submission(duty["verb"], sanction["verb"])
    ):
        return VPPLAssessment(None, guidance, (), fault, "stipulated_conditions_unproved")
    if any(not _same_stipulated_object(duty["object"], m["object"]) for m in (sanction, omission)):
        return VPPLAssessment(None, guidance, (), fault, "stipulated_object_unmatched")
    if re.search(r"\b(?:khong|chua) (?:duoc )?(?:biet|ro)(?: ve)? (?:thoi han|han|nghia vu)\b", plain):
        return VPPLAssessment(None, guidance, (), None, "stipulated_conditions_unproved")
    if re.search(r"\b(?:biet|ro)[^.?!;\n]{0,42}\b(?:thoi han|den han|han nop|han gui)\b", plain):
        fault = FaultAssessment(
            fault.kind, fault.label,
            "Biết mình có nghĩa vụ, biết thời hạn phải thực hiện và có khả năng làm đúng hạn.",
            fault.volition, fault.source_text,
        )
    duty_text = text[duty.start("verb"):duty.end("deadline")].strip()
    role = text[duty.start("role"):duty.end("role")].strip()
    identified = re.search(
        r"(?:^|[.!?])\s*((?:(?:Bà|Ông|Anh|Chị)\s+)?[A-ZÀ-ỸĐ][^\W\d_]*(?:\s+[A-ZÀ-ỸĐ][^\W\d_]*){0,3}"
        r",?\s+(?:1[89]|[2-9]\d)\s+tuổi)(?=\s*,\s*(?:có )?đủ năng lực)",
        text[sanction.end():omission.start()],
    )
    subject = identified[1] if identified else "Người có nghĩa vụ"
    milestone = ""
    opening = re.search(r"\b((?:hội )?chợ|triển lãm|sự kiện) đã mở đúng ngày\b", text[omission.end():], re.I)
    if opening and re.search(r"\b" + re.escape(_plain(opening[1])) + r"\b", duty["deadline"]):
        milestone = f"{opening[0]} nên đã qua mốc {text[duty.start('deadline'):duty.end('deadline')]}. "
    return VPPLAssessment(
        _answer(
            category="administrative", conduct="omission",
            act=f"{subject} đã không thực hiện yêu cầu {duty_text}.",
            rule="Quy phạm giả định trong đề quy định xử phạt hành chính cá nhân có năng lực cố ý bỏ nghĩa vụ đúng hạn.",
            objective=f"{milestone or 'Thời hạn đã qua. '}Việc phải làm chưa được thực hiện. Quy phạm đề cho xử phạt vì bỏ nghĩa vụ đúng hạn. Đề chưa xác lập thiệt hại vật chất.",
            fault=fault,
            actor=f"{subject}, với vai trò {role}, là người thành niên, đủ năng lực chịu trách nhiệm theo đề.",
            interest=f"Trật tự quản lý hành chính được bảo đảm qua yêu cầu {duty_text}.",
            consequence="Áp dụng kết luận theo quy phạm giả định trong đề. Hình thức xử phạt cụ thể và mức phạt không được xác định trong dữ kiện.",
        ),
        guidance, (), fault, "stipulated_administrative_omission", "administrative", "omission",
    )


def _stipulated_use(parsed: ParsedQuery, primary: RetrievedDoc) -> VPPLAssessment | None:
    """Treat the purpose as evidence of intent, never as proof of a benefit received."""
    text = parsed.normalized_nfc
    plain = _plain(text)
    stipulated = bool(
        re.search(r"\bdu (?:cac )?dieu kien (?:thuoc|ap dung|cua) khoan 1 dieu 341\b", plain)
        and not re.search(r"\b(?:khong|chua|lieu|neu|co the|gia su) (?:da )?du\b", plain)
        and not re.search(r"\b(?:co tinh tiet (?:dinh khung )?tang nang|nhieu lan|tai pham)\b", plain)
    )
    if (
        not _assured_adult(plain) or _UNCERTAIN.search(plain) or _INCONSISTENT_ACTORS.search(plain)
        or len(parsed.citations) != 1
        or re.search(r"\b(?:chua|khong|chang|khong he|khong the) (?:duoc |he |biet ro )?"
                     r"(?:su dung|nop|xuat trinh|biet|nhan thuc|nham|co y)\b", plain)
        or re.search(r"\b(?:khong (?:phai )?(?:la )?gia|(?:khong|chua) (?:the |du )?(?:khang dinh|ket luan|chung minh|xac dinh)"
                     r"|khong du dieu kien|chua du dieu kien)\b", plain)
        or re.search(r"\b(?:dong pham|do bi ep|bi cuong ep|tu lam gia|thue lam gia|"
                     r"muc (?:phat|hinh phat)|tinh tien|so sanh|co phai la nguoi)\b", plain)
        or not re.search(r"\b(?:du nang luc (?:trach nhiem hinh su|tnhs))\b", plain)
        or not re.search(r"\b(?:co quan|to chuc)\b", plain)
        or not re.search(r"\b(?:biet|nhan thuc) (?:ro )?[^.?!;\n]{0,96}\bgia\b", plain)
        or not (stipulated or re.search(
            r"\b(?:khong co|khong thuoc|loai tru) (?:cac )?tinh tiet (?:dinh khung )?tang nang\b", plain,
        ))
        or not re.search(r"\b(?:trai phap luat|trai luat|trai phep|khong hop phap)\b", plain)
    ):
        return None
    use = re.search(
        r"\b(?:da|van|chu dong|co y) (?P<act>(?:dung|su dung|nop|xuat trinh)\b[^.?!;\n]{0,110}?)"
        r"\b(?:de|nham) (?P<goal>[^,.!?;\n]{4,105})(?=[,.!?;\n]|$)", plain,
    )
    if not use or not re.search(r"\b(?:giay|tai lieu|ho so|van bang|bang cap|chung chi)\b", plain):
        return None
    if not (re.search(r"\b(?:nhan|huong|lay|chiem doat|truc loi|xin|duoc cap|hop thuc hoa)\b", use["goal"])
            or (stipulated and re.fullmatch(r"thuc hien (?:mot )?hanh vi trai (?:phap )?luat", use["goal"]))):
        return None
    # Preserve the actual conduct without inventing a recipient or turning a
    # description of reporting/declining a document into use of a forgery.
    if re.search(r"\b(?:to giac|to cao|tu choi|trinh bao|bao cao vu viec|khong su dung|giao nop chung cu)\b",
                 plain[:use.end()]):
        return None
    specific = re.fullmatch(
        r"(?:nop|xuat trinh|su dung|dung) (?:giay(?: to| xac nhan)?|tai lieu|ho so|van bang|chung chi)"
        r"(?: gia)?(?: do| nay| tren)?(?: (?:cho|tai|den|voi) (?:co quan|to chuc|don vi)"
        r"(?: co tham quyen| tiep nhan| xet duyet)?)?",
        use["act"].strip(),
    )
    conduct = text[use.start("act"):use.end("act")].strip() if specific else "dùng giấy tờ giả"
    goal = text[use.start("goal"):use.end("goal")].strip()
    age = _ADULT.search(plain)
    date = _DATED_EVENT.search(plain[:use.start()])
    when = text[date.start():date.end()] if date else "Theo tình huống"
    act = f"{when}, người biết rõ giấy tờ của cơ quan, tổ chức là giả vẫn {conduct} nhằm {goal}."
    rule = (
        "Hành vi thuộc nhánh sử dụng giấy tờ giả của cơ quan, tổ chức thực hiện hành vi trái pháp luật "
        "theo khoản 1 Điều 341 BLHS 2015 sửa đổi năm 2017. Chưa có căn cứ quy thêm hành vi làm giả."
    )
    fault = FaultAssessment(
        "direct_intent", "cố ý trực tiếp",
        "Biết tính giả của giấy tờ, nhận thức việc sử dụng trái pháp luật và nguy cơ xâm phạm trật tự quản lý giấy tờ.",
        f"Vẫn chủ động sử dụng giấy tờ để đạt mục đích là {goal}.", text,
    )
    answer = _answer(
        category="criminal", conduct="action", act=act, rule=rule,
        objective=(
            f"Hành vi cụ thể là {conduct}. Phương tiện là giấy tờ giả. "
            "Việc dùng giấy tờ để thực hiện hành vi trái pháp luật trực tiếp xâm phạm "
            "trật tự quản lý hành chính. Khoản 1 không đòi hỏi thiệt hại vật chất. "
            "Phải phân biệt mục đích với kết quả, không thể chỉ từ mục đích suy ra người sử dụng đã nhận lợi ích."
        ), fault=fault,
        actor=f"Cá nhân thực hiện ({text[age.start():age.end()]}) đã thành niên và có đủ năng lực trách nhiệm hình sự theo đề.",
        interest="Trật tự quản lý hành chính trong quản lý, sử dụng con dấu, tài liệu và giấy tờ của cơ quan, tổ chức.",
        consequence=(
            "Đủ dấu hiệu của tội sử dụng tài liệu giả của cơ quan, tổ chức. "
            + ("Đề xác định đã đủ điều kiện áp dụng khoản 1. " if stipulated else
               "Áp dụng khoản 1 vì đề đã loại trừ tình tiết định khung tăng nặng. ")
            + "Thiếu thiệt hại vật chất không phải lý do lựa chọn khung này."
        ),
    )
    return VPPLAssessment(answer, rule, (primary.doc_id,), fault, "document_use_article_341", "criminal", "action")


def _article_341(parsed: ParsedQuery, evidence: Sequence[RetrievedDoc]) -> VPPLAssessment | None:
    """Guide the stipulated use-of-false-documents branch from its current primary source."""
    if (
        parsed.historical_laws or parsed.out_of_corpus_law_mentioned
        or _explicit_event_before(parsed, 2018)
        or not any(
            c.law_code == "BLHS2015" and c.article_number == 341 and c.clause_number == 1
            for c in parsed.citations
        )
        or not re.search(r"\b(?:su dung|nop|xuat trinh)\b", _plain(parsed.normalized_nfc))
    ):
        return None
    statutory_element = "sử dụng con dấu, tài liệu hoặc giấy tờ giả thực hiện hành vi trái pháp luật"
    primary = next((
        doc for doc in evidence
        if doc.doc_id == "BLHS2015_D341" and doc.is_active and doc.effective_date == "2018-01-01"
        and doc.verification_status == "verified_official"
        and "12/2017/QH14" in (doc.verification_source or "")
        and normalize_for_search(statutory_element) in normalize_for_search(doc.content)
    ), None)
    if primary is None:
        return None
    if analysis := _stipulated_use(parsed, primary):
        return analysis
    return VPPLAssessment(
        answer=None,
        guidance=(
            "Khoản 1 Điều 341 BLHS 2015, sửa đổi theo Luật 12/2017/QH14, phân biệt làm giả và sử dụng "
            "giấy tờ giả. Nếu đề hỏi nhánh sử dụng, đối chiếu việc đã sử dụng con dấu, tài liệu hoặc "
            "giấy tờ giả của cơ quan, tổ chức để thực hiện hành vi trái pháp luật. Khoản 1 không đặt "
            "thiệt hại vật chất làm điều kiện của nhánh này. Xác định riêng tuổi và năng lực trách nhiệm "
            "hình sự, dữ kiện cho thấy chủ thể biết giấy tờ là giả và việc chủ động sử dụng để đạt mục "
            "đích đã nêu. Chỉ xác định lỗi cố ý trực tiếp nếu các dữ kiện chứng minh nhận thức và ý chí. "
            "Nêu khách thể là trật tự quản lý hành chính đối với con dấu và tài liệu của cơ quan, tổ chức. "
            "Nếu đề thiếu một dấu hiệu, nêu điều kiện còn thiếu trước khi kết luận loại vi phạm. "
            "Giữ phân tích trong phạm vi khoản 1 khi đề yêu cầu."
        ),
        source_ids=(primary.doc_id,),
        fault=None,
        reason="document_use_article_341",
    )



_THEFT_ACTOR = re.compile(
    r"\b(?P<age>1[6-9]|[2-9]\d)\s+tuoi\b[^.!?;\n]{0,40}"
    r"\b(?:nhan thuc va dieu khien hanh vi binh thuong|"
    r"(?:co )?(?:day )?du kha nang nhan thuc va dieu khien hanh vi)\b"
)
_THEFT_TAKING = re.compile(r"\b(?:len(?: lut)?|bi mat) (?:lay|mang|dem|lay di)\b")
_THEFT_CONTROL_LOSS = re.compile(
    r"\b(?:dua|mang|dem|chuyen|lay)(?: [a-z0-9]+){0,9} ra khoi "
    r"(?:(?:su|tam|pham vi) )?(?:quan ly|kiem soat|nam giu)\b"
)
_THEFT_OWNERSHIP = re.compile(
    r"\b(?:thuoc so huu cua|cua) (?:nguoi khac|(?:ong|ba|anh|chi|co|chu) [a-z]+)\b"
)
_THEFT_VALUE = re.compile(
    r"\b(?:tri gia|duoc dinh gia|co gia tri)(?: la)? "
    r"(?P<amount>(?P<number>\d{1,3}(?:\.\d{3}){1,3}|\d{1,12}(?:,\d{1,6})?)"
    r"(?: (?P<scale>nghin|ngan|trieu))? (?:dong|vnd))\b"
)
_THEFT_PURPOSE = re.compile(
    r"\b(?:de|nham|voi muc dich) (?:chiem doat|chiem lam cua minh|lay lam cua minh)\b"
)
_THEFT_CONTRADICTION = re.compile(
    r"\b(?:hoac|neu|gia su|du dinh|chi dinh|dinh lay|dinh dua|dang dinh|su dung tam|"
    r"(?:chua|khong)(?: the| he| duoc)? (?:len|bi mat|lay|dua|mang|dem|chuyen|"
    r"chiem doat|thoat|biet|nhan thuc|dinh gia|(?:co )?(?:day )?du kha nang)|"
    r"cuop|cong nhien|lua dao|dung vu luc|de doa|bi ep|"
    r"giu ho|gui giu|cho muon|cho thue|duoc giao|nhan giu|"
    r"(?:da )?(?:dong y|cho phep) (?:cho |de )?|"
    r"do minh so huu|thuoc so huu cua minh|da mua|mua cua|duoc tang|duoc cho|"
    r"uoc tinh|chua chot|khong chac|khong the xac dinh|"
    r"co to chuc|co tinh chat chuyen nghiep|tai pham nguy hiem|bao vat quoc gia)\b"
)
_THEFT_REQUEST = re.compile(r"\b(?:phan tich|xac dinh loai|trinh bay|hay neu)\b")
_THEFT_RETURN = re.compile(r"\b(?:tra lai|hoan tra|thu hoi)\b")


def _theft_sources(evidence: Sequence[RetrievedDoc]) -> tuple[str, ...]:
    first_clauses = {
        173: "nguoi nao trom cap tai san cua nguoi khac tri gia tu 2 000 000 dong den duoi 50 000 000 dong",
        12: "nguoi tu du 16 tuoi tro len phai chiu trach nhiem hinh su ve moi toi pham",
    }
    present = {
        doc.article_number: doc.doc_id
        for doc in evidence
        if doc.article_number in first_clauses
        and doc.doc_type == "article" and doc.law_code == "BLHS2015"
        and doc.doc_id == f"BLHS2015_D{doc.article_number}"
        and doc.source_doc == "100/2015/QH13" and doc.effective_date == "2018-01-01"
        and doc.is_active and doc.verification_status == "verified_official"
        and normalize_for_search(doc.content).startswith(f"1 {first_clauses[doc.article_number]}")
    }
    return tuple(present[number] for number in first_clauses if number in present)


def _stated_property_value(match: re.Match[str]) -> int | None:
    scale = match["scale"]
    number = match["number"]
    if "." in number and scale:
        return None
    if "," in number and not scale:
        return None
    value = Decimal(number.replace(".", "").replace(",", "."))
    value *= {None: 1, "nghin": 1_000, "ngan": 1_000, "trieu": 1_000_000}[scale]
    return int(value) if value == value.to_integral_value() else None


def _completed_theft(text: str, parsed: ParsedQuery, evidence: Sequence[RetrievedDoc]) -> VPPLAssessment | None:
    if (
        parsed.historical_laws or parsed.out_of_corpus_law_mentioned or _explicit_event_before(parsed, 2018)
        or set(parsed.mentioned_laws) - {"BLHS2015"}
        or any(c.law_code not in (None, "BLHS2015") or c.article_number not in (12, 173)
               or c.clause_number not in (None, 1) for c in parsed.citations)
    ):
        return None
    facts = _THEFT_REQUEST.split(_plain(text), maxsplit=1)[0]
    taking = _THEFT_TAKING.search(facts)
    if not taking or _INCONSISTENT_ACTORS.search(facts) or _HYPOTHETICAL.search(facts):
        return None
    if _THEFT_CONTRADICTION.search(facts):
        return None
    actor = _THEFT_ACTOR.search(facts, 0, taking.start())
    if not actor or re.search(r"[.!?;\n]", facts[actor.end():taking.start()]):
        return None
    loss = _THEFT_CONTROL_LOSS.search(facts, taking.end())
    purpose = _THEFT_PURPOSE.search(facts, taking.end())
    if not loss or not purpose:
        return None
    end = max(loss.end(), purpose.end())
    if re.search(r"[!?;\n]|(?<!\d)\.|\.(?!\d)", facts[taking.end():end]):
        return None
    property_end = min(loss.start(), purpose.start())
    ownership = _THEFT_OWNERSHIP.search(facts, taking.end(), property_end)
    values = list(_THEFT_VALUE.finditer(facts, taking.end(), property_end))
    if not ownership or len(values) != 1:
        return None
    valuation = values[0]
    value = _stated_property_value(valuation)
    if value is None or not 2_000_000 <= value < 50_000_000:
        return None
    asset_end = min(ownership.start(), valuation.start())
    asset = text[taking.end():asset_end].strip(" ,")
    if not asset or re.search(r"[.!?;\n]", asset):
        return None
    sources = _theft_sources(evidence)
    guidance = (
        "Kiểm tra việc lấy tài sản lén lút, quyền sở hữu của người khác, thời điểm người quản lý "
        "mất quyền kiểm soát, mục đích chiếm đoạt, giá trị tài sản và năng lực trách nhiệm hình sự."
    )
    if len(sources) != 2:
        return VPPLAssessment(None, guidance, sources, None, "theft_missing_sources")
    amount = text[valuation.start("amount"):valuation.end("amount")]
    age = text[actor.start("age"):actor.end("age")]
    fault = FaultAssessment(
        "direct_intent", "cố ý trực tiếp",
        "Biết tài sản thuộc người khác và thấy trước việc lấy lén sẽ làm người đang quản lý mất quyền kiểm soát tài sản.",
        "Vẫn chủ động lấy với mục đích chiếm đoạt, mong muốn biến tài sản thành của mình.",
        text[taking.start():purpose.end()],
    )
    returned = _THEFT_RETURN.search(facts, end)
    answer = _answer(
        category="criminal", conduct="action",
        act=f"Người thực hiện lén lút lấy {asset} của người khác nhằm chiếm đoạt.",
        rule=f"Việc lấy lén xâm phạm quyền sở hữu. Trị giá {amount} nằm trong khoảng từ 2 triệu đồng "
             "đến dưới 50 triệu đồng theo dấu hiệu cơ bản tại khoản 1 Điều 173 BLHS 2015.",
        objective=f"Việc lấy lén trực tiếp làm người đang quản lý mất sự kiểm soát đối với {asset} "
                  f"trị giá {amount}. Tài sản đã bị đưa ra khỏi sự quản lý nên hành vi chiếm đoạt đã hoàn thành.",
        fault=fault,
        actor=f"Cá nhân {age} tuổi có đủ khả năng nhận thức và điều khiển hành vi theo đề, "
              "đủ tuổi chịu trách nhiệm hình sự theo khoản 1 Điều 12 BLHS 2015.",
        interest=f"Hành vi xâm phạm quan hệ sở hữu tài sản. Vật bị lấy là {asset}.",
        consequence="Dữ kiện cho thấy đủ dấu hiệu của tội trộm cắp tài sản."
                    + (" Việc hoàn trả tài sản sau đó không làm mất tính chất hình sự của hành vi đã hoàn thành."
                       if returned else ""),
    )
    return VPPLAssessment(answer, guidance, sources, fault, "completed_theft", "criminal", "action")


_ADMIN_EXCERPTS = {
    # Hash of normalized whitespace for each reviewed passage, including the lead.
    "ND1442021_D7": ("2022-01-01", "8f80e2976186e4bda92394d8c0df4fa4e95d61f612b1484b20b85ef894e19a43"),
    "XLVPHC2012_D5": ("2013-07-01", "fafdcc8e90bd0ba2d4c14cb4c1ca8931312fec23178f6d53947a41dd235c8fc9"),
    "XLVPHC2012_D2": ("2013-07-01", "d32fc23b9101bdffa4739881c46eac837e464429e5ef4424bb6ec99268db1a4f"),
    "TTATGTDB2024_D33": ("2025-01-01", "a806b8670c9317b6bec11782553d32041e8fe4205dfa44ae9df2dab69faaee4d"),
    "ND1682024_D7": ("2025-01-01", "c440151e0d2ec9b0bf2c2a1b3c7f1d2cac73b7192d90f8cfe982b18080acc228"),
}
_ADMIN_ACTOR = re.compile(
    r"\b(?P<name>[a-z]{1,20})\s*[(,]\s*(?P<age>[1-9]\d?) tuoi,?\s*"
    r"(?:(?:co )?(?:day du )?kha nang )?nhan thuc va dieu khien hanh vi(?: binh thuong)?\b"
)
_ADMIN_REQUEST = re.compile(r"\b(?:hay )?(?:phan tich|xac dinh (?:cac yeu to|cau thanh|vi pham))\b")
_MORE_REQUESTS = re.compile(
    r"\b(?:tu van|boi thuong|khieu nai|khang cao|thoi hieu|thu tuc|tham quyen|cau hoi khac|"
    r"xu phat bao nhieu|tinh (?:ca )?muc|tinh tien|so sanh|nguoi ngoi sau|tru diem)\b"
)
_DURATION = re.compile(
    r"\b(?:buoi hop|cuoc hop)(?: thuc te)?(?: bi| phai)? (?:gian doan|dung|ngung) "
    r"(?P<period>(?:\d{1,3}|mot|hai|ba|bon|nam|sau|bay|tam|chin|muoi) phut)\b"
)


def _has_admin_sources(evidence: Sequence[RetrievedDoc], keys: tuple[str, ...]) -> bool:
    for key in keys:
        matches = [d for d in evidence if d.doc_id == key]
        if len(matches) != 1:
            return False
        doc = matches[0]
        law, number = key.split("_D")
        effective, digest = _ADMIN_EXCERPTS[key]
        if ((doc.law_code, doc.article_number, doc.doc_type) != (law, int(number), "article")
                or doc.effective_date != effective or doc.is_active == (key == ORDER_LAW)
                or bool(doc.deprecation_warning) != (key == ORDER_LAW)
                or doc.verification_status not in {"curated_unverified", "verified_official"}
                or hashlib.sha256(" ".join(doc.content.split()).encode()).hexdigest() != digest):
            return False
    return True


def _administrative_case(
    text: str, parsed: ParsedQuery, evidence: Sequence[RetrievedDoc],
) -> VPPLAssessment | None:
    day = event_date(parsed)
    if not day or parsed.citations or parsed.out_of_corpus_law_mentioned or parsed.historical_laws:
        return None
    plain = _plain(text)
    task = _ADMIN_REQUEST.search(plain)
    if not task:
        return None
    instructions = re.sub(
        r"\bkhong (?:can|yeu cau|phai) (?:luong hinh (?:va|hoac) )?tinh (?:muc|tien) phat\b",
        "", plain[task.start():],
    )
    if ("?" in instructions or _MORE_REQUESTS.search(instructions)
            or re.search(r"\b(?:co quan|phan tich them|trach nhiem khac|moi nhat)\b", instructions)):
        return None
    facts = plain[:task.start()]
    actors = list(_ADMIN_ACTOR.finditer(facts))
    if len(actors) != 1 or len(re.findall(r"\b\d+ tuoi\b", facts)) != 1:
        return None
    actor = actors[0]
    age = int(actor["age"])
    if age < 18 or re.search(
        r"\b(?:neu|gia su|vo y|khong (?:biet|mong muon|co kha nang|co y)|"
        r"chua (?:biet|du)|bi ep|bat kha khang|cap thiet|tam than|cap cuu)\b", facts,
    ):
        return None
    name = text[actor.start("name"):actor.end("name")]
    subject = (f"{name} {age} tuổi, có khả năng nhận thức và điều khiển hành vi theo đề. "
               "Theo điểm a khoản 1 Điều 5 Luật Xử lý vi phạm hành chính, người từ đủ 16 tuổi "
               "trở lên bị xử phạt về mọi vi phạm hành chính. Chủ thể này đủ tuổi và có năng lực chịu trách nhiệm.")
    if order_at_event(parsed):
        refs = ORDER_SOURCES
        duration = _DURATION.search(facts)
        if (not duration or not _has_admin_sources(evidence, refs)
                or not re.match(r"^(?:,\s*khong say den muc mat kiem soat)?\)?[,\s]*(?:da )?(?:su dung|uong) (?:ruou|bia)"
                            r"(?: roi| va| sau do|,)? (?:co tinh|co y|chu dong) (?:ho het|la het|la oi)\b",
                            facts[actor.end():].strip())
            or not re.match(r"^[\s,.;]*(?:(?:sau do )?tiep tuc\b|khong co\b|$)", facts[duration.end():].strip())
            or re.search(r"\b(?:mat dien|nguyen nhan khac|ly do khac|khong he|khong the|khong lam|"
                         r"khong gay mat|chua lam|truoc khi|bat ngo|khong lien quan)\b", facts)
                or not re.search(r"\b(?:co tinh|co y|chu dong) (?:ho het|la het|la oi)\b", facts)
                or not re.search(r"\b(?:noi cong cong|nha sinh hoat cong dong|hop cong khai)\b", facts)
                or not re.search(rf"\b{actor['name']} biet\b[^.?!]{{0,60}}\bmat trat tu\b", facts)
                or not re.search(r"\b(?:mong )?muon (?:buoi|cuoc) hop (?:phai )?dung\b", facts)
                or not re.search(r"\bkhong co (?:cac )?dau hieu (?:cua )?toi gay roi trat tu cong cong\b", facts)):
            return None
        period = text[duration.start("period"):duration.end("period")]
        fault = FaultAssessment("direct_intent", "cố ý trực tiếp",
                                f"{name} biết việc hò hét sẽ làm mất trật tự và gián đoạn cuộc họp.",
                                f"{name} mong muốn cuộc họp phải dừng.", text)
        rule = (f"Tại ngày {day:%d/%m/%Y}, điểm a khoản 2 Điều 7 Nghị định 144/2021/NĐ-CP "
                "quy định xử phạt việc sử dụng rượu, bia, chất kích thích gây mất trật tự công cộng. "
                "Văn bản nay đã hết hiệu lực. Ở đây chỉ xét hành vi tại thời điểm đề bài nêu.")
        answer = _answer(
            category="administrative", conduct="action", act=f"{name} dùng đồ uống có cồn rồi hò hét gây mất trật tự công cộng.",
            rule=rule, objective=f"Tiếng hò hét của {name} đã khiến cuộc họp phải dừng {period}. "
            "Việc gây mất trật tự là hệ quả trực tiếp của hành vi đó. Chỉ uống rượu, bia thì chưa đủ dấu hiệu này.",
            fault=fault, actor=subject, interest="Quan hệ xã hội được bảo vệ là trật tự công cộng ở nơi sinh hoạt chung.",
            consequence="Theo khoản 1 Điều 2 Luật Xử lý vi phạm hành chính, hành vi có lỗi, xâm phạm quy định "
            "quản lý nhà nước, thuộc trường hợp bị xử phạt và theo giả thiết không có dấu hiệu tội phạm.",
        )
        return VPPLAssessment(answer, rule, refs, fault, "dated_public_order", "administrative", "action")

    refs = HELMET_SOURCES
    if (day < date(2025, 1, 1) or not _has_admin_sources(evidence, refs)
            or set(parsed.mentioned_laws) - {"ND1682024", "TTATGTDB2024", "XLVPHC2012"}
            or re.search(r"\b(?:cho nguoi|cho em|ngoi sau|hanh khach|tre em|khong lai|chua lai|gay tai nan)\b", facts)):
        return None
    # The statement of the general duty is not evidence that this person drove.
    # Bind voluntary non-compliance to driving on a public road in one clause.
    action = re.search(
        r"\b(?:co y|co tinh|chu dong|quyet dinh|van) (?:de dau tran|khong doi mu(?: bao hiem)?) "
        r"(?:khi|roi|va|trong luc|trong khi) (?:van )?(?:lai|dieu khien) (?:chiec )?xe "
        r"(?P<type>mo to|gan may|may)(?: hai banh| ba banh)? (?:tren|tham gia giao thong tren) "
        r"(?:duong bo|duong cong cong)\b", facts,
    )
    if not action:
        return None
    actor_to_choice = facts[actor.end():action.start()].strip()
    if not re.fullmatch(
        rf"\)?\s*biet(?: ro)? (?:nguoi (?:lai|dieu khien) xe (?:mo to|may|gan may)"
        rf"(?: hai banh| ba banh)? tren duong bo )?phai doi mu bao hiem[.,]?\s+"
        rf"(?:(?:vi (?:quang )?duong (?:di )?ngan,? )?{actor['name']} )?(?:nhung )?(?:van )?",
        actor_to_choice + " ",
    ):
        return None
    if not re.search(r"\bkhong (?:xay ra |co )?(?:tai nan|thiet hai)\b", facts[action.end():]):
        return None
    kind = text[action.start("type"):action.end("type")]
    reason = "cho rằng quãng đường ngắn nên có thể bỏ qua việc đội mũ" if re.search(r"\bvi (?:quang )?duong (?:di )?ngan\b", facts) else ""
    fault = FaultAssessment("intentional_omission", "cố ý trực tiếp đối với việc không đội mũ",
                            f"{name} biết nghĩa vụ đội mũ và biết mình đang để đầu trần.",
                            f"{name} vẫn chủ động lái xe trong tình trạng đó. "
                            "Không suy ra ý muốn gây tai nạn.", text, motive=reason or None)
    rule = ("Theo khoản 2 Điều 33 Luật Trật tự, an toàn giao thông đường bộ 2024, người lái phải đội mũ bảo hiểm "
            "đúng quy chuẩn và cài quai đúng quy cách. Hành vi thuộc điểm h khoản 2 Điều 7 Nghị định 168/2024/NĐ-CP "
            "về xử phạt chính người lái xe vi phạm nghĩa vụ này.")
    answer = _answer(
        category="administrative", conduct="omission",
        act=f"{name} lái xe {kind} trên đường bộ nhưng bỏ nghĩa vụ đội mũ bảo hiểm.",
        rule=rule, objective=f"{name} đã điều khiển xe tham gia giao thông trong lúc không đội mũ. "
        "Hành vi đã hoàn thành khi lái xe như vậy. Tai nạn hoặc thiệt hại thực tế không phải điều kiện bắt buộc.",
        fault=fault, actor=subject, interest="Quan hệ xã hội về trật tự, an toàn giao thông đường bộ.",
        consequence="Đó là vi phạm quy tắc giao thông của người điều khiển xe.",
    )
    return VPPLAssessment(answer, rule, refs, fault, "driver_helmet", "administrative", "omission")


def inspect_vppl(question: str, evidence: Sequence[RetrievedDoc]) -> VPPLAssessment | None:
    """Assess grounded patterns when called after VPPL routing and actual retrieval."""
    text = normalize_nfc(question)
    parsed = parse_legal_query(text, mode=ArchetypeMode.VPPL_ELEMENTS)
    if result := _administrative_case(text, parsed, evidence):
        return result
    if result := _article_341(parsed, evidence):
        return result
    if result := _completed_theft(text, parsed, evidence):
        return result
    fault = classify_fault(text)
    if result := _hypothetical(text, parsed, fault):
        return result
    if _civil_scope(parsed):
        if result := _contract_omission(text, evidence):
            return result
        if result := _warranty(_plain(text), fault, evidence) or _tort(text, parsed, fault, evidence):
            return result
    if fault:
        return VPPLAssessment(
            None,
            f"Dữ kiện về lỗi hỗ trợ {fault.label}. Lý trí — {fault.awareness} Ý chí — {fault.volition} "
            "Kiểm riêng nghĩa vụ, hậu quả, quan hệ nhân quả, năng lực và căn cứ của từng loại trách nhiệm.",
            (), fault, "fault_only",
        )
    return None


_CATEGORY_ASSERTION = re.compile(
    r"\b(?:loai vi pham(?: (?:la|duoc xac dinh la))?|(?:day|do) la|"
    r"ket luan(?: la)?|thuoc loai) (?:mot )?(?:vi pham )?(dan su|hanh chinh|hinh su|ky luat)\b"
)
_CONDUCT_ASSERTION = re.compile(r"\b(?:dang thuc|hinh thuc)(?: la)? (khong hanh dong|hanh dong)\b")
_FAULT_ASSERTIONS = {
    "co y truc tiep": "direct_intent", "co y gian tiep": "indirect_intent",
    "vo y vi qua tu tin": "overconfidence", "vo y do cau tha": "carelessness",
}
_CATEGORY_WORDS = {"civil": "dan su", "administrative": "hanh chinh", "criminal": "hinh su"}


def vppl_draft_conflict(answer: str, assessment: VPPLAssessment) -> str | None:
    """Flag explicit inconsistencies with a resolved analysis or a factual fault cue."""
    for sentence in re.split(r"[.!?;\n]", answer):
        normalized = normalize_for_search(sentence)
        if not normalized or re.search(r"\b(?:neu|gia su|co the|hay khong|tuy|hoac)\b", normalized):
            continue
        if assessment.category and (category := _CATEGORY_ASSERTION.search(normalized)):
            if category[1] != _CATEGORY_WORDS[assessment.category]:
                return "Loại vi phạm trong lời đáp mâu thuẫn với căn cứ và dữ kiện đã xác định."
        if assessment.conduct and (form := _CONDUCT_ASSERTION.search(normalized)):
            if (form[1] == "khong hanh dong") != (assessment.conduct == "omission"):
                return "Dạng thức hành vi mâu thuẫn với nghĩa vụ đã bị bỏ trong tình huống."
        if assessment.fault:
            for label, kind in _FAULT_ASSERTIONS.items():
                claim = re.search(rf"\b(?:loi|mac loi|thuoc dang) (?:la )?{label}\b", normalized)
                if not claim or re.search(
                    r"\b(?:khong|chua)(?: (?:co|mac|mang|phai)){0,2} $", normalized[:claim.start()]
                ):
                    continue
                expected = assessment.fault.kind
                if expected == "intentional_omission" and kind in {"direct_intent", "indirect_intent"}:
                    continue
                if kind != expected:
                    return "Loại lỗi trong lời đáp mâu thuẫn với dữ kiện về lý trí và ý chí."
    if assessment.reason == "civil_property_damage" and assessment.answer:
        plain = normalize_for_search(answer)
        required = (
            "phan 1", "phan 2", "phan 3", "khong hanh dong", "cau tha",
            "chu the", "khach the", "khach quan", "chu quan", "ly tri", "y chi",
            "dan su", "boi thuong", "thiet hai",
        )
        if not all(term in plain for term in required):
            return (
                "Phân tích đủ ba phần và bốn mặt. Xét việc không hành động, lỗi vô ý do cẩu thả "
                "theo lý trí và ý chí, quan hệ nhân quả và trách nhiệm bồi thường dân sự."
            )
    return None
