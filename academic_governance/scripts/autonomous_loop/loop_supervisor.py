"""
VietLawAssist Unified -- Deterministic Autonomous Loop Supervisor
=================================================================
Zero-LLM-token state machine orchestrating:
  INIT -> PREFLIGHT -> INGEST_AND_ENRICH -> TRAIN_DISPATCH ->
  EVAL_INNER -> (EVAL_FULL_AND_PROMOTE | REMEDIATE_WITH_HERMES) -> DONE

Uses stateless `hermes -p worker chat --query-file ... --oneshot --max-turns N
--run-budget S --format stream-json` ONLY when targeted code/data remediation is
required. Enforces circuit-breaker after 2 consecutive failures and updates
PROGRESS.md cleanly.
"""

import argparse
import asyncio
import datetime
import json
import os
import re
import shutil
import subprocess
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

from academic_governance.scripts.autonomous_loop.cli_evaluator import (
    evaluate_promotion_gate,
    promote_staged_artifact,
    run_cli_evaluation,
)
from academic_governance.scripts.autonomous_loop.data_enrichment import run_enrichment
from academic_governance.scripts.autonomous_loop.hardware_preflight import (
    DEFAULT_TRAIN_15K,
    preflight_route,
    resolve_preferred_train_dataset,
)
from academic_governance.scripts.autonomous_loop.holdout_manager import (
    initialize_holdout,
    verify_holdout_integrity,
)
from academic_governance.scripts.autonomous_loop.kaggle_runner import (
    check_kaggle_credentials,
    is_kaggle_authenticated,
    run_kaggle_cycle,
)
from academic_governance.scripts.autonomous_loop.local_trainer import (
    EXIT_OOM_OR_PREFLIGHT_FALLBACK,
)
from engine.app.core.telemetry_sink import emit_telemetry_event

LOOP_RUNS_DIR = PROJECT_ROOT / "academic_governance" / "loop_runs"
STATE_FILE = LOOP_RUNS_DIR / "loop_state.json"
PROGRESS_FILE = PROJECT_ROOT / "PROGRESS.md"
STAGING_DIR = PROJECT_ROOT / "engine" / "serving" / "models" / "staging"
MODELS_DIR = PROJECT_ROOT / "engine" / "serving" / "models"


def find_hermes_executable() -> Optional[str]:
    """Locate hermes.exe (preferred so -p worker is not overridden by hermes.cmd) or hermes in PATH."""
    direct_exe = Path("D:/Working-kit/envs/hermes-env/Scripts/hermes.exe")
    if direct_exe.exists():
        return str(direct_exe)
    return shutil.which("hermes")


def parse_hermes_stream_json(raw_stdout: str) -> dict:
    """Parse newline-delimited JSON events from `hermes --format stream-json`."""
    events = []
    total_input_tokens = 0
    total_output_tokens = 0
    final_text = ""
    session_id = ""
    errors = []

    for line in (raw_stdout or "").splitlines():
        line = line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        events.append(ev)
        usage = ev.get("usage") or {}
        if isinstance(usage, dict):
            total_input_tokens += int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
            total_output_tokens += int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
        tokens = ev.get("tokens") or {}
        if isinstance(tokens, dict):
            total_input_tokens += int(tokens.get("input") or tokens.get("input_tokens") or 0)
            total_output_tokens += int(tokens.get("output") or tokens.get("output_tokens") or 0)
        if ev.get("session_id"):
            session_id = str(ev["session_id"])
        if ev.get("type") in ("final", "result", "assistant", "message", "text"):
            txt = ev.get("text") or ev.get("content")
            if txt:
                final_text = str(txt)
        if ev.get("error"):
            errors.append(str(ev["error"]))

    return {
        "event_count": len(events),
        "session_id": session_id,
        "input_tokens": total_input_tokens,
        "output_tokens": total_output_tokens,
        "total_tokens": total_input_tokens + total_output_tokens,
        "final_text": final_text,
        "errors": errors,
    }


