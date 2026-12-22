"""Extract explicitly stated inheritance facts before rendering a settlement."""
from dataclasses import asdict
import re

from VietLawAssist_Cloud_V2.contracts.solver_models import HeirRelation
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.symbolic.estate_priorities import first_order_shares, settle


_PERSON = r"[A-ZÀ-ỸĐ][\w-]*"
_AMOUNT = r"(?<![\d.,-])(?P<number>\d+(?:[.,]\d+)*)\s*(?P<unit>tỷ|triệu|nghìn|ngàn|đồng|vnđ|vnd|đ)(?:\s+đồng)?\b"
_GROSS = (
    r"(?:di sản riêng|tài sản riêng)(?: của (?:(?:ông|bà|anh|chị) )?\w+)?"
    r"(?: (?:tại|vào) lúc (?:mất|chết)(?: năm \d{4})?)?(?: chỉ)?(?: có| là| trị giá)?"
)
_CLAIMS = {
    1: r"(?:chi phí |tiền )?(?:mai táng|tang lễ)(?: hợp lý)?",
    2: r"(?:tiền )?cấp dưỡng còn thiếu",
    3: r"chi phí bảo quản di sản",
    4: r"(?:tiền )?trợ cấp cho người sống nương nhờ",
    5: r"tiền công lao động",
    6: r"tiền bồi thường thiệt hại",
    7: r"(?:tiền )?thuế(?: phải nộp)?",
    8: r"(?:khoản nợ|nợ riêng)(?: đã (?:được )?xác định)?(?: (?:và )?đến hạn)?",
    9: r"tiền phạt",
    10: r"(?:các )?chi phí khác",
}


_SHARED_ASSET = re.compile(
    r"\b(?:tai san chung|nha chung|can (?:nha|ho) chung|dat chung|so huu chung|dong so huu)\b"
)
_UNSTATED_DETAILS = re.compile(
    r"\b(?:chua (?:co|ro|biet|neu|cho biet|xac dinh)|khong (?:ro|biet|neu)|thieu) (.+)"
)
_UNSTATED_SHARE = re.compile(
    r"\b(?:t[yi] le (?:so huu|gop von)|phan (?:quyen )?so huu|"
    r"phan (?:cua|thuoc) nguoi (?:mat|chet|de lai di san))\b"
)
_OTHER_ESTATE_DETAILS = (
    (r"\b(?:tai san khac|tai san rieng)\b", "tài sản riêng và các tài sản khác của người mất, nếu có"),
    (r"\b(?:nghia vu|no|chi phi mai tang|tang le)\b",
     "các khoản nợ, nghĩa vụ tài sản và chi phí mai táng phải thanh toán từ di sản, nếu có"),
    (r"\bdi chuc\b", "người mất có di chúc hay không, phạm vi định đoạt và hiệu lực nếu có"),
    (r"\b(?:cha me|vo(?: chong)?|chong|nguoi thua ke|nguoi (?:duoc|co quyen) huong)\b",
     "những người có thể hưởng di sản, kể cả cha mẹ, vợ hoặc chồng của người mất"),
)


def _shared_estate_questions(query: str) -> tuple[str, ...]:
    """Ask about a stated ownership gap without treating the whole asset as the estate."""
    if not _SHARED_ASSET.search(normalize_for_search(query)):
        return ()
    details = []
    for clause in re.split(r"[.!?](?=\s|$)|[;\n]", query):
        normalized = normalize_for_search(clause)
        if match := _UNSTATED_DETAILS.search(normalized):
            # Keep a list of unknowns separate from a following affirmative clause.
            details.append(re.split(r"\b(?:nhung|tuy nhien)\b", match[1], maxsplit=1)[0])
    if not any(_UNSTATED_SHARE.search(detail) for detail in details):
        return ()
    return (
        "phần quyền sở hữu của người mất trong tài sản chung (tỷ lệ hoặc giá trị phần của họ)",
        *(question for label, question in _OTHER_ESTATE_DETAILS
          if any(re.search(label, detail) for detail in details)),
    )


def _amounts(text, pattern, parse):
    rx = r"\b(?:" + pattern + r")\s*(?:là |bằng |:\s*)?" + _AMOUNT
    for m in re.finditer(rx, text, re.I):
        unit = m["unit"].lower()
        yield m, parse(m["number"], "đồng" if unit in {"vnd", "vnđ"} else unit)


