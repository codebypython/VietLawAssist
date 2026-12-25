"""Deterministic numeric-bracket anchors for BLHS property crimes (Arts. 173, 174, 175) & civil loans."""

from __future__ import annotations

import re
from typing import Optional, Sequence

_AMOUNT_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(tỷ|tỉ|triệu|trieu|ty|ti)\b",
    re.IGNORECASE,
)

_RAW_VND_RE = re.compile(
    r"\b(\d{1,3}(?:[.,]\d{3}){2,})\s*(?:đồng|dong|vnđ|vnd)?\b",
    re.IGNORECASE,
)

_CRIME_175_RE = re.compile(
    r"\b(?:điều\s*175|lạm\s+dụng\s+tín\s+nhiệm\s+chiếm\s+đoạt|bỏ\s+trốn\s+chiếm\s+đoạt|"
    r"vay[^.?\n]{0,80}(?:bỏ\s+trốn|chiếm\s+đoạt|không\s+chịu\s+trả))\b",
    re.IGNORECASE,
)
_CRIME_174_RE = re.compile(r"\b(?:điều\s*174|lừa\s+đảo\s+chiếm\s+đoạt)\b", re.IGNORECASE)
_CRIME_173_RE = re.compile(r"\b(?:điều\s*173|trộm\s+cắp\s+tài\s+sản)\b", re.IGNORECASE)
_LOAN_CIVIL_RE = re.compile(
    r"\b(?:giấy\s+tay|viết\s+tay|không\s+công\s+chứng|công\s+chứng|hợp\s+đồng\s+vay|vay\s+tiền|mượn)\b",
    re.IGNORECASE,
)


def extract_vnd_amount(text: str) -> Optional[int]:
    """Extract the primary monetary amount in VND from Vietnamese text."""
    if not text:
        return None
    matches: list[int] = []
    for m in _AMOUNT_RE.finditer(text):
        num_str = m.group(1).replace(",", ".")
        try:
            val = float(num_str)
        except ValueError:
            continue
        unit = m.group(2).lower()
        mult = 1_000_000_000 if unit in ("tỷ", "tỉ", "ty", "ti") else 1_000_000
        matches.append(int(round(val * mult)))
    for m in _RAW_VND_RE.finditer(text):
        digits = re.sub(r"[.,]", "", m.group(1))
        if digits.isdigit():
            matches.append(int(digits))
    if not matches:
        return None
    # Prefer the largest relevant asset/loan amount
    return max(matches)


def _format_vnd(amount: int) -> str:
    return f"{amount:,}".replace(",", ".")


def build_property_crime_bracket_anchor(
    query: str,
    evidence_ids: Sequence[str] = (),
) -> Optional[str]:
    """Build deterministic statutory bracket guidance for BLHS Arts. 173/174/175."""
    q = query or ""
    amount = extract_vnd_amount(q)
    if amount is None or amount <= 0:
        return None

    ev_set = set(evidence_ids or ())
    lines: list[str] = []

    if _CRIME_175_RE.search(q) or (
        "BLHS2015_D175" in ev_set
        and re.search(r"\b(?:175|tội|đi\s+tù|hình\s+sự|chiếm\s+đoạt|bỏ\s+trốn|lạm\s+dụng\s+tín\s+nhiệm)\b", q, re.IGNORECASE)
    ):
        if 4_000_000 <= amount < 50_000_000:
            bracket = (
                "Khoản 1 Điều 175 BLHS 2015 (tài sản trị giá từ 4.000.000 đồng đến dưới 50.000.000 đồng): "
                "phạt cải tạo không giam giữ đến 03 năm hoặc phạt tù từ 06 tháng đến 03 năm."
            )
        elif 50_000_000 <= amount < 200_000_000:
            bracket = (
                "Điểm c Khoản 2 Điều 175 BLHS 2015 (tài sản trị giá từ 50.000.000 đồng đến dưới 200.000.000 đồng): "
                "phạt tù từ 02 năm đến 07 năm (KHÔNG áp dụng Khoản 1)."
            )
        elif 200_000_000 <= amount < 500_000_000:
            bracket = (
                "Khoản 3 Điều 175 BLHS 2015 (tài sản trị giá từ 200.000.000 đồng đến dưới 500.000.000 đồng): "
                "phạt tù từ 05 năm đến 12 năm."
            )
        elif amount >= 500_000_000:
            bracket = (
                "Khoản 4 Điều 175 BLHS 2015 (tài sản trị giá 500.000.000 đồng trở lên): "
                "phạt tù từ 12 năm đến 20 năm."
            )
        else:
            bracket = (
                "Dưới 4.000.000 đồng: chỉ cấu thành tội phạm theo Khoản 1 Điều 175 BLHS 2015 nếu có tình tiết "
                "đã bị xử phạt VPHC, chưa xóa án tích hoặc tài sản là phương tiện kiếm sống chính."
            )
        lines.append(f"- Định khung hình sự (số tiền {_format_vnd(amount)} đồng): {bracket}")

    elif _CRIME_174_RE.search(q) or _CRIME_173_RE.search(q):
        art = "174" if _CRIME_174_RE.search(q) else "173"
        if 2_000_000 <= amount < 50_000_000:
            bracket = f"Khoản 1 Điều {art} BLHS 2015 (từ 2.000.000 đồng đến dưới 50.000.000 đồng)."
        elif 50_000_000 <= amount < 200_000_000:
            bracket = f"Khoản 2 Điều {art} BLHS 2015 (từ 50.000.000 đồng đến dưới 200.000.000 đồng)."
        elif 200_000_000 <= amount < 500_000_000:
            bracket = f"Khoản 3 Điều {art} BLHS 2015 (từ 200.000.000 đồng đến dưới 500.000.000 đồng)."
        elif amount >= 500_000_000:
            bracket = f"Khoản 4 Điều {art} BLHS 2015 (500.000.000 đồng trở lên)."
        else:
            bracket = f"Dưới 2.000.000 đồng theo Khoản 1 Điều {art} BLHS 2015."
        lines.append(f"- Định khung hình sự (số tiền {_format_vnd(amount)} đồng): {bracket}")

    if lines and _LOAN_CIVIL_RE.search(q):
        lines.append(
            "- Lưu ý dân sự (Điều 119, Điều 463 BLDS 2015): Hợp đồng vay tài sản bằng giấy viết tay có chữ ký "
            "vẫn có hiệu lực pháp lý, KHÔNG bắt buộc công chứng/chứng thực dù giá trị lớn; "
            "Điều 468 BLDS 2015 chỉ quy định về lãi suất vay (tối đa 20%/năm), không quy định công chứng."
        )

    return "\n".join(lines) if lines else None
