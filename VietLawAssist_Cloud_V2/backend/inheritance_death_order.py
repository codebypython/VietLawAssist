"""Identify stated death order relative to the opening of one estate."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import Iterable


class DeathOrder(str, Enum):
    BEFORE = "before"
    SAME = "same"
    AFTER = "after"


class DeathOrderUnclear(ValueError):
    """A stated death cannot safely be placed at the opening of the estate."""


_DEATH = (
    r"(?:tử vong|qua đời|chết|không\s+còn\s+sống|mất(?=\s*(?:[.,;!?)]|$)|"
    r"\s+(?:ngay|trước|cùng|sau|ngày|năm|tháng|hôm|lúc|vào|do|tại|rồi|và|vài|mấy|một|hai|ba|\d+)\b))\b"
)
_DATE = re.compile(
    r"^\s*,?\s*(?:vào\s+)?(?:ngày\s+)?"
    r"(?:(?P<d>\d{1,2})/(?P<m>\d{1,2})/(?P<y>\d{4})|"
    r"(?P<iso>\d{4}-\d{2}-\d{2})|"
    r"(?P<word_d>\d{1,2})\s+tháng\s+(?P<word_m>\d{1,2})\s+năm\s+(?P<word_y>\d{4}))(?!\d)",
    re.IGNORECASE,
)
_ORDER = re.compile(
    r"^\s*,?\s*(?:ngay\s+)?(trước|sau|cùng\s+(?:(?:một\s+)?thời điểm|lúc))\b",
    re.IGNORECASE,
)
_COUNT_PERIOD = r"(?:[1-9]\d*|vài|mấy|một|hai|ba|bốn)\s+(?:ngày|tuần|tháng|năm)"
_NAMED_DELAY = re.compile(
    rf"^\s*,?\s*(?:{_COUNT_PERIOD}\s+sau|sau\s+{_COUNT_PERIOD})\b", re.IGNORECASE,
)
_AFTER_INTERVAL = re.compile(
    rf"(?:{_COUNT_PERIOD}\s+sau(?:\s+đó)?|sau\s+(?:đó\s+)?{_COUNT_PERIOD})", re.IGNORECASE,
)
_OPENING_SURVIVAL = re.compile(
    r"\bcòn sống\s+(?:khi|lúc|vào lúc|tại thời điểm)\s+mở thừa kế\s*$", re.IGNORECASE,
)
_UNNAMED_CHILD_NOTICE = re.compile(
    rf"\b(?:người con\s+(?:này|đó)|(?:các|hai|ba|bốn)\s+(?:người\s+)?con)\s+"
    rf"(?:(?:nay|đã|vừa|cũng|đều)\s+)*{_DEATH}", re.IGNORECASE,
)
_DIRECT_CHILD_NOTICE = re.compile(
    rf"\b(?:con\s+(?:trai|gái)|người con)\s+(?:là\s+)?(?P<name>[\w-]+)(?![\w-])"
    rf"\s*[,(:]?\s*(?:(?:nay|đã|vừa|cũng)\s+)*{_DEATH}", re.IGNORECASE,
)


@dataclass(frozen=True)
class Notice:
    start: int
    end: int
    tail: str
    event_date: date | None


_ACTOR = r"(?:(?i:ông|bà|anh|chị)\s+)?[A-ZÀ-ỸĐ][^\W\d_]*(?:-[A-ZÀ-ỸĐ][^\W\d_]*)?"
_JOINT_DEATH = re.compile(
    rf"(?<![\w-])(?P<first>{_ACTOR})\s+(?i:và)\s+(?P<second>{_ACTOR})"
    r"\s+(?i:(?:đều\s+)?(?:đã\s+)?(?:qua đời|mất|chết|tử vong)\s+cùng\s+"
    r"(?P<when>(?:một\s+)?thời điểm|lúc|ngày))\b"
)


def _bare_actor(text: str) -> str:
    return re.sub(r"^(?:ông|bà|anh|chị)\s+", "", text, flags=re.IGNORECASE)


def joint_death_pairs(query: str) -> list[tuple[str, str]]:
    return [(_bare_actor(m["first"]), _bare_actor(m["second"])) for m in _JOINT_DEATH.finditer(query)]


def _calendar_date(match: re.Match) -> date:
    if match["iso"]:
        return date.fromisoformat(match["iso"])
    return date(
        int(match["y"] or match["word_y"]),
        int(match["m"] or match["word_m"]),
        int(match["d"] or match["word_d"]),
    )


def _recognized_delay(query: str, notice, deceased: str) -> bool:
    pieces = re.split(r"[.;!?\n]", query[:notice.start])
    prefix = re.sub(r"(?i)\s+(?:ông|bà|anh|chị)\s*$", "", pieces[-1].strip()).strip(",").strip()
    if not (_AFTER_INTERVAL.fullmatch(prefix) or _AFTER_INTERVAL.fullmatch(notice.tail.strip().strip(","))):
        return False
    previous = pieces[-2].strip() if len(pieces) >= 2 else ""
    return bool(
        _OPENING_SURVIVAL.search(previous)
        or _notices(previous, deceased)
    )


def _extract_opening_ymd(query: str, deceased: str) -> tuple[int, int | None, int | None] | None:
    """Extract (year, month, day) for the decedent's opening date, supporting month/year phrasing."""
    openings = {m.event_date for m in _notices(query, deceased) if m.event_date is not None}
    if len(openings) == 1:
        d = next(iter(openings))
        return (d.year, d.month, d.day)
    if len(openings) > 1:
        raise DeathOrderUnclear(f"ngày qua đời duy nhất của {deceased} để xác định thời điểm mở thừa kế")

    ym_patterns = (
        re.compile(
            rf"(?<![\w-]){re.escape(deceased)}(?![\w-])\s*[,(:]?\s*(?:(?:nay|đã|vừa|cũng|đều)\s+)*{_DEATH}"
            r"\s*,?\s*(?:vào\s+)?tháng\s+(?P<m>\d{1,2})(?:\s+năm\s+|/)(?P<y>\d{4})\b",
            re.IGNORECASE,
        ),
        re.compile(
            r"\b(?:vào\s+)?tháng\s+(?P<m>\d{1,2})(?:\s+năm\s+|/)(?P<y>\d{4})\s*[, ]*(?:thì\s+)?"
            rf"(?:(?:ông|bà|anh|chị)\s+)?{re.escape(deceased)}(?![\w-])\s*[,(:]?\s*(?:(?:nay|đã|vừa|cũng|đều)\s+)*{_DEATH}",
            re.IGNORECASE,
        ),
    )
    ym_hits = {
        (int(m["y"]), int(m["m"]), None)
        for pat in ym_patterns
        for m in pat.finditer(query)
        if 1 <= int(m["m"]) <= 12
    }
    if len(ym_hits) == 1:
        return next(iter(ym_hits))
    if len(ym_hits) > 1:
        raise DeathOrderUnclear(f"thời điểm qua đời duy nhất của {deceased} để xác định thời điểm mở thừa kế")
    return None


