"""Single BLDS 2015 propositions about transactions, property and delivery of collateral."""

import re

from VietLawAssist_Cloud_V2.backend.tf_obligations import CivilTest
from VietLawAssist_Cloud_V2.data.text_norm import CLAUSE_LINE_RE
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore, RetrievedDoc


# Reviewed passages of 91/2015/QH13. Compare whole clauses, including negations.
_SOURCE = "https://vbpl.vn/van-ban/chi-tiet/bo-luat-dan-su-so-91-2015-qh13--95942"
_TEXT = {
    (475, None): "Bên thuê có quyền cho thuê lại tài sản mà mình đã thuê, nếu được bên cho thuê đồng ý.",
    (21, 2): (
        "Giao dịch dân sự của người chưa đủ sáu tuổi do người đại diện theo pháp luật "
        "của người đó xác lập, thực hiện."
    ),
    (21, 3): (
        "Người từ đủ sáu tuổi đến chưa đủ mười lăm tuổi khi xác lập, thực hiện giao dịch dân sự phải "
        "được người đại diện theo pháp luật đồng ý, trừ giao dịch dân sự phục vụ nhu cầu sinh hoạt "
        "hàng ngày phù hợp với lứa tuổi."
    ),
    (21, 4): (
        "Người từ đủ mười lăm tuổi đến chưa đủ mười tám tuổi tự mình xác lập, thực hiện giao dịch dân sự, "
        "trừ giao dịch dân sự liên quan đến bất động sản, động sản phải đăng ký và giao dịch dân sự "
        "khác theo quy định của luật phải được người đại diện theo pháp luật đồng ý."
    ),
    (125, 1): (
        "Khi giao dịch dân sự do người chưa thành niên, người mất năng lực hành vi dân sự, người có "
        "khó khăn trong nhận thức, làm chủ hành vi hoặc người bị hạn chế năng lực hành vi dân sự xác lập, "
        "thực hiện thì theo yêu cầu của người đại diện của người đó, Tòa án tuyên bố giao dịch đó vô hiệu "
        "nếu theo quy định của pháp luật giao dịch này phải do người đại diện của họ xác lập, thực hiện "
        "hoặc đồng ý, trừ trường hợp quy định tại khoản 2 Điều này."
    ),
    (125, 2): (
        "Giao dịch dân sự của người quy định tại khoản 1 Điều này không bị vô hiệu trong trường hợp sau đây: "
        "a) Giao dịch dân sự của người chưa đủ sáu tuổi, người mất năng lực hành vi dân sự nhằm đáp ứng nhu cầu thiết yếu hàng ngày của người đó; "
        "b) Giao dịch dân sự chỉ làm phát sinh quyền hoặc chỉ miễn trừ nghĩa vụ cho người chưa thành niên, "
        "người mất năng lực hành vi dân sự, người có khó khăn trong nhận thức, làm chủ hành vi, người bị hạn chế "
        "năng lực hành vi dân sự với người đã xác lập, thực hiện giao dịch với họ; "
        "c) Giao dịch dân sự được người xác lập giao dịch thừa nhận hiệu lực sau khi đã thành niên hoặc sau khi "
        "khôi phục năng lực hành vi dân sự."
    ),
    (40, 1): "Nơi cư trú của cá nhân là nơi người đó thường xuyên sinh sống.",
    (40, 2): (
        "Trường hợp không xác định được nơi cư trú của cá nhân theo quy định tại khoản 1 Điều này "
        "thì nơi cư trú của cá nhân là nơi người đó đang sinh sống."
    ),
    (141, 3): (
        "Một cá nhân, pháp nhân có thể đại diện cho nhiều cá nhân hoặc pháp nhân khác nhau nhưng "
        "không được nhân danh người được đại diện để xác lập, thực hiện giao dịch dân sự với chính mình "
        "hoặc với bên thứ ba mà mình cũng là người đại diện của người đó, trừ trường hợp pháp luật có quy định khác."
    ),
    (428, 1): (
        "Một bên có quyền đơn phương chấm dứt thực hiện hợp đồng và không phải bồi thường thiệt hại "
        "khi bên kia vi phạm nghiêm trọng nghĩa vụ trong hợp đồng hoặc các bên có thỏa thuận hoặc pháp luật có quy định."
    ),
    (428, 2): (
        "Bên đơn phương chấm dứt thực hiện hợp đồng phải thông báo ngay cho bên kia biết về việc chấm dứt "
        "hợp đồng, nếu không thông báo mà gây thiệt hại thì phải bồi thường."
    ),
    (105, 1): "Tài sản là vật, tiền, giấy tờ có giá và quyền tài sản.",
    (116, None): (
        "Giao dịch dân sự là hợp đồng hoặc hành vi pháp lý đơn phương làm phát sinh, "
        "thay đổi hoặc chấm dứt quyền, nghĩa vụ dân sự."
    ),
    (117, 2): (
        "Hình thức của giao dịch dân sự là điều kiện có hiệu lực của giao dịch dân sự "
        "trong trường hợp luật có quy định."
    ),
    (119, 1): (
        "Giao dịch dân sự được thể hiện bằng lời nói, bằng văn bản hoặc bằng hành vi cụ thể. "
        "Giao dịch dân sự thông qua phương tiện điện tử dưới hình thức thông điệp dữ liệu "
        "theo quy định của pháp luật về giao dịch điện tử được coi là giao dịch bằng văn bản."
    ),
    (119, 2): (
        "Trường hợp luật quy định giao dịch dân sự phải được thể hiện bằng văn bản có công chứng, "
        "chứng thực, đăng ký thì phải tuân theo quy định đó."
    ),
    (158, None): (
        "Quyền sở hữu bao gồm quyền chiếm hữu, quyền sử dụng và quyền định đoạt tài sản "
        "của chủ sở hữu theo quy định của luật."
    ),
    (309, None): (
        "Cầm cố tài sản là việc một bên (sau đây gọi là bên cầm cố) giao tài sản thuộc quyền sở hữu "
        "của mình cho bên kia (sau đây gọi là bên nhận cầm cố) để bảo đảm thực hiện nghĩa vụ."
    ),
    (317, 2): (
        "Tài sản thế chấp do bên thế chấp giữ. Các bên có thể thỏa thuận giao cho người thứ ba "
        "giữ tài sản thế chấp."
    ),
    (317, 1): (
        "Thế chấp tài sản là việc một bên (sau đây gọi là bên thế chấp) dùng tài sản thuộc sở hữu "
        "của mình để bảo đảm thực hiện nghĩa vụ và không giao tài sản cho bên kia "
        "(sau đây gọi là bên nhận thế chấp)."
    ),
}


