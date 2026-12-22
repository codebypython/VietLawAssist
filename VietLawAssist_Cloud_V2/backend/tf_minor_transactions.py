"""Verify one universal statement about a minor's transactions and consent."""

import re

from VietLawAssist_Cloud_V2.backend.tf_obligations import CivilTest, _minor_ages
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search


_AGE = r"(?:\d{1,2}|muoi(?: (?:mot|hai|ba|bon|lam|sau|bay|tam|chin))?|[a-z]+) tuoi"
_BASIS = re.compile(
    r"^theo (?:(?:khoan [1-4] )?dieu (?:21|125) )"
    r"(?:blds|bo luat dan su)(?: (?:nam )?2015)? "
)
_NO_CONSENT = (
    r"(?:khong co su dong y cua nguoi dai dien(?: theo phap luat)?|"
    r"khong duoc nguoi dai dien(?: theo phap luat)? dong y)"
)
_UNIVERSAL_INVALIDITY = re.compile(
    rf"(?:bat ky|moi|tat ca(?: cac)?) giao dich(?: dan su)?(?: nao)? (?:do|cua) "
    rf"(?:nguoi|tre|tre em) (?P<age>{_AGE})(?: (?:tu )?(?:xac lap(?: thuc hien)?|thuc hien))? "
    rf"(?:(?:ma|khi) )?{_NO_CONSENT} (?:deu |luon )?(?:duong nhien |tu dong )?vo hieu"
)
_RULES = {
    2: (
        "Người chưa đủ 6 tuổi do người đại diện theo pháp luật xác lập, thực hiện giao dịch. "
        "Giao dịch đáp ứng nhu cầu thiết yếu hàng ngày của người chưa đủ 6 tuổi được bảo vệ "
        "theo điểm a khoản 2 Điều 125 BLDS 2015.",
        "Trẻ 5 tuổi tự mua một chai nước uống giá thông thường để đáp ứng nhu cầu thiết yếu hàng ngày. "
        "Riêng lý do thiếu đại diện không làm giao dịch này vô hiệu.",
    ),
    3: (
        "Người từ đủ 6 tuổi đến chưa đủ 15 tuổi cần sự đồng ý của người đại diện theo pháp luật "
        "khi xác lập, thực hiện giao dịch, trừ giao dịch phục vụ nhu cầu sinh hoạt hàng ngày phù hợp với lứa tuổi.",
        "Trẻ trong nhóm tuổi này tự mua một quyển vở giá thông thường để đi học. "
        "Giao dịch sinh hoạt đó không cần người đại diện theo pháp luật đồng ý.",
    ),
    4: (
        "Người từ đủ 15 tuổi đến chưa đủ 18 tuổi tự mình xác lập, thực hiện giao dịch. "
        "Giao dịch liên quan đến bất động sản, động sản phải đăng ký hoặc giao dịch khác do luật quy định "
        "phải được người đại diện theo pháp luật đồng ý.",
        "Người 16 tuổi tự mua một quyển sách với giá thông thường. "
        "Giao dịch này không thuộc các trường hợp cần người đại diện theo pháp luật đồng ý.",
    ),
}
_INVALIDITY = (
    "Nếu giao dịch thuộc loại pháp luật buộc người đại diện xác lập, thực hiện hoặc đồng ý "
    "mà điều kiện này không được đáp ứng, Tòa án tuyên bố vô hiệu theo yêu cầu của người đại diện, "
    "trừ các trường hợp luật bảo vệ tại khoản 2 Điều 125. Thiếu sự đồng ý không tự làm mọi giao dịch vô hiệu."
)


def minor_transaction_test(assertion: str) -> CivilTest | None:
    match = _UNIVERSAL_INVALIDITY.fullmatch(_BASIS.sub("", assertion))
    if not match:
        return None
    ages = _minor_ages(match["age"])
    if len(ages) != 1 or (age := next(iter(ages))) >= 18:
        return None
    clause = 2 if age < 6 else 3 if age < 15 else 4
    rule, example = _RULES[clause]
    return CivilTest(21, False, f"{rule} {_INVALIDITY}", example,
                     clause=clause, additional_sources=((125, 1), (125, 2)))


