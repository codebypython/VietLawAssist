"""Check only direct requests for a named clause in model-drafted answers."""
import re

from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


_DIRECT = re.compile(
    r"\b(?:giai thich|phan tich|trinh bay|neu|trich(?: dan)?|lam ro)"
    r"(?: (?:ngan gon|chi tiet|nguyen van|noi dung|quy dinh|y nghia|cua|tai))*"
    r" khoan (\d+) dieu (\d+)\b"
)


def requested_clause_issue(query, evidence, citations):
    """Other articles can support a reply but cannot stand in for its sole target."""
    parsed = parse_legal_query(query)
    if len(parsed.citations) != 1:
        return None
    target = parsed.citations[0]
    if not target.law_code or target.clause_number is None:
        return None
    match = _DIRECT.search(parsed.normalized_ascii)
    if not match or match.groups() != (str(target.clause_number), str(target.article_number)):
        return None
    if not any(
        doc.doc_type == "article" and doc.law_code == target.law_code
        and doc.article_number == target.article_number
        for doc in evidence
    ):
        return None
    if any(
        ref["verified"] and ref["law_code"] == target.law_code
        and ref["article_number"] == target.article_number
        and ref["clause_number"] == target.clause_number
        for ref in citations
    ):
        return None
    return (
        f"Hãy dẫn và giải thích khoản {target.clause_number} Điều {target.article_number} "
        f"{target.law_code} được hỏi trước khi đối chiếu với quy định khác."
    )