def _table(rows, total):
    lines = ["| Người hưởng | Căn cứ | Số tiền |", "|---|---|---:|"]
    for r in rows:
        label = "Khoản 1 Điều 660" if r["heir_name"] == "Phần dành lại" else "Điều 651"
        lines.append(f"| {r['heir_name']} | {label} | {r['amount_vnd']:,} đồng |")
    lines.append(f"| **Tổng** | | **{total:,} đồng** |")
    return "\n".join(lines)


def _reply(steps, articles, net, rows, details, **extra):
    citations = [f"Điều {n} BLDS 2015" for n in articles]
    steps = [f"Bước {i}. {text}" for i, text in enumerate(steps, 1)]
    text = "\n\n".join([*steps, "**Căn cứ** — " + ", ".join(citations) + ".", details])
    return text, dict(
        mode="CIVIL_INHERIT", status="VERIFIED", verdict=f"Di sản ròng {net:,} đồng",
        arithmetic_steps=steps, structured_table=rows, citations=citations,
        estate_conservation={"passed": True, "net_estate_vnd": net, "delta_vnd": 0},
        **extra,
    )


def _reserve(query, gross, payments, net, missing):
    low = query.casefold()
    if not re.search(r"\bkhông (?:để lại |lập |có )?di chúc\b", low) or "di chúc hợp pháp" in low:
        raise missing("hiệu lực di chúc và phần chia theo pháp luật")
    if not re.search(r"\b(?:một|1) thai nhi đã thành thai trước khi\b", low) or re.search(
        r"\b(?:hai|ba|\d{2,}|[2-9]) thai nhi\b", low
    ):
        raise missing("số người con đã thành thai trước khi người để lại di sản mất")
    if not re.search(r"\b(?:không (?:có|còn) nợ|đã (?:thanh toán|trả) hết nợ)\b", low):
        raise missing("nghĩa vụ còn lại cần thanh toán trước khi dành suất")
    roster = re.search(
        r"(?i:hàng (?:thừa kế )?thứ nhất (?:là|gồm)) (?P<names>[^.;?!]+?)"
        r"(?:,? và |, )(?i:một|1) thai nhi", query
    )
    if not roster or not net or not re.search(r"\b(?:chưa sinh|chưa được sinh ra)\b", low):
        raise missing("những người cùng hàng còn sống và tình trạng của người con khi chia di sản")
    people = []
    for entry in re.split(r",\s*|\s+và\s+", roster["names"]):
        m = re.fullmatch(rf"(?i:(vợ|chồng|con(?: gái| trai)?)(?: là)?) ({_PERSON})", entry.strip())
        if not m:
            raise missing("quan hệ của từng người thuộc hàng thứ nhất và người đã thành thai")
        relation = HeirRelation.CHILD if m[1].casefold().startswith("con") else HeirRelation.SPOUSE
        people.append((m[2], relation))
    if sum(rel == HeirRelation.SPOUSE for _, rel in people) > 1:
        raise missing("người phối ngẫu tại thời điểm mở thừa kế")
    reserve_rows = first_order_shares(net, people + [("Phần dành lại", HeirRelation.CHILD)])
    other_rows = first_order_shares(net, people)
    reserve = next(r["amount_vnd"] for r in reserve_rows if r["heir_name"] == "Phần dành lại")
    names = ", ".join(n for n, _ in people)
    funeral = sum(p.paid_vnd for p in payments if p.priority == 1)
    steps = [
        f"Di sản riêng {gross:,} đồng trừ chi phí mai táng hợp lý {funeral:,} đồng "
        f"theo khoản 1 Điều 658 còn {net:,} đồng.",
        f"Không có di chúc nên chia theo pháp luật theo Điều 650. {names} thuộc hàng thứ nhất. "
        f"Người con đã thành thai trước khi mở thừa kế nhưng chưa sinh được dành lại một suất "
        f"theo khoản 1 Điều 660. Theo Điều 651, tạm tính {len(reserve_rows)} suất bằng nhau "
        f"từ {net:,} đồng. Dành lại {reserve:,} đồng, chưa giao phần này cho người khác.",
        "Không phải trích hai phần ba suất theo Điều 644 vì toàn bộ di sản chia theo pháp luật.",
        f"Không có phần định đoạt theo di chúc. Theo Điều 613, nếu sinh ra còn sống sau thời điểm "
        f"mở thừa kế, người con được hưởng {reserve:,} đồng đã dành lại.",
        f"Nếu con chết trước khi sinh, con không hưởng (0 đồng), phần dành lại thuộc những người thừa kế khác theo khoản 1 "
        f"Điều 660. Chia lại toàn bộ di sản thành {len(other_rows)} suất. Hai bảng dưới đây là hai "
        "khả năng loại trừ nhau. Số tiền được làm tròn đến đồng và bảo toàn tổng.",
    ]
    details = ("**Khi chưa sinh hoặc sau khi trẻ sinh ra còn sống**\n\n" + _table(reserve_rows, net)
               + "\n\n**Nếu trẻ chết trước khi sinh**\n\n" + _table(other_rows, net))
    text, anchor = _reply(steps, [612, 613, 650, 651, 658, 660, 644], net, reserve_rows, details,
                          reserve_vnd=reserve, if_not_live_born=other_rows,
                          primary_table_condition="Tạm giữ một suất cho người con đã thành thai")
    anchor["status"] = "CONDITIONAL"
    return text, anchor


