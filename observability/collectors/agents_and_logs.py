"""
Agent Reasoning Logs, Step-by-Step Execution Traces, Workstation Roster & API Flow Topology Collector.
Exposes raw/unvarnished ("tran trui") operations of:
- Antigravity IDE / Harness (PROGRESS.md anchor & handoff log, GEMINI.md, harness rules)
- Hermes Default / Quan su (~/.hermes/SOUL.md, config.yaml, gateway_state.json, spawn-ledger.json, state.db sessions)
- Hermes Worker (-p worker) & Hermes Red-Teamer (-p red-teamer)
- LoopSupervisor (loop_state.json phase transitions, kaggle bundles, worker prompts)
- PBL6 Inference & Guardrail (telemetry_events.jsonl traces)
- Multi-source log explorer with strict secret redaction.
"""

import datetime
import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Optional

from observability.config import ObserverPaths, redact_secrets

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def parse_progress_md(progress_path: Path) -> dict[str, Any]:
    """Parse PROGRESS.md Handoff Anchor, Default-FAIL table, and Handoff Log entries."""
    if not progress_path.exists():
        return {"exists": False, "path": str(progress_path)}

    text = progress_path.read_text(encoding="utf-8", errors="replace")
    anchor: dict[str, str] = {}
    for m in re.finditer(r"^- \*\*([^:*]+):\*\*\s*(.+)$", text, flags=re.MULTILINE):
        anchor[m.group(1).strip()] = m.group(2).strip()

    tasks: list[dict[str, str]] = []
    for line in text.splitlines():
        if line.startswith("| **"):
            cols = [c.strip() for c in line.strip("|").split("|")]
            if len(cols) >= 7:
                tasks.append(
                    {
                        "id": cols[0].replace("**", ""),
                        "name": cols[1],
                        "status": cols[2],
                        "command": cols[3].strip("`"),
                        "exit_code": cols[4].strip("`"),
                        "evidence": cols[5],
                        "timestamp": cols[6],
                    }
                )

    handoff_logs: list[dict[str, str]] = []
    current_entry: Optional[dict[str, str]] = None
    in_log_section = False
    for line in text.splitlines():
        if line.startswith("## Nhật Ký Chi Tiết"):
            in_log_section = True
            continue
        if not in_log_section:
            continue
        m_head = re.match(r"^- \*\*\[([^\]]+)\]\s*\[([^\]]+)\]\*\*:\s*(.*)$", line)
        if m_head:
            if current_entry:
                handoff_logs.append(current_entry)
            current_entry = {
                "timestamp": m_head.group(1),
                "agent": m_head.group(2),
                "summary": m_head.group(3),
                "details": [],
            }
        elif current_entry and line.strip():
            current_entry["details"].append(line.strip())
    if current_entry:
        handoff_logs.append(current_entry)

    return {
        "exists": True,
        "path": str(progress_path),
        "anchor": anchor,
        "tasks": tasks,
        "handoff_logs": list(reversed(handoff_logs)),
    }


