"""Separate stated will alternatives before running the existing inheritance verifier."""

from __future__ import annotations

import re
import unicodedata
from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from math import ceil

from VietLawAssist_Cloud_V2.backend import symbolic_bridge as bridge
from VietLawAssist_Cloud_V2.contracts.solver_models import HeirNode, HeirRelation, HeirStatus, InheritanceCaseState
from VietLawAssist_Cloud_V2.symbolic.ast_sandbox import check_fraction_identity, check_sum
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import compulsory_share_floors, estate_money_text

_NAME = r"(?:[A-ZÀ-ỸĐ][^\W\d_]*(?:-[A-ZÀ-ỸĐ][^\W\d_]*)?)"
_TITLE = r"(?:(?i:ông|bà|anh|chị|cháu|bé)\s+)?"
_ACTOR = rf"{_TITLE}(?P<name>{_NAME})"
_HUSBAND = rf"(?i:ông)\s+(?P<husband>{_NAME})"
_WIFE = rf"(?i:bà)\s+(?P<wife>{_NAME})"
_WILL_VERB = r"(?:để\s+lại|có|lập)"
_MARKER = re.compile(r"(?:^|(?<=[.!?\n])|(?<=[;]))\s*(?:\*\*|__)?(?P<label>[a-h1-8])[).](?:\*\*|__)?\s+", re.I)
_QUESTION_END = re.compile(
    r"(?:^|(?<=[.!?;\n]))\s*(?:hãy\s+)?(?:xác định(?:\s+và)?|tính(?:\s+và)?|chia|cho biết)"
    r"[^.!?\n;]{0,180}\b(?:di sản|thừa kế)\b[^.!?\n;]{0,100}\b(?:trường hợp|giả thiết|giả định)\s+sau\b",
    re.I,
)
_TARGET = re.compile(rf"(?i:(?:di sản(?: thừa kế)?|thừa kế)\s+của\s+){_ACTOR}\b")
_NO_WILL = re.compile(rf"(?:(?:không\s+(?:{_WILL_VERB})\s+)(?:bất kỳ\s+)?di chúc|không\s+di chúc)(?:\s+nào)?", re.I)
_WILL_AS_STATED = re.compile(
    rf"(?:(?:{_WILL_VERB})\s+di chúc(?:\s+hợp (?:pháp|lệ))?|theo\s+di chúc)"
    r"(?:\s+(?:như|nêu)\s+(?:trên|trong đề|trong dữ kiện))?",
    re.I,
)
_LEGAL_SUFFIX = re.compile(r"(?:^|[.;])\s*(?:hãy\s+)?(?:giải thích|nêu|trình bày|viện dẫn)[^.?!]*(?:căn cứ|cơ sở)[^.?!]*[.?!]?\s*$", re.I)
_TOTAL = re.compile(
    rf"(?i:(?:hãy\s+)?(?:xác định|tính|cho biết)\s+tổng\s+(?:giá trị\s+)?tài sản\s+(?:của\s+)?)"
    rf"{_ACTOR}\s+(?i:(?:có được\s+)?sau khi chia(?:\s+thừa kế|\s+di sản)?\s+(?:trong\s+)?(?:từng|mỗi|cả hai)\s+trường hợp)"
)
_MARRIAGE = re.compile(
    rf"(?:{_HUSBAND}\s+(?i:và)\s+{_WIFE}|(?i:bà)\s+(?P<wife_first>{_NAME})\s+(?i:và ông)\s+"
    rf"(?P<husband_last>{_NAME}))\s+(?i:kết hôn(?:\s+hợp pháp)?(?:\s+năm\s+(?P<year>\d{{4}}))?)"
    rf"(?P<children>\s*,\s*(?i:(?:và\s+)?có\s+[0-9a-zà-ỹđ]+\s+(?:người\s+)?con[^.!?;]+))?"
    r"(?=\s*(?:[.!?;]|$))",
)
_CHILD_MARRIAGE = re.compile(
    rf"(?P<boundary>^|[.;!?]\s*){_ACTOR}\s+(?i:kết hôn với)\s+{_TITLE}(?P<partner>{_NAME})"
    r"\s+(?i:và có)\s+(?P<list>[^.;!?]+)",
)
_POSSESSOR = rf"(?:(?i:ông|bà|anh|chị)\s+)?{_NAME}"
_MONEY = r"\d+(?:[.,]\d+)*\s+(?i:tỷ|tỉ|triệu|nghìn|ngàn|đồng)(?:\s+(?i:đồng))?"
_SHARED_ASSET = re.compile(
    rf"(?P<boundary>^|[.;!?]\s*)(?:(?i:trong thời kỳ hôn nhân|trong thời gian chung sống)\s*,\s*)?"
    rf"(?P<first>{_POSSESSOR})\s+(?i:và)\s+(?P<second>{_POSSESSOR})\s+"
    r"(?i:(?:cùng\s+)?(?:tạo lập(?: được)?|mua(?: được)?|sở hữu|có)\s+[^.;!?]{1,120}?\b(?:trị giá|giá trị))"
    rf"\s+(?P<money>{_MONEY})"
    r"(?=\s*[.;!?]|\s*$)",
)
_GIFT = re.compile(
    rf"(?P<boundary>^|[.;!?]\s*)(?:(?i:năm)\s+\d{{4}},?\s+)?{_ACTOR}\s+"
    r"(?i:được\s+[^.;!?]{1,80}?\s+(?:tặng cho riêng|tặng riêng|cho riêng|để lại riêng))"
    rf"\s+(?P<money>{_MONEY})"
    r"(?:\s+(?i:và không nhập khoản tiền này vào tài sản chung của vợ chồng))?(?=\s*[.;!?]|\s*$)",
)
_HALF = re.compile(r"(?i:tài sản chung được xác định mỗi người sở hữu (?:một nửa|1\s*/\s*2|50\s*%))(?=\s*[.!?;]|$)")
_PERSONAL_DEBT = re.compile(
    rf"(?P<boundary>^|[,.;!?]\s*){_ACTOR}\s+(?i:(?:còn|có)\s+(?:khoản\s+)?nợ riêng)\s+"
    rf"(?P<money>{_MONEY})(?=\s*(?:[.;!?]|$|(?i:và chi phí mai táng)))",
)
_UNCLASSIFIED_ASSET = re.compile(
    rf"\b(?i:trị giá|có giá trị(?:\s+là)?)\s+(?P<money>{_MONEY})"
)
_UNEQUAL = re.compile(
    r"(?i:sở hữu|được chia|được phân|tỷ lệ|tỉ lệ|phần quyền)\s+(?:là\s+)?(?P<share>\d+\s*%|\d+\s*/\s*\d+)"
)
_PARENT_DEATH = re.compile(
    rf"(?i:(?:biết rằng\s+)?cha mẹ\s+(?:của\s+)?)"
    rf"(?P<owner>{_POSSESSOR})\s+(?i:đều\s+(?:đã\s+)?(?:chết|mất|qua đời)\s+trước)\s+"
    rf"(?P<before>{_POSSESSOR})\b"
)
_NO_EXCLUSIONS = re.compile(
    r"\bkhông có người thừa kế nào từ chối hoặc bị (?:tước|truất) quyền hưởng di sản\b", re.I
)
_WHEN = (
    r"(?:(?i:năm)\s+\d{4}|(?i:tháng)\s+\d{1,2}/\d{4}|"
    r"(?:(?i:ngày)\s+)?\d{1,2}/\d{1,2}/\d{4})"
)
_DEATH_VOCAB = r"(?i:(?:đã\s+)?(?:qua đời|tử vong|mất|chết))\b"
_BOUNDARY = r"(?P<boundary>^|[.;!?]\s*)"
_DATED_NOTICES = (
    re.compile(rf"{_BOUNDARY}(?P<when>{_WHEN})\s*,?\s*{_ACTOR}\s+{_DEATH_VOCAB}(?P<tail>[^.;!?]*)"),
    re.compile(rf"{_BOUNDARY}{_ACTOR}\s+{_DEATH_VOCAB}\s+(?:(?i:vào)\s+)?(?P<when>{_WHEN})(?P<tail>[^.;!?]*)"),
)
_EXAM_HEADER = re.compile(r"^\s*(?:#{1,6}\s+)?(?:\*\*)?Câu\s+\d+(?:\s*[-–—:]\s*\d+[.,]?\d*\s+điểm)?[.:]?(?:\*\*)?[ \t]*\n+", re.I)
_UNSUPPORTED_SPOUSE_TOTAL = re.compile(
    r"(?i:phần tài sản riêng của người còn sống|sở hữu chung với người khác|tài sản của (?:người khác|cả gia đình))"
)


