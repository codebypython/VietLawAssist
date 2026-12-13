"""Ground fully specified fault and capacity propositions in their respective source types."""
from dataclasses import dataclass
from hashlib import sha256
import re

from .course_claims import fold, strip_prompt
from .course_doctrine import Proof, Unit, EXPRESSION
from .course_claims import NATURE, DIGEST


@dataclass(frozen=True)
class Distinction:
    refs: tuple
    verdict: bool | None
    principle: str
    reason: str
    example: str
    book: Unit | None = None

    @property
    def textbook_id(self):
        return self.book.code if self.book else FAULT


FAULT="TH_CH05_SEC04_ERROR_CLASSIFICATION"
FAULT_PIN="0ea56c3ca66434b85e7a3b9ca65ada234f4740f1882bfad09ba5262e99593990"
PINS={
    16:"d9ff3953ba0b9668913350e09b114367f553292ce443594f081b475975660e9a",
    19:"f78a2e75545e32e341406515493936fe1d3851442abe3f0beb99febf5e536882",
    20:"5db23177034367a329e5ee57d3a3e10fe55388280594078629019f7e1094d792",
    21:"772fd0ab3843b17a6dc52e140ac1ea9b4bd8e631df16e2789b5f9c2904c489be",
}


@dataclass(frozen=True)
class Attitude:
    name: str
    foresight: str
    will: str
    example: str

    def describe(self):
        return (f"**{self.name.capitalize()}**\n\n- **Lý trí.** {self.foresight}"
                f"\n- **Ý chí.** {self.will}")


AWARE="Chủ thể nhận thức rõ tính nguy hiểm của hành vi và thấy trước hậu quả"
DIRECT=Attitude("cố ý trực tiếp",AWARE+" có thể hoặc tất yếu xảy ra.",
    "Chủ thể mong muốn hậu quả xảy ra.",
    "A cố tình làm hỏng sản phẩm của B vì muốn B không thể giao hàng. "
    "Xét riêng hậu quả làm hỏng sản phẩm, đó là điều A muốn.")
INDIRECT=Attitude("cố ý gián tiếp",AWARE+" có thể xảy ra.",
    "Chủ thể không mong muốn hậu quả nhưng có ý thức để mặc cho hậu quả xảy ra.",
    "A biết xả nước lúc này có thể làm ngập kho bên cạnh. A không muốn kho bị ngập "
    "nhưng chấp nhận cả khả năng ấy và vẫn xả.")
CONFIDENT=Attitude("vô ý vì quá tự tin",
    "Chủ thể thấy trước hành vi có thể gây ra hậu quả nguy hại.",
    "Chủ thể không mong muốn hậu quả và tin rằng hậu quả sẽ không xảy ra hoặc có thể ngăn ngừa được.",
    "A biết khi xả nước có thể làm ngập kho nhưng quá tin vào khả năng ngăn nước của máy bơm, "
    "nên vẫn xả và kho bị ngập.")
CARELESS=Attitude("vô ý do cẩu thả",
    "Chủ thể không thấy trước hậu quả dù trong hoàn cảnh đó phải thấy trước và có thể thấy trước.",
    "Chủ thể thiếu sự thận trọng cần thiết. Không có cơ sở gán ý thức để mặc hậu quả.",
    "Người phụ trách quên kiểm tra van theo quy trình nên không lường trước việc nước tràn "
    "vào kho, dù có nghĩa vụ và đủ khả năng nhận ra nguy cơ này.")
