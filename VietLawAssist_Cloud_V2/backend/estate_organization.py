"""Settle separate monetary bequests when one named recipient is an organization."""
from fractions import Fraction
from math import ceil
import re
from typing import Callable

from VietLawAssist_Cloud_V2.backend.estate_facts import _AMOUNT, _reply
from VietLawAssist_Cloud_V2.contracts.solver_models import HeirRelation
from VietLawAssist_Cloud_V2.symbolic.estate_priorities import check_total, first_order_shares


_ORGANIZATION = r"(?:công ty|trung tâm|quỹ|hiệp hội|tổ chức|pháp nhân|hợp tác xã|viện|trường|bệnh viện)"
_PERSON = r"[^\W\d_]+(?:[ -][^\W\d_]+){0,4}"
_DEATH = r"(?:mất|chết|qua đời|tử vong)"
_OPENING = rf"(?:(?:ông|bà|anh|chị)\s+)?(?P<owner>{_PERSON})\s+{_DEATH}\s+(?:vào\s+)?(?:ngày\s+\d{{1,2}}[/.-]\d{{1,2}}[/.-]|năm\s+)(?P<year>\d{{4}})\b"
_WILL = re.compile(r"di chúc hợp pháp (?:để lại|dành|định đoạt)\s+", re.I)
_GRANT = re.compile(rf"{_AMOUNT}\s+cho\s+(?P<recipient>.+)", re.I)
_ORG_NAME = re.compile(rf"(?P<type>{_ORGANIZATION})\s+(?P<name>{_PERSON})", re.I)
_NATURAL_RECIPIENT = re.compile(rf"(?:người bạn|bạn|cá nhân|ông|bà|anh|chị)\s+(?P<name>{_PERSON})", re.I)
_MONEY = re.compile(_AMOUNT, re.I)
_NO_OBLIGATIONS = r"không có (?:nghĩa vụ tài sản|nợ)\s*,?\s*(?:và|hay|hoặc)\s+chi phí(?: khác)?"
_CHILD_COUNTS = {
    "một": 1, "hai": 2, "ba": 3, "bốn": 4, "năm": 5, "sáu": 6, "bảy": 7, "tám": 8, "chín": 9,
}
_ORDINALS = ("nhất", "hai", "ba", "tư", "năm", "sáu", "bảy", "tám", "chín")


def _money(match: re.Match, parse: Callable[[str, str], int]) -> int:
    unit = match["unit"].casefold()
    return parse(match["number"], "đồng" if unit in {"vnd", "vnđ"} else unit)


def _sole_children(clauses: list[str], owner: str, missing) -> tuple[list[str], bool]:
    roster = re.compile(
        rf"chỉ có (?P<count>\d+|{'|'.join(_CHILD_COUNTS)}) con đẻ của {re.escape(owner)} "
        r"(?:ở|thuộc) hàng thừa kế thứ nhất,\s*(?:đều\s+)?(?P<status>.+)",
        re.I,
    )
    matches = [m for clause in clauses if (m := roster.fullmatch(clause))]
    if len(matches) != 1:
        raise missing("toàn bộ người thuộc hàng thừa kế thứ nhất và việc họ nhận di sản")
    match = matches[0]
    count_text = match["count"].casefold()
    count = int(count_text) if count_text.isdecimal() else _CHILD_COUNTS[count_text]
    if not 1 <= count <= len(_ORDINALS):
        raise missing("số người con đẻ ở hàng thừa kế thứ nhất")
    status = match["status"].casefold()
    if re.fullmatch(r"thành niên,\s*có khả năng lao động và nhận di sản", status):
        protected = False
    elif re.fullmatch(r"(?:chưa thành niên|thành niên,\s*không có khả năng lao động) và nhận di sản", status):
        protected = True
    else:
        raise missing("tuổi, khả năng lao động và việc nhận di sản của từng người con")
    clauses.remove(match.string)
    return [f"Người con thứ {ordinal}" for ordinal in _ORDINALS[:count]], protected


