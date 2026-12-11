"""Export the current read-only corpus catalog with frozen holdout topic guidance.

The current export defaults to runtime_data/corpus_catalog_for_curation.md.
The committed historical reference is `VietLawAssist_Cloud_V2/training/docs/CORPUS_CATALOG_263_FOR_CURATION.md`
for human & external-LLM seed curation (`raw_seeds/*.jsonl`) without exposing
holdout answers or verbatim test prompts into training scripts.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List, Optional

from VietLawAssist_Cloud_V2.data.text_norm import extract_word_tokens, normalize_for_search, normalize_nfc
from VietLawAssist_Cloud_V2.eval.freeze_holdout import DEFAULT_DB_PATH, DEFAULT_HOLDOUT_PATH

_TRAINING_DIR = Path(__file__).resolve().parent
HISTORICAL_CATALOG_PATH = _TRAINING_DIR / "docs" / "CORPUS_CATALOG_263_FOR_CURATION.md"
DEFAULT_CATALOG_PATH = DEFAULT_DB_PATH.with_name("corpus_catalog_for_curation.md")

_GENERIC_CURATION_STOPWORDS = frozenset(
    {
        "phan", "tich", "co", "cau", "cau", "truc", "quy", "pham", "phap", "luat", "quan", "he",
        "vi", "tri", "trinh", "bay", "xac", "dinh", "hoi", "giai", "thich", "nhan",
        "dinh", "sau", "day", "dung", "hay", "sai", "theo", "bo", "dieu", "khoan", "khoan",
        "nam", "2012", "2013", "2014", "2015", "2017", "2018", "2019", "2020", "2021", "2024",
        "hanh", "chinh", "dan", "su", "hinh", "lao", "dong", "hon", "nhan", "gia",
        "anh", "chi", "ong", "ba", "chau", "nguoi", "minh", "hoa", "tuan", "lan",
        "hung", "mai", "binh", "phuong", "tien", "duoc", "khong", "phai", "thanh",
        "tuoi", "thuong", "thuc", "hien", "tinh", "huong", "trach", "nhiem", "ve",
        "cua", "cho", "tai", "trong", "khi", "ma", "tai", "san", "dong", "so", "lai",
        "co", "de", "con", "chat", "gia", "dinh", "chu", "the", "noi", "khach", "bo", "phan",
        "muc", "tieu", "cau", "hoi", "chua", "deu", "moi", "tat", "ca", "tu", "du",
    }
)


def _one_line_summary(text: str, max_len: int = 120) -> str:
    cleaned = " ".join(normalize_nfc(text or "").split())
    cleaned = cleaned.replace("|", "\\|")
    if len(cleaned) <= max_len:
        return cleaned
    cutoff = cleaned[:max_len]
    ws = cutoff.rfind(" ")
    if ws >= int(max_len * 0.5):
        cutoff = cutoff[:ws]
    return cutoff.rstrip(".,;: ") + "..."


def _extract_holdout_topic_keywords(item: Dict[str, Any], max_kw: int = 10) -> str:
    """Extract non-verbatim distinctive topic keywords from a holdout question without exposing answers."""
    q_text = str(item.get("question", ""))
    tokens = extract_word_tokens(q_text, drop_stopwords=True)
    specific: List[str] = []
    fallback: List[str] = []
    seen = set()
    for tok in tokens:
        ascii_low = normalize_for_search(tok)
        if len(ascii_low) <= 2 or ascii_low.isdigit():
            continue
        if re.fullmatch(r"[A-Z]", tok):
            continue
        if ascii_low in seen:
            continue
        seen.add(ascii_low)
        fallback.append(tok)
        if ascii_low not in _GENERIC_CURATION_STOPWORDS:
            specific.append(tok)
    chosen = specific[:max_kw] if specific else fallback[:max_kw]
    return ", ".join(chosen).replace("|", "\\|")


def build_corpus_catalog_markdown(
    *,
    db_path: Path = DEFAULT_DB_PATH,
    holdout_path: Path = DEFAULT_HOLDOUT_PATH,
) -> Dict[str, Any]:
    """Read vietlaw_v2.db (?mode=ro) + holdout_v2.json topics and render Markdown catalog."""
    if not db_path.exists():
        raise FileNotFoundError(f"Corpus database not found: {db_path}")
    if not holdout_path.exists():
        raise FileNotFoundError(f"Holdout file not found: {holdout_path}")

    uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        meta_rows = conn.execute("SELECT key, value FROM corpus_metadata").fetchall()
        meta_map = {str(r["key"]): str(r["value"]) for r in meta_rows}
        corpus_sha = meta_map.get("corpus_sha256", "unknown")

        law_stats = conn.execute(
            """
            SELECT law_code, law_name, COUNT(*) AS total_cnt, SUM(is_active) AS active_cnt
            FROM articles
            GROUP BY law_code, law_name
            ORDER BY law_code
            """
        ).fetchall()

        articles = conn.execute(
            """
            SELECT id, law_code, law_name, article_number, title, content, is_active
            FROM articles
            ORDER BY law_code, article_number
            """
        ).fetchall()

        textbooks = conn.execute(
            """
            SELECT chunk_id, chapter_number, chapter_title, section_title, content, keywords
            FROM textbook_chunks
            ORDER BY chapter_number, chunk_id
            """
        ).fetchall()

        clause_count = int(conn.execute("SELECT COUNT(*) FROM article_clauses").fetchone()[0])
    finally:
        conn.close()

    holdout_data = json.loads(holdout_path.read_text(encoding="utf-8"))
    holdout_items = holdout_data.get("items", [])

    lines: List[str] = [
        "# DANH MỤC THAM CHIẾU KHO LUẬT ĐÓNG BĂNG (VIETLAW_V2 CLEAN 2026) CHO BIÊN SOẠN HẠT GIỐNG V2.2",
        "",
        f"- **Corpus SHA-256:** `{corpus_sha}`",
        f"- **Tổng số điều luật (`articles`):** `{len(articles)}` ({sum(int(r['is_active']) for r in articles)} đang hiệu lực, {sum(1 - int(r['is_active']) for r in articles)} hết hiệu lực lịch sử)",
        f"- **Tổng số khoản/điểm (`article_clauses`):** `{clause_count}`",
        f"- **Tổng số mục giáo trình (`textbook_chunks`):** `{len(textbooks)}`",
        f"- **Tập kiểm thử đóng băng (`holdout_v2.json`):** `{len(holdout_items)}` chủ đề cấm trùng lặp",
        "- **Nguyên tắc biên soạn LIMA v2.2:** Không sao chép/paraphrase các chủ đề trong Mục 4; mỗi `scenario_family_id` tối đa `3` biến thể; đảm bảo `VPPL_ELEMENTS` có `>= 25%` ca không cấu thành VPPL (Điều 20, 21, 22, 23 BLHS 2015, chưa đủ tuổi) và `CIVIL_INHERIT` không viện dẫn Điều 644 khi không có di chúc.",
        "",
        "---",
        "",
        f"## 1. Thống kê {len(law_stats)} Văn bản Pháp luật trong `vietlaw_v2.db`",
        "",
        "| Mã văn bản (`law_code`) | Tên văn bản | Tổng điều | Hiệu lực |",
        "| :--- | :--- | :---: | :---: |",
    ]

    for row in law_stats:
        law_name_clean = str(row["law_name"]).replace("|", "\\|")
        lines.append(
            f"| `{row['law_code']}` | {law_name_clean} | {row['total_cnt']} | {row['active_cnt']} |"
        )

    lines.extend(
        [
            "",
            "---",
            "",
            f"## 2. Danh mục Đầy đủ {len(articles)} Điều luật (`articles`)",
            "",
            "| Mã ID (`doc_id`) | Mã luật | Điều | Hiệu lực | Tiêu đề điều | Tóm tắt 1 dòng |",
            "| :--- | :--- | :---: | :---: | :--- | :--- |",
        ]
    )

    for art in articles:
        status = "ACTIVE" if int(art["is_active"]) == 1 else "INACTIVE"
        title_clean = _one_line_summary(str(art["title"]), max_len=90)
        snip = _one_line_summary(str(art["content"]), max_len=115)
        lines.append(
            f"| `{art['id']}` | `{art['law_code']}` | {art['article_number']} | {status} | {title_clean} | {snip} |"
        )

    lines.extend(
        [
            "",
            "---",
            "",
            f"## 3. Danh mục Đầy đủ {len(textbooks)} Mục Giáo trình (`textbook_chunks`)",
            "",
            "| `chunk_id` | Chương | Tên chương | Tiêu đề mục | Từ khóa / Tóm tắt |",
            "| :--- | :---: | :--- | :--- | :--- |",
        ]
    )

    for tb in textbooks:
        ch_title = _one_line_summary(str(tb["chapter_title"]), max_len=70)
        sec_title = _one_line_summary(str(tb["section_title"]), max_len=85)
        kw_or_snip = _one_line_summary(str(tb["keywords"] or tb["content"]), max_len=95)
        lines.append(
            f"| `{tb['chunk_id']}` | {tb['chapter_number']} | {ch_title} | {sec_title} | {kw_or_snip} |"
        )

    lines.extend(
        [
            "",
            "---",
            "",
            f"## 4. Danh sách Chủ đề / Từ khóa `holdout_v2.json` CẦN TRÁNH TRÙNG LẶP ({len(holdout_items)} câu)",
            "",
            "> **Lưu ý chống rò rỉ dữ liệu:** Bảng dưới chỉ liệt kê mã nhận diện, chế độ, nhãn chủ đề, điều luật đích và từ khóa tình huống để Chatbot/người biên soạn **né tránh** kịch bản trùng; tuyệt đối không chứa đáp án mẫu.",
            "",
            "| Holdout ID | Mode | Abstain? | Căn cứ liên quan | Tags chủ đề | Từ khóa tình huống cần tránh |",
            "| :--- | :--- | :---: | :--- | :--- | :--- |",
        ]
    )

    for it in holdout_items:
        cits = ", ".join(f"`{c}`" for c in (it.get("expected_citations") or [])) or "-"
        tags = ", ".join(str(t) for t in (it.get("tags") or [])) or "-"
        kws = _extract_holdout_topic_keywords(it)
        abs_flag = "YES" if it.get("expect_abstain") else "NO"
        lines.append(
            f"| `{it.get('id', '')}` | `{it.get('mode', '')}` | {abs_flag} | {cits} | {tags} | {kws} |"
        )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 5. Quy chuẩn Định dạng Tệp Hạt giống `raw_seeds/*.jsonl` cho `compile_human_llm_seeds.py`",
            "",
            "Mỗi dòng trong `VietLawAssist_Cloud_V2/training/raw_seeds/*.jsonl` là một đối tượng JSON theo một trong 2 mẫu sau:",
            "",
            "### 5.1. Mẫu Hạt giống SFT (`seed_type: \"sft\"`)",
            "```json",
            "{",
            '  "seed_type": "sft",',
            '  "mode": "VPPL_ELEMENTS",',
            '  "scenario_family_id": "vppl_non_vppl_art22_self_defense_shop",',
            '  "is_vppl": false,',
            '  "question": "Tình huống mới hoàn toàn (khác holdout_v2)...",',
            '  "oracle_doc_ids": ["BLHS2015_D22", "TH_CH06_SEC02_EXCLUSIONS"],',
            '  "hard_distractor_ids": ["BLHS2015_D134", "BLHS2015_D23"],',
            '  "think": "Áp dụng Điều 22 BLHS 2015 vì ... Loại trừ Điều 134 (cố ý gây thương tích) và Điều 23 (tình thế cấp thiết) vì ...",',
            '  "answer": "**Phần 1: ...**\\n...\\n**Phần 2: ...**\\n...\\n**Phần 3: ...**"',
            "}",
            "```",
            "- Với `CIVIL_INHERIT`: truyền thêm `\"case_state\": {...}` (đúng schema `InheritanceCaseState`); trình biên dịch tự chạy `solve_inheritance()` khóa 100% số học, bảng Markdown và chỉ dẫn Điều 644 khi `has_valid_will=true`.",
            "- Với `CRIMINAL_AGE`: truyền thêm `\"age_input\": {...}` (và tùy chọn `\"art_417_applied\": true/false`, `\"offense_date\"`, `\"birth_year\"`); trình biên dịch tự chạy `solve_criminal_age()` khóa 100% kết luận và mức độ tiếng Việt.",
            "- Với `ABSTAIN`: đặt `\"is_abstain\": true`, `\"abstain_reason\": \"ABSTAIN_OUT_OF_CORPUS_LAW\"` (hoặc `\"ABSTAIN_MISSING_ARTICLE\"`), `\"oracle_doc_ids\": []`.",
            "",
            "### 5.2. Mẫu Hạt giống DPO (`seed_type: \"dpo\"`)",
            "```json",
            "{",
            '  "seed_type": "dpo",',
            '  "mode": "CIVIL_INHERIT",',
            '  "scenario_family_id": "dpo_inherit_wrong_644_intestate_hoa",',
            '  "error_category": "INHERIT_ART644_MISAPPLICATION",',
            '  "rejected_source": "llm_counterfactual",',
            '  "question": "Ông Hải và bà Lan có tài sản chung...",',
            '  "case_state": {...},',
            '  "oracle_doc_ids": ["BLDS2015_D612", "BLDS2015_D651"],',
            '  "hard_distractor_ids": ["BLDS2015_D644"],',
            '  "rejected": "... (bắt buộc sai trực tiếp trên chính nhân vật Ông Hải, bà Lan và số tiền của đề bài này; CẤM tiền tố [DPO] )"',
            "}",
            "```",
            "- Với các mode không chạy solver (`VPPL_ELEMENTS`, `QHPL_STRUCTURE`, `QPPL_STRUCTURE`, `TRUE_FALSE`, `GENERAL_THEORY`, `FREE_CHAT`), mẫu `dpo` bắt buộc kèm trường `\"answer\"` (hoặc `\"chosen\"`) làm đáp án chuẩn.",
            "- Hỗ trợ nhập trực tiếp `\"rejected_source\": \"on_policy_c3b\"` từ log lỗi thực tế của checkpoint `C3b`.",
            "",
            "### 5.3. Mục tiêu Khối lượng Tinh gọn LIMA v2.1",
            "- **SFT:** `1,200 - 1,500` mẫu (`~1,350` mẫu: 90% Train / 10% Val tách rời tuyệt đối theo `scenario_family_id`).",
            "- **DPO:** `~400` cặp tương phản (`0%` tiền tố `[DPO] `, `0%` số tiền tĩnh hardcode).",
            "- **Ngân sách độ dài:** `p50 <= 1,300 tokens` (mục tiêu `1,150 - 1,250 tokens`), `truncated_pct <= 5%` ở `max_seq_len=2048`.",
            "",
        ]
    )

    markdown = "\n".join(lines)
    return {
        "markdown": markdown,
        "corpus_sha256": corpus_sha,
        "articles_count": len(articles),
        "clauses_count": clause_count,
        "textbook_count": len(textbooks),
        "holdout_count": len(holdout_items),
    }


def export_corpus_catalog(
    *,
    output_path: Path = DEFAULT_CATALOG_PATH,
    db_path: Path = DEFAULT_DB_PATH,
    holdout_path: Path = DEFAULT_HOLDOUT_PATH,
) -> Dict[str, Any]:
    """Write the selected snapshot catalog and return summary stats."""
    res = build_corpus_catalog_markdown(db_path=db_path, holdout_path=holdout_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(res["markdown"], encoding="utf-8", newline="\n")
    return {
        "output_path": str(output_path),
        "corpus_sha256": res["corpus_sha256"],
        "articles_count": res["articles_count"],
        "clauses_count": res["clauses_count"],
        "textbook_count": res["textbook_count"],
        "holdout_count": res["holdout_count"],
        "size_kb": round(output_path.stat().st_size / 1024.0, 2),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Export frozen vietlaw_v2.db catalog for seed curation.")
    parser.add_argument("--out", type=Path, default=DEFAULT_CATALOG_PATH)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--holdout", type=Path, default=DEFAULT_HOLDOUT_PATH)
    args = parser.parse_args(argv)

    summary = export_corpus_catalog(output_path=args.out, db_path=args.db, holdout_path=args.holdout)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
