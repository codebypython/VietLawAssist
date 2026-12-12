"""Select context for foundational questions without deciding their conclusions."""
from __future__ import annotations

import re

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.query_parser import ParsedQuery
from VietLawAssist_Cloud_V2.rag.effective_text import edition


def implied_course_sources(parsed: ParsedQuery) -> tuple[tuple[str, str], ...]:
    if (parsed.citations or parsed.historical_laws or parsed.out_of_corpus_law_mentioned
            or parsed.mode not in {ArchetypeMode.TRUE_FALSE, ArchetypeMode.GENERAL_THEORY,
                                   ArchetypeMode.FREE_CHAT}):
        return ()
    text = parsed.normalized_ascii
    laws = set(parsed.mentioned_laws)

    def mentions(pattern: str) -> bool:
        return re.search(rf"\b(?:{pattern})\b", text) is not None

    if (laws <= {"BLDS2015"}
            and mentions(r"chua thanh nien|em be|tre (?:em|duoi)|(?:[0-9]|1[0-7]) tuoi|duoi (?:sau|muoi tam) tuoi")
            and mentions(r"quyen so huu|quyen nhan|kha nang co quyen|nang luc phap luat(?: dan su)?")
            and mentions(r"mua|ban|giao dich|xac lap|giao ket|nang luc hanh vi(?: dan su)?|tu dinh doat")
            and not mentions(r"hinh su|tnhs|lao dong|ly hon|xu phat|truy cuu")):
        return (("BLDS2015_D16", "article"), ("BLDS2015_D21", "article"))

    if (not laws
            and mentions(r"quy pham|quy tac|menh lenh|ba bo phan|gia dinh quy dinh che tai")
            and mentions(r"nhieu dieu|dieu khac|dieu luat khac|cung (?:mot )?(?:dieu|khoan)|noi khac")
            and mentions(r"the hien|hau qua|che tai|bo phan|nam|ghi|dat|trinh bay")):
        return (("TH_CH04_SEC02_QPPL_EXPRESSION", "textbook"),)

    if (laws <= {"VBQPPL2025"} and edition(text) is not None
            and not mentions(r"bo luat hinh su|blhs|tnhs|trach nhiem hinh su|xet xu")
            and mentions(r"van ban|vbqppl|quy dinh|hieu luc")
            and (mentions(r"hoi to|tro ve truoc|ap dung ve truoc")
                 or (mentions(r"tang trach nhiem phap ly|trach nhiem phap ly nang hon")
                     and mentions(r"da hoan thanh|da xay ra|truoc khi|luc thuc hien")))):
        return (("VBQPPL2025_D55", "article"), ("VBQPPL2025_D58", "article"))
    return ()
