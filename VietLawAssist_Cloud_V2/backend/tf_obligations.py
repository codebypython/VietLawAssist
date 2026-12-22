"""Apply selected civil rules to clearly stated examination facts.

The caller verifies every controlling source before rendering these decisions.
"""

from dataclasses import dataclass
from decimal import Decimal
import re
import unicodedata

from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search


@dataclass(frozen=True)
class CivilTest:
    """A verdict from a recognized proposition and its controlling clause."""

    article: int
    conclusion: bool
    explanation: str
    counterexample: str

    clause: int | None = 2
    additional_sources: tuple[tuple[int, int | None], ...] = ()

    @staticmethod
    def _citation(article: int, clause: int | None) -> str:
        prefix = f"Khoản {clause} Điều" if clause is not None else "Điều"
        return f"{prefix} {article} BLDS 2015"

    @property
    def citation(self) -> str:
        return self._citation(self.article, self.clause)

    @property
    def required_sources(self) -> tuple[tuple[int, int | None], ...]:
        return ((self.article, self.clause), *self.additional_sources)

    @property
    def citations(self) -> tuple[str, ...]:
        return tuple(self._citation(*source) for source in self.required_sources)

    def render(self, *, counterexample: bool = False) -> str:
        verdict = "ĐÚNG" if self.conclusion else "SAI"
        illustration = "Phản ví dụ" if counterexample and not self.conclusion else "Ví dụ"
        citations = " và ".join(self.citations)
        if len(self.citations) > 2:
            citations = ", ".join(self.citations[:-1]) + " và " + self.citations[-1]
        return (
            f"**{verdict}.**\n\n"
            f"**Căn cứ pháp lý** — {citations}.\n\n"
            f"**Giải thích** — {self.explanation}\n\n"
            f"**{illustration}** — {self.counterexample}"
        )


@dataclass(frozen=True)
class ExamFact:
    original: str
    normalized: str

    def phrase(self, match: re.Match[str], group: str) -> str | None:
        """Project a complete normalized capture back to the words in the question."""
        start, end = match.span(group)
        if start < 0:
            return None
        original = unicodedata.normalize("NFC", self.original)
        words = list(re.finditer(r"[^\W_]+", original))
        if " ".join(normalize_for_search(word[0]) for word in words) != self.normalized:
            return None
        first = self.normalized.count(" ", 0, start)
        last = self.normalized.count(" ", 0, end)
        phrase = original[words[first].start():words[last].end()]
        return phrase if normalize_for_search(phrase) == match[group] else None


_MINOR_AGE = re.compile(
    r"\b(?P<age>\d{1,2}|muoi (?:mot|hai|ba|bon|lam|sau|bay)|muoi|mot|hai|ba|bon|tu|nam|sau|bay|tam|chin) tuoi\b"
)
_AGE_WORDS = "khong mot hai ba bon nam sau bay tam chin muoi".split()
_LEGAL_CAPACITY_CLAIM = re.compile(
    r"\b(?P<denied>(?:khong|chua|chang)(?: the| he| tung)? )?co nang luc phap luat dan su"
    r"(?: (?:va|nen|do do) (?P<gift_denied>khong the |khong duoc |chua the )?"
    r"(?:co the )?(?:duoc tang(?: cho)?|nhan tang cho|nhan tai san duoc tang(?: cho)?)"
    r"(?: tai san)?(?: rieng)?(?: thong qua nguoi dai dien theo phap luat)?)?$"
)
_GIFT_WORDS = re.compile(r"\b(?:tang(?: cho)?|tai san rieng)\b")


def _minor_ages(text: str) -> set[int]:
    ages = set()
    for match in _MINOR_AGE.finditer(text):
        age = match["age"]
        if age.isdecimal():
            ages.add(int(age))
            continue
        last = {"tu": "bon", "lam": "nam"}.get(age.split()[-1], age.split()[-1])
        ages.add(_AGE_WORDS.index(last) + (10 if " " in age else 0))
    return ages