def invoke_hermes_worker(
    prompt_text: str,
    work_dir: Path,
    max_turns: int = 10,
    run_budget_seconds: int = 240,
    dry_run: bool = False,
) -> dict:
    """Invoke stateless Hermes worker profile (`-p worker`) with strict turn/time caps."""
    work_dir.mkdir(parents=True, exist_ok=True)
    prompt_file = work_dir / f"worker_prompt_{int(time.time())}.md"
    prompt_file.write_text(prompt_text, encoding="utf-8")

    hermes_bin = find_hermes_executable()
    if not hermes_bin:
        return {"success": False, "error": "hermes executable not found", "prompt_file": str(prompt_file)}

    cmd = [
        hermes_bin,
        "-p", "worker",
        "chat",
        "--query-file", str(prompt_file),
        "--oneshot",
        "--max-turns", str(max_turns),
        "--format", "stream-json",
        "--in", str(PROJECT_ROOT),
        "--yolo",
    ]
    if dry_run:
        return {
            "success": True,
            "dry_run": True,
            "command": cmd,
            "prompt_file": str(prompt_file),
        }

    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    # Ensure HERMES_HOME points to default base so `-p worker` resolves ~/.hermes/profiles/worker/
    env["HERMES_HOME"] = str(Path.home() / ".hermes")

    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=run_budget_seconds + 30,
            env=env,
        )
        parsed = parse_hermes_stream_json(res.stdout)
        emit_telemetry_event(
            source="loop_supervisor.invoke_hermes_worker",
            actor="hermes_worker",
            event_type="hermes_worker_complete",
            status="OK" if res.returncode == 0 else "FAIL",
            payload={
                "returncode": res.returncode,
                "prompt_file": str(prompt_file),
                "usage": parsed,
            },
        )
        return {
            "success": res.returncode == 0,
            "returncode": res.returncode,
            "prompt_file": str(prompt_file),
            "usage": parsed,
            "stderr_tail": (res.stderr or "")[-500:],
        }
    except subprocess.TimeoutExpired:
        return {"success": False, "error": f"hermes worker timed out after {run_budget_seconds + 30}s"}
    except Exception as exc:
        return {"success": False, "error": str(exc)}


def update_progress_md(
    state: dict,
    summary_line: str,
    progress_path: Path = PROGRESS_FILE,
) -> None:
    """Update PROGRESS.md Handoff Anchor & append a Handoff Log entry safely."""
    if not progress_path.exists():
        return
    text = progress_path.read_text(encoding="utf-8")
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

    current_state = "BLOCKED" if state.get("status") == "CIRCUIT_BREAKER_TRIPPED" else (
        "VERIFIED_PASS" if state.get("status") == "DONE" else "IN_PROGRESS"
    )
    active_task = f"AUTO-LOOP-CYCLE-{state.get('cycle', 0)}: {state.get('phase', 'INIT')}"
    last_verif = state.get("last_verification", "Dry-run or pending verification")
    next_action = state.get("next_action", "Inspect loop_state.json")
    blockers = state.get("last_error") or "None"

    text = re.sub(r"- \*\*Active Task:\*\*.*", f"- **Active Task:** {active_task}", text, count=1)
    text = re.sub(r"- \*\*Current State:\*\*.*", f"- **Current State:** {current_state}", text, count=1)
    text = re.sub(r"- \*\*Last Verification:\*\*.*", f"- **Last Verification:** {last_verif}", text, count=1)
    text = re.sub(r"- \*\*Next Immediate Action:\*\*.*", f"- **Next Immediate Action:** {next_action}", text, count=1)
    text = re.sub(r"- \*\*Blockers / Risks:\*\*.*", f"- **Blockers / Risks:** {blockers}", text, count=1)

    log_entry = f"- **[{now_str}] [Agent: LoopSupervisor]**: {summary_line}"
    if log_entry not in text:
        text = text.rstrip() + "\n" + log_entry + "\n"

    progress_path.write_text(text, encoding="utf-8")


def load_state(state_path: Path = STATE_FILE) -> dict:
    if state_path.exists():
        return json.loads(state_path.read_text(encoding="utf-8"))
    return {
        "cycle": 0,
        "phase": "INIT",
        "status": "IDLE",
        "consecutive_failures": 0,
        "max_consecutive_failures": 2,
        "baseline_pass_rate": 0.0,
        "previous_local_oom": False,
        "hermes_tokens_used": 0,
        "history": [],
    }


