"""Conservative, corpus-grounded analysis of one statutory clause."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Sequence

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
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


@dataclass(frozen=True)
class Rule:
    condition: str
    disposition: str
    sanction: str
    implicit: bool


@dataclass(frozen=True)
class QPPLDecision:
    outcome: str
    answer: str
    reason: str
    reference: str | None = None
    early: bool = False


def _normal(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split()).rstrip(" .")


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


def _render(rule: Rule, reference: str) -> str:
    heading = "Quy định (ngầm định)" if rule.implicit else "Quy định"
    return "\n\n".join((
        f"**Giả định**\n\n{rule.condition}.",
        f"**{heading}**\n\n{rule.disposition}",
        f"**Chế tài**\n\n{rule.sanction}",
        f"**Căn cứ:** {reference}.",
    ))


def inspect_qppl(query: str, evidence: Sequence[RetrievedDoc]) -> QPPLDecision:
    parsed = parse_legal_query(query, mode=ArchetypeMode.QPPL_STRUCTURE)
    if len(parsed.citations) != 1 or parsed.out_of_corpus_law_mentioned:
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
    if ref.law_code not in _LABELS or ref.clause_number is None:
        return QPPLDecision("clarification", "Vui lòng nêu một khoản cụ thể và nguyên văn phần cần phân tích.", "scope")
    if parsed.historical_laws or re.search(
        r"\b(?:ban goc|ban cu|ban truoc|tai thoi diem|diem [a-z] (?:cua )?khoan)\b", parsed.normalized_ascii
    ):
        return QPPLDecision(
            "clarification", "Cần nguyên văn điểm hoặc phiên bản điều khoản đúng thời điểm để xác định phạm vi.", "scope",
        )
    reference = f"Khoản {ref.clause_number} Điều {ref.article_number} {_LABELS[ref.law_code]}"
    prefix = f"Khoản {ref.clause_number}."
    if not doc.content.startswith(prefix):
        return QPPLDecision("clarification", "Cần đoạn có đủ chủ thể, điều kiện, ngoại lệ và hậu quả nếu có.", "missing_clause")
    text = doc.content[len(prefix):].strip()
    rule = _split_rule(text, ref.law_code)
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


def repeats_penalty_as_qppl_disposition(answer: str) -> bool:
    """Check that the disposition contains only schedules affirmed in the sanction section."""
    headings = list(_SECTION_LABEL.finditer(answer))
    sections: dict[str, list[str]] = {}
    for index, match in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(answer)
        sections.setdefault(match["name"].casefold(), []).append(answer[match.end():end])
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
