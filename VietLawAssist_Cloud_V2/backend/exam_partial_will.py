"""Solve a bounded partial will without inventing which gifts fund compulsory shares."""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import re

from ..data.text_norm import normalize_for_search
from ..symbolic.ast_sandbox import check_fraction_identity
from ..symbolic.inheritance_v2 import estate_money_text
from . import symbolic_bridge as bridge
from .exam_estate import Opening, _date_text, _opening
from .exam_succession import _DATE, _DEATH, _MONEY, _NAME, _PERSON, _clean, _person, _sentences, _verify


_EFFECT = r"(?:hay )?(?:xac dinh|phan tich) hieu luc (?:tung phan|cac khoan) di chuc va phan (?:tai san|di san) (?:phai|duoc) chia theo phap luat"
_SHARE = r"(?:hay )?(?:tinh|xac dinh) suat (?:thua ke )?theo phap luat,? phan bat buoc va (?:tong (?:tri gia|gia tri) tai san moi nguoi duoc nhan|phan huong cua tung nguoi)"
_SCOPE = r"phan biet hai dai luong neu phan chia theo phap luat chi la mot phan di san"
_AGREEMENT = r"(?:gia dinh|gia su) cac ben thong nhat phan bo phan bu theo ty le cac khoan (?:trong|theo) di chuc"
_SURVIVES = r"còn sống khi"
_DIED_BEFORE = r"(?:đã )?(?:mất|chết|qua đời) trước(?: khi)?"
_RELATIVE_STATUS = rf"(?:(?P<alive>{_SURVIVES})|{_DIED_BEFORE})"
_FIRST_DEATH = re.compile(rf"(?:(?P<title>ông|bà|anh|chị)\s+)?(?P<owner>{_NAME})\s+{_DEATH}\s+(?P<when>{_DATE})", re.I)
_FAMILY = re.compile(
    rf"(?P<role>vợ|chồng) (?P<owner>(?:ông|bà|anh|chị|{_NAME})) là "
    rf"(?:(?:ông|bà|anh|chị) )?(?P<spouse>{_NAME}),\s+(?P<children>con .+)", re.I,
)
_CHILD = re.compile(
    rf"con (?:trai|gái) (?P<name>{_NAME}) (?P<age>\d{{1,3}})\s+tuổi"
    r"(?:,?\s+(?P<ability>có|không có)\s+khả năng lao động)?", re.I,
)
_DISPOSITION = re.compile(rf"di chúc hợp pháp để lại cho (?P<beneficiary>{_PERSON}) (?:đúng )?{_MONEY}"
                          rf" từ phần tài sản riêng của (?P<owner>{_PERSON})", re.I)
_OTHER_LEGACY = re.compile(rf"di chúc dành thêm {_MONEY} cho (?P<legatee>{_PERSON})", re.I)
_PAID = re.compile(rf"chi phí mai táng(?: hợp lý)? là {_MONEY}", re.I)
_NO_DEBT = "Không có nợ riêng và mọi người đủ điều kiện nhận di sản"
_CONSENSUS = "Các bên thống nhất số liệu và không có tranh chấp về chi phí"
_EFFECT_ARTICLES = (611, 612, 613, 615, 643, 650, 658)
_ALL_ARTICLES = (*_EFFECT_ARTICLES, 21, 644, 651, 659)


@dataclass(frozen=True)
class Case:
    owner: str
    opening: Opening
    spouse_role: str
    spouse: str
    children: tuple[str, str]
    protected_children: dict[str, str]
    joint: Fraction
    personal: Fraction
    funeral: Fraction
    first_beneficiary: str
    legatee: str
    first_gift: Fraction
    other_gift: Fraction
    survives: bool

    @property
    def roster(self):
        return (self.spouse, *self.children)

    @property
    def gross(self):
        return self.joint / 2 + self.personal

    @property
    def net(self):
        return self.gross - self.funeral