KINDS={fold(k.name):k for k in (DIRECT,INDIRECT,CONFIDENT,CARELESS)}
K=r"(?:loi )?("+"|".join(KINDS)+r")"
PREFIX=r"(?:(?:trong |doi voi |o |khi |voi |truong hop )?(?:nguoi (?:co |mac |pham )?)?)"
WHO=r"(?:(?:nguoi (?:thuc hien(?: hanh vi)?|vi pham|pham toi)|chu the|ho|nguoi do) )?"
EFFECT=r"(?:cho )?hau qua(?: nguy hai| nguy hiem)?(?: do)?(?: (?:co the |se )?xay ra)?"
FORESEE=r"(?:thay truoc|luong truoc|du lieu truoc) "+EFFECT.replace("co the |se ","co the ")
CERTAIN=r"(?:thay truoc|luong truoc) hau qua(?: do)? (?:se|tat yeu|chac chan) xay ra"
MISSED=(r"khong "+FORESEE+r" (?:mac du|du) (?:phai|co nghia vu) thay truoc va "
        r"co the thay truoc(?: hau qua(?: do)?)?")
WANT=r"mong muon "+EFFECT
ALLOW=r"(?:co y thuc )?(?:de mac|bo mac) "+EFFECT
TRUST=r"(?:cho|tin|tin tuong) rang hau qua(?: do)? (?:se )?khong xay ra"
PREVENT=r"co the ngan (?:ngua|chan)(?: duoc)?(?: hau qua(?: do)?)?"
AVOID=r"(?:"+TRUST+r"(?: hoac "+PREVENT+r")?|(?:tin|cho) rang "+PREVENT+r")"
EXPECT=r"(?:da )?"+FORESEE+r" nhung "+AVOID
ACCEPT=(r"(?:("+FORESEE+r") nhung )?khong mong muon(?: hau qua(?: xay ra)?)? "
        r"(?:nhung|ma|va) "+ALLOW)
ATTRIBUTES=(
    (FORESEE, {DIRECT,INDIRECT,CONFIDENT}, "khả năng thấy trước hậu quả"),
    (WANT, {DIRECT}, "mong muốn hậu quả"),
    (ALLOW, {INDIRECT}, "thái độ chấp nhận để mặc hậu quả"),
    (AVOID, {CONFIDENT}, "niềm tin có thể tránh hậu quả"),
)


def _why(a,b):
    pair={a,b}
    if pair=={INDIRECT,CONFIDENT}:
        return ("Cả hai đều thấy trước nguy cơ và không mong muốn hậu quả. Điểm phân biệt là "
                "để mặc cho hậu quả xảy ra hay tin có thể ngăn được hậu quả.")
    if pair=={DIRECT,INDIRECT}:
        return ("Cả hai đều thấy trước hậu quả. Ở cố ý trực tiếp, chủ thể mong muốn hậu quả. "
                "Ở cố ý gián tiếp, họ không mong muốn nhưng chấp nhận để mặc.")
    if CARELESS in pair:
        return ("Mấu chốt là đã thấy trước nguy cơ trong thực tế hay chưa. "
                "Với vô ý do cẩu thả, cần xác định cả nghĩa vụ lẫn khả năng thấy trước.")
    return "Mong muốn hậu quả khác với tin rằng hậu quả sẽ không xảy ra hoặc ngăn được."


def _choice(verdict,k,reason,other=None):
    if other is not None:
        reason+=" "+_why(k,other)
    example=k.example if not other else f"{k.example} {other.example}"
    unit=Unit(FAULT,FAULT_PIN,"Phân loại lỗi",5,k.describe()+
              ("\n\n"+other.describe() if other else ""),example)
    return Distinction((),verdict,unit.principle,reason,unit.example)


