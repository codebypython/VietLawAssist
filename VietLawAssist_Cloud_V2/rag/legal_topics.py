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
