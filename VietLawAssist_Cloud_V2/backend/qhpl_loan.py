"""Recognize ordinary goods loans from a narrowly supported set of affirmative facts."""

from __future__ import annotations

from dataclasses import dataclass, replace
import re


_WORD = r"[^\W\d_]+"
_HONORIFIC = r"ông|bà|anh|chị|cô|chú|bác"
_NAME = rf"(?:(?:{_HONORIFIC}) )?{_WORD}(?: {_WORD}){{0,4}}?"
_NUMBER_WORDS = ("một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín", "mười")
_NUMBERS_BY_WORD = {word: number for number, word in enumerate(_NUMBER_WORDS, start=1)}
_NUMBER = r"[1-9][0-9]{0,3}|" + "|".join(_NUMBER_WORDS)
_UNITS = (
    r"kg|g|gam|lít|ml|tấn|tạ|yến|bao|túi|thùng|chai|can|thanh|viên|"
    r"khay|giỏ|hộp|cuộn|miếng|bó|tấm|cặp|chiếc|cái|quả"
)
_ASSET = rf"(?P<asset>(?:{_NUMBER}) (?:{_UNITS})(?: [^\W_]+){{1,9}}?)"
_ASSET_CONFLICT = re.compile(
    r"\b(?:tiền|đồng|usd|vnđ|eur|bitcoin|token|điểm thưởng|quyền|giấy tờ có giá|"
    r"không|chưa|chẳng|vay|giao|nhận|trả|nợ|hoặc|và|thỏa thuận|nói|cho|cần|để|lãi|séc|phiếu quà tặng)\b",
    re.IGNORECASE,
)
_DURATION = rf"(?:{_NUMBER}) (?:ngày|tuần|tháng|năm|giờ)"
_DUE = rf"(?:sau {_DURATION}|trong {_DURATION}|đúng hạn|khi đến hạn|vào cuối kỳ)"
_AGREEMENT = r"(?:(?:hai bên|các bên) (?:đã )?(?:thỏa thuận|thống nhất|đồng ý)(?: rằng)? )"
_LOAN_LENGTH = rf"(?: (?:trong |thời hạn )?(?P<duration>{_DURATION}))?"
_LOAN_TERMS = rf" theo (?:hợp đồng|thỏa thuận) vay(?: vật| tài sản)?{_LOAN_LENGTH}"
_TERM_AGREEMENT = re.compile(
    rf"{_AGREEMENT}thời hạn (?:cho )?vay (?:là )?(?P<duration>{_DURATION})",
    re.IGNORECASE,
)
_HOURS_PER_UNIT = {"giờ": 1, "ngày": 24, "tuần": 7 * 24}
_NO_INTEREST = r"không (?:tính lãi|có lãi)(?: trong hạn)?"
_PURPOSE_CONFLICT = re.compile(
    r"\b(?:tin|không|chưa|để|giữ hộ|bảo đảm|bảo lãnh|cầm cố|thế chấp|ký quỹ|đặt cọc|"
    r"cọc|thuê|mượn|gửi giữ|ký gửi|bồi thường|cấn trừ|đổi|thanh toán)\b",
    re.IGNORECASE,
)
_DELIVERY_TAIL = (
    rf"(?: để (?:(?:(?P<user>{_NAME}) )?bảo quản tạm(?: trong kho)? trước khi (?:dùng|sử dụng)"
    r"|(?P<purpose>(?:dùng|sử dụng|làm|ăn|uống|nấu|pha|rang|xay|chế biến) "
    r"[^\W_]+(?: [^\W_]+){0,4})))?"
)
_MEASURE_UNITS = frozenset("kg g gam lít ml tấn tạ yến".split())
_CONTAINER_UNITS = frozenset("bao túi thùng chai can hộp".split())
_CONSUMPTIVE_USE = re.compile(
    r"^(?:ăn|uống|nấu|pha|rang|xay|chế biến|làm bánh)\b",
    re.IGNORECASE,
)
_USED_UP = re.compile(r"^(?:dùng|sử dụng) hết (?:(?:số|lượng) )?(?P<goods>.+)$", re.IGNORECASE)
_ASSET_GRADE = re.compile(r"\b(?:hạng|loại|cỡ) \w+\b", re.IGNORECASE)
_SCHEDULED_DELIVERY = r"(?: (?:ở|tại) (?:điểm hẹn|địa điểm đã thỏa thuận)(?: vào ngày(?: hai bên)? đã thỏa thuận)?)?"
_DELIVERIES = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        rf"(?P<lender>{_NAME}) đã giao (?:đủ )?cho (?P<borrower>{_NAME}) {_ASSET}{_DELIVERY_TAIL}",
        rf"(?P<lender>{_NAME}) đã giao (?:đủ )?{_ASSET} cho (?P<borrower>{_NAME})"
        rf"(?: (?P<loan>vay){_LOAN_LENGTH})?{_SCHEDULED_DELIVERY}{_DELIVERY_TAIL}",
        rf"(?P<lender>{_NAME}) đã cho (?P<borrower>{_NAME}) (?P<loan>vay) {_ASSET}{_LOAN_LENGTH}"
        rf" và (?P<recipient>{_NAME}) đã nhận(?: đủ)?",
        rf"(?P<borrower>{_NAME}) đã nhận(?: đủ)? từ (?P<lender>{_NAME}) {_ASSET}"
        rf"(?P<loan>{_LOAN_TERMS})?(?: (?P<free>{_NO_INTEREST}))?",
        rf"(?P<borrower>{_NAME}) đã nhận(?: đủ)? {_ASSET} (?:từ|của) (?P<lender>{_NAME})"
        rf"(?P<loan>{_LOAN_TERMS})?(?: (?P<free>{_NO_INTEREST}))?",
    )
)
_OPTIONAL_IDENTITY = (
    r"(?:,? (?P<waives_identity>không (?:cần phải|phải|cần) trả lại chính) (?:số |từng )?"
    r"[^\W_]+(?: [^\W_]+){0,6} đã nhận)?"
)
_SAME_QUALITY = (
    r"(?:,? (?:(?P<equivalent>cùng loại),? )?(?P<quality>(?:cùng|đúng) chất lượng))?"
)
_USE = (
    r"(?:được (?P<use>(?:dùng|sử dụng|ăn|uống|nấu|pha|rang|xay|chế biến) "
    r"[^\W_]+(?: [^\W_]+){0,4}) và )?"
)
_RETURNS = re.compile(
    rf"(?P<agreement>{_AGREEMENT})?(?P<before>{_DUE},? )?(?P<actor>{_NAME}) "
    rf"{_USE}(?P<middle>{_DUE},? )?(?P<obligation>(?:có nghĩa vụ |phải ))?"
    rf"(?:hoàn trả|trả(?: lại)?) (?:đủ )?{_ASSET}"
    rf"{_SAME_QUALITY}(?: (?P<after>{_DUE}))?(?: và (?P<free>{_NO_INTEREST}))?{_OPTIONAL_IDENTITY}",
    re.IGNORECASE,
)
_PERFORMANCE = re.compile(
    rf"(?:Khi đến hạn|Đến hạn), (?P<actor>{_NAME}) (?:đã )?(?:hoàn trả|trả) (?:đủ )?"
    rf"{_ASSET}{_SAME_QUALITY}",
    re.IGNORECASE,
)
_ROLE = re.compile(rf"^(?:{_HONORIFIC}) ", re.IGNORECASE)
_INTEREST = re.compile(
    r"(?:Hai bên|Các bên) (?:"
    r"(?P<absent>không (?:có )?thỏa thuận (?:về |trả )?lãi(?: và đề không nêu quy định nào buộc trả lãi)?)|"
    rf"(?P<free>(?:(?:đã )?(?:thỏa thuận|thống nhất|đồng ý)(?: rằng)? )?(?:khoản vay )?{_NO_INTEREST})|"
    r"(?:đã )?có thỏa thuận hợp pháp về trả lãi)",
    re.IGNORECASE,
)
_REQUEST = re.compile(
    r"(?:^|(?<=[.!?])\s+)(?:Hãy )?(?:phân tích|xác định|trình bày|cho biết|chỉ ra)\b",
    re.IGNORECASE,
)


