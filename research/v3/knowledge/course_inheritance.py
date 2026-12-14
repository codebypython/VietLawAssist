"""Classroom propositions about inheritance. No estate allocation or model inference."""
from dataclasses import dataclass
from hashlib import sha256
import re

from .course_claims import fold

# Exact source block hashes from the checked local 91/2015/QH13 edition.
PINS = {
    653: "5edbd2b4fe0e187dbd49f6ae0e15dda07716651631c8a33d9a02fa202c21b8b2",
    611: "dcf4407c4ee41ddaa756c2e7932c4af583be397cc967521e3e89100e0c42e1b7",
    612: "27bebff45c347e60a7ff9f6242f65e04d1c41267fb9ffefecac1141fc09d7473",
    613: "1c5a673b8366dc34632a3e729f391c718b5010d8afcb374bda29fd787ccf455b",
    615: "3456fcf95a6827d251b7506dd985c62a0e08246ad7f9d616a87ae8e57c493174",
    620: "ef5a7a33381f86d1018484c535287c5c9d3d87bf8652abcc579c10553fa9023c",
    644: "b082cd4373ce3e65a025ec3ef0c27ddf7bf7f728de6eef1aacfb41181206843d",
    650: "eaaf91c388ad5d69f01ff4d549a21d8ee874faea6db434da13ee45b89efc586a",
    651: "4fb5465c76a3c5d26fa3220e0498ad1cd419cb6eafb41844ce575d76e1d17d5f",
    652: "3cbc39bfa226d90c2831d53f3fe9686bcc34d97bd5777e9fa203b66b8ddb7c35",
}


@dataclass(frozen=True)
class Proof:
    article: int
    clause: int | None
    point: str | None
    verdict: bool | None
    reason: str
    example: str

    @property
    def references(self):
        return (f"BLDS2015_D{self.article}",)

    def render(self, docs):
        if len(docs)!=1 or not valid(self,docs[0]):
            return None
        lead = {True:"ĐÚNG.\n\n",False:"SAI.\n\n",None:""}[self.verdict]
        unit = f"Điểm {self.point} khoản {self.clause} " if self.point else (
            f"Khoản {self.clause} " if self.clause else "")
        return (f"{lead}**Căn cứ pháp lý.** {unit}Điều {self.article} Bộ luật Dân sự 2015.\n\n"
                f"**Giải thích.** {self.reason}\n\n**Ví dụ.** {self.example}")


def valid(proof, doc):
    return bool(doc and doc.doc_id==proof.references[0] and doc.doc_type=="article"
                and doc.article_number==proof.article and doc.law_code=="BLDS2015"
                and doc.is_active and not doc.deprecation_warning
                and doc.source_doc=="91/2015/QH13" and doc.effective_date=="2017-01-01"
                and doc.verification_status=="verified_official"
                and sha256(doc.content.encode()).hexdigest()==PINS.get(proof.article))


def checked(proof, doc, index):
    if not valid(proof,doc):
        return False
    pin,units=index.get(str(proof.article),(None,{}))
    if proof.article==644 and proof.verdict is None:
        return pin==PINS[644] and all(units.get(k) for k in (
            ("1",None),("1","a"),("1","b"),("2",None)))
    return pin==PINS[proof.article] and bool(units.get((str(proof.clause or 0),proof.point)))


def estate(verdict):
    return Proof(612,None,None,verdict,
        "Di sản gồm tài sản riêng của người chết và phần tài sản của họ trong tài sản chung với "
        "người khác. Phải xác định phần của người chết trước khi chia. Không thể mặc định tỷ lệ đó.",
        "Nếu người chết có 30% quyền sở hữu một chiếc xe chung thì chỉ phần 30% ấy thuộc di sản. "
        "Phần còn lại vẫn thuộc các đồng sở hữu khác.")


