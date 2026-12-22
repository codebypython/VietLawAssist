"""Check high-confidence contradictions in study answers about Civil Code deposits."""
from dataclasses import dataclass
from decimal import Decimal
import re

from ..data.text_norm import normalize_for_search, normalize_nfc
from .tf_obligations import _DONG_MENTION, _dong


_GUIDANCE = (
    "Đối chiếu khoản 1 và khoản 2 Điều 328 BLDS 2015 nếu có trong nguồn áp dụng. "
    "Trong ví dụ, ghi rõ ai giao cọc, ai nhận cọc, giá trị cọc và ai từ chối giao kết "
    "hoặc thực hiện hợp đồng được bảo đảm. Khi bên nhận từ chối và không có thỏa thuận "
    "khác, tách phần trả lại toàn bộ tài sản đặt cọc và khoản tiền tương đương giá trị "
    "tài sản đặt cọc. Nếu cọc bằng tiền thì tổng hai khoản bằng hai lần số tiền cọc. "
    "Đối chiếu lại từng con số, vai trò và điều kiện trong ví dụ với quy tắc vừa nêu."
)
_ISSUE = (
    "Ví dụ hoặc lời kết về đặt cọc mâu thuẫn với quy tắc áp dụng. Khi bên nhận cọc từ chối "
    "giao kết hoặc thực hiện hợp đồng được bảo đảm và không có thỏa thuận khác, bên nhận "
    "phải hoàn tài sản đặt cọc cho bên đặt và trả thêm một khoản tiền tương đương giá trị. "
    "Giữ nguyên dữ kiện, kiểm lại vai trò, tiền gốc, khoản thêm và tổng tiền. Nếu đề thiếu "
    "dữ kiện hoặc nêu thỏa thuận khác, ghi rõ điều kiện và phạm vi kết luận."
)
_TOPIC = re.compile(r"\b(?:dat coc|tien coc|tai san coc|nhan coc)\b")
_HOLDER = r"(?:ben|nguoi) (?:da )?nhan(?: (?:tien )?(?:dat )?coc)?"
_PAYER = r"(?:ben|nguoi) (?:da )?dat(?: coc)?"
_REFUSAL = r"tu choi (?:viec )?(?:den )?(?:ky(?: ket)?|giao ket|thuc hien)\b"
_HOLDER_REFUSAL = re.compile(rf"\b{_HOLDER}(?: da| lai| don phuong)? {_REFUSAL}")
_DEFAULT = re.compile(
    r"\b(?:khong|chua) (?:co )?thoa thuan (?:xu ly |cach xu ly )?khac\b"
    r"|\b(?:tru|ngoai) (?:truong hop |khi )?(?:(?:hai|cac) ben )?co thoa thuan khac\b"
)
_ALTERNATE = re.compile(
    r"\b(?:(?:hai|cac) ben (?:da |lai )?(?:co |da co )?thoa thuan"
    r"|(?:(?:ben|nguoi) (?:dat|nhan)(?: dat)? coc )co thoa thuan)"
    r" (?:khac\b|chi hoan\b|chi tra\b|rieng\b)"
)
_EXCEPTION_IF = re.compile(
    r"^(?:(?:chi )?neu|khi|truong hop) (?:(?:hai|cac) ben )?"
    r"(?:co )?thoa thuan (?:khac|rieng)\b"
)
_IMPROPER_EXCEPTION = re.compile(
    r"\b(?:chi )?(?:neu|khi|voi dieu kien) (?:(?:hai|cac) ben )?co thoa thuan khac\b"
)
_SECTION = re.compile(
    r"(?iu:\b(?:ví dụ|minh họa)(?:[ \t]+(?:giả định|khác|thứ[ \t]+\w+|\d+))?[ \t]*[:,.])"
    r"|(?im:^[ \t]*#{1,6}[ \t]+(?:Ví dụ|Minh họa)\b[^:\r\n]*(?::|$))"
    r"|(?im:^[ \t#]*(?:Ví dụ|Minh họa)(?:[ \t]+\d+)?[ \t]*(?=\r?$))"
    r"|(?im:^[ \t#]*(?:Kết luận|Căn cứ đối chiếu)\b)"
)
_SKIP_BLOCK = re.compile(r"^(?:vi du |minh hoa )?(?:sai\b|khong dung\b|phan vi du\b)")
_BOUNDARY = re.compile(r"(?<!\d)[.!?](?=\s|$)|[.!?](?!\d)(?=\s|$)|[;\n]+")
_PREFIXES = (
    r"(?:(?:theo (?:khoan \d+ )?dieu 328(?:(?: bo luat dan su| blds)(?: nam)? \d{4})?)"
    r"|(?:gia dinh|gia su|sau do|sau khi nhan coc|neu|khi|tiep do|ket qua|do do|vi vay|"
    r"vi the|trong truong hop nay|luc nay|trai lai|nguoc lai|dong thoi|"
    r"nhu vay|ket luan)) "
)
_PREFIX = re.compile(rf"^{_PREFIXES}")
_ACTOR = rf"(?:{_HOLDER}|{_PAYER}|[a-z]+(?: [a-z]+){{0,3}}?)"
_MONEY = r"(?P<amount>vlamoney\d+x)"
_FUND_LABEL = r"(?:mot )?(?:khoan )?(?:tien )?(?:dat )?coc"
_TO_HOLDER = r"(?:(?:cho|voi) )"
_DEPOSIT = r"(?:dat coc|(?:giao|chuyen|dua|nop))"
_TRANSFER = re.compile(
    rf"^(?P<payer>{_ACTOR}) (?:da )?(?P<verb>{_DEPOSIT})(?: (?P<label>{_FUND_LABEL}))? "
    rf"(?:{_TO_HOLDER}(?P<early>{_ACTOR})(?: (?P<measure>(?:mot )?(?:khoan )?tien(?: la)?))? {_MONEY}(?: (?P<after_early>{_FUND_LABEL}))?"
    rf"|{_MONEY.replace('amount', 'other')}(?: (?P<after>{_FUND_LABEL}))? {_TO_HOLDER}(?P<late>{_ACTOR}))"
    r"(?= (?:de|nham|trong|nhung|va|sau|tien|ma)\b|$)"
)
_GENERIC_DEPOSIT = re.compile(
    rf"\b(?:dat coc|nhan coc|so tien coc la|khoan dat coc la) {_MONEY}\b"
)
_REFUSAL_CLAUSE = re.compile(
    rf"^(?P<actor>{_ACTOR}) (?:da |lai |sau do |don phuong )?"
    rf"(?P<negated>khong |chua |khong he )?{_REFUSAL}(?! (?:phu luc|huy|pha bo|bien ban)\b)"
)
_OUTCOME = re.compile(
    r"\b(?P<verb>tra them|hoan tra|hoan lai|tra lai|(?:duoc |co quyen )?nhan lai|"
    r"giu lai|giu|hoan|tra|nop them|chi boi thuong|boi thuong|tong cong|tong so tien|"
    r"tong(?: la)?|ca hai khoan(?: la)?|cong them)\b"
)
# An explicit payee does not replace a subject already attached to the sentence.
_DEMAND = re.compile(rf"^.*?\b(?:yeu cau|de nghi|de buoc) (?P<name>{_ACTOR}) (?=(?:phai |hoan |tra |giu ))")
_FIRST_ACTION_PREFIX = re.compile(r"^(?P<part>.*?)(?:\bchi\b|\bphai\b|\bcan\b|\bduoc\b|\bse\b|\bkhong\b|\bco nghia vu\b|$)")
_MONEY_TOKEN = re.compile(r"\bvlamoney(\d+)x\b")
_PRINCIPAL_WORDS = re.compile(r"\b(?:tien (?:dat )?coc|tai san (?:dat )?coc|(?:tien|coc) goc|khoan coc)\b")
_EXTRA_WORDS = re.compile(r"\b(?:tuong duong|bang gia tri|phat coc|khoan them|khoan phat)\b")
_ONLY = re.compile(r"\b(?:chi(?: can| phai)?|duy nhat|khong (?:can|phai) tra them)\b")
_CLAIM_NEGATED = re.compile(r"\b(?:khong|chua) (?:phai|can|duoc|[a-z]+)? ?$")
_LIMIT_REFUTED = re.compile(r"\b(?:khong (?:the|duoc) chi|khong chi|khong dung khi|sai khi|bac bo)\b")
_QUESTION_REFUTATION = re.compile(r"\b(?:co (?:phai|the)|lieu|dung khong|hay khong)\b")
_OTHER_OBLIGATION = re.compile(
    r"\b(?:tien thue|tien mua|tien ve|tien lai|phi dich vu|phi van chuyen|no goc)\b"
)
_ABSTRACT_EXTRA = re.compile(
    r"\b(?:va|kem|cung|cong(?: voi)?) (?:tra them )?(?:voi )?(?:mot )?khoan(?: tien)? "
    r"(?:them |phat coc )?(?:co gia tri )?(?:tuong duong|bang)\b"
)


