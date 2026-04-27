"""
Token Economics, Speed & Latency Observatory Collector.
Reads real SQLite databases (9Router, Hermes, Headroom), llama_server.log timings,
dataset token distributions, enrichment audit, and telemetry_events.jsonl.
"""

import datetime
import hashlib
import json
import math
import os
import re
import sqlite3
from pathlib import Path
from typing import Any, Optional

from observability.config import ObserverPaths, mask_secret_value, redact_secrets

_DATASET_STATS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}

_RE_LOAD_MODEL = re.compile(r"load_model:\s+loading model\s+'([^']+)'")
_RE_THREADS = re.compile(r"llama threadpool init,\s+n_threads\s*=\s*(\d+)")
_RE_SLOTS_INIT = re.compile(r"n_slots\s*=\s*(\d+),\s*n_ctx_slot\s*=\s*(\d+),\s*kv_unified\s*=\s*'([^']+)'")
_RE_PROMPT_EVAL = re.compile(
    r"id\s+(\d+)\s*\|\s*task\s+(\d+)\s*\|\s*prompt eval time\s*=\s*([\d.]+)\s*ms\s*/\s*(\d+)\s*tokens\s*\(\s*[\d.]+\s*ms per token,\s*([\d.]+)\s*tokens per second\)"
)
_RE_GEN_EVAL = re.compile(
    r"id\s+(\d+)\s*\|\s*task\s+(\d+)\s*\|\s*eval time\s*=\s*([\d.]+)\s*ms\s*/\s*(\d+)\s*tokens\s*\(\s*[\d.]+\s*ms per token,\s*([\d.]+)\s*tokens per second\)"
)
_RE_TOTAL_TIME = re.compile(
    r"id\s+(\d+)\s*\|\s*task\s+(\d+)\s*\|\s*total time\s*=\s*([\d.]+)\s*ms\s*/\s*(\d+)\s*tokens"
)
_RE_RELEASE = re.compile(r"id\s+(\d+)\s*\|\s*task\s+(\d+)\s*\|\s*stop processing:\s*n_tokens\s*=\s*(\d+),\s*truncated\s*=\s*(\d+)")


def _open_ro_sqlite(db_path: Path) -> Optional[sqlite3.Connection]:
    if not db_path.exists():
        return None
    try:
        return sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=2.0)
    except Exception:
        return None


