"""Identify legal issues whose decisive provisions can be retrieved by article."""

from __future__ import annotations

import re

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import strip_vietnamese_diacritics
from VietLawAssist_Cloud_V2.rag.query_parser import ParsedQuery


_INJURY = re.compile(
    r"\b(?:thuong tich|thuong tat|ton thuong co the|ton hai (?:cho )?suc khoe)\b"
)
_DELIBERATE_FORCE = re.compile(
    r"\bchu dong\b[^.!?]{0,75}\b(?:danh(?! gia\b)|dam|dap|tan cong)\b"
)
_NEGLIGENCE = re.compile(r"\b(?:vo y|bat can|so suat)\b")
_NEGATED_FAULT = re.compile(r"\b(?:khong|chua) (?:co y|chu dong|vo y|bat can|so suat)\b")
_SPECIAL_INJURY = re.compile(
    r"\b(?:quy tac nghe nghiep|quy tac hanh chinh|phong ve chinh dang|"
    r"tinh the cap thiet|kich dong manh|thi hanh cong vu|bat giu nguoi pham toi)\b"
)
_ORAL_WILL = re.compile(r"\bdi chuc (?:mieng|bang loi noi)\b")


_PROPERTY_DAMAGE = re.compile(r"\b(?:hu hong|huy hoai|thiet hai nghiem trong den tai san)\b")
_PROPERTY_ASSET = (
    r"(?:tai san|nha(?: kho| o)?|kho(?: hang| go)?|xuong(?: san xuat)?|"
    r"cua hang|thiet bi|xe(?: may| o to)?|hang hoa)"
)
_FIRE_DAMAGE = r"(?:chay rui|thieu rui|chay sap)"
_BURNED_PROPERTY = re.compile(rf"\b{_FIRE_DAMAGE} (?:ca |toan bo )?{_PROPERTY_ASSET}\b")
# Subject-first descriptions need an affirmative result and a third-party owner in the same clause.
_PROPERTY_SUBJECT_BURNED = re.compile(
    rf"(?:^|[\n.!?;]\s*)(?:(?:sau do|hau qua la|ket qua la),? )?{_PROPERTY_ASSET} cua "
    r"(?:nguoi khac|(?:nguoi )?hang xom|ben (?:khac|cho thue)) "
    rf"(?:(?:da(?: bi)?|bi) )?{_FIRE_DAMAGE}\b(?=\s*(?:[.,;!?]|$))"
)
_PROPERTY_MULTIPLE_PARTIES = re.compile(
    r"\b(?:nguoi con lai|nguoi thu hai|tung (?:nguoi|chu the|ca nhan)|moi nguoi)\b"
)
_PROPERTY_CIVIL_ONLY = re.compile(r"\b(?:chi (?:hoi|xet|yeu cau)[^.!?]{0,55}(?:boi thuong|dan su)|khong (?:hoi|xet) [^.!?]{0,25}hinh su)\b")
_PROPERTY_CRIMINAL = re.compile(r"\b(?:hinh su|toi danh|dinh toi|phat tu)\b")
_PROPERTY_UNCERTAIN = re.compile(r"\b(?:chua ro|chua xac dinh|chua biet)\b[^.!?]{0,55}\b(?:loi|co y|vo y)\b")
_PROPERTY_NEGATED = re.compile(r"\b(?:khong|chua)(?: co dau hieu| co loi| phai(?: loi)?)? (?:co y|vo y|cau tha|so suat|bat can)\b")
# Keep negation of the belief separate from negation inside the expected outcome.
_PROPERTY_FORESEEN = re.compile(
    r"\bthay truoc\b[^.!?;]{0,110}\b"
    r"(?<!khong )(?<!chua )(?:tin(?: rang)?|cho rang) "
    r"(?:"
    r"(?:hau qua )?(?:(?:van|se) ){0,2}khong xay ra"
    r"|(?:(?:minh|ban than) )?(?:(?:co the|van|se) ){0,2}(?:kiem soat|ngan(?: ngua| chan)?) duoc"
    r")\b"
)

PROPERTY_DAMAGE_ARTICLES = {
    "civil_only": ("BLDS2015_D584", "BLDS2015_D589"),
    "intentional": ("BLHS2015_D178", "BLHS2015_D10"),
    "negligent": ("BLHS2015_D180", "BLHS2015_D11"),
    "undetermined": ("BLHS2015_D180", "BLHS2015_D178"),
}