@dataclass(frozen=True)
class Distribution:
    lives: bool
    unallocated: Fraction
    lapsed: Fraction
    whole_share: Fraction
    actual_share: Fraction
    minimum: Fraction
    supplements: dict[str, Fraction]
    actual: dict[str, Fraction] | None
    first_low: Fraction
    first_high: Fraction
    proportional: dict[str, Fraction]
    proportional_first_reduction: Fraction

    @property
    def intestate(self):
        return self.unallocated + self.lapsed

    @property
    def supplement_total(self):
        return sum(self.supplements.values(), Fraction())


def _vnd(match):
    return Fraction(bridge._money_vnd(match["value"], match["unit"]))


def _named_match(actual, expected):
    return bool(re.fullmatch(_person(expected), actual, re.I))


def _relative(pattern_person, pattern_owner, line):
    return re.fullmatch(
        rf"{pattern_person}\s+{_RELATIVE_STATUS}\s+{pattern_owner}\s+{_DEATH}"
        r"(?:\s+và nhận di sản)?(?:\s+và không có người được chỉ định thay)?", line, re.I,
    )


def _demands(parts):
    if len(parts) != 3 or any(part.mode != "CIVIL_INHERIT" for part in parts):
        return None
    if len({part.context for part in parts}) != 1:
        return None
    prompts = [[_clean(sentence) for sentence in _sentences(part.question)] for part in parts]
    def matches(items, patterns):
        return len(items) == len(patterns) and all(
            re.fullmatch(rule, normalize_for_search(text)) for text, rule in zip(items, patterns, strict=True)
        )

    if not matches(prompts[0], [_EFFECT]) or not any(
        matches(prompts[1], patterns) for patterns in ([_SHARE], [_SHARE, _SCOPE])
    ):
        return None
    if len(prompts[2]) not in (1, 2) or len(prompts[2]) == 2 and not matches(prompts[2][1:], [_AGREEMENT]):
        return None
    match = re.fullmatch(
        r"giả (?:sử|định) (?P<status>.+?),\s*(?:lập lại|lập) bảng (?:phân chia|phần hưởng) "
        r"(?:rồi|và) (?:đối chiếu|so sánh) (?:phần|mức) chênh lệch", prompts[2][0], re.I,
    )
    return (match["status"], len(prompts[2]) == 2) if match else None


def _people(line, owner, title):
    family = _FAMILY.fullmatch(line)
    if not family or family["owner"].casefold() not in {owner.casefold(), (title or "").casefold()}:
        return None
    child_parts = re.split(r",\s+(?=con (?:trai|gái)\s)", family["children"], flags=re.I)
    if len(child_parts) != 2:
        return None

    children, protected, working_adults = [], {}, []
    for text in child_parts:
        child = _CHILD.fullmatch(text)
        if child is None:
            return None
        age = int(child["age"])
        ability = (child["ability"] or "").casefold()
        if age > 120 or (age >= 18 and not ability):
            return None
        name = child["name"]
        children.append(name)
        if age < 18:
            protected[name] = f"{name} {age} tuổi, thuộc nhóm con chưa thành niên"
        elif ability == "không có":
            protected[name] = f"{name} là con đã thành niên không có khả năng lao động"
        if age >= 18 and ability == "có":
            working_adults.append(name)
    return family["role"].casefold(), family["spouse"], tuple(children), protected, working_adults


def _fact_patterns(owner, spouse, title, legatee):
    titled_owner = _person(owner)
    first, second = rf"{titled_owner}\s+và\s+{_person(spouse)}", rf"{_person(spouse)}\s+và\s+{titled_owner}"
    label = rf"(?:{titled_owner}|{re.escape(title)})" if title else titled_owner
    half = (r"(?:phần của mỗi người đã được xác định bằng nhau|"
            r"mỗi người sở hữu (?:một nửa|50\s*%|1\s*/\s*2))")
    return {
        "parents": rf"(?:cha mẹ|bố mẹ)(?: của)? {label} (?:đều )?(?:đã )?{_DEATH} trước {label}",
        "joint": rf"(?:{first}|{second}) sở hữu chung [^,.;!?]{{1,100}}? trị giá {_MONEY}\s*,\s*{half}",
        "personal": rf"{titled_owner} (?:còn|có) {_MONEY} (?:gửi ngân hàng )?là tài sản riêng",
        "funeral": _PAID.pattern,
        "closed": re.escape(_NO_DEBT),
        "agreed": re.escape(_CONSENSUS),
        "event": rf"{_person(legatee)}\s+(?:đã )?{_DEATH}\s+(?P<when>{_DATE})"
                 r"\s+và không có người được chỉ định thay",
    }


