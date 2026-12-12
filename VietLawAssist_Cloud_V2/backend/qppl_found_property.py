"""Analyze the two address cases and the separate duties in Article 230(1)."""
import re

from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search


# Match the complete scoped passage before relying on its duties. Search
# normalization allows common accent, spacing and line-break variants.
_RECIPIENT = r"uy ban nhan dan cap xa hoac cong an cap xa"
_FOUND_PROPERTY = re.compile(
    r"nguoi phat hien tai san do nguoi khac danh roi bo quen ma biet duoc dia chi "
    r"cua nguoi danh roi hoac bo quen thi phai thong bao hoac tra lai tai san cho nguoi do "
    r"neu khong biet dia chi cua nguoi danh roi hoac bo quen thi phai thong bao hoac giao nop cho "
    rf"{_RECIPIENT} noi gan nhat de thong bao cong khai cho chu so huu biet ma nhan lai "
    rf"{_RECIPIENT} da nhan tai san phai thong bao cho nguoi da giao nop ve ket qua xac dinh chu so huu"
)
_QUOTE = re.compile(r'"[^"]*"|“[^”]*”|«[^»]*»')
_UNKNOWN = r"(?:khong|chua) (?:biet(?: duoc| ro)?|ro) (?:duoc )?dia chi"
_KNOWN = r"(?:da )?biet(?: duoc| ro)? dia chi"
_BOTH = re.compile(
    r"\b(?:ca hai (?:truong hop|nhanh|tinh huong)|"
    r"biet(?: duoc| ro)? (?:hay|hoac|va) (?:khong|chua) biet(?: duoc| ro)? dia chi)\b"
)

_SUBJECT = "Người phát hiện tài sản do người khác đánh rơi hoặc bỏ quên"
_DIRECT = "Người phát hiện phải thông báo hoặc trả lại tài sản trực tiếp cho người đánh rơi hoặc bỏ quên"
_REPORT = (
    "Người phát hiện phải thông báo hoặc giao nộp tài sản cho Ủy ban nhân dân cấp xã "
    "hoặc công an cấp xã nơi gần nhất"
)
_PUBLIC_NOTICE = (
    "Cơ quan tiếp nhận thực hiện việc thông báo công khai để chủ sở hữu biết và nhận lại tài sản. "
    "Trường hợp đã nhận tài sản, cơ quan đó phải thông báo cho người giao nộp về kết quả xác định chủ sở hữu."
)
_SANCTION = "Khoản 1 không quy định chế tài trực tiếp đối với việc vi phạm các nghĩa vụ được nêu trong khoản."


def found_property_sections(query: str, text: str) -> tuple[str, str, str] | None:
    """Read one address case when specified, or explain both from the full clause."""
    if not _FOUND_PROPERTY.fullmatch(normalize_for_search(text)):
        return None

    question = normalize_for_search(_QUOTE.sub(" ", query))
    unknown = bool(re.search(rf"\b{_UNKNOWN}\b", question))
    known = bool(re.search(rf"\b{_KNOWN}\b", re.sub(rf"\b{_UNKNOWN}\b", " ", question)))

    if unknown != known and not _BOTH.search(question):
        if unknown:
            return f"{_SUBJECT} nhưng không biết địa chỉ của người đó", f"{_REPORT}.\n\n{_PUBLIC_NOTICE}", _SANCTION
        return f"{_SUBJECT} và biết địa chỉ của người đó", f"{_DIRECT}.", _SANCTION

    disposition = (
        f"**Biết địa chỉ.** {_DIRECT}.\n\n"
        f"**Không biết địa chỉ.** {_REPORT}.\n\n"
        f"{_PUBLIC_NOTICE}"
    )
    return f"{_SUBJECT}. Cách xử sự phụ thuộc vào việc biết hay không biết địa chỉ của người đó", disposition, _SANCTION