@dataclass(frozen=True)
class _Context:
    payer: str | None = None
    holder: str | None = None
    stake: Decimal | None = None
    holder_refuses: bool = False
    default_terms: bool = False
    alternative_terms: bool = False


def _prepare(text: str) -> tuple[list[str], list[Decimal]]:
    values: list[Decimal] = []

    def replace_amount(match: re.Match) -> str:
        amount = _dong(match[0])
        if amount is None:
            return match[0]
        values.append(amount[0])
        return f" vlamoney{len(values) - 1}x "

    anonymized = _DONG_MENTION.sub(replace_amount, text.replace("*", ""))
    clauses = []
    for piece in _BOUNDARY.split(anonymized):
        opening, comma, remainder = piece.partition(",")
        if comma and re.match(r"^(?:gia su )?de (?:bao dam|dam bao)\b", normalize_for_search(opening)):
            piece = remainder
        if normalized := normalize_for_search(piece):
            clauses.append(normalized)
    return clauses, values


def _without_prefixes(text: str) -> str:
    while prefix := _PREFIX.match(text):
        text = text[prefix.end():]
    return text


def _money_values(text: str, money: list[Decimal]) -> list[Decimal]:
    return [
        money[index] for match in _MONEY_TOKEN.finditer(text)
        if (index := int(match[1])) < len(money)
    ]


