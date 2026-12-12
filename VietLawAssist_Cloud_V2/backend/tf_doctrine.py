"""Resolve universal propositions about strict inclusion using course definitions."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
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
    shared_example: str
    source_digest: str


_INCLUSIONS = (
    _Inclusion(
        "quan hệ xã hội", "quan hệ pháp luật", "TH_CH04_SEC03_QHPL_ELEMENTS", 4,
        "Quan hệ pháp luật (QHPL) là quan hệ xã hội được các quy phạm pháp luật điều chỉnh, "
        "trong đó các bên tham gia có các quyền chủ thể và nghĩa vụ pháp lý được Nhà nước bảo đảm thực hiện.",
        "Hai người bạn hẹn nhau đi dạo vì tình bạn, không thỏa thuận ràng buộc pháp lý. "
        "Chỉ riêng lời hẹn xã giao ấy không làm phát sinh quyền buộc người kia phải đi. "
        "Nếu họ giao kết hợp đồng thuê xe hợp pháp thì việc giao xe và trả tiền thuê lại là các nghĩa vụ pháp lý.",
        "Hai người giao kết hợp đồng thuê xe hợp pháp. Quan hệ này đồng thời là quan hệ xã hội "
        "và quan hệ pháp luật vì các bên có quyền và nghĩa vụ đối ứng về giao xe và trả tiền thuê.",
        "fe3b5f120202b09d72699f9398b351524614f8be56045fc0e186ed9cfa489de0",
    ),
    _Inclusion(
        "hành vi trái pháp luật", "vi phạm pháp luật", "TH_CH05_SEC02_VPPL_SIGNS", 5,
        "Vi phạm pháp luật là hành vi trái pháp luật, có lỗi, do chủ thể có năng lực trách nhiệm pháp lý "
        "thực hiện, xâm hại đến các quan hệ xã hội được pháp luật xác lập và bảo vệ.",
        "Giả sử một người thực hiện hành vi bị pháp luật cấm nhưng chưa đủ tuổi chịu trách nhiệm pháp lý "
        "đối với hành vi đó. Dù hành vi trái pháp luật, người này thiếu điều kiện về năng lực trách nhiệm "
        "pháp lý để xác định vi phạm theo khái niệm trên.",
        "Một người thành niên có đầy đủ năng lực trách nhiệm pháp lý cố ý làm hỏng tài sản hợp pháp "
        "của người khác mà không có căn cứ cho phép. Đây đồng thời là hành vi trái pháp luật và vi phạm "
        "pháp luật vì chủ thể có năng lực, có lỗi và xâm phạm quan hệ sở hữu được bảo vệ.",
        "90bcf344234d5b7bf77317d3288ee806f7365667defaa22e9fd5255ad9f77bce",
    ),
)
_TERMS = "|".join(re.escape(normalize_for_search(t)) for c in _INCLUSIONS for t in (c.broad, c.narrow))
_STATEMENT = re.compile(
    r"(?:(?:nhan dinh|menh de|khang dinh) )?(?:(?:dung hay sai|dung sai) )?"
    r"(?:(?P<none>khong co)|(?P<negated>khong phai )?(?:moi|tat ca(?: cac)?|bat ky)) "
    rf"(?P<subject>{_TERMS})(?: nao)? (?P<quantifier>deu |cung )?(?P<negative_predicate>khong phai )?la (?P<object>{_TERMS})"
    r"(?: dung hay sai| dung sai| dung khong)?(?: hay)?(?: giai thich)?"
    r"(?: va)?(?: (?:neu|cho|lay) (?:mot )?(?:phan )?vi du)?"
)


@dataclass(frozen=True)
class Proposition:
    relation: _Inclusion
    verdict: bool
    reverse: bool
    negated: bool
    disjoint: bool

    @property
    def doc_id(self) -> str:
        return self.relation.doc_id

    def render(self, docs: Sequence[RetrievedDoc]) -> str | None:
        item = self.relation
        if not any(
            doc.is_active and doc.doc_type == "textbook" and doc.chapter_number == item.chapter
            and doc.doc_id == item.doc_id
            and hashlib.sha256(" ".join(doc.content.split()).encode()).hexdigest() == item.source_digest
            for doc in docs
        ):
            return None
        label = "ĐÚNG" if self.verdict else "SAI"
        link = f"Mọi {item.narrow} đều là {item.broad}, nhưng chiều ngược lại không đúng."
        if self.disjoint:
            link += " Phát biểu phủ nhận mọi trường hợp thuộc cả hai nhóm. Chỉ cần một trường hợp chung để bác bỏ."
        elif self.negated:
            link += (
                " Phủ định tính phổ quát ở chiều ngược lại là có căn cứ."
                if self.reverse else " Vì thế không thể phủ định tính phổ quát ở chiều này."
            )
        counter = (
            "**Phản ví dụ.** " + item.shared_example
            if self.disjoint else "**Phản ví dụ cho chiều ngược lại.** " + item.example
        )
        return (
            f"{label}.\n\n**Căn cứ lý luận.** Giáo trình Pháp luật Đại cương, Chương {item.chapter}. "
            f"{item.definition}\n\n**Giải thích.** {link}\n\n"
            f"{counter}"
        )


def course_proposition(text: str) -> Proposition | None:
    text = re.sub(r"\b(?:đúng|dung)\s*/\s*sai\b", "đúng sai", text, flags=re.IGNORECASE)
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
        # "Not all A are B" differs from "all A are not B". In both
        # course pairs the smaller set is nonempty, so disjointness is false.
        disjoint = bool(m["none"] or m["negative_predicate"])
        if (m["none"] and (m["quantifier"] or m["negative_predicate"] or " nao " not in m[0])
                or m["negative_predicate"] and (negated or not m["quantifier"])):
            return None
        return Proposition(pair, not disjoint and reverse == negated, reverse, negated, disjoint)
    return None