def opening(verdict):
    return Proof(611,1,None,verdict,
        "Thừa kế mở tại thời điểm người có tài sản chết. Việc công bố di chúc hay phân chia "
        "tài sản có thể diễn ra sau đó. Khi Tòa án tuyên bố một người đã chết, lấy ngày chết "
        "được xác định theo quyết định của Tòa án.",
        "Nếu người để lại tài sản chết ngày 2 tháng 5 và gia đình đọc di chúc ngày 9 tháng 5, "
        "mốc mở thừa kế là ngày 2 tháng 5.")


def eligible():
    return Proof(613,None,None,False,
        "Ngoài cá nhân còn sống lúc mở thừa kế, luật còn tính người sinh ra và còn sống sau "
        "thời điểm đó nếu đã thành thai trước khi người để lại di sản chết.",
        "Một em bé đã thành thai khi bố còn sống và sinh ra còn sống sau khi bố mất "
        "có thể hưởng thừa kế của bố nếu đáp ứng các điều kiện còn lại.")


def obligation(divided):
    return Proof(615,3 if divided else 1,None,False,
        ("Sau khi chia, mỗi người thực hiện nghĩa vụ tương ứng và trong phạm vi phần di sản "
         "mình nhận, trừ khi có thỏa thuận khác." if divided else
         "Người hưởng thừa kế thực hiện nghĩa vụ tài sản của người chết trong phạm vi di sản "
         "để lại, trừ khi có thỏa thuận khác. Việc nhận thừa kế tự nó không buộc họ bù mọi khoản nợ."),
        "Nếu người thừa kế duy nhất nhận 40 triệu đồng và người chết nợ 60 triệu đồng thì "
        "theo quy tắc chung, người này không phải bỏ thêm 20 triệu đồng tiền riêng chỉ vì nhận thừa kế.")


def refusal(k,verdict):
    reason,example={
        1:("Người thừa kế có thể từ chối nhận di sản, trừ trường hợp việc từ chối nhằm trốn tránh "
           "thực hiện nghĩa vụ tài sản của mình đối với người khác.",
           "Một người không thể dùng việc từ chối nhận di sản để cố tình né trả khoản nợ của chính mình."),
        2:("Việc từ chối phải lập thành văn bản và gửi cho người quản lý di sản, những người thừa kế "
           "khác và người được giao nhiệm vụ phân chia di sản để biết.",
           "Chỉ nói với gia đình rằng mình không nhận tài sản vẫn thiếu văn bản, kể cả khi mọi người đã nghe."),
        3:("Bộ luật Dân sự 2015 lấy thời điểm phân chia di sản làm mốc. Việc từ chối phải thể hiện "
           "trước thời điểm này. Khoản này không ấn định thời hạn sáu tháng từ lúc mở thừa kế.",
           "Nếu đến tháng thứ tám mới chia thì việc từ chối vào tháng thứ bảy vẫn có thể đáp ứng "
           "yêu cầu về thời điểm. Cần kiểm tra riêng hình thức và mục đích.")
    }[k]
    return Proof(620,k,None,verdict,reason,example)


def intestate(k):
    return Proof(650,k,"a",k==1,
        ("Khi không có di chúc, di sản được chia theo pháp luật." if k==1 else
         "Việc có di chúc hợp pháp chưa bảo đảm di chúc đã định đoạt hết di sản. "
         "Phần chưa được định đoạt được chia theo pháp luật."),
        ("Một người mất không để lại di chúc. Phải xét các hàng thừa kế để xác định người hưởng."
         if k==1 else "Di chúc chỉ định đoạt căn nhà. Khoản tiết kiệm thuộc di sản chưa được định đoạt "
         "trong di chúc thì chia theo pháp luật."))


