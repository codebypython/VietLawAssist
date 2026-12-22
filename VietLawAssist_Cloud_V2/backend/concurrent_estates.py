"""Independent intestate estates, where both spouses leave only separate property."""
import re
from datetime import date

from VietLawAssist_Cloud_V2.backend.estate_facts import _AMOUNT, _reply, _table
from VietLawAssist_Cloud_V2.backend.inheritance_death_order import joint_death_pairs
from VietLawAssist_Cloud_V2.contracts.solver_models import HeirRelation
from VietLawAssist_Cloud_V2.symbolic.estate_priorities import check_total, first_order_shares


_DEATH = r"(?:mất|chết|tử vong|qua đời)"
_SAME = rf"{_DEATH} cùng (?:lúc|(?:một )?thời điểm)"
_INDETERMINATE = (
    r"không thể xác định (?:được )?(?:ai|người (?:nào|vợ hay người chồng)) "
    rf"{_DEATH} trước"
)
_COUNTS = {v: i for i, v in enumerate("một hai ba bốn năm sáu bảy tám chín mười".split(), 1)}
_NAME = r"[A-ZĐÀ-ÖØ-ÞĂĨŨƠƯẠ-Ỹ][^\W\d_]*"
_AMOUNT_RX = re.compile(_AMOUNT, re.I)


def _verify_opening(text, people, missing):
    opening = re.split(r"[.!?;](?=\s|$)", text, maxsplit=1)[0]
    if "vợ chồng" not in opening or re.search(r"ly hôn|li hôn|hủy kết hôn|chưa đăng ký kết hôn", text):
        raise missing("quan hệ vợ chồng tại lúc mở thừa kế")
    dates = re.findall(r"\b(?:ngày )?(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b", opening)
    years = [int(n) for n in re.findall(r"\bnăm (\d{4})\b", opening)]
    for d, m, y in dates:
        try:
            years.append(date(int(y), int(m), int(d)).year)
        except ValueError:
            raise missing("ngày mở thừa kế hợp lệ") from None
    if len(set(years)) > 1 or not years and "bộ luật dân sự 2015" not in text:
        raise missing("thời điểm mở hai di sản để xác định luật áp dụng")
    if any(y < 2017 for y in years) or re.search(r"(?:blds|bộ luật dân sự) (?:1995|2005)", text):
        raise missing("bộ luật áp dụng tại thời điểm mở thừa kế")
    impossible = re.search(_INDETERMINATE, opening)
    timing = re.sub(_INDETERMINATE, "", text)
    owners = "|".join(re.escape(p.casefold()) for p in people)
    if re.search(rf"\b(?:{owners}) (?:đã )?{_DEATH} (?:trước|sau)|sống lâu hơn|chênh nhau", timing):
        raise missing("việc xác định phần người còn sống nhận ở lần thứ nhất để chia theo thứ tự hai lần mở thừa kế")
    if not impossible and (not re.search(_SAME, opening) or re.search(
        r"(?:giả sử|nếu|chưa rõ|chưa xác định|có thể|không rõ|có phải|nghi vấn)\b", text
    )):
        raise missing("thời điểm từng người mất hoặc xác nhận không thể xác định ai chết trước. "
                      "Chỉ biết cùng ngày chưa đủ áp dụng Điều 619 BLDS 2015")
    return bool(impossible)