# Preserve sentence boundaries for the relation between conduct, harm and its object.
_CARELESSNESS = re.compile(
    r"\bkhong (?:he )?(?:nghi|biet|thay truoc|luong truoc|nhan ra|nhan thay)\b"
    r"[^.!?;\n]{1,110}\b(?:nhung|(?:mac )?du)\b[^.!?;\n]{0,110}\b"
    r"phai(?: biet| thay truoc| luong truoc)? va co the (?:biet|thay truoc|luong truoc)\b"
)
_MATERIAL_DAMAGE = re.compile(
    r"\b(?:lam|gay|khien) (?:truc tiep )?(?:hu(?: hong)?|hong|vo|nut|mop|me|rach|be)\s+"
    r"(?P<object>[^.!?;\n]{1,125})",
)
_PHYSICAL_OBJECT = re.compile(
    rf"\b(?:{_PROPERTY_ASSET}|vat dung|do(?: go| dac| vat| dung)?|kinh|tu|ghe|ban|ke|may|"
    r"cong|mai|tuong|hang rao|cua|chau|den|do gom|cay|hoa mau)\b"
)
_THIRD_PARTY_HOLDER = re.compile(
    r"\b(?:cua|thuoc (?:quyen )?so huu(?: cua)?) (?:nguoi (?:khac|di duong|bi thiet hai)|"
    r"(?:nguoi |nha )?hang xom|chu so huu|chu tai san)\b"
)
_NEIGHBOR_PLACEMENT = re.compile(
    r"\b(?:duoc )?dat(?: hop phap)? (?:o|tren|tai) "
    r"(?:san|hien|nha)(?: nha)?(?: ben canh| lien ke| hang xom)\b"
)
_OWNER_FAULT = r"loi cua (?:(?:nguoi|ben) bi thiet hai|chu (?:so huu|tai san|do|vat|xe|nha|tu \w+))\b"
_EXCEPTIONS = re.compile(
    r"\bkhong co (?:su kien )?bat kha khang(?: (?:hay|hoac|va) " + _OWNER_FAULT + r")?"
    r"|\bkhong co " + _OWNER_FAULT
)
_OTHER_DAMAGE_SCOPE = re.compile(
    r"\b(?:hinh su|dinh toi|toi danh|phat tu|toi pham|hop dong|"
    r"chay|thieu rui|hoa hoan|phong hoa|tu vong|co y|chu y|"
    r"bat kha khang|thien tai|tinh the cap thiet|phong ve chinh dang|"
    r"dong pham|tung nguoi|moi nguoi|nguoi con lai)\b"
    r"|\b(?:theo|ap dung|can cu) (?:(?:bo )?luat|nghi dinh|thong tu|phap lenh)\b"
    r"|\b(?:19\d{2}|200\d|201[0-6])\b"
    r"|\b[0-9]+(?:[., ]\d+)*\s*(?:ty|trieu|nghin|ngan|dong|vnd|vndong|d)\b"
    r"|\b(?:thiet hai|hau qua)(?: (?:vat chat|thuc te))? (?:chua xay ra|khong xay ra)\b"
    r"|\b(?:chua ro|chua xac dinh|chua biet|khong ro|dang tranh chap)\b"
    r"[^.!?;\n]{0,40}\b(?:loi|trach nhiem|nguyen nhan|thiet hai|hau qua)\b"
    r"|\b" + _OWNER_FAULT
)
_UNCONFIRMED_CAUSE = re.compile(
    r"\b(?:khong|chua|suyt|co the|se|nguy co|neu|gia su|gia dinh|nghi|nghi ngo|"
    r"du doan|lo ngai|lo rang|chua ro|phan bac)\b"
)
_SELF_PROPERTY = re.compile(
    r"\b(?:cua|thuoc (?:quyen )?so huu(?: cua)?) (?:chinh|minh|ban than|anh ay|chi ay)\b"
)
_DENIED_DAMAGE = re.compile(r"\b(?:khong|chua) (?:bi )?(?:hu|hong|vo|thiet hai)\b")