def rank(second,verdict):
    return Proof(651,1,"b" if second else "a",verdict,
        ("Anh ruột, chị ruột và em ruột của người chết thuộc hàng thừa kế thứ hai."
         if second else "Hàng thừa kế thứ nhất gồm vợ hoặc chồng, cha đẻ, mẹ đẻ, cha nuôi, mẹ nuôi, "
         "con đẻ và con nuôi của người chết. Quan hệ nuôi con nuôi phải được xác lập hợp pháp."),
        ("Em ruột của người chết được xếp vào hàng thứ hai dù sống cùng nhà với người chết."
         if second else "Nếu người mẹ mất để lại một con đẻ và một con nuôi hợp pháp, hai người con "
         "cùng thuộc hàng thứ nhất khi xét thừa kế theo pháp luật."))


def adoption(verdict):
    return Proof(653, None, None, verdict,
        "Con nuôi và cha nuôi, mẹ nuôi được thừa kế di sản của nhau. Cần xác định quan hệ "
        "nuôi con nuôi hợp pháp. Việc có quyền thừa kế chưa xác định được phần thực nhận.",
        "Khi mẹ nuôi mất, không thể loại người con khỏi diện thừa kế chỉ vì người đó là con nuôi.")


def representation(verdict):
    return Proof(652,None,None,verdict,
        "Khi con của người để lại di sản chết trước hoặc cùng thời điểm với người đó, cháu được "
        "hưởng phần mà cha hoặc mẹ của cháu sẽ hưởng nếu còn sống. Nếu cháu cũng chết trước hoặc "
        "cùng thời điểm thì xét tiếp đến chắt theo cùng nguyên tắc. Việc từ chối nhận di sản "
        "tự nó không làm phát sinh thế vị.",
        "Ông và người con trai chết cùng thời điểm. Khi chia theo pháp luật, hai con đủ điều kiện "
        "của người con trai cùng hưởng phần mà cha các cháu sẽ được hưởng nếu còn sống.")


def protected(kind):
    if kind=="beneficiaries":
        return Proof(644,1,None,None,
            "Nhóm được bảo vệ gồm con chưa thành niên, cha, mẹ, vợ, chồng và con thành niên "
            "không có khả năng lao động. Khi di chúc không cho hưởng hoặc cho ít hơn mức tối thiểu, "
            "người đủ điều kiện được bảo đảm hai phần ba suất của một người thừa kế theo pháp luật "
            "nếu di sản được chia theo pháp luật. Khoản 2 Điều 644 loại trừ người từ chối nhận di sản "
            "hợp lệ và người không có quyền hưởng theo trường hợp luật dẫn chiếu.",
            "Người con 15 tuổi bị bỏ sót trong di chúc có thể thuộc nhóm này nếu không bị loại trừ. "
            "Người con 25 tuổi có khả năng lao động không thuộc nhóm chỉ vì là con.")
    if kind=="refusal":
        return Proof(644,2,None,False,
            "Quy tắc bảo đảm phần di sản tối thiểu không áp dụng cho người đã từ chối nhận di sản "
            "hợp lệ hoặc người không có quyền hưởng theo trường hợp luật dẫn chiếu.",
            "Nếu việc từ chối đã hợp lệ, người thuộc nhóm được bảo vệ cũng không thể chỉ dựa vào "
            "tư cách đó để đòi phần tối thiểu.")
    if kind=="adult":
        return Proof(644,1,"b",False,
            "Với người con đã thành niên, phải xét điều kiện không có khả năng lao động. "
            "Chỉ việc chưa có việc làm chưa chứng minh điều kiện này. Còn phải xét phần đã được "
            "cho hưởng và các trường hợp loại trừ.",
            "Một người con 25 tuổi đang tìm việc nhưng vẫn có khả năng lao động không mặc nhiên "
            "được bảo đảm phần tối thiểu vì thất nghiệp.")
    return Proof(644,1,None,False,
        "Mức hai phần ba suất theo pháp luật là mức tối thiểu cho người đủ điều kiện khi di chúc "
        "không cho hưởng hoặc cho hưởng ít hơn mức này. Không cộng thêm toàn bộ mức đó vào phần "
        "đã nhận. Cần kiểm tra các trường hợp loại trừ ở khoản 2.",
        "Nếu một suất theo pháp luật là 90 triệu đồng thì mức hai phần ba là 60 triệu đồng. "
        "Người đủ điều kiện đã được hưởng 50 triệu đồng chỉ thiếu 10 triệu đồng.")


