"""Parse common Vietnamese statutory forms without changing their legal conditions."""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    condition: str
    disposition: str
    sanction: str
    implicit: bool = False
    audit_no_sanction: bool = False
    penal_alternatives: bool = False


_NO_SANCTION = "Phần điều khoản đang xét không nêu chế tài trực tiếp."
_IMPLICIT_BAN = "Cấm thực hiện hành vi được mô tả ở phần giả định khi đủ các điều kiện đã nêu."
_NEXT_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÀ-ỸĐ])")
_NUMBERED = re.compile(r"(?<!\w)(?:khoản\s+)?\d{1,2}\.\s+(?=[A-ZÀ-ỸĐ])", re.I)
_POINT = re.compile(r"(?P<letter>[a-zđ])\)\s+(?P<text>.+[.;])", re.I)
_POINT_ORDER = "abcdđeghiklmnopqrstuvxyz"
_CIRCUMSTANCE = r"(?:trong trường hợp|trường hợp|nếu|khi)"
_MODAL = re.compile(
    r"\b(?:chỉ có thể|chỉ được|không được|không phải|không có quyền|phải(?: được)?|"
    r"có quyền(?!\s+khác\b)|có nghĩa vụ|có trách nhiệm|có thể|được hưởng|được phép)\b",
    re.I,
)
_CONSEQUENCE = re.compile(
    r"\b(?:có hiệu lực|không phát sinh hiệu lực|không có hiệu lực|không có giá trị pháp lý|"
    r"vô hiệu|được trả lại|được trừ|thuộc về|được nhận|được bảo vệ|được khôi phục)\b",
    re.I,
)
_INVALIDITY = re.compile(
    r"^(?P<subject>[^,.!?]{0,90}?)(?:vô hiệu|không có hiệu lực|không phát sinh hiệu lực|không có giá trị pháp lý)"
    r"(?=$|[.,;\s])",
    re.I,
)
_EFFECT_TEXT = re.compile(
    r"\b(?:không (?:có|đủ|đáp ứng|tuân thủ|được đăng ký|thực hiện|đăng ký)|thiếu|vượt quá)\b", re.I
)
_REMEDIATION = re.compile(
    r"^(?P<subject>[^,.!?]{0,90}?)(?:phải(?: được)? bồi thường|phải chịu trách nhiệm dân sự|buộc bồi thường)\b", re.I
)
_CONDITIONAL_MODAL = re.compile(r"\b(?:không|có quyền|có thể|chỉ|chưa)\b", re.I)
_UNBOUND_PENALTY = re.compile(r"\b(?:bị phạt|bị xử phạt|buộc tịch thu)\b", re.I)
_NO_COMPENSATION = re.compile(r"\bkhông phải (?:bồi thường|chịu trách nhiệm dân sự)\b", re.I)
_EXCUSE = re.compile(
    r"\b(?:bất khả kháng|lỗi (?:của )?bên bị thiệt hại|lỗi của bên có quyền|"
    r"không có thiệt hại|không vi phạm nghĩa vụ|thỏa thuận khác|luật có quy định khác)\b", re.I
)
_REMEDY_LINK = re.compile(r"\b(?:tại|của) khoản này\b", re.I)
_BREACH = re.compile(r"\bvi phạm nghĩa vụ\b", re.I)
_DAMAGE = re.compile(r"\b(?:gây(?: ra)? thiệt hại|thiệt hại.+gây ra)\b", re.I)
_DEPOSIT_DEFAULT = re.compile(r"\bbên (?:nhận )?đặt cọc từ chối .+\bhợp đồng\b", re.I)
_DEPOSIT_EFFECT = re.compile(
    r"^(?:tài sản đặt cọc thuộc về|(?:bên nhận đặt cọc )?phải trả.+tài sản đặt cọc)\b", re.I
)
_PENAL_FORM = re.compile(
    r"(?P<condition>người nào\b.+?)\s*,?\s+thì\s+bị\s+"
    r"(?P<penalty>phạt\b[^:]+)", re.I,
)
_ADMIN_FORM = re.compile(
    r"(?P<penalty>phạt tiền từ\s+.+?)\s+đối với\s+(?P<condition>.+)", re.I,
)
_ADMIN_LAWS = {"ND1442021", "ND1682024", "ND2822025", "XLVPHC2012"}
_ALTERNATIVES = re.compile(r"\bmột trong các (?:trường hợp|hành vi(?: vi phạm)?) sau đây$", re.I)
_IF_THEN = re.compile(r"(?P<condition>.+?)\s*,?\s+thì\s+(?P<effect>.+)", re.I)
_BRANCH_BOUNDARY = re.compile(rf"\s*;\s+(?={_CIRCUMSTANCE}\b)", re.I)
_BAN = re.compile(r"^(?:nghiêm cấm|cấm)\b", re.I)
_DUTY_LIST = re.compile(r"\b(?:các điều kiện|các nghĩa vụ|các quyền) sau đây$", re.I)
_VALIDITY = re.compile(r"^(?P<subject>.+?)\s+có hiệu lực\s+(?:khi|nếu)\b", re.I)
_EXCEPTION = re.compile(r"[,;]\s+trừ (?:trường hợp|khi)\s+", re.I)
_TIME_ORIGIN = r"(?:kể từ|từ)\s+(?:thời điểm|ngày|lúc|khi)\s+"
_LIMITATION_PERIOD = re.compile(
    rf"Thời hiệu khởi kiện (?:để )?(?P<claim>yêu cầu [^,;]+?) là "
    rf"\d+ (?:ngày|tháng|năm),\s+{_TIME_ORIGIN}[^;]+\.",
    re.I,
)
_EFFECTIVE_DATE = re.compile(rf"(?P<subject>[^,;]+?)\s+có hiệu lực\s+{_TIME_ORIGIN}\S[^,;]*", re.I)
_RECEIPT_EFFECT = re.compile(
    rf"(?P<contract>hợp đồng [^,;]+?) động sản có hiệu lực {_TIME_ORIGIN}"
    r"(?:bên [^,;]+? )?nhận (?:tài sản|động sản)",
    re.I,
)
_REGISTRATION_EFFECT = re.compile(
    r"Khoản (?P<number>[1-9]\d?)\.\s+(?P<body>(?:đối với )?động sản "
    r"(?:mà luật có quy định|phải) đăng ký quyền sở hữu(?:,\s*(?:thì )?|\s+thì )"
    rf"(?P<contract>hợp đồng [^,;]+?) có hiệu lực {_TIME_ORIGIN}đăng ký(?: quyền sở hữu)?\.)",
    re.I,
)
_RISK_PHASES = re.compile(
    r"(?:(?P<scope>đối với [^,;]+),\s+)?"
    r"(?P<earlier_party>[^,;]+?)\s+chịu rủi ro\b[^,;]*?\s+(?P<before>(?:trước khi|cho đến khi)\s+[^,;]+?)"
    r"\s*[,;]\s*"
    rf"(?P<later_party>[^,;]+?)\s+chịu rủi ro\b[^,;]*?\s+(?P<after>{_TIME_ORIGIN}[^,;]+)",
    re.I,
)
_DEFINITION = re.compile(
    r"(?P<term>[^,;]+?)\s+là\s+"
    r"(?P<definition>(?P<category>người|cá nhân|chủ thể|tổ chức|pháp nhân|sự|việc)\s+[^;]+)",
    re.I,
)
_STATUS = re.compile(
    r"(?P<subject>[^,;]+?)\s+(?:không\s+)?được\s+(?:coi|xem)\s+là\s+[^;]+",
    re.I,
)
_DAMAGE_CAUSER = re.compile(
    rf"^(?:{_CIRCUMSTANCE}\s+)?(?:người|cá nhân|chủ thể|bên)\b"
    r"(?P<qualifier>[^,;]*?)\s+gây(?: ra)? thiệt hại\b",
    re.I,
)
_OTHER_DAMAGE_CAUSER = re.compile(r"\b(?:bị|do|để|có (?:con|người)|thuê (?:người|bên))\b", re.I)
_SELF_COMPENSATION = re.compile(
    r"(?:(?:người|cá nhân|chủ thể|bên) (?:đó|này)\s+)?phải tự(?: mình)? bồi thường\b", re.I,
)