def age_at_opening(query: str, deceased: str | None, person: str) -> int | None:
    """Calculate integer age on the first opening date, supporting month/year opening and birth year."""
    if deceased is None:
        return None
    opening_ymd = _extract_opening_ymd(query, deceased)
    if opening_ymd is None:
        return None

    birth_marker = re.compile(
        rf"(?<![\w-]){re.escape(person)}(?![\w-])\s*[,(:]?\s*(?:được\s+)?sinh(?:\s+ra)?\s+",
        re.IGNORECASE,
    )
    birth_ymds: set[tuple[int, int | None, int | None]] = set()
    ym_birth_re = re.compile(r"^\s*tháng\s+(?P<m>\d{1,2})(?:\s+năm\s+|/)(?P<y>\d{4})(?!\d)", re.IGNORECASE)
    y_birth_re = re.compile(r"^\s*năm\s+(?P<y>\d{4})(?!\d)", re.IGNORECASE)
    for m in birth_marker.finditer(query):
        tail = query[m.end():]
        if parsed := _DATE.match(tail):
            try:
                d = _calendar_date(parsed)
                birth_ymds.add((d.year, d.month, d.day))
            except ValueError as exc:
                raise DeathOrderUnclear(f"ngày sinh hợp lệ của {person}") from exc
        elif ym := ym_birth_re.match(tail):
            mo, yr = int(ym["m"]), int(ym["y"])
            if not 1 <= mo <= 12:
                raise DeathOrderUnclear(f"tháng sinh hợp lệ của {person}")
            birth_ymds.add((yr, mo, None))
        elif yr_m := y_birth_re.match(tail):
            birth_ymds.add((int(yr_m["y"]), None, None))
    if not birth_ymds:
        return None
    if len(birth_ymds) != 1:
        raise DeathOrderUnclear(f"ngày sinh của {person} và ngày qua đời duy nhất của {deceased}")

    by, bm, bd = next(iter(birth_ymds))
    oy, om, od = opening_ymd
    if bm is not None and bd is not None and om is not None and od is not None:
        age = oy - by - ((om, od) < (bm, bd))
    elif bm is not None and om is not None:
        if om < bm:
            age = oy - by - 1
        elif om > bm:
            age = oy - by
        else:
            if oy - by == 18 and (bd is not None or od is None):
                raise DeathOrderUnclear(f"ngày sinh của {person} và ngày qua đời cụ thể của {deceased} để xác định tuổi thành niên")
            age = oy - by
    else:
        diff = oy - by
        if diff == 18:
            raise DeathOrderUnclear(f"ngày sinh của {person} và ngày qua đời cụ thể của {deceased} để xác định tuổi thành niên")
        age = diff - 1 if diff > 18 else diff

    if not 0 <= age <= 150:
        raise DeathOrderUnclear(f"tuổi và tư cách của {person} vào lúc mở thừa kế")
    return age


