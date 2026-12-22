"""Determine payments to a newly confirmed heir under Article 662(1)."""
from __future__ import annotations

from fractions import Fraction
import re

from VietLawAssist_Cloud_V2.backend.estate_facts import _AMOUNT, _reply
from VietLawAssist_Cloud_V2.backend.estate_in_kind import _NAME
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.symbolic.ast_sandbox import check_fraction_identity
from VietLawAssist_Cloud_V2.symbolic.estate_priorities import check_total
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import hamilton_allocate_vnd


_ARTICLE = "Khoản 1 Điều 662 BLDS 2015"
_TITLE = r"(?:(?:ông|bà|anh|chị)\s+)?"
_POST_SPLIT = re.compile(r"\b(?:đã (?:được )?(?:phân )?chia|sau (?:khi )?(?:đã )?(?:phân )?chia)\b", re.I)
_NET = re.compile(rf"\bdi sản ròng(?:\s+(?:là|bằng|trị giá))?\s+{_AMOUNT}", re.I)
_CONFIRMED = re.compile(
    r"\b(?:bản án (?:đã )?có hiệu lực(?: pháp luật)? (?:xác định|công nhận)|"
    r"(?:sau đó|sau khi (?:phân )?chia) mới (?:phát hiện|xác định|công nhận))\s+"
    rf"{_TITLE}(?P<new>{_NAME})\s+(?:cũng\s+)?là (?:con đẻ|con nuôi|cha đẻ|mẹ đẻ|cha nuôi|mẹ nuôi|vợ|chồng)"
    rf"\s+của\s+{_TITLE}(?P<owner>{_NAME})(?![\w-])",
    re.I,
)
_GROUP = re.compile(
    rf"\bcho (?P<count>\d+|hai|ba|bốn|năm|sáu|các|những) (?:người (?:con|thừa kế)|con)\s+"
    rf"(?P<names>{_NAME}(?:(?:,\s*|\s+và\s+){_NAME})+),?\s+mỗi người (?:đã )?nhận"
    rf"(?:\s+(?:tài sản|hiện vật))?(?:\s+(?:trị giá|có giá trị))?\s+{_AMOUNT}"
    r"\s+tại (?:lúc|thời điểm) (?:phân )?chia\b", re.I,
)
_INDIVIDUAL = re.compile(
    rf"{_TITLE}(?P<name>{_NAME})\s+(?:đã )?nhận(?:\s+(?:tài sản|hiện vật))?"
    rf"(?:\s+(?:trị giá|có giá trị))?\s+{_AMOUNT}", re.I,
)
_AT_SPLIT = re.compile(r"\b(?:tại|vào) (?:lúc|thời điểm) (?:phân )?chia(?: di sản)?\b", re.I)
_OLD = re.compile(r"\b(?:19\d{2}|200\d|201[0-6])\b")


def _vnd(match, parse):
    unit = match["unit"].casefold()
    return parse(match["number"], "đồng" if unit in {"vnđ", "vnd"} else unit)


def _split_allocations(pre_confirmation, parse, missing):
    groups = list(_GROUP.finditer(pre_confirmation))
    if len(groups) == 1:
        group = groups[0]
        count_tokens = {"hai": 2, "ba": 3, "bốn": 4, "năm": 5, "sáu": 6}
        stated = group["count"].casefold()
        count = int(stated) if stated.isdecimal() else count_tokens.get(stated)
        names = re.split(r",\s*|\s+và\s+", group["names"], flags=re.I)
        if count is not None and count != len(names):
            raise missing("số người đã nhận di sản theo từng phần")
        value = _vnd(group, parse)
        return [(name, value) for name in names]
    if groups:
        raise missing("một lần chia di sản với danh sách người nhận rõ ràng")
    split_clauses = [part for part in re.split(r"\.(?!\d)|[!?;\n]", pre_confirmation) if _AT_SPLIT.search(part)]
    if len(split_clauses) != 1:
        raise missing("danh sách đầy đủ và giá trị phần mỗi người đã nhận tại thời điểm chia")
    clause = split_clauses[0]
    # An amount asserted for the present cannot be used as a split-date value.
    if re.search(r"\b(?:hiện (?:tại|nay)|lúc này|hôm nay|sau đó|bây giờ)\b", clause, re.I):
        raise missing("giá trị phần của từng người tại thời điểm chia di sản")
    return [(m["name"], _vnd(m, parse)) for m in _INDIVIDUAL.finditer(clause)]


