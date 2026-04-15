"""
VietLawAssist Unified — Independent Quality & Barem Auditor for 15K Golden Dataset
==================================================================================
Performs zero-trust independent verification on:
- academic_governance/dataset_gold/sft_vietlaw_gold_15k_train.json
- academic_governance/dataset_gold/sft_vietlaw_gold_15k_val.json
- academic_governance/dataset_gold/sft_vietlaw_gold_15k_master.json

Audits:
1. JSON syntax validity, exact sample counts, and disk sizes (MB).
2. Schema completeness, ChatML character/token length distributions (2.8 chars/tok), CoT <think>, zero CJK.
3. DUT 10/10 Barem & Semantic Legal Congruence compliance:
   - 100% SITUATION_VPPL: 3 parts, 4 elements, 'Về lý trí:' & 'Về ý chí:', 4 fault forms, zero absurd statute pairings.
   - 100% INHERIT_MATH: 5 Barem steps, clean deceased names (zero 'đều đã' corruption), AST Sandbox PAL Estate Conservation.
   - 100% CRIMINAL_AGE: Art. 9 & Art. 12 BLHS + 3 Barem steps + definitive conclusion.
   - 100% TRUE_FALSE: Line-1 DUNG./SAI. conclusion + Basis + Explanation + Counter-example, zero mid-phrase truncation/colon-only quotes.
   - 100% THEORY_CONCEPT: Structured QPPL / QHPL / General Theory Roman-numeral barem.
4. 3-Layer Anti-Leakage verification against SHA-256 locked test_holdout.json + 0% Train/Val MD5 & unsalted-claim overlap.
5. 100% Citation precision & 205/205 statutory article coverage against law_corpus.db.
"""

import argparse
import hashlib
import json
import math
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from academic_governance.scripts.autonomous_loop.data_enrichment import AntiLeakageIndex
from academic_governance.scripts.autonomous_loop.holdout_manager import (
    HOLDOUT_PATH,
    HOLDOUT_SHA256_PATH,
    verify_holdout_integrity,
)
from academic_governance.scripts.curate_dataset_gold import normalize_query_for_hash
from academic_governance.scripts.generate_large_golden_dataset import (
    DANGLING_FUNCTION_WORDS,
    FastCitationChecker,
    load_corpus_knowledge,
)
from engine.app.core.database import get_database_path
from engine.app.services.ast_sandbox import execute_pal_block

GOLD_DIR = PROJECT_ROOT / "academic_governance" / "dataset_gold"
TRAIN_15K_PATH = GOLD_DIR / "sft_vietlaw_gold_15k_train.json"
VAL_15K_PATH = GOLD_DIR / "sft_vietlaw_gold_15k_val.json"
MASTER_15K_PATH = GOLD_DIR / "sft_vietlaw_gold_15k_master.json"
AUDIT_REPORT_PATH = GOLD_DIR / "audit_15k_report.json"

REQUIRED_FIELDS = ("sample_id", "archetype", "intent_code", "instruction", "input", "output", "metadata")
PAL_BLOCK_RX = re.compile(r"```python\s*\n(.*?)```", re.DOTALL)
CJK_RX = re.compile(r"[\u4e00-\u9fff]")
VPPL_BROKEN_SYNTAX_RX = re.compile(
    r"\bđã\s+(?:khi|do|dù|mặc\s+dù|trong\s+lúc|trong\s+quá\s+trình|vì|nhận\s+thấy|biết\s+rõ|"
    r"với\s+vai\s+trò|với\s+tư\s+cách|với\s+trách\s+nhiệm|đã)\b"
    r"|\bđã\s+là\s+[^.;\n]{3,90}?\s+đã\b"
    r"|\bvào\s+ngày\s+\d{1,2}/\d{1,2}/\d{4}\s+(?:là|với)\b",
    re.IGNORECASE,
)
DOUBLE_PUNCTUATION_RX = re.compile(r"(?:\.\.|:;|;;|,\.|;\.|\.\"\.)")
CHATML_OVERHEAD_CHARS = 245

