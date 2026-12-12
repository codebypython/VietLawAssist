"""Resolve universal propositions about strict inclusion using course definitions."""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Sequence

from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc


@dataclass(frozen=True)
class _Inclusion:
    broad: str
    narrow: str
    doc_id: str
    chapter: int
    definition: str
    example: str


_INCLUSIONS = (
    _Inclusion(
        "quan hệ xã hội", "quan hệ pháp luật", "TH_CH04_SEC03_QHPL_ELEMENTS", 4,
        "Quan hệ pháp luật (QHPL) là quan hệ xã hội được các quy phạm pháp luật điều chỉnh, "
        "trong đó các bên tham gia có các quyền chủ thể và nghĩa vụ pháp lý được Nhà nước bảo đảm thực hiện.",
        "Hai người bạn hẹn nhau đi dạo vì tình bạn, không thỏa thuận ràng buộc pháp lý. "
        "Chỉ riêng lời hẹn xã giao ấy không làm phát sinh quyền buộc người kia phải đi. "
        "Nếu họ giao kết hợp đồng thuê xe hợp pháp thì việc giao xe và trả tiền thuê lại là các nghĩa vụ pháp lý.",
    ),
    _Inclusion(
        "hành vi trái pháp luật", "vi phạm pháp luật", "TH_CH05_SEC02_VPPL_SIGNS", 5,
        "Vi phạm pháp luật là hành vi trái pháp luật, có lỗi, do chủ thể có năng lực trách nhiệm pháp lý "
        "thực hiện, xâm hại đến các quan hệ xã hội được pháp luật xác lập và bảo vệ.",
        "Giả sử một người thực hiện hành vi bị pháp luật cấm nhưng chưa đủ tuổi chịu trách nhiệm pháp lý "
        "đối với hành vi đó. Dù hành vi trái pháp luật, người này thiếu điều kiện về năng lực trách nhiệm "
        "pháp lý để xác định vi phạm theo khái niệm trên.",
    ),
)
_TERMS = "|".join(re.escape(normalize_for_search(t)) for c in _INCLUSIONS for t in (c.broad, c.narrow))
_STATEMENT = re.compile(
    r"(?:(?:nhan dinh|menh de|khang dinh) )?(?:(?:dung hay sai|dung sai) )?"
    r"(?P<negated>khong phai )?(?:moi|tat ca(?: cac)?|bat ky) "
    rf"(?P<subject>{_TERMS})(?: nao)? (?:deu |cung )?la (?P<object>{_TERMS})"
    r"(?: dung hay sai| dung khong)?(?: hay)?(?: giai thich)?"
    r"(?: va)?(?: (?:neu|cho|lay) (?:mot )?(?:phan )?vi du)?"
)


@dataclass(frozen=True)
class Proposition:
    relation: _Inclusion
    verdict: bool
    reverse: bool
    negated: bool

    @property
    def doc_id(self) -> str:
        return self.relation.doc_id

    def render(self, docs: Sequence[RetrievedDoc]) -> str | None:
        item = self.relation
        if not any(
            doc.is_active and doc.doc_type == "textbook" and doc.chapter_number == item.chapter
            and doc.doc_id == item.doc_id and doc.content.strip().partition("\n")[0].strip() == item.definition
            for doc in docs
        ):
            return None
        label = "ĐÚNG" if self.verdict else "SAI"
        link = f"Mọi {item.narrow} đều là {item.broad}, nhưng chiều ngược lại không đúng."
        if self.negated:
            link += (
                " Phủ định tính phổ quát ở chiều ngược lại là có căn cứ."
                if self.reverse else " Vì thế không thể phủ định tính phổ quát ở chiều này."
            )
        return (
            f"{label}.\n\n**Căn cứ lý luận.** Giáo trình Pháp luật Đại cương, Chương {item.chapter}. "
            f"{item.definition}\n\n**Giải thích.** {link}\n\n"
            f"**Phản ví dụ cho chiều ngược lại.** {item.example}"
        )


def course_proposition(text: str) -> Proposition | None:
    if re.search(r"[<>=≠¬+/\-]", text):
        return None
    m = _STATEMENT.fullmatch(normalize_for_search(text))
    if not m:
        return None
    for pair in _INCLUSIONS:
        broad, narrow = normalize_for_search(pair.broad), normalize_for_search(pair.narrow)
        if {m["subject"], m["object"]} != {broad, narrow}:
            continue
        reverse = m["subject"] == broad
        negated = bool(m["negated"])
        return Proposition(pair, reverse == negated, reverse, negated)
    return None