def classify(text):
    """Match entire premises. Negation, quantifiers and temporal modifiers are material."""
    def match(rx):
        return re.fullmatch(rx,text)

    independent = r"khong phu thuoc (?:vao )?(?:noi dung )?di chuc"
    if match(r"(?:(?:nhung )?ai (?:duoc )?(?:huong (?:di san|thua ke)|thua ke) "+independent+
             r"|(?:nhung )?nguoi thua ke "+independent+r" (?:gom |la )?(?:nhung )?ai)"):
        return protected("beneficiaries")
    if match(r"(?:moi|tat ca(?: cac)?) (?:nguoi )?con(?: cua nguoi de lai di san)? (?:deu |luon )?"
             r"duoc (?:huong |thua ke |huong thua ke )?hai phan ba (?:mot )?suat (?:thua ke )?theo phap luat"):
        return protected("adult")
    if match(r"di san(?: thua ke)? (?:bao )?gom (?:nhung )?gi|di san(?: thua ke)? la gi"):
        return estate(None)
    if m:=match(r"di san(?: thua ke)? (chi )?(?:(?:bao )?gom|la) tai san rieng cua nguoi (?:da )?chet"
                r"( va phan tai san cua (?:nguoi chet|ho) trong (?:khoi )?tai san chung(?: voi nguoi khac)?)?"):
        return estate(bool(m[2])) if m[2] or m[1] else None
    if match(r"(?:toan bo|tat ca) tai san chung cua (?:hai )?vo chong (?:deu )?la di san khi mot nguoi (?:chet|mat)"):
        return estate(False)
    if m:=match(r"(?:thoi diem|luc) mo thua ke la (?:thoi diem |luc |ngay )?"
                r"(nguoi (?:co tai san|de lai di san) (?:chet|mat)|(?:doc|cong bo) di chuc|(?:phan )?chia di san)"):
        return opening(m[1].startswith("nguoi"))
    if match(r"(?:thua ke mo khi nao|thoi diem mo thua ke (?:la gi|la khi nao|duoc xac dinh nhu the nao))"):
        return opening(None)
    if match(r"nguoi thua ke la ca nhan (?:bat buoc |nhat thiet )?phai con song (?:tai |vao )?thoi diem mo thua ke"):
        return eligible()
    if match(r"nguoi (?:duoc huong |huong )?thua ke (?:luon )?phai (?:dung|lay) (?:tai san|tien) rieng "
             r"(?:de )?(?:tra|thanh toan) (?:het|toan bo|moi) (?:khoan )?no (?:cua|cho) nguoi (?:da )?chet"):
        return obligation(False)
    if match(r"nguoi thua ke (?:co quyen|duoc|co the) tu choi (?:nhan )?di san (?:de|nham) tron tranh "
             r"(?:thuc hien )?nghia vu tai san (?:cua minh )?(?:doi )?voi nguoi khac"):
        return refusal(1,False)
    if m:=match(r"(?:viec )?tu choi (?:nhan )?di san (khong (?:can )?|(?:bat buoc )?phai )"
                r"(?:duoc )?lap (?:thanh |bang )?van ban"):
        return refusal(2,"phai" in m[1])
    if match(r"(?:viec )?tu choi (?:nhan )?di san (?:chi can|co the) (?:noi |thong bao )?(?:bang )?(?:mieng|loi noi)"):
        return refusal(2,False)
    if match(r"nguoi thua ke chi (?:duoc|co the) tu choi (?:nhan )?di san trong (?:thoi han )?(?:6|sau) thang "
             r"ke tu (?:thoi diem |ngay )?mo thua ke"):
        return refusal(3,False)
    if m:=match(r"(?:viec )?tu choi (?:nhan )?di san phai (?:duoc )?(?:the hien|thuc hien) "
                r"(truoc|sau) (?:thoi diem |khi )?(?:phan )?chia di san"):
        return refusal(3,m[1]=="truoc")
    if match(r"(?:khi |neu )?khong co di chuc (?:thi )?(?:ap dung thua ke|di san (?:duoc )?chia) theo phap luat"):
        return intestate(1)
    if match(r"(?:khi |neu )?(?:da )?co di chuc(?: hop phap)? (?:thi )?khong (?:bao gio |con )?"
             r"(?:ap dung thua ke|chia thua ke) theo phap luat"):
        return intestate(2)
    if match(r"(?:phan )?di san (?:khong|chua) (?:duoc )?dinh doat trong di chuc (?:thi )?"
             r"(?:duoc )?(?:chia|chia thua ke) theo phap luat"):
        return Proof(650,2,"a",True,intestate(2).reason,intestate(2).example)
    if m:=match(r"(con (?:nuoi(?: hop phap)?|de)|cha nuoi|me nuoi|cha de|me de|vo|chong|"
                r"(?:anh chi em|anh|chi|em) ruot) (khong )?(?:thuoc|nam trong|la nguoi thua ke) "
                r"(?:hang thua ke|hang) thu (nhat|hai|1|2)(?: cua (nguoi chet|nguoi de lai di san|cha me nuoi))?"):
        second=m[1].endswith("ruot")
        if m[4]=="cha me nuoi" and not m[1].startswith("con nuoi"):
            return None
        return rank(second,(second==(m[3] in ("hai","2")))!=bool(m[2]))
    if match(r"con nuoi(?: hop phap)? co (?:duoc|quyen) huong (?:thua ke|di san) cua cha me nuoi khong"):
        return adoption(True)
    if m:=match(r"con nuoi(?: hop phap)? va cha (?:nuoi )?me nuoi (khong )?duoc thua ke di san cua nhau"):
        return adoption(not m[1])
    if match(r"con nuoi(?: hop phap)? cung hang(?: thua ke)? voi con de(?: cua nguoi de lai di san)?"):
        return rank(False,True)
    if match(r"con nuoi(?: hop phap)? thuoc hang thua ke (?:thu may|nao)(?: cua cha me nuoi)?"):
        return rank(False,None)
    if m:=match(r"(?:khi chia theo phap luat )?(?:nhung |cac )?nguoi thua ke (?:o )?cung (?:mot )?hang "
                r"(?:thua ke )?(?:thi )?(?:deu )?(khong )?(?:duoc )?huong (?:phan )?di san (?:nhu|bang) nhau"
                r"(?: khi chia theo phap luat)?"):
        return Proof(651,2,None,not m[1],
            "Khi chia thừa kế theo pháp luật, những người thừa kế cùng hàng được hưởng phần di sản bằng nhau.",
            "Nếu chỉ có hai người cùng hàng đủ điều kiện hưởng 100 triệu đồng theo pháp luật thì mỗi người hưởng 50 triệu đồng.")
    if match(r"(?:thua ke )?the vi la gi|(?:khi nao|truong hop nao) (?:duoc )?thua ke the vi"):
        return representation(None)
    if match(r"(?:thua ke )?the vi chi (?:phat sinh|xay ra) khi con (?:cua )?nguoi de lai di san chet truoc"
             r"(?: nguoi de lai di san| nguoi do)?|chau (?:duong nhien |mac nhien )?duoc (?:huong )?"
             r"thua ke the vi khi (?:cha hoac me|cha|me)(?: cua chau)? tu choi (?:nhan )?di san"):
        return representation(False)
    child = r"con(?: cua nguoi de lai di san)? chet "
    earlier = r"(?:truoc|cung thoi diem voi|truoc hoac cung thoi diem voi)"
    link = r" nguoi de lai di san (?:thi )?chau "
    benefit = r"(?:duoc |huong |duoc huong )?(?:thua ke )?the vi"
    if match(r"(?:neu |khi )?" + child + earlier + link + r"(?:du dieu kien )?co the " + benefit):
        return representation(True)
    if match(r"(?:neu |khi )?" + child + "sau" + link + r"(?:co the )?" + benefit):
        return Proof(652, None, None, False,
            "Cha hoặc mẹ của cháu chết sau thời điểm mở thừa kế nên không có điều kiện chết trước "
            "hoặc cùng thời điểm để áp dụng thế vị trong lần mở thừa kế này.",
            "Nếu ông mất hôm thứ Hai và con ông mất hôm thứ Ba, phải xét riêng hai lần mở thừa kế.")
    if match(r"chi can " + child + earlier + link + r"(?:duong nhien |mac nhien )?" + benefit):
        return Proof(652, None, None, False,
            "Thứ tự qua đời chỉ là một điều kiện. Thế vị xét phần mà cha hoặc mẹ của cháu sẽ "
            "được hưởng nếu còn sống khi chia thừa kế theo pháp luật.",
            "Nếu cha của cháu sẽ không được hưởng phần nào nếu còn sống, riêng việc cha chết "
            "trước chưa tạo ra phần để cháu thế vị.")
    if match(r"nguoi thua ke khong phu thuoc (?:vao )?(?:noi dung )?di chuc (?:luon |deu )?duoc huong them "
             r"hai phan ba (?:mot )?suat (?:thua ke )?theo phap luat"):
        return protected("floor")
    if match(r"(?:moi |tat ca )?(?:nguoi )?con (?:da )?thanh nien (?:deu |luon )?duoc huong di san "
             r"khong phu thuoc (?:vao )?(?:noi dung )?di chuc"):
        return protected("adult")
    if match(r"(?:mot )?(?:nguoi )?con chua thanh nien (?:van |luon )?duoc huong "
             r"(?:phan di san bat buoc|di san khong phu thuoc (?:vao )?(?:noi dung )?di chuc) "
             r"(?:ke ca khi|du) (?:da )?tu choi (?:(?:nhan )?di san )?hop le"):
        return protected("refusal")
    return None