def _organization_at_opening(clauses: list[str], label: str, short_name: str, owner: str, missing) -> bool:
    # Accept a one-token abbreviation only when it is the organization's full identifying suffix.
    names = (label, short_name) if re.fullmatch(r"\w", short_name) else (label,)
    actor = rf"(?:{'|'.join(re.escape(name) for name in names)})"
    opening = (
        r"(?:thời điểm mở thừa kế|lúc mở thừa kế|"
        rf"ngày (?:(?:ông|bà|anh|chị)\s+)?(?:{re.escape(owner)}\s+)?{_DEATH})"
    )
    status = re.compile(rf"{actor}\s+(?P<event>[^,]+)(?:,\s*(?P<suffix>.+))?", re.I)
    alive = re.compile(
        rf"(?:vẫn\s+)?còn tồn tại (?:tại\s+)?{opening}|"
        rf"(?:đã\s+)?(?:chấm dứt tồn tại|giải thể)(?: hợp pháp)? sau {opening}",
        re.I,
    )
    ended = re.compile(
        rf"(?:đã\s+)?(?:chấm dứt tồn tại|giải thể)(?: hợp pháp)? trước {opening}|"
        rf"không còn tồn tại (?:tại\s+)?{opening}",
        re.I,
    )
    statements = [m for clause in clauses if (m := status.fullmatch(clause))]
    if len(statements) != 1:
        raise missing("việc tổ chức được chỉ định còn tồn tại khi mở thừa kế")
    statement = statements[0]
    exists = bool(alive.fullmatch(statement["event"]))
    if not exists and not ended.fullmatch(statement["event"]):
        raise missing("thời điểm tổ chức chấm dứt tồn tại so với lúc mở thừa kế")
    no_alternate = re.compile(
        r"không có (?:người|đơn vị|tổ chức|pháp nhân) thay thế (?:được chỉ định|trong di chúc)",
        re.I,
    )
    clauses.remove(statement.string)
    alternate_statements = [clause for clause in clauses if no_alternate.fullmatch(clause)]
    if statement["suffix"] and not no_alternate.fullmatch(statement["suffix"]):
        raise missing("việc tổ chức có nhận di sản và nội dung di chúc về người thay thế")
    if not exists and not (statement["suffix"] or alternate_statements):
        raise missing("di chúc có chỉ định người hoặc tổ chức thay thế hay không")
    for clause in alternate_statements:
        clauses.remove(clause)
    return exists


def _row(name: str, amount: int, basis: str) -> dict:
    return {"heir_name": name, "amount_vnd": amount, "basis": basis}


def _format_rows(rows: list[dict], total: int) -> str:
    lines = ["| Người hoặc tổ chức | Căn cứ | Phần nhận |", "|---|---|---:|"]
    lines.extend(f"| {r['heir_name']} | {r['basis']} | {r['amount_vnd']:,} đồng |" for r in rows)
    lines.append(f"| **Tổng** | | **{total:,} đồng** |")
    return "\n".join(lines)