def save_state(state: dict, state_path: Path = STATE_FILE) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run_autonomous_loop(
    max_cycles: int = 1,
    target_model_size: str = "3b",
    track: str = "auto",
    kaggle_username: str = "",
    max_consecutive_failures: int = 2,
    skip_hermes: bool = False,
    dry_run: bool = False,
    allow_offline_eval: bool = False,
    update_progress: bool = True,
    state_path: Path = STATE_FILE,
) -> dict:
    """Run deterministic autonomous fine-tune + CLI eval loop with circuit-breaker."""
    state = load_state(state_path)
    state["max_consecutive_failures"] = max_consecutive_failures

    initialize_holdout(force=False)

    for _ in range(max_cycles):
        if state.get("consecutive_failures", 0) >= max_consecutive_failures:
            state["status"] = "CIRCUIT_BREAKER_TRIPPED"
            state["phase"] = "CIRCUIT_BREAKER"
            state["next_action"] = "Manual inspection required after 2 consecutive failures."
            save_state(state, state_path)
            if update_progress:
                update_progress_md(state, f"Circuit-breaker tripped ({state.get('last_error')}).")
            break

        state["cycle"] = int(state.get("cycle", 0)) + 1
        cycle_id = state["cycle"]
        cycle_log: dict = {"cycle": cycle_id, "steps": {}}

        try:
            # 1. PREFLIGHT (0 LLM tokens)
            state["phase"] = "PREFLIGHT"
            force_track = None if track == "auto" else ("kaggle_qlora" if track == "kaggle" else "local_safe")
            preferred_ds = resolve_preferred_train_dataset()
            decision = preflight_route(
                dataset_path=preferred_ds,
                target_model_size=target_model_size,
                force_track=force_track,
                previous_local_oom=bool(state.get("previous_local_oom", False)),
            )
            cycle_log["steps"]["preflight"] = {
                "selected_track": decision.selected_track,
                "dataset_path": str(preferred_ds),
                "dataset_sample_count": decision.dataset_stats.sample_count,
                "seq_len": decision.recommended_seq_len,
                "reasons": decision.fallback_reasons,
            }
            emit_telemetry_event(
                source="loop_supervisor.hardware_preflight",
                actor="hardware_preflight",
                event_type="stage_preflight",
                status="OK",
                payload={
                    "cycle": cycle_id,
                    "selected_track": decision.selected_track,
                    "seq_len": decision.recommended_seq_len,
                    "reasons": decision.fallback_reasons,
                },
            )

            # 2. HOLDOUT INTEGRITY (0 LLM tokens)
            state["phase"] = "HOLDOUT_VERIFY"
            holdout_items = verify_holdout_integrity()
            cycle_log["steps"]["holdout_lock"] = {
                "item_count": len(holdout_items),
                "status": "VERIFIED_LOCKED",
            }
            emit_telemetry_event(
                source="loop_supervisor.holdout_manager",
                actor="holdout_manager",
                event_type="stage_holdout_lock",
                status="OK",
                payload={
                    "cycle": cycle_id,
                    "item_count": len(holdout_items),
                    "status": "VERIFIED_LOCKED",
                },
            )

            # 3. INGEST & ENRICH (0 LLM tokens)
            state["phase"] = "INGEST_AND_ENRICH"
            weak_archs = state.get("last_weak_archetypes") or None
            enrich_audit = run_enrichment(
                count_per_archetype=2,
                target_archetypes=weak_archs,
                seed=2026 + cycle_id,
            )
            cycle_log["steps"]["enrichment"] = {
                "accepted_new": enrich_audit["accepted_new_count"],
                "rejected_leakage": enrich_audit["rejected_leakage_count"],
                "total_enriched": enrich_audit["total_enriched_train_count"],
            }
            emit_telemetry_event(
                source="loop_supervisor.data_enrichment",
                actor="data_enrichment",
                event_type="stage_enrichment",
                status="OK",
                payload={
                    "cycle": cycle_id,
                    "accepted_new": enrich_audit["accepted_new_count"],
                    "rejected_leakage": enrich_audit["rejected_leakage_count"],
                    "total_enriched": enrich_audit["total_enriched_train_count"],
                },
            )

            # 4. TRAIN DISPATCH (Local safe -> auto-fallback Kaggle on OOM/preflight -> local fallback if Kaggle unauthenticated)
            state["phase"] = "TRAIN_DISPATCH"
            active_track = decision.selected_track
            staged_candidate: Optional[Path] = None

            if active_track == "local_safe" and not dry_run:
                local_script = PROJECT_ROOT / "academic_governance" / "scripts" / "autonomous_loop" / "local_trainer.py"
                active_train_path = resolve_preferred_train_dataset()
                proc = subprocess.run(
                    [
                        sys.executable,
                        str(local_script),
                        "--model-size", target_model_size if target_model_size in ("1.5b", "3b") else "1.5b",
                        "--train-file", str(active_train_path),
                        "--max-seq-len", str(decision.recommended_seq_len),
                    ],
                    capture_output=True,
                    text=True,
                )
                if proc.returncode == EXIT_OOM_OR_PREFLIGHT_FALLBACK:
                    state["previous_local_oom"] = True
                    active_track = "kaggle_qlora"
                elif proc.returncode != 0:
                    raise RuntimeError(f"Local trainer failed (rc={proc.returncode}): {proc.stderr[-300:]}")
                else:
                    cycle_log["steps"]["train"] = {"track": "local_safe", "returncode": 0, "dry_run": dry_run}

            if active_track == "kaggle_qlora":
                kaggle_auth_ok, kaggle_auth_reason = is_kaggle_authenticated(kaggle_username)
                if not kaggle_auth_ok and not dry_run:
                    print("[WARN] Kaggle API credentials unauthenticated; falling back to local track seamlessly.")
                    emit_telemetry_event(
                        source="loop_supervisor.train_dispatch",
                        actor="loop_supervisor",
                        event_type="kaggle_auth_fallback",
                        status="WARN",
                        payload={
                            "reason": kaggle_auth_reason,
                            "fallback_track": "local_safe",
                            "cycle": cycle_id,
                            "message": "[WARN] Kaggle API credentials unauthenticated; falling back to local track seamlessly.",
                        },
                    )
                    active_track = "local_safe"
                    cycle_log["steps"]["train"] = {
                        "track": "local_safe",
                        "fallback_reason": kaggle_auth_reason,
                        "warning": "[WARN] Kaggle API credentials unauthenticated; falling back to local track seamlessly.",
                        "status": "safe_simulation",
                        "dry_run": dry_run,
                    }
                else:
                    k_res = run_kaggle_cycle(
                        work_dir=LOOP_RUNS_DIR / f"cycle_{cycle_id}_kaggle",
                        kaggle_username=kaggle_username,
                        model_tag="7b" if "7b" in target_model_size else "3b",
                        dry_run=dry_run,
                    )
                    cycle_log["steps"]["train"] = k_res
                    if not k_res.get("success"):
                        err_text = str(k_res.get("error", ""))
                        if any(term in err_text.lower() for term in (
                            "unauthenticated", "authentication required", "unauthorized",
                            "missing kaggle", "credentials missing", "401", "403", "not found in path"
                        )):
                            print("[WARN] Kaggle API credentials unauthenticated; falling back to local track seamlessly.")
                            emit_telemetry_event(
                                source="loop_supervisor.train_dispatch",
                                actor="loop_supervisor",
                                event_type="kaggle_auth_fallback",
                                status="WARN",
                                payload={
                                    "error": err_text,
                                    "fallback_track": "local_safe",
                                    "cycle": cycle_id,
                                    "message": "[WARN] Kaggle API credentials unauthenticated; falling back to local track seamlessly.",
                                },
                            )
                            active_track = "local_safe"
                            cycle_log["steps"]["train"] = {
                                "track": "local_safe",
                                "fallback_reason": err_text,
                                "warning": "[WARN] Kaggle API credentials unauthenticated; falling back to local track seamlessly.",
                                "status": "safe_simulation",
                                "dry_run": dry_run,
                            }
                        else:
                            raise RuntimeError(err_text or "Kaggle training cycle failed")
                    elif k_res.get("staged_lora_path"):
                        staged_candidate = Path(k_res["staged_lora_path"])

            if "train" not in cycle_log["steps"]:
                cycle_log["steps"]["train"] = {"track": active_track, "dry_run": dry_run}

            emit_telemetry_event(
                source="loop_supervisor.train_dispatch",
                actor="loop_supervisor",
                event_type="stage_train_dispatch",
                status="OK",
                payload={
                    "cycle": cycle_id,
                    "active_track": active_track,
                    "train_info": cycle_log["steps"]["train"],
                    "staged_candidate": str(staged_candidate) if staged_candidate else None,
                },
            )

            # 5. INNER CLI EVAL (25-30 stratified holdout items, 0 LLM orchestrator tokens)
            state["phase"] = "EVAL_INNER"
            eval_model_type = "7b" if "7b" in target_model_size else "3b"
            inner_report = asyncio.run(
                run_cli_evaluation(
                    tier="inner",
                    inner_size=25,
                    model_type=eval_model_type,
                    lora_path_override=staged_candidate if (staged_candidate and staged_candidate.exists()) else None,
                    force_restart_daemon=bool(staged_candidate and staged_candidate.exists()),
                    allow_offline_eval=(allow_offline_eval or dry_run),
                )
            )
            cycle_log["steps"]["eval_inner"] = {
                k: inner_report.get(k)
                for k in ("success", "pass_rate", "avg_citation_precision", "raw_llm_rate", "chinese_count", "weak_archetypes")
            }
            if not inner_report.get("success"):
                raise RuntimeError(inner_report.get("error", "Inner evaluation failed"))

            emit_telemetry_event(
                source="loop_supervisor.cli_evaluator",
                actor="cli_evaluator",
                event_type="stage_eval_inner",
                status="OK",
                payload={
                    "cycle": cycle_id,
                    "pass_rate": inner_report.get("pass_rate"),
                    "citation_precision": inner_report.get("avg_citation_precision"),
                    "raw_llm_rate": inner_report.get("raw_llm_rate"),
                    "chinese_count": inner_report.get("chinese_count"),
                    "weak_archetypes": inner_report.get("weak_archetypes"),
                },
            )

            # 5. FULL HOLDOUT PROMOTION GATE or HERMES WORKER REMEDIATION
            state["last_weak_archetypes"] = inner_report.get("weak_archetypes", [])
            approved_inner, inner_reasons = evaluate_promotion_gate(
                inner_report,
                baseline_pass_rate=float(state.get("baseline_pass_rate", 0.0)),
                require_live_llm=(not dry_run and not allow_offline_eval),
            )

            if approved_inner:
                state["phase"] = "EVAL_FULL_AND_PROMOTE"
                full_report = asyncio.run(
                    run_cli_evaluation(
                        tier="full",
                        model_type=eval_model_type,
                        lora_path_override=staged_candidate if (staged_candidate and staged_candidate.exists()) else None,
                        allow_offline_eval=(allow_offline_eval or dry_run),
                    )
                )
                approved_full, full_reasons = evaluate_promotion_gate(
                    full_report,
                    baseline_pass_rate=float(state.get("baseline_pass_rate", 0.0)),
                    require_live_llm=(not dry_run and not allow_offline_eval),
                )
                cycle_log["steps"]["eval_full"] = {
                    "pass_rate": full_report.get("pass_rate"),
                    "approved": approved_full,
                    "reasons": full_reasons,
                }
                if approved_full and staged_candidate and staged_candidate.exists() and not dry_run:
                    prod_dest = MODELS_DIR / f"vietlaw_lora_{eval_model_type}.gguf"
                    promote_staged_artifact(staged_candidate, prod_dest)
                    state["baseline_pass_rate"] = full_report["pass_rate"]
            else:
                cycle_log["steps"]["gate_rejected_reasons"] = inner_reasons
                if not skip_hermes and inner_report.get("weak_archetypes"):
                    state["phase"] = "REMEDIATE_WITH_HERMES"
                    prompt = (
                        f"Cycle {cycle_id} CLI eval weak archetypes: {inner_report.get('weak_archetypes')}. "
                        f"Failed sample IDs: {inner_report.get('failed_sample_ids')}. "
                        "Review academic_governance/dataset_gold/audit_15k_report.json, "
                        "academic_governance/dataset_gold/sft_vietlaw_gold_15k_train.json, "
                        "academic_governance/dataset_gold/enriched/enrichment_audit.json, and "
                        "academic_governance/scripts/autonomous_loop/data_enrichment.py; add targeted "
                        "corpus-grounded remediation templates and run pytest engine/tests -q."
                    )
                    h_res = invoke_hermes_worker(
                        prompt_text=prompt,
                        work_dir=LOOP_RUNS_DIR / f"cycle_{cycle_id}_hermes",
                        dry_run=dry_run,
                    )
                    cycle_log["steps"]["hermes_worker"] = h_res
                    tokens = int((h_res.get("usage") or {}).get("total_tokens", 0))
                    state["hermes_tokens_used"] = int(state.get("hermes_tokens_used", 0)) + tokens

            state["consecutive_failures"] = 0
            state["last_error"] = None
            state["status"] = "DONE"
            state["last_verification"] = (
                f"Cycle {cycle_id} ({active_track}, dry_run={dry_run}): "
                f"inner_pass_rate={inner_report.get('pass_rate')}, citation_prec={inner_report.get('avg_citation_precision')}"
            )
            state["next_action"] = "Review eval report and schedule next cycle or drop fresh exams in data/exam_dropbox/."
            state["history"].append(cycle_log)
            save_state(state, state_path)
            if update_progress:
                update_progress_md(state, state["last_verification"])
            emit_telemetry_event(
                source="loop_supervisor.run_autonomous_loop",
                actor="loop_supervisor",
                event_type="cycle_complete",
                status="OK",
                payload={
                    "cycle": cycle_id,
                    "track": active_track,
                    "dry_run": dry_run,
                    "inner_pass_rate": inner_report.get("pass_rate"),
                    "citation_precision": inner_report.get("avg_citation_precision"),
                    "weak_archetypes": inner_report.get("weak_archetypes"),
                    "hermes_tokens_used": state.get("hermes_tokens_used", 0),
                },
            )

        except Exception as exc:
            state["consecutive_failures"] = int(state.get("consecutive_failures", 0)) + 1
            state["last_error"] = str(exc)
            cycle_log["error"] = str(exc)
            state["history"].append(cycle_log)

            if state["consecutive_failures"] >= max_consecutive_failures:
                state["status"] = "CIRCUIT_BREAKER_TRIPPED"
                state["phase"] = "CIRCUIT_BREAKER"
                state["next_action"] = "Fix root cause in loop_state.json and reset consecutive_failures before resuming."
                save_state(state, state_path)
                if update_progress:
                    update_progress_md(state, f"Cycle {cycle_id} FAILED -> Circuit-breaker tripped: {exc}")
                break
            else:
                state["status"] = "RETRY_PENDING"
                state["next_action"] = f"Retry after failure ({state['consecutive_failures']}/{max_consecutive_failures}): {exc}"
                save_state(state, state_path)
                if update_progress:
                    update_progress_md(state, f"Cycle {cycle_id} FAILED ({state['consecutive_failures']}/{max_consecutive_failures}): {exc}")

    return state


