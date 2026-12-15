"""Evidence-backed civil relationship analyses with explicit control of facts and scope."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
import re

from VietLawAssist_Cloud_V2.backend.inheritance_ledger import parse_money_cell
from VietLawAssist_Cloud_V2.backend.qhpl_gift import gift_draft_issue
from VietLawAssist_Cloud_V2.backend.qhpl_loan import identify_goods_loan
from VietLawAssist_Cloud_V2.backend.qhpl_roles import (
    _MONEY, LimitedGuarantee, limited_guarantee, mistaken_transfer, paid_safekeeping, represented_sale,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search, normalize_nfc
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


@dataclass(frozen=True)
class QhplAssessment:
    answer: str | None
    guidance: str
    source_ids: tuple[str, ...]
    reason: str


@dataclass(frozen=True)
class _Case:
    reason: str
    provisions: tuple[int, ...]
    guidance: str
    answer: str


_OFFICIAL_CONTENT = {
    138: ("ca nhan phap nhan co the uy quyen", "xac lap thuc hien giao dich dan su"),
    139: ("phu hop voi pham vi dai dien lam phat sinh quyen nghia vu doi voi nguoi duoc dai dien",),
    141: ("chi duoc xac lap thuc hien giao dich dan su trong pham vi dai dien", "c noi dung uy quyen"),
    335: ("cam ket voi ben co quyen", "thuc hien nghia vu thay cho ben co nghia vu",
          "khi den thoi han thuc hien nghia vu"),
    336: ("cam ket bao lanh mot phan hoac toan bo nghia vu",
          "tien lai tren no goc tien phat tien boi thuong thiet hai", "tru truong hop co thoa thuan khac"),
    339: ("ben nhan bao lanh co quyen yeu cau ben bao lanh", "khi nghia vu chua den han",
          "bu tru nghia vu voi ben duoc bao lanh"),
    340: ("trong pham vi nghia vu bao lanh da thuc hien", "tru truong hop co thoa thuan khac"),
    579: ("2 nguoi duoc loi ve tai san ma khong co can cu phap luat lam cho nguoi khac bi thiet hai",
          "phai hoan tra khoan loi do cho nguoi bi thiet hai"),
    580: ("4 nguoi duoc loi ve tai san ma khong co can cu phap luat",
          "cho nguoi bi thiet hai bang hien vat hoac bang tien"),
    245: ("bat dong san chiu huong quyen", "nham phuc vu cho viec khai thac mot bat dong san khac"),
    254: ("khong co hoac khong du loi di ra duong cong cong", "loi di hop ly", "phai den bu",
          "tru truong hop co thoa thuan khac", "vi tri gioi han chieu dai chieu rong chieu cao"),
    401: ("1 hop dong duoc giao ket hop phap co hieu luc tu thoi diem giao ket",
          "tru truong hop co thoa thuan khac hoac luat lien quan co quy dinh khac",
          "2 tu thoi diem hop dong co hieu luc cac ben phai thuc hien quyen va nghia vu"),
    430: ("ben ban chuyen quyen so huu tai san cho ben mua", "ben mua tra tien cho ben ban"),
    439: ("tai san duoc giao khong dung chung loai", "2 yeu cau giao tai san dung chung loai va boi thuong thiet hai",
          "3 huy bo hop dong"),
    440: ("nghia vu thanh toan tien theo thoi han dia diem va muc tien",),
    463: ("ben cho vay giao tai san cho ben vay", "tai san cung loai theo dung so luong chat luong",
          "chi phai tra lai neu co thoa thuan hoac phap luat co quy dinh"),
    464: ("ben vay tro thanh chu so huu tai san vay ke tu thoi diem nhan tai san do",),
    465: ("giao tai san cho ben vay day du dung chat luong so luong vao thoi diem va dia diem da thoa thuan",),
    466: ("neu tai san la vat thi phai tra vat cung loai dung so luong chat luong",),
    457: ("chuyen quyen so huu cho ben duoc tang cho", "khong yeu cau den bu"),
    462: ("truoc hoac sau khi tang cho", "ben tang cho phai thanh toan nghia vu ma ben duoc tang cho da thuc hien",
          "co quyen doi lai tai san va yeu cau boi thuong thiet hai"),
    554: ("nhan tai san cua ben gui de bao quan", "tra lai chinh tai san do", "ben gui phai tra tien cong"),
    555: ("bao ngay cho ben giu biet tinh trang tai san", "tra du tien cong"),
    557: ("bao quan tai san theo dung thoa thuan", "theo dung tinh trang nhu khi nhan giu", "tru truong hop bat kha khang"),
    559: ("tra lai chinh tai san da nhan", "tra lai tai san dung thoi han"),
}
# The heading and requested dimensions belong to the user. Match facts before
# those requests so an example listed in the prompt cannot become a case fact.
_REQUEST = re.compile(r"(?i)(?<!\w)(?:hãy\s+)?(?:phân tích|xác định|trình bày|cho biết|chỉ ra|nêu)\b")
_AMOUNT = r"\d+(?:[.,]\d+)*(?:\s+(?:tỷ|tỉ|triệu|nghìn|ngàn))?\s*(?:đồng|VNĐ)"
_CURRENT_BLDS = re.compile(r"\b(?:blds|bo luat dan su)(?: nam)? 2015\b")
_EARLIER_DATE = re.compile(r"\b(?:19\d{2}|200\d|201[0-6])\b")


def _amount(text: str, label: str) -> str | None:
    match = re.search(rf"\b(?:{label})(?:\s+(?:là|mức|số tiền))*\s+(?P<amount>{_AMOUNT})(?!\w)", text, re.I)
    return match["amount"] if match else None


def _sections(nature: str, basis: str, parties: str, content: str, object_and_interests: str) -> str:
    return "\n\n".join((
        f"**{nature}**",
        f"**Căn cứ pháp lý** — {basis}.",
        f"**1. Chủ thể**\n{parties}",
        f"**2. Nội dung quyền và nghĩa vụ**\n{content}",
        f"**3. Khách thể và đối tượng**\n{object_and_interests}",
    ))


_SAFEKEEPING_CONFLICT = re.compile(
    r"(?<!khong phai )(?<!khong phai la )\b(?:hop dong vay|ben vay|vay tai san)\b"
    r"|\b(?:khong|chua|chang) (?:(?:phai|can|duoc|(?:bat )?buoc|co (?:nghia vu|trach nhiem))(?: phai)? )?tra lai chinh\b"
    r"|\bchi phai (?:tra|hoan tra|giao lai) (?!(?:lai )?chinh\b).{0,65}\bcung loai\b"
)


def _safekeeping(text: str, facts: str) -> _Case | None:
    deposit = paid_safekeeping(facts)
    confirmed = all(term in text for term in ("bao quan", "tra lai chinh")) and re.search(
        r"\b(?:da giao nhan|giao nhan hop le|da giao .{0,65} de bao quan|da nhan giu)\b", text,
    )
    if (
        not (confirmed or deposit)
        or _SAFEKEEPING_CONFLICT.search(text)
        or re.search(r"\b(?:sua chua|cam do|cam co|muon|van chuyen|cham tra|da lam (?:mat|hong))\b", text)
    ):
        return None
    actor = deposit or re.search(
        r"^(?P<sender>[^.!?;\d]{1,35}?)\s+thuê\s+(?P<keeper>[^.!?;\d]{1,75}?)\s+bảo quản\b", facts, re.I,
    )
    if actor:
        parties = f"- **Bên gửi** — {actor['sender']}.\n- **Bên giữ** — phía {actor['keeper']}."
    else:
        parties = "- **Bên gửi** — Người giao tài sản.\n- **Bên giữ** — Phía nhận để bảo quản."
    if re.search(r"\b(?:ho kinh doanh|cua hang|dai ly|co so)\b", text):
        parties += ("\nCần xác định cá nhân hoặc tổ chức đứng tên giao kết và tư cách đại diện, "
                    "nếu có. Tên cơ sở không tự xác lập tư cách pháp nhân.")
    fee = _amount(facts, "tiền công|tiền giữ")
    free = bool(re.search(r"\b(?:khong (?:phai )?tra tien cong|khong lay tien cong|gui giu mien phi)\b", text))
    if free and fee:
        return None
    payment = (
        f"Bên gửi có nghĩa vụ trả {fee} theo thỏa thuận, tương ứng với quyền nhận tiền công của bên giữ."
        if fee else
        "Bên gửi trả tiền công theo giá đã thỏa thuận, tương ứng với quyền nhận tiền công của bên giữ."
        if deposit and not free else
        ("Hai bên đã xác định việc gửi giữ miễn tiền công." if free else
         "Nếu việc gửi giữ có tiền công, bên gửi trả đủ theo thỏa thuận và bên giữ có quyền nhận khoản tiền đó.")
    )
    property_ref = re.search(r"\btrả lại chính\s+(?P<asset>[^.!?,;\n]{2,65}?)(?=\s+(?:vào|cuối|khi|đúng hạn)\b|[.!?,;\n]|$)", facts, re.I)
    property_ref = property_ref or deposit
    specific = f" ({property_ref['asset'].strip()})" if property_ref else ""
    duration = re.search(r"\b(?:trong|gửi giữ)\s+((?:\d+|một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười)"
                         r"\s+(?:giờ|ngày|tuần|tháng|năm))\b", facts, re.I)
    agreed_duration = f" trong {duration[1]}" if duration else ""
    liability = "Nếu làm mất hoặc hư hỏng tài sản, bên giữ phải bồi thường, trừ trường hợp bất khả kháng."
    if re.search(r"\b(?:chua co hanh vi vi pham|chua xay ra vi pham|chua vi pham)\b", text):
        liability += " Chưa có hành vi vi phạm theo đề nên chưa phát sinh nghĩa vụ bồi thường."
    answer = _sections(
        "Quan hệ dân sự phát sinh từ hợp đồng gửi giữ tài sản",
        "Điều 554, Điều 555, Điều 557 và Điều 559 BLDS 2015",
        parties,
        f"- Bên gửi có quyền yêu cầu bảo quản theo thỏa thuận{agreed_duration} và nhận lại chính tài sản đúng hạn, "
        "đúng tình trạng khi gửi. Bên giữ có các nghĩa vụ tương ứng.\n"
        "- Bên gửi có nghĩa vụ thông báo tình trạng và cách bảo quản thích hợp khi giao tài sản. "
        f"{payment}\n- {liability}",
        f"Tài sản được giao bảo quản và hoàn trả là chính vật đã nhận{specific}. Khách thể đối với bên gửi "
        "là lợi ích được bảo quản tài sản an toàn và nhận lại đúng hạn. "
        + ("Nếu có tiền công, khách thể của bên giữ gồm lợi ích nhận khoản tiền theo thỏa thuận." if not free else
           "Hai bên thỏa thuận việc bảo quản và hoàn trả theo điều kiện gửi giữ miễn công."),
    )
    if deposit:
        answer = (f"**Sự kiện pháp lý** — Các bên thỏa thuận gửi giữ và {deposit['sender']} "
                  f"đã giao {deposit['asset']} cho bên nhận giữ.\n\n" + answer)
    return _Case("safekeeping", (554, 555, 557, 559),
                 "Xác định người giao là bên gửi và phía nhận bảo quản là bên giữ. Ghép bảo quản, hoàn trả, tiền công "
                 "thành các cặp quyền và nghĩa vụ. Đối chiếu Điều 554, 555, 557 và 559 BLDS 2015. Giữ riêng "
                 "chủ thể pháp lý đứng tên và tên gọi hộ kinh doanh khi dữ kiện còn thiếu.", answer)


def _passage(text: str, facts: str) -> _Case | None:
    if (
        not all(term in text for term in ("loi di", "vay boc", "duong cong cong", "thoa thuan hop le"))
        or not re.search(r"\bkhong (?:co|du) loi (?:di |ra )?\b", text)
        or re.search(r"\b(?:chia (?:thanh )?nhieu phan|tranh chap|chua thoa thuan|khong thoa thuan)\b", text)
    ):
        return None
    inner = re.search(r"\b(?i:thửa(?:\s+đất)?)\s+(?P<parcel>[A-Z0-9][A-Z0-9-]{0,12})\s+(?:(?i:đang)\s+)?(?i:bị vây bọc)", facts)
    outer = re.search(r"\b(?i:(?:mở|dành)\s+lối(?:\s+đi)?\s+qua(?:\s+thửa(?:\s+đất)?)?)\s+(?P<parcel>[A-Z0-9][A-Z0-9-]{0,12})(?![\w-])", facts)
    a = "chủ bất động sản bị vây bọc"
    b = "chủ bất động sản có lối đi qua"
    land = "bất động sản liền kề chịu hưởng quyền"
    if inner and outer:
        if inner["parcel"] == outer["parcel"]:
            return None
        liable = re.escape(normalize_for_search(outer["parcel"]))
        if re.search(rf"\bchu(?: thua(?: dat)?)? {liable} (?:phai |co nghia vu |se )?den bu\b", text):
            return None
        a, b = f"chủ {inner['parcel']}", f"chủ {outer['parcel']}"
        land = f"thửa {outer['parcel']}"
    fee = _amount(facts, "đền bù|bồi hoàn")
    waived = bool(re.search(r"\b(?:khong den bu|mien den bu)\b", text))
    if waived and fee:
        return None
    capital_a = a[0].upper() + a[1:]
    capital_b = b[0].upper() + b[1:]
    if waived:
        compensation = f"Thỏa thuận xác định {a} không đền bù cho {b}. Khoản 1 Điều 254 cho phép các bên thỏa thuận khác về đền bù."
    else:
        amount = f" {fee}" if fee else " theo thỏa thuận"
        compensation = (f"{capital_a} có nghĩa vụ đền bù"
                        f"{amount} cho {b}. {capital_b} có quyền nhận khoản đền bù đó.")
    answer = _sections(
        "Quan hệ dân sự về quyền có lối đi qua bất động sản liền kề",
        "Điều 245 và khoản 1, khoản 2 Điều 254 BLDS 2015",
        f"- **Bên hưởng quyền** — {a}.\n- **Bên chịu hưởng quyền** — {b}.",
        f"- {capital_a} được đi qua phần đất đã thỏa thuận để ra đường công cộng. "
        f"{capital_b} phải dành lối đi đúng thỏa thuận và có quyền yêu cầu sử dụng đúng vị trí, phạm vi.\n"
        f"- {compensation}\n"
        "- Các bên thực hiện theo vị trí và giới hạn lối đi đã thống nhất, bảo đảm thuận tiện và giảm thiệt hại cho thửa chịu hưởng quyền.",
        f"Phần diện tích làm lối đi trên {land} là đối tượng vật chất. Khách thể của bên hưởng quyền là lợi ích có đường ra công cộng "
        "và khai thác bất động sản. Khách thể của bên chịu hưởng quyền gồm lợi ích hạn chế ảnh hưởng tới đất của mình"
        + ("." if waived else " và nhận khoản đền bù.")
        + " Quyền đi qua được thực hiện trên phần đất đã thỏa thuận và quyền sử dụng đất của bên chịu hưởng quyền được giữ nguyên.",
    )
    return _Case("adjacent_passage", (254, 245),
                 "Tách chủ thửa hưởng quyền và chủ thửa chịu hưởng quyền. Khoản 1 Điều 254 BLDS 2015 đặt nghĩa vụ "
                 "đền bù cho bên hưởng quyền, có ngoại lệ nếu các bên thỏa thuận khác. Tách phần đất làm lối và lợi ích đi lại.", answer)


_BOUGHT_ASSET = re.compile(
    r"\b(?:mua|đặt mua)\s+(?:từ\s+|của\s+)?[^0-9.!?,;\n]{0,55}?"
    r"(?P<count>\d+)\s+(?P<asset>[^.!?,;\n]{2,60}?)(?=\s+(?:để|cho|với|theo)\b|[.!?,;\n]|$)", re.I,
)
_SALE_PARTIES = re.compile(
    r"^(?P<buyer>[^0-9.!?,;\n]{1,65}?)\s+(?i:mua|đặt mua)\s+(?i:của|từ)\s+"
    r"(?P<seller>[^0-9.!?,;\n]{1,65}?)\s+\d+\s",
)
_DELIVERED_ASSET = re.compile(
    r"\bđã\s+giao\s+(?P<count>\d+)\s+(?P<asset>[^.!?,;\n]{2,60}?)(?=\s+(?:thay|cho|để|theo)\b|[.!?,;\n]|$)", re.I,
)


_SELLER_PROMISE = re.compile(
    r"^(?P<seller>[^0-9.!?,;\n]{1,55}?)\s+(?:cam kết|thỏa thuận|đồng ý)\s+bán\s+(?:đúng\s+)?"
    r"(?P<count>\d+)\s+(?P<asset>[^.!?,;\n]{2,60}?)\s+cho\s+(?P<buyer>[^.!?,;\n]{1,55})(?=[.!?,;\n]|$)", re.I,
)
_CONTRASTED_DELIVERY = re.compile(
    r"\b(?P<actor>[^0-9.!?,;\n]{1,55}?)\s+(?:đã\s+)?giao\s+đủ\s+(?P<count>\d+)\s+"
    r"(?P<unit>\w+)\s+nhưng\s+(?:lại\s+)?là\s+(?P<asset>[^.!?,;\n]{2,60})(?=[.!?,;\n]|$)", re.I,
)


def _different_delivery(facts: str) -> tuple[re.Match[str], re.Match[str]] | None:
    """Require both matching quantities and explicit contrast, even if the noun is elided."""
    offer = _SELLER_PROMISE.search(facts)
    delivery = _CONTRASTED_DELIVERY.search(facts)
    if not offer or not delivery or delivery["count"] != offer["count"]:
        return None
    if normalize_for_search(delivery["actor"]) not in {normalize_for_search(offer["seller"]), "ben ban", "nguoi ban"}:
        return None
    unit, _, asset = normalize_for_search(offer["asset"]).partition(" ")
    substitute = normalize_for_search(delivery["asset"])
    if normalize_for_search(delivery["unit"]) != unit or not asset:
        return None
    if asset == substitute or asset.endswith(" " + substitute) or substitute.endswith(" " + asset):
        return None
    return offer, delivery


def _wrong_kind(text: str, facts: str) -> _Case | None:
    if (
        not all(term in text for term in ("mua", "chung loai", "hop dong"))
        or re.search(r"\b(?:da (?:co )?thoa thuan thay the|nhieu chung loai|da huy bo hop dong|vo hieu|"
                     r"chua co hieu luc|khong co hieu luc|cho rang|tranh cai|tranh chap|khong muon|"
                     r"(?:da dong y|chap nhan) thay the|chua giao|khong giao|khong cam ket)\b", text)
    ):
        return None
    valid = re.search(r"\b(?:hop dong(?: dan su| mua ban)? co hieu luc|giao dich hop le)\b", text)
    insist = re.search(r"\b(?:muon|co quyen|yeu cau) (?:yeu cau )?giao (?:tai san )?dung chung loai\b", text)
    contrasted = _different_delivery(facts)
    if contrasted:
        if not (
            re.search(r"\b(?:ben|nguoi) mua (?:khong dong y|tu choi) thay the\b", text)
            and re.search(r"\b(?:muon|yeu cau) tiep tuc (?:thuc hien )?hop dong\b", text)
        ):
            return None
        agreed, given = contrasted
    else:
        if not (valid and insist and "da giao" in text):
            return None
        agreed, given = _BOUGHT_ASSET.search(facts), _DELIVERED_ASSET.search(facts)
    explicit_kind_error = re.search(r"\b(?:da giao|giao) (?:tai san )?(?:sai|khong dung) chung loai\b", text)
    stated_mismatch = (
        agreed is not None and given is not None and agreed["count"] == given["count"]
        and normalize_for_search(agreed["asset"]) != normalize_for_search(given["asset"])
        and re.search(r"\b(?:chua|khong) (?:co )?thoa thuan thay the\b", text)
    )
    if not (contrasted or stated_mismatch or explicit_kind_error):
        return None
    contract_asset = f"{agreed['count']} {agreed['asset'].strip()}" if agreed is not None else "tài sản đúng chủng loại đã thỏa thuận"
    delivered = f"Bên bán đã giao {given['count']} {given['asset'].strip()}." if given is not None else "Bên bán đã giao tài sản sai chủng loại."
    substitute = f"{given['count']} {given['asset'].strip()}" if given is not None else "tài sản giao sai"
    if contrasted:
        seller, delivery = contrasted
        substitute = f'{delivery["count"]} {delivery["unit"]} loại {delivery["asset"].strip()}'
        delivered = f"Bên bán giao đủ số lượng nhưng sai chủng loại ({delivery['asset'].strip()})."
        parties = f"- **Bên mua** — {seller['buyer']}.\n- **Bên bán** — {seller['seller']}."
    elif actors := _SALE_PARTIES.search(facts):
        parties = f"- **Bên mua** — {actors['buyer']}.\n- **Bên bán** — {actors['seller']}."
    else:
        parties = ("- **Bên mua** — Chủ thể giao kết để nhận tài sản và thanh toán.\n"
                   "- **Bên bán** — Chủ thể giao kết để giao tài sản và nhận tiền.")
    if re.search(r"\b(?:to chuc|co so kinh doanh|hoi|dai ly|cua hang)\b", text):
        parties += ("\nTên gọi của tổ chức hoặc cơ sở kinh doanh chưa đủ để khẳng định tư cách pháp nhân "
                    "hay xác định người đại diện.")
    if not valid:
        parties += "\nCác quyền và nghĩa vụ dưới đây áp dụng nếu hợp đồng có hiệu lực."
    answer = _sections(
        "Quan hệ mua bán tài sản khi đã giao sai chủng loại",
        "Điều 430, khoản 2 Điều 439 và Điều 440 BLDS 2015",
        parties,
        f"- Bên mua có quyền nhận {contract_asset}, tương ứng với nghĩa vụ giao đúng tài sản và chuyển quyền sở hữu của bên bán.\n"
        "- Bên mua có nghĩa vụ thanh toán đúng giá, thời hạn và địa điểm theo hợp đồng, tương ứng với quyền nhận tiền của bên bán.\n"
        f"- {delivered} Bên mua có quyền từ chối nhận {substitute} thay cho tài sản đã thỏa thuận. "
        "Theo khoản 2 Điều 439, bên mua được yêu cầu giao đúng chủng loại để tiếp tục thực hiện hợp đồng "
        "và có thể yêu cầu bồi thường nếu đủ căn cứ. Bên bán vẫn phải thực hiện nghĩa vụ giao đúng chủng loại.",
        f"Đối tượng mua bán là {contract_asset}. Khách thể của bên mua là lợi ích nhận quyền sở hữu và sử dụng tài sản "
        "đúng mục đích đã giao kết. Khách thể của bên bán là nhận tiền. Yêu cầu hiện tại nhằm bảo đảm lợi ích nhận đúng tài sản.",
    )
    return _Case("nonconforming_kind", (439, 430, 440),
                 "Tách nghĩa vụ giao đúng chủng loại và nghĩa vụ trả giá theo hợp đồng. Kiểm tra khoản 2 Điều 439 BLDS "
                 "2015 cho yêu cầu tiếp tục thực hiện, và điều kiện riêng tại khoản 3 cho quyền hủy bỏ. Đừng lấy vật giao sai "
                 "làm đối tượng đã thỏa thuận hoặc suy tư cách pháp nhân từ tên loại hình.", answer)


def _gift(text: str, facts: str) -> _Case | None:
    if (
        not re.search(r"\btang\b.{0,115}\bdieu kien\b", text)
        or not re.search(r"\b(?:dieu kien (?:nay )?|cong viec |nghia vu )hop phap\b", text)
        or re.search(r"\b(?:khong hop phap|khong the chung minh|chua ro|cho rang|tranh chap|vo hieu)\b", text)
        or re.search(r"\b(?:di tang|di chuc|chua den han|chua het han|gia han|vi pham dieu cam|bi luat cam|trai dao duc xa hoi)\b", text)
    ):
        return None
    after = bool(re.search(r"\bsau khi (?:nhan|tang cho|duoc tang cho)\b", text))
    before = bool(re.search(r"\btruoc khi (?:nhan|tang cho|duoc tang cho)\b", text))
    if after == before:
        return None
    parties = ("- **Bên tặng cho** — Người chuyển giao tài sản của mình và quyền sở hữu cho bên nhận, không yêu cầu đền bù. Điều kiện kèm theo không phải là giá mua tài sản.\n"
               "- **Bên được tặng cho** — Người đồng ý nhận tài sản và thực hiện điều kiện.")
    asset = re.search(r"\btặng\s+(?!cho\b)(?P<asset>[^.!?,;\n]{2,60}?)(?=\s+(?:thuộc sở hữu|cho|với điều kiện)\b)", facts, re.I)
    asset_wording = asset["asset"] if asset else "vật các bên thỏa thuận chuyển giao"
    task = re.search(r"\bsau khi nhận\s+phải\s+(?P<action>[^.!?,;\n]{2,120})", facts, re.I)
    performance = task["action"] if task else "thực hiện công việc đã thỏa thuận"
    lawful_condition = (
        "- Khoản 1 Điều 462 cho phép đặt nghĩa vụ trước hoặc sau khi tặng cho nếu điều kiện "
        "không vi phạm điều cấm của luật, không trái đạo đức xã hội. Đề xác nhận điều kiện hợp pháp "
        "nên có căn cứ xét nghĩa vụ theo thời điểm đã thỏa thuận.\n"
    )
    object_and_interests = (
        f"Tài sản tặng cho là {asset_wording}. Lợi ích của bên được tặng là nhận quyền sở hữu tài sản. "
        "Lợi ích mà bên tặng hướng đến gồm việc nghĩa vụ đã thỏa thuận được thực hiện."
    )
    if after and re.search(r"\b(?:da giao|da nhan tai san)\b", text) and re.search(
        r"\b(?:den han|het han|qua han)\b.{0,66}\b(?:chua|khong) thuc hien\b", text,
    ):
        answer = _sections(
            "Quan hệ tặng cho tài sản kèm điều kiện thực hiện sau khi nhận tài sản",
            "Điều 457, khoản 1 và khoản 3 Điều 462 BLDS 2015",
            parties,
            lawful_condition + "- Bên tặng cho đã giao tài sản theo hợp đồng và có quyền yêu cầu bên nhận thực hiện điều kiện đã cam kết.\n"
            f"- Bên được tặng có quyền nhận tài sản, đồng thời có nghĩa vụ {performance} sau khi nhận.\n"
            "- Đã đến hạn mà bên được tặng chưa thực hiện. Bên tặng cho có quyền đòi lại tài sản và yêu cầu bồi thường "
            "thiệt hại nếu đủ căn cứ. Đề chưa xác định giá trị thiệt hại. Việc đòi lại tài sản là quyền của bên tặng cho.",
            object_and_interests,
        )
        return _Case("gift_after_condition", (462, 457),
                     "Áp dụng khoản 3 Điều 462 BLDS 2015 nếu bên được tặng đã nhận tài sản mà không thực hiện điều kiện "
                     "sau khi tặng cho. Nêu quyền đòi lại tài sản và bồi thường nếu đủ căn cứ. Giữ phạm vi giữa hai bên.", answer)
    if before and re.search(r"\bda (?:hoan thanh|thuc hien xong) nghia vu\b", text) and re.search(
        r"\b(?:khong|chua) giao tai san\b", text,
    ):
        answer = _sections(
            "Quan hệ tặng cho tài sản kèm điều kiện đã hoàn thành trước khi giao tài sản",
            "Điều 457, khoản 1 và khoản 2 Điều 462 BLDS 2015",
            parties,
            lawful_condition + "- Bên được tặng cho đã hoàn thành nghĩa vụ phải thực hiện trước khi tặng cho.\n"
            "- Khi bên tặng cho không giao tài sản, khoản 2 Điều 462 buộc bên tặng cho thanh toán nghĩa vụ mà "
            "bên được tặng cho đã thực hiện. Bên được tặng cho có quyền yêu cầu khoản thanh toán tương ứng. "
            "Khoản 2 không quy định việc đồng thời buộc giao tài sản và thanh toán nghĩa vụ.\n"
            "- Cần phân biệt với khoản 3 Điều 462 BLDS 2015. Nếu bên nhận không thực hiện nghĩa vụ "
            "phải làm sau khi tặng cho, bên tặng có quyền yêu cầu hoàn trả tài sản và bồi thường thiệt hại. "
            "Ở đây bên tặng chưa giao tài sản, còn bên nhận đã làm xong việc nên không áp dụng khoản 3.",
            object_and_interests + " Trong tình huống này, lợi ích thực tế cần bảo đảm cho bên được tặng là được thanh toán nghĩa vụ đã thực hiện.",
        )
        return _Case("gift_before_condition", (462, 457),
                     "Đối chiếu khoản 2 Điều 462 BLDS 2015 khi bên được tặng đã hoàn thành điều kiện trước khi tặng "
                     "nhưng chưa được giao tài sản. Xác định quyền yêu cầu thanh toán nghĩa vụ đã thực hiện.", answer)
    return None



_PERSON_NAME = r"[A-ZÀ-ỸĐ][^\W\d_]*(?: [A-ZÀ-ỸĐ][^\W\d_]*){0,2}"
_SALE_SIGNING = re.compile(
    r"\bký(?: kết)? hợp đồng mua bán(?: tài sản)?(?: và hợp đồng)? có hiệu lực ngay"
    r"(?: khi ký| từ lúc ký)?(?=[.,;!?]|\s*$)", re.I,
)
_SALE_ROLES = re.compile(
    rf"(?P<seller>{_PERSON_NAME}) (?i:bán) (?P<asset>[^.,;!?\n]{{2,90}}?)"
    rf"(?: (?i:thuộc sở hữu của mình))? (?i:cho) (?P<buyer>{_PERSON_NAME})"
    rf" (?i:với giá|giá) (?P<amount>{_AMOUNT})(?=[.,;!?\s]|$)"
)
_SALE_DATE = r"\d{1,2}/\d{1,2}(?:/\d{4})?"
_SALE_DUE = re.compile(
    rf"\b(?:hẹn|thỏa thuận) giao (?!và\b)[^.!?;,\n]{{2,70}}? và (?:thanh toán|trả tiền)"
    rf"(?: vào)?(?: cùng)? ngày (?P<due>{_SALE_DATE})(?![\d/])",
    re.I,
)
_SALE_SCOPE_EXCLUSIONS = re.compile(
    r"\b(?:du dinh|se ky|chua ky|khong ky|khong hop phap|vo hieu|chua co hieu luc|"
    r"cham tra|khong tra tien|khong thanh toan|khong giao|tu choi giao|giao sai|"
    r"tra lai|tra gop|tranh chap|uy quyen|dat coc|co dieu kien|"
    r"bat dong san|nha o|quyen su dung dat|so huu chung)\b"
)


def _ordinary_sale(text: str, facts: str) -> _Case | None:
    if _SALE_SCOPE_EXCLUSIONS.search(text):
        return None
    signing = _SALE_SIGNING.search(facts)
    if not signing:
        return None
    contract = _SALE_ROLES.search(facts, signing.end())
    if not contract:
        return None
    seller, buyer, asset, price = (contract[key] for key in ("seller", "buyer", "asset", "amount"))
    names = re.escape(seller) + r"\s+và\s+" + re.escape(buyer)
    reversed_names = re.escape(buyer) + r"\s+và\s+" + re.escape(seller)
    signature_context = facts[:signing.start()]
    if seller == buyer or not re.search(rf"\b(?:{names}|{reversed_names})\b", signature_context, re.I):
        return None
    date = re.findall(rf"\bngày\s+({_SALE_DATE})(?![\d/])", signature_context, re.I)
    if len(date) > 1:
        return None
    signed_at = f" ngày {date[0]}" if date else ""
    due = _SALE_DUE.search(facts, contract.end())
    if not due and re.search(r"\b(?:hen|thoa thuan) giao\b", text):
        return None
    deadline = f"đúng ngày {due['due']}" if due else "theo thỏa thuận"
    transfer = (
        f"- **{seller}** có quyền yêu cầu {buyer} trả đủ {price} {deadline}. "
        f"{seller} có nghĩa vụ giao {asset} {deadline} và chuyển quyền sở hữu tài sản cho {buyer}.\n"
        f"- **{buyer}** có quyền yêu cầu {seller} giao {asset} {deadline} và chuyển quyền sở hữu tài sản. "
        f"{buyer} có nghĩa vụ trả đủ {price} cho {seller} {deadline}."
    )
    event = (
        f"**Sự kiện pháp lý** — {seller} và {buyer} ký hợp đồng mua bán{signed_at}. "
        "Theo khoản 1 Điều 401 BLDS 2015 và dữ kiện về hiệu lực ngay khi ký, quyền và nghĩa vụ "
        "theo hợp đồng phát sinh từ thời điểm đó."
    )
    if due:
        event += f" Ngày {due['due']} là thời hạn hai bên thỏa thuận giao tài sản và thanh toán."
    return _Case(
        "ordinary_sale", (401, 430),
        "Xác định thời điểm hợp đồng có hiệu lực, thời hạn thực hiện đã thỏa thuận, "
        "hai chủ thể và lợi ích tài sản mà họ hướng đến.",
        event + "\n\n" + _sections(
            "Quan hệ pháp luật dân sự về mua bán tài sản",
            "Khoản 1 Điều 401 và Điều 430 BLDS 2015",
            f"- **Bên bán** — {seller}.\n- **Bên mua** — {buyer}.",
            transfer,
            f"Khách thể là lợi ích tài sản mà hai bên hướng tới. {buyer} hướng đến việc nhận "
            f"quyền sở hữu đối với {asset} và {seller} hướng đến việc nhận {price}.",
        ),
    )


def _loan_case(question: str) -> _Case | None:
    loan = identify_goods_loan(question)
    if loan is None or loan.repayment is None:
        return None
    interest = {
        "free": "Theo thỏa thuận, khoản vay không tính lãi trong hạn.",
        "no_agreement": (
            "Hai bên không có thỏa thuận về lãi. Với dữ kiện đề nêu, chưa có căn cứ tính lãi trong hạn. "
            "Điều 463 vẫn áp dụng nếu pháp luật có quy định về lãi."
        ),
        "agreed": f"{loan.borrower} có nghĩa vụ trả lãi theo thỏa thuận hợp pháp.",
        None: "Lãi chỉ phát sinh nếu có thỏa thuận hoặc pháp luật có quy định.",
    }[loan.interest]
    term = (
        f"Thời hạn vay theo thỏa thuận là {loan.duration}. "
        if loan.duration and not loan.repayment.relative_duration else ""
    )
    repayment = (
        f"{loan.borrower} có nghĩa vụ trả đủ {loan.asset} và đã hoàn trả đúng hạn theo dữ kiện."
        if loan.repayment.performed
        else f"{loan.borrower} có nghĩa vụ trả đủ {loan.asset} {loan.repayment.due} theo thỏa thuận."
    )
    demand = (
        f" Yêu cầu đơn phương của {loan.lender} về việc nhận chính vật đã giao "
        "không làm thay đổi nội dung hoàn trả đã thỏa thuận."
        if loan.unilateral_demand else ""
    )
    return _Case(
        "loan_goods",
        (463, 464, 465, 466),
        "Đối chiếu quyền sở hữu khi nhận vật, nghĩa vụ giao theo thỏa thuận và nghĩa vụ hoàn trả vật tương đương.",
        _sections(
            "Quan hệ dân sự phát sinh từ hợp đồng vay tài sản là vật",
            "Điều 463, Điều 464, khoản 1 Điều 465 và khoản 1 Điều 466 BLDS 2015",
            f"- **Bên cho vay** — {loan.lender}.\n- **Bên vay** — {loan.borrower}.",
            f"- {loan.lender} có nghĩa vụ giao đủ vật, đúng số lượng, chất lượng, thời điểm và địa điểm đã thỏa thuận. "
            f"{loan.borrower} có quyền nhận đúng vật vay và trở thành chủ sở hữu từ khi nhận tài sản.\n"
            f"- {loan.lender} có quyền yêu cầu {loan.borrower} trả vật cùng loại, đúng số lượng và chất lượng. "
            f"{term}{repayment}{demand} {interest}",
            f"Vật vay là {loan.asset}. {loan.borrower} hướng đến lợi ích sử dụng, định đoạt vật vay "
            f"theo quyền sở hữu. {loan.lender} hướng đến lợi ích nhận lại vật cùng loại theo thỏa thuận.",
        ),
    )


def _mistaken_transfer(_text: str, facts: str) -> _Case | None:
    transfer = mistaken_transfer(facts)
    if transfer is None:
        return None
    sender, recipient, amount = transfer.sender, transfer.recipient, transfer.amount
    return _Case(
        "mistaken_transfer", (579, 580),
        f"{sender} chuyển nhầm còn {recipient} nhận. Xác định người bị thiệt hại và nghĩa vụ hoàn trả. "
        "Không suy tư cách pháp nhân từ tên nhóm hoặc tên quỹ.",
        f"**Sự kiện pháp lý** — {sender} chuyển nhầm {amount} và {recipient} nhận khoản tiền không có căn cứ hưởng.\n\n"
        + _sections(
            "Quan hệ nghĩa vụ hoàn trả khoản lợi về tài sản không có căn cứ pháp luật",
            "Khoản 2 Điều 579 và khoản 4 Điều 580 BLDS 2015",
            f"- **Bên có quyền** — Người bị thiệt hại do khoản tiền bị chuyển nhầm. Cần xác định chủ thể "
            f"có quyền đối với khoản tiền của phía {sender} và người đại diện nếu có.\n"
            f"- **Bên có nghĩa vụ** — {recipient}, người nhận khoản tiền.",
            f"- Người bị thiệt hại có quyền yêu cầu hoàn trả {amount}. {recipient} có nghĩa vụ hoàn trả khoản lợi "
            "tương ứng bằng tiền. Nghĩa vụ phát sinh theo luật dù hai bên không có hợp đồng.",
            f"Khoản tiền chuyển nhầm là {amount}. Khách thể là lợi ích tài sản được khôi phục cho người bị thiệt hại.",
        ),
    )


def _represented_sale(_text: str, facts: str) -> _Case | None:
    sale = represented_sale(facts)
    if sale is None:
        return None
    principal, actor, asset, seller = sale.principal, sale.representative, sale.asset, sale.seller
    return _Case(
        "represented_sale", (138, 139, 141, 430),
        f"Phân biệt {actor} trực tiếp giao kết nhân danh {principal} với chủ thể của hợp đồng. "
        f"Áp dụng đúng phạm vi đại diện và nghĩa vụ mua bán. Duy trì vai trò này trong kết luận.",
        _sections(
            "Quan hệ mua bán được xác lập thông qua người đại diện theo ủy quyền",
            "Khoản 1 Điều 138, khoản 1 Điều 139, điểm c khoản 1 Điều 141 và Điều 430 BLDS 2015",
            f"- **Bên mua** — {principal}, người được đại diện.\n"
            f"- **Bên bán** — Chủ thể đứng tên bán tại {seller}.\n"
            f"- {actor} trực tiếp giao kết đúng phạm vi ủy quyền, nhân danh {principal}. Hợp đồng phát sinh "
            f"quyền, nghĩa vụ mua bán đối với {principal} và bên bán.",
            f"- Bên bán có quyền nhận giá mua và nghĩa vụ giao {asset}, chuyển quyền sở hữu theo hợp đồng.\n"
            f"- {principal} có quyền nhận tài sản và nghĩa vụ thanh toán giá mua theo thỏa thuận. "
            f"Việc {actor} trực tiếp ký không chuyển quyền sở hữu hoặc nghĩa vụ trả giá sang cá nhân {actor}.",
            f"Đối tượng mua bán là {asset}. Khách thể của {principal} là lợi ích nhận quyền sở hữu và sử dụng "
            "tài sản. Khách thể của bên bán là lợi ích nhận giá mua.",
        ),
    )


def _limited_guarantee(_text: str, facts: str) -> _Case | None:
    loan = limited_guarantee(facts)
    if loan is None:
        return None
    borrower, lender, guarantor, cap = loan.borrower, loan.lender, loan.guarantor, loan.cap
    principal = (f"Tiền vay theo đề là {loan.principal}." if loan.principal
                 else "Đề chưa nêu số tiền vay gốc.")
    return _Case(
        "limited_guarantee", (335, 336, 339, 340, 463),
        "Tách khoản vay với cam kết bảo lãnh. Giữ riêng số tiền vay và giới hạn bảo lãnh. "
        "Phân biệt quyền yêu cầu thực hiện bảo lãnh với quyền hoàn trả phần đã trả thay.",
        _sections(
            "Quan hệ vay tài sản và quan hệ bảo lãnh trong phạm vi đã cam kết",
            "Điều 463, khoản 1 Điều 335, khoản 1 Điều 336 và Điều 340 BLDS 2015",
            f"- **Quan hệ vay** — {borrower} là bên vay và {lender} là bên cho vay. {principal}\n"
            f"- **Quan hệ bảo lãnh** — {guarantor} bảo lãnh cho {borrower} trước {lender}, bên nhận bảo lãnh. "
            f"Cam kết giới hạn ở {cap}.",
            f"- {borrower} phải trả nợ cho {lender} khi đến hạn theo hợp đồng vay.\n"
            f"- Theo khoản 2 Điều 339 BLDS 2015, {lender} không được yêu cầu {guarantor} trả thay "
            f"khi nghĩa vụ của {borrower} chưa đến hạn.\n"
            f"- Theo khoản 1 Điều 339 BLDS 2015, nếu đến hạn mà {borrower} không trả, {lender} có quyền "
            f"yêu cầu {guarantor} thực hiện bảo lãnh đối với phần nghĩa vụ còn phải thực hiện, trong giới hạn {cap}.\n"
            f"- Sau khi trả thay, {guarantor} có quyền yêu cầu {borrower} hoàn trả trong phạm vi đã thực hiện "
            "nghĩa vụ bảo lãnh, trừ trường hợp có thỏa thuận khác.",
            "Khách thể của quan hệ vay là lợi ích sử dụng và thu hồi khoản tiền vay. Khách thể của quan hệ "
            "bảo lãnh là lợi ích bảo đảm thanh toán nghĩa vụ vay trong phạm vi cam kết.",
        ),
    )


def _question_facts(question: str) -> str:
    norm = normalize_nfc(question)
    request = _REQUEST.search(norm)
    # A standalone question may begin with an interrogative or a request to separate two relationships.
    inquiry = re.search(
        r"(?i)(?<=[.!?])\s+(?:(?:ai|chủ thể nào)\s+là|tách\s+(?:hai|các)\s+quan hệ)\b", norm,
    )
    boundaries = [match.start() for match in (request, inquiry) if match is not None]
    return norm[:min(boundaries)].strip() if boundaries else norm


def _case(question: str) -> _Case | None:
    parsed = parse_legal_query(question, mode=ArchetypeMode.QHPL_STRUCTURE)
    if (
        parsed.historical_laws or parsed.out_of_corpus_law_mentioned
        or set(parsed.mentioned_laws) - {"BLDS2015"}
        or _EARLIER_DATE.search(_CURRENT_BLDS.sub("", parsed.normalized_ascii))
    ):
        return None
    norm = normalize_nfc(question)
    facts = _question_facts(norm)
    if not facts:
        return None
    text = normalize_for_search(facts)
    matches = [case for matcher in (
        _safekeeping, _passage, _wrong_kind, _gift, _ordinary_sale,
        _mistaken_transfer, _represented_sale, _limited_guarantee,
    )
               if (case := matcher(text, facts)) is not None]
    if (loan := _loan_case(norm)) is not None:
        matches.append(loan)
    if len(matches) != 1:
        return None
    selected = matches[0]
    if any(citation.article_number not in selected.provisions
           for citation in parsed.citations):
        return None
    return selected


def qhpl_article_ids(question: str) -> tuple[str, ...]:
    """Propose article IDs for this relationship, leaving relevance validation to retrieval."""
    case = _case(question)
    return tuple(f"BLDS2015_D{n}" for n in case.provisions) if case else ()


def _supports(doc: RetrievedDoc, article: int) -> bool:
    if (
        doc.doc_type != "article" or doc.doc_id != f"BLDS2015_D{article}" or doc.law_code != "BLDS2015"
        or doc.article_number != article or not doc.is_active
        or doc.verification_status != "verified_official" or doc.effective_date != "2017-01-01"
    ):
        return False
    normalized = normalize_for_search(doc.content)
    return all(fragment in normalized for fragment in _OFFICIAL_CONTENT[article])


def inspect_qhpl(question: str, evidence: Sequence[RetrievedDoc]) -> QhplAssessment | None:
    """Assess a supported case using the exact verified articles passed by the app."""
    case = _case(question)
    if case is None:
        return None
    found = tuple(number for number in case.provisions if any(_supports(doc, number) for doc in evidence))
    source_ids = tuple(f"BLDS2015_D{number}" for number in found)
    missing = tuple(str(number) for number in case.provisions if number not in found)
    if missing:
        guidance = f"{case.guidance} Cần bổ sung văn bản đã xác minh của Điều {', '.join(missing)} BLDS 2015."
        return QhplAssessment(None, guidance, source_ids, case.reason)
    return QhplAssessment(case.answer, case.guidance, source_ids, case.reason)

_ROLE_SENTENCE_BOUNDARY = re.compile(r"[\n;!?]+|(?<!\d)\.|\.(?!\d)|,\s+trong khi\s+", re.I)
_CONDITIONAL_HEAD = re.compile(r"^(?:neu|gia su|trong truong hop|khi chua xac dinh|chua du du kien|khong the suy)\b")
_ENTITY_NAME = r"(?:cua hang|ho kinh doanh|dai ly|quy lop|nhom hoc tap|to hoc tap|co so kinh doanh|trung tam|nhom sinh vien)"
_ENTITY_PREDICATE = r"(?:(?:co|mang) tu cach phap nhan|la (?:mot )?phap nhan|la (?:mot )?to chuc phi chinh phu)\b"
_ENTITY_CLAIM = re.compile(
    rf"\b(?P<party>{_ENTITY_NAME}(?: (?!{_ENTITY_NAME}\b|khong\b|chua\b|neu\b|can\b)[a-z0-9]+){{0,6}}?)"
    rf" (?:duong nhien |mac nhien )?{_ENTITY_PREDICATE}"
)
_OMITTED_OR_ROLE_PARTY = re.compile(rf"^(?:(?:ben (?:cho )?thue|to chuc nay|don vi nay) )?{_ENTITY_PREDICATE}")
_RENTAL_ATTRIBUTION = re.compile(r"\b(?:theo|can cu|dua vao|chieu theo) (?:khoan \d+ )?dieu 472\b")
_UNCONFIRMED_ENTITY = re.compile(
    r"\b(?:chua (?:du|xac dinh|ro|the|co)|khong (?:co|du|ro|the)|can xac dinh|co the co)\b"
)
_NEGATIVE_ACT = r"(?:khong|chua|chang|khong he|khong the)"
_RECEIVER_AS_SENDER = r"(?:da )?chuyen nham\b"
_PAYER_AFTER_ACTION = (
    r"(?:(?:da |se |phai |can )?(?:chiu |co |thuc hien )?(?:nghia vu )?"
    r"(?:tra tien|thanh toan)|(?:co )?quyen so huu|so huu)\b"
)
_WRONG_SENDER_RETURN = r"(?:(?:da |se |phai |co )?(?:nghia vu )?(?:hoan tra|tra lai))\b"
_PRINCIPAL_CLAIM = r"(?:(?:co nghia vu |duoc )?(?:vay|no|tra (?:lai|no)|phai tra)(?: tien)?|tien vay(?: goc)?)"
_AMOUNT_MARKER = r"(?:\d+|mot|hai|ba|bon|nam|sau|bay|tam|chin|muoi|tram|nghin)"


def _role_claims(draft: str):
    for line in _ROLE_SENTENCE_BOUNDARY.split(draft):
        clause = normalize_for_search(line)
        clause = re.sub(r"^\d+ ", "", clause)
        if clause and not _CONDITIONAL_HEAD.match(clause):
            yield clause


def _actor_claims(clauses: tuple[str, ...], actor: str, action: str):
    key = re.escape(normalize_for_search(actor))
    return (
        clause for clause in clauses
        if re.search(rf"\b{key} (?!{_NEGATIVE_ACT}\b)(?:{action})", clause)
    )


def _unproved_personhood(facts: str, clauses: tuple[str, ...]) -> bool:
    norm = normalize_for_search(facts)
    if re.search(rf"\b{_ENTITY_NAME}\b", norm) is None:
        return False
    # Personhood is party-specific. A leased room proves neither incorporation
    # nor the status of a distinct group represented by another party.
    declared = {
        match["party"] for clause in _role_claims(facts)
        if not _UNCONFIRMED_ENTITY.search(clause)
        for match in _ENTITY_CLAIM.finditer(clause)
    }
    for clause in clauses:
        if _UNCONFIRMED_ENTITY.search(clause):
            continue
        if _OMITTED_OR_ROLE_PARTY.match(clause):
            return True
        for match in _ENTITY_CLAIM.finditer(clause):
            if match["party"] not in declared or _RENTAL_ATTRIBUTION.search(clause):
                return True
    return False


_GUARANTEE_SENTENCE_BOUNDARY = re.compile(
    rf"{_ROLE_SENTENCE_BOUNDARY.pattern}|,\s+(?:nhưng|còn|song|tuy nhiên)\s+", re.I,
)
_GUARANTEE_MONEY = re.compile(rf"(?<!\w){_MONEY}(?!\w)", re.I)
_MONEY_WORD_DIGITS = dict(zip(
    ("khong", "mot", "hai", "ba", "bon", "nam", "sau", "bay", "tam", "chin"), range(10),
))
_MONEY_WORD_DIGITS.update(tu=4, lam=5)
_MONEY_FACTORS = {"ty": 10**9, "ti": 10**9, "trieu": 10**6, "nghin": 10**3, "ngan": 10**3}
_WORD_AMOUNT = re.compile(
    r"(?:(?P<hundreds>mot|hai|ba|bon|nam|sau|bay|tam|chin) tram )?"
    r"(?:(?P<short_ten>muoi)|(?:(?P<tens>hai|ba|bon|nam|sau|bay|tam|chin) muoi))?"
    r"(?: ?(?:le |linh )?(?P<ones>khong|mot|hai|ba|bon|tu|nam|lam|sau|bay|tam|chin))?"
)
_PREMATURE_PAYMENT = re.compile(
    r"\b(?:truoc han|truoc khi\b.{0,55}\b(?:den|toi) (?:thoi )?han|"
    r"(?:chua|khong) (?:den|toi) (?:thoi )?han)\b",
)
_EARLY_RECOURSE = re.compile(
    r"\b(?:truoc khi|chua|chua tung)\s+(?:[a-z]+ ){0,5}"
    r"(?:tra thay|thanh toan thay|tra no thay|thuc hien nghia vu bao lanh)\b",
)
_OTHER_RECOURSE_TERMS = re.compile(
    r"\b(?:(?:neu|khi) co thoa thuan khac|theo thoa thuan (?:khac|rieng))\b",
)
_INABILITY_AGREEMENT = re.compile(
    r"\bthoa thuan\b.{0,85}\bchi\b.{0,45}\bkhong co kha nang "
    r"(?:tra|thanh toan|thuc hien)\b",
)
_PAYMENT_ON_DELAY = re.compile(r"\b(?:ngay|chi can) khi\b.{0,55}\b(?:cham|khong) (?:tra|thanh toan)\b")
_RIGHT_TO_DEMAND = r"(?:co the|co quyen|duoc) (?:yeu cau|doi)"
_ASSERTED_DEMAND = rf"(?:{_RIGHT_TO_DEMAND}|(?:(?:can|phai) )?(?:yeu cau|doi))"
_ACTION_ADVERB = r"(?:van |luon |se |cung )?"
_DEBT_PAYMENT = r"(?:tra thay|thanh toan thay|thuc hien (?:nghia vu )?bao lanh)"
_FULL_GUARANTEE = r"(?:(?:tat ca|toan bo)(?: (?:phan |khoan )?(?:no|nghia vu)(?: vay| goc)?)? ?)"
_AMOUNT_PREFIX = rf"(?:(?:{_FULL_GUARANTEE}|so tien |du |toi da |it nhat |den muc |den |muc |trong pham vi |gioi han ){{0,3}})"
_CAPPED_SCOPE = re.compile(r"\b(?:trong (?:pham vi|gioi han)|con lai|toi da|khong qua)\b")
_UNASSERTED_CONTEXT = (
    r"(?<!khong co nghia la )(?<!chua the ket luan )(?<!khong the ket luan )"
    r"(?<!khong co can cu de ket luan )(?<!khong the noi rang )\b"
)
_REJECTED_PROPOSITION = re.compile(
    r"^(?:la sai |sai khi |sai neu |sai o cho |khong dung khi |bac bo |"
    r"khong the ket luan |khong co can cu de ket luan )"
)


def _guarantee_amount(text: str) -> Fraction | int | None:
    """Compare exact VND amounts, including simple spelled-out amounts in the case."""
    if (amount := parse_money_cell(text)) is not None:
        return amount
    normalized = normalize_for_search(text).removesuffix(" dong")
    number, _, unit = normalized.rpartition(" ")
    count = _WORD_AMOUNT.fullmatch(number)
    if not count or unit not in _MONEY_FACTORS or not any(count.groups()):
        return None
    hundreds = _MONEY_WORD_DIGITS.get(count["hundreds"], 0) * 100
    tens = _MONEY_WORD_DIGITS.get(count["tens"], int(bool(count["short_ten"]))) * 10
    ones = _MONEY_WORD_DIGITS.get(count["ones"], 0)
    return (hundreds + tens + ones) * _MONEY_FACTORS[unit]


def _payment_claims(draft: str):
    # Retain monetary punctuation and condition clauses until the amount has been read.
    def tag_amount(match: re.Match[str]) -> str:
        amount = _guarantee_amount(match[0])
        if amount is None or amount != int(amount):
            return match[0]
        return f"{int(amount)}vnd"

    for raw in _GUARANTEE_SENTENCE_BOUNDARY.split(normalize_nfc(draft)):
        claim = normalize_for_search(_GUARANTEE_MONEY.sub(tag_amount, raw))
        if claim and not _REJECTED_PROPOSITION.match(claim):
            yield claim


def _party(name: str, legal_role: str) -> str:
    return rf"(?:{re.escape(normalize_for_search(name))}|{legal_role})"


def _guarantee_claim_issue(loan: LimitedGuarantee, draft: str) -> str | None:
    creditor = _party(loan.lender, r"ben (?:nhan bao lanh|co quyen|cho vay)")
    guarantor = _party(loan.guarantor, "ben bao lanh")
    debtor = _party(loan.borrower, r"ben (?:duoc bao lanh|vay|co nghia vu)")
    creditor_demand = rf"{_UNASSERTED_CONTEXT}{creditor} {_ACTION_ADVERB}{_ASSERTED_DEMAND} {guarantor}\b"
    guarantor_duty = rf"{_UNASSERTED_CONTEXT}{guarantor} {_ACTION_ADVERB}(?:phai|co nghia vu|co trach nhiem) "
    payment = rf"(?:{_DEBT_PAYMENT}(?: (?:cho )?{debtor})?|(?:thay (?:cho )?{debtor} tra(?: no)?))"
    demander = rf"(?:{creditor_demand} {_ACTION_ADVERB}(?:phai )?|{guarantor_duty})"
    promise = rf"{_UNASSERTED_CONTEXT}{guarantor} (?:(?:chi |da |se )?(?:cam ket )?bao lanh|co the {_DEBT_PAYMENT})"
    scope = rf"{_UNASSERTED_CONTEXT}pham vi bao lanh (?:cua )?{guarantor} (?:la|gom|bao gom)"
    recourse = (
        rf"{_UNASSERTED_CONTEXT}{guarantor} {_ACTION_ADVERB}{_RIGHT_TO_DEMAND} {debtor}"
        r"(?: [a-z]+){0,5} (?:hoan tra|tra lai|boi hoan)\b"
    )
    payment_claim = re.compile(rf"{demander}{payment}\b")
    asserted_amount = re.compile(
        rf"(?:{payment_claim.pattern}|{promise}|{scope}) {_AMOUNT_PREFIX}(?P<vnd>\d{{1,18}})vnd\b",
    )
    asserted_full = re.compile(
        rf"(?:{payment_claim.pattern}|{promise}|{scope}) {_FULL_GUARANTEE}"
        r"(?=\b|$)",
    )
    setoff = re.compile(rf"\b{creditor} (?:co the |duoc )?bu tru nghia vu (?:voi|cho) {debtor}\b")
    cap = _guarantee_amount(loan.cap)
    for claim in _payment_claims(draft):
        owes_on_demand = payment_claim.search(claim)
        if owes_on_demand and _PREMATURE_PAYMENT.search(claim):
            return "Theo khoản 2 Điều 339 BLDS 2015, bên nhận bảo lãnh chỉ có thể yêu cầu sau khi nghĩa vụ đến hạn."
        if (owes_on_demand or re.search(creditor_demand, claim)) and (
            _INABILITY_AGREEMENT.search(claim) and _PAYMENT_ON_DELAY.search(claim)
        ):
            return "Giữ ngoại lệ đã thỏa thuận về khả năng thực hiện nghĩa vụ theo khoản 1 Điều 339 BLDS 2015."
        if owes_on_demand and setoff.search(claim):
            return "Theo khoản 3 Điều 339 BLDS 2015, nếu bên nhận bảo lãnh có thể bù trừ thì bên bảo lãnh không phải thực hiện."
        amount = asserted_amount.search(claim)
        if (amount and cap is not None and int(amount["vnd"]) > cap) or (
            not amount and asserted_full.search(claim) and not _CAPPED_SCOPE.search(claim)
        ):
            return f"Giữ giới hạn bảo lãnh {loan.cap} theo cam kết."
        if (
            re.search(recourse, claim) and _EARLY_RECOURSE.search(claim)
            and not _OTHER_RECOURSE_TERMS.search(claim)
        ):
            return "Chỉ nêu quyền yêu cầu hoàn trả trong phạm vi bảo lãnh đã thực hiện, trừ thỏa thuận khác."
    return None


_QHPL_PARTY_ROLE = (
    r"(?:ben|nguoi) (?:mua|ban|giao hang|nhan hang|cho vay|vay|cho muon|muon|cho thue|thue|"
    r"duoc tang(?: cho)?|tang(?: cho)?|cho tang|chuyen tien|nhan tien|bao lanh|duoc bao lanh|"
    r"gui(?: giu)?|nhan giu|giu|giao ket|dai dien|duoc dai dien|uy quyen|duoc uy quyen)"
)
_COLLECTIVE_PARTY = r"(?:ca )?(?:cac ben|hai ben|hai nguoi|hai chu the|nhung nguoi trong de)"
_PROPER_WORDS = re.compile(r"\b[^\W\d_]+(?:[ -][^\W\d_]+){0,3}", re.UNICODE)
_OPEN_CONDITION = re.compile(
    r"^(?:neu|gia su|gia dinh|xet (?:theo |voi )?gia dinh|trong truong hop|truong hop|voi dieu kien|chi khi)\b"
)
_UNCERTAIN_FACT = re.compile(
    r"\b(?:co the(?: la)?|chua (?:the |du du kien (?:de )?)?(?:biet|xac dinh|ket luan)|"
    r"(?:khong|chua) (?:co du lieu |co du kien |co can cu |du du kien |the )?"
    r"(?:neu|cho biet|xac dinh|ket luan)|"
    r"chua ro|khong ro|can (?:lam ro|xac dinh|kiem tra)|gia dinh|gia su|cho du)\b"
)
_AGE_COMPARISON = r"(?:tu du|tu|da du|du|it nhat|hon|tren|chua du|duoi|toi da|khong qua|khong du)"
_AGE_VALUE = r"(?:\d{1,3}|(?:(?:hai|ba|bon|nam|sau|bay|tam|chin) )?muoi(?: [a-z]+)?|mot|hai|ba|bon|nam|sau|bay|tam|chin)"
_AGE_CLAIM = re.compile(
    rf"\b(?:(?:(?P<comparison>{_AGE_COMPARISON}) )?(?P<age>{_AGE_VALUE}) tuoi\b"
    r"|(?P<majority>chua thanh nien|thanh nien|truong thanh)\b)"
)
_CIVIL_CAPACITY = r"nang luc hanh vi(?: dan su)?"
_CAPACITY_STATUS = re.compile(
    rf"\b(?P<verb>(?:khong |chang )?(?:co (?:day du |du )?|day du |du )"
    r"|mat |bi (?:han che |tuyen bo mat ))"
    rf"(?:{_CIVIL_CAPACITY}|nang luc phap luat(?: dan su)?(?: nguoi lon)? va "
    r"(?:nang luc )?hanh vi(?: dan su)?)\b"
    r"(?P<degree> day du\b| (?:khong )?phu hop\b| (?:de|voi|cho) (?:giao dich|giao ket|mua ban)\b)?"
)
_CAPACITY_HEADING = re.compile(rf"^{_CIVIL_CAPACITY}\b (?P<value>.+)")
_CAPACITY_CONTINUATION = re.compile(
    rf"\bva (?=(?:khong |chang )?(?:co (?:day du |du )?|day du |du ){_CIVIL_CAPACITY}\b)"
)
_DEONTIC = re.compile(
    r"\b(?:can(?! cu\b)|phai|yeu cau|doi hoi|dieu kien(?: la)?)(?:\s|$)"
)
_HYPOTHETICAL = re.compile(r"\b(?:neu|gia dinh|gia su|vi du)\b")
_CONDITION_AFTER = re.compile(r"\b(?:hay khong|neu|tuy theo|tru khi|voi dieu kien|chi khi|thi)\b|^(?:khong)$")
_NOT_ESTABLISHED = re.compile(r"\b(?:chua|khong) (?:duoc )?(?:xac dinh|chung minh)\b")

_ROLE_BLOCK = re.compile(r"^\s*(?:[-*#]+\s+|\d+[.)]\s+)*(.+?)\s*:")
_STATEMENT_BREAK = re.compile(r"[!?\n;]+|(?<!\d)\.|\.(?!\d)", re.UNICODE)


def _party_subjects(facts: str) -> str:
    """Recognize names observed verbatim in the fact pattern and roles named in an answer."""
    names = set()
    for match in _PROPER_WORDS.finditer(facts):
        group = []
        for word in match.group().split():
            if word[0].isupper():
                group.append(word)
                # A surname alone is not necessarily an identifier for this actor.
                names.add(normalize_for_search(" ".join(group)))
                names.add(normalize_for_search(word))
            else:
                group = []
    options = "|".join(map(re.escape, sorted(filter(None, names), key=lambda name: (-len(name), name))))
    return rf"(?:{_QHPL_PARTY_ROLE}|{_COLLECTIVE_PARTY}{'|' + options if options else ''})"


def _age_claim(match: re.Match[str]) -> tuple[int, int] | None:
    """Represent the asserted exact age or age interval using inclusive integer bounds."""
    if majority := match["majority"]:
        return (0, 17) if majority == "chua thanh nien" else (18, 130)
    age = match["age"]
    number = int(age) if age.isdigit() else _guarantee_amount(age + " dong")
    if not isinstance(number, int) or not 0 <= number <= 130:
        return None
    cmp = match["comparison"]
    if cmp in {"tu du", "tu", "da du", "du", "it nhat"}:
        return number, 130
    if cmp in {"hon", "tren"}:
        return number + 1, 130
    if cmp in {"chua du", "duoi", "khong du"}:
        return 0, number - 1
    if cmp in {"toi da", "khong qua"}:
        return 0, number
    return number, number


def _capacity_claims(text: str, subject: str):
    # A new named party starts a new predicate, including within a single sentence.
    actors_pattern = rf"{subject}(?:(?: va | cung ){subject})*"
    party_starts = re.compile(
        rf"(?:^|\b(?:va|con|trong khi|nhung|ve|chu the|khac voi|de cho biet|theo de(?: bai)?|do|vi|boi vi) )"
        rf"(?P<actors>{actors_pattern})\b"
    )
    predicate_starts = re.compile(
        r"^(?:(?:la|deu|da|cung|vua|van|hien|duoc xac dinh|mot|nguoi|ca nhan) |\b(?:rat|vua) )*"
        r"(?:(?:la )?ben |co\b|du\b|tren\b|hon\b|it nhat\b|day du\b|nang luc\b|"
        r"khong\b|chang\b|chua\b|mat\b|bi\b|"
        r"tu\b|chua\b|thanh nien\b|truong thanh\b|duoi\b|\d|(?:muoi|hai|ba|bon|nam|sau|bay|tam|chin) )"
    )
    new_party_after_punctuation = re.compile(r",\s+(?=\w)")
    block_actors: tuple[str, ...] = ()
    for row in text.splitlines():
        if not row.strip():
            block_actors = ()
            continue
        for statement in _STATEMENT_BREAK.split(row):
            clause = re.sub(r"^\d+ ", "", normalize_for_search(statement))
            if not clause or _OPEN_CONDITION.match(clause):
                continue
            # Combine a comma-separated continuation starting with a verb with its prior subject.
            clause = normalize_for_search(new_party_after_punctuation.sub(" và ", statement))
            clause = re.sub(r"^\d+ ", "", clause)
            matches = list(party_starts.finditer(clause))
            for i, lead in enumerate(matches):
                if i == 0 and lead.start() == 0 and _ROLE_BLOCK.match(statement):
                    block_actors = tuple(re.split(r" (?:va|cung) ", lead["actors"]))
                actors = tuple(re.split(r" (?:va|cung) ", lead["actors"]))
                end = matches[i + 1].start() if i + 1 < len(matches) else len(clause)
                predicate = clause[lead.end():end].strip()
                if predicate_starts.match(predicate):
                    yield from _predicate_capacity_claims(actors, predicate)
            if not matches and block_actors:
                if heading := _CAPACITY_HEADING.match(clause):
                    # Preserve the heading's subject, while parsing the value as an assertion.
                    value = heading["value"]
                    if value.startswith(("phu hop", "day du", "khong phu hop")):
                        self_contained = f"co nang luc hanh vi {value}"
                        yield from _predicate_capacity_claims(block_actors, self_contained)
                    else:
                        yield from _predicate_capacity_claims(block_actors, value)


def _capacity_claim_value(match: re.Match[str]) -> str:
    verb, degree = match["verb"].strip(), (match["degree"] or "").strip()
    if verb.startswith(("mat", "bi tuyen bo mat")):
        return "lost_capacity"
    if verb.startswith("bi han che"):
        return "limited_capacity"
    negative = verb.startswith(("khong", "chang"))
    if degree == "khong phu hop":
        return "not_fit"
    if "day du" in verb or degree == "day du":
        return "not_full" if negative else "full_capacity"
    if degree or verb.endswith("du") or verb == "du":
        return "not_fit" if negative else "fit"
    return "no_capacity" if negative else "capacity"


def _nonassertion(prefix: str, suffix: str) -> bool:
    # Local qualifier for the current predicate. A new assertion elsewhere
    # in the answer cannot make an unproved assertion conditional.
    return bool(
        _UNCERTAIN_FACT.search(prefix) or _NOT_ESTABLISHED.search(prefix)
        or _HYPOTHETICAL.search(prefix) or _DEONTIC.search(prefix)
        or _CONDITION_AFTER.search(suffix.strip())
    )


def _predicate_capacity_claims(actors: tuple[str, ...], predicate: str):
    for claim in _AGE_CLAIM.finditer(predicate):
        prefix, suffix = predicate[:claim.start()], predicate[claim.end():]
        if next_claim := _CAPACITY_CONTINUATION.search(suffix):
            suffix = suffix[:next_claim.start()]
        if (_nonassertion(prefix, suffix)
                or re.search(r"\b(?:khong|chang)\s*$", prefix)):
            continue
        if (value := _age_claim(claim)) is not None:
            yield from ((actor, value) for actor in actors)
    for claim in _CAPACITY_STATUS.finditer(predicate):
        prefix, suffix = predicate[:claim.start()], predicate[claim.end():]
        # A new "có năng lực..." after "và" is a separate assertion when
        # the preceding predicate only qualified an unrelated attribute.
        if prefix.endswith("va ") and re.search(r"\btuoi\b", prefix):
            if not (_HYPOTHETICAL.search(prefix) or _DEONTIC.search(prefix)):
                prefix = ""
        if not _nonassertion(prefix, suffix):
            yield from ((actor, _capacity_claim_value(claim)) for actor in actors)


def _capacity_supported(proposed: str, support: Sequence[str]) -> bool:
    # General capacity may be supported by a stronger assertion about the
    # same person. Fitness for this transaction needs its own case evidence.
    if proposed == "capacity":
        return any(value in {"capacity", "fit", "full_capacity"} for value in support)
    return proposed in support


def _unproved_capacity(facts: str, draft: str) -> bool:
    subject = _party_subjects(facts)
    grounded = tuple(_capacity_claims(facts, subject))
    for actor, proposed in _capacity_claims(draft, subject):
        support = [value for name, value in grounded if name == actor]
        if isinstance(proposed, str):
            if not _capacity_supported(proposed, [v for v in support if isinstance(v, str)]):
                return True
        elif not any(
            isinstance(interval, tuple) and proposed[0] <= interval[0] <= interval[1] <= proposed[1]
            for interval in support
        ):
            return True
    return False



_KIND_DELIVERY = re.compile(
    r"\b(?:giao (?:hang |tai san )?(?:sai|khong dung) (?:chung )?loai|"
    r"giao\b.{0,38}\b(?:sai|khong dung) chung loai|"
    r"loai hang\b.{0,55}\b(?:chua|khong) dong y thay)\b"
)
_CANCELLATION = re.compile(r"\bhuy(?: bo)? (?:hop dong|giao dich)\b")
_PURPOSE_DEFEATED = re.compile(
    r"\b(?:khong dat (?:duoc )?muc dich (?:giao ket|cua hop dong|cua giao dich)|"
    r"muc dich (?:giao ket|cua hop dong|cua giao dich)\b.{0,35}\bkhong (?:the )?dat)\b"
)
_CANCELLATION_CONDITION = re.compile(r"\b(?:neu|chi khi|chi trong|khi|voi dieu kien|truong hop)\b")
_CANCEL_DISAVOWAL = re.compile(
    r"\b(?:khong (?:co quyen|duoc|the)|chua (?:co quyen|duoc|the|du can cu|du du kien)|"
    r"khong (?:tu dong|duong nhien)|khong co can cu|khong nen|can xem xet)\b"
)


def _premature_cancellation(facts: str, draft: str) -> bool:
    """Require the Article 439(3) condition in each assertion of the right to cancel."""
    normalized_facts = normalize_for_search(facts)
    if not (_different_delivery(facts) or (
        re.search(r"\b(?:mua|ban)\b", normalized_facts) and _KIND_DELIVERY.search(normalized_facts)
    )):
        return False
    proven_failure = any(
        _PURPOSE_DEFEATED.search(clause)
        and not _UNCERTAIN_FACT.search(clause)
        and re.search(r"\b(?:lam|khien|dan den|vi the)\b", clause)
        for clause in _role_claims(facts)
    )
    for segment in _STATEMENT_BREAK.split(draft):
        clause = normalize_for_search(segment)
        for cancellation in _CANCELLATION.finditer(clause):
            before, after = clause[:cancellation.start()], clause[cancellation.end():]
            if (_CANCEL_DISAVOWAL.search(before) or _UNCERTAIN_FACT.search(before)
                    and not re.search(r"\bco the (?:yeu cau|huy|doi|lua chon)\b", clause)):
                continue
            if not (
                re.search(r"\b(?:co quyen|duoc quyen|co the|duoc|phai|duong nhien|tu dong|hoac)\s*$", before)
                or re.search(r"\b(?:co quyen|duoc quyen|co the|duong nhien|tu dong)\b", before)
                or re.match(r"^can\b", after)
                and re.search(r"\b(?:phai|quyen)\b", before)
            ):
                continue
            remedy = _CANCELLATION_CONDITION.search(before) or _CANCELLATION_CONDITION.search(after)
            if not (proven_failure or (remedy and _PURPOSE_DEFEATED.search(clause))):
                return True
    return False


def qhpl_draft_issue(question: str, draft: str) -> str | None:
    """Report an explicit contradiction against observed parties, or an unsupported entity claim."""
    facts = _question_facts(question)
    claims = tuple(_role_claims(draft))
    advice = []
    if _unproved_capacity(facts, draft):
        advice.append("Chỉ nêu độ tuổi, tình trạng thành niên và năng lực hành vi đã có trong đề. "
                      "Khi đề chưa nêu, xác định vai trò của các bên và nêu điều kiện pháp luật dưới dạng giả định.")
    if _premature_cancellation(facts, draft):
        advice.append("Theo khoản 3 Điều 439 BLDS 2015, chỉ nêu quyền hủy bỏ do giao sai chủng loại "
                      "khi việc giao sai làm bên mua không đạt mục đích giao kết. "
                      "Tách việc nhận hàng theo giá thỏa thuận hoặc yêu cầu giao đúng chủng loại.")
    if advice:
        return " ".join(advice)
    if _unproved_personhood(facts, claims):
        return "Chưa đủ căn cứ xác định tư cách pháp nhân từ tên nhóm, quỹ hoặc cơ sở kinh doanh."
    if transfer := mistaken_transfer(facts):
        if any(_actor_claims(claims, transfer.recipient, _RECEIVER_AS_SENDER)):
            return f"Giữ đúng chiều chuyển nhầm từ {transfer.sender} đến {transfer.recipient}."
        if any(_actor_claims(claims, transfer.sender, _WRONG_SENDER_RETURN)):
            return f"Giữ đúng nghĩa vụ hoàn trả khoản lợi của {transfer.recipient}, người nhận khoản tiền."
    if sale := represented_sale(facts):
        if any(_actor_claims(claims, sale.representative, _PAYER_AFTER_ACTION)):
            return f"Giữ quyền mua và nghĩa vụ thanh toán đối với {sale.principal} trong phạm vi đại diện."

    if loan := limited_guarantee(facts):
        if loan.principal is None and any(_actor_claims(
            claims, loan.borrower, rf"{_PRINCIPAL_CLAIM}(?: [a-z]+){{0,4}} {_AMOUNT_MARKER}\b",
        )):
            return "Tách số tiền vay gốc chưa xác định với mức bảo lãnh đã cam kết."
        if issue := _guarantee_claim_issue(loan, draft):
            return issue
    if deposit := paid_safekeeping(facts):
        keeper = normalize_for_search(deposit["keeper"])
        if owner := re.fullmatch(rf"{_ENTITY_NAME} cua (.+)", keeper):
            if any(_actor_claims(
                claims, owner[1],
                r"(?:(?:co )?quyen yeu cau (?:.+ )?tra lai|(?:co )?nghia vu (?:tra tien cong|gui tai san))\b",
            )):
                return f"Xác định {deposit['sender']} là bên gửi và người có quyền nhận lại tài sản."
    return gift_draft_issue(facts, draft)
