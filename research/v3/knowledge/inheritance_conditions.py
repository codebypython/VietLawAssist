"""Restricted predicates for the classroom, backed by the existing article index.

Amounts here are fractions of a single hypothetical statutory share. No inference
of eligibility, estate size or charge against another person's property.
"""
from fractions import Fraction
import re

from .course_claims import fold

# Do not convert arbitrary punctuation or accept a negative number, percent, date,
# decimal, zero denominator or multiple ratios represented as ordinary words.
_RATIO = re.compile(r"(?<= )([0-9]{1,4})[ \t]*/[ \t]*([1-9][0-9]{0,3})(?=\s+suat\b)")
_TERM = r"([0-9]{1,4}) phan ([1-9][0-9]{0,3})"
_TOPUP = re.compile(
    r"nguoi (?:thua ke )?du dieu kien huong (?:phan di san bat buoc|phan thua ke bat buoc) "
    r"da (?:duoc )?(?:huong|nhan) "+_TERM+r" suat (?:thua ke )?theo phap luat thi "
    r"(?:(khong (?:can|phai) bu them)|(?:chi can bu|can bu|phai bu|duoc huong|duoc bu) them "
    +_TERM+r" suat)"
)


def normalize_ratio(raw):
    # Run before presentation cleanup or ordinary 2/3 expansion. Preserve ratios
    # only on the bounded numeric path and keep the remainder of the query intact.
    text=fold(raw)
    if "du dieu kien huong phan" not in text:
        return raw
    if re.search(r"\d[.,]\d|[+-]\s*\d|[−–]\s*\d",text):
        return raw
    return _RATIO.sub(r"\1 phan \2",text)


def top_up(text):
    from .course_inheritance import Proof
    m=_TOPUP.fullmatch(text)
    if not m:
        return None
    already=Fraction(int(m[1]),int(m[2]))
    claimed=Fraction(0) if m[3] else Fraction(int(m[4]),int(m[5]))
    needed=max(Fraction(0),Fraction(2,3)-already)
    reason=(f"Lấy một suất thừa kế theo pháp luật làm đơn vị. Mức tối thiểu là 2/3 suất. "
            f"Người này đã hưởng {already} suất. ")
    if needed:
        reason+=f"Chỉ bù phần thiếu, tức 2/3 − {already} = {needed} suất."
    else:
        reason+="Phần đã hưởng đạt hoặc vượt mức tối thiểu nên phần phải bù là 0 suất."
    reason+=" Phép tính giả định người này đủ điều kiện và đã tính hết các phần được hưởng."
    return Proof(644,1,None,claimed==needed,reason,
                 "Nếu một suất là 90 triệu đồng thì mức tối thiểu là 60 triệu. "
                 "Người đã nhận 45 triệu chỉ cần được bù 15 triệu.")


_REL = r"(?: cua nguoi (?:chet|de lai di san))?"
_FAMILY = (r"(con chua thanh nien|cha|me|vo|chong|con (?:da )?thanh nien "
           r"(?:khong )?co kha nang lao dong)")
_CATEGORY = (r"(?:nhom )?nguoi thua ke khong phu thuoc (?:vao )?(?:noi dung )?di chuc")
_MANDATORY = r"phan (?:di san|thua ke) bat buoc"
_LATER = ("Theo pháp luật, chỉ khi không còn ai ở hàng trước vì đã chết, không có quyền hưởng, "
          "bị truất quyền hưởng hoặc từ chối nhận di sản thì mới xét người ở hàng sau.")
_EXAMPLE = ("Người chết còn con đẻ đủ điều kiện và nhận di sản theo pháp luật. "
            "Anh ruột của người chết không được chia cùng hàng với người con này.")


