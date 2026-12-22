
"""Solve two dated, intestate openings with a surviving spouse's unreceived share."""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
import re
import unicodedata

from . import symbolic_bridge as bridge
from .exam_estate import Opening, _opening
from .source_provenance import applicability
from ..contracts.solver_models import HeirNode, HeirRelation, InheritanceCaseState
from ..data.text_norm import normalize_for_search
from ..symbolic.ast_sandbox import check_fraction_identity
from ..symbolic.inheritance_v2 import estate_money_text, solve_inheritance


_CAPITAL = "[A-ZÀÁẢÃẠĂẰẮẲẴẶÂẦẤẨẪẬÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢÙÚỦŨỤƯỪỨỬỮỰỲÝỶỸỴĐ]"
_NAME = rf"(?-i:{_CAPITAL}[^\W\d_]*(?:[ -]{_CAPITAL}[^\W\d_]*){{0,2}})"
_TITLE = r"(?:anh|chị|ông|bà)"
_PERSON = rf"(?:{_TITLE}\s+)?{_NAME}"
_DATE = r"(?:tháng\s+\d{1,2}/\d{4}|(?:ngày\s+)?\d{1,2}/\d{1,2}/\d{4}|năm\s+\d{4})"
_DEATH = r"(?:mất|qua đời|tử vong|chết)"
_MONEY = r"(?P<value>\d{1,14}(?:[.,]\d{1,9}){0,4})\s*(?P<unit>tỷ|tỉ|triệu|nghìn|ngàn|đồng)(?:\s+đồng)?"
_NO_WILL = r"không\s+(?:(?:lập|để lại|có)\s+)?di chúc"
_LOCATION = rf"(?:tại (?:nhà|(?:bệnh viện )?{_NAME})\s+và\s+)?"
_DEATH_RECORDS = (
    re.compile(rf"(?P<when>{_DATE})\s*,?\s*(?:(?P<title>{_TITLE})\s+)?(?P<name>{_NAME})\s+{_DEATH}\b(?P<tail>.*)", re.I),
    re.compile(rf"(?:(?P<title>{_TITLE})\s+)?(?P<name>{_NAME})\s+{_DEATH}\s+(?:vào\s+)?(?P<when>{_DATE})\b(?P<tail>.*)", re.I),
)
_PARENT = re.compile(
    rf"(?:cha mẹ|bố mẹ)(?:\s+của)?\s+(?P<owner>{_PERSON})\s+(?:đều\s+)?(?:đã\s+)?{_DEATH}\s+trước\s+(?P<prior>{_PERSON}|{_TITLE})",
    re.I,
)
_NO_EXCLUSION = re.compile(
    r"không (?:có )?(?:ai|người thừa kế nào) (?:từ chối(?: nhận di sản)?),?\s*"
    r"(?:bị (?:truất|tước)(?: quyền hưởng(?: di sản)?)?\s+(?:hoặc|hay)\s+)?"
    r"không có quyền hưởng(?: di sản)?",
    re.I,
)
_CLOSED_ASSETS = re.compile(
    r"(?:ngoài các khoản (?:được )?nêu(?: trên)?\s*,?\s*)?"
    r"(?:đề giả định\s+)?(?:hai người|cả hai(?: người)?)\s+(?:đều\s+)?không có "
    r"(?:tài sản và nghĩa vụ khác|tài sản (?:nào )?khác và (?:không có )?(?:nợ|nghĩa vụ)(?: nào)? khác)",
    re.I,
)
_STABLE_VALUATION = re.compile(
    r"(?:căn hộ|căn nhà|ngôi nhà|tài sản chung|khối tài sản chung)\s+(?:được định giá theo cùng mức|giữ nguyên giá trị) "
    r"(?:ở|tại)\s+(?:cả )?hai (?:thời điểm|lần mở thừa kế)",
    re.I,
)
_SAME_HALF = r"(?:mỗi người (?:sở hữu|có) (?:một nửa|50\s*%|1\s*/\s*2))"
_HALF_ALONE = re.compile(rf"(?:phần quyền đã xác định[ ,:]+)?{_SAME_HALF}(?: tài sản chung)?", re.I)

