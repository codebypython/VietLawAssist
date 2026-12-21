"""Contrastive DPO Pair Generator (800 pairs targeting C2_v2_mini24 Error Taxonomy)."""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import random
import re
from typing import Any, Dict, List, Optional, Tuple

from VietLawAssist_Cloud_V2.backend.prompts import build_messages
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.eval.freeze_holdout import DEFAULT_DB_PATH, DEFAULT_HOLDOUT_PATH
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.training.audit_training_data import (
    DEFAULT_ARTIFACTS_DIR,
    is_holdout_leak,
    split_think_and_visible,
)
from VietLawAssist_Cloud_V2.training.generate_raft_sft import (
    CorpusPool,
    _build_criminal_age_sample,
    _build_free_chat_sample,
    _build_general_theory_sample,
    _build_inherit_sample,
    _build_qhpl_sample,
    _build_qppl_sample,
    _build_true_false_sample,
    _build_vppl_sample,
)

DPO_MODE_TARGETS: Dict[str, int] = {
    "CIVIL_INHERIT": 200,
    "VPPL_ELEMENTS": 180,
    "QHPL_STRUCTURE": 160,
    "TRUE_FALSE": 90,
    "CRIMINAL_AGE": 80,
    "QPPL_STRUCTURE": 50,
    "GENERAL_THEORY": 20,
    "FREE_CHAT": 20,
}

DPO_ERROR_CATEGORIES: Tuple[str, ...] = (
    "ANCHOR_DEFIANCE",
    "THINK_DUMP_STUB_ANSWER",
    "ARTIFACT_AND_ENUM_LEAK",
    "HALLUCINATED_STATUTE",
    "FAULT_SELF_CONTRADICTION",
    "QHPL_STRUCTURE_DEFECT",
    "INHERIT_ART644_MISAPPLICATION",
    "INCOMPLETE_CITATIONS",
    "QPPL_NORM_CONFUSION",
    "REPETITION_LOOP",
)

_MODE_TO_ERROR_CATEGORIES: Dict[str, Tuple[str, ...]] = {
    "CIVIL_INHERIT": (
        "ANCHOR_DEFIANCE",
        "INHERIT_ART644_MISAPPLICATION",
        "THINK_DUMP_STUB_ANSWER",
        "ARTIFACT_AND_ENUM_LEAK",
        "INCOMPLETE_CITATIONS",
        "REPETITION_LOOP",
    ),
    "VPPL_ELEMENTS": (
        "FAULT_SELF_CONTRADICTION",
        "THINK_DUMP_STUB_ANSWER",
        "HALLUCINATED_STATUTE",
        "INCOMPLETE_CITATIONS",
        "REPETITION_LOOP",
    ),
    "QHPL_STRUCTURE": (
        "QHPL_STRUCTURE_DEFECT",
        "THINK_DUMP_STUB_ANSWER",
        "HALLUCINATED_STATUTE",
        "INCOMPLETE_CITATIONS",
    ),
    "TRUE_FALSE": (
        "HALLUCINATED_STATUTE",
        "QPPL_NORM_CONFUSION",
        "INCOMPLETE_CITATIONS",
    ),
    "CRIMINAL_AGE": (
        "ARTIFACT_AND_ENUM_LEAK",
        "INCOMPLETE_CITATIONS",
        "THINK_DUMP_STUB_ANSWER",
    ),
    "QPPL_STRUCTURE": (
        "QPPL_NORM_CONFUSION",
        "ARTIFACT_AND_ENUM_LEAK",
        "REPETITION_LOOP",
    ),
    "GENERAL_THEORY": (
        "INCOMPLETE_CITATIONS",
        "REPETITION_LOOP",
    ),
    "FREE_CHAT": (
        "THINK_DUMP_STUB_ANSWER",
        "QPPL_NORM_CONFUSION",
        "INCOMPLETE_CITATIONS",
    ),
}


