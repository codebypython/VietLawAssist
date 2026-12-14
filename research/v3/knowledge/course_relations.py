"""Evaluate the direction and scope of introductory course propositions."""
from dataclasses import dataclass
import re

from .course_claims import fold, strip_prompt
from .course_doctrine import Proof, Unit

MORALS = Unit(
    "TH_CH03_SEC03_LAW_AND_MORALS",
    "3d695fc669d8988519b969bb409ca17c96685e5cbe8992f2412a933da3f67c34",
    "Pháp luật, đạo đức và quy phạm xã hội", 3,
    "Cả pháp luật và đạo đức đều có thể định hướng cách xử sự. Nhà nước ban hành hoặc thừa nhận "
    "quy phạm pháp luật và bảo đảm việc thực hiện. Chuẩn mực đạo đức dựa vào lương tâm và dư luận xã hội.",
    "Giữ lời hẹn đi dạo với bạn là một cách giữ chữ tín. Lỡ hẹn có thể bị chê trách, "
    "nhưng riêng lời hẹn xã giao ấy không tạo nghĩa vụ pháp lý phải đến.")
ATTRIBUTES = Unit(
    "TH_CH03_SEC02_LAW_ATTRIBUTES",
    "631bb728be4c6ff40b4ee9396deeb038f2d3d5803e4e5a88ebae5ac11ae1799a",
    "Thuộc tính của pháp luật", 3,
    "Trong cách phân loại của mục này, pháp luật có ba thuộc tính cơ bản gồm tính quy phạm phổ biến, "
    "tính xác định chặt chẽ về hình thức và tính được bảo đảm thực hiện bằng quyền lực nhà nước.",
    "Khi đèn đỏ và phải dừng, người lái xe có thể tự dừng trước vạch dù không có ai trực tiếp yêu cầu.")
RELATION = Unit(
    "TH_CH04_SEC03_QHPL_ELEMENTS",
    "fe3b5f120202b09d72699f9398b351524614f8be56045fc0e186ed9cfa489de0",
    "Quan hệ pháp luật", 4,
    "Quan hệ pháp luật là quan hệ xã hội do quy phạm pháp luật điều chỉnh. "
    "Các chủ thể có quyền và nghĩa vụ pháp lý được Nhà nước bảo đảm thực hiện.",
    "Hai người bạn hẹn đi dạo chưa vì lời hẹn xã giao đó mà có nghĩa vụ pháp lý phải đến. "
    "Khi họ giao kết hợp đồng thuê xe hợp pháp, quan hệ thuê xe vừa là quan hệ xã hội vừa là quan hệ pháp luật.")
VIOLATION = Unit(
    "TH_CH05_SEC02_VPPL_SIGNS",
    "90bcf344234d5b7bf77317d3288ee806f7365667defaa22e9fd5255ad9f77bce",
    "Dấu hiệu của vi phạm pháp luật", 5,
    "Theo lý luận chung, vi phạm pháp luật là hành vi trái pháp luật, có lỗi, do chủ thể có năng lực "
    "trách nhiệm pháp lý thực hiện và xâm hại quan hệ xã hội được pháp luật bảo vệ.",
    "Người có đủ năng lực trách nhiệm pháp lý cố ý làm hỏng tài sản của người khác khi không được phép "
    "có thể thỏa cả các dấu hiệu trên. Nếu chủ thể chưa đạt tuổi chịu trách nhiệm theo quy định áp dụng, "
    "chỉ dựa vào tính trái pháp luật của hành vi sẽ bỏ sót điều kiện về chủ thể.")


@dataclass(frozen=True)
class Inclusion:
    specific: str
    general: str
    source: Unit
    overlap: str


KINDS = (
    Inclusion("quy phạm pháp luật","quy phạm xã hội",MORALS,
              "Quy tắc pháp luật về việc phải dừng trước đèn đỏ trong điều kiện thông thường thuộc cả hai nhóm."),
    Inclusion("quan hệ pháp luật","quan hệ xã hội",RELATION,
              "Quan hệ thuê xe theo hợp đồng hợp pháp thuộc cả hai nhóm."),
    Inclusion("vi phạm pháp luật","hành vi trái pháp luật",VIOLATION,
              "Khi có đủ các dấu hiệu của vi phạm, chính hành vi đó cũng trái pháp luật."),
)