_ARTICLE_125_2 = _TEXT[125, 2]
_ARTICLE_125_2_LEAD, _ARTICLE_125_2_A, _ARTICLE_125_2_B, _ARTICLE_125_2_C = re.split(
    r" [abc]\) ", _ARTICLE_125_2, maxsplit=3,
)
_ARTICLE_125_2_POINTS = dict(zip("abc", (_ARTICLE_125_2_A, _ARTICLE_125_2_B, _ARTICLE_125_2_C), strict=True))


def basic_source(article: int, clause: int | None) -> bool:
    return (article, clause) in _TEXT


def passage_matches(doc: RetrievedDoc, article: int, clause: int | None) -> bool:
    """The caller checks document identity, active status, version and official verification."""
    if doc.source_doc != "91/2015/QH13" or doc.verification_source != _SOURCE or doc.deprecation_warning:
        return False
    text = doc.content
    if clause is not None:
        marks = list(CLAUSE_LINE_RE.finditer(text))
        if len(marks) < clause or [int(m[1]) for m in marks] != list(range(1, len(marks) + 1)):
            return False
        text = text[marks[clause - 1].end():marks[clause].start() if clause < len(marks) else None]
    return " ".join(text.split()) == _TEXT[article, clause]


def indexed_passages_match(store: CorpusStore, decision: CivilTest) -> bool:
    return indexed_sources_match(store, decision.required_sources)


