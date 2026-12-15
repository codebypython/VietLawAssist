"""Traffic signal claims checked against the passages actually supplied to V3."""
from collections.abc import Sequence
from datetime import date
import re

from .source_provenance import _verbatim_excerpt, applicability
from ..data.text_norm import normalize_for_search
from ..rag.fts_search import RetrievedDoc


_COLOUR = re.compile(r"\bden (?:tin hieu (?:giao thong )?)?(?:mau )?(do|vang|xanh)\b")
_POINTS = {
    "do": ("c", "Tín hiệu đèn màu đỏ là cấm đi"),
    "vang": ("b", "Tín hiệu đèn màu vàng phải dừng lại trước vạch dừng"),
    "xanh": ("a", "Tín hiệu đèn màu xanh là được đi"),
}
_LAW = "Luật Trật tự, an toàn giao thông đường bộ 2024"
_VEHICLE = re.compile(r"\b(?:o to|xe may|mo to|xe gan may|xe dap|xe tai|xe khach|xe buyt|xe con)\b")
_LIMIT = re.compile(
    r"\b(?:neu|gia su|vi du|chua ro|khong ro|chua biet|khong biet|khong neu|khong cho biet|"
    r"(?:chua|khong) (?:du|the|co can cu|xac dinh|ket luan|phai|khang dinh)|khong suy ra|"
    r"khong tu suy|khong an dinh|khong ap dung|khong tu dong|khong dong nghia|chi khi|la sai)\b"
)
_ATTITUDE = re.compile(
    r"\b(?:chap nhan|bo mac|mong muon|muon|co y) (?:gay (?:ra )?)?(?:hau qua|tai nan|thiet hai)\b"
)
_PENALTY = re.compile(r"\b(?:phat tien|canh cao|tuoc (?:bang|giay phep)|tru diem|phat (?:tu )?\d+)\b")
# Match only a reference attached to Article 11. Clause 3 and point c exist,
# so checking that this coordinate exists in the corpus cannot prove its meaning.
_COORD = re.compile(
    r"\b(?:(?:diem ([a-z]) )?khoan (\d+) dieu 11|"
    r"dieu 11 (?:khoan )?(\d+)(?: (?:diem )?([a-z])\b)?)\b"
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|[\n;]+")


def _provision(evidence, day, key, clause, point, phrase):
    for doc in evidence:
        if (doc.doc_type == "article" and doc.doc_id == key
                and f"{doc.law_code}_D{doc.article_number}" == key
                and applicability(doc, day) == "active_in_snapshot"):
            passage = _verbatim_excerpt(doc.content, clause, point)
            if phrase in passage:
                return True
    return False


def _signal(facts, evidence, day):
    colours = set(_COLOUR.findall(facts))
    if len(colours) != 1:
        return None
    colour = colours.pop()
    point, phrase = _POINTS[colour]
    if _provision(evidence, day, "TTATGTDB2024_D11", 4, point, phrase):
        return colour
    return None


def _deliberate_crossing(facts: str) -> bool:
    """Restrict the worked example to an unambiguous, voluntary failure to stop."""
    without_denials = re.sub(r"\bkhong (?:xay ra|gay ra|co) tai nan\b", "", facts)
    if re.search(r"\b(?:tai nan|bi thuong|tu vong|va cham|thiet hai|gay hai)\b", without_denials):
        return False
    if len(re.findall(r"\b(?:nguoi (?:lai|dieu khien xe)|tai xe)\b", facts)) != 1:
        return False
    if re.search(
        r"\b(?:khong (?:nhin )?(?:thay|biet|chu dong|co tinh)|khong nhan ra|chua thanh nien|"
        r"khong (?:vuot|di tiep)|da dung|xe uu tien|cho phep|den phu|bien phu|re phai|"
        r"mat (?:phanh|lai|kha nang)|cuong ep|tinh the cap thiet|khong the|gia su|neu|"
        r"lan khac|huong khac|danh cho|nguoi di bo|mui ten|canh sat|ra hieu|hai nguoi|nhieu nguoi|"
        r"khong du nang luc|ngoai le|duoc di|xe cap cuu|co nguoi dieu khien giao thong)\b", facts
    ):
        return False
    return all(re.search(pattern, facts) for pattern in (
        r"\b(?:nguoi (?:lai|dieu khien)|tai xe)\b",
        r"\b(?:thanh nien|truong thanh)\b",
        r"\b(?:thay|biet|nhan thay|nhan thuc ro)\b.{0,45}\bden\b",
        r"\b(?:chu dong|co tinh|co y)\s+(?:di tiep|vuot qua|vuot den|chay tiep)\b",
        r"\bkhong co (?:hieu lenh|chi dan) (?:uu tien|khac)\b",
    ))


def elements_lesson(evidence: Sequence[RetrievedDoc]) -> str | None:
    """Use the course note only when its framework is in the visible passage."""
    for doc in evidence:
        if doc.doc_type == "textbook" and doc.doc_id == "F-LEARNING:section:2.4.1.2":
            text = normalize_for_search(doc.content)
            if all(key in text for key in (
                "mat khach quan", "mat chu quan", "ly tri", "y chi", "chu the", "khach the",
            )):
                return doc.doc_id
    return None


def signal_references(question: str, evidence: Sequence[RetrievedDoc], day: date) -> tuple[str, ...]:
    """Require both governing laws when the authored section covers the full framework."""
    lesson = elements_lesson(evidence)
    if (lesson and _signal(normalize_for_search(question), evidence, day)
            and _provision(evidence, day, "XLVPHC2012_D2", 1, None, "Vi phạm hành chính là hành vi có lỗi")):
        return "TTATGTDB2024_D11", "XLVPHC2012_D2", lesson
    return ()


def signal_guidance(question: str, evidence: Sequence[RetrievedDoc], day: date) -> str:
    facts = normalize_for_search(question)
    colour = _signal(facts, evidence, day)
    if not colour:
        return ""
    point = _POINTS[colour][0]
    note = (
        f"Đối chiếu điểm {point} khoản 4 Điều 11 {_LAW}. Viết đầy đủ điểm, khoản, điều. "
        "Khoản 3 quy định hiệu lệnh của người điều khiển giao thông. Kiểm tra thứ tự ưu tiên."
    )
    if not _VEHICLE.search(facts):
        note += " Đề chưa cho loại xe. Giữ nguyên cách gọi trong đề, không nêu hình thức hay mức phạt."
    if colour == "do" and _deliberate_crossing(facts):
        note += " Phân tích lỗi cố ý đối với hành động đi tiếp. Không suy đoán ý chí đối với hậu quả."
    if lesson := elements_lesson(evidence):
        note += f" Khi phân tích bốn yếu tố cấu thành, dẫn [{lesson}] ngay tại phần này."
    return note + " Điều giải thích từ ngữ không đủ để ấn định chế tài."


def signal_issue(question: str, answer: str, evidence: Sequence[RetrievedDoc], day: date) -> str | None:
    facts = normalize_for_search(question)
    colour = _signal(facts, evidence, day)
    if not colour:
        return None
    point = _POINTS[colour][0]
    issues = {}
    known = set(_VEHICLE.findall(facts))
    for line in _SENTENCE.split(answer):
        text = normalize_for_search(line)
        if "?" in line or not text:
            continue
        if colour in _COLOUR.findall(text) and "khong phai" not in text:
            if (colour == "do" and not _LIMIT.search(text)
                    and re.search(r"\bden (?:tin hieu )?(?:mau )?do (?:la )?(?:duoc di|cho phep di|khong cam di)\b", text)):
                issues["signal"] = "Tín hiệu đèn đỏ là cấm đi. Kiểm tra hiệu lệnh ưu tiên khác nếu có."
            for m in _COORD.finditer(text):
                letter, clause = m[1] or m[4], m[2] or m[3]
                if clause != "4" or (letter and letter != point):
                    issues["citation"] = f"Đối chiếu đúng điểm {point} khoản 4 Điều 11 {_LAW} về tín hiệu đèn."
        # A qualification about time or location does not qualify a separate vehicle claim.
        for segment in re.split(r",\s*|\b(?:nhưng|tuy nhiên)\b", line, flags=re.I):
            claim = normalize_for_search(segment)
            if _LIMIT.search(claim):
                continue
            if set(_VEHICLE.findall(claim)) - known:
                issues["vehicle"] = "Không gán loại xe ngoài đề."
            if _ATTITUDE.search(claim) and not _ATTITUDE.search(facts):
                issues["intent"] = "Không suy diễn thái độ đối với hậu quả."
            if _PENALTY.search(claim) and (not known or not any(
                doc.law_code == "ND1682024" and applicability(doc, day) == "active_in_snapshot"
                and doc.doc_id == "ND1682024_D7" and known.intersection({"xe may", "mo to", "xe gan may"})
                and "khong chap hanh hieu lenh cua den tin hieu giao thong" in normalize_for_search(doc.content)
                for doc in evidence
            )):
                issues["penalty"] = "Cần đúng loại xe và quy phạm xử phạt cụ thể. Bỏ hình thức và mức phạt chưa có căn cứ."
    if colour == "do" and _deliberate_crossing(facts):
        norm = normalize_for_search(answer)
        if not re.search(r"\bco y\b", norm) or re.search(
            r"\bkhong (?:co loi co y(?: doi voi hanh vi)?|co y thuc hien hanh vi)\b(?! (?:gay|doi voi hau qua))", norm
        ):
            issues["fault"] = "Làm rõ lỗi cố ý đối với hành vi, tách khỏi hậu quả."
    return " ".join(issues.values()) or None


def signal_fallback(question: str, evidence: Sequence[RetrievedDoc], day: date) -> str | None:
    """Only a conditional analysis. Never infer a specific vehicle, injury or penalty."""
    facts = normalize_for_search(question)
    if (_signal(facts, evidence, day) != "do" or not _deliberate_crossing(facts)
            or _VEHICLE.search(facts)
            or not _provision(evidence, day, "XLVPHC2012_D2", 1, None, "Vi phạm hành chính là hành vi có lỗi")):
        return None
    lesson = elements_lesson(evidence)
    framework = (
        f"Theo học liệu [{lesson}], cần xét cả bốn yếu tố cấu thành.\n\n" if lesson else ""
    )
    accident = ("Đề xác nhận không xảy ra tai nạn. " if "khong xay ra tai nan" in facts else "")
    return (
        "**Phần 1. Xác định vi phạm pháp luật**\n\n"
        "- Hành vi là hành động đi tiếp khi thấy đèn đỏ.\n"
        f"- Trong lĩnh vực giao thông đường bộ, điểm c khoản 4 Điều 11 {_LAW} quy định "
        "tín hiệu đèn màu đỏ là cấm đi. Với dữ kiện không có hiệu lệnh ưu tiên khác, đi tiếp là trái quy tắc này.\n"
        "- Người lái có lỗi cố ý đối với hành vi đi tiếp.\n"
        "- Người lái đã thành niên. Việc xác định trách nhiệm còn đòi hỏi khả năng nhận thức và điều khiển hành vi lúc đó.\n\n"
        f"**Phần 2. Phân tích cấu thành**\n\n{framework}"
        f"- **Mặt khách quan.** Đi tiếp trái tín hiệu gây nguy cơ mất an toàn. {accident}Chỉ từ nguy cơ này chưa thể suy ra "
        "thiệt hại thực tế hay quan hệ nhân quả với một thiệt hại cụ thể.\n"
        "- **Mặt chủ quan.** Lý trí — người lái biết tín hiệu đang cấm đi. "
        "Ý chí — người lái vẫn chủ động đi tiếp. Không thể suy ra thái độ của họ đối với một tai nạn từ lựa chọn đó.\n"
        "- **Chủ thể.** Người điều khiển xe. Việc thấy tín hiệu và chủ động lựa chọn là dấu hiệu về khả năng nhận thức và điều khiển hành vi.\n"
        "- **Khách thể.** Trật tự, an toàn giao thông đường bộ.\n\n"
        "**Phần 3. Xác định loại vi phạm**\n\n"
        "Hành vi có dấu hiệu vi phạm hành chính. Theo khoản 1 Điều 2 Luật Xử lý vi phạm hành chính, "
        "cần xác định hành vi không phải tội phạm và có quy định xử phạt tương ứng. "
        "Cần bổ sung loại xe và đối chiếu quy định đó trước khi kết luận về chế tài. "
        "Dữ kiện hiện có chưa đủ để kết luận trách nhiệm hình sự, nghĩa vụ bồi thường hay trách nhiệm kỷ luật."
    )