def collect_loop_supervisor_state(paths: ObserverPaths) -> dict[str, Any]:
    """Read loop_state.json, cycle worker prompts, and kaggle bundle metadata."""
    loop_dir = paths.project_root / "academic_governance" / "loop_runs"
    state_file = loop_dir / "loop_state.json"
    state: dict[str, Any] = {}
    if state_file.exists():
        try:
            state = json.loads(state_file.read_text(encoding="utf-8"))
        except Exception as exc:
            state = {"error": str(exc)}

    worker_prompts: list[dict[str, Any]] = []
    kaggle_cycles: list[dict[str, Any]] = []
    if loop_dir.exists():
        for pf in sorted(loop_dir.glob("cycle_*_hermes/worker_prompt_*.md"), key=lambda p: p.stat().st_mtime, reverse=True):
            worker_prompts.append(
                {
                    "cycle_dir": pf.parent.name,
                    "file": pf.name,
                    "path": str(pf),
                    "modified_at": datetime.datetime.fromtimestamp(pf.stat().st_mtime).isoformat(timespec="seconds"),
                    "content": redact_secrets(pf.read_text(encoding="utf-8", errors="replace")),
                }
            )
        for kd in sorted(loop_dir.glob("cycle_*_kaggle")):
            if kd.is_dir():
                ds_meta = kd / "dataset_bundle" / "dataset-metadata.json"
                kn_meta = kd / "kernel_bundle" / "kernel-metadata.json"
                files_cnt = sum(1 for _ in kd.rglob("*") if _.is_file())
                kaggle_cycles.append(
                    {
                        "cycle_dir": kd.name,
                        "files_count": files_cnt,
                        "dataset_meta_exists": ds_meta.exists(),
                        "kernel_meta_exists": kn_meta.exists(),
                        "kernel_meta": redact_secrets(kn_meta.read_text(encoding="utf-8", errors="replace")) if kn_meta.exists() else None,
                    }
                )

    return {
        "state_file": str(state_file),
        "exists": state_file.exists(),
        "state": state,
        "worker_prompts": worker_prompts,
        "kaggle_cycles": kaggle_cycles,
    }


def _inspect_hermes_profile(name: str, role: str, workstation: str, profile_dir: Path) -> dict[str, Any]:
    soul_path = profile_dir / "SOUL.md"
    cfg_path = profile_dir / "config.yaml"
    db_path = profile_dir / "state.db"

    soul_preview = ""
    soul_bytes = 0
    if soul_path.exists():
        raw_soul = soul_path.read_text(encoding="utf-8", errors="replace")
        soul_bytes = len(raw_soul.encode("utf-8"))
        soul_preview = redact_secrets(raw_soul[:1200])

    model_binding = "unknown"
    base_url = "unknown"
    aux_slots_count = 0
    cfg_redacted = ""
    if cfg_path.exists():
        raw_cfg = cfg_path.read_text(encoding="utf-8", errors="replace")
        cfg_redacted = redact_secrets(raw_cfg)
        m_name = re.search(r"^\s*name:\s*[\"']?([^\"'\r\n]+)", raw_cfg, flags=re.MULTILINE)
        m_url = re.search(r"^\s*base_url:\s*[\"']?([^\"'\r\n]+)", raw_cfg, flags=re.MULTILINE)
        if m_name:
            model_binding = m_name.group(1).strip()
        if m_url:
            base_url = m_url.group(1).strip()
        aux_slots_count = len(re.findall(r"^\s{2}[a-z_]+:\s*$", raw_cfg, flags=re.MULTILINE))

    sessions: list[dict[str, Any]] = []
    worker_execs: list[dict[str, Any]] = []
    if db_path.exists():
        try:
            conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=2.0)
            conn.row_factory = sqlite3.Row
            for r in conn.execute(
                "SELECT id, source, model, title, started_at, ended_at, end_reason, message_count, "
                "tool_call_count, api_call_count, input_tokens, output_tokens, reasoning_tokens, "
                "estimated_cost_usd, cwd, profile_name "
                "FROM sessions ORDER BY started_at DESC LIMIT 25"
            ).fetchall():
                sessions.append(dict(r))
            for r in conn.execute(
                "SELECT execution_id, session_id, kind, status, last_sequence FROM worker_executions LIMIT 25"
            ).fetchall():
                worker_execs.append(dict(r))
            conn.close()
        except Exception:
            pass

    return {
        "id": name,
        "role": role,
        "workstation": workstation,
        "profile_dir": str(profile_dir),
        "soul_exists": soul_path.exists(),
        "soul_bytes": soul_bytes,
        "soul_preview": soul_preview,
        "config_exists": cfg_path.exists(),
        "model_binding": model_binding,
        "base_url": base_url,
        "aux_slots_count": aux_slots_count,
        "config_redacted": cfg_redacted,
        "db_exists": db_path.exists(),
        "sessions": sessions,
        "worker_executions": worker_execs,
    }


