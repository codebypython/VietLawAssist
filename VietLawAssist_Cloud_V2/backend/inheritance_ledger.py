"""Read exact, rounded and total amounts from a Markdown inheritance ledger."""

from dataclasses import dataclass, field
from fractions import Fraction
import re
import unicodedata

from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search

_FACTORS = {
    "ty": 1_000_000_000, "ti": 1_000_000_000, "trieu": 1_000_000,
    "nghin": 1_000, "ngan": 1_000, "dong": 1, "d": 1, "vnd": 1,
}
_UNIT = r"tỷ|tỉ|triệu|nghìn|ngàn|vnđ|vnd|đồng|đ|₫"
CASH = re.compile(
    r"([+−-]?\d+(?:[.,\u00a0\u202f ]\d+)*(?:\s*/\s*\d+(?:[.,\u00a0\u202f ]\d+)*)?)"
    rf"(?:\s*({_UNIT})(?:\s+đồng)?)?", re.IGNORECASE,
)
_APPROX = re.compile(r"^(?:≈|~|xấp xỉ\b|khoảng\b|gần\b)\s*", re.IGNORECASE)


def parse_money_cell(cell: str, unit: str = "đồng") -> Fraction | None:
    match = CASH.fullmatch(cell.strip())
    if not match or len(match[1]) > 200:
        return None
    factor = _FACTORS.get(normalize_for_search(match[2] or unit), 1)

    def parse(part):
        part = part.strip().replace("−", "-")
        if re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{3})+,\d+", part):
            part = part.replace(".", "")
        elif re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+\.\d+", part):
            part = part.replace(",", "")
        elif re.fullmatch(r"[+-]?\d{1,3}(?P<sep>[.,\u00a0\u202f ])\d{3}(?:(?P=sep)\d{3})*", part) and (
            factor == 1 or len(re.findall(r"\D", part.lstrip("+-"))) > 1
        ):
            part = re.sub(r"[.,\s]", "", part)
        return Fraction(part.replace(",", "."))

    try:
        parts = match[1].split("/")
        value = parse(parts[0])
        return value * factor / parse(parts[1]) if len(parts) == 2 else value * factor
    except (ValueError, ZeroDivisionError):
        return None


_CASH_VALUE = (
    r"[+−-]?\d+(?:[.,\u00a0\u202f ]\d+)*(?:\s*/\s*\d+(?:[.,\u00a0\u202f ]\d+)*)?"
)
_CLAIM_TOTAL = re.compile(
    rf"(?im)(?:^|[.!?;]\s+)\s*(?:[-#*]+\s*)?(?:Bước\s+5[^:\n]*:\*{{0,2}}\s*)?"
    rf"(?:tổng\s+(?:phân bổ|chia|cộng|di sản ròng|"
    rf"số tiền (?:được )?(?:chia|phân bổ)(?: cho (?:các (?:bên|thừa kế)|(?:từng|mọi) người))?|"
    rf"(?:các )?phần (?:di sản )?(?:được |cùng )?(?:hưởng|chia|nhận))|"
    rf"toàn bộ các phần(?: di sản)? cộng lại)"
    rf"(?P<rounded>\s+làm tròn)?(?:\s+là|\s*[:=])?\s*"
    rf"(?:(?:≈|~|xấp xỉ\b|khoảng\b|gần\b)\s*)?"
    rf"(?P<cash>{_CASH_VALUE}\s*(?:{_UNIT})(?!\w))"
    rf"(?:\s*/\s*(?P<balance>{_CASH_VALUE}\s*(?:{_UNIT})(?!\w)))?"
)


def total_claims_match(text: str, exact: Fraction, rounded: int) -> bool:
    # Markdown emphasis can surround a total label or the amount itself.
    plain = re.sub(r"\*{1,3}|_{1,3}", "", text)
    for match in _CLAIM_TOTAL.finditer(plain):
        expected = rounded if match["rounded"] else exact
        if any(parse_money_cell(match[field]) != expected for field in ("cash", "balance") if match[field]):
            return False
    return True


