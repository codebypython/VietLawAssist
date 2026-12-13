"""Derive open course propositions from pinned concepts and directed relations."""
from dataclasses import dataclass
from hashlib import sha256
import re

from .course_catalog import CATALOG
from .course_claims import fold, strip_prompt


@dataclass(frozen=True)
class Unit:
    code: str
    pin: str
    title: str
    chapter: int
    principle: str
    example: str


ORIGIN = Unit(
    "TH_CH01_SEC01_STATE_ORIGIN", "c64a4fd47c4c7fa9c52fd0d72ad20d4b2352f25f3aca037959df8524c36fabea",
    "Nguồn gốc Nhà nước", 1,
    "Theo quan điểm Mác – Lênin, Nhà nước là hiện tượng lịch sử. Sự ra đời của Nhà nước gắn với "
    "chế độ tư hữu, sự phân hóa giai cấp và mâu thuẫn giai cấp không thể điều hòa.",
    "Trong xã hội cộng sản nguyên thủy, thị tộc đã có cách quản lý công việc chung dựa vào "
    "phong tục và uy tín. Quyền lực tự quản ấy chưa phải quyền lực nhà nước.")
EXPRESSION = Unit(
    "TH_CH04_SEC02_QPPL_EXPRESSION", "0cea7cc6f741f93b62687dd067943438ec24d74f9cf548cd1d836ec6e715f6ec",
    "Cách thể hiện quy phạm pháp luật", 4,
    "Giả định, quy định và chế tài là ba bộ phận trong mô hình logic của quy phạm. "
    "Điều luật là đơn vị trình bày văn bản.",
    "Một điều có thể đặt ra nghĩa vụ. Hậu quả của việc vi phạm nghĩa vụ đó có thể nằm ở "
    "điều khác hoặc trong một văn bản xử phạt riêng.")
EVENT = Unit(
    "TH_CH04_SEC04_LEGAL_EVENTS", "042dc482bc0a7af4687c06c2cd45779b859b1cb608a02b8f17d45913eaeb5031",
    "Sự kiện pháp lý", 4,
    "Sự kiện pháp lý là sự kiện thực tế được pháp luật gắn với việc phát sinh, thay đổi "
    "hoặc chấm dứt quan hệ pháp luật. Xét theo ý chí, có hành vi và sự biến pháp lý.",
    "Việc hai bên ký hợp đồng thể hiện ý chí. Một trận lũ gây thiệt hại thuộc phạm vi "
    "bảo hiểm có thể làm phát sinh nghĩa vụ bảo hiểm dù các bên không gây ra trận lũ.")
_FORMS, = [c for c in CATALOG if c.name == "thực hiện pháp luật"]
FORMS = Unit(_FORMS.doc_id, _FORMS.digest, "Thực hiện pháp luật", _FORMS.chapter,
             "Có bốn hình thức gồm tuân thủ, thi hành (chấp hành), sử dụng và áp dụng pháp luật.",
             _FORMS.example)


@dataclass(frozen=True)
class Proof:
    unit: Unit
    verdict: bool
    why: str

    @property
    def doc_id(self):
        return self.unit.code

    def render(self, docs):
        if len(docs) != 1:
            return None
        doc = docs[0]
        if (doc.doc_type != "textbook" or doc.doc_id != self.doc_id or not doc.is_active
                or doc.chapter_number != self.unit.chapter
                or sha256(" ".join(doc.content.split()).encode()).hexdigest() != self.unit.pin):
            return None
        label = "ĐÚNG" if self.verdict else "SAI"
        return (f"{label}.\n\n**Căn cứ lý luận.** Pháp luật đại cương, Chương {self.unit.chapter}, "
                f"mục {self.unit.title}. {self.unit.principle}\n\n**Giải thích.** {self.why}"
                f"\n\n**Ví dụ.** {self.unit.example}")


# A claimed category can be tested in either direction against a definition or a concrete act.
_KINDS = {
    "tuan thu": (r"(?:kiem che )?khong (?:thuc hien|lam) (?:nhung |cac )?(?:hanh vi|dieu) "
                 r"(?:(?:ma|bi) )?phap luat cam|khong trom cap",
                 "Tuân thủ pháp luật là kiềm chế, không thực hiện hành vi bị cấm."),
    "thi hanh": (r"(?:chu dong |tich cuc )?thuc hien (?:cac )?nghia vu (?:phap ly|do phap luat quy dinh)"
                 r"|nop thue(?: thu nhap ca nhan)?(?: theo quy dinh(?: cua phap luat)?)?",
                 "Thi hành pháp luật là thực hiện điều mà pháp luật bắt buộc chủ thể phải làm. "
                 "Chẳng hạn, người có nghĩa vụ thuế phải nộp thuế."),
    "su dung": (r"(?:tu minh )?thuc hien (?:cac )?quyen (?:cua minh|khieu nai|ma phap luat (?:cho phep|trao cho)"
                r"|duoc phap luat cho phep)|khieu nai quyet dinh hanh chinh",
                "Sử dụng pháp luật là thực hiện quyền được trao. Chủ thể được lựa chọn có thực hiện quyền ấy hay không."),
    "ap dung": (r"(?:mot )?hinh thuc thuc hien phap luat mang tinh quyen luc nha nuoc"
                r"|co quan co tham quyen ra quyet dinh (?:giai quyet khieu nai|xu phat vi pham hanh chinh)",
                "Áp dụng pháp luật mang tính quyền lực nhà nước. Chủ thể có thẩm quyền căn cứ vào quy phạm "
                "để giải quyết một vụ việc cụ thể."),
}
_NAMES = {fold(n):n for n in _FORMS.parts}
_NAMES["chap hanh phap luat"] = "thi hành pháp luật"
_FORM = "|".join(_NAMES)