_BASE_ARTICLES = (611, 612, 613, 650, 651)
_TRANSFER = 614


@dataclass(frozen=True)
class DeathRecord:
    name: str
    title: str | None
    opening: Opening
    tail: str


@dataclass
class EstateInputs:
    separate: int = 0
    funeral: int = 0
    debt: int = 0
    supplied: set[str] = field(default_factory=set)

    def put(self, key: str, match: re.Match) -> bool:
        # Two mentions might be duplicate descriptions of a single asset or obligation.
        if key in self.supplied:
            return False
        value = bridge._money_vnd(match["value"], match["unit"])
        self.supplied.add(key)
        setattr(self, key, value)
        return True

    @property
    def costs(self) -> int:
        return self.funeral + self.debt


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()


def _sentences(text: str) -> list[str]:
    # A decimal point or thousands separator stays inside the amount.
    return [s.strip(" .;!?") for s in re.split(r"(?<=[.!?;])\s+|\r?\n+", text) if s.strip(" .;!?")]


def _record(sentence: str) -> DeathRecord | None:
    for rule in _DEATH_RECORDS:
        if match := rule.fullmatch(sentence):
            return DeathRecord(match["name"], match["title"], _opening(match["when"]), match["tail"].strip(" ,"))
    return None


def _person(name: str, *, titled=True) -> str:
    return (rf"(?:{_TITLE}\s+)?" if titled else "") + re.escape(name)


def _bare(name: str) -> str:
    return re.sub(rf"(?i)^{_TITLE}\s+", "", name).casefold()


def _names(text: str) -> tuple[str, ...] | None:
    values = tuple(re.split(r"\s*,\s*(?:và\s+)?|\s+và\s+", text))
    if values and all(re.fullmatch(_NAME, name) for name in values):
        if len({name.casefold() for name in values}) == len(values):
            return values
    return None


def _count(label: str) -> int | None:
    words = {"một": 1, "hai": 2, "ba": 3, "bốn": 4, "năm": 5, "sáu": 6,
             "bảy": 7, "tám": 8, "chín": 9, "mười": 10}
    return int(label) if label.isdecimal() else words.get(label.casefold())


def _parents_before(sentence: str, record: DeathRecord, role: str) -> bool:
    match = _PARENT.fullmatch(sentence)
    pronouns = {"anh", "ông"} if role == "chồng" else {"chị", "bà"}
    if record.title:
        pronouns = {record.title.casefold()}
    return bool(match and _bare(match["owner"]) == record.name.casefold()
                and (_bare(match["prior"]) == record.name.casefold()
                     or match["prior"].casefold() in pronouns))


def _roster(sentence: str, first: DeathRecord, second: DeathRecord) -> tuple[tuple[str, ...], str] | None:
    match = re.fullmatch(
        rf"{_person(first.name)}\s+còn\s+(?P<role>vợ|chồng)\s+(?:là\s+)?{_person(second.name)}\s+và\s+"
        r"(?P<count>[\wđ]+)\s+(?:người\s+)?con(?:\s+chung)?\s+(?:là\s+)?(?P<list>.+)",
        sentence, re.I,
    )
    if not match:
        return None
    children = _names(match["list"])
    if children and 1 <= len(children) <= 12 and _count(match["count"]) == len(children):
        return children, match["role"].casefold()
    return None


def _same_roster(sentence: str, second: DeathRecord, children: tuple[str, ...]) -> bool:
    match = re.fullmatch(
        rf"{_person(second.name)}\s+không (?:tái hôn|kết hôn lại)\s*,?\s*"
        r"(?:ngoài\s+(?P<outside>.+?)\s+không có (?:người\s+)?con nào khác"
        r"|chỉ có\s+(?:(?P<count>[\wđ]+)\s+)?(?:người\s+)?con\s+(?:là\s+)?(?P<only>.+))",
        sentence, re.I,
    )
    roster = _names(match["outside"] or match["only"]) if match else None
    return bool(roster and (not match["count"] or _count(match["count"]) == len(roster))
                and {n.casefold() for n in roster} == {n.casefold() for n in children})


