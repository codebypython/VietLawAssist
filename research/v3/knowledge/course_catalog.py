"""Validate counts, set membership and completeness against local course concepts."""
from dataclasses import dataclass
from hashlib import sha256
import re

from .course_claims import fold, parse_state, strip_prompt


@dataclass(frozen=True)
class Concept:
    name: str
    chapter: int
    doc_id: str
    digest: str
    unit: str
    parts: tuple[str, ...]
    explanation: str
    example: str


CATALOG = (
    Concept("hình thức nhà nước", 1, "TH_CH01_SEC05_STATE_FORMS",
            "8072ed37f5ac86ca4837a9846d06e7da5176967fc80eeccfb99e8ea504bf3fdc",
            "yếu tố", ("hình thức chính thể", "hình thức cấu trúc", "chế độ chính trị"),
            "Chính thể nói về cách tổ chức quyền lực tối cao. Cấu trúc nói về tổ chức nhà nước "
            "theo lãnh thổ. Chế độ chính trị nói về phương pháp thực hiện quyền lực.",
            "Cộng hòa là một hình thức chính thể. Chỉ từ tên gọi này chưa thể suy ra nhà nước đơn nhất hay liên bang."),
    Concept("quy phạm pháp luật", 4, "TH_CH04_SEC01_QPPL_STRUCTURE",
            "12484719c6a6dd2f7e88ec70d420790c748c9fcc18fc1e299af8c4057b249892",
            "bộ phận", ("giả định", "quy định", "chế tài"),
            "Đây là mô hình cấu trúc logic. Các bộ phận có thể nằm ở những điều khác nhau. "
            "Không thể suy ra rằng từng điều luật phải ghi đủ cả ba.",
            "Trong một quy tắc giả định, người đến hạn trả sách là đối tượng trong hoàn cảnh xác định. "
            "Nghĩa vụ trả sách là phần quy định. Hậu quả pháp lý do vi phạm thuộc phần chế tài."),
    Concept("quan hệ pháp luật", 4, "TH_CH04_SEC03_QHPL_ELEMENTS",
            "fe3b5f120202b09d72699f9398b351524614f8be56045fc0e186ed9cfa489de0",
            "thành phần", ("chủ thể", "khách thể", "nội dung"),
            "Cần xác định ai tham gia, lợi ích mà họ hướng tới và các quyền, nghĩa vụ pháp lý của họ.",
            "Trong hợp đồng thuê xe, bên thuê và bên cho thuê là chủ thể. Quyền sử dụng xe trong thời hạn "
            "thuê và nghĩa vụ trả tiền là một phần nội dung của quan hệ."),
    Concept("thực hiện pháp luật", 5, "TH_CH05_SEC01_LAW_IMPLEMENTATION",
            "de9010a0f3653059a616d3ac785c2b8b8605c0a1e9e334d6b91867bebfd4cf60",
            "hình thức", ("tuân thủ pháp luật", "thi hành pháp luật", "sử dụng pháp luật", "áp dụng pháp luật"),
            "Phân biệt việc kiềm chế hành vi bị cấm, thực hiện nghĩa vụ, thực hiện quyền và "
            "việc chủ thể có thẩm quyền giải quyết vụ việc cụ thể.",
            "Cá nhân thực hiện quyền khiếu nại là sử dụng pháp luật. Cơ quan có thẩm quyền "
            "ra quyết định giải quyết khiếu nại là áp dụng pháp luật."),
    Concept("cấu thành vi phạm pháp luật", 5, "TH_CH05_SEC03_VPPL_FOUR_ELEMENTS",
            "f23c440fba1a14e1ea6dd66693398b0e0ccd297a907b650dc7fb94a412209c6c",
            "yếu tố", ("mặt khách quan", "mặt chủ quan", "chủ thể", "khách thể"),
            "Hành vi bên ngoài và trạng thái tâm lý cần được xem xét cùng người thực hiện "
            "và quan hệ xã hội được pháp luật bảo vệ bị xâm hại.",
            "Khi một người cố ý làm hỏng xe của người khác, hành vi đập phá thuộc mặt khách quan. "
            "Lỗi cố ý thuộc mặt chủ quan."),
    Concept("lỗi", 5, "TH_CH05_SEC04_ERROR_CLASSIFICATION",
            "0ea56c3ca66434b85e7a3b9ca65ada234f4740f1882bfad09ba5262e99593990",
            "dạng", ("cố ý trực tiếp", "cố ý gián tiếp", "vô ý vì quá tự tin", "vô ý do cẩu thả"),
            "Khi chia đến từng dạng, xét cả khả năng nhận thức hậu quả và thái độ đối với hậu quả. "
            "Ở cấp nhóm, có hai nhóm lỗi là cố ý và vô ý.",
            "Thấy trước và mong muốn hậu quả khác với thấy trước, không mong muốn nhưng có ý thức để mặc hậu quả."),
    Concept("bản chất của pháp luật", 3, "TH_CH03_SEC01_LAW_ORIGIN_NATURE",
            "447191cb8eaafd719dcdc72d287fb6cf33c57202bcf1cf23ffd24b1da58f6336",
            "mặt", ("tính giai cấp", "tính xã hội"),
            "Trong lý luận Mác – Lênin, pháp luật thể hiện ý chí của giai cấp nắm quyền lực nhà nước "
            "và cũng điều chỉnh quan hệ xã hội để duy trì trật tự chung.",
            "Một quy tắc bảo đảm an toàn giao thông đáp ứng nhu cầu đi lại an toàn của nhiều nhóm người."),
)