def _payment_plan(net, allocations, missing):
    values = [amount for _, amount in allocations]
    if not values or any(value <= 0 for value in values):
        raise missing("giá trị dương của phần đã giao cho từng người tại thời điểm chia")
    exact_share = Fraction(net, len(values) + 1)
    ratios = [Fraction(value, net) for value in values]
    exact_payments = [exact_share * rate for rate in ratios]
    if not (
        check_fraction_identity(Fraction(net), [(exact_share, Fraction(len(values) + 1))])
        and check_fraction_identity(exact_share, [(exact_share, rate) for rate in ratios])
        and all(check_fraction_identity(p, [(exact_share, rate)]) for p, rate in zip(exact_payments, ratios))
    ):
        raise missing("tỷ lệ và tổng khoản thanh toán chưa được đối soát")
    whole = (2 * exact_share.numerator + exact_share.denominator) // (2 * exact_share.denominator)
    if whole == 0:
        raise missing("đơn vị thanh toán đủ nhỏ cho suất thừa kế")
    # Hamilton floors the exact VND values then awards residual VND by largest remainder.
    rounded = hamilton_allocate_vnd(dict(zip((name for name, _ in allocations), exact_payments)), whole)
    check_total(whole, list(rounded.values()))
    check_total(net, [whole] + [value - rounded[name] for name, value in allocations])
    return exact_share, ratios, exact_payments, whole, rounded


def new_heir_reply(query, parse, missing):
    """Recognize the closed first-order intestate case and solve with historical values."""
    folded = normalize_for_search(query)
    prior_split = _POST_SPLIT.search(query)
    recognition_topic = re.search(
        r"\b(?:nguoi thua ke moi|xuat hien nguoi thua ke|bac bo quyen thua ke|"
        r"(?:sau do|sau khi (?:phan )?chia) moi (?:phat hien|xac dinh|cong nhan)|"
        r"ban an.{0,70}(?:xac dinh|cong nhan)|khoan 1 dieu 662|dieu 662)\b", folded,
    )
    if not (prior_split and recognition_topic and "di san" in folded):
        return None
    if _OLD.search(re.sub(r"\b(?:blds|bo luat dan su)(?: nam)? 2015\b", "", folded)):
        raise missing("thời điểm mở thừa kế, chia di sản và quy định áp dụng")
    if re.search(
        r"\b(?:bac bo quyen thua ke|truat quyen|thua ke the vi|da tu choi|da het thoi hieu|"
        r"khong con thoi hieu|da thoa thuan chia lai|khong (?:con song|thuoc hang))\b", folded,
    ):
        raise missing("trường hợp quyền thừa kế, thời hiệu và thỏa thuận sau chia cần đối chiếu riêng")
    confirmed = list(_CONFIRMED.finditer(query))
    if len(confirmed) != 1 or confirmed[0].start() <= prior_split.end():
        raise missing("một người thừa kế mới đủ điều kiện được xác định sau khi đã chia di sản")
    new = confirmed[0]["new"]
    pre_confirmation = query[:confirmed[0].start()]
    after_confirmation = normalize_for_search(query[confirmed[0].end():])
    past = normalize_for_search(pre_confirmation)
    if not re.search(r"\b(?:da (?:duoc )?(?:phan )?chia)(?: di san)? theo phap luat\b", past):
        raise missing("toàn bộ phần di sản đã chia theo pháp luật")
    if not (
        re.search(r"\bcon song (?:khi|luc|vao thoi diem|tai thoi diem) mo thua ke\b", after_confirmation)
        and re.search(r"\bthuoc hang (?:thua ke )?thu nhat\b", after_confirmation)
        and re.search(r"\bkhong co (?:ai|nguoi)(?: nao)? khac (?:cung hang|thuoc hang (?:thua ke )?thu nhat)\b", folded)
    ):
        raise missing("đủ người ở hàng thứ nhất và điều kiện sống khi mở thừa kế")
    agreement = re.sub(r"\bkhong co thoa thuan(?: xu ly)? khac\b", "", folded)
    if re.search(r"\b(?:co|da co) thoa thuan(?: xu ly)? khac\b", agreement):
        raise missing("nội dung thỏa thuận điều chỉnh cách thanh toán theo Điều 662")
    net_matches = list(_NET.finditer(pre_confirmation))
    if len(net_matches) != 1 or not (net := _vnd(net_matches[0], parse)):
        raise missing("di sản ròng bằng tiền tại thời điểm chia")
    estate_owner = re.match(rf"\s+của\s+{_TITLE}(?P<owner>{_NAME})(?![\w-])",
                           pre_confirmation[net_matches[0].end():], re.I)
    if not estate_owner or normalize_for_search(estate_owner["owner"]) != normalize_for_search(confirmed[0]["owner"]):
        raise missing("cùng một người để lại di sản trong lần chia và xác định người thừa kế mới")
    allocations = _split_allocations(pre_confirmation, parse, missing)
    if len(allocations) < 1 or len(allocations) > 30:
        raise missing("danh sách đầy đủ người đã nhận và định giá phần tại thời điểm chia")
    owners = [normalize_for_search(name) for name, _ in allocations]
    if normalize_for_search(new) in owners or len(set(owners)) != len(owners):
        raise missing("danh tính phân biệt của từng người đã nhận và người mới")
    try:
        check_total(net, [amount for _, amount in allocations])
    except ValueError as err:
        raise missing("tổng giá trị từng phần đã nhận phải khớp với di sản ròng tại thời điểm chia") from err
    exact, ratios, exact_payments, whole, rounded = _payment_plan(net, allocations, missing)
    return _render(new, net, allocations, exact, ratios, exact_payments, whole, rounded)


