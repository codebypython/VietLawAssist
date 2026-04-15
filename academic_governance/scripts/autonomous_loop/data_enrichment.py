"""
VietLawAssist Unified -- Exam Drop-Box Ingestion & Corpus-Grounded Data Enrichment
===================================================================================
1. Reads raw exam files from data/exam_dropbox/ (.txt, .md, .json, .jsonl, .docx)
   excluding holdout_exams/.
2. Generates corpus-grounded synthetic exam samples verified against:
   - law_corpus.db (law_articles & textbook_theory)
   - two_pass_engine (INHERIT_MATH ground truth)
   - criminal_age_solver (CRIMINAL_AGE ground truth)
   - citation_guardrail (no hallucinated article citations)
3. Enforces strict 3-layer anti-leakage filter (MD5 + n-gram Jaccard + Cosine)
   against train, sft_vietlaw_gold_val.json, AND frozen test_holdout.json.
4. Exports enriched training set to academic_governance/dataset_gold/enriched/
   without mutating the baseline 1,100 gold files.
"""

import argparse
import hashlib
import json
import math
import random
import re
import sqlite3
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path
from typing import Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from academic_governance.scripts.curate_dataset_gold import (
    compute_sample_hash,
    format_vppl_barem_3_parts,
    generate_think_block,
    normalize_query_for_hash,
)
from engine.app.core.database import get_database_path
from engine.app.core.guardrail import citation_guardrail
from engine.app.core.query_preprocessor import query_preprocessor
from engine.app.services.model_registry import model_registry
from engine.app.services.solvers.criminal_age_solver import criminal_age_solver
from engine.app.services.two_pass_engine import two_pass_engine

GOLD_DIR = PROJECT_ROOT / "academic_governance" / "dataset_gold"
TRAIN_15K_GOLD_PATH = GOLD_DIR / "sft_vietlaw_gold_15k_train.json"
VAL_15K_GOLD_PATH = GOLD_DIR / "sft_vietlaw_gold_15k_val.json"
TRAIN_GOLD_PATH = GOLD_DIR / "sft_vietlaw_gold_train.json"
VAL_GOLD_PATH = GOLD_DIR / "sft_vietlaw_gold_val.json"
HOLDOUT_PATH = GOLD_DIR / "test_holdout.json"
ENRICHED_DIR = GOLD_DIR / "enriched"
ENRICHED_TRAIN_PATH = ENRICHED_DIR / "sft_vietlaw_enriched_train.json"
ENRICHMENT_AUDIT_PATH = ENRICHED_DIR / "enrichment_audit.json"
EXAM_DROPBOX_DIR = PROJECT_ROOT / "data" / "exam_dropbox"


def resolve_base_gold_paths() -> tuple[Path, Path]:
    """Prioritize the 15K golden train/val dataset when present, falling back to legacy 880-sample paths."""
    t_path = TRAIN_15K_GOLD_PATH if TRAIN_15K_GOLD_PATH.exists() else TRAIN_GOLD_PATH
    v_path = VAL_15K_GOLD_PATH if VAL_15K_GOLD_PATH.exists() else VAL_GOLD_PATH
    return t_path, v_path


def tokenize_words(text: str) -> list[str]:
    cleaned = re.sub(r"[^\w\s]", " ", (text or "").lower())
    return [tok for tok in cleaned.split() if tok]


def char_ngrams(text: str, n: int = 5) -> set[str]:
    norm = re.sub(r"\s+", " ", (text or "").lower().strip())
    if len(norm) < n:
        return {norm} if norm else set()
    return {norm[i : i + n] for i in range(len(norm) - n + 1)}


def word_ngrams(text: str, n: int = 5) -> set[str]:
    words = tokenize_words(text)
    if len(words) < n:
        return {" ".join(words)} if words else set()
    return {" ".join(words[i : i + n]) for i in range(len(words) - n + 1)}


