"""Resolve one intestate estate with an uncertain share in one joint asset."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import re

from . import symbolic_bridge as bridge
from .exam_succession import (
    _MONEY, _NO_WILL, _PERSON, DeathRecord, _clean, _clarify, _count, _names,
    _person, _record, _sentences, _solve_equal, _source_dates, _text, _verify,
)
from ..data.text_norm import normalize_for_search


_ASSET = r"(?:thửa đất|mảnh đất|lô đất|căn hộ|căn nhà|ngôi nhà)"
_COHOLDER = rf"(?:{_PERSON}|(?:chị|anh|em) (?:gái|trai) (?:của )?(?:ông|bà|anh|chị))"
_NO_OTHER_LIABILITIES = r"(?:và )?(?:(?:đề bài|đề) giả định )?không (?:còn|có) nghĩa vụ tài sản (?:nào )?khác"
_RATIO = r"(?P<ratio>[+-]?\d{1,6}(?:[.,]\d{1,8})?\s*(?:%|phần trăm)|[+-]?\d{1,8}\s*/\s*\d{1,8})"
_BASE = (611, 612, 615, 658)
_DIVISION = (613, 650, 651)


@dataclass(frozen=True)
class Estate:
    death: DeathRecord
    asset: str
    whole_value: int
    separate: int
    funeral: int
    children: tuple[str, ...]
    known_share: Fraction | None

    @property
    def balance(self) -> int:
        return self.separate - self.funeral


def _joint_asset(sentence: str, owner: str) -> re.Match | None:
    return re.fullmatch(
        rf"giấy chứng nhận (?:đối với|của) (?:một )?(?P<asset>{_ASSET}) "
        rf"(?:trị giá|có giá trị|được định giá) {_MONEY} (?:ghi(?: tên)?|đứng tên) (?:cả )?"
        rf"(?:{owner} và {_COHOLDER}|{_COHOLDER} và {owner})",
        sentence, re.I,
    )


def _children(sentence: str, owner: str) -> tuple[str, ...] | None:
    match = re.fullmatch(
        rf"{owner} (?:chỉ )?có (?P<count>[^\W_]+) (?:người )?con "
        r"(?:(?:là )(?P<names>.+?)\s*,?\s+)?(?:đều )?(?:đã trưởng thành và )?có quyền hưởng(?: di sản)?",
        sentence, re.I,
    )
    if not match:
        return None
    count = _count(match["count"])
    if not count or not 1 <= count <= 12:
        return None
    if match["names"]:
        names = _names(match["names"].strip(" ,"))
        return names if names and len(names) == count else None
    return tuple(f"Người con thứ {index}" for index in range(1, count + 1))


def _ratio_clause(owner: str, asset: str) -> str:
    return (
        rf"(?:hồ sơ(?: xác lập quyền)?|thỏa thuận(?: có giá trị)?|quyết định của tòa án) "
        rf"xác nhận {owner} (?:có|sở hữu) {_RATIO} (?:phần )?quyền (?:sở hữu )?(?:đối với|trên) {asset}"
    )


def _fraction(raw: str) -> Fraction | None:
    value = re.sub(r"\s+", "", raw.casefold()).replace(",", ".").replace("phầntrăm", "%")
    try:
        result = Fraction(value[:-1]) / 100 if value.endswith("%") else Fraction(value)
    except (ValueError, ZeroDivisionError):
        return None
    return result if 0 < result < 1 else None


def _parse_estate(sentences: list[str], death: DeathRecord) -> Estate | None:
    owner = rf"(?:{_person(death.name)}|{re.escape(death.title)})" if death.title else _person(death.name)
    values: dict = {}
    asset, joint = None, None
    for sentence in sentences:
        candidate = _joint_asset(sentence, _person(death.name))
        if candidate:
            if joint is not None:
                return None
            asset, joint = candidate["asset"], candidate
    if joint is None:
        return None
    asset_pattern = re.escape(asset)
    flags = {
        "uncertain": rf"(?:gia đình|các bên) chưa (?:tìm được|có) (?:giấy tờ|hồ sơ) xác định "
                     rf"(?:tỷ lệ|phần quyền)(?: sở hữu)?(?: của từng người)? (?:trên|đối với) {asset_pattern}",
        "spouse": rf"(?:vợ|chồng) (?:của )?{owner} (?:đã )?(?:mất|chết|qua đời) trước {owner}",
        "parents": rf"(?:cha mẹ|bố mẹ) (?:của )?{owner} (?:đều )?(?:đã )?(?:mất|chết|qua đời) "
                   rf"(?:từ trước|trước {owner})",
    }
    if death.title and death.title.casefold() in {"bà", "chị"}:
        flags["parents"] += r"|ông bà ngoại (?:đều )?(?:đã )?(?:mất|chết|qua đời) từ trước"
    money_fields = {
        "separate": (
            rf"(?:(?:sổ tiết kiệm|tiền gửi) {_MONEY} do {owner} sở hữu riêng)",
            # Each alternative is compiled separately so value and unit have one definition.
            rf"tài sản riêng của {owner} (?:trị giá|là) {_MONEY}",
        ),
        "funeral": (
            rf"(?:khoản chi|chi phí) mai táng hợp lý (?:của {owner} )?là {_MONEY}"
            rf"(?: và {_NO_OTHER_LIABILITIES})?",
        ),
    }
    note = (
        r"người (?:chị|anh|em) (?:gái|trai) trình bày hai (?:chị em|anh em) góp không đều "
        r"và hồ sơ giải quyết tranh chấp vẫn đang được thu thập"
    )
    request = (
        r"[^\W_]+ người con đề nghị trường hợp nào cũng phải ghi phần hưởng "
        r"bằng tiền cụ thể trong bài làm"
    )
    for sentence in sentences:
        if sentence == joint.string or re.fullmatch(note, sentence, re.I) or re.fullmatch(request, sentence, re.I):
            continue
        closes_liabilities = bool(re.search(rf"{_NO_OTHER_LIABILITIES}$", sentence, re.I))
        field = next((key for key, rule in flags.items() if re.fullmatch(rule, sentence, re.I)), None)
        value: object = True
        if field is None:
            if roster := _children(sentence, owner):
                field, value = "children", roster
            elif match := re.fullmatch(_ratio_clause(_person(death.name), asset_pattern), sentence, re.I):
                field, value = "known", _fraction(match["ratio"])
                if value is None:
                    return None
            elif re.fullmatch(_NO_OTHER_LIABILITIES, sentence, re.I):
                field = "closed_liabilities"
                closes_liabilities = False
            else:
                for key, alternatives in money_fields.items():
                    match = next((hit for pattern in alternatives if (hit := re.fullmatch(pattern, sentence, re.I))), None)
                    if match:
                        field, value = key, bridge._money_vnd(match["value"], match["unit"])
                        break
        if field is None or field in values or (closes_liabilities and "closed_liabilities" in values):
            return None
        values[field] = value
        if closes_liabilities:
            values["closed_liabilities"] = True
    if not {"spouse", "parents", "children", "separate", "funeral", "closed_liabilities"} <= values.keys():
        return None
    if ("uncertain" in values) == ("known" in values):
        return None
    if death.name.casefold() in {child.casefold() for child in values["children"]}:
        return None
    return Estate(
        death, asset, bridge._money_vnd(joint["value"], joint["unit"]), values["separate"],
        values["funeral"], values["children"], values.get("known"),
    )


def _intent(question: str) -> str | None:
    folded = normalize_for_search(question)
    if re.search(r"\b(?:neu ho so|gia thiet|gia su|gia dinh)\b", folded) and re.search(
        r"\b(?:phan huong|so tien|nguoi huong|nguoi con)\b", folded,
    ):
        return "hypothesis"
    if "cong thuc" in folded and "phan huong" in folded:
        return "formula"
    if re.search(r"\b(?:du kien con thieu|du kien da xac dinh)\b", folded) and "di san" in folded:
        return "facts"
    return None


def _hypothesis(question: str, estate: Estate) -> Fraction | None:
    parts = _sentences(question)
    case_pattern = _ratio_clause(_person(estate.death.name), re.escape(estate.asset))
    for index, sentence in enumerate(parts):
        match = re.fullmatch(
            rf"(?:nếu|giả sử) {case_pattern},\s*"
            r"(?:hãy )?(?:tính|xác định) (?:số tiền|phần di sản|phần hưởng) "
            r"[^,]{1,110}",
            _clean(sentence), re.I,
        )
        if match and index == len(parts) - 1 and (
            index == 0 or (index == 1 and re.fullmatch(r"giải (?:độc lập|riêng) giả thiết(?: bổ sung sau)?", parts[0], re.I))
        ):
            return _fraction(match["ratio"])
    return None


def _affine(coefficient: Fraction, constant: Fraction) -> str:
    coefficient_text = _text(coefficient)
    if coefficient.denominator != 1:
        coefficient_text = f"({coefficient_text})"
    sign = "+" if constant >= 0 else "−"
    return f"{coefficient_text} × p {sign} {_text(abs(constant))}"


def _share_text(share: Fraction) -> str:
    percent = share * 100
    return f"{percent.numerator}%" if percent.denominator == 1 else str(share)


def _facts(estate: Estate, share: Fraction | None) -> dict:
    opening = estate.death.opening
    return {
        "opening": opening.start.isoformat(),
        "opening_until": opening.end.isoformat(),
        "deceased": estate.death.name,
        "shared_property_value_vnd": estate.whole_value,
        "separate_assets_vnd": estate.separate,
        "funeral_expenses_vnd": estate.funeral,
        "first_rank_heirs": list(estate.children),
        "ownership_exact": str(share) if share is not None else None,
    }


def _row(estate: Estate, status: str, answer: str, sources: list[str], facts: dict) -> dict:
    opening = estate.death.opening
    return {
        "status": status, "answer": answer, "as_of": opening.start, "as_of_until": opening.end,
        "facts": facts, "source_ids": sources, "source_dates": _source_dates(sources, opening),
    }


def _classification(estate: Estate, sources: list[str]) -> dict:
    death = estate.death
    known = (
        "Giấy chứng nhận ghi đồng đứng tên. Mức đóng góp do một bên trình bày chưa đủ để chốt phần quyền. "
        "Cần hồ sơ xác lập quyền, thỏa thuận có giá trị hoặc kết quả giải quyết tranh chấp để xác định p."
        if estate.known_share is None else
        f"Hồ sơ trong dữ kiện xác nhận phần quyền là {_share_text(estate.known_share)}."
    )
    expression = _affine(Fraction(estate.whole_value), Fraction(estate.balance))
    return _row(
        estate, "answer",
        f"**Bước 1. Di sản ròng.** Thời điểm mở thừa kế là {death.opening.label} (Điều 611 BLDS 2015). "
        f"Giá trị toàn bộ {estate.asset} là {_text(estate.whole_value)} đồng. "
        f"Chỉ phần quyền của {death.name} trong tài sản chung và tài sản riêng "
        f"{_text(estate.separate)} đồng thuộc di sản theo Điều 612 BLDS 2015. {known}\n\n"
        f"Với p là phần quyền biểu diễn dưới dạng số từ 0 đến 1, di sản trước thanh toán là "
        f"{_text(estate.whole_value)} × p + {_text(estate.separate)} đồng. Chi phí mai táng hợp lý "
        f"là {_text(estate.funeral)} đồng, được thanh toán trong phạm vi di sản theo Điều 615 và Điều 658 BLDS 2015. "
        f"Di sản còn có thể chia là max(0, {expression}) đồng.",
        sources, _facts(estate, estate.known_share),
    )


def _division(estate: Estate, sources: list[str]) -> dict:
    n = len(estate.children)
    coefficient = Fraction(estate.whole_value, n)
    intercept = Fraction(estate.balance, n)
    expression = _affine(coefficient, intercept)
    opening = estate.death.opening
    facts = _facts(estate, estate.known_share)
    facts["per_heir_formula_exact_vnd"] = {
        "coefficient": str(coefficient), "constant": str(intercept), "floor": "0",
    }
    share = estate.known_share
    calculation = _allocations(estate, share, sources, hypothetical=False) if share is not None else None
    if calculation:
        follow_up = f"Phần quyền theo hồ sơ là {_share_text(share)}.\n\n{calculation['answer']}"
        facts.update(calculation["facts"])
    else:
        follow_up = (
            f"Hồ sơ xác lập quyền, thỏa thuận có giá trị hoặc kết quả giải quyết tranh chấp xác nhận "
            f"{estate.death.name} có bao nhiêu phần trăm quyền đối với {estate.asset}?"
        )
    return _row(
        estate, "answer" if calculation else "clarification",
        f"**Bước 2. Suất theo pháp luật.** Theo dữ kiện, người phối ngẫu và cha mẹ đã mất trước. "
        f"{', '.join(estate.children)} là những người con còn sống và có quyền hưởng tại thời điểm mở thừa kế "
        f"{opening.label}. Mỗi người hưởng một suất bằng nhau theo Điều 613 và Điều 651 BLDS 2015. "
        "Người đồng đứng tên không hưởng theo hàng thứ hai khi hàng thứ nhất vẫn có người hưởng, "
        "nếu người đồng đứng tên là anh, chị hoặc em ruột của người để lại di sản.\n\n"
        "**Bước 3. Phần bắt buộc.** Ca này không có di chúc, nên không phát sinh tính phần bắt buộc do di chúc.\n\n"
        f"**Bước 4. Phân chia.** Chia phần còn lại theo điểm a khoản 1 Điều 650 BLDS 2015. "
        f"Mỗi người hưởng max(0, {expression}) đồng. {follow_up}",
        sources, facts,
    )


def _allocations(estate: Estate, share: Fraction, sources: list[str], *, hypothetical: bool) -> dict:
    owned = estate.whole_value * share
    gross = owned + estate.separate
    paid = min(gross, estate.funeral)
    net = gross - paid
    allocations = _solve_equal(net, estate.children, deceased=estate.death.name)
    table = "\n".join([
        "| Người hưởng | Phần hưởng chính xác (đồng) |", "| --- | ---: |",
        *(f"| {heir} | {_text(amount)} |" for heir, amount in allocations.items()),
    ])
    explanation = (
        f"Trong giả thiết riêng p = {_share_text(share)}, phần quyền của {estate.death.name}"
        if hypothetical else f"Với p = {_share_text(share)} theo hồ sơ, phần quyền của {estate.death.name}"
    )
    unpaid = estate.funeral - paid
    unpaid_note = f" Chi phí mai táng chưa thanh toán còn {_text(unpaid)} đồng." if unpaid else ""
    return _row(
        estate, "answer",
        f"**Bước 5. Tổng kết số tiền.** {explanation} là {_text(owned)} đồng. "
        f"Di sản trước thanh toán là {_text(owned)} + {_text(estate.separate)} = {_text(gross)} đồng. "
        f"Trừ {_text(paid)} đồng chi phí mai táng trong phạm vi di sản, còn {_text(net)} đồng."
        f"{unpaid_note} Mỗi suất là {_text(net)} ÷ {len(allocations)} = "
        f"{_text(net / len(allocations))} đồng (Điều 612, Điều 615, Điều 650, Điều 651 và Điều 658 BLDS 2015).\n\n"
        f"{table}\n\nTổng các suất bằng {_text(net)} đồng.",
        sources, {
            **_facts(estate, share),
            "scenario": "hypothetical" if hypothetical else "verified_input",
            "shared_interest_exact_vnd": str(owned),
            "gross_estate_exact_vnd": str(gross),
            "net_estate_exact_vnd": str(net),
            "settlement_paid_exact_vnd": str(paid),
            "settlement_outstanding_exact_vnd": str(unpaid),
            "allocations_exact_vnd": {name: str(amount) for name, amount in allocations.items()},
            "conservation_verified": True,
        },
    )


def solve_ownership_estate(exam, legal) -> dict[str, dict] | None:
    """Handle one valued joint asset, a closed roster of children, and an explicit share hypothesis."""
    if (exam is None or not 2 <= len(exam.parts) <= 3
            or any(part.mode != "CIVIL_INHERIT" for part in exam.parts)
            or len({part.context for part in exam.parts}) != 1):
        return None
    intents = [_intent(part.question) for part in exam.parts]
    if intents not in (["facts", "formula"], ["facts", "formula", "hypothesis"]):
        return None
    sentences = [_clean(s) for s in _sentences(exam.parts[0].context)]
    if not any(re.search(rf"(?i)giấy chứng nhận.+{_ASSET}", s) for s in sentences):
        return None
    try:
        records = [(index, item) for index, sentence in enumerate(sentences) if (item := _record(sentence))]
    except ValueError:
        return None
    if len(records) != 1 or not re.fullmatch(_NO_WILL, records[0][1].tail, re.I):
        return None
    index, death = records[0]
    opening = death.opening
    remaining = [s for i, s in enumerate(sentences) if i != index]
    try:
        estate = _parse_estate(remaining, death)
    except bridge.IncompleteLegalFacts:
        estate = None
    if estate is None:
        reason = "hồ sơ sở hữu, người thuộc hàng thừa kế thứ nhất và các tài sản, nghĩa vụ đã nêu"
        return {part.label: _clarify(reason, death) for part in exam.parts}

    rows = {}
    for intent, part in zip(intents, exam.parts, strict=True):
        articles = _BASE if intent == "facts" else _BASE + _DIVISION
        sources = _verify(legal, opening, articles)
        if sources is None:
            row = _clarify(f"phiên bản pháp luật áp dụng tại thời điểm {opening.label}", death)
        elif intent == "facts":
            row = _classification(estate, sources)
        elif intent == "formula":
            row = _division(estate, sources)
        else:
            share = _hypothesis(part.question, estate)
            row = (
                _allocations(estate, share, sources, hypothetical=True) if share is not None
                else _clarify(f"tỷ lệ phần quyền hợp lệ của {death.name} trong giả thiết", death)
            )
        rows[part.label] = row
    return rows