def _joint(sentence: str, first: DeathRecord, second: DeathRecord) -> re.Match | None:
    first_name = rf"(?:{_person(first.name)}|{re.escape(first.title or first.name)})"
    second_name = _person(second.name)
    pair = rf"(?:{first_name}\s+và\s+{second_name}|{second_name}\s+và\s+{first_name}|hai vợ chồng)"
    return re.fullmatch(
        rf"(?:trước khi mất\s*,\s*)?{pair}\s+(?:(?:cùng\s+)?(?:đứng tên|sở hữu|có))\s+"
        rf"[^,]{{1,95}}?\s+(?:trị giá|có giá trị)\s+{_MONEY}"
        rf"(?:\s*,\s*(?P<half>{_SAME_HALF}))?",
        sentence, re.I,
    )


def _asset(sentence: str, owner: str, inputs: EstateInputs) -> bool:
    patterns = {
        "separate": (
            rf"{_person(owner)}\s+(?:còn\s+)?có\s+{_MONEY}\s+được\s+[^,]{{1,70}}?\s+tặng(?: cho)? riêng",
            rf"{_person(owner)}\s+(?:còn\s+)?có\s+tài sản riêng(?:\s+trị giá|\s+là)?\s+{_MONEY}",
            rf"tài sản riêng\s+của\s+{_person(owner)}(?:\s+trị giá|\s+là)?\s+{_MONEY}",
        ),
        "funeral": (
            rf"chi phí mai táng(?: hợp lý)?\s+của\s+{_person(owner)}\s+là\s+{_MONEY}"
            rf"(?:\s*,\s*đã thanh toán từ (?:phần\s+)?tiền riêng của\s+{_person(owner)})?",
        ),
        "debt": (
            rf"{_person(owner)}\s+(?:còn|có)\s+(?:khoản\s+)?nợ riêng\s+{_MONEY}",
            rf"nợ riêng\s+của\s+{_person(owner)}\s+là\s+{_MONEY}",
        ),
    }
    for key, rules in patterns.items():
        for rule in rules:
            if match := re.fullmatch(rule, sentence, re.I):
                return inputs.put(key, match)
    return False


def _pending_claim(text: str, first: DeathRecord) -> bool:
    return bool(re.fullmatch(
        rf"(?:trước đó\s+)?chưa (?:nhận|được nhận) (?:tiền từ việc chia|phần(?: được hưởng)? từ)\s+"
        rf"di sản của\s+{_person(first.name)}",
        text, re.I,
    ))


def _will_tail(tail: str, *, pending: bool, first: DeathRecord) -> tuple[bool, bool]:
    match = re.fullmatch(
        rf"{_LOCATION}{_NO_WILL}(?:\s*,?\s+và\s+(?P<rest>.+))?",
        tail, re.I,
    )
    if not match:
        return False, False
    rest = match["rest"]
    if not rest:
        return True, False
    allowed = pending and _pending_claim(rest, first)
    return allowed, allowed


def _first_segment(first_sentences: list[str], first: DeathRecord, second: DeathRecord):
    inputs = EstateInputs()
    family = None
    shared = None
    equal = False
    parents = []
    for sentence in first_sentences:
        if _PARENT.fullmatch(sentence):
            parents.append(sentence)
        elif match := _joint(sentence, first, second):
            if shared is not None:
                return None
            shared = bridge._money_vnd(match["value"], match["unit"])
            equal |= bool(match["half"])
        elif not equal and _HALF_ALONE.fullmatch(sentence):
            equal = True
        elif roster := _roster(sentence, first, second):
            children, _ = roster
            if family is not None or {n.casefold() for n in children} & {first.name.casefold(), second.name.casefold()}:
                return None
            family = roster
        elif not _asset(sentence, first.name, inputs):
            return None
    if not (len(parents) == 1 and family and shared is not None and equal):
        return None
    children, surviving_role = family
    role = "vợ" if surviving_role == "chồng" else "chồng"
    if not _parents_before(parents[0], first, role):
        return None
    return inputs, children, surviving_role, shared