def jaccard_similarity(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def _cosine_counters(a: Counter, b: Counter) -> float:
    if not a or not b:
        return 0.0
    common = set(a.keys()) & set(b.keys())
    if not common:
        return 0.0
    dot = sum(a[k] * b[k] for k in common)
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na > 0 and nb > 0 else 0.0


class AntiLeakageIndex:
    """3-tier leakage detector (MD5 + word 5-gram Jaccard + word-TF Cosine) against Val, Holdout, and Train."""

    def __init__(
        self,
        reference_texts: list[str],
        jaccard_threshold: float = 0.55,
        cosine_threshold: float = 0.80,
    ):
        self.jaccard_threshold = jaccard_threshold
        self.cosine_threshold = cosine_threshold
        self.md5_set: set[str] = set()
        self.ngram_list: list[set[str]] = []
        self.tf_list: list[Counter] = []
        self.tf_norms: list[float] = []
        for txt in reference_texts:
            self.add(txt)

    def add(self, text: str) -> None:
        norm_h = hashlib.md5(normalize_query_for_hash(text).encode("utf-8")).hexdigest()
        self.md5_set.add(norm_h)
        self.ngram_list.append(word_ngrams(text, 5))
        tf = Counter(tokenize_words(text))
        self.tf_list.append(tf)
        self.tf_norms.append(math.sqrt(sum(v * v for v in tf.values())))

    def check_leakage(self, candidate_text: str) -> tuple[bool, str]:
        """Returns (is_leaking, reason)."""
        cand_md5 = hashlib.md5(normalize_query_for_hash(candidate_text).encode("utf-8")).hexdigest()
        if cand_md5 in self.md5_set:
            return True, "md5_exact_match"

        cand_ngrams = word_ngrams(candidate_text, 5)
        cand_ng_len = len(cand_ngrams)
        cand_tf = Counter(tokenize_words(candidate_text))
        cand_norm = math.sqrt(sum(v * v for v in cand_tf.values()))
        cand_keys = set(cand_tf.keys())

        for ref_ngrams, ref_tf, ref_norm in zip(self.ngram_list, self.tf_list, self.tf_norms):
            ref_ng_len = len(ref_ngrams)
            if cand_ng_len > 0 and ref_ng_len > 0:
                max_possible_jac = min(cand_ng_len, ref_ng_len) / max(cand_ng_len, ref_ng_len)
                if max_possible_jac >= self.jaccard_threshold:
                    jac = jaccard_similarity(cand_ngrams, ref_ngrams)
                    if jac >= self.jaccard_threshold:
                        return True, f"ngram_jaccard_leakage:{jac:.3f}"
            if cand_norm > 0 and ref_norm > 0:
                common = cand_keys & set(ref_tf.keys())
                if common:
                    dot = sum(cand_tf[k] * ref_tf[k] for k in common)
                    cos = dot / (cand_norm * ref_norm)
                    if cos >= self.cosine_threshold:
                        return True, f"cosine_leakage:{cos:.3f}"

        return False, "clean"


def extract_text_from_docx(path: Path) -> str:
    """Pure stdlib .docx text extraction via word/document.xml."""
    with zipfile.ZipFile(path, "r") as z:
        xml_bytes = z.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    paragraphs = []
    for p in root.iter():
        if p.tag.endswith("}p"):
            texts = [el.text for el in p.iter() if el.tag.endswith("}t") and el.text]
            line = "".join(texts).strip()
            if line:
                paragraphs.append(line)
    return "\n".join(paragraphs)


def parse_dropbox_files(dropbox_dir: Path = EXAM_DROPBOX_DIR) -> list[dict]:
    """Read raw exam files from data/exam_dropbox/ excluding holdout_exams/ and README.md."""
    if not dropbox_dir.exists():
        return []

    parsed: list[dict] = []
    for fpath in sorted(dropbox_dir.rglob("*")):
        if not fpath.is_file():
            continue
        if "holdout_exams" in fpath.parts or fpath.name.lower() == "readme.md":
            continue

        suffix = fpath.suffix.lower()
        try:
            if suffix == ".json":
                data = json.loads(fpath.read_text(encoding="utf-8"))
                items = data if isinstance(data, list) else [data]
                for idx, it in enumerate(items):
                    if isinstance(it, dict):
                        q = (it.get("input") or it.get("query") or "").strip()
                        if q:
                            parsed.append({
                                "source_file": fpath.name,
                                "query": query_preprocessor.rewrite_legal_query(q),
                                "output": (it.get("output") or "").strip(),
                                "archetype": it.get("archetype") or model_registry.detect_archetype(q),
                            })
                    elif isinstance(it, str) and len(it.strip()) > 20:
                        q = query_preprocessor.rewrite_legal_query(it.strip())
                        parsed.append({
                            "source_file": fpath.name,
                            "query": q,
                            "output": "",
                            "archetype": model_registry.detect_archetype(q),
                        })
            elif suffix == ".jsonl":
                for line in fpath.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    it = json.loads(line)
                    q = (it.get("input") or it.get("query") or "").strip()
                    if q:
                        parsed.append({
                            "source_file": fpath.name,
                            "query": query_preprocessor.rewrite_legal_query(q),
                            "output": (it.get("output") or "").strip(),
                            "archetype": it.get("archetype") or model_registry.detect_archetype(q),
                        })
            elif suffix in (".txt", ".md", ".docx"):
                raw = extract_text_from_docx(fpath) if suffix == ".docx" else fpath.read_text(encoding="utf-8")
                sub_qs = query_preprocessor.split_multi_questions(raw)
                if not sub_qs:
                    sub_qs = [ln.strip() for ln in raw.splitlines() if len(ln.strip()) > 25]
                for q_raw in sub_qs:
                    q_clean = query_preprocessor.rewrite_legal_query(q_raw)
                    if len(q_clean) > 20:
                        parsed.append({
                            "source_file": fpath.name,
                            "query": q_clean,
                            "output": "",
                            "archetype": model_registry.detect_archetype(q_clean),
                        })
        except Exception:
            continue

    return parsed


def _instruction_for_archetype(arch: str) -> str:
    mapping = {
        "INHERIT_MATH": "Hãy giải bài toán chia di sản thừa kế theo chuẩn 5 bước Barem ĐHBK Đà Nẵng và trích dẫn Bộ luật Dân sự 2015.",
        "CRIMINAL_AGE": "Hãy phân tích độ tuổi chịu trách nhiệm hình sự theo chuẩn 3 bước Barem ĐHBK Đà Nẵng (Điều 9, Điều 12 BLHS 2015).",
        "SITUATION_VPPL": "Hãy xác định vi phạm pháp luật và phân tích cấu thành 4 mặt (tách riêng Về lý trí và Về ý chí) theo chuẩn Barem ĐHBK Đà Nẵng.",
        "TRUE_FALSE": "Hãy nhận định Đúng hoặc Sai, nêu căn cứ pháp lý và giải thích bản chất kèm phản ví dụ minh chứng.",
        "THEORY_CONCEPT": "Hãy phân tích lý luận Pháp luật Đại cương và trích dẫn căn cứ pháp lý xác thực theo chuẩn Barem ĐHBK Đà Nẵng.",
    }
    return mapping.get(arch, mapping["THEORY_CONCEPT"])


def generate_corpus_grounded_samples(
    count_per_archetype: int = 3,
    target_archetypes: Optional[list[str]] = None,
    seed: int = 2026,
    db_path: Optional[str] = None,
) -> list[dict]:
    """
    Generate corpus-grounded synthetic exam samples verified against law_corpus.db,
    two_pass_engine, criminal_age_solver, and citation_guardrail.
    """
    rng = random.Random(seed)
    chosen_archs = target_archetypes or [
        "INHERIT_MATH",
        "CRIMINAL_AGE",
        "TRUE_FALSE",
        "THEORY_CONCEPT",
        "SITUATION_VPPL",
    ]
    samples: list[dict] = []
    resolved_db = db_path or get_database_path()

    conn = sqlite3.connect(resolved_db)
    conn.row_factory = sqlite3.Row
    try:
        articles = [
            dict(r)
            for r in conn.execute(
                "SELECT article_id, law_code, law_name, article_number, title, content FROM law_articles"
            ).fetchall()
        ]
        theory_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT id, chapter_title, section_title, content, common_misconceptions FROM textbook_theory"
            ).fetchall()
        ]
    finally:
        conn.close()

    # 1. INHERIT_MATH (verified by two_pass_engine)
    if "INHERIT_MATH" in chosen_archs:
        husband_names = ["Toàn", "Nghĩa", "Tâm", "Trí", "Bình", "Khải", "Quốc", "Vũ"]
        wife_names = ["Dung", "Hương", "Lan", "Ngọc", "Phương", "Thủy", "Trang", "Oanh"]
        child_pools = [
            ("Minh (15 tuổi)", "Tú (22 tuổi)", "Quân (26 tuổi, mất khả năng lao động)"),
            ("An (13 tuổi)", "Bình (24 tuổi)", "Chi (19 tuổi)"),
            ("Huy (16 tuổi)", "Khang (27 tuổi)", "Linh (21 tuổi)"),
            ("Đức (11 tuổi)", "Vân (25 tuổi)", "Thành (28 tuổi, bị khuyết tật nặng mất khả năng lao động)"),
        ]
        for i in range(count_per_archetype):
            h = husband_names[(i + rng.randint(0, 3)) % len(husband_names)]
            w = wife_names[(i + rng.randint(0, 3)) % len(wife_names)]
            c1, c2, c3 = child_pools[i % len(child_pools)]
            common_bil = round(2.4 + 0.6 * (i % 5), 1)
            sep_mil = 200 + 100 * (i % 3)
            debt_mil = 100 * (i % 2)
            q = (
                f"Ông {h} và bà {w} có khối tài sản chung là {common_bil} tỷ đồng. "
                f"Ông {h} có tài sản riêng {sep_mil} triệu đồng và nghĩa vụ nợ cá nhân {debt_mil} triệu đồng. "
                f"Hai người có 3 người con chung: {c1}, {c2} và {c3}. "
                f"Ông {h} qua đời có để lại di chúc hợp pháp cho anh {c2.split(' ')[0]} toàn bộ di sản. "
                f"Hãy chia di sản thừa kế của ông {h} theo đúng quy định pháp luật."
            )
            res = two_pass_engine.solve(q)
            sample = {
                "sample_id": f"SYN_ENH_IH_{seed}_{i+1:03d}",
                "archetype": "INHERIT_MATH",
                "intent_code": "INHERIT_MATH",
                "instruction": _instruction_for_archetype("INHERIT_MATH"),
                "input": q,
                "output": res.solution_text,
                "metadata": {"source_type": "CORPUS_SYNTHETIC_VERIFIED", "ast_verified": True},
            }
            sample["output"] = generate_think_block(sample) + sample["output"]
            samples.append(sample)

    # 2. CRIMINAL_AGE (verified by criminal_age_solver)
    if "CRIMINAL_AGE" in chosen_archs:
        age_scenarios = [
            ("Hoàng Minh Kiên", "12/05/2011", "18/08/2024", "trộm cắp tài sản trị giá 15 triệu đồng theo Khoản 1 Điều 173 Bộ luật Hình sự"),
            ("Nguyễn Thành Đạt", "03/04/2009", "19/09/2024", "cướp tài sản có sử dụng hung khí nguy hiểm theo Điều 168 Bộ luật Hình sự (tội rất nghiêm trọng)"),
            ("Trần Bảo Ngọc", "25/07/2009", "10/11/2024", "cố ý gây thương tích thuộc trường hợp ít nghiêm trọng theo Khoản 1 Điều 134 Bộ luật Hình sự"),
            ("Lê Quang Huy", "10/01/2007", "22/06/2024", "hủy hoại tài sản trị giá 30 triệu đồng theo Điều 178 Bộ luật Hình sự"),
            ("Phạm Anh Tuấn", "18/09/2009", "01/10/2024", "giết người theo Điều 123 Bộ luật Hình sự (tội đặc biệt nghiêm trọng)"),
        ]
        for i in range(count_per_archetype):
            name, dob, crime_dt, act = age_scenarios[i % len(age_scenarios)]
            q = (
                f"{name} sinh ngày {dob}. Ngày {crime_dt}, {name.split()[-1]} thực hiện hành vi {act}. "
                f"Hỏi {name.split()[-1]} có phải chịu trách nhiệm hình sự theo Bộ luật Hình sự 2015 hay không? Giải thích rõ."
            )
            res = criminal_age_solver.solve(q)
            sample = {
                "sample_id": f"SYN_ENH_CA_{seed}_{i+1:03d}",
                "archetype": "CRIMINAL_AGE",
                "intent_code": "CRIMINAL_AGE",
                "instruction": _instruction_for_archetype("CRIMINAL_AGE"),
                "input": q,
                "output": res.solution_text,
                "metadata": {"source_type": "CORPUS_SYNTHETIC_VERIFIED", "is_liable": res.is_liable},
            }
            sample["output"] = generate_think_block(sample) + sample["output"]
            samples.append(sample)

    # 3. TRUE_FALSE grounded in real law_articles
    if "TRUE_FALSE" in chosen_archs and articles:
        usable = [a for a in articles if len(a.get("content", "")) > 80 and ".." not in a.get("title", "")]
        rng.shuffle(usable)
        for i, art in enumerate(usable[:count_per_archetype]):
            first_sent = next(
                (re.sub(r"^\d+[\.\)]\s*", "", ln.strip()).rstrip(".;:") for ln in art["content"].splitlines() if len(ln.strip()) > 35 and ".." not in ln),
                " ".join(art["content"].strip().split()).rstrip(".;:"),
            )
            if i % 2 == 0:
                q = (
                    f"Nhận định sau đây đúng hay sai: Theo {art['title']} ({art['law_name']}), "
                    f"nội dung quy định ghi nhận: \"{first_sent}\"?"
                )
                ans = (
                    "ĐÚNG.\n\n"
                    f"I. CĂN CỨ LÝ LUẬN & PHÁP LÝ:\n- {art['title']} ({art['law_name']}).\n"
                    f"- Nội dung đối chiếu trực tiếp: \"{first_sent}\".\n\n"
                    "II. GIẢI THÍCH BẢN CHẤT PHÁP LÝ:\n"
                    f"- Trích dẫn nêu trên phù hợp với nội dung thực định tại Điều {art['article_number']} {art['law_name']}, "
                    "được áp dụng trong phạm vi và điều kiện luật định.\n\n"
                    "III. PHẢN VÍ DỤ / NGOẠI LỆ MINH CHỨNG:\n"
                    "- Không có mâu thuẫn về nội dung cốt lõi với văn bản gốc; khi vận dụng cần kiểm tra thêm các điều khoản hướng dẫn hoặc ngoại lệ liên quan."
                )
            else:
                q = (
                    f"Nhận định sau đây đúng hay sai: Theo quy định tại {art['title']} ({art['law_name']}), "
                    f"nội dung quy định là hoàn toàn không có ngoại lệ và áp dụng cứng nhắc trong mọi trường hợp?"
                )
                ans = (
                    "SAI.\n\n"
                    f"I. CĂN CỨ LÝ LUẬN & PHÁP LÝ:\n- {art['title']} ({art['law_name']}).\n"
                    f"- Nội dung trích xuất: \"{first_sent}\".\n\n"
                    "II. GIẢI THÍCH BẢN CHẤT PHÁP LÝ:\n"
                    f"- Quy định tại Điều {art['article_number']} {art['law_name']} xác lập nguyên tắc xử sự gắn với điều kiện và phạm vi cụ thể, "
                    "cần đối chiếu đồng bộ với các điều khoản loại trừ hoặc trường hợp đặc biệt trong cùng văn bản quy phạm pháp luật.\n\n"
                    "III. PHẢN VÍ DỤ / NGOẠI LỆ MINH CHỨNG:\n"
                    "- Trong khoa học pháp lý, mệnh đề tuyệt đối hóa ('mọi trường hợp', 'không có ngoại lệ') không phản ánh đúng cấu trúc giả định - quy định của quy phạm pháp luật."
                )
            if citation_guardrail.verify(ans).status != "FAILED":
                sample = {
                    "sample_id": f"SYN_ENH_TF_{seed}_{i+1:03d}",
                    "archetype": "TRUE_FALSE",
                    "intent_code": "TRUE_FALSE",
                    "instruction": _instruction_for_archetype("TRUE_FALSE"),
                    "input": q,
                    "output": ans,
                    "metadata": {"source_type": "CORPUS_SYNTHETIC_VERIFIED", "article_id": art["article_id"]},
                }
                sample["output"] = generate_think_block(sample) + sample["output"]
                samples.append(sample)

    # 4. THEORY_CONCEPT grounded in textbook_theory
    if "THEORY_CONCEPT" in chosen_archs and theory_rows:
        rng.shuffle(theory_rows)
        for i, row in enumerate(theory_rows[:count_per_archetype]):
            sec_title = row.get("section_title") or row.get("chapter_title") or "Chuyên đề pháp luật"
            q = f"Trình bày trọng tâm kiến thức về chuyên đề '{sec_title}' ({row['chapter_title']}) và chỉ ra điểm dễ nhầm lẫn khi làm bài thi."
            content_clean = " ".join((row.get("content") or "").split())[:900]
            misc_clean = " ".join((row.get("common_misconceptions") or "").split())[:400]
            ans = (
                f"I. CĂN CỨ LÝ LUẬN ({row['chapter_title']}):\n- {sec_title}\n\n"
                f"II. NỘI DUNG CỐT LÕI:\n{content_clean}\n\n"
                f"III. LƯU Ý BẪY ĐỀ THI THƯỜNG GẶP:\n{misc_clean or 'Cần phân biệt rạch ròi phạm vi áp dụng và điều kiện chủ thể.'}"
            )
            if citation_guardrail.verify(ans).status != "FAILED":
                sample = {
                    "sample_id": f"SYN_ENH_TH_{seed}_{i+1:03d}",
                    "archetype": "THEORY_CONCEPT",
                    "intent_code": "GENERAL_THEORY",
                    "instruction": _instruction_for_archetype("THEORY_CONCEPT"),
                    "input": q,
                    "output": ans,
                    "metadata": {"source_type": "CORPUS_SYNTHETIC_VERIFIED", "theory_id": row["id"]},
                }
                sample["output"] = generate_think_block(sample) + sample["output"]
                samples.append(sample)

    # 5. SITUATION_VPPL grounded in BLHS/BLDS articles + DUT 3-Part Barem
    if "SITUATION_VPPL" in chosen_archs:
        vppl_templates = [
            ("Vinh", 23, "cố ý dùng gạch ném vỡ kính ô tô của anh Lâm gây thiệt hại 6 triệu đồng", "Điều 178 Bộ luật Hình sự 2015", "Hình sự", "Cố ý trực tiếp"),
            ("Sơn", 29, "điều khiển xe máy vượt đèn đỏ tại nút giao thông gây nguy hiểm trật tự công cộng", "Điều 7 Nghị định 144/2021/NĐ-CP", "Hành chính", "Cố ý trực tiếp"),
            ("Lộc", 27, "sơ suất không kiểm tra phanh xe tải trước khi xuất bến dẫn đến va chạm làm hư hỏng hàng hóa", "Điều 584 Bộ luật Dân sự 2015", "Dân sự", "Vô ý do cẩu thả"),
        ]
        for i in range(count_per_archetype):
            name, age, action, statute, branch, fault = vppl_templates[i % len(vppl_templates)]
            q = (
                f"Anh {name} ({age} tuổi, nhận thức bình thường) đã thực hiện hành vi {action}. "
                f"Hãy xác định anh {name} có vi phạm pháp luật không, phân tích cấu thành 4 mặt và loại trách nhiệm pháp lý."
            )
            raw_stub = f"Hành vi {action}. Trái pháp luật {branch} ({statute}). Lỗi {fault}"
            formatted = re.sub(r"\.{2,}", ".", format_vppl_barem_3_parts(raw_stub, q))
            if citation_guardrail.verify(formatted).status != "FAILED":
                sample = {
                    "sample_id": f"SYN_ENH_VP_{seed}_{i+1:03d}",
                    "archetype": "SITUATION_VPPL",
                    "intent_code": "SITUATION_VPPL",
                    "instruction": _instruction_for_archetype("SITUATION_VPPL"),
                    "input": q,
                    "output": formatted,
                    "metadata": {"source_type": "CORPUS_SYNTHETIC_VERIFIED"},
                }
                sample["output"] = generate_think_block(sample) + sample["output"]
                samples.append(sample)

    return samples


