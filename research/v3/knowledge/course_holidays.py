"""Read holiday propositions against the original edition, never the incomplete F row."""
from dataclasses import dataclass
import re
import unicodedata

from .course_claims import fold, strip_prompt
from .labor_structure import OFFICIAL_URL, EDITION

# days, labels, teaching examples. Distinguish point đ before folding diacritics.
DAYS = {
    "a": (1, "Tết Dương lịch", "ngày 1/1 dương lịch"),
    "b": (5, "Tết Âm lịch", "5 ngày theo lịch nghỉ được quyết định từng năm"),
    "c": (1, "Ngày Chiến thắng", "ngày 30/4 dương lịch"),
    "d": (1, "Ngày Quốc tế lao động", "ngày 1/5 dương lịch"),
    "đ": (2, "Quốc khánh", "ngày 2/9 dương lịch và một ngày liền trước hoặc liền sau"),
    "e": (1, "Giỗ Tổ Hùng Vương", "ngày 10/3 âm lịch"),
}
TITLES = {
    "tet duong lich":"a", "tet am lich":"b", "chien thang":"c", "30 thang 4":"c",
    "quoc te lao dong":"d", "1 thang 5":"d", "quoc khanh":"đ", "gio to hung vuong":"e",
}
NUMBERS = {"mot":1, "hai":2, "ba":3, "bon":4, "nam":5, "muoi mot":11}
LAW = r"(?:blld|bo luat lao dong)(?: (?:nam )?2019)?"
TITLE = r"(?:le )?(?:ngay )?("+"|".join(TITLES)+r")"
WORKER = r"(?:nguoi lao dong|nld)"
COUNT = r"(0?[1-9]|1[0-9]|mot|hai|ba|bon|nam|muoi mot|may|bao nhieu)"
REST = r"ngay nghi hang tuan"
FEST = r"ngay (?:nghi )?le(?: tet)?"
SCHEDULE = "Thủ tướng Chính phủ quyết định cụ thể ngày nghỉ Tết Âm lịch và Quốc khánh hằng năm."
QUESTION = 2
NEED = ("Hãy nêu riêng ngày lễ và quy tắc cần kiểm tra. Với lịch của một năm cụ thể, cần thêm "
        "thông báo áp dụng và lịch làm việc. Tiền lương làm thêm giờ cần căn cứ riêng.")
SOURCE_NOTE = ("Phạm vi học tập theo bản gốc, chưa xác nhận hiệu lực cho từng vụ việc. "
               f"[Xem văn bản trên Cơ sở dữ liệu quốc gia về pháp luật]({OFFICIAL_URL})")


@dataclass(frozen=True)
class Reading:
    raw: str
    result: int
    units: tuple = ()
    body: str = NEED

    @property
    def label(self):
        return {1:"ĐÚNG.",-1:"SAI.",2:"",0:"CHƯA ĐỦ CĂN CỨ."}[self.result]


def relevant(raw):
    text = " ".join(fold(raw).split())
    return bool(re.search(r"\b(?:nghi (?:bu|le|tet|quoc khanh|gio to|ngay 1/5)|ngay (?:nghi )?le|"
                          r"gio to hung vuong|quoc khanh|tet (?:am|duong) lich|"
                          r"nghi (?:hang tuan|huong nguyen luong)|nghi (?:vao )?ngay (?:0?1/0?5|30/0?4))\b",text)
                or (re.search(r"\bdieu 11[12]\b",text) and re.search(r"\b"+LAW+r"\b",text)))


def _number(s):
    return int(s) if s.isdigit() else NUMBERS.get(s)


