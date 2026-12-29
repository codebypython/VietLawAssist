"""Shared imports for symbolic_bridge package."""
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

from .preprocess import _expand_legal_text
from .types import IncompleteLegalFacts, _MONEY_RE_TEMPLATE, _UnconfirmedWorkAbility, _VND_UNITS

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
_CHILD_QUALIFIER = (r"(?:chung|riêng|đẻ|ruột|nuôi(?:\s+hợp\s+pháp)?|hợp pháp|trai|gái|(?:(?:đã\s+)?thành niên|trưởng thành)"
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
    count_matches = list(
        re.finditer(
            rf"(?i:\b(?P<count>\d+|một|hai|ba|bốn)\s+(?:người\s+)?con(?P<qualifiers>(?:\s+{_CHILD_QUALIFIER})*)"
            r"(?P<intro>\s+(?:tên\s+là|tên|là))?\s*)(?P<list>(?:(?!\b(?:\d+|một|hai|ba|bốn)\s+(?:người\s+)?con\b)[^.;!?])*)",
            text,
        )
    )
    named_count_matches = []
    for cm in count_matches:
        group_text = cm["list"].strip()
        if re.match(r"^\([^()]+\)(?:\s|$)", group_text) and not group_text.startswith("( "):
            group_text = group_text[1:group_text.index(")")]
        child_parts = re.split(r"\s*(?:,|\bvà\b)\s*(?![^()]*\))", group_text) if group_text else []
        parsed_parts = [c for c in (_named_child(p) for p in child_parts) if c is not None]
        if cm["intro"] or parsed_parts:
            named_count_matches.append((cm, group_text, child_parts))

    if named_count_matches:
        for count_match, group_text, child_parts in named_count_matches:
            label = count_match["count"].lower()
            count = int(label) if label.isdecimal() else _CHILD_COUNT[label]
            group_matches: List[Tuple[str, Optional[int], str]] = []
            for part in child_parts[:count]:
                child = _named_child(part)
                if child:
                    group_matches.append(child)
            if len(group_matches) != count:
                raise IncompleteLegalFacts("danh sách tên của từng người con")
            matches.extend(group_matches)
            # A count scoped to sons or daughters does not exhaust a separately
            # declared child of the other kind. Never treat an unqualified total
            # as a subset when it conflicts with another explicit declaration.
            counted_names = {name.casefold() for name, _, _ in group_matches}
            genders = set(count_match["qualifiers"].casefold().split()) & {"trai", "gái"}
            for declaration in _STANDALONE_SON_OR_DAUGHTER.finditer(text):
                child = _named_child(declaration["person"])
                if child is None or child[0].casefold() in counted_names:
                    continue
                opposite = "gái" if declaration["gender"].casefold() == "trai" else "trai"
                if genders != {opposite} and len(named_count_matches) == 1:
                    raise IncompleteLegalFacts("số lượng và danh sách đầy đủ của từng người con")
                matches.append(child)
    else:
        child_relation = re.compile(
            rf"(?i:\bcon(?:\s+{_CHILD_QUALIFIER})*(?:\s+(?:tên\s+là|tên|là))?\s+)"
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
    rf"{_PERSON_TITLE}(?P<owner>{_PERSON})\s+(?i:(?:có|và)\s+(?:vợ|chồng)\s+là)\s+"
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
_UNQUALIFIED_SPOUSE = re.compile(rf"(?i:\b(?:vợ|chồng)\s+(?:là\s+)?(?:bà\s+|ông\s+|anh\s+|chị\s+)?)(?P<name>{_PERSON})")
_MARRIED_PAIR = re.compile(
    rf"{_PERSON_TITLE}(?P<first>{_PERSON})\s+(?i:và|với)\s+{_PERSON_TITLE}(?P<second>{_PERSON})\s+(?i:kết\s+hôn\b)"
    rf"|{_PERSON_TITLE}(?P<first_alt>{_PERSON})\s+(?i:kết\s+hôn\s+(?:với\s+)?){_PERSON_TITLE}(?P<second_alt>{_PERSON})\b"
)


def _spouse_from_query(query: str) -> str | None:
    owned = list(_OWNED_SPOUSE.finditer(query))
    pronouns = list(_OPENING_SPOUSE_PRONOUN.finditer(query))
    names = {}
    surviving = list(_SURVIVING_SPOUSE.finditer(query))
    married = (
        list(_MARRIED_PAIR.finditer(query))
        if not re.search(r"\b(?:đã\s+)?ly\s+hôn\b", _FORMER_SPOUSE_DIVORCE.sub(" ", query), re.I)
        else []
    )
    opening_owner = None
    if owned or pronouns or married or any(m["owner"] for m in surviving):
        declared = {
            match["name"].casefold()
            for match in _DECLARED_CHILD.finditer(_PARENT_CHILDREN.sub(" ", query))
        }
        opening_owner = _opening_roster_owner(query, declared)
        if opening_owner is None and (owned or pronouns or any(m["owner"] for m in surviving)):
            raise IncompleteLegalFacts("người phối ngẫu của người để lại di sản")
        if opening_owner is not None:
            for match in [*pronouns, *(m for m in owned if m["owner"].casefold() == opening_owner)]:
                name = match["name"]
                if name not in _NAME_STOP:
                    names[name.casefold()] = name
            for match in married:
                first = match["first"] or match["first_alt"]
                second = match["second"] or match["second_alt"]
                if not (first and second):
                    continue
                if first.casefold() == opening_owner and second not in _NAME_STOP:
                    names[second.casefold()] = second
                elif second.casefold() == opening_owner and first not in _NAME_STOP:
                    names[first.casefold()] = first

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
            subject_part = re.sub(
                r"^(?:(?:vào|từ|khi|lúc)\s+)?(?:(?:ngày\s+\d{1,2}[/-]\d{1,2}[/-]\d{4})|"
                r"(?:tháng\s+\d{1,2}(?:\s+năm\s+|/)\d{4})|(?:năm\s+\d{4}))\s*,?\s*(?:thì\s+)?",
                "",
                part,
                flags=re.IGNORECASE,
            )
            named = _WILL_SENTENCE_SUBJECT.match(subject_part)
            pronoun = _WILL_PRONOUN.match(subject_part)
            possessor = _WILL_POSSESSOR.match(subject_part)
            background = _ESTATE_WITH_BACKGROUND.match(subject_part)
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


_UNNAMED_JOINT_CHILDREN_RE = re.compile(
    r"\b(?:có|để lại)\s+(?P<count>\d{1,2}|một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười)\s+"
    r"(?:người\s+)?con(?:\s+(?:chung|đẻ|ruột))?(?:\s*\((?P<details>[^)]*)\))?"
    r"(?=\s*(?:[,.;!?]|$))",
    re.IGNORECASE,
)


_UNNAMED_CHILD_CONFLICT = re.compile(
    r"\b(?:tranh chấp|thế vị|người thừa kế mới|từ chối|không đủ điều kiện|không được quyền hưởng|"
    r"(?:chết|mất|qua đời)\s+(?:trước|cùng|sau)|(?:con|cháu)\s+"
    r"(?:(?:đẻ|ruột|nuôi|trai|gái|cả|út)\s+)?(?:là|tên)\s+)",
    re.IGNORECASE,
)


def _unnamed_joint_children(
    query: str,
    *,
    no_will: bool,
    has_descendant_groups: bool,
    existing_children: List[HeirNode],
) -> List[HeirNode]:
    """Generate Con chung 1..N placeholders when total child count is explicit and unambiguous."""
    if existing_children or has_descendant_groups:
        return []
    matches = list(_UNNAMED_JOINT_CHILDREN_RE.finditer(query))
    if len(matches) != 1:
        return []
    m = matches[0]
    details = (m["details"] or "").lower()
    if not no_will and not re.search(r"\b(?:thành niên|trưởng thành|đủ điều kiện)\b", details):
        return []
    remaining = query[:m.start()] + query[m.end():]
    if _UNNAMED_CHILD_CONFLICT.search(remaining):
        return []
    if any(
        _OPEN_ROSTER.search(clause) and _UNCERTAIN_RELATIVE.search(clause)
        for clause in re.split(r"[.!?;\n]", remaining)
    ):
        return []
    raw_count = m["count"].casefold()
    count = int(raw_count) if raw_count.isdecimal() else _COUNT_ONLY_WORDS.get(raw_count)
    if count is None or not 1 <= count <= 20:
        return []
    is_minor = "chưa thành niên" in details
    is_incapable = "mất khả năng lao động" in details or "không có khả năng lao động" in details
    return [
        HeirNode(
            id=f"unnamed_joint_child_{i}",
            name=f"Con chung {i}",
            relation=HeirRelation.CHILD,
            is_minor=is_minor,
            is_incapable_of_work=is_incapable,
        )
        for i in range(1, count + 1)
    ]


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
    if not direct_children:
        direct_children = _unnamed_joint_children(
            clean_q,
            no_will=no_will,
            has_descendant_groups=bool(descendant_groups),
            existing_children=direct_children,
        )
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
    from .criminal_age import _parse_vn_date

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


