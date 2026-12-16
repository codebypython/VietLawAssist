"""Map commonly taught legal issues to their governing sources before ranking."""

from __future__ import annotations

from collections.abc import Iterable
import re
from typing import TypeVar

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.rag.query_parser import ParsedQuery, parse_legal_query


_OFFENSES = (
    (123, r"giet nguoi"),
    (134, r"co y gay thuong tich"),
    (168, r"cuop tai san"),
    (170, r"cuong doat tai san"),
    (171, r"cuop giat tai san"),
    (173, r"trom cap(?: tai san)?"),
    (174, r"lua dao chiem doat(?: tai san)?"),
    (175, r"lam dung tin nhiem chiem doat(?: tai san)?"),
)
_INHERITANCE = (
    ((619, 652), r"chet cung thoi diem|chet dong thoi|khong xac dinh duoc ai chet truoc"),
    ((620, 650, 651), r"tu choi (?:nhan|huong|bang van ban)(?: di san| thua ke)?"),
    ((621,), r"khong duoc quyen huong|bi truat quyen huong"),
    ((650, 651, 652), r"the vi|(?:con|chau|cha|me|bo|ong|ba) (?:chet|mat) truoc"
     r"|(?:chet|mat) truoc.{0,50}co (?:mot |hai |ba )?con"),
    ((643, 650, 651), r"di chuc(?: .{0,65})? khong co hieu luc|cham dut ton tai"),
    ((646, 644, 650, 651), r"di tang"),
    ((644, 651), r"suat bat buoc|phan (?:huong )?bat buoc|khong phu thuoc vao noi dung di chuc"),
    ((615, 658), r"mai tang|nghia vu tai san|(?:khoan |tra |thanh toan |co )no\b"),
    ((650, 651), r"khong (?:de lai |co |lap )?(?:mot )?di chuc|theo phap luat|hang (?:thua ke|thu nhat|thu hai)"),
    ((659,), r"di chuc hop le|phan chia theo di chuc"),
)
_TRANSACTIONS = (
    ((138, 139, 141, 142), r"dai dien.{0,55}(?:chua ro|khong biet|khong co|chua co).{0,35}(?:uy quyen|tham quyen)"
     r"|(?:chua ro|khong biet).{0,50}(?:co uy quyen|co tham quyen)"),
    ((138, 139, 141), r"(?:uy quyen|pham vi dai dien).{0,45}(?:giao ket|mua|ben thue|hop dong)"
     r"|(?:giao ket|ky hop dong).{0,45}(?:pham vi dai dien|theo uy quyen)"),
    ((430, 439), r"giao (?:(?:hang|vat|tai san) )?(?:sai|nham|khong dung) chung loai"
     r"|hang khac voi loai.{0,30}(?:ghi|quy dinh|thoa thuan)"
     r"|(?:nguoi|ben) giao (?:lai )?(?:dem|mang).{0,75}(?:ghi ro|thoa thuan).{0,12}loai hang"),
    ((554, 557, 555), r"gui giu|nhan giu.{0,40}hop dong"),
    ((494, 496, 499), r"muon tai san|muon(?: .{0,40})? mien phi"),
    ((457, 458), r"tang cho|tang [a-z]+ (?:cho|roi|va|(?:mot|hai|ba|bon|nam|sau|\d+) )"),
    ((579, 580), r"chuyen (?:tien |khoan )?nham|tra nham"),
    ((472, 476, 480, 481), r"hop dong thue tai san|thue (?:nha|phong|thiet bi|tai san)"
     r"|(?:giao|su dung|dung).{0,55}(?:phong|hoi truong|thiet bi|dia diem).{0,65}(?:thu|tra) (?:tien|phi)"
     r"|(?:phong|hoi truong|thiet bi|dia diem).{0,35}(?:su dung|dung).{0,45}(?:thu|tra) (?:tien|phi)"),
    ((463, 466), r"(?:hop dong vay|vay tien|vay tai san|vay \d+ (?:dong|trieu|nghin|ngan|ty))"),
    ((430,), r"hop dong mua(?: ban)?|mua.{0,45}(?:cua hang|ben ban|nguoi ban)"),
    ((457, 458), r"(?:cho|tang) (?:mot |hai |ba )?mon qua.{0,25}(?:da |chap nhan )?nhan"),
)
_CIVIL_PROPOSITIONS = (
    ((475,), r"cho thue lai"),
    ((630, 633), r"di chuc (?:bang )?van ban.{0,65}(?:cong chung|chung thuc)"),
    ((117, 119), r"(?:hinh thuc|loi noi).{0,55}giao dich dan su|giao dich dan su.{0,55}(?:hinh thuc|loi noi)"),
    ((351, 360, 361), r"(?:vi pham|khong thuc hien) nghia vu.{0,55}(?:boi thuong|thiet hai)"),
)
_PLEDGE_AND_MORTGAGE = r"cam co.{0,140}the chap|the chap.{0,140}cam co"
_CONTRACT_BREACH = (
    r"vi pham (?:hop dong|nghia vu)|(?:tre|qua|cham) han"
    r"|(?:hop dong|ben (?:mua|ban)|theo thoa thuan).{0,130}(?:den han|dung hen|da thoa thuan|boi thuong)"
    r"|(?:den han|dung hen).{0,80}(?:khong (?:tra|giao)|giu lai|tu choi)"
)
_FORCE_MAJEURE = (
    r"bat kha khang|khong the (?:luong truoc|du bao|du doan).{0,40}(?:khac phuc|ngan chan)"
)
_PROPERTY_HARM = (
    r"(?:lam|gay|khien).{0,12}(?:vo|hu hong|hong|rach|mop|nut).{0,22}"
    r"(?:tre|kinh|xe|thiet bi|cua hang|tai san|hang hoa)|hu hai tai san"
)
_INJURY_HARM = r"bi thuong|bi nga.{0,18}thuong|ton hai (?:ve )?suc khoe|thuong tat|thuong tich"
_RED_LIGHT = r"den do|tin hieu den.{0,30}(?:dang do|mau do)"
_WORK_DISCIPLINE = r"ky luat lao dong|noi quy(?: lao dong)?|ky luat noi bo"
_EMPLOYMENT = (
    r"ky luat lao dong|noi quy lao dong|nguoi (?:su dung )?lao dong|hop dong lao dong"
    r"|nhan vien|cong nhan|doanh nghiep|nguoi lam cong"
)