def _inline_dispositions(clauses, parse, missing):
    """A net estate, two independent gifts and the institution's status in the gift itself."""
    if not any(re.search(r"\bcho (?:một )?tổ chức (?:đã )?(?:chấm dứt tồn tại|giải thể)", c, re.I)
               and "di chúc" in c.casefold() for c in clauses):
        return None
    opening = re.match(_OPENING, clauses[0], re.I)
    if not opening or int(opening["year"]) < 2017:
        raise missing("thời điểm mở thừa kế để áp dụng BLDS 2015")
    net_fact = re.fullmatch(
        rf",?\s*(?:(?:có|để lại) )?di sản ròng (?:là )?{_AMOUNT}", clauses[0][opening.end():], re.I,
    )
    if not net_fact:
        raise missing("di sản ròng sau khi thanh toán nghĩa vụ và chi phí")
    will = re.compile(
        r"di chúc (?:hợp pháp|hợp lệ|đáp ứng các điều kiện hợp pháp khác)"
        r"(?: và)? (?:định đoạt|định|dành|để lại) (.+)", re.I,
    )
    roster = re.compile(
        rf"hàng (?:thừa kế )?thứ nhất chỉ (?:có|gồm) (\d+|{'|'.join(_CHILD_COUNTS)}) con(?: đẻ)? (.+?)"
        r",? (?:đều )?đã thành niên, có khả năng lao động(?:,| và) đủ điều kiện hưởng(?: di sản)?", re.I,
    )
    requests = re.compile(r"(?:hãy |xin )?(?:tính|chia|phân chia)(?: (?:di sản|thừa kế|phần mỗi người))?", re.I)
    facts = [c for c in clauses[1:] if not requests.fullmatch(c)]
    wills = [m[1] for c in facts if (m := will.fullmatch(c))]
    lists = [m for c in facts if (m := roster.fullmatch(c))]
    if len(facts) != 2 or len(wills) != 1 or len(lists) != 1:
        raise missing("hiệu lực từng phần di chúc, người thay thế và danh sách đầy đủ người hưởng")
    count = lists[0][1].casefold()
    count = int(count) if count.isdecimal() else _CHILD_COUNTS[count]
    children = re.split(r",\s*(?:và )?|\s+và\s+", lists[0][2])
    if len(children) != count or not all(re.fullmatch(_PERSON, name) for name in children):
        raise missing("số lượng và tên từng người con")
    grants = [_GRANT.fullmatch(text) for text in re.split(r",\s*(?:và )?|\s+và\s+(?=\d)", wills[0])]
    if len(grants) != 2 or not all(grants):
        raise missing("tách riêng hai phần tiền theo di chúc")
    ended = re.compile(
        rf"(?:một )?tổ chức (?:đã )?(?:chấm dứt tồn tại|giải thể)(?: hợp pháp)? trước "
        rf"(?:(?:khi |ngày )?(?:(?:ông|bà|anh|chị) )?(?:{re.escape(opening['owner'])} )?{_DEATH}"
        r"|(?:thời điểm )?mở thừa kế)", re.I,
    )
    orgs = [g for g in grants if ended.fullmatch(g["recipient"])]
    people = [(g, m["name"]) for g in grants if (m := _NATURAL_RECIPIENT.fullmatch(g["recipient"]))]
    if len(orgs) != 1 or len(people) != 1:
        raise missing("thời điểm chấm dứt tồn tại và người nhận phần còn lại")
    person, beneficiary = people[0]
    names = [opening["owner"], beneficiary, *children]
    if len({name.casefold() for name in names}) != len(names) or any(
        not all(part[0].isupper() for part in name.split()) for name in names
    ):
        raise missing("danh tính riêng biệt và vai trò của từng người")
    assumptions = [f"{beneficiary} còn sống khi mở thừa kế và nhận di sản",
                   "di chúc không chỉ định người thay thế", "các con không từ chối nhận di sản"]
    return _allocate(_money(net_fact, parse), _money(orgs[0], parse), _money(person, parse),
                     "Tổ chức", beneficiary, children, False, False, missing, assumptions)