def protected_group(text,*,cited):
    from .course_inheritance import Proof,protected
    if proof:=top_up(text):
        return proof
    if re.fullmatch(r"(?:moi|tat ca(?: nhung)?) nguoi thua ke (?:o )?hang (?:thua ke )?thu (?:nhat|1) "
                    r"(?:deu )?duoc huong di san khong phu thuoc (?:vao )?(?:noi dung )?di chuc",text):
        return Proof(644,1,None,False,
                     "Không thể chỉ dựa vào hàng thừa kế. Với người con đã thành niên, "
                     "điều kiện được bảo vệ là không có khả năng lao động.",
                     "Con 25 tuổi có khả năng lao động vẫn có thể thừa kế theo pháp luật, "
                     "nhưng nếu di chúc không cho hưởng thì tuổi và quan hệ cha con "
                     "chưa đủ để đòi phần bắt buộc.")
    if re.fullmatch(r"con (?:da )?thanh nien (?:cu )?(?:that nghiep|khong co viec lam) "
                    r"(?:la |thi )?duoc huong di san khong phu thuoc (?:vao )?(?:noi dung )?di chuc",text):
        return protected("adult")
    if m:=re.fullmatch(r"nguoi (?:da )?tu choi (?:nhan )?di san hop le (van|khong) duoc huong "
                       +_MANDATORY,text):
        base=protected("refusal")
        return Proof(644,2,None,m[1]=="khong",base.reason,base.example)
    if re.fullmatch(_CATEGORY+r" (?:luon )?duoc huong hai phan ba (?:toan bo|tong) di san",text):
        return Proof(644,1,None,False,
                     "Mức tối thiểu được tính trên một suất thừa kế theo pháp luật, "
                     "không phải cả khối di sản. Cần xét cả phần đã được hưởng và điều kiện loại trừ.",
                     "Nếu ba suất theo pháp luật bằng nhau và mỗi suất là 90 triệu đồng thì "
                     "mức tối thiểu cho một người đủ điều kiện là 60 triệu đồng.")
    if re.fullmatch(_MANDATORY+r" (?:bang|la) hai phan ba (?:mot )?suat (?:thua ke )?theo phap luat",text):
        base=protected("floor")
        return Proof(644,1,None,True,base.reason,base.example)

    # A bare statement about social protection has no definite inheritance context.
    family_context=cited or "cua nguoi chet" in text or "cua nguoi de lai di san" in text
    group=rf"(?:{_CATEGORY}|dien duoc bao ve)" if family_context else _CATEGORY
    m=re.fullmatch(_FAMILY+_REL+r"(?: (co thu nhap|con kha nang lao dong))? (?:van )?"
                   r"(khong )?thuoc "+group+r"( neu chua co thu nhap)?",text)
    only=re.fullmatch(_FAMILY+_REL+r" chi (?:thuoc dien duoc bao ve|duoc bao ve) "
                      r"neu (?:khong co|mat) kha nang lao dong",text) if family_context else None
    if m or only:
        who=(m or only)[1]
        adult="thanh nien " in who
        if only and adult or m and m[4] and (not adult or m[2]):
            return None
        if adult and m[2]=="con kha nang lao dong":
            return None
        entitled=not adult or "khong co" in who
        verdict=bool(m and (entitled!=bool(m[3])))
        detail=("Điều kiện về khả năng lao động chỉ đặt ra với người con đã thành niên. "
                "Thiếu thu nhập không đồng nghĩa với không có khả năng lao động." if adult else
                "Con chưa thành niên, cha, mẹ, vợ và chồng thuộc nhóm được bảo vệ. "
                "Không yêu cầu những người này phải mất khả năng lao động hoặc không có thu nhập.")
        return Proof(644,1,"b" if adult else "a",verdict,
                     "Về phần thừa kế không phụ thuộc nội dung di chúc, "+detail[:1].lower()+detail[1:]+" Tư cách thuộc nhóm chưa quyết định số tiền. Phải xét phần đã hưởng "
                     "và các trường hợp bị loại trừ.",
                     "Một người con 16 tuổi dù có thu nhập vẫn thuộc nhóm này. "
                     "Người con 25 tuổi có khả năng lao động không thuộc nhóm chỉ vì chưa có việc làm.")
    return None