def _sentence(text: str) -> str:
    clean = text.strip(" ,;.:")
    return clean[:1].upper() + clean[1:] + "."


def _if_then(text: str) -> tuple[str, str] | None:
    match = _IF_THEN.fullmatch(text)
    if match and not re.search(r"\bthì\b", match["effect"], re.I):
        return match["condition"], match["effect"]
    return None


def _points(text: str) -> tuple[str, str] | None:
    head, _, rest = text.partition(":\n")
    lines = rest.splitlines()
    if not 2 <= len(lines) <= len(_POINT_ORDER) or not rest.endswith("."):
        return None
    parsed = [_POINT.fullmatch(line.strip()) for line in lines]
    if any(point is None for point in parsed):
        return None
    if "".join(point["letter"].lower() for point in parsed if point) != _POINT_ORDER[:len(lines)]:
        return None
    return head, "\n".join(f"- {line.strip()}" for line in lines)


def _lower_initial(text: str) -> str:
    return text[:1].lower() + text[1:]


def _risk_scope(phases: re.Match[str]) -> str:
    if phases["scope"]:
        return _sentence(phases["scope"])
    earlier = _lower_initial(phases["earlier_party"])
    later = _lower_initial(phases["later_party"])
    if _CONDITIONAL_MODAL.search(earlier) or _CONDITIONAL_MODAL.search(later) or earlier == later:
        return ""
    if {earlier, later} == {"bên bán", "bên mua"}:
        return "Trong quan hệ mua bán tài sản giữa bên bán và bên mua."
    return f"Trong quan hệ giữa {earlier} và {later}."