def contextual(text):
    # Explicit fact patterns followed by a question, not a keyword vote on arbitrary stories.
    def match(rx):
        return re.fullmatch(rx,text)

    if match(r"(xe|nha) (?:dung ten chung|la tai san chung cua) (?:hai )?vo chong[.] "
             r"(chong|vo) (?:mat|chet) thi tinh (?:nguyen gia|toan bo gia tri) (?:chiec |can )?\1 "
             r"vao di san cua \2(?: phai khong)?"):
        return estate(False)
    if match(r"(?:ca nha|gia dinh) (?:doi|cho) den (?:luc|khi) (doc|cong bo) di chuc moi chia[.] "
             r"(?:vay )?(?:hom|ngay|luc) \1 di chuc moi la (?:luc|thoi diem) mo thua ke"):
        return opening(False)
    if match(r"(?:da |sau khi )?chia di san xong thi (?:mot )?nguoi con (?:nhan it )?(?:van )?phai "
             r"(?:lay|dung) (?:tien|tai san) rieng (?:thanh toan|tra) (?:het|toan bo) no cua (?:bo|me|cha)"):
        return obligation(True)
    if match(r"(?:em|toi) (?:bao|noi) mieng voi (?:ca nha|gia dinh) truoc (?:luc|khi) chia rang "
             r"(?:em|toi) khong nhan gi[.] (?:nhu the|nhu vay) da (?:dap ung|du) yeu cau ve hinh thuc "
             r"tu choi (?:nhan )?di san(?: roi)?"):
        return refusal(2,False)
    if match(r"thai da thanh truoc (?:luc|khi) (bo|cha) mat[.] (?:em be|con) sinh song sau ngay \1 mat "
             r"thi bi loai vi (?:hom|ngay) mo thua ke chua sinh"):
        return eligible()
    if match(r"di chuc (?:dung luat|hop phap) chi (?:ghi|dinh doat) (?:can nha|chiec xe)[.] "
             r"(?:tien tiet kiem|tien gui) khong duoc nhac toi thi (?:van )?co the chia theo phap luat(?: chu)?"):
        return Proof(650,2,"a",True,intestate(2).reason,intestate(2).example)
    if match(r"con (?:1[89]|[2-9]\d) tuoi (?:dang )?(?:that nghiep|khong co viec lam) di chuc khong cho gi[.] "
             r"(?:vay )?cu (?:khong co viec lam|that nghiep) la duoc huong hai phan ba (?:mot )?suat"):
        return protected("adult")
    return None