def indexed_sources_match(store: CorpusStore, sources: tuple[tuple[int, int | None], ...]) -> bool:
    """Check the independent clause index used by students opening a source."""
    for article, clause in sources:
        parent = f"BLDS2015_D{article}"
        row = store.get_clause_by_id(f"{parent}_K{clause or 0}")
        if (not row or row.article_id != parent or row.article_number != article
                or row.law_code != "BLDS2015" or row.clause_number != (clause or 0)):
            return False
        label, separator, body = row.content.partition("] ")
        prefix = f"[BLDS2015 - Điều {article}"
        if clause is None:
            if not label.startswith(prefix + ". "):
                return False
        elif label != f"{prefix} - Khoản {clause}":
            return False
        expected = _TEXT[article, clause]
        if (article, clause) == (125, 2):
            expected = _ARTICLE_125_2_LEAD
            for point, point_body in _ARTICLE_125_2_POINTS.items():
                point_row = store.get_clause_by_id(f"{parent}_K2_P{point}")
                if (not point_row or point_row.article_id != parent or point_row.article_number != article
                        or point_row.law_code != "BLDS2015" or point_row.clause_number != clause
                        or " ".join(point_row.content.split())
                        != f"{prefix} - Khoản 2 - Điểm {point}] {expected} {point_body}"):
                    return False
        if not separator or " ".join(body.split()) != expected:
            return False
    return True


