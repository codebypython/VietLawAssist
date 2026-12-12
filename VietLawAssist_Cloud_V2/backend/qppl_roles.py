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
