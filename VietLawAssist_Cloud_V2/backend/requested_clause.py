"""Check only direct requests for a named clause in model-drafted answers."""
import re

from VietLawAssist_Cloud_V2.data.text_norm import CLAUSE_NUMBER_PATTERN
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


_DIRECT = re.compile(
    r"\b(?:giai thich|phan tich|trinh bay|neu|trich(?: dan)?|lam ro)"
    r"(?: (?:ngan gon|chi tiet|nguyen van|noi dung|quy dinh|y nghia|cua|tai))*"
    rf" khoan ({CLAUSE_NUMBER_PATTERN}) dieu (\d+)\b"
)


def requested_clause_issue(query, evidence, citations):
    """Other articles can support a reply but cannot stand in for its sole target."""
    parsed = parse_legal_query(query)
    targets = [target for target in parsed.citations if isinstance(target.clause_number, str)]
    if not targets and len(parsed.citations) == 1:
        target = parsed.citations[0]
        match = _DIRECT.search(parsed.normalized_ascii)
        if match and match.groups() == (str(target.clause_number), str(target.article_number)):
            targets.append(target)

    for target in targets:
        if not target.law_code or not any(
            doc.doc_type == "article" and doc.law_code == target.law_code
            and doc.article_number == target.article_number for doc in evidence
        ):
            continue
        if not any(
            ref["verified"] and ref["law_code"] == target.law_code
            and ref["article_number"] == target.article_number
            and ref["clause_number"] == target.clause_number for ref in citations
        ):
            return (
                f"Hãy dẫn và giải thích khoản {target.clause_number} Điều {target.article_number} "
                f"{target.law_code} được hỏi trước khi đối chiếu với quy định khác."
            )
    return None