def _capacity_subject(text: str) -> str:
    text = re.sub(r"^(?:vi|do|neu|du|mac du|khi) ", "", text)
    text = re.sub(r"\b(?:moi|chi|chua du|du|tu du|tu|da|van|deu|thi|con nho)\b", "", text)
    text = _MINOR_AGE.sub("", text).strip()
    text = re.sub(r"^(?:be|chau|em|tre) (?=[a-z]+$)", "", text)
    return " ".join(text.split())


def _legal_capacity(facts: tuple[ExamFact, ...], assertion: str) -> CivilTest | None:
    claim = _LEGAL_CAPACITY_CLAIM.search(assertion)
    text = " ".join((*(fact.normalized for fact in facts), assertion))
    if not claim or re.search(
        r"\b(?:bao thai|chua sinh|da chet|mat tich|mang thai|han che nang luc phap luat|"
        r"dieu kien tang cho|chua duoc dang ky)\b", text,
    ):
        return None
    # A recognized predicate cannot establish the truth of another legal predicate.
    prefix = assertion[:claim.start()].strip()
    if re.search(
        r"\b(?:nang luc hanh vi dan su|khong|chang|tu minh ky|phai boi thuong|va|hoac)\b", prefix,
    ):
        return None
    ages = _minor_ages(text)
    if len(ages) > 1 or (ages and max(ages) >= 18):
        return None
    age = next(iter(ages), None)
    if age is not None:
        clause = 2 if age < 6 else 3 if age < 15 else 4
    elif re.search(r"\bchua du (?:6|sau) tuoi\b", text):
        clause = 2
    elif re.search(r"\b(?:tre em|chua thanh nien)\b", text):
        clause = 1
    else:
        return None

    if age is not None:
        age_contexts = [fact.normalized for fact in facts if _MINOR_AGE.search(fact.normalized)]
        if age_match := _MINOR_AGE.search(prefix):
            age_contexts.append(prefix[:age_match.end()])
        subjects = {_capacity_subject(subject) for subject in age_contexts} - {""}
        predicate_subject = re.split(r"\b(?:nen|thi)\b", prefix)[-1].strip()
        given_subject = _capacity_subject(predicate_subject)
        if len(subjects) > 1 or (subjects and given_subject and given_subject not in subjects):
            return None
    discusses_gift = _GIFT_WORDS.search(claim[0]) is not None
    explanation = (
        "Cá nhân có năng lực pháp luật dân sự từ khi sinh ra. Năng lực này chấm dứt khi người đó chết."
    )
    sources = [(21, clause)]
    if age is not None:
        explanation += f" Người {age} tuổi trong tình huống đã có năng lực pháp luật dân sự."
    if clause != 1:
        explanation += " Độ tuổi ảnh hưởng đến việc tự mình xác lập, thực hiện giao dịch dân sự."
    if discusses_gift:
        explanation += (
            " Người chưa thành niên có thể sở hữu tài sản. Người được tặng cho có thể nhận "
            "quyền sở hữu khi giao dịch tặng cho đáp ứng các điều kiện có hiệu lực."
        )
        sources.extend(((17, 2), (457, None)))
    explanation += {
        1: "",
        2: " Giao dịch của người chưa đủ 6 tuổi do người đại diện theo pháp luật xác lập, thực hiện.",
        3: (
            " Người từ đủ 6 đến chưa đủ 15 tuổi phải được người đại diện theo pháp luật đồng ý "
            "khi giao dịch, trừ giao dịch sinh hoạt hằng ngày phù hợp với lứa tuổi."
        ),
        4: (
            " Người từ đủ 15 đến chưa đủ 18 tuổi thường tự mình giao dịch. Giao dịch liên quan "
            "đến bất động sản, động sản phải đăng ký hoặc giao dịch khác do luật quy định "
            "cần người đại diện theo pháp luật đồng ý."
        ),
    }[clause]
    example = "Một trẻ mới sinh đã có năng lực pháp luật dân sự."
    if discusses_gift:
        example = {
            1: "Một trẻ có thể sở hữu chiếc xe đạp được tặng qua một giao dịch có hiệu lực.",
            2: "Một trẻ 4 tuổi có thể sở hữu chiếc xe đạp được tặng khi người đại diện theo pháp luật "
               "thay trẻ xác lập và thực hiện giao dịch có hiệu lực.",
            3: "Một trẻ 10 tuổi có thể sở hữu chiếc xe đạp được tặng khi giao dịch có hiệu lực "
               "và người đại diện theo pháp luật đã đồng ý.",
            4: "Một trẻ 16 tuổi có thể tự nhận chiếc xe đạp được tặng nếu giao dịch có hiệu lực.",
        }[clause]
    return CivilTest(
        16, not (claim["denied"] or claim["gift_denied"]), explanation, example,
        clause=3, additional_sources=tuple(sources),
    )


