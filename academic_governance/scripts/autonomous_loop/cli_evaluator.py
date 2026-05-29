"""
VietLawAssist Unified -- 2-Tier CLI Backend Evaluator & Promotion Gate
======================================================================
Runs fast CLI backend evaluation (zero UI overhead) against frozen
test_holdout.json (verified by SHA-256 lock):
- Tier 1 ('inner'): 25-30 stratified questions per inner loop.
- Tier 2 ('full') : 100% of frozen holdout before promoting staged GGUF.
"""

import argparse
import asyncio
import json
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from academic_governance.scripts.autonomous_loop.holdout_manager import get_eval_subset
from engine.app.services.daemon_manager import daemon_manager
from engine.app.services.model_registry import model_registry, session_buffer
from engine.app.services.solvers.criminal_age_solver import criminal_age_solver
from engine.app.services.two_pass_engine import two_pass_engine

MODELS_DIR = PROJECT_ROOT / "engine" / "serving" / "models"
REPORTS_DIR = PROJECT_ROOT / "academic_governance" / "loop_runs" / "eval_reports"


def score_single_response(item: dict, response: dict) -> dict:
    """Deterministic grading against DUT Barem, Guardrail, and Solver ground truth."""
    query = item.get("query") or item.get("input") or ""
    arch = item.get("archetype") or response.get("telemetry", {}).get("archetype", "THEORY_CONCEPT")
    ans = response.get("answer", "")
    ans_lower = ans.lower()
    telemetry = response.get("telemetry", {})

    has_chinese = bool(re.search(r"[\u4e00-\u9fff]", ans))
    guardrail = telemetry.get("guardrail", {})
    guardrail_status = guardrail.get("status", "UNKNOWN")
    precision = float(guardrail.get("precision", 0.0))
    raw_llm_used = bool(telemetry.get("raw_llm_used", False))

    checks: list[bool] = []

    # 1. Required keywords check (if provided)
    req_kws = item.get("required_keywords") or []
    if req_kws:
        hits = sum(1 for kw in req_kws if kw.lower() in ans_lower)
        checks.append(hits >= max(1, len(req_kws) // 2))

    # 2. Archetype-specific barem check
    if arch == "TRUE_FALSE":
        expected = (item.get("expected_conclusion") or "").upper().strip()
        head = ans[:350].upper()
        # Extract explicit conclusion marker first so solver headers like "[BÀI GIẢI NHẬN ĐỊNH ĐÚNG / SAI]" don't cause false failures
        m_conc = re.search(r"KẾT\s*LUẬN\s*:\s*[*_]*\s*(ĐÚNG|SAI)\b", head)
        if not m_conc:
            # Skip bracketed title line if present
            non_header_lines = [ln.strip() for ln in head.splitlines() if ln.strip() and not ln.strip().startswith("[")]
            body_head = "\n".join(non_header_lines)
            m_conc = re.search(r"\b(ĐÚNG|SAI)\b", body_head)
        if expected in ("ĐÚNG", "SAI"):
            if m_conc:
                checks.append(m_conc.group(1) == expected)
            else:
                other = "SAI" if expected == "ĐÚNG" else "ĐÚNG"
                non_header = "\n".join(ln for ln in head.splitlines() if not ln.strip().startswith("["))
                checks.append((expected in non_header) and (other not in (non_header.splitlines()[0] if non_header.splitlines() else "")))
        else:
            checks.append(bool(m_conc) or ("ĐÚNG" in head) or ("SAI" in head))
    elif arch == "SITUATION_VPPL":
        has_ly_tri = any(tok in ans_lower for tok in ("về lý trí", "về mặt lý trí", "mặt lý trí"))
        has_y_chi = any(tok in ans_lower for tok in ("về ý chí", "về mặt ý chí", "mặt ý chí"))
        checks.append(has_ly_tri and has_y_chi)
        checks.append("1/" in ans_lower or "phần 1" in ans_lower)
    elif arch == "INHERIT_MATH":
        gt = two_pass_engine.solve(query)
        di_san = gt.slots.di_san_thuc_te
        formatted_int = f"{di_san:,.0f}"
        checks.append((formatted_int in ans) or (str(int(di_san)) in ans.replace(",", "").replace(".", "")))
    elif arch == "CRIMINAL_AGE":
        gt_age = criminal_age_solver.solve(query)
        expected_liable = item.get("expected_liable")
        if expected_liable is None:
            expected_liable = gt_age.is_liable
        if expected_liable:
            checks.append(("phải chịu trách nhiệm hình sự" in ans_lower) and ("không phải chịu" not in ans_lower))
        else:
            checks.append("không phải chịu" in ans_lower or "không chịu trách nhiệm" in ans_lower)
    else:
        checks.append(len(ans.strip()) >= 80)

    barem_ok = all(checks) if checks else (len(ans.strip()) >= 50)
    passed = (not has_chinese) and (guardrail_status != "FAILED") and barem_ok

    return {
        "sample_id": item.get("sample_id"),
        "archetype": arch,
        "passed": passed,
        "barem_ok": barem_ok,
        "has_chinese": has_chinese,
        "guardrail_status": guardrail_status,
        "citation_precision": precision,
        "raw_llm_used": raw_llm_used,
        "fallback_reason": telemetry.get("fallback_reason"),
        "guardrail_overwritten": bool(telemetry.get("guardrail_overwritten", False)),
        "model_source": telemetry.get("model_source", ""),
    }


async def run_cli_evaluation(
    tier: str = "inner",
    inner_size: int = 25,
    model_type: str = "3b",
    lora_path_override: Optional[Path] = None,
    model_path_override: Optional[Path] = None,
    force_restart_daemon: bool = False,
    allow_offline_eval: bool = False,
    holdout_path: Optional[Path] = None,
    sha_path: Optional[Path] = None,
) -> dict:
    """Evaluate candidate or active model against frozen holdout via CLI backend."""
    subset_kwargs = {"tier": tier, "inner_size": inner_size}
    if holdout_path is not None:
        subset_kwargs["holdout_path"] = holdout_path
    if sha_path is not None:
        subset_kwargs["sha_path"] = sha_path

    questions = get_eval_subset(**subset_kwargs)

    if lora_path_override or model_path_override or force_restart_daemon:
        switched = await asyncio.to_thread(
            daemon_manager.switch_model,
            model_type,
            True,
            lora_path_override,
            model_path_override,
        )
        if not switched and not allow_offline_eval:
            return {
                "success": False,
                "error": f"Failed to start/switch llama-server for candidate (model_type={model_type}).",
            }

    is_online = await model_registry.is_server_healthy()
    if not is_online and not allow_offline_eval:
        return {
            "success": False,
            "error": "llama-server is offline and allow_offline_eval=False.",
        }

    item_results: list[dict] = []
    latencies: list[float] = []
    arch_stats: dict[str, dict] = {}

    for idx, item in enumerate(questions):
        q = item.get("query") or item.get("input") or ""
        sid = f"cli_eval_{tier}_{idx}"
        session_buffer.clear_session(sid)

        t0 = time.perf_counter()
        res = await model_registry.generate_response(q, session_id=sid, model_type=model_type)
        lat = round(time.perf_counter() - t0, 3)
        latencies.append(lat)

        scored = score_single_response(item, res)
        scored["latency_s"] = lat
        item_results.append(scored)

        a = scored["archetype"]
        bucket = arch_stats.setdefault(a, {"total": 0, "passed": 0})
        bucket["total"] += 1
        if scored["passed"]:
            bucket["passed"] += 1

    total = len(item_results)
    passed_count = sum(1 for r in item_results if r["passed"])
    raw_llm_count = sum(1 for r in item_results if r["raw_llm_used"])
    chinese_count = sum(1 for r in item_results if r["has_chinese"])
    avg_precision = round(sum(r["citation_precision"] for r in item_results) / total, 4) if total else 0.0
    pass_rate = round(passed_count / total, 4) if total else 0.0
    raw_llm_rate = round(raw_llm_count / total, 4) if total else 0.0
    fallback_rate = round(1.0 - raw_llm_rate, 4)
    avg_latency = round(sum(latencies) / total, 3) if total else 0.0

    weak_archetypes = [
        arch
        for arch, st in arch_stats.items()
        if st["total"] > 0 and (st["passed"] / st["total"]) < 0.85
    ]
    failed_ids = [r["sample_id"] for r in item_results if not r["passed"]]

    report = {
        "success": True,
        "tier": tier,
        "model_type": model_type,
        "server_online": is_online,
        "total_questions": total,
        "passed_count": passed_count,
        "pass_rate": pass_rate,
        "avg_citation_precision": avg_precision,
        "raw_llm_rate": raw_llm_rate,
        "fallback_rate": fallback_rate,
        "chinese_count": chinese_count,
        "avg_latency_s": avg_latency,
        "archetype_breakdown": arch_stats,
        "weak_archetypes": sorted(weak_archetypes),
        "failed_sample_ids": failed_ids,
        "results": item_results,
    }
    return report


def evaluate_promotion_gate(
    report: dict,
    min_pass_rate: float = 0.80,
    min_citation_precision: float = 0.90,
    baseline_pass_rate: float = 0.0,
    require_live_llm: bool = True,
    min_raw_llm_rate: float = 0.80,
) -> tuple[bool, list[str]]:
    """Return (approved, reasons) for promoting staged candidate GGUF to production."""
    reasons: list[str] = []
    if not report.get("success"):
        return False, [report.get("error", "evaluation_failed")]
    if report.get("chinese_count", 0) > 0:
        reasons.append(f"chinese_hallucination_detected={report['chinese_count']}")
    if report.get("avg_citation_precision", 0.0) < min_citation_precision:
        reasons.append(f"citation_precision={report['avg_citation_precision']} < {min_citation_precision}")
    target_rate = max(min_pass_rate, baseline_pass_rate)
    if report.get("pass_rate", 0.0) < target_rate:
        reasons.append(f"pass_rate={report['pass_rate']} < required {target_rate}")
    if require_live_llm and report.get("raw_llm_rate", 0.0) < min_raw_llm_rate:
        reasons.append(f"raw_llm_rate={report['raw_llm_rate']} < {min_raw_llm_rate} (too many fallbacks)")
    return len(reasons) == 0, reasons


def promote_staged_artifact(staged_path: Path, production_path: Path) -> Path:
    """Atomically promote validated staged GGUF/LoRA into production models directory."""
    if not staged_path.exists():
        raise FileNotFoundError(f"Staged artifact not found: {staged_path}")
    production_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest = production_path.with_suffix(".promoting")
    shutil.copy2(staged_path, tmp_dest)
    tmp_dest.replace(production_path)
    return production_path


def main() -> int:
    parser = argparse.ArgumentParser(description="VietLawAssist 2-Tier CLI Backend Evaluator")
    parser.add_argument("--tier", choices=["inner", "full"], default="inner")
    parser.add_argument("--inner-size", type=int, default=25)
    parser.add_argument("--model-type", type=str, default="3b")
    parser.add_argument("--candidate-lora", type=str, default=None)
    parser.add_argument("--candidate-model", type=str, default=None)
    parser.add_argument("--force-restart", action="store_true")
    parser.add_argument("--allow-offline-eval", action="store_true")
    parser.add_argument("--out", type=str, default=None)
    args = parser.parse_args()

    report = asyncio.run(
        run_cli_evaluation(
            tier=args.tier,
            inner_size=args.inner_size,
            model_type=args.model_type,
            lora_path_override=Path(args.candidate_lora) if args.candidate_lora else None,
            model_path_override=Path(args.candidate_model) if args.candidate_model else None,
            force_restart_daemon=args.force_restart,
            allow_offline_eval=args.allow_offline_eval,
        )
    )

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    out_file = Path(args.out) if args.out else (REPORTS_DIR / f"eval_{args.tier}_{int(time.time())}.json")
    out_file.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    summary = {k: v for k, v in report.items() if k != "results"}
    summary["report_file"] = str(out_file)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if report.get("success") else 1


if __name__ == "__main__":
    sys.exit(main())
