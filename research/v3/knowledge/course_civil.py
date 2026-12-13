"""Bounded civil propositions with separate truth, source and explanation fields."""
from dataclasses import dataclass
from hashlib import sha256
import re

from .course_claims import strip_prompt

PINS = {
    16: "c1df34d9997755bdec1918e7b56540ee73979d5112f7a23bd0eedee428cab182",
    20: "8153a6762f91f604c618325b68494e37c2c5aae671b7e6c4ae7b8b3d23865cbf",
    21: "adb3def560abe232b132764fb92343682eda76168bef2292e92b08bf311fcc11",
    119: "ad0542909c07dd8092d30890e06a193e73bd4b292a494d0a8576947d88b1c346",
}


@dataclass(frozen=True)
class CivilProof:
    article: int
    clause: int | None
    verdict: bool | None
    reason: str
    example: str

    @property
    def references(self):
        return (f"BLDS2015_D{self.article}",)

    def render(self, docs):
        if len(docs) != 1:
            return None
        d = docs[0]
        if (d.doc_id != self.references[0] or d.doc_type != "article" or not d.is_active
                or d.law_code != "BLDS2015" or d.article_number != self.article
                or d.source_doc != "91/2015/QH13" or d.effective_date != "2017-01-01"
                or d.verification_status != "verified_official"
                or sha256(" ".join(d.content.split()).encode()).hexdigest() != PINS[self.article]):
            return None
        lead = {True:"ĐÚNG.\n\n", False:"SAI.\n\n", None:""}[self.verdict]
        clause = f"Khoản {self.clause} " if self.clause else ""
        return (f"{lead}**Căn cứ pháp lý.** {clause}Điều {self.article} Bộ luật Dân sự 2015.\n\n"
                f"**Giải thích.** {self.reason}\n\n**Ví dụ.** {self.example}")


def transaction(verdict):
    return CivilProof(119, None, verdict,
        "Giao dịch dân sự có thể thể hiện bằng lời nói, văn bản hoặc hành vi cụ thể. "
        "Thông điệp dữ liệu đáp ứng quy định của pháp luật về giao dịch điện tử được coi là văn bản. "
        "Nếu luật yêu cầu văn bản có công chứng, chứng thực hoặc đăng ký thì phải tuân theo yêu cầu đó.",
        "Khi mua một chai nước tại quầy, khách có thể thỏa thuận bằng lời, trả tiền và nhận hàng "
        "mà không cần ký hợp đồng bằng văn bản.")


_REF = (r"theo (?:(?:khoan )(?P<clause>[0-9]{1,3}) )?dieu (?P<article>[0-9]{1,4}) "
        r"(?P<code>blds|bo luat dan su|blhs|bo luat hinh su)(?: (?:nam )?(?P<year>[0-9]{4}))?")


def split_reference(query):
    text = strip_prompt(query)
    m = re.fullmatch(_REF + r" (?P<body>.+)", text) or re.fullmatch(r"(?P<body>.+?) " + _REF, text)
    return (m["body"], m) if m else (text, None)


def civil_form(query):
    text, ref = split_reference(query)
    result = _civil_claim(text)
    if not ref:
        return result
    if (result and result.verdict is not None and ref["code"] in ("blds", "bo luat dan su")
            and ref["year"] in (None, "2015") and str(result.article) == ref["article"]
            and (not ref["clause"] or ref["clause"] == str(result.clause))):
        return result
    return None