def _point(key):
    days, title, dates = DAYS[key]
    reason = f"Người lao động được nghỉ hưởng nguyên lương {days} ngày dịp {title}, gồm {dates}."
    example = "Nếu ngày lễ nằm giữa tuần làm việc thì ngày đó vẫn là ngày nghỉ có hưởng nguyên lương."
    units = ("112.1", "112.1."+key)
    if key in ("b","đ"):
        units += ("112.3",)
        reason += " "+SCHEDULE
        example = ("Nếu lịch áp dụng chọn 3/9 thì hai ngày lễ là 2/9 và 3/9. Không mặc nhiên nghỉ cả 1/9."
                   if key=="đ" else "Một kỳ nghỉ kéo dài 9 ngày có thể gồm cả ngày nghỉ hằng tuần. "
                   "Không thể tính cả 9 ngày là ngày lễ.")
    if key=="e":
        example = "Cùng là ngày 10/3 nhưng lịch dương và lịch âm có thể chỉ hai ngày khác nhau."
    return units, reason, example


def _locators(units):
    labels=[]
    for unit in units:
        if unit=="112.1" and any(s.startswith("112.1.") for s in units):
            continue
        parts=unit.split(".")
        prefix=f"điểm {parts[2]} " if len(parts)==3 else ""
        labels.append(f"{prefix}khoản {parts[1]} Điều {parts[0]}")
    return ", ".join(labels)