def recognize(query):
    from .course_civil import split_reference
    if len(query)>2500:
        return None
    from .inheritance_conditions import normalize_ratio, classify_conditions
    query=normalize_ratio(query)
    raw=re.sub(r"(?<![\w./])2\s*/\s*3(?![\w/]|[.]\d)","hai phần ba",query)
    # Canonicalize an article heading only for the full named code and citation.
    # The ordinary article/year checks below still apply, including to wrong articles.
    raw=re.sub(r"^(Điều\s+\d+\s+(?:BLDS|Bộ luật Dân sự)(?:\s+(?:năm\s+)?\d{4})?)"
               r"\s+quy định\s+(?=(?:những )?ai\b)",r"Theo \1, ",raw.strip(),flags=re.I)
    text,ref=split_reference(raw)
    if not ref:
        story=" ".join(fold(raw).replace(","," ").strip().rstrip(".?!").split())
        story=re.sub(r" (?:dung hay sai|dung khong)(?:[?] giai thich)?$","",story)
        if proof:=contextual(story):
            return proof
    proof=classify(text) or classify_conditions(text,cited=bool(ref))
    if not ref or not proof:
        return proof
    if proof.article==644 and proof.verdict is None and (ref["point"] or ref["clause"]):
        return None
    if (ref["code"] in ("blds","bo luat dan su") and ref["year"] in (None,"2015")
            and ref["article"]==str(proof.article)
            and (not ref["clause"] or ref["clause"]==str(proof.clause))
            and (not ref["point"] or (ref["clause"] and ref["point"]==proof.point))):
        return proof
    return None


