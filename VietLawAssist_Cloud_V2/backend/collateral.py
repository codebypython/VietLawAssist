"""BLDS 2015: distinguish delivery to the secured party from custody by a third party."""

import re

from VietLawAssist_Cloud_V2.backend.study_concepts import verified_civil_source
from VietLawAssist_Cloud_V2.backend.tf_civil_basics import indexed_sources_match, passage_matches
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search

_TERMS = (
    r"(?P<first>cam co|the chap)(?: tai san)? (?:va|voi|so voi) "
    r"(?P<second>cam co|the chap)(?: tai san)?"
)
_BASIS = (
    r"theo (?:(?:dieu 309 va (?:khoan 1 )?dieu 317|(?:khoan 1 )?dieu 317 va dieu 309) )?"
    r"(?:blds|bo luat dan su)(?: nam)? 2015"
)
_ASSETS = {
    "o to": "ô tô", "xe o to": "ô tô", "xe dap": "xe đạp", "xe may": "xe máy",
    "may anh": "máy ảnh", "dong ho": "đồng hồ", "may tinh": "máy tính", "xe": "xe",
}
_EXAMPLE = (
    r"(?P<example>(?:bang|qua|cho|neu|lay|minh hoa bang|kem)(?: mot)? vi du"
    r"(?: (?:ve|voi) (?:mot )?(?:chiec |cai )?(?P<asset>" + "|".join(_ASSETS) + r"))?)"
)
_DELIVERY = (
    r"(?:ai|ben nao) (?:phai |se )?(?:ban )?(?:giao|giu|nam giu) tai san"
    r"(?: cho ben nhan bao dam)?(?: (?:khi xac lap|trong|o) (?:tung|moi) (?:bien phap|truong hop))?"
)
_COMPARE = re.compile(
    r"(?:(?P<compare>(?:hay |vui long )?(?:so sanh|phan biet|doi chieu)(?: giua)?) |(?:khi )?)"
    rf"{_TERMS}(?P<difference> khac nhau (?:nhu the nao|ra sao))?"
    rf"(?: (?P<axis>ve (?:viec |nghia vu )?(?:giao|giu|ban giao) tai san))?"
    rf"(?: (?:va )?{_EXAMPLE})?(?: (?P<who>{_DELIVERY}))?"
)
_SOURCES = ((309, None), (317, 1), (317, 2))


def delivery_example(question: str) -> str | None:
    """Only complete study comparisons. No factual disputes or post-default scenarios."""
    if len(question) > 420 or re.search(r"[;<>¬≠=|/]", question):
        return None
    text = normalize_for_search(question)
    basis = re.search(rf"^{_BASIS} | {_BASIS}$", text)
    if basis:
        text = (text[:basis.start()] + text[basis.end():]).strip()
    m = _COMPARE.fullmatch(text)
    if not m or m["first"] == m["second"] or not (m["example"] or m["axis"] or m["who"]):
        return None
    if not (m["compare"] or m["difference"] or m["who"]):
        return None
    return _ASSETS.get(m["asset"], "xe máy")


def has_delivery_scenario(question: str, answer: str) -> bool:
    """Recognize two adjacent, concrete alternatives even without a 'Ví dụ' heading."""
    asset = delivery_example(question)
    if not asset:
        return False

    # Require the same named owner and the requested asset on both sides.
    # Keep accents on names so e.g. An and Ân are distinct people.
    name = r"[^\W\d_]{1,30}"
    item = rf"(?:(?:chiếc|cái) )?{re.escape(asset)}"
    pledge = re.compile(
        rf"(?:nếu|khi) cầm cố,? (?P<owner>{name}) giao {item} cho (?P<recipient>{name})", re.I,
    )
    mortgage = re.compile(
        rf"(?:nếu|khi) thế chấp,? (?P<owner>{name}) (?:vẫn )?giữ {item}"
        rf"(?: hoặc (?:hai|các) bên thỏa thuận (?:để |giao cho )(?:một )?người thứ ba giữ(?: {item})?)?", re.I,
    )
    statements = [" ".join(part.split()) for part in re.split(r"[.;\n]", answer) if part.strip()]
    for left, right in zip(statements, statements[1:]):
        given, kept = pledge.fullmatch(left), mortgage.fullmatch(right)
        if not (given and kept):
            given, kept = pledge.fullmatch(right), mortgage.fullmatch(left)
        if not (given and kept):
            continue
        owner, recipient = given["owner"], given["recipient"]
        if owner != kept["owner"] or owner == recipient:
            continue
        if all(p.istitle() and p.casefold() not in {"bên", "người"} for p in (owner, recipient)):
            return True
    return False