def _role(actor: str, payer: str | None, holder: str | None) -> str | None:
    if (actor and actor == payer) or re.fullmatch(_PAYER, actor):
        return "payer"
    if (actor and actor == holder) or re.fullmatch(_HOLDER, actor):
        return "holder"
    return None


def _context(clauses: list[str], money: list[Decimal], default: bool) -> _Context:
    # Multiple plausible transfers or opposing refusals make attribution ambiguous.
    transfers = []
    for text in clauses:
        if match := _TRANSFER.match(_without_prefixes(text)):
            label = match["early"] or match["late"]
            amounts = _money_values(match["amount"] or match["other"], money)
            if amounts and label != match["payer"] and (
                match["verb"] == "dat coc" or match["label"] or match["after"] or match["after_early"]
            ):
                transfers.append((match["payer"], label, amounts[0]))
    payer, holder, stake = None, None, None
    if len(set(transfers)) == 1:
        payer, holder, stake = transfers[0]
    if not transfers:
        generic = {
            amounts[0] for text in clauses
            if (match := _GENERIC_DEPOSIT.search(text)) and (amounts := _money_values(match["amount"], money))
        }
        if len(generic) == 1:
            stake = generic.pop()
    declined = set()
    denied = set()
    for text in clauses:
        if match := _REFUSAL_CLAUSE.match(_without_prefixes(text)):
            if role := _role(match["actor"], payer, holder):
                (denied if match["negated"] else declined).add(role)
    affirmative = any(_DEFAULT.search(text) for text in clauses)
    alternative = any(_ALTERNATE.search(text) and not _DEFAULT.search(text) for text in clauses)
    return _Context(
        payer, holder, stake, declined == {"holder"} and "holder" not in denied,
        affirmative or default, alternative,
    )


def _outcome_actor(text: str, first: re.Match, setting: _Context) -> str | None:
    lead = text[:first.start()].strip()
    if requested := _DEMAND.search(lead + " " + first[0] + " "):
        return _role(requested["name"], setting.payer, setting.holder)
    if not lead or lead in {"phai", "can", "chi can", "khong phai", "se", "chi", "chi phai", "khong can"}:
        return "holder"
    actor = _FIRST_ACTION_PREFIX.match(lead)["part"].strip()
    if actor in {"ho", "ben nay"}:
        return "holder"
    return _role(actor, setting.payer, setting.holder)