# Only a single complete assertion is eligible. Keep the quantifier and its scope.
_BASIS = re.compile(
    r"^theo (?:(?:khoan (?P<clause>[1-9]\d?) )?dieu (?P<article>[1-9]\d{0,2}) )?"
    r"(?:blds|bo luat dan su)(?: nam)? 2015 "
)
_ALL = r"(?P<neg>khong phai )?(?:moi|tat ca(?: cac)?) giao dich dan su (?:deu )?"
_MANDATORY = re.compile(
    r"(?:(?P<neg>khong phai )?(?P<all>moi|tat ca(?: cac)?) )?"
    r"(?P<subject>giao dich dan su|hop dong(?: dan su)?) (?(all)(?:deu )?(?:luon )?|luon )"
    r"(?:bat buoc )?phai (?:duoc )?"
    r"(?:(?:lap thanh|(?:lap|the hien|xac lap|giao ket) bang) van ban|cong chung|chung thuc|dang ky)"
)
_POSSIBLE = re.compile(
    r"giao dich dan su (?P<modal>co the|khong the) (?:duoc )?(?:xac lap|the hien|giao ket) "
    r"bang (?P<form>loi noi|hanh vi cu the|van ban)"
)
_OPTIONAL_FORM = (
    r"(?:phap )?luat khong "
    r"(?:quy dinh(?: ve)?|bat buoc|yeu cau(?: ve)?|dat ra yeu cau ve) "
    r"(?:mot )?hinh thuc(?: cu the| nhat dinh| bat buoc)?"
)
_FORM_IF = r"(?:neu|khi|trong truong hop)"
_FORM_PREFIX = re.compile(rf"{_FORM_IF} {_OPTIONAL_FORM}(?: thi)? (?P<claim>giao dich dan su .+)")
_FORM_SUFFIX = re.compile(rf"(?P<claim>giao dich dan su .+) {_FORM_IF} {_OPTIONAL_FORM}")
_ONLY_WRITING = re.compile(
    r"giao dich dan su chi (?:co the )?(?:duoc )?(?:the hien|xac lap|giao ket) bang van ban"
)
_TRANSFER = re.compile(
    r"ben (?P<kind>cam co|the chap) (?P<neg>khong )?(?:(?:bat buoc )?phai )?(?:ban )?giao "
    r"tai san(?: (?P=kind))? cho ben nhan (?P=kind)"
)
_COLLATERAL_BASIS = re.compile(
    r"^theo (?:(?:dinh nghia|quy dinh) (?:tai )?)?"
    r"(?:khoan (?P<clause>[1-9]\d?) )?dieu (?P<article>309|317) "
    r"(?:blds|bo luat dan su)(?: (?:nam )?2015)? "
)
_COLLATERAL_KIND = r"cam co|the chap"
_COLLATERAL_TRANSFER = re.compile(
    rf"(?:(?:khi xac lap (?P<time_kind>{_COLLATERAL_KIND})|"
    rf"(?P<definition_kind>{_COLLATERAL_KIND})(?: tai san)? "
    r"(?:la viec|(?P<definition_negative>khong )?(?:doi(?: hoi)?|yeu cau))) )?"
    rf"ben (?P<kind>{_COLLATERAL_KIND}) (?P<negative>khong )?"
    r"(?:(?:bat buoc )?(?:phai|can(?: phai)?) )?(?:ban )?giao "
    r"tai san(?: (?P=kind))?(?: thuoc (?:quyen )?so huu cua minh)? "
    r"cho ben nhan(?: (?P=kind)| bao dam)?"
)
_COLLATERAL_SOURCES = {"cam co": (309, None), "the chap": (317, 1)}
_PLEDGE_RULE = (
    "Khi xác lập cầm cố, bên cầm cố giao tài sản thuộc quyền sở hữu của mình cho bên nhận cầm cố "
    "để bảo đảm thực hiện nghĩa vụ. Việc giao tài sản không làm chuyển quyền sở hữu."
)
_MORTGAGE_RULE = (
    "Khi xác lập thế chấp, bên thế chấp dùng tài sản thuộc sở hữu của mình để bảo đảm thực hiện "
    "nghĩa vụ mà không giao tài sản đó cho bên nhận thế chấp."
)
_DELIVERY_EXAMPLE = (
    "An vay tiền của Bình và dùng xe đạp của mình để bảo đảm việc trả nợ. Nếu cầm cố, An giao xe cho Bình. "
    "Nếu thế chấp, An không giao xe cho Bình khi xác lập."
)
_OWNERSHIP = r"quyen (?:chiem huu|su dung|dinh doat)"
_PROPERTY = r"(?:quyen tai san|giay to co gia|vat|tien)"
_SALE = (
    "Hai người thành niên tự nguyện thỏa thuận miệng tại hiệu sách về việc mua một quyển vở, "
    "rồi giao vở và trả tiền ngay. Giao dịch này không cần lập văn bản hay công chứng."
)


def _form(conclusion: bool, *, form: str = "", contract: bool = False, conditional: bool = False) -> CivilTest:
    example = _SALE
    if form == "hanh vi cu the":
        example = (
            "Người mua chọn chai nước trên máy bán hàng tự động, trả tiền và nhận chai nước. "
            "Các thao tác đó thể hiện ý chí mua hàng."
        )
    elif form == "van ban":
        example = "Hai người ký hợp đồng mua bán một chiếc bàn, ghi rõ giá và thời hạn giao bàn."
    link = "Hợp đồng là một loại giao dịch dân sự. " if contract else ""
    sources = ((119, 2), (116, None)) if contract else ((119, 2),)
    scope = ""
    if conditional:
        sources += ((117, 2),)
        scope = (
            " Hình thức chỉ là điều kiện có hiệu lực khi luật quy định. Việc dùng một hình thức được phép "
            "vẫn phải đi cùng các điều kiện có hiệu lực khác của giao dịch."
        )
    return CivilTest(
        119, conclusion,
        f"{link}Giao dịch dân sự có thể được thể hiện bằng lời nói, bằng văn bản hoặc bằng hành vi cụ thể. "
        "Thông điệp dữ liệu đáp ứng quy định của pháp luật về giao dịch điện tử được coi là văn bản. "
        "Khi luật yêu cầu văn bản có công chứng, chứng thực hoặc đăng ký, các bên phải tuân theo "
        "yêu cầu đó. Không thể áp dụng yêu cầu riêng này cho mọi giao dịch." + scope,
        example, clause=1, additional_sources=sources,
    )