_THEORY_TOPICS = (
    (("TH_CH01_SEC01_STATE_ORIGIN", "TB_CH01_1.1.1"),
     r"nguon goc.{0,30}nha nuoc|nha nuoc.{0,30}ra doi|(?:hinh thanh|ra doi) nha nuoc"),
    (("TH_CH01_SEC02_STATE_NATURE", "TB_CH01_1.1.2_1.1.3"), r"ban chat.{0,20}nha nuoc|tinh giai cap.{0,30}tinh xa hoi"),
    (("TH_CH01_SEC03_STATE_CHARACTERISTICS", "TB_CH01_1.1.2_1.1.3"),
     r"dac trung.{0,20}nha nuoc|quyen luc cong(?: cong)?|nha nuoc.{0,65}quyen luc.{0,35}(?:lanh tho|cu dan)"),
    (("TH_CH01_SEC04_STATE_FUNCTIONS",), r"doi noi.{0,40}doi ngoai|chuc nang.{0,20}nha nuoc"),
    (("TH_CH01_SEC05_STATE_FORMS", "TB_CH01_1.1.4_1.1.5_1.1.6"), r"chinh the|hinh thuc nha nuoc|cau truc lanh tho"),
    (("TH_CH03_SEC02_LAW_ATTRIBUTES", "TB_CH02_2.1.1_2.1.4"),
     r"thuoc tinh.{0,20}phap luat|tinh xac dinh.{0,22}ve hinh thuc|tinh quy pham pho bien"),
    (("TB_CH02_2.2.1_2.2.2", "TH_CH02_SEC01_APPARATUS_PRINCIPLES"),
     r"moi quan he giua nha nuoc va phap luat|moi quan he giua phap luat va nha nuoc"
     r"|(?:nha nuoc|phap luat).{0,30}(?:tac dong|chi phoi).{0,30}(?:phap luat|nha nuoc)"),
    (("TB_CH02_2.3.4_2.3.5",),
     r"hieu luc theo thoi gian|ap dung hoi to|(?:phien ban|ban cu|ban moi).{0,30}(?:van ban|hieu luc|ap dung)"
     r"|van ban.{0,20}(?:phien ban|ban cu|ban moi)"),
    (("TH_CH03_SEC03_LAW_AND_MORALS",), r"phap luat.{0,35}dao duc|dao duc.{0,35}phap luat"),
    (("TB_CH03_3.2.1_3.2.2", "PR_TMU_PLDC_CH3_QPPL"), r"thuc hien phap luat|su dung.{0,26}thi hanh|tuan thu.{0,26}ap dung"),
    (("TH_CH04_SEC04_LEGAL_EVENTS",), r"su kien phap ly|su bien phap ly"),
    (("TH_CH04_SEC01_QPPL_STRUCTURE", "TH_CH04_SEC02_QPPL_EXPRESSION"), r"co cau quy pham|gia dinh.{0,30}che tai"),
    (("TH_CH04_SEC03_QHPL_ELEMENTS",), r"cau thanh quan he phap luat|chu the.{0,30}khach the"),
    (("PR_GT_PLDC_VPPL_ELEMENTS",), r"mat chu quan|mat khach quan|bon mat.{0,30}vi pham|cau thanh vi pham phap luat"),
)


