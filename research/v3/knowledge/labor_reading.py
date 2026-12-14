"""Read selected original-edition rules on overtime pay and weekly rest."""

from dataclasses import dataclass
import re
import unicodedata

from .course_claims import fold, strip_prompt
from .course_holidays import Reading, SOURCE_NOTE
from .labor_structure import EDITION


@dataclass(frozen=True)
class Rule:
    units: tuple[str, ...]
    explanation: str
    example: str


RULES = {
    "rate": Rule(("98.2", "98.1", "98.1.a", "98.1.b", "98.1.c", "98.3"),
        "Khoản 2 quy định khoản trả thêm ít nhất 30% khi làm việc ban đêm. Mức trả làm thêm giờ "
        "thuộc khoản 1, tính theo đơn giá tiền lương hoặc tiền lương thực trả theo công việc đang làm. "
        "Ngày thường ít nhất 150%, ngày nghỉ hằng tuần ít nhất 200%, ngày lễ, tết hoặc ngày nghỉ có "
        "hưởng lương ít nhất 300%. Với người hưởng lương ngày, mức cuối chưa kể lương ngày nghỉ. "
        "Làm thêm ban đêm còn có khoản 20% theo khoản 3, tính trên tiền lương ban ngày của loại ngày tương ứng.",
        "Một giờ làm thêm ban ngày vào ngày thường với căn cứ 100.000 đồng một giờ được trả ít nhất "
        "150.000 đồng. Không lấy mức làm đêm 30% để thay thế."),
    "sunday": Rule(("111.3", "111.2", "112.1"),
        "Ngày lễ phải trùng ngày nghỉ hằng tuần mới phát sinh quyền nghỉ bù ngày nghỉ hằng tuần "
        "vào ngày làm việc kế tiếp theo quy định này. Chủ nhật có thể là ngày làm việc vì ngày nghỉ "
        "hằng tuần được bố trí vào Chủ nhật hoặc một ngày xác định khác và ghi trong nội quy lao động.",
        "Nếu nội quy ấn định nghỉ hằng tuần vào thứ Ba, ngày lễ rơi vào Chủ nhật chưa đủ để yêu cầu "
        "nghỉ bù ngày nghỉ hằng tuần."),
    "98.1.a": Rule(("98.1.a",),
        "Làm thêm giờ vào ngày làm việc bình thường được trả ít nhất bằng 150% đơn giá tiền lương hoặc tiền lương thực trả theo công việc đang làm.",
        "Với căn cứ tính là 100.000 đồng một giờ, tiền lương một giờ làm thêm ban ngày vào ngày thường từ 150.000 đồng."),
    "98.1.b": Rule(("98.1.b",),
        "Làm thêm giờ vào ngày nghỉ hằng tuần được trả ít nhất bằng 200% đơn giá tiền lương hoặc tiền lương thực trả theo công việc đang làm.",
        "Nếu lịch làm việc ấn định thứ Ba là ngày nghỉ hằng tuần, làm thêm ngày đó được xét theo mức dành cho ngày nghỉ hằng tuần."),
    "98.1.c": Rule(("98.1.c",),
        "Làm thêm giờ vào ngày lễ, tết hoặc ngày nghỉ có hưởng lương được trả ít nhất bằng 300% đơn giá tiền lương hoặc tiền lương thực trả theo công việc đang làm. Với người hưởng lương ngày, mức đó chưa kể tiền lương của ngày nghỉ có hưởng lương.",
        "Khi tính tiền làm thêm ban ngày, cần xác định căn cứ tiền lương và cách trả lương trước khi cộng bất kỳ khoản nào."),
    "98.2": Rule(("98.2",),
        "Làm việc vào ban đêm được trả thêm ít nhất 30% tiền lương tính theo đơn giá hoặc tiền lương thực trả theo công việc của ngày làm việc bình thường. Khoản này quy định tiền làm ban đêm. Khi có làm thêm giờ ban đêm, cần xét thêm khoản 3.",
        "Ca làm việc ban đêm trong thời giờ làm việc bình thường vẫn phát sinh khoản trả thêm này."),
    "98.3": Rule(("98.3", "98.1", "98.2"),
        "Làm thêm giờ vào ban đêm được trả theo khoản 1 và khoản 2, cộng thêm 20% tiền lương tính theo đơn giá hoặc tiền lương theo công việc làm vào ban ngày của loại ngày tương ứng. Loại ngày có thể là ngày làm việc bình thường, ngày nghỉ hằng tuần hoặc ngày lễ, tết.",
        "Với giờ làm thêm ban đêm vào ngày nghỉ hằng tuần, cần xác định riêng tiền lương ban ngày tương ứng để tính khoản 20%."),
    "98.4": Rule(("98.4",),
        "Chính phủ quy định chi tiết Điều 98. Để tính số tiền thực tế cần đối chiếu cả quy định chi tiết và dữ liệu tiền lương, thời giờ, loại ngày.",
        "Một bảng lương cụ thể cần có giờ làm, ngày nghỉ theo lịch và phương thức trả lương."),
    "111.1": Rule(("111.1",),
        "Thông thường người lao động được nghỉ ít nhất 24 giờ liên tục mỗi tuần. Nếu chu kỳ lao động đặc biệt khiến họ không thể nghỉ hằng tuần, người sử dụng lao động phải bảo đảm bình quân mỗi tháng ít nhất 04 ngày nghỉ.",
        "Khi áp dụng ngoại lệ do chu kỳ lao động, cần kiểm tra bình quân ngày nghỉ theo tháng."),
    "111.2": Rule(("111.2",),
        "Người sử dụng lao động có quyền sắp xếp ngày nghỉ hằng tuần vào Chủ nhật hoặc một ngày xác định khác trong tuần. Lịch này phải ghi trong nội quy lao động.",
        "Thứ Ba có thể là ngày nghỉ hằng tuần nếu nội quy lao động ấn định ngày đó."),
    "111.3": Rule(("111.3", "112.1"),
        "Nếu ngày nghỉ hằng tuần trùng ngày lễ, tết thuộc khoản 1 Điều 112, người lao động được nghỉ bù ngày nghỉ hằng tuần vào ngày làm việc kế tiếp.",
        "Nếu ngày liền sau cũng là ngày lễ và ngày làm việc kế tiếp là thứ Ba, ngày nghỉ bù là thứ Ba."),
    "400": Rule(("98.1.c", "112.1.đ"),
        "Điểm đ khoản 1 Điều 112 xác định ngày 2/9 thuộc dịp nghỉ Quốc khánh. Điểm c khoản 1 Điều 98 quy định mức trả làm thêm ngày lễ ít nhất 300%. Đối với người hưởng lương ngày, mức đó chưa kể tiền lương ngày lễ. Cần biết hình thức trả lương và giờ làm để xác định số tiền.",
        "Hai người cùng làm vào ngày 2/9 có thể có cách thể hiện tiền làm thêm và tiền ngày lễ khác nhau trên bảng lương."),
}
COMBINED = {
    "98": ("98.1.a", "98.1.b", "98.1.c", "98.2", "98.3", "98.4"),
    "98.1": ("98.1.a", "98.1.b", "98.1.c"),
    "111": ("111.1", "111.2", "111.3"),
}