def conditional_transaction_form(text: str) -> CivilTest | None:
    """Read a single permitted or denied form under an express no-mandatory-form premise."""
    if basis := _BASIS.match(text):
        if basis["article"] not in (None, "119") or basis["clause"] not in (None, "1"):
            return None
        text = text[basis.end():]
    scoped = _FORM_PREFIX.fullmatch(text) or _FORM_SUFFIX.fullmatch(text)
    if not scoped:
        return None
    claim = re.sub(r" bang mieng$", " bang loi noi", scoped["claim"])
    if match := _POSSIBLE.fullmatch(claim):
        return _form(match["modal"] == "co the", form=match["form"], conditional=True)
    return None


def _transactions(text: str, explicit: bool) -> CivilTest | None:
    if match := _MANDATORY.fullmatch(text):
        if match["neg"] and not explicit:
            return None
        return _form(bool(match["neg"]), contract=match["subject"].startswith("hop dong"))
    if _ONLY_WRITING.fullmatch(text):
        return _form(False)
    if match := _POSSIBLE.fullmatch(text):
        return _form(match["modal"] == "co the", form=match["form"])

    always = re.fullmatch(r"hinh thuc (?:luon )?la dieu kien co hieu luc cua moi giao dich dan su", text)
    conditional = re.fullmatch(
        r"hinh thuc (?:cua )?giao dich dan su (?:chi )?la dieu kien co hieu luc "
        r"(?:cua giao dich dan su )?(?:khi|trong truong hop) luat co quy dinh", text,
    )
    if always or conditional:
        return CivilTest(
            117, bool(conditional),
            "Hình thức là điều kiện có hiệu lực khi luật quy định như vậy cho giao dịch đang xét. "
            "Nếu luật không đặt ra điều kiện này, việc không lập văn bản tự nó không làm giao dịch vô hiệu.",
            _SALE, clause=2,
        )

    if match := re.fullmatch(_ALL + r"la hop dong", text):
        truth = bool(match["neg"])
        contract = False
    elif match := re.fullmatch(
        r"giao dich dan su (co the|khong the) la (hop dong|hanh vi phap ly don phuong)", text,
    ):
        truth = match[1] == "co the"
        contract = match[2] == "hop dong"
    else:
        return None
    return CivilTest(
        116, truth,
        "Giao dịch dân sự có thể là hợp đồng hoặc hành vi pháp lý đơn phương làm phát sinh, "
        "thay đổi hoặc chấm dứt quyền, nghĩa vụ dân sự. Hợp đồng chỉ là một trong hai loại này.",
        "Hai bên giao kết hợp đồng mua bán xe làm phát sinh nghĩa vụ giao xe và trả tiền."
        if contract else "Một người lập di chúc để định đoạt tài sản của mình sau khi chết. "
        "Đây là hành vi pháp lý đơn phương, không cần giao kết hợp đồng với người thừa kế.",
        clause=None,
    )


