"""Import Box-Chat ($0) JSON Judge Replies, compute Cohen's Kappa, and generate Decision Gate Report."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Sequence

from VietLawAssist_Cloud_V2.eval.external_judge import (
    DEFAULT_RUBRIC_PATH,
    ERROR_TAXONOMY_CODES,
    OFFICIAL_MODES,
    aggregate_scores_and_taxonomy,
    load_rubric,
    validate_item_score,
)

_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)


def extract_json_payload(raw_text: str) -> Dict[str, Any]:
    """Parse raw JSON or extract JSON object from a Markdown fenced code block."""
    text = raw_text.strip()
    if text.startswith("{"):
        return json.loads(text)
    m = _FENCED_JSON_RE.search(text)
    if m:
        return json.loads(m.group(1))
    first = text.find("{")
    last = text.rfind("}")
    if first != -1 and last > first:
        return json.loads(text[first : last + 1])
    raise ValueError("No valid JSON object found in reply file")


def load_human_spotcheck(spotcheck_path: Optional[Path]) -> Dict[str, float]:
    """Load non-null human_total_score entries from human_spotcheck_template.json."""
    if spotcheck_path is None or not spotcheck_path.exists():
        return {}
    data = json.loads(spotcheck_path.read_text(encoding="utf-8"))
    out: Dict[str, float] = {}
    for it in data.get("items", []):
        val = it.get("human_total_score")
        if val is not None:
            out[str(it["id"])] = float(val)
    return out


def _render_markdown_report(
    report: Dict[str, Any],
    *,
    compare_report: Optional[Dict[str, Any]] = None,
) -> str:
    gate = report["validity_gate"]
    overall = report["overall"]
    abstain = report["abstain_gate"]
    tel = report["run_telemetry"]

    lines: List[str] = [
        f"# Báo Cáo Decision Gate & Error Taxonomy — `{report['config']}` ({report['scope']})",
        "",
        f"- **Trạng thái Decision Gate:** `{report['decision_gate_status']}`",
        f"- **Validity Gate:** `{'PASS' if gate['valid'] else 'FAIL'}` (`server_online={gate['server_online']}`, `raw_llm_rate={gate['raw_llm_rate']}`, `is_mock={gate['is_mock']}`)",
        f"- **Model:** `{report['model']}`",
        f"- **Corpus SHA-256:** `{tel.get('corpus_sha256', '')}`",
        f"- **Holdout SHA-256:** `{tel.get('holdout_sha256', '')}`",
        f"- **TTFT p50 / p95:** `{tel.get('ttft_p50_ms')}` ms / `{tel.get('ttft_p95_ms')}` ms",
        "",
    ]
    if gate["reasons"]:
        lines.append("**Cảnh báo Validity Gate:**")
        for r in gate["reasons"]:
            lines.append(f"- [FAIL] {r}")
        lines.append("")

    lines.extend(
        [
            "## 1. Tổng Quan Điểm Số",
            "",
            "| Chỉ số | Giá trị |",
            "| :--- | :---: |",
            f"| Tổng số câu | {overall['total_items']} |",
            f"| Điểm 0 do lỗi phân phối câu trả lời | {overall.get('automatic_zero_count', 0)} |",
            f"| Mean Score (/10) | **{overall['mean_score']:.3f}** |",
            f"| Median Score (/10) | {overall['median_score']:.3f} |",
            f"| Pass@7.0 | {overall['pass_at_7_count']}/{overall['total_items']} ({overall['pass_at_7_rate']*100:.1f}%) |",
            f"| Pass@8.0 | {overall['pass_at_8_count']}/{overall['total_items']} ({overall['pass_at_8_rate']*100:.1f}%) |",
            f"| Abstain Gate (Precision / Recall) | {abstain['precision']*100:.1f}% / {abstain['recall']*100:.1f}% (TP={abstain['tp']}, FP={abstain['fp']}, FN={abstain['fn']}) |",
            "",
            "## 2. Phân Tầng Theo 8 Modes DUT",
            "",
            "| Mode | Số câu | Mean (/10) | Min / Max | Pass@7.0 | Lỗi chính |",
            "| :--- | :---: | :---: | :---: | :---: | :--- |",
        ]
    )
    for mode_name, mdata in report["per_mode"].items():
        errs = ", ".join(f"{k}:{v}" for k, v in mdata["top_errors"].items()) or "NONE"
        lines.append(
            f"| `{mode_name}` | {mdata['count']} | {mdata['mean_score']:.2f} | "
            f"{mdata['min_score']:.1f} / {mdata['max_score']:.1f} | "
            f"{mdata['pass_at_7_rate']*100:.1f}% | {errs} |"
        )

    lines.extend(["", "## 3. Error Taxonomy (Ưu tiên sinh dữ liệu Phase 4)", ""])
    ranked = report["error_taxonomy"]["ranked_errors"]
    if not ranked:
        lines.append("[OK] Không ghi nhận lỗi nào ngoài `NONE`.")
    else:
        lines.extend(
            [
                "| Mã Lỗi | Số lượng | Tỷ lệ | Mẫu ID |",
                "| :--- | :---: | :---: | :--- |",
            ]
        )
        for err in ranked:
            samples = ", ".join(err["sample_ids"])
            lines.append(
                f"| `{err['error_code']}` | {err['count']} | {err['rate']*100:.1f}% | {samples} |"
            )

    kappa = report.get("human_spotcheck_kappa")
    lines.extend(["", "## 4. Kiểm Tra Chéo 20% Thủ Công (Cohen's Kappa)", ""])
    if not kappa:
        lines.append("- Chưa có dữ liệu `human_spotcheck_template.json` đã điền điểm.")
    else:
        lines.extend(
            [
                f"- **Số câu chấm chéo:** `{kappa['paired_count']}`",
                f"- **Binary Cohen's Kappa (>= 7.0):** `{kappa['binary_kappa_at_7']:.4f}`",
                f"- **4-Band Cohen's Kappa:** `{kappa['four_band_kappa']:.4f}`",
                f"- **Quadratic Weighted Kappa:** `{kappa['quadratic_weighted_kappa']:.4f}`",
                f"- **MAE (Judge vs Human):** `{kappa['mean_absolute_error']:.3f}` điểm",
            ]
        )

    if compare_report is not None:
        base_ov = compare_report["overall"]
        delta_mean = overall["mean_score"] - base_ov["mean_score"]
        delta_p7 = (overall["pass_at_7_rate"] - base_ov["pass_at_7_rate"]) * 100.0
        lines.extend(
            [
                "",
                f"## 5. So Sánh Trực Tiếp: `{report['config']}` vs `{compare_report['config']}`",
                "",
                "| Chỉ số | " + f"{compare_report['config']} | {report['config']} | Chênh lệch (Delta) |",
                "| :--- | :---: | :---: | :---: |",
                f"| Mean Score | {base_ov['mean_score']:.3f} | {overall['mean_score']:.3f} | {delta_mean:+.3f} |",
                f"| Pass@7.0 Rate | {base_ov['pass_at_7_rate']*100:.1f}% | {overall['pass_at_7_rate']*100:.1f}% | {delta_p7:+.1f}% |",
            ]
        )

    return "\n".join(lines) + "\n"


def import_judge_scores(
    *,
    run_dir: Path,
    replies_dir: Path,
    rubric_path: Path = DEFAULT_RUBRIC_PATH,
    human_spotcheck_path: Optional[Path] = None,
    compare_with_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Load, validate, aggregate Box-Chat JSON replies and emit Decision Gate reports."""
    outputs_path = run_dir / "outputs.jsonl"
    meta_path = run_dir / "run_meta.json"
    if not outputs_path.exists() or not meta_path.exists():
        raise FileNotFoundError(f"Missing outputs.jsonl or run_meta.json in {run_dir}")

    outputs = [
        json.loads(line)
        for line in outputs_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    run_meta = json.loads(meta_path.read_text(encoding="utf-8"))
    rubric = load_rubric(rubric_path)
    expected_by_id = {row["id"]: row for row in outputs}
    if len(expected_by_id) != len(outputs) or run_meta.get("total_items", len(outputs)) != len(outputs):
        raise ValueError("Run outputs have duplicate or missing rows.")
    fingerprint = run_meta.get("run_fingerprint")
    if fingerprint and any(row.get("run_fingerprint") != fingerprint for row in outputs):
        raise ValueError("Run outputs contain mismatched fingerprints.")

    automatic_scores = {
        row["id"]: {
            "id": row["id"],
            "mode": row["mode"],
            "criteria_scores": {
                criterion["id"]: 0.0
                for criterion in rubric["mode_rubrics"][row["mode"]]["criteria"]
            },
            "total_score": 0.0,
            "error_tags": ["FALSE_ABSTAIN" if row.get("actual_abstain") else "LLM_FALLBACK_OR_EMPTY"],
            "rationale": f"No graded answer for delivery outcome: {row.get('outcome', 'unknown')}.",
        }
        for row in outputs
        if row.get("quality_scorable") is False
    }
    needs_review = len(automatic_scores) != len(outputs)
    if needs_review and not replies_dir.exists():
        raise FileNotFoundError(f"Replies directory not found: {replies_dir}")

    reply_files = sorted(
        p
        for p in (replies_dir.iterdir() if replies_dir.exists() else ())
        if p.is_file()
        and p.suffix.lower() in (".json", ".md", ".txt")
        and "manifest" not in p.name.lower()
        and "template" not in p.name.lower()
        and "report" not in p.name.lower()
    )
    if needs_review and not reply_files:
        raise ValueError(f"No judge reply files (.json/.md/.txt) found in {replies_dir}")

    scores_by_id = dict(automatic_scores)
    validation_errors: List[str] = []

    for rf in reply_files:
        payload = extract_json_payload(rf.read_text(encoding="utf-8"))
        entries = payload.get("scores")
        if not isinstance(entries, list):
            raise ValueError(f"{rf.name}: JSON payload missing 'scores' array")
        for entry in entries:
            iid = str(entry.get("id", "")).strip()
            if not iid:
                validation_errors.append(f"{rf.name}: score entry missing 'id'")
                continue
            if iid not in expected_by_id:
                validation_errors.append(f"{rf.name}: unknown item id '{iid}' not in outputs.jsonl")
                continue
            if iid in scores_by_id:
                validation_errors.append(f"{rf.name}: duplicate item id '{iid}'")
                continue
            ok, errs = validate_item_score(entry, expected_by_id[iid]["mode"], rubric)
            if not ok:
                validation_errors.extend(errs)
            scores_by_id[iid] = entry

    missing_ids = [iid for iid in expected_by_id if iid not in scores_by_id]
    if missing_ids:
        validation_errors.append(f"Missing scores for {len(missing_ids)} items: {missing_ids[:10]}")

    if validation_errors:
        raise ValueError("Judge reply validation failed:\n" + "\n".join(validation_errors))

    human_scores = load_human_spotcheck(human_spotcheck_path)
    report = aggregate_scores_and_taxonomy(
        outputs,
        scores_by_id,
        run_meta,
        rubric,
        human_scores_by_id=human_scores or None,
    )
    report["overall"]["automatic_zero_count"] = len(automatic_scores)

    compare_report = (
        json.loads(compare_with_path.read_text(encoding="utf-8"))
        if compare_with_path is not None and compare_with_path.exists()
        else None
    )

    json_out = run_dir / "decision_gate_report.json"
    md_out = run_dir / "decision_gate_report.md"
    json_out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    md_out.write_text(
        _render_markdown_report(report, compare_report=compare_report),
        encoding="utf-8",
        newline="\n",
    )
    report["report_json_path"] = str(json_out)
    report["report_md_path"] = str(md_out)
    return report


_CANONICAL_CONFIG_ORDER = ("C1", "C2", "C3a", "C3b", "C4")


def generate_ablation_summary(
    report_paths: Sequence[Path],
    out_dir: Path,
) -> Dict[str, Any]:
    """Aggregate up to 5 Decision Gate reports (C1..C4) + 20% Cohen's Kappa into a unified Ablation table."""
    loaded: List[Dict[str, Any]] = []
    for rp in report_paths:
        if not rp.exists():
            raise FileNotFoundError(f"Missing decision_gate_report.json: {rp}")
        loaded.append(json.loads(rp.read_text(encoding="utf-8")))

    order_map = {cfg: idx for idx, cfg in enumerate(_CANONICAL_CONFIG_ORDER)}
    loaded.sort(key=lambda r: (order_map.get(str(r.get("config", "")), 99), str(r.get("config", ""))))

    by_cfg = {str(r.get("config", "")): r for r in loaded}
    c1_mean = float(by_cfg["C1"]["overall"]["mean_score"]) if "C1" in by_cfg else None
    c2_mean = float(by_cfg["C2"]["overall"]["mean_score"]) if "C2" in by_cfg else None

    rows_summary: List[Dict[str, Any]] = []
    for rep in loaded:
        cfg = str(rep.get("config", "UNKNOWN"))
        ov = rep["overall"]
        ab = rep["abstain_gate"]
        tel = rep["run_telemetry"]
        gate = rep["validity_gate"]
        mean_sc = float(ov["mean_score"])
        rows_summary.append(
            {
                "config": cfg,
                "scope": rep.get("scope", ""),
                "model": rep.get("model", ""),
                "valid": bool(gate.get("valid", False)),
                "mean_score": mean_sc,
                "median_score": float(ov["median_score"]),
                "pass_at_7_rate": float(ov["pass_at_7_rate"]),
                "pass_at_8_rate": float(ov["pass_at_8_rate"]),
                "abstain_precision": float(ab["precision"]),
                "abstain_recall": float(ab["recall"]),
                "ttft_p50_ms": tel.get("ttft_p50_ms"),
                "ttft_p95_ms": tel.get("ttft_p95_ms"),
                "delta_vs_c1": round(mean_sc - c1_mean, 3) if c1_mean is not None else None,
                "delta_vs_c2": round(mean_sc - c2_mean, 3) if c2_mean is not None else None,
                "human_spotcheck_kappa": rep.get("human_spotcheck_kappa"),
            }
        )

    lines: List[str] = [
        "# Bảng Tổng Hợp Ablation — VietLawAssist Cloud V2 (`C1`..`C4`)",
        "",
        "## 1. So Sánh Tổng Thể Theo Cấu Hình",
        "",
        "| Config | Valid | Mean (/10) | Median | Pass@7.0 | Pass@8.0 | Abstain P / R | TTFT p50 (ms) | Delta vs C1 | Delta vs C2 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in rows_summary:
        d1 = f"{r['delta_vs_c1']:+.3f}" if r["delta_vs_c1"] is not None else "-"
        d2 = f"{r['delta_vs_c2']:+.3f}" if r["delta_vs_c2"] is not None else "-"
        ttft = f"{r['ttft_p50_ms']}" if r["ttft_p50_ms"] is not None else "-"
        lines.append(
            f"| `{r['config']}` | {'PASS' if r['valid'] else 'FAIL'} | **{r['mean_score']:.3f}** | "
            f"{r['median_score']:.3f} | {r['pass_at_7_rate']*100:.1f}% | {r['pass_at_8_rate']*100:.1f}% | "
            f"{r['abstain_precision']*100:.0f}% / {r['abstain_recall']*100:.0f}% | {ttft} | {d1} | {d2} |"
        )

    lines.extend(["", "## 2. Ma Trận Điểm Trung Bình Theo 8 Modes DUT", ""])
    hdr_cfgs = " | ".join(f"`{r['config']}`" for r in rows_summary)
    sep_cfgs = " | ".join(":---:" for _ in rows_summary)
    lines.append(f"| Mode | {hdr_cfgs} |")
    lines.append(f"| :--- | {sep_cfgs} |")
    for m in OFFICIAL_MODES:
        cells = []
        for rep in loaded:
            mdata = rep.get("per_mode", {}).get(m)
            cells.append(f"{mdata['mean_score']:.2f}" if mdata else "-")
        lines.append(f"| `{m}` | {' | '.join(cells)} |")

    lines.extend(["", "## 3. Suy Giảm Error Taxonomy Qua Các Cấu Hình", ""])
    lines.append(f"| Error Code | {hdr_cfgs} |")
    lines.append(f"| :--- | {sep_cfgs} |")
    for code in ERROR_TAXONOMY_CODES:
        if code == "NONE":
            continue
        cells = []
        for rep in loaded:
            ranked = rep.get("error_taxonomy", {}).get("ranked_errors", [])
            hit = next((e for e in ranked if e.get("error_code") == code), None)
            cells.append(f"{hit['count']} ({hit['rate']*100:.1f}%)" if hit else "0")
        lines.append(f"| `{code}` | {' | '.join(cells)} |")

    lines.extend(["", "## 4. Kiểm Định Liên Giám Khảo 20% Human Spot-Check (Cohen's Kappa)", ""])
    lines.extend(
        [
            "| Config | Paired N | Binary Kappa (>=7.0) | 4-Band Kappa | Quadratic Weighted Kappa | MAE |",
            "| :--- | :---: | :---: | :---: | :---: | :---: |",
        ]
    )
    for r in rows_summary:
        k = r["human_spotcheck_kappa"]
        if not k:
            lines.append(f"| `{r['config']}` | - | - | - | - | - |")
        else:
            lines.append(
                f"| `{r['config']}` | {k['paired_count']} | {k['binary_kappa_at_7']:.4f} | "
                f"{k['four_band_kappa']:.4f} | {k['quadratic_weighted_kappa']:.4f} | {k['mean_absolute_error']:.3f} |"
            )

    summary_payload = {
        "configs": rows_summary,
        "modes": list(OFFICIAL_MODES),
        "generated_from": [str(p) for p in report_paths],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "ablation_5config_report.json"
    md_path = out_dir / "ablation_5config_report.md"
    json_path.write_text(json.dumps(summary_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    summary_payload["report_json_path"] = str(json_path)
    summary_payload["report_md_path"] = str(md_path)
    return summary_payload


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Import Box-Chat JSON judge scores and emit Decision Gate / 5-Config Ablation reports.")
    parser.add_argument("--run-dir", type=Path, default=None)
    parser.add_argument("--replies-dir", type=Path, default=None)
    parser.add_argument("--rubric", type=Path, default=DEFAULT_RUBRIC_PATH)
    parser.add_argument("--human-spotcheck", type=Path, default=None)
    parser.add_argument("--compare-with", type=Path, default=None)
    parser.add_argument("--ablation-summary", type=Path, nargs="+", default=None, help="Paths to decision_gate_report.json files")
    parser.add_argument("--summary-out", type=Path, default=Path("VietLawAssist_Cloud_V2/eval/runs/ablation_summary"))
    args = parser.parse_args(argv)

    try:
        if args.ablation_summary:
            rep = generate_ablation_summary(args.ablation_summary, args.summary_out)
            print(json.dumps(rep, ensure_ascii=False, indent=2))
            return 0
        if args.run_dir is None or args.replies_dir is None:
            raise ValueError("Provide --run-dir and --replies-dir (or --ablation-summary)")
        rep = import_judge_scores(
            run_dir=args.run_dir,
            replies_dir=args.replies_dir,
            rubric_path=args.rubric,
            human_spotcheck_path=args.human_spotcheck,
            compare_with_path=args.compare_with,
        )
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