_PARTY = r"[a-z]+(?: [a-z]+){0,5}?"
_DONG = r"\d+(?: \d+){0,4}(?: (?:nghin|ngan|trieu|ty))? (?:dong|vnd)"
_CASH_DEPOSIT = re.compile(
    rf"^(?P<payer>{_PARTY}) (?:da )?(?:dat coc(?: (?:dung luat|hop phap))?|"
    rf"(?:giao|nop|chuyen) (?:khoan )?(?:tien )?coc) (?P<amount>{_DONG}) cho (?P<holder>{_PARTY})$"
)
_DEPOSIT_PURPOSE = re.compile(
    r"^de bao dam (?:minh )?(?:den )?(?P<stage>ky(?: ket)?|giao ket|thuc hien)(?: hop dong(?: [a-z ]+)?)?$"
)
_REFUSAL = re.compile(
    rf"^(?P<actor>{_PARTY}) (?:da )?(?P<denied>khong )?(?:tu |don phuong |chu dong )?"
    r"tu choi (?:viec )?(?:den )?(?P<stage>ky(?: ket)?|giao ket|thuc hien)(?: hop dong(?: [a-z ]+)?)?$"
)
_DEFAULT_DEPOSIT_TERMS = re.compile(
    r"\b(?:va )?khong co (?:thoa thuan khac|tro ngai khach quan|su kien bat kha khang)\b"
)
_DEPOSIT_EXCEPTION = re.compile(
    r"\b(?:thoa thuan|tro ngai|khach quan|bat kha khang|ca hai ben|"
    r"vo hieu|mat coc do|nga gia|boi thuong|vat dat coc|khong the|khong du dieu kien)\b"
)
_DONG_LITERAL = re.compile(
    r"^(?P<number>\d+(?:(?:\.\d{3})+)?(?:,\d+)?)\s*(?P<unit>nghìn|ngàn|triệu|tỷ|tỉ)?\s*(?:đồng|vnd)$",
    re.IGNORECASE,
)
_DONG_MENTION = re.compile(r"\d[\d.,]*\s*(?:(?:nghìn|ngàn|triệu|tỷ|tỉ)\s+)?(?:đồng|vnd)\b", re.IGNORECASE)
_DONG_MULTIPLIERS = {"nghìn": 1000, "ngàn": 1000, "triệu": 1000000, "tỷ": 1000000000, "tỉ": 1000000000}
_DEPOSIT_CLAIM = re.compile(
    rf"^(?P<actor>{_PARTY}) (?P<operator>chi (?:can|phai)|phai|duoc|khong (?:phai|duoc)) (?P<remedy>.+)$"
)
_RETURN_DEPOSIT = re.compile(
    r"^(?P<verb>hoan (?:tra|lai)|tra lai|tra) (?:cho ben dat coc )?(?P<value>.+)$"
)
_EQUAL_PENALTY = re.compile(
    r"^(?:tien coc|tai san dat coc|so tien da nhan|so tien dat coc)"
    r" (?:va|cong(?: them)?) (?:mot )?khoan(?: tien)? (?:tuong duong|bang) "
    r"(?:voi )?(?:gia tri )?(?:tai san dat coc|tien (?:dat )?coc|so tien da dat coc)$"
)
_KEEP_DEPOSIT = re.compile(r"^giu(?: lai)? (?:tien coc|tai san dat coc|khoan tien coc)$")