def _property(text: str) -> CivilTest | None:
    subject = "quyen tai san"
    if match := re.fullmatch(rf"({_PROPERTY}) (khong phai )?la tai san", text):
        subject = match[1]
        truth = not match[2]
    elif re.fullmatch(r"tai san chi (?:bao )?gom vat va tien", text):
        truth = False
    elif re.fullmatch(r"tai san (?:la|(?:bao )?gom) vat tien giay to co gia va quyen tai san", text):
        truth = True
    else:
        truth = None
    if truth is not None:
        return CivilTest(
            105, truth,
            "Khoản 1 liệt kê bốn nhóm tài sản gồm vật, tiền, giấy tờ có giá và quyền tài sản. "
            "Một quyền tài sản được công nhận dù bản thân quyền đó không phải là vật.",
            {
                "quyen tai san": "Quyền đòi nợ của bên cho vay là một quyền tài sản, khác với số tiền bên vay đang giữ.",
                "giay to co gia": "Trái phiếu chính phủ là giấy tờ có giá và là một loại tài sản.",
                "vat": "Chiếc xe đạp thuộc sở hữu của Lan là vật và là tài sản của Lan.",
                "tien": "Số tiền 500.000 đồng trong ví của An là tài sản.",
            }[subject],
            clause=1,
        )

    if match := re.fullmatch(rf"quyen so huu (chi |khong )?(?:bao )?gom ({_OWNERSHIP})", text):
        truth = not match[1]
        example = {
            "quyen chiem huu": "Chủ xe tự giữ xe, đồng thời có quyền bán xe của mình.",
            "quyen su dung": "Chủ xe có quyền sử dụng xe và có thể bán xe của mình để chuyển quyền sở hữu.",
            "quyen dinh doat": "Chủ xe có quyền tự giữ xe và bán xe của mình.",
        }[match[2]]
    elif re.fullmatch(rf"{_OWNERSHIP} la mot (?:quyen|quyen nang) trong quyen so huu", text) or re.fullmatch(
        r"quyen so huu (?:bao )?gom quyen chiem huu quyen su dung va quyen dinh doat(?: tai san)?", text,
    ):
        truth = True
        example = "Chủ xe có thể tự giữ xe, dùng xe đi làm và bán xe của mình theo luật."
    else:
        return None
    return CivilTest(
        158, truth,
        "Quyền sở hữu bao gồm quyền chiếm hữu, quyền sử dụng và quyền định đoạt tài sản "
        "của chủ sở hữu theo quy định của luật. Mỗi quyền chỉ là một phần của quyền sở hữu.",
        example, clause=None,
    )


def _custody(text: str) -> CivilTest | None:
    if re.fullmatch(
        r"(?:ben the chap luon (?:la nguoi |tu )?giu tai san the chap|"
        r"tai san the chap luon do ben the chap giu)", text,
    ):
        truth = False
    elif re.fullmatch(
        r"tai san the chap do ben the chap giu tru (?:khi|truong hop) cac ben thoa thuan "
        r"giao (?:tai san (?:the chap )?)?cho nguoi thu ba giu", text,
    ):
        truth = True
    elif match := re.fullmatch(
        r"cac ben (co the|duoc|khong the|khong duoc) thoa thuan giao "
        r"(?:tai san the chap cho nguoi thu ba giu|cho nguoi thu ba giu tai san the chap)", text,
    ):
        truth = not match[1].startswith("khong")
    else:
        return None
    return CivilTest(
        317, truth,
        "Tài sản thế chấp do bên thế chấp giữ. Các bên có thể thỏa thuận giao cho người thứ ba "
        "giữ tài sản thế chấp. Người giữ theo thỏa thuận không vì thế trở thành bên nhận thế chấp.",
        "An thế chấp xe để vay của Bình. Hai bên thỏa thuận để Chi giữ chiếc xe trong thời hạn thế chấp.",
        clause=2,
    )


