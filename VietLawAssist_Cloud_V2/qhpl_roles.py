"""Ground the parties of an explicit civil sale in wording supplied by the user."""

from __future__ import annotations

import re
from dataclasses import dataclass

from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search, normalize_nfc


_NAME_WORD = r"[A-ZÀ-ỸĐ][^\W\d_]*(?:-[A-ZÀ-ỸĐ][^\W\d_]*)?"
_NAME = rf"{_NAME_WORD}(?:\s+{_NAME_WORD}){{0,4}}"
_TITLE = r"(?:(?i:bé|bà|ông|anh|chị|cô|chú|em)\s+)?"
_VENUE = rf"(?i:cửa hàng|siêu thị|tiệm|đại lý|công ty|nhà sách|quầy hàng|hộ kinh doanh)\s+{_NAME}"
_ENTITY = rf"(?:{_VENUE}|{_NAME})"
_AGE = r"(?:\s*\(\s*(?P<{field}>\d{{1,2}})\s+tuổi(?:\s+\d{{1,2}}\s+tháng)?\s*\))?"
_ACTION = r"(?P<action>(?i:mua|bán))"

_DIRECT = re.compile(
    rf"^(?!(?i:người|bên)\s+(?i:mua|bán)\b){_TITLE}(?P<principal>{_NAME}){_AGE.format(field='age')}\s+(?:(?i:tự)\s+)?{_ACTION}\s+"
)
_REPRESENTED = re.compile(
    rf"^{_TITLE}(?P<representative>{_NAME}),\s+(?i:người đại diện theo pháp luật của)\s+"
    rf"{_TITLE}(?P<principal>{_NAME}){_AGE.format(field='age')},\s+"
    rf"(?i:ký hợp đồng thay)\s+{_TITLE}(?P<repeat>{_NAME})\s+(?i:để)\s+{_ACTION}\s+"
)
_COUNTERPART = {
    "mua": re.compile(rf"\b(?i:của|từ|tại|ở)\s+{_TITLE}(?P<other>{_ENTITY}){_AGE.format(field='other_age')}"),
    "bán": re.compile(rf"\b(?i:cho)\s+{_TITLE}(?P<other>{_ENTITY}){_AGE.format(field='other_age')}"),
}
_PARENT_DECISION = re.compile(
    rf"^(?i:cha|mẹ|bố|ba)\s+(?:(?i:của)\s+)?{_TITLE}(?P<ward>{_NAME})\s+(?i:là)\s+"
    rf"{_TITLE}(?P<actor>{_NAME})\b"
)
_REP_DECISION = re.compile(
    rf"^{_TITLE}(?P<actor>{_NAME})\s+(?i:là người đại diện theo pháp luật của)\s+"
    rf"{_TITLE}(?P<ward>{_NAME})\b"
)
_GIFT_RECIPIENT = re.compile(rf"\b(?i:để tặng)\s+(?:(?i:con trai|con gái|con)\s+(?:(?i:là)\s+)?)?{_TITLE}(?P<name>{_NAME})\b")
_CONSENT = re.compile(r"\b(?:dong y|chap thuan|khong dong y)\b")
_ROLE = r"(?:bên|người)\s+(?P<role>mua|bán)"
_EXPLICIT_ROLE = re.compile(rf"\b{_ROLE}\s*(?:\*{{1,2}}\s*)?(?::|\blà\b)\s*(?P<entity>[^,;\n.!?]+)", re.I)
_AUTOMATIC_VOID = re.compile(r"\bgiao dich(?: nay| do| tren)? (?:se )?(?:(?:duong nhien|tu dong) (?:bi )?vo hieu|vo hieu (?:duong nhien|tu dong))$")
_PERSON_TITLE = re.compile(r"^(?:be|ba|ong|anh|chi|co|chu|em)\s+")

ROLE_SUPPORTING_ARTICLES = (
    ("BLDS2015_D21", "article"), ("BLDS2015_D125", "article"),
)
GENERAL_SALE_ARTICLES = (
    ("BLDS2015_D116", "article"), ("BLDS2015_D117", "article"),
)


@dataclass(frozen=True)
class SaleRoles:
    buyer: str | None
    seller: str | None
    ages: tuple[int, ...]
    transaction: str
    representative: str | None
    recipient: str | None
    consent: tuple[tuple[str | None, str], ...]

    @property
    def minor_party(self) -> bool:
        return any(0 <= age < 18 for age in self.ages)


def _person(text: str) -> str:
    return _PERSON_TITLE.sub("", normalize_for_search(text))


def _sentences(text: str) -> list[str]:
    return [s.strip(" \t\r\n.!?;") for s in re.split(r"(?<=[.!?;])\s+|\r?\n", text) if s.strip()]