def third_party_negligence(parsed: ParsedQuery) -> bool:
    """Find expressed carelessness and actual material harm to a third party.

    The signal selects sources for studying non-contractual damages. The
    amount, other elements of liability and the type of violation are separate.
    """
    if (
        parsed.mode != ArchetypeMode.VPPL_ELEMENTS
        or parsed.citations
        or parsed.historical_laws
        or parsed.out_of_corpus_law_mentioned
        or set(parsed.mentioned_laws) - {"BLDS2015"}
    ):
        return False

    folded = strip_vietnamese_diacritics(parsed.normalized_nfc).lower()
    text = re.sub(r"[ \t]+", " ", folded)
    # A cited version of the civil code does not identify the date of the conduct.
    text = re.sub(r"\b(?:blds|bo luat dan su)(?: (?:nam )?2015)?\b(?! (?:nam )?\d{4}\b)", "", text)
    exclusions = _EXCEPTIONS.sub(" ", re.sub(r"\bngoai hop dong\b", "", text))
    if (
        _OTHER_DAMAGE_SCOPE.search(exclusions)
        or _INJURY.search(text)
        or _SPECIAL_INJURY.search(text)
        or _PROPERTY_FORESEEN.search(text)
        or not _CARELESSNESS.search(text)
    ):
        return False

    for sentence in re.split(r"[.!?;\n]", text):
        damage = _MATERIAL_DAMAGE.search(sentence)
        if damage is None or _UNCONFIRMED_CAUSE.search(sentence[:damage.start()]):
            continue
        damaged_object = damage["object"].split(",", 1)[0]
        if _SELF_PROPERTY.search(damage["object"]) or _DENIED_DAMAGE.search(damage["object"]):
            continue
        if not _PHYSICAL_OBJECT.search(damaged_object):
            continue
        if _THIRD_PARTY_HOLDER.search(damaged_object) or (
            _NEIGHBOR_PLACEMENT.search(damaged_object)
            and re.search(r"\b(?:chu (?:do|vat|tai san|tu)|nguoi bi thiet hai)\b", text)
        ):
            return True
    return False


def property_damage_scope(parsed: ParsedQuery) -> str | None:
    """Identify which property-damage provisions to compare, without deciding liability."""
    if (
        parsed.mode not in {ArchetypeMode.VPPL_ELEMENTS, ArchetypeMode.FREE_CHAT, ArchetypeMode.GENERAL_THEORY}
        or parsed.citations
        or parsed.historical_laws
        or parsed.out_of_corpus_law_mentioned
        or set(parsed.mentioned_laws) - {"BLHS2015", "BLDS2015"}
    ):
        return None
    query = parsed.normalized_ascii
    explicit_damage = re.search(r"\btai san\b", query) and _PROPERTY_DAMAGE.search(query)
    burned_property_scenario = parsed.mode == ArchetypeMode.VPPL_ELEMENTS and (
        _BURNED_PROPERTY.search(query)
        or _PROPERTY_SUBJECT_BURNED.search(strip_vietnamese_diacritics(parsed.normalized_nfc).lower())
    )
    if not (explicit_damage or burned_property_scenario) or _INJURY.search(query):
        return None
    civil_only = bool(
        _PROPERTY_CIVIL_ONLY.search(query) or ("boi thuong" in query and not _PROPERTY_CRIMINAL.search(query))
    )
    if civil_only:
        return None if "BLHS2015" in parsed.mentioned_laws else "civil_only"
    if set(parsed.mentioned_laws) == {"BLDS2015"}:
        return None
    if _PROPERTY_UNCERTAIN.search(query) or _PROPERTY_MULTIPLE_PARTIES.search(query):
        return "undetermined"
    affirmative = _PROPERTY_NEGATED.sub(" ", query)
    intentional = bool(re.search(r"\bco y\b", affirmative))
    negligent = bool(
        _NEGLIGENCE.search(affirmative) or re.search(r"\bcau tha\b", affirmative)
        or _PROPERTY_FORESEEN.search(affirmative)
    )
    if intentional == negligent:
        return "undetermined"
    return "intentional" if intentional else "negligent"


def injury_articles(parsed: ParsedQuery) -> tuple[int, ...]:
    """Choose fault provisions only where the narrative gives a clear cue."""
    if (
        parsed.mode != ArchetypeMode.VPPL_ELEMENTS
        or parsed.citations
        or parsed.historical_laws
        or parsed.out_of_corpus_law_mentioned
        or set(parsed.mentioned_laws) - {"BLHS2015"}
    ):
        return ()
    query = parsed.normalized_ascii
    if not _INJURY.search(query) or _NEGATED_FAULT.search(query) or _SPECIAL_INJURY.search(query):
        return ()
    intentional = bool(re.search(r"\bco y\b", query) or _DELIBERATE_FORCE.search(query))
    negligent = bool(_NEGLIGENCE.search(query))
    if intentional == negligent:
        return ()
    return (134, 10) if intentional else (138, 11)


