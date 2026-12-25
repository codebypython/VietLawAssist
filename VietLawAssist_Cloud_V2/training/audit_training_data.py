"""Independent 9-Gate Post-Training Data Auditor & Kaggle Bundle Packager (Cloud V2 Phase 4 v2.2).

Supports three profiles:
- `v2.2` (9-Gate Post-Training Hard Gates, CLI default & `audit_datasets_v22`):
  1. Holdout Zero-Leakage (`holdout_v2.sha256` + `corpus_sha256` + 5-gram Jaccard < 0.40 & BoW Cosine < 0.80)
  2. Multi-Task Output & Natural RAFT `<think>` (Task A pure JSON w/o `<think>`; Task B zero v2.1 wrappers/slogans + >= 80% opening diversity)
  3. Cross-Split & Cross-Stage Isolation (`SFT ∩ DPO == ∅` families, `<= 3` per family, Val vs Train Jaccard < 0.45 & BoW Cosine < 0.80)
  4. Task A Slot Schema + V3 Symbolic Conservation (`Art. 622` escheat, `Art. 417`, `15%-25%` `PARTIAL_EXTRACTION` anchors)
  5. Negative/Boundary Legal Balance (`VPPL >= 25%` non-VPPL, `SFT >= 3%` abstain, non-will zero `Điều 644` in assistant/oracle/rubric)
  6. 100% Active DB & In-Context RAG Citation Grounding (`is_active == 1` + present in sample's `[CĂN CỨ PHÁP LÝ]`)
  7. Upgraded DPO Anti-Shortcut (`<think>` symmetry, per-pair BPE ratio `[0.75, 1.30]`, corpus mean diff `< 15%`, `on_policy_c3b` provenance)
  8. 3072 Token Budget & Zero `_compact_text` (`<= 2.0%` truncation at SFT `3072`, DPO `2048/3072`)
  9. Masked Prose BPE 4-Gram Entropy (`< 65%` Train prose coverage & `< 75%` prose+prompt union per Task B Val mode)
- `v2.1` (8-Gate Anti-Memorization compatibility profile via `audit_datasets_v21`)
- `v2.0` (legacy 6-Gate compatibility mode via `audit_datasets`)
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import zipfile

from VietLawAssist_Cloud_V2.contracts.solver_models import CriminalAgeInput, InheritanceCaseState
from VietLawAssist_Cloud_V2.data.text_norm import (
    extract_word_tokens,
    normalize_for_search,
    normalize_nfc,
    strip_vietnamese_diacritics,
)
from VietLawAssist_Cloud_V2.eval.freeze_holdout import (
    DEFAULT_DB_PATH,
    DEFAULT_HOLDOUT_PATH,
    DEFAULT_SHA_PATH,
    compute_file_sha256,
    verify_freeze,
)
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.query_parser import CitationRef, _find_laws_in_text, parse_legal_query
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import solve_criminal_age
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import solve_inheritance

_TRAINING_DIR = Path(__file__).resolve().parent
DEFAULT_ARTIFACTS_DIR = _TRAINING_DIR / "artifacts"
DEFAULT_ARTIFACTS_V21_DIR = _TRAINING_DIR / "artifacts_v21"
DEFAULT_ARTIFACTS_V22_DIR = _TRAINING_DIR / "artifacts_v22"
DEFAULT_KAGGLE_ZIP_NAME = "vietlaw_cloud_v2_phase4_kaggle.zip"
DEFAULT_KAGGLE_V21_ZIP_NAME = "vietlaw_cloud_v2_phase4_v21_kaggle.zip"
DEFAULT_KAGGLE_V22_ZIP_NAME = "vietlaw_cloud_v2_phase4_v22_kaggle.zip"

_EMOJI_RE = re.compile(
    "[\U0001F300-\U0001F9FF\U0001FA00-\U0001FAFF\u2600-\u27BF]",
    flags=re.UNICODE,
)

FORBIDDEN_LEAK_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("structured_table_tag", re.compile(r"</?structured_table>", re.IGNORECASE)),
    ("symbolic_anchor_label", re.compile(r"\bSYMBOLIC_ANCHOR\b")),
    ("pass_exact_label", re.compile(r"\bPASS_EXACT\b")),
    ("pass_quoted_text_label", re.compile(r"\bPASS_QUOTED_TEXT\b")),
    ("abstain_reason_leak", re.compile(r"\bABSTAIN_(?:OUT_OF_CORPUS_LAW|MISSING_ARTICLE|LOW_CONFIDENCE|EMPTY_RESULTS)\b")),
    ("english_severity_enum", re.compile(r"\b(?:EXTREMELY_SERIOUS|VERY_SERIOUS|SERIOUS|LESS_SERIOUS)\b")),
    ("che_tai_co_leak", re.compile(r"`Chế tài:\s*Có`", re.IGNORECASE)),
    ("duplicate_qppl_label", re.compile(r"Cấm tuyệt đối:\s*Quy định\s*\(ngầm định\)\s*:", re.IGNORECASE)),
    ("double_period", re.compile(r"(?<!\.)\.\.(?!\.)")),
    ("dpo_prefix_leak", re.compile(r"\[DPO\]\s*", re.IGNORECASE)),
)

_SLOGAN_THINK_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"tuân thủ tuyệt đối số liệu neo số học", re.IGNORECASE),
    re.compile(r"không tự ý tính lại hoặc làm tròn sai lệch", re.IGNORECASE),
    re.compile(r"trình bày đầy đủ 5 bước chuẩn barem", re.IGNORECASE),
    re.compile(r"xác định đủ 3 phần barem vppl đhbk đà nẵng", re.IGNORECASE),
    re.compile(r"đúng thứ tự barem qhpl đhbk đà nẵng", re.IGNORECASE),
    re.compile(r"viết đầy đủ ra phần hiển thị,\s*tuyệt đối không tóm gọn", re.IGNORECASE),
)

_V21_WRAPPER_THINK_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("v21_chon_oracle", re.compile(r"Chọn\s+Oracle\b", re.IGNORECASE)),
    ("v21_chot_bullet", re.compile(r"(?:^|\n)\s*-\s*Chốt\s*:", re.IGNORECASE)),
    (
        "v21_loai_tru_nhieu_template",
        re.compile(r"Loại\s+trừ\s+nhiễu\b[^\n]*vì\s+không\s+khớp\s+dữ\s+kiện", re.IGNORECASE),
    ),
    ("v21_ket_qua_neo_bullet", re.compile(r"(?:^|\n)\s*-\s*Kết\s+quả\s+neo\s*:", re.IGNORECASE)),
    (
        "v21_lead_variant_wrapper",
        re.compile(
            r"(?:^|\n)\s*-\s*(?:Xét\s+vụ\s+việc|Phân\s+tích|Đối\s+chiếu\s+ngữ\s+cảnh\s+cho|"
            r"Bóc\s+tách\s+dữ\s+kiện|Thẩm\s+định\s+căn\s+cứ)\s+'[^']+'\s*(?:\([^)]+\))?\s*:",
            re.IGNORECASE,
        ),
    ),
)

_RAG_CONTEXT_HEADER = "[CĂN CỨ PHÁP LÝ & GIÁO TRÌNH TRUY XUẤT]"
_RAG_HEADER_BAR_RE = re.compile(r"\[(?:\d+\]\s*\[)?([A-Z0-9]+)\s*\|\s*Điều\s+(\d+)\b", re.IGNORECASE)
_RAG_HEADER_DASH_RE = re.compile(r"\[([A-Z0-9]+)\s*-\s*Điều\s+(\d+)\b", re.IGNORECASE)
_DOC_ID_IN_CTX_RE = re.compile(
    r"(?<![A-Z0-9_])([A-Z0-9]+)_D(\d+)(?:_K\d+(?:_P[a-z0-9]+)?)?(?![A-Z0-9_])",
    re.IGNORECASE,
)

# Specific 2026 & superseded law disambiguation patterns for local clause attribution
_V22_LAW_CLAUSE_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    (
        "ND2822025",
        re.compile(r"\b(?:nghi\s+dinh|nd)\s*(?:so\s+)?282(?:\s*/?\s*2025)?\b|\bnd2822025\b"),
    ),
    (
        "ND1682024",
        re.compile(r"\b(?:nghi\s+dinh|nd)\s*(?:so\s+)?168(?:\s*/?\s*2024)?\b|\bnd1682024\b"),
    ),
    (
        "ND1442021",
        re.compile(r"\b(?:nghi\s+dinh|nd)\s*(?:so\s+)?144(?:\s*/?\s*2021)?\b|\bnd1442021\b"),
    ),
    (
        "VBQPPL2025",
        re.compile(
            r"\b(?:luat\s+)?(?:ban\s+hanh\s+)?(?:van\s+ban\s+quy\s+pham\s+phap\s+luat|vbqppl)\s+"
            r"(?:nam\s+)?2025\b|\b64\s*/?\s*2025\s*/?\s*qh15\b|\bvbqppl2025\b"
        ),
    ),
    (
        "VBQPPL2015",
        re.compile(
            r"\b(?:luat\s+)?(?:ban\s+hanh\s+)?(?:van\s+ban\s+quy\s+pham\s+phap\s+luat|vbqppl)\s+"
            r"(?:nam\s+)?2015\b|\b80\s*/?\s*2015\s*/?\s*qh13\b|\bvbqppl2015\b"
        ),
    ),
    ("LDD2024", re.compile(r"\b(?:luat\s+)?dat\s+dai\s+(?:nam\s+)?2024\b|\bldd\s*2024\b|\bldd2024\b")),
    ("LDD2013", re.compile(r"\b(?:luat\s+)?dat\s+dai\s+(?:nam\s+)?2013\b|\bldd\s*2013\b|\bldd2013\b")),
    (
        "TCTAND2024",
        re.compile(
            r"\b(?:luat\s+)?to\s+chuc\s+(?:toa\s+an\s+nhan\s+dan|tand)(?:\s+(?:nam\s+)?2024)?\b"
            r"|\btctand\s*2024\b|\btctand2024\b"
        ),
    ),
    (
        "TTATGTDB2024",
        re.compile(
            r"\b(?:luat\s+)?trat\s+tu\s+an\s+toan\s+giao\s+thong(?:\s+duong\s+bo)?(?:\s+(?:nam\s+)?2024)?\b"
            r"|\bttatgtdb\s*2024\b|\bttatgtdb2024\b"
        ),
    ),
)

_EXCLUSION_CUES: Tuple[str, ...] = (
    "loai tru",
    "loai bo",
    "tai lieu nhieu",
    "phuong an nhieu",
    "nguon nhieu",
    "khong ap dung",
    "khong phu hop",
    "khong thuoc",
    "khong phai",
    "phan biet voi",
    "khac voi",
    "distractor",
    "bo qua",
)

_NOISE_WORD_VI_RE = re.compile(r"\bnhiễu\b", flags=re.IGNORECASE)
_JOINED_LAW_YEAR_RE = re.compile(
    r"\b(blds|blhs|bltths|blld|hngd|hp|xlvphc|vbqppl|pctn|nd144|nd282|nd168|ldd|tctand|ttatgtdb)(\d{4})\b",
    flags=re.IGNORECASE,
)
_CLAUSE_BOUNDARY_RE = re.compile(
    r"[.;!\n]|,\s*(?=(?:loai\s+tru|loai\s+bo|khac\s+voi|thay\s+vi|chu\s+khong|khong\s+ap\s+dung)\b)"
    r"|\b(?:loai\s+tru|loai\s+bo|khac\s+voi|thay\s+vi|chu\s+khong|khong\s+ap\s+dung)\b",
    flags=re.IGNORECASE,
)


def _has_exclusion_cue(norm_text: str, raw_low: str) -> bool:
    """Detect explicit distractor-exclusion rationale without confusing 'nhiều' ('many') for 'nhiễu'."""
    if any(cue in norm_text for cue in _EXCLUSION_CUES):
        return True
    return bool(_NOISE_WORD_VI_RE.search(raw_low or ""))

_STATIC_DPO_SHORTCUT_AMOUNTS: Tuple[str, ...] = (
    "780,000,000",
    "780.000.000",
    "390,000,000",
    "390.000.000",
    "260,000,000",
    "260.000.000",
    "1,200,000,000",
    "1.200.000.000",
    "300,000,000",
    "300.000.000",
)

_DPO_PREFIX_RE = re.compile(r"\[DPO\]\s*", re.IGNORECASE)

_CACHED_QWEN_TOKENIZER: Any = None
_CACHED_QWEN_TOKENIZER_TRIED: bool = False


def _get_cached_qwen_tokenizer() -> Any:
    """Load local cached Qwen2.5 BPE tokenizer.json once if present (zero network)."""
    global _CACHED_QWEN_TOKENIZER, _CACHED_QWEN_TOKENIZER_TRIED
    if _CACHED_QWEN_TOKENIZER_TRIED:
        return _CACHED_QWEN_TOKENIZER
    _CACHED_QWEN_TOKENIZER_TRIED = True
    try:
        from tokenizers import Tokenizer  # type: ignore

        hf_hub = Path.home() / ".cache" / "huggingface" / "hub"
        if hf_hub.is_dir():
            for model_dir in sorted(hf_hub.glob("models--Qwen--Qwen2.5-*")):
                matches = sorted(model_dir.rglob("tokenizer.json"))
                if matches:
                    tok = Tokenizer.from_file(str(matches[0]))
                    if len(tok.encode("Xin chào").ids) > 0:
                        _CACHED_QWEN_TOKENIZER = tok
                        return tok
    except Exception:
        pass
    return None


def _render_chatml_string(messages: Sequence[Dict[str, Any]]) -> str:
    parts: List[str] = []
    for m in messages:
        role = str(m.get("role", "user"))
        content = str(m.get("content", ""))
        parts.append(f"<|im_start|>{role}\n{content}<|im_end|>\n")
    return "".join(parts)


def estimate_chatml_token_count(messages: Sequence[Dict[str, Any]]) -> Tuple[int, str]:
    """Count exact Qwen2.5 BPE tokens when cached locally, else calibrated 2.70 chars/token estimate."""
    rendered = _render_chatml_string(messages)
    tok = _get_cached_qwen_tokenizer()
    if tok is not None:
        return len(tok.encode(rendered).ids), "qwen25_cached_bpe"
    return int(math.ceil(len(rendered) / 2.70)) + 12, "calibrated_char_ratio"


def estimate_chatml_token_counts_batch(message_lists: Sequence[Sequence[Dict[str, Any]]]) -> Tuple[List[int], str]:
    """Batch-count Qwen2.5 BPE tokens quickly using Rust encode_batch when cached locally."""
    if not message_lists:
        return [], "calibrated_char_ratio"
    rendered_list = [_render_chatml_string(msgs) for msgs in message_lists]
    tok = _get_cached_qwen_tokenizer()
    if tok is not None:
        encodings = tok.encode_batch(rendered_list)
        return [len(enc.ids) for enc in encodings], "qwen25_cached_bpe"
    return [int(math.ceil(len(s) / 2.70)) + 12 for s in rendered_list], "calibrated_char_ratio"


def extract_5grams(text: str) -> set[Tuple[str, ...]]:
    """Extract normalized word 5-grams (or shorter fallback tuple for very short texts)."""
    tokens = extract_word_tokens(normalize_for_search(text or ""), drop_stopwords=False)
    if len(tokens) < 5:
        return {tuple(tokens)} if len(tokens) >= 3 else set()
    return {tuple(tokens[i : i + 5]) for i in range(len(tokens) - 4)}


def jaccard_5gram(text_a: str, text_b: str) -> float:
    """Compute 5-gram Jaccard similarity on normalized text."""
    g_a = extract_5grams(text_a)
    g_b = extract_5grams(text_b)
    if not g_a or not g_b:
        return 0.0
    inter = len(g_a & g_b)
    union = len(g_a | g_b)
    return inter / union if union else 0.0


def _bow_tokens(text: str) -> List[str]:
    return extract_word_tokens(normalize_for_search(text or ""), drop_stopwords=False)


def _bow_vector(text: str) -> Tuple[Counter[str], float]:
    counts = Counter(_bow_tokens(text))
    if not counts:
        return counts, 0.0
    norm = math.sqrt(sum(v * v for v in counts.values()))
    return counts, norm


def _bow_unit_vector(text: str) -> Dict[str, float]:
    counts, norm = _bow_vector(text)
    if norm == 0.0:
        return {}
    return {tok: cnt / norm for tok, cnt in counts.items()}


def compute_bow_cosine(text_a: str, text_b: str) -> float:
    """Compute Bag-of-Words Cosine similarity on normalized Vietnamese legal text."""
    c_a, norm_a = _bow_vector(text_a)
    c_b, norm_b = _bow_vector(text_b)
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    if len(c_a) > len(c_b):
        c_a, c_b = c_b, c_a
    dot = sum(val * c_b[tok] for tok, val in c_a.items() if tok in c_b)
    return float(dot / (norm_a * norm_b)) if dot else 0.0


_HOLDOUT_INDEX_CACHE: Dict[str, List[Tuple[str, str, set[Tuple[str, ...]], Dict[str, float]]]] = {}


def _get_holdout_index(
    holdout_records: Sequence[Dict[str, Any]],
) -> List[Tuple[str, str, set[Tuple[str, ...]], Dict[str, float]]]:
    if not holdout_records:
        return []
    sig_payload = "\n".join(
        f"{rec.get('id', '')}\t{rec.get('question', '')}" for rec in holdout_records
    ).encode("utf-8")
    cache_key = hashlib.sha256(sig_payload).hexdigest()
    cached = _HOLDOUT_INDEX_CACHE.get(cache_key)
    if cached is not None:
        return cached
    indexed: List[Tuple[str, str, set[Tuple[str, ...]], Dict[str, float]]] = []
    for rec in holdout_records:
        q_text = str(rec.get("question", ""))
        norm_q = normalize_for_search(q_text)
        if not norm_q:
            continue
        indexed.append((str(rec.get("id", "")), norm_q, extract_5grams(q_text), _bow_unit_vector(q_text)))
    _HOLDOUT_INDEX_CACHE[cache_key] = indexed
    return indexed


def is_holdout_leak(
    candidate_text: str,
    holdout_records: Sequence[Dict[str, Any]],
    *,
    jaccard_threshold: float = 0.45,
    cosine_threshold: Optional[float] = None,
    min_substring_chars: int = 32,
) -> Tuple[bool, Optional[Dict[str, Any]]]:
    """Check 5-gram Jaccard, optional BoW Cosine, or normalized substring containment vs frozen holdout."""
    norm_cand = normalize_for_search(candidate_text or "")
    if not norm_cand:
        return False, None
    cand_grams = extract_5grams(candidate_text)
    cand_vec = _bow_unit_vector(candidate_text) if cosine_threshold is not None else {}

    for hid, norm_q, q_grams, q_vec in _get_holdout_index(holdout_records):
        if len(norm_q) >= min_substring_chars and norm_q in norm_cand:
            return True, {"holdout_id": hid, "reason": "normalized_substring_in_candidate", "score": 1.0}
        if len(norm_cand) >= min_substring_chars and norm_cand in norm_q:
            return True, {"holdout_id": hid, "reason": "candidate_substring_in_holdout", "score": 1.0}

        if cand_grams and q_grams:
            union = len(cand_grams | q_grams)
            jacc = (len(cand_grams & q_grams) / union) if union else 0.0
            if jacc >= jaccard_threshold:
                return True, {"holdout_id": hid, "reason": "5gram_jaccard", "score": round(jacc, 4)}

        if cosine_threshold is not None and cand_vec and q_vec:
            if len(cand_vec) > len(q_vec):
                small, big = q_vec, cand_vec
            else:
                small, big = cand_vec, q_vec
            cos = sum(w * big[t] for t, w in small.items() if t in big)
            if cos >= cosine_threshold:
                return True, {"holdout_id": hid, "reason": "bow_cosine", "score": round(float(cos), 4)}
    return False, None


def split_think_and_visible(text: str) -> Tuple[str, str, bool]:
    """Split `<think>...</think>` reasoning from visible answer and verify balanced tags."""
    raw = text or ""
    open_count = raw.count("<think>")
    close_count = raw.count("</think>")
    if open_count == 0 and close_count == 0:
        return "", raw.strip(), True
    if open_count != 1 or close_count != 1:
        return "", raw.strip(), False
    start = raw.index("<think>")
    end = raw.index("</think>")
    if end < start:
        return "", raw.strip(), False
    think = raw[start + len("<think>") : end].strip()
    visible = (raw[:start] + raw[end + len("</think>") :]).strip()
    return think, visible, True


def _load_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"Missing JSONL file: {path}")
    rows: List[Dict[str, Any]] = []
    for idx, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path.name}:{idx}: invalid JSON ({exc})") from exc
    return rows


def _extract_family_id(row: Dict[str, Any]) -> str:
    meta = row.get("metadata") or {}
    return str(row.get("scenario_family_id") or meta.get("scenario_family_id") or "").strip()


def _opening_frame(text: str, max_chars: int) -> str:
    cleaned = re.sub(r"^[\s#*\-•>]+", "", text or "", flags=re.MULTILINE)
    norm = " ".join(cleaned.lower().split())
    return norm[:max_chars]


def _extract_v22_laws_in_snippet(norm_snip: str) -> List[str]:
    found: List[str] = []
    for code, pat in _V22_LAW_CLAUSE_PATTERNS:
        if pat.search(norm_snip) and code not in found:
            found.append(code)
    return found


def _extract_local_clause_laws(folded_low: str, start: int, end: int) -> List[str]:
    """Extract explicit law codes scoped to the immediate clause containing an article match."""
    left_win = folded_low[max(0, start - 70) : start]
    left_parts = _CLAUSE_BOUNDARY_RE.split(left_win)
    left_clause = left_parts[-1] if left_parts else left_win

    right_win = folded_low[end : min(len(folded_low), end + 75)]
    right_m = _CLAUSE_BOUNDARY_RE.search(right_win)
    right_clause = right_win[: right_m.start()] if right_m else right_win

    snippet = f"{left_clause} {right_clause}"
    norm_snip = normalize_for_search(snippet)
    norm_snip = _JOINED_LAW_YEAR_RE.sub(r"\1 \2", norm_snip)
    laws = _extract_v22_laws_in_snippet(norm_snip)
    for lc in _find_laws_in_text(norm_snip):
        if lc == "VBQPPL2015" and "VBQPPL2025" in laws:
            continue
        if lc == "LDD2013" and "LDD2024" in laws:
            continue
        if lc == "ND1442021" and "ND2822025" in laws:
            continue
        if lc not in laws:
            laws.append(lc)
    return laws


def _doc_id_mentioned_in_text(
    doc_id: str,
    norm_text: str,
    raw_text_low: str,
    *,
    is_distractor: bool = False,
) -> bool:
    """Check whether a corpus doc_id (article, clause, or textbook chunk) is cited in text."""
    did_low = doc_id.lower()
    if re.search(rf"(?<![a-z0-9_]){re.escape(did_low)}(?![a-z0-9_])", raw_text_low):
        return True
    m_art = re.match(r"^([A-Z0-9]+)_D(\d+)(?:_K(\d+)(?:_P([a-z0-9]+))?)?$", doc_id, flags=re.IGNORECASE)
    if m_art:
        doc_law = m_art.group(1).upper()
        art_num = m_art.group(2)
        folded_src = strip_vietnamese_diacritics(normalize_nfc(raw_text_low)).lower() if raw_text_low else norm_text
        art_pat = re.compile(rf"\b(?:dieu\s+{art_num}|d{art_num})\b")
        for m in art_pat.finditer(folded_src):
            clause_laws = _extract_local_clause_laws(folded_src, m.start(), m.end())
            if not clause_laws or doc_law in clause_laws:
                return True
        if not folded_src and (re.search(rf"\bdieu\s+{art_num}\b", norm_text) or re.search(rf"\bd{art_num}\b", norm_text)):
            return True
    m_ch = re.search(r"_CH0*(\d+)", doc_id)
    if m_ch:
        ch_num = m_ch.group(1)
        if re.search(rf"\b(?:chuong|ch)\s*\.?\s*0*{ch_num}\b", norm_text):
            return True
        if not is_distractor and "giao trinh" in norm_text:
            return True
    if doc_id.startswith(("PR_", "TB_", "TH_")):
        if not is_distractor and "giao trinh" in norm_text:
            return True
    return False


def _check_true_raft_think(
    think: str,
    *,
    metadata: Dict[str, Any],
    is_abstain: bool,
    record_id: str,
    forbid_v21_wrappers: bool = False,
) -> List[str]:
    """Enforce RAFT <think> referencing Oracle docs and excluding Distractor docs."""
    if is_abstain:
        return []
    errs: List[str] = []
    t_clean = (think or "").strip()
    if len(t_clean) < 50:
        return [f"{record_id}: missing or stub <think> ({len(t_clean)} < 50 chars)"]

    for pat in _SLOGAN_THINK_PATTERNS:
        if pat.search(t_clean):
            errs.append(f"{record_id}: empty v2.0 slogan detected in <think> ('{pat.pattern[:32]}...')")
            break

    if forbid_v21_wrappers:
        for label, pat in _V21_WRAPPER_THINK_PATTERNS:
            if pat.search(t_clean):
                errs.append(f"{record_id}: forbidden v2.1 template wrapper '{label}' detected in <think>")
                break

    raw_low = t_clean.lower()
    norm_t = normalize_for_search(t_clean)
    oracle_ids: List[str] = list(metadata.get("oracle_doc_ids") or [])
    distractor_ids: List[str] = list(metadata.get("distractor_doc_ids") or [])
    is_quoted_hist = metadata.get("abstain_reason") == "PASS_QUOTED_TEXT"

    if oracle_ids:
        if not any(_doc_id_mentioned_in_text(did, norm_t, raw_low, is_distractor=False) for did in oracle_ids):
            errs.append(f"{record_id}: <think> does not cite any Oracle doc/article from {oracle_ids}")
    elif not is_quoted_hist:
        errs.append(f"{record_id}: non-abstain sample has empty oracle_doc_ids")

    if distractor_ids:
        has_exclusion_cue = _has_exclusion_cue(norm_t, raw_low)
        has_dist_ref = any(
            _doc_id_mentioned_in_text(did, norm_t, raw_low, is_distractor=True) for did in distractor_ids
        )
        if not has_exclusion_cue or not has_dist_ref:
            errs.append(
                f"{record_id}: <think> missing explicit exclusion rationale for distractor_doc_ids {distractor_ids}"
            )
    return errs


def _check_output_hygiene(
    text: str,
    *,
    mode: str,
    is_abstain: bool,
    record_id: str,
    task_type: str = "LEGAL_SYNTHESIS",
) -> List[str]:
    errs: List[str] = []
    if _EMOJI_RE.search(text):
        errs.append(f"{record_id}: decorative emoji detected")
    for label, pat in FORBIDDEN_LEAK_PATTERNS:
        if task_type == "SLOT_EXTRACT" and label == "english_severity_enum":
            continue
        if pat.search(text):
            errs.append(f"{record_id}: forbidden leak pattern '{label}'")

    if task_type == "SLOT_EXTRACT":
        if "<think>" in (text or "").lower() or "</think>" in (text or "").lower():
            errs.append(f"{record_id}: Task A SLOT_EXTRACT must contain zero <think> tags")
        raw_json = (text or "").strip()
        if not raw_json:
            errs.append(f"{record_id}: empty Task A SLOT_EXTRACT output")
            return errs
        try:
            parsed = json.loads(raw_json)
            if not isinstance(parsed, dict):
                errs.append(f"{record_id}: Task A SLOT_EXTRACT JSON must be an object")
        except json.JSONDecodeError as exc:
            errs.append(f"{record_id}: Task A SLOT_EXTRACT invalid JSON ({exc})")
        return errs

    think, visible, balanced = split_think_and_visible(text)
    if not balanced:
        errs.append(f"{record_id}: unbalanced <think>...</think> tags")

    if not visible:
        errs.append(f"{record_id}: empty visible output outside </think>")
        return errs

    if not is_abstain and mode != "FREE_CHAT":
        if len(visible) < 180:
            errs.append(f"{record_id}: stub visible output ({len(visible)} < 180 chars)")
        if think and len(visible) < len(think):
            errs.append(f"{record_id}: visible output shorter than <think> ({len(visible)} < {len(think)})")
    return errs


def _check_mode_barem_structure(
    visible_text: str,
    *,
    mode: str,
    is_abstain: bool,
    record_id: str,
) -> List[str]:
    if is_abstain:
        if "TỪ CHỐI" not in visible_text.upper() and "KHÔNG ĐỦ CĂN CỨ" not in visible_text.upper():
            return [f"{record_id}: abstain sample missing honest refusal header"]
        return []

    errs: List[str] = []
    low = visible_text.lower()
    if mode == "CIVIL_INHERIT":
        for step in ("Bước 1", "Bước 2", "Bước 3", "Bước 4", "Bước 5"):
            if step.lower() not in low:
                errs.append(f"{record_id}: CIVIL_INHERIT missing '{step}'")
        if "|" not in visible_text:
            errs.append(f"{record_id}: CIVIL_INHERIT missing Markdown summary table '|'")
    elif mode == "VPPL_ELEMENTS":
        for req in ("Phần 1", "Phần 2", "Phần 3", "Mặt khách quan", "Mặt chủ quan", "Lý trí", "Ý chí", "Chủ thể", "Khách thể"):
            if req.lower() not in low:
                errs.append(f"{record_id}: VPPL_ELEMENTS missing '{req}'")
    elif mode == "QHPL_STRUCTURE":
        idx_ct = low.find("chủ thể")
        idx_nd = low.find("nội dung")
        idx_kt = low.find("khách thể")
        if idx_ct == -1 or idx_nd == -1 or idx_kt == -1:
            errs.append(f"{record_id}: QHPL_STRUCTURE missing Chủ thể / Nội dung / Khách thể")
        elif not (idx_ct < idx_nd < idx_kt):
            errs.append(f"{record_id}: QHPL_STRUCTURE wrong order (must be Chủ thể -> Nội dung -> Khách thể)")
        if "năng lực pháp luật" not in low or "năng lực hành vi" not in low or "năng lực chủ thể" not in low:
            errs.append(f"{record_id}: QHPL_STRUCTURE missing NLPL + NLHV => năng lực chủ thể proof")
    elif mode == "QPPL_STRUCTURE":
        for req in ("giả định", "quy định", "chế tài"):
            if req not in low:
                errs.append(f"{record_id}: QPPL_STRUCTURE missing '{req}'")
    elif mode == "CRIMINAL_AGE":
        for req in ("Bước 1", "Bước 2", "Bước 3", "Điều 9", "Điều 12"):
            if req.lower() not in low:
                errs.append(f"{record_id}: CRIMINAL_AGE missing '{req}'")
    elif mode == "TRUE_FALSE":
        first_line = next((ln.strip() for ln in visible_text.splitlines() if ln.strip()), "")
        clean_first = re.sub(r"[*_`#>\s]+", "", first_line[:24]).upper()
        if not (clean_first.startswith("ĐÚNG.") or clean_first.startswith("SAI.")):
            errs.append(f"{record_id}: TRUE_FALSE line 1 must start with ĐÚNG. or SAI. (got: {first_line[:40]})")
    return errs


def _extract_rag_context_block(system_text: str) -> str:
    """Extract the [CĂN CỨ PHÁP LÝ & GIÁO TRÌNH TRUY XUẤT] section from system prompt."""
    if not system_text or _RAG_CONTEXT_HEADER not in system_text:
        return ""
    return system_text.split(_RAG_CONTEXT_HEADER, 1)[1].strip()


def _extract_rag_statute_pairs(rag_block: str) -> Set[Tuple[str, int]]:
    """Extract retrieved (law_code, article_number) pairs from RAG context headers/doc_ids."""
    pairs: Set[Tuple[str, int]] = set()
    if not rag_block:
        return pairs
    for pat in (_RAG_HEADER_BAR_RE, _RAG_HEADER_DASH_RE, _DOC_ID_IN_CTX_RE):
        for m in pat.finditer(rag_block):
            pairs.add((m.group(1).upper(), int(m.group(2))))
    return pairs


def _parse_legal_citations_v22(visible_text: str) -> List[CitationRef]:
    """Parse statutory citations with v2.2 disambiguation for 2024/2025/2026 laws."""
    parsed = parse_legal_query(visible_text)
    folded = strip_vietnamese_diacritics(normalize_nfc(visible_text or "")).lower()
    full_v22_laws = _extract_v22_laws_in_snippet(normalize_for_search(visible_text or ""))

    resolved: List[CitationRef] = []
    for cit in parsed.citations:
        law_code = cit.law_code
        local_laws: List[str] = []
        if cit.raw_match:
            pat_art = re.compile(
                rf"\b(?:dieu|khoan\s+\d+\s+dieu)\s+{cit.article_number}\b",
                flags=re.IGNORECASE,
            )
            for m in pat_art.finditer(folded):
                for lc in _extract_local_clause_laws(folded, m.start(), m.end()):
                    if lc not in local_laws:
                        local_laws.append(lc)

        if local_laws:
            if law_code is None:
                law_code = local_laws[0]
            elif law_code == "VBQPPL2015" and "VBQPPL2025" in local_laws:
                law_code = "VBQPPL2025"
            elif law_code == "LDD2013" and "LDD2024" in local_laws:
                law_code = "LDD2024"
            elif law_code == "ND1442021" and "ND2822025" in local_laws:
                law_code = "ND2822025"
        elif law_code is None and not parsed.mentioned_laws and len(full_v22_laws) == 1:
            law_code = full_v22_laws[0]
        elif law_code == "VBQPPL2015" and "VBQPPL2025" in full_v22_laws and "VBQPPL2015" not in full_v22_laws:
            law_code = "VBQPPL2025"
        elif law_code == "LDD2013" and "LDD2024" in full_v22_laws and "LDD2013" not in full_v22_laws:
            law_code = "LDD2024"
        elif law_code == "ND1442021" and "ND2822025" in full_v22_laws and "ND1442021" not in full_v22_laws:
            law_code = "ND2822025"

        resolved.append(
            CitationRef(
                law_code=law_code,
                article_number=cit.article_number,
                clause_number=cit.clause_number,
                raw_match=cit.raw_match,
            )
        )
    return resolved


def _check_citations_grounded(
    visible_text: str,
    *,
    store: CorpusStore,
    mode: str,
    metadata: Dict[str, Any],
    record_id: str,
    system_text: str = "",
    enforce_v22_in_context: bool = False,
) -> Tuple[int, List[str]]:
    errs: List[str] = []
    checked = 0
    is_quoted_pass = metadata.get("abstain_reason") == "PASS_QUOTED_TEXT"

    if not enforce_v22_in_context:
        parsed = parse_legal_query(visible_text)
        is_quoted_hist = mode == "QPPL_STRUCTURE" and is_quoted_pass
        for cit in parsed.citations:
            checked += 1
            hits = store.exact_article_lookup(cit.law_code, cit.article_number, include_inactive=True)
            if not hits:
                if is_quoted_hist and cit.law_code in ("BLDS2005", "BLHS1999", None):
                    continue
                label = f"{cit.law_code} Điều {cit.article_number}" if cit.law_code else f"Điều {cit.article_number}"
                errs.append(f"{record_id}: unverified citation '{label}' not in vietlaw_v2.db")
        return checked, errs

    citations = _parse_legal_citations_v22(visible_text)
    rag_block = _extract_rag_context_block(system_text)
    ctx_pairs = _extract_rag_statute_pairs(rag_block)

    for cit in citations:
        checked += 1
        label = f"{cit.law_code} Điều {cit.article_number}" if cit.law_code else f"Điều {cit.article_number}"
        if is_quoted_pass:
            continue

        all_hits = store.exact_article_lookup(cit.law_code, cit.article_number, include_inactive=True)
        if not all_hits:
            errs.append(f"{record_id}: unverified citation '{label}' not in vietlaw_v2.db")
            continue

        active_hits = [h for h in all_hits if h.is_active]
        if not active_hits:
            errs.append(f"{record_id}: cited inactive/superseded statute '{label}' (is_active=0)")
            continue

        if cit.law_code is not None:
            in_ctx = (cit.law_code.upper(), cit.article_number) in ctx_pairs
        else:
            active_laws = {(h.law_code or "").upper() for h in active_hits}
            in_ctx = any(
                art == cit.article_number and law in active_laws for (law, art) in ctx_pairs
            )
        if not in_ctx:
            errs.append(
                f"{record_id}: citation '{label}' exists in vietlaw_v2.db but is ABSENT from sample RAG context"
            )
    return checked, errs


def _amount_present_in_text(amount_vnd: int, visible_text: str) -> bool:
    comma_str = f"{amount_vnd:,}"
    dot_str = comma_str.replace(",", ".")
    if amount_vnd == 0:
        low = visible_text.lower()
        return (
            bool(re.search(r"(?<![\d.,])0(?![\d.,])", visible_text))
            or "0 đ" in low
            or "0 đồng" in low
            or "không được hưởng" in low
        )
    return (comma_str in visible_text) or (dot_str in visible_text)


def _contains_art644_ref(text: str) -> bool:
    low = (text or "").lower()
    norm = normalize_for_search(text or "")
    return bool(
        re.search(r"điều\s+644\b", low)
        or re.search(r"\bdieu\s+644\b", norm)
        or "blds2015_d644" in low
    )


def _check_inheritance_conservation(
    visible_text: str,
    *,
    metadata: Dict[str, Any],
    record_id: str,
    check_no_will_art644: bool = False,
    enforce_v22: bool = False,
    system_text: str = "",
    think_text: str = "",
) -> List[str]:
    case_raw = metadata.get("case_state")
    if not isinstance(case_raw, dict):
        return [f"{record_id}: CIVIL_INHERIT missing metadata.case_state for conservation audit"]
    try:
        state = InheritanceCaseState.model_validate(case_raw)
        res = solve_inheritance(state)
    except Exception as exc:
        return [f"{record_id}: CIVIL_INHERIT case_state solver failed ({exc})"]

    errs: List[str] = []
    if not res.conservation_verified:
        errs.append(f"{record_id}: solve_inheritance conservation_verified is False")
    total_alloc = sum(a.amount_vnd for a in res.allocations) + res.state_escheat_622_vnd
    if total_alloc != res.net_estate_vnd:
        errs.append(
            f"{record_id}: sum(allocations)+state_escheat_622_vnd {total_alloc} != net_estate {res.net_estate_vnd}"
        )

    if not _amount_present_in_text(res.net_estate_vnd, visible_text):
        errs.append(f"{record_id}: net_estate '{res.net_estate_vnd:,}' missing in visible answer")
    for alloc in res.allocations:
        if not _amount_present_in_text(alloc.amount_vnd, visible_text):
            errs.append(
                f"{record_id}: heir '{alloc.heir_name}' amount '{alloc.amount_vnd:,}' missing in visible answer"
            )
        if check_no_will_art644 and alloc.exact_fraction not in visible_text:
            errs.append(
                f"{record_id}: heir '{alloc.heir_name}' exact_fraction '{alloc.exact_fraction}' missing in visible answer"
            )

    if res.state_escheat_622_vnd > 0:
        if not _amount_present_in_text(res.state_escheat_622_vnd, visible_text):
            errs.append(
                f"{record_id}: Art. 622 state_escheat_622_vnd '{res.state_escheat_622_vnd:,}' missing in visible answer"
            )
        norm_vis = normalize_for_search(visible_text)
        if not re.search(r"\bdieu\s+622\b", norm_vis) or "nha nuoc" not in norm_vis:
            errs.append(
                f"{record_id}: state_escheat_622_vnd > 0 missing Điều 622 / Nhà nước explanation in visible answer"
            )

    if check_no_will_art644 and not state.has_valid_will:
        if _contains_art644_ref(visible_text):
            errs.append(f"{record_id}: CIVIL_INHERIT without will wrongly cites Điều 644 in visible answer")
        oracle_ids = list(metadata.get("oracle_doc_ids") or [])
        exp_cits = list(metadata.get("expected_citations") or [])
        if any(str(cid).upper().startswith("BLDS2015_D644") for cid in (*oracle_ids, *exp_cits)):
            errs.append(f"{record_id}: CIVIL_INHERIT without will lists BLDS2015_D644 in oracle/expected citations")
        if enforce_v22:
            pre_rag_sys = system_text.split(_RAG_CONTEXT_HEADER, 1)[0] if system_text else ""
            if _contains_art644_ref(pre_rag_sys):
                errs.append(f"{record_id}: CIVIL_INHERIT without will leaks Điều 644 in system rubric/anchor")
            dist_ids = {str(d).upper() for d in (metadata.get("distractor_doc_ids") or [])}
            has_644_dist = any(d.startswith("BLDS2015_D644") for d in dist_ids)
            if think_text and not has_644_dist and _contains_art644_ref(think_text):
                errs.append(f"{record_id}: CIVIL_INHERIT without will cites Điều 644 in <think> without distractor")
    return errs


def _check_criminal_age_grounding(
    visible_text: str,
    *,
    metadata: Dict[str, Any],
    record_id: str,
    require_age_input: bool = False,
    db_path: Optional[Path] = None,
    enforce_v22: bool = False,
) -> List[str]:
    age_raw = metadata.get("age_input")
    if not isinstance(age_raw, dict):
        if require_age_input:
            return [f"{record_id}: CRIMINAL_AGE missing metadata.age_input for symbolic audit"]
        return []
    try:
        inp = CriminalAgeInput.model_validate(age_raw)
        art_417 = bool(metadata.get("art_417_applied", False))
        res = solve_criminal_age(inp, art_417_applied=art_417, db_path=db_path)
    except Exception as exc:
        return [f"{record_id}: CRIMINAL_AGE age_input solver failed ({exc})"]

    errs: List[str] = []
    vis_low = visible_text.lower()
    expected_phrase = "phải chịu trách nhiệm hình sự" if res.liable_for_criminal_responsibility else "không phải chịu trách nhiệm hình sự"
    wrong_phrase = "không phải chịu trách nhiệm hình sự" if res.liable_for_criminal_responsibility else "phải chịu trách nhiệm hình sự"
    if expected_phrase not in vis_low:
        errs.append(f"{record_id}: CRIMINAL_AGE visible answer missing '{expected_phrase}'")
    elif res.liable_for_criminal_responsibility and wrong_phrase in vis_low:
        errs.append(f"{record_id}: CRIMINAL_AGE visible answer contradicts verdict with '{wrong_phrase}'")

    parsed = parse_legal_query(visible_text)
    cites_417 = any(c.article_number == 417 for c in parsed.citations)
    if not res.art_417_applied and cites_417:
        errs.append(f"{record_id}: CRIMINAL_AGE wrongly cites Điều 417 when art_417_applied=False")
    if enforce_v22 and res.art_417_applied and not cites_417:
        errs.append(f"{record_id}: CRIMINAL_AGE missing Điều 417 citation when art_417_applied=True")
    return errs


def _check_task_a_slot_record(
    asst_text: str,
    *,
    mode: str,
    metadata: Dict[str, Any],
    record_id: str,
    db_path: Path,
) -> List[str]:
    """Validate Task A (SLOT_EXTRACT) pure JSON against Pydantic schema, ground_truth_slots, and solvers."""
    raw = (asst_text or "").strip()
    try:
        payload = json.loads(raw)
    except Exception as exc:
        return [f"{record_id}: Task A invalid JSON ({exc})"]
    if not isinstance(payload, dict):
        return [f"{record_id}: Task A output must be a JSON object"]

    target_schema = str(metadata.get("target_schema") or "").strip()
    if not target_schema:
        if mode == "CIVIL_INHERIT":
            target_schema = "InheritanceCaseState"
        elif mode == "CRIMINAL_AGE":
            target_schema = "CriminalAgeInput"

    gt_raw = metadata.get("ground_truth_slots")
    if not isinstance(gt_raw, dict):
        return [f"{record_id}: Task A missing dict metadata.ground_truth_slots"]

    if target_schema == "InheritanceCaseState":
        try:
            pred_model = InheritanceCaseState.model_validate(payload)
            solve_inheritance(pred_model)
        except Exception as exc:
            return [f"{record_id}: Task A InheritanceCaseState validation/solver failed ({exc})"]
        try:
            gt_model = InheritanceCaseState.model_validate(gt_raw)
        except Exception as exc:
            return [f"{record_id}: Task A ground_truth_slots invalid InheritanceCaseState ({exc})"]
    elif target_schema == "CriminalAgeInput":
        try:
            pred_model = CriminalAgeInput.model_validate(payload)
            solve_criminal_age(pred_model, db_path=db_path)
        except Exception as exc:
            return [f"{record_id}: Task A CriminalAgeInput validation/solver failed ({exc})"]
        try:
            gt_model = CriminalAgeInput.model_validate(gt_raw)
        except Exception as exc:
            return [f"{record_id}: Task A ground_truth_slots invalid CriminalAgeInput ({exc})"]
    else:
        return [f"{record_id}: Task A unsupported target_schema '{target_schema}'"]

    if pred_model.model_dump(mode="json") != gt_model.model_dump(mode="json"):
        return [f"{record_id}: Task A JSON slots do not match metadata.ground_truth_slots"]
    return []


def _get_user_from_row(row: Dict[str, Any]) -> str:
    seq = row.get("messages") if "messages" in row else row.get("prompt")
    users = [str(m.get("content", "")) for m in (seq or []) if m.get("role") == "user"]
    return users[-1] if users else ""


def _check_cross_split_bow_cosine(
    train_rows: Sequence[Dict[str, Any]],
    val_rows: Sequence[Dict[str, Any]],
    *,
    split_label: str,
    threshold: float = 0.80,
) -> Tuple[List[str], float]:
    """Exact inverted-index BoW Cosine similarity check across ALL (val_item, train_item) user prompts."""
    if not train_rows or not val_rows:
        return [], 0.0

    inv_idx: Dict[str, List[Tuple[int, float]]] = defaultdict(list)
    for t_idx, trow in enumerate(train_rows):
        vec = _bow_unit_vector(_get_user_from_row(trow))
        for tok, w in vec.items():
            inv_idx[tok].append((t_idx, w))

    violations: List[str] = []
    max_cos = 0.0
    for vrow in val_rows:
        v_id = str(vrow.get("id", "<val>"))
        v_vec = _bow_unit_vector(_get_user_from_row(vrow))
        if not v_vec:
            continue
        scores: Dict[int, float] = defaultdict(float)
        for tok, vw in v_vec.items():
            for t_idx, tw in inv_idx.get(tok, ()):
                scores[t_idx] += vw * tw
        for t_idx, cos in scores.items():
            if cos > max_cos:
                max_cos = cos
            if cos >= threshold:
                t_id = str(train_rows[t_idx].get("id", "<train>"))
                violations.append(
                    f"{split_label}: val '{v_id}' vs train '{t_id}' BoW Cosine={cos:.4f} >= {threshold}"
                )
    return violations, round(float(max_cos), 4)


def _count_texts_bpe_tokens_batch(texts: Sequence[str]) -> Tuple[List[int], str]:
    if not texts:
        return [], "calibrated_char_ratio"
    tok = _get_cached_qwen_tokenizer()
    if tok is not None:
        encodings = tok.encode_batch(list(texts))
        return [len(enc.ids) for enc in encodings], "qwen25_cached_bpe"
    return [max(1, int(math.ceil(len(t) / 2.70))) if t else 0 for t in texts], "calibrated_char_ratio"


def _check_dpo_v22_pair(
    *,
    chosen_text: str,
    rejected_text: str,
    chosen_tokens: int,
    rej_tokens: int,
    metadata: Dict[str, Any],
    record_id: str,
    min_ratio: float = 0.75,
    max_ratio: float = 1.30,
) -> List[str]:
    """Enforce Gate 7 v2.2 checks: <think> symmetry, BPE ratio bounds, and on_policy_c3b provenance."""
    errs: List[str] = []
    c_think, _, c_bal = split_think_and_visible(chosen_text)
    r_think, _, r_bal = split_think_and_visible(rejected_text)
    if not c_bal:
        errs.append(f"{record_id}: DPO chosen has unbalanced <think> tags")
    if not r_bal:
        errs.append(f"{record_id}: DPO rejected has unbalanced <think> tags")

    c_has_think = "<think>" in (chosen_text or "") and "</think>" in (chosen_text or "") and bool(c_think)
    r_has_think = "<think>" in (rejected_text or "") and "</think>" in (rejected_text or "") and bool(r_think)
    if ("<think>" in (rejected_text or "") or "</think>" in (rejected_text or "")) and not r_think and r_bal:
        errs.append(f"{record_id}: DPO rejected has empty <think> block")
    if c_has_think != r_has_think:
        errs.append(
            f"{record_id}: DPO <think> asymmetry (has_think(chosen)={c_has_think} != has_think(rejected)={r_has_think})"
        )

    if chosen_tokens <= 0:
        errs.append(f"{record_id}: DPO chosen has 0 tokens")
    else:
        ratio = rej_tokens / chosen_tokens
        if not (min_ratio - 1e-9 <= ratio <= max_ratio + 1e-9):
            errs.append(
                f"{record_id}: DPO BPE ratio rej/chosen={ratio:.3f} ({rej_tokens}/{chosen_tokens}) "
                f"outside [{min_ratio:.2f}, {max_ratio:.2f}]"
            )

    rej_src = str(metadata.get("rejected_source") or "").strip()
    if rej_src == "on_policy_c3b":
        prov = metadata.get("rollout_provenance")
        sha = str(prov.get("adapter_sha256") or "").strip() if isinstance(prov, dict) else ""
        try:
            n_rollouts = int(prov.get("n_rollouts") or 0) if isinstance(prov, dict) else 0
        except (TypeError, ValueError):
            n_rollouts = 0
        if not isinstance(prov, dict) or not sha or n_rollouts < 2:
            errs.append(
                f"{record_id}: rejected_source='on_policy_c3b' missing valid metadata.rollout_provenance "
                "(requires non-empty adapter_sha256 & n_rollouts >= 2)"
            )
    return errs


_MD_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?\s*$", flags=re.MULTILINE)
_MD_TABLE_HEADER_RE = re.compile(
    r"^\s*\|[^\n]*(?:Người thừa kế|Quan hệ|Căn cứ|Tỷ lệ|Số tiền|Tiêu chí)[^\n]*\|\s*$",
    flags=re.MULTILINE | re.IGNORECASE,
)
_BAREM_STRIP_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"(?:^|\n)\s*(?:\d+\.\s*)?Bước\s+[1-5](?:\s*-\s*[1-5])?\s*(?:\([^)\n]*\))?\s*[:.\-–—]?", re.IGNORECASE),
    re.compile(r"\bBước\s+[1-5](?:\s*-\s*[1-5])?\s*(?:\([^)\n]*\))?\s*[:.\-–—]?", re.IGNORECASE),
    re.compile(
        r"(?:^|\n)\s*(?:\d+\.\s*)?Phần\s+[1-3]\s*"
        r"(?::\s*(?:Xác định hành vi có phải Vi phạm pháp luật (?:\(VPPL\) )?không|"
        r"Phân tích Cấu thành(?:\s+Vi phạm pháp luật)?(?:\s*\(4 mặt\))?|"
        r"Xác định Loại vi phạm|Kết luận Loại vi phạm))?\s*:?",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:Mặt khách quan|Mặt chủ quan|(?:Về\s+)?Lý trí|(?:Về\s+)?Ý chí|"
        r"Giả định|Quy định\s*\(ngầm định\)|Quy định\s+ngầm|Chế tài|Khách thể)\s*:?",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:^|\n)\s*(?:\d+\.\s*)?(?:Chủ thể|Nội dung(?:\s*\([^)\n]*\))?|Quy định)\b\s*:?",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:Chủ thể|Nội dung|Quy định)\s*:", re.IGNORECASE),
    re.compile(r"(?:^|\s)(?:ĐÚNG|SAI)\.(?=\s|$|\n)"),
    re.compile(
        r"\b(?:Căn cứ pháp lý|Căn cứ giáo trình|Giải thích bản chất|Phản ví dụ cụ thể|"
        r"Trường hợp đối chiếu|Cơ cấu Quan hệ pháp luật(?:\s*\([^)\n]*\))?|Bảng phân bổ chi tiết)\s*:?",
        re.IGNORECASE,
    ),
)
_DATE_MASK_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"\bngày\s+\d{1,2}\s+tháng\s+\d{1,2}\s+năm\s+\d{4}\b", re.IGNORECASE),
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),
    re.compile(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b"),
    re.compile(r"\b(?:tháng\s+\d{1,2}\s+năm\s+\d{4}|quý\s+[1-4]\s+năm\s+\d{4})\b", re.IGNORECASE),
)
_PERSON_NON_NAME_FIRST = frozenset(
    {
        "Nhà", "Tòa", "Quốc", "Chính", "Việt", "Pháp", "Hiến", "Điều", "Khoản",
        "Điểm", "Luật", "Bộ", "Chương", "Nghị", "Phần", "Bước", "Thông",
    }
)
_PERSON_MENTION_RE = re.compile(
    r"\b(?:Ông|Bà|Anh|Chị|Cháu|Em|Bé|Bác|Cô|Chú|Cậu|Dì|Cụ)\s+"
    r"([A-ZÀÁẢÃẠĂẮẰẲẴẶÂẤẦẨẪẬĐÈÉẺẼẸÊẾỀỂỄỆÌÍỈĨỊÒÓỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÙÚỦŨỤƯỨỪỬỮỰỲÝỶỸỴ]"
    r"[a-zàáảãạăắằẳẵặâấầẩẫậđèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ]*"
    r"(?:\s+[A-ZÀÁẢÃẠĂẮẰẲẴẶÂẤẦẨẪẬĐÈÉẺẼẸÊẾỀỂỄỆÌÍỈĨỊÒÓỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÙÚỦŨỤƯỨỪỬỮỰỲÝỶỸỴ]"
    r"[a-zàáảãạăắằẳẵặâấầẩẫậđèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ]*){0,3})\b"
)
_NUM_MASK_RE = re.compile(r"\b\d+(?:[.,/]\d+)*%?\b")
_FALLBACK_WORD_BPE_RE = re.compile(r"<[A-Z]+>|[^\W_]+|[^\s\w]", flags=re.UNICODE)


def _replace_person_match(match: re.Match[str]) -> str:
    first_tok = match.group(1).split()[0]
    if first_tok in _PERSON_NON_NAME_FIRST:
        return match.group(0)
    return " <PERSON> "


def mask_legal_entities_and_headers(visible_text: str) -> str:
    """Strip <think>, DUT Barem headers, Markdown tables, and mask names/dates/numbers for Gate 9."""
    raw = visible_text or ""
    if "<think>" in raw or "</think>" in raw:
        _, raw, _ = split_think_and_visible(raw)

    text = _MD_TABLE_SEP_RE.sub(" ", raw)
    text = _MD_TABLE_HEADER_RE.sub(" ", text)
    text = re.sub(r"[*_`#|]+|=>", " ", text)
    text = re.sub(r"(?:^|\n)\s*(?:\d+\.\s+|[-•>]\s+)", " ", text)

    for pat in _BAREM_STRIP_PATTERNS:
        text = pat.sub(" ", text)
    for dpat in _DATE_MASK_PATTERNS:
        text = dpat.sub(" <DATE> ", text)

    text = _PERSON_MENTION_RE.sub(_replace_person_match, text)
    text = _NUM_MASK_RE.sub(" <NUM> ", text)
    return " ".join(text.split())


def _extract_masked_4grams_batch(texts: Sequence[str]) -> Tuple[List[Set[Tuple[Any, ...]]], str]:
    if not texts:
        return [], "regex_word_fallback"
    tok = _get_cached_qwen_tokenizer()
    if tok is not None:
        encodings = tok.encode_batch(list(texts))
        grams_list: List[Set[Tuple[Any, ...]]] = []
        for enc in encodings:
            ids = enc.ids
            if len(ids) < 4:
                grams_list.append(set())
            else:
                grams_list.append({tuple(ids[i : i + 4]) for i in range(len(ids) - 3)})
        return grams_list, "qwen25_cached_bpe"

    grams_list = []
    for txt in texts:
        ws = _FALLBACK_WORD_BPE_RE.findall(txt.lower())
        if len(ws) < 4:
            grams_list.append(set())
        else:
            grams_list.append({tuple(ws[i : i + 4]) for i in range(len(ws) - 3)})
    return grams_list, "regex_word_fallback"


def gate9_masked_prose_4gram_audit(
    sft_train: Sequence[Dict[str, Any]],
    sft_val: Sequence[Dict[str, Any]],
    *,
    prose_threshold: float = 0.65,
    union_threshold: float = 0.75,
) -> Tuple[List[str], Dict[str, Any]]:
    """Gate 9: Compute Val masked prose BPE 4-gram coverage by Train prose & Train+Prompt union per mode."""

    def _is_task_b_non_abstain(row: Dict[str, Any]) -> bool:
        meta = row.get("metadata") or {}
        if str(meta.get("task_type") or "LEGAL_SYNTHESIS").strip().upper() == "SLOT_EXTRACT":
            return False
        return not bool(meta.get("is_abstain", False))

    def _extract_asst_text(row: Dict[str, Any]) -> str:
        msgs = row.get("messages") or []
        assts = [str(m.get("content", "")) for m in msgs if m.get("role") == "assistant"]
        return assts[-1] if assts else ""

    train_task_b = [r for r in sft_train if _is_task_b_non_abstain(r)]
    val_task_b = [r for r in sft_val if _is_task_b_non_abstain(r)]

    if not val_task_b:
        return [], {}

    train_masked = [mask_legal_entities_and_headers(_extract_asst_text(r)) for r in train_task_b]
    val_masked_ans = [mask_legal_entities_and_headers(_extract_asst_text(r)) for r in val_task_b]
    val_masked_usr = [mask_legal_entities_and_headers(_get_user_from_row(r)) for r in val_task_b]

    all_grams, tok_backend = _extract_masked_4grams_batch([*train_masked, *val_masked_ans, *val_masked_usr])
    n_tr = len(train_masked)
    n_va = len(val_masked_ans)
    train_grams_list = all_grams[:n_tr]
    val_ans_grams_list = all_grams[n_tr : n_tr + n_va]
    val_usr_grams_list = all_grams[n_tr + n_va :]

    train_prose_union: Set[Tuple[Any, ...]] = set()
    for gset in train_grams_list:
        train_prose_union.update(gset)

    val_by_mode: Dict[str, List[int]] = defaultdict(list)
    for idx, row in enumerate(val_task_b):
        mode = str(row.get("mode") or "UNKNOWN").strip()
        val_by_mode[mode].append(idx)

    errors: List[str] = []
    by_mode_stats: Dict[str, Any] = {}
    for mode, indices in sorted(val_by_mode.items()):
        val_prose_g: Set[Tuple[Any, ...]] = set()
        val_prompt_g: Set[Tuple[Any, ...]] = set()
        for idx in indices:
            val_prose_g.update(val_ans_grams_list[idx])
            val_prompt_g.update(val_usr_grams_list[idx])

        total_g = len(val_prose_g)
        if total_g == 0:
            prose_cov = 0.0
            union_cov = 0.0
        else:
            prose_cov = len(val_prose_g & train_prose_union) / total_g
            union_cov = len(val_prose_g & (train_prose_union | val_prompt_g)) / total_g

        mode_ok = (prose_cov < prose_threshold) and (union_cov < union_threshold)
        by_mode_stats[mode] = {
            "val_samples": len(indices),
            "val_4grams_count": total_g,
            "prose_coverage": round(prose_cov, 4),
            "union_coverage": round(union_cov, 4),
            "prose_threshold": prose_threshold,
            "union_threshold": union_threshold,
            "tokenizer_backend": tok_backend,
            "passed": mode_ok,
        }
        if prose_cov >= prose_threshold:
            errors.append(
                f"Gate 9 ({mode}): Val masked prose 4-gram coverage by Train={prose_cov:.4f} >= {prose_threshold:.2f}"
            )
        if union_cov >= union_threshold:
            errors.append(
                f"Gate 9 ({mode}): Val masked prose+prompt union 4-gram coverage={union_cov:.4f} >= {union_threshold:.2f}"
            )
    return errors, by_mode_stats


def _check_cross_split_5gram_jaccard(
    train_rows: Sequence[Dict[str, Any]],
    val_rows: Sequence[Dict[str, Any]],
    *,
    split_label: str,
    threshold: float = 0.45,
) -> Tuple[List[str], float]:
    """Exact inverted-index 5-gram Jaccard check across ALL (val_item, train_item) pairs."""
    if not train_rows or not val_rows:
        return [], 0.0

    def _get_user(row: Dict[str, Any]) -> str:
        seq = row.get("messages") if "messages" in row else row.get("prompt")
        users = [str(m.get("content", "")) for m in (seq or []) if m.get("role") == "user"]
        return users[-1] if users else ""

    train_grams: List[Set[Tuple[str, ...]]] = []
    inv_idx: Dict[Tuple[str, ...], List[int]] = defaultdict(list)
    for t_idx, trow in enumerate(train_rows):
        grams = extract_5grams(_get_user(trow))
        train_grams.append(grams)
        for g in grams:
            inv_idx[g].append(t_idx)

    violations: List[str] = []
    max_jacc = 0.0
    for vrow in val_rows:
        v_id = str(vrow.get("id", "<val>"))
        v_grams = extract_5grams(_get_user(vrow))
        if not v_grams:
            continue
        candidate_counts: Counter[int] = Counter()
        for g in v_grams:
            for t_idx in inv_idx.get(g, ()):
                candidate_counts[t_idx] += 1
        for t_idx, inter in candidate_counts.items():
            union = len(v_grams) + len(train_grams[t_idx]) - inter
            jacc = (inter / union) if union else 0.0
            if jacc > max_jacc:
                max_jacc = jacc
            if jacc >= threshold:
                t_id = str(train_rows[t_idx].get("id", "<train>"))
                violations.append(
                    f"{split_label}: val '{v_id}' vs train '{t_id}' 5-gram Jaccard={jacc:.4f} >= {threshold}"
                )
    return violations, round(max_jacc, 4)


def _check_dpo_dynamic_counterfactual(
    *,
    row: Dict[str, Any],
    user_text: str,
    chosen_text: str,
    rejected_text: str,
    metadata: Dict[str, Any],
    record_id: str,
) -> List[str]:
    """Enforce Gate 7: zero '[DPO] ' prefix, zero static shortcut numbers, prompt entity grounding."""
    errs: List[str] = []
    if _DPO_PREFIX_RE.search(user_text) or _DPO_PREFIX_RE.search(chosen_text) or _DPO_PREFIX_RE.search(rejected_text):
        errs.append(f"{record_id}: forbidden '[DPO]' prefix detected")

    if not rejected_text.strip():
        return errs + [f"{record_id}: empty DPO rejected response"]
    if chosen_text.strip() == rejected_text.strip():
        return errs + [f"{record_id}: DPO chosen == rejected"]

    ctx_pool = f"{user_text} {chosen_text} {json.dumps(metadata.get('case_state') or {}, ensure_ascii=False)}"
    ctx_digits = re.sub(r"[.,]", "", ctx_pool)
    for static_amt in _STATIC_DPO_SHORTCUT_AMOUNTS:
        amt_digits = re.sub(r"[.,]", "", static_amt)
        if static_amt in rejected_text and static_amt not in ctx_pool and amt_digits not in ctx_digits:
            errs.append(
                f"{record_id}: DPO rejected contains hardcoded static shortcut amount '{static_amt}' absent from prompt/case"
            )

    # Verify rejected is dynamically grounded in THIS prompt's specific entities/keywords
    user_tokens = {
        normalize_for_search(tok)
        for tok in extract_word_tokens(user_text, drop_stopwords=True)
        if len(normalize_for_search(tok)) >= 3
    }
    rej_tokens = {
        normalize_for_search(tok)
        for tok in extract_word_tokens(rejected_text, drop_stopwords=True)
        if len(normalize_for_search(tok)) >= 3
    }
    overlap = len(user_tokens & rej_tokens)
    min_req = 1 if len(user_tokens) < 6 else 2
    if overlap < min_req:
        errs.append(
            f"{record_id}: DPO rejected lacks dynamic grounding in prompt entities (overlap={overlap} < {min_req})"
        )
    return errs


def _is_non_vppl_case(visible_text: str, metadata: Dict[str, Any]) -> bool:
    if metadata.get("is_vppl") is not False:
        return False
    norm_vis = normalize_for_search(visible_text)
    neg_markers = (
        "khong phai vi pham phap luat",
        "khong phai la vi pham phap luat",
        "khong phai vppl",
        "khong cau thanh vi pham phap luat",
        "khong cau thanh vi pham",
        "khong cau thanh vppl",
        "loai tru trach nhiem",
        "su kien bat ngo",
        "phong ve chinh dang",
        "tinh the cap thiet",
        "mat kha nang nhan thuc",
        "khong co nang luc trach nhiem",
        "chua du tuoi",
    )
    return any(m in norm_vis for m in neg_markers)


def _length_stats(vals: List[int]) -> Dict[str, int]:
    if not vals:
        return {"count": 0, "p50": 0, "p95": 0, "max": 0}
    ordered = sorted(vals)
    n = len(ordered)
    return {
        "count": n,
        "p50": ordered[int(0.50 * (n - 1))],
        "p95": ordered[int(0.95 * (n - 1))],
        "max": ordered[-1],
    }


def _token_stats(vals: List[int], max_seq_len: int = 2048) -> Dict[str, Any]:
    base = _length_stats(vals)
    trunc_cnt = sum(1 for x in vals if x >= max_seq_len)
    base["truncated_pct"] = round(100.0 * trunc_cnt / max(1, len(vals)), 2) if vals else 0.0
    base["max_seq_len"] = max_seq_len
    return base


def audit_datasets(
    *,
    sft_train_path: Path,
    sft_val_path: Path,
    dpo_train_path: Path,
    dpo_val_path: Path,
    db_path: Path = DEFAULT_DB_PATH,
    holdout_path: Path = DEFAULT_HOLDOUT_PATH,
    sha_path: Path = DEFAULT_SHA_PATH,
    max_sft_prompt_chars: int = 5600,
    max_dpo_prompt_chars: int = 5600,
    enforce_v21_anti_memorization: bool = False,
    enforce_v22_post_training: bool = False,
    max_samples_per_family: int = 3,
    min_unique_opening_ratio: float = 0.80,
    cross_split_jaccard_threshold: float = 0.45,
    cross_split_cosine_threshold: float = 0.80,
    holdout_jaccard_threshold_v22: float = 0.40,
    holdout_cosine_threshold_v22: float = 0.80,
    min_non_vppl_ratio: float = 0.25,
    min_adversarial_anchor_ratio: float = 0.15,
    max_adversarial_anchor_ratio: float = 0.25,
    max_sft_p50_tokens: int = 1600,
    max_sft_truncated_pct: Optional[float] = None,
    max_seq_len: Optional[int] = None,
    max_dpo_prompt_tokens_v22: int = 2048,
    max_dpo_truncated_pct_v22: float = 2.0,
    gate9_prose_threshold: float = 0.65,
    gate9_union_threshold: float = 0.75,
) -> Dict[str, Any]:
    """Run independent 6-Gate (v2.0), 8-Gate (v2.1), or 9-Gate Post-Training (v2.2) audit over SFT & DPO datasets."""
    enforce_v22 = bool(enforce_v22_post_training)
    enforce_v21 = bool(enforce_v21_anti_memorization or enforce_v22)
    eff_max_seq_len = max_seq_len if max_seq_len is not None else (3072 if enforce_v22 else 2048)
    eff_max_sft_trunc_pct = max_sft_truncated_pct if max_sft_truncated_pct is not None else (2.0 if enforce_v22 else 5.0)
    eff_holdout_jacc = holdout_jaccard_threshold_v22 if enforce_v22 else 0.45
    eff_holdout_cos = holdout_cosine_threshold_v22 if enforce_v22 else None

    freeze_info = verify_freeze(holdout_path, sha_path)
    holdout_data = json.loads(holdout_path.read_text(encoding="utf-8"))
    holdout_items = holdout_data.get("items", [])

    sft_train = _load_jsonl(sft_train_path)
    sft_val = _load_jsonl(sft_val_path)
    dpo_train = _load_jsonl(dpo_train_path)
    dpo_val = _load_jsonl(dpo_val_path)

    holdout_leaks: List[str] = []
    corpus_sha_errors: List[str] = []
    split_overlaps: List[str] = []
    diversity_errors: List[str] = []
    think_raft_errors: List[str] = []
    balance_errors: List[str] = []
    citation_errors: List[str] = []
    conservation_errors: List[str] = []
    hygiene_errors: List[str] = []
    barem_errors: List[str] = []
    dpo_pair_errors: List[str] = []
    length_errors: List[str] = []
    gate9_errors: List[str] = []
    gate9_by_mode: Dict[str, Any] = {}

    sft_prompt_lengths: List[int] = []
    dpo_prompt_lengths: List[int] = []
    sft_token_lengths: List[int] = []
    dpo_prompt_token_lengths: List[int] = []
    dpo_full_token_lengths: List[int] = []
    tokenizer_backend = "calibrated_char_ratio"

    total_citations_checked = 0
    total_inherit_checked = 0

    sft_train_qs: set[str] = set()
    dpo_train_qs: set[str] = set()
    sft_train_families: set[str] = set()
    sft_val_families: set[str] = set()
    dpo_train_families: set[str] = set()
    dpo_val_families: set[str] = set()
    sft_family_counts: Counter[str] = Counter()
    dpo_family_counts: Counter[str] = Counter()

    sft_think_openings: List[str] = []
    sft_answer_openings: List[str] = []
    sft_non_abstain_count = 0
    sft_task_b_non_abstain_count = 0
    sft_task_a_count = 0
    sft_distractor_count = 0
    sft_abstain_count = 0
    anchored_task_b_total = 0
    adversarial_anchor_count = 0
    vppl_total = 0
    vppl_non_vppl_count = 0
    dpo_seen_rejected: Dict[str, str] = {}

    if enforce_v21:
        if not sft_train:
            split_overlaps.append("SFT train split is empty")
        if not sft_val:
            split_overlaps.append("SFT val split is empty")
        if not dpo_train:
            split_overlaps.append("DPO train split is empty")
        if not dpo_val:
            split_overlaps.append("DPO val split is empty")

    with CorpusStore(db_path) as store:
        corpus_sha = store.corpus_sha256

        if enforce_v22:
            manifest_path = sft_train_path.parent / "dataset_manifest.json"
            if manifest_path.exists():
                try:
                    manifest_obj = json.loads(manifest_path.read_text(encoding="utf-8"))
                except Exception as exc:
                    corpus_sha_errors.append(f"dataset_manifest.json invalid JSON ({exc})")
                else:
                    m_sha = str(manifest_obj.get("corpus_sha256") or "").strip()
                    schema_ver = str(manifest_obj.get("schema_version") or "")
                    if ("corpus_sha256" in manifest_obj or "v2.2" in schema_ver) and m_sha != corpus_sha:
                        corpus_sha_errors.append(
                            f"dataset_manifest.json corpus_sha256 '{m_sha}' != DB '{corpus_sha}'"
                        )

        # Audit SFT Train & Val
        for split_name, rows in (("sft_train", sft_train), ("sft_val", sft_val)):
            for row in rows:
                rid = str(row.get("id", "<unknown>"))
                mode = str(row.get("mode", ""))
                meta = row.get("metadata") or {}
                task_type = str(meta.get("task_type") or "LEGAL_SYNTHESIS").strip().upper() if enforce_v22 else "LEGAL_SYNTHESIS"
                msgs = row.get("messages") or []
                prompt_chars = sum(
                    len(str(m.get("content", "")))
                    for m in msgs
                    if m.get("role") in ("system", "user")
                )
                sft_prompt_lengths.append(prompt_chars)
                if not enforce_v22 and prompt_chars > max_sft_prompt_chars:
                    length_errors.append(
                        f"{rid} ({split_name}): SFT prompt_chars={prompt_chars} > {max_sft_prompt_chars}"
                    )

                sys_turns = [str(m.get("content", "")) for m in msgs if m.get("role") == "system"]
                sys_text = sys_turns[0] if sys_turns else ""
                user_turns = [str(m.get("content", "")) for m in msgs if m.get("role") == "user"]
                user_text = user_turns[-1] if user_turns else ""
                asst_turns = [str(m.get("content", "")) for m in msgs if m.get("role") == "assistant"]
                asst_text = asst_turns[-1] if asst_turns else ""

                if enforce_v22:
                    row_sha = str(meta.get("corpus_sha256") or "").strip()
                    if row_sha != corpus_sha:
                        corpus_sha_errors.append(
                            f"{rid} ({split_name}): metadata.corpus_sha256 '{row_sha}' != DB '{corpus_sha}'"
                        )
                    if bool(meta.get("uses_compact_text", False)):
                        length_errors.append(f"{rid} ({split_name}): forbidden uses_compact_text=True under v2.2")
                    rag_blk = _extract_rag_context_block(sys_text)
                    if rag_blk and ("..." in rag_blk or "\u2026" in rag_blk):
                        length_errors.append(f"{rid} ({split_name}): synthetic truncated '...' in RAG citations")

                norm_u = normalize_for_search(user_text)
                if split_name == "sft_train":
                    sft_train_qs.add(norm_u)
                elif norm_u in sft_train_qs:
                    split_overlaps.append(f"{rid}: SFT val question overlaps SFT train")

                fam_id = _extract_family_id(row)
                if enforce_v21:
                    if not fam_id:
                        split_overlaps.append(f"{rid} ({split_name}): missing scenario_family_id")
                    else:
                        sft_family_counts[fam_id] += 1
                        if split_name == "sft_train":
                            sft_train_families.add(fam_id)
                        else:
                            sft_val_families.add(fam_id)
                            if fam_id in sft_train_families:
                                split_overlaps.append(
                                    f"{rid}: SFT val scenario_family_id '{fam_id}' overlaps SFT train"
                                )

                for field_name, txt in (("user", user_text), ("assistant", asst_text)):
                    leaked, info = is_holdout_leak(
                        txt,
                        holdout_items,
                        jaccard_threshold=eff_holdout_jacc,
                        cosine_threshold=eff_holdout_cos,
                    )
                    if leaked:
                        holdout_leaks.append(f"{rid} ({split_name}.{field_name}): {info}")

                is_abstain = bool(meta.get("is_abstain", False))
                if enforce_v21 and _DPO_PREFIX_RE.search(user_text):
                    hygiene_errors.append(f"{rid} ({split_name}.user): forbidden '[DPO]' prefix detected")
                hygiene_errors.extend(
                    _check_output_hygiene(
                        asst_text,
                        mode=mode,
                        is_abstain=is_abstain,
                        record_id=rid,
                        task_type=task_type,
                    )
                )

                if task_type == "SLOT_EXTRACT":
                    sft_task_a_count += 1
                    conservation_errors.extend(
                        _check_task_a_slot_record(
                            asst_text,
                            mode=mode,
                            metadata=meta,
                            record_id=rid,
                            db_path=db_path,
                        )
                    )
                    continue

                think, visible, _ = split_think_and_visible(asst_text)
                barem_errors.extend(_check_mode_barem_structure(visible, mode=mode, is_abstain=is_abstain, record_id=rid))

                if enforce_v21:
                    if is_abstain:
                        sft_abstain_count += 1
                    else:
                        sft_non_abstain_count += 1
                        sft_task_b_non_abstain_count += 1
                        if meta.get("distractor_doc_ids"):
                            sft_distractor_count += 1
                        sft_think_openings.append(_opening_frame(think, 120))
                        sft_answer_openings.append(_opening_frame(visible, 180))
                        think_raft_errors.extend(
                            _check_true_raft_think(
                                think,
                                metadata=meta,
                                is_abstain=is_abstain,
                                record_id=rid,
                                forbid_v21_wrappers=enforce_v22,
                            )
                        )
                        if mode == "VPPL_ELEMENTS":
                            vppl_total += 1
                            if _is_non_vppl_case(visible, meta):
                                vppl_non_vppl_count += 1

                        if enforce_v22:
                            has_anchor = (
                                "[SYMBOLIC_ANCHOR" in sys_text
                                or meta.get("anchor_status") in ("VERIFIED", "PARTIAL_EXTRACTION")
                                or bool(meta.get("has_symbolic_anchor"))
                            )
                            if has_anchor:
                                anchored_task_b_total += 1
                                if meta.get("anchor_status") == "PARTIAL_EXTRACTION":
                                    adversarial_anchor_count += 1
                                    if "[SYMBOLIC_ANCHOR" in sys_text and "PARTIAL_EXTRACTION" not in sys_text:
                                        conservation_errors.append(
                                            f"{rid}: metadata.anchor_status=='PARTIAL_EXTRACTION' missing in system [SYMBOLIC_ANCHOR]"
                                        )

                if not is_abstain:
                    cit_cnt, cit_errs = _check_citations_grounded(
                        visible,
                        store=store,
                        mode=mode,
                        metadata=meta,
                        record_id=rid,
                        system_text=sys_text,
                        enforce_v22_in_context=enforce_v22,
                    )
                    total_citations_checked += cit_cnt
                    citation_errors.extend(cit_errs)

                if mode == "CIVIL_INHERIT" and not is_abstain:
                    total_inherit_checked += 1
                    conservation_errors.extend(
                        _check_inheritance_conservation(
                            visible,
                            metadata=meta,
                            record_id=rid,
                            check_no_will_art644=enforce_v21,
                            enforce_v22=enforce_v22,
                            system_text=sys_text,
                            think_text=think,
                        )
                    )
                elif mode == "CRIMINAL_AGE" and not is_abstain and enforce_v21:
                    conservation_errors.extend(
                        _check_criminal_age_grounding(
                            visible,
                            metadata=meta,
                            record_id=rid,
                            require_age_input=True,
                            db_path=(db_path if enforce_v22 else None),
                            enforce_v22=enforce_v22,
                        )
                    )

        # Precompute DPO chosen/rejected raw token lengths in batch for v2.2 Gate 7
        all_dpo_rows = list(dpo_train) + list(dpo_val)
        dpo_chosen_texts: List[str] = []
        dpo_rej_texts: List[str] = []
        for row in all_dpo_rows:
            chosen_msgs = row.get("chosen") or []
            rejected_msgs = row.get("rejected") or []
            dpo_chosen_texts.append(
                next((str(m.get("content", "")) for m in chosen_msgs if m.get("role") == "assistant"), "")
            )
            dpo_rej_texts.append(
                next((str(m.get("content", "")) for m in rejected_msgs if m.get("role") == "assistant"), "")
            )
        dpo_chosen_bpe_lens, _ = _count_texts_bpe_tokens_batch(dpo_chosen_texts) if enforce_v22 else ([], "")
        dpo_rej_bpe_lens, _ = _count_texts_bpe_tokens_batch(dpo_rej_texts) if enforce_v22 else ([], "")
        dpo_global_idx = 0

        # Audit DPO Train & Val
        for split_name, rows in (("dpo_train", dpo_train), ("dpo_val", dpo_val)):
            for row in rows:
                rid = str(row.get("id", "<unknown>"))
                mode = str(row.get("mode", ""))
                meta = row.get("metadata") or {}
                task_type = str(meta.get("task_type") or "LEGAL_SYNTHESIS").strip().upper() if enforce_v22 else "LEGAL_SYNTHESIS"
                prompt_msgs = row.get("prompt") or []
                prompt_chars = sum(len(str(m.get("content", ""))) for m in prompt_msgs)
                dpo_prompt_lengths.append(prompt_chars)
                if not enforce_v22 and prompt_chars > max_dpo_prompt_chars:
                    length_errors.append(
                        f"{rid} ({split_name}): DPO prompt_chars={prompt_chars} > {max_dpo_prompt_chars}"
                    )

                sys_turns = [str(m.get("content", "")) for m in prompt_msgs if m.get("role") == "system"]
                sys_text = sys_turns[0] if sys_turns else ""
                dpo_user_turns = [str(m.get("content", "")) for m in prompt_msgs if m.get("role") == "user"]
                user_text = dpo_user_turns[-1] if dpo_user_turns else ""
                chosen_text = dpo_chosen_texts[dpo_global_idx]
                rejected_text = dpo_rej_texts[dpo_global_idx]
                c_tok_len = dpo_chosen_bpe_lens[dpo_global_idx] if enforce_v22 else 0
                r_tok_len = dpo_rej_bpe_lens[dpo_global_idx] if enforce_v22 else 0
                dpo_global_idx += 1

                if enforce_v22:
                    row_sha = str(meta.get("corpus_sha256") or "").strip()
                    if row_sha != corpus_sha:
                        corpus_sha_errors.append(
                            f"{rid} ({split_name}): metadata.corpus_sha256 '{row_sha}' != DB '{corpus_sha}'"
                        )
                    if bool(meta.get("uses_compact_text", False)):
                        length_errors.append(f"{rid} ({split_name}): forbidden uses_compact_text=True under v2.2")
                    rag_blk = _extract_rag_context_block(sys_text)
                    if rag_blk and ("..." in rag_blk or "\u2026" in rag_blk):
                        length_errors.append(f"{rid} ({split_name}): synthetic truncated '...' in RAG citations")

                norm_u = normalize_for_search(user_text)
                if split_name == "dpo_train":
                    dpo_train_qs.add(norm_u)
                elif norm_u in dpo_train_qs:
                    split_overlaps.append(f"{rid}: DPO val question overlaps DPO train")

                fam_id = _extract_family_id(row)
                if enforce_v21:
                    if not fam_id:
                        split_overlaps.append(f"{rid} ({split_name}): DPO missing scenario_family_id")
                    else:
                        dpo_family_counts[fam_id] += 1
                        if split_name == "dpo_train":
                            dpo_train_families.add(fam_id)
                        else:
                            dpo_val_families.add(fam_id)
                            if fam_id in dpo_train_families:
                                split_overlaps.append(
                                    f"{rid}: DPO val scenario_family_id '{fam_id}' overlaps DPO train"
                                )

                if not rejected_text.strip():
                    dpo_pair_errors.append(f"{rid}: empty DPO rejected response")
                elif chosen_text.strip() == rejected_text.strip():
                    dpo_pair_errors.append(f"{rid}: DPO chosen == rejected")

                if enforce_v21:
                    norm_rej = normalize_for_search(rejected_text)
                    if norm_rej:
                        prev_id = dpo_seen_rejected.get(norm_rej)
                        if prev_id is not None:
                            dpo_pair_errors.append(
                                f"{rid}: duplicate DPO rejected boilerplate matches '{prev_id}'"
                            )
                        else:
                            dpo_seen_rejected[norm_rej] = rid
                    dpo_pair_errors.extend(
                        _check_dpo_dynamic_counterfactual(
                            row=row,
                            user_text=user_text,
                            chosen_text=chosen_text,
                            rejected_text=rejected_text,
                            metadata=meta,
                            record_id=rid,
                        )
                    )
                if enforce_v22:
                    dpo_pair_errors.extend(
                        _check_dpo_v22_pair(
                            chosen_text=chosen_text,
                            rejected_text=rejected_text,
                            chosen_tokens=c_tok_len,
                            rej_tokens=r_tok_len,
                            metadata=meta,
                            record_id=rid,
                        )
                    )

                leak_fields = [("prompt.user", user_text), ("chosen", chosen_text)]
                if enforce_v21:
                    leak_fields.append(("rejected", rejected_text))
                for field_name, txt in leak_fields:
                    leaked, info = is_holdout_leak(
                        txt,
                        holdout_items,
                        jaccard_threshold=eff_holdout_jacc,
                        cosine_threshold=eff_holdout_cos,
                    )
                    if leaked:
                        holdout_leaks.append(f"{rid} ({split_name}.{field_name}): {info}")

                is_abstain = bool(meta.get("is_abstain", False))
                hygiene_errors.extend(
                    _check_output_hygiene(
                        chosen_text,
                        mode=mode,
                        is_abstain=is_abstain,
                        record_id=rid,
                        task_type=task_type,
                    )
                )

                if task_type == "SLOT_EXTRACT":
                    conservation_errors.extend(
                        _check_task_a_slot_record(
                            chosen_text,
                            mode=mode,
                            metadata=meta,
                            record_id=rid,
                            db_path=db_path,
                        )
                    )
                    continue

                think, visible, _ = split_think_and_visible(chosen_text)
                barem_errors.extend(_check_mode_barem_structure(visible, mode=mode, is_abstain=is_abstain, record_id=rid))

                if enforce_v21:
                    think_raft_errors.extend(
                        _check_true_raft_think(
                            think,
                            metadata=meta,
                            is_abstain=is_abstain,
                            record_id=rid,
                            forbid_v21_wrappers=enforce_v22,
                        )
                    )
                    if enforce_v22 and not is_abstain:
                        has_anchor = (
                            "[SYMBOLIC_ANCHOR" in sys_text
                            or meta.get("anchor_status") in ("VERIFIED", "PARTIAL_EXTRACTION")
                            or bool(meta.get("has_symbolic_anchor"))
                        )
                        if has_anchor:
                            anchored_task_b_total += 1
                            if meta.get("anchor_status") == "PARTIAL_EXTRACTION":
                                adversarial_anchor_count += 1
                                if "[SYMBOLIC_ANCHOR" in sys_text and "PARTIAL_EXTRACTION" not in sys_text:
                                    conservation_errors.append(
                                        f"{rid}: metadata.anchor_status=='PARTIAL_EXTRACTION' missing in system [SYMBOLIC_ANCHOR]"
                                    )

                if not is_abstain:
                    cit_cnt, cit_errs = _check_citations_grounded(
                        visible,
                        store=store,
                        mode=mode,
                        metadata=meta,
                        record_id=rid,
                        system_text=sys_text,
                        enforce_v22_in_context=enforce_v22,
                    )
                    total_citations_checked += cit_cnt
                    citation_errors.extend(cit_errs)

                if mode == "CIVIL_INHERIT" and not is_abstain:
                    total_inherit_checked += 1
                    conservation_errors.extend(
                        _check_inheritance_conservation(
                            visible,
                            metadata=meta,
                            record_id=rid,
                            check_no_will_art644=enforce_v21,
                            enforce_v22=enforce_v22,
                            system_text=sys_text,
                            think_text=think,
                        )
                    )
                elif mode == "CRIMINAL_AGE" and not is_abstain and enforce_v21:
                    conservation_errors.extend(
                        _check_criminal_age_grounding(
                            visible,
                            metadata=meta,
                            record_id=rid,
                            require_age_input=True,
                            db_path=(db_path if enforce_v22 else None),
                            enforce_v22=enforce_v22,
                        )
                    )

    # Post-loop aggregate Anti-Memorization & Post-Training Gates
    if enforce_v21:
        sft_token_lengths, tokenizer_backend = estimate_chatml_token_counts_batch(
            [r.get("messages") or [] for r in (sft_train + sft_val)]
        )
        dpo_prompt_token_lengths, _ = estimate_chatml_token_counts_batch(
            [r.get("prompt") or [] for r in (dpo_train + dpo_val)]
        )
        if enforce_v22 and (dpo_train or dpo_val):
            dpo_full_chosen, _ = estimate_chatml_token_counts_batch(
                [list(r.get("prompt") or []) + list(r.get("chosen") or []) for r in (dpo_train + dpo_val)]
            )
            dpo_full_rej, _ = estimate_chatml_token_counts_batch(
                [list(r.get("prompt") or []) + list(r.get("rejected") or []) for r in (dpo_train + dpo_val)]
            )
            dpo_full_token_lengths = [max(c, r) for c, r in zip(dpo_full_chosen, dpo_full_rej)]

    sft_token_stats = _token_stats(sft_token_lengths, max_seq_len=eff_max_seq_len)
    dpo_prompt_max = max_dpo_prompt_tokens_v22 if enforce_v22 else 1280
    dpo_prompt_token_stats = _token_stats(dpo_prompt_token_lengths, max_seq_len=dpo_prompt_max)
    dpo_full_token_stats = _token_stats(dpo_full_token_lengths, max_seq_len=eff_max_seq_len)

    max_sft_cross_jacc = 0.0
    max_dpo_cross_jacc = 0.0
    max_sft_cross_cos = 0.0
    max_dpo_cross_cos = 0.0
    unique_think_ratio = 1.0
    unique_answer_ratio = 1.0
    non_vppl_ratio = 1.0
    dpo_corpus_mean_rel_diff = 0.0
    adv_anchor_ratio = 0.0

    if enforce_v21:
        # Gate 1 / Gate 3: Cross-split 5-gram Jaccard < 0.45 (+ BoW Cosine < 0.80 & SFT/DPO family disjointness in v2.2)
        sft_jacc_errs, max_sft_cross_jacc = _check_cross_split_5gram_jaccard(
            sft_train, sft_val, split_label="SFT", threshold=cross_split_jaccard_threshold
        )
        dpo_jacc_errs, max_dpo_cross_jacc = _check_cross_split_5gram_jaccard(
            dpo_train, dpo_val, split_label="DPO", threshold=cross_split_jaccard_threshold
        )
        split_overlaps.extend(sft_jacc_errs)
        split_overlaps.extend(dpo_jacc_errs)

        if enforce_v22:
            sft_all_fams = sft_train_families | sft_val_families
            dpo_all_fams = dpo_train_families | dpo_val_families
            for overlap_fam in sorted(sft_all_fams & dpo_all_fams):
                split_overlaps.append(
                    f"Cross-stage scenario_family_id overlap between SFT and DPO: '{overlap_fam}'"
                )
            sft_cos_errs, max_sft_cross_cos = _check_cross_split_bow_cosine(
                sft_train, sft_val, split_label="SFT", threshold=cross_split_cosine_threshold
            )
            dpo_cos_errs, max_dpo_cross_cos = _check_cross_split_bow_cosine(
                dpo_train, dpo_val, split_label="DPO", threshold=cross_split_cosine_threshold
            )
            split_overlaps.extend(sft_cos_errs)
            split_overlaps.extend(dpo_cos_errs)

        # Gate 2: Anti-Clone Diversity
        for dataset_tag, fam_counts in (("SFT", sft_family_counts), ("DPO", dpo_family_counts)):
            for fam, cnt in fam_counts.items():
                if cnt > max_samples_per_family:
                    diversity_errors.append(
                        f"{dataset_tag}: scenario_family_id '{fam}' has {cnt} > {max_samples_per_family} samples"
                    )

        diversity_den = sft_task_b_non_abstain_count if enforce_v22 else sft_non_abstain_count
        if diversity_den == 0:
            diversity_errors.append("SFT: zero non-abstain Task B samples found")
        else:
            unique_think_ratio = round(len(set(sft_think_openings)) / diversity_den, 4)
            unique_answer_ratio = round(len(set(sft_answer_openings)) / diversity_den, 4)
            if unique_think_ratio < min_unique_opening_ratio:
                diversity_errors.append(
                    f"SFT: unique <think> opening ratio {unique_think_ratio:.3f} < {min_unique_opening_ratio:.2f}"
                )
            if unique_answer_ratio < min_unique_opening_ratio:
                diversity_errors.append(
                    f"SFT: unique answer opening ratio {unique_answer_ratio:.3f} < {min_unique_opening_ratio:.2f}"
                )

        # RAFT distractor injection ratio
        if diversity_den >= 5:
            dist_ratio = sft_distractor_count / diversity_den
            if dist_ratio < 0.65:
                think_raft_errors.append(
                    f"SFT: distractor injection ratio {dist_ratio:.3f} < 0.65 ({sft_distractor_count}/{diversity_den})"
                )

        # Gate 4 v2.2 aggregates: Task A presence & 15-25% adversarial anchor ratio
        if enforce_v22:
            if sft_task_a_count == 0:
                conservation_errors.append("Gate 4: SFT has zero Task A (SLOT_EXTRACT) samples")
            if anchored_task_b_total == 0:
                conservation_errors.append("Gate 4: zero anchored Task B samples found across SFT+DPO")
            else:
                adv_anchor_ratio = round(adversarial_anchor_count / anchored_task_b_total, 4)
                raw_adv_ratio = adversarial_anchor_count / anchored_task_b_total
                if not (
                    min_adversarial_anchor_ratio - 1e-9
                    <= raw_adv_ratio
                    <= max_adversarial_anchor_ratio + 1e-9
                ):
                    conservation_errors.append(
                        f"Gate 4: adversarial_anchor_ratio={raw_adv_ratio:.4f} "
                        f"({adversarial_anchor_count}/{anchored_task_b_total}) outside "
                        f"[{min_adversarial_anchor_ratio:.2f}, {max_adversarial_anchor_ratio:.2f}]"
                    )

        # Gate 5: Negative/Boundary Legal Balance
        if vppl_total > 0:
            non_vppl_ratio = round(vppl_non_vppl_count / vppl_total, 4)
            if non_vppl_ratio < min_non_vppl_ratio:
                balance_errors.append(
                    f"VPPL_ELEMENTS: non-VPPL ratio {non_vppl_ratio:.3f} < {min_non_vppl_ratio:.2f} "
                    f"({vppl_non_vppl_count}/{vppl_total})"
                )
        sft_total = len(sft_train) + len(sft_val)
        if enforce_v22:
            min_abstain_req = max(1, int(math.ceil(0.03 * sft_total))) if sft_total > 0 else 1
        else:
            min_abstain_req = max(1, int(0.03 * sft_total)) if sft_total > 0 else 1
        if sft_abstain_count < min_abstain_req:
            balance_errors.append(
                f"SFT: insufficient honest ABSTAIN samples ({sft_abstain_count} < {min_abstain_req})"
            )

        # Gate 7 v2.2 aggregate: DPO corpus mean relative token diff < 15%
        if enforce_v22 and dpo_chosen_bpe_lens:
            mean_c = sum(dpo_chosen_bpe_lens) / len(dpo_chosen_bpe_lens)
            mean_r = sum(dpo_rej_bpe_lens) / len(dpo_rej_bpe_lens)
            raw_diff = abs(mean_r - mean_c) / max(1e-9, mean_c)
            dpo_corpus_mean_rel_diff = round(raw_diff, 4)
            if raw_diff >= 0.15:
                dpo_pair_errors.append(
                    f"Gate 7: DPO corpus mean relative token diff={raw_diff:.4f} >= 0.15 "
                    f"(mean_chosen={mean_c:.1f}, mean_rejected={mean_r:.1f})"
                )

        # Gate 8: Token Budget
        if not enforce_v22 and sft_token_stats["p50"] > max_sft_p50_tokens:
            length_errors.append(
                f"SFT token p50={sft_token_stats['p50']} > {max_sft_p50_tokens} ({tokenizer_backend})"
            )
        if sft_token_stats["truncated_pct"] > eff_max_sft_trunc_pct:
            length_errors.append(
                f"SFT truncated_pct={sft_token_stats['truncated_pct']}% > {eff_max_sft_trunc_pct}% at {eff_max_seq_len}"
            )
        if enforce_v22:
            if dpo_prompt_token_stats["truncated_pct"] > max_dpo_truncated_pct_v22:
                length_errors.append(
                    f"DPO prompt truncated_pct={dpo_prompt_token_stats['truncated_pct']}% > "
                    f"{max_dpo_truncated_pct_v22}% at {dpo_prompt_max}"
                )
            if dpo_full_token_stats["truncated_pct"] > max_dpo_truncated_pct_v22:
                length_errors.append(
                    f"DPO full truncated_pct={dpo_full_token_stats['truncated_pct']}% > "
                    f"{max_dpo_truncated_pct_v22}% at {eff_max_seq_len}"
                )

        # Gate 9: Masked Prose BPE 4-gram Entropy
        if enforce_v22:
            gate9_errors, gate9_by_mode = gate9_masked_prose_4gram_audit(
                sft_train,
                sft_val,
                prose_threshold=gate9_prose_threshold,
                union_threshold=gate9_union_threshold,
            )

    passed = (
        bool(freeze_info.get("matched", False))
        and not corpus_sha_errors
        and not holdout_leaks
        and not split_overlaps
        and not diversity_errors
        and not think_raft_errors
        and not balance_errors
        and not citation_errors
        and not conservation_errors
        and not hygiene_errors
        and not barem_errors
        and not dpo_pair_errors
        and not length_errors
        and not gate9_errors
    )

    audit_profile = (
        "v2.2-9gates"
        if enforce_v22
        else ("v2.1-8gates" if enforce_v21 else "v2.0-6gates")
    )

    counts_dict: Dict[str, Any] = {
        "sft_train": len(sft_train),
        "sft_val": len(sft_val),
        "sft_total": len(sft_train) + len(sft_val),
        "dpo_train": len(dpo_train),
        "dpo_val": len(dpo_val),
        "dpo_total": len(dpo_train) + len(dpo_val),
        "sft_modes": dict(Counter(r.get("mode", "") for r in sft_train + sft_val)),
        "dpo_modes": dict(Counter(r.get("mode", "") for r in dpo_train + dpo_val)),
        "dpo_error_categories": dict(Counter(r.get("error_category", "") for r in dpo_train + dpo_val)),
        "citations_checked": total_citations_checked,
        "civil_inherit_checked": total_inherit_checked,
        "sft_abstain_count": sft_abstain_count,
        "vppl_total": vppl_total,
        "vppl_non_vppl_count": vppl_non_vppl_count,
        "vppl_non_vppl_ratio": non_vppl_ratio,
        "unique_think_opening_ratio": unique_think_ratio,
        "unique_answer_opening_ratio": unique_answer_ratio,
        "max_sft_cross_split_jaccard": max_sft_cross_jacc,
        "max_dpo_cross_split_jaccard": max_dpo_cross_jacc,
        "tokenizer_backend": tokenizer_backend,
        "length_stats": {
            "sft_prompt_chars": _length_stats(sft_prompt_lengths),
            "dpo_prompt_chars": _length_stats(dpo_prompt_lengths),
            "sft_chatml_tokens": sft_token_stats,
            "dpo_prompt_tokens": dpo_prompt_token_stats,
        },
    }
    if enforce_v22:
        sft_total_cnt = len(sft_train) + len(sft_val)
        counts_dict["sft_task_a_count"] = sft_task_a_count
        counts_dict["sft_task_a_ratio"] = round(sft_task_a_count / max(1, sft_total_cnt), 4)
        counts_dict["sft_task_b_non_abstain_count"] = sft_task_b_non_abstain_count
        counts_dict["anchored_task_b_total"] = anchored_task_b_total
        counts_dict["adversarial_anchor_count"] = adversarial_anchor_count
        counts_dict["adversarial_anchor_ratio"] = adv_anchor_ratio
        counts_dict["max_sft_cross_bow_cosine"] = max_sft_cross_cos
        counts_dict["max_dpo_cross_bow_cosine"] = max_dpo_cross_cos
        counts_dict["dpo_corpus_mean_rel_diff"] = dpo_corpus_mean_rel_diff
        counts_dict["length_stats"]["dpo_chatml_tokens"] = dpo_full_token_stats

    gates_dict: Dict[str, Any] = {
        "holdout_freeze_matched": bool(freeze_info.get("matched", False)),
        "holdout_leaks_count": len(holdout_leaks),
        "split_overlaps_count": len(split_overlaps),
        "diversity_errors_count": len(diversity_errors),
        "think_raft_errors_count": len(think_raft_errors),
        "balance_errors_count": len(balance_errors),
        "citation_errors_count": len(citation_errors),
        "inheritance_conservation_errors_count": len(conservation_errors),
        "hygiene_errors_count": len(hygiene_errors),
        "barem_errors_count": len(barem_errors),
        "dpo_pair_errors_count": len(dpo_pair_errors),
        "length_errors_count": len(length_errors),
    }
    error_samples_dict: Dict[str, Any] = {
        "holdout_leaks": holdout_leaks[:20],
        "split_overlaps": split_overlaps[:20],
        "diversity_errors": diversity_errors[:20],
        "think_raft_errors": think_raft_errors[:20],
        "balance_errors": balance_errors[:20],
        "citation_errors": citation_errors[:20],
        "conservation_errors": conservation_errors[:20],
        "hygiene_errors": hygiene_errors[:20],
        "barem_errors": barem_errors[:20],
        "dpo_pair_errors": dpo_pair_errors[:20],
        "length_errors": length_errors[:20],
    }
    if enforce_v22:
        gates_dict["corpus_sha256_matched"] = not corpus_sha_errors
        gates_dict["corpus_sha256_errors_count"] = len(corpus_sha_errors)
        gates_dict["gate9_masked_4gram_errors_count"] = len(gate9_errors)
        gates_dict["gate9_masked_4gram_by_mode"] = gate9_by_mode
        error_samples_dict["corpus_sha_errors"] = corpus_sha_errors[:20]
        error_samples_dict["gate9_masked_4gram_errors"] = gate9_errors[:20]

    return {
        "passed": passed,
        "audit_profile": audit_profile,
        "corpus_sha256": corpus_sha,
        "holdout_freeze": freeze_info,
        "counts": counts_dict,
        "gates": gates_dict,
        "error_samples": error_samples_dict,
    }


def audit_datasets_v21(**kwargs: Any) -> Dict[str, Any]:
    """Convenience entrypoint enforcing all 8 v2.1 Anti-Memorization Gates."""
    kwargs["enforce_v21_anti_memorization"] = True
    kwargs["enforce_v22_post_training"] = False
    return audit_datasets(**kwargs)


def audit_datasets_v22(**kwargs: Any) -> Dict[str, Any]:
    """Convenience entrypoint enforcing all 9 v2.2 Post-Training Hard Gates."""
    kwargs["enforce_v21_anti_memorization"] = True
    kwargs["enforce_v22_post_training"] = True
    return audit_datasets(**kwargs)


def package_kaggle_dataset(
    *,
    artifacts_dir: Path,
    output_zip_path: Path,
    training_scripts: Sequence[Path],
    audit_report_name: str = "audit_report.json",
    extra_files: Optional[Sequence[Path]] = None,
) -> Dict[str, Any]:
    """Package verified SFT/DPO datasets + manifests + Kaggle scripts into a single .zip + .sha256."""
    required_files = [
        artifacts_dir / "train_sft_v2.jsonl",
        artifacts_dir / "val_sft_v2.jsonl",
        artifacts_dir / "train_dpo_v2.jsonl",
        artifacts_dir / "val_dpo_v2.jsonl",
        artifacts_dir / audit_report_name,
        artifacts_dir / "dataset_manifest.json",
    ]
    optional_files: List[Path] = []
    dpo_prompts_p = artifacts_dir / "dpo_prompts_v22.jsonl"
    if dpo_prompts_p.exists():
        optional_files.append(dpo_prompts_p)
    if extra_files:
        optional_files.extend(extra_files)

    for fp in (*required_files, *optional_files, *training_scripts):
        if not fp.exists():
            raise FileNotFoundError(f"Cannot package missing file: {fp}")

    output_zip_path.parent.mkdir(parents=True, exist_ok=True)
    seen_arcnames: Set[str] = set()
    with zipfile.ZipFile(output_zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for fp in (*required_files, *optional_files, *training_scripts):
            arc = "audit_report.json" if fp.name == audit_report_name else fp.name
            if arc in seen_arcnames:
                continue
            seen_arcnames.add(arc)
            zf.write(fp, arcname=arc)

    zip_sha = compute_file_sha256(output_zip_path)
    sha_path = output_zip_path.with_suffix(output_zip_path.suffix + ".sha256")
    sha_path.write_text(f"{zip_sha}  {output_zip_path.name}\n", encoding="utf-8", newline="\n")
    return {
        "zip_path": str(output_zip_path),
        "sha256_path": str(sha_path),
        "sha256": zip_sha,
        "size_mb": round(output_zip_path.stat().st_size / (1024 * 1024), 3),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Audit Cloud V2 Phase 4 datasets and package Kaggle bundle.")
    parser.add_argument("--artifacts-dir", type=Path, default=None)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--holdout", type=Path, default=DEFAULT_HOLDOUT_PATH)
    parser.add_argument("--sha-file", type=Path, default=DEFAULT_SHA_PATH)
    parser.add_argument("--profile", choices=["v2.2", "v2.1", "v2.0"], default="v2.2")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if any audit gate fails")
    parser.add_argument("--package-zip", action="store_true", help="Build Kaggle dataset .zip + .sha256 if audit passes")
    args = parser.parse_args(argv)

    default_art = (
        DEFAULT_ARTIFACTS_V22_DIR
        if args.profile == "v2.2"
        else (DEFAULT_ARTIFACTS_V21_DIR if args.profile == "v2.1" else DEFAULT_ARTIFACTS_DIR)
    )
    art = args.artifacts_dir if args.artifacts_dir is not None else default_art
    enforce_v22 = args.profile == "v2.2"
    enforce_v21 = args.profile in ("v2.1", "v2.2")
    report = audit_datasets(
        sft_train_path=art / "train_sft_v2.jsonl",
        sft_val_path=art / "val_sft_v2.jsonl",
        dpo_train_path=art / "train_dpo_v2.jsonl",
        dpo_val_path=art / "val_dpo_v2.jsonl",
        db_path=args.db,
        holdout_path=args.holdout,
        sha_path=args.sha_file,
        enforce_v21_anti_memorization=enforce_v21,
        enforce_v22_post_training=enforce_v22,
    )

    report_path = art / "audit_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    if args.package_zip:
        if not report["passed"]:
            print("[FAIL] Audit failed; refusing to package Kaggle .zip.", file=sys.stderr)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 1
        scripts = [
            p
            for p in (
                _TRAINING_DIR / "train_raft_sft_v2.py",
                _TRAINING_DIR / "harvest_on_policy_c3b.py",
                _TRAINING_DIR / "train_dpo_v2.py",
                _TRAINING_DIR / "export_gguf_awq_v2.py",
            )
            if p.exists()
        ]
        zip_name = (
            DEFAULT_KAGGLE_V22_ZIP_NAME
            if enforce_v22
            else (DEFAULT_KAGGLE_V21_ZIP_NAME if enforce_v21 else DEFAULT_KAGGLE_ZIP_NAME)
        )
        pkg_info = package_kaggle_dataset(
            artifacts_dir=art,
            output_zip_path=art / zip_name,
            training_scripts=scripts,
        )
        report["kaggle_package"] = pkg_info
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.strict and not report["passed"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
