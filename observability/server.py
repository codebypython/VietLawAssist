"""
VietLawAssist & Working-Kit System Observability Console Server
==============================================================
Standalone FastAPI server (default http://127.0.0.1:8099) exposing real-time,
secret-redacted telemetry across:
- Local Hardware & Processes (CPU, RAM, RTX 3050 GPU, Disk, Runtimes)
- Network Traffic, TCP Sockets & Live HTTP Endpoint Probes
- Token Economics & Inference Speed (9Router, Headroom, Hermes, llama-server, Datasets)
- Agent Reasoning Logs & Step-by-Step Traces (Antigravity, Hermes profiles, LoopSupervisor, PBL6)
- Interactive Safe Probes (0-token Preflight & X-Ray Inference Trace) + SSE Stream
"""

import argparse
import asyncio
import datetime
import json
import os
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from academic_governance.scripts.autonomous_loop.hardware_preflight import preflight_route
from engine.app.core.query_preprocessor import query_preprocessor
from engine.app.core.telemetry_sink import emit_telemetry_event, suppress_model_trace
from engine.app.services.hybrid_retrieval import hybrid_retriever
from engine.app.services.model_registry import model_registry
from observability.collectors.agents_and_logs import (
    build_system_topology,
    collect_agent_roster,
    collect_hermes_session_transcript,
    list_log_sources,
    read_log_tail,
    read_telemetry_traces,
)
from observability.collectors.hardware import collect_hardware_snapshot
from observability.collectors.network import collect_network_snapshot
from observability.collectors.tokens_and_speed import collect_tokens_and_speed_snapshot
from observability.config import ObserverPaths

STATIC_DIR = Path(__file__).resolve().parent / "static"


class PreflightProbeRequest(BaseModel):
    model_size: str = Field("3b", pattern="^(1\\.5b|3b|7b)$")
    probe_wsl: bool = False


class InferenceProbeRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=4000)
    model_type: str = Field("3b", pattern="^(3b|7b|native_lora|3b_lora|7b_lora|lora)$")
    session_id: str = Field("observer_probe_session", max_length=64)