def _dong(literal: str) -> tuple[Decimal, str] | None:
    money = _DONG_LITERAL.fullmatch(literal.strip())
    if not money:
        return None
    unit = (money["unit"] or "").lower()
    literal_number = money["number"].replace(".", "").replace(",", ".")
    if len(literal_number) > 18:
        return None
    number = Decimal(literal_number)
    value = number * _DONG_MULTIPLIERS.get(unit, 1)
    return (value, unit) if value > 0 and value == value.to_integral_value() else None


def _match_dong(original: str, normalized: str) -> tuple[Decimal, str] | None:
    # Use the original sentence so thousands and decimals keep their meaning.
    matches = [m[0] for m in _DONG_MENTION.finditer(original) if normalize_for_search(m[0]) == normalized]
    return _dong(matches[0]) if len(matches) == 1 else None


def _format_dong(value: Decimal, unit: str) -> str:
    if unit:
        scaled = format((value / _DONG_MULTIPLIERS[unit]).normalize(), "f").replace(".", ",")
        return f"{scaled} {unit} đồng"
    return f"{value:,.0f}".replace(",", ".") + " đồng"


def _deposit_party(name: str, payer: str, holder: str) -> str | None:
    aliases = {
        "ben dat coc": "payer", "nguoi dat coc": "payer",
        "ben nhan dat coc": "holder", "nguoi nhan dat coc": "holder",
    }
    if name in aliases:
        return aliases[name]
    # These titles can describe the same contracting party in the usual service setting.
    facility = r"^(?:chu|ben) (?=nha hang$|khach san$|cua hang$)"
    party = re.sub(facility, "", name).removeprefix("ben ")
    subjects = [re.sub(facility, "", subject).removeprefix("ben ") for subject in (payer, holder)]
    if subjects[0] != subjects[1] and party in subjects:
        return ("payer", "holder")[subjects.index(party)]
    return None


@dataclass(frozen=True)
class _DepositTerms:
    payer: str
    holder: str
    payer_label: str
    holder_label: str
    secures_performance: bool
    value: Decimal
    unit: str


def _role_label(fact: ExamFact, deposit: re.Match[str], role: str, label: str) -> str:
    if deposit[role] != normalize_for_search(label):
        name = fact.phrase(deposit, role)
        if name and name.replace(" ", "").isalpha():
            return f"{label} ({name})"
    return label


def _deposit_terms(fact: ExamFact) -> _DepositTerms | None:
    setting = fact.normalized
    if setting.startswith("de bao dam "):
        opening, comma, rest = fact.original.partition(",")
        if not comma:
            return None
        purpose = _DEPOSIT_PURPOSE.fullmatch(normalize_for_search(opening))
        setting = normalize_for_search(rest)
        fact = ExamFact(rest, setting)
    else:
        setting, separator, ending = setting.partition(" de bao dam ")
        purpose = _DEPOSIT_PURPOSE.fullmatch(f"de bao dam {ending}") if separator else None
    deposit = _CASH_DEPOSIT.fullmatch(setting)
    if not (purpose and deposit):
        return None
    amount = _match_dong(fact.original, deposit["amount"])
    if amount is None:
        return None
    value, unit = amount
    return _DepositTerms(
        payer=deposit["payer"], holder=deposit["holder"],
        payer_label=_role_label(fact, deposit, "payer", "bên đặt cọc"),
        holder_label=_role_label(fact, deposit, "holder", "bên nhận đặt cọc"),
        secures_performance=purpose["stage"] == "thuc hien", value=value, unit=unit,
    )