def _single(k,pred):
    if m:=re.fullmatch(r"(khong phai |khong )?(?:la |thuoc )(?:nhom )?(?:loi )?(co y|vo y)",pred):
        return _choice((fold(k.name).startswith(m[2]))!=bool(m[1]), k,
                       f"{k.name.capitalize()} thuộc nhóm lỗi {k.name.split(' ')[0]} ý.")
    if re.fullmatch(r"khong (?:can|doi hoi) (?:co )?kha nang thay truoc hau qua",pred) and k==CARELESS:
        return _choice(False,k,"Nếu chủ thể không thể thấy trước hậu quả thì thiếu một điều kiện của lỗi này.")
    if re.fullmatch(MISSED,pred):
        return _choice(k==CARELESS,k,"Điều kiện kép này mô tả lỗi vô ý do cẩu thả.")
    if re.fullmatch(FORESEE+r" nhung khong "+WANT,pred):
        return _choice(k in (INDIRECT,CONFIDENT),k,"Phải xét đồng thời việc thấy trước và mong muốn hậu quả.")
    if re.fullmatch(EXPECT,pred):
        return _choice(k==CONFIDENT,k,"Niềm tin rằng hậu quả có thể tránh được là dấu hiệu của vô ý vì quá tự tin.")
    if re.fullmatch(r"(?:luon |deu )?"+CERTAIN,pred) and k==CONFIDENT:
        return _choice(False,k,"Thấy trước khả năng xảy ra hậu quả khác với chắc chắn hậu quả sẽ xảy ra.")
    if k==CONFIDENT and re.fullmatch(r"(?:luon|chi) "+TRUST,pred):
        return _choice(False,k,"Chữ “luôn” hoặc “chỉ” loại bỏ trường hợp chủ thể tin có thể ngăn ngừa hậu quả.")
    for pattern,values,feature in ATTRIBUTES:
        m=re.fullmatch(r"(?:deu |luon )?(khong )?"+pattern,pred)
        if m:
            verdict=(k in values)!=bool(m[1])
            target="phù hợp" if verdict else "không phù hợp"
            return _choice(verdict,k,f"Nhận định về {feature} {target} với dấu hiệu của lỗi {k.name}.")
    return None


def _pair(text):
    ask = (r"(?:(?:vi sao|tai sao) "+K+r" khac (?:voi )?"+K
           +r"|"+K+r" khac (?:voi )?"+K+r" (?:o diem nao|o dau|nhu the nao|the nao))")
    if m:=re.fullmatch(ask,text):
        a,b=KINDS[m[1] or m[3]],KINDS[m[2] or m[4]]
        if a!=b:
            return _choice(None,a,"Xét cùng một hậu quả khi so sánh.",b)
    if m:=re.fullmatch(r"(?:phan biet|so sanh) "+K+r" (?:voi|va) "+K,text):
        a,b=KINDS[m[1]],KINDS[m[2]]
        if a!=b:
            return _choice(None,a,"Xét riêng nhận thức và thái độ đối với cùng một hậu quả.",b)
        return None
    m=re.fullmatch(r"(?:ca |ca hai )?"+K+r" (?:va|voi) "+K+r" (?:thi )?(?:deu )?(.+)",text)
    if not m:
        return None
    a,b,pred=KINDS[m[1]],KINDS[m[2]],m[3]
    if a==b:
        return None
    if re.fullmatch(r"(?:co gi khac nhau|khac nhau (?:o dau|nhu the nao))",pred):
        return _choice(None,a,"Cần so sánh cả lý trí và ý chí.",b)
    if match:=re.fullmatch(r"(giong|khac) nhau (?:o|ve) (?:yeu to )?y chi",pred):
        if CARELESS in (a,b):
            return None
        return _choice(match[1]=="khac",a,"So sánh thái độ đầy đủ đối với hậu quả.",b)
    x,y=_single(a,pred),_single(b,pred)
    if x and y:
        return _choice(x.verdict and y.verdict,a,
                       "Đặc điểm nêu ra phải đúng với cả hai hình thức lỗi." if not (x.verdict and y.verdict)
                       else "Cả hai đều có đặc điểm nêu trong nhận định.",b)
    return None