# State-apparatus / voting / inheritance-escheat / promulgation articles that must NEVER be cited as primary VPPL torts on unrelated conduct
NON_TORT_STATE_ARTICLES = {
    ("HP2013", 1), ("HP2013", 2), ("HP2013", 3), ("HP2013", 4), ("HP2013", 6), ("HP2013", 8), ("HP2013", 12),
    ("HP2013", 25), ("HP2013", 27), ("HP2013", 69), ("HP2013", 73), ("HP2013", 74), ("HP2013", 86), ("HP2013", 88),
    ("HP2013", 94), ("HP2013", 102), ("HP2013", 107),
    ("BLDS2015", 622), ("BLDS2015", 658), ("BLLD2019", 169), ("BLLD2019", 198),
    ("VBQPPL2015", 4), ("VBQPPL2015", 151), ("VBQPPL2015", 154),
}


def _strip_artificial_salt(q: str) -> str:
    s = re.sub(r"Đề luyện tập số\s*\d+\s*-\s*Khoa CNTT", "", q or "")
    s = re.sub(r"\(xét trong bối cảnh đối chiếu[^)]*\)", "", s)
    m_quote = re.search(r'"([^"]+)"', s)
    core = m_quote.group(1) if m_quote else s
    return normalize_query_for_hash(core)