def _facts(lines, owner, title, opening, spouse, legatee, gift_lines):
    patterns = _fact_patterns(owner, spouse, title, legatee)
    fields = {}
    for line in lines:
        if line in gift_lines:
            continue
        if relative := _relative(_person(legatee), _person(owner), line):
            if "event" in fields or not relative["alive"]:
                return None
            fields["event"] = True
            continue
        for key, pattern in patterns.items():
            match = re.fullmatch(pattern, line, re.I)
            if not match:
                continue
            if key in fields:
                return None
            if key in ("joint", "personal", "funeral"):
                fields[key] = _vnd(match)
            elif key == "event":
                # Overlapping intervals never establish who was alive at opening.
                if _opening(match["when"]).end >= opening.start:
                    return None
                fields[key] = False
            else:
                fields[key] = True
            break
        else:
            return None
    required = {"parents", "joint", "personal", "funeral", "closed", "event"}
    return fields if required <= fields.keys() else None


def _read_case(lines):
    if len(lines) < 10 or (death := _FIRST_DEATH.fullmatch(lines[0])) is None:
        return None
    owner, opening = death["owner"], _opening(death["when"])
    family = _people(lines[1], owner, death["title"])
    if family is None:
        return None
    role, spouse, children, protected, working_adults = family
    dispositions = [(line, m) for line in lines[2:] if (m := _DISPOSITION.fullmatch(line))]
    legacies = [(line, m) for line in lines[2:] if (m := _OTHER_LEGACY.fullmatch(line))]
    if len(dispositions) != 1 or len(legacies) != 1:
        return None
    named_gift, first = dispositions[0]
    other_gift, other = legacies[0]
    if not _named_match(first["owner"], owner):
        return None
    first_beneficiary = next((name for name in working_adults if _named_match(first["beneficiary"], name)), None)
    legatee = re.sub(r"^(?:anh|chị|ông|bà)\s+", "", other["legatee"], flags=re.I)
    if first_beneficiary is None or len({name.casefold() for name in (owner, spouse, *children, legatee)}) != 5:
        return None
    fields = _facts(lines[2:], owner, death["title"], opening, spouse, legatee, {named_gift, other_gift})
    if fields is None:
        return None
    case = Case(owner, opening, role, spouse, children, protected, fields["joint"], fields["personal"],
                fields["funeral"], first_beneficiary, legatee, _vnd(first), _vnd(other), fields["event"])
    # The designated private asset can cover the first legacy even if all expenses came from it.
    if not (0 < case.first_gift <= case.personal - case.funeral and 0 < case.other_gift
            and case.first_gift + case.other_gift <= case.net):
        return None
    return case


def _checked(total, terms):
    if not check_fraction_identity(total, [(Fraction(1), term) for term in terms]):
        raise ArithmeticError("inconsistent estate accounting")


def _distribute(case: Case, lives: bool, stipulated: bool):
    whole_share = case.net / len(case.roster)
    minimum = whole_share * Fraction(2, 3)
    second_legacy = case.other_gift if lives else Fraction()
    unallocated = case.net - case.first_gift - case.other_gift
    lapsed = case.other_gift - second_legacy
    intestate = unallocated + lapsed
    actual_share = intestate / len(case.roster)
    supplements = {name: max(Fraction(), minimum - actual_share)
                   for name in (case.spouse, *case.protected_children)}
    needed = sum(supplements.values(), Fraction())
    low, high = max(Fraction(), needed - second_legacy), min(needed, case.first_gift)
    if low > high:
        raise ArithmeticError("the gifts cannot fund the supplement")
    first_cut = needed * case.first_gift / (case.first_gift + second_legacy)

    def allocate(cut):
        amounts = {name: actual_share + supplements.get(name, 0) for name in case.roster}
        amounts[case.first_beneficiary] += case.first_gift - cut
        amounts[case.legatee] = second_legacy - (needed - cut)
        if min(amounts.values()) < 0:
            raise ArithmeticError("negative allocation")
        _checked(case.net, amounts.values())
        return amounts

    _checked(case.gross, [case.net, case.funeral])
    _checked(case.net, [unallocated, lapsed, case.first_gift, second_legacy])
    _checked(intestate, [actual_share] * len(case.roster))
    _checked(minimum, [whole_share * Fraction(2, 3)])
    allocate(low)
    allocate(high)
    illustration = allocate(first_cut)
    return Distribution(lives, unallocated, lapsed, whole_share, actual_share, minimum, supplements,
                        illustration if low == high or stipulated else None, low, high, illustration, first_cut)