def collect_nine_router_telemetry(paths: ObserverPaths) -> dict[str, Any]:
    """Read 9Router SQLite configuration, combos, masked keys, and usage history."""
    db_path = paths.nine_router_dir / "db" / "data.sqlite"
    if not db_path.exists():
        return {"available": False, "db_path": str(db_path), "error": "data.sqlite not found"}

    conn = _open_ro_sqlite(db_path)
    if conn is None:
        return {"available": False, "db_path": str(db_path), "error": "unable to open read-only sqlite"}

    try:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        settings_row = cur.execute("SELECT data FROM settings LIMIT 1").fetchone()
        settings = json.loads(settings_row["data"]) if settings_row and settings_row["data"] else {}

        combos = []
        for row in cur.execute("SELECT id, name, kind, models, createdAt, updatedAt FROM combos ORDER BY name").fetchall():
            try:
                models = json.loads(row["models"]) if row["models"] else []
            except Exception:
                models = []
            combos.append(
                {
                    "id": row["id"],
                    "name": row["name"],
                    "kind": row["kind"],
                    "models": models,
                    "updated_at": row["updatedAt"],
                }
            )

        api_keys = []
        for row in cur.execute("SELECT id, key, name, isActive, createdAt FROM apiKeys").fetchall():
            api_keys.append(
                {
                    "id": row["id"],
                    "name": row["name"],
                    "key_masked": mask_secret_value(str(row["key"] or "")),
                    "is_active": bool(row["isActive"]),
                }
            )

        provider_rows = []
        try:
            avail_cols = {r[1] for r in cur.execute("PRAGMA table_info(providerConnections)").fetchall()}
            sel_cols = [c for c in ("id", "provider", "authType", "name", "priority", "isActive") if c in avail_cols]
            if sel_cols:
                order_clause = " ORDER BY priority ASC" if "priority" in avail_cols else ""
                for row in cur.execute(f"SELECT {', '.join(sel_cols)} FROM providerConnections{order_clause}").fetchall():
                    provider_rows.append(
                        {
                            "id": row["id"] if "id" in avail_cols else None,
                            "provider": row["provider"] if "provider" in avail_cols else None,
                            "auth_type": row["authType"] if "authType" in avail_cols else None,
                            "name": row["name"] if "name" in avail_cols else None,
                            "priority": row["priority"] if "priority" in avail_cols else None,
                            "is_active": bool(row["isActive"]) if "isActive" in avail_cols else True,
                        }
                    )
        except Exception:
            pass
        provider_count = len(provider_rows) or cur.execute("SELECT COUNT(*) FROM providerConnections").fetchone()[0]
        usage_history_count = cur.execute("SELECT COUNT(*) FROM usageHistory").fetchone()[0]
        request_details_count = cur.execute("SELECT COUNT(*) FROM requestDetails").fetchone()[0]

        usage_rows = []
        for row in cur.execute(
            "SELECT timestamp, provider, model, endpoint, promptTokens, completionTokens, tokens, cost, status "
            "FROM usageHistory ORDER BY timestamp DESC LIMIT 50"
        ).fetchall():
            d = dict(row)
            if d.get("endpoint"):
                d["endpoint"] = redact_secrets(str(d["endpoint"]))
            usage_rows.append(d)

        agg = cur.execute(
            "SELECT COALESCE(SUM(promptTokens),0) AS p_tok, COALESCE(SUM(completionTokens),0) AS c_tok, "
            "COALESCE(SUM(tokens),0) AS t_tok, COALESCE(SUM(cost),0.0) AS total_cost FROM usageHistory"
        ).fetchone()

        daily_rows = [dict(r) for r in cur.execute("SELECT dateKey, data FROM usageDaily ORDER BY dateKey DESC LIMIT 14").fetchall()]

        return {
            "available": True,
            "db_path": str(db_path),
            "settings": {
                "rtk_enabled": settings.get("rtkEnabled"),
                "headroom_enabled": settings.get("headroomEnabled"),
                "headroom_url": settings.get("headroomUrl"),
                "headroom_timeout_ms": settings.get("headroomTimeoutMs"),
            },
            "combos": combos,
            "api_keys": api_keys,
            "provider_connections_count": provider_count,
            "provider_connections": provider_rows,
            "usage_history_count": usage_history_count,
            "request_details_count": request_details_count,
            "totals": {
                "prompt_tokens": int(agg["p_tok"] or 0),
                "completion_tokens": int(agg["c_tok"] or 0),
                "total_tokens": int(agg["t_tok"] or 0),
                "total_cost_usd": round(float(agg["total_cost"] or 0.0), 6),
            },
            "recent_usage": usage_rows,
            "usage_daily": daily_rows,
        }
    except Exception as exc:
        return {"available": False, "db_path": str(db_path), "error": str(exc)}
    finally:
        conn.close()


