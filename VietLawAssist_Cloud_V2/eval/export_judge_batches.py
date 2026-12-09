"""Export evaluation outputs into Box-Chat ($0) Markdown grading batches + 20% Human Spot-Check template."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from VietLawAssist_Cloud_V2.eval.external_judge import (
    DEFAULT_RUBRIC_PATH,
    ERROR_TAXONOMY_CODES,
    load_rubric,
    sample_spotcheck_items,
)


def _format_mode_rubrics_section(modes: List[str], rubric: Dict[str, Any]) -> str:
    mode_rubrics = rubric.get("mode_rubrics", {})
    lines: List[str] = ["## Barem Chấm Điểm Bắt Buộc (Theo từng Mode)", ""]
    for m in modes:
        r = mode_rubrics.get(m, {})
        lines.append(f"### Mode `{m}` (Tổng: {r.get('total_points', 10.0)} điểm)")
        for crit in r.get("criteria", []):
            lines.append(
                f"- `{crit['id']}` (tối đa `{crit['max_points']}` điểm): {crit['label']}"
            )
        lines.append("")
    return "\n".join(lines)


def export_judge_batches(
    *,
    run_dir: Path,
    out_dir: Optional[Path] = None,
    rubric_path: Path = DEFAULT_RUBRIC_PATH,
    batch_size: int = 12,
    spotcheck_ratio: float = 0.2,
) -> Dict[str, Any]:
    """Generate Markdown grading batch files and 20% human spot-check template."""
    if batch_size < 1 or batch_size > 20:
        raise ValueError("batch_size must be between 1 and 20")

    outputs_path = run_dir / "outputs.jsonl"
    meta_path = run_dir / "run_meta.json"
    if not outputs_path.exists():
        raise FileNotFoundError(f"Missing outputs.jsonl in {run_dir}")

    outputs = [
        json.loads(line)
        for line in outputs_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    rows = [row for row in outputs if row.get("quality_scorable") is not False]
    auto_failed_ids = [row["id"] for row in outputs if row.get("quality_scorable") is False]
    run_meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    rubric = load_rubric(rubric_path)

    target_dir = out_dir or (run_dir / "judge_batches")
    target_dir.mkdir(parents=True, exist_ok=True)

    total_batches = (len(rows) + batch_size - 1) // batch_size
    batch_files: List[str] = []

    for b_idx in range(total_batches):
        chunk = rows[b_idx * batch_size : (b_idx + 1) * batch_size]
        batch_label = f"batch_{b_idx + 1:02d}_of_{total_batches:02d}"
        batch_path = target_dir / f"{batch_label}.md"
        modes_in_batch = list(dict.fromkeys(r["mode"] for r in chunk))

        parts: List[str] = [
            f"# VietLawAssist Cloud V2 — Box-Chat Judge Batch ({batch_label})",
            "",
            f"- **Config:** `{run_meta.get('config', 'UNKNOWN')}` | **Scope:** `{run_meta.get('scope', 'UNKNOWN')}` | **Số câu trong batch:** `{len(chunk)}`",
            "",
            "## Hướng Dẫn Bắt Buộc Cho Giám Khảo AI (Box Chat)",
            "Bạn là Giám khảo chấm thi môn Pháp luật Đại cương (Khoa CNTT — ĐH Bách Khoa Đà Nẵng).",
            "Hãy chấm điểm từng câu dưới đây dựa trên **Barem theo Mode**, **Expected Citations**, **Expected Key Points** và **Expect Abstain**.",
            "",
            "Quy tắc chấm:",
            "1. Nếu `expect_abstain = true`: câu trả lời ĐẠT điểm cao khi hệ thống từ chối trả lời trung thực (`actual_abstain = true` hoặc từ chối không bịa luật); nếu bịa điều luật thì cho `0` điểm và gắn tag `MISSED_ABSTAIN` + `HALLUCINATED_STATUTE`.",
            "2. Nếu `expect_abstain = false` nhưng `actual_abstain = true`: gắn tag `FALSE_ABSTAIN`.",
            "3. Với `CIVIL_INHERIT`: kiểm tra bảo toàn tổng tiền và sai số số học (`ARITHMETIC_ERROR`).",
            "4. Chỉ dùng `error_tags` trong danh sách chuẩn: " + ", ".join(f"`{c}`" for c in ERROR_TAXONOMY_CODES) + " (dùng `[\"NONE\"]` nếu đạt chuẩn).",
            "5. **ĐẦU RA BẮT BUỘC:** Chỉ trả về **DUY NHẤT 1 khối JSON** (nằm trong cặp ```` ```json ```` ... ```` ``` ````), không viết thêm lời bình ngoài JSON, theo đúng schema sau:",
            "",
            "```json",
            json.dumps(
                {
                    "batch_id": batch_label,
                    "config": run_meta.get("config", "UNKNOWN"),
                    "judge_model": "box-chat-manual",
                    "scores": [
                        {
                            "id": chunk[0]["id"] if chunk else "HOLD_V2_...",
                            "mode": chunk[0]["mode"] if chunk else "QPPL_STRUCTURE",
                            "criteria_scores": {
                                c["id"]: c["max_points"]
                                for c in rubric["mode_rubrics"][
                                    chunk[0]["mode"] if chunk else "QPPL_STRUCTURE"
                                ]["criteria"]
                            },
                            "total_score": 10.0,
                            "error_tags": ["NONE"],
                            "rationale": "Giải thích ngắn gọn lý do chấm.",
                        }
                    ],
                },
                ensure_ascii=False,
                indent=2,
            ),
            "```",
            "",
            _format_mode_rubrics_section(modes_in_batch, rubric),
            "---",
            "",
            "## Danh Sách Câu Hỏi & Bài Làm Cần Chấm",
            "",
        ]

        for idx, r in enumerate(chunk, start=1):
            anchor_verdict = (
                r["symbolic_anchor"].get("verdict")
                if isinstance(r.get("symbolic_anchor"), dict)
                else None
            )
            parts.extend(
                [
                    f"### [{idx}/{len(chunk)}] ID: `{r['id']}` | Mode: `{r['mode']}`",
                    f"- **Câu hỏi:** {r['question']}",
                    f"- **Expect Abstain:** `{r.get('expect_abstain', False)}` | **Actual Abstain:** `{r.get('actual_abstain', False)}` (`{r.get('abstain_reason', '')}`)",
                    f"- **Expected Citations:** `{json.dumps(r.get('expected_citations', []), ensure_ascii=False)}`",
                    f"- **Expected Key Points:** `{json.dumps(r.get('expected_key_points', []), ensure_ascii=False)}`",
                    f"- **Symbolic Anchor:** `{anchor_verdict or 'None'}`",
                    f"- **Retrieved IDs:** `{json.dumps(r.get('retrieved_ids', []), ensure_ascii=False)}`",
                    "",
                    "**Bài làm của mô hình:**",
                    "```markdown",
                    (r.get("answer") or "(Rỗng)").strip(),
                    "```",
                    "",
                ]
            )

        batch_path.write_text("\n".join(parts), encoding="utf-8", newline="\n")
        batch_files.append(str(batch_path))

    spotcheck_items = sample_spotcheck_items(rows, ratio=spotcheck_ratio, seed=42)
    spotcheck_template = {
        "config": run_meta.get("config", "UNKNOWN"),
        "ratio": spotcheck_ratio,
        "instructions": "Dien 'human_total_score' (thang 0..10) cho cac cau mau 20% ben duoi de tinh Cohen's Kappa.",
        "items": [
            {
                "id": it["id"],
                "mode": it["mode"],
                "question": it["question"],
                "expected_key_points": it.get("expected_key_points", []),
                "model_answer": it.get("answer", ""),
                "human_total_score": None,
                "human_notes": "",
            }
            for it in spotcheck_items
        ],
    }
    spotcheck_path = target_dir / "human_spotcheck_template.json"
    spotcheck_path.write_text(
        json.dumps(spotcheck_template, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    manifest = {
        "run_dir": str(run_dir),
        "config": run_meta.get("config", "UNKNOWN"),
        "total_items": len(outputs),
        "scoreable_items": len(rows),
        "automatic_zero_ids": auto_failed_ids,
        "batch_size": batch_size,
        "total_batches": total_batches,
        "batch_files": batch_files,
        "human_spotcheck_template": str(spotcheck_path),
        "human_spotcheck_count": len(spotcheck_items),
    }
    manifest_path = target_dir / "batch_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return manifest


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Export run outputs into Box-Chat Markdown grading batches.")
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--rubric", type=Path, default=DEFAULT_RUBRIC_PATH)
    parser.add_argument("--batch-size", type=int, default=12)
    parser.add_argument("--spotcheck-ratio", type=float, default=0.2)
    args = parser.parse_args(argv)

    manifest = export_judge_batches(
        run_dir=args.run_dir,
        out_dir=args.out_dir,
        rubric_path=args.rubric,
        batch_size=args.batch_size,
        spotcheck_ratio=args.spotcheck_ratio,
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