def _money(value):
    return estate_money_text(value)


def _facts_for(case, calculation, stipulated):
    allocations = ({name: str(amount) for name, amount in calculation.actual.items()}
                   if calculation.actual is not None else None)
    status = "none_needed"
    alternatives = {"actual": allocations} if allocations is not None else {}
    if calculation.supplement_total:
        if calculation.first_low == calculation.first_high:
            status = "one_feasible_split"
        elif stipulated:
            status = "stipulated_proportion"
        else:
            status = "underdetermined"
            alternatives["proportional_example"] = {name: str(value) for name, value in calculation.proportional.items()}
    return {
        "estate_owner": case.owner, "opening_until": case.opening.end.isoformat(),
        "net_estate_exact_vnd": str(case.net), "legatee_survived": calculation.lives,
        "unallocated_in_will_exact_vnd": str(calculation.unallocated), "lapsed_legacy_exact_vnd": str(calculation.lapsed),
        "actual_intestate_mass_exact_vnd": str(calculation.intestate),
        "full_statutory_share_exact_vnd": str(calculation.whole_share),
        "actual_statutory_share_exact_vnd": str(calculation.actual_share),
        "protected_floor_exact_vnd": str(calculation.minimum),
        "supplement_exact_vnd": {name: str(amount) for name, amount in calculation.supplements.items()},
        "sources_of_supplement": {"status": status, "first_reduction_lower_exact_vnd": str(calculation.first_low),
                                  "first_reduction_upper_exact_vnd": str(calculation.first_high)},
        "allocations_exact_vnd": allocations, "checked_allocations_exact_vnd": alternatives,
        "spouse_preexisting_share_exact_vnd": str(case.joint / 2), "conservation_verified": True,
    }


def _effect(case, calculation):
    label = _date_text(case.opening.label)
    gross = (f"Thời điểm mở thừa kế của {case.owner} là {label} (khoản 1 Điều 611 BLDS 2015). "
             f"Di sản trước thanh toán là {_money(case.joint / 2)} đồng thuộc phần quyền sẵn có của "
             f"{case.owner} và {_money(case.personal)} đồng tài sản riêng, tổng cộng {_money(case.gross)} đồng "
             f"(Điều 612 BLDS 2015). Trừ {_money(case.funeral)} đồng mai táng theo Điều 615 và Điều 658 BLDS 2015, "
             f"di sản ròng là {_money(case.net)} đồng.")
    if calculation.lives:
        provision = (f"{case.legatee} còn sống và đủ điều kiện nhận khi mở thừa kế. Cả hai khoản định đoạt "
                     "có hiệu lực theo dữ kiện đề và Điều 613, khoản 1 Điều 643 BLDS 2015.")
    else:
        provision = (f"Khoản {_money(case.other_gift)} đồng cho {case.legatee} không có hiệu lực theo "
                     f"điểm a khoản 2 Điều 643 BLDS 2015 vì người này chết trước {case.owner} và không "
                     f"có người thay thế theo giả thiết. Theo đoạn cuối khoản 2 Điều 643 BLDS 2015, "
                     f"chỉ phần liên quan đến {case.legatee} mất hiệu lực. Khoản {_money(case.first_gift)} "
                     f"đồng cho {case.first_beneficiary} vẫn có hiệu lực theo dữ kiện đề.")
    remainder = (f"Phần chưa định đoạt là {_money(calculation.unallocated)} đồng "
                 "theo điểm a khoản 2 Điều 650 BLDS 2015.")
    if calculation.lapsed:
        remainder += (f" Phần {_money(calculation.lapsed)} đồng cho người chết trước cũng được chia "
                      "theo pháp luật theo điểm c khoản 2 Điều 650 BLDS 2015.")
    return (f"{gross} {provision} {remainder} Tổng cộng {_money(calculation.intestate)} đồng "
            "được chia theo pháp luật.")