def _fault(text):
    groups=r"(?:(?:loi )?co y (?:va|voi) (?:loi )?vo y|(?:loi )?vo y (?:va|voi) (?:loi )?co y)"
    if re.fullmatch(r"(?:(?:phan biet|so sanh) "+groups+"|"+groups+r" khac nhau (?:nhu )?the nao)",text):
        return Distinction((),None,"Cố ý gồm cố ý trực tiếp và cố ý gián tiếp. Vô ý gồm vô ý vì quá tự tin và vô ý do cẩu thả.",
            "Về lý trí, người cố ý thấy trước hậu quả, người vô ý có thể thấy trước hoặc không thấy trước. "
            "Về ý chí, người cố ý mong muốn hoặc để mặc hậu quả. Người vô ý vì quá tự tin tin rằng hậu quả "
            "không xảy ra hoặc ngăn được. Người vô ý do cẩu thả không thấy trước dù phải và có thể thấy trước.",
            INDIRECT.example+" "+CONFIDENT.example)
    if re.fullmatch(r"loi (?:gian tiep|truc tiep) la gi",text):
        k=INDIRECT if "gian" in text else DIRECT
        return _choice(None,k,f"Trong phân loại lỗi, thuật ngữ đầy đủ ở đây là {k.name}.")
    if pair:=_pair(text):
        return pair
    if m:=re.fullmatch(r"(?:(?:the nao la|giai thich|neu khai niem) "+K+r"|"+K+r" (?:la gi|la nhu the nao))",text):
        k=KINDS[m[1] or m[2]]
        return _choice(None,k,"Cần xem xét đồng thời nhận thức về hậu quả và thái độ đối với hậu quả đó.")
    if re.fullmatch(r"loi (?:co|gom|bao gom) (?:may|nhung|bao nhieu) (?:hinh thuc|loai)(?: nao)?",text):
        return Distinction((),None,"Có hai nhóm lỗi là cố ý và vô ý. Theo cách chia chi tiết có bốn hình thức.",
            "Về lý trí, xem chủ thể có thấy trước hậu quả hay không. Về ý chí, phân biệt mong muốn "
            "(cố ý trực tiếp), để mặc (cố ý gián tiếp) và tin có thể tránh (vô ý vì quá tự tin). "
            "Vô ý do cẩu thả đòi hỏi chủ thể không thấy trước dù phải và có thể thấy trước.",CONFIDENT.example)
    if m:=re.fullmatch(PREFIX+K+r" (la |thi )?"+WHO+r"(.+)",text):
        pred=m[3]
        if m[2]=="la " and pred in ("loi co y","loi vo y","co y","vo y"):
            pred="la "+pred
        return _single(KINDS[m[1]],pred)
    m=re.fullmatch(WHO+r"(?:da )?(?P<what>.+?) (?:la|thuoc|thi la|day la) (?:loi )?(?P<label>gi|"+
                   "|".join(KINDS)+r")",text)
    if m:
        feat=m["what"]
        if re.fullmatch(ACCEPT,feat):
            kind=INDIRECT
        elif re.fullmatch(MISSED,feat):
            kind=CARELESS
        elif re.fullmatch(EXPECT,feat):
            kind=CONFIDENT
        else:
            kind=None
        if kind:
            return _choice(None if m["label"]=="gi" else kind==KINDS[m["label"]],kind,
                           f"Dấu hiệu mô tả phù hợp với lỗi {kind.name} khi các điều kiện nhận thức nêu trên được đáp ứng.")
    if re.fullmatch(WHO+r"(?:cu |chi can )?"+FORESEE+r" (?:thi |nen )?(?:luon |chac chan )?la (?:co )?(?:loi )?co y",text):
        return _choice(False,CONFIDENT,"Thấy trước nguy cơ chưa đủ để kết luận có lỗi cố ý.",INDIRECT)
    if re.fullmatch(WHO+r"(?:(?:da )?thay truoc hau qua(?: co the xay ra)? nhung )?khong "+WANT+
                    r" (?:thi |nen )?(?:luon |chac chan |tat yeu )?la (?:loi )?(?:vo y|co y gian tiep)",text):
        return _choice(False,INDIRECT,"Chỉ biết chủ thể không muốn hậu quả chưa đủ để xếp loại lỗi.",CONFIDENT)
    return None