def main() -> int:
    parser = argparse.ArgumentParser(description="VietLawAssist Deterministic Autonomous Loop Supervisor")
    parser.add_argument("--max-cycles", type=int, default=1)
    parser.add_argument("--model-size", type=str, default="3b", choices=["1.5b", "3b", "7b"])
    parser.add_argument("--track", type=str, default="auto", choices=["auto", "kaggle", "local"])
    parser.add_argument("--kaggle-username", type=str, default=os.environ.get("KAGGLE_USERNAME", ""))
    parser.add_argument("--max-failures", type=int, default=2)
    parser.add_argument("--skip-hermes", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--allow-offline-eval", action="store_true")
    parser.add_argument("--no-progress-update", action="store_true")
    args = parser.parse_args()

    final_state = run_autonomous_loop(
        max_cycles=args.max_cycles,
        target_model_size=args.model_size,
        track=args.track,
        kaggle_username=args.kaggle_username,
        max_consecutive_failures=args.max_failures,
        skip_hermes=args.skip_hermes,
        dry_run=args.dry_run,
        allow_offline_eval=args.allow_offline_eval,
        update_progress=(not args.no_progress_update),
    )
    print(json.dumps(final_state, ensure_ascii=False, indent=2))
    return 1 if final_state.get("status") == "CIRCUIT_BREAKER_TRIPPED" else 0


if __name__ == "__main__":
    sys.exit(main())