def _division(case, row, *, stipulated, comparison=None):
    old = (comparison.actual or comparison.proportional) if comparison is not None else None
    chosen = row.actual or row.proportional
    title = "Phần hưởng chính xác (đồng)" if row.actual is not None else "Phần hưởng minh họa (đồng)"
    compares_examples = old is not None and (comparison.actual is None or row.actual is None)
    old_title = "Ý trước, minh họa (đồng)" if old is not None and comparison.actual is None else "Ý trước (đồng)"
    delta_title = "Chênh lệch minh họa (đồng)" if compares_examples else "Chênh lệch (đồng)"
    header = (f"| Người | {old_title} | {title} | {delta_title} |"
              if old is not None else f"| Người | {title} |")
    separator = "| --- | ---: | ---: | ---: |" if old is not None else "| --- | ---: |"
    table = [header, separator]
    for name, amount in chosen.items():
        table.append(f"| {name} | {_money(amount)} |" if old is None else
                     f"| {name} | {_money(old[name])} | {_money(amount)} | {_money(amount - old[name])} |")
    table.append(f"| **Tổng di sản** | {_money(case.net)} |" if old is None else
                 f"| **Tổng di sản** | {_money(case.net)} | {_money(case.net)} | 0 |")
    details = [f"{case.spouse} là {case.spouse_role} của {case.owner}"]
    details.extend(case.protected_children.values())
    math = [f"{name} thiếu {_money(amount)} đồng" if amount else f"{name} đã đủ mức được bảo đảm"
            for name, amount in row.supplements.items()]
    first_gift = f"khoản định đoạt cho {case.first_beneficiary}"
    gift_text = "Giữ các khoản định đoạt có hiệu lực theo Điều 659 BLDS 2015. "
    if row.supplement_total:
        total, original = row.supplement_total, row.actual_share + case.first_gift
        second_gift = case.other_gift if row.lives else Fraction()
        gift_text += f"Tổng cần bù là {_money(total)} đồng. "
        if row.actual is None:
            gift_text += (
                f"Đề chưa chốt cách lấy phần bù từ từng khoản định đoạt. Gọi x là số đồng giảm từ {first_gift}, "
                f"với {_money(row.first_low)} ≤ x ≤ {_money(row.first_high)}. "
                f"{case.first_beneficiary} nhận ({_money(original)}) − x đồng. "
                f"{case.legatee} nhận ({_money(second_gift - total)}) + x đồng. "
            )
        if row.first_low != row.first_high:
            basis = "Theo giả thiết đề cho" if stipulated else "Để minh họa, giả sử giảm theo tỷ lệ hai khoản di chúc"
            gift_text += (f"{basis}, giảm {_money(row.proportional_first_reduction)} đồng từ {first_gift} "
                          f"và {_money(total - row.proportional_first_reduction)} đồng từ khoản của {case.legatee}.")
        else:
            gift_text += (f"Giảm {_money(row.proportional_first_reduction)} đồng từ {first_gift} "
                          f"và {_money(total - row.proportional_first_reduction)} đồng từ khoản của {case.legatee}.")
    else:
        gift_text += "Phần hưởng theo pháp luật đã đạt mức bắt buộc nên không phát sinh khoản bù."
    own = case.joint / 2
    scope = (f"{case.spouse} đã có {_money(own)} đồng trong tài sản chung. Tính cả phần quyền này, "
             f"tổng giá trị của {case.spouse} trong trường hợp này là {_money(own + chosen[case.spouse])} đồng.")
    if old is not None:
        scope += f" Ở ý trước, tổng tương ứng là {_money(own + old[case.spouse])} đồng."
    return "\n\n".join((
        f"**Bước 1. Di sản ròng.** {_effect(case, row)}",
        "**Bước 2. Suất theo pháp luật.** "
        f"Cha mẹ đã mất trước {case.owner}. Hàng thứ nhất có {', '.join(case.roster)} "
        "(Điều 613 và Điều 651 BLDS 2015). Nếu toàn bộ di sản chia theo pháp luật, mỗi suất là "
        f"{_money(row.whole_share)} đồng. Phần thực sự chia theo pháp luật là {_money(row.intestate)} đồng, "
        f"nên mỗi người thực nhận theo pháp luật {_money(row.actual_share)} đồng.",
        f"**Bước 3. Phần bắt buộc.** {'. '.join(details)}. Người chưa đủ 18 tuổi là người chưa thành niên theo khoản 1 Điều 21 "
        f"BLDS 2015. Mức sàn theo khoản 1 Điều 644 BLDS 2015 là 2/3 của suất trên toàn bộ di sản, "
        f"bằng {_money(row.minimum)} đồng một người. {', '.join(math)}. "
        f"{case.first_beneficiary} đã thành niên và có khả năng lao động nên không thuộc diện hưởng bắt buộc.",
        f"**Bước 4. Phần chia theo di chúc.** {gift_text}",
        "**Bước 5. Tổng hợp.**", "\n".join(table), scope,
    ))


