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
_BUY_REFERENCE = re.compile(
    rf"\b(?P<connector>(?i:của|từ|tại|ở))\s+"
    rf"(?P<title>(?:bé|bà|ông|anh|chị|cô|chú|em)\s+)?"
    rf"(?P<other>(?P<merchant>{_VENUE})|{_NAME}){_AGE.format(field='other_age')}"
)
_SELL_TO = re.compile(
    rf"\b(?i:cho)\s+{_TITLE}(?P<other>{_ENTITY}){_AGE.format(field='other_age')}"
)
_DECLARED_SELLER = re.compile(
    rf"(?:^|\b(?i:biên bản|hợp đồng|hồ sơ)(?:\s+(?i:khác))?\s+(?i:ghi|xác định)\s+)"
    rf"(?i:bên bán|người bán)\s+(?i:là)\s+"
    rf"{_TITLE}(?P<other>{_ENTITY}){_AGE.format(field='other_age')}"
)
_DECLARED_SELLER_REVERSED = re.compile(
    rf"^{_TITLE}(?P<other>{_ENTITY}){_AGE.format(field='other_age')}\s+(?i:là bên bán|là người bán)\b"
)
_VENUE_ONLY = re.compile(r"\bchi (?:la (?:dia diem|noi)|(?:duoc muon )?de giao nhan)\b")
_OTHER_OWNERSHIP = re.compile(r"\b(?:tung|truoc day|von|thuoc so huu|tac gia)\b")
_AGENCY_VERB = re.compile(r"^(?i:thay|hộ|giúp)\b")
_CRIMINAL_CONTEXT = re.compile(
    r"\b(?:hang cam|(?:do|bi) trom cap|hang trom cap|tai san trom cap|"
    r"do nguoi khac pham toi ma co|tieu thu tai san)\b"
)
_CRIMINAL_REQUEST = re.compile(
    r"\b(?:(?:trach nhiem|xu ly|che tai) hinh su|quan he phap luat hinh su)\b"
)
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
    unconfirmed_parties: tuple[str, ...]
    possible_minor_seller: bool
    mixed_legal_scope: bool
    criminal_requested: bool

    @property
    def minor_party(self) -> bool:
        return any(0 <= age < 18 for age in self.ages)


def _person(text: str) -> str:
    return _PERSON_TITLE.sub("", normalize_for_search(text))


def _sentences(text: str) -> list[str]:
    return [s.strip(" \t\r\n.!?;") for s in re.split(r"(?<=[.!?;])\s+|\r?\n", text) if s.strip()]


def _party(match: re.Match[str]) -> tuple[str, int | None]:
    age = match["other_age"]
    return match["other"], int(age) if age else None


def _select_unique(matches: list[re.Match[str]]) -> tuple[str | None, int | None]:
    parties = {}
    for item in matches:
        name, age = _party(item)
        key = _person(name)
        if key not in parties or parties[key][1] is None:
            parties[key] = (name, age)
    return next(iter(parties.values())) if len(parties) == 1 else (None, None)


def _seller_evidence(
    sentence: str, start: int, facts: list[str], venue_only: bool,
) -> tuple[str | None, int | None, tuple[str, ...], bool]:
    """Classify source, shop, and referent phrases by their grammatical function."""
    declared = [
        m for fact in facts for rule in (_DECLARED_SELLER, _DECLARED_SELLER_REVERSED) for m in rule.finditer(fact)
    ]
    firm = declared.copy()
    locations = []
    shop_sources = []
    references = list(_BUY_REFERENCE.finditer(sentence, start))
    for ref in references:
        connector = ref["connector"].casefold()
        if connector == "từ" and (ref["merchant"] or ref["title"] or ref["other_age"]):
            firm.append(ref)
        elif not venue_only and ref["merchant"]:
            if connector in {"tại", "ở"}:
                locations.append(ref)
            elif connector == "của" and not _OTHER_OWNERSHIP.search(
                normalize_for_search(sentence[max(start, ref.start() - 55):ref.start()])
            ):
                shop_sources.append(ref)

    seller, age = _select_unique(firm or locations or shop_sources)
    unmatched = {
        _party(ref) for ref in (*declared, *references)
        if seller is None or _person(_party(ref)[0]) != _person(seller)
    }
    unconfirmed = tuple(sorted({name for name, _ in unmatched}))
    possible_minor = seller is None and any(value is not None and value < 18 for _, value in unmatched)
    return seller, age, unconfirmed, possible_minor