def _notices(query: str, name: str) -> list[Notice]:
    predicate = re.compile(
        rf"(?<![\w-]){re.escape(name)}(?![\w-])\s*[,(:]?\s*"
        rf"(?:(?:nay|đã|vừa|cũng|đều)\s+)*{_DEATH}",
        re.IGNORECASE,
    )
    result = []
    for m in predicate.finditer(query):
        tail = re.split(r"[.;!?)\n]", query[m.end():], maxsplit=1)[0]
        parsed = _DATE.match(tail)
        event_date = None
        if parsed:
            try:
                event_date = _calendar_date(parsed)
            except ValueError as exc:
                raise DeathOrderUnclear(f"ngày qua đời hợp lệ của {name}") from exc
        result.append(Notice(m.start(), m.end(), tail, event_date))
    return result


def declares_death(query: str, name: str) -> bool:
    return bool(_notices(query, name))


def _clarification(name: str, deceased: str | None) -> DeathOrderUnclear:
    opening = f"lúc {deceased} qua đời" if deceased else "lúc người để lại di sản qua đời"
    return DeathOrderUnclear(
        f"{name} qua đời trước, cùng thời điểm hay sau {opening}, hoặc cung cấp ngày và giờ qua đời để đối chiếu"
    )


def _preceding_clause(query: str, offset: int) -> str:
    return re.split(r"[.;!?\n]", query[:offset])[-1]