def create_observer_app(paths: Optional[ObserverPaths] = None) -> FastAPI:
    resolved_paths = paths or ObserverPaths.discover()

    app = FastAPI(
        title="System X-Ray & Observability Console",
        version="1.0.0",
        description="Real-time naked telemetry for PBL6 VietLawAssist, LoopSupervisor, Hermes, 9Router, and Headroom.",
    )
    app.state.observer_paths = resolved_paths

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:8099", "http://localhost:8099"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="observer_static")

    @app.get("/favicon.ico", include_in_schema=False)
    async def serve_favicon():
        return Response(status_code=204)

    @app.get("/", include_in_schema=False)
    async def serve_index():
        index_file = STATIC_DIR / "index.html"
        if not index_file.exists():
            return JSONResponse(status_code=404, content={"detail": "Observer frontend static/index.html missing"})
        return FileResponse(str(index_file))

    @app.get("/health")
    async def observer_health():
        return {
            "status": "healthy",
            "service": "System X-Ray & Observability Console",
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "project_root": str(resolved_paths.project_root),
        }

    @app.get("/api/observer/hardware")
    async def api_hardware():
        return await asyncio.to_thread(collect_hardware_snapshot, resolved_paths)

    @app.get("/api/observer/network")
    async def api_network():
        return await asyncio.to_thread(collect_network_snapshot, resolved_paths)

    @app.get("/api/observer/tokens")
    async def api_tokens():
        return await asyncio.to_thread(collect_tokens_and_speed_snapshot, resolved_paths)

    @app.get("/api/observer/agents")
    async def api_agents():
        return await asyncio.to_thread(collect_agent_roster, resolved_paths)

    @app.get("/api/observer/agent-session/{profile_id}/{session_id}")
    async def api_agent_session(profile_id: str, session_id: str):
        res = await asyncio.to_thread(collect_hermes_session_transcript, resolved_paths, profile_id, session_id)
        if not res.get("found"):
            raise HTTPException(status_code=404, detail=res.get("error", "Session not found"))
        return res

    @app.get("/api/observer/logs")
    async def api_logs(
        source: Optional[str] = Query(None),
        tail: int = Query(120, ge=1, le=1000),
        q: str = Query(""),
    ):
        sources = await asyncio.to_thread(list_log_sources, resolved_paths)
        selected = source or (sources[0]["id"] if sources else "llama_server")
        tail_data = await asyncio.to_thread(read_log_tail, resolved_paths, selected, tail, q)
        return {
            "sources": sources,
            "selected": selected,
            "log": tail_data,
        }

    @app.get("/api/observer/traces")
    async def api_traces(limit: int = Query(80, ge=1, le=500)):
        traces = await asyncio.to_thread(read_telemetry_traces, resolved_paths, limit)
        return {"count": len(traces), "traces": traces}

    @app.get("/api/observer/snapshot")
    async def api_snapshot():
        hw, net, tok, ag, log_sources, traces = await asyncio.gather(
            asyncio.to_thread(collect_hardware_snapshot, resolved_paths),
            asyncio.to_thread(collect_network_snapshot, resolved_paths),
            asyncio.to_thread(collect_tokens_and_speed_snapshot, resolved_paths),
            asyncio.to_thread(collect_agent_roster, resolved_paths),
            asyncio.to_thread(list_log_sources, resolved_paths),
            asyncio.to_thread(read_telemetry_traces, resolved_paths, 60),
        )
        topology = build_system_topology(net["endpoints"], tok, ag)
        return {
            "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "hardware": hw,
            "network": net,
            "tokens_and_speed": tok,
            "agents": ag,
            "topology": topology,
            "log_sources": log_sources,
            "traces": traces,
        }

    @app.get("/api/observer/stream")
    async def api_stream(once: bool = Query(False)):
        async def event_gen():
            while True:
                try:
                    hw, net, tok, traces = await asyncio.gather(
                        asyncio.to_thread(collect_hardware_snapshot, resolved_paths, 7.5, 30.0),
                        asyncio.to_thread(collect_network_snapshot, resolved_paths, 7.5),
                        asyncio.to_thread(collect_tokens_and_speed_snapshot, resolved_paths),
                        asyncio.to_thread(read_telemetry_traces, resolved_paths, 25),
                    )
                    payload = {
                        "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                        "cpu": hw["cpu"],
                        "memory": hw["memory"],
                        "gpu": hw["gpu"],
                        "processes": hw["processes"][:15],
                        "endpoints": net["endpoints"],
                        "throughput": net["throughput"],
                        "socket_states": net["sockets"].get("state_counts", {}),
                        "system_sockets": net["sockets"].get("system_sockets", []),
                        "external_established": net["sockets"].get("external_established", []),
                        "llama_summary": tok["llama_server"].get("summary", {}),
                        "live_trace_metrics": tok["live_trace_metrics"],
                        "traces": traces,
                    }
                    yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                except Exception as exc:
                    yield f"data: {json.dumps({'error': str(exc)})}\n\n"
                if once:
                    break
                await asyncio.sleep(2.5)

        return StreamingResponse(
            event_gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/api/observer/probe/preflight")
    async def api_probe_preflight(req: PreflightProbeRequest):
        t0 = time.perf_counter()
        decision = await asyncio.to_thread(
            preflight_route,
            target_model_size=req.model_size,
            probe_wsl=req.probe_wsl,
        )
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        d_dict = asdict(decision)
        emit_telemetry_event(
            source="observer.probe.preflight",
            actor="hardware_preflight",
            event_type="preflight_probe",
            status="OK",
            payload={
                "model_size": req.model_size,
                "selected_track": decision.selected_track,
                "seq_len": decision.recommended_seq_len,
                "p95_tokens": decision.dataset_stats.p95_tokens,
                "reasons": decision.fallback_reasons,
                "latency_ms": latency_ms,
            },
            log_path=resolved_paths.telemetry_log_path,
        )
        return {"latency_ms": latency_ms, "decision": d_dict}

    @app.post("/api/observer/probe/inference")
    async def api_probe_inference(req: InferenceProbeRequest):
        t0 = time.perf_counter()
        clean_q = query_preprocessor.rewrite_legal_query(req.query)
        rag_res = await asyncio.to_thread(
            hybrid_retriever.search,
            query=clean_q,
            top_k=4,
            dense_mode="auto",
        )
        with suppress_model_trace():
            res = await model_registry.generate_response(
                query=clean_q,
                session_id=req.session_id,
                model_type=req.model_type,
            )
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        telemetry = res.get("telemetry", {})
        llm_usage = telemetry.get("llm_usage") or {}
        llm_timings = telemetry.get("llm_timings") or {}
        real_in = llm_usage.get("prompt_tokens") if isinstance(llm_usage.get("prompt_tokens"), int) else None
        real_out = llm_usage.get("completion_tokens") if isinstance(llm_usage.get("completion_tokens"), int) else None
        emit_telemetry_event(
            source="observer.probe.inference",
            actor="observer_xray_probe",
            event_type="inference_probe",
            status="OK" if telemetry.get("raw_llm_used") else "FALLBACK",
            payload={
                "query_preview": clean_q[:180],
                "archetype": telemetry.get("archetype"),
                "latency_ms": latency_ms,
                "rag_latency_ms": rag_res.latency_ms,
                "rag_top_ids": [r.article_id for r in rag_res.results],
                "model_source": telemetry.get("model_source"),
                "raw_llm_used": telemetry.get("raw_llm_used"),
                "fallback_reason": telemetry.get("fallback_reason"),
                "guardrail_overwritten": telemetry.get("guardrail_overwritten"),
                "guardrail_status": (telemetry.get("guardrail") or {}).get("status"),
                "citation_precision": (telemetry.get("guardrail") or {}).get("precision"),
                "est_prompt_tokens": real_in if real_in is not None else max(1, len(clean_q) // 3),
                "est_output_tokens": real_out if real_out is not None else max(1, (len(res.get("think", "")) + len(res.get("answer", ""))) // 3),
                "tokens_exact": real_in is not None and real_out is not None,
                "eval_tps": llm_timings.get("predicted_per_second"),
                "prompt_tps": llm_timings.get("prompt_per_second"),
                "think_preview": (res.get("think") or "")[:400],
            },
            log_path=resolved_paths.telemetry_log_path,
        )
        return {
            "latency_ms": latency_ms,
            "preprocessed_query": clean_q,
            "rag": {
                "latency_ms": rag_res.latency_ms,
                "sparse_engine": rag_res.sparse_engine,
                "dense_engine": rag_res.dense_engine,
                "hits": [
                    {
                        "rank": r.rank,
                        "article_id": r.article_id,
                        "law_code": r.law_code,
                        "title": r.title,
                        "bm25_score": r.bm25_score,
                        "dense_score": r.dense_score,
                        "rrf_score": r.rrf_score,
                    }
                    for r in rag_res.results
                ],
            },
            "result": res,
        }

    @app.get("/api/observer/export")
    async def api_export():
        snap = await api_snapshot()
        body = json.dumps(snap, ensure_ascii=False, indent=2)
        filename = f"system_xray_snapshot_{int(time.time())}.json"
        return JSONResponse(
            content=json.loads(body),
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    return app


app = create_observer_app()


def main() -> int:
    import uvicorn

    parser = argparse.ArgumentParser(description="System X-Ray & Observability Console")
    parser.add_argument("--host", type=str, default=os.getenv("VIETLAW_OBSERVER_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("VIETLAW_OBSERVER_PORT", "8099")))
    args = parser.parse_args()

    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    sys.exit(main())
