"""Deterministic Neuro-Symbolic Bridge & Citation Audit for Cloud V2 Backend."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.contracts.solver_models import (
    ArchetypeMode,
    CrimeSeverity,
    CriminalAgeInput,
    HeirNode,
    HeirRelation,
    HeirStatus,
    InheritanceCaseState,
    PatchOperation,
)
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search, normalize_nfc
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore, RetrievedDoc
from VietLawAssist_Cloud_V2.rag.legal_topics import injury_articles, is_oral_will_question
from VietLawAssist_Cloud_V2.rag.query_parser import ParsedQuery, parse_legal_query
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import (
    ART_12_CLAUSE_2_CATALOG,
    match_art_12_clause_2,
    resolve_age_art_417_bltths,
    resolve_crime_severity,
    resolve_penalty_from_corpus,
    solve_criminal_age,
)
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import apply_patches, solve_inheritance

_ABBREVIATIONS: Tuple[Tuple[str, str], ...] = (
    ("vppl", "vi phạm pháp luật"),
    ("qppl", "quy phạm pháp luật"),
    ("qhpl", "quan hệ pháp luật"),
    ("qhxh", "quan hệ xã hội"),
    ("tnhs", "trách nhiệm hình sự"),
    ("tnpl", "trách nhiệm pháp lý"),
    ("nlhvds", "năng lực hành vi dân sự"),
    ("nlpl", "năng lực pháp luật"),
    ("gdds", "giao dịch dân sự"),
    ("blds", "Bộ luật Dân sự"),
    ("blhs", "Bộ luật Hình sự"),
    ("bltths", "Bộ luật Tố tụng hình sự"),
    ("blld", "Bộ luật Lao động"),
    ("hngd", "Luật Hôn nhân và Gia đình"),
)

_OCR_FIXES: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"Nhậnđ\s+ịnh", re.IGNORECASE), "Nhận định"),
    (re.compile(r"khôngđ\s+ược", re.IGNORECASE), "không được"),
    (re.compile(r"bảođ\s+ảm", re.IGNORECASE), "bảo đảm"),
    (re.compile(r"đ\s+iều\s+(\d+)", re.IGNORECASE), r"Điều \1"),
)

_MONEY_RE_TEMPLATE = (
    r"(?:{label})(?:\s+(?:là|hết|vợ chồng|hợp lý|trị giá|phải trả))*\s*(?P<number>\d+(?:[.,]\d+)*)"
    r"\s*(?P<unit>tỷ|ty|triệu|trieu|nghìn|nghin|ngàn|ngan|đồng|dong|đ)\b"
)
_VND_UNITS = {"ty": 10**9, "trieu": 10**6, "nghin": 10**3, "ngan": 10**3, "dong": 1, "d": 1}


class IncompleteLegalFacts(ValueError):
    """A natural-language request is missing a legally decisive fact."""

    def __init__(self, *fields: str) -> None:
        self.fields = fields
        super().__init__("Chưa đủ dữ kiện để kết luận. Vui lòng làm rõ " + "; ".join(fields) + ".")


@dataclass(frozen=True)
class SymbolicReply:
    source: str
    answer: str
    anchor: Optional[Dict[str, Any]] = None
    missing_fields: Tuple[str, ...] = ()


def _expand_legal_text(raw: str) -> str:
    text = normalize_nfc(raw or "")
    for pat, repl in _OCR_FIXES:
        text = pat.sub(repl, text)
    for abbr, expansion in _ABBREVIATIONS:
        text = re.sub(rf"(?<!\w){re.escape(abbr)}(?!\w)", expansion, text, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", text).strip()


def preprocess_query_report(query: str) -> Dict[str, Any]:
    """Normalize OCR/abbreviations, detect quantifiers, split multi-questions, and classify mode."""
    raw = query or ""
    normalized = _expand_legal_text(raw)
    norm_low = normalize_for_search(normalized)

    has_universal = bool(re.search(r"\b(moi|tat ca|luon luon|bao gio cung|deu)\b", norm_low))
    has_negation = bool(re.search(r"\b(khong|chua|chang|khong bao gio)\b", norm_low))
    quantifier_flags = {
        "has_universal_quantifier": has_universal,
        "has_negation": has_negation,
        "has_universal_negation_trap": has_universal and has_negation,
    }

    lines = [ln.strip() for ln in re.split(r"\n+|(?=\bCâu\s+\d+[:.])|(?=\b\d+\.\s+)", raw) if ln.strip()]
    sub_questions = lines if lines else ([normalized] if normalized else [])

    raw_lower = raw.lower()
    expanded_terms = [
        {"abbr": abbr, "expansion": exp}
        for abbr, exp in _ABBREVIATIONS
        if re.search(rf"(?<!\w){re.escape(abbr)}(?!\w)", raw_lower)
    ]

    detected_mode = detect_archetype_mode(normalized, "AUTO")
    return {
        "raw_query": raw,
        "normalized_query": normalized,
        "was_modified": raw.strip() != normalized.strip(),
        "detected_archetype": detected_mode.value,
        "expanded_abbreviations": expanded_terms,
        "quantifier_polarity_flags": quantifier_flags,
        "sub_questions_count": len(sub_questions),
        "sub_questions": [
            {
                "index": idx,
                "question": sq,
                "archetype": detect_archetype_mode(sq, "AUTO").value,
            }
            for idx, sq in enumerate(sub_questions, 1)
        ],
    }


def _money_vnd(number: str, unit: str) -> int:
    multiplier = _VND_UNITS[normalize_for_search(unit)]
    if multiplier == 1 and re.fullmatch(r"\d{1,3}(?P<sep>[.,])\d{3}(?:(?P=sep)\d{3})*", number):
        number = number.replace(",", "").replace(".", "")
    number = number.replace(",", ".")
    if not re.fullmatch(r"\d+(?:\.\d+)?", number):
        raise IncompleteLegalFacts("cách ghi số tiền")
    value = Decimal(number) * multiplier
    if value != value.to_integral_value():
        raise IncompleteLegalFacts("số tiền nguyên đồng")
    return int(value)


def _parse_vnd_amount(query: str, label_pattern: str) -> Optional[int]:
    matches = list(re.finditer(_MONEY_RE_TEMPLATE.format(label=label_pattern), query, re.IGNORECASE))
    amounts = {_money_vnd(m["number"], m["unit"]) for m in matches}
    if len(amounts) > 1:
        raise IncompleteLegalFacts(f"số tiền duy nhất cho {label_pattern.split('|')[0]}")
    return next(iter(amounts), None)


_PERSON = r"[A-ZÀ-ỸĐ][\w-]*"
_CHILD_QUALIFIER = r"(?:chung|riêng|đẻ|nuôi|trai|gái|thành niên|trưởng thành|chưa thành niên)"
_CHILD_PREFIX = r"(?:anh|chị|cháu|bé)"
_CHILD_COUNT = {"một": 1, "hai": 2, "ba": 3, "bốn": 4}
_NAME_STOP = {"Con", "Còn", "Đã", "Và", "Là", "Phần", "Ông", "Bà", "Anh", "Chị", "Cháu"}
_PERSON_TITLE = r"(?:(?i:ông|bà|anh|chị|cháu|bé)\s+)?"
_CHILD_LIST_COUNT = r"\d+|một|hai|ba|bốn"
_PARENT_CHILDREN = re.compile(
    rf"\((?P<parent>{_PERSON})\s+(?i:có|để lại)\s+(?P<count>{_CHILD_LIST_COUNT})"
    rf"\s+(?i:con)(?:\s+(?i:đẻ|ruột|nuôi))?\s+(?i:là)\s+(?P<children>[^()]+)\)"
)
_LATER_HEIR_RELATIONS = {
    "ông nội": HeirRelation.PATERNAL_GRANDFATHER,
    "bà nội": HeirRelation.PATERNAL_GRANDMOTHER,
    "ông ngoại": HeirRelation.MATERNAL_GRANDFATHER,
    "bà ngoại": HeirRelation.MATERNAL_GRANDMOTHER,
    "anh trai": HeirRelation.SIBLING,
    "chị gái": HeirRelation.SIBLING,
    "em trai": HeirRelation.SIBLING,
    "em gái": HeirRelation.SIBLING,
    "bác ruột": HeirRelation.UNCLE_AUNT,
    "chú ruột": HeirRelation.UNCLE_AUNT,
    "cô ruột": HeirRelation.UNCLE_AUNT,
    "cậu ruột": HeirRelation.UNCLE_AUNT,
    "dì ruột": HeirRelation.UNCLE_AUNT,
}
_FIRST_ORDER_RELATIONS = frozenset({
    HeirRelation.SPOUSE, HeirRelation.CHILD, HeirRelation.FATHER, HeirRelation.MOTHER,
})
_STATUS_STATEMENTS = {
    HeirStatus.DISCLAIMED_620: r"có văn bản từ chối nhận di sản hợp lệ",
    HeirStatus.UNWORTHY_621: r"thuộc trường hợp không được quyền hưởng di sản theo Điều 621(?: Bộ luật Dân sự(?: 2015)?)?",
    HeirStatus.PREDECEASED: rf"(?:đã\s+)?chết trước\s+{_PERSON_TITLE}(?P<deceased>{_PERSON})",
}
_STATUS_TERMS = re.compile(
    r"\b(?:thế vị|chết trước|chết cùng|từ chối (?:nhận|hưởng) di sản|truất quyền|"
    r"không được quyền hưởng|đã bị tòa án kết án)\b", re.IGNORECASE,
)


def _named_child(text: str) -> Optional[Tuple[str, Optional[int], str]]:
    match = re.match(
        rf"(?:(?i:{_CHILD_PREFIX})\s+)?(?P<name>{_PERSON})"
        r"(?:\s*\((?P<age>\d{1,2})\s*tuổi(?P<details>[^)]*)\))?",
        text.strip(),
    )
    if not match or not match["name"][0].isupper() or match["name"] in _NAME_STOP:
        return None
    return match["name"], int(match["age"]) if match["age"] else None, match["details"] or ""


def _children_from_text(text: str) -> List[HeirNode]:
    # Use names within an explicitly enumerated group or immediately following a stated child relation.
    matches: List[Tuple[str, Optional[int], str]] = []
    count_match = re.search(
        rf"(?i:\b(?P<count>\d+|một|hai|ba|bốn)\s+con(?:\s+{_CHILD_QUALIFIER})*"
        r"(?:\s+là)?\s*)(?P<list>[^.;!?]+)",
        text,
    )
    if count_match:
        label = count_match["count"].lower()
        count = int(label) if label.isdecimal() else _CHILD_COUNT[label]
        group_text = count_match["list"].strip()
        if re.match(r"^\([^()]+\)(?:\s|$)", group_text) and not group_text.startswith("( "):
            group_text = group_text[1:group_text.index(")")]
        child_parts = re.split(r"\s*(?:,|\bvà\b)\s*(?![^()]*\))", group_text)
        for part in child_parts[:count]:
            child = _named_child(part)
            if child:
                matches.append(child)
        if len(matches) != count:
            raise IncompleteLegalFacts("danh sách tên của từng người con")
    else:
        child_relation = re.compile(
            rf"(?i:\bcon(?:\s+{_CHILD_QUALIFIER})*(?:\s+là)?\s+)"
            rf"(?P<person>(?:(?i:{_CHILD_PREFIX})\s+)?{_PERSON}(?:\s*\(\d{{1,2}}\s*tuổi[^)]*\))?)"
        )
        for match in child_relation.finditer(text):
            child = _named_child(match["person"])
            if child:
                matches.append(child)

    children: Dict[str, HeirNode] = {}
    for name, age, details in matches:
        node = HeirNode(
            id=f"child_{len(children) + 1}",
            name=name,
            relation=HeirRelation.CHILD,
            age=age,
            is_minor=age is not None and age < 18,
            is_incapable_of_work="mất khả năng lao động" in details.lower()
            or "không có khả năng lao động" in details.lower(),
        )
        key = name.casefold()
        if key in children:
            if node.age != children[key].age or node.is_incapable_of_work != children[key].is_incapable_of_work:
                raise IncompleteLegalFacts(f"tuổi và khả năng lao động của {name}")
        else:
            children[key] = node
    return list(children.values())


def _add_will_bequest(query: str, heirs: List[HeirNode]) -> HeirNode:
    # The beneficiary and the share must appear in the same testamentary clause.
    recipient = (
        rf"(?:(?:người bạn|hàng xóm|bạn)\s+là\s+|con\s+(?:trai|gái)\s+(?:là\s+)?)?"
        rf"(?:(?:ông|bà|anh|chị|cháu)\s+)?(?P<name>{_PERSON})"
    )
    patterns = (
        (rf"(?:toàn bộ (?:di sản|tài sản)\s+cho)\s+{recipient}\b", "1"),
        (rf"\bcho\s+{recipient}(?:\s*\([^)]*\))?\s+hưởng\s+toàn bộ\b", "1"),
        (rf"\bcho\s+{recipient}(?:\s*\([^)]*\))?\s+hưởng\s+(?P<share>\d+/\d+)\s+(?:di sản|tài sản)\b", None),
    )
    candidates: set[Tuple[str, Optional[Fraction], Optional[int], bool]] = set()
    for pattern, whole in patterns:
        for match in re.finditer(pattern, query, re.IGNORECASE):
            try:
                share = Fraction(whole or match["share"])
            except (ValueError, ZeroDivisionError) as exc:
                raise IncompleteLegalFacts("tỷ lệ theo di chúc") from exc
            if not 0 < share <= 1:
                raise IncompleteLegalFacts("tỷ lệ theo di chúc")
            candidates.add((match["name"], share, None, False))
    gift_pattern = (
        r"\b(?i:di chúc hợp pháp)\s+"
        + _MONEY_RE_TEMPLATE.format(label=r"(?P<verb>(?i:di tặng|tặng|để lại))")
        + rf"(?:\s+(?i:đồng))?\s+(?i:cho)\s+{_PERSON_TITLE}"
        + r"(?P<name>[^,.;!?()]+)(?=\s*[,.;!?()]|$)"
    )
    for match in re.finditer(gift_pattern, query):
        name = match["name"].strip()
        if re.fullmatch(_PERSON, name):
            candidates.add((name, None, _money_vnd(match["number"], match["unit"]), match["verb"].lower() != "để lại"))
        elif re.fullmatch(r"Quỹ(?:\s+[\w-]+)+", name) and not re.search(r"\b(?:và|hoặc)\b", name.lower()):
            exists = re.search(
                rf"(?<!\w){re.escape(name)}\s+vẫn tồn tại (?:vào|tại) thời điểm mở thừa kế(?=\s*[.;!?]|$)",
                query, re.IGNORECASE,
            )
            if not exists:
                raise IncompleteLegalFacts(f"{name} còn tồn tại tại thời điểm mở thừa kế")
            candidates.add((name, None, _money_vnd(match["number"], match["unit"]), match["verb"].lower() != "để lại"))

    if len(candidates) != 1:
        raise IncompleteLegalFacts("tên người hưởng và phần tài sản được định đoạt trong di chúc")
    name, share, amount, is_gift = candidates.pop()
    if not name[0].isupper() or name in _NAME_STOP:
        raise IncompleteLegalFacts("tên người hưởng theo di chúc")
    known = [h for h in heirs if h.name.casefold() == name.casefold()]
    if len(known) > 1:
        raise IncompleteLegalFacts(f"người hưởng theo di chúc tên {name}")
    if known:
        beneficiary = known[0]
    else:
        beneficiary = HeirNode(id="will_beneficiary", name=name, relation=HeirRelation.OTHER_WILL_BENEFICIARY)
        heirs.append(beneficiary)
    beneficiary.will_share_fraction = str(share) if share is not None else None
    beneficiary.will_amount_vnd = amount
    beneficiary.is_di_tang_646 = is_gift
    return beneficiary


def _later_order_heirs(query: str) -> List[HeirNode]:
    labels = "|".join(_LATER_HEIR_RELATIONS)
    nodes = []
    for match in re.finditer(
        rf"\b(?P<relation>(?i:{labels}))\b(?:\s+(?P<biological>(?i:ruột)))?"
        rf"(?:\s+(?i:là))?(?:\s+{_PERSON_TITLE}(?P<name>{_PERSON}))?", query,
    ):
        lead = query[:match.start()].lower()
        relation = _LATER_HEIR_RELATIONS[match["relation"].lower()]
        if (
            not match["name"] or match["name"] in _NAME_STOP
            or re.search(r"\b(?:không có|không còn|không phải)\s*$", lead)
            or (relation == HeirRelation.SIBLING and not match["biological"])
        ):
            raise IncompleteLegalFacts("tên và quan hệ của người ở hàng thừa kế thứ hai hoặc thứ ba")
        nodes.append(HeirNode(
            id=f"later_{len(nodes) + 1}",
            name=match["name"],
            relation=relation,
        ))
    return nodes


def _attach_representative_children(groups: Sequence[re.Match[str]], heirs: List[HeirNode]) -> None:
    for group in groups:
        parent = next((h for h in heirs if h.name == group["parent"]), None)
        descendants = _children_from_text(f"{group['count']} con là {group['children']}")
        if parent is None or parent.relation != HeirRelation.CHILD or parent.children:
            raise IncompleteLegalFacts("nhánh cha hoặc mẹ của các cháu hưởng thế vị")
        if re.search(r"\b(?:chết|mất|còn|không|cùng|đã)\b", group["children"], re.IGNORECASE):
            raise IncompleteLegalFacts("các cháu trong nhánh thế vị còn sống tại thời điểm mở thừa kế")
        for child in descendants:
            child.id = f"{parent.id}_{child.id}"
            child.relation = HeirRelation.GRANDCHILD_REPRESENTATION
        parent.children = descendants


def _apply_named_heir_statuses(query: str, heirs: List[HeirNode], deceased: Optional[str]) -> None:
    people = [*heirs, *(child for heir in heirs for child in heir.children)]
    name_index = {person.name.casefold(): person for person in people}
    if len(name_index) != len(people):
        raise IncompleteLegalFacts("tên riêng phân biệt cho từng người thừa kế")
    names = "|".join(re.escape(person.name) for person in people)
    remaining = query
    for status, statement in _STATUS_STATEMENTS.items():
        if not names:
            break
        template = (
            rf"(?:^|[.,;:!?]\s*|\s+(?i:và)\s+|\b(?i:con trai|con gái|con)\s+)"
            rf"{_PERSON_TITLE}(?P<heir>{names})\s+(?i:{statement})"
            r"(?=\s*(?:[.,;!?()]|$))"
        )
        for match in re.finditer(template, remaining):
            person = name_index[match["heir"].casefold()]
            if person.status != HeirStatus.ALIVE or (
                status == HeirStatus.PREDECEASED and (match["deceased"] != deceased or person.name == deceased)
            ):
                raise IncompleteLegalFacts(f"trạng thái của {person.name} khi mở thừa kế")
            if status == HeirStatus.PREDECEASED and person.relation == HeirRelation.CHILD and not person.children:
                raise IncompleteLegalFacts(f"{person.name} có con hưởng thế vị hay không")
            person.status = status
        remaining = re.sub(template, " ", remaining)
    if _STATUS_TERMS.search(remaining) or any(h.children and h.status != HeirStatus.PREDECEASED for h in heirs):
        raise IncompleteLegalFacts("quan hệ và trạng thái pháp lý của từng người thừa kế trong biểu mẫu kiểm chứng")


def extract_inheritance_state_from_query(
    query: str,
    slots_override: Optional[Dict[str, Any]] = None,
) -> InheritanceCaseState:
    """Parse simple Vietnamese exercises, requiring clarification for unsupported relationships."""
    clean_q = _expand_legal_text(query or "")
    low = clean_q.lower()
    overrides = slots_override or {}
    assets = {
        key: _parse_vnd_amount(clean_q, labels)
        for key, labels in {
            "tai_san_chung": r"tài sản chung|ts chung",
            "tai_san_rieng": r"tài sản riêng|ts riêng",
            "no_chung": r"nợ chung",
            "nghia_vu_tai_san": r"nợ riêng|nghĩa vụ nợ|nghĩa vụ tài sản|khoản nợ",
            "mai_tang": r"mai táng|tang lễ",
        }.items()
    }
    for key in ("tai_san_chung", "tai_san_rieng", "nghia_vu_tai_san"):
        if overrides.get(key) is not None:
            try:
                value = Decimal(str(overrides[key]))
                if not value.is_finite() or value < 0 or value != value.to_integral_value():
                    raise ValueError
                assets[key] = int(value)
            except (ArithmeticError, ValueError) as exc:
                raise IncompleteLegalFacts("số tiền ghi đè theo đơn vị đồng") from exc
    if assets["tai_san_chung"] is None and assets["tai_san_rieng"] is None:
        raise IncompleteLegalFacts("số tiền và loại tài sản chung hoặc tài sản riêng")

    for key, label in (
        ("tai_san_chung", "tài sản chung|ts chung"),
        ("tai_san_rieng", "tài sản riêng|ts riêng"),
        ("no_chung", "nợ chung"),
        ("nghia_vu_tai_san", "nợ riêng|nghĩa vụ nợ|nghĩa vụ tài sản|khoản nợ"),
        ("mai_tang", "mai táng|tang lễ"),
    ):
        if assets[key] is None and re.search(rf"\b(?:{label})\b", low) and not re.search(
            rf"\bkhông (?:có )?(?:{label})\b", low
        ):
            raise IncompleteLegalFacts(f"số tiền {label.split('|')[0]}")
    if re.search(r"\bnợ\s+\d+\b", low):
        raise IncompleteLegalFacts("khoản nợ là nợ chung hay nghĩa vụ riêng")

    no_will = bool(re.search(r"\bkhông(?:\s+có|\s+để lại|\s+lập)?\s+di chúc\b", low))
    valid_will = bool(re.search(r"\bdi chúc\s+hợp pháp\b", low))
    if overrides.get("co_di_chuc") is not None:
        valid_will = bool(overrides["co_di_chuc"])
        no_will = not valid_will
    if valid_will == no_will:
        raise IncompleteLegalFacts("người mất có để lại di chúc hợp pháp hay không")

    no_heirs = bool(re.search(
        r"\bkhông (?:có|còn)\s+(?:bất kỳ\s+)?(?:người thừa kế|người thân thích nào thuộc ba hàng thừa kế)\b",
        low,
    ))
    first_order_absence = re.search(
        r"\bkhông (?:có|còn) người (?:thuộc )?hàng thừa kế thứ nhất"
        r"(?P<second>\s+và\s+(?:hàng thừa kế\s+)?thứ hai)?(?=\s*[,.;!?]|$)",
        low,
    )
    second_order_absence = first_order_absence and first_order_absence["second"]
    spouse = None
    for match in re.finditer(rf"(?i:\b(?P<relation>vợ|chồng)\s+(?:là\s+)?(?:bà\s+|ông\s+)?)(?P<name>{_PERSON})", clean_q):
        if match["name"][0].isupper() and match["name"] not in _NAME_STOP:
            spouse = match["name"]
            break

    no_spouse = bool(re.search(r"\b(đã ly hôn|độc thân|không có (?:vợ|chồng))\b", low))
    if overrides.get("co_vo_chong") is False:
        spouse = None
        no_spouse = True
    if no_spouse and spouse:
        raise IncompleteLegalFacts("tình trạng hôn nhân và người phối ngẫu còn sống")
    if spouse is None and not no_spouse and (assets["tai_san_chung"] or assets["no_chung"] or overrides.get("co_vo_chong")):
        raise IncompleteLegalFacts("quan hệ sở hữu tài sản chung và người phối ngẫu khi mở thừa kế")

    heirs: List[HeirNode] = []
    if spouse:
        heirs.append(HeirNode(id="spouse", name=spouse, relation=HeirRelation.SPOUSE))
    for parent, relation in (("mẹ", HeirRelation.MOTHER), ("cha|bố", HeirRelation.FATHER)):
        for match in re.finditer(
            rf"(?i:\b(?:{parent})\s+(?:(?:đẻ|ruột|nuôi)\s+(?:của\s+(?:ông|bà)\s+\w+\s+là\s+|là\s+)?|"
            rf"(?:của\s+(?:ông|bà)\s+\w+\s+)?là\s+)){_PERSON_TITLE}(?P<name>{_PERSON})",
            clean_q,
        ):
            heirs.append(HeirNode(id=f"{relation.value.lower()}_{len(heirs) + 1}", name=match["name"], relation=relation))
    descendant_groups = list(_PARENT_CHILDREN.finditer(clean_q))
    direct_children = _children_from_text(_PARENT_CHILDREN.sub(" ", clean_q))
    heirs.extend(direct_children)
    _attach_representative_children(descendant_groups, heirs)
    named_children = {child.name.casefold() for child in direct_children}
    named_children.update(child.name.casefold() for parent in direct_children for child in parent.children)
    for raw_name in re.findall(rf"(?i:\bcháu\s+)({_PERSON})", clean_q):
        if raw_name.casefold() not in named_children:
            raise IncompleteLegalFacts(f"quan hệ giữa {raw_name} và người để lại di sản")
    later_heirs = _later_order_heirs(clean_q)
    heirs.extend(later_heirs)
    if no_heirs and heirs:
        raise IncompleteLegalFacts("đề vừa có người thừa kế vừa ghi không còn người thừa kế")
    has_statutory_heirs = bool(heirs)
    beneficiary = _add_will_bequest(clean_q, heirs) if valid_will else None
    deceased_names = set(re.findall(
        rf"(?i:\b(?:ông|bà|anh|chị)\s+)(?P<name>{_PERSON})\s+"
        r"(?i:có tài sản|qua đời|(?:đã\s+)?chết)(?!\s+(?i:trước|cùng))",
        clean_q,
    ))
    deceased = next(iter(deceased_names)) if len(deceased_names) == 1 else None
    _apply_named_heir_statuses(clean_q, heirs, deceased)
    if any(h.name == deceased for h in heirs):
        raise IncompleteLegalFacts("người để lại di sản và từng người hưởng di sản")
    def can_inherit(node: HeirNode) -> bool:
        return node.status == HeirStatus.ALIVE or any(c.status == HeirStatus.ALIVE for c in node.children)

    first_order_eligible = any(can_inherit(h) for h in heirs if h.relation in _FIRST_ORDER_RELATIONS)
    second_order_eligible = any(can_inherit(h) for h in later_heirs if h.relation != HeirRelation.UNCLE_AUNT)
    if first_order_absence and first_order_eligible:
        raise IncompleteLegalFacts("đề vừa nêu vừa loại trừ người thừa kế hàng thứ nhất")
    if second_order_absence and second_order_eligible:
        raise IncompleteLegalFacts("đề vừa nêu vừa loại trừ người thừa kế hàng thứ hai")
    if later_heirs and not first_order_eligible and (
        not first_order_absence or (not second_order_eligible and not second_order_absence)
    ):
        raise IncompleteLegalFacts("người thừa kế ở các hàng được ưu tiên trước theo Điều 651")
    if beneficiary and beneficiary.status == HeirStatus.ALIVE and any(
        child.status == HeirStatus.ALIVE and child.age is None for child in direct_children
    ):
        raise IncompleteLegalFacts("tuổi và khả năng lao động của từng người con")
    state = InheritanceCaseState(
        deceased_name=deceased or "Người để lại di sản",
        spouse_name=spouse,
        tai_san_chung_vnd=assets["tai_san_chung"] or 0,
        tai_san_rieng_vnd=assets["tai_san_rieng"] or 0,
        no_chung_vo_chong_vnd=assets["no_chung"] or 0,
        no_rieng_vnd=assets["nghia_vu_tai_san"] or 0,
        chi_phi_mai_tang_vnd=assets["mai_tang"] or 0,
        has_valid_will=valid_will,
        heirs=heirs,
    )
    if not has_statutory_heirs and not no_heirs:
        no_first_order_family = (
            no_spouse and re.search(r"\bkhông có con\b", low)
            and re.search(r"\bcha mẹ đều đã mất\b", low)
        )
        if not (
            no_first_order_family and beneficiary and beneficiary.status == HeirStatus.ALIVE
            and (beneficiary.will_share_fraction == "1" or
                 beneficiary.will_amount_vnd == state.compute_net_estate_fraction())
        ):
            raise IncompleteLegalFacts("danh sách người thừa kế còn sống hoặc xác nhận không có người thừa kế")
    if has_statutory_heirs and not any(can_inherit(h) for h in heirs if h.relation != HeirRelation.OTHER_WILL_BENEFICIARY):
        raise IncompleteLegalFacts("người thừa kế còn đủ điều kiện ở các hàng tiếp theo theo Điều 651")
    return state


def run_inheritance_verification(
    *,
    query: Optional[str] = None,
    slots_override: Optional[Dict[str, Any]] = None,
    case_state: Optional[InheritanceCaseState] = None,
    patches: Optional[Sequence[PatchOperation]] = None,
) -> Dict[str, Any]:
    """Run Inheritance V2 solver and return both V2 structured result and V1-compatible fields."""
    t0 = time.perf_counter()
    clean_q = _expand_legal_text(query or "")
    state = case_state if case_state is not None else extract_inheritance_state_from_query(clean_q, slots_override)
    if patches:
        state = apply_patches(state, patches)
    result = solve_inheritance(state)
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    total_distributed = sum(a.amount_vnd for a in result.allocations) + result.state_escheat_622_vnd
    delta = abs(result.net_estate_vnd - total_distributed)
    solution_lines = [
        f"Di sản ròng: {result.net_estate_vnd:,} đồng",
        "",
        *result.steps,
        "",
        "Bảng phân bổ chi tiết:",
    ]
    for a in result.allocations:
        solution_lines.append(f"- {a.heir_name}: {a.amount_vnd:,} đ (tỷ lệ: {a.exact_fraction})")
    if result.state_escheat_622_vnd:
        solution_lines.append(f"- Phần thuộc về Nhà nước theo Điều 622 BLDS 2015: {result.state_escheat_622_vnd:,} đ.")

    return {
        "normalized_query": clean_q,
        "ast_latency_ms": latency_ms,
        "case_state": state.model_dump(mode="json"),
        "v2_result": result.model_dump(mode="json"),
        "slots": {
            "tai_san_chung": state.tai_san_chung_vnd,
            "tai_san_rieng": state.tai_san_rieng_vnd,
            "nghia_vu_tai_san": state.no_rieng_vnd + state.no_chung_vo_chong_vnd + state.chi_phi_mai_tang_vnd,
            "co_vo_chong": state.spouse_name is not None,
            "co_di_chuc": state.has_valid_will,
            "hang_1_so_nguoi": len(state.heirs),
        },
        "computed_vars": {
            "di_san": result.net_estate_vnd,
            "phan_chia_chi_tiet": {a.heir_name: a.amount_vnd for a in result.allocations},
        },
        "estate_conservation": {
            "net_estate_vnd": result.net_estate_vnd,
            "total_distributed_vnd": total_distributed,
            "state_escheat_622_vnd": result.state_escheat_622_vnd,
            "delta_vnd": delta,
            "is_conserved": result.conservation_verified,
        },
        "solution_text": "\n".join(solution_lines),
    }


def _parse_vn_date(text: str) -> Optional[date]:
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", text)
    if not m:
        return None
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def extract_criminal_age_from_query(
    query: str,
) -> Tuple[CriminalAgeInput, bool, Optional[str], Optional[str]]:
    """Extract the stated age facts and statutory references, without guessed defaults."""
    clean_q = _expand_legal_text(query or "")
    low = clean_q.lower()
    dob_match = re.search(r"\bsinh\s+(?:ngày\s+)?(\d{1,2}[/-]\d{1,2}[/-]\d{4})\b", low)
    dob = _parse_vn_date(dob_match[1]) if dob_match else None
    if dob_match and dob is None:
        raise IncompleteLegalFacts("ngày sinh hợp lệ")
    crime_dates = {
        _parse_vn_date(match[0])
        for match in re.finditer(r"\d{1,2}[/-]\d{1,2}[/-]\d{4}", low)
        if dob_match is None or match.start() != dob_match.start(1)
    }
    if None in crime_dates or len(crime_dates) > 1:
        raise IncompleteLegalFacts("ngày thực hiện hành vi")
    crime_date = next(iter(crime_dates), None)

    birth: Dict[str, Any] = {}
    month = re.search(r"\bsinh\s+tháng\s+(\d{1,2})(?:\s+năm\s+|/)(\d{4})\b", low)
    quarter = re.search(r"\bsinh\s+quý\s+([1-4])\s+năm\s+(\d{4})\b", low)
    half = re.search(r"\bsinh\s+nửa\s+(đầu|cuối)\s+năm\s+(\d{4})\b", low)
    year = re.search(r"\bsinh\s+năm\s+(\d{4})\b", low)
    if dob is not None:
        birth = {"birth_year": dob.year, "birth_month": dob.month, "birth_day": dob.day}
    elif month:
        birth = {"birth_year": int(month[2]), "birth_month": int(month[1])}
    elif quarter:
        birth = {"birth_year": int(quarter[2]), "birth_quarter": int(quarter[1])}
    elif half:
        birth = {"birth_year": int(half[2]), "birth_half": 1 if half[1] == "đầu" else 2}
    elif year:
        birth = {"birth_year": int(year[1])}
    forensic = re.search(r"\bgiám định[^.]{0,50}?(\d{1,2})\s*(?:đến|[-–])\s*(\d{1,2})\s*tuổi\b", low)
    if forensic:
        if birth or int(forensic[2]) < int(forensic[1]):
            raise IncompleteLegalFacts("kết quả xác định tuổi thống nhất")
        birth = {"forensic_age_min": int(forensic[1]), "forensic_age_max": int(forensic[2])}

    # Remove citation scope and a forensic range before looking for one age of the subject.
    age_text = re.sub(r"tội hiếp dâm người dưới 16 tuổi", "", low)
    if forensic:
        age_text = age_text.replace(forensic[0], "")
    explicit_ages = []
    for match in re.finditer(r"(?<![\d.,])(\d{1,2}(?:[.,]\d+)?)\s*tuổi(?:\s+(\d{1,2})\s*tháng)?\b", age_text):
        if re.search(r"\b(?:dưới|đủ|từ)\s+$", age_text[:match.start()]):
            continue
        months = int(match[2] or "0")
        if months >= 12:
            raise IncompleteLegalFacts("số tháng tuổi")
        explicit_ages.append(float(match[1].replace(",", ".")) + months / 12)
    if len(explicit_ages) > 1:
        raise IncompleteLegalFacts("tuổi của người thực hiện hành vi, tách riêng tuổi của người khác")
    explicit_age = explicit_ages[0] if explicit_ages else None
    if not birth and explicit_age is None:
        raise IncompleteLegalFacts("tuổi tại thời điểm thực hiện hành vi hoặc ngày sinh và ngày thực hiện hành vi")
    if "birth_year" in birth and crime_date is None:
        raise IncompleteLegalFacts("ngày thực hiện hành vi để tính tuổi từ ngày sinh")

    art_417_applied = False
    if birth:
        if forensic:
            resolved_age = float(birth["forensic_age_min"])
            art_417_applied = True
        else:
            try:
                age_result = resolve_age_art_417_bltths(crime_date, **birth)
            except (ValueError, OverflowError) as exc:
                raise IncompleteLegalFacts("thông tin sinh và ngày thực hiện hành vi hợp lệ") from exc
            resolved_age = age_result.age_years
            art_417_applied = age_result.art_417_applied
        if explicit_age is not None and abs(explicit_age - resolved_age) >= 1 / 12:
            raise IncompleteLegalFacts("tuổi và ngày sinh mâu thuẫn")

    if re.search(r"\b(?:blhs|bộ luật hình sự)\s+(?:1985|1999)\b", low):
        raise IncompleteLegalFacts("phiên bản điều luật áp dụng trong phạm vi Bộ luật Hình sự 2015")
    article_matches = {
        (int(m["article"]), int(m["clause"]) if m["clause"] else None)
        for m in re.finditer(
            r"(?:khoản\s+(?P<clause>\d{1,2})\s+)?điều\s+(?P<article>\d{1,3})"
            r"\s*(?:bộ luật hình sự|blhs)\b",
            low,
        )
        if int(m["article"]) not in (9, 12)
    }
    articles = {article for article, _ in article_matches}
    clauses = {clause for _, clause in article_matches if clause is not None}
    if len(articles) > 1 or len(clauses) > 1:
        raise IncompleteLegalFacts("một tội danh và một khoản áp dụng")
    offense_article = next(iter(articles), None)
    offense_clause = next(iter(clauses), None)
    offense_name = ART_12_CLAUSE_2_CATALOG[offense_article].official_name if offense_article in ART_12_CLAUSE_2_CATALOG else ""
    if not offense_name:
        clause_match = re.search(
            r"(?:hành vi|phạm tội|thực hiện tội)\s+([^.,;()]+?)(?=\s+(?:theo|thuộc|vào ngày)\b|[.,;()]|$)",
            clean_q,
            flags=re.IGNORECASE,
        )
        offense_name = clause_match[1].strip() if clause_match else clean_q
        _, alias_article = match_art_12_clause_2(offense_name, None, is_intentional=True)
        if offense_article is None and alias_article is not None:
            offense_article = alias_article
            offense_name = ART_12_CLAUSE_2_CATALOG[offense_article].official_name
    if offense_article is None and offense_name == clean_q:
        raise IncompleteLegalFacts("tội danh và điều khoản Bộ luật Hình sự áp dụng")

    severity = next(
        (label for phrase, label in (
            ("đặc biệt nghiêm trọng", CrimeSeverity.EXTREMELY_SERIOUS),
            ("rất nghiêm trọng", CrimeSeverity.VERY_SERIOUS),
            ("ít nghiêm trọng", CrimeSeverity.LESS_SERIOUS),
            ("nghiêm trọng", CrimeSeverity.SERIOUS),
        ) if re.search(rf"\b{phrase}\b", low)),
        None,
    )
    penalty = re.search(r"(?:đến|tối đa|mức cao nhất(?: của)?(?: khung hình phạt)?)\s+(\d{1,2})\s+năm(?:\s+tù)?\b", low)
    max_years = int(penalty[1]) if penalty else None
    if max_years is not None and severity is not None and resolve_crime_severity(None, max_years) != severity:
        raise IncompleteLegalFacts("mức độ tội phạm và mức cao nhất của khung hình phạt mâu thuẫn")

    inp = CriminalAgeInput(
        age_years=explicit_age if not birth else None,
        offense_date=crime_date,
        offense_name=offense_name,
        offense_article_blhs=offense_article,
        offense_clause_blhs=offense_clause,
        max_penalty_years=max_years,
        severity=severity,
        is_intentional="vô ý" not in low,
        **birth,
    )
    return inp, art_417_applied, dob.isoformat() if dob else None, crime_date.isoformat() if crime_date else None


def run_criminal_age_verification(
    *,
    query: Optional[str] = None,
    structured_input: Optional[CriminalAgeInput] = None,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run Criminal Age V2 solver and return V2 + V1-compatible fields."""
    clean_q = _expand_legal_text(query or "")
    dob_iso: Optional[str] = None
    crime_iso: Optional[str] = None
    art_417 = False
    penalty = None
    if structured_input is not None:
        inp = structured_input
    else:
        inp, art_417, dob_iso, crime_iso = extract_criminal_age_from_query(clean_q)

        if inp.offense_clause_blhs is None and inp.max_penalty_years is None and inp.severity is None:
            # Both completed-offense penalty brackets for Article 123 meet the Article 12 threshold.
            if inp.offense_article_blhs != 123 or "chuẩn bị" in clean_q.lower():
                raise IncompleteLegalFacts("khoản hoặc mức cao nhất của khung hình phạt áp dụng")
        if inp.offense_article_blhs is not None:
            penalty = resolve_penalty_from_corpus(
                inp.model_copy(update={"severity": None, "max_penalty_years": None}), db_path=db_path
            )
            if inp.offense_clause_blhs is not None and penalty.clause_number != inp.offense_clause_blhs:
                raise IncompleteLegalFacts("khoản áp dụng có thể xác nhận trong kho căn cứ")
            if inp.offense_clause_blhs is not None and penalty.max_penalty_years is not None:
                if inp.max_penalty_years is not None and inp.max_penalty_years != penalty.max_penalty_years:
                    raise IncompleteLegalFacts("mức cao nhất của khung hình phạt khớp với khoản đã nêu")
                if inp.severity is not None and resolve_crime_severity(None, penalty.max_penalty_years) != inp.severity:
                    raise IncompleteLegalFacts("mức độ tội phạm khớp với khoản đã nêu")
    res = solve_criminal_age(inp, art_417_applied=art_417, db_penalty=penalty, db_path=db_path)
    catalog_labels = [
        f"Điều {art} ({entry.official_name})" for art, entry in sorted(ART_12_CLAUSE_2_CATALOG.items())
    ]
    return {
        "normalized_query": clean_q,
        "extracted_dob": dob_iso,
        "extracted_crime_date": crime_iso,
        "age_str": f"{res.age_years} tuổi",
        "age_years": res.age_years,
        "age_months": int(round(res.age_years * 12)),
        "severity": res.severity_resolved.value,
        "is_liable": res.liable_for_criminal_responsibility,
        "conclusion": "PHẢI chịu trách nhiệm hình sự" if res.liable_for_criminal_responsibility else "KHÔNG phải chịu trách nhiệm hình sự",
        "citation": "; ".join(res.applicable_articles),
        "in_art_12_clause_2_catalog": res.in_art_12_clause_2_catalog,
        "art_417_applied": res.art_417_applied,
        "applicable_articles": res.applicable_articles,
        "clause_2_article_12_catalog": catalog_labels,
        "solution_text": res.reasoning_summary,
        "v2_result": res.model_dump(mode="json"),
    }


