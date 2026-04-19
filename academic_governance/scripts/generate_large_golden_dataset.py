"""
VietLawAssist Unified — Combinatorial & Corpus-Grounded 15K Golden SFT Generator
================================================================================
Generates 15,000 high-precision SFT samples strictly compliant with DUT 10/10 Barem:
- INHERIT_MATH   : 3,500 samples (Testamentary Art. 644, Intestate Art. 650/651,
                   Disclaimer Art. 620, Representation Art. 652 — AST PAL dual-verified)
- SITUATION_VPPL : 4,000 samples (100% semantically congruent substantive statutory
                   scenarios x 4 fault forms [1,000 each] x action/omission)
- CRIMINAL_AGE   : 2,500 samples (Art. 9 & Art. 12 BLHS 2015, exact birthday &
                   out-of-catalog Clause 2 Art. 12 traps — CriminalAgeSolver verified)
- TRUE_FALSE     : 3,000 samples (1,500 DUNG. / 1,500 SAI. across all 205 statutes,
                   9-chapter textbook, and applied micro-cases — zero truncation, zero salt)
- THEORY_CONCEPT : 2,000 samples (750 genuine 3-part QPPL dissections, 650 QHPL
                   dissections, 600 comparative & general theory analyses)

Enforces:
1. 3-Layer Anti-Leakage Gate (Normalized MD5 + 5-gram Jaccard < 0.50 + Word-TF Cosine < 0.80)
   against SHA-256 locked test_holdout.json.
2. Zero intra-dataset normalized MD5 or unsalted-claim collisions (0% Train/Val leakage).
3. 100% CitationGuardrail verification & 205/205 statutory article coverage across law_corpus.db.
4. Stratified 80/20 Train/Val split:
   - academic_governance/dataset_gold/sft_vietlaw_gold_15k_train.json  (12,000 samples)
   - academic_governance/dataset_gold/sft_vietlaw_gold_15k_val.json    ( 3,000 samples)
   - academic_governance/dataset_gold/sft_vietlaw_gold_15k_master.json (15,000 samples)
"""

import argparse
import hashlib
import json
import random
import re
import sqlite3
import sys
import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from academic_governance.scripts.autonomous_loop.data_enrichment import (
    AntiLeakageIndex,
)
from academic_governance.scripts.autonomous_loop.holdout_manager import (
    HOLDOUT_PATH,
    HOLDOUT_SHA256_PATH,
    verify_holdout_integrity,
)
from academic_governance.scripts.curate_dataset_gold import normalize_query_for_hash
from engine.app.core.database import get_database_path
from engine.app.core.guardrail import LAW_CODE_VARIANTS, CitationGuardrail
from engine.app.services.ast_sandbox import execute_pal_block
from engine.app.services.solvers.criminal_age_solver import criminal_age_solver
from engine.app.services.solvers.statutory_solver import StatutorySolver
from engine.app.services.two_pass_engine import two_pass_engine

GOLD_DIR = PROJECT_ROOT / "academic_governance" / "dataset_gold"
OUT_TRAIN_15K = GOLD_DIR / "sft_vietlaw_gold_15k_train.json"
OUT_VAL_15K = GOLD_DIR / "sft_vietlaw_gold_15k_val.json"
OUT_MASTER_15K = GOLD_DIR / "sft_vietlaw_gold_15k_master.json"
HOLDOUT_DROPBOX_DIR = PROJECT_ROOT / "data" / "exam_dropbox" / "holdout_exams"

DEFAULT_ARCHETYPE_TARGETS = {
    "INHERIT_MATH": 3500,
    "SITUATION_VPPL": 4000,
    "CRIMINAL_AGE": 2500,
    "TRUE_FALSE": 3000,
    "THEORY_CONCEPT": 2000,
}

LAW_DISPLAY_NAMES = {
    "BLDS2015": "Bộ luật Dân sự 2015",
    "BLHS2015": "Bộ luật Hình sự 2015",
    "BLLD2019": "Bộ luật Lao động 2019",
    "HNGD2014": "Luật Hôn nhân và Gia đình 2014",
    "HP2013": "Hiến pháp 2013",
    "LDD2013": "Luật Đất đai 2013",
    "ND1442021": "Nghị định 144/2021/NĐ-CP",
    "PCTN2018": "Luật Phòng, chống tham nhũng 2018",
    "VBQPPL2015": "Luật Ban hành văn bản quy phạm pháp luật 2015",
    "XLVPHC2012": "Luật Xử lý vi phạm hành chính 2012",
}

SURNAMES = [
    "Nguyễn", "Trần", "Lê", "Phạm", "Hoàng", "Phan", "Vũ", "Đặng",
    "Bùi", "Đỗ", "Hồ", "Ngô", "Dương", "Lý", "Đinh", "Trịnh", "Đoàn", "Mai",
]

MALE_GIVEN = [
    "An", "Bách", "Cường", "Danh", "Đức", "Hải", "Hiếu", "Hoàng", "Hùng", "Huy",
    "Khang", "Khánh", "Khôi", "Lâm", "Lộc", "Long", "Mạnh", "Minh", "Nam", "Nghĩa",
    "Nhân", "Phong", "Phúc", "Quân", "Quang", "Quốc", "Sơn", "Tài", "Thắng", "Thành",
    "Thịnh", "Toàn", "Triết", "Trọng", "Trung", "Tuấn", "Tùng", "Việt", "Vinh", "Vũ",
]

FEMALE_GIVEN = [
    "Ánh", "Bích", "Châu", "Chi", "Diệp", "Dung", "Duyên", "Giang", "Hà", "Hạnh",
    "Hiền", "Hoa", "Hồng", "Hương", "Lan", "Linh", "Loan", "Mai", "My", "Nga",
    "Ngân", "Ngọc", "Nhung", "Oanh", "Phương", "Quỳnh", "Tâm", "Thảo", "Thu", "Thủy",
    "Trang", "Trinh", "Trúc", "Tuyết", "Uyên", "Vân", "Vy", "Xuân", "Yến", "Nhi",
]

LOCATIONS = [
    "quận Hải Châu, thành phố Đà Nẵng",
    "quận Thanh Khê, thành phố Đà Nẵng",
    "quận Liên Chiểu, thành phố Đà Nẵng",
    "quận Sơn Trà, thành phố Đà Nẵng",
    "quận Ngũ Hành Sơn, thành phố Đà Nẵng",
    "quận Cẩm Lệ, thành phố Đà Nẵng",
    "thành phố Hội An, tỉnh Quảng Nam",
    "thành phố Tam Kỳ, tỉnh Quảng Nam",
    "thành phố Huế, tỉnh Thừa Thiên Huế",
    "thành phố Quy Nhơn, tỉnh Bình Định",
    "thành phố Nha Trang, tỉnh Khánh Hòa",
    "thành phố Tuy Hòa, tỉnh Phú Yên",
    "thành phố Đồng Hới, tỉnh Quảng Bình",
    "thành phố Vinh, tỉnh Nghệ An",
    "thành phố Thanh Hóa, tỉnh Thanh Hóa",
    "quận Cầu Giấy, thành phố Hà Nội",
    "quận Đống Đa, thành phố Hà Nội",
    "quận Hai Bà Trưng, thành phố Hà Nội",
    "quận Ba Đình, thành phố Hà Nội",
    "quận Hoàng Mai, thành phố Hà Nội",
    "thành phố Hải Phòng",
    "thành phố Hạ Long, tỉnh Quảng Ninh",
    "thành phố Thái Nguyên",
    "thành phố Việt Trì, tỉnh Phú Thọ",
    "quận Bình Thạnh, Thành phố Hồ Chí Minh",
    "quận Tân Bình, Thành phố Hồ Chí Minh",
    "quận Phú Nhuận, Thành phố Hồ Chí Minh",
    "thành phố Thủ Đức, Thành phố Hồ Chí Minh",
    "thành phố Biên Hòa, tỉnh Đồng Nai",
    "thành phố Thủ Dầu Một, tỉnh Bình Dương",
    "thành phố Vũng Tàu, tỉnh Bà Rịa - Vũng Tàu",
    "thành phố Đà Lạt, tỉnh Lâm Đồng",
    "thành phố Buôn Ma Thuột, tỉnh Đắk Lắk",
    "thành phố Cần Thơ",
    "thành phố Mỹ Tho, tỉnh Tiền Giang",
    "thành phố Long Xuyên, tỉnh An Giang",
]

DANGLING_FUNCTION_WORDS = {
    "từ", "đến", "hoặc", "và", "của", "cho", "tại", "với", "theo", "trong",
    "là", "có", "bị", "được", "sau", "như", "khi", "nếu", "về", "bằng", "phải", "không", "do", "để",
}


class FastCitationChecker:
    """In-memory exact mirror of CitationGuardrail verification against law_corpus.db."""

    def __init__(self, articles: list[dict], db_path: str):
        self.guardrail = CitationGuardrail(db_path=db_path)
        self.by_code_num: set[tuple[str, int]] = set()
        self.by_num: set[int] = set()
        for a in articles:
            code = str(a["law_code"])
            num = int(a["article_number"])
            self.by_code_num.add((code, num))
            self.by_num.add(num)

    def is_clean(self, text: str) -> bool:
        raw_cites = self.guardrail.extract_citations(text)
        if not raw_cites:
            return True
        ctx_lower = text.lower()
        for raw, art_num, category in raw_cites:
            if not (1 <= art_num <= 2500):
                return False
            verified = False
            if category in LAW_CODE_VARIANTS:
                for v_code in LAW_CODE_VARIANTS[category]:
                    if (v_code, art_num) in self.by_code_num:
                        verified = True
                        break
            else:
                local_ctx = f"{ctx_lower} {raw.lower()}"
                preferred: list[str] = []
                if any(k in local_ctx for k in ["144", "nghị định", "hành chính", "xlvphc", "trật tự công cộng"]):
                    preferred.extend(["ND1442021", "XLVPHC2012"])
                if any(k in local_ctx for k in ["hình sự", "blhs", "tội", "phạt tù", "khởi tố"]):
                    preferred.append("BLHS2015")
                if any(k in local_ctx for k in ["dân sự", "blds", "thừa kế", "di sản", "hợp đồng", "bồi thường"]):
                    preferred.append("BLDS2015")
                if any(k in local_ctx for k in ["lao động", "bllđ", "blld", "tiền lương"]):
                    preferred.append("BLLD2019")
                if any(k in local_ctx for k in ["hôn nhân", "hngđ", "kết hôn", "ly hôn"]):
                    preferred.append("HNGD2014")
                if any(k in local_ctx for k in ["hiến pháp", "hp"]):
                    preferred.append("HP2013")
                for p_code in preferred:
                    if (p_code, art_num) in self.by_code_num:
                        verified = True
                        break
                if not verified and art_num in self.by_num:
                    verified = True
            if not verified:
                return False
        return True


