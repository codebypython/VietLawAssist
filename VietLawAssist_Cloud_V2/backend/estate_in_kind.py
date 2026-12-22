"""Distribute a specifically devised asset and a separate cash legacy under Article 659."""
from datetime import date
import re

from VietLawAssist_Cloud_V2.backend.estate_facts import _AMOUNT, _reply
from VietLawAssist_Cloud_V2.symbolic.estate_priorities import check_total, settle


_INITIAL = "A-ZÀÁẢÃẠĂẰẮẲẴẶÂẦẤẨẪẬĐÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢÙÚỦŨỤƯỪỨỬỮỰỲÝỶỸỴ"
_NAME_WORD = rf"[{_INITIAL}][^\W\d_]*(?:-[{_INITIAL}][^\W\d_]*)?"
_NAME = rf"(?-i:{_NAME_WORD}(?: {_NAME_WORD}){{0,4}})"
_MONEY = _AMOUNT.replace("(?P<number>", "(?:").replace("(?P<unit>", "(?:")
_CLASSIFIER = r"(?:chiếc|cái|cây|bức|tấm|bộ|con|mảnh|thửa)"
_ASSET = r"[^\W\d_]+(?:-[^\W\d_]+)*(?: [^\W\d_]+(?:-[^\W\d_]+)*){0,5}"
_TITLE = r"(?:người bạn|bạn|ông|bà|anh|chị)"
_DEATH_DATE = r"(?:năm (?P<year>\d{4})|ngày (?P<calendar_date>\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2}))"
_OPENING = r"(?:tại|vào) (?:lúc|thời điểm) mở thừa kế"
_DISTRIBUTION = r"(?:tại|vào|đến) (?:lúc|thời điểm) (?:phân )?chia(?: di sản)?"
_WEAR = r"(?: do (?P<wear>hao mòn(?: tự nhiên)?|xuống cấp(?: tự nhiên)?|sử dụng bình thường))?"
_WILL = re.compile(
    rf"(?:(?:(?P<deceased_title>ông|bà|anh|chị) )?{_NAME} "
    rf"(?:mất|chết|qua đời|tử vong)(?: vào)? {_DEATH_DATE}, )?"
    rf"di chúc hợp pháp (?:chỉ định|ghi rõ|quy định) (?:{_TITLE} )?(?P<asset_heir>{_NAME}) nhận "
    rf"(?:(?:một )?{_CLASSIFIER} )?(?P<asset>{_ASSET}) "
    rf"(?:của riêng (?P<asset_owner>ông|bà|anh|chị|người mất)|thuộc sở hữu riêng)"
    rf", (?:(?:còn|và) )?(?:{_TITLE} )?(?P<cash_heir>{_NAME}) nhận (?P<cash>{_MONEY}) (?:tiền riêng|tiền mặt riêng)",
    re.I,
)
_CLOSED_ESTATE = re.compile(
    r"không có người (?:thừa kế |được )?hưởng (?:phần di sản )?bắt buộc(?: theo Điều 644)?, "
    r"không (?:còn|có) (?:tài sản|tài sản khác), (?:nghĩa vụ(?: tài sản)?|nợ)"
    r"(?:,| hay| (?:và|hoặc)) chi phí khác",
    re.I,
)
_VALUATION = re.compile(
    rf"(?P<asset>{_ASSET}) (?:có giá trị|trị giá|được định giá) (?P<opening>{_MONEY}) {_OPENING} "
    rf"và (?:(?:chỉ )?còn|trị giá|có giá trị|được định giá) (?P<current>{_MONEY}){_WEAR} "
    rf"{_DISTRIBUTION}{_WEAR.replace('?P<wear>', '?P<later_wear>')}",
    re.I,
)
_MANAGEMENT = r"(?:trong thời gian quản lý(?: di sản)?|từ khi mở thừa kế đến (?:lúc|thời điểm) (?:phân )?chia(?: di sản)?)"
_PROCEEDS = re.compile(
    rf"{_MANAGEMENT}, (?P<asset>{_ASSET}) "
    rf"(?:(?:tạo ra|mang lại|phát sinh) (?P<total>{_MONEY}) (?:(?:tiền )?lợi tức|hoa lợi(?: và lợi tức)?) ròng chưa chia"
    r"|không (?:phát sinh|tạo ra) (?:hoa lợi(?:,| hoặc| và) lợi tức|lợi tức))",
    re.I,
)
_ACCEPTANCE = re.compile(
    rf"(?P<first>{_NAME}) và (?P<second>{_NAME}) (?:đồng ý nhận|nhận) (?:phần mình|phần di sản của mình)",
    re.I,
)
_ARTICLE = r"khoản 2 Điều 659(?: Bộ luật Dân sự 2015| BLDS 2015)?"
_QUESTION = re.compile(
    rf"(?:theo {_ARTICLE}, )?(?:hãy|xin hãy) (?P<instruction>(?:tính|chia|xác định|trình bày|cho biết)\b.*)", re.I,
)
_LEGACY_LAW = re.compile(r"\b(?:Bộ luật Dân sự|BLDS) (?:1995|2005)\b", re.I)