def _capacity(text):
    ability=r"nang luc hanh vi(?: dan su)?(?: cua ca nhan)?"
    rights=r"nang luc phap luat(?: dan su)?(?: cua ca nhan)?"
    pair=rf"(?:{ability} (?:va|voi) {rights}|{rights} (?:va|voi) {ability})"
    intro="Năng lực pháp luật dân sự là khả năng có quyền và nghĩa vụ dân sự."
    act="Năng lực hành vi dân sự là khả năng bằng hành vi của mình xác lập, thực hiện quyền và nghĩa vụ dân sự."
    example="Một em bé có thể là chủ sở hữu tài sản. Khả năng tự mình giao kết hợp đồng là vấn đề khác."
    if re.fullmatch(r"nguoi (?:tu )?du 18 tuoi(?: tro len)? la nguoi thanh nien",text):
        return Distinction(((20,1),),True,"Người thành niên là người từ đủ mười tám tuổi trở lên.",
            "Mốc phân biệt là ngày đủ 18 tuổi. Đây là tiêu chí về tuổi.",
            "Một người vừa tròn 18 tuổi đã là người thành niên.")
    if "dan su" not in text:
        return None
    if re.fullmatch(r"(?:moi|tat ca) (?:tre em|nguoi duoi 18 tuoi) (?:deu )?khong co "+ability,text):
        return Distinction(((21,3),),False,
            "Người từ đủ sáu tuổi đến chưa đủ mười lăm tuổi có thể tự thực hiện giao dịch phục vụ "
            "nhu cầu sinh hoạt hằng ngày phù hợp với lứa tuổi.",
            "Cần người đại diện đồng ý trong nhiều giao dịch không có nghĩa là trẻ không thể tự giao dịch.",
            "Trẻ mười tuổi có thể tự mua một quyển vở để đi học.")
    if re.fullmatch(ability+r" co tu khi (?:duoc )?sinh ra",text):
        return Distinction(((16,3),(19,0),(21,2)),False,
            "Năng lực pháp luật dân sự có từ khi sinh ra. Năng lực hành vi đòi hỏi cá nhân tự mình xác lập, "
            "thực hiện quyền và nghĩa vụ.",
            "Hai khái niệm có điều kiện khác nhau. Người chưa đủ sáu tuổi giao dịch qua người đại diện theo pháp luật.",
            "Trẻ sơ sinh có thể có tài sản nhưng không tự mình giao kết hợp đồng.")
    if re.fullmatch(r"(?:chu the|ca nhan|nguoi) nao cung co nang luc hanh vi dan su day du",text):
        return Distinction(((21,2),),False,"Giao dịch của người chưa đủ sáu tuổi do người đại diện theo pháp luật xác lập, thực hiện.",
            "Chỉ cần một nhóm cá nhân không thể tự mình giao dịch là đủ bác bỏ chữ “nào cũng”.",
            "Em bé bốn tuổi cần người đại diện xác lập giao dịch thay mình.")
    if re.fullmatch(r"(?:phan biet|so sanh|giai thich) "+pair+"|"+pair+r" (?:khac nhau nhu the nao|co gi khac nhau)",text):
        verdict=None
    elif m:=re.fullmatch(pair+r" (la mot|giong nhau|dong nhat|khong dong nhat|khac nhau)",text):
        verdict=m[1] in ("khong dong nhat","khac nhau")
    else:
        for topic,basis,prose,why in [(rights,((16,1),),intro,"Khả năng có quyền khác với việc đang sở hữu một tài sản cụ thể."),
                                     (ability,((19,0),),act,"Điểm quan trọng là chính cá nhân xác lập và thực hiện quyền, nghĩa vụ bằng hành vi của mình.")]:
            if re.fullmatch(r"(?:the nao la "+topic+"|"+topic+r" la gi)",text):
                return Distinction(basis,None,prose,why,example)
        if (m:=re.fullmatch(r"(?:tre em|tre so sinh) (khong )?co nang luc phap luat dan su "
                            r"(?:nhung|vi) (?:chua the|khong the|khong) tu (?:minh )?"
                            r"(?:xac lap giao dich(?: dan su)?|giao ket hop dong)(?: duoc)?",text)):
            if text.startswith("tre em ") and not m[1]:
                return None
            return Distinction(((16,3),(21,2)),not m[1],
                "Năng lực pháp luật dân sự có từ khi sinh ra. Giao dịch của người chưa đủ sáu tuổi "
                "do người đại diện theo pháp luật xác lập, thực hiện.",
                "Việc một em bé cần người đại diện thực hiện giao dịch không làm mất khả năng có quyền dân sự.",
                "Trẻ sơ sinh có thể có tài sản riêng dù người đại diện phải thực hiện giao dịch thay trẻ.")
        if re.fullmatch(r"(?:moi|tat ca) (?:ca nhan|nguoi) (?:da |tu )?du 18 tuoi(?: tro len)? (?:deu )?"
                        r"co (?:nang luc hanh vi dan su day du|day du nang luc hanh vi dan su)",text):
            return Distinction(((20,2),),False,"Người thành niên có năng lực hành vi dân sự đầy đủ theo nguyên tắc chung.",
                "Chữ “mọi” bỏ qua các ngoại lệ được chính khoản này viện dẫn. "
                "Đủ tuổi thành niên chưa loại trừ các ngoại lệ đó.",
                "Người thành niên đã được Tòa án tuyên mất năng lực hành vi dân sự là một ngoại lệ.")
        return None
    return Distinction(((16,1),(19,0)),verdict,intro+" "+act,
        "Một bên trả lời câu hỏi ai có thể có quyền và nghĩa vụ. Bên kia xét cá nhân có thể tự mình "
        "làm phát sinh và thực hiện các quyền, nghĩa vụ đó hay không.",example)