def collect_headroom_telemetry(paths: ObserverPaths) -> dict[str, Any]:
    """Read Headroom SQLite compression cache and warmup/runtime logs."""
    cache_db = paths.headroom_dir / "compression_cache.db"
    cache_entries = 0
    if cache_db.exists():
        conn = _open_ro_sqlite(cache_db)
        if conn is not None:
            try:
                cache_entries = conn.execute("SELECT COUNT(*) FROM results").fetchone()[0]
            except Exception:
                pass
            finally:
                conn.close()

    proxy_log = paths.headroom_dir / "logs" / "proxy-8787.log"
    kompress_warmup_ms: Optional[float] = None
    tree_sitter_langs: list[str] = []
    if proxy_log.exists():
        text = proxy_log.read_text(encoding="utf-8", errors="replace")
        m_warm = re.findall(r"Kompress: warmed in the background in (\d+)\s*ms", text)
        if m_warm:
            kompress_warmup_ms = float(m_warm[-1])
        m_ts = re.findall(r"Tree-sitter parsers pre-loaded:\s*([^\r\n]+)", text)
        if m_ts:
            tree_sitter_langs = [x.strip() for x in m_ts[-1].split(",") if x.strip()]

    return {
        "cache_db_path": str(cache_db),
        "cache_db_exists": cache_db.exists(),
        "cached_compressions_count": cache_entries,
        "kompress_warmup_ms": kompress_warmup_ms,
        "tree_sitter_languages": tree_sitter_langs,
        "proxy_log_exists": proxy_log.exists(),
    }


def collect_hermes_token_ledger(paths: ObserverPaths) -> dict[str, Any]:
    """Aggregate real token & cost telemetry across all Hermes profiles and state.db files."""
    candidates = [
        ("default (user)", paths.hermes_home / "state.db"),
        ("worker (user)", paths.hermes_home / "profiles" / "worker" / "state.db"),
        ("red-teamer (user)", paths.hermes_home / "profiles" / "red-teamer" / "state.db"),
        ("default (local)", paths.hermes_local_home / "state.db"),
        ("worker (local)", paths.hermes_local_home / "profiles" / "worker" / "state.db"),
        ("red-teamer (local)", paths.hermes_local_home / "profiles" / "red-teamer" / "state.db"),
    ]

    profiles_summary: list[dict[str, Any]] = []
    grand_totals = {
        "sessions": 0,
        "messages": 0,
        "api_calls": 0,
        "tool_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "reasoning_tokens": 0,
        "estimated_cost_usd": 0.0,
        "actual_cost_usd": 0.0,
    }

    for label, db_path in candidates:
        if not db_path.exists():
            continue
        conn = _open_ro_sqlite(db_path)
        if conn is None:
            continue
        try:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            sess_row = cur.execute(
                "SELECT COUNT(*) AS cnt, "
                "COALESCE(SUM(api_call_count),0) AS api_calls, "
                "COALESCE(SUM(tool_call_count),0) AS tool_calls, "
                "COALESCE(SUM(input_tokens),0) AS in_tok, "
                "COALESCE(SUM(output_tokens),0) AS out_tok, "
                "COALESCE(SUM(cache_read_tokens),0) AS cr_tok, "
                "COALESCE(SUM(cache_write_tokens),0) AS cw_tok, "
                "COALESCE(SUM(reasoning_tokens),0) AS r_tok, "
                "COALESCE(SUM(estimated_cost_usd),0.0) AS est_cost, "
                "COALESCE(SUM(actual_cost_usd),0.0) AS act_cost "
                "FROM sessions"
            ).fetchone()
            msg_cnt = cur.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
            model_rows = [
                dict(r)
                for r in cur.execute(
                    "SELECT model, billing_provider, SUM(api_call_count) AS api_calls, "
                    "SUM(input_tokens) AS input_tokens, SUM(output_tokens) AS output_tokens, "
                    "SUM(reasoning_tokens) AS reasoning_tokens, SUM(estimated_cost_usd) AS estimated_cost_usd "
                    "FROM session_model_usage GROUP BY model, billing_provider"
                ).fetchall()
            ]
            entry = {
                "profile": label,
                "db_path": str(db_path),
                "sessions": int(sess_row["cnt"] or 0),
                "messages": int(msg_cnt or 0),
                "api_calls": int(sess_row["api_calls"] or 0),
                "tool_calls": int(sess_row["tool_calls"] or 0),
                "input_tokens": int(sess_row["in_tok"] or 0),
                "output_tokens": int(sess_row["out_tok"] or 0),
                "cache_read_tokens": int(sess_row["cr_tok"] or 0),
                "cache_write_tokens": int(sess_row["cw_tok"] or 0),
                "reasoning_tokens": int(sess_row["r_tok"] or 0),
                "estimated_cost_usd": round(float(sess_row["est_cost"] or 0.0), 6),
                "actual_cost_usd": round(float(sess_row["act_cost"] or 0.0), 6),
                "model_breakdown": model_rows,
            }
            profiles_summary.append(entry)
            for k in grand_totals:
                grand_totals[k] += entry[k]
        except Exception:
            pass
        finally:
            conn.close()

    grand_totals["estimated_cost_usd"] = round(float(grand_totals["estimated_cost_usd"]), 6)
    grand_totals["actual_cost_usd"] = round(float(grand_totals["actual_cost_usd"]), 6)

    return {
        "totals": grand_totals,
        "profiles": profiles_summary,
    }