def read_death_orders(
    query: str, deceased: str | None, possible_heirs: Iterable[str],
) -> tuple[dict[str, DeathOrder], str]:
    """Read orders for known heirs only. Return input with recognized death assertions masked."""
    if _UNNAMED_CHILD_NOTICE.search(query):
        raise DeathOrderUnclear(
            "tên từng người con đã qua đời và họ mất trước, cùng thời điểm hay sau lúc mở thừa kế"
        )
    names = tuple(dict.fromkeys(possible_heirs))
    known = {name.casefold() for name in names}
    for declaration in _DIRECT_CHILD_NOTICE.finditer(query):
        if declaration["name"].casefold() not in known:
            raise _clarification(declaration["name"], deceased)
    orders: dict[str, DeathOrder] = {}
    spans: list[tuple[int, int]] = []
    reference = r"(?:thời điểm mở thừa kế|khi mở thừa kế)"
    if deceased:
        target = (
            rf"(?:(?:thời điểm|lúc|khi)\s+)?(?:(?:ông|bà|anh|chị)\s+)?{re.escape(deceased)}"
            rf"(?:\s+{_DEATH})?"
        )
        reference = rf"(?:{reference}|{target})"
    reference_match = re.compile(
        rf"^\s*(?:với\s+)?{reference}(?=\s*(?:[,()]|$)|\s+và\s+có\s+)",
        re.IGNORECASE,
    )
    opening_dates: set[date] | None = None
    paired = list(_JOINT_DEATH.finditer(query))
    for name in names:
        if deceased and name.casefold() == deceased.casefold():
            continue
        this_pair = {name.casefold(), deceased.casefold()} if deceased else set()
        paired_notices = [
            m for m in paired if {_bare_actor(m["first"]).casefold(), _bare_actor(m["second"]).casefold()} == this_pair
        ]
        if any(m["when"].casefold() == "ngày" for m in paired_notices):
            raise _clarification(name, deceased)
        notices = [
            n for n in _notices(query, name)
            if not any(m.start() <= n.start < m.end() for m in paired_notices)
        ]
        if not notices and not paired_notices:
            continue
        spans.extend(m.span() for m in paired_notices)
        if not deceased:
            raise _clarification(name, deceased)
        if opening_dates is None:
            opening_dates = {m.event_date for m in _notices(query, deceased) if m.event_date is not None}
        if len(opening_dates) > 1:
            raise DeathOrderUnclear(f"ngày qua đời duy nhất của {deceased} để xác định thời điểm mở thừa kế")
        dates = {m.event_date for m in notices if m.event_date is not None}
        if len(dates) > 1:
            raise _clarification(name, deceased)
        date_order = None
        if dates and opening_dates:
            heir_date, opening_date = next(iter(dates)), next(iter(opening_dates))
            if heir_date != opening_date:
                date_order = DeathOrder.BEFORE if heir_date < opening_date else DeathOrder.AFTER
        explicit_orders = {DeathOrder.SAME} if paired_notices else set()
        for notice in notices:
            preceding = _preceding_clause(query, notice.start)
            if re.search(r"\b(?:nếu|không rõ|chưa rõ|chưa biết)\b", preceding, re.IGNORECASE):
                raise _clarification(name, deceased)
            interval = _NAMED_DELAY.match(notice.tail)
            order = interval or _ORDER.match(notice.tail)
            end = notice.end
            if order:
                target = reference_match.match(notice.tail[order.end():])
                if target is None:
                    if not interval or not _recognized_delay(query, notice, deceased):
                        raise _clarification(name, deceased)
                    explicit_orders.add(DeathOrder.AFTER)
                else:
                    term = "sau" if interval else order[1].casefold()
                    explicit_orders.add(
                        DeathOrder.BEFORE if term == "trước" else DeathOrder.AFTER if term == "sau" else DeathOrder.SAME
                    )
                    end += order.end() + target.end()
            elif _recognized_delay(query, notice, deceased):
                explicit_orders.add(DeathOrder.AFTER)
            spans.append((notice.start, end))
        if date_order:
            explicit_orders.add(date_order)
        if len(explicit_orders) != 1:
            # A calendar date shared by both deaths alone does not establish simultaneous death.
            raise _clarification(name, deceased)
        orders[name.casefold()] = explicit_orders.pop()

    masked = list(query)
    for lo, hi in spans:
        masked[lo:hi] = " " * (hi - lo)
    return orders, "".join(masked)


def first_estate_only(query: str, deceased: str) -> bool:
    if re.search(
        r"\b(?:người (?:nhận|hưởng|được hưởng)[^.;!?]{0,45}cuối cùng|cuối cùng\s+ai|"
        r"chia\s+(?:tiếp\s+)?(?:cả\s+hai\s+di sản|di sản thứ hai)|(?:cả\s+)?hai lần chia di sản)\b",
        query, re.IGNORECASE,
    ):
        return False
    opening_share = re.search(
        r"(?:^|[.;!?]\s*)(?:hãy\s+)?(?:chỉ\s+)?(?:tính|xác định|cho biết)\s+"
        r"(?:phần hưởng|phần được hưởng|phần di sản|suất thừa kế)[^.!?;]{0,150}"
        r"\b(?:ở|trong|tại)\s+(?:lần|thời điểm)\s+mở thừa kế đầu(?: tiên)?"
        r"(?=\s*(?:[.;!?]|$))",
        query, re.IGNORECASE,
    )
    scoped_by_owner = re.search(
        rf"(?:^|[.;!?]\s*)(?:hãy\s+)?chỉ\s+(?:tính|xác định|cho biết)\s+(?:phần|suất)"
        rf"[^.!?;]{{0,150}}\b(?:ở|tại|trong)\s+thời điểm mở thừa kế của\s+"
        rf"(?:(?:ông|bà|anh|chị)\s+)?{re.escape(deceased)}(?=\s*(?:[.;!?]|$))",
        query, re.IGNORECASE,
    )
    return bool(opening_share or scoped_by_owner or re.search(
        rf"(?:^|[.;!?]\s*)(?:hãy\s+)?chỉ chia di sản của\s+(?:(?:ông|bà|anh|chị)\s+)?"
        rf"{re.escape(deceased)}(?=\s*(?:[.;!?]|$))",
        query, re.IGNORECASE,
    ))