_TERMS = "|".join(fold(v) for pair in KINDS for v in (pair.specific,pair.general))
_ALL = re.compile(
    rf"(khong phai )?(?:(?:moi|tat ca(?: cac)?|bat ky) ({_TERMS})(?: nao)? (deu |cung )?"
    rf"|({_TERMS}) nao (cung ))(khong phai )?la (?:mot |cac )?({_TERMS})")
_NONE = re.compile(rf"khong co ({_TERMS}) nao la (?:mot )?({_TERMS})")
_SOME = re.compile(rf"(?:mot so|co (?:nhung|mot so|it nhat mot)) ({_TERMS}) (khong phai )?la (?:mot )?({_TERMS})")


def _inclusion(text):
    if m:=_ALL.fullmatch(text):
        if m[6] and (m[1] or not (m[3] or m[5])):
            return None
        left,right=m[2] or m[4],m[7]
        kind="none" if m[6] else "not_all" if m[1] else "all"
    elif m:=_NONE.fullmatch(text):
        left,right=m.groups()
        kind="none"
    elif m:=_SOME.fullmatch(text):
        left,right=m[1],m[3]
        kind="not_all" if m[2] else "some"
    else:
        return None
    for pair in KINDS:
        narrow,broad=pair.specific,pair.general
        if {left,right}!={fold(narrow),fold(broad)}:
            continue
        forward = left==fold(narrow)
        ok={"all":forward,"not_all":not forward,"some":True,"none":False}[kind]
        if kind in ("none","some"):
            why=("Hai nhóm có phần chung. " + pair.overlap +
                 (" Chỉ một trường hợp chung cũng đủ bác bỏ nhận định phủ nhận mọi trường hợp." if kind=="none" else ""))
        else:
            why=f"Mọi {narrow} đều là {broad}, nhưng có {broad} không phải là {narrow}."
            if kind=="not_all":
                why+=" Câu hỏi chỉ cần một ngoại lệ cho chiều đang xét."
                why+=(" Chiều này không có ngoại lệ theo định nghĩa." if forward else " Có thể tìm được ngoại lệ như vậy.")
            elif not forward:
                why+=" Đề bài đã đảo chiều quan hệ bao hàm."
        return Proof(pair.source,ok,why)
    return None


def _text(raw):
    text=strip_prompt(raw)
    text=re.sub(r"\bhanh vi vi pham phap luat\b","vi pham phap luat",text)
    return re.sub(r"\b(?:qhxh|qhpl|qppl|qpxh|vppl)\b",lambda m:{
        "qhxh":"quan he xa hoi","qhpl":"quan he phap luat","qppl":"quy pham phap luat",
        "qpxh":"quy pham xa hoi","vppl":"vi pham phap luat"}[m[0]],text)


STATE_POWER = Unit(
    "TH_CH01_SEC03_STATE_CHARACTERISTICS",
    "e16f76e33f27b789f7bc220c0f238a957d61bb1381481d6df35db5fd44f52c5f",
    "Đặc trưng của Nhà nước", 1,
    "Trong lý luận chung, quyền ban hành pháp luật là một đặc trưng của Nhà nước. "
    "Quyền này được thực hiện thông qua các chủ thể có thẩm quyền, trong phạm vi được giao.",
    "Một hội sinh viên có thể đặt nội quy sinh hoạt cho thành viên. Nội quy ấy không tự trở thành pháp luật.")


def _necessary_signs(text):
    """Keep a necessary condition distinct from a sufficient one."""
    if m:=re.fullmatch(r"(khong phai )?(?:(?:moi|tat ca(?: cac)?) vi pham phap luat (?:deu )?"
                       r"|vi pham phap luat nao cung |vi pham phap luat (?:luon |bat buoc ))"
                       r"(?:phai )?co loi",text):
        verdict=not m[1]
    elif m:=re.fullmatch(r"loi (khong phai )?la (?:mot )?(?:dau hieu|dieu kien) "
                         r"(?:bat buoc|can thiet) (?:cua|de xac dinh) vi pham phap luat",text):
        verdict=not m[1]
    elif re.fullmatch(r"chi can (?:chu the )?co loi (?:thi )?(?:da )?la vi pham phap luat",text):
        verdict=False
    else:
        return None
    return Proof(VIOLATION,verdict,
                 "Lỗi là điều kiện cần. Chỉ riêng lỗi chưa đủ để kết luận có vi phạm. "
                 "Cần kiểm tra cả hành vi trái pháp luật, năng lực trách nhiệm pháp lý "
                 "của chủ thể và quan hệ xã hội bị xâm hại.")


