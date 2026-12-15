"""Extract unambiguous roles from bounded civil-law relationship exercises."""

from dataclasses import dataclass
import re

from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search


_PERSON = r"[A-ZÀ-ỸĐ][^\W\d_]*(?:\s+[A-ZÀ-ỸĐ][^\W\d_]*){0,2}"
_NUMBER_WORD = r"(?:không|một|hai|ba|bốn|tư|năm|lăm|sáu|bảy|tám|chín|mười|mươi|mốt|trăm|lẻ|linh)"
_SCALE = r"(?:tỷ|tỉ|triệu|nghìn|ngàn)"
_MONEY = (
    rf"(?:\d+(?:[.,]\d+)*\s*(?:{_SCALE}(?:\s+(?:đồng|VNĐ))?|đồng|VNĐ)"
    rf"|{_NUMBER_WORD}(?:\s+{_NUMBER_WORD})*\s+{_SCALE}(?:\s+(?:đồng|VNĐ))?)"
)
_FUTURE_OR_UNCERTAIN = re.compile(r"\b(?:du dinh|du kien|gia su|nghi rang|cho rang|chua ro|tranh chap)\b")
_MISTAKE = re.compile(
    rf"^(?P<sender>[^.!?,;\n]{{2,64}}?)\s+(?:đã\s+)?chuyển\s+nhầm\s+(?P<amount>{_MONEY})"
    rf"\s+(?:vào tài khoản của|tới|đến|cho)\s+"
    rf"(?:(?:cựu thủ quỹ|thủ quỹ cũ)\s+)?(?P<recipient>{_PERSON})(?=[.!?;\n]|\s*$)"
)
_AUTHORIZATION = re.compile(
    rf"^(?P<principal>{_PERSON})\s+(?i:(?:ủy|uỷ) quyền hợp lệ cho)"
    rf"\s+(?P<representative>{_PERSON})\s+(?i:mua)\s+(?P<asset>[^.!?,;\n]{{2,70}}?)"
    r"(?=\s+(?i:trong|với|theo)\b|[.!?,;\n]|\s*$)"
)
_LOAN = re.compile(
    rf"^(?P<borrower>{_PERSON})\s+(?i:vay)\s+(?i:tiền\s+)?(?P<lender>{_PERSON})"
    rf"(?:\s+(?P<principal>{_MONEY}))?(?=[.!?;\n]|\s*$)"
)
_GUARANTEE = re.compile(
    rf"(?P<guarantor>{_PERSON})\s+(?i:cam kết với)\s+(?P<lender>{_PERSON})"
    rf"\s+(?i:trả thay|thanh toán thay)\s+(?i:trong phạm vi|tối đa|không quá)\s+(?P<cap>{_MONEY})"
    rf"\s+(?i:khi)\s+(?P<borrower>{_PERSON})\s+(?i:đến hạn mà không trả(?: nợ)?)(?=[.!?;\n]|\s*$)"
)
_DEPOSIT = re.compile(
    r"^(?P<sender>[^.!?;\d]{1,40}?)\s+giao\s+(?P<asset>[^.!?,;\n]{2,60}?)\s+cho\s+"
    r"(?P<keeper>[^.!?,;\n]{2,80}?)\s+(?:để\s+)?gửi\s+giữ\b", re.I
)


@dataclass(frozen=True)
class MistakenTransfer:
    sender: str
    recipient: str
    amount: str


@dataclass(frozen=True)
class RepresentedSale:
    principal: str
    representative: str
    asset: str
    seller: str


@dataclass(frozen=True)
class LimitedGuarantee:
    borrower: str
    lender: str
    guarantor: str
    cap: str
    principal: str | None


def same_party(first: str, second: str) -> bool:
    return normalize_for_search(first) == normalize_for_search(second)


def mistaken_transfer(facts: str) -> MistakenTransfer | None:
    match = _MISTAKE.match(facts)
    if not match or same_party(match["sender"], match["recipient"]):
        return None
    if re.search(r"\b(?:chua|khong|se) (?:thuc su )?$", normalize_for_search(match["sender"])):
        return None
    tail = normalize_for_search(facts[match.end():])
    recipient = re.escape(normalize_for_search(match["recipient"]))
    if not re.fullmatch(
        rf"{recipient} (?:da )?nhan(?: (?:duoc )?(?:khoan )?tien)? (?:va )?"
        r"khong co can cu(?: phap luat)?(?: de)? huong(?: (?:khoan )?tien)?",
        tail,
    ):
        return None
    if _FUTURE_OR_UNCERTAIN.search(normalize_for_search(match["sender"])):
        return None
    return MistakenTransfer(match["sender"], match["recipient"], match["amount"])


def represented_sale(facts: str) -> RepresentedSale | None:
    match = _AUTHORIZATION.match(facts)
    norm = normalize_for_search(facts)
    if (not match or same_party(match["principal"], match["representative"])
            or _FUTURE_OR_UNCERTAIN.search(norm) or re.search(
                r"\b(?:vuot pham vi|ngoai pham vi|vo hieu|het han|tu ky voi minh|hai ben deu uy quyen)\b", norm
            )):
        return None
    actor = re.escape(match["representative"])
    transaction = re.search(
        rf"(?:[.!?;]\s*){actor}\s+(?:đã\s+)?(?:giao kết|ký(?: kết)? hợp đồng)\s+"
        r"đúng\s+phạm\s+vi(?:\s+(?:đại diện|(?:ủy|uỷ) quyền))?"
        r"\s+với\s+(?P<seller>[^.!?,;\n]{2,70})(?=[.!?;]|\s*$)",
        facts[match.end():],
        re.I,
    )
    if not transaction or not re.fullmatch(r"[\s.!?;]*", facts[match.end() + transaction.end():]):
        return None
    seller = transaction["seller"]
    if any(same_party(seller, match[key]) for key in ("principal", "representative")):
        return None
    return RepresentedSale(match["principal"], match["representative"], match["asset"], seller)


def limited_guarantee(facts: str) -> LimitedGuarantee | None:
    loan = _LOAN.match(facts)
    if not loan:
        return None
    clause = _GUARANTEE.fullmatch(facts[loan.end():].strip(" .!?;\n"))
    if not clause or not all(same_party(loan[key], clause[key]) for key in ("borrower", "lender")):
        return None
    if len({normalize_for_search(clause[key]) for key in ("borrower", "lender", "guarantor")}) != 3:
        return None
    return LimitedGuarantee(loan["borrower"], loan["lender"], clause["guarantor"], clause["cap"], loan["principal"])


def paid_safekeeping(facts: str) -> re.Match[str] | None:
    match = _DEPOSIT.match(facts)
    if not match:
        return None
    prefix = normalize_for_search(match["sender"])
    tail = normalize_for_search(facts[match.end():])
    if _FUTURE_OR_UNCERTAIN.search(prefix) or re.search(r"\b(?:chua|khong|se)\b", prefix):
        return None
    if not re.search(r"\b(?:theo (?:gia|muc tien cong)|tra tien cong)\b", tail):
        return None
    if not re.search(r"\b(?:thoa thuan|da thong nhat)\b", tail):
        return None
    return match