_T = TypeVar("_T", int, str)


def _has(query: str, expression: str) -> bool:
    return re.search(rf"\b(?:{expression})\b", query) is not None


def _selected(query: str, rules: Iterable[tuple[tuple[_T, ...], str]]) -> list[_T]:
    return [value for values, expression in rules if _has(query, expression) for value in values]


def _ids(law: str, article_numbers: Iterable[int]) -> list[str]:
    return [f"{law}_D{number}" for number in dict.fromkeys(article_numbers)]


def _violation_articles(q: str, laws: set[str]) -> list[str]:
    if laws <= {"XLVPHC2012", "TTATGTDB2024", "ND1682024"} and _has(q, _RED_LIGHT):
        if _has(q, r"(?:nguoi )?lai (?:xe|o to)|dieu khien (?:xe|o to)|tin hieu giao thong"):
            return ["XLVPHC2012_D2", "TTATGTDB2024_D11"]

    if laws <= {"BLLD2019"} and _has(q, _WORK_DISCIPLINE) and (laws or _has(q, _EMPLOYMENT)):
        if _has(q, r"tu y (?:bo|nghi) (?:viec|ca)|sa thai|vang mat.{0,25}khong (?:co )?ly do"):
            return _ids("BLLD2019", (122, 125))
        return _ids("BLLD2019", (122, 124))

    if laws <= {"BLHS2015", "BLDS2015"} and _has(q, r"trom cap(?: tai san)?"):
        offense = _ids("BLHS2015", (10, 173))
        if laws != {"BLHS2015"}:
            offense.append("BLDS2015_D584")
        return offense

    if not laws <= {"BLDS2015"}:
        return []
    if _has(q, _FORCE_MAJEURE):
        articles = [156, 351]
        if _has(q, r"gui giu|bao quan|hang gui"):
            articles.append(557)
        return _ids("BLDS2015", articles)
    if _has(q, r"hop dong|nghia vu|ben (?:mua|ban|nhan giu|gui tai san)") and _has(q, _CONTRACT_BREACH):
        articles = [351, 360, 364]
        if _has(q, r"gui giu|nhan giu|bao quan|hang gui"):
            articles.append(557)
        return _ids("BLDS2015", articles)
    if _has(q, _PROPERTY_HARM):
        return _ids("BLDS2015", (584, 364, 589))
    if _has(q, _INJURY_HARM) and _has(q, r"loai tru.{0,20}hinh su|boi thuong.{0,25}suc khoe"):
        articles = [584, 364]
        if _has(q, r"nguoi lao dong|cong nhan|nhan vien|nguoi lam cong"):
            articles.append(600)
        articles.append(590)
        return _ids("BLDS2015", articles)
    return _ids("BLDS2015", _selected(q, _TRANSACTIONS))


def guarantee_articles(parsed: ParsedQuery) -> list[str]:
    """Keep scope, performance and recourse together for a civil guarantee."""
    q = parsed.normalized_ascii
    if (parsed.citations or parsed.historical_laws or parsed.out_of_corpus_law_mentioned
            or not set(parsed.mentioned_laws) <= {"BLDS2015"}
            or _has(q, r"nhap canh|thi thuc|visa|xuat canh|dinh cu")):
        return []
    if not _has(q, r"bao lanh|cam ket.{0,50}tra thay"):
        return []
    return _ids("BLDS2015", (335, 336, 339, 340))