def _authority(text):
    if re.fullmatch(r"chi (?:co )?nha nuoc moi (?:co quyen|co tham quyen|duoc) ban hanh phap luat",text):
        return Proof(STATE_POWER,True,
                     "Nhận định xét Nhà nước trong tương quan với các tổ chức khác. "
                     "Quyền đặt nội quy trong một tổ chức khác với quyền ban hành pháp luật.")
    if m:=re.fullmatch(r"(?:moi|tat ca(?: cac)?) (co quan nha nuoc|to chuc xa hoi) (?:deu )?"
                       r"(?:co quyen|co tham quyen|duoc) ban hanh phap luat",text):
        if m[1]=="co quan nha nuoc":
            unit=Unit(STATE_POWER.code,STATE_POWER.pin,STATE_POWER.title,1,STATE_POWER.principle,
                      "Việc một cơ quan tiếp nhận hồ sơ hành chính không tự trao cho cơ quan ấy "
                      "quyền đặt ra quy phạm pháp luật.")
            return Proof(unit,False,"Đề bài đồng nhất quyền của Nhà nước với quyền của từng cơ quan. "
                         "Muốn ban hành quy phạm phải có thẩm quyền cụ thể.")
        return Proof(STATE_POWER,False,"Quyền tự quản của một tổ chức xã hội không tự trao cho "
                     "tổ chức đó quyền ban hành pháp luật.")
    return None


def assess(raw):
    text=_text(raw)
    if not text:
        return None
    if proof:=_inclusion(text) or _necessary_signs(text) or _authority(text):
        return proof
    if m:=re.fullmatch(r"(khong phai )?(?:moi|tat ca(?: cac)?) (?:quy tac xu su (?:ton tai )?trong xa hoi"
                       r"(?: co nha nuoc)? (?:deu )?la (?:quy pham )?phap luat|hanh vi (?:vi pham|trai) dao duc "
                       r"(?:deu )?(?:la vi pham phap luat|bi xu phat theo phap luat))",text):
        return Proof(MORALS,bool(m[1]),"Một yêu cầu về đạo đức không tự tạo ra nghĩa vụ pháp lý. "
                     "Muốn kết luận có vi phạm còn phải xác định quy phạm pháp luật điều chỉnh hành vi.")
    if m:=re.fullmatch(r"(?:phap luat (khong phai )?la (?:cong cu|phuong tien) duy nhat (?:de )?"
                       r"|chi (?:co )?phap luat moi )(?:quan ly xa hoi|dieu chinh (?:cac )?quan he xa hoi)",text):
        return Proof(MORALS,bool(m[1]),"Từ “duy nhất” loại bỏ vai trò điều chỉnh của đạo đức và tập quán. "
                     "Tùy quan hệ, nhiều loại quy tắc có thể cùng định hướng hành vi.")
    if m:=re.fullmatch(r"(?:phap luat va dao duc|dao duc va phap luat) "
                       r"(co the cung dieu chinh (?:mot hanh vi|mot quan he xa hoi)|"
                       r"hoan toan tach biet nhau|khong the cung dieu chinh mot hanh vi)",text):
        overlap=Unit(MORALS.code,MORALS.pin,MORALS.title,3,MORALS.principle,
                     "Một người hoàn trả đúng hạn khoản tiền đến hạn theo hợp đồng vay hợp pháp. "
                     "Hành vi đó vừa thực hiện nghĩa vụ trả nợ vừa thể hiện việc giữ chữ tín.")
        return Proof(overlap,m[1].startswith("co the"),"Hai chuẩn mực có thể cùng hướng đến một cách xử sự "
                     "dù khác nhau về nguồn gốc và cách bảo đảm thực hiện.")
    if re.fullmatch(r"(?:phap luat|quy pham phap luat) (?:duoc (?:bao dam|dam bao) "
                    r"thuc hien bang (?:quyen luc|suc manh cua) nha nuoc|co tinh quy pham pho bien)",text):
        return Proof(ATTRIBUTES,True,"Nhà nước tạo điều kiện để quy tắc được thực hiện và có thể áp dụng "
                     "biện pháp cưỡng chế khi đủ điều kiện. Người dân cũng có thể tự giác làm theo quy tắc.")
    if re.fullmatch(r"(?:(?:phap luat|quy pham phap luat) chi duoc (?:bao dam |dam bao )?thuc hien "
                    r"(?:bang (?:bien phap )?cuong che (?:cua )?nha nuoc|khi nha nuoc cuong che)"
                    r"|chi khi nha nuoc cuong che thi phap luat moi duoc thuc hien)",text):
        return Proof(ATTRIBUTES,False,"Cưỡng chế chỉ là một biện pháp. Giáo dục, thuyết phục và sự tự giác "
                     "cũng góp phần đưa pháp luật vào đời sống.")
    if m:=re.fullmatch(r"(?:hanh vi|tinh) trai phap luat la dieu kien (can|du|can va du|can nhung (?:chua|khong) du)"
                       r" (?:de )?(?:xac dinh|ket luan) (?:co )?vi pham phap luat",text):
        return Proof(VIOLATION,m[1] not in ("du","can va du"),
                     "Thiếu tính trái pháp luật thì chưa thể gọi là vi phạm. Có tính trái pháp luật vẫn "
                     "phải kiểm tra lỗi và năng lực trách nhiệm pháp lý. Đây là điều kiện cần nhưng chưa đủ.")
    if m:=re.fullmatch(r"vi pham phap luat (chi )?co the (?:duoc thuc hien bang|la) "
                       r"(hanh dong|khong hanh dong|hanh dong hoac khong hanh dong)",text):
        if m[1] and " hoac " in m[2]:
            return None
        sign=Unit(VIOLATION.code,VIOLATION.pin,VIOLATION.title,5,VIOLATION.principle,
                  "Làm việc bị cấm là hành động. Người có nghĩa vụ nộp thuế, có khả năng thực hiện "
                  "nhưng cố ý không nộp khi đến hạn là ví dụ về không hành động.")
        return Proof(sign,not m[1],"Hành vi có thể là làm điều bị cấm hoặc không làm điều pháp luật bắt buộc "
                     "khi có nghĩa vụ và có khả năng thực hiện.")
    return None