AGE_RULE_REPAIR = (
    "Phân biệt nhóm tuổi tại Điều 21 BLDS 2015 và nêu đúng ngoại lệ phù hợp. "
    "Giải thích riêng khoản 1 Điều 125. Tòa án tuyên bố vô hiệu theo yêu cầu người đại diện "
    "khi thiếu điều kiện đại diện mà luật bắt buộc, có xét ngoại lệ khoản 2. "
    "Tránh kết luận giao dịch tự động vô hiệu."
)
_AGE_BANDS = {
    2: r"(?:chua du|duoi) (?:sau|6) tuoi",
    3: r"(?:tu )?(?:du )?(?:sau|6)(?: tuoi)? den (?:chua du|duoi) (?:muoi lam|15) tuoi",
    4: r"(?:tu )?(?:du )?(?:muoi lam|15)(?: tuoi)? den (?:chua du|duoi) (?:muoi tam|18) tuoi",
}
_DAILY = r"(?:sinh hoat|nhu cau)(?: thiet yeu)? hang ngay"
_FIT = r"phu hop (?:voi )?(?:do |lua )?tuoi"
_PROPERTY = r"bat dong san|dong san (?:phai )?dang ky"
_REPRESENTATIVE = r"nguoi dai dien(?: theo phap luat)?"
_CONSENT = rf"(?:\b(?:can|phai|bat buoc)[^.;\n]{{0,55}}\b{_REPRESENTATIVE} dong y|su dong y cua {_REPRESENTATIVE})"
_COURT_DECLARATION = re.compile(r"\btoa an(?: co the| co quyen| se)? tuyen bo\b.{0,50}\bvo hieu\b")
_REQUEST = re.compile(rf"\b(?:(?:theo|khi co) yeu cau cua {_REPRESENTATIVE}|{_REPRESENTATIVE} (?:co quyen )?yeu cau)\b")
_INVALIDITY_CONDITION = re.compile(rf"\b(?:phap luat|luat|luat dinh)\b.{{0,75}}\b{_REPRESENTATIVE}\b.{{0,40}}\b(?:xac lap|thuc hien|dong y)\b")
_AUTOMATIC = re.compile(
    r"\b(?:duong nhien|tu dong|mac nhien|mac dinh) (?:bi )?vo hieu\b|"
    r"\bvo hieu (?:ngay ca )?khi khong co (?:can cu )?yeu cau\b|"
    r"\btoa an\b.{0,45}\bkhong (?:can|doi hoi|phu thuoc vao)\b.{0,24}\byeu cau\b"
)


def minor_transaction_explanation_issue(text: str, clause: int) -> str | None:
    # A quoted proposition can be repeated verbatim when rejecting it.
    prose = re.sub(r'"[^"\n]+"|“[^”]+”|«[^»]+»|‘[^’]+’', "", text)
    sentences = tuple(normalize_for_search(segment) for segment in re.split(r"[.!?;\n]", prose))
    norm = " ".join(sentences)
    if not all(pattern.search(norm) for pattern in (_COURT_DECLARATION, _REQUEST, _INVALIDITY_CONDITION)):
        return AGE_RULE_REPAIR
    if "khoan 2 dieu 125" not in norm and not re.search(r"\btru (?:cac )?truong hop\b", norm):
        return AGE_RULE_REPAIR
    for sentence in sentences:
        affirmative = re.sub(
            r"\b(?:khong (?:duong nhien|tu dong|mac nhien|mac dinh) vo hieu|"
            r"khong (?:the )?(?:ket luan|coi la|suy ra) [a-z0-9 ]{0,75}"
            r"(?:duong nhien|tu dong|mac nhien|mac dinh) vo hieu)\b", "", sentence,
        )
        if _AUTOMATIC.search(affirmative) or re.search(r"\bkhong (?:the |duoc )?tuyen bo\b.{0,40}\bvo hieu\b", affirmative):
            return AGE_RULE_REPAIR

    age_rule = tuple(sentence for sentence in sentences if re.search(_AGE_BANDS[clause], sentence))
    if not age_rule:
        return AGE_RULE_REPAIR
    if clause == 2:
        valid = (
            any(re.search(rf"{_REPRESENTATIVE} (?:thay [a-z]+ )?(?:xac lap|thuc hien)", clause_rule)
                for clause_rule in age_rule)
            and ("nhu cau thiet yeu hang ngay" in norm or "nhu cau hang ngay thiet yeu" in norm)
        )
    elif clause == 3:
        valid = any(
            re.search(_CONSENT, clause_rule) and not re.search(_PROPERTY, clause_rule)
            and not re.search(rf"\bkhong (?:can|phai)\b.{{0,55}}\b{_REPRESENTATIVE} dong y", clause_rule)
            for clause_rule in age_rule
        ) and any(
            re.search(rf"\b{_DAILY}\b.{{0,45}}\b{_FIT}\b", sentence)
            and re.search(r"\b(?:tru|ngoai le|khong (?:can|phai))\b", sentence)
            for sentence in sentences
        ) and not any(re.search(_PROPERTY, clause_rule) for clause_rule in age_rule)

    else:
        valid = (
            any(re.search(r"\btu minh (?:xac lap|thuc hien)\b", clause_rule) for clause_rule in age_rule)
            and bool(re.search(_PROPERTY, norm))
            and bool(re.search(_CONSENT, norm))
        )
    return None if valid else AGE_RULE_REPAIR
