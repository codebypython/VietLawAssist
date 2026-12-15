"""Check narrow VPPL liability assertions using the facts and supplied law."""

from collections.abc import Sequence
from datetime import date
import re

from VietLawAssist_Cloud_V2.backend.source_provenance import applicability
from VietLawAssist_Cloud_V2.backend.traffic_signals import signal_issue
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


_DISCIPLINE = ("BLLD2019", 125)
_TORT = ("BLDS2015", 584)
_LABOUR_CONTEXT = re.compile(
    r"\b(?:noi quy lao dong|noi quy hop le|quan he lao dong|nguoi lao dong|"
    r"nguoi su dung lao dong|ky luat lao dong)\b"
)
_ADMIN_ASSERTION = re.compile(
    r"(?:^(?:vi pham )?hanh chinh\b|"
    r"\b(?:loai vi pham|day la|do la|thuoc loai|ket luan) (?:la )?"
    r"(?:mot )?(?:hanh vi )?(?:vi pham )?hanh chinh\b|"
    r"\bvi pham hanh chinh (?:theo|can cu)\b)"
)
_PAYMENT = re.compile(r"\b(?:phai|can|co nghia vu|buoc) (?:chiu trach nhiem )?boi thuong thiet hai\b")
_NO_DAMAGE = re.compile(r"\b(?:khong (?:he )?gay|khong (?:he )?phat sinh) (?:bat ky )?thiet hai(?: nao)?$")
_MISTAKEN_TAKING = re.compile(r"\b(?:lay|cam|mang|nhan) nham\b")
_INTACT_RETURN = re.compile(r"\b(?:hoan tra|tra)(?: lai)? nguyen (?:trang|ven)$")
_RETURN_UNESTABLISHED = re.compile(
    r"\b(?:khong|chua|se|nen|can|phai|duoc yeu cau|de|noi|ke|khai|bao|cho biet|cho rang)\b"
)
_CONTRARY_DAMAGE = re.compile(
    r"\b(?:thiet hai|ton that|chi phi|boi thuong|mat tien|mat thu nhap|giam thu nhap|"
    r"khong the su dung|khong su dung duoc|hu hong|hong hoc|that lac|bi mat|bi hong|bi vo|"
    r"bi trom|vu viec khac|tinh huong khac|truong hop khac)\b"
)
_LOSS = re.compile(
    r"^(?:hau qua thiet hai )?(?:chiec|cai|mon|vat|tai san)\b.{0,100} \bbi (?:mat|that lac)$"
)
_QUALIFIED = re.compile(
    r"\b(?:neu|gia su|chi khi|khi co|tru truong hop|chi ap dung|vi du|"
    r"khong (?:phai|can|du|the|co can cu|cau thanh|thuoc|duoc xep)|"
    r"chua (?:du|the|ro|co can cu|cau thanh)|bac nhan dinh|"
    r"lieu|co the|noi rang|sai khi|la sai|khai rang|cho rang|can xem xet|"
    r"can kiem tra|kiem tra xem)\b"
)
_OTHER_AUTHORITY = re.compile(r"\b(?:nghi dinh|thong tu|quyet dinh|nghi quyet)\b")
_SENTENCE = re.compile(r"(?<=[.!?])\s+|[\n;]+")


def _matching_source(
    evidence: Sequence[RetrievedDoc], reference: tuple[str, int], as_of: date, statutory_words: str,
) -> bool:
    law, number = reference
    return any(
        doc.doc_type == "article"
        and doc.law_code == law
        and doc.article_number == number
        and applicability(doc, as_of) == "active_in_snapshot"
        and statutory_words in normalize_for_search(doc.content)
        for doc in evidence
    )


def _asserts_under(sentence: str, pattern: re.Pattern[str], reference: tuple[str, int]) -> bool:
    plain = normalize_for_search(sentence)
    if "?" in sentence or not pattern.search(plain) or _QUALIFIED.search(plain):
        return False
    parsed = parse_legal_query(sentence)
    return (
        {(ref.law_code, ref.article_number) for ref in parsed.citations} == {reference}
        and set(parsed.mentioned_laws) <= {reference[0]}
        and not parsed.out_of_corpus_law_mentioned
        and not _OTHER_AUTHORITY.search(plain)
    )


def _property_facts(question: str) -> tuple[bool, bool]:
    """Distinguish an express lack of damage from an intact return alone."""
    facts = [normalize_for_search(sentence) for sentence in _SENTENCE.split(question)
             if "?" not in sentence]
    explicit = []
    for sentence in facts:
        if (absence := _NO_DAMAGE.search(sentence)) and not _QUALIFIED.search(sentence):
            if not _RETURN_UNESTABLISHED.search(sentence[:absence.start()]):
                explicit.append(sentence)
    remaining = [sentence for sentence in facts if sentence not in explicit]
    # Preserve the possibility of consequential loss, mixed facts, or a separate claim.
    if _CONTRARY_DAMAGE.search(" ".join(remaining)):
        return False, False
    intact = any(_INTACT_RETURN.search(sentence) and not _QUALIFIED.search(sentence)
                 and not _RETURN_UNESTABLISHED.search(sentence) for sentence in remaining)
    mistaken = any(_MISTAKEN_TAKING.search(sentence) and not _QUALIFIED.search(sentence)
                  for sentence in remaining)
    return bool(explicit), intact and mistaken


def _asserts_loss(sentence: str) -> bool:
    plain = normalize_for_search(sentence)
    return "?" not in sentence and bool(_LOSS.search(plain)) and not _QUALIFIED.search(plain)


def liability_issue(
    question: str, answer: str, evidence: Sequence[RetrievedDoc], as_of: date,
) -> str | None:
    """Return a repair request only for a determinate, statutory contradiction."""
    if issue := signal_issue(question, answer, evidence, as_of):
        return issue
    sentences = _SENTENCE.split(answer)
    if (
        _LABOUR_CONTEXT.search(normalize_for_search(question))
        and any(_asserts_under(sentence, _ADMIN_ASSERTION, _DISCIPLINE) for sentence in sentences)
        and _matching_source(evidence, _DISCIPLINE, as_of, "hinh thuc xu ly ky luat sa thai")
    ):
        return (
            "Điều 125 Bộ luật Lao động quy định hình thức kỷ luật lao động sa thải. "
            "Muốn kết luận có vi phạm hành chính, cần chỉ ra quy phạm xử phạt và đối chiếu hành vi "
            "của đúng chủ thể. Xét nội quy và điều kiện từng hình thức xử lý theo dữ kiện đề."
        )

    if not any(_asserts_under(sentence, _PAYMENT, _TORT) for sentence in sentences):
        return None
    if not _matching_source(evidence, _TORT, as_of, "ma gay thiet hai thi phai boi thuong"):
        return None
    no_damage, intact_return = _property_facts(question)
    if no_damage or (intact_return and any(map(_asserts_loss, sentences))):
        return (
            "Đối chiếu dữ kiện về tài sản và hậu quả. Điều 584 Bộ luật Dân sự đòi hỏi "
            "thiệt hại thực tế và quan hệ nhân quả để kết luận phải bồi thường. "
            "Nếu đề chưa xác lập thiệt hại, hãy nêu điều kiện cần chứng minh."
        )
    return None