def matching_registration_timing(
    primary: str, primary_number: int, companion: str,
) -> tuple[int, str] | None:
    """Identify a separate registration rule for the same legal transaction."""
    core = _EXCEPTION.split(primary.removesuffix("."), maxsplit=1)[0]
    receipt = _RECEIPT_EFFECT.fullmatch(core)
    registration = _REGISTRATION_EFFECT.fullmatch(companion)
    if (
        receipt is None or registration is None
        or re.search(r"\b(?:không|chưa)\b", core, re.I)
        or receipt["contract"].casefold() != registration["contract"].casefold()
    ):
        return None
    number = int(registration["number"])
    if number == primary_number:
        return None
    return number, registration["body"]


def _civil_relation(head: str) -> Rule | None:
    """Recognize definitions, status, allocation and liability in a complete civil clause."""
    if _UNBOUND_PENALTY.search(head):
        return None
    # A trailing exception qualifies the whole disposition, including both risk phases.
    source = head.removesuffix(".")
    core = _EXCEPTION.split(source, maxsplit=1)[0]
    disposition = _sentence(head)
    reclaim = re.fullmatch(
        r"(?P<owner>Chủ sở hữu, chủ thể có quyền khác đối với tài sản) có quyền đòi lại tài sản từ "
        r"(?P<holder>người chiếm hữu, người sử dụng tài sản, người được lợi về tài sản) "
        r"không có căn cứ pháp luật", source, re.I,
    )
    if reclaim:
        return Rule(
            f"Bên yêu cầu là chủ sở hữu hoặc chủ thể có quyền khác đối với tài sản. "
            f"Bên bị yêu cầu là {reclaim['holder']}. Điều kiện “không có căn cứ pháp luật” "
            "áp dụng cho việc chiếm hữu, sử dụng hoặc được lợi đó.",
            "Cụm “có quyền đòi lại tài sản” trao quyền lựa chọn yêu cầu hoàn trả cho bên có quyền. "
            "Đây không phải nghĩa vụ buộc họ phải đòi lại tài sản.",
            _NO_SANCTION + " Việc được quyền yêu cầu hoàn trả không phải là hình phạt.",
            audit_no_sanction=True,
        )
    if phases := _RISK_PHASES.fullmatch(core):
        assumptions = (_risk_scope(phases), _sentence(phases["before"]), _sentence(phases["after"]))
        condition = "\n".join(part for part in assumptions if part)
        return Rule(condition, disposition, _NO_SANCTION, audit_no_sanction=True)
    if branch := _if_then(core):
        condition, effect = branch
        causer = _DAMAGE_CAUSER.match(condition)
        if (
            causer and not _OTHER_DAMAGE_CAUSER.search(causer["qualifier"])
            and not _BREACH.search(condition) and _SELF_COMPENSATION.match(effect)
        ):
            qualified_effect = _sentence(effect + head[len(core):])
            explanation = (
                "Đây là hệ quả trách nhiệm dân sự của chính người gây thiệt hại "
                "khi có căn cứ phát sinh trách nhiệm bồi thường."
            )
            return Rule(
                _sentence(condition), f"{qualified_effect} {explanation}",
                "Phần điều khoản đang xét không nêu chế tài trực tiếp đối với việc không thực hiện "
                "nghĩa vụ bồi thường.",
                audit_no_sanction=True,
            )
        return None
    if re.match(rf"^{_CIRCUMSTANCE}\b", core, re.I):
        return None
    if timing := _EFFECTIVE_DATE.fullmatch(core):
        subject = _lower_initial(timing["subject"])
        condition = f"Xét thời điểm phát sinh hiệu lực của {subject}."
        if core != source:
            disposition += " Đây là mốc mặc định trong phạm vi khoản đang xét."
        return Rule(condition, disposition, _NO_SANCTION, audit_no_sanction=True)
    if status := _STATUS.fullmatch(core):
        return Rule(_sentence(status["subject"]), disposition, _NO_SANCTION, audit_no_sanction=True)
    if definition := _DEFINITION.fullmatch(core):
        term = _lower_initial(definition["term"])
        if not _MODAL.search(term) and not term.casefold().endswith(" không"):
            role = "nội hàm của khái niệm" if definition["category"].casefold() in {"sự", "việc"} else "tư cách"
            return Rule(
                _sentence(definition["definition"]),
                f"{disposition} Đây là quy phạm định nghĩa dùng dấu hiệu nêu ở phần giả định để xác định {role} {term}.",
                _NO_SANCTION,
                audit_no_sanction=True,
            )
    return None


