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
    return CivilProof(119, 1 if verdict is not None else None, verdict,
        "Giao dịch dân sự có thể thể hiện bằng lời nói, văn bản hoặc hành vi cụ thể. "
        "Thông điệp dữ liệu đáp ứng quy định của pháp luật về giao dịch điện tử được coi là văn bản. "
        "Nếu luật yêu cầu văn bản có công chứng, chứng thực hoặc đăng ký thì phải tuân theo yêu cầu đó.",
        "Khi mua một chai nước tại quầy, khách có thể thỏa thuận bằng lời, trả tiền và nhận hàng "
        "mà không cần ký hợp đồng bằng văn bản.")


_REF = (r"theo (?:diem (?P<point>[a-z]) )?(?:(?:khoan )(?P<clause>[0-9]{1,3}) )?dieu (?P<article>[0-9]{1,4}) (?:cua )?"
        r"(?P<code>blds|bo luat dan su|blhs|bo luat hinh su)(?: (?:nam )?(?P<year>[0-9]{4}))?")


def split_reference(query):
    text = strip_prompt(query)
    text = re.sub(r"^(?:can cu vao|can cu|dua vao) ", "theo ", text)
    text = re.sub(r" (?:can cu theo|can cu vao) (?=(?:khoan |dieu ))", " theo ", text)
    if "(" in query and ")" in query:
        text = re.sub(r" (?=(?:khoan [0-9]+ )?dieu [0-9]+ (?:blds|bo luat dan su|blhs|bo luat hinh su)(?: |$))",
                      " theo ", text, count=1) if "theo " not in text else text
    m = re.fullmatch(_REF + r" (?:thi )?(?P<body>.+)", text) or re.fullmatch(r"(?P<body>.+?) " + _REF, text)
    return (m["body"], m) if m else (text, None)


def civil_form(query):
    from .course_inheritance import recognize
    if claim := recognize(query):
        return claim
    text, ref = split_reference(query)
    if ref and ref["point"]:
        return None
    result = _civil_claim(text)
    if not ref:
        return result
    if (result and result.verdict is not None and ref["code"] in ("blds", "bo luat dan su")
            and ref["year"] in (None, "2015") and str(result.article) == ref["article"]
            and (not ref["clause"] or ref["clause"] == str(result.clause))):
        return result
    return None


def _minor_transactions(text):
    """Evaluate only a universal quantifier or an explicitly identified exception."""
    m = re.fullmatch(
        r"nguoi (?:du )?([1-9]|1[0-7]) tuoi (khong )?(?:duoc|co the) tu (?:minh )?"
        r"(?:xac lap|thuc hien|xac lap va thuc hien) (moi giao dich dan su|bat ky giao dich dan su nao|"
        r"giao dich (?:dan su )?lien quan den (?:bat dong san|dong san phai dang ky) "
        r"(?:ma )?khong can (?:su )?dong y cua nguoi dai dien theo phap luat)", text)
    if not m:
        return None
    age, negative, act = int(m[1]), bool(m[2]), m[3]
    never = act.startswith("bat ky")
    if negative != never:
        return None
    if age < 6:
        return CivilProof(21, 2, never,
            "Với người chưa đủ 6 tuổi, người đại diện theo pháp luật xác lập và thực hiện giao dịch. "
            "Quy tắc về đại diện này chưa đủ để kết luận một giao dịch cụ thể bị vô hiệu.",
            "Khi giao kết hợp đồng mua nhà cho trẻ 5 tuổi, người đại diện theo pháp luật thực hiện thay trẻ.")
    if age < 15:
        return CivilProof(21, 3, False,
            f"Người {age} tuổi thuộc nhóm từ đủ 6 đến chưa đủ 15 tuổi. Giao dịch của nhóm này cần "
            "người đại diện theo pháp luật đồng ý, trừ giao dịch phục vụ nhu cầu sinh hoạt hàng ngày "
            "phù hợp với lứa tuổi.",
            "Trẻ có thể tự mua một cây bút để học. Mua nhà nằm ngoài ngoại lệ sinh hoạt hàng ngày.")
    return CivilProof(21, 4, False,
        f"Người {age} tuổi thuộc nhóm từ đủ 15 đến chưa đủ 18 tuổi. Họ có thể tự giao dịch, "
        "nhưng cần người đại diện theo pháp luật đồng ý khi giao dịch liên quan đến bất động sản, "
        "động sản phải đăng ký và giao dịch khác mà luật yêu cầu phải có sự đồng ý ấy.",
        "Học sinh 16 tuổi có thể tự mua vở. Khi bán nhà thuộc sở hữu của mình, người đó cần "
        "sự đồng ý của người đại diện theo pháp luật.")