def organization_reply(query: str, parse, missing) -> tuple[str, dict] | None:
    """Only handle fixed monetary dispositions with an explicit first-order roster."""
    clauses = [clause.strip() for clause in re.split(r"[;.!?](?=\s|$)", query) if clause.strip()]
    inline = _inline_dispositions(clauses, parse, missing)
    if inline is not None:
        return inline
    # The trigger identifies a grant to an organization. Merely mentioning an
    # organization in another part of an inheritance problem leaves routing intact.
    organization_grant = re.compile(rf"\bcho\s+{_ORGANIZATION}\b", re.I)
    will_clauses = [
        clause for clause in clauses
        if re.search(r"\bdi chúc\b", clause, re.I) and organization_grant.search(clause)
    ]
    # A sole organizational legacy still belongs to the ordinary Article 646 solver.
    if not will_clauses or not any(len(re.findall(r"\bcho\b", clause, re.I)) >= 2 for clause in will_clauses):
        return None
    prefix = _WILL.match(will_clauses[0])
    if len(will_clauses) != 1 or not prefix:
        raise missing("hiệu lực của di chúc và phần tiền định đoạt cho từng người, tổ chức")
    grants = re.split(r",\s+|\s+và\s+(?=\d)", will_clauses[0][prefix.end():])
    bequests = [_GRANT.fullmatch(grant.removeprefix("và ").strip()) for grant in grants]
    if len(bequests) != 2 or any(grant is None for grant in bequests):
        raise missing("hai khoản tiền và từng người, tổ chức được nhận theo di chúc")
    organization = [(g, m) for g in bequests if (m := _ORG_NAME.fullmatch(g["recipient"]))]
    persons = [(g, m) for g in bequests if (m := _NATURAL_RECIPIENT.fullmatch(g["recipient"]))]
    if len(organization) != 1 or len(persons) != 1:
        raise missing("danh tính của tổ chức và cá nhân được nhận theo di chúc")
    (org_grant, org_name), = organization
    (person_grant, person_name), = persons
    org_label = org_grant["recipient"]
    beneficiary = person_name["name"]

    opening = re.match(_OPENING, clauses[0], re.I)
    if not opening:
        raise missing("người để lại di sản và thời điểm mở thừa kế")
    old_code = re.search(r"\b(?:blds|bộ luật dân sự)\s+(?:năm\s+)?(?:1995|2005)\b", query, re.I)
    if int(opening["year"]) < 2017 or old_code:
        raise missing("căn cứ áp dụng BLDS 2015 theo thời điểm mở thừa kế")
    owner = opening["owner"]
    assets = clauses[0][opening.end():].strip().removeprefix(",").strip()
    assets = re.sub(r"^(?:chỉ\s+)?(?:để lại|có)\s+", "", assets, flags=re.I)
    gross = _MONEY.match(assets)
    if not gross or not re.fullmatch(
        rf"\s+(?:đều là )?tài sản riêng,\s*{_NO_OBLIGATIONS}", assets[gross.end():], re.I
    ):
        raise missing("giá trị toàn bộ tài sản riêng và các nghĩa vụ phải thanh toán")
    net = _money(gross, parse)
    org_money = _money(org_grant, parse)
    personal_money = _money(person_grant, parse)
    if net <= 0 or min(org_money, personal_money) <= 0 or org_money + personal_money != net:
        raise missing("tổng các khoản di chúc so với di sản ròng và phần chưa định đoạt")

    takes_personally = re.compile(
        rf"{re.escape(beneficiary)}\s+còn sống(?: (?:tại thời điểm|khi|lúc) mở thừa kế)?"
        r"\s+và nhận (?:phần mình|di sản)", re.I,
    )
    clauses.remove(will_clauses[0])
    clauses.pop(0)
    individual_status = [clause for clause in clauses if takes_personally.fullmatch(clause)]
    if len(individual_status) != 1:
        raise missing("cá nhân hưởng di chúc còn sống khi mở thừa kế và nhận phần di sản")
    clauses.remove(individual_status[0])
    children, protected = _sole_children(clauses, owner, missing)
    org_alive = _organization_at_opening(clauses, org_label, org_name["name"], owner, missing)
    question = re.compile(r"(?:hãy |xin )?(?:chia|tính|xác định|giải thích|cho biết)\b|mỗi người nhận\b", re.I)
    if any(not question.match(clause) for clause in clauses):
        raise missing("ảnh hưởng của dữ kiện phát sinh đến di sản và từng người được hưởng")
    if org_alive and protected:
        raise missing("cách phân bổ phần phải trích cho người hưởng bắt buộc giữa các phần di chúc")

    return _allocate(net, org_money, personal_money, org_label, beneficiary, children,
                     protected, org_alive, missing, [])


