"""Conservative, corpus-grounded analysis of one statutory clause."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from typing import Sequence

from VietLawAssist_Cloud_V2.backend.civil_compensation import compensation_sections, delay_grounding_issue
from VietLawAssist_Cloud_V2.backend.qppl_clause_structure import (
    Rule, matching_registration_timing, split_statutory_clause,
)
from VietLawAssist_Cloud_V2.backend.qppl_classroom import ClassroomClause, classroom_clause
from VietLawAssist_Cloud_V2.backend.qppl_found_property import found_property_address_branch, found_property_sections
from VietLawAssist_Cloud_V2.backend.qppl_roles import concurrent_role_sections
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.qppl_comparison import reward_contrast
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


_QUOTE = re.compile(r'“([^”]+)”|"([^"]+)"')
_LABELS = {"BLHS2015": "BLHS 2015", "BLDS2015": "BLDS 2015"}
_PENAL = re.compile(r"(?P<condition>Người nào .+?),?\s+thì\s+bị\s+(?P<sanction>phạt [^:]+)\.", re.IGNORECASE)
_CIVIL = re.compile(
    r"(?P<condition>(?:Người |Giao dịch dân sự ).+?)\s+"
    r"(?P<rule>(?:phải được|phải|không được|có quyền|do người đại diện theo pháp luật)\b.+)\.",
    re.IGNORECASE,
)
_NEXT_SENTENCE = re.compile(r"[.!?]\s+[A-ZÀ-ỸĐ]")
_NUMBERED = re.compile(r"(?:^|\n)\s*(?:\d+\.|[a-zđ]\))\s+", re.IGNORECASE)
_REWARD_RULE = re.compile(
    r"Khi (?P<condition>một công việc được hứa thưởng do nhiều người cùng thực hiện "
    r"nhưng mỗi người thực hiện độc lập với nhau),?\s+thì\s+"
    r"(?P<right>người hoàn thành đầu tiên được nhận thưởng)\.",
    re.IGNORECASE,
)
_REWARD_TIE = re.compile(
    r"Khoản 3\.\s+(?P<rule>Trường hợp nhiều người cùng hoàn thành công việc được hứa thưởng "
    r"vào cùng một thời điểm,?\s+thì phần thưởng được chia đều cho những người đó\.)",
    re.IGNORECASE,
)


_VALIDITY_LEAD = re.compile(
    r"(?P<subject>Giao dịch(?: dân sự)?|Hợp đồng) có hiệu lực khi "
    r"(?:có đủ|đáp ứng(?: đủ)?) các điều kiện sau đây:",
    re.IGNORECASE,
)
_VALIDITY_POINT = re.compile(r"[a-zđ]\)\s+(?P<text>.+)", re.IGNORECASE)
_INDEPENDENT_COMMAND = re.compile(
    r"^(?:nghiêm cấm|cấm)\b|\b(?:không được|thì bị phạt|bị xử phạt)\b",
    re.IGNORECASE,
)
VALIDITY_REPAIR_GUIDANCE = (
    "Phần Quy định đang biến điều kiện có hiệu lực thành lệnh cấm tham gia giao dịch. "
    "Hãy nêu các điều kiện về hiệu lực và phạm vi hậu quả trong đúng khoản đang xét."
)


@dataclass(frozen=True)
class QPPLDecision:
    outcome: str
    answer: str
    reason: str
    reference: str | None = None
    early: bool = False
    audit_no_sanction: bool = False
    self_contained_penalty: bool = False
    classroom: ClassroomClause | None = None


def _normal(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split()).rstrip(" .")


def civil_grounding_issue(decision: QPPLDecision, text: str) -> str | None:
    """Check the actor and the scope of the rule before accepting a generated draft."""
    if decision.outcome != "answer" or text == decision.answer:
        return None
    if decision.classroom is not None:
        sections = _answer_sections(text.replace("**", "").replace("__", ""), _BAREM_SECTION)
        if issue := decision.classroom.exception_issue(text):
            return issue
        issue = decision.classroom.scope_issue(
            sections.get("giả định", []),
            sections.get("quy định", []),
            sections.get("chế tài", []),
        )
        consequence = decision.classroom.consequence
        if issue:
            return issue
        if consequence is not None:
            if consequence.fine_amount:
                amount = _fine_amount_in_vnd(consequence.fine_amount)
                shown = {
                    _fine_amount_in_vnd(value[0])
                    for part in sections.get("chế tài", ())
                    for value in _FINE_AMOUNTS.finditer(_schedule_text(part))
                }
                if amount is not None and shown != {amount}:
                    return "Ghi đúng khoản tiền phạt nêu trong đoạn trích và đặt khoản tiền trong mục Chế tài."
            return None
        literal_condition = decision.classroom.condition_prefix is not None
        return _direct_sanction_grounding_issue(text, classroom_condition=literal_condition)
    if decision.audit_no_sanction:
        return _direct_sanction_grounding_issue(text)
    if decision.reason == "delayed_acceptance":
        return delay_grounding_issue(text)
    if decision.reason not in {"found_property", "concurrent_roles"}:
        return None
    draft = normalize_for_search(text)
    if not re.search(r"\b(?:khong|chua) (?:co |quy dinh |neu |dat ra |the hien )?(?:truc tiep )?che tai\b", draft):
        return "Kiểm tra liệu chính khoản đang xét có đặt ra chế tài trực tiếp hay không."
    if decision.reason == "concurrent_roles":
        if not (
            all(s in draft for s in ("phan chia", "quan ly", "di chuc", "thua ke", "thoa thuan"))
            and re.search(r"\bco the\b.{0,50}\b(?:kiem|dong thoi|la)\b", draft)
            and not re.search(r"\b(?:khong the|duong nhien phai|tu y cu|tu quyet dinh)\b", draft)
        ):
            return "Phân biệt hai vai trò và đối chiếu cả hai căn cứ xác định người quản lý di sản."
        return None
    source = normalize_for_search(decision.answer)
    if "tra lai tai san" in source and not re.search(r"\b(?:thong bao|bao tin) hoac (?:hoan|tra) lai\b", draft):
        return "Khi biết địa chỉ, kiểm tra hai cách thực hiện nghĩa vụ với người đánh rơi hoặc bỏ quên."
    if "giao nop" in source and not (
        re.search(r"\b(?:thong bao|bao tin) hoac (?:giao nop|nop|giao)\b", draft)
        and re.search(r"\b(?:uy ban nhan dan|ubnd) (?:cap )?xa\b", draft)
        and re.search(r"\bcong an (?:cap )?xa\b", draft)
        and all(word in draft for word in ("gan nhat", "cong khai", "ket qua", "chu so huu"))
        and not re.search(r"\bnguoi (?:phat hien|nhat duoc) (?:co nghia vu |phai )?thong bao ket qua\b", draft)
    ):
        return "Tách việc báo hoặc giao nộp của người phát hiện và việc thông báo của cơ quan đã nhận tài sản."
    return None


def reward_grounding_issue(decision: QPPLDecision, text: str) -> str | None:
    """Check a draft against the entitlement and comparison actually retrieved."""
    if decision.reason != "reward_entitlement" or text == decision.answer:
        return None
    folded = normalize_for_search(text)
    if not re.search(r"\bdoc lap\b", folded) or re.search(r"\bkhong (?:thuc hien )?doc lap\b", folded):
        return "Nêu đủ điều kiện nhiều người thực hiện công việc một cách độc lập."
    first = r"(?:hoan thanh|lam xong) (?:cong viec )?(?:dau tien|som nhat|truoc tien|truoc nhat|truoc)"
    right = r"(?:(?:co|duoc huong) quyen |duoc )(?:nhan |huong |linh )?(?:phan |tien )?thuong"
    if not re.search(rf"\b{first} (?:thi |la nguoi )?{right}\b", folded) or re.search(
        rf"\b{first} (?:thi )?khong (?:co quyen|duoc)\b", folded
    ):
        return "Đối chiếu lại điều kiện thực hiện độc lập và quyền nhận thưởng của người hoàn thành đầu tiên."
    # A negative first statement does not excuse an invented implicit sanction later.
    for part in re.split(r"[.!?;\n]|\b(?:nhung|tuy nhien|song)\b", text.casefold()):
        clause = normalize_for_search(part)
        for assertion in re.finditer(
            r"\b(?:che tai (?:ngam|gian tiep)|(?:ngam dinh|ham y) (?:rang|cam|la|mot che tai)|"
            r"co the suy ra (?:mot )?che tai)\b", clause,
        ):
            # Only a negation governing this assertion can cancel it.
            if re.search(
                r"\b(?:khong|chua) (?:(?:co |du |co du )?(?:can cu |co so )?(?:de )?"
                r"(?:duoc |the |nen |phai |ton tai )?(?:suy ra |ket luan |co )?(?:mot )?)?$",
                clause[:assertion.start()],
            ):
                continue
            return "Quyền hưởng thưởng không phải chế tài. Không suy ra hình phạt hay lệnh cấm ngầm định."
    no_penalty = (
        r"\b(?:khong|chua) (?:phai (?:la )?|co |neu |dat ra |quy dinh |the hien |bao gom |ghi nhan )?"
        r"(?:truc tiep )?(?:mot )?(?:che tai|hinh phat)\b"
    )
    if not re.search(no_penalty, folded) or re.search(
        r"\b(?:bi (?:ap dung )?|la )(?:(?:mot|hinh thuc) )?(?:che tai|hinh phat)\b",
        re.sub(no_penalty, "", folded),
    ):
        return "Phân biệt quyền nhận thưởng với chế tài. Khoản đang xét không quy định chế tài trực tiếp."
    if "Khoản 3 Điều" in decision.answer:
        tie = re.search(r"\bkhoan 3\b", folded)
        scope = folded[tie.start():] if tie else ""
        if not (
            re.search(r"\b(?:cung (?:mot )?(?:luc|thoi diem)|dong thoi)\b", scope)
            and re.search(r"\b(?:chia deu|nhu nhau|bang nhau)\b", scope)
            and not re.search(r"\b(?:khong (?:duoc )?chia deu|chia theo (?:cong suc|dong gop))\b", scope)
        ):
            return "Đối chiếu riêng trường hợp hoàn thành cùng thời điểm với cách chia thưởng tại khoản 3."
    return None


def _split_rule(text: str, law: str) -> Rule | None:
    if (
        len(text) > 1500 or "\n" in text or ":" in text or ";" in text
        or _NEXT_SENTENCE.search(text) or _NUMBERED.search(text)
    ):
        return None
    if law == "BLHS2015":
        m = _PENAL.fullmatch(text)
        if not m:
            return None
        return Rule(
            m["condition"].rstrip(", "),
            "Cấm thực hiện hành vi được mô tả trong phần giả định khi đủ các điều kiện ở đó.",
            m["sanction"] + ".",
            True,
        )
    if law == "BLDS2015":
        m = _CIVIL.fullmatch(text)
        if not m:
            return None
        return Rule(
            m["condition"].rstrip(", "),
            m["rule"] + ".",
            "Khoản đang xét không nêu chế tài trực tiếp. Muốn xác định hậu quả pháp lý, cần đối chiếu quy định khác.",
            False,
        )
    return None


def _split_validity_conditions(text: str) -> Rule | None:
    """Use a complete exact clause framed as conditions for legal effect."""
    heading, _, remainder = text.partition("\n")
    lead = _VALIDITY_LEAD.fullmatch(heading)
    points = [_VALIDITY_POINT.fullmatch(line) for line in remainder.splitlines()]
    if lead is None or len(points) < 2 or any(point is None for point in points):
        return None
    if any(
        _INDEPENDENT_COMMAND.search(sentence.strip())
        for point in points if point is not None
        for sentence in re.split(r"[.!?;]\s*", point["text"])
    ):
        return None
    return Rule(
        f"Khi các chủ thể xác lập {lead['subject'].lower()}",
        text,
        "Khoản đang xét không nêu chế tài trực tiếp.",
        False,
    )


def _render(rule: Rule, reference: str | None) -> str:
    heading = "Quy định (ngầm định)" if rule.implicit else "Quy định"
    return "\n\n".join((
        f"**Giả định**\n\n{rule.condition.rstrip('.')}.",
        f"**{heading}**\n\n{rule.disposition}",
        f"**Chế tài**\n\n{rule.sanction}",
        f"**Căn cứ:** {reference}." if reference else "**Căn cứ**\n\nCâu mô phỏng trong đề.",
    ))


# Treat a blank-line-delimited statutory block like an explicit quotation.
# Never discard arbitrary text or a second question after the block.
_BLOCK = re.compile(
    r"(?P<lead>[^:\n]{1,250}?(?:toàn văn|nguyên văn|trích|sau đây|sau)[^:\n]*):[ \t]*\r?\n\s*"
    r"(?P<number>\d+)\.[ \t]+(?P<text>.+?)\r?\n[ \t]*\r?\n(?P<task>.+)", re.S | re.I,
)
_STRUCTURE_TASK = re.compile(
    r"(?:phan tich (?:lan luot )?(?:ca hai doan van cua khoan nay|cac dieu kien ve chu the "
    r"o ca hai phia cua quan he) )?(?:hay )?(?:xac dinh|tach|phan tich) "
    r"(?:cac bo phan )?gia dinh quy dinh va che tai"
    r"(?: neu duoc the hien trong (?:chinh )?doan trich)?(?: neu can cu tu cac ve cua doan trich)?"
)


def _block_request(block: re.Match[str]) -> bool:
    lead = normalize_for_search(block["lead"])
    return bool(
        re.fullmatch(
            r"(?:(?:ap dung|theo) (?:blds|bo luat dan su) 2015 "
            r"(?:(?:tai )?ngay \d{1,2} \d{1,2} (?:201[789]|202[0-6]) )?)?"
            r"(?:doc )?(?:toan van|nguyen van|trich) khoan \d+ dieu \d+(?: blds 2015)?",
            lead,
        )
        and _STRUCTURE_TASK.fullmatch(normalize_for_search(block["task"]))
    )


def inspect_qppl(query: str, evidence: Sequence[RetrievedDoc]) -> QPPLDecision:
    if (clause := classroom_clause(query)) is not None and not requests_qppl_application(query):
        consequence = clause.consequence
        if consequence is not None and consequence.kind == "fine":
            rule = Rule(
                consequence.condition,
                f"Quy định được hàm ý là {consequence.implied_conduct} đúng thời hạn. "
                "Mốc thời hạn cụ thể cần điều khoản về thời hạn.",
                consequence.effect + ".",
            )
            return QPPLDecision("answer", _render(rule, None), "classroom_rule", classroom=clause)
        subject = clause.actor[0].upper() + clause.actor[1:] if clause.condition_prefix else clause.actor
        disposition = " ".join(
            f"{subject} {modal} {action}."
            for modal, action in ((clause.modal, clause.action), *clause.companions)
        )
        if clause.excluded:
            disposition += f" Cách xử sự này không áp dụng trong trường hợp {clause.excluded}."
        if clause.permission and normalize_for_search(clause.action).startswith("de nghi "):
            disposition += " Đoạn trích xác định quyền đề nghị. Kết quả giải quyết chưa được xác định."
        sanction = consequence.render() if consequence else "Câu mô phỏng không nêu chế tài trực tiếp."
        if origin := clause.deadline_origin:
            disposition += f" Mốc tính thời hạn là khi {origin}."
        rule = Rule(clause.hypothesis, disposition, sanction)
        return QPPLDecision("answer", _render(rule, None), "classroom_rule", classroom=clause)
    parsed = parse_legal_query(query, mode=ArchetypeMode.QPPL_STRUCTURE)
    compare_reward = reward_contrast(parsed)
    if parsed.out_of_corpus_law_mentioned or (len(parsed.citations) != 1 and not compare_reward):
        return QPPLDecision("clarification", "Cần xác định rõ một điều, khoản và văn bản cần phân tích.", "scope")
    ref = parsed.citations[0]
    matches = [
        d for d in evidence if d.doc_type == "article" and d.exact_match
        and d.law_code == ref.law_code and d.article_number == ref.article_number
    ]
    if len(matches) != 1:
        return QPPLDecision("clarification", "Cần nguyên văn điều khoản để đối chiếu từng bộ phận.", "no_exact_evidence")
    doc = matches[0]
    if not doc.is_active:
        return QPPLDecision(
            "clarification", "Văn bản được dẫn không còn hiệu lực. Vui lòng cho biết thời điểm cần phân tích "
            "hoặc điều khoản hiện hành cần dùng.", "inactive", early=True,
        )
    law_label = _LABELS.get(ref.law_code) or doc.law_name
    if law_label is None:
        return QPPLDecision("clarification", "Vui lòng nêu một khoản cụ thể và nguyên văn phần cần phân tích.", "scope")
    if parsed.historical_laws or re.search(
        r"\b(?:ban goc|ban cu|ban truoc|tai thoi diem|diem [a-z] (?:cua )?khoan)\b", parsed.normalized_ascii
    ):
        return QPPLDecision(
            "clarification", "Cần nguyên văn điểm hoặc phiên bản điều khoản đúng thời điểm để xác định phạm vi.", "scope",
        )
    reference = f"Điều {ref.article_number} {law_label}"
    prefix = ""
    whole = None
    if ref.clause_number is None:
        if ref.law_code == "BLDS2015":
            whole = compensation_sections(doc.content)
        if not whole and _NUMBERED.search(doc.content):
            return QPPLDecision("clarification", "Vui lòng nêu một khoản cụ thể và nguyên văn phần cần phân tích.", "scope")
    else:
        reference = f"Khoản {ref.clause_number} {reference}"
        prefix = f"Khoản {ref.clause_number}."
    if not doc.content.startswith(prefix):
        return QPPLDecision("clarification", "Cần đoạn có đủ chủ thể, điều kiện, ngoại lệ và hậu quả nếu có.", "missing_clause")
    text = doc.content[len(prefix):].strip()
    reward = (
        _REWARD_RULE.fullmatch(text)
        if (ref.law_code, ref.article_number, ref.clause_number) == ("BLDS2015", 572, 2)
        else None
    )
    rule = _split_rule(text, ref.law_code)
    if block := _BLOCK.fullmatch(query.strip()):
        if int(block["number"]) != ref.clause_number or _normal(block["text"]) != _normal(text):
            return QPPLDecision(
                "clarification", "Số khoản hoặc nội dung trích dẫn không khớp khoản được dẫn. "
                "Vui lòng đối chiếu lại nguyên văn.", "quote_mismatch", early=True,
            )
    quotes = [m[1] or m[2] for m in _QUOTE.finditer(query)]
    if quotes:
        if len(quotes) != 1 or _normal(quotes[0]) not in _normal(text):
            return QPPLDecision(
                "clarification", "Trích đoạn không khớp nguyên văn khoản được dẫn. Vui lòng gửi lại đoạn cần phân tích.",
                "quote_mismatch", early=True,
            )
        excerpt = _normal(quotes[0])
        if excerpt != _normal(text):
            if rule and rule.implicit and excerpt == _normal(rule.condition):
                partial = Rule(
                    rule.condition, rule.disposition,
                    "Còn thiếu phần chế tài trong trích đoạn. Vui lòng cung cấp phần còn lại của khoản.",
                    True,
                )
                return QPPLDecision("clarification", _render(partial, reference), "missing_sanction", reference, True)
            return QPPLDecision(
                "clarification", "Trích đoạn còn thiếu một phần điều kiện, cách xử sự hoặc chế tài của khoản. "
                "Vui lòng bổ sung phần còn lại.", "partial_quote", early=True,
            )
    if whole:
        reason = "delayed_acceptance" if text.startswith("Bên có quyền chậm tiếp nhận ") else "civil_compensation"
        return QPPLDecision("answer", _render(Rule(*whole, implicit=False), reference), reason, reference)
    if ref.law_code == "BLDS2015" and ref.clause_number == 1:
        if ref.article_number == 230:
            sections = found_property_sections(query, text)
            if sections:
                return QPPLDecision("answer", _render(Rule(*sections, False), reference), "found_property", reference)
        if ref.article_number == 657:
            sections = concurrent_role_sections(text)
            if sections:
                return QPPLDecision("answer", _render(Rule(*sections, False), reference), "concurrent_roles", reference)
            return QPPLDecision("clarification", "Cần nguyên văn về hai vai trò để xác minh việc kiêm nhiệm.", "scope")
    if ref.law_code == "BLDS2015" and (validity := _split_validity_conditions(text)) is not None:
        return QPPLDecision("answer", _render(validity, reference), "validity_conditions", reference)
    if reward:
        condition = reward["condition"]
        right = reward["right"]
        reward_rule = Rule(
            condition[0].upper() + condition[1:],
            f"Quy phạm xác lập rằng {right}. Quyền hưởng thưởng tương ứng với nghĩa vụ trả thưởng.",
            "Khoản này không quy định chế tài trực tiếp.",
            False,
        )
        answer = _render(reward_rule, reference)
        reason = "reward_entitlement"
        if compare_reward:
            comparison = _REWARD_TIE.fullmatch(doc.comparison_content or "")
            if comparison is None:
                reason = "reward_comparison_missing"
                answer += "\n\n**Đối chiếu**\n\nChưa có đoạn chính văn cần thiết để đối chiếu Khoản 3 Điều 572 BLDS 2015."
            else:
                answer += (
                    f"\n\n**Đối chiếu**\n\nKhoản 3 Điều 572 BLDS 2015. {comparison['rule']}"
                )
        return QPPLDecision("answer", answer, reason, reference)
    if doc.verification_status == "verified_official":
        if composed := split_statutory_clause(text, ref.law_code):
            registration = None
            if ref.law_code == "BLDS2015" and ref.clause_number is not None and doc.comparison_content:
                registration = matching_registration_timing(text, ref.clause_number, doc.comparison_content)
            comparison_note = ""
            if registration:
                number, provision = registration
                composed = replace(
                    composed,
                    condition=(
                        composed.condition
                        + " Phạm vi mốc nhận tài sản là động sản mà luật không quy định đăng ký quyền sở hữu."
                    ),
                )
                comparison_note = (
                    f"\n\n**Đối chiếu**\n\nKhoản {number} Điều {ref.article_number} {law_label}. {provision}"
                )
            return QPPLDecision(
                "answer", _render(composed, reference) + comparison_note, "structured_clause", reference,
                audit_no_sanction=composed.audit_no_sanction and requests_clause_structure_only(query),
                self_contained_penalty=_has_self_contained_penalty(composed),
            )
    if rule is None:
        if ":" in text or _NUMBERED.search(text) or "\n" in text:
            return QPPLDecision(
                "clarification", "Khoản có nhiều trường hợp hoặc điểm. Vui lòng chọn hoặc trích nguyên văn từng điểm "
                "cần phân tích để gắn điều kiện và chế tài cho đúng trường hợp.", "multi_case", reference,
            )
        return QPPLDecision(
            "clarification", "Khoản này chưa cho thấy một cách xử sự và điều kiện áp dụng đủ rõ để tách chắc chắn. "
            "Vui lòng bổ sung nguyên văn quy phạm cần phân tích.", "unclear_rule", reference,
        )
    return QPPLDecision("answer", _render(rule, reference), "exact_rule", reference)


_SECTION_LABEL = re.compile(
    r"^[ \t]*(?:#{1,6}[ \t]+)?(?:\d+[.)][ \t]+)?(?:\*\*)?"
    r"(?P<name>Giả định|Quy định|Chế tài|Căn cứ)(?:[ \t]+\([^)\n]{1,40}\))?"
    r"[ \t]*(?:\*\*)?[ \t]*(?:(?::|[–—]|-(?=[ \t]|$|\*\*))[ \t]*(?:\*\*)?[ \t]*|(?=$))",
    re.IGNORECASE | re.MULTILINE,
)
_VND_SCALE_DIGITS = {"nghìn": 3, "ngàn": 3, "triệu": 6, "tỷ": 9}
_VND_SCALE = "|".join(_VND_SCALE_DIGITS)
_FINE_AMOUNT = (
    rf"(?:[0-9]+(?:[. ][0-9]{{3}})*(?:,[0-9]+)? (?:{_VND_SCALE})"
    r"|[0-9]+(?:[., ][0-9]{3})*) đồng"
)
_FINE_AMOUNTS = re.compile(_FINE_AMOUNT)
_JAIL_DURATION = r"\d+(?:[., ]\d{3})* (?:tháng|năm)(?: tù)?"
_PENAL_SCHEDULE = re.compile(
    rf"phạt tiền (?:từ |đến |tới )?{_FINE_AMOUNT}(?:(?: đến| tới) {_FINE_AMOUNT})?"
    rf"|phạt tù (?:từ |đến |tới )?{_JAIL_DURATION}(?:(?: đến| tới) {_JAIL_DURATION})?"
)
_RULE_COMMENT = re.compile(
    r"(?:cam tuyet doi )?khong co (?:quy dinh )?cam tuyet doi"
    r"(?: trong (?:khoan (?:dang xet|nay)|khoan \d+(?: dieu \d+(?: blhs(?: \d+)?)?)?))?"
)
_SECTION_SENTENCE = re.compile(r"[;]|[.!?](?=\s|$)")
_LIST_ITEM = re.compile(r"^[ \t]*(?:[-*•]|\d+[.)])[ \t]+", re.MULTILINE)
_PENALTY_JOIN = re.compile(r"\s+(?:hoặc|và)\s+")
_OTHER_PENALTY = re.compile(r"(?:phạt )?(?:cảnh cáo|cải tạo không giam giữ (?:đến|tới) \d+ (?:tháng|năm))")
_PENALTY_DEPENDENCY = re.compile(
    r"\b(?:điều|khoản)\s+(?:\d+[a-z]?|này|trên|trước|sau)\b|\bđiểm\s+[a-zđ]\b"
    r"|\b(?:nêu|quy định)\s+(?:trên|dưới đây)\b"
    r"|\b(?:bộ luật|luật|nghị định)\s+(?:này|khác|số \d)\b|\btrừ\s+(?:trường hợp|khi)\b",
    re.I,
)
_PENALTY_LABEL = re.compile(r"^\s*(?:chế tài|hình phạt|khung hình phạt)\s*:\s*", re.IGNORECASE)
_PENALTY_PREFIX = re.compile(r"^(?:có thể bị |bị )")


def _section_pieces(text: str):
    # Strip Markdown list markers before sentence splitting, but do not split wrapped sentences.
    text = text.replace("\r\n", "\n").replace("**", "")
    for paragraph in re.split(r"\n[ \t]*\n", text):
        for item in _LIST_ITEM.split(paragraph):
            yield from _SECTION_SENTENCE.split(" ".join(item.split()))


def _schedule_text(text: str) -> str:
    text = re.sub(r"\b(đồng|tháng|năm)\s*[-–—]\s*(?=\d)", r"\1 đến ", _normal(text))
    return " ".join(text.replace(":", " ").split())


def _fine_amount_in_vnd(amount: str) -> str | None:
    value = amount.removesuffix(" đồng")
    number, _, unit = value.rpartition(" ")
    display_digits = str.maketrans("", "", "., ")
    if unit not in _VND_SCALE_DIGITS:
        return value.translate(display_digits)

    whole, _, fraction = number.partition(",")
    fraction = fraction.rstrip("0")
    scale = _VND_SCALE_DIGITS[unit]
    if len(fraction) > scale:
        return None
    return whole.translate(display_digits) + fraction.ljust(scale, "0")


def _penalty_signature(text: str) -> str | None:
    if text.startswith("phạt tiền "):
        # Replace from right to left so the original offsets stay valid.
        for amount in reversed(list(_FINE_AMOUNTS.finditer(text))):
            vnd = _fine_amount_in_vnd(amount[0])
            if vnd is None:
                return None
            text = f"{text[:amount.start()]}{vnd} đồng{text[amount.end():]}"

    normalized = normalize_for_search(text).replace(" toi ", " den ")
    normalized = re.sub(r"^(phat (?:tien|tu)) tu (?=.*\bden\b)", r"\1 ", normalized)
    return re.sub(r"\b\d+\b", lambda match: match[0].lstrip("0") or "0", normalized)


def _positive_penalties(piece: str, *, allow_other: bool = False) -> set[str] | None:
    signatures = set()
    for option in _PENALTY_JOIN.split(piece):
        term = _PENALTY_PREFIX.sub("", option)
        if _PENAL_SCHEDULE.fullmatch(term):
            signature = _penalty_signature(term)
            if signature is None:
                return None
            signatures.add(signature)
        elif not (allow_other and _OTHER_PENALTY.fullmatch(term)):
            # One unrecognized option can set the scope for the entire list, including negation.
            return None
    return signatures


def _has_self_contained_penalty(rule: Rule) -> bool:
    if not rule.penal_alternatives or _PENALTY_DEPENDENCY.search(f"{rule.condition}\n{rule.sanction}"):
        return False
    for option in re.split(r",\s+|\s+(?:hoặc|và)\s+", _schedule_text(rule.sanction)):
        if " từ " in option and not re.search(r"\b(?:đến|tới)\b", option):
            return False
        if _positive_penalties(option, allow_other=True) is None:
            return False
    return True


def _answer_sections(answer: str, label_pattern: re.Pattern[str] = _SECTION_LABEL) -> dict[str, list[str]]:
    headings = list(label_pattern.finditer(answer))
    sections: dict[str, list[str]] = {}
    for index, match in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(answer)
        sections.setdefault(match["name"].casefold(), []).append(answer[match.end():end])
    return sections


_BAREM_SECTION = re.compile(
    r"(?:^|(?<=[.!?;]))[ \t]*(?:#{1,6}[ \t]+)?"
    r"(?:(?:[-+*•]|\d+[.)])[ \t]+|\|[ \t]*)?"
    r"(?P<name>Giả định|Quy định|Chế tài|Căn cứ|Giải thích|Đối chiếu|Kết luận|Ví dụ|"
    r"Nguồn tham khảo|Tài liệu tham khảo)"
    r"(?:[ \t]+\([^)\n]{1,40}\))?[ \t]*"
    r"(?::|[–—]|\|[ \t]*|-(?=[ \t]|$)|là[ \t]+|(?=$))",
    re.IGNORECASE | re.MULTILINE,
)
_BAREM_EMPTY = {
    "gia dinh", "quy dinh", "che tai", "cac bo phan", "dieu kien ap dung",
    "quy tac xu su", "hau qua phap ly", "tbd", "na", "n a",
    "noi dung", "dien noi dung", "chua dien", "bo sung sau", "phan tich",
}


def qppl_barem_issue(answer: str) -> str | None:
    """Require separate content for each component in the exam answer."""
    text = unicodedata.normalize("NFC", answer).replace("**", "").replace("__", "")
    sections = _answer_sections(text, _BAREM_SECTION)
    missing = []
    for name in ("giả định", "quy định", "chế tài"):
        # Heading punctuation and a restatement of a textbook definition do not
        # identify the part played by the clause. An explicit absence can do so.
        fragments = [normalize_for_search(part) for part in sections.get(name, ())]
        if not any(fragment and fragment not in _BAREM_EMPTY for fragment in fragments):
            missing.append(name)
    if missing:
        return (
            "Nêu nội dung cụ thể của từng bộ phận quy phạm. "
            "Cần làm rõ: " + ", ".join(missing) + "."
        )
    return None


_SANCTION = r"(?:che tai|hinh phat|muc phat|phat tien|phat tu)"
_SANCTION_DENIAL = re.compile(
    rf"\b(?:khong|chua) (?:he )?(?:duoc |bi |the )?"
    rf"(?:(?:de cap den|dat ra|quy dinh|neu|ap dung|bao gom|the hien|ghi nhan|co|phai|suy ra) )?"
    rf"(?:la )?(?:mot )?(?:truc tiep )?{_SANCTION}(?: (?:hay|hoac|va) {_SANCTION})*\b"
    rf"|\b{_SANCTION}(?: truc tiep| rieng)? (?:khong|chua) (?:duoc )?(?:quy dinh|neu|dat ra|ap dung)\b"
)
_SANCTION_ASSERTION = re.compile(
    r"\b(?:che tai (?:la|gom|ngam dinh|gian tiep|duoc ap dung)|"
    r"(?:co|quy dinh|dat ra|la|chiu|ap dung) (?:mot )?che tai|"
    r"bi (?:xu )?phat|phat (?:tien|tu)|muc phat|hinh phat)\b"
)
_SHORT_SANCTION_DENIAL = re.compile(r"(?:khong|chua)(?: co| neu| quy dinh| de cap| dat ra)?(?: truc tiep)?")
_CONTRAST = re.compile(r"\b(?:nhung|tuy nhien|song)\b")
_CIVIL_SANCTION_EFFECT = re.compile(
    r"\b(?:vo hieu|phai (?:tu(?: minh)? )?boi thuong|buoc (?:boi thuong|hoan tra)|tich thu)\b"
)



def _sanction_sentences(text: str):
    for piece in _section_pieces(text):
        yield from _CONTRAST.split(normalize_for_search(piece))


_CLASSROOM_SANCTION_DENIAL = re.compile(
    rf"(?:{_SANCTION_DENIAL.pattern})|"
    r"\b(?:khong|chua) (?:neu|quy dinh|de cap|the hien) (?:hau qua|he qua)(?: phap ly)? "
    r"(?:neu|khi) (?:khong (?:thuc hien|tuan thu)(?: nghia vu| quy dinh)?|qua han|vi pham)\b"
)


def _direct_sanction_grounding_issue(answer: str, *, classroom_condition: bool = False) -> str | None:
    denial = _CLASSROOM_SANCTION_DENIAL if classroom_condition else _SANCTION_DENIAL
    sections = _answer_sections(answer)
    pieces = list(_sanction_sentences(_SECTION_LABEL.sub(" ", answer)))
    denial_found = False
    for piece in pieces:
        without_denial, count = denial.subn("", piece)
        if _SANCTION_ASSERTION.search(without_denial):
            return "Khoản đang xét không nêu chế tài trực tiếp. Giữ điều kiện và hệ quả của khoản trong đúng phần."
        denial_found |= bool(count)

    sanctions = [section for section in sections.get("chế tài", ()) if section.strip()]
    if sanctions:
        denial_found = True
        for section in sanctions:
            section_denial = False
            for piece in _sanction_sentences(section):
                if _SHORT_SANCTION_DENIAL.fullmatch(piece.strip()) or denial.search(piece):
                    if classroom_condition and _CIVIL_SANCTION_EFFECT.search(denial.sub("", piece)):
                        return "Đoạn trích không đặt ra hậu quả pháp lý riêng khi vi phạm yêu cầu này."
                    section_denial = True
                elif _CIVIL_SANCTION_EFFECT.search(piece):
                    return "Không gán hệ quả pháp lý hoặc nghĩa vụ trong quy định thành chế tài riêng của khoản."
            denial_found &= section_denial
    if not denial_found:
        return "Nêu rõ khoản đang xét không quy định chế tài trực tiếp."
    return None


_VALIDITY_AS_BAN = re.compile(
    r"^(?:(?:quy pham|dieu luat) nay )?(?:nghiem cam|cam) "
    r"(?:"
    r"(?:hanh vi )?(?:giao dich(?: dan su)?|hop dong) (?:(?:khi|neu|trong truong hop) )?"
    r"(?:khong (?:co du|du|dap ung(?: du)?)|thieu) (?:cac )?dieu kien\b"
    r"|(?=.*\b(?:tham gia|xac lap|thuc hien) (?:giao dich|hop dong)\b)"
    r"(?=.*\b(?:khong (?:co|du) nang luc|thieu nang luc|khong (?:hoan toan )?tu nguyen"
    r"|khong (?:du|dap ung) (?:cac )?dieu kien)\b)"
    r")"
)


def states_validity_conditions_as_prohibition(answer: str) -> bool:
    """Find a direct participation ban in the disposition, excluding cited or quoted text."""
    # A Markdown heading immediately followed by an inline label has no text of its own.
    dispositions = [section for section in _answer_sections(answer).get("quy định", []) if section.strip()]
    return len(dispositions) == 1 and any(
        _VALIDITY_AS_BAN.match(normalized)
        and not re.search(r'["“”‘’«»]', piece)
        and not re.search(r"\btheo (?:khoan \d+ )?dieu \d+\b", normalized)
        for piece in _section_pieces(dispositions[0])
        if (normalized := normalize_for_search(piece))
    )


def repeats_penalty_as_qppl_disposition(answer: str) -> bool:
    """Check that the disposition contains only schedules affirmed in the sanction section."""
    sections = _answer_sections(answer)
    rules, sanctions = sections.get("quy định", []), sections.get("chế tài", [])
    if len(rules) != 1 or len(sanctions) != 1:
        return False

    declared: set[str] = set()
    for raw in _section_pieces(sanctions[0]):
        clause = _PENALTY_LABEL.sub("", raw)
        if clause.strip().endswith(":"):
            # An unrecognized introduction can qualify the following list.
            return False
        terms = _positive_penalties(_schedule_text(clause), allow_other=True)
        if terms:
            declared.update(terms)
    if not declared:
        return False

    rule_penalties: set[str] = set()
    for raw in _section_pieces(rules[0]):
        piece = _schedule_text(raw)
        if not piece or _RULE_COMMENT.fullmatch(normalize_for_search(piece)):
            continue
        terms = _positive_penalties(piece)
        if not terms:
            return False
        rule_penalties.update(terms)
    return bool(rule_penalties) and rule_penalties <= declared


def matches_exact_qppl_answer(query: str, evidence: Sequence[RetrievedDoc], answer: str) -> bool:
    """Check every part of the fallback against the exact clause used to derive it."""
    expected = inspect_qppl(query, evidence)
    return expected.outcome == "answer" and answer == expected.answer


_CLAUSE_PART = (
    r"(?:gia dinh|quy dinh|che tai|dieu kien (?:ap dung|phat sinh)|"
    r"pham vi ap dung|ngoai le|he qua phap ly|nghia vu(?: boi thuong)?)"
)
_INTERNAL_DISTINCTION = re.compile(
    rf"(?:hay )?phan biet {_CLAUSE_PART} (?:va|voi) {_CLAUSE_PART}"
    r"(?: (?:cua|trong) (?:chinh )?(?:khoan|quy pham) (?:nay|dang xet))?"
)


_APPLICATION_REQUEST = re.compile(
    r"\b(?:co (?:phai )?chiu|chiu) (?:trach nhiem (?:hinh su|hanh chinh|dan su)|tnhs)\b"
    r"|\bbi (?:xu phat|truy cuu|xu ly)(?: (?:the nao|nhu the nao|khong))\b"
    r"|\btuoi thi (?:sao|the nao)\b"
    r"|\b(?:roi|sau do|tiep theo|dong thoi|va) (?:hay )?(?:cho biet|xac dinh|tinh|ket luan) "
    r"(?!(?:(?:tung|cac|ba) )?bo phan\b|gia dinh\b|quy dinh\b|che tai\b|dieu kien\b|ngoai le\b)",
)


def requests_qppl_application(query: str) -> bool:
    block = _BLOCK.fullmatch(query.strip())
    task = block["task"] if block else _QUOTE.sub("", query)
    # Asking whether the provision itself specifies a fine is part of the
    # sanction analysis. Keep any extra request about a person's liability.
    normalized = normalize_for_search(task)
    normalized = re.sub(
        r"\bva cho biet (?:dieu|khoan) (?:luat nay|nay|\d+) co quy dinh "
        r"(?:viec )?phat tien hanh chinh (?:hay )?khong\b", " ", normalized,
    )
    return bool(_APPLICATION_REQUEST.search(normalized))


_CIVIL_CASE_TIMING = re.compile(
    r"\b(?:nam (?:19|20)\d{2}|(?:ngay )?\d{1,2} \d{1,2} (?:19|20)\d{2}|"
    r"chuyen tiep|truoc ngay co hieu luc|thoi diem co hieu luc)\b"
)
_DELAYED_ACCEPTANCE_FACTS = re.compile(
    r"\b(?:nguoi (?:mua|ban|nhan hang|giao hang)|ben (?:mua|ban|dat hang|giao hang|nhan hang)|"
    r"nhan (?:hang )?(?:som|muon|truoc han|sau han)|giao (?:hang )?(?:som|muon|truoc han|sau han)|"
    r"tu choi (?:tiep )?nhan|gia han|thoa thuan khac)\b"
    r"|\b(?:da|chua) (?:ganh|chiu) (?:rui ro|chi phi)\b"
)


def civil_structure_scope(query: str, reason: str) -> bool:
    """Limit complete civil-rule analyses to tasks covered by the rendered sections."""
    text = normalize_for_search(query)
    if reason == "reward_entitlement":
        # A comparison of equal finish times is part of the supplied rule
        # only when the second passage has also been retrieved and matched.
        if requests_qppl_application(query) or re.search(
            r"\b(?:trieu|dong viet nam|bao nhieu|muc thuong|tinh tien|hay tinh|moi nguoi duoc|"
            r"rut lai|huy bo|hop tac|cung lam|cung thuc hien chung|thoa thuan khac|tranh chap|"
            r"vi du|minh hoa|tinh huong|van dung|ap dung|gia su|nhan xet|kien|giai quyet|"
            r"het han|thoi hieu|thoi han|truoc ngay|sau ngay|giao dich|thuc tien|"
            r"(?:phan tich|tach|xac dinh) (?:rieng |ca )?khoan 3|"
            r"khoan (?![23]\b)\d+|dieu (?!572\b)\d+)\b", text,
        ):
            return False
        if re.search(r"\b(?:doi chieu|so sanh|chia thuong|cung luc|khoan 3)\b", text):
            if not reward_contrast(parse_legal_query(query, mode=ArchetypeMode.QPPL_STRUCTURE)):
                return False
        return bool(re.search(r"\b(?:bo phan|gia dinh|che tai|cau truc|co cau|phan tich quy pham)\b", text))
    if requests_qppl_application(query) or re.search(
        r"\b(?:so sanh|lien he|vi du|minh hoa|ap dung vao|ap dung cho|giai quyet|tranh chap|"
        r"tinh huong|thuc tien|bao nhieu|muc phat|muc boi thuong|tinh tien|doi chieu|"
        r"nhan xet|danh gia|gia su|gia dinh rang|toi phai|toi co|theo ban|ngoai ra|"
        r"co (?:phai|duoc) (?:boi thuong|chiu|nhan|tra|nop)|ben [a-z]|"
        r"xu ly|thoi hieu|khoi kien|xac lap quyen so huu|thuong cho|chia gia tri)\b", text,
    ):
        return False
    without_law_year = re.sub(r"\b(?:blds|bo luat dan su) (?:nam )?2015\b", "", text)
    if _CIVIL_CASE_TIMING.search(without_law_year):
        return False
    if reason == "found_property" and (
        found_property_address_branch(query) is None
        or re.search(r"\b(?:rui ro|chi phi|boi thuong|phat tien)\b", text)
    ):
        return False
    if reason == "delayed_acceptance" and _DELAYED_ACCEPTANCE_FACTS.search(text):
        return False
    return bool(re.search(r"\b(?:cau truc|co cau|bo phan|gia dinh|che tai|phan tich (?:quy pham|qppl))\b", text))


def requests_clause_structure_only(query: str) -> bool:
    """Do not turn an additional case question into a statutory recitation."""
    if requests_qppl_application(query):
        return False
    if block := _BLOCK.fullmatch(query.strip()):
        return _block_request(block)
    if _QUOTE.search(query) or re.search(r"\b(?:nếu|giả sử|giả dụ)\b", query, re.I):
        return False
    normalized = " ".join(
        clause for sentence in re.split(r"[.!?;\n]", query)
        if (clause := normalize_for_search(sentence)) and not _INTERNAL_DISTINCTION.fullmatch(clause)
    )
    return not re.search(
        r"\b(?:ngoai ra|ap dung|doi chieu|tinh huong|tinh so|truong hop|vi du|minh hoa|"
        r"giai thich|tai sao|so sanh|neu ly do|nhan xet|cho biet them|bao nhieu|"
        r"thuc te|trach nhiem cua|thoa thuan|phan biet|thuc tien|neu co|nguoi sau)\b",
        normalized,
    )