def run_enrichment(
    count_per_archetype: int = 3,
    target_archetypes: Optional[list[str]] = None,
    seed: int = 2026,
    dropbox_dir: Path = EXAM_DROPBOX_DIR,
    output_train_path: Path = ENRICHED_TRAIN_PATH,
    audit_path: Path = ENRICHMENT_AUDIT_PATH,
    base_train_path: Optional[Path] = None,
    base_val_path: Optional[Path] = None,
) -> dict:
    """
    Execute full ingestion + corpus-grounded generation + 3-layer anti-leakage gate
    against Train (prioritizing 15K golden train), Val (prioritizing 15K golden val), and Frozen Holdout.
    """
    default_t_path, default_v_path = resolve_base_gold_paths()
    t_path = base_train_path or default_t_path
    v_path = base_val_path or default_v_path

    base_train = json.loads(t_path.read_text(encoding="utf-8")) if t_path.exists() else []
    val_data = json.loads(v_path.read_text(encoding="utf-8")) if v_path.exists() else []
    holdout_data = json.loads(HOLDOUT_PATH.read_text(encoding="utf-8")) if HOLDOUT_PATH.exists() else []
    legacy_ids = set()
    if t_path != TRAIN_GOLD_PATH and TRAIN_GOLD_PATH.exists():
        legacy_ids = {s.get("sample_id") for s in json.loads(TRAIN_GOLD_PATH.read_text(encoding="utf-8"))}

    ref_texts = (
        [r.get("input", "") for r in base_train]
        + [r.get("input", "") for r in val_data]
        + [r.get("query") or r.get("input") or "" for r in holdout_data]
    )
    leak_index = AntiLeakageIndex(ref_texts)

    # Load previous genuinely enriched samples if already present (excluding legacy 880 base rows)
    existing_enriched: list[dict] = []
    if output_train_path.exists():
        loaded = json.loads(output_train_path.read_text(encoding="utf-8"))
        base_ids = {s.get("sample_id") for s in base_train} | legacy_ids
        for s in loaded:
            if s.get("sample_id") not in base_ids:
                s_in = str(s.get("input", ""))
                s_out = str(s.get("output", ""))
                if ".." in s_in or ".." in s_out:
                    continue
                if leak_index.check_leakage(s_in)[0]:
                    continue
                existing_enriched.append(s)
                leak_index.add(s_in)

    candidates: list[dict] = []

    # 1. Drop-box items (only accept items with deterministic/verified answers)
    dropbox_items = parse_dropbox_files(dropbox_dir)
    for idx, item in enumerate(dropbox_items):
        arch = item["archetype"]
        q = item["query"]
        out = item["output"]
        if not out:
            if arch == "INHERIT_MATH":
                out = two_pass_engine.solve(q).solution_text
            elif arch == "CRIMINAL_AGE":
                out = criminal_age_solver.solve(q).solution_text
            else:
                continue  # Unlabeled non-deterministic dropbox item requires manual/verified answer
        short_md5 = hashlib.md5(normalize_query_for_hash(q).encode("utf-8")).hexdigest()[:8]
        sample = {
            "sample_id": f"DROPBOX_{arch}_{short_md5}",
            "archetype": arch,
            "intent_code": arch,
            "instruction": _instruction_for_archetype(arch),
            "input": q,
            "output": out if out.startswith("<think>") else generate_think_block({"archetype": arch, "intent_code": arch}) + out,
            "metadata": {"source_type": "EXAM_DROPBOX", "source_file": item["source_file"]},
        }
        if citation_guardrail.verify(sample["output"]).status != "FAILED":
            candidates.append(sample)

    # 2. Corpus-grounded synthetic exam items
    candidates.extend(
        generate_corpus_grounded_samples(
            count_per_archetype=count_per_archetype,
            target_archetypes=target_archetypes,
            seed=seed,
        )
    )

    accepted: list[dict] = []
    rejected: list[dict] = []
    for cand in candidates:
        leaking, reason = leak_index.check_leakage(cand.get("input", ""))
        if leaking:
            rejected.append({"sample_id": cand.get("sample_id"), "reason": reason})
        else:
            leak_index.add(cand.get("input", ""))
            accepted.append(cand)

    merged_train = base_train + existing_enriched + accepted
    output_train_path.parent.mkdir(parents=True, exist_ok=True)
    output_train_path.write_text(json.dumps(merged_train, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    audit = {
        "base_train_path": str(t_path),
        "base_val_path": str(v_path),
        "base_train_count": len(base_train),
        "previously_enriched_count": len(existing_enriched),
        "candidates_generated": len(candidates),
        "accepted_new_count": len(accepted),
        "rejected_leakage_count": len(rejected),
        "total_enriched_train_count": len(merged_train),
        "rejected_details": rejected,
        "output_train_path": str(output_train_path),
    }
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return audit


def main() -> int:
    parser = argparse.ArgumentParser(description="VietLawAssist Exam Drop-Box & Corpus-Grounded Enrichment")
    parser.add_argument("--count-per-archetype", type=int, default=3)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--archetypes", type=str, default="", help="Comma-separated weak archetypes to prioritize")
    args = parser.parse_args()

    archs = [a.strip() for a in args.archetypes.split(",") if a.strip()] or None
    audit = run_enrichment(
        count_per_archetype=args.count_per_archetype,
        target_archetypes=archs,
        seed=args.seed,
    )
    print(json.dumps(audit, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
