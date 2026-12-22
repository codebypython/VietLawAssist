"""Single civil liability rules with an explicit condition and a duty to compensate."""
import re

from VietLawAssist_Cloud_V2.data.text_norm import CLAUSE_LINE_RE, normalize_for_search


_CONDITIONAL = re.compile(
    r"(?P<when>[^.!?;:\n]+?) thì "
    r"(?:(?P<liable>bên (?:có nghĩa vụ|vi phạm|có quyền|gây thiệt hại)) )?"
    r"(?P<effect>(?:chỉ )?phải bồi thường(?: [^.!?;:\n]+)?)\.",
    re.I,
)
_SUBJECT = re.compile(r"^(Bên có quyền|Bên có nghĩa vụ|Cá nhân, pháp nhân|Chủ thể|Người) ", re.I)
_UNSUPPORTED = re.compile(r"\b(?:phạt|xử phạt|chế tài|tịch thu|miễn trách nhiệm|thì|hoặc phải)\b", re.I)


def compensation_sections(content: str) -> tuple[str, str, str] | None:
    """Keep the cited rule's conditions, actor, extent, timing and exceptions together."""
    text = content.strip()
    if len(text) > 1500 or CLAUSE_LINE_RE.search(text) or not text.startswith(
        ("Bên ", "Trường hợp ", "Chủ thể ", "Người ", "Cá nhân, pháp nhân ")
    ):
        return None
    match = _CONDITIONAL.fullmatch(text)
    if not match or _UNSUPPORTED.search(match["effect"]) or " thì " in match["when"]:
        return None
    condition = match["when"]
    if "thiệt hại" not in condition:
        return None
    liable = match["liable"]
    if liable is None:
        subject = _SUBJECT.match(condition)
        if not subject:
            return None
        liable = subject[1]
    liable = liable[0].upper() + liable[1:]
    effect = match["effect"]
    if condition.startswith("Bên có quyền chậm tiếp nhận "):
        if not (
            liable == "Bên có quyền"
            and "thiệt hại cho bên có nghĩa vụ" in condition
            and "bồi thường thiệt hại cho bên đó" in effect
            and "chịu mọi rủi ro, chi phí phát sinh kể từ thời điểm chậm tiếp nhận" in effect
        ):
            return None
        effect = effect.replace("cho bên đó", "cho bên có nghĩa vụ", 1)
        disposition = (
            "Bên có quyền phải tiếp nhận đúng hạn khi bên có nghĩa vụ thực hiện đúng thỏa thuận. "
            "Điều luật thể hiện yêu cầu này qua trách nhiệm khi chậm tiếp nhận."
        )
    else:
        disposition = f"{liable} {effect}."
    consequence = (
        f"{liable} {effect}. Đây là hệ quả dân sự. "
        "Điều này không quy định phạt tiền hành chính."
        if condition.startswith("Bên có quyền chậm tiếp nhận ") else
        "Bồi thường là hệ quả dân sự khi đủ điều kiện nêu trên. Điều này không quy định phạt tiền hành chính."
    )
    return condition, disposition, consequence


def delay_grounding_issue(text: str) -> str | None:
    """Check the direction of compensation and when the risk starts."""
    norm = normalize_for_search(text)
    debtor = r"ben (?:co nghia vu|thuc hien nghia vu)"
    creditor = r"ben (?:co quyen|cham tiep nhan)"
    if re.search(r"\b(?:ben co quyen (?:phai |co nghia vu )?tra no|khong (?:phai )?chiu (?:moi )?(?:rui ro|chi phi))\b", norm):
        return "Tiếp nhận việc thực hiện nghĩa vụ đúng hạn và trả nợ là hai hành vi khác nhau."
    if not (re.search(r"\bben co quyen\b.{0,38}\bcham (?:tiep )?nhan\b", norm)
            and re.search(rf"\bthiet hai (?:cho |den |doi voi )?{debtor}\b", norm)
            and re.search(rf"\b{creditor} (?:phai |co trach nhiem |co nghia vu )?boi thuong\b", norm)
            and re.search(rf"\b{creditor}\b.{{0,90}}\bchiu (?:moi |toan bo )?(?:rui ro|chi phi)\b", norm)):
        return "Xác định bên chậm tiếp nhận, bên thiệt hại và chủ thể phải bồi thường, chịu rủi ro."
    if re.search(rf"\b{debtor} (?:phai |se |co trach nhiem )?(?:boi thuong|chiu (?:moi )?(?:rui ro|chi phi))\b", norm):
        return "Đối chiếu lại bên có nghĩa vụ bồi thường và chịu rủi ro do chậm tiếp nhận."
    if not (all(word in norm for word in ("rui ro", "chi phi"))
            and re.search(r"\b(?:ke )?tu (?:khi |luc |thoi diem )?(?:ben co quyen )?cham (?:tiep )?nhan\b", norm)
            and re.search(r"\btru\b.{0,40}\bluat\b.{0,28}\bkhac\b", norm)):
        return "Nêu mốc bắt đầu chịu rủi ro, chi phí và ngoại lệ nếu luật quy định khác."
    no_fine = r"\bkhong (?:he )?(?:co |quy dinh |dat ra |phai |phai la |ap dung )?(?:muc )?(?:xu )?phat (?:tien )?hanh chinh\b"
    if not re.search(no_fine, norm) or re.search(r"\bphat (?:tien|hanh chinh)\b", re.sub(no_fine, "", norm)):
        return "Phân biệt bồi thường dân sự với phạt tiền hành chính."
    return None