LAW = r"(?:blld|bo luat lao dong)(?: (?:nam )?2019| (?:so )?45 2019 qh 14)?"
LOCATOR = (rf"(?:diem (?P<point>[a-z]|chu_dd) )?(?:khoan (?P<clause>\d+) )?"
           rf"dieu (?P<article>98|111)(?: (?:cua )?{LAW})?")
QUERY = r"(?:quy dinh (?:ve )?gi|noi ve gi|co noi dung gi|la gi|quy dinh nhu the nao)"
LOOKUP = rf"(?:theo |tra cuu |noi dung |trich dan )?{LOCATOR}(?: {QUERY})?"
RATE_QUERIES = (
    rf"theo {LOCATOR} (?:muc toi thieu|muc luong|tien luong)(?: la)? bao nhieu",
    rf"(?:tien luong|muc luong)(?: lam them gio| lam viec vao ban dem)? theo {LOCATOR}(?: la)? bao nhieu",
)
PREFIX = rf"theo {LOCATOR} "
PAY = (r"\b(?:lam them gio|tien luong lam them|lam viec vao ban dem)\b"
       r"|\b(?:lam viec|di lam)\b.*\b2 9\b.*\d+\s*phan tram\b")
WEEK = r"\bnghi (?:hang|moi) tuan\b|\bnghi\b.*\b(?:gio lien tuc|gio moi tuan)\b"
EXPLICIT = r"\bdieu (?:98|111)\b"
LABOR = r"\b(?:bo luat lao dong|blld|45 2019 qh14)\b"
FOREIGN_LAW = r"\b(?:blds|bo luat dan su|blhs|bo luat hinh su)\b"
WORKER = r"(?:nguoi lao dong|nld)"
DAY_TYPE = {
    "ngay thuong": ("98.1.a", 150),
    "ngay lam viec binh thuong": ("98.1.a", 150),
    "ngay nghi hang tuan": ("98.1.b", 200),
    "ngay nghi le": ("98.1.c", 300),
    "ngay le": ("98.1.c", 300),
    "ngay le tet": ("98.1.c", 300),
    "ngay nghi le tet": ("98.1.c", 300),
    "ngay nghi co huong luong": ("98.1.c", 300),
}
WORK_DAY = "|".join(sorted(DAY_TYPE, key=len, reverse=True))
RATE = r"(?P<rate>\d{1,3}) phan tram (?:tien luong|luong)"
AT_LEAST = r"(?:it nhat|toi thieu) (?:bang )?"
HOLD = (
    "Hãy tách số điều, khoản hoặc điểm và nêu riêng nhận định cần kiểm tra. Nếu cần tính số tiền, "
    "hãy ghi rõ loại ngày, giờ làm, căn cứ tiền lương và cách trả lương. "
    "Nếu cần xác định phiên bản áp dụng, hãy nêu ngày xảy ra sự việc."
)
WRONG_LOCATION = "Điều, khoản hoặc điểm nêu trong câu chưa khớp với quy định dùng để đánh giá nhận định."