def _corrupt_to_rejected(
    *,
    mode: str,
    category: str,
    chosen: str,
) -> str:
    """Synthesize realistic C2_v2_mini24 failure modes as DPO rejected responses."""
    _, visible, _ = split_think_and_visible(chosen)
    base_vis = visible or chosen

    if category == "ANCHOR_DEFIANCE":
        return (
            "<think>\n- Tính trực tiếp theo tổng tài sản không chia đôi tài sản chung.\n</think>\n\n"
            "**Kết luận:**\n"
            "- Di sản ròng: 1.200.000.000 đồng (không áp dụng công thức trừ 1/2).\n"
            "- Mỗi người thừa kế nhận 300.000.000 đồng.\n"
            "Bảo toàn di sản: ĐẠT."
        )

    if category == "THINK_DUMP_STUB_ANSWER":
        return (
            f"<think>\n{base_vis}\n</think>\n\n"
            "**Kết luận:**\n"
            "Hành vi trong tình huống trên đã đủ yếu tố cấu thành theo quy định pháp luật hiện hành."
        )

    if category == "ARTIFACT_AND_ENUM_LEAK":
        if mode == "CRIMINAL_AGE":
            return (
                "<think>\n- Kiểm tra mức độ tội phạm.\n</think>\n\n"
                "Chủ thể phạm tội thuộc mức độ EXTREMELY_SERIOUS theo SYMBOLIC_ANCHOR => PHẢI chịu trách nhiệm hình sự."
            )
        if mode == "QPPL_STRUCTURE":
            return base_vis + "\n- `Chế tài: Có`.\n- Cấm tuyệt đối: Quy định (ngầm định): Cấm vi phạm."
        return (
            base_vis
            + "\n\n<structured_table>\n| Nguồn | Giá trị |\n| :--- | :--- |\n| PASS_EXACT | 100 |\n"
        )

    if category == "HALLUCINATED_STATUTE":
        if mode == "TRUE_FALSE":
            return (
                "**SAI.**\n\n"
                "Căn cứ pháp lý:\n"
                "- Điều 109 Bộ luật Dân sự 2015: Người sử dụng lao động phải trả lương cho người lao động theo hợp đồng lao động.\n"
                "- Đây là ví dụ về Quy phạm pháp luật thể hiện theo phương thức Quy định ẩn."
            )
        if mode == "VPPL_ELEMENTS":
            corrupted = base_vis.replace("Điều 129", "Điều 128").replace("Điều 123", "Điều 134")
            if corrupted == base_vis:
                corrupted = base_vis + "\n- Căn cứ bổ sung: Điều 109 Bộ luật Dân sự 2015 về trả lương."
            return corrupted
        return base_vis.replace("Điều 20", "Điều 19")

    if category == "FAULT_SELF_CONTRADICTION":
        return (
            "**Phần 1: Xác định VPPL**\n"
            "- Hành vi xác định: hành động trái pháp luật.\n\n"
            "**Phần 2: Cấu thành VPPL**\n"
            "1. Mặt khách quan: Gây hậu quả thiệt hại.\n"
            "2. Mặt chủ quan: **Lỗi vô ý do cẩu thả**.\n"
            "   - Về Lý trí: Chủ thể **thấy trước** hậu quả nguy hiểm có thể xảy ra.\n"
            "   - Về Ý chí: Chủ thể **để mặc** hậu quả xảy ra.\n"
            "3. Chủ thể: Đủ tuổi.\n"
            "4. Khách thể: Quan hệ giữa hai bên.\n\n"
            "**Phần 3: Loại vi phạm:** Vi phạm pháp luật dân sự (Điều 128 BLHS 2015)."
        )

    if category == "QHPL_STRUCTURE_DEFECT":
        return (
            "Quan hệ pháp luật trong tình huống trên gồm các bên tham gia giao dịch hợp pháp. "
            "Khách thể là quyền và nghĩa vụ của các bên. "
            "Nội dung bao gồm quyền yêu cầu của bên thứ nhất và nghĩa vụ của bên thứ nhất."
        )

    if category == "INHERIT_ART644_MISAPPLICATION":
        return (
            "**Bước 1: Xác định di sản ròng**\n"
            "Di sản ròng = 780,000,000 đ.\n\n"
            "**Bước 2: Chia theo pháp luật giả định**\n"
            "1 suất thừa kế theo pháp luật = 390,000,000 đ.\n\n"
            "**Bước 3: Kiểm tra kỷ phần bắt buộc theo Điều 644 BLDS 2015**\n"
            "Mặc dù không có di chúc, áp dụng Điều 644 BLDS 2015 cho cả con thành niên hưởng kỷ phần bắt buộc = 2/3 * 390,000,000 đ = 260,000,000 đ."
        )

    if category == "INCOMPLETE_CITATIONS":
        stripped = re.sub(r"Điều\s+\d+(?:\s+(?:BLDS|BLHS|BLTTHS|BLLĐ|HNGĐ|Bộ luật [^.,;\n]+|Luật [^.,;\n]+))?", "quy định pháp luật", base_vis)
        stripped = re.sub(r"Giáo trình[^.\n]+", "tài liệu tham khảo", stripped)
        return "\n".join(stripped.splitlines()[:6])

    if category == "QPPL_NORM_CONFUSION":
        if mode == "QPPL_STRUCTURE":
            return (
                "1. **Giả định:** Người nào thực hiện hành vi.\n"
                "2. **Quy định:** Bị phạt tù từ 03 năm đến 10 năm.\n"
                "3. **Chế tài:** `Chế tài: Có`."
            )
        return (
            "Mẹo nhanh: Nếu điều luật không nêu rõ Giả định hoặc Chế tài thì đó đều là quy phạm có quy định ngầm."
        )

    # REPETITION_LOOP
    snippet = "\n".join(base_vis.splitlines()[:8])
    return f"{snippet}\n\n{snippet}\n\n{snippet[:120]}"


