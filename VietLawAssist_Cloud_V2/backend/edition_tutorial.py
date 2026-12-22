"""Guidance and minimum coverage for questions about how to look up an edition.

This check does not resolve effective dates. A request about a specific law
or article stays on the dated retrieval and source verification path.
"""
from __future__ import annotations

import re

from ..data.text_norm import normalize_for_search


_METHOD = re.compile(
    r"\b(?:cach|huong dan|lam sao|the nao|nhu nao|tra cuu|kiem tra|moc nao|phan nao|"
    r"luu y|can ghi|can tra|tranh (?:nham|lay|ap dung)|cac buoc)\b"
)
_INSTRUMENT = re.compile(
    r"\b(?:van ban|vbqppl|nghi dinh|thong tu|nghi quyet|dieu luat|quy pham|dao luat)\b"
)
_EDITION = re.compile(
    r"\b(?:phien ban|ban cu|ban moi|hieu luc|hoi to|chuyen tiep)\b"
)
_SPECIFIC = re.compile(
    r"\b(?:dieu \d+|(?:luat|nghi dinh|thong tu|nghi quyet|van ban) (?:so )?\d+|"
    r"\d+ (?:19|20)\d{2} (?:qh\d+|nd cp|tt \w+)|blds|blhs|bltt(?:ds|hs)|bo luat|"
    r"van ban (?:thoa thuan|giao dich|uy quyen|di chuc|hop dong|cam ket)|"
    r"luat (?:dat dai|nha o|hon nhan|doanh nghiep|dau tu|giao thong|thuong mai))\b"
)

_METHOD_HINT = (
    "Đây là câu hỏi cách tra phiên bản. Ngày tra cứu không phải ngày xảy ra sự việc. "
    "Hướng dẫn ghi ngày sự kiện, xác định phạm vi áp dụng, tra ngày bắt đầu và hết hiệu lực "
    "của từng điều khoản, đối chiếu sửa đổi hoặc thay thế, kiểm tra chuyển tiếp và điều kiện hồi tố. "
    "Phân biệt ngày ban hành, ngày đăng, ngày đối chiếu kho với ngày có hiệu lực. "
    "Nếu thiếu ngày sự kiện, hỏi lại hoặc nêu giả định. Chỉ cách ghi tên, số hiệu, phiên bản, "
    "điều, khoản, điểm sau khi đối chiếu. Không tự gán một điều luật cho đề chỉ dựa vào ngày. "
    "Nếu cần minh họa, dùng văn bản giả định."
)

# Accept alternative classroom terms. Neither the calendar in the request
# envelope nor a bare list of instruments demonstrates the requested method.
_STEPS = (
    ("ngày sự kiện", r"(?:ngay|moc|luc|thoi (?:diem|gian)|khi) (?:cua )?(?:(?:hanh vi|su viec|su kien|vu viec|tinh huong|giao dich|quan he)|xay ra|phat sinh|thuc hien|giao ket)"),
    ("phạm vi áp dụng", r"pham vi|doi tuong ap dung|dia ban ap dung"),
    ("ngày bắt đầu hiệu lực", r"bat dau|ngay (?:co |phat sinh |di vao )?hieu luc|co hieu luc tu|thoi diem co hieu luc|tu (?:ngay|khi) nao"),
    ("ngày hết hiệu lực", r"(?:het|cham dut|ngung|ket thuc|mat) (?:co )?hieu luc|hieu luc den|den (?:ngay|khi) nao"),
    ("từng điều khoản", r"(?:tung|moi|cac) (?:dieu|khoan|diem|phan|quy dinh|quy pham)|dieu khoan|dieu luat|quy dinh cu the"),
    ("sửa đổi hoặc thay thế", r"sua doi|thay the|bo sung|bai bo|ban sua"),
    ("chuyển tiếp", r"chuyen tiep"),
    ("hồi tố", r"hoi to|(?:hieu luc|ap dung) (?:tro )?ve truoc"),
)
_IGNORES_EXCEPTION = re.compile(
    r"\b(?:bo qua|khong (?:can|phai) (?:xem|tra|kiem tra|xet|doi chieu))"
    r" .{0,55}?(?:chuyen tiep|hoi to|hieu luc|sua doi)\b"
)
_FIXED_CHOICE = re.compile(
    r"\b(?:luon|cu|chi|mac nhien|trong moi truong hop) (?:luon |phai )?"
    r"(?:dung|chon|ap dung|lay) (?:(?:van |phien )?ban|luat) (?:moi|cu|goc)\b"
)
_NAMED_CHOICE = re.compile(
    r"\b(?:ap dung|chon|tra cuu|chi dung|hieu luc(?: .{0,55}?)? la|trong truong hop nay)"
    r" (?:theo )?(?:luat|nghi dinh|nghi quyet|thong tu) (?:so )?\d+\b"
)


_APPLIED_ARTICLE = re.compile(
    r"\b(?:ap dung|chon|phai dung) (?:theo )?(?:khoan \d+ )?dieu \d+[a-z]?\b"
)
_DATE_ONLY = re.compile(
    r"\b(?:chi vi|cu (?:sau|tu)|sau ngay|truoc ngay|tu ngay|ngay nay|"
    r"moi (?:su kien|truong hop|hanh vi)|mac nhien|tu dong)\b"
)
_CAUTION = re.compile(
    r"\b(?:khong|chua|tranh|dung)(?: nen| the| duoc| can| du| co| co so| can cu|"
    r" de| mac nhien| tu dong| voi| tu y| ket luan| rang| phai){0,6} $"
)


def _date_inference(text: str) -> bool:
    """A date by itself cannot identify the rule governing an unnamed fact pattern."""
    for clause in re.split(r"[.!?;\n]+", text):
        normalized = normalize_for_search(clause)
        for match in _APPLIED_ARTICLE.finditer(normalized):
            before = normalized[:match.start()]
            if _CAUTION.search(before):
                continue
            if _DATE_ONLY.search(before[-120:] + " " + normalized[match.end():match.end() + 80]):
                return True
    return False


def edition_tutorial(question: str) -> bool:
    q = normalize_for_search(question)
    return bool(_METHOD.search(q) and _INSTRUMENT.search(q) and _EDITION.search(q)
                and not _SPECIFIC.search(q))


def edition_guidance(question: str) -> str:
    return _METHOD_HINT if edition_tutorial(question) else ""


def edition_issue(normalized_answer: str, *, text: str = "") -> str | None:
    """Review an already identified tutorial, without declaring any law in force."""
    if _date_inference(text or normalized_answer):
        return _METHOD_HINT
    if _IGNORES_EXCEPTION.search(normalized_answer) or _NAMED_CHOICE.search(normalized_answer):
        return _METHOD_HINT
    for match in _FIXED_CHOICE.finditer(normalized_answer):
        if not re.search(r"\b(?:khong|tranh|dung nen)(?: the| nen| duoc)? $", normalized_answer[:match.start()]):
            return _METHOD_HINT
    missing = [step for step, pattern in _STEPS if not re.search(rf"\b(?:{pattern})\b", normalized_answer)]
    if missing:
        return "Bổ sung cách kiểm tra " + ", ".join(missing) + ". " + _METHOD_HINT
    return None