@dataclass(frozen=True)
class Alternative:
    label: str
    kind: str
    clause: str


@dataclass(frozen=True)
class Opening:
    start: date
    end: date
    label: str


def _plain(person: str) -> str:
    return re.sub(r"^(?:ông|bà|anh|chị|cháu|bé)\s+", "", person, flags=re.I)


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip(" .;!?")


def _alternatives(query: str):
    markers = list(_MARKER.finditer(query))
    if not 2 <= len(markers) <= 3 or len({m["label"].lower() for m in markers}) != len(markers):
        return None
    shared = query[:markers[0].start()].strip()
    question = _QUESTION_END.search(shared)
    fact_text = shared[:question.start()].strip() if question else shared
    targets = {m["name"] for m in _TARGET.finditer(question[0] if question else shared)}
    if len(targets) > 1:
        return None
    target = next(iter(targets), None)
    alternatives = []
    total = None
    for i, marker in enumerate(markers):
        end = markers[i + 1].start() if i + 1 < len(markers) else len(query)
        clause = _clean(_LEGAL_SUFFIX.sub("", query[marker.end():end]))
        if match := _TOTAL.fullmatch(clause):
            if total:
                return None
            total = (marker["label"].lower(), match["name"])
            continue
        if not re.search(r"\bdi chúc\b", clause, re.I):
            return None
        kind = "intestate" if _NO_WILL.search(clause) else "will"
        alternatives.append(Alternative(marker["label"].lower(), kind, clause))
    if {alt.kind for alt in alternatives} != {"will", "intestate"}:
        return None
    return fact_text, target, alternatives, total


def _opening(raw: str) -> Opening:
    values = [int(value) for value in re.findall(r"\d+", raw)]
    if len(values) == 1:
        year, = values
        return Opening(date(year, 1, 1), date(year, 12, 31), f"{year:04d}")
    if len(values) == 2:
        month, year = values
        start = date(year, month, 1)
        return Opening(start, date(year, month, monthrange(year, month)[1]), f"{year:04d}-{month:02d}")
    day, month, year = values
    value = date(year, month, day)
    return Opening(value, value, value.isoformat())


def _rewrite_deaths(text: str, deceased: str) -> tuple[str, Opening | None, dict[str, dict[str, str]]]:
    readings: dict[str, Opening] = {}
    matches = sorted((match for pattern in _DATED_NOTICES for match in pattern.finditer(text)), key=lambda m: m.start())
    for match in matches:
        person = match["name"].casefold()
        try:
            timing = _opening(match["when"])
        except ValueError as exc:
            raise bridge.IncompleteLegalFacts(f"ngày, tháng hoặc năm qua đời hợp lệ của {match['name']}") from exc
        if person in readings and readings[person] != timing:
            raise bridge.IncompleteLegalFacts(f"thời điểm qua đời duy nhất của {match['name']}")
        readings[person] = timing
    opening = readings.get(deceased.casefold())
    timeline: dict[str, dict[str, str]] = {}
    if not opening:
        return text, None, timeline

    def rewrite(match: re.Match) -> str:
        name = match["name"]
        timing = readings[name.casefold()]
        # Keep any other literal assertions in the existing verifier. Only
        # convert disjoint intervals with a neutral cause-of-death suffix.
        if not re.fullmatch(r"\s*(?:do\s+[^.;!?]*?)?\s*", match["tail"], re.I):
            return match[0]
        if name.casefold() == deceased.casefold():
            suffix = f" ngày {timing.start:%d/%m/%Y}" if timing.start == timing.end else ""
            timeline[name] = {"date": timing.label, "relative_to_opening": "opening"}
        elif timing.end < opening.start:
            suffix = f" trước {deceased}"
            timeline[name] = {"date": timing.label, "relative_to_opening": "before"}
        elif timing.start > opening.end:
            suffix = f" sau {deceased}"
            timeline[name] = {"date": timing.label, "relative_to_opening": "after"}
        else:
            raise bridge.IncompleteLegalFacts(
                f"{name} qua đời trước, cùng thời điểm hay sau {deceased} vì hai mốc ngày còn chồng lấp"
            )
        return f"{match['boundary']}{name} qua đời{suffix}"

    for match in reversed(matches):
        text = text[:match.start()] + rewrite(match) + text[match.end():]
    return text, opening, timeline