def _claim_about_deposit(
    assertion: ExamFact, terms: _DepositTerms, payer_refused: bool,
) -> bool | None:
    cleaned = re.sub(r"^theo (?:blds|bo luat dan su)(?: nam)? 2015 ", "", assertion.normalized)
    claim = _DEPOSIT_CLAIM.fullmatch(cleaned)
    if not claim or _deposit_party(claim["actor"], terms.payer, terms.holder) != "holder":
        return None
    operator, remedy = claim["operator"], claim["remedy"]
    if _KEEP_DEPOSIT.fullmatch(remedy) and operator in {"duoc", "khong duoc"}:
        return payer_refused == (operator == "duoc")
    returned = _RETURN_DEPOSIT.fullmatch(remedy)
    if not returned or operator == "duoc":
        return None
    target = returned["value"]
    funds = ("tien coc", "tai san dat coc", "tien dat coc", "so tien dat coc")
    if target in funds or _EQUAL_PENALTY.fullmatch(target):
        if operator.startswith("chi "):
            return not payer_refused and target not in funds
        return payer_refused == (operator == "khong phai")

    is_total = target.startswith("tong cong ") or operator.startswith("chi ") or returned["verb"] == "tra"
    target = target.removeprefix("tong cong ")
    amount = _match_dong(assertion.original, target)
    if amount is None or operator == "khong phai":
        return None
    expected = 0 if payer_refused else terms.value * (2 if is_total else 1)
    return amount[0] == expected


def _deposit(facts: tuple[ExamFact, ...], assertion: ExamFact) -> CivilTest | None:
    settings = [(fact, data) for fact in facts if (data := _deposit_terms(fact))]
    if len(settings) != 1:
        return None
    setting, terms = settings[0]
    declined: set[str] = set()
    accepted: set[str] = set()
    for fact in facts:
        if fact is setting:
            continue
        cleaned = _DEFAULT_DEPOSIT_TERMS.sub("", fact.normalized).strip()
        if not cleaned:
            continue
        action = _REFUSAL.fullmatch(cleaned)
        if _DEPOSIT_EXCEPTION.search(cleaned) or not action:
            return None
        party = _deposit_party(action["actor"], terms.payer, terms.holder)
        if party is None or terms.secures_performance != (action["stage"] == "thuc hien"):
            return None
        (accepted if action["denied"] else declined).add(party)
    if len(declined) != 1 or declined & accepted:
        return None
    payer_refused = "payer" in declined
    conclusion = _claim_about_deposit(assertion, terms, payer_refused)
    if conclusion is None:
        return None
    amount = _format_dong(terms.value, terms.unit)
    if payer_refused:
        application = f"Vì {terms.payer_label} từ chối, {terms.holder_label} được giữ {amount} tiền cọc."
    else:
        total = _format_dong(terms.value * 2, terms.unit)
        application = (
            f"Vì {terms.holder_label} từ chối, bên này phải trả lại cho {terms.payer_label} "
            f"{amount} tiền cọc và trả thêm khoản tương đương {amount}, tổng cộng {total}."
        )
    return CivilTest(
        328, conclusion,
        "Nếu các bên không thỏa thuận cách xử lý khác, việc xử lý tài sản đặt cọc phụ thuộc vào bên "
        f"từ chối giao kết hoặc thực hiện hợp đồng được bảo đảm. {application}",
        "Nếu người nhận 1 triệu đồng tiền cọc tự từ chối ký hợp đồng được bảo đảm và hai bên "
        "không thỏa thuận khác, người nhận phải trả lại 1 triệu đồng tiền cọc và trả thêm 1 triệu đồng.",
        clause=2, additional_sources=((328, 1),),
    )