def compare(text):
    if re.fullmatch(r"phap luat (?:co|gom) (?:may|bao nhieu) thuoc tinh(?: co ban)?",text):
        return Proof(ATTRIBUTES,True,"Khi phân tích một quy tắc, cần xét phạm vi áp dụng, hình thức thể hiện "
                     "và cơ chế bảo đảm thực hiện.")
    pairs=[("phap luat","dao duc",MORALS,"Cần phân biệt nguồn gốc và cơ chế bảo đảm. "
            "Một hành vi có thể vừa phù hợp pháp luật vừa phù hợp đạo đức.")]
    pairs.extend((fold(x.general),fold(x.specific),x.source,
                  f"Mọi {x.specific} đều là {x.general}. Chiều ngược lại không luôn đúng.") for x in KINDS)
    for left,right,source,why in pairs:
        for a,b in ((left,right),(right,left)):
            if re.fullmatch(rf"(?:(?:phan biet|so sanh) {a} (?:voi|va) {b}|{a} va {b} "
                            rf"(?:co gi khac nhau|khac nhau (?:nhu the nao|o dau))|"
                            rf"{a} khac {b} nhu the nao)",text):
                return Proof(source,True,why)
    return None


def in_scope_unresolved(query):
    """Do not send a partial match on the course topics to offline generation."""
    text=" ".join(re.findall("[a-z]+|[0-9]+",fold(query)))
    if (re.search(r"\b(?:vi pham phap luat|vppl)\b",text) and
            re.search(r"\b(?:co loi|loi la dau hieu|loi khong phai la dau hieu)\b",text)):
        return True
    if "ban hanh phap luat" in text and re.search(r"\b(?:co quyen|tham quyen|duoc)\b",text):
        return True
    return bool(re.search(r"\b(?:quan he xa hoi|quy pham xa hoi|vi pham dao duc|hanh vi trai phap luat"
                          r"|phap luat va dao duc|dao duc va phap luat|phap luat la cong cu|"
                          r"chuc nang doi noi|chuc nang doi ngoai|tinh giai cap|tinh xa hoi|ban chat (?:cua )?nha nuoc)\b",text))