def _rewrite_family(text: str, deceased: str) -> tuple[str, str | None, dict[str, str], dict]:
    spouse = None
    partners = {}
    marriage_facts = {}

    def marriage(match: re.Match) -> str:
        nonlocal spouse
        husband = match["husband"] or match["husband_last"]
        wife = match["wife"] or match["wife_first"]
        role = "Vợ" if deceased.casefold() == husband.casefold() else "Chồng"
        other = wife if role == "Vợ" else husband
        if deceased.casefold() not in {husband.casefold(), wife.casefold()}:
            return match[0]
        if spouse and spouse.casefold() != other.casefold():
            raise bridge.IncompleteLegalFacts("người phối ngẫu còn sống tại thời điểm mở thừa kế")
        spouse = other
        marriage_facts.update(spouse_role="vợ" if role == "Vợ" else "chồng",
                              marriage_year=int(match["year"]) if match["year"] else None)
        kids = match["children"]
        if kids:
            kids = re.sub(r"^\s*,\s*(?:và\s+)?", "", kids, flags=re.I)
            kids = f". {deceased} {kids}"
        return f"{role} là {spouse}{kids or ''}"

    text = _MARRIAGE.sub(marriage, text)

    def child_marriage(match: re.Match) -> str:
        person = match["name"]
        if person.casefold() == deceased.casefold():
            return match[0]
        partner = match["partner"]
        if partner in partners and partners[partner] != person:
            raise bridge.IncompleteLegalFacts(f"quan hệ của {partner} với người để lại di sản")
        partners[partner] = person
        return f"{match['boundary']}{person} có {match['list']}"

    return _CHILD_MARRIAGE.sub(child_marriage, text), spouse, partners, marriage_facts


def _rewrite_money(text: str, deceased: str, spouse: str | None) -> tuple[str, dict]:
    outside = {"personal_assets_vnd": 0, "personal_debts_vnd": 0}

    def value(money: str) -> int:
        number, unit, *_ = money.lower().split()
        return bridge._money_vnd(number, unit)

    def personal_debt(match: re.Match) -> str:
        if match["name"].casefold() == deceased.casefold():
            return match[0]
        if spouse and match["name"].casefold() == spouse.casefold():
            outside["personal_debts_vnd"] += value(match["money"])
        return "" if match["boundary"].startswith(",") else match["boundary"]

    for claim in _UNEQUAL.finditer(text):
        half = re.sub(r"\s+", "", claim["share"]) in {"50%", "1/2"}
        if not half and spouse:
            raise bridge.IncompleteLegalFacts("phần quyền sở hữu thực tế trong tài sản chung và cách tách từng phần")

    def shared(match: re.Match) -> str:
        owners = {_plain(match[key]).casefold() for key in ("first", "second")}
        if not spouse or owners != {deceased.casefold(), spouse.casefold()}:
            return match[0]
        return f"{match['boundary']}Tài sản chung {match['money']}"

    def separate(match: re.Match) -> str:
        if deceased.casefold() != match["name"].casefold():
            if spouse and match["name"].casefold() == spouse.casefold():
                outside["personal_assets_vnd"] += value(match["money"])
            return match["boundary"]
        return f"{match['boundary']}Tài sản riêng {match['money']}"

    text = _HALF.sub("Mỗi người sở hữu một nửa tài sản chung", text)
    text = _GIFT.sub(separate, _SHARED_ASSET.sub(shared, text))
    text = _PERSONAL_DEBT.sub(personal_debt, text)
    for match in _UNCLASSIFIED_ASSET.finditer(text):
        component = re.split(r"[.!?;]\s+", text[:match.start()])[-1]
        if not re.search(r"\b(?:tài sản chung|tài sản riêng|di sản ròng)\b", component, re.I):
            raise bridge.IncompleteLegalFacts(f"người sở hữu và loại tài sản {match[0]}")
    return text, outside