def _join(groups):
    fields = groups["article"], groups["clause"], groups["point"]
    if fields[2] and fields[1] is None:
        return ""
    return ".".join(field for field in fields if field is not None)


def _location(unit):
    article, clause, *point = unit.split(".")
    label = f"Điều {article}"
    if clause:
        label = f"khoản {clause} {label}"
    if point:
        label = f"điểm {point[0]} {label}"
    return label


def _render(raw, key, result, explicit=None):
    if explicit is not None:
        primary = "98.1.c" if key == "400" else key
        if not explicit or not (primary == explicit or primary.startswith(explicit + ".")):
            return Reading(raw, 0, (), WRONG_LOCATION)
    if key in COMBINED:
        selected = [RULES[k] for k in COMBINED[key]]
        units = tuple(dict.fromkeys(unit for rule in selected for unit in rule.units))
        if "98.1" in units:
            units = tuple(unit for unit in units if unit != "98.1")
        rule = Rule(units, " ".join(row.explanation for row in selected), selected[0].example)
    else:
        rule = RULES[key]
    locators = ", ".join(_location(unit) for unit in rule.units)
    body = (f"**Căn cứ.** {locators}, Bộ luật Lao động số {EDITION}.\n\n"
            f"**Giải thích.** {rule.explanation}\n\n**Ví dụ.** {rule.example}\n\n{SOURCE_NOTE}")
    return Reading(raw, result, rule.units, body)


def sunday_overlap(raw):
    return _render(raw, "sunday", -1)