def unresolved(query,mode):
    """Leave estate calculations and requests to edit a case on the existing solver path."""
    text=" ".join(fold(query).split())
    if (re.match(r"^con (?:chua |da )?thanh nien\b",text)
            and re.search(r"\b(?:kha nang lao dong|duoc bao ve)\b",text)
            and (mode=="TRUE_FALSE" or re.search(r"\b(?:dung hay sai|dung/sai|dung khong)\b",text))):
        return True
    if not re.search(r"\b(?:di san|di chuc|thua ke|hang thua ke|huong the vi)\b",text):
        return False
    if text.startswith(("dia diem mo thua ke ", "phan di san bat buoc ", "nguoi du dieu kien huong phan ")):
        return True
    if mode=="TRUE_FALSE" or re.search(r"\b(?:dung hay sai|dung/sai|dung khong)\b",text):
        return True
    if re.search(r"\b(?:trieu|ty dong|vnd|tinh|hay chia|phan chia cho|ong [a-z]|ba [a-z]|"
                 r"de lai tai san|thay doi|sua lai|cap nhat)\b",text):
        return False
    return bool(re.match(r"^(?:theo |neu |khi |(?:viec )?tu choi |con (?:nuoi|de|chua|thanh nien)|"
                         r"di san |thua ke |nguoi thua ke |thoi diem mo |chau |phan di san |"
                         r"co di chuc |khong co di chuc |nhung nguoi thua ke )",text))