def _rewrite_common(text: str, deceased: str):
    text = _clean(_EXAM_HEADER.sub("", text, count=1))
    text, opening, timeline = _rewrite_deaths(text, deceased)
    text, spouse, partners, presentation = _rewrite_family(text, deceased)
    text, outside = _rewrite_money(text, deceased, spouse)
    presentation["parents_predeceased"] = any(
        all(_plain(match[key]).casefold() == deceased.casefold() for key in ("owner", "before"))
        for match in _PARENT_DEATH.finditer(text)
    )
    presentation["no_exclusions"] = bool(_NO_EXCLUSIONS.search(text))
    text = _PARENT_DEATH.sub(
        lambda m: "Cha mẹ đều đã mất" if all(_plain(m[x]).casefold() == deceased.casefold()
                                              for x in ("owner", "before")) else m[0],
        text,
    )
    text = _NO_EXCLUSIONS.sub("", text)
    # Turn co-ordinated estate expenses into two explicitly labelled clauses.
    text = re.sub(r"\s+và\s+(?=chi phí mai táng\b)", ". ", text, flags=re.I)
    text = re.sub(
        rf"(?P<boundary>^|[.!?;]\s*)(?i:(?:biết rằng\s+)?(?:trước khi chết,\s+)?)"
        rf"(?:{_TITLE}{re.escape(deceased)}\s+(?i:còn\s+|có\s+))?"
        r"(?i:(?:khoản\s+)?nợ riêng\s+)", r"\g<boundary>Nợ riêng ", text,
    )
    # The parser accepts an age stated next to the person's name inside the
    # enumerated roster. Only move unambiguous ages without a separate date.
    age = re.compile(
        rf"(?P<place>^|[.!?;]\s*){_ACTOR}\s+(?i:(?:năm nay|đã|lúc mở thừa kế)\s+)?"
        r"(?:(?P<age>\d{1,3})\s+(?i:tuổi)|(?P<category>(?i:chưa thành niên|thành niên|trưởng thành)))\b"
        r"(?:\s*[,;]?\s+(?i:(?:và\s+)?)(?P<ability>(?i:(?:không (?:có|còn)|có|còn|mất) khả năng lao động)))?"
        r"(?=\s*(?:[.!?;]|$))"
    )
    for match in list(age.finditer(text)):
        name, years = match["name"], match["age"]
        roster = re.compile(
            rf"(?P<start>(?i:(?<!\w){re.escape(deceased)}\s+có\s+[^.;!?]{{0,50}}?\bcon\b)[^.;!?]*?)"
            rf"(?<!\w){re.escape(name)}\b(?!\s*\()"
        )
        ability = f", {match['ability']}" if match["ability"] else ""
        if years is not None:
            text = roster.sub(lambda m: f"{m['start']}{name} ({years} tuổi{ability})", text, count=1)
        elif roster.search(text):
            category = match["category"].casefold()
            # Keep the exact age unstated, using the declared category.
            text += f". Con {category}{ability.replace(',', '')} là {name}."
            if ability:
                text += f" {name}{ability}."

    text = re.sub(r"\bdi sản của mình\b", "di sản", text, flags=re.I)
    text = re.sub(r"\b[Tt]rước khi chết,\s*", "", text)
    presentation["timeline"] = timeline
    return text, spouse, partners, opening, timeline, outside, presentation


def _scenario_query(text: str, deceased: str, alternative: Alternative):
    clause = re.sub(r"^(?:giả sử|giả định|giả thiết|trường hợp|nếu)\s+", "", alternative.clause, flags=re.I)
    subject = re.match(rf"^{_ACTOR}\s+(?=(?i:không|lập|có|để lại|theo)\b)", clause)
    if subject:
        if subject["name"].casefold() != deceased.casefold():
            raise bridge.IncompleteLegalFacts(f"di chúc của {deceased} trong giả thiết {alternative.label})")
        clause = clause[subject.end():]
    if alternative.kind == "will":
        if not _WILL_AS_STATED.fullmatch(clause):
            raise bridge.IncompleteLegalFacts(f"nội dung chính xác và hiệu lực của di chúc trong giả thiết {alternative.label})")
        return text
    if not _NO_WILL.fullmatch(clause):
        raise bridge.IncompleteLegalFacts(f"các dữ kiện thay đổi ngoài di chúc trong giả thiết {alternative.label})")
    # A counterfactual changes only the named person's will. All of the
    # shared facts go back through the same parser and the same verifier.
    assertion = re.compile(
        rf"(?:^|(?<=[.!?;]))\s*{_TITLE}{re.escape(deceased)}\s+"
        rf"(?i:{_WILL_VERB}\s+(?:một\s+)?di chúc\s+hợp (?:pháp|lệ))\b[^.!?;]*"
    )
    rewritten, count = assertion.subn(f" {deceased} không để lại di chúc", text)
    if count != 1:
        raise bridge.IncompleteLegalFacts("điều khoản di chúc hợp pháp riêng của người để lại di sản")
    return rewritten


def _clarify(issue: bridge.IncompleteLegalFacts, deceased: str | None) -> dict:
    return {
        "status": "clarify", "answer": str(issue), "required_sources": [], "numeric": {},
        "facts": {"deceased": deceased, "missing_fields": list(issue.fields)},
    }


def _format_money(value: Fraction | int) -> str:
    return estate_money_text(Fraction(value))


def _date_text(label: str) -> str:
    if len(label) == 4:
        return f"năm {label}"
    day = date.fromisoformat(label + "-01" if len(label) == 7 else label)
    return f"tháng {day.month}/{day.year}" if len(label) == 7 else f"ngày {day:%d/%m/%Y}"


def _estate_arithmetic(state: InheritanceCaseState) -> str:
    if state.stated_net_estate_vnd is not None:
        return ""
    ownership = 2 if state.spouse_name else 1
    joint = Fraction(state.tai_san_chung_vnd, ownership)
    joint_debt = Fraction(state.no_chung_vo_chong_vnd, ownership)
    gross = joint + state.tai_san_rieng_vnd
    available = max(Fraction(), gross - joint_debt)
    funeral = min(available, state.chi_phi_mai_tang_vnd)
    debt = min(available - funeral, state.no_rieng_vnd)
    result = f"Di sản trước thanh toán theo Điều 612 BLDS 2015 là {_format_money(gross)} đồng."
    if joint and state.tai_san_rieng_vnd:
        result = (f"Di sản trước thanh toán theo Điều 612 BLDS 2015 là "
                  f"{_format_money(joint)} + {_format_money(state.tai_san_rieng_vnd)} = {_format_money(gross)} đồng.")
    if available == gross - joint_debt and (joint_debt or funeral or debt):
        deductions = "".join(f" − {_format_money(amount)}" for amount in (joint_debt, funeral, debt) if amount)
        result += (f" Di sản ròng là {_format_money(gross)}{deductions} = "
                   f"{_format_money(state.compute_net_estate_fraction())} đồng.")
    return result


def _forced_heir_reason(node: HeirNode, owner: str, spouse_role: str | None) -> str:
    if node.relation == HeirRelation.CHILD:
        if node.is_minor:
            age = f" ({node.age} tuổi theo đề)" if node.age is not None else ""
            return f"{node.name} là con chưa thành niên của {owner}{age}"
        return f"{node.name} là con đã thành niên của {owner} và không có khả năng lao động"
    role = {
        HeirRelation.SPOUSE: spouse_role or "người phối ngẫu",
        HeirRelation.FATHER: "cha", HeirRelation.MOTHER: "mẹ",
    }[node.relation]
    return f"{node.name} là {role} của {owner}"