def _render_inheritance(data: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    outcome = data["v2_result"]
    steps = {}
    for step in outcome["steps"]:
        match = re.match(r"Bước ([1-5]) \([^)]*\): (.*)", step)
        if match:
            steps[int(match[1])] = match[2]
    sections = (
        ("Di sản ròng", steps.get(1, "")),
        ("Suất thừa kế theo luật", steps.get(2, "")),
        ("Kỷ phần bắt buộc", steps.get(4, "Di sản ròng bằng 0 đồng nên không phát sinh kỷ phần.")),
        ("Phân chia theo di chúc", steps.get(3, "Di sản ròng bằng 0 đồng nên không phát sinh phân chia.")),
        ("Tổng kết", steps.get(5, "Tổng phân bổ: 0 đồng.")),
    )
    arithmetic_steps = [f"Bước {i}. {title}: {description}" for i, (title, description) in enumerate(sections, 1)]
    rows = outcome["allocations"]
    lines = [f"**{step.partition(':')[0]}:**{step.partition(':')[2]}" for step in arithmetic_steps]
    lines.extend(f"- {row['heir_name']}: {row['amount_vnd']:,} đồng ({row['exact_fraction']} di sản)." for row in rows)
    if outcome["state_escheat_622_vnd"]:
        lines.append(f"- Thuộc về Nhà nước theo Điều 622 BLDS 2015: {outcome['state_escheat_622_vnd']:,} đồng.")
    citations = outcome["citations"]
    lines.append("**Căn cứ:** " + "; ".join(citations) + ".")
    return "\n\n".join(lines), {
        "mode": ArchetypeMode.CIVIL_INHERIT.value,
        "status": "VERIFIED",
        "verdict": f"Di sản ròng: {outcome['net_estate_vnd']:,} đồng",
        "arithmetic_steps": arithmetic_steps,
        "structured_table": rows,
        "state_escheat_622_vnd": outcome["state_escheat_622_vnd"],
        "citations": citations,
    }


_SEVERITY_VI = {
    "LESS_SERIOUS": "ít nghiêm trọng",
    "SERIOUS": "nghiêm trọng",
    "VERY_SERIOUS": "rất nghiêm trọng",
    "EXTREMELY_SERIOUS": "đặc biệt nghiêm trọng",
}


def _render_criminal_age(data: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    outcome = data["v2_result"]
    severity = _SEVERITY_VI[outcome["severity_resolved"]]
    citations = outcome["applicable_articles"]
    age_fact = f"{outcome['age_years']:g} tuổi tại thời điểm thực hiện hành vi."
    if outcome["art_417_applied"]:
        age_fact += f" {outcome['art_417_rule']}."
    lines = [
        f"**Tuổi:** {age_fact}",
        f"**Phân loại theo Điều 9 BLHS 2015:** Tội phạm {severity}.",
        f"**Đối chiếu Điều 12 BLHS 2015:** {outcome['reasoning_summary']}",
        "**Căn cứ:** " + "; ".join(citations) + ".",
    ]
    return "\n\n".join(lines), {
        "mode": ArchetypeMode.CRIMINAL_AGE.value,
        "status": "VERIFIED",
        "subject_name": outcome["subject_name"],
        "age_years": outcome["age_years"],
        "verdict": data["conclusion"],
        "liable_for_criminal_responsibility": outcome["liable_for_criminal_responsibility"],
        "severity_resolved": outcome["severity_resolved"],
        "in_art_12_clause_2_catalog": outcome["in_art_12_clause_2_catalog"],
        "art_417_applied": outcome["art_417_applied"],
        "applicable_articles": citations,
        "structured_table": [{
            "subject_name": outcome["subject_name"],
            "age_years": outcome["age_years"],
            "severity_resolved": outcome["severity_resolved"],
            "in_art_12_clause_2_catalog": outcome["in_art_12_clause_2_catalog"],
            "art_417_applied": outcome["art_417_applied"],
            "liable_for_criminal_responsibility": outcome["liable_for_criminal_responsibility"],
        }],
        "citations": citations,
    }


# Reviewed against the signed statutes in data/canonical_2026/source_audit_2026-12-09.json.
# Pin the title and exact clause so an edited or older snapshot requires another review.
_REVIEWED_CRIMINAL_NORMS = {
    (134, 1): "b4f8d9c493ab031d65f3cb1b88a660ad059690f9fb770b392e3960b83ca77bfe",
    (173, 1): "c7bee7b8a9d1a94ce8f978377965ce9042e55345d5b0c7426e381aa1bd34f21c",
    (174, 1): "3a235d47e2194ec8b8ef9d29f3b69d473d6b0bda28b4cd84ecbe73a85e549502",
}


def _render_criminal_norm(
    query: str, evidence: Sequence[RetrievedDoc],
) -> Optional[SymbolicReply]:
    """Explain a single criminal provision when the scoped text has an explicit sanction."""
    citations = parse_legal_query(query, mode=ArchetypeMode.QPPL_STRUCTURE).citations
    if len(citations) != 1:
        return None
    citation = citations[0]
    if citation.law_code != "BLHS2015":
        return None
    normalized = normalize_for_search(query)
    if re.search(r"\b(?:ban goc|ban cu|ban truoc|truoc (?:ngay|nam|khi|sua doi)|tai thoi diem)\b", normalized):
        raise IncompleteLegalFacts("văn bản và nguyên văn điều khoản ở thời điểm cần phân tích")
    if re.search(r"\bdiem [a-z] (?:cua )?khoan\b", normalized):
        raise IncompleteLegalFacts("nguyên văn điểm cần phân tích để xác định đúng phạm vi")
    if citation.clause_number is None or re.search(
        r"\b(?:va (?:phan tich|giai thich|xac dinh|so sanh|doi chieu|cho biet|neu)|hinh phat bo sung)\b",
        normalized,
    ):
        return None
    reviewed_sha = _REVIEWED_CRIMINAL_NORMS.get((citation.article_number, citation.clause_number))
    if reviewed_sha is None:
        return None
    document = next((doc for doc in evidence if (
        doc.exact_match and doc.is_active and doc.law_code == citation.law_code
        and doc.article_number == citation.article_number
    )), None)
    if document is None or sha256(f"{document.title}\n{document.content}".encode("utf-8")).hexdigest() != reviewed_sha:
        return None

    lead, _, conditions = document.content.partition("\n")
    parts = re.fullmatch(
        rf"Khoản {citation.clause_number}\. (Người nào .+?),? thì bị (phạt .+)[.:]",
        lead,
    )
    title = re.fullmatch(rf"Điều {citation.article_number}\. Tội (.+)", document.title)
    if parts is None or title is None:
        return None
    assumption, sanction = parts.groups()
    if "trường hợp luật định" in assumption:
        return None
    if conditions:
        if not lead.endswith(":") or not all(
            re.match(r"[a-zđ]\) ", line) for line in conditions.splitlines() if line.strip()
        ):
            return None
        assumption = assumption + ":\n\n" + "\n".join(
            f"- {line}" for line in conditions.splitlines() if line.strip()
        )
    elif lead.endswith(":"):
        return None
    else:
        assumption += "."

    reference = f"Khoản {citation.clause_number} Điều {citation.article_number} BLHS 2015"
    answer = "\n\n".join((
        f"**Giả định**\n\n{assumption}",
        f"**Quy định (ngầm định)**\n\nCấm {title.group(1)} trong các trường hợp nêu ở phần giả định.",
        f"**Chế tài**\n\n{sanction[0].upper()}{sanction[1:]}.",
        f"**Căn cứ:** {reference}.",
    ))
    return SymbolicReply(source="symbolic", answer=answer, anchor={
        "mode": ArchetypeMode.QPPL_STRUCTURE.value,
        "status": "VERIFIED",
        "verdict": f"Phân tích theo văn bản của {reference}.",
        "citations": [reference],
    })


def resolve_symbolic_reply(
    mode: ArchetypeMode,
    query: str,
    *,
    db_path: Optional[Path] = None,
    evidence: Sequence[RetrievedDoc] = (),
) -> Optional[SymbolicReply]:
    """Return a deterministic solution or request the missing facts for solver modes."""
    try:
        if mode == ArchetypeMode.CIVIL_INHERIT:
            answer, anchor = _render_inheritance(run_inheritance_verification(query=query))
        elif mode == ArchetypeMode.CRIMINAL_AGE:
            answer, anchor = _render_criminal_age(run_criminal_age_verification(query=query, db_path=db_path))
        elif mode == ArchetypeMode.QPPL_STRUCTURE:
            return _render_criminal_norm(query, evidence)
        else:
            return None
        return SymbolicReply(source="symbolic", answer=answer, anchor=anchor)
    except IncompleteLegalFacts as exc:
        return SymbolicReply(source="clarification", answer=str(exc), missing_fields=exc.fields)
    except ValueError:
        missing = IncompleteLegalFacts("dữ kiện về người, thời điểm và căn cứ trong biểu mẫu kiểm chứng")
        return SymbolicReply(source="clarification", answer=str(missing), missing_fields=missing.fields)


def build_symbolic_anchor(
    mode: ArchetypeMode,
    query: str,
    *,
    db_path: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    """Return a verified arithmetic anchor for callers that only need the prompt payload."""
    reply = resolve_symbolic_reply(mode, query, db_path=db_path)
    return reply.anchor if reply else None


# Explicit claim in the audited incident: no entitlement for a surviving spouse solely because
# the will excludes them. Phrase match is limited to direct assertions and skips quoted cases.
_ART_644_SPOUSE_CONTRADICTION = re.compile(
    r"^(?:(?:theo|can cu) )?dieu 644 (?:blds 2015|bo luat dan su 2015) "
    r"(?:vo|chong|vo chong) (?:bi )?mat toan bo quyen thua ke neu di chuc khong cho huong$"
)


_TWO_WITNESSES = re.compile(r"\b(?:it nhat|toi thieu) (?:0?2|hai) nguoi lam chung\b")
_FIVE_WORKING_DAYS = re.compile(r"\b(?:0?5|nam) ngay lam viec\b")
_ORAL_WILL_CONFIRMATION = re.compile(r"\b(?:cong chung|chung thuc)\b")
_CALENDAR_DAY_LIMIT = re.compile(
    r"\b(?:0?5|nam) ngay (?:theo lich|duong lich|lien tuc|ke ca ngay nghi)\b"
)


def _oral_will_verdict(query: str) -> Optional[tuple[str, str]]:
    """Recognize scoped witness or deadline statements and explain the rule for a repair."""
    if (
        _CALENDAR_DAY_LIMIT.search(query)
        and _ORAL_WILL_CONFIRMATION.search(query)
        and not _FIVE_WORKING_DAYS.search(query)
        and not re.search(r"\b(?:khong|chua|phan biet|so sanh)\b", query)
    ):
        return "sai", "Đối chiếu 05 ngày làm việc trong khoản 5 Điều 630 BLDS với số ngày theo lịch trong đề."
    if (
        not _TWO_WITNESSES.search(query)
        or not re.search(r"\bngay (?:sau|lap tuc)\b[^.!?]{0,125}\bghi (?:chep|lai)\b", query)
        or not re.search(r"\b(?:ky ten|diem chi)\b", query)
        or re.search(r"\b(?:cong chung|chung thuc|khong|chua|chi mot|duoi|hai lan)\b", query)
    ):
        return None
    if re.search(r"\bchi (?:duoc coi la )?hop phap neu\b", query):
        return (
            "dung",
            "Cụm “chỉ hợp pháp nếu” nêu điều kiện cần. Kiểm tra điều kiện về người làm chứng "
            "theo khoản 5 Điều 630 BLDS. Nêu riêng yêu cầu xác nhận trong 05 ngày làm việc vì điều kiện cần "
            "vẫn đúng khi điều luật còn đặt ra điều kiện khác.",
        )
    if re.search(r"\bchi can\b", query):
        return (
            "sai",
            "Cụm “chỉ cần” khẳng định điều kiện đủ. Khoản 5 Điều 630 BLDS còn yêu cầu xác nhận "
            "chữ ký hoặc điểm chỉ của người làm chứng trong 05 ngày làm việc.",
        )
    return None


def _applies_opposite_injury_article(text: str, article: int) -> bool:
    """Detect an express application of the competing provision to the case."""
    applies = re.compile(
        rf"\b(?:ap dung|cau thanh|pham toi|bi truy cuu|dinh toi)\b.{{0,110}}\bdieu {article}\b"
    )
    for sentence in re.split(r"[\n.!?;]", text):
        normalized = normalize_for_search(sentence)
        if re.search(r"\b(?:khong|neu|so sanh|phan biet|vi du)\b", normalized):
            continue
        if applies.search(normalized):
            return True
    return False


def _grounding_issue(
    parsed: ParsedQuery, text: str, verified_refs: set[tuple[Optional[str], Optional[int]]]
) -> tuple[Optional[str], bool]:
    articles = injury_articles(parsed)
    if articles:
        primary = articles[0]
        opposite = 138 if primary == 134 else 134
        contradiction = _applies_opposite_injury_article(text, opposite)
        if contradiction or not any(article_id == f"BLHS2015_D{primary}" for article_id, _ in verified_refs):
            return f"Đối chiếu dấu hiệu lỗi trong đề với Điều {primary} BLHS và nêu căn cứ đó.", contradiction
    if parsed.mode != ArchetypeMode.TRUE_FALSE or not is_oral_will_question(parsed):
        return None, False
    rule = _oral_will_verdict(parsed.normalized_ascii)
    if rule is None:
        return None, False
    expected, repair_instruction = rule
    answer = normalize_for_search(text)
    verdict = re.match(r"\W*(?:ket luan\W+)?(dung|sai)\b", answer)
    if verdict is not None and verdict.group(1) != expected:
        return repair_instruction, True
    if verdict is None or ("BLDS2015_D630", 5) not in verified_refs:
        return "Nêu kết luận đúng hoặc sai và dẫn khoản 5 Điều 630 BLDS.", False
    if not _FIVE_WORKING_DAYS.search(answer) or not _ORAL_WILL_CONFIRMATION.search(answer):
        return (
            "Nêu điều kiện về người làm chứng và xác nhận chữ ký hoặc điểm chỉ của họ "
            "trong 05 ngày làm việc theo khoản 5 Điều 630 BLDS.", False
        )
    return None, False


def audit_citations_against_corpus(
    text: str,
    store: CorpusStore,
    *,
    allowed_doc_ids: Optional[set[str]] = None,
    allow_corpus_expansion: bool = False,
    query: Optional[str] = None,
    mode: ArchetypeMode = ArchetypeMode.AUTO,
) -> Dict[str, Any]:
    """Verify citations and check supported topic rules when a question is supplied."""
    parsed = parse_legal_query(text or "")
    citations: List[Dict[str, Any]] = []
    verified_labels: List[str] = []
    unverified_labels: List[str] = []
    expanded_docs: List[Any] = []
    seen_expanded_ids: set[str] = set()
    expanded_count = 0
    for cit in parsed.citations:
        label = cit.label()
        corpus_hits = []
        reason = "UNRESOLVED_LAW"
        if cit.law_code is not None or (allowed_doc_ids is not None and not parsed.out_of_corpus_law_mentioned):
            corpus_hits = store.exact_article_lookup(
                cit.law_code, cit.article_number, clause_number=cit.clause_number
            )
            reason = "MISSING_IN_CORPUS" if not corpus_hits else "OUTSIDE_CONTEXT"
        hits = corpus_hits if allowed_doc_ids is None else [
            hit for hit in corpus_hits if hit.doc_id in allowed_doc_ids
        ]
        if len(hits) > 1:
            reason = "AMBIGUOUS_REFERENCE"
        hit = hits[0] if len(hits) == 1 else None
        is_expanded = False
        if (
            hit is None
            and allow_corpus_expansion
            and allowed_doc_ids is not None
            and len(corpus_hits) == 1
            and corpus_hits[0].is_active
            and not parsed.out_of_corpus_law_mentioned
            and not parsed.historical_laws
        ):
            hit = corpus_hits[0]
            is_expanded = True
            expanded_count += 1
            if hit.doc_id not in seen_expanded_ids:
                expanded_docs.append(hit)
                seen_expanded_ids.add(hit.doc_id)

        if hit is not None:
            verified_labels.append(label)
        else:
            unverified_labels.append(label)
        cit_status = (
            "CORPUS_VERIFIED_EXPANDED"
            if is_expanded
            else ("REFERENCE_EXISTS" if hit is not None else "UNSUPPORTED_REFERENCE")
        )
        cit_reason = "EXPANDED_FROM_CORPUS" if is_expanded else (None if hit is not None else reason)
        citations.append({
            "label": label,
            "status": cit_status,
            "reason": cit_reason,
            "verified": hit is not None,
            "is_verified": hit is not None,
            "raw_text": cit.raw_match or label,
            "details": (
                "Xác thực bổ sung từ kho pháp điển đang hoạt động."
                if is_expanded
                else (
                    "Đối chiếu mã điều, khoản và phạm vi nguồn."
                    if hit is not None
                    else "Không xác định được một căn cứ đang hoạt động trong phạm vi nguồn."
                )
            ),
            "law_code": hit.law_code if hit is not None else cit.law_code,
            "article_id": hit.doc_id if hit is not None else None,
            "article_number": cit.article_number,
            "clause_number": cit.clause_number,
        })

    checked = len(citations)
    verified = len(verified_labels)
    active_644 = any(citation["article_id"] == "BLDS2015_D644" for citation in citations)
    contradiction = active_644 and any(
        _ART_644_SPOUSE_CONTRADICTION.fullmatch(normalize_for_search(sentence))
        for sentence in re.split(r"[\n.!?]", text)
        if not re.search(r'["“”]', sentence)
        and (":" in sentence or re.match(r"^\s*(?:theo|căn cứ)\s+", sentence, re.IGNORECASE))
    )
    grounding_issue, topic_contradiction = (
        _grounding_issue(
            parse_legal_query(query, mode=mode),
            text,
            {(cit["article_id"], cit["clause_number"]) for cit in citations if cit["verified"]},
        )
        if query else (None, False)
    )
    if not checked:
        status = "NO_CITATIONS"
    elif verified != checked:
        status = "UNSUPPORTED_REFERENCE"
    else:
        status = "REFERENCE_EXISTS"
    return {
        "original_text": text or "",
        "audited_text": text or "",
        "was_modified": False,
        "expanded_docs": expanded_docs,
        "guardrail": {
            "status": status,
            "claim_entailment": "CONTRADICTED" if contradiction or topic_contradiction else "NOT_CHECKED",
            **({"grounding_issue": grounding_issue} if grounding_issue else {}),
            "total_citations": checked,
            "verified_count": verified,
            "expanded_count": expanded_count,
            "precision": round(verified / checked, 4) if checked else None,
            "citations": citations,
            "verified_citations": verified_labels,
            "unverified_citations": unverified_labels,
        },
        "audit_meta": {
            "corpus_sha256": store.corpus_sha256,
            "mode": "non_destructive_v2",
        },
    }