def _second_segment(second_sentences: list[str], first: DeathRecord, second: DeathRecord,
                    children: tuple[str, ...], role: str, pending: bool) -> EstateInputs | None:
    inputs = EstateInputs()
    parents = roster = valuation = False
    for sentence in second_sentences:
        if _parents_before(sentence, second, role) and not parents:
            parents = True
        elif _same_roster(sentence, second, children) and not roster:
            roster = True
        elif _STABLE_VALUATION.fullmatch(sentence) and not valuation:
            valuation = True
        elif not pending and sentence.casefold().startswith(second.name.casefold() + " ") and _pending_claim(
            sentence[len(second.name):].strip(), first,
        ):
            pending = True
        elif not _asset(sentence, second.name, inputs):
            return None
    return inputs if parents and roster and valuation and pending else None


def _solve_equal(amount: Fraction, children: tuple[str, ...], *, deceased: str,
                 spouse: str | None = None) -> dict[str, Fraction]:
    heirs = [HeirNode(id=f"child-{i}", name=child, relation=HeirRelation.CHILD)
             for i, child in enumerate(children, 1)]
    if spouse is not None:
        heirs.append(HeirNode(id="spouse", name=spouse, relation=HeirRelation.SPOUSE))
    # Only the exact dimensionless shares are read. Scaling keeps a fractional-VND
    # net estate in the canonical solver without any intermediate rounding.
    result = solve_inheritance(InheritanceCaseState(
        deceased_name=deceased, spouse_name=spouse,
        stated_net_estate_vnd=amount.numerator, heirs=heirs,
    ))
    allocations = {a.heir_name: Fraction(a.exact_fraction) * amount for a in result.allocations}
    if (not result.conservation_verified or result.state_escheat_622_vnd
            or not check_fraction_identity(amount, [(Fraction(1), a) for a in allocations.values()])):
        raise ArithmeticError("The estate was not conserved")
    return allocations


def _verify(legal, opening: Opening, articles: tuple[int, ...]) -> list[str] | None:
    if legal is None:
        return None
    ids = []
    for article in dict.fromkeys(articles):
        key = f"BLDS2015_D{article}"
        doc = legal.get_article(key, opening.start)
        first = legal.lookup(key, opening.start)
        last = legal.lookup(key, opening.end) if opening.start != opening.end else first
        if (doc is None or doc.doc_id != key or doc.law_code != "BLDS2015" or not doc.content.strip()
                or applicability(doc, opening.start) != "active_in_snapshot" or not first or not last
                or not first.get("edition_id") or first["edition_id"] != last.get("edition_id")
                or (first.get("valid_until_exclusive") and opening.end.isoformat() >= first["valid_until_exclusive"])):
            return None
        ids.append(key)
    return ids


def _task_type(question: str, first: str, second: str) -> str | None:
    normalized = normalize_for_search(question)
    if not re.search(r"\b(?:tinh|xac dinh|chia|lap|cho biet|phan tich|tong hop|doi chieu)\b", normalized):
        return None
    if re.search(r"\b(?:ca hai lan|hai lan (?:mo|chia)|hai lan thua ke)\b", normalized):
        return "summary" if re.search(r"\b(?:tong tai san|tong so|phan huong|tong nhan|doi chieu)\b", normalized) else None
    lead = re.split(r"[.!?;]", question, maxsplit=1)[0]
    norm = normalize_for_search(lead)
    if not re.search(r"\b(?:di san|phan huong|thua ke)\b", norm):
        return None
    # Keep accents and name capitalization so common words such as "từng"
    # cannot be mistaken for a person. A death predicate also identifies a
    # lowercase name without treating other lowercase mentions as names.
    lead = unicodedata.normalize("NFC", lead)
    named = []
    for tag, name in (("first", first), ("second", second)):
        person = rf"(?<!\w){re.escape(name)}(?!\w)"
        if re.search(person, lead) or re.search(rf"{person}\s+(?:đã\s+)?{_DEATH}\s*$", lead, re.I):
            named.append(tag)
    if len(named) == 1:
        return named[0]
    for tag, number in (("first", r"(?:1|nhat|mot)"), ("second", r"(?:2|hai)")):
        if re.search(rf"\blan (?:mo thua ke )?(?:thu )?{number}\b", norm):
            return tag
    return None