def parse(raw):
    from . import labor_reading
    pay = labor_reading.parse(raw)
    if pay is not None:
        return pay
    text = " ".join(fold(raw).split())
    if re.search(r"\b(?:bo luat lao dong|blld|45/2019/qh14)\b", text):
        if not relevant(raw):
            # Never let an unresolved request default to inference from F or a
            # different code with the same article number.
            return Reading(raw,0,(),"Cần kiểm tra đầy đủ điều khoản và phiên bản Bộ luật Lao động "
                           "cho câu này. Hãy tách từng nhận định và nêu ngày xảy ra sự việc.")
        if re.search(r"\b2027\b|\b52/2026/qh16\b", text):
            return Reading(raw,0,(),"Đề có mốc sửa đổi. Hãy đối chiếu văn bản sửa đổi, ngày hiệu lực "
                           "và lịch nghỉ áp dụng. Không thể lấy số ngày trong bản gốc cho mọi năm.")
    if not relevant(raw):
        return None
    if len(raw)>2500:
        return Reading(raw,0)
    text=unicodedata.normalize("NFC",raw).lower()
    if "ddphu" in text:
        return Reading(raw,0)
    text=re.sub(r"\b(điểm|diem)\s+đ\b",r"\1 ddphu",text)
    text=re.sub(r"\b(0?[1-9]|10|30)/(0?[1-9]|1[012])\b",
                lambda m:f"{int(m[1])} tháng {int(m[2])}",text)
    text=strip_prompt(text)
    locator=None
    cite=re.match(rf"^theo (?:diem (ddphu|[a-z]) )?(?:khoan ([1-9]) )?dieu (11[12]) {LAW} ",text)
    if cite:
        point,clause,article=cite.groups()
        if point and not clause:
            return Reading(raw,0)
        locator=".".join(s for s in (article,clause,"đ" if point=="ddphu" else point) if s)
        text=text[cite.end():]

    def answer(result,units,reason,example):
        # A cross-reference may support context without establishing the asserted rule.
        # Schedule authority does not itself determine the number of paid days.
        primary=units[:1] if units[0] in ("111.3","112.2","112.3") else units
        if len(units)>1 and units[1].startswith("112.1."):
            if units[0]=="112.1":
                primary=tuple(u for u in units if u.startswith("112.1."))
        if locator and not any(loc==locator or loc.startswith(locator+".") for loc in primary):
            return Reading(raw,0,(),"Điều, khoản hoặc điểm được nêu chưa khớp với nhận định. "
                                  "Hãy kiểm tra cả ký hiệu d và đ, rồi gửi lại riêng từng ý.")
        if result is True or result is False:
            result=1 if result else -1
        body=(f"**Căn cứ.** {_locators(units)}, Bộ luật Lao động số {EDITION}.\n\n"
              f"**Giải thích.** {reason}\n\n**Ví dụ.** {example}\n\n{SOURCE_NOTE}")
        return Reading(raw,result,units,body)

    def day(key,result):
        return answer(result,*_point(key))

    if re.fullmatch(rf"dieu 112 {LAW} quy dinh gi",text):
        return answer(QUESTION,("112.1","112.2","112.3"),
                      "Có 6 dịp nghỉ hưởng nguyên lương với tổng cộng 11 ngày theo khoản 1. "
                      "Khoản 2 dành thêm hai ngày cho lao động nước ngoài làm việc tại Việt Nam. "+SCHEDULE,
                      "Quốc khánh có 2 ngày lễ. Số ngày nghỉ liên tiếp còn phụ thuộc lịch làm việc.")
    if m:=re.fullmatch(rf"dieu 112 {LAW} co {COUNT} khoan",text):
        return answer(QUESTION if _number(m[1]) is None else _number(m[1])==3,("112.1","112.2","112.3"),
                      "Điều này có 3 khoản về các ngày lễ được hưởng nguyên lương, ngày nghỉ thêm "
                      "của lao động nước ngoài và thẩm quyền quyết định lịch nghỉ.",
                      "Các điểm a đến e của khoản 1 cùng thuộc một khoản, kể cả điểm đ.")
    if locator in {"112.1."+k for k in DAYS} and text=="nguoi lao dong co duoc nghi le khong":
        return day(locator[-1],QUESTION)
    if m:=re.fullmatch(rf"(?:{WORKER} )?(khong |chi )?duoc nghi (?:viec )?(?:va )?"
                       rf"(?:huong nguyen luong )?(?:vao )?{TITLE}(?: {COUNT} ngay)?"
                       r"(?: huong nguyen luong)?",text):
        modifier,name,n=m.groups()
        key=TITLES[name]
        if (modifier and not n and modifier=="chi ") or (modifier=="khong " and n):
            return Reading(raw,0)
        if modifier=="chi " and "huong nguyen luong" not in text and (
                _number(n) is None or _number(n) >= DAYS[key][0]):
            return Reading(raw,0,(),"Bạn muốn hỏi số ngày lễ hưởng nguyên lương theo luật hay tổng "
                                  "số ngày nghỉ liên tiếp? Trường hợp thứ hai cần lịch làm việc và năm cụ thể.")
        if not n:
            return day(key,modifier!="khong ")
        return day(key,QUESTION if _number(n) is None else _number(n)==DAYS[key][0])
    if m:=re.fullmatch(rf"(?:{WORKER} )?nghi {TITLE} co duoc huong nguyen luong khong",text):
        return day(TITLES[m[1]],QUESTION)
    if re.fullmatch(r"(?:ngay )?quoc khanh luon duoc nghi ngay (?:1 thang 9 va 2|2 thang 9 va 3) thang 9",text):
        return day("đ",False)
    if m:=re.fullmatch(r"(?:ngay )?gio to hung vuong la ngay 10 thang 3 (am|duong) lich",text):
        return day("e",m[1]=="am")
    if m:=re.fullmatch(rf"(?:{WORKER} )?duoc nghi (?:le )?30 thang 4 va 1 thang 5 {COUNT} ngay",text):
        return answer(QUESTION if _number(m[1]) is None else _number(m[1])==2,("112.1","112.1.c","112.1.d"),
                      "Có 2 ngày lễ hưởng nguyên lương, ngày Chiến thắng 30/4 và ngày Quốc tế lao động 1/5.",
                      "Khi hai ngày này sát cuối tuần, số ngày nghỉ liên tục có thể lớn hơn 2.")
    if m:=re.fullmatch(rf"{WORKER} duoc nghi le tet huong nguyen luong {COUNT} ngay "
                       rf"theo khoan 1 dieu 112 {LAW}",text):
        return answer(QUESTION if _number(m[1]) is None else _number(m[1])==11,
                      ("112.1", *("112.1."+key for key in DAYS)),
                      "Tổng cộng 11 ngày. Tết Dương lịch 1 ngày, Tết Âm lịch 5 ngày, ngày Chiến thắng 1 ngày, "
                      "Quốc tế lao động 1 ngày, Quốc khánh 2 ngày và Giỗ Tổ Hùng Vương 1 ngày.",
                      "Một kỳ nghỉ Tết dài hơn 5 ngày có thể gồm cả ngày nghỉ hằng tuần.")
    if re.fullmatch(r"ai quyet dinh ngay nghi tet am lich va quoc khanh hang nam",text):
        return answer(QUESTION,("112.3","112.1.b","112.1.đ"),SCHEDULE,
                      "Biết lịch Quốc khánh năm trước chưa cho biết ngày liền kề được chọn cho năm sau.")
    foreign=re.fullmatch(rf"(?:nguoi )?lao dong (?:la nguoi )?nuoc ngoai lam viec tai viet nam "
                         rf"(?:chi )?duoc nghi them {COUNT} ngay le",text)
    if foreign or re.fullmatch(rf"khoan 2 dieu 112 {LAW} (?:noi ve ai|quy dinh gi)",text):
        n=_number(foreign[1]) if foreign else None
        return answer(QUESTION if n is None else n==2,("112.2","112.1"),
                      "Lao động là người nước ngoài làm việc tại Việt Nam có thêm 2 ngày nghỉ ngoài các "
                      "ngày tại khoản 1, gồm 1 ngày Tết cổ truyền dân tộc và 1 ngày Quốc khánh của nước họ.",
                      "Một lao động nước ngoài tại Việt Nam có thêm ngày Quốc khánh của nước mình "
                      "bên cạnh dịp Quốc khánh Việt Nam.")
    overlap=rf"(?:{REST} trung (?:voi )?{FEST}|{FEST} trung (?:voi )?{REST})"
    conclusion=rf"(?:thi )?(?:{WORKER} )?(?:(khong |luon )?duoc )?nghi bu"
    timing=r"(?: (vao ngay lam viec ke tiep|vao ngay hom sau|khi nao))?"
    if m:=re.fullmatch(rf"(?:neu )?({overlap}|{FEST} trung (?:voi )?chu nhat) {conclusion}{timing}",text):
        event,modal,when=m.groups()
        if ("chu nhat" in event or when=="vao ngay hom sau") and modal!="luon ":
            return Reading(raw,0)
        if when=="khi nao" and modal:
            return Reading(raw,0)
        if "chu nhat" in event:
            if locator and locator not in ("111","111.3"):
                return Reading(raw,0,(),labor_reading.WRONG_LOCATION)
            return labor_reading.sunday_overlap(raw)
        return answer(QUESTION if when=="khi nao" else (
            "chu nhat" not in event and modal!="khong " and when!="vao ngay hom sau"),
            ("111.3","112.1"),
            "Khi ngày nghỉ hằng tuần trùng ngày lễ, tết thuộc khoản 1 Điều 112, người lao động được "
            "nghỉ bù ngày nghỉ hằng tuần vào ngày làm việc kế tiếp. Phải xét lịch nghỉ áp dụng. "
            "Chủ nhật không mặc nhiên là ngày nghỉ hằng tuần của mọi người.",
            "Nếu Chủ nhật là ngày nghỉ hằng tuần và trùng 30/4, thứ Hai 1/5 cũng là ngày lễ, "
            "thứ Ba 2/5 là ngày làm việc kế tiếp thì nghỉ bù vào 2/5.")
    return Reading(raw,0)


def valid(proof):
    """Rebuild from the whole input, including negatives and supplied references."""
    return bool(isinstance(proof,Reading) and proof.units and proof.result
                and parse(proof.raw)==proof)