def parse_llama_server_log(log_path: Path) -> dict[str, Any]:
    """Parse real GGUF llama-server.log into model loads and token/s inference runs."""
    if not log_path.exists():
        return {"available": False, "log_path": str(log_path), "loads": [], "timings": [], "summary": {}}

    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    loads: list[dict[str, Any]] = []
    timings: list[dict[str, Any]] = []
    pending: dict[tuple[str, str], dict[str, Any]] = {}
    current_load: dict[str, Any] = {}

    for line in lines:
        m_load = _RE_LOAD_MODEL.search(line)
        if m_load:
            if current_load:
                loads.append(current_load)
            current_load = {"model_path": m_load.group(1), "model_name": Path(m_load.group(1)).name}
            continue
        m_thr = _RE_THREADS.search(line)
        if m_thr and current_load:
            current_load["n_threads"] = int(m_thr.group(1))
            continue
        m_sl = _RE_SLOTS_INIT.search(line)
        if m_sl and current_load:
            current_load["n_slots"] = int(m_sl.group(1))
            current_load["n_ctx_slot"] = int(m_sl.group(2))
            current_load["kv_unified"] = m_sl.group(3)
            continue

        m_p = _RE_PROMPT_EVAL.search(line)
        if m_p:
            key = (m_p.group(1), m_p.group(2))
            rec = pending.setdefault(key, {"slot_id": int(key[0]), "task_id": int(key[1])})
            rec["prompt_eval_ms"] = float(m_p.group(3))
            rec["prompt_tokens"] = int(m_p.group(4))
            rec["prompt_tps"] = float(m_p.group(5))
            continue

        m_g = _RE_GEN_EVAL.search(line)
        if m_g:
            key = (m_g.group(1), m_g.group(2))
            rec = pending.setdefault(key, {"slot_id": int(key[0]), "task_id": int(key[1])})
            rec["eval_ms"] = float(m_g.group(3))
            rec["eval_tokens"] = int(m_g.group(4))
            rec["eval_tps"] = float(m_g.group(5))
            continue

        m_t = _RE_TOTAL_TIME.search(line)
        if m_t:
            key = (m_t.group(1), m_t.group(2))
            rec = pending.setdefault(key, {"slot_id": int(key[0]), "task_id": int(key[1])})
            rec["total_ms"] = float(m_t.group(3))
            rec["total_tokens"] = int(m_t.group(4))
            continue

        m_r = _RE_RELEASE.search(line)
        if m_r:
            key = (m_r.group(1), m_r.group(2))
            rec = pending.pop(key, {"slot_id": int(key[0]), "task_id": int(key[1])})
            rec["released_tokens"] = int(m_r.group(3))
            rec["truncated"] = bool(int(m_r.group(4)))
            rec["model_name"] = current_load.get("model_name", "unknown")
            timings.append(rec)

    if current_load:
        loads.append(current_load)
    for rec in pending.values():
        rec["model_name"] = current_load.get("model_name", "unknown")
        timings.append(rec)

    eval_speeds = [t["eval_tps"] for t in timings if "eval_tps" in t]
    prompt_speeds = [t["prompt_tps"] for t in timings if "prompt_tps" in t]
    total_prompt_tok = sum(t.get("prompt_tokens", 0) for t in timings)
    total_gen_tok = sum(t.get("eval_tokens", 0) for t in timings)

    summary = {
        "total_model_loads": len(loads),
        "total_completions": len(timings),
        "total_prompt_tokens": total_prompt_tok,
        "total_generated_tokens": total_gen_tok,
        "avg_prompt_tps": round(sum(prompt_speeds) / len(prompt_speeds), 2) if prompt_speeds else None,
        "avg_eval_tps": round(sum(eval_speeds) / len(eval_speeds), 2) if eval_speeds else None,
        "latest_prompt_tps": prompt_speeds[-1] if prompt_speeds else None,
        "latest_eval_tps": eval_speeds[-1] if eval_speeds else None,
        "latest_model": loads[-1].get("model_name") if loads else None,
    }

    return {
        "available": True,
        "log_path": str(log_path),
        "loads": loads[-10:],
        "timings": timings[-30:],
        "summary": summary,
    }