def _clarify(reason: str, record: DeathRecord | None = None) -> dict:
    return {"status": "clarification", "answer": f"Cần làm rõ {reason} để chốt phần này.",
            "as_of": record.opening.start if record else None,
            "source_ids": [], "facts": None}


def _labels(exam, first: DeathRecord, second: DeathRecord) -> dict[str, str] | None:
    kinds = [_task_type(part.question, first.name, second.name) for part in exam.parts]
    if kinds not in (["first", "second"], ["first", "second", "summary"]):
        return None
    return {kind: part.label for kind, part in zip(kinds, exam.parts, strict=True)}


def _text(amount: Fraction | int) -> str:
    return estate_money_text(Fraction(amount))


def _source_dates(sources: list[str], opening: Opening) -> dict[str, list[str]]:
    return {key: [opening.start.isoformat()] for key in sources}


def _opening_answer(record, sources, inputs, net, allocations, half, carried=Fraction(), *,
                    from_record=None):
    opening = record.opening
    gross_estate = half + inputs.separate + carried
    paid_funeral = min(gross_estate, inputs.funeral)
    paid_debt = min(gross_estate - paid_funeral, inputs.debt)
    unpaid_funeral, unpaid_debt = inputs.funeral - paid_funeral, inputs.debt - paid_debt
    breakdown = f"{_text(gross_estate)} − {_text(paid_funeral)} − {_text(paid_debt)} = {_text(net)} đồng."
    if unpaid_funeral or unpaid_debt:
        breakdown += (
            " Sau thanh toán trong phạm vi di sản, chi phí mai táng còn "
            f"{_text(unpaid_funeral)} đồng và nợ riêng còn {_text(unpaid_debt)} đồng."
        )
    dates = _source_dates(sources, opening)
    def row(name, value):
        return f"| {name} | {_text(value)} |"

    if from_record is None:
        gross = (
            f"Phần quyền trong tài sản chung của {record.name} là {_text(half)} đồng theo dữ kiện. "
            f"Tài sản riêng {_text(inputs.separate)} đồng được cộng vào, rồi trừ mai táng và nợ riêng "
            f"theo các khoản đề nêu. {breakdown}"
        )
        transfer = "Quyền của những người hưởng phát sinh ngay từ lần mở này (Điều 614 BLDS 2015)."
    else:
        gross = (
            f"Di sản gồm {_text(half)} đồng thuộc phần quyền sẵn có của {record.name}, "
            f"tài sản riêng {_text(inputs.separate)} đồng và quyền hưởng {_text(carried)} đồng "
            f"từ di sản của {from_record.name} (Điều 612 BLDS 2015). "
            f"{breakdown}"
        )
        transfer = (
            f"{record.name} sống tại thời điểm mở thừa kế của {from_record.name} "
            f"({from_record.opening.label}). Quyền hưởng phát sinh từ thời điểm đó dù chưa phân chia "
            "(Điều 611, Điều 613 và Điều 614 BLDS 2015). Chỉ chuyển suất của người phối ngẫu vào lần hai. "
            "Các suất trực tiếp của những người con và nghĩa vụ đã trừ ở lần một không đưa vào di sản lần hai."
        )
        first_day = from_record.opening.start.isoformat()
        dates["BLDS2015_D614"] = [first_day]
        for article in (611, 613):
            dates[f"BLDS2015_D{article}"].insert(0, first_day)

    table = "\n".join(["| Người hưởng | Phần hưởng chính xác (đồng) |", "| --- | ---: |"]
                      + [row(name, value) for name, value in allocations.items()])
    debt_note = " Việc thanh toán nghĩa vụ tuân theo Điều 615 và 658 BLDS 2015." if inputs.costs else ""
    answer = (
        f"Lần mở thừa kế của {record.name} vào {opening.label}, theo Điều 611 BLDS 2015.\n\n"
        f"**Bước 1. Di sản ròng.** {gross}{debt_note} {transfer}\n\n"
        "**Bước 2. Suất theo pháp luật.** Hàng thứ nhất gồm "
        f"{', '.join(allocations)}. Mỗi suất bằng {_text(net)} ÷ {len(allocations)} = "
        f"{_text(net / len(allocations))} đồng (Điều 651 BLDS 2015). "
        "Người hưởng còn sống tại thời điểm mở thừa kế theo Điều 613 BLDS 2015.\n\n"
        "**Bước 3. Phần bắt buộc.** Không phát sinh việc trích bù vì di sản chia theo pháp luật.\n\n"
        "**Bước 4. Phân chia.** Căn cứ điểm a khoản 1 Điều 650 BLDS 2015, "
        "không có di chúc nên toàn bộ di sản ròng chia theo pháp luật.\n\n"
        f"**Bước 5. Tổng kết lần chia.** Tổng phần hưởng đúng bằng {_text(net)} đồng.\n\n{table}"
    )
    facts = {
        "opening": opening.start.isoformat(), "opening_until": opening.end.isoformat(),
        "deceased": record.name,
        "joint_portion_exact_vnd": str(half), "separate_assets_vnd": inputs.separate,
        "funeral_expenses_vnd": inputs.funeral, "separate_debt_vnd": inputs.debt,
        "settlement_paid_vnd": {"funeral": str(paid_funeral), "separate_debt": str(paid_debt)},
        "settlement_outstanding_vnd": {"funeral": str(unpaid_funeral), "separate_debt": str(unpaid_debt)},
        "net_estate_exact_vnd": str(net),
        "allocations_exact_vnd": {name: str(share) for name, share in allocations.items()},
        "conservation_verified": True,
    }
    if from_record is not None:
        facts.update(carried_entitlement_exact_vnd=str(carried),
                     entitlement_opening=from_record.opening.start.isoformat())
    return {"status": "answer", "answer": answer, "as_of": opening.start,
            "source_ids": list(dates), "source_dates": dates,
            "as_of_until": opening.end, "facts": facts}