def collect_hermes_session_transcript(paths: ObserverPaths, profile_id: str, session_id: str) -> dict[str, Any]:
    """Retrieve full naked message + reasoning + tool_calls transcript for a Hermes session."""
    profile_map = {
        "hermes_default": paths.hermes_home / "state.db",
        "hermes_worker": paths.hermes_home / "profiles" / "worker" / "state.db",
        "hermes_red_teamer": paths.hermes_home / "profiles" / "red-teamer" / "state.db",
        "hermes_local_default": paths.hermes_local_home / "state.db",
        "hermes_local_worker": paths.hermes_local_home / "profiles" / "worker" / "state.db",
        "hermes_local_red_teamer": paths.hermes_local_home / "profiles" / "red-teamer" / "state.db",
    }
    db_path = profile_map.get(profile_id)
    if not db_path or not db_path.exists():
        return {"found": False, "error": f"state.db not found for profile={profile_id}"}

    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=2.0)
    try:
        conn.row_factory = sqlite3.Row
        sess = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not sess:
            return {"found": False, "error": f"session_id={session_id} not found"}
        sess_dict = dict(sess)
        for sk in ("title", "cwd"):
            if sess_dict.get(sk):
                sess_dict[sk] = redact_secrets(str(sess_dict[sk]))
        msgs = []
        for m in conn.execute(
            "SELECT id, role, content, reasoning, reasoning_content, tool_name, tool_calls, "
            "token_count, finish_reason, timestamp FROM messages WHERE session_id = ? ORDER BY id ASC",
            (session_id,),
        ).fetchall():
            d = dict(m)
            for k in ("content", "reasoning", "reasoning_content", "tool_calls"):
                if d.get(k):
                    d[k] = redact_secrets(str(d[k]))
            msgs.append(d)
        return {
            "found": True,
            "session": sess_dict,
            "messages": msgs,
        }
    finally:
        conn.close()