def _contradicts(text: str, money: list[Decimal], setting: _Context) -> bool:
    clean = _without_prefixes(text)
    if refusal := _REFUSAL_CLAUSE.match(clean):
        if refusal["negated"] or _role(refusal["actor"], setting.payer, setting.holder) != "holder":
            return False
        _, separator, clean = clean.partition(" thi ")
        if not separator:
            return False
    if _SKIP_BLOCK.search(clean) or _QUESTION_REFUTATION.search(clean):
        return False
    if _LIMIT_REFUTED.search(clean):
        _, conjunction, corrected = clean.partition(" ma con ")
        if not conjunction:
            return False
        clean = corrected
    if _EXCEPTION_IF.search(clean) or _ALTERNATE.search(clean) and not _DEFAULT.search(clean):
        return False
    actions = list(_OUTCOME.finditer(clean))
    if not actions:
        return False
    role = _outcome_actor(clean, actions[0], setting)
    if role == "payer" and re.fullmatch(r"(?:duoc |co quyen )?nhan lai", actions[0][0]):
        role = "holder"  # Passive wording from the payer's side.
    if role is None:
        return False

    stake = setting.stake
    sole_payment = bool(_ONLY.search(clean) and not _CLAIM_NEGATED.search(clean[:actions[0].start()]))
    for index, action in enumerate(actions):
        previous = clean[:action.start()] if index == 0 else clean[actions[index - 1].end():action.start()]
        next_start = actions[index + 1].start() if index + 1 < len(actions) else len(clean)
        details = clean[action.end():next_start]
        if _OTHER_OBLIGATION.search(details) and not _PRINCIPAL_WORDS.search(details):
            continue
        values = _money_values(details, money)
        verb = action["verb"]
        if verb in {"giu", "giu lai"} and (_PRINCIPAL_WORDS.search(details) or values):
            if role == "holder" and not _CLAIM_NEGATED.search(previous):
                return True
        if verb.startswith(("giu", "tong", "ca hai")):
            if role == "holder" and verb.startswith(("tong", "ca hai")) and stake and values and values[0] != stake * 2:
                return True
            continue

        is_extra = "them" in verb or verb.endswith("boi thuong")
        is_principal = bool(re.search(r"\b(?:hoan|tra lai|nhan lai)\b", verb) or _PRINCIPAL_WORDS.search(details))
        mixed = bool(_ABSTRACT_EXTRA.search(details) or (is_principal and _EXTRA_WORDS.search(details)))
        mentions_payment = is_principal or is_extra or bool(values)
        if role == "payer" and mentions_payment:
            return True
        if role == "holder" and _CLAIM_NEGATED.search(previous) and mentions_payment:
            return True
        if role == "holder" and is_extra and _IMPROPER_EXCEPTION.search(details):
            return True
        if is_principal and mixed and _IMPROPER_EXCEPTION.search(details):
            return True

        if not stake or not values:
            continue
        if is_extra or is_principal:
            if values[0] != stake:
                return True
            if mixed and len(values) > 1 and values[1] != stake:
                return True
        elif sole_payment and values[0] != stake * 2:
            return True
        elif len(values) == 2 and mixed and any(value != stake for value in values):
            return True

    return (
        sole_payment
        and not any("them" in action[0] for action in actions)
        and not _ABSTRACT_EXTRA.search(clean)
        and not _OTHER_OBLIGATION.search(clean)
        and not re.search(r"\b(?:tong|hai khoan|ca hai)\b", clean)
        and bool(re.search(r"\b(?:hoan|tra lai)\b", clean) or _PRINCIPAL_WORDS.search(clean))
    )


def deposit_guidance(question: str) -> str | None:
    """Give the model the relevant consistency checks for a deposit study question."""
    topic = normalize_for_search(question)
    if not _TOPIC.search(topic):
        return None
    if _HOLDER_REFUSAL.search(topic):
        return _GUIDANCE
    clauses, money = _prepare(question)
    if _context(clauses, money, default=False).holder_refuses:
        return _GUIDANCE
    return None


def deposit_issue(question: str, answer: str) -> str | None:
    """Return a repair reason for a confirmed contradiction under the default terms."""
    if deposit_guidance(question) is None:
        return None
    question_clauses, question_money = _prepare(question)
    prior = _context(question_clauses, question_money, default=False)
    general_default = prior.default_terms and not prior.alternative_terms
    for index, section in enumerate(_SECTION.split(normalize_nfc(answer).replace("*", ""))):
        clauses, money = _prepare(section)
        if not clauses or _SKIP_BLOCK.search(clauses[0]):
            continue
        setting = _context(clauses, money, default=general_default)
        if index == 0 and not setting.holder_refuses and not setting.stake and prior.holder_refuses:
            setting = prior
        if not (setting.holder_refuses and setting.default_terms) or setting.alternative_terms:
            continue
        if any(_contradicts(clause, money, setting) for clause in clauses):
            return _ISSUE
    return None