def load_corpus_knowledge(db_path: str) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """Load all 205 law_articles + textbook_theory + textbook_chunks + textbook_principles from SQLite."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        articles = [
            dict(r)
            for r in conn.execute(
                "SELECT id, article_id, law_code, law_name, chapter, section, article_number, title, content "
                "FROM law_articles ORDER BY law_code ASC, article_number ASC"
            ).fetchall()
        ]
        theories = [
            dict(r)
            for r in conn.execute(
                "SELECT id, chapter_id, chapter_title, section_code, section_title, topic_code, "
                "keywords, content, key_takeaways, common_misconceptions FROM textbook_theory ORDER BY id ASC"
            ).fetchall()
        ]
        chunks = [
            dict(r)
            for r in conn.execute(
                "SELECT id, chapter_number, chapter_title, section_code, section_title, page_range, "
                "keywords, summary, barem_content, legal_basis FROM textbook_chunks ORDER BY id ASC"
            ).fetchall()
        ]
        principles = [
            dict(r)
            for r in conn.execute(
                "SELECT id, topic_code, chapter, framework_title, rules_json, theory_content "
                "FROM textbook_principles ORDER BY id ASC"
            ).fetchall()
        ]
    finally:
        conn.close()
    for a in articles:
        a["title"] = _sanitize_corpus_title(a.get("title", ""))
    return articles, theories, chunks, principles


def load_holdout_leakage_index() -> AntiLeakageIndex:
    """Verify SHA-256 lock on test_holdout.json and construct 3-layer AntiLeakageIndex."""
    holdout_items = verify_holdout_integrity(holdout_path=HOLDOUT_PATH, sha_path=HOLDOUT_SHA256_PATH)
    ref_texts = [str(it.get("query") or it.get("input") or "") for it in holdout_items if (it.get("query") or it.get("input"))]

    if HOLDOUT_DROPBOX_DIR.exists():
        for fp in sorted(HOLDOUT_DROPBOX_DIR.rglob("*")):
            if fp.is_file() and fp.suffix.lower() in (".txt", ".md", ".json", ".jsonl"):
                try:
                    raw = fp.read_text(encoding="utf-8")
                    for ln in raw.splitlines():
                        if len(ln.strip()) > 20:
                            ref_texts.append(ln.strip())
                except Exception:
                    continue

    return AntiLeakageIndex(ref_texts, jaccard_threshold=0.50, cosine_threshold=0.80)


def _instruction_for(archetype: str, intent_code: str = "") -> str:
    if archetype == "INHERIT_MATH":
        return (
            "Hãy giải bài toán chia di sản thừa kế theo chuẩn 5 bước Barem Điểm 10 ĐHBK Đà Nẵng, "
            "thực thi mã số học AST Sandbox PAL và trích dẫn chính xác Bộ luật Dân sự 2015."
        )
    if archetype == "SITUATION_VPPL":
        return (
            "Hãy xác định vi phạm pháp luật qua 4 dấu hiệu, phân tích cấu thành 4 mặt (bắt buộc bóc tách độc lập "
            "'Về lý trí' và 'Về ý chí' trong Mặt chủ quan) và kết luận loại trách nhiệm pháp lý theo chuẩn Barem ĐHBK Đà Nẵng."
        )
    if archetype == "CRIMINAL_AGE":
        return (
            "Hãy phân tích độ tuổi chịu trách nhiệm hình sự theo chuẩn 3 bước Barem Điểm 10 ĐHBK Đà Nẵng "
            "(đối chiếu Điều 9 và Điều 12 Bộ luật Hình sự 2015)."
        )
    if archetype == "TRUE_FALSE":
        return (
            "Hãy khẳng định dứt khoát Đúng hoặc Sai ngay dòng đầu tiên, nêu căn cứ pháp lý/lý luận xác thực, "
            "giải thích bản chất và đưa ra phản ví dụ minh chứng theo chuẩn Barem ĐHBK Đà Nẵng."
        )
    if intent_code == "QPPL_STRUCTURE":
        return (
            "Hãy phân tích cơ cấu 3 bộ phận (Giả định, Quy định, Chế tài) của quy phạm pháp luật "
            "theo chuẩn Barem môn Pháp luật Đại cương tại ĐHBK Đà Nẵng."
        )
    if intent_code == "QHPL_STRUCTURE":
        return (
            "Hãy phân tích cơ cấu quan hệ pháp luật (Chủ thể, Khách thể, Nội dung và Sự kiện pháp lý) "
            "theo chuẩn Barem môn Pháp luật Đại cương tại ĐHBK Đà Nẵng."
        )
    return (
        "Hãy phân tích chuyên đề lý luận Nhà nước và Pháp luật, đối chiếu tiêu chí học thuật "
        "và trích dẫn căn cứ pháp lý xác thực theo chuẩn Barem ĐHBK Đà Nẵng."
    )


def _format_money_text(vnd: int, style: int) -> str:
    if vnd == 0:
        return "0 đồng"
    if vnd % 100_000_000 == 0 and vnd >= 1_000_000_000 and style % 2 == 0:
        bil = vnd / 1_000_000_000.0
        if bil.is_integer():
            return f"{int(bil)} tỷ đồng"
        s = f"{bil:.1f}".rstrip("0").rstrip(".")
        if style % 4 == 2:
            s = s.replace(".", ",")
        return f"{s} tỷ đồng"
    mil = vnd // 1_000_000
    return f"{mil} triệu đồng"


def _sanitize_corpus_title(title: str) -> str:
    """Expand abbreviated statutory title ellipses so generated samples never contain '..'."""
    t = (title or "").strip()
    t = t.replace(
        "người mất năng lực hành vi dân sự... xác lập, thực hiện",
        "người mất năng lực hành vi dân sự, người có khó khăn trong nhận thức, làm chủ hành vi, người bị hạn chế năng lực hành vi dân sự xác lập, thực hiện",
    )
    t = re.sub(r"\.{2,}", "", t)
    return re.sub(r"\s+", " ", t).strip()


def _sanitize_ellipsis_prose(text: str) -> str:
    """Normalize textbook illustrative ellipses into clean complete Vietnamese prose with zero '..'."""
    s = (text or "").strip()
    replacements = [
        ("Người nào trộm cắp...", "Người nào trộm cắp tài sản của người khác"),
        ("'Người nào...'", "'Người nào [thực hiện hành vi vi phạm]'"),
        ("'Cá nhân, tổ chức nào...'", "'Cá nhân, tổ chức [thực hiện hành vi]'"),
        ("'Công dân...'", "'Công dân [có quyền và nghĩa vụ]'"),
        ("'Khi...'", "'Khi [phát sinh điều kiện luật định]'"),
        ("Điều 169...)", "Điều 169 và các điều luật liên quan)"),
        ("...", ""),
        ("..", "."),
        (":;", ":"),
    ]
    for old, new in replacements:
        s = s.replace(old, new)
    s = re.sub(r"\.{2,}", ".", s)
    return s.strip()


def extract_complete_clauses(art: dict) -> list[str]:
    """
    Extract self-contained, grammatically complete statutory clauses from an article:
    - Skips abbreviated excerpt lines containing '..'.
    - Merges colon-ended intro lines ('...bao gồm:', '...như sau:') cleanly with sub-items (zero ':;' artifacts).
    - Splits strictly on sentence/semicolon boundaries (zero mid-word character slicing).
    """
    raw_lines: list[str] = []
    for raw_ln in (art.get("content") or "").splitlines():
        ln_clean = re.sub(r"\.{2,}\s*$", "", raw_ln.strip()).strip()
        if ln_clean and ".." not in ln_clean:
            raw_lines.append(ln_clean)
    if not raw_lines:
        return []

    merged_blocks: list[str] = []
    idx = 0
    while idx < len(raw_lines):
        ln = re.sub(r"^\d+[\.\)]\s*", "", raw_lines[idx]).strip()
        if ln.endswith(":"):
            sub_items = []
            j = idx + 1
            while j < len(raw_lines) and not re.match(r"^\d+[\.\)]\s+", raw_lines[j]):
                sub_ln = raw_lines[j].strip().rstrip(";")
                if sub_ln and not sub_ln.endswith(":"):
                    sub_items.append(sub_ln)
                j += 1
            if sub_items:
                joined = f"{ln} " + "; ".join(sub_items[:3])
                merged_blocks.append(joined)
                idx = j
                continue
        elif not re.match(r"^[a-zđ]\)\s*", raw_lines[idx]):
            merged_blocks.append(ln)
        idx += 1

    clean_clauses: list[str] = []
    for blk in merged_blocks:
        blk_norm = " ".join(blk.split()).strip()
        blk_norm = blk_norm.replace(":;", ":")
        candidate_variants = [blk_norm]
        sent_parts = [p.strip() for p in re.split(r"(?<=[\.;])\s+", blk_norm) if len(p.strip()) >= 35]
        if len(sent_parts) >= 2:
            candidate_variants.append(sent_parts[0])
            candidate_variants.append(f"{sent_parts[0]} {sent_parts[1]}")

        for cand_raw in candidate_variants:
            c_norm = cand_raw
            if len(c_norm) > 650:
                parts = re.split(r"(?<=[\.;])\s+", c_norm)
                acc = ""
                for pt in parts:
                    cand = f"{acc} {pt}".strip() if acc else pt
                    if len(cand) <= 650:
                        acc = cand
                    else:
                        break
                if len(acc) >= 40:
                    c_norm = acc
                else:
                    continue

            c_norm = c_norm.rstrip(".;:").strip()
            if len(c_norm) < 35:
                continue
            if ".." in c_norm or ":;" in c_norm or ";;" in c_norm:
                continue
            last_w = c_norm.split()[-1].lower().strip(",;:()\"")
            is_resultative_duoc = last_w == "được" and c_norm.lower().endswith(
                ("đạt được", "nhận được", "thu được", "có được", "giành được")
            )
            if re.fullmatch(r"[bcdfghjklmnpqrstvwxzđ]", last_w) or (
                last_w in DANGLING_FUNCTION_WORDS and not is_resultative_duoc
            ):
                continue
            if c_norm not in clean_clauses:
                clean_clauses.append(c_norm)

    return clean_clauses


# ==============================================================================
# 1. INHERIT_MATH GENERATOR (3,500 SAMPLES — FULL SPECTRUM, AST DUAL-VERIFIED)
# ==============================================================================

def generate_inherit_math_samples(
    target_count: int,
    rng: random.Random,
    leak_index: AntiLeakageIndex,
    seen_md5: set[str],
    seen_bodies: set[str],
    cite_checker: FastCitationChecker,
    progress_cb,
) -> list[dict]:
    """
    Covers:
    - Testamentary + Art. 644 forced share (spouse, living parent, minor child, disabled adult child)
    - Intestate succession ('không để lại di chúc' — Art. 650, 651 BLDS 2015)
    - Valid disclaimer ('từ chối nhận di sản' — Art. 620 BLDS 2015)
    - Representation ('thừa kế thế vị' — Art. 652 BLDS 2015 when child predeceased leaving grandchildren)
    """
    samples: list[dict] = []
    asset_contexts = [
        "gồm quyền sử dụng đất ở và sổ tiết kiệm ngân hàng",
        "bao gồm căn nhà mặt phố và phần vốn góp kinh doanh",
        "là khối bất động sản tại đô thị và tiền gửi tiết kiệm",
        "gồm căn hộ chung cư thương mại và xe ô tô gia đình",
        "tích lũy trong thời kỳ hôn nhân hợp pháp",
        "hình thành từ hoạt động sản xuất kinh doanh hợp pháp",
        "gồm thửa đất thổ cư đã cấp giấy chứng nhận và tài khoản tiền gửi",
        "bao gồm xưởng cơ khí gia đình và khoản tiền mặt gửi kỳ hạn",
    ]
    debt_contexts = [
        "khoản nợ vay ngân hàng hợp pháp cần thanh toán là",
        "nghĩa vụ nợ tài sản có chứng từ hợp lệ là",
        "chi phí mai táng hợp lý và khoản nợ cá nhân là",
        "nghĩa vụ tài sản để lại phải thanh toán theo luật định là",
    ]
    death_causes = [
        "qua đời do bệnh nặng",
        "không may qua đời",
        "đột ngột qua đời",
        "mất do tai nạn",
        "đột tử",
    ]

    attempt = 0
    while len(samples) < target_count:
        attempt += 1
        has_spouse = (attempt % 5) != 0  # 80% married, 20% single/unmarried
        has_living_parent = (attempt % 5) == 1  # 20% living parent, 80% deceased parents
        is_intestate = (attempt % 6) == 0  # ~16.7% intestate succession (Art. 650, 651)
        use_representation = is_intestate and (attempt % 18 == 0)
        use_disclaimer = (not is_intestate) and (not use_representation) and (attempt % 9 == 2) and has_spouse

        if use_representation:
            num_children = rng.randint(2, 3)
        else:
            num_children = (attempt % 5) + 1 if (attempt % 19 != 0) else 0

        surname_d = SURNAMES[attempt % len(SURNAMES)]
        surname_s = SURNAMES[(attempt * 3 + 5) % len(SURNAMES)]
        male_deceased = (attempt % 3) != 0

        if male_deceased:
            d_given = MALE_GIVEN[(attempt * 7 + rng.randint(0, 9)) % len(MALE_GIVEN)]
            s_given = FEMALE_GIVEN[(attempt * 5 + rng.randint(0, 9)) % len(FEMALE_GIVEN)]
            d_title = "Ông"
            d_full = f"{surname_d} Văn {d_given}" if (attempt % 2 == 0) else d_given
            s_desc = f"vợ là bà {surname_s} Thị {s_given}" if (attempt % 2 == 0) else f"vợ là bà {s_given}"
            benef_spouse_phrase = f"cho vợ là bà {s_given}"
        else:
            d_given = FEMALE_GIVEN[(attempt * 7 + rng.randint(0, 9)) % len(FEMALE_GIVEN)]
            s_given = MALE_GIVEN[(attempt * 5 + rng.randint(0, 9)) % len(MALE_GIVEN)]
            d_title = "Bà"
            d_full = f"{surname_d} Thị {d_given}" if (attempt % 2 == 0) else d_given
            s_desc = f"chồng là ông {surname_s} Văn {s_given}" if (attempt % 2 == 0) else f"chồng là ông {s_given}"
            benef_spouse_phrase = f"cho chồng là ông {s_given}"

        used_first_names = {d_given.lower(), s_given.lower()}
        tagged_pool = (
            [(n, True) for n in MALE_GIVEN if n.lower() not in used_first_names]
            + [(n, False) for n in FEMALE_GIVEN if n.lower() not in used_first_names]
        )
        rng.shuffle(tagged_pool)
        chosen_children = tagged_pool[:num_children]

        # Build child attributes: (name, is_male, age, disabled)
        child_specs = []
        for idx_c, (c_name, c_male) in enumerate(chosen_children):
            if use_representation and idx_c == 0:
                age = rng.randint(25, 38)
                disabled = False
            elif idx_c == 0 and (attempt % 2 == 0):
                age = rng.randint(5, 17)
                disabled = False
            elif idx_c == 1 and (attempt % 7 == 0):
                age = rng.randint(19, 34)
                disabled = True
            elif idx_c == 2 and (attempt % 9 == 0):
                age = rng.randint(6, 16)
                disabled = False
            else:
                age = rng.randint(18, 38)
                disabled = False
            child_specs.append((c_name, c_male, age, disabled))

        # Grandchildren for representation (Art. 652)
        gc_pair = []
        if use_representation and child_specs:
            used_now = used_first_names | {c[0].lower() for c in child_specs}
            gc_cands = [n for n in MALE_GIVEN + FEMALE_GIVEN if n.lower() not in used_now]
            gc_pair = [gc_cands[0], gc_cands[1]]

        # Financial parameters
        if has_spouse:
            tsc_mil = 1200 + ((attempt * 120 + rng.choice([0, 60, 180, 240, 300])) % 36000)
            if tsc_mil % 2 != 0:
                tsc_mil += 1
            tsc = tsc_mil * 1_000_000
            tsr_mil = 0 if (attempt % 3 == 0) else (150 + ((attempt * 50) % 4500))
            tsr = tsr_mil * 1_000_000
            max_debt_mil = max(0, (tsc_mil // 2 + tsr_mil) // 3)
            debt_mil = 0 if (attempt % 4 == 0 or max_debt_mil < 50) else (50 + ((attempt * 30) % min(900, max_debt_mil)))
            debt = debt_mil * 1_000_000
            expected_di_san = (tsc / 2.0) + tsr - debt
        else:
            tsc = 0
            tsr_mil = 900 + ((attempt * 90 + rng.choice([0, 30, 60, 150])) % 24000)
            tsr = tsr_mil * 1_000_000
            debt_mil = 0 if (attempt % 3 == 0) else (40 + ((attempt * 25) % min(600, tsr_mil // 4)))
            debt = debt_mil * 1_000_000
            expected_di_san = float(tsr - debt)

        # Ground-truth H1 members
        expected_h1: list[str] = []
        expected_disclaimed: list[str] = []
        if has_spouse:
            if use_disclaimer:
                expected_disclaimed.append("Vợ/Chồng")
            else:
                expected_h1.append("Vợ/Chồng")
        if has_living_parent:
            expected_h1.append("Cha/Mẹ")
        for idx_c, (c_name, _, _, _) in enumerate(child_specs):
            if use_representation and idx_c == 0:
                expected_h1.append(f"Thế vị Con {c_name} (Cháu {gc_pair[0]}, Cháu {gc_pair[1]})")
            else:
                expected_h1.append(f"Con {c_name}")

        # Will / Intestate setup
        if is_intestate:
            expected_benef = []
            expected_644 = []
            will_clause = "không để lại di chúc"
        else:
            benef_mode = attempt % 5
            if benef_mode in (0, 1) and num_children >= 1:
                adult_indices = [i for i, (_, _, a, d) in enumerate(child_specs) if a >= 18 and not d]
                b_idx = adult_indices[0] if adult_indices else 0
                b_child_name, b_is_male, _, _ = child_specs[b_idx]
                child_hon = "anh" if b_is_male else "chị"
                expected_benef = [f"Con {b_child_name}"]
                will_clause = f"để lại di chúc hợp pháp cho {child_hon} {b_child_name} hưởng toàn bộ di sản"
            elif benef_mode == 2 and has_spouse and not use_disclaimer:
                expected_benef = ["Vợ/Chồng"]
                will_clause = f"lập di chúc hợp pháp {benef_spouse_phrase} hưởng toàn bộ khối di sản"
            elif benef_mode == 3:
                expected_benef = ["Quỹ từ thiện"]
                will_clause = "lập di chúc hợp pháp hiến tặng toàn bộ di sản cho quỹ từ thiện xã hội"
            else:
                expected_benef = ["Bạn thân"]
                will_clause = "để lại di chúc hợp pháp tặng toàn bộ di sản cho bạn thân lâu năm"

            expected_644 = []
            for mem in expected_h1:
                if mem in ("Vợ/Chồng", "Cha/Mẹ"):
                    if mem not in expected_benef:
                        expected_644.append(mem)
                elif mem.startswith("Con "):
                    short = mem[4:]
                    spec = next((x for x in child_specs if x[0] == short), None)
                    if spec and (spec[2] < 18 or spec[3]) and mem not in expected_benef:
                        expected_644.append(mem)

        # Compose natural Vietnamese exam narrative
        loc = LOCATIONS[(attempt + rng.randint(0, 7)) % len(LOCATIONS)]
        asset_ctx = asset_contexts[attempt % len(asset_contexts)]
        death_str = death_causes[attempt % len(death_causes)]

        sentences: list[str] = []
        if has_spouse:
            tsc_str = _format_money_text(tsc, attempt)
            sentences.append(
                f"{d_title} {d_full} và {s_desc} cư trú tại {loc}, có khối tài sản chung {asset_ctx} trị giá {tsc_str}."
            )
            if tsr > 0 and debt > 0:
                sentences.append(
                    f"Ngoài ra, {d_title.lower()} {d_full} có tài sản riêng là {_format_money_text(tsr, attempt + 1)} "
                    f"và {debt_contexts[attempt % len(debt_contexts)]} {_format_money_text(debt, attempt + 2)}."
                )
            elif tsr > 0:
                sentences.append(f"{d_title} {d_full} còn có tài sản riêng trị giá {_format_money_text(tsr, attempt + 1)}.")
            elif debt > 0:
                sentences.append(
                    f"{d_title} {d_full} có {debt_contexts[attempt % len(debt_contexts)]} {_format_money_text(debt, attempt + 2)}."
                )
        else:
            tsr_str = _format_money_text(tsr, attempt)
            sentences.append(
                f"{d_title} {d_full} (độc thân, chưa kết hôn) sinh sống tại {loc}, có tài sản riêng hợp pháp trị giá {tsr_str}."
            )
            if debt > 0:
                sentences.append(
                    f"Trước khi qua đời, {d_title.lower()} {d_full} có {debt_contexts[attempt % len(debt_contexts)]} {_format_money_text(debt, attempt + 2)}."
                )

        if has_living_parent:
            sentences.append(f"Mẹ đẻ của {d_title.lower()} {d_full} hiện vẫn còn sống.")
        else:
            sentences.append(f"Cha mẹ của {d_title.lower()} {d_full} đều đã mất trước đó.")

        if num_children == 0:
            sentences.append(f"{d_title} {d_full} không có con.")
        else:
            c_parts = []
            for idx_c, (c_name, _, c_age, c_dis) in enumerate(child_specs):
                if use_representation and idx_c == 0:
                    c_parts.append(c_name)
                elif c_dis:
                    c_parts.append(f"{c_name} ({c_age} tuổi, bị khuyết tật nặng mất khả năng lao động)")
                else:
                    c_parts.append(f"{c_name} ({c_age} tuổi)")
            c_joined = c_parts[0] if len(c_parts) == 1 else (", ".join(c_parts[:-1]) + f" và {c_parts[-1]}")
            kind_lbl = "con chung" if has_spouse else "con đẻ"
            sentences.append(f"Gia đình có {num_children} người {kind_lbl} là: {c_joined}.")
            if use_representation and child_specs:
                dead_c_name, dead_c_male, _, _ = child_specs[0]
                dead_hon = "Anh" if dead_c_male else "Chị"
                sentences.append(
                    f"{dead_hon} {dead_c_name} đã chết năm 2020 (có 2 người con là cháu {gc_pair[0]} và cháu {gc_pair[1]})."
                )

        year_death = 2022 + (attempt % 4)
        disclaimer_tail = ""
        if use_disclaimer:
            sp_role = "vợ" if male_deceased else "chồng"
            disclaimer_tail = f" Sau khi mở thừa kế, {sp_role} có văn bản từ chối nhận di sản hợp pháp (không nhằm trốn tránh nghĩa vụ tài sản)."

        ask_variants = [
            f"Năm {year_death}, {d_title.lower()} {d_full} {death_str} và {will_clause}.{disclaimer_tail} Hãy xác định và phân chia di sản thừa kế của {d_title.lower()} {d_full} theo Bộ luật Dân sự 2015.",
            f"Đầu năm {year_death}, {d_title.lower()} {d_full} {death_str} ({will_clause}).{disclaimer_tail} Hãy giải bài toán chia thừa kế theo đúng quy định pháp luật hiện hành.",
            f"Tháng {(attempt % 12) + 1}/{year_death}, {d_title.lower()} {d_full} {death_str}, {will_clause}.{disclaimer_tail} Anh/chị hãy tính toán chi tiết phần di sản mỗi người được hưởng.",
        ]
        sentences.append(ask_variants[attempt % len(ask_variants)])
        query = " ".join(sentences)

        norm_md5 = hashlib.md5(normalize_query_for_hash(query).encode("utf-8")).hexdigest()
        if norm_md5 in seen_md5 or leak_index.check_leakage(query)[0]:
            continue

        # Dual-verify via real TwoPassEngine & AST Sandbox
        res = two_pass_engine.solve(query)
        if res.slots.ten_nguoi_chet != d_full:
            continue
        if res.slots.co_di_chuc != (not is_intestate):
            continue
        if res.slots.hang_1_so_nguoi != len(expected_h1):
            continue
        if set(res.slots.nguoi_bao_ve_644) != set(expected_644):
            continue
        if set(res.slots.nguoi_tu_choi) != set(expected_disclaimed):
            continue
        if abs(res.computed_vars.get("di_san", 0.0) - expected_di_san) > 1.0:
            continue

        pal_vars = execute_pal_block(res.pal_code)
        total_alloc = (
            float(pal_vars.get("tong_trich_644", 0.0))
            + float(pal_vars.get("di_chuc_thuc_nhan", 0.0))
            + float(pal_vars.get("chia_theo_phap_luat", 0.0))
        )
        if round(total_alloc, 2) != round(float(pal_vars.get("di_san", -1.0)), 2):
            continue

        h1_summary = ", ".join(expected_h1) if expected_h1 else "Không có người thừa kế hàng thứ nhất"
        if is_intestate:
            mode_line = "3. Phương thức phân chia: Do người chết không để lại di chúc hợp pháp, chia đều toàn bộ di sản theo pháp luật (Điều 650, 651 BLDS 2015; kết hợp Điều 652 nếu có thế vị).\n"
        else:
            p644_summary = ", ".join(expected_644) if expected_644 else "Không phát sinh trường hợp trích bù bắt buộc"
            mode_line = f"3. Kiểm tra diện bảo vệ bắt buộc không phụ thuộc nội dung di chúc (Điều 644 BLDS 2015 - mức 2/3 một suất theo luật): {p644_summary}.\n"

        think_block = (
            "<think>\n"
            f"Phân tích bài toán chia di sản thừa kế của {d_title.lower()} {d_full} theo chuẩn Barem 5 bước ĐHBK Đà Nẵng:\n"
            f"1. Xác định di sản ròng: Tài sản chung vợ chồng ({tsc:,.0f} VNĐ), tài sản riêng ({tsr:,.0f} VNĐ), trừ nghĩa vụ nợ ({debt:,.0f} VNĐ) theo Điều 612, 658 BLDS 2015 => Di sản thực tế = {expected_di_san:,.0f} VNĐ.\n"
            f"2. Xác định diện thừa kế hàng thứ nhất (Điều 651 BLDS 2015): {h1_summary} (Tổng {len(expected_h1)} suất).\n"
            f"{mode_line}"
            "4. Thực thi mã PAL trong Python AST Sandbox để bảo chứng độ chính xác số học tuyệt đối 100%.\n"
            "</think>\n\n"
        )
        body_key = res.solution_text.strip()
        if body_key in seen_bodies:
            continue
        full_output = think_block + res.solution_text
        if not cite_checker.is_clean(full_output):
            continue

        seen_md5.add(norm_md5)
        seen_bodies.add(body_key)
        sid = f"DUT_15K_IH_{len(samples) + 1:05d}"
        samples.append({
            "sample_id": sid,
            "archetype": "INHERIT_MATH",
            "intent_code": "INHERIT_MATH",
            "instruction": _instruction_for("INHERIT_MATH"),
            "input": query,
            "output": full_output,
            "metadata": {
                "source_type": "COMBINATORIAL_TWO_PASS_AST_VERIFIED",
                "ast_verified": True,
                "di_san_vnd": expected_di_san,
                "hang_1_count": len(expected_h1),
                "art_644_count": len(expected_644),
                "has_spouse": has_spouse,
                "has_living_parent": has_living_parent,
                "co_di_chuc": not is_intestate,
                "has_disclaimer_620": bool(expected_disclaimed),
                "has_representation_652": use_representation,
            },
        })
        progress_cb(1)

    return samples


# ==============================================================================
# 2. SITUATION_VPPL GENERATOR (4,000 SAMPLES — 100% SEMANTICALLY CONGRUENT)
# ==============================================================================

FAULT_SPECS = [
    {
        "code": "DIRECT_INTENT",
        "name": "Cố ý trực tiếp",
        "statute_fault": "Khoản 1 Điều 10 Bộ luật Hình sự 2015",
        "reason_tpl": "{subj} nhận thức rõ hành vi {act_short} của mình là trái pháp luật, xâm hại quan hệ xã hội được bảo hộ và thấy trước hậu quả thiệt hại tất yếu hoặc có thể xảy ra.",
        "will_tpl": "{subj} hoàn toàn mong muốn hậu quả thiệt hại đó xảy ra trên thực tế nhằm đạt mục đích của mình.",
        "motive_tpl": "Xuất phát từ vụ lợi cá nhân, mâu thuẫn ích kỷ hoặc ý thức coi thường kỷ cương pháp luật.",
        "purpose_tpl": "Thực hiện trót lọt hành vi vi phạm và trực tiếp đạt kết quả trái pháp luật đã đặt ra.",
    },
    {
        "code": "INDIRECT_INTENT",
        "name": "Cố ý gián tiếp",
        "statute_fault": "Khoản 2 Điều 10 Bộ luật Hình sự 2015",
        "reason_tpl": "{subj} nhận thức rõ hành vi {act_short} là trái pháp luật, có khả năng gây nguy hiểm và thấy trước hậu quả thiệt hại có thể phát sinh.",
        "will_tpl": "{subj} tuy không trực tiếp mong muốn hậu quả thiệt hại xảy ra, nhưng có ý thức bỏ mặc (chấp nhận để mặc) cho hậu quả đó xảy ra.",
        "motive_tpl": "Chỉ quan tâm theo đuổi sự thuận tiện hoặc lợi ích cục bộ riêng mà bất chấp an toàn pháp lý của người khác.",
        "purpose_tpl": "Giải quyết mục tiêu cá nhân trước mắt, không hướng trực tiếp tới hậu quả thiệt hại nhưng chấp nhận rủi ro.",
    },
    {
        "code": "OVERCONFIDENT_NEGLIGENCE",
        "name": "Vô ý vì quá tự tin",
        "statute_fault": "Khoản 1 Điều 11 Bộ luật Hình sự 2015",
        "reason_tpl": "{subj} nhận thấy trước hành vi {act_short} của mình trong điều kiện thực tế có thể gây ra hậu quả nguy hại cho xã hội.",
        "will_tpl": "{subj} hoàn toàn không mong muốn hậu quả xảy ra và chủ quan, tự tin cho rằng hậu quả đó sẽ không xảy ra hoặc bản thân có thể ngăn ngừa được.",
        "motive_tpl": "Do tâm lý chủ quan, nôn nóng rút ngắn quy trình và quá tin tưởng vào kinh nghiệm cá nhân.",
        "purpose_tpl": "Không có mục đích gây thiệt hại (hành vi vô ý không tồn tại mục đích xâm hại pháp luật).",
    },
    {
        "code": "CARELESS_NEGLIGENCE",
        "name": "Vô ý do cẩu thả",
        "statute_fault": "Khoản 2 Điều 11 Bộ luật Hình sự 2015",
        "reason_tpl": "{subj} không thấy trước hành vi {act_short} của mình có thể gây ra hậu quả nguy hại cho xã hội, mặc dù theo nghĩa vụ pháp lý và quy tắc an toàn bắt buộc phải thấy trước và có thể thấy trước hậu quả đó.",
        "will_tpl": "{subj} hoàn toàn không mong muốn và cũng không có ý thức chấp nhận hay để mặc cho hậu quả thiệt hại xảy ra.",
        "motive_tpl": "Xuất phát từ sự thiếu tập trung, lơ là, cẩu thả trong việc tuân thủ quy chuẩn an toàn và nghĩa vụ pháp định.",
        "purpose_tpl": "Không có mục đích gây hậu quả thiệt hại cho các quan hệ xã hội được pháp luật bảo vệ.",
    },
]

# Strictly domain-authentic substantive violation templates per fault code
# Every (article_id, law_code, article_number) matches 100% semantically with the conduct!
VPPL_TEMPLATES_BY_FAULT = {
    "DIRECT_INTENT": [
        ("BLHS2015_D123", "BLHS2015", 123, "hành động", "Hình sự",
         "do mâu thuẫn thù tức gay gắt đã dùng dao nhọn tấn công trực diện vào vùng trọng yếu làm {vic} tử vong",
         "dùng hung khí nguy hiểm tước đoạt trái phép tính mạng người khác",
         "Điều 123 Bộ luật Hình sự 2015 (Tội giết người) và Khoản 1 Điều 10 Bộ luật Hình sự 2015",
         "Tước đoạt tính mạng của {vic} và gây đặc biệt mất an ninh trật tự tại địa phương",
         "Quyền sống, tính mạng con người được Điều 19 Hiến pháp 2013 và Điều 123 Bộ luật Hình sự 2015 bảo vệ"),
        ("BLHS2015_D132", "BLHS2015", 132, "không hành động", "Hình sự",
         "thấy {vic} bị tai nạn nguy kịch đến tính mạng ở đoạn đường vắng nhưng dù có đủ điều kiện cứu giúp vẫn cố tình bỏ đi không cứu giúp dẫn đến nạn nhân tử vong",
         "không cứu giúp người đang ở trong tình trạng nguy hiểm đến tính mạng dù có điều kiện",
         "Điều 132 Bộ luật Hình sự 2015 (Tội không cứu giúp người đang ở trong tình trạng nguy hiểm đến tính mạng)",
         "Làm {vic} mất cơ hội cấp cứu kịp thời dẫn đến hậu quả tử vong",
         "Tính mạng con người và nghĩa vụ tương trợ pháp định theo Điều 19 Hiến pháp 2013, Điều 132 Bộ luật Hình sự 2015"),
        ("BLHS2015_D133", "BLHS2015", 133, "hành động", "Hình sự",
         "nhiều lần mang hung khí đến trước nhà đe dọa sát hại khiến {vic} hoảng loạn, có căn cứ lo sợ thực sự việc đe dọa sẽ được thực hiện",
         "đe dọa giết người làm nạn nhân lo sợ thực sự",
         "Điều 133 Bộ luật Hình sự 2015 (Tội đe dọa giết người)",
         "Xâm hại nghiêm trọng sự an toàn tinh thần và đe dọa quyền sống của {vic}",
         "Quyền được bảo đảm an toàn tính mạng, tự do tinh thần của công dân theo Điều 133 Bộ luật Hình sự 2015"),
        ("BLHS2015_D134", "BLHS2015", 134, "hành động", "Hình sự",
         "dùng tuýp sắt tấn công làm {vic} bị tổn thương cơ thể với tỷ lệ giám định pháp y {inj}%",
         "cố ý dùng hung khí nguy hiểm gây thương tích {inj}% cho người khác",
         "Điều 134 Bộ luật Hình sự 2015 (Tội cố ý gây thương tích) và Điều 584, Điều 590 Bộ luật Dân sự 2015",
         "Gây tổn thương cơ thể {inj}% đối với {vic} và làm mất trật tự trị an",
         "Quyền bất khả xâm phạm về thân thể, sức khỏe công dân theo Điều 20 Hiến pháp 2013 và Điều 134 Bộ luật Hình sự 2015"),
        ("BLHS2015_D155", "BLHS2015", 155, "hành động", "Hình sự",
         "quay video cắt ghép và dùng lời lẽ thóa mạ công khai trước đám đông nhằm xúc phạm nghiêm trọng nhân phẩm, danh dự của {vic}",
         "công khai thóa mạ, xúc phạm nghiêm trọng nhân phẩm, danh dự người khác",
         "Điều 155 Bộ luật Hình sự 2015 (Tội làm nhục người khác) kết hợp Điều 34, Điều 592 Bộ luật Dân sự 2015",
         "Làm tổn hại nghiêm trọng danh dự, uy tín và tâm lý của {vic}",
         "Danh dự, nhân phẩm của công dân được Điều 20 Hiến pháp 2013, Điều 34 Bộ luật Dân sự 2015 và Điều 155 Bộ luật Hình sự 2015 bảo hộ"),
        ("BLHS2015_D156", "BLHS2015", 156, "hành động", "Hình sự",
         "cố tình bịa đặt thông tin sai sự thật tố cáo {vic} tham ô tài sản rồi gửi đơn phát tán đến cơ quan công tác của nạn nhân",
         "bịa đặt, loan truyền điều biết rõ là sai sự thật nhằm xúc phạm và gây thiệt hại cho người khác",
         "Điều 156 Bộ luật Hình sự 2015 (Tội vu khống) và Điều 34, Điều 592 Bộ luật Dân sự 2015",
         "Xâm hại uy tín nghề nghiệp, danh dự và quyền lợi hợp pháp của {vic}",
         "Quyền được bảo vệ danh dự, uy tín cá nhân theo Điều 156 Bộ luật Hình sự 2015"),
        ("BLHS2015_D168", "BLHS2015", 168, "hành động", "Hình sự",
         "dùng dao khống chế làm tê liệt sự kháng cự ngay tức khắc đối với {vic} để chiếm đoạt túi xách chứa {amt} triệu đồng",
         "dùng vũ lực, đe dọa dùng vũ lực ngay tức khắc để cướp tài sản",
         "Điều 168 Bộ luật Hình sự 2015 (Tội cướp tài sản) và Điều 584, Điều 589 Bộ luật Dân sự 2015",
         "Xâm hại đồng thời sức khỏe và quyền sở hữu tài sản trị giá {amt} triệu đồng của {vic}",
         "Quan hệ nhân thân và quyền sở hữu tài sản được Điều 168 Bộ luật Hình sự 2015 bảo vệ"),
        ("BLHS2015_D170", "BLHS2015", 170, "hành động", "Hình sự",
         "nhắn tin đe dọa sẽ phát tán bí mật kinh doanh và dùng vũ lực uy hiếp tinh thần {vic} nhằm cưỡng đoạt số tiền {amt} triệu đồng",
         "đe dọa dùng vũ lực, uy hiếp tinh thần nhằm chiếm đoạt tài sản",
         "Điều 170 Bộ luật Hình sự 2015 (Tội cưỡng đoạt tài sản)",
         "Gây thiệt hại tài sản {amt} triệu đồng và khủng bố tinh thần {vic}",
         "Quyền sở hữu tài sản và sự tự do ý chí của công dân theo Điều 170 Bộ luật Hình sự 2015"),
        ("BLHS2015_D171", "BLHS2015", 171, "hành động", "Hình sự",
         "điều khiển xe mô tô áp sát nhanh chóng giật chiếc điện thoại và dây chuyền trị giá {amt} triệu đồng của {vic} rồi tăng ga tẩu thoát",
         "công khai, nhanh chóng cướp giật tài sản của người khác",
         "Điều 171 Bộ luật Hình sự 2015 (Tội cướp giật tài sản) và Điều 589 Bộ luật Dân sự 2015",
         "Chiếm đoạt trái phép tài sản {amt} triệu đồng của {vic} và gây nguy hiểm an toàn đường phố",
         "Quyền sở hữu tài sản hợp pháp và an toàn công cộng theo Điều 171 Bộ luật Hình sự 2015"),
        ("BLHS2015_D173", "BLHS2015", 173, "hành động", "Hình sự",
         "lợi dụng sơ hở lúc đêm khuya lén lút cạy khóa đột nhập kho hàng của {vic} lấy trộm tài sản trị giá {amt} triệu đồng",
         "lén lút, bí mật trộm cắp tài sản trị giá {amt} triệu đồng",
         "Điều 173 Bộ luật Hình sự 2015 (Tội trộm cắp tài sản) và Điều 584, Điều 589 Bộ luật Dân sự 2015",
         "Làm {vic} mất quyền sở hữu khối tài sản trị giá {amt} triệu đồng",
         "Quyền sở hữu hợp pháp của công dân theo Điều 32 Hiến pháp 2013, Điều 158 Bộ luật Dân sự 2015 và Điều 173 Bộ luật Hình sự 2015"),
        ("BLHS2015_D174", "BLHS2015", 174, "hành động", "Hình sự",
         "dùng thủ đoạn gian dối làm giả giấy tờ đặt cọc lô đất để {vic} tin tưởng chuyển khoản {amt} triệu đồng rồi chiếm đoạt",
         "dùng thủ đoạn gian dối lừa đảo chiếm đoạt {amt} triệu đồng",
         "Điều 174 Bộ luật Hình sự 2015 (Tội lừa đảo chiếm đoạt tài sản)",
         "Chiếm đoạt trái phép số tiền {amt} triệu đồng của {vic}",
         "Quyền sở hữu tài sản và trật tự giao lưu dân sự theo Điều 174 Bộ luật Hình sự 2015"),
        ("BLHS2015_D175", "BLHS2015", 175, "hành động", "Hình sự",
         "thuê chiếc xe máy trị giá {amt} triệu đồng của {vic} bằng hợp đồng hợp pháp, sau đó cố tình đem bán lấy tiền tiêu xài và bỏ trốn nhằm chiếm đoạt",
         "lạm dụng tín nhiệm chiếm đoạt tài sản sau khi nhận tài sản hợp pháp",
         "Điều 175 Bộ luật Hình sự 2015 (Tội lạm dụng tín nhiệm chiếm đoạt tài sản)",
         "Gây thiệt hại tài sản {amt} triệu đồng và xâm hại niềm tin giao dịch của {vic}",
         "Quyền sở hữu tài sản của công dân theo Điều 175 Bộ luật Hình sự 2015"),
        ("BLHS2015_D178", "BLHS2015", 178, "hành động", "Hình sự",
         "do mâu thuẫn tiền bạc đã dùng búa sắt đập phá máy móc tại cửa hàng của {vic} gây thiệt hại định giá {amt} triệu đồng",
         "cố ý đập phá làm hư hỏng tài sản trị giá {amt} triệu đồng",
         "Điều 178 Bộ luật Hình sự 2015 (Tội hủy hoại hoặc cố ý làm hư hỏng tài sản) và Điều 584, Điều 589 Bộ luật Dân sự 2015",
         "Làm hư hỏng tài sản trị giá {amt} triệu đồng của {vic}",
         "Quyền sở hữu tài sản được Điều 32 Hiến pháp 2013 và Điều 178 Bộ luật Hình sự 2015 bảo vệ"),
        ("BLHS2015_D249", "BLHS2015", 249, "hành động", "Hình sự",
         "cất giấu trái phép 3 gam chất ma túy tổng hợp trong cốp xe mô tô cá nhân để sử dụng, không nhằm mục đích mua bán (bị tổ tuần tra phát hiện cùng người chứng kiến {vic})",
         "tàng trữ trái phép chất ma túy",
         "Điều 249 Bộ luật Hình sự 2015 (Tội tàng trữ trái phép chất ma túy)",
         "Xâm phạm chế độ độc quyền quản lý chất ma túy của Nhà nước và gây mất trật tự an toàn xã hội",
         "Chế độ quản lý độc quyền của Nhà nước đối với các chất ma túy theo Điều 249 Bộ luật Hình sự 2015"),
        ("BLHS2015_D251", "BLHS2015", 251, "hành động", "Hình sự",
         "chia nhỏ chất ma túy tổng hợp bán trái phép thu lời bất chính và bị cơ quan chức năng bắt quả tang trước sự chứng kiến của {vic}",
         "mua bán trái phép chất ma túy",
         "Điều 251 Bộ luật Hình sự 2015 (Tội mua bán trái phép chất ma túy)",
         "Gieo rắc tệ nạn ma túy và xâm phạm nghiêm trọng trật tự an toàn xã hội",
         "Chế độ quản lý các chất ma túy của Nhà nước và sức khỏe cộng đồng theo Điều 251 Bộ luật Hình sự 2015"),
        ("BLHS2015_D330", "BLHS2015", 330, "hành động", "Hình sự",
         "dùng vũ lực xô đẩy, giật xé biên bản nhằm cản trở cán bộ {vic} đang thực hiện nhiệm vụ tuần tra xử lý vi phạm đúng thẩm quyền",
         "dùng vũ lực cản trở người thi hành công vụ thực hiện nhiệm vụ hợp pháp",
         "Điều 330 Bộ luật Hình sự 2015 (Tội chống người thi hành công vụ)",
         "Cản trở hoạt động công vụ bình thường của cơ quan nhà nước và xâm phạm an toàn của {vic}",
         "Trật tự quản lý hành chính nhà nước và sự tôn nghiêm của hoạt động công vụ theo Điều 330 Bộ luật Hình sự 2015"),
        ("ND1442021_D7", "ND1442021", 7, "hành động", "Hành chính",
         "cố tình tụ tập gây rối, ném chất bẩn vào khu vực sinh hoạt chung trước cửa nhà {vic} làm mất trật tự công cộng (chưa gây thiệt hại mức hình sự)",
         "gây mất trật tự công cộng và ném chất bẩn vào khu dân cư",
         "Điều 7 Nghị định 144/2021/NĐ-CP và Điều 5, Điều 21, Điều 23 Luật Xử lý vi phạm hành chính 2012",
         "Làm mất an ninh, trật tự công cộng và ảnh hưởng đời sống sinh hoạt của hộ {vic}",
         "Trật tự công cộng và nếp sống văn minh đô thị theo Điều 7 Nghị định 144/2021/NĐ-CP"),
        ("ND1442021_D15", "ND1442021", 15, "hành động", "Hành chính",
         "do xích mích nhỏ đã cố ý đá vỡ chậu cây cảnh trị giá 1,2 triệu đồng đặt trước sân nhà {vic} (chưa có tiền sự về hành vi này)",
         "cố ý làm hư hỏng tài sản người khác dưới ngưỡng truy cứu hình sự (1,2 triệu đồng)",
         "Điểm a Khoản 2 Điều 15 Nghị định 144/2021/NĐ-CP kết hợp Điều 584, Điều 589 Bộ luật Dân sự 2015",
         "Làm hư hỏng tài sản trị giá 1,2 triệu đồng của {vic} và gây mất trật tự khu phố",
         "Quyền sở hữu tài sản và trật tự quản lý hành chính theo Điều 15 Nghị định 144/2021/NĐ-CP"),
        ("ND1442021_D54", "ND1442021", 54, "hành động", "Hành chính",
         "nhiều lần dùng lời lẽ chì chiết, lăng mạ xúc phạm danh dự, nhân phẩm thành viên gia đình là {vic} trong sinh hoạt gia đình",
         "xúc phạm danh dự, nhân phẩm của thành viên gia đình",
         "Điều 54 Nghị định 144/2021/NĐ-CP và Điều 17, Điều 19 Luật Hôn nhân và Gia đình 2014",
         "Gây tổn thương tinh thần cho {vic} và xâm phạm sự bình yên của gia đình",
         "Danh dự, nhân phẩm thành viên gia đình theo Điều 54 Nghị định 144/2021/NĐ-CP"),
        ("BLLD2019_D125", "BLLD2019", 125, "hành động", "Kỷ luật",
         "tự ý sao chép và tiết lộ danh mục bí mật công nghệ sản xuất của công ty do {vic} làm đại diện hợp pháp cho đối thủ cạnh tranh trái nội quy lao động",
         "cố tình tiết lộ bí mật kinh doanh, bí mật công nghệ của người sử dụng lao động",
         "Khoản 2 Điều 125 và Điều 122 Bộ luật Lao động 2019",
         "Xâm hại nghiêm trọng quyền sở hữu trí tuệ, bí mật thương mại và uy tín doanh nghiệp của {vic}",
         "Trật tự kỷ luật lao động nội bộ doanh nghiệp theo Điều 122, Điều 125 Bộ luật Lao động 2019"),
        ("BLLD2019_D17", "BLLD2019", 17, "hành động", "Hành chính",
         "với tư cách người sử dụng lao động đã cố tình thu giữ bản chính căn cước công dân và buộc người lao động {vic} nộp khoản tiền đặt cọc trái phép khi giao kết hợp đồng lao động",
         "giữ bản chính giấy tờ tùy thân và yêu cầu đặt cọc tiền trái pháp luật khi giao kết hợp đồng lao động",
         "Điều 17 Bộ luật Lao động 2019 và Điều 5 Luật Xử lý vi phạm hành chính 2012",
         "Xâm phạm trực tiếp quyền tự do giao kết lao động và tài sản hợp pháp của {vic}",
         "Trật tự quản lý nhà nước về lao động và quyền nhân thân của người lao động theo Điều 17 Bộ luật Lao động 2019"),
        ("BLDS2015_D468", "BLDS2015", 468, "hành động", "Dân sự",
         "xác lập hợp đồng cho {vic} vay {amt} triệu đồng nhưng cố tình áp đặt mức lãi suất 36%/năm vượt quá mức trần luật định và tự ý giữ tài sản trái thỏa thuận",
         "áp đặt lãi suất vay vượt trần 20%/năm và xâm phạm quyền lợi dân sự của bên vay",
         "Khoản 1 Điều 468 và Điều 117, Điều 123 Bộ luật Dân sự 2015",
         "Buộc {vic} gánh chịu phần lãi suất vượt quá 20%/năm không có hiệu lực pháp luật",
         "Trật tự giao dịch dân sự và giới hạn lãi suất hợp pháp theo Điều 468 Bộ luật Dân sự 2015"),
        ("HP2013_D22", "HP2013", 22, "hành động", "Hành chính",
         "cố tình tự ý đẩy cửa xông vào khám xét trái phép chỗ ở hợp pháp của {vic} khi không có sự đồng ý của chủ nhà và không thuộc trường hợp luật định",
         "tự ý xâm nhập chỗ ở hợp pháp của công dân trái pháp luật",
         "Điều 22 Hiến pháp 2013 và Điều 5, Điều 21 Luật Xử lý vi phạm hành chính 2012",
         "Xâm phạm trực tiếp sự an toàn, riêng tư về chỗ ở hợp pháp của {vic}",
         "Quyền bất khả xâm phạm về chỗ ở của công dân được Điều 22 Hiến pháp 2013 bảo hộ"),
        ("PCTN2018_D8", "PCTN2018", 8, "hành động", "Kỷ luật",
         "lợi dụng nhiệm vụ giải quyết hồ sơ hành chính được giao để cố tình gây khó khăn, nhũng nhiễu đòi {vic} đưa chi phí ngoài quy định",
         "nhũng nhiễu, gây phiền hà trong giải quyết công việc của công dân vì vụ lợi",
         "Khoản 2 Điều 8 và Điều 2 Luật Phòng, chống tham nhũng 2018",
         "Làm sai lệch hoạt động đúng đắn của cơ quan công quyền và xâm hại quyền lợi hợp pháp của {vic}",
         "Sự liêm chính của nền công vụ và quyền lợi hợp pháp của công dân theo Điều 8 Luật Phòng, chống tham nhũng 2018"),
        ("LDD2013_D202", "LDD2013", 202, "hành động", "Dân sự",
         "cố tình tự ý nhổ cọc mốc giới và xây tường rào lấn sang diện tích đất ở đã cấp giấy chứng nhận của hộ {vic} gây thiệt hại {amt} triệu đồng",
         "cố ý lấn chiếm ranh giới quyền sử dụng đất hợp pháp của hộ liền kề",
         "Điều 202 Luật Đất đai 2013 kết hợp Điều 158, Điều 584, Điều 589 Bộ luật Dân sự 2015",
         "Xâm phạm diện tích đất hợp pháp và gây thiệt hại vật chất {amt} triệu đồng cho {vic}",
         "Quyền sử dụng đất hợp pháp và quyền tài sản theo Điều 158 Bộ luật Dân sự 2015, Điều 202 Luật Đất đai 2013"),
        ("XLVPHC2012_D5", "XLVPHC2012", 5, "không hành động", "Hành chính",
         "là chủ cơ sở kinh doanh dịch vụ dù đã nhận thông báo nhắc nhở của đoàn kiểm tra do {vic} đại diện nhưng vì tiếc chi phí nên cố tình không trang bị, không lắp đặt bình chữa cháy theo quy định",
         "cố tình không trang bị, không lắp đặt phương tiện phòng cháy chữa cháy bắt buộc",
         "Điều 2, Điều 5 và Điều 21 Luật Xử lý vi phạm hành chính 2012",
         "Xâm phạm quy định an toàn phòng cháy chữa cháy và gây nguy cơ mất an toàn công cộng đối với cơ sở nơi {vic} kiểm tra",
         "Trật tự quản lý hành chính nhà nước về an toàn phòng cháy chữa cháy theo Luật Xử lý vi phạm hành chính 2012"),
        ("XLVPHC2012_D21", "XLVPHC2012", 21, "không hành động", "Hành chính",
         "mở cơ sở kinh doanh thương mại phát sinh doanh thu thường xuyên nhưng dù cán bộ thuế {vic} đã đôn đốc vẫn cố tình không đăng ký kinh doanh và không nộp thuế đúng hạn theo quy định",
         "cố tình không đăng ký kinh doanh và không nộp thuế đúng thời hạn luật định",
         "Điều 2, Điều 5, Điều 21 và Điều 23 Luật Xử lý vi phạm hành chính 2012",
         "Xâm phạm kỷ cương đăng ký kinh doanh, gây thất thu ngân sách nhà nước tại địa bàn do {vic} phụ trách",
         "Trật tự quản lý hành chính nhà nước về đăng ký kinh doanh và thuế theo Luật Xử lý vi phạm hành chính 2012"),
        ("HNGD2014_D81", "HNGD2014", 81, "không hành động", "Hành chính",
         "sau khi ly hôn có thu nhập ổn định nhưng cố tình trốn tránh không cấp dưỡng nuôi con chung chưa thành niên đang do {vic} trực tiếp nuôi dưỡng theo bản án có hiệu lực",
         "trốn tránh không cấp dưỡng nuôi con chưa thành niên theo nghĩa vụ pháp định",
         "Điều 5, Điều 69, Điều 70 và Điều 81 Luật Hôn nhân và Gia đình 2014 kết hợp Điều 5, Điều 21 Luật Xử lý vi phạm hành chính 2012",
         "Xâm phạm trực tiếp quyền được chăm sóc, nuôi dưỡng hợp pháp của con chung do {vic} trực tiếp nuôi dưỡng",
         "Chế độ hôn nhân và gia đình, quyền lợi của trẻ em được Điều 81 Luật Hôn nhân và Gia đình 2014 bảo vệ"),
        ("BLLD2019_D98", "BLLD2019", 98, "không hành động", "Hành chính",
         "với tư cách người sử dụng lao động đã huy động người lao động {vic} làm thêm giờ dịp lễ nhưng cố tình không chi trả tiền lương làm thêm giờ trị giá {amt} triệu đồng theo định mức luật định",
         "cố tình không chi trả tiền lương làm thêm giờ hợp pháp cho người lao động",
         "Điều 13, Điều 98 Bộ luật Lao động 2019 và Điều 5, Điều 21 Luật Xử lý vi phạm hành chính 2012",
         "Xâm hại quyền hưởng tiền lương hợp pháp trị giá {amt} triệu đồng của người lao động {vic}",
         "Quyền và lợi ích hợp pháp về tiền lương của người lao động theo Điều 98 Bộ luật Lao động 2019"),
    ],
    "INDIRECT_INTENT": [
        ("BLHS2015_D123", "BLHS2015", 123, "hành động", "Hình sự",
         "đấu nối trực tiếp dòng điện sinh hoạt 220V vào hàng rào kẽm gai quanh vườn cây giáp lối đi dân sinh để chống trộm mà không có biển báo hay người canh gác, bỏ mặc hậu quả làm {vic} đi ngang chạm phải tử vong",
         "giăng bẫy điện 220V nguy hiểm chết người không cảnh báo, để mặc hậu quả tử vong xảy ra",
         "Điều 123 Bộ luật Hình sự 2015 (Tội giết người) và Khoản 2 Điều 10 Bộ luật Hình sự 2015",
         "Làm {vic} bị điện giật tử vong tại chỗ và gây nguy hiểm đặc biệt cho cộng đồng",
         "Quyền sống, tính mạng của con người được Điều 19 Hiến pháp 2013 và Điều 123 Bộ luật Hình sự 2015 bảo vệ"),
        ("BLHS2015_D134", "BLHS2015", 134, "hành động", "Hình sự",
         "do bực tức tiếng ồn đã cầm gạch ném mạnh từ ban công xuống khu vực sân chung nơi có nhiều người đang đứng, biết rõ có thể trúng người khác nhưng để mặc làm {vic} bị thương tích {inj}%",
         "ném vật cứng nguy hiểm vào khu vực đông người, bỏ mặc hậu quả thương tích {inj}% xảy ra",
         "Điều 134 Bộ luật Hình sự 2015 và Khoản 2 Điều 10 Bộ luật Hình sự 2015",
         "Làm {vic} bị tổn thương cơ thể {inj}% và gây mất an toàn khu dân cư",
         "Sức khỏe, thân thể công dân được Điều 20 Hiến pháp 2013 và Điều 134 Bộ luật Hình sự 2015 bảo hộ"),
        ("BLHS2015_D178", "BLHS2015", 178, "hành động", "Hình sự",
         "tự ý đốt đống phế liệu nhựa sát vách kho chứa hàng gỗ của {vic} khi trời gió lớn, nhận thức rõ lửa có thể cháy lan sang kho nhưng bỏ mặc không dập lửa khiến kho hàng cháy thiệt hại {amt} triệu đồng",
         "đốt lửa sát kho hàng dễ cháy và bỏ mặc đám cháy lan sang làm hư hỏng tài sản {amt} triệu đồng",
         "Điều 178 Bộ luật Hình sự 2015 và Khoản 2 Điều 10 Bộ luật Hình sự 2015",
         "Thiêu rụi tài sản hàng hóa trị giá {amt} triệu đồng của {vic}",
         "Quyền sở hữu tài sản của công dân theo Điều 32 Hiến pháp 2013 và Điều 178 Bộ luật Hình sự 2015"),
        ("ND1442021_D7", "ND1442021", 7, "hành động", "Hành chính",
         "tự ý xả nước thải sinh hoạt và rác thải ra ngõ đi chung trước nhà {vic} để tiện dọn dẹp kho riêng, biết rõ gây mất vệ sinh trật tự công cộng nhưng vẫn chấp nhận để mặc",
         "xả nước thải, rác thải ra lối đi chung gây mất vệ sinh công cộng và để mặc hậu quả",
         "Khoản 2 Điều 7 Nghị định 144/2021/NĐ-CP và Điều 5, Điều 21 Luật Xử lý vi phạm hành chính 2012",
         "Gây ô nhiễm vệ sinh môi trường ngõ phố và cản trở sinh hoạt bình thường của hộ {vic}",
         "Trật tự công cộng và vệ sinh môi trường khu dân cư theo Điều 7 Nghị định 144/2021/NĐ-CP"),
        ("ND1442021_D15", "ND1442021", 15, "hành động", "Hành chính",
         "hàn cắt khung sắt ngay sát chiếc xe đạp điện của {vic} mà không che chắn tia lửa hàn, biết tia lửa có thể làm cháy sém yên xe (thiệt hại 1,5 triệu đồng) nhưng để mặc cho nhanh xong việc",
         "hàn cắt kim loại không che chắn để mặc tia lửa làm hư hại nhẹ tài sản người khác",
         "Điểm a Khoản 2 Điều 15 Nghị định 144/2021/NĐ-CP kết hợp Điều 584, Điều 589 Bộ luật Dân sự 2015",
         "Làm hư hỏng yên và vỏ nhựa xe trị giá 1,5 triệu đồng của {vic}",
         "Quyền sở hữu tài sản và trật tự an toàn khu dân cư theo Điều 15 Nghị định 144/2021/NĐ-CP"),
        ("BLDS2015_D584", "BLDS2015", 584, "không hành động", "Dân sự",
         "nhận giữ hộ lô thiết bị điện tử trị giá {amt} triệu đồng cho {vic} nhưng xếp ở góc kho bị dột mái khi mưa bão kéo đến; dù thấy nước bắt đầu tạt vào nhưng ngại di chuyển nên bỏ mặc làm hỏng thiết bị",
         "không di dời tài sản bảo quản khi thấy mái kho dột nước, bỏ mặc tài sản hư hỏng",
         "Điều 584, Điều 585 và Điều 589 Bộ luật Dân sự 2015",
         "Làm chập hỏng lô thiết bị điện tử gây thiệt hại vật chất {amt} triệu đồng cho {vic}",
         "Quyền sở hữu tài sản và quan hệ nghĩa vụ dân sự theo Điều 158, Điều 584 Bộ luật Dân sự 2015"),
        ("BLLD2019_D125", "BLLD2019", 125, "không hành động", "Kỷ luật",
         "tự ý bỏ vị trí trực vận hành dây chuyền đóng gói liên tục 06 ngày làm việc cộng dồn trong tháng không có lý do chính đáng để đi làm việc riêng, bỏ mặc tiến độ đơn hàng của phân xưởng do {vic} quản lý bị đình trệ",
         "tự ý bỏ việc 06 ngày làm việc trong tháng không lý do chính đáng, để mặc dây chuyền đình trệ",
         "Khoản 4 Điều 125 và Điều 122 Bộ luật Lao động 2019",
         "Làm gián đoạn dây chuyền sản xuất và gây thiệt hại hợp đồng {amt} triệu đồng cho đơn vị của {vic}",
         "Kỷ luật lao động và hoạt động sản xuất ổn định của doanh nghiệp theo Điều 125 Bộ luật Lao động 2019"),
        ("PCTN2018_D7", "PCTN2018", 7, "không hành động", "Kỷ luật",
         "với trách nhiệm người đứng đầu bộ phận đã phát hiện nhân viên dưới quyền nhũng nhiễu công dân {vic} nhưng vì sợ ảnh hưởng thành tích thi đua của đơn vị nên làm ngơ bỏ mặc không ngăn chặn",
         "thiếu trách nhiệm quản lý, biết cấp dưới nhũng nhiễu nhưng bỏ mặc không xử lý",
         "Điều 7 và Điều 8 Luật Phòng, chống tham nhũng 2018",
         "Để hành vi tiêu cực kéo dài gây thiệt hại quyền lợi chính đáng của {vic} và uy tín cơ quan",
         "Trách nhiệm phòng ngừa tham nhũng của người đứng đầu theo Điều 7 Luật Phòng, chống tham nhũng 2018"),
    ],
    "OVERCONFIDENT_NEGLIGENCE": [
        ("BLHS2015_D128", "BLHS2015", 128, "hành động", "Hình sự",
         "khi cưa hạ cây gỗ lớn ven vườn sát lối đi nhận thấy rõ hướng gió tạt về phía đường có người qua lại nhưng quá tự tin vào kỹ thuật chằng dây của mình nên vẫn cho cưa đổ, làm thân cây đập trúng khiến {vic} tử vong",
         "cưa hạ cây lớn sát lối đi khi quá tự tin có thể điều khiển hướng cây đổ",
         "Điều 128 Bộ luật Hình sự 2015 (Tội vô ý làm chết người) và Khoản 1 Điều 11 Bộ luật Hình sự 2015",
         "Làm {vic} tử vong do cây đổ trúng người",
         "Quyền sống, tính mạng của công dân theo Điều 19 Hiến pháp 2013 và Điều 128 Bộ luật Hình sự 2015"),
        ("BLHS2015_D129", "BLHS2015", 129, "hành động", "Hình sự",
         "là kỹ sư chỉ huy thi công thấy hệ thống giàn giáo tầng 3 chưa lắp đủ khóa chéo theo quy chuẩn an toàn nhưng quá tự tin vào kết cấu tạm vẫn chịu lực được nên cho công nhân lên làm việc, dẫn đến sập giàn giáo làm {vic} tử vong",
         "vi phạm quy tắc an toàn xây dựng do quá tự tin giàn giáo tạm không sập",
         "Điều 129 Bộ luật Hình sự 2015 (Tội vô ý làm chết người do vi phạm quy tắc nghề nghiệp) và Khoản 1 Điều 11 Bộ luật Hình sự 2015",
         "Gây tai nạn lao động nghiêm trọng làm {vic} tử vong",
         "Tính mạng con người và quy tắc an toàn nghề nghiệp theo Điều 129 Bộ luật Hình sự 2015"),
        ("BLHS2015_D138", "BLHS2015", 138, "hành động", "Hình sự",
         "khi vận hành thiết bị tời nâng vật liệu tại công trình nhận thấy rõ cáp thép có vết sờn nhưng quá tự tin vào tay nghề điều tiết tải trọng của mình nên vẫn nâng hàng, dẫn đến đứt cáp làm {vic} bị tổn thương cơ thể {high_inj}%",
         "vận hành thiết bị nâng khi cáp mòn do quá tự tin có thể ngăn ngừa sự cố",
         "Điều 138 Bộ luật Hình sự 2015 (Tội vô ý gây thương tích) và Khoản 1 Điều 11 Bộ luật Hình sự 2015",
         "Làm rơi vật liệu gây tổn thương cơ thể {high_inj}% đối với {vic}",
         "Sức khỏe công dân được Điều 20 Hiến pháp 2013 và Điều 138 Bộ luật Hình sự 2015 bảo vệ"),
        ("ND1442021_D7", "ND1442021", 7, "hành động", "Hành chính",
         "dắt chó cảnh cỡ lớn ra công viên nơi {vic} đang đi bộ mà không đeo rọ mõm và không xích giữ vì quá tự tin thú nuôi của mình đã được huấn luyện hiền lành, dẫn đến việc chó lao ra làm xây xát nhẹ cho {vic}",
         "thả rông thú nuôi nơi công cộng không rọ mõm do quá tự tin kiểm soát được vật nuôi",
         "Điểm b Khoản 1 Điều 7 Nghị định 144/2021/NĐ-CP và Điều 584 Bộ luật Dân sự 2015",
         "Gây mất an toàn nơi công cộng và làm {vic} bị xây xát nhẹ dưới mức hình sự",
         "Trật tự an toàn công cộng và sức khỏe người dân theo Điều 7 Nghị định 144/2021/NĐ-CP"),
        ("BLDS2015_D589", "BLDS2015", 589, "hành động", "Dân sự",
         "trong quá trình khoan cải tạo móng nhà liền kề nhận thấy rõ vết rạn nhỏ trên tường tiếp giáp nhà {vic} nhưng quá tự tin vào thanh chống gỗ tạm thời nên tiếp tục thi công, làm nứt sụt mảng tường nhà {vic} gây thiệt hại {amt} triệu đồng",
         "tiếp tục khoan cải tạo khi quá tự tin vào biện pháp chống đỡ tạm thời làm nứt tường nhà liền kề",
         "Điều 584, Điều 585 và Điều 589 Bộ luật Dân sự 2015",
         "Làm nứt hỏng kết cấu tường nhà của {vic} với chi phí sửa chữa {amt} triệu đồng",
         "Quyền sở hữu tài sản hợp pháp của chủ bất động sản liền kề theo Điều 158, Điều 589 Bộ luật Dân sự 2015"),
        ("BLLD2019_D122", "BLLD2019", 122, "không hành động", "Kỷ luật",
         "khi vận hành lò sấy nguyên liệu thấy đồng hồ nhiệt vượt vạch vàng cảnh báo nhưng quá tự tin rằng rơ-le phụ sẽ tự ngắt kịp thời nên không giảm nhiệt theo quy trình nội quy, làm cháy hỏng mẻ hàng trị giá {amt} triệu đồng của phân xưởng do {vic} phụ trách",
         "không giảm nhiệt lò sấy theo quy trình bắt buộc vì quá tự tin vào thiết bị tự ngắt làm hỏng nguyên liệu",
         "Điều 122 và Điều 125 Bộ luật Lao động 2019",
         "Làm cháy hỏng lô nguyên liệu trị giá {amt} triệu đồng của người sử dụng lao động",
         "Nội quy kỷ luật an toàn vận hành và tài sản của doanh nghiệp theo Điều 122 Bộ luật Lao động 2019"),
    ],
    "CARELESS_NEGLIGENCE": [
        ("BLHS2015_D128", "BLHS2015", 128, "hành động", "Hình sự",
         "khi dọn dẹp thanh sắt trên mái nhà tầng 3 đã cẩu thả đẩy thanh sắt trượt qua mép mái mà không quan sát phía dưới ngõ chung, làm thanh sắt rơi trúng đầu khiến {vic} tử vong",
         "cẩu thả đẩy thanh sắt trượt qua mép mái xuống ngõ chung không quan sát gây chết người",
         "Điều 128 Bộ luật Hình sự 2015 (Tội vô ý làm chết người) và Khoản 2 Điều 11 Bộ luật Hình sự 2015",
         "Gây hậu quả làm {vic} tử vong",
         "Quyền sống, tính mạng của công dân theo Điều 19 Hiến pháp 2013 và Điều 128 Bộ luật Hình sự 2015"),
        ("BLHS2015_D129", "BLHS2015", 129, "không hành động", "Hình sự",
         "là nhân viên kỹ thuật trực trạm điện đã lơ là, cẩu thả bỏ sót bước ngắt cầu dao cách ly và treo biển cấm đóng điện theo quy tắc an toàn bắt buộc, dẫn đến đóng điện nhầm làm đồng nghiệp {vic} tử vong",
         "bỏ sót thao tác cách ly an toàn điện bắt buộc do cẩu thả làm chết người",
         "Điều 129 Bộ luật Hình sự 2015 (Tội vô ý làm chết người do vi phạm quy tắc nghề nghiệp) và Khoản 2 Điều 11 Bộ luật Hình sự 2015",
         "Làm {vic} bị điện giật tử vong trong ca làm việc",
         "Tính mạng con người và trật tự quy tắc an toàn nghề nghiệp theo Điều 129 Bộ luật Hình sự 2015"),
        ("BLHS2015_D138", "BLHS2015", 138, "không hành động", "Hình sự",
         "với vai trò kỹ thuật viên vận hành nồi hơi đã lơ là không kiểm tra chốt khóa van xả áp định kỳ theo quy trình bắt buộc, dẫn đến bung nắp van hơi nóng làm {vic} bị bỏng nặng với tỷ lệ tổn thương cơ thể {high_inj}%",
         "không kiểm tra van an toàn định kỳ do cẩu thả gây thương tích {high_inj}%",
         "Điều 138 Bộ luật Hình sự 2015 (Tội vô ý gây thương tích) và Khoản 2 Điều 11 Bộ luật Hình sự 2015",
         "Gây sự cố hơi nóng làm {vic} tổn thương cơ thể {high_inj}%",
         "Sức khỏe con người được Điều 20 Hiến pháp 2013 và Điều 138 Bộ luật Hình sự 2015 bảo vệ"),
        ("ND1442021_D7", "ND1442021", 7, "không hành động", "Hành chính",
         "khi bố trí bình hoa sứ sát mép lan can tầng hai hướng ra ngõ đi chung đã cẩu thả không lắp khung chắn và không chằng giữ an toàn theo quy định, khiến gió thổi rơi làm vỡ gương chiếu hậu xe máy (trị giá 900 nghìn đồng) của {vic}",
         "không lắp khung chắn, không chằng giữ an toàn cho vật dụng trên cao do cẩu thả gây hư hỏng nhỏ",
         "Điều 7 Nghị định 144/2021/NĐ-CP kết hợp Điều 584, Điều 589 Bộ luật Dân sự 2015",
         "Làm vỡ gương xe trị giá 900 nghìn đồng của {vic} và gây mất an toàn lối đi chung",
         "Trật tự an toàn công cộng và tài sản công dân theo Điều 7 Nghị định 144/2021/NĐ-CP"),
        ("BLDS2015_D584", "BLDS2015", 584, "không hành động", "Dân sự",
         "do cẩu thả quên khóa van vòi nước máy giặt trong căn hộ tầng trên trước khi đi công tác xa, khiến nước tràn ngập thấm xuống làm hỏng trần thạch cao và sàn gỗ căn hộ tầng dưới của {vic} trị giá {amt} triệu đồng",
         "quên khóa nguồn cấp nước sinh hoạt do bất cẩn gây ngập hỏng tài sản căn hộ liền kề",
         "Điều 584, Điều 585 và Điều 589 Bộ luật Dân sự 2015",
         "Làm hư hỏng nội thất căn hộ của {vic} với thiệt hại thực tế {amt} triệu đồng",
         "Quyền sở hữu tài sản hợp pháp theo Điều 158, Điều 584, Điều 589 Bộ luật Dân sự 2015"),
        ("BLDS2015_D87", "BLDS2015", 87, "không hành động", "Dân sự",
         "là nhân viên giao nhận đang thực hiện nhiệm vụ vận chuyển cho công ty đã sơ suất không chằng buộc kiện hàng thủy tinh trên xe đẩy nên làm đổ vỡ tủ trưng bày của khách hàng {vic} trị giá {amt} triệu đồng",
         "sơ suất không chằng buộc hàng hóa khi thực hiện nhiệm vụ làm hư hỏng tài sản khách hàng",
         "Điều 87, Điều 584 và Điều 589 Bộ luật Dân sự 2015",
         "Làm vỡ hỏng tủ trưng bày trị giá {amt} triệu đồng của {vic} (phát sinh trách nhiệm bồi thường dân sự theo Điều 87 BLDS 2015)",
         "Quyền tài sản hợp pháp của chủ sở hữu theo Điều 87, Điều 584 Bộ luật Dân sự 2015"),
        ("BLLD2019_D98", "BLLD2019", 98, "không hành động", "Hành chính",
         "với trách nhiệm cán bộ tiền lương của doanh nghiệp đã cẩu thả không đối chiếu bảng chấm công ca đêm và ngày nghỉ lễ nên chi trả thiếu tiền lương làm thêm giờ hợp pháp của người lao động {vic} thấp hơn mức 150% - 300% luật định",
         "thiếu kiểm tra đối chiếu bảng công do cẩu thả dẫn đến trả thiếu tiền lương làm thêm giờ",
         "Điều 98 Bộ luật Lao động 2019",
         "Xâm phạm trực tiếp quyền hưởng tiền lương làm thêm giờ đúng định mức pháp luật của {vic}",
         "Quyền lợi tiền lương hợp pháp của người lao động theo Điều 98 Bộ luật Lao động 2019"),
    ],
}


VPPL_CIRCUMSTANTIAL_STARTS = (
    "do ",
    "khi ",
    "trong quá trình ",
    "trong lúc ",
    "là ",
    "với tư cách ",
    "với vai trò ",
    "với trách nhiệm ",
    "nhiều lần ",
    "thấy ",
    "nhận thấy ",
    "biết rõ ",
    "mặc dù ",
    "dù ",
    "vì ",
    "đã ",
)


def _format_vppl_predicate(phrase: str) -> str:
    """Attach past-aspect marker 'đã' ONLY when phrase starts directly with an action/omission verb, never before 'khi/do/là/với...'."""
    clean_p = phrase.strip()
    if clean_p.lower().startswith(VPPL_CIRCUMSTANTIAL_STARTS):
        return clean_p
    return f"đã {clean_p}"


def generate_situation_vppl_samples(
    target_count: int,
    articles: list[dict],
    rng: random.Random,
    leak_index: AntiLeakageIndex,
    seen_md5: set[str],
    seen_bodies: set[str],
    cite_checker: FastCitationChecker,
    progress_cb,
) -> list[dict]:
    samples: list[dict] = []
    attempt = 0
    last_idx = -1
    retry_offset = 0

    while len(samples) < target_count:
        idx = len(samples)
        if idx != last_idx:
            last_idx = idx
            retry_offset = 0
        else:
            retry_offset += 1
        fault_spec = FAULT_SPECS[idx % 4]  # Exact 1,000 per fault type across 4,000 samples
        fault_code = fault_spec["code"]
        tpl_list = VPPL_TEMPLATES_BY_FAULT[fault_code]
        tpl = tpl_list[(idx // 4 + retry_offset) % len(tpl_list)]
        attempt += 1

        (
            art_id,
            law_code,
            art_num,
            modality,
            branch,
            act_tpl,
            act_short_tpl,
            legal_citation,
            conseq_tpl,
            protected_object,
        ) = tpl

        is_male = (attempt % 2) == 0
        s_surname = SURNAMES[attempt % len(SURNAMES)]
        v_surname = SURNAMES[(attempt * 5 + 3) % len(SURNAMES)]
        s_given = (MALE_GIVEN if is_male else FEMALE_GIVEN)[(attempt * 3 + rng.randint(0, 9)) % len(MALE_GIVEN)]
        v_given = (FEMALE_GIVEN if is_male else MALE_GIVEN)[(attempt * 7 + rng.randint(0, 9)) % len(FEMALE_GIVEN)]
        if s_given == v_given:
            v_given = "Bình" if s_given != "Bình" else "Kiên"

        subj_title = "Anh" if is_male else "Chị"
        vic_title = "chị" if is_male else "anh"
        subj_full = f"{subj_title} {s_surname} {s_given}"
        vic_full = f"{vic_title} {v_surname} {v_given}"
        subj_age = 19 + (attempt % 37)
        loc = LOCATIONS[(attempt * 3 + idx) % len(LOCATIONS)]

        amt = 6 + ((attempt + idx) % 48) * 2  # 6..100 triệu đồng (>= 2tr threshold)
        inj = 12 + ((attempt + idx) % 24) * 2  # 12..58% (>= 11% threshold for Art 134)
        high_inj = 32 + ((attempt + idx) % 24)  # 32..55% (>= 31% threshold for Art 138)

        action_narrative = act_tpl.format(vic=vic_full, amt=amt, inj=inj, high_inj=high_inj)
        act_short = act_short_tpl.format(vic=vic_full, amt=amt, inj=inj, high_inj=high_inj)
        consequence = conseq_tpl.format(vic=vic_full, amt=amt, inj=inj, high_inj=high_inj)

        day_s = (attempt % 27) + 1
        mon_s = ((attempt // 3) % 12) + 1
        yr_s = 2022 + (attempt % 4)

        pred_narrative = _format_vppl_predicate(action_narrative)
        pred_short = _format_vppl_predicate(act_short)

        prompt_openers = [
            f"Tại {loc}, vào ngày {day_s:02d}/{mon_s:02d}/{yr_s}, {subj_full} ({subj_age} tuổi, có năng lực nhận thức và làm chủ hành vi đầy đủ) {pred_narrative}.",
            f"Bài tập tình huống (ngày {day_s:02d}/{mon_s:02d}/{yr_s}): {subj_full} ({subj_age} tuổi, trạng thái tâm thần bình thường), cư trú tại {loc}, {pred_narrative}.",
            f"Tình huống pháp lý: Tháng {mon_s:02d}/{yr_s} tại {loc}, {subj_full} ({subj_age} tuổi, đủ năng lực trách nhiệm pháp lý) {pred_narrative}.",
            f"Đề bài phân tích VPPL: Vào ngày {day_s:02d}/{mon_s:02d}/{yr_s}, tại địa bàn {loc}, {subj_full} ({subj_age} tuổi, nhận thức bình thường) {pred_narrative}.",
        ]
        prompt_asks = [
            f"Hãy xác định hành vi của {subj_full} có phải là vi phạm pháp luật không, phân tích cấu thành 4 mặt của vi phạm pháp luật và chỉ rõ loại trách nhiệm pháp lý.",
            f"Từ dữ kiện nêu trên, anh/chị hãy: (1) Xác định vi phạm pháp luật; (2) Phân tích cấu thành vi phạm pháp luật (tách rõ Về lý trí và Về ý chí); (3) Kết luận loại vi phạm pháp luật.",
            f"Áp dụng kiến thức môn Pháp luật Đại cương theo Barem ĐHBK Đà Nẵng, hãy giải quyết tình huống đối với hành vi của {subj_full}.",
        ]
        query = f"{prompt_openers[attempt % len(prompt_openers)]} {prompt_asks[(attempt // 4) % len(prompt_asks)]}"

        norm_md5 = hashlib.md5(normalize_query_for_hash(query).encode("utf-8")).hexdigest()
        if norm_md5 in seen_md5 or leak_index.check_leakage(query)[0]:
            continue

        reason_text = fault_spec["reason_tpl"].format(subj=subj_full, act_short=act_short)
        will_text = fault_spec["will_tpl"].format(subj=subj_full)

        think_block = (
            "<think>\n"
            f"Phân tích tình huống pháp lý của {subj_full} theo chuẩn Barem 3 phần Điểm 10 ĐHBK Đà Nẵng:\n"
            f"1. Kiểm tra 4 dấu hiệu nhận diện VPPL: Hành vi xác định ở dạng {modality} ({act_short}); tính trái pháp luật ({branch}); yếu tố lỗi ({fault_spec['name']}); năng lực trách nhiệm pháp lý ({subj_age} tuổi, nhận thức bình thường).\n"
            "2. Phân tích cấu thành 4 mặt: Mặt khách quan (hành vi, hậu quả, quan hệ nhân quả, địa điểm); Mặt chủ quan (bắt buộc bóc tách độc lập 'Về lý trí' và 'Về ý chí'); Chủ thể; Mặt khách thể.\n"
            f"3. Đối chiếu căn cứ thực định tại {legal_citation} để kết luận loại vi phạm pháp luật {branch}.\n"
            "</think>\n\n"
        )

        body = (
            "1/ Xác định vi phạm pháp luật:\n"
            f"- Hành vi cụ thể: {subj_full} {pred_short}. Hành vi này được thể hiện dưới dạng thức: {modality} xác định của con người ra thế giới khách quan.\n"
            f"- Hành vi này trái pháp luật: Trái với quy định của pháp luật {branch} (cụ thể quy định tại {legal_citation}).\n"
            f"- Có lỗi của người thực hiện hành vi vi phạm là: Lỗi {fault_spec['name']}. {subj_full} có điều kiện lựa chọn cách xử sự hợp pháp nhưng đã xử sự trái quy tắc pháp luật.\n"
            f"- Do chủ thể có năng lực trách nhiệm pháp lý thực hiện: {subj_full} ({subj_age} tuổi), đã đạt độ tuổi chịu trách nhiệm pháp lý theo luật định, nhận thức và điều khiển hành vi bình thường.\n"
            f"=> Vì vậy, hành vi của {subj_full} hội đủ 4 dấu hiệu bắt buộc và là vi phạm pháp luật.\n\n"
            "2/ Phân tích cấu thành vi phạm pháp luật:\n"
            "* Mặt khách quan:\n"
            f"- Hành vi trái pháp luật: {subj_full} thực hiện hành vi {act_short} (dạng thức {modality}).\n"
            f"- Hậu quả nguy hiểm cho xã hội: {consequence}.\n"
            f"- Mối quan hệ nhân quả trực tiếp: Hành vi trái pháp luật của {subj_full} xảy ra trước và là nguyên nhân trực tiếp làm phát sinh hậu quả thiệt hại nêu trên.\n"
            f"- Địa điểm và hoàn cảnh thực hiện: Xảy ra tại {loc}.\n\n"
            "* Mặt chủ quan:\n"
            f"- Lỗi: {fault_spec['name']} (đối chiếu tiêu chuẩn phân định tại {fault_spec['statute_fault']}).\n"
            f"  + Về lý trí: {reason_text}\n"
            f"  + Về ý chí: {will_text}\n"
            f"- Động cơ: {fault_spec['motive_tpl']}\n"
            f"- Mục đích: {fault_spec['purpose_tpl']}\n\n"
            "* Chủ thể vi phạm:\n"
            f"- Cá nhân thực hiện là {subj_full} ({subj_age} tuổi), có đầy đủ năng lực pháp luật và năng lực hành vi, không thuộc tình trạng mất khả năng nhận thức, đủ tư cách chủ thể chịu trách nhiệm pháp lý.\n\n"
            "* Mặt khách thể:\n"
            f"- Hành vi của {subj_full} đã trực tiếp xâm hại đến: {protected_object}.\n\n"
            "3/ Xác định loại vi phạm pháp luật:\n"
            f"- Kết luận loại vi phạm: Vi phạm pháp luật {branch} (phát sinh trách nhiệm pháp lý {branch.lower()} tương ứng, đồng thời khắc phục/bồi thường thiệt hại nếu có).\n"
            f"- Căn cứ pháp lý áp dụng: {legal_citation}."
        )

        body_key = body.strip()
        if body_key in seen_bodies:
            continue
        full_output = think_block + body
        if not cite_checker.is_clean(full_output):
            continue

        seen_md5.add(norm_md5)
        seen_bodies.add(body_key)
        sid = f"DUT_15K_VP_{len(samples) + 1:05d}"
        samples.append({
            "sample_id": sid,
            "archetype": "SITUATION_VPPL",
            "intent_code": "SITUATION_VPPL",
            "instruction": _instruction_for("SITUATION_VPPL"),
            "input": query,
            "output": full_output,
            "metadata": {
                "source_type": "CORPUS_SUBSTANTIVE_VPPL_VERIFIED",
                "article_id": art_id,
                "law_code": law_code,
                "article_number": art_num,
                "fault_type": fault_spec["name"],
                "modality": modality,
                "branch": branch,
            },
        })
        progress_cb(1)

    return samples


# ==============================================================================
# 3. CRIMINAL_AGE GENERATOR (2,500 SAMPLES — VERIFIED VIA CRIMINAL_AGE_SOLVER)
# ==============================================================================

CRIMINAL_AGE_OFFENSES = [
    (123, True, "Tội phạm đặc biệt nghiêm trọng", "khung hình phạt trên 15 năm tù đến chung thân (tội đặc biệt nghiêm trọng)", "dùng dao nhọn tấn công tước đoạt tính mạng người khác"),
    (168, True, "Tội phạm rất nghiêm trọng", "khung hình phạt từ 07 năm đến 15 năm tù (tội rất nghiêm trọng)", "dùng hung khí nguy hiểm uy hiếp người đi đường để cướp xe mô tô"),
    (168, True, "Tội phạm đặc biệt nghiêm trọng", "gây thương tích nặng với mức phạt trên 15 năm tù (tội đặc biệt nghiêm trọng)", "cầm đầu nhóm dùng vũ lực cướp tài sản trị giá 600 triệu đồng"),
    (134, True, "Tội phạm ít nghiêm trọng", "thuộc khung phạt tối đa đến 03 năm tù (tội ít nghiêm trọng)", "dùng gậy đánh bạn học gây thương tích 12%"),
    (134, True, "Tội phạm nghiêm trọng", "thuộc khung phạt từ 03 năm đến 07 năm tù (tội nghiêm trọng)", "cố ý gây thương tích dẫn đến tỷ lệ tổn thương cơ thể 35%"),
    (134, True, "Tội phạm rất nghiêm trọng", "thuộc khung phạt từ 07 năm đến 15 năm tù (tội rất nghiêm trọng)", "dùng axit nguy hiểm gây thương tích nặng 65% cho nạn nhân"),
    (141, True, "Tội phạm rất nghiêm trọng", "thuộc trường hợp tội rất nghiêm trọng (từ 07 năm đến 15 năm tù)", "dùng vũ lực thực hiện hành vi hiếp dâm nạn nhân"),
    (169, True, "Tội phạm rất nghiêm trọng", "thuộc khung hình phạt từ 07 năm đến 15 năm tù (tội rất nghiêm trọng)", "bắt cóc con tin nhằm chiếm đoạt số tiền 150 triệu đồng"),
    (170, True, "Tội phạm nghiêm trọng", "thuộc khung hình phạt từ 03 năm đến 07 năm tù (tội nghiêm trọng)", "đe dọa dùng vũ lực nhằm cưỡng đoạt 20 triệu đồng"),
    (170, True, "Tội phạm rất nghiêm trọng", "thuộc khung hình phạt từ 07 năm đến 15 năm tù (tội rất nghiêm trọng)", "cưỡng đoạt tài sản trị giá 250 triệu đồng của tiểu thương"),
    (171, True, "Tội phạm nghiêm trọng", "thuộc khung hình phạt từ 03 năm đến 07 năm tù (tội nghiêm trọng)", "điều khiển xe máy cướp giật dây chuyền vàng trị giá 18 triệu đồng"),
    (171, True, "Tội phạm rất nghiêm trọng", "dùng thủ đoạn nguy hiểm thuộc loại tội rất nghiêm trọng (07 năm đến 15 năm tù)", "phóng xe tốc độ cao cướp giật túi xách làm nạn nhân ngã chấn thương sọ não"),
    (173, True, "Tội phạm ít nghiêm trọng", "thuộc Khoản 1 với mức phạt đến 03 năm tù (tội ít nghiêm trọng)", "lén lút lấy trộm chiếc xe máy điện trị giá 14 triệu đồng"),
    (173, True, "Tội phạm nghiêm trọng", "thuộc Khoản 2 với mức phạt từ 03 năm đến 07 năm tù (tội nghiêm trọng)", "đột nhập cửa hàng trộm cắp tài sản trị giá 85 triệu đồng"),
    (173, True, "Tội phạm rất nghiêm trọng", "chiếm đoạt tài sản trên 500 triệu đồng thuộc loại tội rất nghiêm trọng", "phá két sắt trộm cắp vàng và ngoại tệ tổng trị giá 650 triệu đồng"),
    (174, True, "Tội phạm ít nghiêm trọng", "thuộc khung hình phạt đến 03 năm tù (tội ít nghiêm trọng)", "dùng tài khoản mạng xã hội ảo lừa đảo chiếm đoạt 8 triệu đồng"),
    (174, True, "Tội phạm rất nghiêm trọng", "chiếm đoạt số tiền lớn thuộc loại tội rất nghiêm trọng (07 năm đến 15 năm tù)", "giả danh nhân viên ngân hàng lừa đảo chiếm đoạt 550 triệu đồng"),
    (178, True, "Tội phạm ít nghiêm trọng", "thuộc Khoản 1 với mức phạt tối đa đến 03 năm tù (tội ít nghiêm trọng)", "cố ý dùng gạch đập vỡ kính xe ô tô gây thiệt hại 9 triệu đồng"),
    (178, True, "Tội phạm rất nghiêm trọng", "hủy hoại tài sản lớn thuộc loại tội rất nghiêm trọng (07 năm đến 15 năm tù)", "đốt kho hàng hóa gây thiệt hại tài sản trị giá 700 triệu đồng"),
    (249, True, "Tội phạm nghiêm trọng", "thuộc khung phạt từ 03 năm đến 07 năm tù (tội nghiêm trọng)", "tàng trữ trái phép 2 gam chất ma túy tổng hợp"),
    (251, True, "Tội phạm rất nghiêm trọng", "thuộc khung phạt từ 07 năm đến 15 năm tù (tội rất nghiêm trọng)", "mua bán trái phép chất ma túy nhiều lần cho người nghiện"),
    # Out-of-catalog offenses in law_corpus.db (crucial exam traps for ages 14..<16)
    (128, False, "Tội phạm nghiêm trọng", "thuộc khung hình phạt đến 05 năm tù (tội nghiêm trọng)", "do vô ý làm rơi vật nặng từ giàn giáo gây hậu quả chết người"),
    (138, False, "Tội phạm ít nghiêm trọng", "thuộc khung cải tạo không giam giữ hoặc phạt tù dưới 03 năm (tội ít nghiêm trọng)", "vô ý gây thương tích làm người khác tổn thương cơ thể 42%"),
    (155, False, "Tội phạm ít nghiêm trọng", "thuộc khung phạt đến 03 năm (tội ít nghiêm trọng)", "xúc phạm nghiêm trọng nhân phẩm, danh dự người khác trên không gian mạng"),
    (156, False, "Tội phạm nghiêm trọng", "thuộc khung phạt từ 03 năm đến 07 năm tù (tội nghiêm trọng)", "bịa đặt vu khống người khác phạm tội nghiêm trọng trước cơ quan chức năng"),
    (256, False, "Tội phạm rất nghiêm trọng", "thuộc Khoản 2 với mức phạt từ 07 năm đến 15 năm tù (tội rất nghiêm trọng)", "chứa chấp nhiều người sử dụng trái phép chất ma túy tại nhà trọ"),
    (330, False, "Tội phạm nghiêm trọng", "thuộc khung phạt từ 03 năm đến 07 năm tù (tội nghiêm trọng)", "dùng vũ lực chống người đang thi hành công vụ"),
]


def generate_criminal_age_samples(
    target_count: int,
    rng: random.Random,
    leak_index: AntiLeakageIndex,
    seen_md5: set[str],
    seen_bodies: set[str],
    cite_checker: FastCitationChecker,
    progress_cb,
) -> list[dict]:
    samples: list[dict] = []
    attempt = 0

    while len(samples) < target_count:
        attempt += 1
        offense = CRIMINAL_AGE_OFFENSES[attempt % len(CRIMINAL_AGE_OFFENSES)]
        art_num, in_cat, expected_sev, penalty_hint, act_desc = offense

        band = attempt % 6
        dob_year = 2005 + ((attempt * 7 + rng.randint(0, 3)) % 7)
        dob_month = ((attempt * 5 + rng.randint(0, 11)) % 12) + 1
        dob_day = ((attempt * 11 + rng.randint(0, 27)) % 28) + 1
        dob = date(dob_year, dob_month, dob_day)

        if band == 0:
            if attempt % 3 == 0:
                crime_dt = date(dob_year + 14, dob_month, dob_day) - timedelta(days=1)
            else:
                crime_dt = dob + timedelta(days=365 * 12 + 40 + (attempt % 600))
                if (crime_dt.year - dob.year - ((crime_dt.month, crime_dt.day) < (dob.month, dob.day))) >= 14:
                    crime_dt = date(dob_year + 13, dob_month, dob_day)
        elif band in (1, 2, 3):
            if attempt % 7 == 0:
                crime_dt = date(dob_year + 14, dob_month, dob_day)
            elif attempt % 11 == 0:
                crime_dt = date(dob_year + 16, dob_month, dob_day) - timedelta(days=1)
            else:
                offset_days = 10 + ((attempt * 19) % 700)
                crime_dt = date(dob_year + 14, dob_month, dob_day) + timedelta(days=offset_days)
                if crime_dt >= date(dob_year + 16, dob_month, dob_day):
                    crime_dt = date(dob_year + 15, dob_month, dob_day)
        else:
            if attempt % 5 == 0:
                crime_dt = date(dob_year + 16, dob_month, dob_day)
            else:
                crime_dt = date(dob_year + 16, dob_month, dob_day) + timedelta(days=(attempt * 23) % 1000)

        surname = SURNAMES[attempt % len(SURNAMES)]
        is_male = (attempt % 2) == 0
        mid = "Văn" if is_male else "Thị"
        given = (MALE_GIVEN if is_male else FEMALE_GIVEN)[(attempt * 5 + rng.randint(0, 9)) % len(MALE_GIVEN)]
        full_name = f"{surname} {mid} {given}"
        loc = LOCATIONS[(attempt * 2) % len(LOCATIONS)]

        dob_str = dob.strftime("%d/%m/%Y")
        crime_str = crime_dt.strftime("%d/%m/%Y")

        templates = [
            f"{full_name} sinh ngày {dob_str}, trú tại {loc}. Vào ngày {crime_str}, {given} đã thực hiện hành vi {act_desc} theo Điều {art_num} Bộ luật Hình sự 2015, {penalty_hint}. Hỏi {full_name} có phải chịu trách nhiệm hình sự về hành vi này không? Phân tích rõ căn cứ pháp lý.",
            f"Tình huống: Đối tượng {full_name} (sinh ngày {dob_str}) tại địa bàn {loc} đã gây án ngày {crime_str} với hành vi {act_desc} (quy định tại Điều {art_num} Bộ luật Hình sự 2015 — {penalty_hint}). Hãy đối chiếu Điều 9 và Điều 12 Bộ luật Hình sự 2015 để xác định trách nhiệm hình sự của {given}.",
            f"Đề bài: {full_name} có ngày sinh trên giấy khai sinh là {dob_str}. Ngày {crime_str}, tại {loc}, {given} phạm tội theo Điều {art_num} Bộ luật Hình sự 2015 ({act_desc}, {penalty_hint}). Anh/chị hãy xác định độ tuổi chính xác và kết luận {given} có phải chịu trách nhiệm hình sự hay không.",
        ]
        query = templates[attempt % len(templates)]

        norm_md5 = hashlib.md5(normalize_query_for_hash(query).encode("utf-8")).hexdigest()
        if norm_md5 in seen_md5 or leak_index.check_leakage(query)[0]:
            continue

        gt_years = crime_dt.year - dob.year - ((crime_dt.month, crime_dt.day) < (dob.month, dob.day))
        is_sev_gt = expected_sev in ("Tội phạm rất nghiêm trọng", "Tội phạm đặc biệt nghiêm trọng")
        if gt_years < 14:
            expected_liable = False
        elif 14 <= gt_years < 16:
            expected_liable = bool(is_sev_gt and in_cat)
        else:
            expected_liable = True

        res = criminal_age_solver.solve(query)
        if (
            res.age_years != gt_years
            or res.is_liable != expected_liable
            or res.severity != expected_sev
            or f"Chủ thể thực hiện hành vi: {full_name}" not in res.solution_text
        ):
            continue

        think_block = (
            "<think>\n"
            f"Phân tích bài toán xác định tuổi chịu trách nhiệm hình sự của {full_name} theo Barem 3 bước ĐHBK Đà Nẵng:\n"
            f"1. Tính tuổi tròn chính xác đến ngày phạm tội: Sinh ngày {dob_str}, thực hiện hành vi ngày {crime_str} => {res.age_str}.\n"
            f"2. Phân loại tội phạm theo Điều 9 BLHS 2015: Hành vi thuộc Điều {art_num} BLHS 2015 có tính chất là {expected_sev}.\n"
            f"3. Đối chiếu Điều 12 BLHS 2015 (sửa đổi, bổ sung 2017): Kiểm tra ngưỡng tuổi (<14, từ đủ 14 đến dưới 16 kèm danh mục Khoản 2 Điều 12, hoặc >=16) => Kết luận: {res.conclusion}.\n"
            "</think>\n\n"
        )
        body_key = res.solution_text.strip()
        if body_key in seen_bodies:
            continue
        full_output = think_block + res.solution_text
        if not cite_checker.is_clean(full_output):
            continue

        seen_md5.add(norm_md5)
        seen_bodies.add(body_key)
        sid = f"DUT_15K_CA_{len(samples) + 1:05d}"
        samples.append({
            "sample_id": sid,
            "archetype": "CRIMINAL_AGE",
            "intent_code": "CRIMINAL_AGE",
            "instruction": _instruction_for("CRIMINAL_AGE"),
            "input": query,
            "output": full_output,
            "metadata": {
                "source_type": "COMBINATORIAL_CRIMINAL_AGE_VERIFIED",
                "article_id": f"BLHS2015_D{art_num}",
                "dob": dob_str,
                "crime_date": crime_str,
                "age_years": res.age_years,
                "article_number": art_num,
                "severity": res.severity,
                "is_liable": res.is_liable,
            },
        })
        progress_cb(1)

    return samples


# ==============================================================================
# 4. TRUE_FALSE GENERATOR (3,000 SAMPLES — ZERO TRUNCATION, ZERO HASH-SALTING)
# ==============================================================================

def _build_applied_tf_item(rng: random.Random, idx: int, want_true: bool) -> tuple[str, str, str, str, dict]:
    """
    Generate genuinely distinct applied legal micro-statement True/False items across 16 statutory families.
    Every branch grounds claim, explanation, and counter-example in the specific subject, numeric threshold, and locality
    so zero static duplicate answers are ever emitted.
    """
    male_p = f"anh {SURNAMES[(idx * 3 + rng.randint(0, 17)) % len(SURNAMES)]} Văn {MALE_GIVEN[(idx * 5 + rng.randint(0, 39)) % len(MALE_GIVEN)]}"
    female_p = f"chị {SURNAMES[(idx * 7 + rng.randint(0, 17)) % len(SURNAMES)]} Thị {FEMALE_GIVEN[(idx * 11 + rng.randint(0, 39)) % len(FEMALE_GIVEN)]}"
    loc = LOCATIONS[(idx * 3 + rng.randint(0, 35)) % len(LOCATIONS)]
    fam = idx % 16

    if fam == 0:
        # Marriage age (Điểm a Khoản 1 Điều 8 Luật HNGĐ 2014: nam >= 20, nữ >= 18)
        if want_true:
            m_age = 20 + (idx % 14)
            f_age = 18 + ((idx // 3) % 12)
            claim = (
                f"Tại {loc}, {male_p} (nam, vừa tròn {m_age} tuổi) và {female_p} (nữ, vừa tròn {f_age} tuổi) "
                "hoàn toàn tự nguyện đăng ký kết hôn thì đáp ứng đúng điều kiện về độ tuổi kết hôn theo Luật Hôn nhân và Gia đình 2014"
            )
            expl = (
                f"Theo Điểm a Khoản 1 Điều 8 Luật Hôn nhân và Gia đình 2014, điều kiện độ tuổi kết hôn là nam từ đủ 20 tuổi trở lên, nữ từ đủ 18 tuổi trở lên. "
                f"Tại {loc}, {male_p} đã tròn {m_age} tuổi (>= 20) và {female_p} đã tròn {f_age} tuổi (>= 18) nên cả hai thỏa mãn điều kiện độ tuổi kết hôn."
            )
            counter = (
                f"Ngược lại, nếu tại thời điểm nộp hồ sơ ở {loc}, {male_p} mới 19 tuổi hoặc {female_p} mới 17 tuổi (chưa đủ tuổi tròn) thì sẽ vi phạm Điểm a Khoản 1 Điều 8 Luật Hôn nhân và Gia đình 2014."
            )
        else:
            m_age = rng.choice([18, 19]) if (idx % 2 == 0) else (21 + (idx % 6))
            f_age = (18 + (idx % 5)) if m_age < 20 else rng.choice([16, 17])
            claim = (
                f"Tại {loc}, {male_p} (nam, mới tròn {m_age} tuổi) và {female_p} (nữ, mới tròn {f_age} tuổi) "
                "nếu hai bên hoàn toàn tự nguyện thì đã đủ điều kiện độ tuổi để đăng ký kết hôn hợp pháp"
            )
            expl = (
                f"Theo Điểm a Khoản 1 Điều 8 Luật Hôn nhân và Gia đình 2014, nam phải từ đủ 20 tuổi trở lên, nữ phải từ đủ 18 tuổi trở lên. "
                f"Trường hợp của {male_p} ({m_age} tuổi) và {female_p} ({f_age} tuổi) tại {loc} có ít nhất một bên chưa đủ tuổi tròn luật định nên không đủ điều kiện kết hôn."
            )
            counter = f"Tại {loc}, phải chờ đến khi {male_p} đạt từ đủ 20 tuổi trở lên và {female_p} đạt từ đủ 18 tuổi trở lên mới được cơ quan hộ tịch đăng ký kết hôn hợp pháp theo Điều 8 Luật Hôn nhân và Gia đình 2014."
        return claim, "Điểm a Khoản 1 Điều 8 Luật Hôn nhân và Gia đình 2014.", expl, counter, {"source_type": "APPLIED_TF_HNGD_AGE", "article_id": "HNGD2014_D8", "is_true": want_true}

    if fam == 1:
        # Probation wage (Điều 26 Bộ luật Lao động 2019: >= 85%)
        base_sal = 10 + (idx % 25)
        if want_true:
            pct = 85 + (idx % 15)
            claim = (
                f"Doanh nghiệp tại {loc} ký thỏa thuận thử việc với {male_p} (mức lương chính thức {base_sal} triệu đồng/tháng) "
                f"và trả tiền lương thử việc bằng {pct}% mức lương công việc đó là phù hợp quy định pháp luật lao động"
            )
            expl = (
                f"Theo Điều 26 Bộ luật Lao động 2019, tiền lương trong thời gian thử việc do hai bên thỏa thuận nhưng ít nhất phải bằng 85% mức lương của công việc đó. "
                f"Việc doanh nghiệp tại {loc} trả cho {male_p} mức {pct}% trên nền lương {base_sal} triệu đồng (>= 85%) là hoàn toàn hợp pháp."
            )
            counter = f"Nếu doanh nghiệp tại {loc} chỉ trả cho {male_p} dưới 85% mức lương {base_sal} triệu đồng (ví dụ 75%) thì thỏa thuận đó mới vi phạm Điều 26 Bộ luật Lao động 2019."
        else:
            pct = 60 + (idx % 25)
            claim = (
                f"Doanh nghiệp tại {loc} được phép thỏa thuận trả cho {female_p} mức tiền lương thử việc bằng {pct}% "
                f"mức lương chính thức ({base_sal} triệu đồng/tháng) nếu {female_p} tự nguyện ký xác nhận"
            )
            expl = (
                f"Theo Điều 26 Bộ luật Lao động 2019, pháp luật ấn định mức sàn bắt buộc: tiền lương thử việc ít nhất phải bằng 85% mức lương của công việc đó. "
                f"Mức {pct}% áp dụng cho {female_p} tại {loc} thấp hơn ngưỡng 85% của mức lương {base_sal} triệu đồng nên trái pháp luật dù có chữ ký đồng ý."
            )
            counter = f"Đối với vị trí có lương chính thức {base_sal} triệu đồng/tháng của {female_p}, doanh nghiệp tại {loc} bắt buộc phải trả lương thử việc tối thiểu từ 85% trở lên theo Điều 26 Bộ luật Lao động 2019."
        return claim, "Điều 26 Bộ luật Lao động 2019.", expl, counter, {"source_type": "APPLIED_TF_BLLD_WAGE", "article_id": "BLLD2019_D26", "is_true": want_true}

    if fam == 2:
        # Civil loan interest cap (Khoản 1 Điều 468 BLDS 2015: <= 20%/năm)
        loan_mil = 40 + (idx % 45) * 10
        if want_true:
            rate = 10 + (idx % 11)
            claim = (
                f"Hợp đồng vay tài sản xác lập tại {loc} giữa {male_p} và {female_p} với số tiền {loan_mil} triệu đồng, "
                f"lãi suất thỏa thuận {rate}%/năm là nằm trong giới hạn trần lãi suất hợp pháp của Bộ luật Dân sự 2015"
            )
            expl = (
                f"Theo Khoản 1 Điều 468 Bộ luật Dân sự 2015, lãi suất vay theo thỏa thuận không được vượt quá 20%/năm của khoản tiền vay. "
                f"Khoản vay {loan_mil} triệu đồng giữa {male_p} và {female_p} tại {loc} ấn định mức lãi {rate}%/năm (<= 20%/năm) nên có hiệu lực pháp luật."
            )
            counter = f"Nếu đối với khoản vay {loan_mil} triệu đồng tại {loc}, {male_p} và {female_p} thỏa thuận mức lãi 30%/năm thì phần vượt quá 20%/năm sẽ bị vô hiệu theo Khoản 1 Điều 468 Bộ luật Dân sự 2015."
        else:
            rate = 22 + (idx % 24)
            claim = (
                f"Trong giao dịch vay {loan_mil} triệu đồng tại {loc}, {male_p} và {female_p} tự nguyện thỏa thuận mức lãi suất {rate}%/năm "
                "thì toàn bộ mức lãi suất này đều có hiệu lực pháp luật bắt buộc thực hiện"
            )
            expl = (
                f"Theo Khoản 1 Điều 468 Bộ luật Dân sự 2015, lãi suất vay theo thỏa thuận không được vượt quá 20%/năm của khoản tiền vay; "
                f"trong giao dịch {loan_mil} triệu đồng giữa {male_p} và {female_p} tại {loc}, phần lãi suất vượt trên 20%/năm của mức {rate}%/năm không có hiệu lực pháp luật."
            )
            counter = f"Đối với hợp đồng vay dân sự {loan_mil} triệu đồng giữa {male_p} và {female_p} tại {loc}, pháp luật chỉ bảo hộ phần lãi suất tối đa đến 20%/năm theo Điều 468 Bộ luật Dân sự 2015."
        return claim, "Khoản 1 Điều 468 Bộ luật Dân sự 2015.", expl, counter, {"source_type": "APPLIED_TF_BLDS_INTEREST", "article_id": "BLDS2015_D468", "is_true": want_true}

    if fam == 3:
        # Administrative liability age & fault (Điều 5 Luật XLVPHC 2012)
        fine_k = 300 + (idx % 12) * 100
        if want_true:
            age_v = 16 + (idx % 15)
            claim = (
                f"Tại {loc}, {male_p} (đã đủ {age_v} tuổi, nhận thức bình thường) thực hiện hành vi vi phạm hành chính do lỗi vô ý (mức phạt {fine_k} nghìn đồng) "
                "thì vẫn thuộc đối tượng bị xử phạt vi phạm hành chính theo Luật Xử lý vi phạm hành chính 2012"
            )
            expl = (
                f"Theo Điểm a Khoản 1 Điều 5 Luật Xử lý vi phạm hành chính 2012, người từ đủ 16 tuổi trở lên bị xử phạt vi phạm hành chính về mọi vi phạm hành chính (kể cả lỗi cố ý và vô ý). "
                f"Tại {loc}, {male_p} đã tròn {age_v} tuổi (>= 16) nên vẫn bị xử phạt đối với vi phạm hành chính mức {fine_k} nghìn đồng do lỗi vô ý."
            )
            counter = f"Nếu tại {loc} người thực hiện vi phạm hành chính vô ý (mức {fine_k} nghìn đồng) mới 15 tuổi (dưới 16 tuổi) thì sẽ không bị xử phạt theo Điểm a Khoản 1 Điều 5 Luật Xử lý vi phạm hành chính 2012."
        else:
            age_v = 14 + (idx % 2)
            claim = (
                f"Tại {loc}, {female_p} (mới tròn {age_v} tuổi) thực hiện hành vi vi phạm hành chính do lỗi vô ý "
                f"thì vẫn bị ra quyết định phạt tiền {fine_k} nghìn đồng như người đã thành niên"
            )
            expl = (
                f"Theo Điểm a Khoản 1 Điều 5 Luật Xử lý vi phạm hành chính 2012, người từ đủ 14 tuổi đến dưới 16 tuổi chỉ bị xử phạt về vi phạm hành chính do CỐ Ý; "
                f"vì {female_p} ({age_v} tuổi, tại {loc}) thực hiện hành vi do lỗi vô ý nên không thuộc đối tượng bị phạt tiền {fine_k} nghìn đồng."
            )
            counter = f"Tại {loc}, chỉ khi {female_p} từ đủ 16 tuổi trở lên (hoặc đủ {age_v} tuổi nhưng vi phạm do lỗi cố ý) mới thuộc diện xử phạt vi phạm hành chính theo Điều 5 Luật Xử lý vi phạm hành chính 2012."
        return claim, "Điểm a Khoản 1 Điều 5 Luật Xử lý vi phạm hành chính 2012.", expl, counter, {"source_type": "APPLIED_TF_XLVPHC_AGE", "article_id": "XLVPHC2012_D5", "is_true": want_true}

    if fam == 4:
        # Probation duration (Điều 25 Bộ luật Lao động 2019: <=60 ngày cao đẳng trở lên)
        if want_true:
            days = 25 + (idx % 36)
            claim = (
                f"Công ty công nghệ tại {loc} thỏa thuận thời gian thử việc {days} ngày đối với {female_p} ở vị trí kỹ sư phần mềm yêu cầu trình độ đại học "
                "là không vượt quá thời gian thử việc tối đa của Bộ luật Lao động 2019"
            )
            expl = (
                f"Theo Khoản 2 Điều 25 Bộ luật Lao động 2019, thời gian thử việc không quá 60 ngày đối với công việc cần trình độ chuyên môn, kỹ thuật từ cao đẳng trở lên. "
                f"Mức thử việc {days} ngày áp dụng cho {female_p} tại {loc} nằm trong trần 60 ngày nên đúng quy định."
            )
            counter = f"Nếu công ty tại {loc} áp đặt thời gian thử việc 75 ngày đối với vị trí kỹ sư đại học của {female_p} thì mới vượt trần Khoản 2 Điều 25 Bộ luật Lao động 2019."
        else:
            days = 62 + (idx % 38)
            claim = (
                f"Doanh nghiệp tại {loc} có quyền yêu cầu nhân viên mới {male_p} (vị trí chuyên viên kỹ thuật trình độ đại học, không phải người quản lý doanh nghiệp) "
                f"thử việc trong {days} ngày để kiểm tra năng lực"
            )
            expl = (
                f"Theo Khoản 2 Điều 25 Bộ luật Lao động 2019, đối với vị trí cần trình độ từ cao đẳng trở lên, thời gian thử việc tối đa không quá 60 ngày và chỉ thử việc một lần. "
                f"Việc doanh nghiệp tại {loc} yêu cầu {male_p} thử việc {days} ngày (> 60 ngày) là trái pháp luật."
            )
            counter = f"Doanh nghiệp tại {loc} chỉ được thỏa thuận thời gian thử việc tối đa 60 ngày trở xuống đối với vị trí chuyên viên đại học của {male_p} theo Khoản 2 Điều 25 Bộ luật Lao động 2019."
        return claim, "Khoản 2 Điều 25 Bộ luật Lao động 2019.", expl, counter, {"source_type": "APPLIED_TF_BLLD_PROBATION", "article_id": "BLLD2019_D25", "is_true": want_true}

    if fam == 5:
        # Forced heirship Art. 644 BLDS 2015
        adult_age = 19 + (idx % 20)
        estate_bil = 2 + (idx % 9)
        if want_true:
            claim = (
                f"Tại {loc}, người để lại khối di sản {estate_bil} tỷ đồng lập di chúc cho bạn thân hưởng toàn bộ; người con đẻ là {male_p} ({adult_age} tuổi, bị bại liệt mất khả năng lao động) "
                "vẫn được bảo đảm hưởng phần di sản bằng hai phần ba (2/3) suất của một người thừa kế theo pháp luật"
            )
            expl = (
                f"Theo Điểm b Khoản 1 Điều 644 Bộ luật Dân sự 2015, con đã thành niên mà không có khả năng lao động thuộc diện người thừa kế không phụ thuộc vào nội dung của di chúc. "
                f"Do đó trong khối di sản {estate_bil} tỷ đồng tại {loc}, {male_p} ({adult_age} tuổi, mất khả năng lao động) vẫn được hưởng 2/3 một suất thừa kế theo pháp luật."
            )
            counter = f"Nếu trong vụ việc chia di sản {estate_bil} tỷ đồng tại {loc}, {male_p} ({adult_age} tuổi) có khả năng lao động bình thường thì mới không thuộc diện bảo vệ của Điều 644 Bộ luật Dân sự 2015."
        else:
            claim = (
                f"Tại {loc}, khi người cha lập di chúc hợp pháp hiến khối di sản {estate_bil} tỷ đồng cho quỹ từ thiện, người con đã thành niên {female_p} ({adult_age} tuổi, có khả năng lao động bình thường) "
                "vẫn đương nhiên được trích hưởng 2/3 một suất thừa kế theo Điều 644 Bộ luật Dân sự 2015"
            )
            expl = (
                f"Theo Khoản 1 Điều 644 Bộ luật Dân sự 2015, con đã thành niên chỉ được hưởng suất bắt buộc 2/3 khi KHÔNG có khả năng lao động. "
                f"Đối với khối di sản {estate_bil} tỷ đồng tại {loc}, vì {female_p} ({adult_age} tuổi) hoàn toàn có khả năng lao động nên không thuộc diện bảo vệ tại Điều 644."
            )
            counter = f"Tại {loc}, {female_p} ({adult_age} tuổi) chỉ được hưởng kỷ phần bắt buộc 2/3 từ khối di sản {estate_bil} tỷ đồng nếu thuộc trường hợp mất khả năng lao động theo Điểm b Khoản 1 Điều 644 Bộ luật Dân sự 2015."
        return claim, "Khoản 1 Điều 644 Bộ luật Dân sự 2015.", expl, counter, {"source_type": "APPLIED_TF_BLDS_644", "article_id": "BLDS2015_D644", "is_true": want_true}

    if fam == 6:
        # Husband's divorce restriction (Khoản 3 Điều 51 Luật HNGĐ 2014: con < 12 tháng tuổi)
        baby_m = 1 + (idx % 11)
        if want_true:
            claim = (
                f"Tại {loc}, người chồng là {male_p} không có quyền yêu cầu Tòa án giải quyết ly hôn trong thời điểm người vợ là {female_p} "
                f"đang trực tiếp nuôi con nhỏ mới {baby_m} tháng tuổi"
            )
            expl = (
                f"Theo Khoản 3 Điều 51 Luật Hôn nhân và Gia đình 2014, chồng không có quyền yêu cầu ly hôn khi vợ đang có thai, sinh con hoặc đang nuôi con dưới 12 tháng tuổi. "
                f"Tại {loc}, vì con chung của {male_p} và {female_p} mới {baby_m} tháng tuổi (< 12 tháng) nên {male_p} bị hạn chế quyền yêu cầu ly hôn."
            )
            counter = f"Tuy nhiên tại {loc}, hạn chế theo Khoản 3 Điều 51 chỉ áp dụng đối với {male_p} (người chồng), còn {female_p} (người vợ đang nuôi con {baby_m} tháng tuổi) vẫn có quyền nộp đơn ly hôn."
        else:
            claim = (
                f"Theo Luật Hôn nhân và Gia đình 2014, khi người vợ {female_p} tại {loc} đang nuôi con {baby_m} tháng tuổi thì cả vợ lẫn chồng ({male_p}) "
                "đều tuyệt đối bị cấm nộp đơn yêu cầu Tòa án giải quyết ly hôn"
            )
            expl = (
                f"Theo Khoản 1 và Khoản 3 Điều 51 Luật Hôn nhân và Gia đình 2014, pháp luật chỉ hạn chế quyền yêu cầu ly hôn của người chồng ({male_p}) khi vợ nuôi con dưới 12 tháng tuổi; "
                f"người vợ ({female_p}, cư trú tại {loc}, nuôi con {baby_m} tháng tuổi) vẫn có đầy đủ quyền yêu cầu ly hôn."
            )
            counter = f"Tại {loc}, nếu {female_p} (đang nuôi con {baby_m} tháng tuổi) có căn cứ về bạo lực gia đình hoặc hôn nhân trầm trọng thì Tòa án vẫn thụ lý đơn ly hôn theo Khoản 1 Điều 51 Luật Hôn nhân và Gia đình 2014."
        return claim, "Khoản 1 và Khoản 3 Điều 51 Luật Hôn nhân và Gia đình 2014.", expl, counter, {"source_type": "APPLIED_TF_HNGD_51", "article_id": "HNGD2014_D51", "is_true": want_true}

    if fam == 7:
        # Effective date of normative legal documents (Khoản 1 Điều 151 Luật VBQPPL 2015)
        doc_num = 10 + (idx % 85)
        if want_true:
            days_tw = 45 + (idx % 25)
            claim = (
                f"Thông tư số {doc_num} do Bộ trưởng ban hành theo thủ tục thông thường (áp dụng tại {loc} và cả nước) quy định hiệu lực thi hành "
                f"sau {days_tw} ngày kể từ ngày ký ban hành là tuân thủ đúng thời hạn tối thiểu của Luật Ban hành văn bản quy phạm pháp luật 2015"
            )
            expl = (
                f"Theo Khoản 1 Điều 151 Luật Ban hành văn bản quy phạm pháp luật 2015, văn bản quy phạm pháp luật của cơ quan nhà nước ở trung ương có hiệu lực không sớm hơn 45 ngày kể từ ngày thông qua hoặc ký ban hành. "
                f"Thông tư số {doc_num} (áp dụng tại {loc}) ấn định mốc {days_tw} ngày (>= 45 ngày) là hoàn toàn hợp pháp."
            )
            counter = f"Nếu Thông tư số {doc_num} ban hành theo thủ tục thông thường nhưng lại quy định hiệu lực tại {loc} chỉ sau 20 ngày kể từ ngày ký thì mới vi phạm Khoản 1 Điều 151 Luật Ban hành văn bản quy phạm pháp luật 2015."
        else:
            days_tw = 10 + (idx % 32)
            claim = (
                f"Nghị định số {doc_num} được ban hành theo trình tự, thủ tục thông thường (triển khai tại {loc} và toàn quốc) "
                f"được phép quy định thời điểm có hiệu lực ngay sau {days_tw} ngày kể từ ngày ký ban hành"
            )
            expl = (
                f"Theo Khoản 1 Điều 151 Luật Ban hành văn bản quy phạm pháp luật 2015, văn bản quy phạm pháp luật trung ương ban hành theo thủ tục thông thường không được có hiệu lực sớm hơn 45 ngày kể từ ngày ký ban hành. "
                f"Việc Nghị định số {doc_num} (áp dụng tại {loc}) đặt mốc {days_tw} ngày (< 45 ngày) là trái quy định."
            )
            counter = f"Nghị định số {doc_num} ban hành theo thủ tục thông thường bắt buộc phải quy định thời điểm có hiệu lực tại {loc} và cả nước từ đủ 45 ngày trở lên theo Khoản 1 Điều 151 Luật Ban hành văn bản quy phạm pháp luật 2015."
        return claim, "Khoản 1 Điều 151 Luật Ban hành văn bản quy phạm pháp luật 2015.", expl, counter, {"source_type": "APPLIED_TF_VBQPPL_151", "article_id": "VBQPPL2015_D151", "is_true": want_true}

    if fam == 8:
        # Minor worker & labor contract eligibility (Điều 13, Điều 143 BLLĐ 2019)
        minor_age = 16 + (idx % 2)
        wage_m = 5 + (idx % 6)
        if want_true:
            claim = (
                f"Tại {loc}, người lao động {male_p} (vừa tròn {minor_age} tuổi) giao kết hợp đồng lao động làm công việc phù hợp (lương {wage_m} triệu đồng/tháng) "
                "thì được xác định là người lao động chưa thành niên hợp pháp theo Bộ luật Lao động 2019"
            )
            expl = (
                f"Theo Khoản 1 và Khoản 2 Điều 143 kết hợp Điều 13 Bộ luật Lao động 2019, người lao động chưa thành niên là người lao động dưới 18 tuổi; người từ đủ 15 tuổi đến chưa đủ 18 tuổi được làm việc trừ các công việc/nơi làm việc bị cấm. "
                f"Do đó {male_p} ({minor_age} tuổi, tại {loc}, lương {wage_m} triệu đồng) là người lao động chưa thành niên hợp pháp."
            )
            counter = f"Chỉ khi {male_p} tại {loc} đã từ đủ 18 tuổi trở lên thì mới trở thành người lao động thành niên và không còn thuộc diện lao động chưa thành niên tại Điều 143 Bộ luật Lao động 2019."
        else:
            claim = (
                f"Tại {loc}, do {female_p} mới tròn {minor_age} tuổi (chưa đủ 18 tuổi) nên pháp luật lao động nghiêm cấm mọi doanh nghiệp ký hợp đồng lao động trả lương {wage_m} triệu đồng/tháng với {female_p}"
            )
            expl = (
                f"Theo Điều 13 và Khoản 1, Khoản 2 Điều 143 Bộ luật Lao động 2019, độ tuổi lao động tối thiểu chung là từ đủ 15 tuổi; người dưới 18 tuổi ({female_p}, {minor_age} tuổi tại {loc}) là người lao động chưa thành niên vẫn được giao kết hợp đồng lao động (lương {wage_m} triệu đồng) đối với công việc không thuộc danh mục cấm."
            )
            counter = f"Doanh nghiệp tại {loc} hoàn toàn có quyền ký hợp đồng lao động hợp pháp với {female_p} ({minor_age} tuổi) ở các công việc an toàn phù hợp sức khỏe theo Điều 143 Bộ luật Lao động 2019."
        return claim, "Điều 13 và Điều 143 Bộ luật Lao động 2019.", expl, counter, {"source_type": "APPLIED_TF_BLLD_MINOR", "article_id": "BLLD2019_D143", "is_true": want_true}

    if fam == 9:
        # Civil capacity ages 15..<18 (Khoản 4 Điều 21 BLDS 2015)
        prop_mil = 350 + (idx % 20) * 50
        minor_15_17 = 15 + (idx % 3)
        if want_true:
            claim = (
                f"Tại {loc}, {male_p} ({minor_15_17} tuổi) muốn đứng ra ký hợp đồng chuyển nhượng quyền sử dụng thửa đất trị giá {prop_mil} triệu đồng của riêng mình cho {female_p} "
                "thì bắt buộc phải được người đại diện theo pháp luật đồng ý"
            )
            expl = (
                f"Theo Khoản 4 Điều 21 Bộ luật Dân sự 2015, người từ đủ 15 tuổi đến chưa đủ 18 tuổi tự mình xác lập, thực hiện giao dịch dân sự, TRỪ giao dịch dân sự liên quan đến bất động sản, động sản phải đăng ký phải được người đại diện theo pháp luật đồng ý. "
                f"Thửa đất {prop_mil} triệu đồng tại {loc} là bất động sản nên {male_p} ({minor_15_17} tuổi) bắt buộc phải có sự đồng ý của người đại diện."
            )
            counter = f"Nếu tại {loc}, {male_p} ({minor_15_17} tuổi) chỉ mua bán tài sản thông thường không phải đăng ký (như sách vở, xe đạp) thì được tự mình xác lập không cần người đại diện đồng ý theo Khoản 4 Điều 21 Bộ luật Dân sự 2015."
        else:
            claim = (
                f"Tại {loc}, {male_p} ({minor_15_17} tuổi) có tài sản riêng là thửa đất trị giá {prop_mil} triệu đồng nên được toàn quyền tự mình ký hợp đồng bán đất cho {female_p} mà không cần cha mẹ (người đại diện) đồng ý"
            )
            expl = (
                f"Theo Khoản 4 Điều 21 Bộ luật Dân sự 2015, mặc dù người từ đủ 15 tuổi đến chưa đủ 18 tuổi được tự mình xác lập giao dịch thông thường, nhưng đối với giao dịch liên quan đến BẤT ĐỘNG SẢN bắt buộc phải được người đại diện theo pháp luật đồng ý. "
                f"Vì vậy {male_p} ({minor_15_17} tuổi, tại {loc}) không được tự ý bán thửa đất {prop_mil} triệu đồng cho {female_p} khi chưa có sự đồng ý của người đại diện."
            )
            counter = f"Giao dịch chuyển nhượng thửa đất {prop_mil} triệu đồng của {male_p} ({minor_15_17} tuổi) tại {loc} nếu thiếu sự đồng ý của người đại diện có thể bị Tòa án tuyên bố vô hiệu theo Điều 21 và Điều 125 Bộ luật Dân sự 2015."
        return claim, "Khoản 4 Điều 21 Bộ luật Dân sự 2015.", expl, counter, {"source_type": "APPLIED_TF_BLDS_CAP21", "article_id": "BLDS2015_D21", "is_true": want_true}

    if fam == 10:
        # Loss vs Restriction of civil act capacity (Điều 22 vs Điều 24 BLDS 2015)
        asset_lost = 80 + (idx % 25) * 10
        if want_true:
            claim = (
                f"Tại {loc}, {male_p} nghiện chất kích thích dẫn đến phá tán tài sản gia đình ({asset_lost} triệu đồng) thì theo yêu cầu của {female_p} (người có quyền, lợi ích liên quan), "
                "Tòa án có thể ra quyết định tuyên bố hạn chế năng lực hành vi dân sự đối với người này"
            )
            expl = (
                f"Theo Khoản 1 Điều 24 Bộ luật Dân sự 2015, người nghiện ma túy, nghiện các chất kích thích khác dẫn đến phá tán tài sản của gia đình thì theo yêu cầu của người có quyền, lợi ích liên quan, Tòa án có thể ra quyết định tuyên bố người này là người bị hạn chế năng lực hành vi dân sự. "
                f"Trường hợp của {male_p} (phá tán {asset_lost} triệu đồng tại {loc}) thuộc đúng diện Điều 24 Bộ luật Dân sự 2015."
            )
            counter = f"Phân biệt rõ: {male_p} tại {loc} chỉ bị hạn chế năng lực hành vi dân sự (Điều 24), không phải mất năng lực hành vi dân sự (vốn chỉ áp dụng cho người mắc bệnh tâm thần theo Điều 22 Bộ luật Dân sự 2015)."
        else:
            claim = (
                f"Tại {loc}, do {male_p} nghiện ma túy làm tiêu tán {asset_lost} triệu đồng tài sản của gia đình {female_p} nên Tòa án phải ra quyết định tuyên bố {male_p} là người mất năng lực hành vi dân sự theo Điều 22 Bộ luật Dân sự 2015"
            )
            expl = (
                f"Theo Điều 22 và Điều 24 Bộ luật Dân sự 2015, mất năng lực hành vi dân sự (Điều 22) chỉ áp dụng khi cá nhân mắc bệnh tâm thần hoặc bệnh khác không thể nhận thức, làm chủ hành vi; "
                f"còn trường hợp {male_p} tại {loc} nghiện ma túy dẫn đến phá tán {asset_lost} triệu đồng tài sản của gia đình {female_p} chỉ thuộc diện bị tuyên bố HẠN CHẾ năng lực hành vi dân sự theo Điều 24."
            )
            counter = f"Đối với trường hợp của {male_p} tại {loc}, Tòa án áp dụng Điều 24 Bộ luật Dân sự 2015 để tuyên bố hạn chế năng lực hành vi dân sự và chỉ định người đại diện theo pháp luật."
        return claim, "Điều 22 và Điều 24 Bộ luật Dân sự 2015.", expl, counter, {"source_type": "APPLIED_TF_BLDS_22_24", "article_id": "BLDS2015_D24", "is_true": want_true}

    if fam == 11:
        # Overtime pay rates (Điều 98 Bộ luật Lao động 2019: >=150% ngày thường, >=300% lễ Tết)
        hours_ot = 2 + (idx % 3)
        if want_true:
            ot_pct = 300 + (idx % 5) * 10
            claim = (
                f"Tại {loc}, công ty huy động {male_p} làm thêm {hours_ot} giờ vào ngày nghỉ lễ Quốc khánh và chi trả tiền lương làm thêm giờ bằng {ot_pct}% "
                "đơn giá tiền lương ngày làm việc bình thường (chưa kể lương ngày lễ) là đúng quy định tại Điều 98 Bộ luật Lao động 2019"
            )
            expl = (
                f"Theo Điểm c Khoản 1 Điều 98 Bộ luật Lao động 2019, người lao động làm thêm giờ vào ngày nghỉ lễ, tết được trả lương tính theo đơn giá tiền lương ít nhất bằng 300% chưa kể tiền lương ngày lễ. "
                f"Việc doanh nghiệp tại {loc} trả cho {male_p} mức {ot_pct}% cho {hours_ot} giờ làm thêm ngày lễ (>= 300%) là đúng luật."
            )
            counter = f"Nếu doanh nghiệp tại {loc} chỉ trả cho {male_p} mức 150% hoặc 200% cho {hours_ot} giờ làm thêm vào ngày nghỉ lễ thì mới vi phạm Điểm c Khoản 1 Điều 98 Bộ luật Lao động 2019."
        else:
            ot_pct = 120 + (idx % 25)
            claim = (
                f"Tại {loc}, khi doanh nghiệp bố trí {female_p} làm thêm {hours_ot} giờ vào ngày làm việc bình thường thì chỉ cần trả tiền lương làm thêm giờ bằng {ot_pct}% "
                "tiền lương thực trả của công việc đang làm là đã đúng mức tối thiểu luật định"
            )
            expl = (
                f"Theo Điểm a Khoản 1 Điều 98 Bộ luật Lao động 2019, làm thêm giờ vào ngày thường phải được trả lương ít nhất bằng 150% đơn giá tiền lương hoặc tiền lương thực trả. "
                f"Mức {ot_pct}% chi trả cho {hours_ot} giờ làm thêm của {female_p} tại {loc} thấp hơn ngưỡng tối thiểu 150% nên trái pháp luật."
            )
            counter = f"Doanh nghiệp tại {loc} bắt buộc phải trả cho {female_p} ít nhất bằng 150% đối với {hours_ot} giờ làm thêm vào ngày thường theo Điểm a Khoản 1 Điều 98 Bộ luật Lao động 2019."
        return claim, "Khoản 1 Điều 98 Bộ luật Lao động 2019.", expl, counter, {"source_type": "APPLIED_TF_BLLD_98", "article_id": "BLLD2019_D98", "is_true": want_true}

    if fam == 12:
        # Separate vs Common Marital Property (Điều 33 & Điều 43 Luật HNGĐ 2014)
        gift_mil = 200 + (idx % 30) * 50
        if want_true:
            claim = (
                f"Trong thời kỳ hôn nhân tại {loc}, {female_p} được cha mẹ đẻ lập hợp đồng tặng cho riêng số tiền {gift_mil} triệu đồng (không nhập vào tài sản chung) "
                f"thì khoản tiền {gift_mil} triệu đồng này là tài sản riêng hợp pháp của {female_p} chứ không phải tài sản chung với {male_p}"
            )
            expl = (
                f"Theo Khoản 1 Điều 43 và Khoản 1 Điều 33 Luật Hôn nhân và Gia đình 2014, tài sản được thừa kế riêng, được tặng cho riêng trong thời kỳ hôn nhân thuộc tài sản riêng của vợ hoặc chồng. "
                f"Do đó khoản tiền {gift_mil} triệu đồng tặng cho riêng {female_p} tại {loc} thuộc sở hữu riêng của {female_p}, không đương nhiên nhập vào tài sản chung với {male_p}."
            )
            counter = f"Chỉ khi {female_p} tự nguyện thỏa thuận nhập khoản {gift_mil} triệu đồng đó vào khối tài sản chung với {male_p} tại {loc} thì mới trở thành tài sản chung vợ chồng theo Điều 43 Luật Hôn nhân và Gia đình 2014."
        else:
            claim = (
                f"Theo Luật Hôn nhân và Gia đình 2014, khoản tiền {gift_mil} triệu đồng mà {female_p} được thừa kế riêng trong thời kỳ hôn nhân với {male_p} tại {loc} "
                "đương nhiên trở thành tài sản chung hợp nhất của hai vợ chồng trong mọi trường hợp"
            )
            expl = (
                f"Theo Khoản 1 Điều 33 và Khoản 1 Điều 43 Luật Hôn nhân và Gia đình 2014, tài sản mà vợ hoặc chồng được thừa kế riêng hoặc tặng cho riêng trong thời kỳ hôn nhân là TÀI SẢN RIÊNG của người đó, trừ khi vợ chồng có thỏa thuận nhập vào tài sản chung. "
                f"Vì vậy khoản thừa kế riêng {gift_mil} triệu đồng của {female_p} tại {loc} không đương nhiên thuộc tài sản chung với {male_p}."
            )
            counter = f"Tại {loc}, {female_p} có toàn quyền chiếm hữu, sử dụng, định đoạt riêng khoản thừa kế {gift_mil} triệu đồng này theo Điều 43 Luật Hôn nhân và Gia đình 2014."
        return claim, "Điều 33 và Điều 43 Luật Hôn nhân và Gia đình 2014.", expl, counter, {"source_type": "APPLIED_TF_HNGD_43", "article_id": "HNGD2014_D43", "is_true": want_true}

    if fam == 13:
        # Criminal statute of limitations (Điều 27 BLHS 2015: 5 / 10 / 15 / 20 năm)
        yr_passed = 6 + (idx % 4)
        if want_true:
            claim = (
                f"Tại {loc}, đối tượng {male_p} thực hiện tội phạm ít nghiêm trọng và kể từ ngày phạm tội đã trôi qua {yr_passed} năm (không phạm tội mới, không cố tình trốn tránh có quyết định truy nã) "
                "thì đã hết thời hiệu truy cứu trách nhiệm hình sự theo Điều 27 Bộ luật Hình sự 2015"
            )
            expl = (
                f"Theo Điểm a Khoản 2 Điều 27 Bộ luật Hình sự 2015, thời hiệu truy cứu trách nhiệm hình sự đối với tội phạm ít nghiêm trọng là 05 năm. "
                f"Trường hợp của {male_p} tại {loc} đã qua {yr_passed} năm (> 05 năm) mà không phát sinh căn cứ tính lại thời hiệu nên không bị truy cứu trách nhiệm hình sự."
            )
            counter = f"Nếu hành vi của {male_p} tại {loc} thuộc loại tội phạm nghiêm trọng (thời hiệu 10 năm) thì mốc {yr_passed} năm vẫn chưa hết thời hiệu theo Điểm b Khoản 2 Điều 27 Bộ luật Hình sự 2015."
        else:
            claim = (
                f"Tại {loc}, đối tượng {male_p} phạm tội nghiêm trọng và sau {yr_passed} năm mới bị phát hiện (không có truy nã, không phạm tội mới) "
                "thì đã hết thời hiệu truy cứu trách nhiệm hình sự vì thời hiệu mọi tội phạm đều chỉ là 05 năm"
            )
            expl = (
                f"Theo Khoản 2 Điều 27 Bộ luật Hình sự 2015, thời hiệu truy cứu trách nhiệm hình sự phân hóa thành 4 mức: 05 năm (ít nghiêm trọng), 10 năm (nghiêm trọng), 15 năm (rất nghiêm trọng) và 20 năm (đặc biệt nghiêm trọng). "
                f"Do {male_p} tại {loc} phạm tội nghiêm trọng (thời hiệu 10 năm) nên sau {yr_passed} năm (< 10 năm) vẫn CÒN thời hiệu truy cứu trách nhiệm hình sự."
            )
            counter = f"Đối với tội phạm nghiêm trọng do {male_p} thực hiện tại {loc}, phải hết đủ 10 năm kể từ ngày phạm tội mới hết thời hiệu theo Điểm b Khoản 2 Điều 27 Bộ luật Hình sự 2015."
        return claim, "Khoản 2 Điều 27 Bộ luật Hình sự 2015.", expl, counter, {"source_type": "APPLIED_TF_BLHS_27", "article_id": "BLHS2015_D27", "is_true": want_true}

    if fam == 14:
        # Estate disclaimer (Điều 620 BLDS 2015: không nhằm trốn tránh nghĩa vụ tài sản)
        debt_m = 120 + (idx % 20) * 20
        if want_true:
            claim = (
                f"Tại {loc}, {male_p} đang có khoản nợ đến hạn {debt_m} triệu đồng với {female_p}; nếu {male_p} lập văn bản từ chối nhận di sản thừa kế nhằm trốn tránh việc thanh toán khoản nợ {debt_m} triệu đồng đó "
                "thì việc từ chối nhận di sản không được pháp luật chấp nhận theo Điều 620 Bộ luật Dân sự 2015"
            )
            expl = (
                f"Theo Khoản 1 Điều 620 Bộ luật Dân sự 2015, người thừa kế có quyền từ chối nhận di sản, TRỪ trường hợp việc từ chối nhằm trốn tránh việc thực hiện nghĩa vụ tài sản của mình đối với người khác. "
                f"Vì {male_p} tại {loc} từ chối nhận di sản nhằm trốn tránh khoản nợ {debt_m} triệu đồng đối với {female_p} nên hành vi từ chối này bị pháp luật cấm."
            )
            counter = f"Ngược lại, nếu tại {loc}, {male_p} không có nghĩa vụ nợ hoặc đủ tài sản riêng trả dứt điểm {debt_m} triệu đồng cho {female_p} (không trốn tránh nghĩa vụ) thì quyền từ chối nhận di sản được công nhận hợp pháp."
        else:
            claim = (
                f"Tại {loc}, mặc dù {male_p} đang cố tình trốn tránh khoản nợ {debt_m} triệu đồng phải trả cho {female_p}, {male_p} vẫn có quyền tự do lập văn bản từ chối nhận di sản thừa kế để không phải lấy di sản trả nợ"
            )
            expl = (
                f"Theo Khoản 1 Điều 620 Bộ luật Dân sự 2015, pháp luật nghiêm cấm việc người thừa kế từ chối nhận di sản nhằm trốn tránh việc thực hiện nghĩa vụ tài sản đối với người khác. "
                f"Do đó việc {male_p} tại {loc} từ chối nhận di sản nhằm trốn khoản nợ {debt_m} triệu đồng với {female_p} là không hợp pháp."
            )
            counter = f"Theo Điều 620 Bộ luật Dân sự 2015, văn bản từ chối nhận di sản nhằm trốn nợ {debt_m} triệu đồng của {male_p} đối với {female_p} tại {loc} sẽ không có giá trị pháp lý."
        return claim, "Khoản 1 Điều 620 Bộ luật Dân sự 2015.", expl, counter, {"source_type": "APPLIED_TF_BLDS_620", "article_id": "BLDS2015_D620", "is_true": want_true}

    # fam == 15: Grassroots land dispute conciliation (Điều 202 Luật Đất đai 2013)
    area_m2 = 15 + (idx % 35)
    if want_true:
        claim = (
            f"Khi phát sinh tranh chấp ranh giới diện tích {area_m2} m2 đất ở giữa hộ {male_p} và hộ {female_p} tại {loc} mà các bên không tự hòa giải được, "
            "thì việc gửi đơn đến Ủy ban nhân dân cấp xã nơi có đất để tổ chức hòa giải là thủ tục đúng quy định tại Điều 202 Luật Đất đai 2013"
        )
        expl = (
            f"Theo Điều 202 Luật Đất đai 2013, Nhà nước khuyến khích các bên tranh chấp đất đai tự hòa giải; trường hợp không tự hòa giải được thì gửi đơn đến Ủy ban nhân dân cấp xã nơi có đất tranh chấp để hòa giải. "
            f"Thủ tục hòa giải tại cấp xã đối với phần đất {area_m2} m2 giữa {male_p} và {female_p} ở {loc} là hoàn toàn đúng luật."
        )
        counter = f"Nếu hộ {male_p} và hộ {female_p} tại {loc} đã tự thương lượng, thỏa thuận giải quyết xong ranh giới {area_m2} m2 một cách hợp pháp thì không bắt buộc phải yêu cầu hòa giải."
    else:
        claim = (
            f"Khi xảy ra tranh chấp quyền sử dụng {area_m2} m2 đất giữa {male_p} và {female_p} tại {loc} mà không tự hòa giải được, "
            "Ủy ban nhân dân cấp xã nơi có đất có quyền từ chối không tổ chức hòa giải vì đây là việc dân sự riêng của hai hộ"
        )
        expl = (
            f"Theo Khoản 2 và Khoản 3 Điều 202 Luật Đất đai 2013, khi các bên tranh chấp đất đai không tự hòa giải được và gửi đơn đến Ủy ban nhân dân cấp xã nơi có đất, Chủ tịch Ủy ban nhân dân cấp xã CÓ TRÁCH NHIỆM tổ chức việc hòa giải. "
            f"Do đó Ủy ban nhân dân cấp xã tại {loc} không được từ chối trách nhiệm hòa giải tranh chấp {area_m2} m2 đất giữa {male_p} và {female_p}."
        )
        counter = f"Chủ tịch Ủy ban nhân dân cấp xã tại {loc} phải phối hợp với Mặt trận Tổ quốc và các tổ chức thành viên tổ chức hòa giải tranh chấp {area_m2} m2 đất cho {male_p} và {female_p} theo Điều 202 Luật Đất đai 2013."
    return claim, "Điều 202 Luật Đất đai 2013.", expl, counter, {"source_type": "APPLIED_TF_LDD_202", "article_id": "LDD2013_D202", "is_true": want_true}


def _make_statutory_false_claim(art: dict, clause_txt: str, variant: int) -> tuple[str, str, str]:
    """Create a legally clean FALSE statement grounded in a complete statutory clause (zero double periods)."""
    code = art["law_code"]
    num = int(art["article_number"])
    law_disp = LAW_DISPLAY_NAMES.get(code, art["law_name"])
    title_clean = re.sub(r"^Điều\s+\d+[\.\:\s]*", "", art["title"]).strip()

    mode = variant % 6
    if mode == 0:
        claim = (
            f"Theo quy định tại Điều {num} {law_disp} ({title_clean}), quy tắc '{clause_txt}' chỉ mang tính khuyến nghị đạo đức xã hội tùy nghi, "
            "các cá nhân và tổ chức có quyền tự do thỏa thuận loại bỏ hiệu lực bắt buộc của điều luật trong mọi quan hệ"
        )
        expl = (
            f"Điều {num} {law_disp} là quy phạm pháp luật thực định do Nhà nước ban hành (nội dung quy định: \"{clause_txt}\"), "
            "mang tính quy phạm phổ biến và tính bắt buộc chung, được bảo đảm thực hiện bằng quyền lực nhà nước chứ không phải quy tắc đạo đức tùy nghi."
        )
        counter = (
            f"Mọi hành vi xâm phạm điều cấm hoặc làm trái nguyên tắc bắt buộc gắn với Điều {num} {law_disp} ({title_clean}) đều không được pháp luật công nhận và bị xử lý theo chế tài tương ứng."
        )
    elif mode == 1:
        wrong_src = "tập quán sinh hoạt tự phát của cộng đồng" if code != "BLDS2015" else "quyết định nội bộ của tổ chức xã hội không do luật định"
        claim = (
            f"Trong hệ thống pháp luật Việt Nam, nội dung '{clause_txt}' thuộc chế định '{title_clean}' (Điều {num} {law_disp}) không được pháp điển hóa thành văn bản quy phạm pháp luật nhà nước mà chỉ điều chỉnh bằng {wrong_src}"
        )
        expl = (
            f"Căn cứ Điều {num} {law_disp}, chế định '{title_clean}' đã được pháp điển hóa tường minh trong văn bản quy phạm pháp luật với nội dung xác định: \"{clause_txt}\". "
            f"Việc phủ nhận hiệu lực văn bản quy phạm pháp luật của {law_disp} là sai về hình thức và nguồn của pháp luật."
        )
        counter = (
            f"Cơ quan nhà nước có thẩm quyền khi giải quyết sự việc liên quan đến '{title_clean}' bắt buộc phải viện dẫn và áp dụng trực tiếp Điều {num} {law_disp}."
        )
    elif mode == 2:
        claim = (
            f"Theo Điều {num} {law_disp} ({title_clean}), bất kỳ tranh chấp, thiếu sót hành chính hay dân sự nhỏ nào liên quan đến quy định '{clause_txt}' đều đương nhiên cấu thành tội phạm đặc biệt nghiêm trọng và bị phạt tù chung thân"
        )
        expl = (
            f"Nội dung Điều {num} {law_disp} quy định về '{title_clean}': \"{clause_txt}\". "
            "Trong pháp luật Việt Nam, trách nhiệm hình sự (đặc biệt mức phạt tù chung thân) chỉ áp dụng đối với hành vi nguy hiểm đặc biệt lớn cho xã hội được quy định cụ thể trong Bộ luật Hình sự 2015."
        )
        counter = (
            f"Các quan hệ hoặc vi phạm thông thường phát sinh xung quanh phạm vi Điều {num} {law_disp} ({title_clean}) chỉ giải quyết bằng cơ chế dân sự, lao động, kỷ luật hoặc hành chính tương ứng tính chất hành vi."
        )
    elif mode == 3:
        claim = (
            f"Quy định '{clause_txt}' tại Điều {num} {law_disp} ({title_clean}) có hiệu lực pháp lý cao hơn Hiến pháp 2013 nếu áp dụng trong lĩnh vực chuyên ngành hẹp"
        )
        expl = (
            f"Theo Điều 119 Hiến pháp 2013, Hiến pháp là luật cơ bản của nước Cộng hòa xã hội chủ nghĩa Việt Nam, có hiệu lực pháp lý cao nhất; "
            f"quy định tại Điều {num} {law_disp} (\"{clause_txt}\") bắt buộc phải phù hợp và không được trái với Hiến pháp 2013."
        )
        counter = (
            f"Nếu bất kỳ văn bản quy phạm nào hướng dẫn thi hành Điều {num} {law_disp} có nội dung trái Hiến pháp 2013 thì đều phải bị bãi bỏ hoặc đình chỉ theo Điều 119 Hiến pháp 2013."
        )
    elif mode == 4:
        claim = (
            f"Nội dung quy phạm '{clause_txt}' tại Điều {num} {law_disp} ({title_clean}) chỉ áp dụng riêng cho cán bộ, công chức nhà nước mà hoàn toàn không có hiệu lực đối với công dân hay tổ chức khác trong xã hội"
        )
        expl = (
            f"Quy phạm pháp luật tại Điều {num} {law_disp} (\"{clause_txt}\") mang đặc trưng tính quy phạm phổ biến, tác động tới mọi cá nhân, tổ chức nằm trong hoàn cảnh giả định của điều luật chứ không thu hẹp tùy tiện chỉ cho cán bộ, công chức."
        )
        counter = (
            f"Mọi chủ thể (công dân, pháp nhân, tổ chức) khi tham gia quan hệ thuộc phạm vi '{title_clean}' đều chịu sự điều chỉnh bình đẳng của Điều {num} {law_disp}."
        )
    else:
        claim = (
            f"Cơ quan hành chính cấp xã có toàn quyền tự ý ban hành công văn nội bộ đình chỉ vĩnh viễn hiệu lực thi hành của Điều {num} {law_disp} ('{clause_txt}') trên địa bàn quản lý"
        )
        expl = (
            f"Theo nguyên tắc pháp chế xã hội chủ nghĩa và hệ thống thứ bậc hiệu lực văn bản quy phạm pháp luật, Điều {num} {law_disp} (\"{clause_txt}\") do cơ quan nhà nước cấp trên có thẩm quyền ban hành nên Ủy ban nhân dân cấp xã không có thẩm quyền đình chỉ hay bãi bỏ."
        )
        counter = (
            f"Chính quyền địa phương cấp xã có nghĩa vụ tổ chức thi hành nghiêm chỉnh quy định tại Điều {num} {law_disp} ({title_clean}) trong phạm vi địa phương."
        )
    return claim, expl, counter


def generate_true_false_samples(
    target_count: int,
    articles: list[dict],
    theories: list[dict],
    chunks: list[dict],
    rng: random.Random,
    leak_index: AntiLeakageIndex,
    seen_md5: set[str],
    seen_bodies: set[str],
    cite_checker: FastCitationChecker,
    progress_cb,
) -> list[dict]:
    """
    Generate 3,000 TRUE_FALSE samples (1,500 DUNG. / 1,500 SAI.):
    - Covers all 205 statutory articles with complete non-truncated clauses (zero '..' / '.\".' / ':;'),
    - Covers textbook_chunks & textbook_theory,
    - Supplements with 16 diverse statutory threshold micro-case families grounded per actor/value/locality,
    - Guarantees 100% unique core claims AND 100% unique outputs & answer bodies (zero cross-split leaks!).
    """
    samples: list[dict] = []
    seen_core_claims: set[str] = set()
    half_true = target_count // 2
    true_count = 0
    false_count = 0

    article_clauses: list[tuple[dict, list[str]]] = []
    for art in articles:
        law_disp_a = LAW_DISPLAY_NAMES.get(art["law_code"], art["law_name"])
        raw_cands = extract_complete_clauses(art)
        verified_cls = [
            c for c in raw_cands if cite_checker.is_clean(f"Điều {art['article_number']} {law_disp_a}: {c}")
        ]
        if not verified_cls:
            for c in raw_cands:
                semi_parts = [sp.strip() for sp in c.split(";") if len(sp.strip()) >= 35 and ".." not in sp]
                for sp in semi_parts:
                    if cite_checker.is_clean(f"Điều {art['article_number']} {law_disp_a}: {sp}"):
                        verified_cls.append(sp)
        if verified_cls:
            article_clauses.append((art, verified_cls))

    all_stat_pairs: list[tuple[dict, str]] = [
        (art, cl) for art, cls_list in article_clauses for cl in cls_list
    ]

    question_wrappers = [
        "Nhận định sau đây là Đúng hay Sai? Giải thích rõ căn cứ pháp lý: \"{claim}.\"",
        "Hãy cho biết khẳng định pháp lý sau Đúng hay Sai và phân tích theo Barem ĐHBK Đà Nẵng: \"{claim}.\"",
        "Đề thi Pháp luật Đại cương — Nhận định Đúng hay Sai: \"{claim}.\" Nêu căn cứ và phản ví dụ minh chứng.",
        "Phân tích tính Đúng/Sai của nhận định sau theo pháp luật hiện hành: \"{claim}.\"",
    ]

    attempt = 0
    while len(samples) < target_count:
        attempt += 1
        if attempt > target_count * 80:
            raise RuntimeError(f"TRUE_FALSE exhausted unique claims at {len(samples)}/{target_count}")

        want_true = (true_count < half_true) and ((len(samples) % 2 == 0) or (false_count >= target_count - half_true))
        wrap = question_wrappers[attempt % len(question_wrappers)]

        force_statute_pass = len(samples) < len(article_clauses) * 2
        use_statute_or_tb = force_statute_pass or (attempt <= 3200 and (attempt % 2 == 0))

        if use_statute_or_tb and want_true:
            if force_statute_pass or (attempt % 7 != 0):
                if force_statute_pass:
                    art, cls_list = article_clauses[(len(samples) // 2) % len(article_clauses)]
                    clause_txt = cls_list[0]
                    style_v = 0
                else:
                    art, clause_txt = all_stat_pairs[attempt % len(all_stat_pairs)]
                    style_v = (attempt // len(all_stat_pairs)) % 3
                code = art["law_code"]
                num = int(art["article_number"])
                law_disp = LAW_DISPLAY_NAMES.get(code, art["law_name"])
                title_clean = re.sub(r"^Điều\s+\d+[\.\:\s]*", "", art["title"]).strip()

                if style_v == 0:
                    claim = f"Theo quy định tại Điều {num} {law_disp} về {title_clean.lower()}, pháp luật xác định: {clause_txt}"
                    expl = (
                        f"Đối chiếu trực tiếp nội dung thực định tại Điều {num} {law_disp} ({title_clean}), pháp luật quy định rõ: \"{clause_txt}\". "
                        f"Mệnh đề trong nhận định phản ánh trung thực, chính xác quy tắc xử sự và phạm vi điều chỉnh của {law_disp}."
                    )
                    counter = (
                        f"Trong thực tiễn áp dụng pháp luật tại Việt Nam, khi giải quyết quan hệ thuộc phạm vi '{title_clean.lower()}', cơ quan có thẩm quyền căn cứ trực tiếp Điều {num} {law_disp} để bảo đảm thực thi đúng quy phạm nêu trên."
                    )
                elif style_v == 1:
                    claim = f"Căn cứ {law_disp} (Điều {num} — {title_clean}), nội dung quy phạm hiện hành ghi nhận rằng: {clause_txt}"
                    expl = (
                        f"Theo nguyên văn quy phạm tại Điều {num} {law_disp}, nhà làm luật đã xác lập chuẩn mực pháp lý: \"{clause_txt}\". "
                        f"Nội dung khẳng định hoàn toàn thống nhất với văn bản quy phạm pháp luật hiện hành về '{title_clean.lower()}'."
                    )
                    counter = (
                        f"Mọi hành vi hoặc thỏa thuận đi ngược lại giới hạn bắt buộc gắn với nội dung \"{clause_txt}\" tại Điều {num} {law_disp} đều không được pháp luật bảo hộ."
                    )
                else:
                    claim = f"Trong chế định '{title_clean}' tại Điều {num} {law_disp}, Nhà nước quy định cụ thể nguyên tắc xử sự là: {clause_txt}"
                    expl = (
                        f"Kiểm chứng tại Điều {num} {law_disp} ({art['title']}), quy phạm thực định ghi nhận chính xác mệnh đề: \"{clause_txt}\", không có sự cắt xén hay đánh tráo điều kiện áp dụng."
                    )
                    counter = (
                        f"Các chủ thể tham gia quan hệ pháp luật liên quan đến '{title_clean.lower()}' được bảo đảm thực hiện quyền và nghĩa vụ theo đúng Điều {num} {law_disp}."
                    )

                basis = f"Điều {num} {law_disp} ({art['title']})."
                meta_src = {"source_type": "CORPUS_STATUTE_TRUE", "article_id": art["article_id"], "is_true": True}
            else:
                ch = chunks[(attempt // 7) % len(chunks)]
                clean_sum = _sanitize_ellipsis_prose(ch["summary"])
                sum_clauses = extract_complete_clauses({"content": clean_sum})
                summary_clean = (sum_clauses[0] if sum_clauses else clean_sum).strip().rstrip(".")
                claim = (
                    f"Trong lý luận môn Pháp luật Đại cương ({ch['chapter_title']} — {ch['section_title']}), "
                    f"nguyên lý học thuật chuẩn xác khẳng định: {summary_clean}"
                )
                basis = f"Giáo trình Pháp luật Đại cương — {ch['chapter_title']} ({ch['section_title']})."
                expl = (
                    f"Theo nội dung chuẩn tại {ch['chapter_title']} ({ch['section_title']}), bản chất pháp lý được xác lập rõ: "
                    f"\"{summary_clean}\". Nhận định hoàn toàn trùng khớp với hệ thống lý luận Nhà nước và Pháp luật."
                )
                counter = (
                    f"Thực tiễn giải quyết các vấn đề pháp lý thuộc phạm vi '{ch['section_title']}' luôn vận hành thống nhất với nguyên lý nêu trên."
                )
                meta_src = {"source_type": "TEXTBOOK_CHUNK_TRUE", "chunk_id": ch["id"], "is_true": True}
            conc_str = "ĐÚNG."

        elif use_statute_or_tb and (not want_true):
            art, clause_txt = all_stat_pairs[attempt % len(all_stat_pairs)]
            code = art["law_code"]
            num = int(art["article_number"])
            law_disp = LAW_DISPLAY_NAMES.get(code, art["law_name"])
            claim, expl, counter = _make_statutory_false_claim(art, clause_txt, attempt // len(all_stat_pairs))
            basis = f"Điều {num} {law_disp} ({art['title']})."
            meta_src = {"source_type": "CORPUS_STATUTE_FALSE", "article_id": art["article_id"], "is_true": False}
            conc_str = "SAI."

        else:
            claim, basis, expl, counter, meta_src = _build_applied_tf_item(rng, attempt, want_true)
            conc_str = "ĐÚNG." if want_true else "SAI."

        claim = _sanitize_ellipsis_prose(claim).rstrip(".;: ")
        if len(claim) < 35 or ".." in claim or ":;" in claim:
            continue

        core_key = normalize_query_for_hash(claim)
        if core_key in seen_core_claims:
            continue

        query = wrap.format(claim=claim)
        norm_md5 = hashlib.md5(normalize_query_for_hash(query).encode("utf-8")).hexdigest()
        if norm_md5 in seen_md5 or leak_index.check_leakage(query)[0]:
            continue

        think_block = (
            "<think>\n"
            "Phân tích câu hỏi nhận định Đúng/Sai theo chuẩn Barem Điểm 10 ĐHBK Đà Nẵng:\n"
            "1. Rà soát từ khóa giới hạn phạm vi, điều kiện chủ thể, độ tuổi và ngưỡng định lượng pháp lý trong mệnh đề.\n"
            f"2. Đối chiếu căn cứ xác thực tại: {basis}\n"
            f"3. Đưa ra kết luận dứt khoát tại dòng đầu tiên ({conc_str}), sau đó giải thích bản chất pháp lý và nêu phản ví dụ/minh chứng cụ thể.\n"
            "</think>\n\n"
        )
        body = (
            f"{conc_str}\n\n"
            "I. CĂN CỨ LÝ LUẬN & PHÁP LÝ:\n"
            f"- {basis}\n\n"
            "II. GIẢI THÍCH BẢN CHẤT PHÁP LÝ:\n"
            f"- {expl}\n\n"
            "III. PHẢN VÍ DỤ / NGOẠI LỆ MINH CHỨNG:\n"
            f"- {counter}"
        )
        body_key = body.strip()
        if body_key in seen_bodies or ".." in body or ":;" in body or ".\"." in body:
            continue

        full_output = think_block + body
        if not cite_checker.is_clean(full_output):
            continue

        seen_core_claims.add(core_key)
        seen_md5.add(norm_md5)
        seen_bodies.add(body_key)
        if want_true:
            true_count += 1
        else:
            false_count += 1

        sid = f"DUT_15K_TF_{len(samples) + 1:05d}"
        samples.append({
            "sample_id": sid,
            "archetype": "TRUE_FALSE",
            "intent_code": "TRUE_FALSE",
            "instruction": _instruction_for("TRUE_FALSE"),
            "input": query,
            "output": full_output,
            "metadata": meta_src,
        })
        progress_cb(1)

    return samples


# ==============================================================================
# 5. THEORY_CONCEPT GENERATOR (2,000 SAMPLES — GENUINE QPPL/QHPL/THEORY BAREM)
# ==============================================================================

QHPL_DOMAIN_SCENARIOS = [
    ("mua bán tài sản là máy tính xách tay trị giá {val} triệu đồng", "Bên bán ({p1}) và Bên mua ({p2}), đều từ đủ 18 tuổi trở lên và có năng lực hành vi dân sự đầy đủ", "Chiếc máy tính xách tay và khoản tiền thanh toán {val} triệu đồng", "Bên bán có nghĩa vụ giao đúng máy tính, bảo hành thỏa thuận và có quyền nhận tiền; Bên mua có nghĩa vụ trả đủ {val} triệu đồng và có quyền xác lập quyền sở hữu đối với tài sản", "Hành vi pháp lý hợp pháp: Sự kiện hai bên giao kết hợp đồng mua bán dân sự", "Điều 116, Điều 117 và Điều 158 Bộ luật Dân sự 2015"),
    ("thuê mặt bằng kinh doanh thời hạn {months} tháng với giá {val} triệu đồng/tháng", "Bên cho thuê ({p1}) và Bên thuê ({p2}) có đầy đủ năng lực chủ thể dân sự", "Quyền sử dụng hợp pháp mặt bằng kinh doanh và khoản tiền thuê hàng tháng ({val} triệu đồng)", "Bên cho thuê bàn giao mặt bằng đúng hiện trạng và nhận tiền thuê; Bên thuê sử dụng đúng công năng, trả tiền đúng kỳ hạn và hoàn trả mặt bằng khi hết hạn", "Hành vi pháp lý: Việc ký kết hợp đồng thuê tài sản hợp pháp giữa hai bên", "Điều 117 và Điều 158 Bộ luật Dân sự 2015"),
    ("hợp đồng vay tiền mặt {val} triệu đồng với lãi suất thỏa thuận 12%/năm trong {months} tháng", "Bên cho vay ({p1}) và Bên vay ({p2}) có năng lực pháp luật và năng lực hành vi dân sự đầy đủ", "Khoản tiền vay {val} triệu đồng cùng khoản tiền lãi hợp pháp trong giới hạn trần lãi suất", "Bên cho vay giao đủ tiền và có quyền đòi nợ gốc, lãi đúng hạn; Bên vay nhận quyền sở hữu tiền vay và có nghĩa vụ hoàn trả gốc cùng lãi theo thỏa thuận không vượt 20%/năm", "Hành vi pháp lý: Giao dịch dân sự vay tài sản có kỳ hạn và có lãi hợp pháp", "Điều 117 và Điều 468 Bộ luật Dân sự 2015"),
    ("giao kết hợp đồng lao động xác định thời hạn {months} tháng ở vị trí kỹ sư phần mềm mức lương {val} triệu đồng", "Người lao động ({p1}, có khả năng lao động) và Người sử dụng lao động (Công ty do {p2} làm đại diện hợp pháp, có tư cách pháp nhân)", "Việc làm chuyên môn kỹ thuật phần mềm và tiền lương, điều kiện lao động an toàn", "Người lao động tuân thủ nội quy, hoàn thành công việc và hưởng lương {val} triệu đồng; Người sử dụng lao động bố trí việc làm không quá 08 giờ/ngày và trả lương, đóng bảo hiểm đầy đủ", "Hành vi pháp lý: Ký kết hợp đồng lao động bằng văn bản tự nguyện, bình đẳng", "Điều 13, Điều 20 và Điều 105 Bộ luật Lao động 2019"),
    ("thỏa thuận thử việc vị trí chuyên viên kế toán trong 60 ngày với mức lương {val} triệu đồng", "Ứng viên lao động ({p1}) và Doanh nghiệp tuyển dụng do {p2} đại diện theo pháp luật", "Quá trình làm thử công việc chuyên môn đại học và mức tiền lương thử việc tối thiểu bằng 85% lương chính thức", "Người lao động thực hiện công việc thử việc và có quyền nhận lương đúng hạn; Doanh nghiệp đánh giá kết quả và thông báo kết quả thử việc theo luật định", "Hành vi pháp lý: Giao kết thỏa thuận thử việc đối với vị trí yêu cầu trình độ đại học trở lên", "Điều 25 và Điều 26 Bộ luật Lao động 2019"),
    ("đăng ký kết hôn tự nguyện tại Ủy ban nhân dân cấp xã", "Hai bên nam ({p1}, 26 tuổi) và nữ ({p2}, 24 tuổi) đáp ứng đủ điều kiện kết hôn, không vi phạm điều cấm", "Lợi ích tinh thần nhân thân và các quyền lợi tài sản gắn liền với đời sống vợ chồng hợp pháp", "Vợ chồng bình đẳng với nhau, có nghĩa vụ thương yêu, chung thủy, tôn trọng, chăm sóc nhau và cùng sở hữu hợp nhất tài sản chung phát sinh trong thời kỳ hôn nhân", "Hành vi pháp lý: Sự kiện đăng ký kết hôn và được cơ quan hộ tịch trao Giấy chứng nhận kết hôn", "Điều 8, Điều 9, Điều 17, Điều 19 và Điều 33 Luật Hôn nhân và Gia đình 2014"),
    ("xử phạt vi phạm hành chính đối với hành vi gây mất trật tự công cộng mức phạt tiền", "Người có thẩm quyền xử phạt đang thi hành công vụ ({p2}, đại diện cơ quan công quyền Nhà nước) và Cá nhân bị xử phạt vi phạm hành chính ({p1}, đủ năng lực trách nhiệm hành chính)", "Trật tự quản lý hành chính nhà nước và an ninh, trật tự công cộng tại địa phương", "Người có thẩm quyền ({p2}) lập biên bản, ra quyết định xử phạt đúng trình tự và bảo đảm quyền giải trình; Cá nhân vi phạm ({p1}) có nghĩa vụ chấp hành nộp phạt và có quyền khiếu nại theo luật định", "Hành vi pháp lý: Hành vi vi phạm hành chính và Quyết định xử phạt vi phạm hành chính của người có thẩm quyền", "Điều 3, Điều 5, Điều 21 và Điều 23 Luật Xử lý vi phạm hành chính 2012; Điều 7 Nghị định 144/2021/NĐ-CP"),
    ("bồi thường thiệt hại ngoài hợp đồng do làm hư hỏng tài sản trị giá {val} triệu đồng", "Người gây thiệt hại ({p1}, có năng lực chịu trách nhiệm bồi thường) và Người bị thiệt hại ({p2}, chủ sở hữu tài sản)", "Lợi ích vật chất cần được khôi phục nguyên trạng tương ứng giá trị thiệt hại {val} triệu đồng", "Bên bị thiệt hại có quyền yêu cầu bồi thường toàn bộ, kịp thời thiệt hại thực tế; Bên gây thiệt hại có nghĩa vụ hoàn trả, sửa chữa hoặc đền bù bằng tiền", "Sự kiện pháp lý (hành vi trái pháp luật gây thiệt hại ngoài hợp đồng)", "Điều 584, Điều 585, Điều 586 và Điều 589 Bộ luật Dân sự 2015"),
    ("mở thừa kế đối với khối di sản trị giá {val}00 triệu đồng khi người có tài sản qua đời", "Những người thừa kế hợp pháp ({p1}, {p2}) có năng lực pháp luật dân sự còn sống vào thời điểm mở thừa kế", "Khối di sản {val}00 triệu đồng và các quyền, nghĩa vụ tài sản do người chết để lại", "Người thừa kế có quyền hưởng di sản hoặc từ chối nhận di sản hợp lệ, đồng thời có nghĩa vụ thực hiện nghĩa vụ tài sản trong phạm vi di sản do người chết để lại", "Sự biến pháp lý: Sự kiện cái chết tự nhiên của người để lại di sản làm phát sinh quan hệ thừa kế", "Điều 609, Điều 611, Điều 612, Điều 613 và Điều 615 Bộ luật Dân sự 2015"),
    ("tổ chức hòa giải tranh chấp ranh giới quyền sử dụng đất tại Ủy ban nhân dân cấp xã", "Các bên tranh chấp sử dụng đất ({p1} và {p2}) cùng Hội đồng hòa giải đất đai cấp xã", "Trật tự quản lý, sử dụng đất đai hợp pháp và ranh giới quyền sử dụng thửa đất giáp ranh", "Ủy ban nhân dân cấp xã có trách nhiệm thẩm tra, tổ chức hòa giải trong thời hạn luật định; Các bên cung cấp giấy tờ chứng minh và thực hiện kết quả hòa giải thành", "Hành vi pháp lý: Đơn yêu cầu giải quyết/hòa giải tranh chấp đất đai gửi Ủy ban nhân dân cấp xã", "Điều 202 Luật Đất đai 2013"),
]


def generate_theory_concept_samples(
    target_count: int,
    articles: list[dict],
    theories: list[dict],
    chunks: list[dict],
    principles: list[dict],
    rng: random.Random,
    leak_index: AntiLeakageIndex,
    seen_md5: set[str],
    seen_bodies: set[str],
    cite_checker: FastCitationChecker,
    progress_cb,
) -> list[dict]:
    samples: list[dict] = []
    qppl_target = int(round(target_count * 0.375))  # 750
    qhpl_target = int(round(target_count * 0.325))  # 650
    gen_target = target_count - qppl_target - qhpl_target  # 600

    # Pre-extract complete, non-orphan clauses across all 205 articles
    norm_pool: list[tuple[dict, str]] = []
    for art in articles:
        for cl in extract_complete_clauses(art):
            norm_pool.append((art, cl))

    # --- Subtype A: QPPL_STRUCTURE (750) ---
    attempt = 0
    while len(samples) < qppl_target:
        attempt += 1
        if attempt > qppl_target * 60:
            raise RuntimeError(f"QPPL_STRUCTURE exhausted unique combinations at {len(samples)}/{qppl_target}")

        art, clause_clean = norm_pool[attempt % len(norm_pool)]
        code = art["law_code"]
        num = int(art["article_number"])
        law_disp = LAW_DISPLAY_NAMES.get(code, art["law_name"])
        art_title_clean = _sanitize_corpus_title(art["title"])
        title_clean = re.sub(r"^Điều\s+\d+[\.\:\s]*", "", art_title_clean).strip()

        dis = StatutorySolver.dissect_qppl_text(clause_clean, law_label=f"Điều {num} {law_disp}")
        norm_kind = dis["norm_kind"]
        gia_dinh = re.sub(r"\*\*", "", dis["gia_dinh"])
        quy_dinh = re.sub(r"\*\*", "", dis["quy_dinh"])
        che_tai = re.sub(r"\*\*", "", dis["che_tai"])
        structure_note = dis["structure_note"]

        citizen_name = (
            f"{'anh' if attempt % 2 == 0 else 'chị'} "
            f"{SURNAMES[attempt % len(SURNAMES)]} "
            f"{(MALE_GIVEN if attempt % 2 == 0 else FEMALE_GIVEN)[(attempt * 7 + 3) % len(MALE_GIVEN)]}"
        )
        loc_ctx = LOCATIONS[(attempt * 5 + 1) % len(LOCATIONS)]

        qppl_prompts = [
            f"Phân tích cơ cấu 3 bộ phận (Giả định, Quy định, Chế tài) của quy phạm pháp luật tại Điều {num} {law_disp} ({title_clean}): \"{clause_clean}\". Liên hệ hình thức thực hiện quy phạm đối với {citizen_name} tại {loc_ctx}.",
            f"Cho quy phạm pháp luật tại Điều {num} {law_disp}: \"{clause_clean}\". Hãy bóc tách rõ bộ phận Giả định, Quy định, Chế tài (chỉ rõ bộ phận ẩn nếu có) và xác định hình thức thực hiện pháp luật đối với {citizen_name} cư trú tại {loc_ctx}.",
            f"Xác định cơ cấu cấu thành (Giả định, Quy định, Chế tài) của Điều {num} {law_disp} ({title_clean}) với nội dung: \"{clause_clean}\". Giải thích kỹ thuật lập pháp và ý nghĩa vận dụng cho {citizen_name} ở {loc_ctx}.",
        ]
        query = qppl_prompts[(attempt // len(norm_pool)) % len(qppl_prompts)]
        if ".." in query or ":;" in query:
            continue

        norm_md5 = hashlib.md5(normalize_query_for_hash(query).encode("utf-8")).hexdigest()
        if norm_md5 in seen_md5 or leak_index.check_leakage(query)[0]:
            continue

        if norm_kind == "EMPOWERING":
            realization_line = (
                f"- Hình thức thực hiện pháp luật & liên hệ thực tiễn: Đây là quy phạm trao quyền, được thực hiện thông qua hình thức Sử dụng pháp luật. "
                f"Khi {citizen_name} (tại {loc_ctx}) ở vào hoàn cảnh giả định của Điều {num} {law_disp}, chủ thể tự do ý chí lựa chọn thực hiện quyền hợp pháp của mình "
                f"trong khuôn khổ pháp luật cho phép và được Nhà nước công nhận, bảo hộ trước mọi hành vi cản trở trái phép."
            )
        elif norm_kind in ("PROHIBITORY", "PROHIBITORY_PUNITIVE"):
            realization_line = (
                f"- Hình thức thực hiện pháp luật & liên hệ thực tiễn: Đây là quy phạm cấm đoán, được thực hiện thông qua hình thức Tuân thủ pháp luật. "
                f"Khi {citizen_name} (tại {loc_ctx}) tham gia quan hệ xã hội thuộc phạm vi Điều {num} {law_disp}, chủ thể phải kiềm chế không thực hiện hành vi bị pháp luật nghiêm cấm "
                f"để không phải gánh chịu chế tài bất lợi."
            )
        elif norm_kind == "MANDATORY":
            realization_line = (
                f"- Hình thức thực hiện pháp luật & liên hệ thực tiễn: Đây là quy phạm bắt buộc, được thực hiện thông qua hình thức Thi hành (chấp hành) pháp luật. "
                f"Khi {citizen_name} (tại {loc_ctx}) ở vào hoàn cảnh giả định của Điều {num} {law_disp}, chủ thể phải chủ động thực hiện đầy đủ nghĩa vụ pháp lý bằng hành động tích cực theo đúng yêu cầu của pháp luật."
            )
        elif norm_kind == "CIVIL_SANCTION":
            realization_line = (
                f"- Hình thức thực hiện pháp luật & liên hệ thực tiễn: Đây là quy phạm xác định chế tài/hậu quả pháp lý dân sự, đòi hỏi chủ thể thực hiện thông qua hình thức Tuân thủ pháp luật và Thi hành pháp luật (kết hợp Áp dụng pháp luật khi cơ quan có thẩm quyền giải quyết tranh chấp). "
                f"Khi {citizen_name} (tại {loc_ctx}) xác lập giao dịch hoặc tham gia quan hệ xã hội thuộc phạm vi Điều {num} {law_disp}, chủ thể cần tuân thủ đúng điều kiện luật định và thực hiện nghĩa vụ khắc phục nếu gây thiệt hại để tránh hậu quả pháp lý bất lợi."
            )
        else:
            realization_line = (
                f"- Hình thức thực hiện pháp luật & liên hệ thực tiễn: Khi {citizen_name} (tại {loc_ctx}) tham gia hoặc xác lập giao dịch, quan hệ xã hội thuộc phạm vi Điều {num} {law_disp}, "
                f"chủ thể cần nhận thức và tôn trọng chuẩn mực pháp lý chung để quyền, lợi ích hợp pháp được công nhận và bảo đảm thực thi."
            )

        think_block = (
            "<think>\n"
            f"Phân tích cơ cấu quy phạm pháp luật tại Điều {num} {law_disp} theo chuẩn Barem ĐHBK Đà Nẵng:\n"
            "1. Giả định: Trả lời câu hỏi 'Ai (chủ thể nào)? Khi nào, trong điều kiện hoàn cảnh thực tế nào?'.\n"
            "2. Quy định: Trả lời câu hỏi 'Chủ thể được làm gì, không được làm gì hoặc bắt buộc phải làm gì?' (phân biệt rõ quy phạm trao quyền, bắt buộc và cấm đoán).\n"
            "3. Chế tài: Trả lời câu hỏi 'Hậu quả pháp lý bất lợi nào dự kiến áp dụng?' và đối chiếu đúng hình thức thực hiện pháp luật (Sử dụng, Thi hành hay Tuân thủ pháp luật).\n"
            "</think>\n\n"
        )
        body = (
            "I. NGUYÊN VĂN QUY PHẠM & CĂN CỨ PHÁP LÝ:\n"
            f"- Căn cứ pháp lý: Điều {num} {law_disp} ({art_title_clean}).\n"
            f"- Nội dung phân tích: \"{clause_clean}\".\n\n"
            "II. BÓC TÁCH CƠ CẤU 3 BỘ PHẬN CỦA QUY PHẠM PHÁP LUẬT:\n"
            "1. Bộ phận Giả định:\n"
            f"- Nội dung xác định: {gia_dinh}\n"
            "- Ý nghĩa pháp lý: Giới hạn phạm vi tác động của quy phạm về chủ thể, không gian và điều kiện hoàn cảnh thực tế.\n\n"
            "2. Bộ phận Quy định:\n"
            f"- Nội dung xác định: {quy_dinh}\n"
            "- Ý nghĩa pháp lý: Là bộ phận trung tâm thể hiện ý chí nhà nước, định hướng cách thức xử sự hợp pháp của chủ thể.\n\n"
            "3. Bộ phận Chế tài:\n"
            f"- Nội dung xác định: {che_tai}\n"
            "- Ý nghĩa pháp lý: Thể hiện tính cưỡng chế nhà nước nhằm bảo đảm quy phạm pháp luật được tôn trọng và thực thi nghiêm minh.\n\n"
            "III. NHẬN XÉT KỸ THUẬT LẬP PHÁP & LIÊN HỆ VẬN DỤNG:\n"
            f"- Kỹ thuật thể hiện: {structure_note}\n"
            f"{realization_line}"
        )
        body_key = body.strip()
        if body_key in seen_bodies or ".." in body or ":;" in body or ".\"." in body:
            continue
        full_output = think_block + body
        if not cite_checker.is_clean(full_output):
            continue

        seen_md5.add(norm_md5)
        seen_bodies.add(body_key)
        samples.append({
            "sample_id": f"DUT_15K_TH_{len(samples) + 1:05d}",
            "archetype": "THEORY_CONCEPT",
            "intent_code": "QPPL_STRUCTURE",
            "instruction": _instruction_for("THEORY_CONCEPT", "QPPL_STRUCTURE"),
            "input": query,
            "output": full_output,
            "metadata": {
                "source_type": "CORPUS_QPPL_DISSECTION",
                "article_id": art["article_id"],
                "norm_kind": norm_kind,
            },
        })
        progress_cb(1)

    # --- Subtype B: QHPL_STRUCTURE (650) ---
    sub_b_attempts = 0
    while len(samples) < qppl_target + qhpl_target:
        attempt += 1
        sub_b_attempts += 1
        if sub_b_attempts > qhpl_target * 60:
            raise RuntimeError(f"QHPL_STRUCTURE exhausted unique combinations at {len(samples)}/{qppl_target + qhpl_target}")

        sc = QHPL_DOMAIN_SCENARIOS[sub_b_attempts % len(QHPL_DOMAIN_SCENARIOS)]
        rel_tpl, subj_tpl, obj_tpl, content_tpl, event_desc, legal_ref = sc

        p1 = f"anh {rng.choice(SURNAMES)} {rng.choice(['Văn', 'Đức', 'Minh', 'Quốc', 'Gia', 'Hữu'])} {rng.choice(MALE_GIVEN)}"
        p2 = f"chị {rng.choice(SURNAMES)} {rng.choice(['Thị', 'Ngọc', 'Phương', 'Thanh', 'Thu', 'Bảo'])} {rng.choice(FEMALE_GIVEN)}"
        val = rng.randint(8, 180)
        months = rng.choice([3, 6, 9, 12, 18, 24, 36, 48, 60])
        loc = rng.choice(LOCATIONS)

        rel_str = rel_tpl.format(val=val, months=months)
        subj_str = subj_tpl.format(p1=p1, p2=p2)
        obj_str = obj_tpl.format(val=val, months=months)
        cont_str = content_tpl.format(val=val, months=months, p1=p1, p2=p2)

        qhpl_prompts = [
            f"Tại {loc}, phát sinh quan hệ pháp luật về việc {rel_str} giữa {p1} và {p2}. Hãy phân tích cơ cấu 3 yếu tố (Chủ thể, Khách thể, Nội dung) và sự kiện pháp lý làm phát sinh quan hệ này.",
            f"Bài tập Quan hệ pháp luật: Giữa {p1} và {p2} (tại {loc}) xác lập quan hệ {rel_str}. Anh/chị hãy bóc tách Chủ thể (kèm năng lực chủ thể), Khách thể, Nội dung và Sự kiện pháp lý tương ứng.",
            f"Xét tình huống pháp lý tại {loc}: {p1} và {p2} tham gia quan hệ {rel_str}. Hãy xác định Chủ thể, Khách thể, Nội dung và Sự kiện pháp lý của quan hệ pháp luật trên.",
        ]
        query = rng.choice(qhpl_prompts)
        if ".." in query or ":;" in query:
            continue

        norm_md5 = hashlib.md5(normalize_query_for_hash(query).encode("utf-8")).hexdigest()
        if norm_md5 in seen_md5 or leak_index.check_leakage(query)[0]:
            continue

        think_block = (
            "<think>\n"
            "Phân tích cơ cấu quan hệ pháp luật (QHPL) theo chuẩn Barem môn Pháp luật Đại cương ĐHBK Đà Nẵng:\n"
            "1. Chủ thể QHPL: Xác định các bên tham gia kèm hai thuộc tính bắt buộc của năng lực chủ thể (Năng lực pháp luật và Năng lực hành vi).\n"
            "2. Khách thể QHPL: Xác định lợi ích vật chất, tinh thần hoặc trật tự xã hội mà các bên hướng tới.\n"
            "3. Nội dung QHPL: Bóc tách tổng thể Quyền chủ thể và Nghĩa vụ pháp lý đối ứng của các bên.\n"
            "4. Sự kiện pháp lý: Phân loại rõ hành vi pháp lý hay sự biến pháp lý làm phát sinh quan hệ.\n"
            "</think>\n\n"
        )
        body = (
            "I. CĂN CỨ LÝ LUẬN & PHÁP LÝ:\n"
            "- Giáo trình Pháp luật Đại cương — Chương 4: Quan hệ pháp luật.\n"
            f"- Quy định pháp luật thực định điều chỉnh: {legal_ref}.\n\n"
            "II. PHÂN TÍCH CƠ CẤU 3 YẾU TỐ CẤU THÀNH QUAN HỆ PHÁP LUẬT:\n"
            "1. Chủ thể quan hệ pháp luật:\n"
            f"- Các bên tham gia: {subj_str}.\n"
            "- Điều kiện năng lực chủ thể: Các bên hội đủ cả năng lực pháp luật (khả năng có quyền, nghĩa vụ theo luật định) và năng lực hành vi (khả năng bằng hành vi của mình tự xác lập, thực hiện quyền và nghĩa vụ hợp pháp).\n\n"
            "2. Khách thể quan hệ pháp luật:\n"
            f"- Lợi ích thúc đẩy các bên tham gia quan hệ: {obj_str}.\n\n"
            "3. Nội dung quan hệ pháp luật (Quyền chủ thể và Nghĩa vụ pháp lý):\n"
            f"- {cont_str}.\n\n"
            "III. SỰ KIỆN PHÁP LÝ LÀM PHÁT SINH QUAN HỆ:\n"
            f"- Phân loại và bản chất: {event_desc} (diễn ra tại {loc}), gắn liền với quy phạm pháp luật tại {legal_ref} làm phát sinh quyền và nghĩa vụ ràng buộc giữa các bên."
        )
        body_key = body.strip()
        if body_key in seen_bodies or ".." in body or ":;" in body:
            continue
        full_output = think_block + body
        if not cite_checker.is_clean(full_output):
            continue

        seen_md5.add(norm_md5)
        seen_bodies.add(body_key)
        samples.append({
            "sample_id": f"DUT_15K_TH_{len(samples) + 1:05d}",
            "archetype": "THEORY_CONCEPT",
            "intent_code": "QHPL_STRUCTURE",
            "instruction": _instruction_for("THEORY_CONCEPT", "QHPL_STRUCTURE"),
            "input": query,
            "output": full_output,
            "metadata": {"source_type": "CORPUS_QHPL_DISSECTION"},
        })
        progress_cb(1)

    # --- Subtype C: GENERAL_THEORY & COMPARATIVE JURISPRUDENCE (600) ---
    clean_theory_units: list[dict] = []
    for ch in chunks:
        cand_txt = f"{ch['summary']}\n{ch['barem_content']}"
        if cite_checker.is_clean(cand_txt):
            clean_theory_units.append({
                "unit_id": f"CHUNK_{ch['id']}",
                "chapter": _sanitize_ellipsis_prose(ch["chapter_title"]).rstrip("."),
                "title": _sanitize_ellipsis_prose(ch["section_title"]).rstrip("."),
                "core": _sanitize_ellipsis_prose(ch["barem_content"]),
                "takeaway": _sanitize_ellipsis_prose(ch["summary"]).rstrip("."),
            })
    for th in theories:
        cand_txt = f"{th['content']}\n{th.get('key_takeaways', '')}\n{th.get('common_misconceptions', '')}"
        if cite_checker.is_clean(cand_txt):
            clean_theory_units.append({
                "unit_id": str(th["id"]),
                "chapter": _sanitize_ellipsis_prose(th["chapter_title"]).rstrip("."),
                "title": _sanitize_ellipsis_prose(th["section_title"]).rstrip("."),
                "core": _sanitize_ellipsis_prose(th["content"]),
                "takeaway": _sanitize_ellipsis_prose(th.get("key_takeaways") or th.get("common_misconceptions") or "").rstrip("."),
            })
    for pr in principles:
        cand_txt = str(pr.get("theory_content") or "")
        if len(cand_txt.strip()) > 60 and cite_checker.is_clean(cand_txt):
            clean_theory_units.append({
                "unit_id": str(pr["id"]),
                "chapter": _sanitize_ellipsis_prose(pr["chapter"]).rstrip("."),
                "title": _sanitize_ellipsis_prose(pr["framework_title"]).rstrip("."),
                "core": _sanitize_ellipsis_prose(cand_txt),
                "takeaway": "Nắm vững cấu trúc phân tích từng bước và căn cứ pháp lý cốt lõi khi trình bày bài thi tự luận",
            })

    angles = [
        ("phân tích khái niệm, đặc điểm bản chất và ý nghĩa thực tiễn", "Phân tích toàn diện bản chất lý luận và ý nghĩa vận dụng"),
        ("trình bày nội dung trọng tâm theo chuẩn Barem tự luận và chỉ ra các điểm sinh viên thường nhầm lẫn", "Hệ thống hóa chuẩn Barem và cảnh báo bẫy nhầm lẫn"),
        ("làm rõ cơ sở lý luận, điều kiện áp dụng và lấy tình huống thực tế tại địa phương để minh họa", "Liên hệ cơ sở học thuật với thực tiễn áp dụng pháp luật"),
        ("phân tích mối liên hệ pháp lý và phương pháp nhận diện nhanh trong đề thi học kỳ", "Phương pháp nhận diện cấu trúc đề thi và lập luận chuẩn xác"),
        ("đối chiếu các dấu hiệu pháp lý cốt lõi và vai trò điều chỉnh xã hội của chế định", "Đối chiếu dấu hiệu pháp lý cốt lõi và vai trò điều chỉnh"),
        ("giải thích nguyên tắc vận hành và ý nghĩa bảo vệ quyền, lợi ích hợp pháp của công dân", "Nguyên tắc vận hành và cơ chế bảo đảm quyền công dân"),
    ]
    practical_contexts = [
        "hoạt động tuyên truyền giáo dục pháp luật cho sinh viên kỹ thuật",
        "công tác quản lý hành chính và giải quyết thủ tục công dân",
        "hoạt động giao kết hợp đồng dân sự và thương mại đời sống",
        "công tác phòng ngừa vi phạm pháp luật trong cộng đồng dân cư",
        "thực tiễn bảo đảm trật tự an toàn xã hội và kỷ cương pháp luật",
        "quá trình xây dựng ý thức tôn trọng Hiến pháp và pháp luật",
        "hoạt động bảo vệ quyền con người, quyền và nghĩa vụ cơ bản của công dân",
    ]

    sub_c_attempts = 0
    while len(samples) < target_count:
        attempt += 1
        sub_c_attempts += 1
        if sub_c_attempts > gen_target * 60:
            raise RuntimeError(f"GENERAL_THEORY exhausted unique combinations at {len(samples)}/{target_count}")

        unit = clean_theory_units[sub_c_attempts % len(clean_theory_units)]
        angle_ask, angle_hdr = rng.choice(angles)
        loc = rng.choice(LOCATIONS)
        prac = rng.choice(practical_contexts)

        query = (
            f"Trong chương trình môn Pháp luật Đại cương ({unit['chapter']}), "
            f"anh/chị hãy {angle_ask} đối với chủ đề '{unit['title']}', "
            f"đồng thời liên hệ với {prac} tại {loc}."
        )
        if ".." in query or ":;" in query:
            continue
        norm_md5 = hashlib.md5(normalize_query_for_hash(query).encode("utf-8")).hexdigest()
        if norm_md5 in seen_md5 or leak_index.check_leakage(query)[0]:
            continue

        think_block = (
            "<think>\n"
            f"Phân tích câu hỏi lý luận chuyên đề '{unit['title']}' ({unit['chapter']}) theo Barem ĐHBK Đà Nẵng:\n"
            "1. Định vị chính xác chương mục trong Giáo trình Pháp luật Đại cương và văn bản pháp luật liên quan.\n"
            f"2. Trình bày có hệ thống theo yêu cầu trọng tâm: {angle_hdr}.\n"
            "3. Rút ra lưu ý phân biệt cốt lõi nhằm tránh mất điểm khi làm bài thi kết thúc học phần.\n"
            "</think>\n\n"
        )
        takeaway_txt = unit["takeaway"] or "Phân định chính xác khái niệm, điều kiện chủ thể và căn cứ pháp lý tương ứng"
        body = (
            f"I. ĐỊNH VỊ HỌC THUẬT & CĂN CỨ LÝ LUẬN ({unit['chapter']}):\n"
            f"- Chuyên đề trọng tâm: {unit['title']}.\n"
            "- Nguồn học thuật: Giáo trình Pháp luật Đại cương (chuẩn giảng dạy & đánh giá Khoa CNTT — ĐHBK Đà Nẵng).\n\n"
            f"II. NỘI DUNG PHÂN TÍCH CHI TIẾT ({angle_hdr.upper()}):\n"
            f"{unit['core']}\n\n"
            "III. TỔNG KẾT TRỌNG TÂM & LIÊN HỆ THỰC TIỄN:\n"
            f"- Điểm cốt lõi cần ghi nhớ: {takeaway_txt}.\n"
            f"- Vận dụng thực tiễn đối với {prac} tại {loc}: Các chủ thể khi tham gia quan hệ xã hội liên quan đến '{unit['title'].lower()}' cần thực hiện đúng quyền và nghĩa vụ theo khuôn khổ pháp luật thống nhất của Nhà nước pháp quyền xã hội chủ nghĩa Việt Nam."
        )
        body_key = body.strip()
        if body_key in seen_bodies or ".." in body or ":;" in body or ".\"." in body:
            continue
        full_output = think_block + body
        if not cite_checker.is_clean(full_output):
            continue

        seen_md5.add(norm_md5)
        seen_bodies.add(body_key)
        samples.append({
            "sample_id": f"DUT_15K_TH_{len(samples) + 1:05d}",
            "archetype": "THEORY_CONCEPT",
            "intent_code": "GENERAL_THEORY",
            "instruction": _instruction_for("THEORY_CONCEPT", "GENERAL_THEORY"),
            "input": query,
            "output": full_output,
            "metadata": {"source_type": "TEXTBOOK_GENERAL_THEORY", "unit_id": unit["unit_id"]},
        })
        progress_cb(1)

    return samples


def generate_full_15k_dataset(
    scale: float = 1.0,
    seed: int = 2026,
    train_ratio: float = 0.80,
    out_train: Path = OUT_TRAIN_15K,
    out_val: Path = OUT_VAL_15K,
    out_master: Path = OUT_MASTER_15K,
    log_every: int = 1000,
) -> dict:
    """Orchestrate combinatorial + corpus-grounded generation, 3-layer holdout gate, and 80/20 split."""
    t0 = time.perf_counter()
    rng = random.Random(seed)
    db_path = get_database_path()

    articles, theories, chunks, principles = load_corpus_knowledge(db_path)
    if len(articles) < 205:
        raise RuntimeError(f"Expected 205 statutory articles in law_corpus.db, found {len(articles)}!")

    leak_index = load_holdout_leakage_index()
    cite_checker = FastCitationChecker(articles, db_path=db_path)
    seen_md5: set[str] = set()
    seen_bodies: set[str] = set()

    targets = {k: max(5, int(round(v * scale))) for k, v in DEFAULT_ARCHETYPE_TARGETS.items()}
    total_target = sum(targets.values())
    generated_so_far = 0
    next_milestone = log_every

    def _on_progress(inc: int = 1) -> None:
        nonlocal generated_so_far, next_milestone
        generated_so_far += inc
        if generated_so_far >= next_milestone or generated_so_far == total_target:
            print(f"[INFO] Generated {generated_so_far}/{total_target} samples...", flush=True)
            while next_milestone <= generated_so_far:
                next_milestone += log_every

    print(
        f"[INFO] Initializing VietLawAssist 15K Combinatorial & Corpus-Grounded Engine "
        f"(law_articles={len(articles)}, textbook_theory={len(theories)}, textbook_chunks={len(chunks)}, target={total_target})...",
        flush=True,
    )

    by_arch: dict[str, list[dict]] = {}
    by_arch["INHERIT_MATH"] = generate_inherit_math_samples(
        targets["INHERIT_MATH"], rng, leak_index, seen_md5, seen_bodies, cite_checker, _on_progress
    )
    by_arch["SITUATION_VPPL"] = generate_situation_vppl_samples(
        targets["SITUATION_VPPL"], articles, rng, leak_index, seen_md5, seen_bodies, cite_checker, _on_progress
    )
    by_arch["CRIMINAL_AGE"] = generate_criminal_age_samples(
        targets["CRIMINAL_AGE"], rng, leak_index, seen_md5, seen_bodies, cite_checker, _on_progress
    )
    by_arch["TRUE_FALSE"] = generate_true_false_samples(
        targets["TRUE_FALSE"], articles, theories, chunks, rng, leak_index, seen_md5, seen_bodies, cite_checker, _on_progress
    )
    by_arch["THEORY_CONCEPT"] = generate_theory_concept_samples(
        targets["THEORY_CONCEPT"], articles, theories, chunks, principles, rng, leak_index, seen_md5, seen_bodies, cite_checker, _on_progress
    )

    train_samples: list[dict] = []
    val_samples: list[dict] = []
    master_samples: list[dict] = []

    for arch, bucket in by_arch.items():
        shuffled = list(bucket)
        rng.shuffle(shuffled)
        split_idx = int(round(len(shuffled) * train_ratio))
        train_part = shuffled[:split_idx]
        val_part = shuffled[split_idx:]
        train_samples.extend(train_part)
        val_samples.extend(val_part)
        master_samples.extend(shuffled)

    rng.shuffle(train_samples)
    rng.shuffle(val_samples)

    out_master.parent.mkdir(parents=True, exist_ok=True)
    out_train.write_text(json.dumps(train_samples, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    out_val.write_text(json.dumps(val_samples, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    out_master.write_text(json.dumps(master_samples, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    elapsed = round(time.perf_counter() - t0, 2)
    summary = {
        "master_count": len(master_samples),
        "train_count": len(train_samples),
        "val_count": len(val_samples),
        "archetype_counts": {k: len(v) for k, v in by_arch.items()},
        "train_archetype_counts": dict(Counter(s["archetype"] for s in train_samples)),
        "val_archetype_counts": dict(Counter(s["archetype"] for s in val_samples)),
        "law_articles_loaded": len(articles),
        "elapsed_seconds": elapsed,
        "files": {
            "train": str(out_train),
            "val": str(out_val),
            "master": str(out_master),
        },
    }
    print(
        f"[OK] Exported {len(master_samples)} golden samples "
        f"(train={len(train_samples)}, val={len(val_samples)}) in {elapsed}s.",
        flush=True,
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate 15,000 Golden SFT Samples for VietLawAssist Unified")
    parser.add_argument("--scale", type=float, default=1.0, help="Scale multiplier on 15,000 target (default 1.0)")
    parser.add_argument("--seed", type=int, default=2026, help="Deterministic RNG seed")
    parser.add_argument("--log-every", type=int, default=1000, help="Progress log interval")
    args = parser.parse_args()

    generate_full_15k_dataset(scale=args.scale, seed=args.seed, log_every=args.log_every)
    return 0


if __name__ == "__main__":
    sys.exit(main())