def _keep_compulsory_minima(
    allocations: dict[str, int], exact: dict[str, Fraction], floors: dict[str, Fraction],
    total: Fraction,
) -> dict[str, int] | None:
    """Preserve total and integer minima while correcting the ordinary rounding."""
    if total.denominator != 1:
        return None
    minimums = {name: ceil(value) for name, value in floors.items()}
    if sum(minimums.values()) > total:
        return None

    updated = {name: max(value, minimums.get(name, 0)) for name, value in allocations.items()}
    excess = sum(updated.values()) - int(total)
    for _ in range(excess):
        donor = min(
            (name for name, value in updated.items() if value > minimums.get(name, 0)),
            key=lambda name: (exact[name] - updated[name], name),
        )
        updated[donor] -= 1
    return updated


def _exact_awards_table(answer: str, exact: dict[str, Fraction], total: Fraction) -> str:
    start = answer.index("| Người hưởng |")
    _, after, rest = answer[start:].partition("\n\n")
    table = ["| Người hưởng | Tỷ lệ di sản | Số tiền chính xác (đồng) |", "| --- | ---: | ---: |"]
    for name, amount in exact.items():
        label = " ".join(name.splitlines()).replace("|", r"\|")
        table.append(f"| {label} | {amount / total} | {_format_money(amount)} |")
    return answer[:start] + "\n".join(table) + after + rest


