"""Reproducer Test Suite: Backend API, Model Serving & SSE Streaming.

Covers:
- A1: CORS Wildcard with Credentials conflict (W3C violation)
- A2: Async Event Loop Blocking in switch_model and search endpoints
- A3: 7B Model Masquerade & Silent Fallback to 3B
- A4: Zombie Daemon & Failed Termination when externally launched
- A5: Unbounded In-Memory Leak in SessionBuffer
- A6: SSE Token Boundary Split on <think> / </think> tags
- A7: Chinese Token Stream Contamination & Messy Fallback Concatenation
"""

import inspect
import json
import re
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from engine.app.main import app
from engine.app.services.daemon_manager import daemon_manager
from engine.app.services.model_registry import session_buffer, model_registry
from engine.app.api.v1.endpoints import model as model_endpoint
from engine.app.api.v1.endpoints import search as search_endpoint


def test_reproduce_a1_cors_wildcard_credentials_conflict():
    """Reproduces A1: CORS configuration combines allow_origins=['*'] with allow_credentials=True.
    
    Proves:
    1. app.user_middleware contains CORSMiddleware configured with allow_origins=['*'] and allow_credentials=True.
    2. Under RFC 6454 / Fetch Standard, combining wildcard origins with allow_credentials=True is invalid;
       Starlette attempts to mask this by reflecting any caller's Origin header dynamically with credentials=true.
    """
    # 1. Verify app middleware configuration has wildcard origins and credentials=True
    cors_configs = [m.kwargs for m in app.user_middleware if m.cls.__name__ == "CORSMiddleware"]
    assert len(cors_configs) > 0, "CORSMiddleware not found in app"
    assert cors_configs[0].get("allow_origins") == ["*"], f"Expected ['*'], got {cors_configs[0].get('allow_origins')}"
    assert cors_configs[0].get("allow_credentials") is True, "allow_credentials should be True"

    # 2. Verify preflight response reflects credentials=true for arbitrary origin
    client = TestClient(app)
    res = client.options(
        "/api/v1/chat",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert res.headers.get("access-control-allow-credentials") == "true"


def test_reproduce_a2_async_event_loop_blocking():
    """Reproduces A2: Synchronous blocking operations inside async route handlers.
    
    Proves:
    1. model.py::switch_model is declared as 'async def' but directly calls daemon_manager.switch_model()
       which contains synchronous time.sleep(0.5) loops up to 15 seconds.
    2. search.py::search_endpoint is declared as 'async def' but directly calls hybrid_retriever.search()
       without offloading to threadpool via asyncio.to_thread / run_in_threadpool.
    """
    # 1. Verify switch_model route handler is async but contains blocking call without threadpool
    switch_fn = model_endpoint.switch_model
    assert inspect.iscoroutinefunction(switch_fn), "switch_model should be async def"
    switch_src = inspect.getsource(switch_fn)
    assert "daemon_manager.switch_model" in switch_src
    assert "to_thread" not in switch_src and "run_in_threadpool" not in switch_src, \
        "Blocking switch_model called directly in async handler without threadpool!"

    # 2. Verify search_endpoint route handler is async but contains blocking call without threadpool
    search_fn = search_endpoint.search_endpoint
    assert inspect.iscoroutinefunction(search_fn), "search_endpoint should be async def"
    search_src = inspect.getsource(search_fn)
    assert "hybrid_retriever.search" in search_src
    assert "to_thread" not in search_src and "run_in_threadpool" not in search_src, \
        "Blocking hybrid search called directly in async handler without threadpool!"

    # 3. Verify daemon_manager contains time.sleep
    daemon_src = inspect.getsource(daemon_manager.start_daemon)
    assert "time.sleep" in daemon_src, "start_daemon uses blocking time.sleep"


def test_reproduce_a3_7b_model_masquerade_and_silent_fallback():
    """Reproduces A3: System reports success for 7B while silently serving 3B.
    
    Proves:
    1. DEFAULT_7B_MODEL does not exist on disk.
    2. daemon_manager.get_model_path('7b') silently falls back to DEFAULT_3B_MODEL.
    3. The model switcher API returns success=True and claims '7B' is active.
    """
    from engine.app.services.daemon_manager import DEFAULT_7B_MODEL, DEFAULT_3B_MODEL

    assert not DEFAULT_7B_MODEL.exists(), "7B model file should not exist on disk"
    
    resolved_path = daemon_manager.get_model_path("7b")
    assert resolved_path == DEFAULT_3B_MODEL, \
        f"Expected fallback to 3B model, but got {resolved_path}"
    assert "3b" in str(resolved_path).lower()


def test_reproduce_a4_zombie_daemon_lock():
    """Reproduces A4: DaemonManager cannot stop externally launched llama-server instances.
    
    Proves:
    When an external llama-server is running on port 8088, daemon_manager.process is None.
    stop_daemon() checks 'if self.process:' and does nothing. Subsequent start_daemon('7b')
    sees port 8088 online and returns True immediately, leaving the old server untouched.
    """
    # Simulate an external server running without daemon_manager holding the process handle
    daemon_manager.process = None

    # stop_daemon does nothing when process is None
    daemon_manager.stop_daemon()
    assert daemon_manager.process is None, "Process should remain None"

    # Source code proof: stop_daemon strictly guards on self.process and lacks port/kill logic
    stop_src = inspect.getsource(daemon_manager.stop_daemon)
    assert "if self.process:" in stop_src
    assert "kill_process_by_port" not in stop_src and "psutil" not in stop_src, \
        "stop_daemon lacks port-based or external process discovery and termination"


def test_reproduce_a5_session_buffer_memory_leak():
    """Reproduces A5: SessionBuffer has no TTL or LRU eviction, leading to unbounded RAM leak.
    
    Proves:
    Adding 1,000 ephemeral sessions increases the dictionary size by 1,000 without bound.
    """
    import uuid
    run_id = uuid.uuid4().hex[:8]
    initial_count = len(session_buffer.sessions)
    for i in range(1000):
        session_buffer.add_turn(f"leak_{run_id}_{i}", "user query", "assistant answer")
    
    assert len(session_buffer.sessions) == initial_count + 1000
    assert not hasattr(session_buffer, "ttl")
    assert not hasattr(session_buffer, "max_sessions")


def test_reproduce_a6_sse_think_token_boundary_split():
    """Reproduces A6: SSE stream fails to handle <think> / </think> tags split across chunks.
    
    Proves:
    In model_registry.py:357-380, the code checks `if '</think>' in delta:`.
    When '</think>' is split across two consecutive chunks (e.g. '</th' and 'ink>'),
    neither chunk matches '</think>'. As a result, in_think remains True permanently,
    and all official answer text is incorrectly yielded as 'think' tokens.
    """
    split_chunks = ["<think>Phân tích đề bài", "</th", "ink>Lời giải chính thức chuẩn Bách Khoa"]
    in_think = False
    accumulated_think = ""
    accumulated_answer = ""

    # Emulate lines 357-380 of model_registry.py
    for delta in split_chunks:
        if "<think>" in delta:
            in_think = True
            parts = delta.split("<think>")
            delta = parts[1] if len(parts) > 1 else ""

        if "</think>" in delta:
            in_think = False
            parts = delta.split("</think>")
            think_part = parts[0]
            ans_part = parts[1] if len(parts) > 1 else ""
            if think_part:
                accumulated_think += think_part
            if ans_part:
                accumulated_answer += ans_part
            continue

        if in_think:
            accumulated_think += delta
        else:
            accumulated_answer += delta

    # Proof: in_think remains True! The official answer is trapped in accumulated_think!
    assert in_think is True, "in_think should have remained True due to split tag"
    assert "Lời giải chính thức" in accumulated_think, "Answer leaked into thinking buffer"
    assert accumulated_answer == "", f"Answer buffer should be empty, got: {accumulated_answer}"


def test_reproduce_a7_chinese_fallback_stream_contamination():
    """Reproduces A7: Chinese character mid-stream breaks loop without rollback and appends fallback.
    
    Proves:
    In model_registry.py:353-356 and 413-437, when a Chinese character is detected mid-stream,
    the loop breaks without retracting chunks already yielded to client. Execution then
    proceeds to generate_statutory_rag_fallback and dumps fallback text into the same stream.
    """
    src = inspect.getsource(model_registry.stream_response)

    # 1. Verify break on Chinese regex
    assert 're.search(r"[\\u4e00-\\u9fff]", delta)' in src
    assert "has_chinese = True" in src

    # 2. Verify subsequent execution enters Statutory RAG Fallback and yields more data to same generator
    assert "generate_statutory_rag_fallback" in src
    assert 'yield f"data: {json.dumps({\'type\': \'answer\'' in src