_REQUEST_SUBJECT = re.compile(
    rf"(?:quan hệ pháp luật|quan hệ dân sự)(?: giữa (?:hai|các) bên)?"
    rf"(?: và (?:thời điểm (?P<owner>{_NAME}) trở thành chủ sở hữu (?:vật|tài sản|{_WORD}) vay"
    r"|nêu nghĩa vụ lãi mà không tính số tiền))?",
    re.IGNORECASE,
)
_IDENTITY_EXEMPTION = re.compile(
    rf"{_AGREEMENT}(?P<actor>{_NAME}) không (?:cần phải|phải|cần) trả lại chính "
    r"(?:số |từng )?[^\W_]+(?: [^\W_]+){0,6} đã nhận",
    re.IGNORECASE,
)
_SUBSTITUTION = re.compile(
    rf"{_AGREEMENT}(?:(?P<actor>{_NAME}) được |có thể )(?:hoàn trả|trả) bằng (?P<unit>{_WORD}) thay thế",
    re.IGNORECASE,
)
_UNILATERAL_DEMAND = re.compile(
    rf"(?:Sau đó|Về sau) (?P<lender>{_NAME}) đơn phương yêu cầu (?P<borrower>{_NAME}) "
    r"(?:giao lại|trả lại) chính (?:số )?[^\W_]+(?: [^\W_]+){0,6} đã nhận",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class _Repayment:
    due: str
    performed: bool = False
    interest: str | None = None
    substitutable: bool = False
    quality_stated: bool = False
    consumptive_use: bool = False

    @property
    def relative_duration(self) -> str | None:
        prefix, _, duration = self.due.partition(" ")
        return duration if prefix in {"sau", "trong"} else None


@dataclass(frozen=True)
class GoodsLoan:
    lender: str
    borrower: str
    asset: str
    explicit_loan: bool
    interest: str | None
    duration: str | None = None
    consumptive_use: bool = False
    repayment: _Repayment | None = None
    unilateral_demand: bool = False


def _name_key(name: str) -> str:
    name = _ROLE.sub("", name)
    if all(word[0].isupper() for word in name.split()):
        return name.casefold()
    return ""


def _duration_key(duration: str) -> tuple[int, str]:
    quantity, unit = duration.casefold().split()
    number = int(quantity) if quantity.isdecimal() else _NUMBERS_BY_WORD[quantity]
    if unit in _HOURS_PER_UNIT:
        return number * _HOURS_PER_UNIT[unit], "giờ"
    return number, unit


def _uses_up_goods(purpose: str, asset: str) -> bool:
    if _CONSUMPTIVE_USE.match(purpose):
        return True
    match = _USED_UP.fullmatch(purpose)
    if match is None:
        return False
    used = match["goods"].casefold().split()
    delivered = asset.casefold().split()[2:]
    return delivered[:len(used)] == used


def _delivery(facts: str) -> GoodsLoan | None:
    for pattern in _DELIVERIES:
        match = pattern.fullmatch(facts)
        if match is None:
            continue
        fields = match.groupdict()
        lender = _name_key(match["lender"])
        borrower = _name_key(match["borrower"])
        recipient = fields.get("recipient") or fields.get("user")
        if (
            not lender
            or not borrower
            or lender == borrower
            or (recipient and _name_key(recipient) != borrower)
            or _ASSET_CONFLICT.search(match["asset"])
            or _PURPOSE_CONFLICT.search(fields.get("purpose") or "")
        ):
            continue
        return GoodsLoan(
            lender=match["lender"],
            borrower=match["borrower"],
            asset=match["asset"],
            explicit_loan=bool(fields.get("loan")),
            interest="free" if fields.get("free") else None,
            duration=fields.get("duration"),
            consumptive_use=_uses_up_goods(fields.get("purpose") or "", match["asset"]),
        )
    return None


def _same_asset(delivered: str, repayment: str, equivalent: bool) -> bool:
    delivered = delivered.casefold()
    repayment = repayment.casefold()
    if delivered == repayment:
        return True
    if not equivalent:
        return False
    return bool(re.fullmatch(
        rf"{re.escape(repayment)} (?:loại|hạng|cỡ|màu) .+", delivered
    ))


def _repayment(facts: str, loan: GoodsLoan) -> _Repayment | None:
    match = _RETURNS.fullmatch(facts)
    if match is not None and (
        (match["obligation"] or match["agreement"])
        and sum(bool(match[place]) for place in ("before", "middle", "after")) == 1
        and not _PURPOSE_CONFLICT.search(match["use"] or "")
        and _name_key(match["actor"]) == _name_key(loan.borrower)
        and _same_asset(loan.asset, match["asset"], bool(match["equivalent"]))
    ):
        due = (match["before"] or match["middle"] or match["after"]).rstrip(" ,").lower()
        return _Repayment(
            due,
            interest="free" if match["free"] else None,
            substitutable=bool(match["equivalent"] or match["waives_identity"]),
            quality_stated=bool(match["quality"]),
            consumptive_use=_uses_up_goods(match["use"] or "", loan.asset),
        )
    performance = _PERFORMANCE.fullmatch(facts)
    if loan.explicit_loan and performance is not None and (
        _name_key(performance["actor"]) == _name_key(loan.borrower)
        and _same_asset(loan.asset, performance["asset"], bool(performance["equivalent"]))
    ):
        return _Repayment(
            "khi đến hạn",
            performed=True,
            substitutable=bool(performance["equivalent"]),
            quality_stated=bool(performance["quality"]),
        )
    return None


def _acknowledgment(facts: str, loan: GoodsLoan) -> bool:
    borrower = re.escape(_ROLE.sub("", loan.borrower))
    return bool(re.fullmatch(
        rf"(?:(?:{_HONORIFIC}) )?{borrower} đã nhận(?: đủ)?",
        facts, re.IGNORECASE,
    ))


def _interest_clause(facts: str) -> str | None:
    match = _INTEREST.fullmatch(facts)
    if match is None:
        return None
    if match["absent"]:
        return "no_agreement"
    return "free" if match["free"] else "agreed"


def _confirms_substitution(facts: str, loan: GoodsLoan) -> bool:
    actor = _name_key(loan.borrower)
    if (match := _IDENTITY_EXEMPTION.fullmatch(facts)) is not None:
        return _name_key(match["actor"]) == actor
    if (match := _SUBSTITUTION.fullmatch(facts)) is not None:
        return (
            (not match["actor"] or _name_key(match["actor"]) == actor)
            and match["unit"].casefold() == loan.asset.split()[1].casefold()
        )
    return False


def _unilateral_demand(facts: str, loan: GoodsLoan) -> bool:
    match = _UNILATERAL_DEMAND.fullmatch(facts)
    return bool(match and (
        _name_key(match["lender"]) == _name_key(loan.lender)
        and _name_key(match["borrower"]) == _name_key(loan.borrower)
    ))


def _has_equivalent_repayment(
    loan: GoodsLoan, repayment: _Repayment, express_substitution: bool
) -> bool:
    if express_substitution or repayment.substitutable:
        return True
    unit = loan.asset.split()[1].casefold()
    if unit in (_MEASURE_UNITS | _CONTAINER_UNITS) and (
        loan.consumptive_use or repayment.consumptive_use
    ):
        return True
    # A bare promise to return an item is also consistent with a loan for use.
    # A measured quantity, an express loan and a quality criterion corroborate
    # that the obligation is to return goods by kind.
    return (
        unit in _MEASURE_UNITS
        and loan.explicit_loan
        and bool(
            repayment.quality_stated
            or (repayment.performed and _ASSET_GRADE.search(loan.asset))
        )
    )


def identify_goods_loan(question: str) -> GoodsLoan | None:
    """Require affirmative delivery and equivalent repayment without unresolved clauses."""
    if re.search(r"[\"“”«»;:]", question):
        return None
    request = _REQUEST.search(question)
    facts = question
    details = None
    if request:
        facts = question[:request.start()]
        details = _REQUEST_SUBJECT.fullmatch(question[request.end():].strip(" .!?"))
        if details is None:
            return None
    phrases = [
        phrase.strip(" .!?")
        for phrase in re.split(r"(?<=[.!?])\s+|\n+", facts.strip())
    ]
    delivery, *remaining = phrases
    delivery, separator, same_sentence_repayment = delivery.partition(" và phải trả ")
    loan = _delivery(delivery)
    if loan is None:
        return None
    if details and details["owner"] and _name_key(details["owner"]) != _name_key(loan.borrower):
        return None
    if separator and not loan.explicit_loan:
        return None
    if separator:
        remaining.insert(0, f"{loan.borrower} phải trả {same_sentence_repayment}")

    repayment = None
    interest = loan.interest
    duration = loan.duration
    unilateral_demand = False
    express_substitution = False
    for phrase in remaining:
        if (term := _TERM_AGREEMENT.fullmatch(phrase)) is not None:
            if duration and _duration_key(duration) != _duration_key(term["duration"]):
                return None
            duration = duration or term["duration"]
            continue

        stated_repayment = _repayment(phrase, loan)
        if stated_repayment is not None:
            if repayment is not None:
                return None
            repayment = stated_repayment
            stated_interest = repayment.interest
        elif (stated_interest := _interest_clause(phrase)) is not None:
            pass
        elif _acknowledgment(phrase, loan):
            continue
        elif repayment and _confirms_substitution(phrase, loan):
            express_substitution = True
            continue
        elif repayment and not repayment.performed and _unilateral_demand(phrase, loan):
            unilateral_demand = True
            continue
        else:
            return None

        if interest and stated_interest and interest != stated_interest:
            return None
        interest = stated_interest or interest
    if repayment is None or not _has_equivalent_repayment(loan, repayment, express_substitution):
        return None
    if duration and repayment.relative_duration and (
        _duration_key(duration) != _duration_key(repayment.relative_duration)
    ):
        return None
    return replace(
        loan, interest=interest, duration=duration, repayment=repayment, unilateral_demand=unilateral_demand
    )