def is_oral_will_question(parsed: ParsedQuery) -> bool:
    if (
        parsed.mode not in {ArchetypeMode.TRUE_FALSE, ArchetypeMode.FREE_CHAT}
        or parsed.historical_laws
        or parsed.out_of_corpus_law_mentioned
        or set(parsed.mentioned_laws) - {"BLDS2015"}
        or any(
            ref.law_code not in {None, "BLDS2015"} or ref.article_number not in {629, 630}
            for ref in parsed.citations
        )
    ):
        return False
    return bool(_ORAL_WILL.search(parsed.normalized_ascii))


# Date of formation matters for transitional rules. A statute's publication
# year, the date of a dispute and a pre-2017 death are not transaction dates.
_OLD_TRANSACTION = re.compile(
    r"\b(?:xac lap|giao ket|ky ket|ky)"
    r"(?: (?:giao dich|dan su|hop dong|vao|tu|luc)){0,4}"
    r"(?: truoc (?:ngay )?0?1 (?:thang )?0?1 (?:nam )?2017"
    r"|(?: truoc)?(?: (?:ngay )?[0-3]?\d)?(?: (?:thang )?[01]?\d)?"
    r" (?:nam )?(?:19\d{2}|200\d|201[0-6]))\b"
)
_CIVIL_PROPERTY = re.compile(r"\b(?:tai san|khoan tien|tien|chuyen khoan|hoan tra|duoc loi)\b")


def obligation_provisions(parsed: ParsedQuery) -> tuple[int, ...]:
    """Find related civil provisions from the legal issue, without inferring liability."""
    text = parsed.normalized_ascii
    if parsed.mode == ArchetypeMode.CIVIL_INHERIT:
        return ()
    if re.search(r"\b(?:hop dong lao dong|bao lanh ngan hang|dong pham|toi pham)\b", text):
        return ()
    if re.search(r"\b(?:giao dich|hop dong)\b", text) and _OLD_TRANSACTION.search(text):
        return (688, 689)
    if ("khong co can cu" in text and _CIVIL_PROPERTY.search(text)
            and re.search(r"\b(?:nhan (?:tien|tai san)|chuyen nham|duoc loi|"
                          r"hoan tra|chiem huu|su dung tai san)\b", text)):
        return (579, 275)
    if re.search(r"\b(?:thuc hien )?cong viec (?:ma )?khong co uy quyen\b", text):
        return (574, 576)
    if re.search(r"\bnghia vu (?:lien doi|rieng re)\b", text):
        return (288, 287) if "lien doi" in text else (287, 288)
    if re.search(r"\bloi di\b", text) and re.search(
        r"\b(?:bat dong san|thua dat|dat lien ke|bi vay boc)\b", text
    ):
        return (254, 245, 248)
    if re.search(r"\btang cho\b", text) and re.search(r"\bdieu kien\b", text):
        return (457, 462)
    custody = re.search(r"\b(?:gui giu tai san|hop dong gui giu|ben gui tai san|ben giu tai san)\b", text)
    # Safekeeping and restitution also occur in loans and leases. Look for a
    # custodian undertaking to return the very item received, not a borrower.
    entrusted = (
        all(re.search(rf"\b{term}\b", text) for term in ("nhan", "tai san", "bao quan", "tra lai"))
        and re.search(r"\b(?:chinh|dung|nguyen ven|tien cong|tien giu)\b", text)
        and not re.search(r"\b(?:ben thue|cho thue|thue tai san|tai san thue|muon|vay|cam co|sua chua|van chuyen)\b", text)
    )
    if (custody or entrusted) and not re.search(
        r"\bkhong (?:phai )?(?:la )?(?:hop dong )?gui giu\b", text
    ):
        if parsed.mode == ArchetypeMode.QHPL_STRUCTURE:
            return (554, 557, 559, 556, 555, 558)
        return (554, 557, 559, 556)
    if (re.search(r"\bbao hanh\b", text)
            and re.search(r"\b(?:ben ban|ben mua|nguoi ban|nguoi mua|mua ban|vat ban|vat mua)\b", text)
            and not re.search(r"\b(?:goi dich vu|bao hiem|phat hanh)\b", text)):
        return (446, 447, 448, 351)
    if (parsed.mode == ArchetypeMode.VPPL_ELEMENTS and "vi pham hop dong" in text
            and re.search(r"\b(?:cam ket|nghia vu|khong thuc hien)\b", text)):
        return (351, 360)
    return ()