def _civil_claim(text):
    if minor := _minor_transactions(text):
        return minor
    if re.fullmatch(r"(?:moi|tat ca(?: cac)?) (?:ca nhan|nguoi) (?:deu )?co nang luc hanh vi dan su nhu nhau",text):
        return CivilProof(21,None,False,
            "Năng lực hành vi dân sự liên quan tới việc tự mình xác lập và thực hiện giao dịch. "
            "Phạm vi đó thay đổi theo độ tuổi. Cần phân biệt với khả năng có quyền và nghĩa vụ dân sự.",
            "Trẻ 5 tuổi phải thông qua người đại diện theo pháp luật. Người 16 tuổi thường có thể "
            "tự mua đồ dùng học tập, nhưng vẫn phải tuân theo các ngoại lệ luật định.")
    if re.fullmatch(r"(?:moi |tat ca )?nguoi chua thanh nien (?:deu )?khong co nang luc hanh vi dan su",text):
        return CivilProof(21,4,False,
            "Chưa thành niên không đồng nghĩa với không thể tự giao dịch. Người từ đủ 15 đến chưa đủ "
            "18 tuổi được tự giao dịch, trừ bất động sản, động sản phải đăng ký và các giao dịch khác "
            "mà luật yêu cầu người đại diện theo pháp luật đồng ý.",
            "Một học sinh 16 tuổi có thể tự mua vở để học.")
    if re.fullmatch(r"(?:(?:moi |tat ca )?nguoi chua thanh nien (?:deu )?|nguoi chua du (?:6|sau) tuoi )"
                    r"co the tu minh xac lap (?:moi )?giao dich dan su",text) and (
            "chua du" in text or text.startswith(("moi ","tat ca ")) and "moi giao dich" in text):
        return CivilProof(21,2,False,
            "Giao dịch dân sự của người chưa đủ sáu tuổi do người đại diện theo pháp luật xác lập và thực hiện.",
            "Một trẻ 5 tuổi chưa thể tự xác lập hợp đồng mua bán.")

    if m := re.fullmatch(r"(?:nguoi chua thanh nien|tre em|tre so sinh) (khong )?co nang luc phap luat dan su", text):
        return CivilProof(16, 3, not m[1],
            "Năng lực pháp luật dân sự của cá nhân có từ khi sinh ra. Chưa thành niên không tước bỏ "
            "khả năng có quyền và nghĩa vụ dân sự.",
            "Một trẻ sơ sinh có thể có tài sản của mình. Việc tự giao dịch lại phụ thuộc năng lực hành vi.")
    if re.fullmatch(r"nguoi chua du (?:18|muoi tam) tuoi la (?:nguoi )?chua thanh nien"
                    r"|nguoi chua thanh nien la nguoi chua du (?:18|muoi tam) tuoi", text):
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
    if re.fullmatch(r"(?:moi|tat ca(?: cac)?) (?:ca nhan|nguoi) (?:deu )?co nang luc phap luat dan su nhu nhau", text):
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
    adult = r"(?:nguoi|ca nhan) (?:thanh nien|(?:tu )?du (?:18|muoi tam) tuoi(?: tro len)?)"
    if re.fullmatch(rf"(?:(?:moi|tat ca(?: cac)?) {adult} (?:deu |luon )?|nguoi nao du 18 tuoi deu |"
                    rf"{adult} (?:deu |luon |luon luon |nao cung ))"
                    r"co (?:day du nang luc hanh vi dan su|nang luc hanh vi dan su day du)", text):
        return CivilProof(20, 2, False,
            "Năng lực hành vi dân sự đầy đủ là nguyên tắc đối với người thành niên. "
            "Khẳng định tuyệt đối như vậy bỏ qua các ngoại lệ mà chính khoản này dẫn chiếu.",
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
