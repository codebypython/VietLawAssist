"""Apply selected BLDS 2015 provisions to sufficiently specified study cases."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import re

from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import CLAUSE_LINE_RE, normalize_for_search
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


@dataclass(frozen=True)
class CivilApplication:
    answer: str | None
    source_ids: tuple[str, ...]
    reason: str
    guidance: str


_MODE_VALUES = {ArchetypeMode.GENERAL_THEORY, ArchetypeMode.FREE_CHAT}
_EXPLAIN = r"\b(?:giai thich|vi sao|phan tich|xac dinh|co y nghia gi|lieu)\b"
_COMPARE = r"\b(?:so sanh|phan biet|diem giong|khac nhau)\b"
_STATEMENT_BOUNDARY = re.compile(r"[.!?](?!\d)|[;\n]")
_CONDITIONAL = re.compile(r"\b(?:neu|gia su|gia dinh|gia thiet|trong truong hop|co the)\b")
_UNCERTAIN = re.compile(r"\b(?:chua ro|chua biet|khong ro|chua xac dinh|khong the xac minh|chua chac|chua du thong tin)\b")
_OTHER_EXERCISE = re.compile(
    r"\b(?:dung hay sai|dung sai|phan tich cau thanh|cau truc (?:cua )?quy pham|"
    r"(?:cac|ba|tung) bo phan (?:cua )?quy pham|xac dinh loai vi pham)\b"
)
_OTHER_ISSUE = re.compile(
    r"\b(?:xung dot phap luat|luat nuoc ngoai|to tung hinh su|phat hanh chinh|"
    r"tinh (?:so tien|muc) boi thuong|doi lai tien dat coc|xet xu phuc tham)\b"
)
_OLD_VERSION = re.compile(r"\b(?:blds|bo luat dan su)(?: nam)? (?!2015\b)\d{4}\b|\b(?:bo luat cu|luat cu)\b")
_OLD_YEAR = re.compile(r"\b(?:nam|ngay \d{1,2} \d{1,2}) (19\d{2}|20(?:0\d|1[0-6]))\b")

# Clause fingerprints pin the operative text as well as source identity. For
# numbered articles, an excerpt must still carry the clauses the answer uses.
_BASIS = {
    158: {None: ("quyen chiem huu quyen su dung va quyen dinh doat tai san",)},
    165: {1: ("duoc chuyen giao quyen chiem huu thong qua giao dich dan su phu hop voi quy dinh cua phap luat",)},
    179: {
        1: ("nam giu chi phoi tai san mot cach truc tiep hoac gian tiep",),
        2: ("chiem huu cua nguoi khong phai la chu so huu",),
    },
    184: {2: ("nguoi chiem huu duoc suy doan la nguoi co quyen do", "phai chung minh")},
    275: {1: ("hop dong",), 5: ("gay thiet hai do hanh vi trai phap luat",)},
    584: {
        1: ("quyen loi ich hop phap khac cua nguoi khac ma gay thiet hai thi phai boi thuong",),
        2: ("su kien bat kha khang hoac hoan toan do loi cua ben bi thiet hai",
            "tru truong hop co thoa thuan khac hoac luat co quy dinh khac"),
    },
    10: {
        1: ("gay thiet hai cho nguoi khac", "vi pham nghia vu cua minh", "muc dich khac trai phap luat"),
        2: ("tinh chat hau qua", "khong bao ve mot phan hoac toan bo", "buoc boi thuong neu gay thiet hai",
            "che tai khac do luat quy dinh"),
    },
    32: {
        1: ("phai duoc nguoi do dong y", "muc dich thuong mai thi phai tra thu lao", "tru truong hop cac ben co thoa thuan khac"),
        2: ("loi ich quoc gia dan toc loi ich cong cong", "su dung tu cac hoat dong cong cong",
            "khong lam ton hai den danh du nhan pham uy tin"),
        3: ("thu hoi tieu huy cham dut viec su dung hinh anh", "boi thuong thiet hai"),
    },
    34: {
        1: ("bat kha xam pham",),
        2: ("yeu cau toa an bac bo thong tin",),
        3: ("go bo cai chinh bang chinh phuong tien thong tin dai chung do",),
        4: ("khong xac dinh duoc nguoi da dua tin", "tuyen bo thong tin do la khong dung"),
        5: ("xin loi cai chinh cong khai va boi thuong thiet hai",),
    },
    128: {
        None: ("co nang luc hanh vi dan su", "vao dung thoi diem khong nhan thuc va lam chu duoc hanh vi",
               "co quyen yeu cau toa an tuyen bo giao dich dan su do la vo hieu"),
    },
    132: {
        1: ("la 02 nam ke tu ngay", "d nguoi khong nhan thuc va lam chu duoc hanh vi cua minh xac lap giao dich"),
        2: ("het thoi hieu", "khong co yeu cau tuyen bo giao dich dan su vo hieu", "giao dich dan su co hieu luc"),
    },
    331: {
        1: ("co the duoc ben ban bao luu cho den khi nghia vu thanh toan duoc thuc hien day du",),
        2: ("lap thanh van ban rieng hoac duoc ghi trong hop dong mua ban",),
        3: ("hieu luc doi khang voi nguoi thu ba ke tu thoi diem dang ky",),
    },
    333: {
        1: ("su dung tai san va huong hoa loi loi tuc",),
        2: ("chiu rui ro ve tai san trong thoi han bao luu quyen so huu tru truong hop co thoa thuan khac",),
    },
    393: {
        1: ("su tra loi cua ben duoc de nghi ve viec chap nhan toan bo noi dung cua de nghi",),
        2: ("su im lang cua ben duoc de nghi khong duoc coi la chap nhan",
            "tru truong hop co thoa thuan hoac theo thoi quen da duoc xac lap giua cac ben"),
    },
}


def _supports(doc: RetrievedDoc, article: int) -> bool:
    if (
        doc.doc_type != "article"
        or doc.law_code != "BLDS2015"
        or doc.article_number != article
        or doc.doc_id != f"BLDS2015_D{article}"
        or not doc.is_active
        or doc.verification_status != "verified_official"
        or doc.source_doc != "91/2015/QH13"
        or doc.effective_date != "2017-01-01"
    ):
        return False
    marks = list(CLAUSE_LINE_RE.finditer(doc.content))
    clauses = {
        int(mark.group(1)): doc.content[mark.end():marks[i + 1].start() if i + 1 < len(marks) else None]
        for i, mark in enumerate(marks)
    }
    clauses[None] = doc.content
    return all(
        n in clauses and all(fragment in normalize_for_search(clauses[n]) for fragment in fragments)
        for n, fragments in _BASIS[article].items()
    )


_PHOTO = r"\b(?:hinh anh|anh (?:chup|chan dung)|su dung anh|dung anh|dang anh)\b"
_BAD_INFO = r"\b(?:thong tin (?:bia dat|sai su that)|tin (?:bia dat|gia|sai su that)|bai (?:viet|dang) bia dat|vu khong)\b"
_HONOR = r"\b(?:danh du|nhan pham|uy tin)\b"
_PUBLISH = r"\b(?:dang|dang tai|cong bo|chia se|phat tan|dua|viet|lan truyen)\b"
_USE_PHOTO = (
    r"\b(?:su dung|dung|dang|dang tai|cong bo|chia se) (?:lai )?(?:hinh anh|anh)\b|"
    r"\b(?:hinh anh|anh (?:chan dung|chup)) .{0,45}\bbi (?:su dung|dung|dang|dang tai|cong bo|chia se)\b"
)
_NO_PHOTO_USE = (
    r"\b(?:khong|chua) (?:he )?(?:bi (?:su dung|dung|dang|cong bo|chia se)|"
    r"(?:su dung|dung|dang|cong bo|chia se) (?:hinh anh|anh))\b"
)
_NO_CONSENT = (
    r"\b(?:chua xin phep|khong xin (?:phep|dong y)|khong duoc (?:chap thuan|dong y|cho phep)|"
    r"khong co (?:su )?dong y|chua duoc (?:chap thuan|dong y|cho phep)|"
    r"(?:khong|chua) duoc (?:nguoi do|nguoi trong anh|nguoi co (?:hinh )?anh|chu the) "
    r"(?:dong y|chap thuan|cho phep)|(?:da |ro rang )?tu choi cho phep)\b"
)
_CONSENT = r"\b(?:da (?:dong y|cho phep|chap thuan)|co su dong y|da xin phep va duoc dong y)\b"
_COMMERCIAL = r"\b(?:quang cao|quang ba|thuong mai|ban hang|tiep thi)\b"
_PUBLIC_EVENT = r"\b(?:hoat dong cong cong|hoi nghi cong khai|hoi thao cong khai|tran dau cong cong|buoi bieu dien cong cong)\b"
_PUBLIC_INTEREST = r"\b(?:vi|nham) loi ich (?:quoc gia|dan toc|cong cong)\b"
_NO_INJURY = r"\bkhong (?:lam )?(?:ton hai|anh huong xau|giam uy tin)\b"
_INJURY = r"\b(?:lam (?:giam uy tin|ton hai|anh huong xau)|gay ton hai|anh huong xau|xuc pham|mat uy tin)\b"


def _photo_comparison(facts: tuple[str, ...]) -> str | None:
    uses = [s for s in facts if re.search(_USE_PHOTO, s) and not re.search(_NO_PHOTO_USE, s)]
    rumors = [
        s for s in facts if re.search(_BAD_INFO, s) and re.search(_HONOR, s)
        and re.search(_PUBLISH, s) and re.search(_INJURY, s) and not re.search(_NO_INJURY, s)
        and not re.search(r"\b(?:khong|chua) (?:he )?(?:dang|cong bo|phat tan)\b", s)
    ]
    if not uses or not rumors:
        return None
    unauthorized = any(re.search(_NO_CONSENT, s) for s in uses)
    approved = any(re.search(_CONSENT, re.sub(_NO_CONSENT, "", s)) for s in uses)
    trade = any(re.search(_COMMERCIAL, s) for s in uses)
    event = [s for s in uses if re.search(_PUBLIC_EVENT, s)]
    public_interest = any(re.search(_PUBLIC_INTEREST, s) for s in uses)
    if not unauthorized or approved:
        return None
    if public_interest and not trade:
        applied = (
            "Nếu việc dùng ảnh thực sự vì lợi ích quốc gia, dân tộc hoặc lợi ích công cộng như dữ kiện "
            "đã nêu, điểm a khoản 2 Điều 32 BLDS 2015 cho phép dùng ảnh mà không cần đồng ý."
        )
    elif (
        len(event) == 1 and not trade and re.search(_NO_INJURY, event[0])
        and not re.search(_INJURY, re.sub(_NO_INJURY, "", event[0]))
    ):
        applied = (
            "Ảnh từ hoạt động công cộng được dùng mà không làm tổn hại danh dự, nhân phẩm, uy tín "
            "của người trong ảnh. Theo điểm b khoản 2 Điều 32 BLDS 2015, trường hợp này không cần xin đồng ý."
        )
    elif trade:
        applied = (
            "Ảnh được dùng để quảng bá khi chưa được đồng ý. Dữ kiện chưa cho thấy ngoại lệ tại "
            "khoản 2 Điều 32 BLDS 2015, nên việc dùng ảnh thuộc trường hợp phải xin đồng ý theo "
            "khoản 1 Điều 32 BLDS 2015. Nếu dùng vì mục đích thương mại thì còn phải trả thù lao, "
            "trừ thỏa thuận khác. Ảnh từng xuất hiện công khai tự nó chưa làm phát sinh ngoại lệ."
        )
    else:
        return None
    return (
        "**Điểm chung.** Đây là hai quyền nhân thân. Cá nhân có thể yêu cầu biện pháp bảo vệ dân sự "
        "tương ứng nếu quyền bị xâm phạm.\n\n"
        "| Tiêu chí | Quyền đối với hình ảnh | Quyền được bảo vệ danh dự, nhân phẩm, uy tín |\n"
        "|---|---|---|\n"
        "| Đối tượng | Hình ảnh của cá nhân và việc người khác sử dụng ảnh đó. | Danh dự, nhân phẩm, "
        "uy tín của cá nhân là bất khả xâm phạm theo khoản 1 Điều 34 BLDS 2015. |\n"
        "| Điều kiện | Khoản 1 Điều 32 BLDS 2015 yêu cầu sự đồng ý. Dùng vì mục đích thương mại "
        "phải trả thù lao trừ thỏa thuận khác. Theo khoản 2 Điều 32 BLDS 2015, trường hợp vì lợi ích "
        "quốc gia, dân tộc, công cộng hoặc dùng ảnh từ hoạt động công cộng mà không làm tổn hại "
        "danh dự, nhân phẩm, uy tín của người có ảnh được miễn yêu cầu đồng ý. | Tiêu chí là "
        "thông tin ảnh hưởng xấu đến danh dự, nhân phẩm, uy tín, kể cả khi thông tin đó không có hình ảnh. |\n"
        "| Bảo vệ | Khoản 3 Điều 32 BLDS 2015 cho phép yêu cầu Tòa án buộc thu hồi, tiêu hủy, chấm dứt "
        "việc sử dụng ảnh, bồi thường thiệt hại và áp dụng biện pháp khác theo luật. | "
        "Có thể yêu cầu Tòa án bác bỏ thông tin theo khoản 2 Điều 34 BLDS 2015. Khi đăng trên phương "
        "tiện thông tin đại chúng, phải gỡ bỏ và cải chính trên chính phương tiện đã đăng theo khoản 3 "
        "Điều 34 BLDS 2015. Nếu không rõ người đưa tin, có thể yêu cầu Tòa tuyên thông tin không đúng "
        "theo khoản 4 Điều 34 BLDS 2015. Theo khoản 5 Điều 34 BLDS 2015, người bị ảnh hưởng còn có quyền "
        "yêu cầu xin lỗi, cải chính công khai và bồi thường khi có đủ căn cứ. |\n\n"
        f"**Áp dụng với việc dùng ảnh.** {applied}\n\n"
        "**Áp dụng với thông tin bịa đặt.** Tin đã được đăng và làm giảm uy tín nên người bị ảnh hưởng "
        "có thể yêu cầu bác bỏ, xin lỗi và cải chính công khai. Tùy phương tiện đăng và thiệt hại được "
        "chứng minh, có thể yêu cầu biện pháp gỡ bỏ, cải chính và bồi thường phù hợp."
    )


_UNPAID = r"\b(?:chua (?:tra|thanh toan) (?:het|du|day du)|(?:tra|thanh toan) (?:mot phan|dot dau)|con (?:thieu|no) tien)\b"
_PAID = r"\b(?:da (?:tra|thanh toan) (?:het|du|day du)|da tat toan)\b"
_NOT_DELIVERED = r"\b(?:khong|chua) (?:he )?(?:giao|ban giao|nhan|duoc giao)\b"
_DELIVERED = r"\b(?:(?:ben mua|nguoi mua) (?:da )?nhan (?:ban giao |duoc )?\w+|(?:ben ban|nguoi ban) (?:da )?(?:giao|ban giao)\b|da duoc giao\b|(?:sau khi|da) nhan (?:may|tai san|hang)\b)"
_RETENTION = r"\bbao luu quyen so huu\b"
_MISSING_WRITING = r"\b(?:khong|chua) (?:he )?(?:ghi|ghi nhan|lap (?:thanh )?van ban)\b"
_WRITING = (
    r"\b(?:bao luu quyen so huu (?:hop le|bang van ban)|"
    r"(?:dieu khoan|thoa thuan) bao luu .{0,55} (?:hop le|ghi trong hop dong|bang van ban)|"
    r"(?:ghi|ghi nhan|co dieu khoan|lap van ban) .{0,33}\bbao luu quyen so huu|"
    r"(?:bao luu quyen so huu) (?:da )?(?:duoc )?(?:ghi|lap))"
)
_ORAL = r"\b(?:chi (?:thoa thuan|giao ket) mieng|khong lap (?:thanh )?van ban|khong ghi (?:trong|vao) hop dong)\b"
_NO_RISK_DEAL = r"\b(?:khong(?: co)?|chua co) thoa thuan (?:khac )?ve (?:viec )?(?:chiu )?rui ro\b"
_ASSUMED_RISK = re.compile(
    r"\b(?:thoa thuan|thong nhat|ghi ro)(?: rang)? (?:chinh )?(?:ben|nguoi) (?P<party>ban|mua)"
    r" (?:se |phai )?chiu (?:moi |toan bo )?rui ro\b"
)
_RISK_FRAGMENT = r"\b(?:thoa thuan|thong nhat) (?:khac )?(?:ve )?(?:viec )?.{0,35}\brui ro\b"
_THIRD_PARTY_DISPUTE = r"\b(?:doi khang|tranh chap) (?:voi |giua )?(?:nguoi|ben) thu ba\b"


def _retention(facts: tuple[str, ...]) -> str | None:
    text = " ".join(facts)
    if (
        not re.search(_DELIVERED, text) or re.search(_NOT_DELIVERED, text)
        or not re.search(_UNPAID, text) or re.search(_PAID, text)
    ):
        return None
    oral = bool(re.search(_ORAL, text))
    writing = any(
        re.search(_WRITING, s) and not re.search(_MISSING_WRITING, s) for s in facts
    )
    if oral and not writing:
        return (
            "**Điều kiện về hình thức.** Khoản 2 Điều 331 BLDS 2015 yêu cầu lập văn bản riêng hoặc ghi trong "
            "hợp đồng mua bán. Dữ kiện chỉ có thỏa thuận miệng nên điều khoản chưa đáp ứng hình thức luật định.\n\n"
            "**Hệ quả trong phạm vi câu hỏi.** Chưa đủ căn cứ xác định bên bán giữ quyền sở hữu theo cơ chế "
            "bảo lưu của khoản 1 Điều 331 BLDS 2015. Cũng chưa thể phân bổ quyền sử dụng và rủi ro theo "
            "Điều 333 BLDS 2015, vì những quy định này áp dụng trong thời hạn bảo lưu có hiệu lực. "
            "Cần xem quy tắc chung của hợp đồng và các tình tiết khác để xác định ai có quyền hoặc chịu rủi ro."
        )
    if not writing or oral:
        return None
    negated_risk = re.search(
        r"\b(?:khong(?: co)?|chua(?: co)?) (?:thoa thuan|thong nhat|ghi ro)"
        r"(?: rang)? (?:chinh )?(?:ben|nguoi) (?:ban|mua) (?:se |phai )?chiu",
        text,
    )
    if negated_risk:
        return None
    risk_deals = set(_ASSUMED_RISK.findall(text))
    default_risk = bool(re.search(_NO_RISK_DEAL, text))
    residual_risk = re.sub(_NO_RISK_DEAL, "", _ASSUMED_RISK.sub("", text))
    if (
        len(risk_deals) > 1 or (risk_deals and default_risk)
        or re.search(_RISK_FRAGMENT, residual_risk)
        or (not risk_deals and not default_risk)
    ):
        return None
    risk = (
        "Theo dữ kiện, **bên bán chịu rủi ro theo thỏa thuận**." if risk_deals == {"ban"}
        else "Theo dữ kiện, **bên mua chịu rủi ro theo thỏa thuận**." if risk_deals == {"mua"}
        else "Hai bên không có thỏa thuận khác, nên **bên mua chịu rủi ro** trong thời hạn bảo lưu."
    )
    return (
        "1. **Quyền sở hữu.** Bảo lưu được lập thành văn bản riêng hoặc ghi trong hợp đồng mua bán "
        "theo khoản 2 Điều 331 BLDS 2015. Với bảo lưu đã được ghi nhận và tiền mua chưa được thanh toán đủ, "
        "**bên bán còn giữ quyền sở hữu** theo khoản 1 Điều 331 BLDS 2015. "
        "Đăng ký là mốc phát sinh hiệu lực đối kháng với người thứ ba theo khoản 3 Điều 331 BLDS 2015.\n"
        "2. **Quyền sử dụng.** Bên mua đã nhận tài sản và có quyền sử dụng, hưởng hoa lợi, lợi tức "
        "trong thời hạn bảo lưu có hiệu lực theo khoản 1 Điều 333 BLDS 2015. Giao tài sản cho bên mua "
        "chỉ thay đổi người trực tiếp nắm giữ và sử dụng, còn mốc kết thúc bảo lưu theo điều khoản đang xét "
        "là thanh toán đầy đủ.\n"
        "3. **Rủi ro.** Khoản 2 Điều 333 BLDS 2015 quy định bên mua chịu rủi ro trong thời hạn bảo lưu, "
        f"trừ trường hợp có thỏa thuận khác. {risk}"
    )


def _abuse(facts: tuple[str, ...]) -> str:
    handover = any(re.search(r"\bquyen yeu cau .{0,36}\b(?:giao|ban giao)\b", s) for s in facts)
    application = (
        "Yêu cầu giao tài sản vào ngày hợp đồng quy định là cách thực hiện quyền thông thường. "
        "Chỉ từ việc bên có quyền yêu cầu giao đúng ngày, chưa có căn cứ kết luận họ lạm dụng quyền."
        if handover else
        "Việc một người có quyền theo luật hoặc hợp đồng chỉ xác định họ được làm gì. Khi xem xét cách "
        "thực hiện quyền, cần đối chiếu với giới hạn ở khoản 1 và các dữ kiện về hành vi cụ thể."
    )
    example = (
        "Giả sử hợp đồng cho bên nhận hàng quyền chọn và thay đổi điểm giao trong cùng một khu vực. "
        "Bên nhận liên tục đổi qua lại giữa các điểm dù hàng đã tới từng nơi, chỉ để bên giao tốn thêm "
        "tiền vận chuyển. Những chuyến đi phát sinh do việc đổi điểm làm bên giao thiệt hại. "
        "Tình tiết đó có thể cho thấy lạm dụng quyền lựa chọn điểm giao để gây thiệt hại."
        if handover else
        "Giả sử chủ nhà có quyền kiểm tra tài sản thuê theo điều khoản hợp đồng. Người này yêu cầu "
        "kiểm tra liên tiếp giữa giờ kinh doanh dù đã xác nhận tài sản bình thường, chỉ để quấy rầy "
        "và làm khách bỏ về. Nếu chính những lần kiểm tra đó làm phát sinh tổn thất, có thể xem xét việc "
        "lạm dụng quyền kiểm tra để gây thiệt hại."
    )
    return (
        "**Giới hạn.** Khoản 1 Điều 10 BLDS 2015 cấm cá nhân, pháp nhân lạm dụng quyền dân sự để "
        "gây thiệt hại cho người khác, để vi phạm nghĩa vụ của mình hoặc nhằm mục đích khác trái pháp luật. "
        "Chỉ cần xem xét giới hạn tương ứng với hành vi, không phải chứng minh cả ba trường hợp.\n\n"
        f"**Áp dụng.** {application}\n\n"
        f"**Ví dụ giả định.** {example}\n\n"
        "**Hậu quả.** Theo khoản 2 Điều 10 BLDS 2015, căn cứ vào tính chất, hậu quả của hành vi, Tòa án "
        "hoặc cơ quan có thẩm quyền khác có thể không bảo vệ một phần hoặc toàn bộ quyền, buộc bồi thường "
        "nếu gây thiệt hại, và có thể áp dụng chế tài khác do luật quy định."
    )


_AGREEMENT_WORD = r"thoa thuan(?: truoc)?"
_NO_AGREEMENT = r"\b(?:khong(?: he| co| da)?|chua(?: tung| co)?) (?:hinh thanh |dat duoc )?" + _AGREEMENT_WORD + r"\b"
_POS_AGREEMENT = (
    r"\b(?:da |co |tung |hai ben |cac ben )+" + _AGREEMENT_WORD
    + r"(?: tu truoc)? (?:rang |quy dinh |coi |xem )?(?:viec |su )?im lang"
    r" (?:duoc )?(?:coi la |xem la |la |duoc tinh la )?(?:chap nhan|dong y)\b"
)
_NO_CUSTOM = (
    r"\b(?:khong(?: he| co| da)?|chua(?: tung| co)?) (?:hinh thanh |xac lap |tao lap )?"
    r"(?:mot )?thoi quen\b"
)
_POS_CUSTOM = (
    r"\b(?:giua hai ben |giua cac ben |hai ben |cac ben |ca hai ben )(?:da |co |tung )*"
    r"(?:luon |thuong |hinh thanh |xac lap )?"
    r"thoi quen (?:giao dich )?(?:coi |xem )?(?:viec |su )?im lang (?:duoc )?(?:coi la |xem la |la |duoc tinh la )?(?:chap nhan|dong y)\b"
)
_FOREIGN_CUSTOM = r"\b(?:voi|cua|giua) (?:nhung )?(?:khach hang|doi tac|nguoi|ben) khac\b"
_EXPLANATORY_ACCEPTANCE = r"\b(?:im lang|khong tra loi|khong phan hoi)\b"


def _silence(facts: tuple[str, ...]) -> str | None:
    if not any(re.search(_EXPLANATORY_ACCEPTANCE, s) for s in facts):
        return None
    agreement_denied = any(re.search(_NO_AGREEMENT, s) for s in facts)
    agreement_made = any(re.search(_POS_AGREEMENT, re.sub(_NO_AGREEMENT, "", s)) for s in facts)
    custom_denied = any(re.search(_NO_CUSTOM, s) for s in facts)
    outside_custom = any(re.search(r"\bthoi quen\b", s) and re.search(_FOREIGN_CUSTOM, s) for s in facts)
    custom_exists = any(re.search(_POS_CUSTOM, re.sub(_NO_CUSTOM, "", s)) and not re.search(_FOREIGN_CUSTOM, s) for s in facts)
    if (agreement_denied and agreement_made) or (custom_denied and custom_exists):
        return None
    if agreement_made or custom_exists:
        reason = (
            "Hai bên đã thỏa thuận về ý nghĩa của im lặng." if agreement_made
            else "Hai bên đã hình thành thói quen giao dịch về ý nghĩa của im lặng."
        )
        applied = (
            f"{reason} Nếu đề nghị và sự im lặng đang xét thuộc phạm vi thỏa thuận hoặc thói quen đó, "
            "sự im lặng **có thể được coi là chấp nhận**. Cần áp dụng đúng loại giao dịch và thời hạn "
            "mà hai bên đã ấn định hoặc thực hiện ổn định trước đây."
        )
    elif agreement_denied and (custom_denied or outside_custom):
        applied = (
            "Hai bên chưa thỏa thuận về hiệu lực của sự im lặng và chưa có thói quen phù hợp đã xác "
            "lập giữa chính họ. Vì vậy im lặng **không phải là chấp nhận**. Việc bên nhận đã đọc tin "
            "chỉ cho thấy họ đã xem đề nghị. Việc hết hạn trả lời không làm im lặng trở thành sự đồng ý."
        )
        if outside_custom:
            applied += " Thói quen với khách hàng khác không thay thế thói quen đã xác lập giữa chính hai bên."
    else:
        return None
    return (
        "**Quy tắc.** Khoản 1 Điều 393 BLDS 2015 quy định chấp nhận là việc bên được đề nghị trả lời "
        "đồng ý với toàn bộ nội dung đề nghị. Khoản 2 Điều 393 BLDS 2015 quy định im lặng không được coi "
        "là chấp nhận, trừ trường hợp có thỏa thuận **hoặc** có thói quen đã được xác lập giữa các bên.\n\n"
        f"**Áp dụng.** {applied}\n\n"
        "**Dữ kiện có thể làm đổi kết luận.** Chỉ cần có một trong hai căn cứ tương ứng nói trên "
        "bao trùm tình huống đang xét. Ví dụ, hai bên đã thỏa thuận trước rằng đối với các đơn đặt "
        "hàng định kỳ cùng loại, nếu người được đề nghị không phản hồi trước hạn thì coi là chấp nhận. "
        "Nếu đơn hàng và thời hạn thuộc đúng thỏa thuận đó, sự im lặng có thể được hiểu theo thỏa thuận."
    )


_CAPACITY = r"\b(?:co (?:day du )?nang luc hanh vi dan su|co nang luc hanh vi dan su day du)\b"
_INCAPABLE = r"\b(?:khong (?:the )?nhan thuc (?:duoc )?(?:va|cung nhu|khong ) (?:khong )?lam chu|mat kha nang nhan thuc)\b"
_DENIES_LOSS = r"\b(?:khong|chua) (?:he )?mat kha nang (?:nhan thuc|lam chu)\b"
_AT_TRANSACTION = r"\b(?:dung luc ky|khi ky|luc ky|thoi diem ky|thoi diem xac lap|luc xac lap|khi xac lap)\b"
_AFTER = r"\b(?:sau khi ky|sau (?:thoi diem )?xac lap|sau giao dich)\b"
_CAPABLE_THEN = r"\b(?:van|hoan toan|du kha nang|co the) (?:tinh tao|nhan thuc|lam chu)\b"
_ESTABLISHED = r"\b(?:du kien (?:cho|xac dinh)|giam dinh|ket luan chuyen mon|ho so y te xac nhan)\b"
_DISPUTED = r"\b(?:cho rang|khai rang|ke rang|noi rang|nghi rang|tranh cai|chua duoc chung minh)\b"


def _execution_capacity(facts: tuple[str, ...]) -> str | None:
    if not any(re.search(_CAPACITY, s) for s in facts):
        return None
    capacity_at_signing = any(
        re.search(_AT_TRANSACTION, s) and (re.search(_CAPABLE_THEN, s) or re.search(_DENIES_LOSS, s))
        for s in facts
    )
    lost_only_later = any(
        re.search(_AFTER, s) and re.search(_INCAPABLE, s) and not re.search(_DENIES_LOSS, s)
        for s in facts
    )
    proven_while_signing = any(
        re.search(_ESTABLISHED, s) and re.search(_AT_TRANSACTION, s) and re.search(_INCAPABLE, s)
        and not re.search(_AFTER, s) and not re.search(_DENIES_LOSS, s) for s in facts
    )
    disputed = any(re.search(_DISPUTED, s) and re.search(_AT_TRANSACTION, s) for s in facts)
    if disputed or (proven_while_signing and capacity_at_signing):
        return None
    general = (
        "**Mốc cần xem xét.** Có năng lực hành vi dân sự là địa vị pháp lý của người xác lập. "
        "Điều 128 BLDS 2015 xét khả năng thực tế nhận thức và làm chủ hành vi **đúng lúc xác lập** "
        "giao dịch. Cơ chế này áp dụng cho người có năng lực hành vi dân sự nên không đòi hỏi phải có "
        "quyết định tuyên mất năng lực hành vi dân sự.\n\n"
    )
    if proven_while_signing:
        return general + (
            "**Áp dụng.** Dữ kiện chuyên môn xác định người ký không nhận thức và làm chủ được hành "
            "vi ngay lúc ký. Người đó **có quyền yêu cầu Tòa án** tuyên giao dịch vô hiệu. Việc hồi phục "
            "sau đó không thay đổi tình trạng lúc giao dịch được xác lập. Người ký tự phản đối hoặc đã "
            "hồi phục không làm giao dịch tự động vô hiệu.\n\n"
            "**Thời hiệu.** Theo điểm d khoản 1 Điều 132 BLDS 2015, thời hiệu yêu cầu là **02 năm kể "
            "từ ngày xác lập giao dịch**, tức ngày ký trong tình huống này. Mốc đó không chạy từ ngày "
            "hồi phục hoặc ngày có kết luận chuyên môn. Theo khoản 2 Điều 132 BLDS 2015, nếu hết thời "
            "hiệu mà không có yêu cầu tuyên vô hiệu thì giao dịch có hiệu lực."
        )
    if capacity_at_signing and lost_only_later:
        return general + (
            "**Áp dụng.** Người đó vẫn nhận thức và làm chủ được hành vi lúc xác lập giao dịch. Việc "
            "mất khả năng nhận thức chỉ xảy ra sau khi ký, nên tình tiết này **không đủ để yêu cầu** "
            "Tòa án tuyên vô hiệu theo Điều 128 BLDS 2015. Thời hiệu tại điểm d khoản 1 Điều 132 BLDS "
            "2015 chỉ được đặt ra đối với yêu cầu có căn cứ về tình trạng ngay lúc xác lập."
        )
    return None


@dataclass(frozen=True)
class _Rule:
    reason: str
    articles: tuple[int, ...]
    guidance: str
    apply: Callable[[tuple[str, ...]], str | None]


_PHOTO_RULE = _Rule(
    "civil_image_and_reputation",
    (32, 34),
    "Tách hai quyền nhân thân. Kiểm sự đồng ý, mục đích thương mại và điều kiện cụ thể của khoản 2 "
    "Điều 32. Ảnh công khai tự nó chưa tạo ngoại lệ. Với thông tin ảnh hưởng xấu, xét phương tiện "
    "đăng, người đưa tin và thiệt hại để chọn biện pháp bảo vệ theo Điều 34.",
    _photo_comparison,
)
_RETENTION_RULE = _Rule(
    "civil_retention_of_title",
    (331, 333),
    "Tách quyền sở hữu, sử dụng và rủi ro. Kiểm văn bản bảo lưu, thời điểm thanh toán đủ, việc giao "
    "tài sản và thỏa thuận về rủi ro. Đăng ký liên quan đến hiệu lực đối kháng với người thứ ba.",
    _retention,
)
_ABUSE_RULE = _Rule(
    "civil_abuse_of_right",
    (10,),
    "Tách việc có quyền và cách thực hiện quyền. Ví dụ giả định cần chỉ ra hành vi cụ thể và "
    "quan hệ nhân quả với thiệt hại. Dựa tính chất, hậu quả để nêu các biện pháp có thể áp dụng.",
    _abuse,
)
_SILENCE_RULE = _Rule(
    "civil_silence_on_offer",
    (393,),
    "Phân biệt đã đọc, hết hạn và trả lời chấp nhận toàn bộ. Xét độc lập hai ngoại lệ là thỏa thuận "
    "hoặc thói quen đã xác lập giữa chính hai bên. Trình bày có điều kiện nếu dữ kiện còn thiếu.",
    _silence,
)
_CAPACITY_RULE = _Rule(
    "civil_capacity_at_execution",
    (128, 132),
    "Giữ riêng năng lực hành vi và tình trạng thực tế lúc xác lập giao dịch. Không suy từ việc bị "
    "bệnh, hồi phục hoặc kết luận chuyên môn lập sau sang tình trạng lúc ký. Theo Điều 128, người "
    "đủ điều kiện có quyền yêu cầu Tòa án tuyên vô hiệu.",
    _execution_capacity,
)


def _explain_possession(_: tuple[str, ...]) -> str:
    return (
        "**Nắm giữ tài sản chưa đủ để kết luận một người là chủ sở hữu.** "
        "Theo Điều 158 BLDS 2015, quyền sở hữu gồm quyền chiếm hữu, quyền sử dụng và quyền định đoạt. "
        "Nhìn thấy ai đang giữ một vật chưa cho biết họ có được quyết định bán hoặc tặng vật đó hay không.\n\n"
        "**Căn cứ chiếm hữu.** Khoản 1 và khoản 2 Điều 179 BLDS 2015 xác định chiếm hữu là việc "
        "nắm giữ, chi phối tài sản một cách trực tiếp hoặc gián tiếp như chủ thể có quyền đối với tài sản. "
        "Cả chủ sở hữu lẫn người không phải chủ sở hữu đều có thể chiếm hữu.\n\n"
        "**Ví dụ.** Linh cho An mượn máy ảnh một tuần theo hợp đồng hợp pháp và đã giao máy. "
        "An trực tiếp giữ máy. Việc Linh chuyển giao quyền chiếm hữu thông qua giao dịch dân sự phù hợp "
        "pháp luật là căn cứ theo điểm c khoản 1 Điều 165 BLDS 2015. Hợp đồng mượn không chuyển quyền "
        "sở hữu nên Linh vẫn là chủ sở hữu, An phải trả máy khi hết hạn như đã thỏa thuận.\n\n"
        "**Khi có tranh chấp**, khoản 2 Điều 184 BLDS 2015 cho phép suy đoán người chiếm hữu có quyền "
        "đang tranh chấp. Người tranh chấp với họ phải chứng minh họ không có quyền đó. "
        "Đây là suy đoán có thể bị bác bỏ, chẳng hạn bằng chứng từ mua máy và hợp đồng cho mượn."
    )


def _explain_noncontractual_loss(_: tuple[str, ...]) -> str:
    return (
        "**Nghĩa vụ bồi thường có thể phát sinh ngoài hợp đồng.** Việc chưa ký văn bản tự nó chưa loại trừ "
        "hợp đồng vì việc giao kết có thể theo hình thức khác. Ngay cả khi giữa hai người hoàn toàn không "
        "có hợp đồng, khoản 1 và khoản 5 Điều 275 BLDS 2015 vẫn phân biệt hai căn cứ phát sinh nghĩa vụ "
        "là hợp đồng và việc gây thiệt hại do hành vi trái pháp luật.\n\n"
        "**Điều kiện.** Theo khoản 1 Điều 584 BLDS 2015, người xâm phạm quyền hoặc lợi ích hợp pháp "
        "của người khác mà gây thiệt hại phải bồi thường, trừ trường hợp Bộ luật hoặc luật liên quan "
        "quy định khác. Cần chỉ ra hành vi xâm phạm, thiệt hại thực tế và quan hệ nhân quả giữa hai yếu tố đó.\n\n"
        "**Ví dụ.** Khi chuyển đồ, một người trưởng thành đủ năng lực bất cẩn làm vỡ cửa kính của nhà bên. "
        "Việc va vào cửa trực tiếp làm hỏng tài sản, khiến chủ nhà phải thay kính. Nếu không có căn cứ miễn, "
        "người gây thiệt hại phải bồi thường dù hai bên chưa từng giao kết hợp đồng.\n\n"
        "**Loại trừ.** Theo khoản 2 Điều 584 BLDS 2015, nếu thiệt hại do sự kiện bất khả kháng hoặc "
        "hoàn toàn do lỗi của bên bị thiệt hại thì người gây thiệt hại không phải bồi thường, trừ khi "
        "có thỏa thuận khác hoặc luật có quy định khác. Lỗi một phần của người bị thiệt hại chưa đủ để "
        "miễn toàn bộ theo căn cứ này."
    )


# The two explanations below cannot resolve individual disputes. Account for
# the entire request, including everything after a coordinating conjunction.
_CODE = r"(?:blds|bo luat dan su)(?: nam)? 2015"
_WHY = rf"(?:(?:theo )?{_CODE} )?(?:hay )?(?:(?:giai thich|phan tich) )?(?:tai sao|vi sao) "
_EXAMPLE = r"(?:(?:cho|neu|lay|dua ra|minh hoa bang) (?:mot )?vi du(?: minh hoa)?|minh hoa)"
_FOLLOW_UP = rf"(?: (?:hay )?giai thich)?(?: theo {_CODE})?"
_NO_CONTRACT = r"(?:(?:hai ben|hai nguoi|cac ben|giua hai ben) )?(?:khong|chua(?: tung)?) (?:ky |giao ket |co )?hop dong"
_LOSS = (
    r"(?:(?:van )?(?:co the )?(?:phai |phat sinh (?:nghia vu|trach nhiem) )?)"
    r"boi thuong thiet hai(?: ngoai hop dong| cho nhau)?"
)
_EXCEPTION = r"(?:mot )?(?:ngoai le|truong hop (?:loai tru|mien(?: trach nhiem)?))"
_TORT_QUESTION = re.compile(
    _WHY
    + rf"(?:{_NO_CONTRACT} (?:ma )?{_LOSS}|{_LOSS} (?:trong khi|khi|du|mac du) {_NO_CONTRACT})"
    + _FOLLOW_UP
    + rf"(?: (?:va )?(?:hay )?{_EXAMPLE})?(?: (?:va )?(?:neu )?{_EXCEPTION})?(?: theo {_CODE})?"
)
_TITLE_QUESTION = re.compile(
    _WHY
    + r"(?:(?:chi )?(?:thay )?(?:viec )?(?:(?:mot )?nguoi (?:dang )?)?"
    r"(?:nam giu|giu|chiem huu)(?: (?:mot )?(?:tai san|do vat|vat))?) "
    r"(?:(?:chua du|khong du)(?: de)?(?: chung minh| ket luan| khang dinh| xac dinh)?|"
    r"chua chac|khong dong nghia(?: voi)?|khong nhat thiet) "
    r"(?:(?:ho|nguoi do|nguoi nay|nguoi giu|nguoi chiem huu) )?(?:la |co )?(?:chu so huu|quyen so huu)"
    + _FOLLOW_UP
    + rf"(?: (?:va )?(?:hay )?{_EXAMPLE}(?: (?:ve )?(?:quyen )?chiem huu)?"
    r"(?: va neu cach (?:nguoi nay|nguoi do) co duoc (?:viec )?(?:nam giu|chiem huu))?)?"
    + rf"(?: theo {_CODE})?"
)


def _abstract_issue(norm: str) -> _Rule | None:
    if _TORT_QUESTION.fullmatch(norm):
        return _Rule("tort_basis", (275, 584), "Tách căn cứ phát sinh nghĩa vụ, quan hệ nhân quả và ngoại lệ.",
                     _explain_noncontractual_loss)
    if _TITLE_QUESTION.fullmatch(norm):
        return _Rule("possession_and_title", (158, 165, 179, 184),
                     "Phân biệt nắm giữ thực tế, căn cứ chiếm hữu, quyền sở hữu và suy đoán quyền.",
                     _explain_possession)
    return None


def _route(norm: str) -> _Rule | None:
    if abstract := _abstract_issue(norm):
        return abstract
    if re.search(_COMPARE, norm) and re.search(_PHOTO, norm) and re.search(_HONOR, norm) and (
        re.search(_PUBLISH, norm) and re.search(_BAD_INFO, norm)
    ):
        return _PHOTO_RULE
    if not re.search(_EXPLAIN, norm):
        return None
    if re.search(_RETENTION, norm) and re.search(r"\b(?:rui ro|chiu rui ro)\b", norm) and (
        re.search(r"\b(?:su dung|huong hoa loi|da nhan|tai san giao)\b", norm)
    ) and not re.search(r"\b(?:yeu cau|phan tich|xac dinh) .{0,32}\b" + _THIRD_PARTY_DISPUTE, norm):
        return _RETENTION_RULE
    if re.search(r"\b(?:gioi han (?:viec )?thuc hien quyen dan su|lam dung quyen dan su|dieu 10)\b", norm) and (
        re.search(r"\b(?:vi du|minh hoa|phan chung)\b", norm)
        and re.search(r"\b(?:quyen dan su|lam dung quyen)\b", norm)
    ):
        return _ABUSE_RULE
    if re.search(_EXPLANATORY_ACCEPTANCE, norm) and re.search(
        r"\b(?:de nghi giao ket|chap nhan giao ket|(?:duoc|nhan) de nghi|chap nhan hop dong)\b", norm
    ):
        return _SILENCE_RULE
    if re.search(r"\b(?:nang luc hanh vi dan su|nhan thuc va lam chu|dieu 128)\b", norm) and re.search(
        r"\b(?:ky (?:hop dong|van ban)|xac lap giao dich|tuyen (?:bo )?vo hieu)\b", norm
    ):
        return _CAPACITY_RULE
    return None


def _review(query: str, mode: str | ArchetypeMode | None) -> _Rule | None:
    if not query or len(query) > 2500:
        return None
    norm = normalize_for_search(query)
    if _OTHER_EXERCISE.search(norm) or _OTHER_ISSUE.search(norm) or _OLD_VERSION.search(norm) or _OLD_YEAR.search(norm):
        return None
    if (mode if mode is not None else detect_archetype_mode(query)) not in _MODE_VALUES:
        return None
    rule = _route(norm)
    if rule is None:
        return None
    parsed = parse_legal_query(query)
    if (
        parsed.has_quoted_provision or parsed.historical_laws or parsed.out_of_corpus_law_mentioned
        or set(parsed.mentioned_laws) - {"BLDS2015"}
        or any(
            ref.article_number not in rule.articles
            or (
                ref.clause_number is not None and ref.clause_number not in _BASIS[ref.article_number]
            )
            for ref in parsed.citations
        )
    ):
        return None
    return rule


def _facts(query: str) -> tuple[str, ...]:
    facts = []
    for segment in _STATEMENT_BOUNDARY.split(query):
        sentence = normalize_for_search(segment)
        # In a fact pattern, stop at the first task request. A counterfactual
        # in the question must never fill or negate a fact given before it.
        request = re.search(r"\b(?:hay )?(?:giai thich|so sanh|phan biet|phan tich|vi sao|xac dinh xem)\b", sentence)
        if request:
            sentence = sentence[:request.start()].strip()
        if sentence and not _CONDITIONAL.search(sentence) and not _UNCERTAIN.search(sentence):
            facts.append(sentence)
        if request:
            break
    return tuple(facts)


def civil_application_articles(
    query: str, mode: str | ArchetypeMode | None = None
) -> tuple[tuple[str, int], ...]:
    """Identify governing articles to retrieve before applying a recognized issue."""
    rule = _review(query, mode)
    return tuple(("BLDS2015", number) for number in rule.articles) if rule else ()


def inspect_civil_application(
    query: str, evidence: Sequence[RetrievedDoc], mode: str | ArchetypeMode | None = None
) -> CivilApplication | None:
    """Return a legal application only when the case and governing clauses support it."""
    rule = _review(query, mode)
    if rule is None:
        return None
    if not all(any(_supports(doc, number) for doc in evidence) for number in rule.articles):
        return CivilApplication(None, (), rule.reason, rule.guidance)
    return CivilApplication(
        rule.apply(_facts(query)),
        tuple(f"BLDS2015_D{number}" for number in rule.articles),
        rule.reason,
        rule.guidance,
    )