_REWARD_SAME_TIME = re.compile(
    r"\b(?:hoan thanh|xong) (?:cong viec |.{0,70}?hua thuong )?"
    r"(?:vao )?(?:cung (?:mot )?(?:thoi diem|luc)|dong thoi)\b"
)
_REWARD_FIRST = re.compile(
    r"\b(?:hoan thanh|xong) (?:cong viec )?(?:dau tien|truoc (?:nhung )?nguoi|som hon)\b"
)
_REWARD_EXCEPTION = re.compile(
    r"\b(?:cuoc thi|giai thuong rieng|nhieu cong viec|rut lai|khong (?:dap ung|dat|du) "
    r"(?:yeu cau|dieu kien)|khong hoan thanh|chua hoan thanh|khong cung luc|"
    r"chua dat|sai yeu cau|boi thuong|tung cong viec|nguoi (?:thu [a-z]+|con lai) hoan thanh sau|"
    r"cung mot ngay|cung ngay|phai hoan tra|phai chia thuong)\b"
)
_REWARD_CLAIMS = {
    "whole": re.compile(
        r"^(?:ben|nguoi) hua thuong (?P<denied>khong )?(?:phai )?tra(?: thuong)?"
        r" (?:tron|toan bo|day du) (?:so tien(?: da hua)?|phan thuong|khoan tien thuong) "
        r"cho (?:tung|moi) nguoi(?: hoan thanh)?$"
    ),
    "whole_by_recipient": re.compile(
        r"^(?:moi|tung) nguoi(?: hoan thanh)? (?P<denied>khong )?(?:deu )?duoc nhan "
        r"(?:tron|toan bo|day du) (?:phan thuong|so tien thuong)(?: da (?:hua|cong bo))?$"
    ),
    "equal": re.compile(
        r"^(?:phan thuong|tien thuong|khoan thuong) (?P<denied>khong )?"
        r"(?:phai |duoc )?(?:duoc )?chia deu(?: cho (?:tat ca (?:nhung )?|(?P<count>\d+|hai|ba|bon|nam|sau|bay|tam|chin) )?"
        r"(?:nhung )?nguoi(?: hoan thanh| do)?)?$"
    ),
    "first": re.compile(
        r"^(?P<denied>khong )?chi (?:co )?nguoi hoan thanh (?:dau tien|truoc tien) "
        r"(?:moi )?duoc nhan (?:phan )?thuong$"
    ),
    "contributions": re.compile(
        r"^(?:phan thuong|tien thuong|khoan thuong) (?P<denied>khong )?(?:phai |duoc )?"
        r"chia theo (?:muc|phan|ty le) dong gop (?:cua )?(?:moi|tung) nguoi$"
    ),
}
_REWARD_COUNT = re.compile(
    r"^(?:ca (?P<all>\d+|hai|ba|bon|nam|sau|bay|tam|chin)(?: nguoi)?|"
    r"(?P<number>\d+|hai|ba|bon|nam|sau|bay|tam|chin) nguoi) (?:deu )?(?:hoan thanh|xong)\b"
)
_REWARD_FRACTIONS = {2: "một nửa", 3: "một phần ba", 4: "một phần tư", 5: "một phần năm"}


def _reward_person_count(count: str) -> int:
    return int(count) if count.isdecimal() else _AGE_WORDS.index(count)