def asks_penalty_classification(normalized: str) -> bool:
    """Find questions about the effect of an additional penalty on offence severity."""
    has_penalty = re.search(r"\b(?:hinh phat bo sung|phat tien|khoan tien|muc phat|"
                            r"cam hanh nghe|quan che|cam cu tru|tich thu tai san)\b", normalized)
    effect = re.search(r"\b(?:phan loai (?:toi|muc do)|(?:nang|thay doi|doi) (?:muc do|loai toi)|"
                       r"(?:tinh|tinh vao|dua vao) (?:muc|khung) hinh phat chinh)\b", normalized)
    return bool(has_penalty and effect)


def governing_articles(parsed: ParsedQuery) -> list[str]:
    """Return well supported candidate identifiers. The retriever binds their dates."""
    q = parsed.normalized_ascii
    laws = set(parsed.mentioned_laws)
    if parsed.out_of_corpus_law_mentioned or parsed.historical_laws:
        return []
    if parsed.mode == ArchetypeMode.CRIMINAL_AGE and laws <= {"BLHS2015", "BLTTHS2015"}:
        numbers = [9, 12]
        numbers.extend(number for number, expression in _OFFENSES if _has(q, expression))
        # Article 32 defines principal and additional penalties. It is useful
        # when the question explicitly asks about the consequence of that distinction.
        if asks_penalty_classification(q) or _has(q, r"hinh phat bo sung|hinh phat chinh.{0,40}bo sung"):
            numbers.append(32)
        return _ids("BLHS2015", numbers)

    if (parsed.mode in {ArchetypeMode.TRUE_FALSE, ArchetypeMode.FREE_CHAT, ArchetypeMode.GENERAL_THEORY}
            and laws <= {"BLDS2015"} and _has(q, _PLEDGE_AND_MORTGAGE)
            and all(ref.law_code == "BLDS2015" and ref.article_number in {309, 317} for ref in parsed.citations)):
        return _ids("BLDS2015", (309, 317))
    if parsed.citations:
        return []

    if parsed.mode == ArchetypeMode.CIVIL_INHERIT and laws <= {"BLDS2015", "HNGD2014"}:
        if not _has(q, r"di san|thua ke|di chuc"):
            return []
        numbers = _selected(q, _INHERITANCE)
        if _has(q, r"di san|tai san rieng|tai san chung|nha chung"):
            numbers.append(612)
        if "di chuc" in q and _has(q, r"chua thanh nien|khong co kha nang lao dong"):
            numbers.extend((644, 651))
        if _has(q, r"chua (?:ro|co|xac dinh).{0,110}di chuc"):
            numbers.extend((612, 615, 650, 651, 644))
        return _ids("BLDS2015", numbers)
    if parsed.mode == ArchetypeMode.QHPL_STRUCTURE and laws <= {"BLDS2015"}:
        numbers = _selected(q, _TRANSACTIONS)
        if 138 in numbers and _has(q, r"(?:uy quyen|dai dien).{0,65}mua (?!ban quyen)"):
            numbers.append(430)
        return guarantee_articles(parsed) + _ids("BLDS2015", numbers)
    if parsed.mode == ArchetypeMode.VPPL_ELEMENTS:
        return guarantee_articles(parsed) + _violation_articles(q, laws)
    if parsed.mode in {ArchetypeMode.TRUE_FALSE, ArchetypeMode.FREE_CHAT, ArchetypeMode.GENERAL_THEORY}:
        if laws <= {"BLLD2019"} and _has(q, r"(?:cat|tru|khau tru) luong|phat tien") and _has(q, _WORK_DISCIPLINE):
            return ["BLLD2019_D127"]
        if laws <= {"HP2013"} and _has(q, r"quyen luc nha nuoc.{0,80}(?:thong nhat|phan cong|kiem soat)"):
            return _ids("HP2013", (2, 69, 102))
        if laws <= {"BLHS2015"} and _has(q, r"vo y vi (?:qua tu tin|cau tha)"):
            return ["BLHS2015_D11"]
        if laws <= {"BLDS2015"}:
            return _ids("BLDS2015", _selected(q, _CIVIL_PROPOSITIONS))
    return []