def sale_roles(query: str) -> SaleRoles | None:
    """Use explicit subjects and counterparties, leaving missing roles unresolved."""
    sentences = _sentences(normalize_nfc(query))
    candidates = []
    for sentence in sentences:
        represented = _REPRESENTED.match(sentence)
        match = represented or _DIRECT.match(sentence)
        if match is None:
            continue
        if represented and _person(match["principal"]) != _person(match["repeat"]):
            return None
        action = match["action"].casefold()
        counterparties = list(_COUNTERPART[action].finditer(sentence, match.end()))
        if len(counterparties) > 1:
            return None
        other = counterparties[0] if counterparties else None
        principal = match["principal"]
        counterpart = other["other"] if other else None
        if counterpart is not None and _person(principal) == _person(counterpart):
            return None
        buyer, seller = (principal, counterpart) if action == "mua" else (counterpart, principal)
        ages = tuple(int(value) for value in (match["age"], other["other_age"] if other else None) if value)
        candidates.append((buyer, seller, ages, sentence, match["representative"] if represented else None))
    if len(candidates) != 1:
        return None

    buyer, seller, ages, transaction, representative = candidates[0]
    party_names = {_person(p) for p in (buyer, seller) if p}
    consent = []
    for sentence in sentences:
        norm = normalize_for_search(sentence)
        if not _CONSENT.search(norm):
            continue
        role = _PARENT_DECISION.match(sentence) or _REP_DECISION.match(sentence)
        if role and _person(role["ward"]) in party_names and _person(role["actor"]) not in party_names:
            consent.append((role["actor"], sentence))
        elif norm.startswith("nguoi dai dien "):
            consent.append((None, sentence))
    gift = _GIFT_RECIPIENT.search(transaction)
    recipient = gift["name"] if gift and _person(gift["name"]) not in party_names else None
    return SaleRoles(buyer, seller, ages, transaction, representative, recipient, tuple(consent))


def role_context(roles: SaleRoles) -> str:
    """Preserve source wording without filling unknown parties or judging validity."""
    lines = [
        "[VAI TRÒ MUA BÁN TỪ DỮ KIỆN ĐỀ BÀI]",
        f"Bên mua: {roles.buyer or 'chưa xác định theo đề'}",
        f"Bên bán: {roles.seller or 'chưa xác định theo đề'}",
        f"Nguyên văn giao dịch: «{roles.transaction}»",
    ]
    if roles.representative:
        lines.append(f"Người ký đại diện theo đề: {roles.representative}")
    if roles.recipient:
        lines.append(f"Người nhận quà theo đề: {roles.recipient}")
    lines.extend(f"Nguyên văn về sự đồng ý: «{sentence}»" for _, sentence in roles.consent)
    lines.append(
        "Xác định quyền và nghĩa vụ của đúng bên mua và bên bán. Tách người ký thay, người chỉ đồng ý "
        "hoặc không đồng ý và người nhận lợi ích khỏi vai trò mua bán nếu đề không gán các vai trò đó cho họ."
    )
    if roles.minor_party:
        lines.append(
            "Đối chiếu đúng nhóm tuổi, loại tài sản và ngoại lệ theo Điều 21 và Điều 125 nếu có trong căn cứ. "
            "Hỏi dữ kiện còn thiếu. Thiếu đại diện hoặc đồng ý không đương nhiên vô hiệu; "
            "phân biệt điều kiện yêu cầu Tòa án tuyên vô hiệu và các ngoại lệ."
        )
    return "\n".join(lines)


def role_conflict(roles: SaleRoles, answer: str) -> str | None:
    """Flag explicit party swaps and unsupported automatic invalidity."""
    side = {"mua": roles.buyer, "ban": roles.seller}
    third_parties = [name for name, _ in roles.consent if name]
    third_parties.extend(name for name in (roles.representative, roles.recipient) if name)
    for label, opposite in (("mua", "ban"), ("ban", "mua")):
        names = set(_person(name) for name in (*third_parties, side[opposite]) if name)
        if side[label]:
            names.discard(_person(side[label]))
        for match in _EXPLICIT_ROLE.finditer(answer):
            if normalize_for_search(match["role"]) != label:
                continue
            actual = _person(match["entity"])
            if any(actual == name or actual.startswith(name + " ") for name in names):
                return "\n".join(("Câu trả lời đổi người thực hiện vai mua hoặc bán.", role_context(roles)))
        for name in names:
            if any(
                re.match(rf"{re.escape(name)} (?:la|dong vai tro) (?:ben|nguoi) {label}\b",
                          _person(sentence))
                for sentence in _sentences(answer)
            ):
                return "\n".join(("Câu trả lời đổi người thực hiện vai mua hoặc bán.", role_context(roles)))

    if roles.minor_party and any(_AUTOMATIC_VOID.match(normalize_for_search(s)) for s in _sentences(answer)):
        return "Chưa có căn cứ nói giao dịch tự động vô hiệu. Hãy kiểm điều kiện và ngoại lệ Điều 125."
    return None