def _compute_json_dataset_tokens(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"exists": False, "path": str(path), "sample_count": 0}
    mtime = path.stat().st_mtime
    cache_key = str(path)
    if cache_key in _DATASET_STATS_CACHE and _DATASET_STATS_CACHE[cache_key][0] == mtime:
        return _DATASET_STATS_CACHE[cache_key][1]

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list) or not data:
            res = {"exists": True, "path": str(path), "sample_count": 0}
            _DATASET_STATS_CACHE[cache_key] = (mtime, res)
            return res

        lengths = []
        arch_counts: dict[str, int] = {}
        for item in data:
            txt = f"{item.get('instruction', '')}\n{item.get('input', item.get('query', ''))}\n{item.get('output', '')}"
            tok = max(1, math.ceil(len(txt) / 2.8)) + 48
            lengths.append(tok)
            arch = str(item.get("archetype") or "UNKNOWN")
            arch_counts[arch] = arch_counts.get(arch, 0) + 1

        lengths.sort()
        n = len(lengths)
        res = {
            "exists": True,
            "path": str(path),
            "sample_count": n,
            "total_est_tokens": sum(lengths),
            "p50_tokens": lengths[int(0.50 * (n - 1))],
            "p95_tokens": lengths[int(0.95 * (n - 1))],
            "max_tokens": lengths[-1],
            "archetypes": arch_counts,
        }
        _DATASET_STATS_CACHE[cache_key] = (mtime, res)
        return res
    except Exception as exc:
        return {"exists": True, "path": str(path), "error": str(exc)}