def _penalty_rule(head: str, points: str, law: str) -> Rule | None:
    if law == "BLHS2015":
        match = _PENAL_FORM.fullmatch(head)
    elif law in _ADMIN_LAWS:
        match = _ADMIN_FORM.fullmatch(head)
    else:
        return None
    if match is None:
        return None
    condition = match["condition"].rstrip(", ")
    # In a detached aggravated clause, "phạm tội" can inherit the decisive
    # conduct from a different clause. A list of aggravators cannot supply it.
    if condition.casefold().startswith("người nào phạm tội "):
        return None
    if bool(points) != bool(_ALTERNATIVES.search(condition)):
        return None
    condition = condition + ":\n" + points if points else _sentence(condition)
    return Rule(
        condition, _IMPLICIT_BAN, _sentence(match["penalty"]), True,
        penal_alternatives=law == "BLHS2015" and bool(points),
    )


def _remedy(condition: str, consequence: str) -> tuple[str, bool] | None:
    invalidity = _INVALIDITY.match(consequence)
    if (
        invalidity and not _CONDITIONAL_MODAL.search(invalidity["subject"])
        and _EFFECT_TEXT.search(condition)
    ):
        return "Điều khoản xác định hiệu lực pháp lý khi có tình trạng nêu ở phần giả định.", False
    remediation = _REMEDIATION.match(consequence)
    if remediation and not _CONDITIONAL_MODAL.search(remediation["subject"]):
        if _BREACH.search(condition):
            return "Bên có nghĩa vụ phải thực hiện đúng nghĩa vụ đã xác lập.", True
        if _DAMAGE.search(condition):
            return "Nghĩa vụ bồi thường phát sinh khi có đủ các điều kiện nêu ở phần giả định.", False
    if _DEPOSIT_DEFAULT.search(condition) and _DEPOSIT_EFFECT.match(consequence):
        return "Các bên chịu hệ quả của việc từ chối giao kết hoặc thực hiện hợp đồng theo điều khoản.", False
    return None


def _condition_branches(text: str) -> Rule | None:
    branches = [_if_then(branch) for branch in _BRANCH_BOUNDARY.split(text)]
    if not all(branches):
        return None
    conditions, dispositions, sanctions = [], [], []
    implicit = False
    multiple = len(branches) > 1
    for condition, effect in (branch for branch in branches if branch is not None):
        if _UNBOUND_PENALTY.search(effect) or (
            _NO_COMPENSATION.search(effect) and not _EXCUSE.search(condition)
        ):
            return None
        remedy = _remedy(condition, effect)
        conditions.append(_sentence(condition))
        if remedy:
            disposition, implicit = remedy
            sanctions.append(_sentence(f"{condition} thì {effect}" if multiple else effect))
            if not multiple:
                dispositions.append(disposition)
        elif _MODAL.search(effect) or _CONSEQUENCE.search(effect):
            dispositions.append(_sentence(f"{condition} thì {effect}" if multiple else effect))
        else:
            return None
    if not dispositions:
        dispositions.append("Điều khoản xác định hệ quả pháp lý tương ứng với từng điều kiện áp dụng.")
    return Rule(
        "\n".join(conditions), "\n".join(dispositions), "\n".join(sanctions) or _NO_SANCTION,
        implicit and not multiple,
    )