def _doctrine(text):
    concepts=r"(?:quy pham phap luat (?:voi|va) dieu luat|dieu luat (?:voi|va) quy pham phap luat)"
    if re.fullmatch(r"(?:phan biet|so sanh) "+concepts,text):
        return Distinction((),None,EXPRESSION.principle,
            "Quy phạm là quy tắc xử sự. Điều là cách văn bản sắp xếp nội dung. Một điều có thể chứa nhiều "
            "quy phạm và một quy phạm có thể được thể hiện ở nhiều điều.",EXPRESSION.example,EXPRESSION)
    if re.fullmatch(r"nha nuoc chi (?:phuc vu|bao ve)(?: loi ich(?: cua)?)? giai cap thong tri",text):
        unit=Unit(NATURE,DIGEST[NATURE],"Bản chất của Nhà nước",1,
            "Bản chất của Nhà nước có cả tính giai cấp và tính xã hội.",
            "Nhà nước tổ chức phòng chống dịch bệnh và cứu trợ thiên tai cho cộng đồng.")
        return Distinction((),False,unit.principle,
            "Từ “chỉ” bỏ qua việc Nhà nước còn tổ chức và giải quyết các công việc chung của xã hội.",
            unit.example,unit)
    if m:=re.fullmatch(r"(khong phai )?(?:moi|tat ca(?: cac)?) vi pham phap luat (?:deu )?la toi pham",text):
        unit=Unit("TB_CH05_5.1_5.2","484b4dd04b98730152cff2c691bf387cd12ccfc8eae54112b09693997f53c45d",
            "Vi phạm pháp luật và trách nhiệm pháp lý",5,
            "Tội phạm là một loại vi phạm pháp luật. Vi phạm còn có thể thuộc lĩnh vực hành chính, dân sự hoặc kỷ luật.",
            "Một người thành niên đi xe máy không đội mũ bảo hiểm, chỉ có lỗi này và không thuộc ngoại lệ, "
            "có thể bị xử phạt hành chính. Riêng việc đó không cấu thành tội phạm.")
        return Distinction((),bool(m[1]),unit.principle,
            "Muốn xác định tội phạm phải xét những dấu hiệu luật hình sự quy định. "
            "Chỉ biết có vi phạm pháp luật thì chưa thể kết luận là tội phạm.",unit.example,unit)
    return None