def exam_temporal_scope(parsed: ParsedQuery, focus: str) -> bool:
    """Recognize a general proposition about time, without selecting an enactment."""
    if (parsed.mode not in {ArchetypeMode.TRUE_FALSE, ArchetypeMode.GENERAL_THEORY}
            or parsed.citations or parsed.historical_laws
            or parsed.out_of_corpus_law_mentioned):
        return False
    question = normalize_for_search(focus)
    focus_laws = parse_legal_query(focus, mode=parsed.mode).mentioned_laws
    temporal = (
        _has(question, r"van ban|quy dinh")
        and _has(question, r"hoi to|tro ve truoc|ap dung ve truoc"
                 r"|(?:truoc|sau|ngay|thoi diem).{0,40}hieu luc"
                 r"|hieu luc.{0,40}(?:truoc|sau|su kien|hanh vi)")
        or (_has(question, r"van ban sua doi|van ban moi")
            and _has(parsed.normalized_ascii, r"ngay hieu luc|thoi diem hieu luc|hieu luc theo thoi gian")
            and _has(parsed.normalized_ascii, r"ap dung.{0,38}(?:su viec|su kien|hanh vi)"))
    )
    return temporal and not focus_laws and not _has(question, r"tnhs|hinh su|hinh phat|truy cuu")


def exam_internal_duty(parsed: ParsedQuery) -> bool:
    """An internal duty alone does not identify a statute for a violation analysis."""
    if (parsed.mode != ArchetypeMode.VPPL_ELEMENTS or parsed.citations or parsed.mentioned_laws
            or parsed.historical_laws or parsed.out_of_corpus_law_mentioned):
        return False
    text = parsed.normalized_ascii
    internal = (
        _has(text, r"noi quy|quy (?:tac|dinh|trinh).{0,45}(?:noi bo|cua (?:cau lac bo|truong|don vi))"
                   r"|(?:giao|phan cong).{0,40}phu trach")
        or _has(parsed.normalized_nfc.lower(), r"quy (?:tắc|định|trình).{0,45}giả định")
    )
    return internal and not _has(
        text, r"giao thong|duong bo|lai xe|dieu khien xe|vuot den do|an toan lao dong"
              r"|xu phat hanh chinh|truy cuu|toi pham|boi thuong|ky luat lao dong",
    )


def exam_combined_civil_articles(parsed: ParsedQuery, focus: str) -> list[str]:
    """Select rules for separate payment obligations within a shared transaction."""
    if (parsed.mode != ArchetypeMode.QHPL_STRUCTURE or parsed.citations or parsed.historical_laws
            or parsed.out_of_corpus_law_mentioned or not set(parsed.mentioned_laws) <= {"BLDS2015"}):
        return []
    question = normalize_for_search(focus)
    context = parsed.normalized_ascii
    sale = _has(context, r"dat mua|dat.{0,65}tu cua hang|hop dong mua ban|ben mua")
    carriage = _has(context, r"cuoc van chuyen|hop dong.{0,30}van chuyen|hop dong.{0,20}cho hang")
    guarantee = _has(context, r"bao lanh|cam ket.{0,45}tra (?:tien )?thay")
    # A paid carrier contracted separately from an authorized representative
    # is distinct from the seller's own delivery obligation.
    if (_has(question, r"uy quyen|dai dien") and _has(question, r"giao hang|van chuyen|chuyen cho hang")
            and _has(context, r"don vi (?:giao hang|van chuyen)|ben van chuyen|thue (?:nguoi )?giao hang")
            and _has(context, r"thanh toan phi|tra (?:phi|cuoc)|cuoc van chuyen")):
        return _ids("BLDS2015", (139, 141, 530))
    if sum((sale, carriage, guarantee)) < 2:
        return []
    payment = _has(question, r"thanh toan|tra tien|tra cuoc|thuc hien.{0,22}nghia vu")
    termination = _has(question, r"cham dut|he qua.{0,90}(?:thanh toan|tra tien)|tu (?:tra tien|thanh toan)")
    if guarantee and payment and termination:
        return _ids("BLDS2015", (343, 339))
    if payment and _has(question, r"thoi diem|thoi han|den han|khi nao|sau khi|nghiem thu"):
        return _ids("BLDS2015", (n for n, relevant in ((440, sale), (533, carriage), (339, guarantee)) if relevant))
    if _has(question, r"cac quan he|tung quan he|bang.{0,45}quan he") and _has(
            question, r"chu the|khach the|nghia vu|noi dung"):
        return _ids("BLDS2015", (n for n, relevant in ((430, sale), (530, carriage), (335, guarantee)) if relevant))
    return []