def _case_output(alt: Alternative, data: dict, partners: dict[str, str], presentation: dict) -> tuple[dict, str]:
    outcome = data["v2_result"]
    state = InheritanceCaseState.model_validate(data["case_state"])
    exact_net = state.compute_net_estate_fraction()
    total = outcome["net_estate_vnd"]
    allocations = {row["heir_name"]: row["amount_vnd"] for row in outcome["allocations"]}
    exact = {row["heir_name"]: Fraction(row["exact_fraction"]) * exact_net for row in outcome["allocations"]}
    if len(allocations) != len(outcome["allocations"]):
        raise bridge.IncompleteLegalFacts("tên hoặc định danh phân biệt từng người thừa kế")
    government = outcome["state_escheat_622_vnd"]
    if government:
        allocations["Nhà nước"] = government
        exact["Nhà nước"] = exact_net - sum(exact.values())
    terms = [(Fraction(1), amount) for amount in exact.values()] or [(Fraction(1), Fraction())]
    if not (
        outcome["conservation_verified"]
        and check_sum(total, list(allocations.values()))
        and check_fraction_identity(exact_net, terms)
    ):
        raise bridge.IncompleteLegalFacts("đủ dữ kiện để kiểm tổng các phần hưởng")
    excluded = {
        partner: relative for partner, relative in partners.items()
        if partner not in allocations and any(
            node.name.casefold() == relative.casefold() and node.children for node in state.heirs
        )
    }
    for partner in excluded:
        allocations[partner] = 0
        exact[partner] = Fraction()
    original = allocations
    if "Điều 644 BLDS 2015" in outcome["citations"]:
        floors = compulsory_share_floors(state)
        if floors:
            minimums = {row["heir_name"]: floors[row["heir_id"]] for row in outcome["allocations"]
                        if row["heir_id"] in floors}
            allocations = _keep_compulsory_minima(original, exact, minimums, exact_net)
    if allocations is not None and allocations != original:
        outcome = {
            **outcome,
            "allocations": [{**row, "amount_vnd": allocations[row["heir_name"]]} for row in outcome["allocations"]],
            "state_escheat_622_vnd": allocations.get("Nhà nước", 0),
        }
        data = {**data, "v2_result": outcome}
    answer, anchor = bridge._render_inheritance(data)
    # The per-scenario view omits the legacy gross-spouse subtotal because
    # the separate question may include personally owned assets and debts.
    balance = bridge._spouse_balance(data)
    if balance:
        answer = answer.replace(f"\n\n{balance}", "", 1)

    def edit_step(step: int, transform) -> None:
        nonlocal answer
        old = anchor["arithmetic_steps"][step - 1]
        prefix, _, description = old.partition(":")
        updated = transform(description.strip())
        answer = answer.replace(f"**{prefix}:**{description}", f"**{prefix}:** {updated}", 1)
        anchor["arithmetic_steps"][step - 1] = f"{prefix}: {updated}"

    def add_step_detail(step: int, detail: str) -> None:
        edit_step(step, lambda old: f"{old} {detail}")

    if allocations is None:
        constraint = (
            "Không có cách chia nguyên đồng vừa bảo toàn tổng di sản vừa bảo đảm mức tối thiểu theo Điều 644."
            if exact_net.denominator == 1
            else "Di sản ròng có phần lẻ dưới một đồng, nên cần giữ phân số để bảo toàn tổng."
        )
        edit_step(5, lambda _: f"Tổng phân bổ chính xác là {_format_money(exact_net)} đồng. {constraint}")
        answer = _exact_awards_table(answer, exact, exact_net)
        if government:
            answer = answer.replace(
                f"\n\n- Thuộc về Nhà nước theo Điều 622 BLDS 2015: {government:,} đồng.", "", 1,
            )

    owner = state.deceased_name
    sources = list(anchor["citations"])
    if arithmetic := _estate_arithmetic(state):
        add_step_detail(1, arithmetic)
    if presentation.get("marriage_year", 0) and presentation["marriage_year"] >= 2015:
        if state.tai_san_chung_vnd:
            add_step_detail(1, "Theo Điều 33 Luật Hôn nhân và gia đình 2014, đối chiếu phần tài sản chung. "
                            "Khoản 2 Điều 66 Luật Hôn nhân và gia đình 2014 áp dụng khi có yêu cầu chia di sản, "
                            "trừ trường hợp có thỏa thuận về chế độ tài sản.")
        if state.tai_san_rieng_vnd:
            add_step_detail(1, f"Đối chiếu tài sản riêng của {owner} theo Điều 43 Luật Hôn nhân và gia đình 2014.")
    if presentation["parents_predeceased"]:
        add_step_detail(2, f"Cha và mẹ của {owner} đều đã chết trước {owner} theo đề. "
                        "Hai người không được tính là người hưởng theo Điều 613 BLDS 2015.")
    direct = [node.name for node in state.heirs if node.relation in (
        HeirRelation.SPOUSE, HeirRelation.CHILD, HeirRelation.FATHER, HeirRelation.MOTHER,
    ) and node.status == HeirStatus.ALIVE]
    represented = [node for node in state.heirs if node.relation == HeirRelation.CHILD
                   and node.status == HeirStatus.PREDECEASED and node.children]
    for branch in represented:
        timing = presentation["timeline"].get(branch.name, {})
        if timing.get("relative_to_opening") == "before":
            edit_step(4, lambda old: old.replace(
                f"{branch.name} đã qua đời trước hoặc cùng thời điểm và không trực tiếp hưởng di sản.",
                f"{branch.name} chết trước {owner} {_date_text(timing['date'])} và không trực tiếp hưởng di sản.",
            ))
    if direct and all(child.status == HeirStatus.ALIVE for branch in represented for child in branch.children):
        branch_names = [f"nhánh {branch.name} có {' và '.join(child.name for child in branch.children)}"
                        for branch in represented]
        add_step_detail(2, "Theo Điều 651 BLDS 2015, các suất ở hàng thứ nhất gồm "
                        + ", ".join(direct + branch_names) + ".")
    if alt.kind == "will":
        if represented:
            edit_step(2, lambda old: old.replace(
                "Có thừa kế thế vị theo Điều 652 BLDS 2015.",
                "Xét thế vị trong phép tính suất giả định theo Điều 652 BLDS 2015 để xác định mức tối thiểu. "
                "Suất giả định không phải số tiền thực nhận theo di chúc.",
            ))
        add_step_detail(4, "Với di chúc hợp pháp theo giả thiết, di chúc có hiệu lực từ thời điểm mở thừa kế "
                        "theo khoản 1 Điều 643 BLDS 2015. Phân chia theo ý chí của người lập di chúc "
                        "theo khoản 1 Điều 659 BLDS 2015, có tính đến phần bắt buộc.")
        sources.append("Điều 643 BLDS 2015")
        forced = [row["heir_name"] for row in outcome["allocations"]
                  if any(basis.startswith("Điều 644 ") for basis in row["legal_basis"])]
        if forced:
            reasons = [_forced_heir_reason(node, owner, presentation.get("spouse_role"))
                       for node in state.heirs if node.name in forced]
            detail = "Những người được bù gồm " + ", ".join(forced) + ". " + ". ".join(reasons) + "."
            if any(node.name in forced and node.is_minor for node in state.heirs):
                detail += " Người chưa đủ 18 tuổi thuộc nhóm chưa thành niên theo khoản 1 Điều 21 BLDS 2015."
                sources.append("Điều 21 BLDS 2015")
            if presentation["no_exclusions"]:
                detail += " Theo đề, không có trường hợp loại trừ theo khoản 2 Điều 644 BLDS 2015."
            add_step_detail(3, detail)
        testamentary = [row for row in outcome["allocations"] if exact[row["heir_name"]] and any(
            node.name == row["heir_name"] and (node.will_share_fraction or node.will_amount_vnd)
            for node in state.heirs
        )]
        if len(testamentary) == 1:
            testamentary_name = testamentary[0]["heir_name"]
            protected = [exact[name] for name in forced if name != testamentary_name]
            full_will = any(node.name == testamentary_name and node.will_share_fraction == "1"
                            for node in state.heirs)
            amounts = _format_money(exact[testamentary_name])
            if full_will and protected and exact_net - sum(protected) == exact[testamentary_name]:
                amounts = _format_money(exact_net) + "".join(f" − {_format_money(value)}" for value in protected) + f" = {amounts}"
            add_step_detail(4, f"Kết quả cuối của {testamentary_name} sau khi áp dụng kỷ phần bắt buộc là {amounts} đồng.")
            edit_step(4, lambda old: old.replace("Tổng phần di chúc có hiệu lực", "Giá trị thuộc phạm vi định đoạt của di chúc"))
        for branch in represented:
            skipped = [child.name for child in branch.children if child.name in exact and not exact[child.name]
                       and child.name not in forced]
            if skipped and "Điều 644 BLDS 2015" in sources:
                add_step_detail(4, f"{' và '.join(skipped)} không thuộc diện hưởng phần bắt buộc theo Điều 644 BLDS 2015. "
                                "Bảng áp dụng đúng số tiền đã phân bổ trong giả thiết có di chúc.")
    else:
        edit_step(4, lambda old: old.replace("Không có di chúc hợp pháp", "Không có di chúc")
                  .replace("(Điều 650)", "theo điểm a khoản 1 Điều 650 BLDS 2015"))
        title = "Bước 4. Phân chia theo di chúc"
        statutory = "Bước 4. Phân chia theo pháp luật"
        answer = answer.replace(title, statutory, 1)
        anchor["arithmetic_steps"][3] = anchor["arithmetic_steps"][3].replace(title, statutory, 1)
        if represented:
            add_step_detail(4, "Kết quả thế vị theo Điều 652 BLDS 2015 áp dụng cho những người trong nhánh "
                            "nếu đều đủ điều kiện tại thời điểm mở thừa kế theo Điều 613 BLDS 2015.")
    if excluded:
        rows = "\n".join(f"| {name} | 0 | 0 |" for name in excluded)
        table_end = answer.find("\n\n", answer.find("| Người hưởng"))
        if allocations is not None and table_end != -1:
            if "Phân bổ làm tròn" in answer[answer.find("| Người hưởng"):table_end]:
                rows = "\n".join(f"| {name} | 0 | 0 | 0 |" for name in excluded)
            answer = answer[:table_end] + "\n" + rows + answer[table_end:]
        reason = " ".join(
            f"{name} là người phối ngẫu của {relative}. Theo dữ kiện đề, {name} không thuộc hàng đang hưởng "
            f"di sản của {state.deceased_name} theo Điều 651 BLDS 2015 và không có quyền thế vị theo Điều 652 BLDS 2015."
            for name, relative in excluded.items()
        )
        answer = f"{answer}\n\n{reason}"
    sources.append("Điều 611 BLDS 2015")
    if state.tai_san_chung_vnd:
        sources.extend(
            ("Điều 33 Luật Hôn nhân và gia đình 2014", "Điều 66 Luật Hôn nhân và gia đình 2014")
        )
    if state.tai_san_rieng_vnd:
        sources.append("Điều 43 Luật Hôn nhân và gia đình 2014")
    source_ids = []
    for cite in dict.fromkeys(sources):
        if match := re.search(r"Điều (\d+) (BLDS 2015|Luật Hôn nhân và gia đình 2014)", cite):
            code = "BLDS2015" if match[2] == "BLDS 2015" else "HNGD2014"
            source_ids.append(f"{code}:{match[1]}")
    return (
        {
            "label": alt.label, "kind": alt.kind,
            "allocations_vnd": allocations,
            "allocations_exact_vnd": {key: str(value) for key, value in exact.items()},
            "property_totals_vnd": {},
            "net_estate_vnd": total, "net_estate_exact_vnd": str(exact_net),
            "required_sources": source_ids,
            "arithmetic_steps": anchor["arithmetic_steps"],
            "representation": anchor.get("representation_basis"),
            "assumptions": data.get("estate_assumptions", []),
        },
        answer,
    )