def _security(text: str) -> CivilTest | None:
    if custody := _custody(text):
        return custody
    if re.fullmatch(
        r"(?:ca )?(?:cam co va the chap|the chap va cam co) deu (?:khong )?(?:phai )?"
        r"giao tai san cho ben nhan bao dam", text,
    ):
        return CivilTest(
            309, False,
            "Khi xác lập, bên cầm cố giao tài sản cho bên nhận cầm cố. Bên thế chấp "
            "không giao tài sản cho bên nhận thế chấp.",
            "An dùng xe của mình để bảo đảm khoản vay của Bình. Nếu cầm cố thì An giao xe cho Bình. "
            "Nếu thế chấp thì An không giao xe cho Bình khi xác lập.",
            clause=None, additional_sources=((317, 1),),
        )
    match = _TRANSFER.fullmatch(text)
    if not match:
        return None
    if match["kind"] == "cam co":
        return CivilTest(
            309, not match["neg"],
            "Khi xác lập cầm cố, bên cầm cố giao tài sản thuộc quyền sở hữu của mình cho "
            "bên nhận cầm cố để bảo đảm thực hiện nghĩa vụ.",
            "Để cầm cố đồng hồ bảo đảm khoản vay, người vay giao chiếc đồng hồ của mình cho bên nhận cầm cố.",
            clause=None,
        )
    return CivilTest(
        317, bool(match["neg"]),
        "Khi xác lập thế chấp, bên thế chấp dùng tài sản thuộc sở hữu của mình để bảo đảm "
        "thực hiện nghĩa vụ mà không giao tài sản đó cho bên nhận thế chấp.",
        "Một người thế chấp ô tô của mình để vay ngân hàng và vẫn giữ xe trong thời gian vay.",
        clause=1,
    )


def collateral_transfer_proposition(text: str, comparison: str | None = None) -> CivilTest | None:
    """Resolve one claim about delivery to the correct secured party at formation."""
    basis = _COLLATERAL_BASIS.match(text)
    assertion = text[basis.end():] if basis else text
    match = _COLLATERAL_TRANSFER.fullmatch(assertion)
    if not match:
        return None
    kind = match["kind"]
    if (match["definition_kind"] or match["time_kind"] or kind) != kind:
        return None
    if match["definition_negative"] and match["negative"]:
        return None
    article, clause = _COLLATERAL_SOURCES[kind]
    if basis and (
        int(basis["article"]) != article or (basis["clause"] and int(basis["clause"]) != clause)
    ):
        return None
    other_sources = ()
    rules = [_PLEDGE_RULE if kind == "cam co" else _MORTGAGE_RULE]
    if comparison is not None:
        if comparison == kind:
            return None
        other_sources = (_COLLATERAL_SOURCES[comparison],)
        rules.append(_MORTGAGE_RULE if kind == "cam co" else _PLEDGE_RULE)
        example = _DELIVERY_EXAMPLE
    elif kind == "cam co":
        example = "Để cầm cố đồng hồ bảo đảm khoản vay, người vay giao đồng hồ của mình cho bên nhận cầm cố."
    else:
        example = "Một người thế chấp ô tô của mình để vay ngân hàng và vẫn giữ xe trong thời gian vay."
    asserts_delivery = not (match["definition_negative"] or match["negative"])
    return CivilTest(
        article, asserts_delivery == (kind == "cam co"), " ".join(rules), example,
        clause=clause, additional_sources=other_sources,
    )


def _residence(text: str) -> CivilTest | None:
    usual = re.fullmatch(
        r"noi cu tru (?:cua ca nhan )?la noi (?:nguoi do |ca nhan do |ca nhan )?thuong xuyen sinh song", text,
    )
    registration = re.fullmatch(
        r"noi cu tru (?:cua ca nhan )?(?:chi(?: co the)?|luon|luon luon) la noi "
        r"(?:(?:ca nhan|nguoi do) )?(?:da )?dang ky thuong tru", text,
    )
    if not (usual or registration):
        return None
    return CivilTest(
        40, bool(usual),
        "Theo quy tắc chung của BLDS, nơi cư trú của cá nhân là nơi người đó thường xuyên sinh sống. "
        "Nếu không xác định được nơi này thì xét nơi người đó đang sinh sống. "
        "Vì vậy, chỉ dựa vào đăng ký thường trú có thể dẫn đến kết luận sai.",
        "An đăng ký thường trú ở quê nhưng đã thuê nhà và thường xuyên sinh sống tại Đà Nẵng. "
        "Theo quy tắc chung này, nơi cư trú của An là nơi ở thường xuyên tại Đà Nẵng.",
        clause=1, additional_sources=((40, 2),),
    )