def classify_conditions(text,*,cited=False):
    from .course_inheritance import Proof,refusal,representation,intestate
    if proof:=protected_group(text,cited=cited):
        return proof
    if m:=re.fullmatch(r"dia diem mo thua ke (luon )?la (noi cu tru cuoi cung cua nguoi "
                       r"(?:chet|de lai di san)|noi nguoi (?:co tai san|de lai di san) chet|"
                       r"noi co (?:toan bo|phan lon) di san)",text):
        return Proof(611,2,None,m[2].startswith("noi cu tru") and not m[1],
                     "Địa điểm mở thừa kế được xác định theo nơi cư trú cuối cùng của người để lại "
                     "di sản. Chỉ khi không xác định được nơi đó mới xét nơi có toàn bộ hoặc phần lớn "
                     "di sản. Nơi chết có thể khác nơi cư trú cuối cùng.",
                     "Người cư trú cuối cùng ở Đà Nẵng qua đời khi đi du lịch tại Huế. "
                     "Trong trường hợp này, địa điểm mở thừa kế là Đà Nẵng.")
    if re.fullmatch(r"nguoi thua ke theo di chuc khong phai la ca nhan (?:thi )?phai ton tai "
                    r"(?:vao|tai) thoi diem mo thua ke",text):
        return Proof(613,None,None,True,
                     "Đối với người thừa kế theo di chúc không phải là cá nhân, luật yêu cầu "
                     "chủ thể đó tồn tại tại thời điểm mở thừa kế.",
                     "Một tổ chức được chỉ định trong di chúc nhưng đã chấm dứt tồn tại trước "
                     "thời điểm mở thừa kế không đáp ứng điều kiện này.")
    if re.fullmatch(r"thai nhi (?:duong nhien |mac nhien )?duoc huong di san "
                    r"ma khong can sinh ra con song",text):
        return Proof(613,None,None,False,
                     "Người sinh sau khi mở thừa kế phải sinh ra và còn sống, đồng thời đã thành thai "
                     "trước khi người để lại di sản chết. Chỉ có việc thành thai là chưa đủ.",
                     "Em bé đã thành thai trước khi bố mất và sinh ra còn sống sau đó "
                     "có thể đáp ứng điều kiện về thời điểm.")
    if re.fullmatch(r"(?:viec )?tu choi (?:nhan )?di san chi can lap (?:thanh )?van ban "
                    r"khong can gui cho ai",text):
        return refusal(2,False)
    if re.fullmatch(r"nguoi thua ke (?:co quyen|duoc) tu choi (?:nhan )?di san trong moi truong hop",text):
        return refusal(1,False)
    if re.fullmatch(r"(?:khi |neu )?di chuc khong hop phap (?:thi )?ap dung thua ke theo phap luat"
                    r"|thua ke theo phap luat duoc ap dung khi di chuc khong hop phap",text):
        return Proof(650,1,"b",True,
                     "Di chúc không hợp pháp là một trường hợp áp dụng thừa kế theo pháp luật. "
                     "Cần phân biệt với trường hợp chỉ một phần di chúc không có hiệu lực.",
                     "Nếu toàn bộ di chúc không hợp pháp và không có di chúc hợp pháp khác, "
                     "gia đình phải xác định người thừa kế theo pháp luật.")
    if re.fullmatch(r"chi can co di chuc thi khong bao gio ap dung thua ke theo phap luat|"
                    r"di chuc hop phap thi toan bo di san luon duoc chia theo di chuc|"
                    r"phan di san khong duoc dinh doat trong di chuc khong duoc chia theo phap luat",text):
        return intestate(2)
    if re.fullmatch(r"(?:nhung |cac )?nguoi o hang thua ke sau chi duoc huong thua ke theo phap luat "
                    r"khi khong con ai o hang thua ke truoc vi da chet khong co quyen huong di san "
                    r"bi truat quyen huong di san hoac tu choi nhan di san",text):
        return Proof(651,3,None,True,_LATER,_EXAMPLE)
    if re.fullmatch(r"(?:anh|chi|em) ruot luon duoc huong thua ke theo phap luat cung voi "
                    r"con de cua nguoi chet",text):
        return Proof(651,3,None,False,_LATER,_EXAMPLE)
    if m:=re.fullmatch(r"((?:ong|ba) (?:noi|ngoai)|(?:bac|chu|co|cau|di) ruot)"+_REL+
                       r" (khong )?thuoc hang thua ke thu (nhat|hai|ba|1|2|3)",text):
        third=m[1].endswith("ruot")
        right=m[3] in (("3","ba") if third else ("2","hai"))
        return Proof(651,1,"c" if third else "b",right!=bool(m[2]),
                     "Bác, chú, cô, cậu và dì ruột của người chết thuộc hàng thừa kế thứ ba."
                     if third else "Ông nội, bà nội, ông ngoại và bà ngoại thuộc hàng thừa kế thứ hai.",
                     "Cô ruột của người chết thuộc hàng thứ ba dù sống chung với người chết."
                     if third else "Bà ngoại của người chết thuộc hàng thứ hai dù không sống cùng nhà.")
    if re.fullmatch(r"cha me tu choi (?:nhan )?di san thi con (?:duong nhien|mac nhien) "
                    r"duoc thua ke the vi|thua ke the vi chi phat sinh khi (?:cha hoac me|cha|me) "
                    r"cua chau chet truoc nguoi de lai di san",text):
        return representation(False)
    return None