def audit_15k_dataset(
    train_path: Path = TRAIN_15K_PATH,
    val_path: Path = VAL_15K_PATH,
    master_path: Path = MASTER_15K_PATH,
    report_path: Path = AUDIT_REPORT_PATH,
    expected_master_min: int = 10000,
    expected_master_max: int = 20000,
) -> dict:
    errors: list[str] = []

    # 1. File existence, JSON parsing & MB sizes
    file_sizes_mb: dict[str, float] = {}
    loaded_sets: dict[str, list[dict]] = {}
    for key, p in (("train", train_path), ("val", val_path), ("master", master_path)):
        if not p.exists():
            errors.append(f"Missing dataset file: {p}")
            continue
        file_sizes_mb[key] = round(p.stat().st_size / (1024 * 1024), 3)
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                errors.append(f"{p.name} root JSON must be a list.")
                data = []
            loaded_sets[key] = data
        except Exception as exc:
            errors.append(f"JSON syntax error in {p.name}: {exc}")

    if errors:
        return {"passed": False, "errors": errors}

    train_data = loaded_sets["train"]
    val_data = loaded_sets["val"]
    master_data = loaded_sets["master"]

    if len(train_data) + len(val_data) != len(master_data):
        errors.append(
            f"Split sum mismatch: train({len(train_data)}) + val({len(val_data)}) != master({len(master_data)})"
        )
    if not (expected_master_min <= len(master_data) <= expected_master_max):
        errors.append(
            f"Master sample count {len(master_data)} outside required [{expected_master_min}, {expected_master_max}]"
        )
    if not (expected_master_min <= len(train_data) <= expected_master_max):
        errors.append(
            f"Train sample count {len(train_data)} outside required [{expected_master_min}, {expected_master_max}]"
        )

    # 2. Load law_corpus.db & SHA-256 locked holdout
    db_path = get_database_path()
    articles, _, _, _ = load_corpus_knowledge(db_path)
    cite_checker = FastCitationChecker(articles, db_path=db_path)

    holdout_items = verify_holdout_integrity(holdout_path=HOLDOUT_PATH, sha_path=HOLDOUT_SHA256_PATH)
    holdout_texts = [str(it.get("query") or it.get("input") or "") for it in holdout_items]
    holdout_leak_idx = AntiLeakageIndex(holdout_texts, jaccard_threshold=0.50, cosine_threshold=0.80)

    # 3. Leakage checks (Train vs Val ID, MD5, Unsalted Core Claim & Master vs Holdout)
    train_ids = {s.get("sample_id") for s in train_data}
    val_ids = {s.get("sample_id") for s in val_data}
    id_overlap = len(train_ids & val_ids)
    if id_overlap > 0:
        errors.append(f"Train/Val sample_id overlap detected: {id_overlap}")

    train_md5 = {hashlib.md5(normalize_query_for_hash(s.get("input", "")).encode("utf-8")).hexdigest() for s in train_data}
    val_md5 = {hashlib.md5(normalize_query_for_hash(s.get("input", "")).encode("utf-8")).hexdigest() for s in val_data}
    md5_overlap = len(train_md5 & val_md5)
    if md5_overlap > 0:
        errors.append(f"Train/Val normalized MD5 overlap detected: {md5_overlap}")
    if len(train_md5) != len(train_data):
        errors.append(f"Intra-train duplicate normalized MD5 inputs: {len(train_data) - len(train_md5)}")
    if len(val_md5) != len(val_data):
        errors.append(f"Intra-val duplicate normalized MD5 inputs: {len(val_data) - len(val_md5)}")

    # Unsalted core-claim cross-split check (catches fake numbering / salt wrappers in TRUE_FALSE)
    train_tf_unsalted = {_strip_artificial_salt(s.get("input", "")) for s in train_data if s.get("archetype") == "TRUE_FALSE"}
    val_tf_unsalted = {_strip_artificial_salt(s.get("input", "")) for s in val_data if s.get("archetype") == "TRUE_FALSE"}
    unsalted_tf_overlap = len(train_tf_unsalted & val_tf_unsalted)
    if unsalted_tf_overlap > 0:
        errors.append(f"Train/Val unsalted TRUE_FALSE core-claim leakage detected: {unsalted_tf_overlap}")

    def _extract_answer_body(sample: dict) -> str:
        raw_out = str(sample.get("output", ""))
        return raw_out.split("</think>", 1)[1].strip() if "</think>" in raw_out else raw_out.strip()

    unique_outputs = {str(s.get("output", "")).strip() for s in master_data}
    duplicate_output_failures = len(master_data) - len(unique_outputs)

    unique_bodies = {_extract_answer_body(s) for s in master_data}
    duplicate_answer_body_failures = len(master_data) - len(unique_bodies)

    train_bodies = {_extract_answer_body(s) for s in train_data}
    val_bodies = {_extract_answer_body(s) for s in val_data}
    answer_body_overlap = len(train_bodies & val_bodies)
    if answer_body_overlap > 0:
        errors.append(f"Train/Val exact answer-body leakage detected: {answer_body_overlap}")

    holdout_leak_reasons: Counter = Counter()
    for s in master_data:
        leaked, reason = holdout_leak_idx.check_leakage(s.get("input", ""))
        if leaked:
            holdout_leak_reasons[reason.split(":")[0]] += 1
    if sum(holdout_leak_reasons.values()) > 0:
        errors.append(f"Holdout leakage detected: {dict(holdout_leak_reasons)}")

    # 4. Per-sample Schema, Length, CoT, Citation, Semantic Congruence & DUT Barem Audit
    in_lens: list[int] = []
    out_lens: list[int] = []
    est_tokens: list[int] = []
    arch_counts = Counter()
    fault_counts = Counter()
    tf_polarity_counts = Counter()
    intent_counts = Counter()
    covered_article_ids: set[str] = set()

    cot_failures = 0
    cjk_failures = 0
    length_failures = 0
    citation_failures = 0
    vppl_broken_syntax_failures = 0
    double_punctuation_failures = 0
    vppl_barem_failures = 0
    vppl_semantic_mismatch_failures = 0
    vppl_modality_contradiction_failures = 0
    inherit_barem_failures = 0
    inherit_pal_math_failures = 0
    inherit_name_corruption_failures = 0
    inherit_intestate_644_citation_failures = 0
    crim_age_barem_failures = 0
    tf_barem_failures = 0
    tf_truncation_or_colon_failures = 0
    theory_barem_failures = 0
    qppl_norm_contradiction_failures = 0
    qhpl_missing_actor_failures = 0
    direct_intent_article_ids: set[str] = set()
    direct_intent_omission_count = 0

    omission_pred_starts = (
        "không ", "chưa ", "trốn ", "chậm ", "quên ", "để quên", "từ chối ",
        "bỏ sót", "tự ý bỏ việc", "tự ý bỏ vị trí", "làm ngơ", "thiếu trách nhiệm",
        "thiếu kiểm tra", "sơ suất không", "bất cẩn không", "cố tình không",
    )
    active_pred_starts = (
        "đặt ", "dùng ", "đánh ", "đập ", "cưa ", "ném ", "xả ", "đốt ", "hàn ",
        "cẩu thả đẩy ", "giăng ", "giữ ", "áp đặt ", "vận hành ", "thả rông ", "tiếp tục ",
    )

    for idx, s in enumerate(master_data):
        sid = s.get("sample_id", f"idx_{idx}")
        for rf in REQUIRED_FIELDS:
            if rf not in s or (rf != "metadata" and not str(s[rf]).strip()):
                errors.append(f"Sample {sid} missing required field '{rf}'")
                break

        arch = s.get("archetype", "")
        intent = s.get("intent_code", "")
        inp = str(s.get("input", ""))
        out = str(s.get("output", ""))
        meta = s.get("metadata") if isinstance(s.get("metadata"), dict) else {}

        arch_counts[arch] += 1
        intent_counts[intent] += 1
        in_lens.append(len(inp))
        out_lens.append(len(out))
        total_chatml_chars = CHATML_OVERHEAD_CHARS + len(str(s.get("instruction", ""))) + len(inp) + len(out)
        est_tokens.append(math.ceil(total_chatml_chars / 2.8))

        if meta.get("article_id"):
            covered_article_ids.add(str(meta["article_id"]))

        if len(inp) < 30 or len(out) < 250:
            length_failures += 1
        if not (out.startswith("<think>") and "</think>" in out):
            cot_failures += 1
        if CJK_RX.search(out) or CJK_RX.search(inp):
            cjk_failures += 1
        if VPPL_BROKEN_SYNTAX_RX.search(inp) or VPPL_BROKEN_SYNTAX_RX.search(out):
            vppl_broken_syntax_failures += 1
        if DOUBLE_PUNCTUATION_RX.search(inp) or DOUBLE_PUNCTUATION_RX.search(out):
            double_punctuation_failures += 1
        if not cite_checker.is_clean(out):
            citation_failures += 1

        body = out.split("</think>", 1)[1].strip() if "</think>" in out else out.strip()

        if arch == "SITUATION_VPPL":
            req_markers = (
                "1/ Xác định vi phạm pháp luật:",
                "2/ Phân tích cấu thành vi phạm pháp luật:",
                "3/ Xác định loại vi phạm pháp luật:",
                "* Mặt khách quan:",
                "* Mặt chủ quan:",
                "* Chủ thể vi phạm:",
                "* Mặt khách thể:",
                "Về lý trí:",
                "Về ý chí:",
            )
            if not all(m in body for m in req_markers):
                vppl_barem_failures += 1
            lc = str(meta.get("law_code", ""))
            an = int(meta.get("article_number", 0) or 0)
            if (lc, an) in NON_TORT_STATE_ARTICLES:
                vppl_semantic_mismatch_failures += 1
            if meta.get("fault_type"):
                fault_counts[str(meta["fault_type"])] += 1
                if str(meta["fault_type"]) == "Cố ý trực tiếp":
                    if meta.get("article_id"):
                        direct_intent_article_ids.add(str(meta["article_id"]))
                    if str(meta.get("modality", "")) == "không hành động":
                        direct_intent_omission_count += 1

            m_mod = re.search(
                r"- Hành vi cụ thể:\s*(.+?)\.\s*Hành vi này được thể hiện dưới dạng thức:\s*(không hành động|hành động)",
                body,
            )
            if not m_mod:
                vppl_modality_contradiction_failures += 1
            else:
                act_raw, mod_raw = m_mod.group(1).strip().lower(), m_mod.group(2).strip().lower()
                pred_core = re.sub(r"^(?:anh|chị|ông|bà)\s+\S+\s+\S+\s+(?:đã\s+)?", "", act_raw)
                if mod_raw == "hành động" and pred_core.startswith(omission_pred_starts):
                    vppl_modality_contradiction_failures += 1
                elif mod_raw == "không hành động" and (
                    pred_core.startswith(active_pred_starts) or not pred_core.startswith(omission_pred_starts)
                ):
                    vppl_modality_contradiction_failures += 1

        elif arch == "INHERIT_MATH":
            steps_ok = all(f"Bước {k}:" in body for k in range(1, 6))
            pal_m = PAL_BLOCK_RX.search(body)
            is_intestate = (
                (meta.get("co_di_chuc") is False)
                or ("không để lại di chúc" in inp.lower())
                or ("không có di chúc" in inp.lower())
            )
            if is_intestate:
                sec1_m = re.search(r"I\.\s*CĂN CỨ PHÁP LÝ:(.*?)II\.", body, re.DOTALL)
                if not sec1_m or "điều 644" in sec1_m.group(1).lower():
                    inherit_intestate_644_citation_failures += 1

            if not (steps_ok and pal_m):
                inherit_barem_failures += 1
            else:
                step1_line = next((ln for ln in body.splitlines() if "Bước 1:" in ln), "")
                if any(bad_tok in step1_line.lower() for bad_tok in ("đều đã", "qua đời", "đột ngột", "không may")):
                    inherit_name_corruption_failures += 1
                try:
                    p_vars = execute_pal_block(pal_m.group(1))
                    di_san = float(p_vars.get("di_san", 0.0))
                    t644 = float(p_vars.get("tong_trich_644", 0.0))
                    dc = float(p_vars.get("di_chuc_thuc_nhan", 0.0))
                    cpl = float(p_vars.get("chia_theo_phap_luat", 0.0))
                    if di_san <= 0 or round(t644 + dc + cpl, 2) != round(di_san, 2):
                        inherit_pal_math_failures += 1
                except Exception:
                    inherit_pal_math_failures += 1

        elif arch == "CRIMINAL_AGE":
            ca_ok = (
                "Điều 9" in body
                and "Điều 12" in body
                and all(f"Bước {k}:" in body for k in range(1, 4))
                and "III. KẾT LUẬN CUỐI CÙNG:" in body
                and "Chủ thể thực hiện hành vi: Chủ thể" not in body
            )
            if not ca_ok:
                crim_age_barem_failures += 1

        elif arch == "TRUE_FALSE":
            first_line = body.splitlines()[0].strip() if body else ""
            tf_ok = (
                first_line in ("ĐÚNG.", "SAI.")
                and "I. CĂN CỨ LÝ LUẬN & PHÁP LÝ:" in body
                and "II. GIẢI THÍCH BẢN CHẤT PHÁP LÝ:" in body
                and "III. PHẢN VÍ DỤ / NGOẠI LỆ MINH CHỨNG:" in body
            )
            if not tf_ok:
                tf_barem_failures += 1
            else:
                tf_polarity_counts[first_line] += 1

            m_q = re.search(r'"([^"]+)"', inp)
            if "xét trong bối cảnh đối chiếu" in inp or ":.\"" in out or "sau đây:\"" in inp:
                tf_truncation_or_colon_failures += 1
            elif m_q:
                cl_str = m_q.group(1).rstrip(".").strip()
                last_w = cl_str.split()[-1].lower().strip(",;:") if cl_str.split() else ""
                is_resultative_duoc = last_w == "được" and cl_str.lower().endswith(
                    ("đạt được", "nhận được", "thu được", "có được", "giành được")
                )
                if re.fullmatch(r"[bcdfghjklmnpqrstvwxzđ]", last_w) or (
                    last_w in DANGLING_FUNCTION_WORDS and not is_resultative_duoc
                ):
                    tf_truncation_or_colon_failures += 1

        elif arch == "THEORY_CONCEPT":
            th_ok = "I." in body and "II." in body and "III." in body
            if intent == "QPPL_STRUCTURE":
                th_ok = th_ok and all(k in body for k in ("Bộ phận Giả định", "Bộ phận Quy định", "Bộ phận Chế tài"))
                clause_m = re.search(r'Nội dung phân tích:\s*"([^"]+)"', body)
                sec1_m = re.search(r"1\.\s*Bộ phận Giả định:(.*?)2\.\s*Bộ phận Quy định:", body, re.DOTALL)
                sec2_m = re.search(r"2\.\s*Bộ phận Quy định:(.*?)3\.\s*Bộ phận Chế tài:", body, re.DOTALL)
                sec3_m = re.search(r"III\.\s*NHẬN XÉT.*?:(.*)$", body, re.DOTALL)
                clause_low = clause_m.group(1).lower() if clause_m else ""
                sec1_quote_m = re.search(r'"([^"]+)"', sec1_m.group(1)) if sec1_m else None
                sec1_quote = sec1_quote_m.group(1).strip().rstrip(".,;:").lower() if sec1_quote_m else ""
                sec2_low = sec2_m.group(1).lower() if sec2_m else ""
                sec3_low = sec3_m.group(1).lower() if sec3_m else ""
                norm_kind_meta = str(meta.get("norm_kind", ""))

                qppl_contradiction = False
                if sec1_quote.endswith((" không", " chưa", " chẳng", " điều", "vi phạm điều", " phải", " là", " và")) or sec1_quote in ("điều", "không"):
                    qppl_contradiction = True
                if ("không có quyền" in clause_low or "không được quyền" in clause_low) and (
                    norm_kind_meta == "EMPOWERING"
                    or "quy phạm trao quyền" in sec2_low
                    or "sử dụng pháp luật" in sec3_low
                ):
                    qppl_contradiction = True
                if any(tok in clause_low for tok in ("không phải là tội phạm", "không phải chịu trách nhiệm", "không bị xử phạt")) and (
                    norm_kind_meta in ("MANDATORY", "PROHIBITORY_PUNITIVE")
                    or "quy phạm bắt buộc" in sec2_low
                ):
                    qppl_contradiction = True
                if "có quyền yêu cầu" in clause_low and "không có quyền" not in clause_low and norm_kind_meta == "CIVIL_SANCTION":
                    qppl_contradiction = True

                is_empowering = (
                    norm_kind_meta == "EMPOWERING"
                    or "quy phạm trao quyền" in sec2_low
                    or any(tok in sec2_low for tok in ('"có quyền ', '"được phép ', '"được hưởng ', '"tự do '))
                )
                if is_empowering:
                    if "phải tuân thủ đúng mệnh lệnh" in sec3_low or "sử dụng pháp luật" not in sec3_low:
                        qppl_contradiction = True

                if qppl_contradiction:
                    qppl_norm_contradiction_failures += 1
            elif intent == "QHPL_STRUCTURE":
                th_ok = th_ok and all(k in body for k in ("Chủ thể quan hệ pháp luật", "Khách thể quan hệ pháp luật", "Nội dung quan hệ pháp luật"))
                qhpl_actors = re.findall(r"\b(?:anh|chị)\s+[^\s.,;()]+\s+[^\s.,;()]+\s+[^\s.,;()]+", inp)
                if any(act not in body for act in qhpl_actors if not act.lower().startswith(("anh/chị", "chị hãy"))):
                    qhpl_missing_actor_failures += 1
            if not th_ok:
                theory_barem_failures += 1
        else:
            errors.append(f"Unknown archetype '{arch}' at {sid}")

    vppl_direct_intent_coverage_failures = 0
    if expected_master_min >= 10000:
        if len(direct_intent_article_ids) < 25 or direct_intent_omission_count < 100:
            vppl_direct_intent_coverage_failures = 1

    failure_counters = {
        "cot_failures": cot_failures,
        "cjk_failures": cjk_failures,
        "length_failures": length_failures,
        "citation_failures": citation_failures,
        "vppl_broken_syntax_failures": vppl_broken_syntax_failures,
        "double_punctuation_failures": double_punctuation_failures,
        "duplicate_output_failures": duplicate_output_failures,
        "duplicate_answer_body_failures": duplicate_answer_body_failures,
        "vppl_barem_failures": vppl_barem_failures,
        "vppl_semantic_mismatch_failures": vppl_semantic_mismatch_failures,
        "vppl_modality_contradiction_failures": vppl_modality_contradiction_failures,
        "vppl_direct_intent_coverage_failures": vppl_direct_intent_coverage_failures,
        "inherit_barem_failures": inherit_barem_failures,
        "inherit_pal_math_failures": inherit_pal_math_failures,
        "inherit_name_corruption_failures": inherit_name_corruption_failures,
        "inherit_intestate_644_citation_failures": inherit_intestate_644_citation_failures,
        "crim_age_barem_failures": crim_age_barem_failures,
        "tf_barem_failures": tf_barem_failures,
        "tf_truncation_or_colon_failures": tf_truncation_or_colon_failures,
        "theory_barem_failures": theory_barem_failures,
        "qppl_norm_contradiction_failures": qppl_norm_contradiction_failures,
        "qhpl_missing_actor_failures": qhpl_missing_actor_failures,
    }
    for k, v in failure_counters.items():
        if v > 0:
            errors.append(f"{k}={v}")

    if expected_master_min >= 10000 and len(covered_article_ids) < len(articles):
        errors.append(
            f"Incomplete statutory corpus coverage: {len(covered_article_ids)}/{len(articles)}"
        )

    sorted_toks = sorted(est_tokens)
    p95_tok = sorted_toks[int(0.95 * (len(sorted_toks) - 1))] if sorted_toks else 0

    report = {
        "passed": len(errors) == 0,
        "counts": {
            "master": len(master_data),
            "train": len(train_data),
            "val": len(val_data),
        },
        "file_sizes_mb": file_sizes_mb,
        "archetype_distribution": dict(arch_counts),
        "train_archetype_distribution": dict(Counter(s["archetype"] for s in train_data)),
        "val_archetype_distribution": dict(Counter(s["archetype"] for s in val_data)),
        "vppl_fault_distribution": dict(fault_counts),
        "true_false_polarity_distribution": dict(tf_polarity_counts),
        "theory_intent_distribution": {k: v for k, v in intent_counts.items() if k in ("QPPL_STRUCTURE", "QHPL_STRUCTURE", "GENERAL_THEORY")},
        "corpus_coverage": {
            "distinct_law_articles_referenced_in_metadata": len(covered_article_ids),
            "total_law_articles_in_db": len(articles),
            "coverage_ratio": round(len(covered_article_ids) / max(1, len(articles)), 4),
        },
        "length_and_token_stats": {
            "input_chars_min": min(in_lens) if in_lens else 0,
            "input_chars_mean": round(statistics.mean(in_lens), 1) if in_lens else 0.0,
            "input_chars_max": max(in_lens) if in_lens else 0,
            "output_chars_min": min(out_lens) if out_lens else 0,
            "output_chars_mean": round(statistics.mean(out_lens), 1) if out_lens else 0.0,
            "output_chars_max": max(out_lens) if out_lens else 0,
            "est_chatml_tokens_mean": round(statistics.mean(est_tokens), 1) if est_tokens else 0.0,
            "est_chatml_tokens_p95": p95_tok,
            "est_chatml_tokens_max": max(est_tokens) if est_tokens else 0,
        },
        "leakage_audit": {
            "train_val_id_overlap": id_overlap,
            "train_val_md5_overlap": md5_overlap,
            "train_val_unsalted_tf_overlap": unsalted_tf_overlap,
            "train_val_answer_body_overlap": answer_body_overlap,
            "holdout_questions_locked": len(holdout_items),
            "holdout_3layer_leaks": sum(holdout_leak_reasons.values()),
        },
        "barem_and_guardrail_failures": failure_counters,
        "errors": errors,
    }

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit 15K VietLawAssist Golden Dataset")
    parser.add_argument("--train", type=str, default=str(TRAIN_15K_PATH))
    parser.add_argument("--val", type=str, default=str(VAL_15K_PATH))
    parser.add_argument("--master", type=str, default=str(MASTER_15K_PATH))
    parser.add_argument("--report", type=str, default=str(AUDIT_REPORT_PATH))
    args = parser.parse_args()

    rep = audit_15k_dataset(
        train_path=Path(args.train),
        val_path=Path(args.val),
        master_path=Path(args.master),
        report_path=Path(args.report),
    )
    status_tag = "[OK]" if rep.get("passed") else "[FAIL]"
    print(f"{status_tag} 15K Dataset Audit Summary:")
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep.get("passed") else 1


if __name__ == "__main__":
    sys.exit(main())