def _representation(text: str) -> CivilTest | None:
    dealings = (
        r"(?:nhan danh nguoi duoc dai dien de )?(?:xac lap )?giao dich (?:dan su )?voi chinh minh"
    )
    absolute = re.fullmatch(
        r"(?:moi )?nguoi dai dien (?:deu )?luon (?:co quyen|duoc(?: phep)?) " + dealings, text,
    )
    qualified = re.fullmatch(
        r"nguoi dai dien khong duoc " + dealings + r" tru truong hop phap luat co quy dinh khac", text,
    )
    if not (absolute or qualified):
        return None
    return CivilTest(
        141, bool(qualified),
        "Khi nhân danh người được đại diện, người đại diện không được giao dịch với chính mình "
        "hoặc với bên thứ ba mà mình cũng đại diện, trừ trường hợp pháp luật có quy định khác.",
        "Bình đại diện cho An bán xe. Nếu pháp luật không có quy định khác, Bình không được "
        "nhân danh An ký hợp đồng bán chiếc xe đó cho chính Bình.",
        clause=3,
    )


def _termination(text: str) -> CivilTest | None:
    act = r"don phuong cham dut (?:thuc hien )?hop dong(?: dan su)?"
    never = re.fullmatch(
        r"(?:mot ben|cac ben|ben giao ket hop dong) khong (?:bao gio )?(?:co quyen|duoc(?: phep)?) "
        + act, text,
    )
    agreement = re.fullmatch(r"cac ben (?:co the|duoc) thoa thuan ve quyen " + act, text)
    breach = re.fullmatch(
        r"mot ben (?:co quyen|duoc) " + act
        + r" (?:khi|neu) ben kia vi pham nghiem trong nghia vu (?:trong|theo) hop dong", text,
    )
    if not (never or agreement or breach):
        return None
    return CivilTest(
        428, not never,
        "Một bên có quyền đơn phương chấm dứt thực hiện hợp đồng nếu bên kia vi phạm nghiêm trọng "
        "nghĩa vụ trong hợp đồng, các bên có thỏa thuận hoặc pháp luật có quy định. "
        "Bên chấm dứt phải thông báo ngay cho bên kia. Nếu không thông báo mà gây thiệt hại thì phải bồi thường.",
        "Bên cung cấp vi phạm nghiêm trọng nghĩa vụ giao hàng trong hợp đồng. "
        "Bên mua có thể đơn phương chấm dứt thực hiện hợp đồng và phải thông báo ngay cho bên cung cấp."
        if breach else "Hai bên thỏa thuận bên thuê máy có quyền đơn phương chấm dứt nếu máy ngừng hoạt động "
        "quá ba ngày. Khi điều kiện đó xảy ra, bên thuê có thể thực hiện quyền này và thông báo ngay cho bên kia.",
        clause=1, additional_sources=((428, 2),),
    )


def basic_proposition(text: str, *, explicit: bool) -> CivilTest | None:
    basis = _BASIS.match(text)
    if basis:
        text = text[basis.end():]
    decision = (
        _transactions(text, explicit) or _property(text) or _security(text)
        or collateral_transfer_proposition(text) or _residence(text) or _representation(text) or _termination(text)
    )
    if not decision:
        return None
    # A qualification in a second paragraph cannot establish the primary proposition.
    if basis and basis["article"] and (
        int(basis["article"]) != decision.article
        or (basis["clause"] and int(basis["clause"]) != decision.clause)
    ):
        return None
    return decision