def implementation(text):
    m = re.fullmatch(rf"({_FORM}) (khong phai )?la (?:mot )?hinh thuc (?:cua )?thuc hien phap luat", text)
    if m:
        return Proof(FORMS, not m[2], _KINDS[fold(_NAMES[m[1]]).removesuffix(" phap luat")][1])
    m = re.fullmatch(rf"({_FORM}) (khong phai )?la (.+)", text)
    if m:
        form, negative, act = m.groups()
    elif m := re.fullmatch(rf"(.+?) (khong phai )?la (?:hinh thuc )?({_FORM})", text):
        act, negative, form = m.groups()
    else:
        return None
    act = re.sub(r"^(?:viec )?(?:(?:chu the|cong dan|ca nhan|nguoi dan) )?", "", act)
    claimed = fold(_NAMES[form]).removesuffix(" phap luat")
    for actual, (pattern, reason) in _KINDS.items():
        if re.fullmatch(pattern, act):
            why = reason if actual == claimed else reason + " " + _KINDS[claimed][1]
            return Proof(FORMS, (actual == claimed) != bool(negative), why)
    return None


def doctrine(query):
    text = strip_prompt(query)
    text = re.sub(r"^theo (?:quan diem|hoc thuyet) (?:cua )?(?:chu nghia )?mac (?:le nin|lenin) ", "", text)
    if not text:
        return None
    if text.startswith("nha nuoc co phai la ") and text.endswith(" khong"):
        text = "nha nuoc la " + text[len("nha nuoc co phai la "):-len(" khong")]
    if m := re.fullmatch(r"nha nuoc (khong phai )?la (?:mot )?hien tuong (lich su|vinh cuu(?: bat bien)?)", text):
        return Proof(ORIGIN, (m[2] == "lich su") != bool(m[1]),
                     "Có giai đoạn xã hội đã tồn tại nhưng chưa có Nhà nước. Vì thế không thể xem "
                     "Nhà nước là hiện tượng tồn tại vĩnh viễn trong mọi xã hội.")
    if m := re.fullmatch(r"nha nuoc (khong )?(?:ra doi|xuat hien) (?:dong thoi |cung luc |cung )voi "
                         r"(?:su (?:ra doi|xuat hien) cua )?xa hoi loai nguoi", text):
        return Proof(ORIGIN, bool(m[1]), "Xã hội loài người xuất hiện trước khi hình thành Nhà nước.")
    if m := re.fullmatch(r"(?:trong )?xa hoi (?:cong san |cong xa )?nguyen thuy (da |chua |khong )?co nha nuoc", text):
        return Proof(ORIGIN, m[1] in ("chua ", "khong "),
                     "Ở giai đoạn này chưa có bộ máy quyền lực công đặc biệt tách khỏi cộng đồng.")
    if (m := re.fullmatch(r"(khong phai )?(?:moi|tat ca(?: cac)?) dieu luat (?:deu )?(?:phai )?"
                          r"(?:co|ghi|the hien)(?: day du| du)?(?: ca)? (?:ba|3) bo phan"
                          r"(?: cua (?:mot )?quy pham phap luat)?", text)) or (
            m := re.fullmatch(r"(?:ba|3) bo phan cua quy pham phap luat (khong )?(?:nhat thiet )?phai "
                              r"(?:nam|duoc the hien) trong (?:cung )?(?:mot|1) dieu luat", text)):
        return Proof(EXPRESSION, bool(m[1]), "Một quy phạm có thể được thể hiện ở nhiều điều. "
                     "Do đó không thể buộc mỗi điều riêng lẻ phải ghi trọn cả ba bộ phận.")
    if m := re.fullmatch(r"(?:su bien|hanh vi) phap ly (khong phai )?la (?:mot )?(?:loai )?su kien phap ly", text):
        return Proof(EVENT, not m[1], "Cả hai loại đều có thể dẫn đến hệ quả pháp lý. Điểm phân biệt là ý chí.")
    if m := re.fullmatch(r"(khong phai )?moi su kien phap ly (?:deu )?phu thuoc vao y chi (?:cua )?con nguoi", text):
        return Proof(EVENT, bool(m[1]), "Sự biến pháp lý có thể xảy ra độc lập với ý chí của chủ thể.")
    return implementation(text)
