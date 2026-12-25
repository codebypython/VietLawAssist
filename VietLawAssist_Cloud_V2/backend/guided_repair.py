"""Guided 1-step self-repair, citation sanitization, and RLVR verifiable reward helpers."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from VietLawAssist_Cloud_V2.backend.symbolic_bridge import audit_citations_against_corpus
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore

_VERDICT_PREFIX_RE = re.compile(
    r"^\s*(?:[#>*_\-\s]*)(?:(?:kết\s*luận|nhận\s*định(?:\s*trên|\s*này)?(?:\s*là)?)\s*[:\-]?\s*[*_\s]*)?(đúng|sai)\b",
    re.IGNORECASE,
)
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
_REPETITION_LOOP_RE = re.compile(r"(\b\w{2,}(?:\s+\w{2,}){2,6}\b)(?:\s*[,.;]?\s*\1){3,}", re.IGNORECASE)


def _filter_user_doc_citations(
    unverified_citations: List[str],
    user_provided_text: Optional[str],
) -> List[str]:
    """Allow citations to article numbers that appear verbatim in user-provided documents."""
    if not unverified_citations or not user_provided_text:
        return unverified_citations
    from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query

    allowed_nums: set[str] = {
        str(c.article_number) for c in parse_legal_query(user_provided_text).citations
    }
    for m in re.finditer(r"\bđiều\s+(\d+(?:\s*(?:,|;|và)\s*\d+)*)", user_provided_text, flags=re.IGNORECASE):
        for num in re.findall(r"\d+", m.group(1)):
            allowed_nums.add(num)

    kept: List[str] = []
    for raw in unverified_citations:
        art_m = re.search(r"điều\s+(\d+)[a-z]?", raw, flags=re.IGNORECASE)
        if art_m and art_m.group(1) in allowed_nums:
            continue
        kept.append(raw)
    return kept


def _format_vnd(amount: int | float) -> str:
    return f"{int(round(amount)):,}".replace(",", ".")


def extract_tf_verdict(text: str) -> Optional[str]:
    """Extract 'DUNG' or 'SAI' from the first non-empty line, tolerating markdown and short lead-ins."""
    if not text:
        return None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        match = _VERDICT_PREFIX_RE.match(stripped)
        if match:
            return "DUNG" if match.group(1).lower() == "đúng" else "SAI"
        return None
    return None


def inspect_answer_defects(
    answer: str,
    *,
    mode: str,
    store: CorpusStore,
    symbolic_anchor: Optional[Dict[str, Any]] = None,
    expected_verdict: Optional[str] = None,
    abstained: bool = False,
    allowed_doc_ids: Optional[List[str]] = None,
    is_user_provided_doc: bool = False,
    user_provided_text: Optional[str] = None,
) -> Dict[str, Any]:
    """Detect citation hallucinations, CJK/repetition leaks, and barem-structure defects in a draft answer."""
    text = (answer or "").strip()
    audit = audit_citations_against_corpus(text, store)
    guardrail = audit.get("guardrail") or {}
    unverified_citations: List[str] = _filter_user_doc_citations(
        list(guardrail.get("unverified_citations") or []),
        user_provided_text,
    )

    barem_issues: List[str] = []
    if not abstained:
        if len(text) < 120:
            barem_issues.append("Câu trả lời quá ngắn (< 120 ký tự), thiếu lập luận căn cứ.")

        if _CJK_CHAR_RE.search(text) or _REPETITION_LOOP_RE.search(text):
            barem_issues.append(
                "Câu trả lời chứa ký tự tiếng Trung hoặc lỗi lặp bất thường — phải viết lại hoàn toàn bằng tiếng Việt chuẩn mực."
            )

        norm_mode = (mode or "").strip().upper()
        lower_text = text.lower()

        if norm_mode == "VPPL_ELEMENTS":
            if "lý trí" not in lower_text:
                barem_issues.append("Thiếu phân tích yếu tố Lý trí trong Mặt chủ quan (Phần 2).")
            if "ý chí" not in lower_text:
                barem_issues.append("Thiếu phân tích yếu tố Ý chí trong Mặt chủ quan (Phần 2).")

        elif norm_mode == "QHPL_STRUCTURE":
            for req_kw, label in (
                ("chủ thể", "Chủ thể"),
                ("khách thể", "Khách thể"),
                ("nội dung", "Nội dung (quyền & nghĩa vụ)"),
            ):
                if req_kw not in lower_text:
                    barem_issues.append(f"Thiếu yếu tố {label} trong cấu trúc QHPL.")

        elif norm_mode == "TRUE_FALSE":
            predicted = extract_tf_verdict(text)
            if predicted is None:
                barem_issues.append("Dòng đầu tiên chưa kết luận rõ 'ĐÚNG.' hoặc 'SAI.'.")
            elif expected_verdict:
                gold = expected_verdict.strip().upper()
                if predicted != gold:
                    barem_issues.append(f"Kết luận dòng đầu ({predicted}) chưa khớp căn cứ pháp lý.")

        if (
            not is_user_provided_doc
            and allowed_doc_ids
            and norm_mode in {"TRUE_FALSE", "QHPL_STRUCTURE", "VPPL_ELEMENTS", "GENERAL_THEORY"}
            and int(guardrail.get("verified_count") or 0) == 0
        ):
            top_is_textbook = allowed_doc_ids[0].startswith(("TB_", "TH_", "PR_"))
            has_article_context = any(
                "_" in doc_id and not doc_id.startswith(("TB_", "TH_", "PR_"))
                for doc_id in allowed_doc_ids
            )
            if has_article_context and not (norm_mode == "GENERAL_THEORY" and top_is_textbook):
                barem_issues.append(
                    "Ngữ cảnh có điều luật xác thực nhưng câu trả lời chưa viện dẫn điều luật nào."
                )

        if norm_mode == "CIVIL_INHERIT" and isinstance(symbolic_anchor, dict):
            rows = symbolic_anchor.get("heirs") or symbolic_anchor.get("structured_table") or []
            if symbolic_anchor.get("conservation_verified") and rows:
                missing_amounts = []
                for heir in rows:
                    amt = heir.get("total_received")
                    if amt is None:
                        amt = heir.get("amount_vnd")
                    if isinstance(amt, (int, float)) and amt > 0:
                        formatted = _format_vnd(amt)
                        if formatted not in text and str(int(round(amt))) not in text:
                            missing_amounts.append(f"{heir.get('heir_name', 'Người thừa kế')}: {formatted} đồng")
                if missing_amounts:
                    barem_issues.append(
                        "Chưa khớp đầy đủ số tiền chia thừa kế từ bộ giải: " + "; ".join(missing_amounts[:4])
                    )

        elif norm_mode == "CRIMINAL_AGE" and isinstance(symbolic_anchor, dict):
            liable = symbolic_anchor.get("liable")
            if liable is None:
                liable = symbolic_anchor.get("liable_for_criminal_responsibility")
            if liable is True:
                if "không phải chịu" in lower_text and "phải chịu" not in lower_text.replace("không phải chịu", ""):
                    barem_issues.append("Kết luận TNHS mâu thuẫn với bộ giải (đối tượng PHẢI chịu TNHS).")
            elif liable is False:
                has_neg = (
                    ("không phải chịu" in lower_text)
                    or ("không chịu trách nhiệm hình sự" in lower_text)
                    or ("chưa đủ tuổi" in lower_text)
                    or ("không bị truy cứu" in lower_text)
                )
                if not has_neg:
                    barem_issues.append("Kết luận TNHS chưa khớp bộ giải (đối tượng KHÔNG phải chịu TNHS).")

    instruction_parts: List[str] = []
    if unverified_citations:
        instruction_parts.append(
            "Loại bỏ hoặc thay thế các trích dẫn chưa được xác minh sau: "
            + ", ".join(unverified_citations)
            + "."
        )
    if barem_issues:
        instruction_parts.append("Khắc phục lỗi cấu trúc barem: " + " ".join(barem_issues))

    needs_repair = bool(unverified_citations or barem_issues)
    return {
        "needs_repair": needs_repair,
        "unverified_citations": unverified_citations,
        "barem_issues": barem_issues,
        "repair_instruction": " ".join(instruction_parts).strip(),
        "guardrail": guardrail,
    }


def build_self_repair_messages(
    original_messages: List[Dict[str, str]],
    draft_answer: str,
    defect_report: Dict[str, Any],
    verified_evidence_text: str = "",
    *,
    allowed_doc_ids: Optional[List[str]] = None,
) -> List[Dict[str, str]]:
    """Build a compact 1-step guided repair prompt without duplicating full context."""
    repair_note = defect_report.get("repair_instruction") or "Kiểm tra lại căn cứ pháp lý và cấu trúc barem."
    allowed_line = ""
    if allowed_doc_ids:
        allowed_line = f"\n- Danh sách doc_id hợp lệ được phép trích dẫn: {', '.join(allowed_doc_ids[:10])}."
    elif verified_evidence_text:
        snippet = verified_evidence_text.strip()
        if len(snippet) > 600:
            snippet = snippet[:600] + "..."
        allowed_line = f"\n- Căn cứ rút gọn: {snippet}"

    user_prompt = (
        "Bản nháp trên có lỗi cần chỉnh sửa ngay:\n"
        f"- Lỗi phát hiện: {repair_note}{allowed_line}\n"
        "- Yêu cầu: Viết lại đầy đủ câu trả lời hoàn chỉnh theo đúng barem, CHỈ dùng các điều luật và giáo trình đã cấp ở tin nhắn đầu tiên, "
        "tuyệt đối không bịa thêm số điều luật mới và giữ văn phong rõ ràng, mạch lạc."
    )
    return [
        *original_messages,
        {"role": "assistant", "content": draft_answer},
        {"role": "user", "content": user_prompt},
    ]


_MALFORMED_CITE_ARTIFACT_RE = re.compile(
    r"(?:\n\s*Căn cứ:\s*(?:\n\s*\[?(?:BLDS|BLHS|BLLĐ|HNGĐ|HP|LHT|XLVPHC|VBQPPL|PCTN)\d{0,4}\s*\|[^\n]*)*\s*$"
    r"|\n\s*\[?(?:BLDS|BLHS|BLLĐ|HNGĐ|HP|LHT|XLVPHC|VBQPPL|PCTN)\d{0,4}\s*\|[^\n]*)",
    flags=re.IGNORECASE,
)


def strip_malformed_citation_artifacts(text: str) -> str:
    """Strip truncated internal citation tokens such as 'BLDS25 | Điều 612' or '[BLDS25 | Điều'."""
    if not text:
        return ""
    cleaned = _MALFORMED_CITE_ARTIFACT_RE.sub("", text)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned


def sanitize_unverified_citations(
    answer: str,
    store: CorpusStore,
    *,
    user_provided_text: Optional[str] = None,
) -> Tuple[str, List[str]]:
    """Deterministic final safety net: cleanly strip or neutralize remaining unverified citations & stray CJK."""
    text = strip_malformed_citation_artifacts(answer or "")
    if _CJK_CHAR_RE.search(text):
        text = _CJK_CHAR_RE.sub("", text)
        text = re.sub(r"[ \t]{2,}", " ", text).strip()
    audit = audit_citations_against_corpus(text, store)
    unverified = _filter_user_doc_citations(
        list((audit.get("guardrail") or {}).get("unverified_citations") or []),
        user_provided_text,
    )
    if not unverified:
        return text, []

    cleaned = text
    for raw_label in unverified:
        article_match = re.search(r"Điều\s+\d+[a-zA-Z]?", raw_label, flags=re.IGNORECASE)
        if not article_match:
            continue
        art_phrase = re.escape(article_match.group(0))
        cite_core = (
            rf"(?:(?:điểm\s+[a-zđ]\s+)?(?:khoản\s+\d+\s+)?)?{art_phrase}"
            rf"(?:\s+(?:BLDS|BLHS|BLLĐ|HNGĐ|HP|XLVPHC|VBQPPL|PCTN|Bộ\s+luật[^,.;()\n]*|Luật[^,.;()\n]*))?"
            rf"(?:\s+\d{{4}})?"
        )
        # 1) Strip parenthetical citations cleanly: "(theo Điều 999 BLHS 2015)" -> ""
        cleaned = re.sub(
            rf"\s*\((?:theo\s+|căn\s+cứ\s+)?{cite_core}\)",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
        # 2) Strip standalone clause-prefixed phrases: ", theo Điều 999 BLHS 2015" -> ""
        cleaned = re.sub(
            rf",\s*(?:theo|căn\s+cứ)\s+{cite_core}",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
        # 3) Neutralize any remaining inline mention
        cleaned = re.sub(
            cite_core,
            "quy định pháp luật liên quan trong hồ sơ",
            cleaned,
            flags=re.IGNORECASE,
        )

    cleaned = re.sub(r"\s+([,.;:!?])", r"\1", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
    return cleaned, unverified


def compute_verifiable_reward(
    answer: str,
    *,
    mode: str,
    store: CorpusStore,
    symbolic_anchor: Optional[Dict[str, Any]] = None,
    expected_verdict: Optional[str] = None,
    retrieved_doc_ids: Optional[set[str]] = None,
) -> Dict[str, float]:
    """Deterministic RLVR scorer (R_citation + R_symbolic + R_barem) for On-Policy DPO / GRPO."""
    defects = inspect_answer_defects(
        answer,
        mode=mode,
        store=store,
        symbolic_anchor=symbolic_anchor,
        expected_verdict=expected_verdict,
    )
    unverified_cnt = len(defects["unverified_citations"])
    guardrail = defects["guardrail"]
    verified_cnt = int(guardrail.get("verified_count") or 0)

    if unverified_cnt > 0:
        r_citation = -1.0 * min(3.0, float(unverified_cnt))
    elif verified_cnt > 0:
        r_citation = 1.0
    else:
        r_citation = 0.2

    norm_mode = (mode or "").strip().upper()
    r_symbolic = 0.0
    if norm_mode == "CIVIL_INHERIT" and isinstance(symbolic_anchor, dict):
        if symbolic_anchor.get("conservation_verified"):
            has_all_amounts = not any("số tiền chia thừa kế" in msg for msg in defects["barem_issues"])
            r_symbolic = 1.5 if has_all_amounts else 0.0
    elif norm_mode == "CRIMINAL_AGE" and isinstance(symbolic_anchor, dict):
        liable = symbolic_anchor.get("liable")
        lower_text = (answer or "").lower()
        if liable is True and ("phải chịu" in lower_text or "chịu trách nhiệm hình sự" in lower_text):
            r_symbolic = 1.0
        elif liable is False and ("không phải chịu" in lower_text or "chưa đủ tuổi" in lower_text):
            r_symbolic = 1.0

    r_barem = 1.0 if not defects["barem_issues"] else max(0.0, 1.0 - 0.5 * len(defects["barem_issues"]))
    if retrieved_doc_ids:
        cited_ids = {c.get("article_id") for c in (guardrail.get("citations") or []) if c.get("verified")}
        if cited_ids & retrieved_doc_ids:
            r_barem += 0.3

    total_reward = round(r_citation + r_symbolic + r_barem, 4)
    return {
        "r_citation": round(r_citation, 4),
        "r_symbolic": round(r_symbolic, 4),
        "r_barem": round(r_barem, 4),
        "total_reward": total_reward,
    }