def _amount(text, parse):
    amount = re.fullmatch(_AMOUNT, text, re.I)
    return parse(amount["number"], amount["unit"].lower())


def _asset_label(text):
    return re.sub(rf"^(?:một )?{_CLASSIFIER} ", "", text.casefold())


def _same_asset(label, item):
    return _asset_label(label) in {_asset_label(item), "hiện vật", "tài sản này", "tài sản đó"}


def _render(asset, asset_heir, cash_heir, cash, opening, current, proceeds):
    _, opening_principal = settle(opening + cash, [])
    _, current_principal = settle(current + cash, [])
    depreciation = max(opening - current, 0)
    appreciation = max(current - opening, 0)
    asset_total = current + proceeds
    allocation_total = current_principal + proceeds

    check_total(opening_principal + appreciation, [current_principal, depreciation])
    check_total(allocation_total, [asset_total, cash])
    check_total(allocation_total, [current, proceeds, cash])
    rows = [
        {"heir_name": asset_heir, "amount_vnd": asset_total, "asset_value_vnd": current,
         "proceeds_vnd": proceeds, "legal_basis": ["Khoản 2 Điều 659 BLDS 2015"]},
        {"heir_name": cash_heir, "amount_vnd": cash, "asset_value_vnd": 0,
         "proceeds_vnd": 0, "legal_basis": ["Khoản 1 Điều 659 BLDS 2015"]},
    ]
    effect = (
        f"Giá trị {asset} giảm {depreciation:,} đồng đến lúc chia. {asset_heir} chịu phần giảm này. "
        f"{cash_heir} không phải bù khoản giảm từ phần tiền của mình."
        if depreciation else
        f"Giá trị {asset} không giảm sút. Phần tiền của {cash_heir} vẫn giữ nguyên."
    )
    details = (
        "| Người hưởng | Phần nhận thực tế | Căn cứ | Tổng giá trị |\n"
        "|---|---|---|---:|\n"
        f"| {asset_heir} | {asset} trị giá {current:,} đồng và {proceeds:,} đồng hoa lợi, lợi tức | "
        f"Khoản 2 Điều 659 | {asset_total:,} đồng |\n"
        f"| {cash_heir} | {cash:,} đồng tiền | Khoản 1 Điều 659 | {cash:,} đồng |\n"
        f"| **Tổng** | | | **{allocation_total:,} đồng** |"
    )
    steps = [
        f"Theo Điều 612, tài sản của người mất gồm {asset} và {cash:,} đồng tiền riêng. "
        f"Lúc mở thừa kế, {asset} trị giá {opening:,} đồng nên di sản gốc là {opening_principal:,} đồng. "
        f"Lúc chia, {asset} còn trị giá {current:,} đồng nên di sản gốc còn {current_principal:,} đồng. "
        f"Tính riêng {proceeds:,} đồng hoa lợi, lợi tức ròng phát sinh từ {asset} trong thời gian quản lý. "
        "Đề xác định không có nghĩa vụ hoặc chi phí khác.",
        "Di chúc hợp pháp định đoạt toàn bộ di sản và cả hai người được chỉ định nhận phần của mình. "
        "Không phát sinh phần chia theo pháp luật.",
        "Theo dữ kiện không có người hưởng bắt buộc nên không trích phần theo Điều 644.",
        f"Theo khoản 2 Điều 659, {asset_heir} nhận chính {asset} tại lúc chia và khoản hoa lợi, "
        f"lợi tức {proceeds:,} đồng từ hiện vật. {effect} "
        f"{cash_heir} nhận đủ {cash:,} đồng theo di chúc và không hưởng khoản hoa lợi, lợi tức của {asset}.",
        f"Khi chia, tổng thực nhận là {current:,} + {proceeds:,} + {cash:,} = {allocation_total:,} đồng, "
        f"gồm {current_principal:,} đồng di sản gốc còn lại và {proceeds:,} đồng hoa lợi, lợi tức.",
    ]
    answer, anchor = _reply(
        steps, [612, 644, 659], current_principal, rows, details,
        in_kind_valuation={
            "opening_principal_vnd": opening_principal,
            "distribution_principal_vnd": current_principal,
            "opening_asset_vnd": opening,
            "distribution_asset_vnd": current,
            "depreciation_vnd": depreciation,
            "proceeds_vnd": proceeds,
        },
    )
    anchor["verdict"] = f"Tổng giá trị thực nhận {allocation_total:,} đồng"
    anchor["estate_conservation"].update(
        proceeds_vnd=proceeds, allocation_total_vnd=allocation_total,
    )
    return answer, anchor


