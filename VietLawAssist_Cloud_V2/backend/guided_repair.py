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


def _extract_snippet(text: str, needle: str, radius: int = 35) -> str:
    """Extract a single-line context window around needle in text."""
    if not text:
        return ""
    clean_text = re.sub(r"\s+", " ", text).strip()
    clean_needle = re.sub(r"\s+", " ", needle or "").strip()
    if not clean_needle:
        return clean_text[: radius * 2]
    idx = clean_text.lower().find(clean_needle.lower())
    if idx < 0:
        art_m = re.search(r"điều\s+\d+[a-z]?", clean_needle, flags=re.IGNORECASE)
        if art_m:
            idx = clean_text.lower().find(art_m.group(0).lower())
            if idx >= 0:
                clean_needle = art_m.group(0)
    if idx < 0:
        return clean_text[: radius * 2]
    start = max(0, idx - radius)
    end = min(len(clean_text), idx + len(clean_needle) + radius)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(clean_text) else ""
    return f"{prefix}{clean_text[start:end]}{suffix}"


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


def _filter_ambiguous_known_law_citations(
    citations: List[Dict[str, Any]],
    store: CorpusStore,
    allowed_doc_ids: Optional[List[str]],
    text: str,
    *,
    preserve_existing_db_articles: bool = False,
) -> List[str]:
    """Keep unverified labels while never flagging AMBIGUOUS_REFERENCE when the law is already established."""
    from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query

    known_laws: set[str] = {
        doc_id.split("_", 1)[0]
        for doc_id in (allowed_doc_ids or [])
        if isinstance(doc_id, str) and "_" in doc_id
    }
    if text:
        known_laws.update(parse_legal_query(text).mentioned_laws)

    unverified: List[str] = []
    for cit in citations:
        if cit.get("verified"):
            continue
        if cit.get("reason") == "AMBIGUOUS_REFERENCE" and known_laws:
            art_num = cit.get("article_number")
            if art_num is not None and any(
                store.exact_article_lookup(law, art_num, clause_number=cit.get("clause_number"))
                for law in known_laws
            ):
                continue
        if preserve_existing_db_articles:
            law_code = cit.get("law_code")
            art_num = cit.get("article_number")
            if law_code and art_num is not None and cit.get("reason") != "INSTRUMENT_NUMBER_MISMATCH":
                db_hits = store.exact_article_lookup(law_code, art_num, clause_number=None)
                if any(d.is_active for d in db_hits):
                    continue
        label = cit.get("label")
        if label:
            unverified.append(str(label))
    return unverified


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
    allowed_set = set(allowed_doc_ids) if allowed_doc_ids else None
    audit = audit_citations_against_corpus(
        text,
        store,
        allowed_doc_ids=allowed_set,
        allow_corpus_expansion=True,
    )
    guardrail = audit.get("guardrail") or {}
    raw_unverified = _filter_ambiguous_known_law_citations(
        list(guardrail.get("citations") or []),
        store,
        allowed_doc_ids,
        text,
    )
    unverified_citations: List[str] = _filter_user_doc_citations(
        raw_unverified,
        user_provided_text,
    )

    barem_issues: List[str] = []
    defect_items: List[Dict[str, Any]] = []
    for raw_cite in unverified_citations:
        defect_items.append(
            {
                "category": "unverified_citation",
                "severity": "error",
                "title_vi": f"Trích dẫn chưa xác minh: {raw_cite}",
                "detail_vi": "Điều luật được viện dẫn không khớp với kho văn bản hoặc ngữ cảnh đã cấp.",
                "evidence_snippet": _extract_snippet(text, raw_cite, radius=35),
            }
        )

    if not abstained:
        if len(text) < 120:
            msg = "Câu trả lời quá ngắn (< 120 ký tự), thiếu lập luận căn cứ."
            barem_issues.append(msg)
            defect_items.append(
                {
                    "category": "too_short",
                    "severity": "warning",
                    "title_vi": "Câu trả lời quá ngắn",
                    "detail_vi": msg,
                    "evidence_snippet": re.sub(r"\s+", " ", text)[:120],
                }
            )

        cjk_matches = list(re.finditer(r"[\u4e00-\u9fff\u3400-\u4dbf]+", text))
        rep_match = _REPETITION_LOOP_RE.search(text)
        if cjk_matches or rep_match:
            barem_issues.append(
                "Câu trả lời chứa ký tự tiếng Trung hoặc lỗi lặp bất thường — phải viết lại hoàn toàn bằng tiếng Việt chuẩn mực."
            )
        if cjk_matches:
            cjk_snippets = [
                _extract_snippet(text, m.group(0), radius=20)
                for m in cjk_matches[:5]
            ]
            total_cjk_chars = sum(len(m.group(0)) for m in cjk_matches)
            defect_items.append(
                {
                    "category": "cjk_leak",
                    "severity": "error",
                    "title_vi": f"Lẫn {total_cjk_chars} ký tự tiếng Trung (CJK)",
                    "detail_vi": "Phát hiện ký tự Hán tự/CJK rò rỉ trong bản nháp tiếng Việt.",
                    "evidence_snippet": " | ".join(dict.fromkeys(cjk_snippets)),
                }
            )
        if rep_match:
            repeated_phrase = rep_match.group(1)
            defect_items.append(
                {
                    "category": "repetition_loop",
                    "severity": "error",
                    "title_vi": "Lỗi lặp cụm từ bất thường",
                    "detail_vi": f"Cụm từ '{repeated_phrase}' bị lặp lại liên tiếp nhiều lần.",
                    "evidence_snippet": re.sub(r"\s+", " ", rep_match.group(0))[:140],
                }
            )

        norm_mode = (mode or "").strip().upper()
        lower_text = text.lower()

        if norm_mode == "VPPL_ELEMENTS":
            if "lý trí" not in lower_text:
                msg = "Thiếu phân tích yếu tố Lý trí trong Mặt chủ quan (Phần 2)."
                barem_issues.append(msg)
                defect_items.append(
                    {
                        "category": "missing_barem",
                        "severity": "warning",
                        "title_vi": "Thiếu yếu tố Lý trí (VPPL)",
                        "detail_vi": msg,
                        "evidence_snippet": re.sub(r"\s+", " ", text)[:120],
                    }
                )
            if "ý chí" not in lower_text:
                msg = "Thiếu phân tích yếu tố Ý chí trong Mặt chủ quan (Phần 2)."
                barem_issues.append(msg)
                defect_items.append(
                    {
                        "category": "missing_barem",
                        "severity": "warning",
                        "title_vi": "Thiếu yếu tố Ý chí (VPPL)",
                        "detail_vi": msg,
                        "evidence_snippet": re.sub(r"\s+", " ", text)[:120],
                    }
                )

        elif norm_mode == "QHPL_STRUCTURE":
            for req_kw, label in (
                ("chủ thể", "Chủ thể"),
                ("khách thể", "Khách thể"),
                ("nội dung", "Nội dung (quyền & nghĩa vụ)"),
            ):
                if req_kw not in lower_text:
                    msg = f"Thiếu yếu tố {label} trong cấu trúc QHPL."
                    barem_issues.append(msg)
                    defect_items.append(
                        {
                            "category": "missing_barem",
                            "severity": "warning",
                            "title_vi": f"Thiếu yếu tố {label} (QHPL)",
                            "detail_vi": msg,
                            "evidence_snippet": re.sub(r"\s+", " ", text)[:120],
                        }
                    )

        elif norm_mode == "TRUE_FALSE":
            first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")[:120]
            predicted = extract_tf_verdict(text)
            if predicted is None:
                msg = "Dòng đầu tiên chưa kết luận rõ 'ĐÚNG.' hoặc 'SAI.'."
                barem_issues.append(msg)
                defect_items.append(
                    {
                        "category": "missing_barem",
                        "severity": "warning",
                        "title_vi": "Thiếu kết luận ĐÚNG/SAI ở dòng đầu",
                        "detail_vi": msg,
                        "evidence_snippet": first_line,
                    }
                )
            elif expected_verdict:
                gold = expected_verdict.strip().upper()
                if predicted != gold:
                    msg = f"Kết luận dòng đầu ({predicted}) chưa khớp căn cứ pháp lý."
                    barem_issues.append(msg)
                    defect_items.append(
                        {
                            "category": "missing_barem",
                            "severity": "warning",
                            "title_vi": f"Kết luận dòng đầu ({predicted}) chưa khớp",
                            "detail_vi": msg,
                            "evidence_snippet": first_line,
                        }
                    )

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
                msg = "Ngữ cảnh có điều luật xác thực nhưng câu trả lời chưa viện dẫn điều luật nào."
                barem_issues.append(msg)
                defect_items.append(
                    {
                        "category": "missing_citation",
                        "severity": "warning",
                        "title_vi": "Chưa viện dẫn điều luật từ ngữ cảnh",
                        "detail_vi": msg,
                        "evidence_snippet": ", ".join(allowed_doc_ids[:5]),
                    }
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
                    msg = "Chưa khớp đầy đủ số tiền chia thừa kế từ bộ giải: " + "; ".join(missing_amounts[:4])
                    barem_issues.append(msg)
                    defect_items.append(
                        {
                            "category": "symbolic_mismatch",
                            "severity": "error",
                            "title_vi": "Sai lệch số tiền chia thừa kế",
                            "detail_vi": msg,
                            "evidence_snippet": "; ".join(missing_amounts[:4]),
                        }
                    )

        elif norm_mode == "CRIMINAL_AGE" and isinstance(symbolic_anchor, dict):
            liable = symbolic_anchor.get("liable")
            if liable is None:
                liable = symbolic_anchor.get("liable_for_criminal_responsibility")
            if liable is True:
                if "không phải chịu" in lower_text and "phải chịu" not in lower_text.replace("không phải chịu", ""):
                    msg = "Kết luận TNHS mâu thuẫn với bộ giải (đối tượng PHẢI chịu TNHS)."
                    barem_issues.append(msg)
                    defect_items.append(
                        {
                            "category": "symbolic_mismatch",
                            "severity": "error",
                            "title_vi": "Kết luận TNHS mâu thuẫn bộ giải",
                            "detail_vi": msg,
                            "evidence_snippet": _extract_snippet(text, "không phải chịu", radius=40),
                        }
                    )
            elif liable is False:
                has_neg = (
                    ("không phải chịu" in lower_text)
                    or ("không chịu trách nhiệm hình sự" in lower_text)
                    or ("chưa đủ tuổi" in lower_text)
                    or ("không bị truy cứu" in lower_text)
                )
                if not has_neg:
                    msg = "Kết luận TNHS chưa khớp bộ giải (đối tượng KHÔNG phải chịu TNHS)."
                    barem_issues.append(msg)
                    defect_items.append(
                        {
                            "category": "symbolic_mismatch",
                            "severity": "error",
                            "title_vi": "Kết luận TNHS chưa khớp bộ giải",
                            "detail_vi": msg,
                            "evidence_snippet": re.sub(r"\s+", " ", text)[:140],
                        }
                    )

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
        "defect_items": defect_items,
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


def sanitize_unverified_citations_with_report(
    answer: str,
    store: CorpusStore,
    *,
    allowed_doc_ids: Optional[List[str]] = None,
    user_provided_text: Optional[str] = None,
) -> Tuple[str, Dict[str, Any]]:
    """Deterministic final safety net returning cleaned text and a structured change report."""
    raw_input = answer or ""
    malformed_hits = len(_MALFORMED_CITE_ARTIFACT_RE.findall(raw_input))
    text = strip_malformed_citation_artifacts(raw_input)
    cjk_chars_removed = len(_CJK_CHAR_RE.findall(text))
    if cjk_chars_removed > 0:
        text = _CJK_CHAR_RE.sub("", text)
        text = re.sub(r"[ \t]{2,}", " ", text).strip()
    allowed_set = set(allowed_doc_ids) if allowed_doc_ids else None
    audit = audit_citations_against_corpus(
        text,
        store,
        allowed_doc_ids=allowed_set,
        allow_corpus_expansion=True,
    )
    raw_unverified = _filter_ambiguous_known_law_citations(
        list((audit.get("guardrail") or {}).get("citations") or []),
        store,
        allowed_doc_ids,
        text,
        preserve_existing_db_articles=True,
    )
    unverified = _filter_user_doc_citations(
        raw_unverified,
        user_provided_text,
    )
    if not unverified:
        report = {
            "changed": text != raw_input,
            "malformed_artifacts_removed": malformed_hits,
            "cjk_chars_removed": cjk_chars_removed,
            "unverified_citations_removed": [],
        }
        return text, report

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
    report = {
        "changed": cleaned != raw_input,
        "malformed_artifacts_removed": malformed_hits,
        "cjk_chars_removed": cjk_chars_removed,
        "unverified_citations_removed": list(unverified),
    }
    return cleaned, report


def sanitize_unverified_citations(
    answer: str,
    store: CorpusStore,
    *,
    allowed_doc_ids: Optional[List[str]] = None,
    user_provided_text: Optional[str] = None,
) -> Tuple[str, List[str]]:
    """Deterministic final safety net: cleanly strip or neutralize remaining unverified citations & stray CJK."""
    cleaned, report = sanitize_unverified_citations_with_report(
        answer,
        store,
        allowed_doc_ids=allowed_doc_ids,
        user_provided_text=user_provided_text,
    )
    return cleaned, list(report["unverified_citations_removed"])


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