def _verify_scope(text, missing):
    clear = r"không (?:còn |có )?tài sản chung(?:,| và)? (?:khoản )?(?:nợ|nghĩa vụ(?: tài sản)?) (?:và|hay|hoặc) chi phí"
    if not re.search(clear, text) or re.search(
        r"\b(?:chung của|tài sản chung|nợ|nghĩa vụ|chi phí|mai táng|khoản vay|vay|thanh toán)\b",
        re.sub(clear, "", text, count=1),
    ):
        raise missing("phần tài sản chung và các nghĩa vụ, chi phí phải trừ của từng người")
    no_will = r"(?:không ai|(?:cả hai |hai người |đều )?không) (?:lập |có |để lại )?di chúc"
    if not re.search(no_will, text) or "di chúc" in re.sub(no_will, "", text, count=1):
        raise missing("di chúc của mỗi người và hiệu lực của từng phần")
    parents = r"(?:cha|bố) mẹ (?:của )?(?:cả hai|hai người|hai bên|cả hai người) (?:đều )?(?:đã )?" + _DEATH
    if not re.search(parents + r"(?=[,.;!?]|$| từ trước)", text) or re.search(
        r"\b(?:cha|bố|mẹ) (?!dượng|kế)", re.sub(parents, "", text)
    ):
        raise missing("cha mẹ của từng người còn sống khi mở thừa kế hay không")
    no_common = r"không (?:có )?con chung"
    if not re.search(no_common, text) or "con chung" in re.sub(no_common, "", text, count=1):
        raise missing("số con chung và danh sách con riêng của từng người")
    no_step = (
        rf"(?:{no_common} (?:hoặc|hay|và)|không (?:có )?) (?:quan hệ )?"
        r"(?:chăm sóc(?:,| và)? )?nuôi dưỡng (?:nhau )?với (?:bố|cha) dượng(?:/| và | hoặc |, )mẹ kế"
    )
    if not re.search(no_step, text) or re.search(r"\b(?:chăm sóc|nuôi dưỡng|con nuôi)\b", re.sub(no_step, "", text)):
        raise missing("quan hệ chăm sóc, nuôi dưỡng như cha con, mẹ con với từng người con riêng")
    rest = re.sub(parents, "", text)
    if re.search(r"\b(?:con trai|con gái|con ngoài|còn có con|thêm con|người con khác)\b", rest):
        raise missing("toàn bộ con riêng có quyền hưởng của từng người")
    if re.search(r"\b(?:căn nhà|thửa đất|cổ phần|sổ tiết kiệm|còn có|tài sản khác|bất động sản)\b", rest):
        raise missing("tài sản riêng bổ sung của từng người và giá trị khi chia")
    if re.search(rf"\b(?:cháu|chắt|thai|từ chối|truất|không được hưởng|mất quyền|thế vị)\b", rest) or (
        len(re.findall(_DEATH, re.sub(_INDETERMINATE, "", rest).split("hãy")[0])) != 1
    ):
        raise missing("những người con có quyền hưởng lúc mở từng di sản và điều kiện thế vị")


def _owner_data(query, people, parse, missing):
    owners = "|".join(map(re.escape, people))
    subject = rf"\b(?P<name>{owners}) (?:có|để lại|sở hữu) "
    asset = r"(?:tài|di) sản riêng"
    money = {}
    for fragment in (rf"{_AMOUNT} {asset}", rf"{asset} (?:là |trị giá )?{_AMOUNT}"):
        for m in re.finditer(subject + fragment, query, re.I):
            who = m["name"].casefold()
            if who in money:
                raise missing("chủ sở hữu của từng khoản tài sản riêng")
            unit = m["unit"].casefold()
            money[who] = parse(m["number"], "đồng" if unit in {"vnd", "vnđ"} else unit)
    if len(money) != 2 or min(money.values()) <= 0 or len(_AMOUNT_RX.findall(query)) != 2:
        raise missing("tài sản riêng của mỗi người và các khoản khác cần tính riêng")

    children = {}
    seen = {name.casefold() for name in people}
    roster = subject + r"(?P<count>\w+) (?:người )?con riêng(?: là| gồm|:)? "
    for m in re.finditer(roster, query, re.I):
        name, count = m["name"].casefold(), m["count"].casefold()
        n = int(count) if count.isdecimal() and len(count) <= 2 else _COUNTS.get(count, 0)
        tail = re.split(r"[.;!?]|\s*,?\s+(?:(?:ông|bà) )?(?:" + owners + r") (?:có|để lại|sở hữu) ",
                        query[m.end():], maxsplit=1, flags=re.I)[0].strip(" ,")
        names = re.split(r",\s*(?:và )?| và ", tail)
        if name in children or n != len(names) or not all(
            re.fullmatch(_NAME, item) and item[0].isupper() for item in names
        ):
            raise missing("tên và số con riêng của từng người")
        keys = {item.casefold() for item in names}
        if seen.intersection(keys) or len(keys) != n:
            raise missing("cách phân biệt những người con riêng trùng tên")
        seen.update(keys)
        children[name] = names
    if len(children) != 2 or len(re.findall(r"\bcon riêng\b", query, re.I)) != 2:
        raise missing("danh sách con riêng thuộc từng di sản")
    return [(name, money[name.casefold()], children[name.casefold()]) for name in people]