def sale_roles(query: str) -> SaleRoles | None:
    """Use explicit subjects and counterparties, leaving missing roles unresolved."""
    sentences = _sentences(normalize_nfc(query))
    normalized = normalize_for_search(query)
    venue_only = bool(_VENUE_ONLY.search(normalized))
    candidates = []
    for sentence in sentences:
        represented = _REPRESENTED.match(sentence)
        match = represented or _DIRECT.match(sentence)
        if match is None:
            continue
        if represented and _person(match["principal"]) != _person(match["repeat"]):
            return None
        if not represented and _AGENCY_VERB.match(sentence[match.end():]):
            return None
        action = match["action"].casefold()
        principal = match["principal"]
        if action == "mua":
            counterpart, other_age, unconfirmed, possible_minor = _seller_evidence(
                sentence, match.end(), sentences, venue_only,
            )
            buyer, seller = principal, counterpart
        else:
            buyers = list(_SELL_TO.finditer(sentence, match.end()))
            counterpart, other_age = _select_unique(buyers)
            references = (*buyers, *_BUY_REFERENCE.finditer(sentence, match.end()))
            parties = {_person(name) for name in (counterpart, principal) if name}
            unconfirmed = tuple(sorted({ref["other"] for ref in references if _person(ref["other"]) not in parties}))
            possible_minor = False
            buyer, seller = counterpart, principal
        if counterpart is not None and _person(principal) == _person(counterpart):
            return None
        ages = tuple(int(value) for value in (match["age"], other_age) if value is not None)
        candidates.append((buyer, seller, ages, sentence, match["representative"] if represented else None,
                           unconfirmed, possible_minor))
    if len(candidates) != 1:
        return None

    buyer, seller, ages, transaction, representative, unconfirmed, possible_minor = candidates[0]
    party_names = {_person(p) for p in (buyer, seller) if p}
    possible_parties = party_names | {_person(name) for name in unconfirmed}
    consent = []
    for sentence in sentences:
        norm = normalize_for_search(sentence)
        if not _CONSENT.search(norm):
            continue
        role = _PARENT_DECISION.match(sentence) or _REP_DECISION.match(sentence)
        if role and _person(role["ward"]) in possible_parties and _person(role["actor"]) not in party_names:
            consent.append((role["actor"], sentence))
        elif norm.startswith("nguoi dai dien "):
            consent.append((None, sentence))
    gift = _GIFT_RECIPIENT.search(transaction)
    recipient = gift["name"] if gift and _person(gift["name"]) not in party_names else None
    criminal_requested = bool(_CRIMINAL_REQUEST.search(normalized))
    mixed = criminal_requested or bool(_CRIMINAL_CONTEXT.search(normalized))
    return SaleRoles(buyer, seller, ages, transaction, representative, recipient, tuple(consent),
                     unconfirmed, possible_minor, mixed, criminal_requested)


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
    if roles.seller is None:
        lines.append("Địa điểm, tác giả, chủ sở hữu trước đây hoặc các dữ kiện mâu thuẫn chưa đủ xác định bên bán.")
    if roles.possible_minor_seller and not roles.mixed_legal_scope:
        lines.append(
            "Chỉ đối chiếu Điều 21 và Điều 125 đối với người chưa thành niên nếu dữ kiện làm rõ người đó là một bên."
        )
    if roles.minor_party and not roles.mixed_legal_scope:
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
        names.update(_person(name) for name in roles.unconfirmed_parties)
        if side[label]:
            names.discard(_person(side[label]))
        for match in _EXPLICIT_ROLE.finditer(answer):
            if normalize_for_search(match["role"]) != label:
                continue
            actual = _person(match["entity"])
            if any(actual == name or actual.startswith(name + " ") for name in names):
                return "\n".join(("Câu trả lời gán vai mua hoặc bán vượt quá dữ kiện của đề.", role_context(roles)))
        for name in names:
            if any(
                re.match(rf"{re.escape(name)} (?:la|dong vai tro) (?:ben|nguoi) {label}\b",
                          _person(sentence))
                for sentence in _sentences(answer)
            ):
                return "\n".join(("Câu trả lời gán vai mua hoặc bán vượt quá dữ kiện của đề.", role_context(roles)))

    if roles.minor_party and not roles.mixed_legal_scope and any(
        _AUTOMATIC_VOID.match(normalize_for_search(s)) for s in _sentences(answer)
    ):
        return "Chưa có căn cứ nói giao dịch tự động vô hiệu. Hãy kiểm điều kiện và ngoại lệ Điều 125."
    return None