def _total_section(
    total_request: tuple[str, str], pairs: list[tuple[dict, str]], state: InheritanceCaseState, outside: dict,
) -> str:
    label, name = total_request
    if name != state.spouse_name or state.stated_net_estate_vnd is not None or not state.tai_san_chung_vnd:
        raise bridge.IncompleteLegalFacts(f"phần tài sản thuộc sẵn của {name} nằm ngoài di sản")
    own = Fraction(state.tai_san_chung_vnd - state.no_chung_vo_chong_vnd, 2)
    if own < 0:
        raise bridge.IncompleteLegalFacts(f"phần tài sản và nghĩa vụ chung thuộc về {name}")
    property_note = (
        f"Theo phần sở hữu đề đã xác định, "
        f"phần sở hữu của {name} trong khối tài sản chung là {_format_money(own)} đồng."
    )
    if own_separate := outside["personal_assets_vnd"]:
        own += own_separate
        property_note += (
            f" Tài sản riêng của {name} theo dữ kiện đề là {_format_money(own_separate)} đồng."
        )
        for case, _ in pairs:
            if "HNGD2014:43" not in case["required_sources"]:
                case["required_sources"].append("HNGD2014:43")
    if personal_debt := outside["personal_debts_vnd"]:
        property_note += (
            f" Khoản nợ riêng {_format_money(personal_debt)} đồng của {name} nằm ngoài di sản. "
            "Bảng tính tổng tài sản, chưa trừ khoản nợ riêng này."
        )
    lines = [
        f"### {label}) Tổng tài sản của {name} tính theo các khoản đề nêu",
        property_note,
        "| Trường hợp | Phần sở hữu sẵn (đồng) | Phần thừa kế (đồng) | Tổng (đồng) |",
        "| --- | ---: | ---: | ---: |",
    ]
    for case, _ in pairs:
        inherited = Fraction(case["allocations_exact_vnd"].get(name, "0"))
        amount = own + inherited
        if not check_fraction_identity(amount, [(Fraction(1), own), (Fraction(1), inherited)]):
            raise bridge.IncompleteLegalFacts(f"giá trị tài sản của {name} sau khi chia")
        if amount.denominator == 1:
            case["property_totals_vnd"][name] = int(amount)
        case["property_totals_exact_vnd"] = {name: str(amount)}
        lines.append(f"| {case['label']}) | {_format_money(own)} | {_format_money(inherited)} | {_format_money(amount)} |")
    return "\n\n".join(lines[:2]) + "\n\n" + "\n".join(lines[2:])


def _legal_scope_notes(
    owner: str, opening: Opening | None, presentation: dict, state: InheritanceCaseState, outside: dict,
) -> tuple[list[str], list[str]]:
    notes: list[str] = []
    sources: list[str] = []
    if opening:
        detail = " Đề chưa nêu ngày cụ thể." if opening.start != opening.end else ""
        sources.append("BLDS2015:611")
        notes.append(f"{owner} chết vào {_date_text(opening.label)}. Đây là thời điểm mở thừa kế "
                     f"theo khoản 1 Điều 611 BLDS 2015.{detail}")
    marriage_year = presentation.get("marriage_year")
    has_property = state.tai_san_chung_vnd or state.tai_san_rieng_vnd or outside["personal_assets_vnd"]
    if state.spouse_name and has_property and (marriage_year is None or marriage_year < 2015):
        declared = (f"Đề cho biết {owner} và {state.spouse_name} kết hôn năm {marriage_year}."
                    if marriage_year is not None
                    else "Chưa xác định được năm kết hôn để kiểm tra quy định chuyển tiếp.")
        note = (
            f"{declared} Bài giải dùng dữ kiện đề đã cho về tài sản và phần sở hữu để xác định di sản "
            "theo Điều 612 BLDS 2015. Phạm vi này không xác lập lại chế độ tài sản hay kết luận "
            "về quy định chuyển tiếp của quan hệ hôn nhân."
        )
        comparisons = []
        sources.append("BLDS2015:612")
        if state.tai_san_chung_vnd:
            sources.extend(("HNGD2014:33", "HNGD2014:66"))
            comparisons.extend(("Điều 33 Luật Hôn nhân và gia đình 2014",
                                "khoản 2 Điều 66 Luật Hôn nhân và gia đình 2014"))
        if state.tai_san_rieng_vnd or outside["personal_assets_vnd"]:
            sources.append("HNGD2014:43")
            comparisons.append("Điều 43 Luật Hôn nhân và gia đình 2014")
        if comparisons:
            note += " Bài giải tham khảo " + ", ".join(comparisons) + " để đối chiếu."
        notes.append(note)
    notes.append(
        "Theo Điều 689 BLDS 2015, Bộ luật bắt đầu có hiệu lực từ 01/01/2017. "
        "Ý có di chúc dùng giả thiết di chúc hợp pháp do đề cho. Khi di chúc được lập trước mốc này, "
        "cần kiểm tra ngày lập, nội dung, hình thức và tình trạng thực hiện theo Điều 688 BLDS 2015 "
        "để xác định quy định chuyển tiếp. Phép tính dưới đây áp dụng theo giả thiết của đề, "
        "không xác minh độc lập tính hợp pháp hoặc lịch sử áp dụng của di chúc."
    )
    sources.extend(("BLDS2015:689", "BLDS2015:688"))
    return notes, sources