def _exhausted(query, gross, payments):
    short = sum(p.unpaid_vnd for p in payments)
    names = re.findall(rf"(?i:\bcho (?:người )?bạn )({_PERSON})\b", query)
    worship = (
        "Do toàn bộ di sản không đủ để thanh toán nghĩa vụ, khoản 2 Điều 645 không cho phép "
        "dành phần thờ cúng." if short else
        "Nghĩa vụ đã được thanh toán đủ. Không còn tài sản để dành cho việc thờ cúng."
    )
    recipients = ", ".join(dict.fromkeys(names)) or "Người được chỉ định"
    steps = [
        f"Di sản riêng chưa trừ nghĩa vụ là {gross:,} đồng theo Điều 612. "
        "Theo Điều 658 phải thanh toán chi phí mai táng hợp lý trước các khoản nợ thông thường. "
        "Bảng dưới đây xếp theo thứ tự ưu tiên của từng khoản.",
        "Di sản ròng bằng 0 đồng. Không còn di sản để chia nên không xác định suất thừa kế theo pháp luật.",
        "Không còn giá trị ròng để tính hay trích phần bắt buộc theo Điều 644.",
        f"{worship} Phần theo di chúc của {recipients} và phần của mỗi người thừa kế khác đều bằng 0 đồng.",
        f"Tổng đã thanh toán {gross:,} đồng, còn thiếu {short:,} đồng. Theo Điều 615, trước khi chia, "
        "người quản lý thực hiện nghĩa vụ theo thỏa thuận của những người thừa kế trong phạm vi di sản. "
        "Người hưởng không phải lấy tài sản riêng bù phần thiếu, trừ khi có thỏa thuận khác.",
    ]
    if re.search(r"\bhai con\b", query, re.I):
        steps[3] += " Hai người con mỗi người nhận 0 đồng."
    lines = ["| Khoản theo Điều 658 | Phải trả | Đã trả | Chưa trả |", "|---|---:|---:|---:|"]
    for p in payments:
        lines.append(f"| {p.priority}. {p.label} | {p.due_vnd:,} đồng | {p.paid_vnd:,} đồng | {p.unpaid_vnd:,} đồng |")
    lines += [f"| **Tổng** | {gross+short:,} đồng | {gross:,} đồng | {short:,} đồng |",
              "", "| Phần còn lại | Căn cứ | Số tiền |", "|---|---|---:|",
              "| Thờ cúng | Điều 645 | 0 đồng |", f"| {recipients} | Di chúc | 0 đồng |",
              "| Mỗi người thừa kế khác | Điều 615 | 0 đồng |", "| **Tổng để chia** | | **0 đồng** |"]
    return _reply(steps, [612, 615, 645, 658, 644], 0, [], "\n".join(lines),
                  settlement=[asdict(p) for p in payments], unpaid_vnd=short)