def _direct_rule(head: str, points: str) -> Rule | None:
    if _BAN.match(head):
        if bool(points) != head.casefold().endswith("sau đây"):
            return None
        return Rule(
            "Chủ thể thuộc phạm vi áp dụng của điều khoản trong trường hợp có hành vi nêu dưới đây.",
            head + ":\n" + points if points else _sentence(head), _NO_SANCTION,
        )
    if validity := _VALIDITY.match(head):
        if points:
            return None  # Enumerated validity conditions are handled by the existing validator.
        return Rule(
            _sentence(f"Khi xét hiệu lực của {validity['subject'].lower()}"),
            _sentence(head), _NO_SANCTION,
        )
    if _UNBOUND_PENALTY.search(head) or re.match(r"^thời hiệu\b", head, re.I):
        return None
    modal = _MODAL.search(head)
    if not modal:
        return None
    condition = head[:modal.start()].strip(" ,")
    if not condition or condition.casefold().endswith((" để", " nhằm", " cho")):
        return None
    if clause_intro := re.fullmatch(rf"(?P<condition>{_CIRCUMSTANCE}\b.+),\s+(?P<subject>[^,]+)", condition, re.I):
        condition = clause_intro["condition"]
        head = clause_intro["subject"] + " " + head[modal.start():]
    elif re.match(rf"^{_CIRCUMSTANCE}\b", condition, re.I):
        return None  # Without a boundary the actor and condition cannot be distinguished.
    if points and not (_DUTY_LIST.search(head) or re.search(r"\bbáo trước\b", head, re.I)):
        return None
    if not points and (remedy := _remedy(condition, head[modal.start():])):
        disposition, implicit = remedy
        return Rule(_sentence(condition), disposition, _sentence(head), implicit)
    return Rule(
        _sentence(condition), head + ":\n" + points if points else _sentence(head), _NO_SANCTION,
    )


def _linked_effect(sentences: list[str]) -> Rule | None:
    operative = sentences[:-1]
    terminal = sentences[-1]
    branch = _if_then(terminal)
    if not branch or not _REMEDY_LINK.search(branch[0]) or not _remedy(*branch):
        return None
    conditions = []
    for sentence in operative:
        # A sequence may introduce a permission and later specify its limits.
        case = _if_then(sentence)
        rule = _condition_branches(sentence) if case else _direct_rule(sentence, "")
        if rule is not None and rule.sanction == _NO_SANCTION:
            conditions.append(rule.condition)
    if not conditions:
        return None
    return Rule("\\n".join(conditions), " ".join(operative), _sentence(terminal))


def _parallel_duties(sentences: list[str]) -> Rule | None:
    """Keep the actor and each independent triggering circumstance with its own duty."""
    if not 2 <= len(sentences) <= 4:
        return None
    conditions, duties = [], []
    for n, sentence in enumerate(sentences, 1):
        if re.search(
            r"\b(?:bị phạt|xử phạt|bồi thường|vi phạm|không thực hiện|trừ trường hợp|"
            r"tại khoản|nêu trên|trường hợp này|nếu|sau đây|quyền yêu cầu)\b", sentence, re.I,
        ):
            return None
        match = re.fullmatch(
            r"(?P<trigger>Khi [^.;]+?)(?: thì |, )(?P<actor>chủ sở hữu (?:công trình|tài sản đó|tài sản|"
            r"bất động sản)|người sử dụng đất|chủ đầu tư) (?P<duty>phải [^.;]+)\.", sentence, re.I,
        )
        if not match:
            return None
        conditions.append(f"- Đoạn {n}. {match['trigger']}. Chủ thể là {match['actor']}.")
        duties.append(f"- Đoạn {n}. {match['actor'].capitalize()} {match['duty']}.")
    return Rule("\n".join(conditions), "\n".join(duties), _NO_SANCTION, audit_no_sanction=True)


def split_statutory_clause(text: str, law: str) -> Rule | None:
    """Recognize complete, structurally unambiguous provisions from exact retrieval."""
    if not text.endswith(".") or len(text) > 3600 or "..." in text or "…" in text or _NUMBERED.search(text):
        return None
    text = re.sub(r"[ \t]+", " ", text)
    if ":" in text:
        if not (enumerated := _points(text)):
            return None
        head, points = enumerated
        if _NEXT_SENTENCE.search(head):
            return None
        return _penalty_rule(head, points, law) or _direct_rule(head, points)
    sentences = _NEXT_SENTENCE.split(text)
    if len(sentences) > 1:
        if law == "BLDS2015" and (parallel := _parallel_duties(sentences)):
            return parallel
        return _linked_effect(sentences)
    if "\n" in text:
        return None
    if law == "BLDS2015":
        if limitation := _LIMITATION_PERIOD.fullmatch(text):
            return Rule(_sentence(f"Khi {limitation['claim']}"), text, _NO_SANCTION)
        if relation := _civil_relation(text):
            return relation
    penalty = _penalty_rule(text, "", law)
    if penalty is not None:
        return penalty
    if re.search(r"\bthì\b", text, re.I):
        return _condition_branches(text)
    return _direct_rule(text, "")
