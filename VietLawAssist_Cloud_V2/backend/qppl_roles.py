"""Explain the permission to combine two estate roles in Article 657(1)."""
from __future__ import annotations

import re
import unicodedata


_CONCURRENT_ROLES = re.compile(
    r"Người phân chia di sản có thể đồng thời là người quản lý di sản "
    r"được chỉ định trong di chúc hoặc được những người thừa kế (?:thoả|thỏa) thuận cử ra\.",
    re.IGNORECASE,
)


def concurrent_role_sections(text: str) -> tuple[str, str, str] | None:
    """Return three sections only for the complete verified provision."""
    provision = " ".join(unicodedata.normalize("NFC", text).split())
    if not _CONCURRENT_ROLES.fullmatch(provision):
        return None
    return (
        "Khi xác định người phân chia di sản và có căn cứ chỉ định người quản lý di sản "
        "trong di chúc hoặc có thỏa thuận cử người đó của những người thừa kế",
        "Phân chia di sản và quản lý di sản là hai vai trò riêng. Người phân chia di sản "
        "có thể kiêm vai trò người quản lý di sản nếu việc xác định người quản lý dựa vào "
        "một trong hai căn cứ trên. Việc kiêm nhiệm mang tính tùy nghi.",
        "Khoản này không quy định chế tài trực tiếp.",
    )


_ROLE = r"nguoi (?:quan ly|phan chia)(?: di san)?"
_COMBINATION = rf"(?:{_ROLE} (?:kiem(?: nhiem)?|dong thoi la) (?:vai tro (?:cua )?)?{_ROLE}|hai vai tro (?:thuoc ve|do) (?:cung )?mot nguoi(?: dam nhiem)?)"
_CONDITIONS = rf"(?:dieu kien|can cu) (?:de |cho phep ){_COMBINATION}"
_DISTINCTION = rf"(?:ranh gioi|su khac nhau) giua {_ROLE} (?:voi|va) {_ROLE}"
_ROLE_SCOPE = re.compile(
    rf"(?:(?:can |hay )?(?:neu|chi ro|lam ro|xac dinh|giai thich) )?"
    rf"(?:{_CONDITIONS}|{_DISTINCTION}(?: (?:va|cung) {_CONDITIONS})?)"
)
_SCOPE_REFERENCE = r"khoan 1 dieu 657 (?:blds|bo luat dan su)(?: (?:nam )?2015)?"
_STRUCTURE = re.compile(
    rf"(?:hay )?phan tich (?:dung )?(?:pham vi )?(?:{_SCOPE_REFERENCE}|khoan 1|khoan nay) "
    r"theo (?:ba|3) bo phan (?:cua )?quy pham(?: phap luat)?"
)
_INTRODUCTION = re.compile(rf"{_SCOPE_REFERENCE}(?: quy dinh ve {_ROLE})?")


def role_scope_only(query: str) -> bool:
    """Accept a complete structure request with optional role-specific questions."""
    from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search

    lines = [normalize_for_search(s) for s in re.split(r"[.;?!\n]", query) if s.strip()]
    return (len(lines) <= 4 and any(_STRUCTURE.fullmatch(s) for s in lines)
            and all(_STRUCTURE.fullmatch(s) or _INTRODUCTION.fullmatch(s) or _ROLE_SCOPE.fullmatch(s)
                    for s in lines))