def collect_dataset_and_eval_metrics(paths: ObserverPaths) -> dict[str, Any]:
    """Inspect dataset token statistics, SHA-256 holdout integrity, enrichment audit, and eval reports."""
    gold_dir = paths.project_root / "academic_governance" / "dataset_gold"
    datasets = {
        "gold_train": _compute_json_dataset_tokens(gold_dir / "sft_vietlaw_gold_train.json"),
        "enriched_train": _compute_json_dataset_tokens(gold_dir / "enriched" / "sft_vietlaw_enriched_train.json"),
        "gold_val": _compute_json_dataset_tokens(gold_dir / "sft_vietlaw_gold_val.json"),
        "test_holdout": _compute_json_dataset_tokens(gold_dir / "test_holdout.json"),
    }

    holdout_file = gold_dir / "test_holdout.json"
    sha_file = gold_dir / "test_holdout.sha256"
    sha_status = "MISSING"
    if holdout_file.exists() and sha_file.exists():
        expected = sha_file.read_text(encoding="utf-8").strip().split()[0].lower()
        actual = hashlib.sha256(holdout_file.read_bytes()).hexdigest().lower()
        sha_status = "VERIFIED" if expected == actual else "MISMATCH"

    audit_path = gold_dir / "enriched" / "enrichment_audit.json"
    enrichment_audit = None
    if audit_path.exists():
        try:
            enrichment_audit = json.loads(audit_path.read_text(encoding="utf-8"))
        except Exception:
            pass

    eval_reports = []
    reports_dir = paths.project_root / "academic_governance" / "loop_runs" / "eval_reports"
    if reports_dir.exists():
        for rf in sorted(reports_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:15]:
            try:
                data = json.loads(rf.read_text(encoding="utf-8"))
                eval_reports.append(
                    {
                        "file": rf.name,
                        "tier": data.get("tier"),
                        "model_type": data.get("model_type"),
                        "server_online": data.get("server_online"),
                        "total_questions": data.get("total_questions"),
                        "passed_count": data.get("passed_count"),
                        "pass_rate": data.get("pass_rate"),
                        "avg_citation_precision": data.get("avg_citation_precision"),
                        "raw_llm_rate": data.get("raw_llm_rate"),
                        "avg_latency_s": data.get("avg_latency_s"),
                        "weak_archetypes": data.get("weak_archetypes", []),
                    }
                )
            except Exception:
                pass

    return {
        "datasets": datasets,
        "holdout_sha256_status": sha_status,
        "enrichment_audit": enrichment_audit,
        "eval_reports": eval_reports,
    }


def collect_telemetry_event_stats(paths: ObserverPaths) -> dict[str, Any]:
    """Summarize structured token & latency telemetry recorded in telemetry_events.jsonl."""
    t_path = paths.telemetry_log_path
    if not t_path.exists():
        return {
            "log_path": str(t_path),
            "event_count": 0,
            "inference_count": 0,
            "avg_latency_ms": None,
            "est_prompt_tokens": 0,
            "est_output_tokens": 0,
            "raw_llm_used_count": 0,
            "fallback_count": 0,
            "guardrail_overwritten_count": 0,
        }

    events = []
    for line in t_path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            events.append(json.loads(s))
        except Exception:
            continue

    inf_events = [
        e for e in events
        if e.get("event_type") in ("inference_complete", "stream_complete", "inference_probe")
    ]
    latencies = [float(e["payload"]["latency_ms"]) for e in inf_events if isinstance(e.get("payload", {}).get("latency_ms"), (int, float))]
    p_tok = sum(int(e.get("payload", {}).get("est_prompt_tokens", 0)) for e in inf_events)
    o_tok = sum(int(e.get("payload", {}).get("est_output_tokens", 0)) for e in inf_events)
    raw_used = sum(1 for e in inf_events if e.get("payload", {}).get("raw_llm_used"))
    overwritten = sum(1 for e in inf_events if e.get("payload", {}).get("guardrail_overwritten"))

    return {
        "log_path": str(t_path),
        "event_count": len(events),
        "inference_count": len(inf_events),
        "avg_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else None,
        "est_prompt_tokens": p_tok,
        "est_output_tokens": o_tok,
        "raw_llm_used_count": raw_used,
        "fallback_count": len(inf_events) - raw_used,
        "guardrail_overwritten_count": overwritten,
    }


def collect_tokens_and_speed_snapshot(paths: ObserverPaths) -> dict[str, Any]:
    """Assemble full token economics, inference throughput, and evaluation latency snapshot."""
    llama_log = paths.project_root / "engine" / "serving" / "logs" / "llama_server.log"
    return {
        "collected_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "nine_router": collect_nine_router_telemetry(paths),
        "headroom": collect_headroom_telemetry(paths),
        "hermes_tokens": collect_hermes_token_ledger(paths),
        "llama_server": parse_llama_server_log(llama_log),
        "datasets_and_eval": collect_dataset_and_eval_metrics(paths),
        "live_trace_metrics": collect_telemetry_event_stats(paths),
    }