def exam_part_articles(parsed: ParsedQuery, focus: str) -> list[str]:
    """Prioritize the legal issue asked in one part of a shared fact pattern.

    These are retrieval hints. All sources still need date binding and must
    support what the answer actually says.
    """
    if (parsed.citations or parsed.historical_laws or parsed.out_of_corpus_law_mentioned
            or not set(parsed.mentioned_laws) <= {"BLDS2015", "HNGD2014"}):
        return []
    question = normalize_for_search(focus)
    context = parsed.normalized_ascii
    if parsed.mode == ArchetypeMode.TRUE_FALSE:
        numbers = []
        if (_has(question, r"di san") and _has(context, r"dung ten chung|cung dung ten|tai san chung|dong so huu")
                and _has(question, r"toan bo|phan (?:quyen|tai san|so huu)|(?:cung )?(?:dung|ghi) ten")):
            numbers.append(612)
        if (_has(question, r"chau|the vi") and _has(question, r"suat|the vi|hang (?:thua ke|thu nhat)")
                and _has(context, r"thua ke|hang thu nhat|di san|di chuc|chet truoc|mat truoc")):
            numbers.extend((652, 651))
        if (_has(question, r"di chuc") and _has(question, r"con (?:chua thanh nien|(?:thanh nien )?khong co kha nang lao dong)")
                and _has(question, r"huong|phan di san|suat|bo ten|khong (?:duoc )?ghi ten")):
            numbers.append(644)
        return _ids("BLDS2015", numbers)
    if parsed.mode != ArchetypeMode.QHPL_STRUCTURE or not set(parsed.mentioned_laws) <= {"BLDS2015"}:
        return []

    agency = _has(context, r"uy quyen|dai dien|nhan danh")
    lease = _has(context, r"hop dong thue|ben (?:cho )?thue|thue tai san")
    # Article 530 covers carriage of property. A transfer of title, a
    # payment, a passenger trip and hiring a carrier are distinct issues.
    transport = (_has(question, r"van chuyen|chuyen cho (?:hang|tai san)")
                 and not _has(question, r"hanh khach|van chuyen (?:nguoi|khach)"))
    if agency and _has(question, r"khong (?:co |duoc )?(?:quyen dai dien|uy quyen)"):
        return _ids("BLDS2015", (142, 134))
    if agency and _has(question, r"vuot (?:qua )?(?:pham vi|gioi han|tham quyen)"):
        return _ids("BLDS2015", (143, 141, 139))
    if agency and _has(question, r"(?:ky|giao ket).{0,32}(?:ten|danh nghia) (?:cua )?chinh"):
        # Separate a person's own contract from an act purporting to bind a
        # principal with no authority, or outside a known scope of authority.
        return _ids("BLDS2015", (134, 142, 143) if _has(context, r"toi da|gioi han|pham vi") else (134, 142))
    numbers = []
    if agency and _has(question, r"uy quyen|dai dien|nhan danh|vai tro"):
        repair = lease and _has(question, r"sua (?:chua|loi)|khac phuc")
        numbers.extend((139, 141) if repair or _has(question, r"pham vi|vai tro|nhan danh") else (138,))
    if lease and _has(question, r"thue(?! (?:nguoi |ben )?van chuyen\b)"):
        numbers.append(477 if _has(question, r"sua (?:chua|loi)|khac phuc") else 472)
    if transport:
        numbers.append(530)
    return _ids("BLDS2015", numbers)


_PRIMARY_STUDY_TOPICS = (
    (("TH_CH04_SEC01_QPPL_STRUCTURE",), r"qppl|quy pham phap luat"),
    (("TH_CH04_SEC03_QHPL_ELEMENTS",), r"qhpl|quan he phap luat"),
    (("PR_GT_PLDC_VPPL_ELEMENTS",), r"vppl|vi pham phap luat|vo y vi (?:qua tu tin|cau tha)"
     r"|ly tri.{0,22}y chi"),
)


def primary_study_topics(parsed: ParsedQuery) -> list[str]:
    if parsed.mode not in {ArchetypeMode.FREE_CHAT, ArchetypeMode.GENERAL_THEORY}:
        return []
    return _selected(parsed.normalized_ascii, _PRIMARY_STUDY_TOPICS)