def concurrent_reply(query, parse, missing):
    query = " ".join(query.split())
    text = query.casefold()
    if "vợ chồng" not in text or "con riêng" not in text or not re.search(r"(tài|di) sản riêng", text):
        return None
    pairs = joint_death_pairs(query)
    if not pairs:
        return None
    if len(pairs) != 1 or pairs[0][0].casefold() == pairs[0][1].casefold():
        raise missing("danh tính hai vợ chồng và thời điểm mở từng di sản")
    presumed = _verify_opening(text, pairs[0], missing)
    _verify_scope(text, missing)
    estates = _owner_data(query, pairs[0], parse, missing)
    totals, rows, shares, tables = [], [], [], []
    for person, value, names in estates:
        split = first_order_shares(value, [(name, HeirRelation.CHILD) for name in names])
        totals.append(value)
        rows.extend(dict(item, estate_owner=person, heir_id=f"{person}-{i}") for i, item in enumerate(split))
        if len(names) == 1:
            shares.append(f"{names[0]} hưởng trọn {value:,} đồng của {person}")
        else:
            shares.append(f"Di sản của {person} chia cho {', '.join(names)}, mỗi người hưởng "
                          f"1/{len(names)} của {value:,} đồng")
        tables.append(f"**Di sản của {person}**\n\n" + _table(split, value))
    total = sum(totals)
    check_total(total, [r["amount_vnd"] for r in rows])
    reason = ("Không thể xác định ai chết trước, nên coi hai người chết cùng thời điểm"
              if presumed else "Hai vợ chồng chết cùng thời điểm")
    values = ", ".join(f"{person} có {value:,} đồng" for person, value, _ in estates)
    return _reply([
        f"Theo Điều 611 và Điều 612, mở riêng hai di sản. Chỉ có tài sản riêng, không còn nợ, "
        f"chi phí hay tài sản chung. Sau khi xác định di sản ròng, {values}.",
        f"{reason}. Theo Điều 619, họ không thừa kế của nhau. Điều 652 chỉ cho cháu, chắt "
        "thế vị trong dòng con, không có thế vị qua vợ hoặc chồng. Cha mẹ hai bên đã mất. "
        "Không có con chung và không có quan hệ chăm sóc, nuôi dưỡng như cha con, mẹ con "
        "với bố dượng, mẹ kế nên không hưởng chéo theo Điều 654. Hàng thứ nhất của mỗi người "
        "chỉ gồm các con của chính người đó. " + ". ".join(shares) + ".",
        "Không có di chúc nên không phải trích phần bằng hai phần ba suất theo Điều 644.",
        "Theo điểm a khoản 1 Điều 650 và điểm a khoản 1, khoản 2 Điều 651, toàn bộ từng di sản "
        "chia đều theo pháp luật cho những người cùng hàng của riêng di sản ấy.",
        "Đối chiếu riêng hai bảng, mỗi khoản tài sản chỉ tính một lần.",
    ], [611, 612, 619, 644, 650, 651, 652, 654], total, rows,
        "\n\n".join(tables + [f"**Tổng đối chiếu** {totals[0]:,} + {totals[1]:,} = **{total:,} đồng**."]),
        estate_totals={name: value for name, value, _ in estates})