def _render(new, net, allocations, share, ratios, exact_payments, whole, rounded):
    people = ", ".join([name for name, _ in allocations] + [new])
    lines = ["| Người hưởng | Đã nhận lúc chia | Phải trả | Nhận thêm | Giá trị còn hưởng |",
             "|---|---:|---:|---:|---:|"]
    rows = []
    equations = []
    for (name, initial), rate, exact_payment in zip(allocations, ratios, exact_payments):
        payment = rounded[name]
        keeps = initial - payment
        rows.append({"heir_name": name, "initial_vnd": initial, "payment_vnd": payment,
                     "received_vnd": 0, "amount_vnd": keeps, "paid_ratio": str(rate),
                     "exact_payment_vnd": str(exact_payment), "legal_basis": [_ARTICLE]})
        lines.append(f"| {name} | {initial:,} | {payment:,} | 0 | {keeps:,} |")
        equations.append(f"{name} trả {payment:,} đồng theo tỷ lệ {initial:,}/{net:,} = {rate}.")
    lines.extend([f"| {new} | 0 | 0 | {whole:,} | {whole:,} |",
                  f"| **Tổng** | **{net:,}** | **{whole:,}** | **{whole:,}** | **{net:,}** |"])
    rows.append({"heir_name": new, "initial_vnd": 0, "payment_vnd": 0,
                 "received_vnd": whole, "amount_vnd": whole, "legal_basis": [_ARTICLE]})
    rounding = (" Số tiền được làm tròn theo đồng và phân bổ đồng dư theo phần lẻ lớn nhất."
                if any(value.denominator != 1 for value in exact_payments) else "")
    steps = [
        f"Di sản ròng tại thời điểm chia là {net:,} đồng. Tổng giá trị các phần đã giao bằng số này.",
        f"Xác định suất theo pháp luật. Theo Điều 613 và khoản 1, khoản 2 Điều 651 BLDS 2015, {new} "
        f"đủ điều kiện hưởng cùng hàng với những người đã nhận. Danh sách gồm {people}. "
        f"Mỗi suất bằng {net:,} ÷ {len(allocations) + 1}, tức {whole:,} đồng sau khi quy ra đồng nguyên.",
        "Di sản được chia hoàn toàn theo pháp luật nên không phải trích kỷ phần bắt buộc theo Điều 644.",
        f"Điều chỉnh phần đã chia theo khoản 1 Điều 662 BLDS 2015. {new} nhận {whole:,} đồng. "
        "Khi không có thỏa thuận khác, những người đã nhận trả tiền theo tỷ lệ phần di sản mình đã nhận. "
        "Dùng giá tại thời điểm chia. Không chia lại hiện vật và không dùng giá hiện vật hiện tại. "
        + " ".join(equations) + rounding,
        "Bảng tổng kết theo giá trị tại thời điểm chia, đơn vị đồng. "
        "Tổng khoản thanh toán bằng khoản người mới nhận. Tổng giá trị hưởng được đối soát đủ.",
    ]
    answer, anchor = _reply(
        steps, [613, 651, 644], net, rows, "\n".join(lines),
        scope="post_distribution_new_heir", new_heir_amount_vnd=whole, new_heir_exact_vnd=str(share),
    )
    anchor["citations"].append(_ARTICLE)
    return answer, anchor