def solve_estate_exam(query: str) -> dict | None:
    """Verify two explicitly separated will variants for a single estate.

    Input must be the original question segment, with its lettered or numbered
    subquestions. Higher layers own mixed-topic decomposition and dated
    corpus validation. Incomplete financial, timeline, relationship, or will
    assertions are returned as clarification.
    """
    raw = unicodedata.normalize("NFC", query or "")
    if not re.search(r"\b(?:thừa kế|di sản)\b", raw, re.I):
        return None
    parsed = _alternatives(raw)
    if not parsed:
        return None
    common, deceased, alternatives, total_request = parsed
    owners = set(re.findall(
        rf"(?P<owner>{_NAME})\s+(?i:{_WILL_VERB}\s+(?:một\s+)?di chúc\s+hợp (?:pháp|lệ))\b",
        common,
    ))
    if deceased is None:
        deceased = next(iter(owners), None) if len(owners) == 1 else None
    try:
        if not deceased:
            raise bridge.IncompleteLegalFacts("một người để lại di sản chung cho hai giả thiết")
        if {name.casefold() for name in owners} != {deceased.casefold()}:
            raise bridge.IncompleteLegalFacts(f"di chúc hợp pháp riêng của {deceased} ở phần dữ kiện")
        text, spouse, partners, opening, timeline, outside, presentation = _rewrite_common(common, deceased)
        if opening and opening.start < date(2017, 1, 1):
            raise bridge.IncompleteLegalFacts("căn cứ luật theo ngày mở thừa kế trước 01/01/2017")
        if not opening and re.search(r"\b(?:năm|tháng|ngày)\s+\d", common, re.I):
            raise bridge.IncompleteLegalFacts(f"ngày hoặc tháng năm mở thừa kế của {deceased}")
        if total_request and _UNSUPPORTED_SPOUSE_TOTAL.search(text):
            raise bridge.IncompleteLegalFacts("đầy đủ các khoản ngoài di sản thuộc về người phối ngẫu")
        cases = []
        states = []
        for alternative in alternatives:
            variant_query = _scenario_query(text, deceased, alternative)
            data = bridge.run_inheritance_verification(query=variant_query)
            state = InheritanceCaseState.model_validate(data["case_state"])
            if state.deceased_name.casefold() != deceased.casefold() or spouse and state.spouse_name != spouse:
                raise bridge.IncompleteLegalFacts(f"người để lại di sản {deceased} và người phối ngẫu theo đề")
            if (alternative.kind == "will") != state.has_valid_will:
                raise bridge.IncompleteLegalFacts(f"hiệu lực di chúc trong giả thiết {alternative.label})")
            if later := data.get("pending_second_estates"):
                raise bridge.IncompleteLegalFacts(
                    f"đề chỉ hỏi phần tại lần mở thừa kế của {deceased} hay còn yêu cầu chia tiếp di sản của "
                    f"{', '.join(later)} theo người hưởng ở lần mở thừa kế đó"
                )
            states.append(state)
            cases.append(_case_output(alternative, data, partners, presentation))
        if states[0].compute_net_estate_fraction() != states[1].compute_net_estate_fraction():
            raise bridge.IncompleteLegalFacts("giá trị di sản ròng chung của hai giả thiết")
        first = states[0]
        if any(getattr(first, field) != getattr(states[1], field) for field in (
            "spouse_name", "tai_san_chung_vnd", "tai_san_rieng_vnd", "no_chung_vo_chong_vnd",
            "no_rieng_vnd", "chi_phi_mai_tang_vnd", "stated_net_estate_vnd",
        )):
            raise bridge.IncompleteLegalFacts("những khoản tài sản và nghĩa vụ giữ nguyên giữa hai giả thiết")
        facts = {
            "deceased": deceased, "spouse": first.spouse_name, "opening": opening.label if opening else None,
            "timeline": timeline,
            "outside_estate_vnd": outside,
            "components_vnd": {
                "joint": first.tai_san_chung_vnd, "separate": first.tai_san_rieng_vnd,
                "joint_debt": first.no_chung_vo_chong_vnd, "separate_debt": first.no_rieng_vnd,
                "funeral": first.chi_phi_mai_tang_vnd,
            },
            "heirs": [node.model_dump(mode="json", exclude={"will_share_fraction", "will_amount_vnd"}) for node in first.heirs],
        }
        sections = [
            f"### {case['label']}) {'Có di chúc hợp pháp' if case['kind'] == 'will' else 'Không có di chúc'}\n\n{body}"
            for case, body in cases
        ]
        if total_request:
            sections.append(_total_section(total_request, cases, first, outside))
        notes, note_sources = _legal_scope_notes(deceased, opening, presentation, first, outside)
        sources = list(dict.fromkeys([source for case, _ in cases for source in case["required_sources"]] + note_sources))
        return {
            "status": "solved", "answer": "\n\n".join(notes + sections), "required_sources": sources,
            "preamble_sources": note_sources,
            "numeric": {
                "net_estate_vnd": cases[0][0]["net_estate_vnd"],
                "net_estate_exact_vnd": cases[0][0]["net_estate_exact_vnd"],
                "scenarios": [case for case, _ in cases],
            },
            "facts": facts,
        }
    except bridge.IncompleteLegalFacts as issue:
        return _clarify(issue, deceased)