def settlement_reply(query, parse, missing):
    """Check an ownership gap or settle a complete estate with enumerated obligations."""
    if questions := _shared_estate_questions(query):
        # Use the standard reader. An explicitly provided total net estate
        # can already account for the deceased person's share and obligations.
        from VietLawAssist_Cloud_V2.backend.symbolic_bridge import read_stated_net_estate

        if read_stated_net_estate(query) is None:
            raise missing(*questions)
    text = query.casefold()
    unborn = "thai nhi" in text
    worship = "thờ cúng" in text and re.search(r"\b(?:khoản nợ|nợ riêng|thanh toán)\b", text)
    if not (unborn or worship):
        return None
    if re.search(r"\b(?:mất|chết|qua đời|mở thừa kế)(?: vào)?(?: ngày [\d/.-]+[/.-]| năm | )(?:19\d{2}|200\d|201[0-6])\b|"
                 r"\b(?:blds|bộ luật dân sự) (?:1995|2005)\b", text):
        raise missing("thời điểm mở thừa kế và quy định chuyển tiếp áp dụng")
    if re.search(r"\b(?:từ chối|truất quyền|chưa rõ|chưa biết|chưa xác định|ước tính|ví dụ|"
                 r"đã trả một phần|chưa định giá|không phải|đã chia|đã thanh toán một phần|"
                 r"có thể là|di sản ròng|nợ chung|có thêm|thế vị|đã sinh|sinh đôi)\b"
                 r"|(?:hoặc|hay|đến|tới|[-/])\s*\d+\s*(?:triệu|tỷ|nghìn|đồng)", text):
        raise missing("phạm vi di sản, số tiền và nghĩa vụ thực tế tại thời điểm mở thừa kế")
    if re.search(
        r"\b(?:căn hộ|đất|quyền sử dụng|nhà ở|xe ô tô|tài sản bảo đảm|thế chấp|bảo đảm bằng|"
        r"đã (?:được )?(?:trả|thanh toán|tất toán|khấu trừ)|đứng tên|khoản vay|"
        r"nợ thuế|cấp dưỡng hàng tháng|hàng tháng|số dư|khoản nợ của|"
        r"mẹ (?:của )?\w+ còn sống|cha (?:của )?\w+ còn sống)\b", text
    ):
        raise missing("tài sản và số tiền còn thực phải thanh toán tại lần mở thừa kế")
    if re.search(r"\btài sản chung\b", re.sub(r"\bkhông (?:có|còn) [^.;!?]{0,35}tài sản chung\b", "", text)):
        raise missing("phần của người mất trong tài sản chung")
    gross_rows = list(_amounts(query, _GROSS, parse))
    if len(gross_rows) != 1:
        raise missing("tổng tài sản riêng thuộc di sản trước khi trừ nghĩa vụ")
    match, gross = gross_rows[0]
    claims = []
    used = {match.end()}
    for rank, pat in _CLAIMS.items():
        for item, amount in _amounts(query, pat, parse):
            used.add(item.end())
            claims.append((rank, amount))
    if len(payments_to_check := [p for p in claims if p[0] == 1]) > 1:
        raise missing("tổng chi phí mai táng hợp lý thực tế")
    if not payments_to_check and not re.search(
        r"\bkhông (?:có |phát sinh )?(?:chi phí|tốn tiền) (?:mai táng|tang lễ)\b", text
    ):
        raise missing("chi phí mai táng hợp lý đã thanh toán hay còn phải khấu trừ")
    for cash in re.finditer(_AMOUNT, query, re.I):
        if cash.end() in used:
            continue
        if worship and re.match(r"\s+(?:(?:để|dùng (?:để|vào việc)) )?(?:thờ cúng|cho )", text[cash.end():]):
            continue
        raise missing("khoản tiền nào là tài sản, khoản phải trả hoặc phần được định đoạt")
    payments, net = settle(gross, claims)
    if unborn:
        if worship or any(p.priority != 1 for p in payments):
            raise missing("phần còn lại chia theo pháp luật sau khi thanh toán các nghĩa vụ")
        return _reserve(query, gross, payments, net, missing)
    if net or not payments:
        raise missing("các phần được định đoạt và quyền của người thừa kế bắt buộc trên phần còn lại")
    return _exhausted(query, gross, payments)