def course_topics(parsed: ParsedQuery) -> list[str]:
    q = parsed.normalized_ascii
    docs: list[str] = []
    if parsed.mode == ArchetypeMode.QPPL_STRUCTURE:
        docs.extend(("TH_CH04_SEC01_QPPL_STRUCTURE", "TB_CH03_3.1.1_3.1.2", "TH_CH04_SEC02_QPPL_EXPRESSION"))
    elif parsed.mode == ArchetypeMode.QHPL_STRUCTURE:
        docs.append("TH_CH04_SEC04_LEGAL_EVENTS" if _has(q, _LEGAL_EVENT)
                    else "TH_CH04_SEC03_QHPL_ELEMENTS")
    elif parsed.mode == ArchetypeMode.VPPL_ELEMENTS:
        docs.append("PR_GT_PLDC_VPPL_ELEMENTS")
    docs.extend(_selected(q, _THEORY_TOPICS))
    docs.extend(primary_study_topics(parsed))
    return list(dict.fromkeys(docs))


# Stable section numbers from the authored VietLawAssist course outline. Keep
# these independent of the textbook document and its printed page numbers.
_AUTHORED_PREFIX = "F-LEARNING:section:"
_LEGAL_EVENT = (
    r"su kien (?:phap ly|phat sinh)|su bien phap ly"
    r"|(?:su kien|can cu).{0,35}(?:lam |dan den |bat dau )?(?:phat sinh|thay doi|cham dut).{0,35}quan he"
    r"|quan he.{0,45}(?:phat sinh|thay doi|cham dut).{0,35}(?:khi nao|tu khi|tu luc|tu moc)"
)
_THEORY_SECTIONS = {
    "TH_CH01_SEC01_STATE_ORIGIN": ("1.1.1.1",),
    "TH_CH01_SEC02_STATE_NATURE": ("1.1.1.2", "1.1.1"),
    "TH_CH01_SEC03_STATE_CHARACTERISTICS": ("1.1.1.3", "1.1.1"),
    "TH_CH01_SEC04_STATE_FUNCTIONS": ("1.1.2.1",),
    "TH_CH01_SEC05_STATE_FORMS": ("1.1.2.2",),
    "TH_CH03_SEC02_LAW_ATTRIBUTES": ("2.1.3",),
    "TB_CH02_2.2.1_2.2.2": ("1.1.3",),
    "TH_CH02_SEC01_APPARATUS_PRINCIPLES": ("1.1.3",),
    "TB_CH02_2.3.4_2.3.5": ("2.2.2",),
    "TB_CH03_3.2.1_3.2.2": ("2.3.2",),
    "TH_CH04_SEC04_LEGAL_EVENTS": ("2.3.1.5",),
    "TH_CH04_SEC01_QPPL_STRUCTURE": ("2.2.1",),
    "TH_CH04_SEC03_QHPL_ELEMENTS": ("2.3.1",),
    "PR_GT_PLDC_VPPL_ELEMENTS": ("2.4.1.2",),
}


def authored_study_topics(parsed: ParsedQuery) -> list[str]:
    """Identify relevant authored course notes without using the statutory catalogue."""
    mode = parsed.mode
    q = parsed.normalized_ascii
    if mode == ArchetypeMode.QPPL_STRUCTURE:
        sections = ["2.2.1"]
    elif mode == ArchetypeMode.QHPL_STRUCTURE:
        sections = ["2.3.1.5" if _has(q, _LEGAL_EVENT) else "2.3.1"]
    elif mode == ArchetypeMode.VPPL_ELEMENTS:
        sections = ["2.4.1.2"]
    elif mode in {ArchetypeMode.GENERAL_THEORY, ArchetypeMode.FREE_CHAT, ArchetypeMode.TRUE_FALSE}:
        topics = course_topics(parsed)
        if "TH_CH01_SEC01_STATE_ORIGIN" in topics and not _has(q, r"dac trung|phan biet|so sanh"):
            # Public power may be part of an explanation of the origin of the
            # state. Keep the specific note in that case.
            topics = [topic for topic in topics if topic != "TH_CH01_SEC03_STATE_CHARACTERISTICS"]
        sections = [section for topic in topics for section in _THEORY_SECTIONS.get(topic, ())]
        if _has(q, r"bo may nha nuoc|cach to chuc bo may"):
            sections.append("1.1.3")
        if _has(q, r"vbqppl|van ban quy pham phap luat|hieu luc.{0,32}van ban|van ban.{0,32}hieu luc"):
            sections.append("2.2.2")
        if _has(q, _LEGAL_EVENT):
            sections.append("2.3.1.5")
    else:
        return []
    return [_AUTHORED_PREFIX + section for section in dict.fromkeys(sections)]