def _reward(facts: tuple[ExamFact, ...], assertion: str) -> CivilTest | None:
    condition, separator, claim = assertion.partition(" thi ")
    if separator:
        assertion = claim
    else:
        condition = ""
    claims = [(kind, match) for kind, pattern in _REWARD_CLAIMS.items() if (match := pattern.fullmatch(assertion))]
    if len(claims) != 1:
        return None
    kind, claim_match = claims[0]
    text = " ".join((*(fact.normalized for fact in facts), condition)).strip()
    if not re.search(r"\bcong viec (?:duoc )?hua thuong\b", text) or _REWARD_EXCEPTION.search(text):
        return None
    if re.search(r"\bkhong (?:thuc hien )?doc lap\b", text):
        return None
    independent = bool(re.search(r"\bdoc lap\b", text))
    collaborates = bool(re.search(r"\b(?:cong tac|phoi hop)\b", text))
    same_time = bool(_REWARD_SAME_TIME.search(text))
    first = bool(_REWARD_FIRST.search(text))
    if (same_time and first) or (independent and collaborates):
        return None

    finishers: set[int] = set()
    if independent and same_time:
        if kind == "contributions":
            return None
        clause, expected = 3, "equal"
        application = (
            "Trong tình huống này, những người làm độc lập và cùng hoàn thành đúng yêu cầu vào "
            "một thời điểm được chia đều một phần thưởng theo khoản 3 Điều 572. "
            "Tổng số tiền chi trả bằng mức tiền thưởng đã hứa. Nếu họ làm độc lập nhưng hoàn thành "
            "vào các thời điểm khác nhau, người hoàn thành đầu tiên nhận thưởng theo khoản 2. "
            "Nếu họ cùng cộng tác theo yêu cầu của người hứa thưởng thì khoản 4 quy định chia "
            "theo mức đóng góp của từng người."
        )
        finishers = {
            _reward_person_count(match["all"] or match["number"])
            for fact in (*[item.normalized for item in facts], condition.removeprefix("neu "))
            if _REWARD_SAME_TIME.search(fact) and (match := _REWARD_COUNT.match(fact))
        }
        if len(finishers) == 1 and (count := next(iter(finishers))) >= 2:
            share = _REWARD_FRACTIONS.get(count, f"1/{count}")
            application += f" Với {count} người đủ điều kiện hoàn thành cùng lúc, mỗi người nhận {share} phần thưởng."
        elif finishers:
            return None
        if claim_match.groupdict().get("count") and not finishers:
            return None
    elif independent and first:
        if kind == "contributions":
            return None
        clause, expected = 2, "first"
        application = "Khi mỗi người thực hiện độc lập và có một người hoàn thành đầu tiên, người đó được nhận thưởng."
    elif collaborates and "yeu cau cua nguoi hua thuong" in text and not same_time and not first:
        if kind != "contributions":
            return None
        clause, expected = 4, "contributions"
        application = "Khi nhiều người cùng cộng tác theo yêu cầu, mỗi người nhận một phần tương ứng với mức đóng góp."
    else:
        return None
    applies = kind == expected
    claimed_count = claim_match.groupdict().get("count")
    if applies and claimed_count:
        applies = finishers == {_reward_person_count(claimed_count)}
    conclusion = applies != bool(claim_match["denied"])
    return CivilTest(
        572, conclusion,
        "Người công khai hứa thưởng phải trả thưởng khi công việc được thực hiện theo yêu cầu. " + application,
        {
            2: "Hai người làm độc lập và hoàn thành đủ điều kiện. Người xong lúc 9 giờ được nhận thưởng nếu người còn lại xong lúc 10 giờ.",
            3: "Hai người làm độc lập và cùng hoàn thành đủ điều kiện vào lúc 9 giờ. Mỗi người nhận một nửa phần thưởng đã hứa.",
            4: "Nếu hai người cùng làm theo yêu cầu và góp lần lượt một phần tư và ba phần tư công việc, họ nhận các phần thưởng tương ứng.",
        }[clause],
        clause=clause,
        additional_sources=((570, 1), (572, 2), (572, 4)) if clause == 3 else ((570, 1),),
    )


def scenario_decisions(facts: tuple[ExamFact, ...], assertion: ExamFact) -> list[CivilTest]:
    """Return applicable rules, allowing the caller to decline ambiguous results."""
    return [
        decision for decision in (
            _legal_capacity(facts, assertion.normalized),
            _deposit(facts, assertion),
            _reward(facts, assertion.normalized),
        ) if decision is not None
    ]