@dataclass(frozen=True)
class Finding:
    concept: Concept
    verdict: bool
    detail: str

    @property
    def doc_id(self):
        return self.concept.doc_id

    def render(self, docs):
        item = self.concept
        if len(docs) != 1:
            return None
        doc = docs[0]
        if not (doc.doc_type == "textbook" and doc.doc_id == item.doc_id and doc.is_active
                and doc.chapter_number == item.chapter
                and sha256(" ".join(doc.content.split()).encode()).hexdigest() == item.digest):
            return None
        label = "ĐÚNG" if self.verdict else "SAI"
        members = ", ".join(item.parts[:-1]) + " và " + item.parts[-1]
        return (f"{label}.\n\n**Căn cứ lý luận.** Pháp luật đại cương, Chương {item.chapter}. "
                f"{item.name.capitalize()} có {len(item.parts)} {item.unit} gồm {members}.\n\n"
                f"**Giải thích.** {self.detail} {item.explanation}\n\n**Ví dụ.** {item.example}")


NUMBERS = {"mot": 1, "hai": 2, "ba": 3, "bon": 4, "nam": 5, "sau": 6}


def classify_structure(query):
    text = strip_prompt(query)
    if not text:
        return None
    if re.match(r"^(?:ban chat (?:cua )?)?phap luat ", text):
        aspect = parse_state(text.replace("phap luat ", "nha nuoc ", 1))
        if aspect and aspect.first in ("giai cap", "xa hoi"):
            return Finding(CATALOG[-1], aspect.verdict,
                           "Nhận định phù hợp với hai mặt này." if aspect.verdict
                           else "Nhận định đã loại bỏ ít nhất một trong hai mặt này.")
    for item in CATALOG[:-1]:
        name, unit = fold(item.name), fold(item.unit)
        count = r"(?P<count>[1-9]|mot|hai|ba|bon|nam|sau)"
        member = "|".join(map(fold, item.parts))
        if m := (re.fullmatch(rf"{name} (?:chi )?(?:co|gom|bao gom) {count} {unit}", text)
                 or re.fullmatch(rf"co {count} {unit} (?:cua )?{name}", text)):
            raw = m["count"]
            n = int(raw) if raw.isdigit() else NUMBERS[raw]
            if item.name == "lỗi" and n == 2:
                return None  # different levels of classification
            verdict = n == len(item.parts)
            return Finding(item, verdict, "Số lượng nêu trong đề phù hợp." if verdict
                           else f"Con số {n} trong nhận định không khớp với cách phân chia này.")
        if m := re.fullmatch(rf"({member}) (khong phai )?la (?:mot )?{unit} cua {name}", text):
            label = next(part for part in item.parts if fold(part) == m[1])
            return Finding(item, not m[2], f"{label.capitalize()} có trong nhóm này.")
        m = re.fullmatch(rf"{name} (chi )?(?:bao gom|gom) (.+)", text)
        if m:
            rest = m[2]
            found = set()
            while rest:
                part = re.match(rf"({member})(?: (?:va )?(?=[a-z])|$)", rest)
                if not part or part[1] in found:
                    return None
                found.add(part[1])
                rest = rest[part.end():]
            missing = [v for v in item.parts if fold(v) not in found]
            if missing and not m[1]:
                return None
            return Finding(item, not missing,
                           "Danh sách còn thiếu " + ", ".join(missing) + "." if missing
                           else "Nhận định liệt kê đủ các thành phần, dù thứ tự có thể khác nhau.")
    return None