def delivery_sources_match(store, docs) -> bool:
    by_number = {d.article_number: d for d in docs if d.law_code == "BLDS2015"}
    for number, clause in _SOURCES:
        doc = by_number.get(number)
        if not doc or not verified_civil_source(doc) or not passage_matches(doc, number, clause):
            return False
    return indexed_sources_match(store, _SOURCES)


def delivery_comparison(asset: str) -> str:
    return (
        "**Điểm chung** — Hai biện pháp đều dùng tài sản thuộc sở hữu của bên bảo đảm "
        "để bảo đảm thực hiện nghĩa vụ.\n\n"
        "**Khi xác lập, chỉ bên cầm cố giao tài sản cho bên nhận bảo đảm.**\n\n"
        "| Tiêu chí | Cầm cố | Thế chấp |\n|---|---|---|\n"
        "| Giao tài sản | Bên cầm cố giao tài sản cho bên nhận cầm cố. "
        "| Bên thế chấp không giao tài sản cho bên nhận thế chấp. |\n"
        "| Căn cứ | Điều 309 BLDS 2015 | Khoản 1 Điều 317 BLDS 2015 |\n\n"
        "**Ai giữ tài sản thế chấp?** Theo khoản 2 Điều 317 BLDS 2015, bên thế chấp giữ tài sản. "
        "Các bên có thể thỏa thuận giao cho người thứ ba giữ. Trong trường hợp đó, người thứ ba "
        "giữ tài sản theo thỏa thuận, bên nhận thế chấp vẫn không nhận tài sản khi xác lập.\n\n"
        f"**Ví dụ** — Lan dùng chiếc {asset} thuộc sở hữu của mình để bảo đảm khoản tiền vay từ Minh. "
        f"Nếu cầm cố, Lan giao {asset} cho Minh. Nếu thế chấp, Lan giữ {asset} hoặc hai bên "
        f"thỏa thuận để một người thứ ba giữ {asset}."
    )


_REPAIR = (
    "Phân biệt việc giao tài sản khi xác lập với giao để xử lý. Theo Điều 309 BLDS 2015, "
    "bên cầm cố giao tài sản cho bên nhận cầm cố. Theo khoản 1 Điều 317 BLDS 2015, "
    "bên thế chấp không giao tài sản cho bên nhận thế chấp. Theo khoản 2, các bên có thể "
    "thỏa thuận giao cho người thứ ba giữ. Kiểm lại cả câu kết luận."
)
_BOTH = re.compile(
    r"\b(?:ca hai (?:bien phap|truong hop)(?: bao dam)?(?: nay)?|ca (?:cam co va the chap|the chap va cam co)) "
    r"(?:ca ben cam co va ben the chap )?(?:(?:deu )?(?:phai |khong phai |khong )?giao (?:tai san|xe) cho ben nhan bao dam|"
    r"(?:nguoi|ben) giao tai san la ben (?:cam co hoac ben the chap|the chap hoac ben cam co))\b"
)
_CONFLICT = re.compile(
    r"\b(?:ben the chap (?:deu |luon )?(?:phai |se |bat buoc phai )?(?:ban )?giao "
    r"(?:tai san(?: the chap)?|xe|o to) cho ben nhan the chap|"
    r"ben cam co khong (?:can |phai )?giao (?:tai san(?: cam co)?|xe|o to) cho ben nhan cam co|"
    r"ben the chap luon (?:tu )?giu tai san the chap|"
    r"tai san the chap luon do ben the chap giu|"
    r"cac ben khong (?:the|duoc) thoa thuan giao (?:tai san the chap cho nguoi thu ba giu|"
    r"cho nguoi thu ba giu tai san the chap))\b"
)
_EXCEPTION = re.compile(
    r"\b(?:xu ly|qua han|thu giu|thi hanh an|phat mai|sau khi|cham dut|giao lai|tra lai|"
    r"gia su|neu|khong dung|khong chinh xac|nhan dinh sai|la sai|khong phai la|khong phai (?:ben|ca)|bac bo|sai khi|"
    r"khong the noi|khong the ket luan|khong co nghia la|khong co chuyen)\b"
)


def delivery_conflict(question: str, answer: str) -> str | None:
    """Reject explicit role reversals in assertions, never infer from a 'giao' keyword."""
    q = normalize_for_search(question)
    if not re.search(r"\b(?:cam co|the chap)\b", q) or re.search(r"\b(?:blds 2005|xu ly tai san|phat mai)\b", q):
        return None
    for sentence in re.split(r"(?<=[.?!;])\s+|\n", answer):
        if "?" in sentence:
            continue
        text = normalize_for_search(sentence)
        if _EXCEPTION.search(text):
            continue
        if _BOTH.search(text) or _CONFLICT.search(text):
            return _REPAIR
    return None