def collect_agent_roster(paths: ObserverPaths) -> dict[str, Any]:
    """Assemble every agent/component at every workstation with its rules, state, and sessions."""
    agents: list[dict[str, Any]] = []

    # 1. Hermes profiles (user home + local appdata fallback sessions if present)
    agents.append(
        _inspect_hermes_profile(
            "hermes_default",
            "Strategic Consigliere (3-Chamber Advisory)",
            str(paths.hermes_home),
            paths.hermes_home,
        )
    )
    agents.append(
        _inspect_hermes_profile(
            "hermes_worker",
            "Headless Remediation Worker (`hermes -p worker`, zero 3-chamber leak)",
            str(paths.hermes_home / "profiles" / "worker"),
            paths.hermes_home / "profiles" / "worker",
        )
    )
    agents.append(
        _inspect_hermes_profile(
            "hermes_red_teamer",
            "Skeptical Red-Team Auditor (`hermes -p red-teamer`)",
            str(paths.hermes_home / "profiles" / "red-teamer"),
            paths.hermes_home / "profiles" / "red-teamer",
        )
    )

    # Attach any sessions recorded under %LOCALAPPDATA%\hermes so gateway sessions are clickable
    local_specs = [
        ("hermes_local_default", paths.hermes_local_home),
        ("hermes_local_worker", paths.hermes_local_home / "profiles" / "worker"),
        ("hermes_local_red_teamer", paths.hermes_local_home / "profiles" / "red-teamer"),
    ]
    for idx, (local_id, local_dir) in enumerate(local_specs):
        if local_dir.exists() and (local_dir / "state.db").exists():
            local_info = _inspect_hermes_profile(local_id, "", str(local_dir), local_dir)
            seen_ids = {s.get("id") for s in agents[idx]["sessions"]}
            for ls in local_info["sessions"]:
                ls["storage_profile_id"] = local_id
                if ls.get("id") not in seen_ids:
                    agents[idx]["sessions"].append(ls)
            if local_info["worker_executions"]:
                agents[idx]["worker_executions"].extend(local_info["worker_executions"])

    # 2. Gateway & spawn ledger
    gateway_state = {}
    gw_file = paths.hermes_home / "gateway_state.json"
    if gw_file.exists():
        try:
            gateway_state = json.loads(gw_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    spawn_ledger = []
    sl_file = paths.hermes_home / "spawn-ledger.json"
    if sl_file.exists():
        try:
            raw_sl = json.loads(sl_file.read_text(encoding="utf-8"))
            if isinstance(raw_sl, list):
                for item in raw_sl:
                    if isinstance(item, dict) and "argv" in item:
                        item["argv"] = redact_secrets(str(item["argv"]))
                spawn_ledger = raw_sl
        except Exception:
            pass

    # 3. Antigravity Harness, Working-Kit Rules & Templates
    gemini_md = Path.home() / ".gemini" / "GEMINI.md"
    harness_files = []
    harness_dir = paths.working_kit_dir / "harness"
    if harness_dir.exists():
        for hf in sorted(harness_dir.glob("*.md")):
            harness_files.append({"name": hf.name, "size_kb": round(hf.stat().st_size / 1024, 2)})

    harness_sync_path = paths.working_kit_dir / "scripts" / "harness_sync.py"
    rules_cfg_path = paths.working_kit_dir / "rules" / "config.yaml"
    eco_cfg_path = paths.working_kit_dir / "ecosystem.config.cjs"
    tpl_loop_dir = paths.working_kit_dir / "templates" / "autonomous-finetune-loop"
    tpl_loop_files = (
        sorted(f.name for f in tpl_loop_dir.iterdir() if f.is_file())
        if tpl_loop_dir.exists()
        else []
    )

    progress = parse_progress_md(paths.project_root / "PROGRESS.md")
    loop_sup = collect_loop_supervisor_state(paths)

    return {
        "collected_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "hermes_profiles": agents,
        "gateway_state": gateway_state,
        "spawn_ledger": spawn_ledger,
        "antigravity_harness": {
            "gemini_md_path": str(gemini_md),
            "gemini_md_exists": gemini_md.exists(),
            "gemini_md_kb": round(gemini_md.stat().st_size / 1024, 2) if gemini_md.exists() else 0.0,
            "source_truth_files": harness_files,
            "harness_sync_exists": harness_sync_path.exists(),
            "harness_sync_path": str(harness_sync_path),
            "rules_config_exists": rules_cfg_path.exists(),
            "rules_config_redacted": redact_secrets(rules_cfg_path.read_text(encoding="utf-8", errors="replace")[:2400]) if rules_cfg_path.exists() else "",
            "ecosystem_config_exists": eco_cfg_path.exists(),
            "template_loop_files": tpl_loop_files,
        },
        "progress": progress,
        "loop_supervisor": loop_sup,
    }


def list_log_sources(paths: ObserverPaths) -> list[dict[str, Any]]:
    """Discover all real operational log files across PBL6, Hermes, 9Router, Headroom, and PM2."""
    candidates = [
        ("llama_server", "llama-server.exe GGUF Inference Log", paths.project_root / "engine" / "serving" / "logs" / "llama_server.log"),
        ("telemetry_events", "PBL6 + Loop Structured Telemetry Trace (JSONL)", paths.telemetry_log_path),
        ("hermes_agent", "Hermes Default Agent Log", paths.hermes_home / "logs" / "agent.log"),
        ("hermes_errors", "Hermes Default Errors Log", paths.hermes_home / "logs" / "errors.log"),
        ("hermes_gateway", "Hermes Gateway Log", paths.hermes_home / "logs" / "gateway.log"),
        ("hermes_worker_agent", "Hermes Worker (-p worker) Agent Log", paths.hermes_home / "profiles" / "worker" / "logs" / "agent.log"),
        ("hermes_redteam_agent", "Hermes Red-Teamer (-p red-teamer) Agent Log", paths.hermes_home / "profiles" / "red-teamer" / "logs" / "agent.log"),
        ("headroom_proxy", "Headroom AST Sidecar (:8787) Log", paths.headroom_dir / "logs" / "proxy-8787.log"),
        ("pm2_9router_out", "PM2 9Router Hub Out Log", paths.pm2_home / "logs" / "9router-hub-out.log"),
        ("pm2_9router_err", "PM2 9Router Hub Error Log", paths.pm2_home / "logs" / "9router-hub-error.log"),
        ("pm2_headroom_out", "PM2 Headroom Sidecar Out Log", paths.pm2_home / "logs" / "headroom-sidecar-out.log"),
        ("pm2_headroom_err", "PM2 Headroom Sidecar Error Log", paths.pm2_home / "logs" / "headroom-sidecar-error.log"),
    ]

    sources = []
    for sid, label, path in candidates:
        exists = path.exists()
        st = path.stat() if exists else None
        sources.append(
            {
                "id": sid,
                "label": label,
                "path": str(path),
                "exists": exists,
                "size_kb": round(st.st_size / 1024, 2) if st else 0.0,
                "modified_at": datetime.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds") if st else None,
            }
        )
    return sources


def read_log_tail(
    paths: ObserverPaths,
    source_id: str,
    tail: int = 120,
    query: str = "",
) -> dict[str, Any]:
    """Read tail lines of a real log file with optional case-insensitive search and secret redaction."""
    sources = {s["id"]: s for s in list_log_sources(paths)}
    if source_id not in sources:
        return {"found": False, "error": f"Unknown log source: {source_id}", "lines": []}

    info = sources[source_id]
    path = Path(info["path"])
    if not path.exists():
        return {"found": False, "info": info, "lines": [], "total_lines": 0}

    raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    total_lines = len(raw_lines)
    if query.strip():
        q_low = query.strip().lower()
        filtered = [ln for ln in raw_lines if q_low in ln.lower()]
    else:
        filtered = raw_lines

    clamped_tail = max(1, min(1000, int(tail)))
    sliced = [_ANSI_RE.sub("", redact_secrets(ln)) for ln in filtered[-clamped_tail:]]
    return {
        "found": True,
        "info": info,
        "total_lines": total_lines,
        "matched_lines": len(filtered),
        "lines": sliced,
    }


def read_telemetry_traces(paths: ObserverPaths, limit: int = 80) -> list[dict[str, Any]]:
    """Read structured step-by-step trace events from telemetry_events.jsonl (newest first)."""
    t_path = paths.telemetry_log_path
    if not t_path.exists():
        return []
    events = []
    for line in t_path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            events.append(json.loads(redact_secrets(s)))
        except Exception:
            continue
    return list(reversed(events[-max(1, min(500, limit)) :]))


def build_system_topology(
    endpoints: list[dict[str, Any]],
    tokens_snapshot: dict[str, Any],
    agent_snapshot: dict[str, Any],
) -> dict[str, Any]:
    """Construct the exact end-to-end architectural flow graph with live status & metrics."""
    ep_map = {e["port"]: e for e in endpoints}
    loop_state = (agent_snapshot.get("loop_supervisor") or {}).get("state") or {}
    llama_sum = (tokens_snapshot.get("llama_server") or {}).get("summary") or {}
    nr = tokens_snapshot.get("nine_router") or {}
    hr = tokens_snapshot.get("headroom") or {}
    hermes_tot = (tokens_snapshot.get("hermes_tokens") or {}).get("totals") or {}

    nodes = [
        {
            "id": "student_cli",
            "group": "PBL6_INFERENCE",
            "label": "Student UI / CLI Evaluator",
            "port": 5173,
            "status": "READY",
            "metrics": f"Holdout eval reports: {len((tokens_snapshot.get('datasets_and_eval') or {}).get('eval_reports', []))}",
        },
        {
            "id": "pbl6_fastapi",
            "group": "PBL6_INFERENCE",
            "label": "PBL6 FastAPI Engine",
            "port": 8000,
            "status": "ONLINE" if ep_map.get(8000, {}).get("online") else "OFFLINE",
            "latency_ms": ep_map.get(8000, {}).get("latency_ms"),
            "metrics": "Hybrid RAG + AST Sandbox + Guardrail",
        },
        {
            "id": "llama_server",
            "group": "PBL6_INFERENCE",
            "label": "llama-server.exe (GGUF)",
            "port": 8088,
            "status": "ONLINE" if ep_map.get(8088, {}).get("online") else "OFFLINE",
            "latency_ms": ep_map.get(8088, {}).get("latency_ms"),
            "metrics": (
                f"Avg {llama_sum.get('avg_eval_tps')} tok/s | {llama_sum.get('total_completions', 0)} runs"
                if llama_sum.get("avg_eval_tps")
                else "No completions parsed"
            ),
        },
        {
            "id": "loop_supervisor",
            "group": "AUTONOMOUS_LOOP",
            "label": "LoopSupervisor (0-Token FSM)",
            "port": None,
            "status": str(loop_state.get("status") or "IDLE"),
            "metrics": f"Cycle {loop_state.get('cycle', 0)} | Phase {loop_state.get('phase', 'INIT')}",
        },
        {
            "id": "kaggle_t4",
            "group": "AUTONOMOUS_LOOP",
            "label": "Kaggle Cloud T4 QLoRA",
            "port": None,
            "status": "CLOUD_TRACK",
            "metrics": "Track A (16GB VRAM) -> Staging GGUF",
        },
        {
            "id": "hermes_agents",
            "group": "AGENT_ROUTING",
            "label": "Hermes Agents (default / worker / red-teamer)",
            "port": None,
            "status": str((agent_snapshot.get("gateway_state") or {}).get("gateway_state") or "STANDBY").upper(),
            "metrics": (
                f"{hermes_tot.get('sessions', 0)} sessions | "
                f"{hermes_tot.get('input_tokens', 0) + hermes_tot.get('output_tokens', 0)} tokens"
            ),
        },
        {
            "id": "nine_router",
            "group": "AGENT_ROUTING",
            "label": "9Router Central Hub",
            "port": 20128,
            "status": "ONLINE" if ep_map.get(20128, {}).get("online") else "OFFLINE",
            "latency_ms": ep_map.get(20128, {}).get("latency_ms"),
            "metrics": f"{len(nr.get('combos', []))} combos | {nr.get('usage_history_count', 0)} logged calls",
        },
        {
            "id": "headroom_sidecar",
            "group": "AGENT_ROUTING",
            "label": "Headroom AST Sidecar",
            "port": 8787,
            "status": "ONLINE" if ep_map.get(8787, {}).get("online") else "OFFLINE (FAIL-OPEN)",
            "latency_ms": ep_map.get(8787, {}).get("latency_ms"),
            "metrics": f"Cached: {hr.get('cached_compressions_count', 0)} | Tree-sitter: {len(hr.get('tree_sitter_languages', []))} langs",
        },
    ]

    edges = [
        {"from": "student_cli", "to": "pbl6_fastapi", "protocol": "HTTP / SSE", "label": "/api/v1/chat & /search"},
        {"from": "pbl6_fastapi", "to": "llama_server", "protocol": "HTTP SSE (:8088)", "label": "/v1/chat/completions or RAG Fallback"},
        {"from": "student_cli", "to": "pbl6_fastapi", "protocol": "CLI Direct", "label": "2-Tier CLI Eval (inner/full)"},
        {"from": "loop_supervisor", "to": "kaggle_t4", "protocol": "Kaggle CLI", "label": "dataset version + kernel push/output"},
        {"from": "loop_supervisor", "to": "hermes_agents", "protocol": "Subprocess stream-json", "label": "hermes -p worker --oneshot"},
        {"from": "hermes_agents", "to": "nine_router", "protocol": "OpenAI HTTP (:20128)", "label": "combo-quan-su / worker-code / red-teamer"},
        {"from": "nine_router", "to": "headroom_sidecar", "protocol": "HTTP Fail-Open (:8787)", "label": "AST context compression & cache"},
    ]

    return {"nodes": nodes, "edges": edges}