def _civil_claim(text):
    if m := re.fullmatch(r"(?:nguoi chua thanh nien|tre em|tre so sinh) (khong )?co nang luc phap luat dan su", text):
        return CivilProof(16, 3, not m[1],
            "Năng lực pháp luật dân sự của cá nhân có từ khi sinh ra. Chưa thành niên không tước bỏ "
            "khả năng có quyền và nghĩa vụ dân sự.",
            "Một trẻ sơ sinh có thể có tài sản của mình. Việc tự giao dịch lại phụ thuộc năng lực hành vi.")
    if re.fullmatch(r"nguoi chua du (?:18|muoi tam) tuoi la (?:nguoi )?chua thanh nien", text):
        return CivilProof(21, 1, True, "Người chưa đủ 18 tuổi là người chưa thành niên.",
                          "Một người 17 tuổi vẫn chưa bước qua mốc sinh nhật thứ 18.")
    if re.fullmatch(r"(?:moi|tat ca(?: cac)?) giao dich dan su (?:deu )?(?:bat buoc )?phai "
                    r"(?:duoc )?lap (?:thanh|bang|duoi (?:dang|hinh thuc)) van ban", text) or re.fullmatch(
                    r"hinh thuc (?:cua )?giao dich dan su chi (?:co the )?la (?:bang )?van ban", text):
        return transaction(False)
    if re.fullmatch(r"giao dich dan su co the (?:duoc )?(?:the hien|xac lap) bang "
                    r"(?:loi noi|van ban|hanh vi cu the)", text):
        return transaction(True)
    if re.fullmatch(r"dieu 119 (?:bo luat dan su|blds)(?: nam)? 2015 (?:quy dinh|noi ve) gi", text):
        return transaction(None)
    if re.fullmatch(r"(?:moi|tat ca(?: cac)?) ca nhan (?:deu )?co nang luc phap luat dan su nhu nhau", text):
        return CivilProof(16, 2, True,
            "Mọi cá nhân bình đẳng về khả năng có quyền và nghĩa vụ dân sự. "
            "Điều này không có nghĩa họ có tài sản giống nhau hoặc đều tự mình giao dịch được như nhau.",
            "Trẻ sơ sinh và người lớn đều có thể có quyền sở hữu tài sản. "
            "Việc ai được tự mình xác lập giao dịch là vấn đề năng lực hành vi dân sự.")
    if (m := re.fullmatch(r"nang luc phap luat dan su cua ca nhan (?:co|phat sinh) tu khi "
                          r"(?:(?:nguoi do|ca nhan) )?(?:duoc )?sinh ra(?: va cham dut khi (?:nguoi do )?chet)?"
                          r"|nang luc phap luat dan su cua ca nhan cham dut khi (?:nguoi do )?chet", text)) or (
            re.fullmatch(r"ca nhan chi co nang luc phap luat dan su (?:tu )?khi (?:du )?(?:18|muoi tam) tuoi"
                         r"|nang luc phap luat dan su cua ca nhan chi (?:co|phat sinh) tu khi (?:du )?18 tuoi", text)):
        return CivilProof(16, 3, bool(m),
            "Năng lực pháp luật dân sự có từ khi cá nhân sinh ra và chấm dứt khi người đó chết. "
            "Khả năng có quyền không đòi hỏi phải chờ đến tuổi thành niên.",
            "Một em bé có thể có tài sản của mình dù chưa thể tự ký hợp đồng.")
    if re.fullmatch(r"(?:moi|tat ca(?: cac)?) nguoi (?:thanh nien|tu du 18 tuoi tro len) "
                    r"(?:deu )?co (?:day du nang luc hanh vi dan su|nang luc hanh vi dan su day du)", text):
        return CivilProof(20, 2, False,
            "Năng lực hành vi dân sự đầy đủ là nguyên tắc đối với người thành niên. "
            "Từ “mọi” bỏ qua các ngoại lệ mà chính khoản này dẫn chiếu.",
            "Người đã thành niên nhưng bị Tòa án tuyên mất năng lực hành vi dân sự là một ngoại lệ.")
    if re.fullmatch(r"nguoi tu du (?:18|muoi tam) tuoi tro len la (?:nguoi )?thanh nien"
                    r"|nguoi thanh nien la nguoi tu du (?:18|muoi tam) tuoi tro len", text):
        return CivilProof(20, 1, True, "Mốc tính tuổi thành niên là đủ 18 tuổi.",
                          "Ngay khi tròn 18 tuổi, một người đã đạt mốc thành niên.")
    if m := re.fullmatch(r"nguoi (?:du )?([1-9][0-9]?) tuoi (khong phai )?la (?:nguoi )?(chua )?thanh nien", text):
        age, minor = int(m[1]), bool(m[3])
        relation = "chưa đạt" if age < 18 else "đã đạt"
        return CivilProof(21 if minor else 20, 1, ((age < 18) == minor) != bool(m[2]),
                          f"Người {age} tuổi {relation} mốc đủ 18 tuổi. "
                          + ("Người chưa thành niên là người chưa đủ 18 tuổi." if minor
                             else "Người thành niên là người từ đủ 18 tuổi trở lên."),
                          "Ngày trước sinh nhật thứ 18, người đó chưa thành niên. "
                          "Đến sinh nhật thứ 18 thì đã thành niên.")
    return None