def _allocate(net, org_money, personal_money, org_label, beneficiary, children,
              protected, org_alive, missing, assumptions):
    if net <= 0 or min(org_money, personal_money) <= 0 or org_money + personal_money != net:
        raise missing("tổng các khoản di chúc so với di sản ròng và phần chưa định đoạt")
    relation = [(name, HeirRelation.CHILD) for name in children]
    legal_pool = 0 if org_alive else org_money
    legal_rows = first_order_shares(legal_pool, relation) if legal_pool else [
        {"heir_name": name, "amount_vnd": 0} for name in children
    ]
    legal_by_name = {r["heir_name"]: r["amount_vnd"] for r in legal_rows}
    mandatory_min = ceil(Fraction(net * 2, 3 * len(children))) if protected else 0
    allocations = {name: max(mandatory_min, legal_by_name[name]) for name in children}
    mandatory_top_up = sum(allocations.values()) - legal_pool
    if mandatory_top_up > personal_money:
        raise missing("số tiền có thể trích cho người hưởng phần bắt buộc")
    org_final = org_money if org_alive else 0
    personal_final = personal_money - mandatory_top_up
    rows = [
        _row(org_label, org_final, "Điều 613 và Điều 643"),
        _row(beneficiary, personal_final, "Di chúc hợp pháp và Điều 644" if mandatory_top_up else "Di chúc hợp pháp"),
        *[
            _row(
                name,
                allocations[name],
                "Điều 651 và Điều 644" if mandatory_top_up else (
                    "Điểm c khoản 2 Điều 650 và Điều 651" if legal_pool else "Điều 644"
                ),
            )
            for name in children
        ],
    ]
    check_total(net, [r["amount_vnd"] for r in rows])
    check_total(org_money + personal_money, [org_final, legal_pool, personal_final, mandatory_top_up])

    if legal_pool:
        average = Fraction(legal_pool, len(children))
        if average.denominator != 1:
            raise missing("cách xử lý số lẻ dưới một đồng khi chia đều")
        legal_text = (
            f"{org_label} không còn tồn tại khi mở thừa kế. Phần {legal_pool:,} đồng mất hiệu lực theo "
            f"khoản 2 Điều 643. Theo điểm c khoản 2 Điều 650 và khoản 2 Điều 651, chia đều phần này "
            f"cho {len(children)} người con đẻ thuộc hàng thứ nhất, mỗi người {int(average):,} đồng."
        )
    else:
        legal_text = (
            f"{org_label} còn tồn tại khi mở thừa kế theo Điều 613. Khoản định đoạt cho tổ chức giữ "
            "hiệu lực theo khoản 2 Điều 643. Di chúc định đoạt hết tài sản, phần chia theo luật bằng 0."
        )
    if protected:
        protection_text = (
            "Điều 644 bảo đảm cho mỗi người con thuộc diện hưởng bắt buộc đủ 2/3 suất theo "
            f"pháp luật tính trên toàn bộ di sản ({mandatory_min:,} đồng mỗi người, làm tròn lên "
            f"đến đồng nếu có phần lẻ). Đã tính vào mức này phần hưởng theo luật và cần bù tổng "
            f"cộng {mandatory_top_up:,} đồng."
        )
    else:
        protection_text = (
            "Những người thuộc hàng thứ nhất chỉ gồm các con đẻ đã thành niên, có khả năng lao động. "
            "Với dữ kiện này, không trích phần di sản bắt buộc theo Điều 644."
        )
    personal_text = (
        f"Phần di chúc dành cho {beneficiary} vẫn có hiệu lực. "
        + (f"Sau khi bù phần bắt buộc, {beneficiary} nhận {personal_final:,} đồng."
           if mandatory_top_up else f"{beneficiary} nhận đủ {personal_final:,} đồng theo di chúc.")
    )
    articles = [611, 612, 613, 643, 644, 650, 651] if legal_pool else [611, 612, 613, 643, 644]
    estate = f"Di sản ròng là {net:,} đồng tài sản riêng. Đề xác định không có nghĩa vụ tài sản hay chi phí."
    if assumptions:
        estate = f"Đề đã cho di sản ròng {net:,} đồng."
        legal_text = legal_text.replace("con đẻ", "con")
        protection_text = protection_text.replace("con đẻ", "con")
    answer, anchor = _reply(
        [
            estate,
            legal_text,
            protection_text,
            personal_text,
            f"Đối chiếu các phần nhận với di sản ròng. Tổng phân bổ {net:,} đồng.",
        ],
        articles,
        net,
        rows,
        _format_rows(rows, net),
        **({"assumptions": assumptions} if assumptions else {}),
    )
    if assumptions:
        answer = "**Giả định áp dụng**\n\nBảng chia dưới đây chỉ áp dụng nếu " + ", ".join(assumptions) + ".\n\n" + answer
    return answer, anchor
