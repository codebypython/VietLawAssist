"""GPU worker state, 14-day telemetry series, and SaaS business analytics."""
from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from .models import PLAN_FREE, PLAN_PLUS, PLAN_PRO, VN_TZ


def compute_worker_state(
    stats_map: Dict[str, Any],
    ready_key: str,
    warm_key: str,
    window: int,
    demo_active: bool,
    demo_started: float,
) -> Dict[str, Any]:
    now = time.time()
    last_ready = float(stats_map.get(ready_key) or 0.0)
    last_warm = float(stats_map.get(warm_key) or 0.0)
    warm_window_ok = last_ready > 0 and (now - last_ready) <= window
    demo_booted_ok = demo_active and last_ready > 0 and (last_ready >= demo_started or warm_window_ok)
    if warm_window_ok or demo_booted_ok:
        state = "ready"
    elif last_warm > 0 and (now - last_warm) <= 180.0:
        state = "warming"
    else:
        state = "sleeping"
    return {
        "state": state,
        "warming_elapsed_sec": max(0, int(now - last_warm)) if state == "warming" else 0,
        "last_ready_ts": last_ready,
        "scaledown_window": window,
    }


def build_gpu_status(cfg: Dict[str, Any], stats_map: Dict[str, Any]) -> Dict[str, Any]:
    now = time.time()
    demo_until = float(cfg.get("demo_mode_until") or 0.0)
    demo_started = float(cfg.get("demo_started_ts") or 0.0)
    demo_active = demo_until > now
    win_14b = (
        int(cfg.get("demo_scaledown_window", 300))
        if (demo_active and cfg.get("demo_warm_14b", True))
        else int(cfg.get("gpu_14b_scaledown_window", 360))
    )
    win_7b = (
        int(cfg.get("demo_scaledown_window", 300))
        if (demo_active and cfg.get("demo_warm_7b", False))
        else int(cfg.get("gpu_7b_scaledown_window", 120))
    )
    w14 = compute_worker_state(
        stats_map,
        "gpu_last_ready_14b_ts",
        "gpu_last_warmup_14b_ts",
        win_14b,
        demo_active and bool(cfg.get("demo_warm_14b", True)),
        demo_started,
    )
    if w14["state"] == "sleeping":
        legacy_14 = compute_worker_state(
            stats_map,
            "gpu_last_ready_ts",
            "gpu_last_warmup_ts",
            win_14b,
            demo_active,
            demo_started,
        )
        if legacy_14["state"] != "sleeping":
            w14 = legacy_14
    w7 = compute_worker_state(
        stats_map,
        "gpu_last_ready_7b_ts",
        "gpu_last_warmup_7b_ts",
        win_7b,
        demo_active and bool(cfg.get("demo_warm_7b", False)),
        demo_started,
    )
    overall_state = (
        "ready"
        if ("ready" in (w14["state"], w7["state"]))
        else ("warming" if "warming" in (w14["state"], w7["state"]) else "sleeping")
    )
    return {
        "state": overall_state,
        "demo_active": demo_active,
        "demo_remaining_sec": max(0, int(demo_until - now)) if demo_active else 0,
        "warming_elapsed_sec": max(w14["warming_elapsed_sec"], w7["warming_elapsed_sec"]),
        "last_ready_ts": max(w14["last_ready_ts"], w7["last_ready_ts"]),
        "workers": {"14b": w14, "7b": w7},
    }


def build_daily_series(raw_days: Dict[str, Any], dates: List[str]) -> List[Dict[str, Any]]:
    series: List[Dict[str, Any]] = []
    for d_str in dates:
        day = raw_days.get(f"day:{d_str}") or {}
        q = int(day.get("queries", 0))
        q7 = int(day.get("queries_7b", 0))
        q14 = int(day.get("queries_14b", 0))
        qc = int(day.get("queries_compare", 0))
        if q > 0 and (q7 + q14 + qc) == 0:
            q14 = q
        gpu_usd = round(q7 * 0.0010 + q14 * 0.0016 + qc * 0.0026, 4)
        series.append({
            "date": d_str,
            "queries": q,
            "queries_7b": q7,
            "queries_14b": q14,
            "queries_compare": qc,
            "estimated_gpu_usd": gpu_usd,
            "unique_ips": len(day.get("ips") or []),
            "unique_users": len(day.get("users") or []),
            "errors_429": int(day.get("errors_429", 0)),
            "errors_500": int(day.get("errors_500", 0)),
        })
    return series


def build_business_analytics(
    cfg: Dict[str, Any],
    users: List[Dict[str, Any]],
    orders: List[Dict[str, Any]],
    stats_tail: Dict[str, Any],
) -> Dict[str, Any]:
    plan_dist = {PLAN_FREE: 0, PLAN_PLUS: 0, PLAN_PRO: 0}
    for u in users:
        p = str(u.get("plan") or PLAN_FREE)
        plan_dist[p] = plan_dist.get(p, 0) + 1

    usage = dict(stats_tail.get("model_usage") or {"7b": 0, "14b": 0, "compare": 0})
    u7 = int(usage.get("7b", 0))
    u14 = int(usage.get("14b", 0))
    uc = int(usage.get("compare", 0))
    u_total = max(1, u7 + u14 + uc)

    now_ts = time.time()
    approved_orders = [o for o in orders if o.get("status") == "APPROVED"]
    mrr_vnd = sum(
        int(o.get("amount_vnd") or 0)
        for o in approved_orders
        if (now_ts - float(o.get("reviewed_ts") or o.get("created_ts") or 0.0)) <= 30 * 86400.0
    )
    total_revenue_vnd = sum(int(o.get("amount_vnd") or 0) for o in approved_orders)
    total_gpu_usd = round(u7 * 0.0010 + u14 * 0.0016 + uc * 0.0026, 4)
    usd_rate = int(cfg.get("usd_to_vnd_rate", 25500))
    estimated_gpu_vnd = int(round(total_gpu_usd * usd_rate))
    gross_profit_vnd = total_revenue_vnd - estimated_gpu_vnd
    gross_margin_pct = round(100.0 * gross_profit_vnd / total_revenue_vnd, 1) if total_revenue_vnd > 0 else 0.0
    paying_users = plan_dist[PLAN_PLUS] + plan_dist[PLAN_PRO]

    return {
        "plan_distribution": plan_dist,
        "paying_users": paying_users,
        "model_usage": {
            "7b": u7,
            "14b": u14,
            "compare": uc,
            "total": u7 + u14 + uc,
            "pct_7b": round(100.0 * u7 / u_total, 1),
            "pct_14b": round(100.0 * u14 / u_total, 1),
            "pct_compare": round(100.0 * uc / u_total, 1),
        },
        "orders_summary": {
            "pending": sum(1 for o in orders if o.get("status") == "PENDING"),
            "approved": len(approved_orders),
            "rejected": sum(1 for o in orders if o.get("status") == "REJECTED"),
        },
        "mrr_vnd": mrr_vnd,
        "total_revenue_vnd": total_revenue_vnd,
        "estimated_gpu_usd": total_gpu_usd,
        "estimated_gpu_vnd": estimated_gpu_vnd,
        "gross_profit_vnd": gross_profit_vnd,
        "gross_margin_pct": gross_margin_pct,
        "arpu_vnd": int(round(mrr_vnd / paying_users)) if paying_users > 0 else 0,
    }
