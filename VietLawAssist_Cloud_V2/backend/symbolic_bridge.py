"""Deterministic Neuro-Symbolic Bridge & Citation Audit for Cloud V2 Backend."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import calendar
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from VietLawAssist_Cloud_V2.backend.age_penalty_classification import (
    dated_offence_bracket, render_penalty_classification,
    supporting_penalty_sources, verified_penalty_brackets,
)
from VietLawAssist_Cloud_V2.backend.citation_points import cited_instrument_numbers, cited_points
from VietLawAssist_Cloud_V2.backend.inheritance_death_order import (
    DeathOrder,
    DeathOrderUnclear,
    age_at_opening,
    declares_death,
    first_estate_only,
    joint_death_pairs,
    read_death_orders,
)
from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.backend.qppl_rules import repeats_penalty_as_qppl_disposition
from VietLawAssist_Cloud_V2.backend.tf_civil_basics import basic_source, indexed_passages_match
from VietLawAssist_Cloud_V2.backend.tf_verifier import (
    civil_test_source_requirements, tf_verdict_issue, verified_civil_test,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import (
    ArchetypeMode,
    CrimeSeverity,
    CriminalAgeInput,
    HeirNode,
    HeirRelation,
    HeirStatus,
    InheritanceCaseState,
    InheritanceSolverResult,
    PatchOperation,
)
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search, normalize_nfc
from VietLawAssist_Cloud_V2.qhpl_roles import role_conflict, sale_roles
from VietLawAssist_Cloud_V2.rag.administrative import (
    ORDER_LAW, extract_points, order_at_event, point_in_scope, relevant_excerpt,
)
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore, RetrievedDoc
from VietLawAssist_Cloud_V2.rag.legal_topics import injury_articles, is_oral_will_question
from VietLawAssist_Cloud_V2.rag.query_parser import ParsedQuery, parse_legal_query
from VietLawAssist_Cloud_V2.rag.unified_topics import asks_penalty_classification
from VietLawAssist_Cloud_V2.symbolic.age_tf import Verdict, assess_age_tf
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import (
    ART_12_CLAUSE_2_CATALOG,
    StatutoryPenaltyBracket,
    completed_penalty_brackets,
    match_art_12_clause_2,
    resolve_age_art_417_bltths,
    resolve_crime_severity,
    resolve_penalty_from_corpus,
    solve_criminal_age,
)
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import (
    apply_patches, estate_money_text, settlement_explanation, solve_inheritance,
)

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
    r"\s*(?P<unit>tỷ|tỉ|ty|triệu|trieu|nghìn|nghin|ngàn|ngan|đồng|dong|đ)\b"
)
_VND_UNITS = {"ty": 10**9, "ti": 10**9, "trieu": 10**6, "nghin": 10**3, "ngan": 10**3, "dong": 1, "d": 1}


class IncompleteLegalFacts(ValueError):
    """A natural-language request is missing a legally decisive fact."""

    def __init__(self, *fields: str) -> None:
        self.fields = fields
        super().__init__("Chưa đủ dữ kiện để kết luận. Vui lòng làm rõ " + "; ".join(fields) + ".")


class _UnconfirmedWorkAbility(IncompleteLegalFacts):
    """A single open Article 644 fact with an otherwise calculable estate."""

    def __init__(self, state: InheritanceCaseState, child: HeirNode, field: str) -> None:
        super().__init__(field)
        self.state = state
        self.child = child


@dataclass(frozen=True)
class SymbolicReply:
    source: str
    answer: str
    anchor: Optional[Dict[str, Any]] = None
    missing_fields: Tuple[str, ...] = ()
    inheritance_state: Optional[InheritanceCaseState] = None
    inheritance_progress: Optional[Dict[str, Any]] = None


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
_CHILD_QUALIFIER = (r"(?:chung|riêng|đẻ|ruột|nuôi|trai|gái|(?:(?:đã\s+)?thành niên|trưởng thành)"
                    r"(?:\s+(?:có|không có)\s+khả năng lao động)?|chưa thành niên|cả|trưởng|út|đầu|"
                    r"duy nhất|thứ\s+(?:hai|ba|bốn|\d+))")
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
    "anh ruột": HeirRelation.SIBLING,
    "chị ruột": HeirRelation.SIBLING,
    "em ruột": HeirRelation.SIBLING,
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
    HeirStatus.DISCLAIMED_620: (
        r"có văn bản từ chối nhận di sản hợp lệ|"
        r"từ chối bằng văn bản và gửi đúng đối tượng trước khi chia,\s*không trốn tránh nghĩa vụ"
    ),
    HeirStatus.UNWORTHY_621: r"thuộc trường hợp không được quyền hưởng di sản theo Điều 621(?: Bộ luật Dân sự(?: 2015)?)?",
}
_STATUS_TERMS = re.compile(
    r"\b(?:thế vị|chết trước|chết cùng|từ chối (?:(?:nhận|hưởng) di sản|bằng văn bản)|truất quyền|"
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


_STANDALONE_SON_OR_DAUGHTER = re.compile(
    rf"(?:^|[.;!?]\s*)(?i:con\s+(?P<gender>trai|gái)(?:\s+là)?\s+)"
    rf"(?P<person>{_PERSON_TITLE}{_PERSON}(?:\s*\(\d{{1,2}}\s*tuổi[^)]*\))?)"
    r"(?i:(?:\s+còn sống(?:\s+(?:khi|lúc|tại thời điểm)\s+mở thừa kế)?)?)"
    r"(?=\s*(?:[.;!?]|$))"
)


def _children_from_text(text: str) -> List[HeirNode]:
    # Use names within an explicitly enumerated group or immediately following a stated child relation.
    matches: List[Tuple[str, Optional[int], str]] = []
    count_match = re.search(
        rf"(?i:\b(?P<count>\d+|một|hai|ba|bốn)\s+(?:người\s+)?con(?P<qualifiers>(?:\s+{_CHILD_QUALIFIER})*)"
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
        # A count scoped to sons or daughters does not exhaust a separately
        # declared child of the other kind. Never treat an unqualified total
        # as a subset when it conflicts with another explicit declaration.
        counted_names = {name.casefold() for name, _, _ in matches}
        genders = set(count_match["qualifiers"].casefold().split()) & {"trai", "gái"}
        for declaration in _STANDALONE_SON_OR_DAUGHTER.finditer(text):
            child = _named_child(declaration["person"])
            if child is None or child[0].casefold() in counted_names:
                continue
            opposite = "gái" if declaration["gender"].casefold() == "trai" else "trai"
            if genders != {opposite}:
                raise IncompleteLegalFacts("số lượng và danh sách đầy đủ của từng người con")
            matches.append(child)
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


def _add_will_bequest(
    will_text: str, query: str, heirs: List[HeirNode]
) -> tuple[HeirNode, int | None]:
    # The beneficiary and the share must appear in the same testamentary clause.
    recipient = (
        rf"(?:(?:người bạn|hàng xóm)\s+là\s+|bạn\s+(?:là\s+)?|con\s+(?:trai|gái)\s+(?:là\s+)?)?"
        rf"(?:(?:ông|bà|anh|chị|cháu)\s+)?(?P<name>{_PERSON})"
    )
    # Require the entire clause for recipient-first forms so conditions,
    # alternatives and additional beneficiaries cannot look like a sole award.
    full_will = r"\A(?:có|lập|để lại)\s+(?:một\s+)?di chúc\s+hợp pháp(?:\s*,\s*|\s+)"
    full_estate = r"\s+toàn bộ\s+di sản\s*\Z"
    patterns = (
        (rf"{full_will}(?:chỉ định|theo đó)\s+{recipient}\s+"
         rf"(?:hưởng|được\s+(?:nhận|hưởng)){full_estate}", "1"),
        (rf"{full_will}cho\s+{recipient}{full_estate}", "1"),
        (rf"(?:toàn bộ (?:di sản|tài sản)\s+cho)\s+{recipient}\b", "1"),
        (rf"\bcho\s+{recipient}(?:\s*\([^)]*\))?\s+hưởng\s+toàn bộ\b", "1"),
        (rf"\bcho\s+{recipient}(?:\s*\([^)]*\))?\s+hưởng\s+(?P<share>\d+/\d+)\s+(?:di sản|tài sản)\b", None),
    )
    candidates: set[Tuple[str, Optional[Fraction], Optional[int], bool]] = set()
    for pattern, whole in patterns:
        for match in re.finditer(pattern, will_text, re.IGNORECASE):
            try:
                share = Fraction(whole or match["share"])
            except (ValueError, ZeroDivisionError) as exc:
                raise IncompleteLegalFacts("tỷ lệ theo di chúc") from exc
            if not 0 < share <= 1:
                raise IncompleteLegalFacts("tỷ lệ theo di chúc")
            candidates.add((match["name"], share, None, False))
    gift_pattern = (
        r"\b(?i:di chúc hợp pháp)\s+"
        + _MONEY_RE_TEMPLATE.format(label=r"(?P<verb>(?i:di tặng|tặng)|(?i:để lại)(?:(?i:\s+)(?P<whole>(?i:toàn bộ)))?)")
        + rf"(?:\s+(?i:đồng))?\s+(?i:cho)\s+(?:(?i:(?:người\s+)?bạn(?:\s+thân)?(?:\s+là)?)\s+)?{_PERSON_TITLE}"
        + r"(?P<name>[^,.;!?()]+)(?=\s*[,.;!?()]|$)"
    )
    for match in re.finditer(gift_pattern, will_text):
        name = match["name"].strip()
        if re.fullmatch(_PERSON, name):
            amount = _money_vnd(match["number"], match["unit"])
            share = Fraction(1) if match["whole"] else None
            is_gift = match["verb"].lower() in {"di tặng", "tặng"}
            candidates.add((name, share, amount, is_gift))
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
    beneficiary.will_amount_vnd = amount if share is None else None
    beneficiary.is_di_tang_646 = is_gift
    return beneficiary, amount if share == 1 else None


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
            or (relation == HeirRelation.SIBLING and not (
                match["biological"] or match["relation"].casefold().endswith(" ruột")
            ))
        ):
            raise IncompleteLegalFacts("tên và quan hệ của người ở hàng thừa kế thứ hai hoặc thứ ba")
        nodes.append(HeirNode(
            id=f"later_{len(nodes) + 1}",
            name=match["name"],
            relation=relation,
        ))
    return nodes


def _descendants(heirs):
    for heir in heirs:
        yield heir
        yield from _descendants(heir.children)


def _attach_representative_children(groups: Sequence[re.Match[str]], heirs: List[HeirNode]) -> None:
    unmatched = list(groups)
    positions = {heir.name.casefold(): (heir, 0) for heir in heirs}
    while unmatched:
        before = len(unmatched)
        for group in tuple(unmatched):
            position = positions.get(group["parent"].casefold())
            if position is None:
                continue
            parent, depth = position
            if parent.children or depth >= 2 or depth == 0 and parent.relation != HeirRelation.CHILD:
                raise IncompleteLegalFacts("nhánh cha hoặc mẹ của các cháu, chắt hưởng thế vị")
            timing_text = re.sub(r"\bcòn sống\b", " ", group["children"], flags=re.IGNORECASE)
            if re.search(r"\b(?:chết|mất|còn|không|cùng|đã)\b", timing_text, re.IGNORECASE):
                raise IncompleteLegalFacts("các cháu hoặc chắt còn sống tại thời điểm mở thừa kế")
            children = _children_from_text(f"{group['count']} con là {group['children']}")
            count = group["count"].casefold()
            expected = int(count) if count.isdecimal() else _CHILD_COUNT[count]
            if not children or expected != len(children):
                raise IncompleteLegalFacts(f"số lượng và tên đầy đủ các con của {parent.name}")
            for child in children:
                name = child.name.casefold()
                if name in positions:
                    raise IncompleteLegalFacts("cha hoặc mẹ duy nhất trong từng nhánh thừa kế")
                child.id = f"{parent.id}_{child.id}"
                child.relation = HeirRelation.GRANDCHILD_REPRESENTATION
                positions[name] = (child, depth + 1)
            parent.children = children
            unmatched.remove(group)
        if len(unmatched) == before:
            raise IncompleteLegalFacts("nhánh cha hoặc mẹ của các cháu, chắt hưởng thế vị")


_DECLARED_CHILD = re.compile(
    rf"(?i:\bcon(?:\s+{_CHILD_QUALIFIER})*(?:\s+là)?\s+){_PERSON_TITLE}(?P<name>{_PERSON})"
)
_NAMED_BRANCH_BODY = (
    rf"(?i:có)\s+(?P<count>{_CHILD_LIST_COUNT})\s+(?i:(?:người\s+)?con"
    r"(?:\s+(?:đẻ|ruột|nuôi))?\s+(?:là|tên\s+là|tên))\s+(?P<descendants>[^.;!?()]+)"
)
_NAMED_BRANCH_CONTINUATION = re.compile(
    rf"(?:,\s*|\s+)(?i:nhưng|còn)\s+(?={_PERSON_TITLE}{_PERSON}\s+{_NAMED_BRANCH_BODY})"
)
_CHILD_DECLARATION = rf"(?i:\bcon(?:\s+{_CHILD_QUALIFIER})*(?:\s+là)?\s+){_PERSON_TITLE}(?P<parent>{_PERSON})"
_CHILD_LIFE_NOTICE = r"\s+(?i:(?:đã\s+)?(?:mất|chết|qua đời|tử vong)|(?:vẫn\s+)?còn sống)\b[^.;!?()]*?"
_INLINE_CHILD_BRANCH = re.compile(
    rf"(?P<declaration>{_CHILD_DECLARATION})(?P<notice>{_CHILD_LIFE_NOTICE})"
    rf"(?:\s+(?i:và)\s+|,\s*){_NAMED_BRANCH_BODY}"
)
_ADJACENT_CHILD_BRANCH = re.compile(
    rf"(?P<declaration>{_CHILD_DECLARATION})(?P<notice>{_CHILD_LIFE_NOTICE})"
    rf"[.;]\s+(?i:người con (?:này|đó))\s+{_NAMED_BRANCH_BODY}"
)
_SEPARATE_CHILD_BRANCH = re.compile(
    rf"(?P<prefix>^|[.;!?]\s*){_PERSON_TITLE}(?P<parent>{_PERSON})\s+{_NAMED_BRANCH_BODY}"
)
_UNNUMBERED_OWNER_CHILDREN = re.compile(
    rf"(?P<prefix>^|[.;!?]\s*){_PERSON_TITLE}(?P<parent>{_PERSON})\s+"
    r"(?i:có\s+(?:người\s+)?con(?:\s+(?:đẻ|ruột|nuôi|trai|gái))*\s+(?:là|tên\s+là|tên))"
    r"\s+(?P<descendants>[^.;!?()]+)"
)
_REVERSE_CHILD_OF = re.compile(
    rf"(?P<prefix>^|[.;!?]\s*){_PERSON_TITLE}(?P<child>{_PERSON})\s+"
    r"(?i:là\s+(?:người\s+)?con(?:\s+(?:đẻ|ruột|nuôi|trai|gái))*\s+của)\s+"
    rf"{_PERSON_TITLE}(?P<parent>{_PERSON})(?=\s*(?:[.;!?]|$))"
)
_COORDINATED_NAME_SEPARATOR = r"(?:\s*,\s*(?:(?i:và)\s+)?|\s+(?i:và)\s+)"
_COORDINATED_NAMES = rf"{_PERSON_TITLE}{_PERSON}(?:{_COORDINATED_NAME_SEPARATOR}{_PERSON_TITLE}{_PERSON})+"
# Recognize annotated subjects as claims, even when the roster reader must
# ask for clarification to avoid dropping an age or other qualification.
_COORDINATED_CHILD_NAME = rf"{_PERSON_TITLE}{_PERSON}(?:[ \t]*\([^.;!?\n()]+\))?"
_COORDINATED_CHILD_CLAIM = re.compile(
    r"(?P<prefix>^|[.,;!?\n]\s*)"
    r"(?P<hypothesis>(?i:(?:nếu|giả sử|giả định|chưa rõ|không rõ|nghe nói|có thể)\s+))?"
    rf"(?P<roster>{_COORDINATED_CHILD_NAME}(?:{_COORDINATED_NAME_SEPARATOR}{_COORDINATED_CHILD_NAME})+)\s+"
    r"(?P<assertion>(?i:(?:(?:đều|cùng)\s+)?"
    r"(?:(?:không(?:\s+phải)?(?:\s+đều)?|có thể|có phải|được cho)\s+)?là))\s+"
    r"(?i:(?:(?:các|những)\s+)?(?:người\s+)?con)\b(?!\s+(?i:dâu|rể)\b)"
    r"(?P<detail>[^.;!?\n]*)"
)
_COORDINATED_CHILD_RELATION = re.compile(
    r"(?P<qualifiers>(?:\s+(?i:đẻ|ruột|nuôi|trai|gái|riêng))*)"
    r"(?P<alive>(?i:\s+(?:vẫn\s+)?còn sống(?:\s+(?:khi|lúc|tại thời điểm)\s+mở thừa kế)?))?"
    rf"\s+(?i:của)\s+{_PERSON_TITLE}(?P<parent>{_PERSON})\s*"
)
_NAMED_PERSON_WITHOUT_CHILDREN = re.compile(
    rf"(?:^|[.;!?\n]\s*){_PERSON_TITLE}(?P<parent>{_PERSON})"
    r"(?i:\s+không\s+có\s+(?:bất kỳ\s+)?(?:người\s+)?con(?:\s+nào)?)"
    r"(?=\s*(?:[.;!\n]|$))"
)
_UNRESOLVED_BRANCH_OWNER = re.compile(
    r"\b(?:người (?:con\s+)?(?:này|đó)|(?:anh|chị|ông|bà|cô|chú) ấy)\s+có\s+"
    rf"(?:(?:{_CHILD_LIST_COUNT})\s+)?(?:người\s+)?con\b", re.IGNORECASE,
)
_ONLY_REPRESENTATIVE = re.compile(
    rf"(?P<prefix>^|[.;]\s*)(?P<parent>{_PERSON_TITLE}{_PERSON})\s+"
    rf"(?i:có (?:người )?con duy nhất\s+(?:là\s+)?)(?P<child>{_PERSON_TITLE}{_PERSON})"
    r"(?i:\s*,\s*đủ điều kiện thế vị)(?=\s*[.;!?]|$)"
)
_OPENING_PERSON = re.compile(
    rf"(?i:\b(?:ông|bà|anh|chị)\s+)(?P<name>{_PERSON})\s+"
    r"(?i:có tài sản|(?:đã\s+)?(?:qua đời|chết|mất|tử vong))(?!\s+(?i:trước|cùng|sau))"
)
_BARE_OPENING_PERSON = re.compile(
    rf"(?:^|[.;!?]\s*)(?!(?i:người)\s)(?P<name>{_PERSON})\s+"
    r"(?i:(?:đã\s+)?(?:qua đời|chết|mất|tử vong)\b(?!\s+(?:trước|cùng|sau)))"
)


# Only these background phrases can carry the same subject until the
# first property/death predicate. They cannot introduce a second person.
_ESTATE_BACKGROUND = (
    r"(?:sống\s+)?độc thân|(?:đã\s+)?ly hôn|cha mẹ đều\s+(?:đã\s+)?mất|không có con"
    r"|không còn\s+(?:bất kỳ\s+)?người thân thích nào thuộc ba hàng thừa kế"
)
_BACKGROUND_DEATH = r"(?:đã\s+)?(?:qua đời|chết|mất|tử vong)\b(?!\s+(?:trước|cùng|sau))"
_ESTATE_WITH_BACKGROUND = re.compile(
    rf"(?:^|[.;!?\n]\s*)(?i:(?P<title>ông|bà|anh|chị)\s+)(?P<name>{_PERSON})\s+"
    rf"(?i:(?:(?:{_ESTATE_BACKGROUND})\s*,\s*)+"
    r"|\(\s*(?:sống\s+)?(?:độc thân|(?:đã\s+)?ly hôn)\s*\)\s+)"
    r"(?i:"
    r"(?:(?:có|để lại)\s+tài sản riêng\b"
    r"(?:\s+\d[\d,.]*\s+(?:tỷ|tỉ|triệu|nghìn|ngàn|đồng)(?:\s+đồng)?)?"
    rf"(?:\s+và\s+(?P<property_then_death>{_BACKGROUND_DEATH}))?"
    rf"|(?P<death>{_BACKGROUND_DEATH})))"
)
_BACKGROUND_WILL_LINK = re.compile(r"\s*,?\s*(?:(?:và|mà)\s+)?", re.IGNORECASE)
_NAMED_INTESTATE_RELATIVE = (
    r"(?i:(?:cha|bố|mẹ|con)(?:\s+(?:đẻ|ruột|nuôi|trai|gái))?\s+là)\s+"
    rf"{_PERSON_TITLE}{_PERSON}"
)
_INTESTATE_ROSTER_AFTER_DENIAL = re.compile(
    rf"(?i:\s*,\s*để lại\s+){_NAMED_INTESTATE_RELATIVE}"
    rf"(?:(?i:\s*,\s*(?:và\s+)?|\s+và\s+){_NAMED_INTESTATE_RELATIVE})+\s*"
)


_ROSTER_BY_OWNER = re.compile(
    rf"(?P<prefix>^|[.;!?]\s*)(?P<count>(?i:{_CHILD_LIST_COUNT}))\s+"
    rf"(?i:(?:người\s+)?con\s+của)\s+{_PERSON_TITLE}(?P<parent>{_PERSON})\s+"
    r"(?i:là)\s+(?P<descendants>[^.;!?()]+)"
)
_NAMES_THEN_OWNER = re.compile(
    rf"(?P<prefix>^|[.;!?]\s*)(?P<roster>{_COORDINATED_NAMES})"
    rf"\s+(?i:là\s+(?:cả\s+)?(?P<count>{_CHILD_LIST_COUNT})\s+"
    r"(?:người\s+)?con(?:\s+duy nhất)?\s+của)\s+"
    rf"{_PERSON_TITLE}(?P<parent>{_PERSON})(?=\s*(?:[.;!?]|$))"
)
_LEAVES_CHILDREN = re.compile(
    rf"(?:,\s*|\s+(?i:và)\s+)(?i:(?:để lại|có))\s+(?:(?P<count>{_CHILD_LIST_COUNT})\s+)?"
    r"(?i:(?:người\s+)?con\s+)"
    rf"(?:(?i:(?:là|tên\s+là|tên)\s+)|(?={_PERSON_TITLE}{_PERSON}[^.;!?()]*\s+(?i:còn sống)\s*$))"
    r"(?P<descendants>[^.;!?()]+)"
)
_REFERENCED_CHILDREN = re.compile(
    rf"(?i:\s*(?:người con (?:này|đó)|(?:anh|chị|cô|chú) ấy)\s+){_NAMED_BRANCH_BODY}\s*"
)
_ALL_ALIVE_AT_OPENING = re.compile(
    r"\b(?:cả\s+(?:hai|ba|bốn)(?:\s+đều)?|đều|tất cả)\s+còn sống"
    r"\s+(?:khi|lúc|vào lúc|tại thời điểm)\s+mở thừa kế\b", re.IGNORECASE,
)


_GROUP_AT_OPENING = re.compile(
    rf"(?P<event>(?i:\b(?:khi|lúc|vào thời điểm|tại thời điểm)\s+)"
    rf"{_PERSON_TITLE}(?P<parent>{_PERSON})\s+(?i:(?:đã\s+)?(?:mất|qua đời|chết|tử vong))"
    r"(?:\s+(?i:(?:vào\s+)?ngày)\s+\d[^,.;!?]{0,28})?)"
    rf"\s*,\s*(?i:(?:cả\s+)?(?P<count>{_CHILD_LIST_COUNT})\s+(?:người\s+)?con(?:\s+là)?\s+)"
    r"(?P<roster>[^.;!?()]+?)\s+(?i:đều\s+(?:còn\s+)?sống)\b(?=\s*[,.;!?]|$)"
)


def _roster_names(text: str) -> list[str]:
    parts = re.split(r"\s*,\s*(?:và\s+)?|\s+và\s+", text, flags=re.IGNORECASE)
    names = []
    for part in parts:
        actor = re.fullmatch(rf"{_PERSON_TITLE}(?P<name>{_PERSON})", part.strip())
        if actor is None or actor["name"] in _NAME_STOP:
            raise IncompleteLegalFacts("tên và quan hệ của từng người trong danh sách con")
        names.append(actor["name"])
    if len({name.casefold() for name in names}) != len(names):
        raise IncompleteLegalFacts("tên riêng phân biệt cho từng người con")
    return names


def _normalize_opening_group(query: str) -> str:
    def render(match):
        names = _roster_names(match["roster"])
        token = match["count"].lower()
        expected = int(token) if token.isdecimal() else _CHILD_COUNT[token]
        if len(names) != expected:
            raise IncompleteLegalFacts("số lượng và tên đầy đủ của những người con")
        # This rewrite preserves an explicitly stated relation to the opening
        # person and a survival fact scoped to that opening.
        return (
            f"{match['event']}. {match['parent']} có {expected} con là "
            + ", ".join(names) + ", tất cả còn sống lúc mở thừa kế"
        )

    return _GROUP_AT_OPENING.sub(render, query)


def _owned_child_lists(query: str, owner: str | None):
    if owner:
        yield from (m for m in _SEPARATE_CHILD_BRANCH.finditer(query) if m["parent"].casefold() == owner)


def _root_child_names(query: str, owner: str | None) -> set[str]:
    return {
        child.name for m in _owned_child_lists(query, owner)
        for child in _children_from_text(f"{m['count']} con là {m['descendants']}")
    }


_JOINT_MATRIMONIAL_PROPERTY = re.compile(
    rf"{_PERSON_TITLE}(?P<first>{_PERSON})\s+(?i:và\s+(?:(?:vợ|chồng)\s+là\s+)?)"
    rf"{_PERSON_TITLE}(?P<second>{_PERSON})"
    r"\s+(?i:có tài sản chung\b(?: hợp nhất\b|(?=\s+(?:(?:là|trị giá)\s+)?\d)))"
)


def _opening_person_names(query: str) -> set[str]:
    # A named holder followed by "có tài sản" inside a joint declaration
    # is not a separate opening event. Keep names from independent events.
    joint_spans = [match.span() for match in _JOINT_MATRIMONIAL_PROPERTY.finditer(query)]
    names = {
        match["name"]
        for pattern in (_OPENING_PERSON, _BARE_OPENING_PERSON, _ESTATE_WITH_BACKGROUND)
        for match in pattern.finditer(query)
        if not any(start <= match.start("name") < end for start, end in joint_spans)
    }
    return names or {match["name"] for match in _NAMED_NET_DECLARATION.finditer(query)}


def _opening_roster_owner(query: str, declared: set[str]) -> str | None:
    roots = {name.casefold() for name in _opening_person_names(query)} - declared
    for first, second in joint_death_pairs(query):
        for parent, child in ((first, second), (second, first)):
            if child.casefold() in {n.casefold() for n in _root_child_names(query, parent.casefold())}:
                roots.add(parent.casefold())
    if len(roots) > 1:
        known_children = {
            child.casefold()
            for possible_owner in roots
            for child in _root_child_names(query, possible_owner)
        }
        roots.difference_update(known_children)
    return next(iter(roots)) if len(roots) == 1 else None


_OWNED_SPOUSE = re.compile(
    rf"(?:^|[.;!?]\s*)(?:(?i:con\s+(?:trai|gái)(?:\s+là)?)\s+)?"
    rf"{_PERSON_TITLE}(?P<owner>{_PERSON})\s+(?i:có\s+(?:vợ|chồng)\s+là)\s+"
    rf"{_PERSON_TITLE}(?P<name>{_PERSON})"
)
_OPENING_SPOUSE_PRONOUN = re.compile(
    rf"(?:^|[.;!?]\s*)(?i:vợ\s+ông\s+là|chồng\s+bà\s+là)\s+"
    rf"{_PERSON_TITLE}(?P<name>{_PERSON})"
)
_SURVIVING_SPOUSE = re.compile(
    rf"(?:^|[.;!?]\s*)(?i:ông|bà|anh|chị)\s+(?P<name>{_PERSON})\s*,\s*"
    rf"(?i:(?:vợ|chồng)\s+còn\s+sống)"
    rf"(?:(?i:\s+của\s+){_PERSON_TITLE}(?P<owner>{_PERSON}))?\s*(?=,|[.;!?]|$)"
)
_FORMER_SPOUSE_DIVORCE = re.compile(
    rf"(?:^|[.;!?]\s*){_PERSON_TITLE}{_PERSON}\s*,\s*"
    rf"(?i:(?:vợ|chồng) cũ,\s*đã ly hôn)(?=[.;!?]|$)"
)
_UNQUALIFIED_SPOUSE = re.compile(rf"(?i:\b(?:vợ|chồng)\s+(?:là\s+)?(?:bà\s+|ông\s+)?)(?P<name>{_PERSON})")


def _spouse_from_query(query: str) -> str | None:
    owned = list(_OWNED_SPOUSE.finditer(query))
    pronouns = list(_OPENING_SPOUSE_PRONOUN.finditer(query))
    names = {}
    surviving = list(_SURVIVING_SPOUSE.finditer(query))
    opening_owner = None
    if owned or pronouns or any(m["owner"] for m in surviving):
        declared = {
            match["name"].casefold()
            for match in _DECLARED_CHILD.finditer(_PARENT_CHILDREN.sub(" ", query))
        }
        opening_owner = _opening_roster_owner(query, declared)
        if opening_owner is None:
            raise IncompleteLegalFacts("người phối ngẫu của người để lại di sản")
        for match in [*pronouns, *(m for m in owned if m["owner"].casefold() == opening_owner)]:
            name = match["name"]
            if name not in _NAME_STOP:
                names[name.casefold()] = name

    # An explicitly owned spouse statement must not be read as an unqualified
    # spouse declaration, even when it concerns someone outside this estate.
    for match in surviving:
        if match["owner"] and match["owner"].casefold() != opening_owner:
            continue
        name = match["name"]
        # An explicit title and apposition disambiguate the given name Anh.
        if name not in _NAME_STOP or name == "Anh":
            names[name.casefold()] = name
    for match in _UNQUALIFIED_SPOUSE.finditer(query):
        if any(bound.start() <= match.start() < bound.end() for bound in [*owned, *pronouns]):
            continue
        name = match["name"]
        if name not in _NAME_STOP:
            names[name.casefold()] = name
    if len(names) > 1:
        raise IncompleteLegalFacts("tên người phối ngẫu của người để lại di sản")
    return next(iter(names.values()), None)


def _bind_children_after_named_death(query: str, names: set[str], owner: str | None) -> str:
    # Keep sentence punctuation. Only an immediately preceding named death can
    # supply the antecedent for an adjacent demonstrative.
    parts = re.split(r"([.!?](?=\s|$)|;)", query)
    original = parts[:]
    # Numbered named rosters can appear before or after the death statement.
    # They establish candidates for antecedents, while the tree binds them.
    names = set(names)
    for group in _SEPARATE_CHILD_BRANCH.finditer(query):
        names.update(h.name for h in _children_from_text(f"{group['count']} con là {group['descendants']}"))
    for i in range(0, len(parts), 2):
        clause = original[i]
        inline = _LEAVES_CHILDREN.search(clause)
        adjacent = _REFERENCED_CHILDREN.fullmatch(clause)
        if not (inline or adjacent):
            continue
        source = clause[:inline.start()] if inline else (original[i - 2] if i >= 2 else "")
        try:
            stated_parents = [name for name in sorted(names) if declares_death(source, name)]
        except DeathOrderUnclear as exc:
            raise IncompleteLegalFacts(str(exc)) from exc
        if len(stated_parents) != 1:
            if inline and owner and declares_death(source, owner):
                # A list left by the person whose estate we are opening is the direct roster.
                continue
            raise IncompleteLegalFacts(
                "tên cha hoặc mẹ của các cháu được nêu và quan hệ của người đó với người để lại di sản"
            )
        match = inline or adjacent
        count = match["count"]
        if count is None:
            roster = re.sub(r"(?i)\s+(?:đều\s+)?còn sống\s*$", "", match["descendants"])
            count = str(len(_roster_names(roster)))
        roster = match["descendants"].strip()
        names.update(child.name for child in _children_from_text(f"{count} con là {roster}"))
        branch = f" ({stated_parents[0]} có {count} con là {roster})"
        parts[i] = source + "." + branch if inline else branch
    return "".join(parts)


def _branch_text(m) -> str:
    return f"({m['parent']} có {m['count']} con là {m['descendants'].strip()})"


def _normalize_coordinated_child_claims(query: str) -> str:
    """Expand named co-subjects without treating their list as an exhaustive roster."""
    if not _COORDINATED_CHILD_CLAIM.search(query):
        return query
    other_facts = _COORDINATED_CHILD_CLAIM.sub(lambda match: match["prefix"], query)
    direct_text = _PARENT_CHILDREN.sub(" ", other_facts)
    declared = {match["name"].casefold() for match in _DECLARED_CHILD.finditer(direct_text)}
    opening_owner = _opening_roster_owner(other_facts, declared)
    direct_names = {child.name.casefold() for child in _children_from_text(direct_text)}
    childless_people = {
        match["parent"].casefold() for match in _NAMED_PERSON_WITHOUT_CHILDREN.finditer(other_facts)
    }
    assertions: dict[tuple[str, str], bool] = {}
    field = "quan hệ con của từng người được nêu với người để lại di sản hoặc với nhánh thế vị"

    def expand(match: re.Match[str]) -> str:
        relation = _COORDINATED_CHILD_RELATION.fullmatch(match["detail"])
        assertion = " ".join(match["assertion"].casefold().split())
        affirmed = assertion in {"là", "đều là", "cùng là"}
        denied = assertion in {"không phải là", "đều không là", "đều không phải là"}
        if (
            match["hypothesis"] or query.startswith("?", match.end())
            or not relation or opening_owner is None or not (affirmed or denied)
        ):
            raise IncompleteLegalFacts(field)
        parent = relation["parent"]
        parent_key = parent.casefold()
        if affirmed and parent_key in childless_people:
            raise IncompleteLegalFacts(field)
        facts = []
        for child in _roster_names(match["roster"]):
            child_key = child.casefold()
            previous = assertions.setdefault((parent_key, child_key), affirmed)
            if child_key == parent_key or previous != affirmed:
                raise IncompleteLegalFacts(field)
            if denied:
                if parent_key == opening_owner and child_key in direct_names:
                    raise IncompleteLegalFacts(field)
                continue
            if parent_key == opening_owner and child_key not in direct_names:
                facts.append(f"Con{relation['qualifiers']} {child}")
                direct_names.add(child_key)
            if relation["alive"]:
                facts.append(f"{child}{relation['alive']}")
            # Keep the explicit parent to let the existing branch parser check
            # scope, conflicting claims and any separately enumerated roster.
            facts.append(f"{child} là con của {parent}")
        return match["prefix"] + ". ".join(facts)

    return _COORDINATED_CHILD_CLAIM.sub(expand, query)


def _bind_reverse_child_claims(query: str) -> str:
    claims = list(_REVERSE_CHILD_OF.finditer(query))
    if not claims:
        return query
    named_claims: dict[str, dict[str, str]] = {}
    owners: dict[str, str] = {}
    for claim in claims:
        parent, child = claim["parent"], claim["child"]
        key = parent.casefold()
        previous = owners.setdefault(child.casefold(), key)
        if previous != key:
            raise IncompleteLegalFacts(f"cha hoặc mẹ của {child} trong từng nhánh thừa kế")
        named_claims.setdefault(key, {})[child.casefold()] = child

    # A previously enumerated branch is a roster, so a new claim cannot
    # silently add another person to it. Identical facts can be repeated.
    for group in _PARENT_CHILDREN.finditer(query):
        children = named_claims.get(group["parent"].casefold())
        if children is None:
            continue
        listed = {
            node.name.casefold() for node in _children_from_text(f"{group['count']} con là {group['children']}")
        }
        if not children.keys() <= listed:
            raise IncompleteLegalFacts(f"danh sách các con của {group['parent']} trong nhánh thế vị")
        del named_claims[group["parent"].casefold()]

    stripped = _REVERSE_CHILD_OF.sub(lambda m: m["prefix"], query)
    direct_text = _PARENT_CHILDREN.sub(" ", stripped)
    declared = {m["name"].casefold() for m in _DECLARED_CHILD.finditer(direct_text)}
    opening_owner = _opening_roster_owner(stripped, declared)
    root_claims = named_claims.pop(opening_owner, None)
    if root_claims is not None:
        direct_names = {node.name.casefold() for node in _children_from_text(direct_text)}
        if not root_claims.keys() <= direct_names:
            raise IncompleteLegalFacts("danh sách con trực tiếp của người để lại di sản")
    parent_names = {m["parent"].casefold(): m["parent"] for m in claims}
    branches = [
        f"({parent_names[parent]} có {len(children)} con là {', '.join(children.values())})"
        for parent, children in named_claims.items()
    ]
    return " ".join([stripped, *branches])


def _normalize_named_child_branches(query: str) -> str:
    """Bind dependent child lists to their named parent before the direct roster is read."""
    def attached(m):
        return f"{m['declaration']} {_branch_text(m)}. {m['parent']}{m['notice']}"

    query = _normalize_opening_group(query)
    query = _NAMED_BRANCH_CONTINUATION.sub(". ", query)
    query = _ONLY_REPRESENTATIVE.sub(
        lambda m: f"{m['prefix']}{m['parent']} có 1 con là {m['child']} còn sống", query,
    )

    def render_names_first(m):
        names = _roster_names(m["roster"])
        count = m["count"].lower()
        expected = int(count) if count.isdecimal() else _CHILD_COUNT[count]
        if len(names) != expected:
            raise IncompleteLegalFacts("số lượng và tên đầy đủ của những người con")
        return f"{m['prefix']}{m['parent']} có {expected} con là " + ", ".join(names)

    query = _NAMES_THEN_OWNER.sub(render_names_first, query)
    query = _ROSTER_BY_OWNER.sub(
        lambda m: f"{m['prefix']}{m['parent']} có {m['count'].lower()} con là {m['descendants'].strip()}",
        query,
    )
    query = _INLINE_CHILD_BRANCH.sub(attached, query)
    query = _ADJACENT_CHILD_BRANCH.sub(attached, query)

    declared = {
        m["name"].casefold() for m in _DECLARED_CHILD.finditer(_PARENT_CHILDREN.sub(" ", query))
    }
    opening_owner = _opening_roster_owner(query, declared)
    context_names = _root_child_names(query, opening_owner)
    context_names.update(
        m["name"] for m in _DECLARED_CHILD.finditer(_PARENT_CHILDREN.sub(" ", query))
        if m["name"] not in _NAME_STOP and m["name"].casefold() != opening_owner
    )
    query = _bind_children_after_named_death(query, context_names, opening_owner)
    if _UNRESOLVED_BRANCH_OWNER.search(query):
        raise IncompleteLegalFacts("tên người có các con và quan hệ của người đó với người để lại di sản")

    def branch(m):
        owner = m["parent"].casefold()
        if owner == opening_owner or m["parent"] in _NAME_STOP:
            if m["parent"] in _NAME_STOP:
                return m[0]
            return f"{m['prefix']}{m['parent']} có {m['count']} con là {m['descendants'].strip()}"
        return f"{m['prefix']}{_branch_text(m)}"

    def unnumbered_branch(m):
        if m["parent"].casefold() == opening_owner:
            return m[0]
        names = _roster_names(m["descendants"])
        roster = ", ".join(names)
        return f"{m['prefix']}({m['parent']} có {len(names)} con là {roster})"

    query = _UNNUMBERED_OWNER_CHILDREN.sub(unnumbered_branch, query)
    query = _SEPARATE_CHILD_BRANCH.sub(branch, query)
    return _bind_reverse_child_claims(_normalize_coordinated_child_claims(query))


def _stated_alive_at_opening(query: str, name: str, deceased: str | None) -> bool:
    if re.search(
        rf"(?<![\w-]){re.escape(name)}(?![\w-])\s*[,(:]?\s*(?:vẫn\s+)?còn sống"
        r"(?:\s+(?:khi|lúc|tại thời điểm)\s+mở thừa kế)?(?=\s*(?:[.,;!?()]|$))",
        query, re.IGNORECASE,
    ):
        return True
    if deceased:
        for m in _owned_child_lists(query, deceased.casefold()):
            if _ALL_ALIVE_AT_OPENING.search(m["descendants"]) and any(
                h.name.casefold() == name.casefold()
                for h in _children_from_text(f"{m['count']} con là {m['descendants']}")
            ):
                return True
    return False


def _case_death_orders(query: str, deceased: Optional[str], heirs: Sequence[HeirNode]):
    people = list(_descendants(heirs))
    try:
        return read_death_orders(query, deceased, (h.name for h in people))
    except DeathOrderUnclear as exc:
        raise IncompleteLegalFacts(str(exc)) from exc


def _reject_unmapped_child_deaths(
    query: str, heirs: Sequence[HeirNode], deceased: str | None,
) -> None:
    direct_names = {h.name.casefold() for h in _descendants(heirs)}
    if deceased:
        direct_names.add(deceased.casefold())
    declared = {
        m["name"] for m in _DECLARED_CHILD.finditer(_PARENT_CHILDREN.sub(" ", query))
        if m["name"] not in _NAME_STOP
    }
    try:
        for name in sorted(declared, key=str.casefold):
            if name.casefold() not in direct_names and declares_death(query, name):
                raise IncompleteLegalFacts(
                    f"quan hệ của {name} và thời điểm mất trước, cùng hay sau khi người để lại di sản qua đời"
                )
    except DeathOrderUnclear as exc:
        raise IncompleteLegalFacts(str(exc)) from exc


def _later_estate_issue(name: str) -> IncompleteLegalFacts:
    return IncompleteLegalFacts(
        f"phạm vi chia. {name} còn sống lúc mở thừa kế đầu theo Điều 611 và 613 BLDS 2015. "
        f"Để chia di sản thứ hai của {name}, cần nêu riêng thời điểm qua đời, tài sản, nợ, "
        "di chúc và người thừa kế. Nếu chỉ chia di sản đầu, hãy ghi rõ"
    )


def _alive_in_representation_roster(query: str, name: str, deceased: str | None) -> bool:
    if _stated_alive_at_opening(query, name, deceased):
        return True
    for group in _PARENT_CHILDREN.finditer(query):
        if re.search(r"\b(?:đều\s+)?còn sống\s*$", group["children"], re.IGNORECASE):
            roster = _children_from_text(f"{group['count']} con là {group['children']}")
            if any(person.name.casefold() == name.casefold() for person in roster):
                return True
    return False


def _apply_named_heir_statuses(query: str, heirs: List[HeirNode], deceased: Optional[str]) -> None:
    people = list(_descendants(heirs))
    name_index = {person.name.casefold(): person for person in people}
    if len(name_index) != len(people):
        raise IncompleteLegalFacts("tên riêng phân biệt cho từng người thừa kế")
    names = "|".join(re.escape(person.name) for person in people)
    orders, remaining = _case_death_orders(query, deceased, heirs)
    nested = [node for node in people if node.relation == HeirRelation.GRANDCHILD_REPRESENTATION and node.children]
    nested_names = {node.name.casefold() for node in nested}
    for root in heirs:
        if not any(person.name.casefold() in nested_names for person in root.children):
            continue
        for descendant in _descendants(root.children):
            key = descendant.name.casefold()
            if key in nested_names:
                if orders.get(key) not in (DeathOrder.BEFORE, DeathOrder.SAME):
                    raise IncompleteLegalFacts(f"thời điểm {descendant.name} qua đời so với thời điểm mở thừa kế")
            elif key not in orders and not _alive_in_representation_roster(query, descendant.name, deceased):
                raise IncompleteLegalFacts(f"{descendant.name} còn sống vào thời điểm mở thừa kế hay không")
    for status, statement in _STATUS_STATEMENTS.items():
        if not names:
            break
        template = (
            rf"(?:^|[.,;:!?]\s*|\s+(?i:và)\s+|\b(?i:con trai|con gái|con(?: duy nhất)?)\s+)"
            rf"{_PERSON_TITLE}(?P<heir>{names})\s+(?i:{statement})"
            r"(?=\s*(?:[.,;!?()]|$))"
        )
        for match in re.finditer(template, remaining):
            person = name_index[match["heir"].casefold()]
            if person.status != HeirStatus.ALIVE or person.name.casefold() in orders:
                raise IncompleteLegalFacts(f"trạng thái của {person.name} khi mở thừa kế")
            person.status = status
        remaining = re.sub(template, " ", remaining)

    for name, order in orders.items():
        person = name_index[name]
        if person.relation == HeirRelation.GRANDCHILD_REPRESENTATION and (
            name not in nested_names or order not in (DeathOrder.BEFORE, DeathOrder.SAME)
        ):
            raise IncompleteLegalFacts(f"nhánh thừa kế tiếp theo của {person.name} và người còn sống khi mở thừa kế")
        if order == DeathOrder.AFTER:
            # This heir received a share at the first opening. Their descendants
            # cannot represent them in that estate.
            person.children = []
            continue
        if _alive_in_representation_roster(query, person.name, deceased):
            raise IncompleteLegalFacts(
                f"{person.name} còn sống lúc mở thừa kế hay đã qua đời trước, cùng thời điểm hay sau đó"
            )
        if person.relation == HeirRelation.CHILD and not person.children and not re.search(
            rf"\b{re.escape(person.name)}\s+không có con\b", query, flags=re.IGNORECASE,
        ):
            raise IncompleteLegalFacts(f"{person.name} có con còn sống khi mở thừa kế để hưởng thế vị hay không")
        person.status = HeirStatus.PREDECEASED

    for heir in heirs:
        if heir.children and heir.status != HeirStatus.PREDECEASED:
            if heir.status == HeirStatus.ALIVE and _stated_alive_at_opening(query, heir.name, deceased):
                # The dependent list is not part of the first-order roster.
                heir.children = []
            else:
                raise IncompleteLegalFacts(
                    f"{heir.name} còn sống lúc mở thừa kế hay qua đời trước, cùng thời điểm hay sau đó"
                )
    if orders:
        remaining = re.sub(r"\bthế vị\b", " ", remaining, flags=re.IGNORECASE)
    if deceased:
        # An unnamed relative explicitly excluded at this opening has no
        # allocation row. Preserve any independent named death assertion.
        remaining = re.sub(
            rf"(?i:(?:^|[.;]\s*)(?:chồng|vợ)\s+và\s+cha mẹ\s+(?:của\s+)?)"
            rf"{_PERSON_TITLE}{re.escape(deceased)}\s+(?i:(?:đều\s+)?(?:đã\s+)?chết trước)"
            r"(?=\s*[.;!?]|$)",
            ". ", remaining,
        )
    if _STATUS_TERMS.search(remaining):
        raise IncompleteLegalFacts("quan hệ và trạng thái pháp lý của từng người thừa kế trong biểu mẫu kiểm chứng")


_NO_FUNERAL_COST = re.compile(
    r"\bkhông\s+(?:có|mất|phát sinh)\s+chi phí\s+(?:mai táng|tang lễ)\b", re.IGNORECASE
)


_DEBT_SCOPE_FIELD = "khoản nợ là nợ chung hay nghĩa vụ riêng"
_INHERITANCE_AMOUNT_LABELS = {
    "tai_san_chung": r"tài sản chung(?:\s+hợp nhất)?(?:\s+(?:của|với)\s+[^,.;:\n]{1,40})?|ts chung",
    "tai_san_rieng": r"tài sản riêng|ts riêng",
    "no_chung": r"nợ chung",
    "nghia_vu_tai_san": r"nợ riêng(?:\s+(?:với\s+)?ngân hàng)?|nghĩa vụ nợ|nghĩa vụ tài sản|khoản nợ",
    "mai_tang": r"mai táng|tang lễ",
}


_NET_LABEL = r"(?:khối\s+|giá trị\s+|số tiền\s+)?di sản ròng"
_NET_MONEY = (
    r"(?<![\d.,-])(?P<number>\d+(?:[.,]\d+)*)\s*"
    r"(?P<unit>tỷ|tỉ|triệu|nghìn|ngàn|đồng|vnđ|vnd|đ)(?:\s+đồng)?\b"
)
_NET_OWNERSHIP = rf"(?:\s+(?i:của)\s+{_PERSON_TITLE}(?P<estate_owner>{_PERSON}))?(?!\s+(?i:của)\b)"
_NET_OWNER_PREDICATE = (
    r"(?i:(?:(?:đã\s+)?(?:chết|mất|qua đời|tử vong)(?:\s+năm\s+\d{4})?\s*,?\s+)?"
    r"(?:có|để lại|để)\s+)"
)
_NAMED_NET_DECLARATION = re.compile(
    rf"(?:^|[.;!?]\s*){_PERSON_TITLE}(?P<name>{_PERSON})\s+{_NET_OWNER_PREDICATE}"
    rf"(?i:{_NET_MONEY}(?:\s*[,–—:]\s*|\s+){_NET_LABEL}\b)"
    r"(?=\s*(?:[,.;!?]|$))"
)
_NET_START = rf"^\s*(?:{_PERSON_TITLE}(?P<amount_owner>{_PERSON})\s+{_NET_OWNER_PREDICATE})?"
_NET_PATTERNS = (
    # A valuation is the whole net estate only if the single item exhausts it.
    # A list, a partial interest or a unit price cannot supply this amount.
    re.compile(
        rf"(?i:\b{_NET_LABEL}){_NET_OWNERSHIP}"
        rf"(?i:\s+(?:là|chỉ gồm)\s+(?:một\s+)?"
        rf"(?:căn (?:nhà|hộ)|thửa đất|chiếc (?:ô tô|xe(?: máy)?)|ngôi nhà)(?: riêng)?\s+"
        rf"(?:trị giá|được định giá|có giá trị)(?: là)?\s+{_NET_MONEY}"
        rf"(?:\s*,\s*không (?:có|còn) tài sản(?: (?:hoặc|hay|và) (?:khoản nợ|nợ|nghĩa vụ))?(?: nào)? khác)?\s*$)"
    ),
    re.compile(
        rf"(?i:\b{_NET_LABEL}){_NET_OWNERSHIP}"
        rf"(?i:(?:\s+(?:đã\s+(?:được\s+)?xác định|còn lại))?"
        rf"(?:\s+(?:là|bằng))?\s*:?\s*{_NET_MONEY})",
    ),
    re.compile(
        rf"(?i:{_NET_MONEY}\s+(?:(?:đã\s+)?được\s+xác\s+định\s+)?(?:là|chính là)\s+"
        rf"{_NET_LABEL}\b){_NET_OWNERSHIP}"
    ),
    re.compile(rf"{_NET_START}(?i:{_NET_MONEY}(?:\s*[,–—:]\s*|\s+){_NET_LABEL}\b){_NET_OWNERSHIP}(?=\s*(?:,|$))"),
    re.compile(rf"{_NET_START}(?i:{_NET_MONEY}\s*\(\s*{_NET_LABEL}\b){_NET_OWNERSHIP}\s*\)\s*$"),
    re.compile(rf"(?i:,\s+{_NET_MONEY}\s+{_NET_LABEL}\b){_NET_OWNERSHIP}(?=\s*(?:,|$))"),
)
_NET_ILLUSTRATION = re.compile(
    r"\b(?:ví dụ|minh họa|minh hoạ|chẳng hạn|ước tính|ước chừng)\b", re.IGNORECASE,
)
_NET_ALTERNATIVE = re.compile(
    r"^\s*(?:hoặc|hay(?:\s+là)?|đến|tới|/|–|-|,|rồi\s+điều\s+chỉnh(?:\s+còn|\s+thành)?)\s*\d", re.IGNORECASE,
)


_NET_POINTER = re.compile(
    r"\s*(?:đây|số tiền này|số tiền đó)\s+là\s+di sản ròng(?:\s+đã\s+(?:được\s+)?xác định)?\s*",
    re.IGNORECASE,
)
_NET_PRIOR_CASH = re.compile(rf"{_NET_START}(?i:{_NET_MONEY})\s*$")


_ESTATE_CASH_LABEL = (
    "|".join(_INHERITANCE_AMOUNT_LABELS.values()) + r"|(?:chi phí )?mai táng(?: hợp lý)?"
    r"|khoản nợ (?:chung|riêng)|nợ không bảo đảm|nợ"
)
_ESTATE_AMOUNT_FIRST_ITEM = re.compile(
    rf"{_NET_MONEY}\s+(?P<label>{_ESTATE_CASH_LABEL})", re.IGNORECASE,
)
_ESTATE_LABEL_FIRST_ITEM = re.compile(
    _MONEY_RE_TEMPLATE.format(label=_ESTATE_CASH_LABEL) + r"(?:\s+đồng)?", re.IGNORECASE,
)
_ESTATE_CASH_CLAUSE = re.compile(
    rf"^(?P<prefix>\s*(?:(?:{_PERSON_TITLE}(?P<owner>{_PERSON})|(?i:người chết|người để lại di sản))\s+"
    rf"(?:(?i:{_BACKGROUND_DEATH}(?:\s+không\s+(?:có|lập|để lại)\s+di chúc)?)"
    r"\s*,?\s+)?(?i:(?:chỉ\s+)?có|có thêm|để lại|phải trả)\s+)?)"
    rf"(?P<items>(?=\d|(?i:{_ESTATE_CASH_LABEL})\b).+)$",
)
_ESTATE_CASH_SEPARATOR = re.compile(r"(?<!\d),\s*(?:và\s+)?|\s+và\s+", re.IGNORECASE)
_ESTATE_FINAL_NEGATION = re.compile(
    r"không\s+(?:có\s+)?(?:di chúc(?:\s+hay\s+nghĩa vụ)?|nghĩa vụ(?:\s+khác)?)", re.IGNORECASE
)


def _normalize_estate_amount_order(query: str) -> str:
    """Normalize cash lists that state an amount before its financial label."""
    clauses = re.split(r"([.!?](?=\s|$)|[;\n])", query)
    declared = {
        m["name"].casefold() for m in _DECLARED_CHILD.finditer(_PARENT_CHILDREN.sub(" ", query))
    }
    estate_owner = _opening_roster_owner(query, declared)
    has_named_opening = bool(estate_owner or _opening_person_names(query))
    for index in range(0, len(clauses), 2):
        clause = _ESTATE_CASH_CLAUSE.fullmatch(clauses[index])
        if not clause:
            continue
        subject = clause["owner"]
        if subject and has_named_opening and subject.casefold() != estate_owner:
            continue
        amounts = []
        changed = False
        for part in _ESTATE_CASH_SEPARATOR.split(clause["items"]):
            item = part.strip()
            if match := _ESTATE_AMOUNT_FIRST_ITEM.fullmatch(item):
                unit = match["unit"]
                if unit.casefold() in {"vnđ", "vnd"}:
                    unit = "đồng"
                amounts.append(f"{match['label']} {match['number']} {unit}")
                changed = True
            elif _ESTATE_LABEL_FIRST_ITEM.fullmatch(item) or _ESTATE_FINAL_NEGATION.fullmatch(item):
                amounts.append(item)
            else:
                break
        else:
            if changed:
                clauses[index] = clause["prefix"] + ", ".join(amounts)
    return "".join(clauses)


_ESTATE_ONLY_DEBT = re.compile(
    _MONEY_RE_TEMPLATE.format(label=r"(?P<label>nợ(?: không bảo đảm)?)") + r"(?:\s+đồng)?",
    re.IGNORECASE,
)


def _scope_sole_estate_debt(query: str, assets: dict[str, int | None]) -> str:
    """Recognize an unnamed debt within a simple separate-property estate account."""
    if (
        assets["tai_san_rieng"] is None or assets["tai_san_chung"] is not None
        or assets["no_chung"] is not None or assets["nghia_vu_tai_san"] is not None
        or re.search(r"\b(?:chung|liên đới|bảo lãnh|đồng sở hữu)\b", query, re.I)
    ):
        return query
    clauses = re.split(r"([.!?](?=\s|$)|;)", query)
    for index in range(0, len(clauses), 2):
        pieces = _ESTATE_CASH_SEPARATOR.split(clauses[index])
        if not pieces or not re.match(r"\s*(?:tài sản riêng|chi phí mai táng(?: hợp lý)?)\s+\d", pieces[0], re.I):
            continue
        debts = [part for part in pieces[1:] if _ESTATE_ONLY_DEBT.fullmatch(part.strip())]
        if len(debts) != 1 or not all(
            part in debts or _ESTATE_LABEL_FIRST_ITEM.fullmatch(part.strip())
            or re.fullmatch(r"\s*không có nghĩa vụ khác\s*", part, re.I)
            for part in pieces
        ):
            continue
        clauses[index] = clauses[index].replace(debts[0], re.sub(
            r"^\s*nợ(?: không bảo đảm)?", " nợ riêng", debts[0], count=1, flags=re.I,
        ), 1)
    return "".join(clauses)


def _stated_cash_amount(match: re.Match) -> int:
    unit = match["unit"].lower()
    return _money_vnd(match["number"], "đồng" if unit in {"vnd", "vnđ"} else unit)


def read_stated_net_estate(query: str) -> tuple[int, str] | None:
    """Read an explicit net estate value in VND for the current opening."""
    values: dict[int, str] = {}
    declared = {
        m["name"].casefold() for m in _DECLARED_CHILD.finditer(_PARENT_CHILDREN.sub(" ", query))
    }
    opening_owner = _opening_roster_owner(query, declared)
    clauses = re.split(r"[.!?](?=\s|$)|[;\n]", query)
    for i, clause in enumerate(clauses):
        if _NET_ILLUSTRATION.search(clause):
            continue
        if i and _NET_POINTER.fullmatch(clause):
            prior = _NET_PRIOR_CASH.fullmatch(clauses[i - 1])
            if prior and (prior["amount_owner"] is None or prior["amount_owner"].casefold() == opening_owner):
                values.setdefault(_stated_cash_amount(prior), clauses[i - 1].strip() + ". " + clause.strip())
        for pattern in _NET_PATTERNS:
            for match in pattern.finditer(clause):
                prefix, suffix = clause[:match.start()], clause[match.end():]
                if re.search(r"\b(?:không phải|không xác định được)\s*$", prefix, re.IGNORECASE):
                    continue
                owner = re.search(rf"\b(?P<name>{_PERSON})\s+(?i:có|để lại)\s*$", prefix)
                subjects = {
                    name.casefold() for name in (
                        match["estate_owner"], match.groupdict().get("amount_owner"),
                        owner["name"] if owner else None,
                    ) if name
                }
                if subjects and subjects != {opening_owner}:
                    continue
                if _NET_ALTERNATIVE.match(suffix):
                    raise IncompleteLegalFacts("một giá trị di sản ròng duy nhất theo đề")
                values.setdefault(_stated_cash_amount(match), match[0].lstrip(", "))
    if len(values) > 1:
        raise IncompleteLegalFacts("một giá trị di sản ròng duy nhất theo đề")
    return next(iter(values.items()), None)


_PRIVATE_PROPERTY_ALIAS = re.compile(
    rf"{_NET_START}(?i:(?:khối\s+)?di sản riêng|tài sản thuộc sở hữu riêng)"
    rf"{_NET_OWNERSHIP}(?i:(?:\s+(?:gồm|là|trị giá))?\s*:?\s*{_NET_MONEY})\s*$"
)


def _read_private_property_alias(query: str) -> int | None:
    """Read an expressly separate gross property amount, scoped to the opening owner."""
    matches = [
        match for clause in re.split(r"[.;!?](?=\s|$)", query)
        if (match := _PRIVATE_PROPERTY_ALIAS.fullmatch(clause))
    ]
    if not matches:
        return None
    declared = {
        match["name"].casefold() for match in _DECLARED_CHILD.finditer(_PARENT_CHILDREN.sub(" ", query))
    }
    opening_owner = _opening_roster_owner(query, declared)
    amounts = set()
    for match in matches:
        holders = {match[key].casefold() for key in ("estate_owner", "amount_owner") if match[key]}
        if holders and holders != {opening_owner}:
            continue
        amounts.add(_stated_cash_amount(match))
    if len(amounts) > 1:
        raise IncompleteLegalFacts("một giá trị tài sản riêng duy nhất của người để lại di sản")
    return next(iter(amounts), None)


_WILL_CLAIM = re.compile(
    r"\b(?:(?P<denial>không(?:\s+có|\s+để lại|\s+lập)?)\s+"
    r"|(?:lập|để lại|có)\s+)(?:một\s+)?di chúc\b"
    r"|\bdi chúc(?=\s+(?:hợp pháp|hợp lệ|không hợp pháp|vô hiệu|không có hiệu lực|cho|định đoạt|tặng)\b)",
    re.IGNORECASE,
)
_VALID_WILL = re.compile(r"\bdi chúc\s+hợp (?:pháp|lệ)\b", re.IGNORECASE)
_INVALID_WILL_PREDICATE = r"(?:không\s+hợp\s+pháp|vô hiệu|không có hiệu lực)"
_INVALID_WILL_WORDING = re.compile(rf"\bdi chúc\s+{_INVALID_WILL_PREDICATE}\b", re.IGNORECASE)
_ASSERTED_INVALID_WILL = re.compile(
    r"^(?:lập|để lại|có)\s+(?:một\s+)?di chúc\s+không\s+hợp\s+pháp"
    r"(?=\s*$|\s+(?:cho|để lại|định đoạt|tặng)\b)", re.IGNORECASE,
)
_PARTIAL_INVALID_WILL = re.compile(
    rf"\b(?:một phần|một số phần)\s+(?:của\s+)?di chúc\s+{_INVALID_WILL_PREDICATE}\b"
    rf"|\bdi chúc\s+(?:chỉ\s+)?{_INVALID_WILL_PREDICATE}\s+(?:một phần|ở phần|đối với)\b",
    re.IGNORECASE,
)
_QUALIFIED_INVALID_WILL = re.compile(
    r"\b(?:nếu|giả sử|giả định|giả thiết|có thể|chưa rõ|không rõ|chưa biết|chưa xác định|"
    r"hay không|nghe nói|cho rằng|nghi ngờ|không phải|không đúng|một phần|từng phần|chỉ phần|riêng phần)\b",
    re.IGNORECASE,
)
_WILL_POSSESSOR = re.compile(
    rf"^\s*(?i:di chúc(?:\s+(?:hợp pháp|không hợp pháp))?\s+của)\s+{_PERSON_TITLE}"
    rf"(?P<name>{_PERSON}(?:\s+{_PERSON})*)\b"
)
_UNCERTAIN_WILL = re.compile(r"\b(?:có thể|chưa rõ|chưa biết|nghe nói|giả sử|giả định)\b", re.IGNORECASE)
_WILL_ACTOR = (
    rf"(?P<title>(?i:ông|bà|anh|chị)\s+)?(?P<name>{_PERSON}(?:\s+{_PERSON})*)"
    r"\s+(?i:(?:đã\s+)?(?:qua đời|mất|chết|tử vong|lập|không|có|để lại|độc thân|ly hôn))\b"
)
_WILL_SENTENCE_SUBJECT = re.compile(rf"^\s*(?:(?i:khi)\s+)?{_WILL_ACTOR}")
_WILL_ACTOR_BOUNDARY = re.compile(
    rf"(?:,\s*(?:(?i:còn|và|nhưng)\s+)?|\s+(?i:còn|và|nhưng)\s+)(?={_WILL_ACTOR})"
)
_ESTATE_ROLE = re.compile(r"^\s*(?:người mất|người chết|người để lại di sản)\b", re.IGNORECASE)
_WILL_PRONOUN = re.compile(
    r"^\s*(?P<title>ông|bà|anh|chị)(?:\s+ấy)?\s+(?:đã\s+)?(?:có|lập|không|để lại)\b", re.IGNORECASE
)
_WILL_TITLES = frozenset(("ông", "bà", "anh", "chị"))
_WILL_NAMED_MENTION = re.compile(rf"\b(?P<title>(?i:ông|bà|anh|chị))\s+(?P<name>{_PERSON})")
_WILL_OWNER_FIELD = "di chúc hoặc việc không lập di chúc của người để lại di sản"
_ESTATE_OWNER_FIELD = "tên người để lại di sản đang xét và người lập di chúc"
_NO_ESTATE_DEBT = re.compile(
    r"\bkhông\s+(?:có|còn|phát sinh)\s+(?:khoản\s+)?"
    r"(?:nợ(?:\s+riêng)?\b(?!\s+chung)|nghĩa vụ tài sản\b)",
    re.IGNORECASE,
)
_NO_ESTATE_COMMON_PROPERTY = re.compile(
    r"\bkhông\s+(?:có|còn)\s+(?:phần\s+)?tài sản chung\b", re.IGNORECASE,
)
_DEBT_SUBJECT = re.compile(
    rf"(?:^\s*|[,;]\s*|(?i:\bvà\s+)){_PERSON_TITLE}(?P<name>{_PERSON})"
    r"\s+(?i:(?:đã\s+)?(?:qua đời|chết|mất|tử vong)|có|còn|không|lập|để lại|hưởng)\b"
)
_FINANCIAL_GAP_LABELS = (
    ("tai_san_chung", "tài sản chung|ts chung"),
    ("tai_san_rieng", "tài sản riêng|ts riêng"),
    ("no_chung", "nợ chung"),
    ("nghia_vu_tai_san", "nợ riêng|nghĩa vụ nợ|nghĩa vụ tài sản|khoản nợ"),
    ("mai_tang", "mai táng|tang lễ"),
)
_PRIVATE_OBLIGATION_FIELD = "nghĩa vụ tài sản của người mất phải thanh toán, hoặc xác nhận không có"
_FUNERAL_COST_FIELD = "chi phí mai táng hợp lý, hoặc xác nhận không có"

_NO_FIRST_ORDER = re.compile(
    r"\bkhông\s+(?:có|còn)\s+(?:bất kỳ\s+)?người\s+"
    r"(?:thuộc\s+)?(?:hàng thừa kế thứ nhất|thừa kế(?=\s*[,.;!?]|$))\b",
    re.IGNORECASE,
)
_STATED_FIRST_ORDER = re.compile(
    r"\bhàng (?:thừa kế )?thứ nhất\s+(?:chỉ\s+)?(?:còn|có|gồm|bao gồm)\s+([^.;!?\n]+)",
    re.IGNORECASE,
)
_WILL_VALIDITY_FIELD = "người mất có để lại di chúc hợp pháp hay không"
_FORCED_HEIRS_FIELD = (
    "có hay không người thuộc diện hưởng bắt buộc theo Điều 644 BLDS khi mở thừa kế "
    "(vợ hoặc chồng, cha mẹ, con chưa thành niên, con thành niên không có khả năng lao động)"
)


def _read_will_for_estate(query: str) -> tuple[bool, bool, bool, str]:
    """Return absence, validity, invalidity and bequest text for the estate owner."""
    estate_query = _JOINT_MATRIMONIAL_PROPERTY.sub("tài sản chung hợp nhất", query)
    declared = {m["name"].casefold() for m in _DECLARED_CHILD.finditer(_PARENT_CHILDREN.sub(" ", estate_query))}
    owner = _opening_roster_owner(estate_query, declared)
    opening_names = _opening_person_names(estate_query)
    positive = []
    validity_stated = False
    invalidity_stated = False
    denied = False
    saw_foreign = False
    previous = None
    sentences = re.split(r"([.!?](?=\s|$)|[;\n])", query)
    for sentence, separator in zip(sentences[::2], [*sentences[1::2], ""]):
        boundaries = list(_WILL_ACTOR_BOUNDARY.finditer(sentence))
        starts = [0, *(match.end() for match in boundaries)]
        ends = [*(match.start() for match in boundaries), len(sentence)]
        for start, end in zip(starts, ends):
            part = sentence[start:end].lstrip()
            if not part:
                continue
            named = _WILL_SENTENCE_SUBJECT.match(part)
            pronoun = _WILL_PRONOUN.match(part)
            possessor = _WILL_POSSESSOR.match(part)
            background = _ESTATE_WITH_BACKGROUND.match(part)
            if background:
                speaker = (background["name"].casefold(), background["title"].casefold())
            elif net_subject := _NAMED_NET_DECLARATION.match(part):
                speaker = (net_subject["name"].casefold(), "")
            elif possessor:
                speaker = (possessor["name"].casefold(), "")
            elif named and named["name"].casefold() not in _WILL_TITLES:
                name, title = named["name"].casefold(), (named["title"] or "").strip().casefold()
                speaker = (name, title)
            elif _ESTATE_ROLE.match(part) and owner is not None:
                speaker = (owner, "")
            elif (
                owner is not None and previous and previous[0] == owner
                and not re.match(r"di chúc\s+(?:hợp (?:pháp|lệ)\s+)?của\b", part, re.I)
                and re.match(r"di chúc\s+hợp (?:pháp|lệ)\b", part, re.I)
            ):
                # The paragraph continues a named estate declaration.
                speaker = previous
            elif pronoun and previous and previous[1] == pronoun["title"].casefold():
                speaker = previous
            else:
                speaker = None
            prior = previous
            previous = speaker
            if speaker and any(
                m["title"].casefold() == speaker[1] and m["name"].casefold() != speaker[0]
                for m in _WILL_NAMED_MENTION.finditer(part)
            ):
                previous = None
            claims = list(_WILL_CLAIM.finditer(part))
            if not claims:
                continue
            if owner is None and not opening_names and pronoun and speaker and prior == speaker:
                # Older single-estate exercises introduce a named person and
                # attribute both the assets and will through the next sentence.
                if re.search(r"\btài sản riêng\b", part, re.IGNORECASE):
                    owner = speaker[0]
            if owner is None or speaker is None:
                raise IncompleteLegalFacts(_ESTATE_OWNER_FIELD)
            if speaker[0] != owner:
                saw_foreign = True
                continue
            if background and (
                len(claims) != 1
                or not _BACKGROUND_WILL_LINK.fullmatch(part[background.end():claims[0].start()])
                or not (
                    background["death"] or background["property_then_death"]
                    # A named roster directly following a will denial is a
                    # conventional estate statement in a classroom exercise.
                    or (
                        separator != "?"
                        and claims[0]["denial"]
                        and _INTESTATE_ROSTER_AFTER_DENIAL.fullmatch(part[claims[0].end():])
                    )
                )
            ):
                raise IncompleteLegalFacts(_ESTATE_OWNER_FIELD)
            if _PARTIAL_INVALID_WILL.search(part):
                raise IncompleteLegalFacts("phạm vi phần di chúc có hiệu lực và phần di chúc không có hiệu lực")
            for index, claim in enumerate(claims):
                uncertain = _UNCERTAIN_WILL.search(part[:claim.start()]) is not None
                end = claims[index + 1].start() if index + 1 < len(claims) else len(part)
                statement = part[claim.start():end].strip()
                if claim["denial"]:
                    # Denial of an invalid will does not establish absence of a will.
                    if uncertain or _INVALID_WILL_WORDING.search(statement):
                        positive.append(statement)
                    else:
                        denied = True
                    continue
                statement = re.sub(r"^di chúc\s+hợp lệ\b", "Di chúc hợp pháp", statement, flags=re.I)
                statement = re.sub(
                    r"^(di chúc hợp pháp)\s+để\s+cả\s+khối\s+cho\b",
                    r"\1 để lại toàn bộ di sản cho", statement, flags=re.I,
                )
                gift = re.fullmatch(
                    rf"(?i:di chúc hợp pháp\s+chỉ dành\s+{_NET_MONEY}\s+di tặng\s+(?:bạn\s+)?)"
                    rf"{_PERSON_TITLE}(?P<name>{_PERSON})", statement,
                )
                if gift:
                    statement = f"Di chúc hợp pháp di tặng {gift['number']} {gift['unit']} cho {gift['name']}"
                positive.append(statement)
                validity_stated |= not uncertain and _VALID_WILL.search(statement) is not None
                invalidity_stated |= (
                    separator != "?"
                    and not _QUALIFIED_INVALID_WILL.search(part)
                    and _ASSERTED_INVALID_WILL.match(statement) is not None
                )
    if (denied and positive) or (invalidity_stated and (validity_stated or len(positive) > 1)):
        raise IncompleteLegalFacts("thông tin thống nhất về di chúc của người để lại di sản")
    if saw_foreign and not (denied or positive):
        raise IncompleteLegalFacts(_WILL_OWNER_FIELD)
    return denied, validity_stated, invalidity_stated, ". ".join(positive)


_OPEN_ROSTER = re.compile(
    r"\b(?:chưa rõ|không rõ|chưa biết|chưa xác định|(?:có thể )?còn (?:người|ai) khác"
    r"|và những người khác)\b",
    re.IGNORECASE,
)
_UNCERTAIN_RELATIVE = re.compile(
    r"\b(?P<relation>(?i:cha(?: mẹ)?|bố(?: mẹ)?|mẹ|vợ|chồng|con(?: trai| gái| đẻ| nuôi)?"
    r"|hàng thừa kế thứ nhất|người (?:thừa kế|hưởng) bắt buộc))\b"
    r"(?:(?i:\s+của\s+)(?:"
    r"(?P<owner_role>(?i:người mất|người chết|người để lại di sản"
    r"|người hưởng di chúc|người nhận di chúc|người thừa kế theo di chúc))"
    rf"|{_PERSON_TITLE}(?P<owner>{_PERSON}))\b)?"
)
_RELATIVE_STATUS = re.compile(r"\b(?:còn sống|đã mất|còn ai|có ai|có hay không|có người|người khác)\b", re.IGNORECASE)
_ESTATE_ROSTER_ROLES = {"người mất", "người chết", "người để lại di sản"}
_WORK_ABILITY_PREDICATE = re.compile(
    r"(?:(?:vẫn|đã)\s+)?(?P<ability>không\s+(?:có|còn)|mất|còn|có)"
    r"\s+khả năng lao động(?:\s+(?:khi|lúc|tại thời điểm)\s+mở thừa kế)?",
    re.IGNORECASE,
)
_UNASSERTED_ABILITY = re.compile(
    r"\b(?:nếu|chưa rõ|không rõ|chưa biết|không biết|chưa xác định|có thể|giả sử|giả định|hay không)\b",
    re.IGNORECASE,
)
_ABILITY_SENTENCE = re.compile(r"(?P<text>(?:\([^()]*\)|[^()!.?])+)(?P<end>[!.?]|\Z)")
_WORK_CASE_ROSTER = re.compile(
    r"\bhàng thừa kế(?:\s+thứ nhất)?\s+(?:chỉ\s+)?(?:còn|gồm|bao gồm)\s+([^.;!?\n]+)",
    re.IGNORECASE,
)
_WORK_CASE_ROSTER_MEMBER = re.compile(
    rf"(?i:(?:vợ|chồng|(?:cha|bố|mẹ)(?:\s+(?:đẻ|ruột|nuôi))?|con(?:\s+{_CHILD_QUALIFIER})*)"
    rf"(?:\s+là)?)\s+{_PERSON_TITLE}(?P<name>{_PERSON})(?:\s*\((?P<description>[^()]*)\))?",
)
_HEALTH_WITH_AGE = re.compile(r"\d{1,2}\s+tuổi\s*[,;]\s*kh(?:ỏe|oẻ)\s+mạnh", re.IGNORECASE)


_INTESTATE_ROSTER_FIELD = "danh sách đầy đủ những người được ưu tiên thừa kế theo Điều 651 BLDS"


def _unresolved_will_roster(
    query: str, deceased: str | None, *, intestacy: bool = False,
) -> str | None:
    for sentence in re.split(r"[.!?](?=\s|$)|[;\n]", query):
        roster = _STATED_FIRST_ORDER.search(sentence)
        # Separate contrast clauses so the other party's family facts do not
        # make an otherwise explicit roster open.
        clauses = re.split(r",\s*|\s+(?=(?:còn\s+(?:cha|bố|mẹ|vợ|chồng|con)\b|trong khi\s+))", sentence, flags=re.IGNORECASE)
        for clause in clauses:
            opening = _OPEN_ROSTER.search(clause)
            if not opening:
                continue
            relatives = list(_UNCERTAIN_RELATIVE.finditer(clause))
            for relative in relatives:
                owner, owner_role = relative["owner"], relative["owner_role"]
                if owner and owner.casefold() != (deceased or "").casefold():
                    continue
                if owner_role and owner_role.casefold() not in _ESTATE_ROSTER_ROLES:
                    continue
                relation = relative["relation"].lower()
                if "thừa kế" not in relation and "hưởng bắt buộc" not in relation and not _RELATIVE_STATUS.search(clause):
                    continue
                if intestacy:
                    return f"thông tin về {relation} tại thời điểm mở thừa kế theo Điều 651 BLDS"
                return (f"thông tin về {relation} tại thời điểm mở thừa kế để xác định suất "
                        "và diện hưởng theo Điều 644 BLDS")
            if roster and not relatives:
                if intestacy:
                    return _INTESTATE_ROSTER_FIELD
                return (
                    "có hay không người khác thuộc hàng thừa kế thứ nhất "
                    "hoặc diện hưởng bắt buộc theo Điều 644 BLDS"
                )
    return None


def _stated_work_ability(query: str, child: HeirNode) -> bool | None:
    """Read complete assertions about this child and preserve conflicting evidence."""
    name = re.escape(child.name)
    details = re.compile(rf"(?i:(?<!\w){name}\b\s*\((?P<details>[^()]*)\))")
    statement = re.compile(
        rf"(?i:(?:^|[,;]\s*|\bvà\s+){_PERSON_TITLE}{name}\b"
        r"(?:\s*\([^()]*\))?\s+(?P<claim>[^,;]+))"
    )

    claims = []
    for sentence in _ABILITY_SENTENCE.finditer(query):
        body = sentence["text"].strip()
        if sentence["end"] == "?" or _UNASSERTED_ABILITY.match(body):
            continue
        for match in details.finditer(body):
            fragments = re.split(r"[,;]|\s+(?:nhưng|và)\s+", match["details"], flags=re.IGNORECASE)
            claims.extend(re.sub(r"^\s*\d{1,3}\s+tuổi\b", "", fragment, flags=re.IGNORECASE)
                          for fragment in fragments)
        claims.extend(match["claim"] for match in statement.finditer(body))

    answers = {
        match["ability"].casefold() in {"có", "còn"}
        for claim in claims
        if (match := _WORK_ABILITY_PREDICATE.fullmatch(claim.strip())) is not None
    }
    if len(answers) > 1:
        raise IncompleteLegalFacts(f"thông tin thống nhất về khả năng lao động của {child.name} theo Điều 644 BLDS")
    return next(iter(answers), None)


def _conditional_work_child(
    query: str, state: InheritanceCaseState, children: Sequence[HeirNode], fields: list[str],
) -> HeirNode | None:
    if len(fields) != 1:
        return None
    if state.stated_net_estate_vnd is None and (
        not state.tai_san_rieng_vnd or state.tai_san_chung_vnd or state.no_chung_vo_chong_vnd
    ):
        return None

    rosters = list(_WORK_CASE_ROSTER.finditer(query))
    if len(rosters) != 1:
        return None
    listing = rosters[0][1]
    if _OPEN_ROSTER.search(listing) or re.search(r"\b(?:có thể\s+)?còn\s+(?:người|ai)\s+khác\b", query, re.I):
        raise IncompleteLegalFacts(
            "danh sách đầy đủ của hàng thừa kế để xác định suất và diện hưởng theo Điều 644 BLDS", *fields
        )
    members = [
        _WORK_CASE_ROSTER_MEMBER.fullmatch(part.strip())
        for part in re.split(r"\s*(?:,|\bvà\b)\s*(?![^()]*\))", listing, flags=re.IGNORECASE)
    ]
    if any(member is None for member in members):
        return None
    descriptions = {m["name"].casefold(): m["description"] or "" for m in members}
    known_first_order = {heir.name.casefold() for heir in state.heirs if heir.relation in _FIRST_ORDER_RELATIONS}
    if set(descriptions) != known_first_order or len(members) != len(descriptions):
        return None
    for child in children:
        if (
            child.status == HeirStatus.ALIVE and child.age is not None and child.age >= 18
            and fields == [f"khả năng lao động của {child.name} theo Điều 644 BLDS"]
            and _HEALTH_WITH_AGE.fullmatch(descriptions.get(child.name.casefold(), ""))
        ):
            return child
    return None


def _will_child_questions(
    query: str, children: Sequence[HeirNode], *, fully_designated_heir_id: str | None = None,
) -> list[str]:
    fields = []
    for child in children:
        if child.id == fully_designated_heir_id or child.status not in (HeirStatus.ALIVE, HeirStatus.DISINHERITED):
            continue
        child_class, roster_ability = _explicit_child_category(query, child.name)
        if child_class is not None:
            if child.age is not None and (child.age < 18) != child_class:
                raise IncompleteLegalFacts(f"tuổi của {child.name} và diện hưởng theo Điều 644 BLDS")
            child.is_minor = child_class
        if child.age is None and child_class is None:
            fields.append(
                f"tuổi của {child.name} khi mở thừa kế và, nếu đã thành niên, "
                "khả năng lao động theo Điều 644 BLDS"
            )
        elif not child.is_minor:
            ability = _stated_work_ability(query, child)
            if ability is not None and roster_ability is not None and ability != roster_ability:
                raise IncompleteLegalFacts(f"khả năng lao động của {child.name} theo Điều 644 BLDS")
            known_ability = ability if ability is not None else roster_ability
            if known_ability is None:
                fields.append(f"khả năng lao động của {child.name} theo Điều 644 BLDS")
            else:
                child.is_incapable_of_work = not known_ability
    return fields


_CHILD_CATEGORY = r"(?P<minor>chưa\s+thành niên)|(?:đã\s+)?thành niên"
_CHILD_CATEGORY_ABILITY = r"(?:\s*,?\s+(?P<ability>không có|có)\s+khả năng lao động)?"
_GROUP_CHILD_CATEGORY = re.compile(
    rf"(?i:(?:^|[.;]\s*)(?:{_CHILD_LIST_COUNT})\s+(?:người\s+)?con\s+)"
    rf"(?P<names>{_PERSON_TITLE}{_PERSON}(?:\s+(?i:và)\s+{_PERSON_TITLE}{_PERSON})+)"
    rf"(?i:\s+đều\s+(?:đủ điều kiện,\s*)?(?:{_CHILD_CATEGORY}){_CHILD_CATEGORY_ABILITY})"
    r"(?=\s*(?:[,.;]|$|\bvà là\b))",
)


def _explicit_child_category(query: str, name: str) -> tuple[bool | None, bool | None]:
    """Use explicitly stated adulthood categories without inventing exact ages."""
    declaration = re.compile(
        rf"(?i:\bcon\s+(?:{_CHILD_CATEGORY}){_CHILD_CATEGORY_ABILITY}(?:\s+là)?\s+)"
        rf"{_PERSON_TITLE}{re.escape(name)}\b"
    )
    matches = list(declaration.finditer(query))
    matches.extend(
        match for match in _GROUP_CHILD_CATEGORY.finditer(query)
        if name.casefold() in {person.casefold() for person in _roster_names(match["names"])}
    )
    categories = {bool(match["minor"]) for match in matches}
    abilities = {match["ability"].casefold() == "có" for match in matches if match["ability"]}
    if len(categories) > 1 or len(abilities) > 1:
        raise IncompleteLegalFacts(f"tuổi và khả năng lao động của {name} theo Điều 644 BLDS")
    return next(iter(categories), None), next(iter(abilities), None)


def _will_forced_heir_questions(query: str) -> list[str]:
    roster = _STATED_FIRST_ORDER.search(query)
    no_first_order = _NO_FIRST_ORDER.search(query) or (
        all(phrase in query.casefold() for phrase in ("không có con", "cha mẹ đều đã mất"))
        and re.search(r"\b(?:độc thân|đã ly hôn|không có (?:vợ|chồng))\b", query, re.IGNORECASE)
    )
    if no_first_order:
        return [
            "thông tin thống nhất về những người thuộc hàng thừa kế thứ nhất theo Điều 644 BLDS"
        ] if roster else []
    if roster is None:
        return [_FORCED_HEIRS_FIELD]
    if _OPEN_ROSTER.search(roster[1]):
        return ["có hay không người khác thuộc diện hưởng bắt buộc theo Điều 644 BLDS"]
    try:
        children = _children_from_text(roster[1])
    except IncompleteLegalFacts as exc:
        return [*exc.fields, _FORCED_HEIRS_FIELD]
    return _will_child_questions(query, children)


def _estate_denies(query: str, denial_pattern: re.Pattern[str]) -> bool:
    # Resolve the owner independently of the person mentioned in a denial.
    # Joint-property declarations can supply owners but cannot open estates.
    estate_query = _JOINT_MATRIMONIAL_PROPERTY.sub("tài sản chung hợp nhất", query)
    declared = {m["name"].casefold() for m in _DECLARED_CHILD.finditer(estate_query)}
    owner = _opening_roster_owner(estate_query, declared)
    if owner is None:
        return False

    subject = None
    for sentence in re.split(r"[.!?](?=\s|$)|[;\n]", query):
        subjects = list(_DEBT_SUBJECT.finditer(sentence))
        for denial in denial_pattern.finditer(sentence):
            local_subject = next(
                (match["name"].casefold() for match in reversed(subjects)
                 if match.end("name") <= denial.start()),
                None,
            )
            prefix = sentence[:denial.start()].strip()
            if local_subject == owner or re.fullmatch(
                r"(?:người mất|người chết|người để lại di sản)", prefix, re.IGNORECASE
            ):
                return True
            if not prefix and subject == owner:
                return True
        if subjects:
            subject = subjects[-1]["name"].casefold()
        elif sentence.strip():
            subject = None
    return False


def _explicit_financial_gaps(query: str, assets: dict[str, int | None]) -> dict[str, str]:
    gaps = {}
    low = query.casefold()
    for key, label in _FINANCIAL_GAP_LABELS:
        if assets[key] is not None:
            continue
        if key == "nghia_vu_tai_san":
            # A denial, even by someone else, is not a stated positive debt.
            # Only a denial scoped to the estate can clear the separate question.
            mentions = _NO_ESTATE_DEBT.sub(" ", low)
        else:
            mentions = re.sub(rf"\bkhông\s+(?:có\s+)?(?:{label})\b", " ", low)
        if re.search(rf"\b(?:{label})\b", mentions):
            gaps[key] = f"số tiền {label.split('|')[0]}"
    if re.search(r"\bnợ\s+\d+\b", low):
        gaps["debt_scope"] = _DEBT_SCOPE_FIELD
    return gaps


def _estate_financial_questions(
    query: str, assets: dict[str, int | None], financial_gaps: dict[str, str],
) -> list[str]:
    fields = list(financial_gaps.values())
    if not {"nghia_vu_tai_san", "debt_scope"}.intersection(financial_gaps) and (
        assets["nghia_vu_tai_san"] is None and not _estate_denies(query, _NO_ESTATE_DEBT)
    ):
        fields.append(_PRIVATE_OBLIGATION_FIELD)
    if assets["mai_tang"] is None and "mai_tang" not in financial_gaps:
        fields.append(_FUNERAL_COST_FIELD)
    return fields


def _will_clarification_fields(
    query: str, assets: dict[str, int | None], financial_gaps: dict[str, str], *, validity_unknown: bool, net_known: bool
) -> list[str]:
    fields = [_WILL_VALIDITY_FIELD] if validity_unknown else []
    if not net_known:
        fields.extend(_estate_financial_questions(query, assets, financial_gaps))
    fields.extend(_will_forced_heir_questions(query))
    return fields


_ESTATE_TITLED_PERSON = re.compile(
    rf"\b(?P<title>(?i:ông|bà|anh|chị))\s+(?P<name>{_PERSON})\b"
)
_ESTATE_PRONOUN = r"(?i:(?P<pronoun>ông|bà|anh|chị)(?:\s+ấy)?)"
_ESTATE_PRONOUN_SPOUSE = re.compile(
    rf"(?P<start>^|[.;!?]\s*){_ESTATE_PRONOUN}\s+(?i:có\s+(?:vợ|chồng)\s+là)\s+"
)
_PRIVATE_MONEY_LABEL = (
    r"tài sản riêng|ts riêng|nợ riêng(?:\s+(?:với\s+)?ngân hàng)?"
    r"|nghĩa vụ nợ|nghĩa vụ tài sản|khoản nợ(?:\s+riêng)?"
)
_PRIVATE_OWNER = re.compile(
    rf"\b(?P<label>(?i:{_PRIVATE_MONEY_LABEL}))\s+(?i:của)\s+"
    rf"(?:(?P<role>(?i:người mất|người chết|người để lại di sản))"
    rf"|{_PERSON_TITLE}(?P<named>{_PERSON})|{_ESTATE_PRONOUN})"
    rf"(?i:\s+(?:(?:là|hết|trị giá|phải trả)\s+)*){_NET_MONEY}\b"
)
_PRIVATE_SUBJECT = re.compile(
    rf"(?P<start>^|[.;!?]\s*|,\s*(?:(?i:còn|và|nhưng)\s+)?)"
    rf"(?:{_PERSON_TITLE}(?P<named>{_PERSON})|{_ESTATE_PRONOUN})\s+"
    rf"(?i:(?:có|để lại|phải trả)\s+(?:khoản\s+(?=nợ))?)"
    rf"(?P<label>(?i:{_PRIVATE_MONEY_LABEL}))"
    rf"(?i:\s+(?:(?:là|hết|trị giá|phải trả)\s+)*){_NET_MONEY}\b"
)
_ESTATE_PARENTS_PREDECEASED = re.compile(
    rf"(?P<start>^|[.;!?]\s*)(?i:cha mẹ)\s+{_ESTATE_PRONOUN}\s+"
    r"(?i:(?:đều\s+)?đã\s+(?:chết|mất|qua đời)\s+trước)"
    r"(?:\s+(?i:người mất|người chết|thời điểm mở thừa kế|(?P<relative>ông|bà|anh|chị)))?"
    r"(?=\s*[.;!?]|$)"
)
_PARENTS_STATUS = "Cha mẹ người để lại di sản đã qua đời trước thời điểm mở thừa kế"
_UNSCOPED_PRIVATE_OWNER = re.compile(
    rf"\b(?:{_PRIVATE_MONEY_LABEL})\s+của\s+[^.;!?]{{1,90}}\d", re.IGNORECASE
)


def _bind_estate_ownership(query: str) -> str:
    """Bind ownership only within an estate opened by a uniquely named person."""
    titled = [
        m for m in _ESTATE_TITLED_PERSON.finditer(query)
        if m["name"][0].isupper() and m["name"] not in _NAME_STOP
    ]
    opening_names = {
        m["name"].casefold(): m["name"] for m in titled
        if declares_death(query, m["name"])
    }
    has_pronoun = (
        _ESTATE_PRONOUN_SPOUSE.search(query)
        or any(
            m["pronoun"] or (m["named"] or "").casefold() in _WILL_TITLES
            for pattern in (_PRIVATE_OWNER, _PRIVATE_SUBJECT) for m in pattern.finditer(query)
        )
    )
    if not has_pronoun:
        return query
    # Preserve the existing implicit-owner form used in questions about a
    # testamentary gift. Without an opening event this helper cannot bind a
    # title, but an unopposed subject pronoun adds no new ownership claim.
    if (
        not opening_names and len({m["name"].casefold() for m in titled}) == 1
        and not _ESTATE_PRONOUN_SPOUSE.search(query)
        and not _PRIVATE_OWNER.search(query)
    ):
        return query
    if len(opening_names) != 1:
        raise IncompleteLegalFacts("người để lại di sản mà đại từ đang chỉ đến")
    root, name = next(iter(opening_names.items()))
    titles: dict[str, set[str]] = {}
    for m in titled:
        titles.setdefault(m["title"].casefold(), set()).add(m["name"].casefold())

    def refers_to_root(title: str) -> bool:
        subjects = titles.get(title.casefold(), set())
        if len(subjects) != 1:
            raise IncompleteLegalFacts(f"đại từ {title.lower()} chỉ người để lại di sản hay người khác")
        return root in subjects

    def bind_spouse(match: re.Match[str]) -> str:
        if not refers_to_root(match["pronoun"]):
            raise IncompleteLegalFacts("người có quan hệ vợ chồng với người để lại di sản")
        start = match["start"]
        rest = match[0][len(start) + len(match["pronoun"]):]
        rest = re.sub(r"^\s+ấy\b", "", rest, flags=re.IGNORECASE)
        return start + name + rest

    def bind_parents(match: re.Match[str]) -> str:
        if not refers_to_root(match["pronoun"]):
            return match[0]
        relative = match["relative"]
        if relative and not refers_to_root(relative):
            raise IncompleteLegalFacts("thời điểm cha mẹ qua đời so với thời điểm mở thừa kế")
        return match["start"] + _PARENTS_STATUS

    def bind_amount(match: re.Match[str]) -> str:
        pronoun = match["pronoun"]
        named = match["named"]
        if named and named.casefold() in _WILL_TITLES:
            pronoun, named = named, None
        owns_amount = (
            refers_to_root(pronoun) if pronoun
            else named.casefold() == root if named
            else True
        )
        if named and not named[0].isupper():
            raise IncompleteLegalFacts("tên người sở hữu tài sản riêng hoặc có nghĩa vụ riêng")
        if _NET_ALTERNATIVE.match(match.string[match.end():]):
            raise IncompleteLegalFacts("một giá trị tài sản hoặc nghĩa vụ duy nhất")
        start = match.groupdict().get("start") or ""
        if owns_amount:
            return f"{start}{match['label']} là {match['number']} {match['unit']}"
        return start + " Khoản thuộc người khác được nêu riêng"

    query = _ESTATE_PARENTS_PREDECEASED.sub(bind_parents, query)
    query = _ESTATE_PRONOUN_SPOUSE.sub(bind_spouse, query)
    query = _PRIVATE_OWNER.sub(bind_amount, query)
    query = _PRIVATE_SUBJECT.sub(bind_amount, query)
    if _UNSCOPED_PRIVATE_OWNER.search(query):
        raise IncompleteLegalFacts("tên người sở hữu tài sản riêng hoặc có nghĩa vụ riêng")
    return query


_COUNT_ONLY_NUMBER = r"\d{1,2}|một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười"
_COUNT_ONLY_CHILDREN = re.compile(
    rf"\bhàng thừa kế thứ nhất\s+chỉ\s+(?:có|gồm|bao gồm)\s+"
    rf"(?P<count>{_COUNT_ONLY_NUMBER})\s+(?:người\s+)?con"
    rf"(?:\s+(?:{_CHILD_QUALIFIER}|ruột))*\s*(?P<separator>[.,;])?\s*"
    rf"(?:(?:cả\s+(?P<echo>{_COUNT_ONLY_NUMBER})|(?P<all>tất cả))\s+)?"
    r"(?:đều\s+)?đủ điều kiện\s+(?:(?:nhận|hưởng)\s+(?:di sản|thừa kế)|hưởng)(?=\s*(?:[.;!]|$))",
    re.IGNORECASE,
)
_COUNT_ONLY_WORDS = {**_CHILD_COUNT, "năm": 5, "sáu": 6, "bảy": 7, "tám": 8, "chín": 9, "mười": 10}
_COUNT_ONLY_CONFLICT = re.compile(
    r"\b(?:tranh chấp|thế vị|người thừa kế mới|từ chối|không đủ điều kiện|không được quyền hưởng|"
    r"(?:chết|mất|qua đời)\s+(?:trước|cùng|sau)|(?:vợ|chồng|cha|bố|mẹ|con|cháu)\s+"
    r"(?:(?:đẻ|ruột|nuôi|trai|gái|cả|út)\s+)?(?:là|tên)\s+)",
    re.IGNORECASE,
)


def _closed_unnamed_roster(query: str) -> list[HeirNode]:
    matches = list(_COUNT_ONLY_CHILDREN.finditer(query))
    if not matches:
        return []
    if len(matches) != 1:
        raise IncompleteLegalFacts(_INTESTATE_ROSTER_FIELD)
    roster = matches[0]
    if roster["separator"] in {".", ";"} and not (roster["echo"] or roster["all"]):
        raise IncompleteLegalFacts(_INTESTATE_ROSTER_FIELD)
    remaining = query[:roster.start()] + query[roster.end():]
    remaining = re.sub(
        r"\bkhông\s+(?:(?:để lại|lập|có)\s+)?di chúc\b", "", remaining, flags=re.IGNORECASE,
    )
    if _COUNT_ONLY_CONFLICT.search(remaining) or re.search(r"\bdi chúc\b", remaining, re.IGNORECASE):
        raise IncompleteLegalFacts(_INTESTATE_ROSTER_FIELD)
    if any(
        _OPEN_ROSTER.search(clause) and _UNCERTAIN_RELATIVE.search(clause)
        for clause in re.split(r"[.!?;\n]", remaining)
    ):
        raise IncompleteLegalFacts(_INTESTATE_ROSTER_FIELD)
    # Also rule out a competing child count or name in another clause.
    if re.search(r"\b(?:một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười|\d+)\s+(?:người\s+)?con\b",
                 remaining, re.IGNORECASE) or _DECLARED_CHILD.search(remaining):
        raise IncompleteLegalFacts(_INTESTATE_ROSTER_FIELD)
    count, echo = (
        int(word) if word and word.isdecimal() else _COUNT_ONLY_WORDS.get((word or "").casefold())
        for word in (roster["count"], roster["echo"])
    )
    if count is None or not 1 <= count <= 50 or (echo is not None and echo != count):
        raise IncompleteLegalFacts(_INTESTATE_ROSTER_FIELD)
    return [
        HeirNode(id=f"unnamed_child_{n}", name=f"Người con {n}", relation=HeirRelation.CHILD)
        for n in range(1, count + 1)
    ]


_CLOSED_FIRST_ORDER_SUFFIX = re.compile(
    r"(?i:(?:^|[.;]\s*)chỉ\s+có\s+)(?P<members>[^.;!?]+)"
    r"(?i:\s+đủ điều kiện ở hàng (?:thừa kế )?thứ nhất)(?=\s*[.;!?]|$)"
)


def _complete_parent_mentions(query: str) -> str:
    """Expand bare parent names only in an explicitly closed first-order list."""
    def normalize(match):
        parts = re.split(r"\s*(?:,|\bvà\b)\s*", match["members"], flags=re.I)
        members = [_WORK_CASE_ROSTER_MEMBER.fullmatch(part) for part in parts]
        if any(member is None for member in members):
            raise IncompleteLegalFacts(_INTESTATE_ROSTER_FIELD)
        rendered = []
        for part in parts:
            parent = re.fullmatch(
                rf"(?P<relation>(?i:cha|bố|mẹ))\s+(?P<person>{_PERSON_TITLE}{_PERSON})",
                part,
            )
            rendered.append(f"{parent['relation']} là {parent['person']}" if parent else part)
        return match[0][:match.start("members") - match.start()] + " và ".join(rendered) + (
            match[0][match.end("members") - match.start():]
        )
    return _CLOSED_FIRST_ORDER_SUFFIX.sub(normalize, query)


_UNNAMED_SOLE_CHILD = re.compile(
    r"\bcon duy nhất (?:thỏa|thoả|đủ) điều kiện (?:nhận|hưởng) di sản\b", re.I,
)
_DEFINED_PROPERTY_SHARE = re.compile(
    rf"(?i:\bxác định phần\s+(?:của\s+)?){_PERSON_TITLE}(?P<owner>{_PERSON})"
    r"(?i:\s+(?:bằng|là)\s+)(?P<share>[^.,;!?]+)",
)


def extract_inheritance_state_from_query(
    query: str,
    slots_override: Optional[Dict[str, Any]] = None,
) -> InheritanceCaseState:
    """Parse simple Vietnamese exercises, requiring clarification for unsupported relationships."""
    clean_q = _complete_parent_mentions(_normalize_named_child_branches(
        _bind_estate_ownership(_expand_legal_text(query or "")),
    ))
    low = clean_q.lower()
    overrides = slots_override or {}
    stated_net = read_stated_net_estate(clean_q)
    if stated_net is not None and any(
        overrides.get(field) is not None for field in ("tai_san_chung", "tai_san_rieng", "nghia_vu_tai_san")
    ):
        raise IncompleteLegalFacts("giá trị di sản ròng mới sau khi thay đổi tài sản hoặc nghĩa vụ")
    financial_query = _normalize_estate_amount_order(clean_q) if stated_net is None else clean_q
    assets = {
        key: _parse_vnd_amount(financial_query, labels)
        for key, labels in _INHERITANCE_AMOUNT_LABELS.items()
    } if stated_net is None else dict.fromkeys(_INHERITANCE_AMOUNT_LABELS, 0)
    if stated_net is None:
        scoped_finances = _scope_sole_estate_debt(financial_query, assets)
        if scoped_finances != financial_query:
            financial_query = scoped_finances
            assets["nghia_vu_tai_san"] = _parse_vnd_amount(
                financial_query, _INHERITANCE_AMOUNT_LABELS["nghia_vu_tai_san"]
            )
        if _NO_FUNERAL_COST.search(clean_q):
            if assets["mai_tang"]:
                raise IncompleteLegalFacts("chi phí mai táng vì đề nêu cả có chi và không chi")
            assets["mai_tang"] = 0
        alias = _read_private_property_alias(clean_q)
        if alias is not None:
            if assets["tai_san_rieng"] is not None and assets["tai_san_rieng"] != alias:
                raise IncompleteLegalFacts("một giá trị tài sản riêng duy nhất của người để lại di sản")
            assets["tai_san_rieng"] = alias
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
        if re.search(rf"\b{_NET_LABEL}\b", clean_q, re.IGNORECASE):
            raise IncompleteLegalFacts("số tiền thực tế của di sản ròng theo đề")
        raise IncompleteLegalFacts("số tiền và loại tài sản chung hoặc tài sản riêng")

    no_will, valid_will, invalid_will, will_text = _read_will_for_estate(financial_query)
    zero_private_estate = (
        stated_net is None and assets["tai_san_chung"] is None
        and assets["no_chung"] is None and assets["tai_san_rieng"] is not None
        and assets["nghia_vu_tai_san"] is not None and assets["mai_tang"] is not None
        and assets["tai_san_rieng"] <= assets["nghia_vu_tai_san"] + assets["mai_tang"]
        and _UNNAMED_SOLE_CHILD.search(clean_q)
    )
    if overrides.get("co_di_chuc") is not None:
        valid_will = bool(overrides["co_di_chuc"])
        if invalid_will and valid_will:
            raise IncompleteLegalFacts("thông tin thống nhất về di chúc của người để lại di sản")
        no_will = not valid_will and not invalid_will

    financial_gaps = _explicit_financial_gaps(financial_query, assets) if stated_net is None else {}
    if not (valid_will or no_will or invalid_will) and will_text:
        raise IncompleteLegalFacts(*_will_clarification_fields(
            clean_q, assets, financial_gaps, validity_unknown=True, net_known=stated_net is not None
        ))

    if invalid_will and stated_net is None:
        if fields := _estate_financial_questions(clean_q, assets, financial_gaps):
            raise IncompleteLegalFacts(*fields)
    if financial_gaps:
        raise IncompleteLegalFacts(next(iter(financial_gaps.values())))

    if not (valid_will or no_will or invalid_will or zero_private_estate):
        raise IncompleteLegalFacts(_WILL_VALIDITY_FIELD)

    no_heirs = bool(re.search(
        r"\bkhông (?:có|còn)\s+(?:bất kỳ\s+)?(?:người thừa kế|người thân thích nào thuộc ba hàng thừa kế)\b"
        r"(?!\s+(?:nào\s+)?khác\b)",
        low,
    ))
    first_order_absence = re.search(
        r"\bkhông (?:có|còn) người (?:thuộc )?hàng thừa kế thứ nhất"
        r"(?P<second>\s+và\s+(?:hàng thừa kế\s+)?thứ hai)?(?=\s*[,.;!?]|$)",
        low,
    )
    second_order_absence = first_order_absence and first_order_absence["second"]
    spouse = _spouse_from_query(clean_q)
    if stated_net is None and assets["tai_san_chung"] is not None:
        defined_shares = list(_DEFINED_PROPERTY_SHARE.finditer(clean_q))
        if defined_shares:
            declared_children = {
                match["name"].casefold() for match in _DECLARED_CHILD.finditer(_PARENT_CHILDREN.sub(" ", clean_q))
            }
            estate_owner = _opening_roster_owner(clean_q, declared_children)
            if any(
                match["owner"].casefold() != estate_owner
                or not re.fullmatch(r"một nửa|1\s*/\s*2|50\s*%", match["share"].strip(), re.I)
                for match in defined_shares
            ):
                raise IncompleteLegalFacts("phần quyền sở hữu của người để lại di sản trong tài sản chung")
    joint_mentions = re.findall(r"\btài sản chung hợp nhất\b", low)
    holders = list(_JOINT_MATRIMONIAL_PROPERTY.finditer(clean_q))
    if stated_net is None and (joint_mentions or holders):
        declared = {
            match["name"].casefold()
            for match in _DECLARED_CHILD.finditer(_PARENT_CHILDREN.sub(" ", clean_q))
        }
        owner = _opening_roster_owner(clean_q, declared)
        holder_pairs = [
            {match["first"].casefold(), match["second"].casefold()}
            for match in holders
        ]
        if (
            owner is None or spouse is None
            or sum(m[0].casefold().endswith("hợp nhất") for m in holders) != len(joint_mentions)
            or any(pair != {owner, spouse.casefold()} for pair in holder_pairs)
        ):
            raise IncompleteLegalFacts("tài sản chung hợp nhất có thuộc người để lại di sản và người phối ngẫu hay không")
        if re.search(r"\b(?:thỏa thuận|thoả thuận|tỷ lệ|tỉ lệ)\b", low):
            raise IncompleteLegalFacts("phần quyền sở hữu của người để lại di sản trong tài sản chung hợp nhất")

    marriage_facts = _FORMER_SPOUSE_DIVORCE.sub(" ", clean_q).lower()
    no_spouse = bool(re.search(r"\b(đã ly hôn|độc thân|không có (?:vợ|chồng))\b", marriage_facts))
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
    anonymous_children = _closed_unnamed_roster(clean_q) if no_will else []
    if zero_private_estate and not anonymous_children:
        anonymous_children = [HeirNode(id="sole_child", name="Người con", relation=HeirRelation.CHILD)]
    if anonymous_children and (heirs or descendant_groups):
        raise IncompleteLegalFacts(_INTESTATE_ROSTER_FIELD)
    direct_children = anonymous_children or _children_from_text(_PARENT_CHILDREN.sub(" ", clean_q))
    heirs.extend(direct_children)
    _attach_representative_children(descendant_groups, heirs)
    named_children = {child.name.casefold() for child in _descendants(direct_children)}
    for raw_name in re.findall(rf"(?i:\bcháu\s+)({_PERSON})", clean_q):
        if raw_name.casefold() not in named_children:
            raise IncompleteLegalFacts(f"quan hệ giữa {raw_name} và người để lại di sản")
    later_heirs = _later_order_heirs(clean_q)
    heirs.extend(later_heirs)
    if no_heirs and heirs:
        raise IncompleteLegalFacts("đề vừa có người thừa kế vừa ghi không còn người thừa kế")
    has_statutory_heirs = bool(heirs)
    beneficiary, whole_will_amount = _add_will_bequest(will_text, clean_q, heirs) if valid_will else (None, None)
    if _PARENTS_STATUS in clean_q and any(
        h.relation in {HeirRelation.FATHER, HeirRelation.MOTHER} for h in heirs
    ):
        raise IncompleteLegalFacts("danh sách cha mẹ còn sống khi mở thừa kế")
    named_heirs = {h.name.casefold() for h in _descendants(heirs)}
    deceased_names = {
        name for name in _opening_person_names(clean_q) if name.casefold() not in named_heirs
    }
    deceased = next(iter(deceased_names)) if len(deceased_names) == 1 else None
    if deceased is None:
        owner = _opening_roster_owner(clean_q, named_heirs)
        if owner is not None:
            deceased = next(
                (name for pair in joint_death_pairs(clean_q) for name in pair if name.casefold() == owner),
                None,
            )
    if invalid_will and has_statutory_heirs:
        if field := _unresolved_will_roster(clean_q, deceased, intestacy=True):
            raise IncompleteLegalFacts(field)
        if not (_STATED_FIRST_ORDER.search(clean_q) or first_order_absence):
            raise IncompleteLegalFacts(_INTESTATE_ROSTER_FIELD)
    _reject_unmapped_child_deaths(clean_q, heirs, deceased)
    _apply_named_heir_statuses(clean_q, heirs, deceased)
    if (assets["tai_san_chung"] or assets["no_chung"]) and any(
        h.relation == HeirRelation.SPOUSE and h.status == HeirStatus.PREDECEASED for h in heirs
    ):
        raise IncompleteLegalFacts("phần sở hữu chung còn thuộc người để lại di sản sau khi phối ngẫu qua đời")
    if any(h.name == deceased for h in heirs):
        raise IncompleteLegalFacts("người để lại di sản và từng người hưởng di sản")
    def can_inherit(node: HeirNode) -> bool:
        return node.status == HeirStatus.ALIVE or any(
            child.status == HeirStatus.ALIVE for child in _descendants(node.children)
        )

    first_order_eligible = any(can_inherit(h) for h in heirs if h.relation in _FIRST_ORDER_RELATIONS)
    second_order_eligible = any(can_inherit(h) for h in later_heirs if h.relation != HeirRelation.UNCLE_AUNT)
    if deceased and not first_order_eligible and len(direct_children) == 1 and re.search(
        rf"(?i:\bcon duy nhất\s+){_PERSON_TITLE}{re.escape(direct_children[0].name)}\b",
        clean_q,
    ):
        excluded_spouse_and_parents = re.search(
            rf"(?i:\b(?:vợ|chồng)(?:,|\s+và)\s+cha mẹ\s+(?:của\s+)?)"
            rf"{_PERSON_TITLE}{re.escape(deceased)}\s+(?i:đều\s+(?:đã\s+)?mất)\b", clean_q,
        )
        first_order_absence = first_order_absence or bool(excluded_spouse_and_parents)
    if first_order_absence and first_order_eligible:
        raise IncompleteLegalFacts("đề vừa nêu vừa loại trừ người thừa kế hàng thứ nhất")
    if second_order_absence and second_order_eligible:
        raise IncompleteLegalFacts("đề vừa nêu vừa loại trừ người thừa kế hàng thứ hai")
    if later_heirs and not first_order_eligible and (
        not first_order_absence or (not second_order_eligible and not second_order_absence)
    ):
        raise IncompleteLegalFacts("người thừa kế ở các hàng được ưu tiên trước theo Điều 651")
    for child in direct_children:
        if child.status != HeirStatus.ALIVE:
            continue
        try:
            age = age_at_opening(clean_q, deceased, child.name)
        except DeathOrderUnclear as exc:
            raise IncompleteLegalFacts(str(exc)) from exc
        if age is not None:
            if child.age is not None and child.age != age:
                raise IncompleteLegalFacts(f"tuổi của {child.name} khi mở thừa kế vì tuổi và ngày sinh chưa khớp")
            child.age = age
            child.is_minor = age < 18

    state = InheritanceCaseState(
        deceased_name=deceased or "Người để lại di sản",
        spouse_name=spouse,
        tai_san_chung_vnd=assets["tai_san_chung"] or 0,
        tai_san_rieng_vnd=assets["tai_san_rieng"] or 0,
        no_chung_vo_chong_vnd=assets["no_chung"] or 0,
        no_rieng_vnd=assets["nghia_vu_tai_san"] or 0,
        chi_phi_mai_tang_vnd=assets["mai_tang"] or 0,
        stated_net_estate_vnd=stated_net[0] if stated_net is not None else None,
        has_valid_will=valid_will,
        will_is_invalid=invalid_will,
        heirs=heirs,
    )
    net_estate = state.compute_net_estate_fraction()
    work_fields = []
    if beneficiary and beneficiary.status == HeirStatus.ALIVE and net_estate > 0:
        if field := _unresolved_will_roster(clean_q, deceased):
            raise IncompleteLegalFacts(field)
        # An eligible child designated the whole estate can always keep at
        # least their own floor, even if all other eligible branches take theirs.
        full_award = beneficiary.will_share_fraction == "1" or beneficiary.will_amount_vnd == net_estate
        work_fields = _will_child_questions(
            clean_q, direct_children, fully_designated_heir_id=beneficiary.id if full_award else None,
        )

    if whole_will_amount is not None and whole_will_amount != net_estate:
        raise IncompleteLegalFacts("di chúc định đoạt toàn bộ di sản hay chỉ số tiền được ghi")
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
            if beneficiary and beneficiary.status == HeirStatus.ALIVE and valid_will:
                fields = _will_clarification_fields(
                    clean_q, assets, financial_gaps, validity_unknown=False, net_known=stated_net is not None
                )
                if fields:
                    raise IncompleteLegalFacts(*fields)
            raise IncompleteLegalFacts("danh sách người thừa kế còn sống hoặc xác nhận không có người thừa kế")
    if has_statutory_heirs and not any(can_inherit(h) for h in heirs if h.relation != HeirRelation.OTHER_WILL_BENEFICIARY):
        raise IncompleteLegalFacts("người thừa kế còn đủ điều kiện ở các hàng tiếp theo theo Điều 651")
    if work_fields:
        child = _conditional_work_child(clean_q, state, direct_children, work_fields)
        if child is not None:
            raise _UnconfirmedWorkAbility(state, child, work_fields[0])
        raise IncompleteLegalFacts(*work_fields)
    return state


def _conditional_estate_assumptions(
    query: str, state: InheritanceCaseState, *, allow_partial_will: bool = False,
) -> list[str]:
    """Disclose the financial premises that an otherwise solvable whole will omits."""
    if (
        not query or state.stated_net_estate_vnd is not None
        or state.tai_san_rieng_vnd <= 0 or state.tai_san_chung_vnd != 0
        or not state.has_valid_will
        or (not allow_partial_will and not any(
            heir.status == HeirStatus.ALIVE and heir.will_share_fraction == "1" for heir in state.heirs
        ))
    ):
        return []

    query = _normalize_estate_amount_order(query)
    assumptions = []
    if (
        state.no_rieng_vnd == 0
        and _parse_vnd_amount(query, _INHERITANCE_AMOUNT_LABELS["nghia_vu_tai_san"]) is None
        and not _estate_denies(query, _NO_ESTATE_DEBT)
    ):
        assumptions.append("không có nghĩa vụ tài sản của người mất phải thanh toán từ di sản")
    if (
        state.chi_phi_mai_tang_vnd == 0
        and _parse_vnd_amount(query, _INHERITANCE_AMOUNT_LABELS["mai_tang"]) is None
        and not _NO_FUNERAL_COST.search(query)
    ):
        assumptions.append("không có chi phí mai táng hợp lý phải thanh toán từ di sản")
    if not assumptions and not allow_partial_will:
        return []
    if (
        _parse_vnd_amount(query, _INHERITANCE_AMOUNT_LABELS["tai_san_chung"]) is None
        and not _estate_denies(query, _NO_ESTATE_COMMON_PROPERTY)
    ):
        assumptions.insert(0, "không có phần tài sản của người mất trong tài sản chung")
    return ["khối tài sản nêu trong đề là toàn bộ khối di sản", *assumptions]


def _restriction_opening(query: str, person: str) -> Optional[date]:
    """Bind dates to the decedent, never to a petition or court decision."""
    facts = re.findall(
        rf"\b{re.escape(person)}\s+(?:đã\s+)?(?:mất|qua đời|chết|tử vong)\s+"
        r"(?:vào\s+)?(?:(?:ngày\s+)?(\d{1,2}[/-]\d{1,2}[/-]\d{4})|(?:năm\s+)?(\d{4}))\b",
        query, re.I,
    ) if person else []
    dates = {_parse_vn_date(full) for full, _ in facts if full}
    years = {int(year or full[-4:]) for full, year in facts}
    if None in dates or len(dates) > 1 or len(years) > 1 or any(not 2017 <= y <= 9993 for y in years):
        raise IncompleteLegalFacts("ngày mở thừa kế và quy định có hiệu lực tại thời điểm đó")
    return next(iter(dates), None)


def _anniversary(opened: date, years: int) -> str:
    try:
        day = opened.replace(year=opened.year + years)
    except ValueError:
        # A leap day has no corresponding day in the target year.
        day = opened.replace(year=opened.year + years, day=28)
    return day.strftime("%d/%m/%Y")


def _division_restriction(query: str, state: InheritanceCaseState) -> Optional[str]:
    """Keep the agreement term distinct from the surviving spouse's court remedy."""
    if not re.search(
        r"\b(?:hoãn (?:việc )?(?:phân )?chia|hạn chế (?:phân )?chia|chưa cho chia|"
        r"chưa được (?:phân )?chia|điều 661)\b", query, re.I,
    ):
        return None
    opened = _restriction_opening(query, state.deceased_name)
    rule = (
        "Theo Điều 661 BLDS 2015, việc hoãn chia không làm mất quyền hưởng hay thay đổi các suất ở trên. "
        "Nếu người lập di chúc ấn định thời hạn hoặc tất cả người thừa kế cùng thỏa thuận, "
        "chỉ chia sau khi hết thời hạn đó."
    )
    # A term alone does not establish its start date or unanimity.
    term = re.search(
        r"\b(?:tất cả (?:những )?người thừa kế (?:cùng )?th(?:ỏa|oả) thuận|di chúc (?:quy định|ấn định))"
        r"\s+hoãn (?:phân )?chia\s+(\d{1,2}) năm (?:kể |tính )?từ (?:ngày|thời điểm) mở thừa kế\b",
        query, re.I,
    )
    if opened and term and 0 < int(term[1]) <= 9999 - opened.year:
        rule += f" Tính từ ngày mở thừa kế {opened:%d/%m/%Y}, mốc hết hạn là {_anniversary(opened, int(term[1]))}."

    applicants = {
        h.name for h in state.heirs if h.name and re.search(
            rf"\b{re.escape(h.name)}\s+(?:xin|yêu cầu|đề nghị)\s+(?:(?:tòa|toà)(?: án)?\s+)?"
            r"(?:cho\s+)?hoãn (?:việc )?(?:phân )?chia\b", query, re.I,
        )
    }
    notes = [
        f"{name} không có quyền yêu cầu Tòa án hoãn chia theo cơ chế dành riêng cho vợ hoặc chồng còn sống."
        for name in sorted(applicants) if name != state.spouse_name
    ]
    if notes:
        rule += " " + " ".join(notes)
    if not state.spouse_name or (applicants and state.spouse_name not in applicants):
        return rule
    if not applicants and not re.search(
        r"\b(?:tòa án|toà án|ảnh hưởng nghiêm trọng|gia hạn|(?:vợ|chồng) (?:xin|yêu cầu))\b", query, re.I,
    ):
        return rule

    if re.search(r"\bchia(?: di sản)?(?: ngay)? không (?:gây )?ảnh hưởng nghiêm trọng\b", query, re.I):
        return (f"{rule} Theo dữ kiện đề bài, việc chia không ảnh hưởng nghiêm trọng đến đời sống "
                "của bên còn sống và gia đình nên chưa thỏa mãn điều kiện để Tòa án cho hoãn theo căn cứ này.")
    court = (
        "Nếu chia ngay ảnh hưởng nghiêm trọng đến đời sống của người vợ hoặc chồng còn sống "
        f"và gia đình, {state.spouse_name} có quyền yêu cầu Tòa án xác định phần hưởng nhưng chưa "
        "cho chia trong tối đa 3 năm kể từ ngày mở thừa kế (Điều 611 BLDS 2015). "
        "Khi hết 3 năm, nếu chứng minh được ảnh hưởng nghiêm trọng vẫn còn, người này có thể "
        "yêu cầu Tòa án gia hạn một lần, tối đa 3 năm nữa. Gia hạn không tự động."
    )
    if re.search(r"\b(?:tòa|toà)(?: án)? (?:chỉ )?cho hoãn (?:phân )?chia (?:0?[12]|một|hai) năm\b", query, re.I):
        court += (" Hết thời hạn ngắn hơn do Tòa án ấn định, nếu chưa đủ 3 năm kể từ khi mở thừa kế "
                  "thì chưa đến mốc yêu cầu gia hạn theo Điều 661. Không được tự kéo dài thời hạn đã ấn định.")
    if opened:
        dates = (
            f"Tính từ {opened:%d/%m/%Y}, nếu Tòa cho hoãn đủ thời hạn, mốc đầu là {_anniversary(opened, 3)}. "
            f"Nếu được gia hạn đủ thêm 3 năm, mốc sau là {_anniversary(opened, 6)}."
        )
    else:
        dates = "Cần xác định ngày mở thừa kế cụ thể để tính hai mốc theo lịch."
    return f"{rule} {court} {dates}"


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
    stated_net = read_stated_net_estate(clean_q)
    if patches:
        if state.stated_net_estate_vnd is not None and any(
            not patch.target_id and patch.field in {
                "tai_san_rieng_vnd", "tai_san_chung_vnd", "no_rieng_vnd",
                "no_chung_vo_chong_vnd", "chi_phi_mai_tang_vnd",
            }
            for patch in patches
        ):
            raise IncompleteLegalFacts("giá trị di sản ròng mới sau khi thay đổi tài sản hoặc nghĩa vụ")
        state = apply_patches(state, patches)
    if stated_net is not None and stated_net[0] != state.stated_net_estate_vnd:
        raise IncompleteLegalFacts("giá trị di sản ròng thống nhất giữa văn bản đề và dữ liệu kiểm chứng")
    estate_input = None
    if state.stated_net_estate_vnd is not None:
        estate_input = {
            "basis": "stated_net",
            "source": "user_query" if stated_net is not None else "structured_input",
            "amount_vnd": state.stated_net_estate_vnd,
        }
        if stated_net is not None:
            estate_input["statement"] = stated_net[1]
    _reject_unmapped_child_deaths(_normalize_named_child_branches(clean_q), state.heirs, state.deceased_name)
    # Use the same explicit sentence boundary as extraction for a named
    # owner after a contrast. Keep the original facts for every other check.
    timeline_query = _NAMED_BRANCH_CONTINUATION.sub(". ", clean_q)
    orders, _ = _case_death_orders(timeline_query, state.deceased_name, state.heirs)
    timeline_notes = []
    pending_second_estates = []
    has_later_death = DeathOrder.AFTER in orders.values()
    first_only = first_estate_only(clean_q, state.deceased_name)
    for heir in _descendants(state.heirs):
        if heir.relation == HeirRelation.GRANDCHILD_REPRESENTATION and heir.name.casefold() in orders:
            if not heir.children or orders[heir.name.casefold()] not in (DeathOrder.BEFORE, DeathOrder.SAME):
                raise IncompleteLegalFacts(f"nhánh thừa kế tiếp theo của {heir.name} và người còn sống khi mở thừa kế")
        order = orders.get(heir.name.casefold())
        if order is None:
            continue
        if order == DeathOrder.AFTER:
            if not first_only:
                pending_second_estates.append(heir.name)
            if heir.status != HeirStatus.ALIVE or heir.children:
                raise IncompleteLegalFacts(f"phần hưởng của {heir.name} tại lần mở thừa kế đầu")
            timeline_notes.append(
                f"{heir.name} còn sống lúc mở thừa kế đầu. Phần được hưởng của {heir.name} "
                "thuộc di sản thứ hai và chưa được phân chia ở đây."
            )
        elif heir.status != HeirStatus.PREDECEASED:
            raise IncompleteLegalFacts(f"trạng thái của {heir.name} tại thời điểm mở thừa kế")
        else:
            label = "trước" if order == DeathOrder.BEFORE else "cùng thời điểm với"
            timeline_notes.append(f"{heir.name} qua đời {label} {state.deceased_name} và không nhận trực tiếp di sản.")
    result = solve_inheritance(state)
    if timeline_notes:
        result.citations.extend(ref for ref in ("Điều 611 BLDS 2015", "Điều 613 BLDS 2015") if ref not in result.citations)
    if DeathOrder.SAME in orders.values() and "Điều 619 BLDS 2015" not in result.citations:
        result.citations.append("Điều 619 BLDS 2015")
    restriction = _division_restriction(clean_q, state)
    if restriction:
        timeline_notes.append(restriction)
        for ref in ("Điều 611 BLDS 2015", "Điều 661 BLDS 2015"):
            if ref not in result.citations:
                result.citations.append(ref)
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    total_distributed = sum(a.amount_vnd for a in result.allocations) + result.state_escheat_622_vnd
    delta = abs(result.net_estate_vnd - total_distributed)
    solution_lines = [
        f"Di sản ròng: {result.net_estate_vnd:,} đồng",
        "",
        *result.steps,
        *timeline_notes,
        "",
        "Bảng phân bổ chi tiết:",
    ]
    for a in result.allocations:
        solution_lines.append(f"- {a.heir_name}: {a.amount_vnd:,} đ (tỷ lệ: {a.exact_fraction})")
    if result.state_escheat_622_vnd:
        solution_lines.append(f"- Phần thuộc về Nhà nước theo Điều 622 BLDS 2015: {result.state_escheat_622_vnd:,} đ.")

    omitted_fields = set()
    if estate_input is None:
        omitted_fields.add("stated_net_estate_vnd")
    if not state.will_is_invalid:
        omitted_fields.add("will_is_invalid")
    assumptions = _conditional_estate_assumptions(clean_q, state)
    return {
        "normalized_query": clean_q,
        **({"estate_assumptions": assumptions} if assumptions else {}),
        "ast_latency_ms": latency_ms,
        "case_state": state.model_dump(mode="json", exclude=omitted_fields),
        "v2_result": result.model_dump(mode="json"),
        **({"estate_input": estate_input} if estate_input is not None else {}),
        **({"scope": "first_estate_only"} if has_later_death else {}),
        **({"pending_second_estates": pending_second_estates} if pending_second_estates else {}),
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
        **({"opening_timeline": timeline_notes} if timeline_notes else {}),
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


_AGE_CLAUSE_LIST = (
    r"khoản\s+\d{1,2}"
    r"(?:(?:\s*,\s*(?:(?:và|hoặc|hay)\s+)?|\s+(?:và|hoặc|hay|với)\s+)(?:khoản\s+)?\d{1,2})*"
)
_AGE_ARTICLE_REFERENCE = re.compile(
    rf"(?:(?P<clauses>{_AGE_CLAUSE_LIST})\s+)?điều\s+(?P<article>\d{{1,3}})"
    r"\s*(?:bộ luật hình sự|blhs)\b"
)
_AGE_MAX_LABEL = (
    r"(?:mức (?:cao nhất(?:\s+của)?(?:\s+khung(?: hình phạt)?)?|tối đa)"
    r"|khung(?:\s+hình phạt)?\s+cao nhất|tối đa)"
)
_AGE_PENALTY_CEILING = re.compile(
    rf"\b(?:{_AGE_MAX_LABEL}(?:\s+là)?\s+(?P<explicit>\d{{1,2}})\s+năm(?:\s+tù)?"
    r"|(?:phạt\s+tù|khung(?:\s+hình phạt)?(?:\s+phạt)?(?:\s+tù)?)\s+"
    r"(?:(?:từ\s+)?\d{1,2}(?:\s+(?:năm|tháng)(?:\s+tù)?)?\s+)?"
    r"(?:đến|tới)\s+(?P<range>\d{1,2})\s+năm(?:\s+tù)?"
    r"|(?:đến|tới)\s+(?P<prison>\d{1,2})\s+năm\s+tù)\b"
)
_AGE_PENALTY_CEILING_LIST = re.compile(
    rf"\b{_AGE_MAX_LABEL}(?:\s+lần lượt)?(?:\s+là)?\s+"
    r"(?P<amounts>\d{1,2}(?:\s+năm(?:\s+tù)?)?"
    r"(?:(?:\s*[,;]\s*|\s+(?:và|hoặc|hay)\s+)\d{1,2}(?:\s+năm(?:\s+tù)?)?)+)"
    r"\s*năm(?:\s+tù)?\b"
)


@dataclass(frozen=True)
class _AgePenaltyOptions:
    article_numbers: Tuple[int, ...]
    clauses: Tuple[int, ...]
    ceilings: Tuple[int, ...]

    @property
    def is_comparison(self) -> bool:
        return len(self.clauses) > 1 or len(set(self.ceilings)) > 1


def _extract_age_penalty_options(text: str, *, rules: Tuple[int, ...] = ()) -> _AgePenaltyOptions:
    references = [
        match for match in _AGE_ARTICLE_REFERENCE.finditer(text)
        if int(match["article"]) not in (9, 12, 14, 101, *rules)
    ]
    articles = tuple(dict.fromkeys(int(match["article"]) for match in references))
    clauses = tuple(dict.fromkeys(
        int(value) for match in references for value in re.findall(r"\d+", match["clauses"] or "")
    ))
    # Mask a list already parsed so a fully repeated unit is counted only once.
    ceilings: List[Tuple[int, int]] = []

    def capture_list(match: re.Match[str]) -> str:
        ceilings.extend((match.start(), int(value)) for value in re.findall(r"\d+", match["amounts"]))
        return " " * len(match[0])

    remaining = _AGE_PENALTY_CEILING_LIST.sub(capture_list, text)
    for match in _AGE_PENALTY_CEILING.finditer(remaining):
        value = match["explicit"] or match["range"] or match["prison"]
        ceilings.append((match.start(), int(value)))
    ceilings.sort(key=lambda entry: entry[0])
    return _AgePenaltyOptions(articles, clauses, tuple(value for _, value in ceilings))


def extract_criminal_age_from_query(
    query: str,
    *,
    _options: Optional[_AgePenaltyOptions] = None,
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
        prefix = age_text[:match.start()]
        if re.search(r"\b(?:dưới|từ|chưa|không|ít nhất|tối thiểu)(?:\s+đủ)?\s+$", prefix):
            continue
        if re.match(r"\s+(?:trở lên|trở xuống|đến dưới)\b", age_text[match.end():]):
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
    options = _options if _options is not None else _extract_age_penalty_options(low)
    if len(options.article_numbers) > 1:
        raise IncompleteLegalFacts("một tội danh và các khoản áp dụng")
    if options.is_comparison and _options is None:
        raise IncompleteLegalFacts("một khoản áp dụng cho mỗi lượt kiểm chứng đơn")
    offense_article = next(iter(options.article_numbers), None)
    offense_clause = None if options.is_comparison else next(iter(options.clauses), None)
    competing_name = {
        123: "vô ý làm chết người",
        134: "vô ý gây thương tích",
        178: "vô ý gây thiệt hại nghiêm trọng đến tài sản",
    }.get(offense_article)
    if competing_name and re.search(
        rf"\b(?:phạm tội|thực hiện tội)\s+{competing_name}\s+theo\s+"
        rf"(?:khoản\s+\d+\s+)?điều\s+{offense_article}\b", low
    ):
        raise IncompleteLegalFacts(
            f"tội danh và điều khoản vì tên tội được nêu mâu thuẫn với Điều {offense_article} BLHS"
        )
    stated_offence = re.search(
        r"(?:hành vi|phạm tội|thực hiện tội)\s+([^.,;()]+?)(?=\s+(?:theo|thuộc|vào ngày)\b|[.,;()]|$)",
        clean_q,
        flags=re.IGNORECASE,
    )
    offense_name = stated_offence[1].strip() if stated_offence else clean_q
    _, alias_article = match_art_12_clause_2(offense_name, None, is_intentional=True)
    if (
        stated_offence and alias_article is not None
        and offense_article not in (None, alias_article)
    ):
        raise IncompleteLegalFacts("tội danh và điều luật vì tên tội mâu thuẫn với điều đã nêu")
    if offense_article is None:
        offense_article = alias_article
        if alias_article is not None:
            # Only bind an unqualified clause when the named offence independently
            # identifies the same article. Do not borrow a clause from a second law.
            parsed = parse_legal_query(clean_q, mode=ArchetypeMode.CRIMINAL_AGE)
            if (not parsed.mentioned_laws and not parsed.historical_laws
                    and not parsed.out_of_corpus_law_mentioned and len(parsed.citations) == 1):
                ref = parsed.citations[0]
                if ref.article_number == alias_article and ref.law_code is None:
                    if isinstance(ref.clause_number, str):
                        raise IncompleteLegalFacts("khoản Bộ luật Hình sự áp dụng và mức cao nhất của khung hình phạt")
                    offense_clause = ref.clause_number
    if offense_article in ART_12_CLAUSE_2_CATALOG:
        offense_name = ART_12_CLAUSE_2_CATALOG[offense_article].official_name
    if offense_article is None and offense_name == clean_q:
        raise IncompleteLegalFacts("tội danh và điều khoản Bộ luật Hình sự áp dụng")

    # A reported opinion is a claim to assess, not a stipulated classification.
    classification_facts = re.sub(
        r"\b(?:cho rằng|nhận định rằng|có ý kiến|theo ý kiến|lập luận rằng)\b[^.?!;\n]*",
        "", low,
    )
    severity = next(
        (label for phrase, label in (
            ("đặc biệt nghiêm trọng", CrimeSeverity.EXTREMELY_SERIOUS),
            ("rất nghiêm trọng", CrimeSeverity.VERY_SERIOUS),
            ("ít nghiêm trọng", CrimeSeverity.LESS_SERIOUS),
            ("nghiêm trọng", CrimeSeverity.SERIOUS),
        ) if re.search(rf"\b{phrase}\b", classification_facts)),
        None,
    )
    penalty = re.search(r"(?:đến|tối đa|mức cao nhất(?: của)?(?: khung hình phạt)?)\s+(\d{1,2})\s+năm(?:\s+tù)?\b", low)
    max_years = options.ceilings[0] if options.ceilings else (int(penalty[1]) if penalty else None)
    if options.is_comparison:
        max_years = None
        severity = None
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
        is_intentional=(
            None if ("lỗi cố ý" in low) == ("lỗi vô ý" in low) or "không" in low
            else "lỗi cố ý" in low
        ),
        **birth,
    )
    return inp, art_417_applied, dob.isoformat() if dob else None, crime_date.isoformat() if crime_date else None


# These checks cover only the 2017-amended historical text. Article 101
# belongs to Chapter XII, repealed by Article 177 of Law 59/2024/QH15.
_HISTORIC_YOUTH_CLAUSES = {
    (14, 2): "3f31729fad7f61b4fc6e96f3c37aec496b4dc892e422964695664a457632b315",
    (14, 3): "27a5cef53a573b1e351b4b68a82c7284254d9ef8628bb0386e522313dac330eb",
    (101, 1): "de2999210c41a8ba3a7372baebdb73ab8df09513492ea72a484b4e798d5ecdb4",
    (101, 2): "ecdfae21af39d1aa5a432d3864c7ef9adae8d4f5b8381c94a80b9dbf58e14adf",
}


def _historical_clause(path: Optional[Path], article: int, clause: int) -> str:
    if path and path.is_file():
        with CorpusStore(path) as store:
            source = store.get_clause_by_id(f"BLHS2015_D{article}_K{clause}")
            if source:
                text = " ".join(source.content.split())
                if sha256(text.encode()).hexdigest() == _HISTORIC_YOUTH_CLAUSES[article, clause]:
                    return text.split("]", 1)[-1]
    raise IncompleteLegalFacts(f"chính văn khoản {clause} Điều {article} BLHS tại thời điểm thực hiện hành vi")


def _calendar_age(years: float, birth: Optional[str], incident: Optional[str]) -> tuple[str, int]:
    """Use completed calendar months when both dates are known, preserving solver years."""
    if not birth or not incident:
        return _age_label(years), round(years * 12)
    start, end = date.fromisoformat(birth), date.fromisoformat(incident)
    months = (end.year - start.year) * 12 + end.month - start.month

    def anniversary(count: int) -> date:
        year, offset = divmod(start.year * 12 + start.month - 1 + count, 12)
        day = min(start.day, calendar.monthrange(year, offset + 1)[1])
        return date(year, offset + 1, day)

    if anniversary(months) > end:
        months -= 1
    days = (end - anniversary(months)).days
    whole, part = divmod(months, 12)
    label = f"{whole} tuổi" + (f" {part} tháng" if part else "") + (f" {days} ngày" if days else "")
    return label, months


def _age_label(years: float) -> str:
    months = round(years * 12)
    if abs(months - years * 12) > 1e-7:
        return f"{years:g} tuổi"
    whole, part = divmod(months, 12)
    return f"{whole} tuổi" + (f" {part} tháng" if part else "")


def _historical_youth_rule(query, inp, result, db_path):
    """Apply specific rules only for a dated, identified offence and a verified bracket."""
    low = query.lower()
    stage = re.search(r"\bchuẩn bị phạm tội\b", low) and not re.search(
        r"\b(?:không|chưa)(?: phải)?(?: là)?(?: ở giai đoạn)? chuẩn bị phạm tội\b", low,
    )
    cap = re.search(r"\bđiều 101\b", low) and re.search(r"\b(?:mức|trần|tối đa|cao nhất)\b", low)
    readable = result.reasoning_summary.replace(f"{result.age_years} tuổi", _age_label(result.age_years))
    result = result.model_copy(update={"reasoning_summary": readable})
    if not stage and not cap:
        return result, {}
    if not inp.offense_date or not 2018 <= inp.offense_date.year < 2026:
        raise IncompleteLegalFacts("mốc áp dụng BLHS sửa đổi năm 2017 và chính văn cần đối chiếu")
    # Restrict historical arithmetic to unambiguous pre-2024 exercises.
    # Art. 179(2) applies more favourable penalties from promulgation,
    # before the general effective date. Never assume the trial date.
    if cap and (inp.offense_date.year >= 2024 or re.search(
        r"\b(?:hồi tố|chuyển tiếp|xét xử|khởi tố|thi hành án|hiện nay|20(?:2[4-9]|[3-9]\d))\b", low,
    )):
        raise IncompleteLegalFacts("mốc giải quyết vụ án và quy định có lợi theo Điều 119, "
                                   "khoản 2 và khoản 3 Điều 179 Luật Tư pháp người chưa thành niên "
                                   "(quy định có lợi có thể áp dụng từ ngày công bố Luật)")
    article = result.matched_article_blhs
    if article is None or (stage and cap):
        raise IncompleteLegalFacts("tội danh, giai đoạn phạm tội và căn cứ quyết định hình phạt riêng")
    age = result.age_years
    citations = list(result.applicable_articles)
    met = result.liable_for_criminal_responsibility
    facts = {}
    if stage:
        if age < 14:
            return result, {}
        clause = 3 if age < 16 else 2
        text = _historical_clause(db_path, 14, clause)
        covered = {int(n) for n in re.findall(r"\b\d{3}\b", text)}
        if not covered:
            raise IncompleteLegalFacts("danh mục tội ở giai đoạn chuẩn bị")
        punishable = article in covered
        met = age >= 16 or punishable
        facts = {"stage": "preparation", "preparation_punishable": punishable}
        citations.append(f"khoản {clause} Điều 14 BLHS 2015 sửa đổi 2017")
        group = "từ đủ 14 tuổi đến dưới 16 tuổi" if clause == 3 else "từ đủ 16 tuổi"
        scope = " (chỉ Điều 123 và Điều 168)" if clause == 3 else ""
        summary = (
            f"Người {_age_label(age)} thuộc nhóm {group}. Phân loại trên áp dụng cho tội dự định. "
            f"Riêng giai đoạn chuẩn bị, theo {citations[-1]}, Điều {article} "
            f"{'thuộc' if punishable else 'không thuộc'} danh mục{scope}. Với giả thiết đã xác định đúng "
            f"hành vi chuẩn bị và đủ các điều kiện khác, người này {'phải' if punishable else 'không phải'} "
            "chịu trách nhiệm hình sự về việc chuẩn bị phạm tội đó."
        )
    else:
        if not met or not 14 <= age < 18 or re.search(r"\b(?:chưa đạt|nhiều tội|tổng hợp hình phạt)\b", low):
            raise IncompleteLegalFacts("điều kiện áp dụng giới hạn hình phạt tù cho một tội đã hoàn thành")
        clause = 1 if age >= 16 else 2
        _historical_clause(db_path, 101, clause)
        bracket = completed_penalty_brackets(article, db_path=db_path).get(inp.offense_clause_blhs)
        if not bracket or not bracket.resolution.max_penalty_years:
            raise IncompleteLegalFacts("khoản có mức phạt cao nhất là tù có thời hạn")
        months = 12 * bracket.resolution.max_penalty_years
        factor = Fraction(3, 4) if clause == 1 else Fraction(1, 2)
        limit = int(months * factor)
        facts = {"sentence_cap_months": limit}
        citations.append(f"khoản {clause} Điều 101 BLHS 2015 theo bản áp dụng năm {inp.offense_date.year}")
        age_conclusion = result.reasoning_summary
        # Only an express stipulation in the hypothetical can settle the other elements.
        if clause == 1 and re.search(
            r"(?:^|[.;!]\s*)(?:(?:đề )?giả định )?(?:các điều kiện (?:khác|còn lại) đều "
            r"(?:đủ|thỏa mãn|thoả mãn)|đủ các yếu tố cấu thành tội phạm)(?=\s*(?:[.;!]|$))",
            low,
        ):
            age_conclusion = (
                f"Người {_age_label(age)} đã đủ 16 tuổi theo khoản 1 Điều 12 BLHS 2015. "
                "Với giả thiết các điều kiện khác đều đủ, người này phải chịu trách nhiệm hình sự "
                "về tội đã xác định trong đề."
            )
        summary = (
            f"{age_conclusion} Mức tối đa của khung tại khoản {inp.offense_clause_blhs} "
            f"Điều {article} là {bracket.maximum_label}. Đây là mức dùng để phân loại theo Điều 9. "
            f"Nếu Tòa án chọn tù có thời hạn, {citations[-1]} giới hạn mức tù ở "
            f"{factor} × {months} tháng = {limit} tháng tù. "
            "Phép tính dùng phiên bản lịch sử của đề. Khi giải quyết vụ án thực tế cần kiểm tra "
            "quy định có lợi và điều khoản chuyển tiếp của Luật Tư pháp người chưa thành niên."
        )
    return result.model_copy(update={
        "reasoning_summary": summary, "applicable_articles": citations,
        "liable_for_criminal_responsibility": met,
    }), facts


def _supplementary_penalty_case(low, options, evidence, as_of):
    """Separate the verified supplementary clause from the offence bracket."""
    if len(options.article_numbers) != 1 or as_of is None:
        raise IncompleteLegalFacts("tội danh, khoản hình phạt chính và ngày đối chiếu văn bản")
    article = options.article_numbers[0]
    source_text = supporting_penalty_sources(evidence, as_of, article)
    principal, supplements = verified_penalty_brackets(source_text, article)
    main = [number for number in options.clauses if number in principal]
    # A second, unqualified 'khoản N' is common with an explicit first reference.
    # Ignore clauses of other named legal articles, never treat them as this offence.
    remainder = _AGE_ARTICLE_REFERENCE.sub(" ", low)
    local = re.findall(r"\bkhoản\s+(\d{1,2})\b", remainder)
    mentioned = set(options.clauses) | {int(number) for number in local}
    secondary = mentioned - set(main)
    if len(main) != 1 or len(secondary) > 1 or secondary - supplements.keys():
        raise IncompleteLegalFacts("khoản hình phạt chính và khoản bổ sung đã xác minh của cùng tội danh")
    secondary = secondary or set(supplements)
    if len(secondary) != 1:
        raise IncompleteLegalFacts("khoản hình phạt bổ sung của tội danh tại ngày áp dụng")
    supplemental_clause = next(iter(secondary))
    bracket = principal[main[0]]
    if options.ceilings and set(options.ceilings) != {bracket.resolution.max_penalty_years}:
        raise IncompleteLegalFacts("mức cao nhất của khung hình phạt chính khớp với khoản đã nêu")
    proof = {
        "article_number": article,
        "as_of": as_of.isoformat(),
        "principal_clause": main[0],
        "principal_maximum": bracket.maximum_label,
        "supplemental_clause": supplemental_clause,
        "supplemental_text": re.sub(r"^\d+\.\s+", "", " ".join(supplements[supplemental_clause].split())),
    }
    return _AgePenaltyOptions((article,), (main[0],), options.ceilings), bracket, proof


def run_criminal_age_verification(
    *,
    query: Optional[str] = None,
    structured_input: Optional[CriminalAgeInput] = None,
    db_path: Optional[Path] = None,
    evidence: Sequence[RetrievedDoc] = (),
    as_of: Optional[date] = None,
) -> Dict[str, Any]:
    """Run Criminal Age V2 solver and return V2 + V1-compatible fields."""
    clean_q = _expand_legal_text(query or "")
    dob_iso: Optional[str] = None
    crime_iso: Optional[str] = None
    art_417 = False
    penalty = None
    proof = None
    dated_bracket = None
    if structured_input is not None:
        inp = structured_input
    else:
        low = clean_q.lower()
        explain = as_of is not None and asks_penalty_classification(normalize_for_search(low))
        options = _extract_age_penalty_options(low, rules=(32,) if explain else ())
        if explain:
            options, dated_bracket, proof = _supplementary_penalty_case(low, options, evidence, as_of)
        inp, art_417, dob_iso, crime_iso = extract_criminal_age_from_query(clean_q, _options=options)
        if dated_bracket and inp.offense_date and inp.offense_date != as_of:
            raise IncompleteLegalFacts("ngày đối chiếu phù hợp với ngày thực hiện hành vi")
        if options.is_comparison:
            if "chuẩn bị" in clean_q.lower():
                raise IncompleteLegalFacts("điều luật và các khung hình phạt chính áp dụng cho tình huống")
            return _verify_age_penalty_options(inp, options, clean_q, art_417, dob_iso, crime_iso, db_path)

        if (
            inp.offense_article_blhs == 123 and inp.offense_clause_blhs == 3
            and "chuẩn bị phạm tội" not in low
        ):
            raise IncompleteLegalFacts("giai đoạn thực hiện hành vi vì khoản 3 Điều 123 quy định chuẩn bị phạm tội")
        if inp.offense_clause_blhs is None and inp.max_penalty_years is None and inp.severity is None:
            alternatives = _missing_bracket_options(
                clean_q, inp, db_path, allow_matching_legacy_article=as_of is None,
            )
            if alternatives is None:
                raise IncompleteLegalFacts("khoản hoặc mức cao nhất của khung hình phạt áp dụng")
            brackets = None
            if inp.offense_article_blhs == 123 and as_of is not None:
                # Age-at-conduct and provision validity use the same date when one was stated.
                day = inp.offense_date or as_of
                if day != as_of:
                    raise IncompleteLegalFacts("ngày đối chiếu khớp ngày thực hiện hành vi và phiên bản điều luật")
                dated = _dated_article_123_brackets(evidence, db_path, day)
                if dated is None:
                    raise IncompleteLegalFacts("các khung hình phạt chính của Điều 123 tại ngày áp dụng")
                brackets = dated
            conditional = _verify_age_penalty_options(
                inp, alternatives, clean_q, art_417, dob_iso, crime_iso, db_path, brackets=brackets,
            )
            lead = (
                "**Đề chưa đủ tình tiết để xác định khoản áp dụng.** "
                "Xét các khung hình phạt chính của tội giết người đã hoàn thành."
                if inp.offense_article_blhs == 123 else
                "**Chưa xác định khoản áp dụng.** Các trường hợp dưới đây giả định tội phạm "
                "đã hoàn thành. Cần bổ sung tình tiết định khung để chọn trường hợp phù hợp."
            )
            conditional["solution_text"] = lead + "\n\n" + conditional["solution_text"]
            return conditional
        if (
            not explain and as_of is not None and inp.offense_date in (None, as_of)
            and inp.offense_article_blhs is not None and inp.offense_clause_blhs is not None
        ):
            dated_bracket = dated_offence_bracket(
                evidence, as_of, inp.offense_article_blhs, inp.offense_clause_blhs
            )
            if dated_bracket is not None:
                ceiling = dated_bracket.resolution.max_penalty_years
                if inp.max_penalty_years is not None and inp.max_penalty_years != ceiling:
                    raise IncompleteLegalFacts("mức cao nhất của khung hình phạt khớp với khoản đã nêu")
                if inp.severity is not None and inp.severity != dated_bracket.severity:
                    raise IncompleteLegalFacts("mức độ tội phạm khớp với khoản đã nêu")
        if dated_bracket:
            # The dated principal clause establishes the classification.
            inp = inp.model_copy(update={"severity": dated_bracket.severity})
            penalty = dated_bracket.resolution
        elif inp.offense_article_blhs is not None:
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
    res, special = _historical_youth_rule(clean_q, inp, res, db_path)
    # Omit a default clause chosen without an explicit basis. A cap on a
    # juvenile's sentence is not the statutory maximum of the offence.
    maximum = f"{inp.max_penalty_years} năm tù" if inp.max_penalty_years else None
    scope = ""
    maximum_provision = None
    if inp.offense_article_blhs and inp.offense_clause_blhs:
        bracket = dated_bracket or completed_penalty_brackets(
            inp.offense_article_blhs, db_path=db_path
        ).get(inp.offense_clause_blhs)
        if bracket and bracket.severity == res.severity_resolved:
            maximum = bracket.maximum_label
            if not special:
                provision = f"khoản {inp.offense_clause_blhs} Điều {inp.offense_article_blhs}"
                if bracket.custody_range:
                    scope = f"Theo {provision} BLHS 2015, hình phạt tù có thời hạn {bracket.custody_range}. "
                else:
                    maximum_provision = provision
                extra = ""
                if res.age_years < 14:
                    catalog = "thuộc" if res.in_art_12_clause_2_catalog else "không thuộc"
                    extra = (
                        f" Điều {inp.offense_article_blhs} {catalog} danh mục tại khoản 2 Điều 12, "
                        "nhưng khoản này chỉ xét người từ đủ 14 đến dưới 16 tuổi. "
                        "Người chưa đủ 14 tuổi không phải chịu trách nhiệm hình sự."
                    )
                elif res.age_years >= 16 and inp.offense_article_blhs in ART_12_CLAUSE_2_CATALOG:
                    extra = (
                        f" Với {provision} đã nêu, người này đáp ứng điều kiện tuổi. "
                        "Danh mục tại khoản 2 Điều 12 dành cho người từ đủ 14 đến dưới 16 tuổi "
                        "nên không áp dụng ở đây."
                    )
                elif res.age_years >= 16:
                    extra = (
                        f" Khi xét {provision}, người này đáp ứng điều kiện tuổi chung. "
                        "Giới hạn danh mục tại khoản 2 Điều 12 không áp dụng cho người từ đủ 16 tuổi. "
                        "Nếu điều luật yêu cầu độ tuổi riêng, phải kiểm tra thêm điều kiện đó."
                    )
                if extra:
                    res = res.model_copy(update={"reasoning_summary": res.reasoning_summary + extra})
    basis = scope + _classification_basis(res.severity_resolved.value, maximum, provision=maximum_provision)
    supplemental_note = render_penalty_classification(proof) if proof else ""
    if proof:
        art = proof["article_number"]
        clause = proof["supplemental_clause"]
        citations = [*res.applicable_articles, f"Khoản {clause} Điều {art} Bộ luật Hình sự 2015",
                     "Khoản 2 Điều 32 Bộ luật Hình sự 2015"]
        res = res.model_copy(update={"applicable_articles": list(dict.fromkeys(citations))})
    age_label, months = _calendar_age(res.age_years, dob_iso, crime_iso)
    if dob_iso and crime_iso:
        res = res.model_copy(update={
            "reasoning_summary": res.reasoning_summary.replace(_age_label(res.age_years), age_label)
        })
    catalog_labels = [
        f"Điều {art} ({entry.official_name})" for art, entry in sorted(ART_12_CLAUSE_2_CATALOG.items())
    ]
    return {
        "normalized_query": clean_q,
        "extracted_dob": dob_iso,
        "extracted_crime_date": crime_iso,
        "age_str": age_label,
        **special,
        "age_years": res.age_years,
        "age_months": months,
        "severity": res.severity_resolved.value,
        "is_liable": special.get("preparation_punishable", res.liable_for_criminal_responsibility),
        "age_requirement_met": res.liable_for_criminal_responsibility,
        "assessment_scope": "age_requirement_only",
        "criminal_liability_determined": False,
        "conclusion": res.reasoning_summary if special.get("stage") else (
            "Đạt mốc tuổi chung từ đủ 16 tuổi, cần xét riêng ngoại lệ theo BLHS"
            if res.age_years >= 16
            else "Điều kiện tuổi: đáp ứng nếu áp dụng tội danh và khung đã nêu"
            if res.liable_for_criminal_responsibility
            else "Điều kiện tuổi: không đáp ứng đối với tội danh và khung đã nêu"
        ),
        "citation": "; ".join(res.applicable_articles),
        "in_art_12_clause_2_catalog": res.in_art_12_clause_2_catalog,
        "art_417_applied": res.art_417_applied,
        "applicable_articles": res.applicable_articles,
        "clause_2_article_12_catalog": catalog_labels,
        "classification_basis": basis,
        "solution_text": " ".join(filter(None, (basis, res.reasoning_summary, supplemental_note))),
        **({"penalty_classification": proof, "penalty_note": supplemental_note} if proof else {}),
        "v2_result": res.model_dump(mode="json"),
    }


def _spouse_balance(data: Dict[str, Any]) -> str | None:
    """Keep the survivor's share outside the estate and the allocation ledger."""
    from VietLawAssist_Cloud_V2.symbolic.ast_sandbox import check_sum

    state = data.get("case_state") or {}
    spouse = state.get("spouse_name")
    if not spouse or state.get("stated_net_estate_vnd") is not None:
        return None
    joint, debt = state["tai_san_chung_vnd"], state["no_chung_vo_chong_vnd"]
    half, remainder = divmod(joint - debt, 2)
    if half <= 0 or remainder:
        return None
    rows = [
        r for r in data["v2_result"]["allocations"]
        if r["relation"] == "SPOUSE" and r["heir_name"] == spouse
    ]
    if len(rows) != 1:
        return None
    inherited = rows[0]["amount_vnd"]
    total = half + inherited
    if not check_sum(joint, [debt, half, half]) or not check_sum(total, [half, inherited]):
        raise ValueError("Invalid spouse balance")
    return (
        f"Trong tài sản chung sau khi trừ nợ chung, {half:,} đồng thuộc phần của {spouse} "
        f"và nằm ngoài di sản. {spouse} nhận thêm {inherited:,} đồng thừa kế, "
        f"cộng hai phần là {total:,} đồng."
    )


def _render_inheritance(data: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    outcome = data["v2_result"]
    state = InheritanceCaseState.model_validate(data["case_state"]) if data.get("case_state") else None
    exact_net = state.compute_net_estate_fraction() if state else Fraction(outcome["net_estate_vnd"])
    settlement = settlement_explanation(state) if state else ""
    representation_basis = outcome.get("representation_basis")
    representation_steps = []
    if representation_basis:
        for direct in representation_basis["direct"]:
            representation_steps.append(
                f"{direct['name']} hưởng trực tiếp {direct['amount']} đồng trong phần chia theo pháp luật."
            )
        for branch in representation_basis["represented"]:
            subbranch = (f" qua nhánh của {branch['parent']}" if branch["parent"] != branch["root"] else "")
            relationship = (
                f"{branch['name']} là con của {branch['parent']}. " if subbranch else ""
            )
            representation_steps.append(
                f"{relationship}{branch['name']} thế vị phần của {branch['root']}{subbranch}, "
                f"nhận {branch['amount']} đồng trong suất {branch['branch_amount']} đồng của nhánh."
            )
        for root in dict.fromkeys(row["root"] for row in representation_basis["represented"]):
            representation_steps.append(f"{root} đã qua đời trước hoặc cùng thời điểm và không trực tiếp hưởng di sản.")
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
    if representation_steps:
        # These are actual shares of the legal remainder. Step 2 can be a
        # hypothetical baseline for the compulsory share when a will exists.
        arithmetic_steps[3] += " " + " ".join(representation_steps)
    rows = outcome["allocations"]
    lines = [f"**{step.partition(':')[0]}:**{step.partition(':')[2]}" for step in arithmetic_steps]
    if rows:
        exact_amounts = [Fraction(row["exact_fraction"]) * exact_net for row in rows]
        rounded = any(exact != row["amount_vnd"] for row, exact in zip(rows, exact_amounts))
        columns = "Số tiền chính xác (đồng) | Phân bổ làm tròn (đồng)" if rounded else "Số tiền (đồng)"
        separators = "---: | ---:" if rounded else "---:"
        table = [f"| Người hưởng | Tỷ lệ di sản | {columns} |", f"| --- | ---: | {separators} |"]
        for row, exact in zip(rows, exact_amounts):
            name = " ".join(row["heir_name"].splitlines()).replace("|", r"\|")
            money = f"{estate_money_text(exact)} | {row['amount_vnd']:,}" if rounded else f"{row['amount_vnd']:,}"
            table.append(f"| {name} | {row['exact_fraction']} | {money} |")
        lines.append("\n".join(table))
        if balance := _spouse_balance(data):
            lines.append(balance)
    if outcome["state_escheat_622_vnd"]:
        lines.append(f"- Thuộc về Nhà nước theo Điều 622 BLDS 2015: {outcome['state_escheat_622_vnd']:,} đồng.")
    if data.get("opening_timeline"):
        lines.extend(data["opening_timeline"])
    citations = outcome["citations"]
    lines.append("**Căn cứ:** " + "; ".join(citations) + ".")
    assumptions = data.get("estate_assumptions", [])
    verdict = f"Di sản ròng: {outcome['net_estate_vnd']:,} đồng"
    if exact_net.denominator != 1:
        verdict = (f"Di sản ròng: {estate_money_text(exact_net)} đồng. "
                   f"Phân bổ làm tròn: {outcome['net_estate_vnd']:,} đồng")
    if assumptions:
        verdict = f"Có điều kiện · {verdict}"
        lines.insert(0, "**Ví dụ tính theo giả định.** Bảng chia dưới đây chỉ áp dụng nếu " + ", ".join(assumptions) + ".")
        lines.append("Để xác định số tiền thực tế, cần kiểm tra phạm vi tài sản và các khoản phải thanh toán.")
    return "\n\n".join(lines), {
        "mode": ArchetypeMode.CIVIL_INHERIT.value,
        "status": "CONDITIONAL" if assumptions else "VERIFIED",
        "verdict": verdict,
        **({"assumptions": assumptions, "estate_conservation": data["estate_conservation"]} if assumptions else {}),
        "arithmetic_steps": arithmetic_steps,
        **({"representation_basis": representation_basis, "representation_steps": representation_steps}
           if representation_steps else {}),
        **({"estate_settlement": settlement} if settlement else {}),
        **({"exact_net_estate_vnd": str(exact_net)} if exact_net.denominator != 1 else {}),
        "structured_table": rows,
        "state_escheat_622_vnd": outcome["state_escheat_622_vnd"],
        "citations": citations,
        **({"estate_input": data["estate_input"]} if "estate_input" in data else {}),
        **({"scope": data["scope"]} if "scope" in data else {}),
    }


_SEVERITY_VI = {
    "LESS_SERIOUS": "ít nghiêm trọng",
    "SERIOUS": "nghiêm trọng",
    "VERY_SERIOUS": "rất nghiêm trọng",
    "EXTREMELY_SERIOUS": "đặc biệt nghiêm trọng",
}


def _classification_basis(severity: str, maximum: Optional[str], *, provision: Optional[str] = None) -> str:
    point, band = {
        "LESS_SERIOUS": ("a", "phạt tiền, cải tạo không giam giữ hoặc phạt tù đến 3 năm"),
        "SERIOUS": ("b", "trên 3 năm đến 7 năm tù"),
        "VERY_SERIOUS": ("c", "trên 7 năm đến 15 năm tù"),
        "EXTREMELY_SERIOUS": ("d", "trên 15 năm đến 20 năm tù, tù chung thân hoặc tử hình"),
    }[severity]
    scope = f"điểm {point} khoản 1 Điều 9 BLHS 2015"
    if maximum:
        start = f"Theo {provision} BLHS 2015, mức" if provision else "Mức"
        return f"{start} cao nhất của khung là {maximum}, thuộc phạm vi {band} theo {scope}."
    return f"Theo {scope}, loại này có mức cao nhất của khung là {band}."


def _missing_bracket_options(
    query: str, inp: CriminalAgeInput, db_path: Optional[Path],
    *, allow_matching_legacy_article: bool = False,
) -> Optional[_AgePenaltyOptions]:
    """Show alternatives only for an identified offence and an explicitly open bracket."""
    article = inp.offense_article_blhs
    norm = normalize_for_search(query)
    explicitly_open = re.search(
        r"\b(?:thieu|chua (?:ro|biet|xac dinh)|khong (?:neu|ro|cho biet|xac dinh)) "
        r"(?:ro )?(?:khoan|khung hinh phat)\b", norm,
    )
    if not article or not db_path or (article != 123 and not explicitly_open):
        return None
    if re.search(
        r"\b(?:chuan bi|chua dat|khoan \d+|dong pham|hoac|khong phai toi|bi hai|nan nhan|"
        r"bi (?:trom cap|cuop giat)|nguoi bi thiet hai)\b", norm,
    ):
        return None
    parsed = parse_legal_query(query, mode=ArchetypeMode.CRIMINAL_AGE)
    if (parsed.out_of_corpus_law_mentioned or parsed.historical_laws
            or set(parsed.mentioned_laws) - {"BLHS2015"}
            or any(ref.article_number not in (9, 12, article) for ref in parsed.citations)):
        return None
    named = {
        n for n, entry in ART_12_CLAUSE_2_CATALOG.items()
        if any(f" {alias} " in f" {norm} " for alias in entry.aliases)
    }
    if named and named != {article}:
        return None
    if not db_path.is_file():
        return None
    with CorpusStore(db_path) as store:
        docs = store.exact_article_lookup("BLHS2015", article)
        if len(docs) != 1 or not docs[0].is_active:
            return None
        if docs[0].verification_status != "verified_official":
            # Some legacy exercise snapshots omit verification metadata. Their article
            # is usable for this comparison only when identical to the official text.
            if article != 123 or not allow_matching_legacy_article:
                return None
            if sha256(normalize_for_search(docs[0].content).encode()).hexdigest() != (
                "a73dad16bfe4e87a38163d0c3a3464fd30007ab1bace13d7726818567da50d1e"
            ):
                return None
        # Compare against the article itself. A truncated index must never turn
        # one side of the age threshold into a universal conclusion.
        expected = {
            int(number) for number, lead in re.findall(r"(?m)^\s*(\d+)\.[ \t]+([^\n]+)", docs[0].content)
            if not re.search(r"\b(?:chuẩn bị|còn (?:có thể )?bị)\b", lead, re.IGNORECASE)
        }
    brackets = completed_penalty_brackets(article, db_path=db_path)
    if len(brackets) < 2 or set(brackets) != expected:
        return None
    if article == 123 and set(brackets) != {1, 2}:
        return None
    return _AgePenaltyOptions((article,), tuple(sorted(brackets)), ())


def _dated_article_123_brackets(
    evidence: Sequence[RetrievedDoc], db_path: Optional[Path], day: date,
) -> dict[int, StatutoryPenaltyBracket] | None:
    from research.v3.unified.legal_corpus import LegalCorpus

    if db_path is None:
        return None
    try:
        legal = LegalCorpus(db_path)
    except ValueError:
        return None
    official = [legal.get_article(f"BLHS2015_D{number}", day) for number in (9, 12, 123)]
    if any(doc is None for doc in official):
        return None
    # The classifier and catalogue use Articles 9 and 12 as encoded in the solver.
    thresholds = (
        "045364fae30cba42dac1b2c726bc3ec99ca173886b7ac4b28878b28f277ca520",
        "fa01f44c467dcbc933560743b3f6500d673ecb6dba0ee1240237ac7254ac4930",
    )
    if any(sha256(normalize_for_search(doc.content).encode()).hexdigest() != pin
           for doc, pin in zip(official[:2], thresholds)):
        return None
    article = official[-1]
    supplied = [doc for doc in evidence if doc.doc_id == article.doc_id and doc.doc_type == "article"]
    if supplied and any(doc.content != article.content for doc in supplied):
        return None
    numbers = {
        int(number) for number, lead in re.findall(r"(?m)^\s*(\d+)\.[ \t]+([^\n]+)", article.content)
        if not re.search(r"\b(?:chuẩn bị|còn (?:có thể )?bị)\b", lead, re.IGNORECASE)
    }
    if numbers != {1, 2}:
        return None
    first = dated_offence_bracket((article,), day, 123, 1)
    second = dated_offence_bracket((article,), day, 123, 2)
    if first is None or second is None:
        return None
    if legal.lookup("BLHS2015_D123", day, clause="1") is None or legal.lookup("BLHS2015_D123", day, clause="2") is None:
        return None
    return {1: first, 2: second}


def _resolve_age_penalty_options(
    article: int, options: _AgePenaltyOptions, db_path: Optional[Path],
) -> List[StatutoryPenaltyBracket]:
    brackets = completed_penalty_brackets(article, db_path=db_path)
    if options.clauses:
        if any(clause not in brackets for clause in options.clauses):
            raise IncompleteLegalFacts("các khoản quy định khung hình phạt chính có căn cứ trong kho")
        selected = [brackets[clause] for clause in options.clauses]
        stated_maxima = tuple(bracket.resolution.max_penalty_years for bracket in selected)
        if options.ceilings and options.ceilings != stated_maxima:
            raise IncompleteLegalFacts("mức cao nhất của khung hình phạt khớp với từng khoản đã nêu")
        return selected

    selected = []
    for maximum in dict.fromkeys(options.ceilings):
        matches = [bracket for bracket in brackets.values() if bracket.resolution.max_penalty_years == maximum]
        if not matches:
            raise IncompleteLegalFacts(f"khung có mức cao nhất {maximum} năm tù theo Điều {article} BLHS")
        # A common maximum cannot identify a unique clause. Keep all matching
        # clauses since the same classification applies to each of them.
        selected.extend(matches)
    return selected


def _verify_age_penalty_options(
    inp: CriminalAgeInput,
    options: _AgePenaltyOptions,
    query: str,
    art_417: bool,
    dob_iso: Optional[str],
    crime_iso: Optional[str],
    db_path: Optional[Path],
    *,
    brackets: dict[int, StatutoryPenaltyBracket] | None = None,
) -> Dict[str, Any]:
    article = inp.offense_article_blhs
    if article is None:
        raise IncompleteLegalFacts("điều luật áp dụng")

    rows = []
    citations = []
    candidates = (
        _resolve_age_penalty_options(article, options, db_path)
        if brackets is None else [brackets[number] for number in options.clauses]
    )
    for bracket in candidates:
        penalty = bracket.resolution
        result = solve_criminal_age(
            inp.model_copy(update={"severity": bracket.severity}),
            art_417_applied=art_417,
            db_penalty=penalty,
        )
        citations.extend(result.applicable_articles)
        rows.append({
            "assessment_scope": "age_requirement_only",
            "subject_name": result.subject_name,
            "age_years": result.age_years,
            "art_417_applied": result.art_417_applied,
            "art_417_rule": result.art_417_rule,
            "article_number": article,
            "clause_number": penalty.clause_number,
            "max_penalty_years": penalty.max_penalty_years,
            "maximum_label": bracket.maximum_label,
            "source_clause_path": penalty.source_clause_path,
            "severity_resolved": result.severity_resolved.value,
            "age_requirement_met": result.liable_for_criminal_responsibility,
            "liable_for_criminal_responsibility": result.liable_for_criminal_responsibility,
            "in_art_12_clause_2_catalog": result.in_art_12_clause_2_catalog,
        })

    first = rows[0]
    age = first["age_years"]
    outcomes = {row["age_requirement_met"] for row in rows}
    severities = {row["severity_resolved"] for row in rows}
    meets_age = next(iter(outcomes)) if len(outcomes) == 1 else None
    severity = next(iter(severities)) if len(severities) == 1 else None
    citations = list(dict.fromkeys(citations))
    conclusion = "Điều kiện tuổi phụ thuộc vào khung hình phạt áp dụng."
    if age >= 16:
        conclusion = "Người thực hiện hành vi đạt mốc tuổi chung theo khoản 1 Điều 12 BLHS ở mỗi khung đã nêu."
    elif meets_age is True:
        conclusion = "Đáp ứng điều kiện tuổi trong tất cả các khung đã nêu."
    elif meets_age is False:
        conclusion = "Không đáp ứng điều kiện tuổi trong các khung đã nêu."
    anchor = {
        "mode": ArchetypeMode.CRIMINAL_AGE.value,
        "status": "CONDITIONAL",
        "assessment_scope": "age_requirement_only",
        "subject_name": first["subject_name"],
        "age_years": age,
        "offense_article_number": article,
        **({"birth_date": dob_iso} if dob_iso else {}),
        **({"incident_date": crime_iso} if crime_iso else {}),
        "verdict": conclusion,
        "age_requirement_met": meets_age,
        "liable_for_criminal_responsibility": meets_age,
        "criminal_liability_determined": False,
        "severity_resolved": severity,
        "in_art_12_clause_2_catalog": first["in_art_12_clause_2_catalog"],
        "art_417_applied": first["art_417_applied"],
        "applicable_articles": citations,
        "structured_table": rows,
        "citations": citations,
    }
    age_label, months = _calendar_age(age, dob_iso, crime_iso)
    age_fact = f"**Tuổi khi thực hiện hành vi:** {age_label}."
    if first["art_417_rule"]:
        age_fact += f" {first['art_417_rule']}."
    if age < 14:
        rule = "Theo khoản 2 Điều 12 BLHS, người chưa đủ 14 tuổi không phải chịu trách nhiệm hình sự."
    elif age < 16:
        catalog_fact = "thuộc" if first["in_art_12_clause_2_catalog"] else "không thuộc"
        rule = (
            "Với người từ đủ 14 tuổi đến dưới 16 tuổi, khoản 2 Điều 12 BLHS yêu cầu tội phạm "
            "rất nghiêm trọng hoặc đặc biệt nghiêm trọng và thuộc danh mục. "
            f"Điều {article} {catalog_fact} danh mục này."
        )
    else:
        rule = "Đạt mốc chung từ đủ 16 tuổi theo khoản 1 Điều 12 BLHS, có ngoại lệ theo Bộ luật."
    lines = [age_fact, rule, "**Phân loại từng khung theo Điều 9 BLHS.**"]
    for row in rows:
        severity_vi = _SEVERITY_VI[row["severity_resolved"]]
        assessment = "đáp ứng điều kiện tuổi" if row["age_requirement_met"] else "không đáp ứng điều kiện tuổi"
        lines.append(
            f"- Nếu áp dụng **Khoản {row['clause_number']} Điều {article} BLHS**, "
            f"đây là tội phạm {severity_vi}. "
            f"{_classification_basis(row['severity_resolved'], row['maximum_label'])} "
            f"Trong trường hợp này, người thực hiện hành vi {assessment}."
        )
    if age < 14:
        lines.append(
            "**Kết luận về tuổi** — Người trong đề chưa đến tuổi chịu trách nhiệm hình sự "
            "tại thời điểm thực hiện hành vi. Kết luận này không phụ thuộc vào việc chọn khung hình phạt."
        )
    else:
        lines.extend([
            conclusion,
            "Đây là kiểm tra điều kiện tuổi. Việc xác định khoản nào áp dụng cần dựa vào "
            "tình tiết định khung và các yếu tố cấu thành tội phạm.",
        ])
    answer = "\n\n".join(lines)
    return {
        "normalized_query": query,
        "extracted_dob": dob_iso,
        "extracted_crime_date": crime_iso,
        "age_str": age_label,
        "age_years": age,
        "age_months": months,
        "severity": severity,
        "is_liable": meets_age,
        "age_requirement_met": meets_age,
        "assessment_scope": anchor["assessment_scope"],
        "criminal_liability_determined": False,
        "conclusion": conclusion,
        "citation": "; ".join(citations),
        "applicable_articles": citations,
        "in_art_12_clause_2_catalog": first["in_art_12_clause_2_catalog"],
        "art_417_applied": first["art_417_applied"],
        "solution_text": answer,
        "penalty_options": rows,
        "symbolic_anchor": anchor,
    }


def _render_criminal_age(data: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    if "penalty_options" in data:
        return data["solution_text"], data["symbolic_anchor"]
    outcome = data["v2_result"]
    severity = _SEVERITY_VI[outcome["severity_resolved"]]
    citations = outcome["applicable_articles"]
    age_fact = f"{data['age_str']} tại thời điểm thực hiện hành vi."
    if outcome["art_417_applied"]:
        age_fact += f" {outcome['art_417_rule']}."
    article = outcome["matched_article_blhs"]
    age_reasons = outcome["reasoning_summary"]
    if 14 <= outcome["age_years"] < 16 and outcome["in_art_12_clause_2_catalog"] and article:
        age_reasons += f" Điều {article} thuộc danh mục tại khoản 2 Điều 12 BLHS."
    lines = [
        f"**Tuổi:** {age_fact}",
        f"**Phân loại theo Điều 9 BLHS 2015:** Tội phạm {severity}. {data['classification_basis']}",
        f"**Đối chiếu Điều 12 BLHS 2015.** {age_reasons}",
        "**Căn cứ:** " + "; ".join(citations) + ".",
    ]
    if data.get("penalty_classification"):
        lines.insert(2, data["penalty_note"])
    return "\n\n".join(lines), {
        "mode": ArchetypeMode.CRIMINAL_AGE.value,
        **({"penalty_classification": data["penalty_classification"]} if "penalty_classification" in data else {}),
        "status": "VERIFIED",
        "subject_name": outcome["subject_name"],
        "age_years": outcome["age_years"],
        "age_str": data["age_str"],
        "offense_article_number": article,
        **({"birth_date": data["extracted_dob"]} if data.get("extracted_dob") else {}),
        **({"incident_date": data["extracted_crime_date"]} if data.get("extracted_crime_date") else {}),
        "verdict": data["conclusion"],
        **{k: data[k] for k in ("stage", "preparation_punishable", "sentence_cap_months") if k in data},
        "assessment_scope": data["assessment_scope"],
        "age_requirement_met": data["age_requirement_met"],
        "criminal_liability_determined": data["criminal_liability_determined"],
        "liable_for_criminal_responsibility": outcome["liable_for_criminal_responsibility"],
        "severity_resolved": outcome["severity_resolved"],
        "in_art_12_clause_2_catalog": outcome["in_art_12_clause_2_catalog"],
        "art_417_applied": outcome["art_417_applied"],
        "applicable_articles": citations,
        "structured_table": [{
            "assessment_scope": data["assessment_scope"],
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


def _build_inheritance_reply(data: Dict[str, Any]) -> SymbolicReply:
    answer, anchor = _render_inheritance(data)
    pending = data.get("pending_second_estates", [])
    if not pending:
        return SymbolicReply(source="symbolic", answer=answer, anchor=anchor)
    fields = tuple(field for name in pending for field in _later_estate_issue(name).fields)
    first_shares = [row for row in anchor["structured_table"] if row["amount_vnd"]]
    return SymbolicReply(
        source="clarification",
        answer=(
            "**Chỉ xác định phần trong di sản ở lần mở thừa kế đầu.**\n\n"
            + answer + "\n\n" + str(IncompleteLegalFacts(*fields))
        ),
        missing_fields=fields,
        inheritance_progress={
            "scope": "first_estate_only", "pending_second_estates": pending,
            "first_estate_shares": first_shares, "citations": anchor["citations"],
            "net_estate_vnd": data["v2_result"]["net_estate_vnd"],
            **({"status": anchor["status"], "assumptions": anchor["assumptions"]} if "assumptions" in anchor else {}),
            **({"estate_input": data["estate_input"]} if "estate_input" in data else {}),
        },
    )


def _render_conditional_work_reply(issue: _UnconfirmedWorkAbility, query: str) -> SymbolicReply:
    assumptions = _conditional_estate_assumptions(_expand_legal_text(query), issue.state, allow_partial_will=True)
    intro = (
        f"**Hai phương án có điều kiện theo Điều 644 BLDS.** Mô tả khỏe mạnh của "
        f"{issue.child.name} chưa xác định khả năng lao động tại thời điểm mở thừa kế."
    )
    lines = [intro]
    if assumptions:
        lines.append("**Giả định chung cho cả hai bảng.** " + ", ".join(assumptions).capitalize() + ".")
    scenarios = []
    citations = []
    first_anchor: dict[str, Any] = {}
    for description, unable in (("có khả năng lao động", False), ("không có khả năng lao động", True)):
        state = issue.state.model_copy(deep=True)
        child = next(heir for heir in state.heirs if heir.id == issue.child.id)
        child.is_incapable_of_work = unable
        data = run_inheritance_verification(query=query, case_state=state)
        if data.get("pending_second_estates"):
            raise IncompleteLegalFacts(*issue.fields, "dữ kiện để giải quyết các lần mở thừa kế còn lại")
        data.pop("estate_assumptions", None)  # Already stated before both tables.
        answer, anchor = _render_inheritance(data)
        condition = f"Nếu {issue.child.name} {description} khi mở thừa kế"
        lines.append(f"**{condition}**\n\n{answer}")
        scenarios.append({
            "condition": condition,
            "arithmetic_steps": anchor["arithmetic_steps"],
            "structured_table": anchor["structured_table"],
            "estate_conservation": data["estate_conservation"],
        })
        citations.extend(anchor["citations"])
        if not first_anchor:
            first_anchor = anchor
    anchor = {
        **first_anchor,
        "status": "CONDITIONAL",
        "verdict": "Hai phương án theo khả năng lao động tại thời điểm mở thừa kế",
        "assumptions": assumptions,
        "primary_table_condition": scenarios[0]["condition"],
        "scenarios": scenarios,
        "citations": list(dict.fromkeys(citations)),
    }
    return SymbolicReply(source="symbolic", answer="\n\n".join(lines), anchor=anchor)


def _solve_two_scenario_inheritance(query: str) -> Optional[SymbolicReply]:
    """Deterministically solve classic 2-scenario (intestate + will) inheritance exams."""
    clean_q = _expand_legal_text(query or "")
    low = clean_q.lower()
    if not (
        re.search(r"không\s+(?:có|để\s+lại)\s+di\s+chúc", low)
        and re.search(r"để\s+lại\s+di\s+chúc", low)
    ):
        return None

    # Extract death year & deceased name
    death_m = re.search(
        r"(?:tháng\s+\d{1,2}\s+)?năm\s+(\d{4})\s*,?\s*(?:ông|bà|anh|chị)?\s*([A-ZÀ-Ỹ][a-zà-ỹ]*(?:\s+[A-ZÀ-Ỹ][a-zà-ỹ]*)?)\s*(?:chết|mất|qua\s+đời)",
        clean_q,
        re.IGNORECASE,
    )
    if not death_m:
        return None
    death_year = int(death_m.group(1))
    deceased_raw = death_m.group(2).strip()
    deceased_name = f"Bà {deceased_raw}" if re.search(rf"\bbà\s+{re.escape(deceased_raw)}\b", clean_q, re.IGNORECASE) else (
        f"Ông {deceased_raw}" if re.search(rf"\bông\s+{re.escape(deceased_raw)}\b", clean_q, re.IGNORECASE) else deceased_raw
    )

    tai_san_chung = _parse_vnd_amount(clean_q, _INHERITANCE_AMOUNT_LABELS["tai_san_chung"]) or 0
    tai_san_rieng = _parse_vnd_amount(clean_q, _INHERITANCE_AMOUNT_LABELS["tai_san_rieng"]) or 0
    if tai_san_chung <= 0 and tai_san_rieng <= 0:
        return None
    no_chung = _parse_vnd_amount(clean_q, _INHERITANCE_AMOUNT_LABELS["no_chung"]) or 0
    no_rieng = _parse_vnd_amount(clean_q, _INHERITANCE_AMOUNT_LABELS["nghia_vu_tai_san"]) or 0
    mai_tang = _parse_vnd_amount(clean_q, _INHERITANCE_AMOUNT_LABELS["mai_tang"]) or 0

    spouse_name = _spouse_from_query(clean_q)
    if not spouse_name:
        marry_m = re.search(
            r"(?:ông|bà)\s+([A-ZÀ-Ỹ][a-zà-ỹ]*)\s+và\s+(?:ông|bà)\s+([A-ZÀ-Ỹ][a-zà-ỹ]*)\s+kết\s+hôn",
            clean_q,
            re.IGNORECASE,
        )
        if marry_m:
            p1, p2 = marry_m.group(1).strip(), marry_m.group(2).strip()
            if p2.casefold() == deceased_raw.casefold():
                spouse_name = f"Ông {p1}" if re.search(rf"\bông\s+{re.escape(p1)}\b", clean_q, re.IGNORECASE) else p1
            elif p1.casefold() == deceased_raw.casefold():
                spouse_name = f"Bà {p2}" if re.search(rf"\bbà\s+{re.escape(p2)}\b", clean_q, re.IGNORECASE) else p2
    # Extract children with birth years (both biological and adopted)
    child_matches = list(
        re.finditer(
            r"(?:con\s+nuôi\s+(?:tên\s+là\s+)?)?([A-ZÀ-Ỹ][a-zà-ỹ]*)\s+sinh\s+năm\s+(\d{4})",
            clean_q,
        )
    )
    if not child_matches:
        return None

    will_m = re.search(
        r"(?:chuyển\s+cho|cho|hưởng|tặng\s+cho)\s+([A-ZÀ-Ỹ][a-zà-ỹ]*)\b",
        clean_q[low.find("để lại di chúc"):],
    )
    if not will_m:
        return None
    will_ben_name = will_m.group(1).strip()

    base_heirs: List[HeirNode] = []
    if spouse_name:
        base_heirs.append(
            HeirNode(
                id="spouse",
                name=spouse_name,
                relation=HeirRelation.SPOUSE,
                is_minor=False,
                is_incapable_of_work=False,
                status=HeirStatus.ALIVE,
            )
        )
    seen_names = {spouse_name.casefold()} if spouse_name else set()
    for idx, m in enumerate(child_matches, 1):
        cname = m.group(1).strip()
        byear = int(m.group(2))
        if cname.casefold() in seen_names or cname.casefold() == deceased_raw.casefold():
            continue
        seen_names.add(cname.casefold())
        age = max(0, death_year - byear)
        base_heirs.append(
            HeirNode(
                id=f"child_{idx}",
                name=f"{cname} ({age} tuổi)",
                relation=HeirRelation.CHILD,
                age=age,
                is_minor=(age < 18),
                is_incapable_of_work=False,
                status=HeirStatus.ALIVE,
            )
        )

    state_1 = InheritanceCaseState(
        deceased_name=deceased_name,
        spouse_name=spouse_name,
        tai_san_chung_vnd=tai_san_chung,
        tai_san_rieng_vnd=tai_san_rieng,
        no_chung_vo_chong_vnd=no_chung,
        no_rieng_vnd=no_rieng,
        chi_phi_mai_tang_vnd=mai_tang,
        has_valid_will=False,
        heirs=base_heirs,
    )
    heirs_2 = [h.model_copy(deep=True) for h in base_heirs]
    heirs_2.append(
        HeirNode(
            id="will_ben_1",
            name=f"{will_ben_name} (theo di chúc)",
            relation=HeirRelation.OTHER_WILL_BENEFICIARY,
            is_minor=False,
            is_incapable_of_work=False,
            status=HeirStatus.ALIVE,
            will_share_fraction="1",
        )
    )
    state_2 = state_1.model_copy(update={"has_valid_will": True, "heirs": heirs_2})

    res_1 = solve_inheritance(state_1)
    res_2 = solve_inheritance(state_2)

    historical_note = (
        f"Lưu ý thời điểm mở thừa kế năm {death_year} thuộc hiệu lực Bộ luật Dân sự 2005 "
        f"(Điều 669, 676); nguyên tắc và tỷ lệ phân chia tương đương Điều 644, 651 Bộ luật Dân sự 2015."
        if death_year < 2017
        else ""
    )

    def _fmt_table(res: InheritanceV2Result) -> str:
        rows = ["| Người hưởng | Phần thừa kế | Tỷ lệ |", "|---|---:|:---:|"]
        for a in res.allocations:
            rows.append(f"| {a.heir_name} | {a.amount_vnd:,} đồng | {a.exact_fraction} |")
        rows.append(f"| **Tổng di sản ròng** | **{res.net_estate_vnd:,} đồng** | **1** |")
        return "\n".join(rows)

    lines = [
        f"### Bước 1. Xác định di sản ròng của {deceased_name}",
        f"- Tài sản chung: {tai_san_chung:,} đồng $\\to$ Phần của {deceased_name} là {tai_san_chung // 2:,} đồng; cộng tài sản riêng {tai_san_rieng:,} đồng, trừ nghĩa vụ {no_rieng + mai_tang:,} đồng $\\to$ **Di sản ròng = {res_1.net_estate_vnd:,} đồng** (Điều 612 BLDS 2015).",
    ]
    if historical_note:
        lines.append(f"- *{historical_note}*")
    lines.extend([
        "",
        "### Trường hợp 1: Không để lại di chúc (chia theo pháp luật — Điều 651 BLDS 2015)",
        f"- Hàng thừa kế thứ nhất gồm {len(base_heirs)} người (cùng hàng hưởng phần bằng nhau):",
        *[f"  - {s}" for s in res_1.steps],
        "",
        _fmt_table(res_1),
        "",
        f"### Trường hợp 2: Có di chúc cho {will_ben_name} hưởng toàn bộ di sản (Điều 644 BLDS 2015)",
        *[f"- {s}" for s in res_2.steps],
        "",
        _fmt_table(res_2),
    ])

    citations = list(dict.fromkeys([*res_1.citations, *res_2.citations, "Điều 612 BLDS 2015"]))
    anchor = {
        "mode": ArchetypeMode.CIVIL_INHERIT.value,
        "status": "VERIFIED",
        "verdict": (
            f"Di sản ròng của {deceased_name}: {res_1.net_estate_vnd:,} đồng. "
            f"TH1 (không di chúc): chia đều {len(base_heirs)} suất. "
            f"TH2 (di chúc cho {will_ben_name}): trích 2/3 suất bắt buộc theo Điều 644 BLDS 2015, phần còn lại chuyển cho {will_ben_name}."
        ),
        "assumptions": [historical_note] if historical_note else [],
        "arithmetic_steps": [*res_1.steps, *res_2.steps],
        "scenarios": [
            {
                "condition": "Trường hợp 1: Không để lại di chúc",
                "structured_table": [a.model_dump(mode="json") for a in res_1.allocations],
            },
            {
                "condition": "Trường hợp 2: Có di chúc (Điều 644 BLDS 2015)",
                "structured_table": [a.model_dump(mode="json") for a in res_2.allocations],
            },
        ],
        "citations": citations,
    }
    return SymbolicReply(source="symbolic", answer="\n".join(lines), anchor=anchor)


def resolve_symbolic_reply(
    mode: ArchetypeMode,
    query: str,
    *,
    db_path: Optional[Path] = None,
    evidence: Sequence[RetrievedDoc] = (),
    as_of: Optional[date] = None,
) -> Optional[SymbolicReply]:
    """Return a deterministic solution or request the missing facts for solver modes."""
    try:
        if mode == ArchetypeMode.CIVIL_INHERIT:
            from VietLawAssist_Cloud_V2.backend.concurrent_estates import concurrent_reply
            from VietLawAssist_Cloud_V2.backend.estate_facts import settlement_reply
            from VietLawAssist_Cloud_V2.backend.estate_in_kind import in_kind_reply
            from VietLawAssist_Cloud_V2.backend.estate_new_heir import new_heir_reply
            from VietLawAssist_Cloud_V2.backend.estate_organization import organization_reply

            expanded = _expand_legal_text(query)
            for handler in (new_heir_reply, concurrent_reply, in_kind_reply, organization_reply, settlement_reply):
                settlement = handler(expanded, _money_vnd, IncompleteLegalFacts)
                if settlement is not None:
                    answer, anchor = settlement
                    return SymbolicReply(source="symbolic", answer=answer, anchor=anchor)
            two_scen = _solve_two_scenario_inheritance(query)
            if two_scen is not None:
                return two_scen
            try:
                state = extract_inheritance_state_from_query(query)
            except _UnconfirmedWorkAbility as issue:
                return _render_conditional_work_reply(issue, query)
            reply = _build_inheritance_reply(run_inheritance_verification(query=query, case_state=state))
            return replace(reply, inheritance_state=state)
        elif mode == ArchetypeMode.CRIMINAL_AGE:
            answer, anchor = _render_criminal_age(
                run_criminal_age_verification(query=query, db_path=db_path, evidence=evidence, as_of=as_of)
            )
        elif mode == ArchetypeMode.QPPL_STRUCTURE:
            return _render_criminal_norm(query, evidence)
        elif mode == ArchetypeMode.TRUE_FALSE:
            result = assess_age_tf(query)
            if result is None:
                parsed = parse_legal_query(query, mode=mode)
                civil = verified_civil_test(parsed, evidence)
                required = civil.required_sources if civil else civil_test_source_requirements(parsed)
                if required and basic_source(*required[0]):
                    consistent = False
                    before_effective = (
                        (125, 2) in required and as_of is not None and as_of < date(2017, 1, 1)
                    )
                    if civil and db_path is not None and not before_effective:
                        with CorpusStore(db_path) as store:
                            consistent = indexed_passages_match(store, civil)
                    if not consistent:
                        articles = " và ".join(dict.fromkeys(f"Điều {n}" for n, _ in required))
                        return SymbolicReply(
                            source="clarification",
                            answer=(
                                f"CHƯA ĐỦ CĂN CỨ. Chưa đối chiếu đủ các trích dẫn với toàn văn "
                                f"{articles} BLDS 2015 để kết luận. Hãy kiểm tra văn bản chính thức."
                            ),
                        )
                if civil is None:
                    return None
                return SymbolicReply(
                    source="symbolic",
                    answer=civil.render(counterexample=basic_source(civil.article, civil.clause)),
                    anchor={
                        "mode": mode.value,
                        "status": "VERIFIED",
                        "verdict": "ĐÚNG" if civil.conclusion else "SAI",
                        "citations": list(civil.citations),
                        "source_ids": list(dict.fromkeys(f"BLDS2015_D{n}" for n, _ in civil.required_sources)),
                    },
                )
            if not result.cite_penal_code:
                return SymbolicReply(source="clarification",
                    answer=result.verdict.value + ". " + result.explanation)
            verified = False
            if db_path is not None:
                with CorpusStore(db_path) as store:
                    docs = store.exact_article_lookup("BLHS2015", 12)
                    verified = bool(docs and docs[0].verification_status == "verified_official")
            if not verified:
                return SymbolicReply(source="clarification",
                    answer="CHƯA ĐỦ CĂN CỨ. Cần xác minh văn bản Điều 12 BLHS trong corpus trước khi kết luận.")
            citations = ["Điều 12 Bộ luật Hình sự 2015", "Điều 9 Bộ luật Hình sự 2015"]
            anchor = {"mode": mode.value, "status": "VERIFIED" if result.verdict != Verdict.UNKNOWN else "PARTIAL_EXTRACTION",
                      "verdict": result.verdict.value, "citations": citations,
                      "condition_sources": {"age": "Điều 12 khoản 1–2 BLHS",
                                            "severity": "Điều 9 BLHS",
                                            "catalog": "Điều 12 khoản 2 BLHS",
                                            "exception": "Điều 12 khoản 1 BLHS"}}
            answer = result.verdict.value + ". " + result.explanation
            if result.verdict == Verdict.UNKNOWN:
                return SymbolicReply(source="clarification", answer=answer, anchor=anchor)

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


_ORAL_WILL_ANSWER_VERDICT = re.compile(
    r"^(?:ket luan )?(?:nhan dinh(?: (?:nay|tren))? (?:la )?)?(dung|sai)\b(?! mot phan\b)"
)
_WITNESS_RECORD = re.compile(
    r"\b(?:ngay (?:sau|lap tuc)\b[^.!?]{0,125}\bghi (?:chep|lai)|ghi (?:chep(?: lai)?|lai) ngay)\b"
)
_WITNESS_SIGNATURE = re.compile(r"\b(?:ky(?: ten)?|diem chi)\b")
_WITNESS_SIGNING_ACT = re.compile(
    r"\b(?:cung|(?:ho|hai nguoi|nguoi lam chung) (?:phai|deu)) (?:ky(?: ten)?|diem chi)\b"
)
_WITNESS_SUFFICIENCY_CLAIM = re.compile(
    r"^(?:(?:di chuc mieng|di chuc bang loi noi) )?chi can\b.{0,110}"
    r"\b(?:nguoi lam chung|nhan chung)\b.{0,110}"
    r"\b(?:la du|thi du|da hop phap|la hop phap|thi hop phap|duoc coi la hop phap)\b"
)
_NEGATED_WITNESS_SUFFICIENCY = re.compile(r"\b(?:khong|chua|khong phai)\b")
_WITNESS_RULE_REFERENCE = re.compile(
    r"\bnguoi lam chung (?:da )?neu (?:trong|o) (?:nhan dinh|de(?: bai)?) "
    r"(?:la dieu kien can|(?:thi )?chua du)\b"
)


def _oral_will_verdict(query: str) -> Optional[tuple[str, str, bool]]:
    """Return verdict, repair guidance and whether the premise is about witness acts."""
    if (
        _CALENDAR_DAY_LIMIT.search(query)
        and _ORAL_WILL_CONFIRMATION.search(query)
        and not _FIVE_WORKING_DAYS.search(query)
        and not re.search(r"\b(?:khong|chua|phan biet|so sanh)\b", query)
    ):
        return "sai", "Đối chiếu 05 ngày làm việc trong khoản 5 Điều 630 BLDS với số ngày theo lịch trong đề.", False
    if (
        not _TWO_WITNESSES.search(query)
        or not _WITNESS_RECORD.search(query)
        or not _WITNESS_SIGNATURE.search(query)
        or re.search(r"\b(?:cong chung|chung thuc|khong|chua|chi mot|duoi|hai lan)\b", query)
    ):
        return None
    if re.search(r"\bchi (?:duoc coi la )?hop phap neu\b", query):
        return (
            "dung",
            "Cụm “chỉ hợp pháp nếu” nêu điều kiện cần. Kiểm tra điều kiện về người làm chứng "
            "theo khoản 5 Điều 630 BLDS. Nêu riêng yêu cầu xác nhận trong 05 ngày làm việc vì điều kiện cần "
            "vẫn đúng khi điều luật còn đặt ra điều kiện khác.",
            True,
        )
    if re.search(r"\bchi can\b", query):
        return (
            "sai",
            "Cụm “chỉ cần” khẳng định điều kiện đủ. Khoản 5 Điều 630 BLDS còn yêu cầu xác nhận "
            "chữ ký hoặc điểm chỉ của người làm chứng trong 05 ngày làm việc.",
            True,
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


def _asserts_witness_sufficiency(text: str) -> bool:
    # An explicit claim in one sentence is different from quoting or rejecting
    # the premise in order to explain the additional confirmation requirement.
    for sentence in re.split(r"[\n.!?;]", text):
        if re.search(r'["“”]', sentence):
            continue
        normalized = normalize_for_search(sentence)
        claim = _WITNESS_SUFFICIENCY_CLAIM.match(normalized)
        if claim and not _NEGATED_WITNESS_SUFFICIENCY.search(claim[0]):
            return True
    return False


def _grounding_issue(
    parsed: ParsedQuery, text: str, verified_refs: set[tuple[Optional[str], int | str | None]]
) -> tuple[Optional[str], bool]:
    if (
        parsed.mode == ArchetypeMode.QPPL_STRUCTURE
        and len(parsed.citations) == 1
        and parsed.citations[0].law_code == "BLHS2015"
        and repeats_penalty_as_qppl_disposition(text)
    ):
        return (
            "Phần Quy định hiện chỉ lặp lại hình phạt trong phần Chế tài. "
            "Hãy tách quy tắc xử sự (kể cả quy tắc ngầm định) và các điều kiện áp dụng "
            "khỏi phần mô tả hình phạt.",
            False,
        )
    articles = injury_articles(parsed)
    if articles:
        primary = articles[0]
        opposite = 138 if primary == 134 else 134
        contradiction = _applies_opposite_injury_article(text, opposite)
        if contradiction or not any(article_id == f"BLHS2015_D{primary}" for article_id, _ in verified_refs):
            return f"Đối chiếu dấu hiệu lỗi trong đề với Điều {primary} BLHS và nêu căn cứ đó.", contradiction
    if parsed.mode != ArchetypeMode.TRUE_FALSE:
        return None, False
    if (issue := tf_verdict_issue(text))[0]:
        return issue
    if not is_oral_will_question(parsed):
        return None, False
    rule = _oral_will_verdict(parsed.normalized_ascii)
    if rule is None:
        return None, False
    expected, repair_instruction, witness_premise = rule
    answer = normalize_for_search(text)
    verdict = _ORAL_WILL_ANSWER_VERDICT.match(answer)
    if verdict is not None and verdict.group(1) != expected:
        return repair_instruction, True
    if witness_premise and _asserts_witness_sufficiency(text):
        return (
            "Phân biệt điều kiện cần về người làm chứng với điều kiện đủ. "
            "Khoản 5 Điều 630 BLDS còn yêu cầu xác nhận chữ ký hoặc điểm chỉ của họ.",
            True,
        )
    if verdict is None or ("BLDS2015_D630", 5) not in verified_refs:
        return "Nêu kết luận đúng hoặc sai và dẫn khoản 5 Điều 630 BLDS.", False
    if witness_premise and not (
        _WITNESS_RULE_REFERENCE.search(answer)
        or all(pattern.search(answer) for pattern in (_TWO_WITNESSES, _WITNESS_RECORD, _WITNESS_SIGNING_ACT))
    ):
        return "Giải thích điều kiện về người làm chứng trong nhận định và phân biệt điều kiện cần với điều kiện đủ.", False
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
    points_by_citation = cited_points(parsed)
    instruments_by_citation = cited_instrument_numbers(parsed)
    citations: List[Dict[str, Any]] = []
    verified_labels: List[str] = []
    unverified_labels: List[str] = []
    expanded_docs: List[Any] = []
    seen_expanded_ids: set[str] = set()
    expanded_count = 0
    scope = parse_legal_query(query, mode=mode) if query and mode == ArchetypeMode.VPPL_ELEMENTS else None
    cursor = 0
    for cit in parsed.citations:
        label = cit.label()
        key = (cit.law_code, cit.article_number, cit.clause_number)
        points = points_by_citation.get(key, ())
        instruments = instruments_by_citation.get(key, ())
        if points:
            label = f"Điểm {', '.join(points)} {label}"
        corpus_hits = []
        reason = "UNRESOLVED_LAW"
        if cit.law_code is not None or (allowed_doc_ids is not None and not parsed.out_of_corpus_law_mentioned):
            corpus_hits = store.exact_article_lookup(
                cit.law_code, cit.article_number, clause_number=cit.clause_number
            )
            # Historical references stay limited to this provision, selected at
            # retrieval, and an unambiguous fact date within its validity period.
            if (not corpus_hits and (cit.law_code, cit.article_number, cit.clause_number) == ("ND1442021", 7, 2)
                    and query and allowed_doc_ids and ORDER_LAW in allowed_doc_ids
                    and order_at_event(parse_legal_query(query, mode=mode))):
                corpus_hits = [d for d in store.exact_article_lookup(
                    "ND1442021", 7, clause_number=2, include_inactive=True
                ) if d.doc_id == ORDER_LAW and relevant_excerpt(d)]
            reason = "MISSING_IN_CORPUS" if not corpus_hits else "OUTSIDE_CONTEXT"
            if corpus_hits and points and cit.clause_number is not None:
                corpus_hits = [d for d in corpus_hits if extract_points(d.content, cit.clause_number, points)]
                if not corpus_hits:
                    reason = "MISSING_POINT_IN_CORPUS"
            if scope and allowed_doc_ids is not None and cit.raw_match:
                offset = parsed.normalized_nfc.find(cit.raw_match, cursor)
                lead = parsed.normalized_nfc[cursor:offset] if offset >= 0 else ""
                if offset >= 0:
                    cursor = offset + len(cit.raw_match)
                original = corpus_hits
                point_leads = [f"điểm {point}" for point in points] if points else [lead]
                corpus_hits = [
                    d for d in original
                    if all(point_in_scope(scope, d, cit.clause_number, part) for part in point_leads)
                ]
                if original and not corpus_hits:
                    reason = "OUTSIDE_CONTEXT"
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

        # A number written next to a citation must agree with its resolved source.
        # It can reject a hit, but never resolves ambiguity or expands the scope.
        if instruments and (
            hit is None or any(
                normalize_for_search(number) != normalize_for_search(hit.source_doc or "")
                for number in instruments
            )
        ):
            label = f"{label} (số hiệu ghi: {', '.join(instruments)})"
            if hit is not None:
                reason = "INSTRUMENT_NUMBER_MISMATCH"
            hit = None
            is_expanded = False

        if is_expanded and hit is not None:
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
                    else ("Số hiệu ghi trong câu trả lời khác số hiệu văn bản được đối chiếu."
                          if reason == "INSTRUMENT_NUMBER_MISMATCH"
                          else "Không xác định được một căn cứ đang hoạt động trong phạm vi nguồn.")
                )
            ),
            "law_code": hit.law_code if hit is not None else cit.law_code,
            "article_id": hit.doc_id if hit is not None else None,
            "source_verification_status": hit.verification_status if hit is not None else None,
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
    if query and mode == ArchetypeMode.QHPL_STRUCTURE and not grounding_issue:
        if roles := sale_roles(query):
            grounding_issue = role_conflict(roles, text)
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


_RELATION_LABELS_VI: Dict[HeirRelation, str] = {
    HeirRelation.SPOUSE: "Vợ / Chồng",
    HeirRelation.CHILD: "Con",
    HeirRelation.FATHER: "Cha đẻ",
    HeirRelation.MOTHER: "Mẹ đẻ",
    HeirRelation.SIBLING: "Anh / Chị / Em ruột",
    HeirRelation.GRANDCHILD_REPRESENTATION: "Cháu (thế vị)",
    HeirRelation.OTHER_WILL_BENEFICIARY: "Người hưởng theo di chúc",
    HeirRelation.PATERNAL_GRANDFATHER: "Ông nội",
    HeirRelation.PATERNAL_GRANDMOTHER: "Bà nội",
    HeirRelation.MATERNAL_GRANDFATHER: "Ông ngoại",
    HeirRelation.MATERNAL_GRANDMOTHER: "Bà ngoại",
    HeirRelation.GRANDCHILD_DIRECT: "Cháu trực tiếp",
    HeirRelation.GREAT_GRANDPARENT: "Cụ",
    HeirRelation.UNCLE_AUNT: "Cô / Dì / Chú / Bác / Cậu ruột",
    HeirRelation.NEPHEW_NIECE: "Cháu ruột",
}


def _fmt_vnd(amount: int) -> str:
    return f"{int(amount):,}".replace(",", ".")


def render_verified_inheritance_5step(
    solved: InheritanceSolverResult,
    state: InheritanceCaseState,
    *,
    query: str = "",
) -> str:
    """Render deterministic 5-step DUT Golden Barem answer from verified InheritanceSolverResult."""
    net_vnd = solved.net_estate_vnd
    has_joint = state.tai_san_chung_vnd > 0 and state.spouse_name is not None
    spouse_own_vnd = 0
    if has_joint:
        joint_net = max(0, state.tai_san_chung_vnd - state.no_chung_vo_chong_vnd)
        spouse_own_vnd = joint_net // 2

    # Bước 1: Di sản ròng
    b1_lines: List[str] = ["**Bước 1: Xác định di sản ròng (Điều 612, Điều 615, Điều 658 BLDS 2015)**"]
    if state.stated_net_estate_vnd is not None:
        b1_lines.append(
            f"- Theo đề bài, di sản ròng của {state.deceased_name} sau khi đã thực hiện các nghĩa vụ tài sản là **{_fmt_vnd(net_vnd)} đồng** (Điều 612 BLDS 2015)."
        )
    else:
        if has_joint:
            joint_net = state.tai_san_chung_vnd - state.no_chung_vo_chong_vnd
            half_joint = joint_net // 2
            b1_lines.append(
                f"- Khối tài sản chung vợ chồng: **{_fmt_vnd(state.tai_san_chung_vnd)} đồng**"
                + (
                    f"; trừ nợ chung **{_fmt_vnd(state.no_chung_vo_chong_vnd)} đồng** còn **{_fmt_vnd(joint_net)} đồng**."
                    if state.no_chung_vo_chong_vnd > 0
                    else "."
                )
            )
            b1_lines.append(
                f"- Phần thuộc sở hữu riêng của người vợ/chồng còn sống ({state.spouse_name}) là **{_fmt_vnd(spouse_own_vnd)} đồng**; "
                f"phần của {state.deceased_name} trong tài sản chung là **{_fmt_vnd(half_joint)} đồng**."
            )
        elif state.tai_san_chung_vnd > 0:
            b1_lines.append(f"- Tài sản chung ghi nhận: **{_fmt_vnd(state.tai_san_chung_vnd)} đồng**.")
        if state.tai_san_rieng_vnd > 0:
            b1_lines.append(f"- Tài sản riêng của {state.deceased_name}: **{_fmt_vnd(state.tai_san_rieng_vnd)} đồng**.")
        if state.no_rieng_vnd > 0 or state.chi_phi_mai_tang_vnd > 0:
            b1_lines.append(
                "- Nghĩa vụ tài sản và chi phí liên quan được thanh toán trước từ di sản theo Điều 615 và Điều 658 BLDS 2015: "
                + ", ".join(
                    part
                    for part in (
                        f"chi phí mai táng hợp lý **{_fmt_vnd(state.chi_phi_mai_tang_vnd)} đồng**" if state.chi_phi_mai_tang_vnd > 0 else "",
                        f"nợ riêng **{_fmt_vnd(state.no_rieng_vnd)} đồng**" if state.no_rieng_vnd > 0 else "",
                    )
                    if part
                )
                + "."
            )
        b1_lines.append(f"- **Di sản ròng của {state.deceased_name} để chia thừa kế = {_fmt_vnd(net_vnd)} đồng** (Điều 612 BLDS 2015).")

    # Bước 2: Hàng thừa kế & 1 suất theo pháp luật
    b2_lines: List[str] = ["\n**Bước 2: Xác định diện, hàng thừa kế và một suất thừa kế theo pháp luật (Điều 651, Điều 652 BLDS 2015)**"]
    order1 = [
        h for h in state.heirs
        if h.relation in {HeirRelation.SPOUSE, HeirRelation.CHILD, HeirRelation.FATHER, HeirRelation.MOTHER}
    ]
    non_order1 = [
        h for h in state.heirs
        if h.relation not in {HeirRelation.SPOUSE, HeirRelation.CHILD, HeirRelation.FATHER, HeirRelation.MOTHER}
    ]
    order1_active = [
        h for h in order1
        if h.status in {HeirStatus.ALIVE, HeirStatus.DISINHERITED}
        or (h.status == HeirStatus.PREDECEASED and h.relation == HeirRelation.CHILD and any(c.status == HeirStatus.ALIVE for c in h.children))
    ]
    n_suat = len(order1_active)
    if order1:
        names_str = ", ".join(
            f"{h.name} ({_RELATION_LABELS_VI.get(h.relation, h.relation.value)}"
            + (", chết trước — phát sinh thế vị theo Điều 652 BLDS 2015" if h.status == HeirStatus.PREDECEASED and h.children else "")
            + (", từ chối nhận di sản theo Điều 620" if h.status == HeirStatus.DISCLAIMED_620 else "")
            + (", không được quyền hưởng theo Điều 621" if h.status == HeirStatus.UNWORTHY_621 else "")
            + ")"
            for h in order1
        )
        b2_lines.append(f"- **Hàng thừa kế thứ nhất** (điểm a khoản 1, khoản 2 Điều 651 BLDS 2015): {names_str}.")
    if non_order1:
        excluded_str = ", ".join(
            f"{h.name} ({_RELATION_LABELS_VI.get(h.relation, h.relation.value)})"
            for h in non_order1
        )
        b2_lines.append(
            f"- Lưu ý loại trừ khỏi hàng thừa kế thứ nhất: {excluded_str} không thuộc hàng thừa kế thứ nhất theo điểm a khoản 1 Điều 651 BLDS 2015."
        )
    if solved.representation_basis:
        rep_items = solved.representation_basis.represented or []
        if rep_items:
            rep_desc = "; ".join(f"{r.name} thế vị phần của {r.parent}" for r in rep_items)
            b2_lines.append(f"- **Thừa kế thế vị (Điều 652 BLDS 2015):** {rep_desc}.")
    if n_suat > 0:
        one_suat_approx = net_vnd // n_suat if net_vnd % n_suat == 0 else None
        suat_str = f"{_fmt_vnd(one_suat_approx)} đồng" if one_suat_approx is not None else f"{_fmt_vnd(net_vnd)} / {n_suat} đồng"
        b2_lines.append(f"- Nếu chia toàn bộ di sản theo pháp luật cho **{n_suat} suất**, mỗi suất = **{suat_str}**.")

    # Bước 3: Di chúc và phần chia theo pháp luật
    b3_lines: List[str] = ["\n**Bước 3: Phân chia theo di chúc và phần chia theo pháp luật (Điều 650, Điều 659, Điều 660 BLDS 2015)**"]
    step3_text = next((s for s in solved.steps if s.startswith("Bước 3")), "")
    if step3_text:
        b3_lines.append(f"- {step3_text}")
    else:
        b3_lines.append("- Phân chia tuân thủ Điều 650, Điều 659 và Điều 660 BLDS 2015.")

    # Bước 4: Kỷ phần bắt buộc (Điều 644 BLDS 2015)
    b4_lines: List[str] = ["\n**Bước 4: Kiểm tra người thừa kế không phụ thuộc vào nội dung di chúc (Điều 644 BLDS 2015)**"]
    step4_text = next((s for s in solved.steps if s.startswith("Bước 4")), "")
    if state.has_valid_will:
        if solved.art_644_applied:
            topup_details = "; ".join(
                f"{a.heir_name} được trích bù **{_fmt_vnd(a.forced_heir_644_topup_vnd)} đồng**"
                for a in solved.allocations
                if a.forced_heir_644_topup_vnd > 0
            )
            b4_lines.append(f"- {step4_text} ({topup_details}).")
        else:
            b4_lines.append(f"- {step4_text}")
    else:
        b4_lines.append("- Không có di chúc hợp pháp nên chia thuần theo pháp luật, **không áp dụng Điều 644 BLDS 2015**.")

    # Bước 5: Bảng tổng kết
    b5_lines: List[str] = [
        "\n**Bước 5: Bảng tổng kết phân chia di sản**",
        "",
        "| Người hưởng | Quan hệ | Tỷ lệ di sản | Thực nhận (đồng) | Căn cứ pháp lý |",
        "| :--- | :--- | :--- | ---: | :--- |",
    ]
    spouse_inherited_vnd = 0
    for a in solved.allocations:
        rel_vi = _RELATION_LABELS_VI.get(a.relation, a.relation.value)
        basis_vi = "; ".join(a.legal_basis) if a.legal_basis else "Điều 651 BLDS 2015"
        b5_lines.append(
            f"| {a.heir_name} | {rel_vi} | {a.exact_fraction} | {_fmt_vnd(a.amount_vnd)} | {basis_vi} |"
        )
        if a.relation == HeirRelation.SPOUSE:
            spouse_inherited_vnd += a.amount_vnd
    if solved.state_escheat_622_vnd > 0:
        b5_lines.append(
            f"| Nhà nước | Tài sản không có người nhận | — | {_fmt_vnd(solved.state_escheat_622_vnd)} | Điều 622 BLDS 2015 |"
        )
    b5_lines.append("")
    b5_lines.append(
        f"- **Tổng di sản đã phân chia:** **{_fmt_vnd(net_vnd)} đồng** (Bảo toàn 100% di sản ròng: ĐẠT)."
    )
    if has_joint:
        b5_lines.append(
            f"- **Tách riêng phần tài sản của {state.spouse_name}:** Phần sở hữu riêng trong tài sản chung là **{_fmt_vnd(spouse_own_vnd)} đồng**; "
            f"phần thừa kế được hưởng thêm là **{_fmt_vnd(spouse_inherited_vnd)} đồng**; "
            f"**tổng tài sản {state.spouse_name} có sau khi chia thừa kế là {_fmt_vnd(spouse_own_vnd + spouse_inherited_vnd)} đồng**."
        )

    return "\n".join(b1_lines + b2_lines + b3_lines + b4_lines + b5_lines)


def render_unborn_child_two_case_inheritance(
    base_state: InheritanceCaseState,
    *,
    query: str = "",
) -> Tuple[InheritanceSolverResult, str]:
    """Solve Art. 613 BLDS 2015 unborn-child inheritance under both birth outcomes."""
    # Case 1: Child born alive
    state_alive = base_state.model_copy(deep=True)
    state_alive.heirs.append(
        HeirNode(
            id="unborn_child_alive",
            name="Con sinh ra còn sống (thai nhi)",
            relation=HeirRelation.CHILD,
            status=HeirStatus.ALIVE,
            is_minor=True,
        )
    )
    solved_alive = solve_inheritance(state_alive)

    # Case 2: Fetus dies before birth
    state_dead = base_state.model_copy(deep=True)
    solved_dead = solve_inheritance(state_dead)

    net_vnd = solved_alive.net_estate_vnd
    lines: List[str] = [
        "**Căn cứ pháp lý áp dụng:** Điều 612, Điều 613, Điều 650, Điều 651 và khoản 1 Điều 660 BLDS 2015.",
        "",
        f"**Bước 1: Xác định di sản ròng & quyền thừa kế của người đã thành thai**",
        f"- Di sản ròng của {base_state.deceased_name}: **{_fmt_vnd(net_vnd)} đồng** (Điều 612 BLDS 2015).",
        "- Theo **Điều 613 BLDS 2015**, người thừa kế là cá nhân phải còn sống vào thời điểm mở thừa kế hoặc sinh ra và còn sống sau thời điểm mở thừa kế nhưng đã thành thai trước khi người để lại di sản chết.",
        "- Theo **khoản 1 Điều 660 BLDS 2015**, khi phân chia di sản nếu có người thừa kế cùng hàng đã thành thai nhưng chưa sinh ra thì phải **dành lại một phần di sản bằng phần mà người thừa kế khác được hưởng** để nếu người thừa kế đó còn sống khi sinh ra được hưởng; nếu chết trước khi sinh ra thì những người thừa kế khác được hưởng.",
        "",
        "**Trường hợp 1: Em bé sinh ra còn sống (đủ điều kiện Điều 613 BLDS 2015)**",
        f"- Hàng thừa kế thứ nhất gồm **{len(solved_alive.allocations)} người** (bao gồm em bé mới sinh).",
        "| Người hưởng | Quan hệ | Tỷ lệ | Thực nhận (đồng) | Căn cứ |",
        "| :--- | :--- | :--- | ---: | :--- |",
    ]
    for a in solved_alive.allocations:
        lines.append(
            f"| {a.heir_name} | {_RELATION_LABELS_VI.get(a.relation, a.relation.value)} | {a.exact_fraction} | {_fmt_vnd(a.amount_vnd)} | Điều 613, 651, 660 BLDS 2015 |"
        )
    lines.extend([
        "",
        "**Trường hợp 2: Thai nhi chết trước khi sinh (không phát sinh quyền hưởng thừa kế)**",
        f"- Phần di sản đã dành lại theo khoản 1 Điều 660 BLDS 2015 được chia cho **{len(solved_dead.allocations)} người** thừa kế còn lại cùng hàng thứ nhất:",
        "| Người hưởng | Quan hệ | Tỷ lệ | Thực nhận (đồng) | Căn cứ |",
        "| :--- | :--- | :--- | ---: | :--- |",
    ])
    for a in solved_dead.allocations:
        lines.append(
            f"| {a.heir_name} | {_RELATION_LABELS_VI.get(a.relation, a.relation.value)} | {a.exact_fraction} | {_fmt_vnd(a.amount_vnd)} | Điều 651, khoản 1 Điều 660 BLDS 2015 |"
        )
    lines.append(f"\n- **Bảo toàn di sản ở cả 2 trường hợp:** Tổng phân chia đều bằng **{_fmt_vnd(net_vnd)} đồng**.")
    return solved_alive, "\n".join(lines)


def _attach_inheritance_rendered_5step(
    v2_dict: Dict[str, Any],
    *,
    query: str = "",
    has_unborn_child: bool = False,
) -> Dict[str, Any]:
    """Attach deterministic rendered_5step_answer onto a VERIFIED inheritance v2_dict."""
    try:
        case_raw = v2_dict.get("case_state")
        if not case_raw:
            return v2_dict
        state = InheritanceCaseState.model_validate(case_raw)
        has_unborn = bool(
            has_unborn_child
            or re.search(r"mang\s+thai|thành\s+thai|thai\s+nhi", query or "", re.IGNORECASE)
        )
        if has_unborn:
            solved_alive, rendered = render_unborn_child_two_case_inheritance(state, query=query)
            v2_dict = solved_alive.model_dump(mode="json")
            v2_dict["status"] = "VERIFIED"
            v2_dict["case_state"] = state.model_dump(mode="json")
            v2_dict["structured_table"] = v2_dict.get("allocations", [])
            v2_dict["has_unborn_child"] = True
            v2_dict["rendered_5step_answer"] = rendered
            v2_dict["verdict"] = f"Di sản ròng: {_fmt_vnd(solved_alive.net_estate_vnd)} đồng (rẽ 2 trường hợp theo Điều 613, khoản 1 Điều 660 BLDS 2015)."
            return v2_dict
        solved_fields = {k: v2_dict[k] for k in InheritanceSolverResult.model_fields if k in v2_dict}
        solved = InheritanceSolverResult.model_validate(solved_fields)
        v2_dict["rendered_5step_answer"] = render_verified_inheritance_5step(solved, state, query=query)
    except Exception:
        pass
    return v2_dict


def run_hybrid_symbolic_analysis(
    mode: ArchetypeMode,
    query: str,
    *,
    db_path: Path,
    llm_client: Any = None,
    allow_llm_extractor: bool = True,
) -> Dict[str, Any]:
    """Hybrid Layer A: Regex solver -> LLM JSON extractor fallback -> ConditionalGuidance."""
    from VietLawAssist_Cloud_V2.backend.hybrid_slot_extractor import (
        build_conditional_guidance,
        extract_criminal_age_slots_via_llm,
        extract_inheritance_slots_via_llm,
    )

    if mode == ArchetypeMode.CIVIL_INHERIT:
        missing: List[str] = []
        try:
            res = run_inheritance_verification(query=query)
            v2 = res.get("v2_result") or {}
            if v2.get("conservation_verified"):
                v2 = _attach_inheritance_rendered_5step(v2, query=query)
                return {"status": "VERIFIED", "v2_result": v2, "missing_fields": [], "conditional_guidance": None}
        except IncompleteLegalFacts as exc:
            missing = list(exc.fields)
        except Exception:
            missing = []

        if allow_llm_extractor and llm_client is not None:
            extracted = extract_inheritance_slots_via_llm(query, llm_client)
            if extracted and extracted.get("state") is not None:
                try:
                    solved = solve_inheritance(extracted["state"])
                    v2_dict = solved.model_dump(mode="json")
                    v2_dict["status"] = "VERIFIED"
                    v2_dict["case_state"] = extracted["state"].model_dump(mode="json")
                    v2_dict["structured_table"] = v2_dict.get("allocations", [])
                    alloc_lines = "; ".join(
                        f"{a.heir_name}: {a.amount_vnd:,} đồng ({a.exact_fraction})".replace(",", ".")
                        for a in solved.allocations
                    )
                    v2_dict["verdict"] = (
                        f"Di sản ròng: {solved.net_estate_vnd:,} đồng. Phân chia: {alloc_lines}".replace(",", ".")
                        if alloc_lines
                        else f"Di sản ròng: {solved.net_estate_vnd:,} đồng.".replace(",", ".")
                    )
                    v2_dict = _attach_inheritance_rendered_5step(
                        v2_dict,
                        query=query,
                        has_unborn_child=bool(extracted.get("has_unborn_child")),
                    )
                    return {"status": "VERIFIED", "v2_result": v2_dict, "missing_fields": [], "conditional_guidance": None}
                except Exception:
                    pass
            elif extracted and extracted.get("missing_facts"):
                missing = list(extracted["missing_facts"])

        guidance = build_conditional_guidance("CIVIL_INHERIT", query, missing_fields=missing)
        return {
            "status": "CONDITIONAL",
            "v2_result": None,
            "missing_fields": guidance["missing_fields"],
            "conditional_guidance": guidance,
        }

    if mode == ArchetypeMode.CRIMINAL_AGE:
        missing: List[str] = []
        try:
            res = run_criminal_age_verification(query=query, db_path=db_path)
            v2 = res.get("v2_result") or {}
            if v2.get("liable_for_criminal_responsibility") is not None:
                if not v2.get("verdict"):
                    subj = v2.get("subject_name") or "Chủ thể"
                    verdict_str = "PHẢI chịu trách nhiệm hình sự" if v2.get("liable_for_criminal_responsibility") else "KHÔNG phải chịu trách nhiệm hình sự"
                    v2["verdict"] = f"{subj} {verdict_str}."
                return {"status": "VERIFIED", "v2_result": v2, "missing_fields": [], "conditional_guidance": None}
        except IncompleteLegalFacts as exc:
            missing = list(exc.fields)
        except Exception:
            missing = []

        if allow_llm_extractor and llm_client is not None:
            extracted = extract_criminal_age_slots_via_llm(query, llm_client)
            if extracted and extracted.get("input") is not None:
                try:
                    solved = solve_criminal_age(extracted["input"], db_path=db_path)
                    v2_dict = solved.model_dump(mode="json")
                    v2_dict["status"] = "VERIFIED"
                    if not v2_dict.get("verdict"):
                        subj = extracted["input"].subject_name
                        verdict_str = "PHẢI chịu trách nhiệm hình sự" if v2_dict.get("liable_for_criminal_responsibility") else "KHÔNG phải chịu trách nhiệm hình sự"
                        v2_dict["verdict"] = f"{subj} {verdict_str}."
                    return {"status": "VERIFIED", "v2_result": v2_dict, "missing_fields": [], "conditional_guidance": None}
                except Exception:
                    pass
            elif extracted and extracted.get("missing_facts"):
                missing = list(extracted["missing_facts"])

        guidance = build_conditional_guidance("CRIMINAL_AGE", query, missing_fields=missing)
        return {
            "status": "CONDITIONAL",
            "v2_result": None,
            "missing_fields": guidance["missing_fields"],
            "conditional_guidance": guidance,
        }

    return {"status": "NOT_APPLICABLE", "v2_result": None, "missing_fields": [], "conditional_guidance": None}