def solve_successive_estates(exam, legal) -> dict[str, dict] | None:
    """Return checked answers for a common two-opening fact pattern, or structured clarification.

    Supported scope is two dated deaths of spouses, explicit equal ownership of
    one shared asset, unchanged value across both openings, the same closed
    child roster, and an unreceived entitlement from the first estate. Unknown
    additional facts are not extrapolated. Independent first-opening results
    can survive an unresolved second opening.
    """
    if (exam is None or not 2 <= len(exam.parts) <= 3
            or any(p.mode != "CIVIL_INHERIT" for p in exam.parts)
            or len({p.context for p in exam.parts}) != 1):
        return None
    context = unicodedata.normalize("NFC", exam.parts[0].context)
    sentences = [_clean(sentence) for sentence in _sentences(context)]
    try:
        deaths = [(i, d) for i, sentence in enumerate(sentences) if (d := _record(sentence))]
    except ValueError:
        return None
    if len(deaths) != 2:
        return None
    (first_pos, first), (second_pos, second) = deaths
    if first.name.casefold() == second.name.casefold() or (labels := _labels(exam, first, second)) is None:
        return None

    def blocked(reason: str) -> dict:
        return {label: _clarify(reason, first if kind == "first" else second)
                for kind, label in labels.items()}

    if first.opening.end >= second.opening.start:
        return blocked("thứ tự tử vong và thời điểm mở riêng của hai di sản")
    if first.opening.start.year < 2017:
        return blocked("căn cứ pháp luật áp dụng cho lần mở thừa kế trước năm 2017")
    if not (any(_NO_EXCLUSION.fullmatch(s) for s in sentences) and any(_CLOSED_ASSETS.fullmatch(s) for s in sentences)):
        return blocked("phạm vi tài sản, nghĩa vụ và điều kiện được hưởng của từng người ở cả hai lần")
    first_segment = [s for s in sentences[:second_pos] if not _NO_EXCLUSION.fullmatch(s) and not _CLOSED_ASSETS.fullmatch(s)]
    first_segment.remove(sentences[first_pos])
    first_valid, _ = _will_tail(first.tail, pending=False, first=first)
    try:
        parsed = _first_segment(first_segment, first, second) if first_valid else None
    except bridge.IncompleteLegalFacts:
        parsed = None
    if not parsed:
        return blocked(f"phần sở hữu, các khoản tài sản và người thuộc hàng thừa kế của {first.name}")
    first_inputs, children, role, shared = parsed
    law1 = _verify(legal, first.opening, (*_BASE_ARTICLES, _TRANSFER, *((615, 658) if first_inputs.costs else ())))
    if law1 is None:
        return blocked(f"phiên bản căn cứ pháp luật có hiệu lực trong thời điểm {first.opening.label}")
    half = Fraction(shared, 2)
    net1 = max(Fraction(), half + first_inputs.separate - first_inputs.costs)
    shares1 = _solve_equal(net1, children, deceased=first.name, spouse=second.name)
    rows = {labels["first"]: _opening_answer(first, law1, first_inputs, net1, shares1, half)}
    second_valid, pending = _will_tail(second.tail, pending=True, first=first)
    second_segment = [
        s for s in sentences[second_pos + 1:] if not _NO_EXCLUSION.fullmatch(s) and not _CLOSED_ASSETS.fullmatch(s)
    ]
    try:
        second_inputs = _second_segment(second_segment, first, second, children, role, pending) if second_valid else None
    except bridge.IncompleteLegalFacts:
        second_inputs = None
    law2 = (
        _verify(legal, second.opening, (*_BASE_ARTICLES, *((615, 658) if second_inputs.costs else ())))
        if second_inputs else None
    )
    if law2 is None:
        reason = (
            f"gia đình, tài sản, nghĩa vụ và tình trạng phần hưởng chưa nhận của {second.name}"
            if second_inputs is None else f"phiên bản căn cứ pháp luật có hiệu lực trong thời điểm {second.opening.label}"
        )
        rows.update({label: _clarify(reason, second) for kind, label in labels.items() if kind != "first"})
        return rows
    carried = shares1[second.name]
    net2 = max(Fraction(), half + second_inputs.separate + carried - second_inputs.costs)
    shares2 = _solve_equal(net2, children, deceased=second.name)
    rows[labels["second"]] = _opening_answer(second, law2, second_inputs, net2, shares2, half, carried, from_record=first)
    if "summary" not in labels:
        return rows

    totals = {name: shares1[name] + shares2[name] for name in children}
    distributable = net1 - carried + net2
    if not check_fraction_identity(distributable, [(Fraction(1), v) for v in totals.values()]):
        raise ArithmeticError("The combined distributions were not conserved")
    table = [
        "| Người hưởng | Lần đầu (đồng) | Lần hai (đồng) | Tổng chính xác (đồng) |",
        "| --- | ---: | ---: | ---: |",
        *(f"| {name} | {_text(shares1[name])} | {_text(shares2[name])} | {_text(value)} |"
          for name, value in totals.items()),
    ]
    dates = _source_dates(law1, first.opening)
    for source, days in _source_dates(law2, second.opening).items():
        dates.setdefault(source, []).extend(days)
    rows[labels["summary"]] = {
        "status": "answer",
        "answer": (
            "\n".join(table) + "\n\n"
            f"Tổng cuối cùng là {_text(distributable)} đồng. "
            f"Đối chiếu {_text(net1)} − {_text(carried)} + {_text(net2)} = {_text(distributable)} đồng. "
            f"Suất của {second.name} chuyển giữa hai lần được tính một lần vào tổng nhận của các con."
        ),
        "as_of": second.opening.start,
        "as_of_until": second.opening.end,
        "source_ids": list(dates),
        "source_dates": dates,
        "facts": {
            "first_opening": first.opening.start.isoformat(), "second_opening": second.opening.start.isoformat(),
            "carried_entitlement_exact_vnd": str(carried), "total_distributed_exact_vnd": str(distributable),
            "totals_exact_vnd": {name: str(value) for name, value in totals.items()},
            "conservation_verified": True,
        },
    }
    return rows