def _response(status, text, opening=None, ids=(), facts=None):
    return {"status": status, "answer": text, "as_of": opening.start if opening else None,
            "as_of_until": opening.end if opening else None, "source_ids": list(ids), "facts": facts,
            "source_dates": {key: [opening.start.isoformat()] for key in ids}}


def solve_partial_will(exam, legal) -> dict[str, dict] | None:
    """Return three section results for the supported family or leave another solver to handle it."""
    if exam is None or (pattern := _demands(exam.parts)) is None:
        return None
    fact_lines = [_clean(line) for line in _sentences(exam.parts[0].context)]
    if not any(line.casefold().startswith("di chúc hợp pháp để lại cho") for line in fact_lines):
        return None
    labels = [part.label for part in exam.parts]

    def clarify(message, opening=None):
        return {label: _response("clarification", message, opening) for label in labels}

    try:
        case = _read_case(fact_lines)
    except (ValueError, bridge.IncompleteLegalFacts):
        case = None
    if case is None:
        return clarify("Cần làm rõ thời điểm mở thừa kế, người được hưởng và tài sản dùng để thực hiện di chúc.")
    counter_status, stipulated = pattern
    changed = _relative(_person(case.legatee), _person(case.owner), counter_status)
    counter_resolved = changed is not None and bool(changed["alive"]) != case.survives
    if case.opening.start.year < 2017 or (sources := _verify(legal, case.opening, _ALL_ARTICLES)) is None:
        return clarify("Cần phiên bản luật đã xác minh cho toàn bộ khoảng ngày mở thừa kế.", case.opening)
    try:
        baseline = _distribute(case, case.survives, False)
        alternative = _distribute(case, not case.survives, stipulated) if counter_resolved else None
    except ArithmeticError:
        return clarify("Cần xác nhận tài sản và các khoản dùng để bù phần thừa kế bắt buộc.", case.opening)
    first_sources = [key for key in sources if int(key.split("_D")[1]) in _EFFECT_ARTICLES]
    baseline_facts = _facts_for(case, baseline, False)
    effect_fields = ("estate_owner", "opening_until", "net_estate_exact_vnd", "legatee_survived",
                     "unallocated_in_will_exact_vnd", "lapsed_legacy_exact_vnd",
                     "actual_intestate_mass_exact_vnd", "conservation_verified")
    if alternative is None:
        comparison = _response(
            "clarification", "Cần xác nhận trạng thái còn sống của người được chỉ định trong giả thiết so sánh.",
            case.opening,
        )
    else:
        comparison = _response(
            "answer", _division(case, alternative, stipulated=stipulated, comparison=baseline), case.opening,
            sources, _facts_for(case, alternative, stipulated),
        )
    return {
        labels[0]: _response("answer", _effect(case, baseline), case.opening, first_sources,
                             {key: baseline_facts[key] for key in effect_fields}),
        labels[1]: _response("answer", _division(case, baseline, stipulated=False), case.opening, sources,
                             baseline_facts),
        labels[2]: comparison,
    }
