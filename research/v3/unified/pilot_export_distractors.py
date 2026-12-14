"""Choose supplementary sections for the paired RAFT pilot from a reviewed pool."""

from __future__ import annotations

import re

from .judge_sources import canonical
from .splits import normalize_question, rank

LEARNING = "F-LEARNING:section:"
RULES = {
    "civil_age": ("BLDS2015:20", ("thành niên", "năng lực hành vi dân sự", "mười tám tuổi")),
    "transfer": ("BLDS2015:192", ("định đoạt", "quyền sở hữu", "tiêu hủy", "chuyển giao")),
    "loan": ("BLDS2015:463", ("vay tài sản", "cho vay", "bên vay", "bên cho vay", "khoản vay", "hợp đồng vay")),
    "family": (LEARNING + "6.1.1", ("hôn nhân", "ly hôn", "kết hôn", "vợ chồng", "gia đình", "tài sản chung",
                                  "cha mẹ", "con nuôi", "con riêng", "con chung", "thừa kế", "di sản")),
    "work": (LEARNING + "5.1.1", ("lao động", "việc làm", "hưởng lương", "tiền lương", "thử việc", "người làm công",
                                "chủ thuê", "công nhân", "bảo hiểm")),
    "corruption": (LEARNING + "7.1.1", ("tham nhũng", "vụ lợi", "lợi dụng chức vụ", "người có chức vụ", "công vụ",
                                      "công chức", "ngân sách", "công sản", "hối lộ", "công quỹ")),
    "criminal_scope": (LEARNING + "3.1", ("hình sự", "tội phạm", "tội danh", "hình phạt", "bị can", "kết án", "bị cáo",
                                         "phạm tội", "tù giam")),
}
BY_MODE = {
    "CIVIL_INHERIT": ("work", "transfer", "criminal_scope"),
    "CRIMINAL_AGE": ("civil_age", "family", "loan"),
    "VPPL_ELEMENTS": ("family", "work", "corruption"),
    "QPPL_STRUCTURE": ("criminal_scope", "work", "family"),
    "QHPL_STRUCTURE": ("family", "work", "corruption"),
    "TRUE_FALSE": ("work", "corruption", "family"),
    "GENERAL_THEORY": ("work", "family", "corruption", "loan"),
    "FREE_CHAT": ("work", "family", "corruption", "loan"),
}


def _has_topic(text: str, markers: tuple[str, ...]) -> bool:
    return any(
        re.search(r"(?<!\w)" + re.escape(normalize_question(marker)) + r"(?!\w)", text)
        for marker in markers
    )


def candidates(row: dict) -> list[str]:
    """Supply up to two dated corpus candidates for each source-bearing training answer.

    Branch and subject rules exclude a passage if its topic occurs in the
    question or the authored answer. This seeded pool supplies known
    noncontrolling passages for the contrast. Date and digest checks run
    separately. Validation and no-answer examples keep their original context.
    """
    if (row["split"] != "train" or row["oracle"].get("action", "answer") != "answer"
            or not row["required_sources"]):
        return []
    row_text = normalize_question(row["question"] + " " + row["gold"])
    existing = {canonical(ref) for ref in row["required_sources"]}
    available = [source for label in BY_MODE[row["mode"]]
                 for source, markers in (RULES[label],)
                 if canonical(source) not in existing and not _has_topic(row_text, markers)]
    return sorted(available, key=lambda source: rank(row["id"] + "|" + source))[:2]