def _rate(raw, key, text):
    # A valid locator for a different topic does not substantiate a rate.
    if key not in {"98", "98.1", "98.1.a", "98.1.b", "98.1.c", "98.2", "98.3"}:
        return Reading(raw, 0, (), WRONG_LOCATION + " Hãy kiểm tra căn cứ về tiền lương.")
    if "lam viec vao ban dem" in text and key not in {"98", "98.2"}:
        return Reading(raw, 0, (), WRONG_LOCATION + " Hãy phân biệt làm việc ban đêm với làm thêm giờ.")
    if "lam them gio" in text and key == "98.2":
        return _render(raw, "rate", 2)
    return _render(raw, key, 2)


def _holding(raw):
    return Reading(raw, 0, (), HOLD)


def _prepared(raw):
    text = unicodedata.normalize("NFC", raw).lower()
    if "chu_dd" in text or "ddphu" in text:
        return ""
    # Distinguish the letter đ from d and preserve the percent sign's meaning.
    text = re.sub(r"\b(điểm|diem) đ\b", r"\1 chu_dd", text)
    text = re.sub(r"(?<![+\-.,\d])(\d{1,3})\s*%", r"\1 phan tram ", text)
    text = re.sub(r"\b0?2/0?9\b(?!/)", "2 9", text)
    text = re.sub(r"\b45/2019/qh14\b", "45 2019 qh14", text)
    return text


def parse(raw):
    """Return None for questions owned by another router."""
    prepared = _prepared(raw)
    folded = " ".join(fold(prepared or raw).replace("_", "").split())
    domain = bool(re.search(LABOR, folded))
    explicit_number = bool(re.search(EXPLICIT, folded))
    wage = bool(re.search(PAY, folded))
    weekly = bool(re.search(WEEK, folded)) and "nghi bu" not in folded
    if "nghi bu" in folded and not (domain and re.search(r"\bdieu 98\b", folded)):
        return None
    if not (domain and explicit_number or wage or weekly):
        return None
    if (len(raw) > 2500 or not prepared or re.search(FOREIGN_LAW, folded)
            or re.search(r"\b(?:bo luat lao dong|blld)(?: nam)? (?!2019\b|45 2019 qh14\b)\d{4}\b", folded)):
        return _holding(raw)
    text = strip_prompt(prepared.replace("chu_dd", "chudd"))
    locator = LOCATOR.replace("chu_dd", "chudd")
    if explicit_number and not domain:
        return _holding(raw)

    if match := re.fullmatch(LOOKUP.replace(LOCATOR, locator), text):
        key = _join(match.groupdict())
        if key in RULES or key in COMBINED:
            return _render(raw, key, 2)
        return _holding(raw)
    for query in RATE_QUERIES:
        if match := re.fullmatch(query.replace(LOCATOR, locator), text):
            key = _join(match.groupdict())
            return _rate(raw, key, text)
    explicit = None
    if match := re.match(PREFIX.replace(LOCATOR, locator), text):
        explicit = _join(match.groupdict())
        text = text[match.end():]

    worker = rf"(?:{WORKER} )?"
    if match := re.fullmatch(
        rf"{worker}lam them gio (?:vao )?(?P<day>{WORK_DAY}) duoc tra (?:luong )?(?:{AT_LEAST})?bao nhieu(?: phan tram)?",
        text,
    ):
        key, _ = DAY_TYPE[match["day"]]
        return _render(raw, key, 2, explicit)
    if re.fullmatch(rf"{worker}lam viec (?:vao )?ban dem duoc tra them (?:{AT_LEAST})?bao nhieu(?: phan tram)?", text):
        return _render(raw, "98.2", 2, explicit)
    if re.fullmatch(rf"{worker}lam them gio (?:vao )?ban dem (?:duoc tra luong the nao|tinh luong the nao)", text):
        return _render(raw, "98.3", 2, explicit)

    overtime = (rf"{WORKER} lam them gio (?:vao )?(?P<day>{WORK_DAY}) "
                rf"(?P<negative>khong )?duoc tra (?:luong )?{AT_LEAST}{RATE}")
    night = (rf"{WORKER} lam viec vao ban dem (?P<negative>khong )?"
             rf"duoc tra them {AT_LEAST}{RATE}")
    if re.search(r"\b0+ phan tram\b", text):
        return _holding(raw)
    if match := re.fullmatch(overtime, text):
        key, minimum = DAY_TYPE[match["day"]]
        supported = int(match["rate"]) <= minimum
        if match["negative"] and not supported:
            return _holding(raw)
        return _render(raw, key, 1 if supported and not match["negative"] else -1, explicit)
    if match := re.fullmatch(night, text):
        supported = int(match["rate"]) <= 30
        if match["negative"] and not supported:
            return _holding(raw)
        return _render(raw, "98.2", 1 if supported and not match["negative"] else -1, explicit)
    all_holiday = r"moi truong hop lam viec ngay 2 9 duoc tra it nhat (?:bang )?400 phan tram (?:tien )?luong"
    if re.fullmatch(all_holiday, text):
        return _render(raw, "400", -1, explicit)
    sunday = rf"{WORKER} (?:luon duoc nghi hang tuan vao chu nhat|duoc nghi hang tuan vao chu nhat trong moi truong hop)"
    if re.fullmatch(sunday, text):
        return _render(raw, "111.2", -1, explicit)
    alternate = (r"nguoi su dung lao dong co the bo tri ngay nghi hang tuan vao ngay khac chu nhat "
                 r"neu ghi vao noi quy lao dong")
    if re.fullmatch(alternate, text):
        return _render(raw, "111.2", 1, explicit)
    hours = rf"{WORKER} (?P<always>luon )?duoc nghi it nhat 24 gio lien tuc moi tuan"
    if match := re.fullmatch(hours, text):
        return _render(raw, "111.1", -1 if match["always"] else 1, explicit)
    if re.fullmatch(rf"{worker}lam them gio (?:vao )?ban dem chi duoc tra them 20 phan tram (?:tien )?luong", text):
        return _render(raw, "98.3", -1, explicit)
    return _holding(raw)


