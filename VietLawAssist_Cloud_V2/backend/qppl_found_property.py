"""Analyze the two address cases and the separate duties in Article 230(1)."""
import re
from typing import Literal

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
_ADDRESS_KNOWLEDGE = re.compile(rf"\b(?:(?P<unknown>{_UNKNOWN})|{_KNOWN})\b")
_LOST_OR_FORGOTTEN = r"(?:danh roi|bo quen)(?: (?:hoac |va )?(?:danh roi|bo quen))?"
_FOUND_ITEM = rf"(?:tai san|do|vat)(?: (?:(?:do nguoi khac|bi) )?{_LOST_OR_FORGOTTEN})?"
_FINDER = re.compile(
    rf"\b(?:nguoi (?:phat hien|tim thay)|(?:nguoi|ben) nhat(?: duoc)?)(?: {_FOUND_ITEM})?"
    r"(?: nhung| ma| va| thi)?$"
)
_IMPLICIT_FINDER = re.compile(
    r"^(?:(?:chi xet |(?:phan tich|tach|giai|trinh bay|xac dinh) [^.!?;]+ ))?"
    r"(?:neu|khi|truong hop)$"
)
_OTHER_ADDRESS_HOLDER = re.compile(r"\b(?:co quan|cong an|uy ban|chu so huu|nguoi giao nop)\b")
_STATUTORY_REFERENCE = (
    r"theo (?:quy dinh (?:tai|cua) )?(?:khoan \d+ )?dieu \d+"
    r"(?: (?:blds|bo luat dan su)(?: (?:nam )?\d{4})?)?$"
)
_OWNER_ADDRESS = re.compile(
    rf"^(?:cua )?(?:nguoi (?:{_LOST_OR_FORGOTTEN}|lam roi|lam mat|bi mat|quen do|de quen)|"
    rf"chu so huu|chu tai san)(?=$| (?:thi|nen|phai|co the)\b| {_STATUTORY_REFERENCE})"
)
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


def found_property_address_branch(query: str) -> Literal["known", "unknown", "both"] | None:
    """Select a branch only when address knowledge belongs to the finder."""
    question = _QUOTE.sub(" ", query)
    if _BOTH.search(normalize_for_search(question)):
        return "both"

    branches = set()
    for raw in re.split(r"[.!?;\n]", question):
        clause = normalize_for_search(raw)
        for knowledge in _ADDRESS_KNOWLEDGE.finditer(clause):
            subject = clause[:knowledge.start()].strip()
            target = clause[knowledge.end():].strip()
            if not (_FINDER.search(subject) or (
                _IMPLICIT_FINDER.fullmatch(subject) and not _OTHER_ADDRESS_HOLDER.search(subject)
            )):
                return None
            if target and not _OWNER_ADDRESS.match(target) and not re.match(r"^(?:thi|nen|phai)\b", target):
                return None
            branches.add("unknown" if knowledge["unknown"] else "known")
    return next(iter(branches)) if len(branches) == 1 else "both"


def found_property_sections(query: str, text: str) -> tuple[str, str, str] | None:
    """Read one address case when specified, or explain both from the full clause."""
    if not _FOUND_PROPERTY.fullmatch(normalize_for_search(text)):
        return None

    branch = found_property_address_branch(query)
    if branch == "unknown":
        return f"{_SUBJECT} nhưng không biết địa chỉ của người đó", f"{_REPORT}.\n\n{_PUBLIC_NOTICE}", _SANCTION
    if branch == "known":
        return f"{_SUBJECT} và biết địa chỉ của người đó", f"{_DIRECT}.", _SANCTION

    disposition = (
        f"**Biết địa chỉ.** {_DIRECT}.\n\n"
        f"**Không biết địa chỉ.** {_REPORT}.\n\n"
        f"{_PUBLIC_NOTICE}"
    )
    return f"{_SUBJECT}. Cách xử sự phụ thuộc vào việc biết hay không biết địa chỉ của người đó", disposition, _SANCTION