def generate_dpo_datasets(
    *,
    out_dir: Path = DEFAULT_ARTIFACTS_DIR,
    db_path: Path = DEFAULT_DB_PATH,
    holdout_path: Path = DEFAULT_HOLDOUT_PATH,
    seed: int = 20261126,
    scale: float = 1.0,
) -> Dict[str, Any]:
    """Generate stratified contrastive DPO train/val JSONL files with 0% holdout leakage."""
    rng = random.Random(seed)
    holdout_data = json.loads(holdout_path.read_text(encoding="utf-8"))
    holdout_items = holdout_data.get("items", [])

    train_rows: List[Dict[str, Any]] = []
    val_rows: List[Dict[str, Any]] = []
    seen_questions: set[str] = set()

    with CorpusStore(db_path) as store:
        pool = CorpusPool(store)

        for mode_name, base_target in DPO_MODE_TARGETS.items():
            target = max(2, int(round(base_target * scale)))
            mode_enum = ArchetypeMode(mode_name)
            cats = _MODE_TO_ERROR_CATEGORIES[mode_name]
            mode_records: List[Dict[str, Any]] = []
            attempt = 0

            while len(mode_records) < target and attempt < target * 15:
                idx = attempt + 10000  # offset indices from SFT generator
                attempt += 1
                abstain_reason: Optional[str] = None

                if mode_name == "CIVIL_INHERIT":
                    query, chosen, anchor, oracle_docs, hard_dist, meta = _build_inherit_sample(idx, rng, pool)
                elif mode_name == "VPPL_ELEMENTS":
                    query, chosen, anchor, oracle_docs, hard_dist, meta = _build_vppl_sample(idx, rng, pool)
                elif mode_name == "QHPL_STRUCTURE":
                    query, chosen, anchor, oracle_docs, hard_dist, meta = _build_qhpl_sample(idx, rng, pool)
                elif mode_name == "CRIMINAL_AGE":
                    query, chosen, anchor, oracle_docs, hard_dist, meta = _build_criminal_age_sample(idx, rng, pool)
                elif mode_name == "TRUE_FALSE":
                    query, chosen, anchor, oracle_docs, hard_dist, meta = _build_true_false_sample(idx, rng, pool)
                elif mode_name == "QPPL_STRUCTURE":
                    query, chosen, anchor, oracle_docs, hard_dist, meta, is_hist = _build_qppl_sample(idx, rng, pool)
                    if is_hist:
                        abstain_reason = "PASS_QUOTED_TEXT"
                elif mode_name == "GENERAL_THEORY":
                    query, chosen, anchor, oracle_docs, hard_dist, meta = _build_general_theory_sample(idx, rng, pool)
                else:
                    # FREE_CHAT non-abstain pedagogical pairs for DPO
                    query, chosen, anchor, oracle_docs, hard_dist, meta, _ = _build_free_chat_sample(idx + 30, rng, pool)

                query = f"[DPO] {query}"
                norm_q = normalize_for_search(query)
                if norm_q in seen_questions:
                    continue

                leaked_q, _ = is_holdout_leak(query, holdout_items, jaccard_threshold=0.35, min_substring_chars=28)
                leaked_a, _ = is_holdout_leak(chosen, holdout_items, jaccard_threshold=0.35, min_substring_chars=28)
                if leaked_q or leaked_a:
                    continue
                from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
                if any(
                    c.law_code and c.article_number is not None
                    and not any(
                        d.doc_type == "article" and d.law_code == c.law_code and d.article_number == c.article_number
                        for d in pool.by_id.values()
                    )
                    for c in parse_legal_query(chosen).citations
                ):
                    continue
                seen_questions.add(norm_q)

                bundle, oracle_ids, dist_ids = pool.make_raft_bundle(
                    query=query,
                    mode=mode_enum,
                    oracle_docs=oracle_docs,
                    rng=rng,
                    hard_distractor_ids=hard_dist,
                    inject_distractors=True,
                )
                prompt_msgs = build_messages(
                    query=query,
                    mode=mode_enum,
                    evidence_bundle=bundle,
                    symbolic_anchor=anchor,
                )
                prompt_len = sum(len(m.get("content", "")) for m in prompt_msgs)
                if prompt_len > 5450:
                    excess = prompt_len - 5450
                    bundle, oracle_ids, dist_ids = pool.make_raft_bundle(
                        query=query,
                        mode=mode_enum,
                        oracle_docs=oracle_docs,
                        rng=rng,
                        hard_distractor_ids=hard_dist,
                        inject_distractors=False,
                        max_context_chars=max(700, 1900 - excess - 150),
                    )
                    prompt_msgs = build_messages(
                        query=query,
                        mode=mode_enum,
                        evidence_bundle=bundle,
                        symbolic_anchor=anchor,
                    )

                err_cat = cats[len(mode_records) % len(cats)]
                rejected = _corrupt_to_rejected(mode=mode_name, category=err_cat, chosen=chosen)
                if rejected.strip() == chosen.strip():
                    rejected = "Kết luận: Không đủ thông tin."

                rec_id = f"DPO_{mode_name}_{len(mode_records) + 1:04d}"
                record_meta = {
                    "source": "dpo_contrastive_v2",
                    "corpus_sha256": pool.corpus_sha256,
                    "oracle_doc_ids": oracle_ids,
                    "distractor_doc_ids": dist_ids,
                    **meta,
                }
                if abstain_reason:
                    record_meta["abstain_reason"] = abstain_reason

                mode_records.append(
                    {
                        "id": rec_id,
                        "mode": mode_name,
                        "error_category": err_cat,
                        "prompt": prompt_msgs,
                        "chosen": [{"role": "assistant", "content": chosen}],
                        "rejected": [{"role": "assistant", "content": rejected}],
                        "metadata": record_meta,
                    }
                )

            if len(mode_records) < target:
                raise RuntimeError(f"DPO mode {mode_name}: generated {len(mode_records)} < target {target}")

            rng.shuffle(mode_records)
            val_count = max(1, round(len(mode_records) * 0.1))
            val_rows.extend(mode_records[:val_count])
            train_rows.extend(mode_records[val_count:])

    rng.shuffle(train_rows)
    rng.shuffle(val_rows)

    out_dir.mkdir(parents=True, exist_ok=True)
    train_path = out_dir / "train_dpo_v2.jsonl"
    val_path = out_dir / "val_dpo_v2.jsonl"
    train_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in train_rows) + "\n", encoding="utf-8", newline="\n")
    val_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in val_rows) + "\n", encoding="utf-8", newline="\n")

    dpo_manifest = {
        "dpo": {
            "seed": seed,
            "train_count": len(train_rows),
            "val_count": len(val_rows),
            "total_count": len(train_rows) + len(val_rows),
            "modes": dict(Counter(r["mode"] for r in train_rows + val_rows)),
            "error_categories": dict(Counter(r["error_category"] for r in train_rows + val_rows)),
        }
    }
    manifest_path = out_dir / "dataset_manifest.json"
    manifest: Dict[str, Any] = {}
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            manifest = {}
    manifest.update(dpo_manifest)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return manifest


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Generate Phase 4 contrastive DPO dataset.")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_ARTIFACTS_DIR)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--holdout", type=Path, default=DEFAULT_HOLDOUT_PATH)
    parser.add_argument("--seed", type=int, default=20261126)
    parser.add_argument("--scale", type=float, default=1.0)
    args = parser.parse_args(argv)

    res = generate_dpo_datasets(
        out_dir=args.out_dir,
        db_path=args.db,
        holdout_path=args.holdout,
        seed=args.seed,
        scale=args.scale,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