def in_kind_reply(query, parse, missing):
    """Handle a complete estate consisting of one identified asset and one cash legacy."""
    low = query.casefold()
    if "di chúc" not in low or not re.search(r"\b(?:trị giá|định giá|giá trị|hiện vật)\b", low):
        return None
    if not (re.search(_ARTICLE, query, re.I) or re.search(
        r"\b(?:hoa lợi|lợi tức|hao mòn)\b", low,
    ) and re.search(r"\b(?:lúc|thời điểm) mở thừa kế\b", low)):
        return None

    if _LEGACY_LAW.search(query):
        raise missing("thời điểm mở thừa kế và quy định chuyển tiếp của Bộ luật Dân sự")
    if re.search(r"\b(?:bị (?:tiêu hủy|phá hủy)|bồi thường)\b", low):
        raise missing("tình trạng hiện vật và căn cứ yêu cầu bồi thường")
    parts = re.split(r"\s*[.;!?](?=\s|$)\s*", query.strip())
    will = _WILL.fullmatch(parts[0])
    if not will:
        raise missing("di chúc hợp pháp, quyền sở hữu riêng và hai người được chỉ định nhận hiện vật, tiền")
    year = int(will["year"]) if will["year"] else None
    if calendar_date := will["calendar_date"]:
        try:
            if "/" in calendar_date:
                day, month, year_value = map(int, calendar_date.split("/"))
                year = date(year_value, month, day).year
            else:
                year = date.fromisoformat(calendar_date).year
        except ValueError as exc:
            raise missing("ngày mở thừa kế hợp lệ") from exc
    if year is None and not re.search(r"\b(?:Bộ luật Dân sự|BLDS) 2015\b", query, re.I):
        raise missing("năm mở thừa kế để xác định phiên bản Bộ luật Dân sự cần áp dụng")
    if year is not None and year < 2017:
        raise missing("thời điểm mở thừa kế và quy định chuyển tiếp trước ngày 01/01/2017")
    if (will["asset_owner"] or "").casefold() not in {"", "người mất", (will["deceased_title"] or "").casefold()}:
        raise missing("quyền sở hữu riêng của người để lại hiện vật")
    asset, asset_heir, cash_heir = will["asset"], will["asset_heir"], will["cash_heir"]
    recipient_names = {asset_heir.casefold(), cash_heir.casefold()}
    if len(recipient_names) != 2 or re.search(
        r"\b(?:và|cùng|hoặc|khác|nhiều|các)\b|^(?:hai|ba|bốn|năm|sáu|bảy|tám|chín|mười) ", asset, re.I,
    ):
        raise missing("một hiện vật xác định và danh tính từng người nhận di sản")

    facts = [part for part in parts[1:] if part]
    if facts and (question := _QUESTION.fullmatch(facts[-1])):
        if re.search(
            r"\d|\b(?:nếu|giả sử|trường hợp|thay vì|với điều kiện|biết thêm)\b",
            question["instruction"], re.I,
        ):
            raise missing("cần làm rõ dữ kiện trong câu hỏi trước khi chia")
        facts.pop()

    patterns = (
        (_CLOSED_ESTATE, "các nghĩa vụ tài sản, phạm vi di sản và người hưởng bắt buộc theo Điều 644"),
        (_VALUATION, "định giá của cùng một hiện vật lúc mở thừa kế và tại thời điểm chia"),
        (_PROCEEDS, "số hoa lợi hoặc lợi tức ròng chưa chia phát sinh từ hiện vật trước lúc chia"),
        (_ACCEPTANCE, "tình trạng và việc nhận di sản của hai người được chỉ định"),
    )
    matches = []
    for pattern, field in patterns:
        matched = [(i, m) for i, fact in enumerate(facts) if (m := pattern.fullmatch(fact))]
        if len(matched) != 1:
            raise missing(field)
        index, match = matched[0]
        facts.pop(index)
        matches.append(match)
    if facts:
        raise missing("cần làm rõ dữ kiện bổ sung về hiện vật, khoản tiền hoặc quyền của người hưởng")

    _, valuation, income, accepts = matches
    if not _same_asset(valuation["asset"], asset) or not _same_asset(income["asset"], asset):
        raise missing("hiện vật nào được định giá và tạo hoa lợi, lợi tức")
    if {accepts["first"].casefold(), accepts["second"].casefold()} != recipient_names:
        raise missing("người thực sự nhận phần được chỉ định theo di chúc")
    cash = _amount(will["cash"], parse)
    opening = _amount(valuation["opening"], parse)
    current = _amount(valuation["current"], parse)
    proceeds = _amount(income["total"], parse) if income["total"] is not None else 0
    if cash <= 0 or opening <= 0:
        raise missing("giá trị dương của hiện vật khi mở thừa kế và phần tiền theo di chúc")
    if (valuation["wear"] or valuation["later_wear"]) and current >= opening:
        raise missing("định giá nhất quán với phần giảm sút đã nêu của hiện vật")
    return _render(asset, asset_heir, cash_heir, cash, opening, current, proceeds)