def interpret(raw):
    if len(raw)>2500:
        return None
    # Only a neutral follow-up asking for classification may follow a complete premise.
    query=re.sub(r"[.]\s*(?:đây|đó) là (?:loại )?lỗi gì\s*[?]?$"," là lỗi gì",raw.strip(),flags=re.I)
    text=strip_prompt(query)
    if not text:
        return None
    text=re.sub(r"\bvo y (?:do|vi) qua tu tin\b","vo y vi qua tu tin",text)
    text=re.sub(r"\bvo y (?:do|vi) cau tha\b","vo y do cau tha",text)
    text=re.sub(r"^pldc ","",text)
    text=re.sub(r" vi du$","",text) if text.startswith(("giai thich ","phan biet ")) else text
    return _fault(text) or _capacity(text) or _doctrine(text)


def clarify(raw):
    text=" ".join(fold(raw).split())
    if len(text)>2500:
        return None
    if re.search(r"\b(?:loi gi|hinh thuc loi|loai loi|loi co y|loi vo y|co y (?:truc|gian) tiep|"
                 r"vo y (?:do|vi) (?:cau tha|qua tu tin)|thay truoc hau qua|mong muon hau qua)\b",text):
        return ("Cần làm rõ hai điểm. Chủ thể có thấy trước hậu quả không? Nếu có, họ mong muốn, "
                "để mặc hay tin có thể ngăn được hậu quả? Nếu không, cần biết họ có nghĩa vụ và "
                "có khả năng thấy trước hậu quả trong hoàn cảnh đó hay không.")
    if re.search(r"\b(?:mat nang luc hanh vi dan su|kho khan trong nhan thuc|han che nang luc hanh vi dan su)\b",text):
        return ("Cần đối chiếu bản gốc và quyết định của Tòa án trong trường hợp cụ thể. "
                "Hãy nêu tình trạng được xác định và thời điểm áp dụng. "
                "Không thể chỉ dựa vào tên một bệnh để kết luận về năng lực hành vi dân sự.")
    if re.search(r"\bnang luc (?:phap luat|hanh vi) dan su\b",text):
        return ("Cần phân biệt khả năng có quyền với việc tự mình thực hiện giao dịch. "
                "Hãy cho biết độ tuổi, loại giao dịch và vai trò của người đại diện, nếu có.")
    if "quy pham phap luat" in text and "dieu luat" in text:
        return "Hãy tách nhận định về quy tắc xử sự và nhận định về cách trình bày điều luật."
    return None


def render(proof,docs,index):
    if not proof or not docs or not all(docs):
        return None
    lead={True:"ĐÚNG.",False:"SAI.",None:""}[proof.verdict]
    if not proof.refs:
        unit=proof.book or Unit(FAULT,FAULT_PIN,"Phân loại lỗi",5,proof.principle,proof.example)
        body=Proof(unit,proof.verdict is not False,proof.reason).render(docs)
        if body is None:
            return None
        return lead,body.split("\n\n",1)[1]
    if len(proof.refs)!=len(docs):
        return None
    names=[]
    for doc,(n,k) in zip(docs,proof.refs):
        pin,units=index.get(str(n),(None,{}))
        if not (doc.doc_id==f"BLDS2015_D{n}" and doc.doc_type=="article" and doc.is_active
                and doc.law_code=="BLDS2015" and doc.article_number==n and not doc.deprecation_warning
                and doc.effective_date=="2017-01-01" and doc.verification_status=="verified_official"
                and doc.source_doc=="91/2015/QH13" and pin==PINS[n]==sha256(doc.content.encode()).hexdigest()
                and units.get((str(k),None))):
            return None
        names.append((f"Khoản {k} " if k else "")+f"Điều {n} Bộ luật Dân sự 2015")
    return lead,("**Căn cứ pháp lý.** "+". ".join(names)+".\n\n"+proof.principle+
                 "\n\n**Giải thích.** "+proof.reason+"\n\n**Ví dụ.** "+proof.example)