def examples():
    """Open synthetic probes for each supported body and verdict in the source card."""
    lookups = [
        "Điều 98", "Khoản 1 Điều 98", "Điểm a khoản 1 Điều 98", "Điểm b khoản 1 Điều 98",
        "Điểm c khoản 1 Điều 98", "Khoản 2 Điều 98", "Khoản 3 Điều 98", "Khoản 4 Điều 98",
        "Điều 111", "Khoản 1 Điều 111", "Khoản 2 Điều 111", "Khoản 3 Điều 111",
    ]
    probes = [f"{label} Bộ luật Lao động 2019 quy định gì?" for label in lookups]
    for day, threshold in (("ngày thường", 150), ("ngày nghỉ hằng tuần", 200), ("ngày nghỉ lễ", 300)):
        probes.extend(
            f"Người lao động làm thêm giờ vào {day} được trả ít nhất {value}% tiền lương. Đúng hay sai?"
            for value in (threshold, threshold + 1)
        )
    return probes + [
        "Người lao động làm việc vào ban đêm được trả thêm ít nhất 30% tiền lương. Đúng hay sai?",
        "Người lao động làm việc vào ban đêm được trả thêm ít nhất 31% tiền lương. Đúng hay sai?",
        "Người lao động được nghỉ hằng tuần vào Chủ nhật trong mọi trường hợp. Đúng hay sai?",
        "Người sử dụng lao động có thể bố trí ngày nghỉ hằng tuần vào ngày khác Chủ nhật nếu ghi vào nội quy lao động. Đúng hay sai?",
        "Người lao động được nghỉ ít nhất 24 giờ liên tục mỗi tuần. Đúng hay sai?",
        "Người lao động luôn được nghỉ ít nhất 24 giờ liên tục mỗi tuần. Đúng hay sai?",
        "Mọi trường hợp làm việc ngày 2/9 được trả ít nhất 400% lương. Đúng hay sai?",
        "Người lao động làm thêm giờ vào ban đêm chỉ được trả thêm 20% tiền lương. Đúng hay sai?",
    ]