def name_key(text: str) -> str:
    # Preserve accents in names. Tâm and Tầm can both be heirs.
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


@dataclass
class Share:
    exact: Fraction | None = None
    rounded: Fraction | None = None
    approximate: bool = False
    ratio: Fraction | None = None


@dataclass
class AllocationLedger:
    rows: dict[str, Share] = field(default_factory=dict)
    prose: str = ""
    valid: bool = True


_NAME_HEADERS = ("nguoi huong", "nguoi thua ke", "nguoi nhan", "nguoi hoac to chuc", "ho ten", "ten nguoi")
_TOTAL = re.compile(r"tong(?: cong| phan bo| chia| di san)?$")


def _cash_column(cell: str) -> bool:
    return cell.startswith((
        "so tien", "gia tri", "tien nhan", "phan bo", "phan huong", "phan nhan", "phan duoc nhan", "phan di san",
    ))


def allocation_ledger(text: str) -> AllocationLedger:
    ledger = AllocationLedger()
    prose: list[str] = []
    name_col, ratio_col = None, None
    money_cols = []
    table_width = 0
    for line in text.splitlines():
        trimmed = line.strip().strip("|")
        cells = [cell.strip(" \t*'“”\x60").replace(r"\|", "|") for cell in re.split(r"(?<!\\)\|", trimmed)]
        if len(cells) < 2:
            name_col = None
            prose.append(line)
            continue
        norm = [normalize_for_search(cell) for cell in cells]
        names = [i for i, cell in enumerate(norm) if cell.startswith(_NAME_HEADERS)]
        if names:
            name_col = None
            money_cols = [(i, "lam tron" in cell, next((
                match[0] for match in re.finditer(rf"(?<!\w)(?:{_UNIT})(?!\w)", cells[i], re.IGNORECASE)
            ), "đồng")) for i, cell in enumerate(norm) if _cash_column(cell)]
            if not money_cols:
                prose.append(line)
                continue
            ratios = [i for i, cell in enumerate(norm) if cell.startswith("ty le")]
            if (len(names) != 1 or len(ratios) > 1
                    or len({round_col for _, round_col, _ in money_cols}) != len(money_cols)):
                return AllocationLedger(valid=False)
            name_col, ratio_col = names[0], (ratios[0] if ratios else None)
            table_width = len(cells)
            continue
        if name_col is None:
            prose.append(line)
            continue
        if all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
            continue
        if len(cells) != table_width:
            return AllocationLedger(valid=False)
        title = norm[name_col]
        name = "" if _TOTAL.fullmatch(title) else name_key(cells[name_col])
        if not title or name in ledger.rows:
            return AllocationLedger(valid=False)
        share = Share()
        for column, is_rounded, unit in money_cols:
            raw = cells[column]
            approximation = _APPROX.match(raw)
            value = parse_money_cell(raw[approximation.end():] if approximation else raw, unit)
            rounded = is_rounded or approximation is not None
            if value is None or value < 0 or (rounded and (value.denominator != 1 or share.rounded is not None)):
                return AllocationLedger(valid=False)
            if rounded:
                share.rounded = value
                share.approximate = approximation is not None
            else:
                share.exact = value
        if ratio_col is not None and (name or cells[ratio_col]):
            ratio = cells[ratio_col].replace(" ", "")
            if not re.fullmatch(r"(?:\d{1,30}/\d{1,30}|\d{1,30}(?:[.,]\d{1,30})?%?)", ratio):
                return AllocationLedger(valid=False)
            try:
                share.ratio = Fraction(ratio[:-1].replace(",", ".")) / 100 if ratio.endswith("%") else Fraction(ratio)
            except (ValueError, ZeroDivisionError):
                return AllocationLedger(valid=False)
            if not 0 <= share.ratio <= 1:
                return AllocationLedger(valid=False)
        ledger.rows[name] = share
    ledger.prose = "\n".join(prose)
    return ledger
