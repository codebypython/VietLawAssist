"""
Comprehensive tests for the System X-Ray & Observability Console:
- Secret redaction (zero raw API key / Bearer token leakage)
- llama_server.log speed/timing parser
- Hermes & 9Router SQLite collectors + reasoning transcript inspection
- PROGRESS.md, loop_state.json, log tailer, and telemetry_sink JSONL
- FastAPI observer endpoints, SSE stream, live probes, and Nordic Frost UI invariants
"""

import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from engine.app.core.telemetry_sink import emit_telemetry_event, redact_text
from observability.collectors.agents_and_logs import (
    collect_hermes_session_transcript,
    parse_progress_md,
    read_log_tail,
    read_telemetry_traces,
)
from observability.collectors.tokens_and_speed import (
    collect_hermes_token_ledger,
    collect_nine_router_telemetry,
    parse_llama_server_log,
)
from observability.config import ObserverPaths, mask_secret_value, redact_secrets
from observability.server import create_observer_app


def _build_isolated_paths(tmp_path: Path) -> ObserverPaths:
    proj = tmp_path / "proj"
    (proj / "engine" / "serving" / "logs").mkdir(parents=True)
    (proj / "engine" / "serving" / "models").mkdir(parents=True)
    (proj / "engine" / "serving" / "bin").mkdir(parents=True)
    (proj / "engine" / "app" / "data").mkdir(parents=True)
    (proj / "academic_governance" / "dataset_gold" / "enriched").mkdir(parents=True)
    (proj / "academic_governance" / "loop_runs" / "cycle_1_hermes").mkdir(parents=True)
    (proj / "academic_governance" / "loop_runs" / "eval_reports").mkdir(parents=True)

    (proj / "PROGRESS.md").write_text(
        "# PROGRESS\n\n## Handoff Anchor\n- **Active Task:** TASK-OBS\n- **Current State:** VERIFIED_PASS\n\n"
        "## Nhật Ký Chi Tiết\n- **[2026-11-13 17:00] [Agent: Tester]**: Initialized observer test fixture\n",
        encoding="utf-8",
    )
    (proj / "academic_governance" / "loop_runs" / "loop_state.json").write_text(
        json.dumps({"cycle": 1, "phase": "DONE", "status": "DONE", "hermes_tokens_used": 420, "history": []}),
        encoding="utf-8",
    )
    (proj / "academic_governance" / "loop_runs" / "cycle_1_hermes" / "worker_prompt_1.md").write_text(
        "Fix weak archetypes using sk-secret1234567890abcd in test log.",
        encoding="utf-8",
    )
    (proj / "engine" / "serving" / "logs" / "llama_server.log").write_text(
        "0.00.026 I srv load_model: loading model 'D:\\models\\qwen2.5-3b-vietlaw-q4_k_m.gguf'\n"
        "0.03.761 I cmn init: llama threadpool init, n_threads = 6\n"
        "0.04.072 I srv load_model: initializing, n_slots = 4, n_ctx_slot = 4096, kv_unified = 'true'\n"
        "0.38.939 I slot print_timing: id  0 | task 0 | prompt eval time =   1000.00 ms /   100 tokens (   10.00 ms per token,   100.00 tokens per second)\n"
        "0.38.939 I slot print_timing: id  0 | task 0 |        eval time =   2000.00 ms /    40 tokens (   50.00 ms per token,    20.00 tokens per second)\n"
        "0.38.939 I slot print_timing: id  0 | task 0 |       total time =   3000.00 ms /   140 tokens\n"
        "0.38.940 I slot      release: id  0 | task 0 | stop processing: n_tokens = 140, truncated = 0\n",
        encoding="utf-8",
    )

    wk = tmp_path / "working_kit"
    (wk / "harness").mkdir(parents=True)
    (wk / "envs" / "hermes-env" / "Scripts").mkdir(parents=True)
    (wk / "envs" / "headroom-env").mkdir(parents=True)

    h_home = tmp_path / "hermes_home"
    (h_home / "logs").mkdir(parents=True)
    (h_home / "profiles" / "worker" / "logs").mkdir(parents=True)
    (h_home / "profiles" / "red-teamer" / "logs").mkdir(parents=True)
    (h_home / "SOUL.md").write_text("Constitution SOUL", encoding="utf-8")
    (h_home / "config.yaml").write_text(
        "model:\n  name: combo-quan-su-strategic\n  base_url: http://127.0.0.1:20128/v1\n  api_key: \"sk-abcdef1234567890xyz\"\n",
        encoding="utf-8",
    )
    (h_home / "logs" / "agent.log").write_text(
        "2026-11-13 INFO boot ok\n2026-11-13 WARN Bearer secret-bearer-token-999999\n",
        encoding="utf-8",
    )

    # Create Hermes state.db with 1 session + reasoning message
    h_db = h_home / "state.db"
    conn = sqlite3.connect(h_db)
    conn.execute(
        "CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT, model TEXT, title TEXT, started_at TEXT, ended_at TEXT, "
        "end_reason TEXT, message_count INTEGER, tool_call_count INTEGER, api_call_count INTEGER, input_tokens INTEGER, "
        "output_tokens INTEGER, cache_read_tokens INTEGER, cache_write_tokens INTEGER, reasoning_tokens INTEGER, "
        "estimated_cost_usd REAL, actual_cost_usd REAL, cwd TEXT, profile_name TEXT)"
    )
    conn.execute(
        "CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT, reasoning TEXT, "
        "reasoning_content TEXT, tool_name TEXT, tool_calls TEXT, token_count INTEGER, finish_reason TEXT, timestamp TEXT)"
    )
    conn.execute(
        "CREATE TABLE session_model_usage (session_id TEXT, model TEXT, billing_provider TEXT, api_call_count INTEGER, "
        "input_tokens INTEGER, output_tokens INTEGER, reasoning_tokens INTEGER, estimated_cost_usd REAL)"
    )
    conn.execute(
        "INSERT INTO sessions VALUES ('sess_01', 'cli', 'combo-worker-code', 'Fix eval', '2026-11-13T10:00:00Z', "
        "'2026-11-13T10:01:00Z', 'done', 2, 1, 1, 350, 120, 40, 0, 55, 0.0012, 0.0012, 'D:/Dev', 'worker')"
    )
    conn.execute(
        "INSERT INTO messages VALUES (1, 'sess_01', 'assistant', 'Done patching.', 'Checked AST and test cases.', NULL, "
        "'edit_file', '{\"tool\":\"edit_file\"}', 120, 'stop', '2026-11-13T10:00:30Z')"
    )
    conn.execute(
        "INSERT INTO session_model_usage VALUES ('sess_01', 'combo-worker-code', '9router', 1, 350, 120, 55, 0.0012)"
    )
    conn.commit()
    conn.close()

    # Create 9router data.sqlite
    nr_dir = tmp_path / "9router"
    (nr_dir / "db").mkdir(parents=True)
    nr_db = nr_dir / "db" / "data.sqlite"
    nconn = sqlite3.connect(nr_db)
    nconn.execute("CREATE TABLE settings (id INTEGER PRIMARY KEY, data TEXT)")
    nconn.execute("CREATE TABLE combos (id TEXT, name TEXT, kind TEXT, models TEXT, createdAt TEXT, updatedAt TEXT)")
    nconn.execute("CREATE TABLE apiKeys (id TEXT, key TEXT, name TEXT, machineId TEXT, isActive INTEGER, createdAt TEXT)")
    nconn.execute("CREATE TABLE providerConnections (id TEXT, provider TEXT)")
    nconn.execute(
        "CREATE TABLE usageHistory (id INTEGER PRIMARY KEY, timestamp TEXT, provider TEXT, model TEXT, endpoint TEXT, "
        "promptTokens INTEGER, completionTokens INTEGER, tokens INTEGER, cost REAL, status INTEGER)"
    )
    nconn.execute("CREATE TABLE usageDaily (dateKey TEXT, data TEXT)")
    nconn.execute("CREATE TABLE requestDetails (id TEXT, timestamp TEXT)")
    nconn.execute(
        "INSERT INTO settings VALUES (1, ?)",
        (json.dumps({"rtkEnabled": True, "headroomEnabled": True, "headroomUrl": "http://127.0.0.1:8787", "headroomTimeoutMs": 12000}),),
    )
    nconn.execute(
        "INSERT INTO combos VALUES ('c1', 'combo-worker-code', 'smart', '[\"deepseek-chat\",\"claude-sonnet-4\"]', '1', '2')"
    )
    nconn.execute(
        "INSERT INTO apiKeys VALUES ('k1', 'sk-9router-super-secret-value-1234', 'Master', 'm1', 1, '1')"
    )
    nconn.execute(
        "INSERT INTO usageHistory VALUES (1, '2026-11-13T10:00:00Z', 'deepseek', 'deepseek-chat', '/v1/chat/completions', 200, 80, 280, 0.0004, 200)"
    )
    nconn.commit()
    nconn.close()

    hr_dir = tmp_path / "headroom"
    (hr_dir / "logs").mkdir(parents=True)
    (hr_dir / "logs" / "proxy-8787.log").write_text(
        "2026-11-09 INFO Tree-sitter parsers pre-loaded: python, javascript\n"
        "2026-11-09 INFO Kompress: warmed in the background in 4200 ms (backend onnx)\n",
        encoding="utf-8",
    )

    pm2_home = tmp_path / "pm2"
    (pm2_home / "logs").mkdir(parents=True)

    return ObserverPaths(
        project_root=proj,
        working_kit_dir=wk,
        hermes_home=h_home,
        hermes_local_home=tmp_path / "hermes_local",
        nine_router_dir=nr_dir,
        headroom_dir=hr_dir,
        pm2_home=pm2_home,
        telemetry_log_path=proj / "academic_governance" / "loop_runs" / "telemetry_events.jsonl",
    )


def test_secret_redaction_never_leaks_keys():
    raw = "api_key: sk-1234567890abcdef1234 and Authorization: Bearer tok_super_secret_987654321 and KAGGLE_KEY=kg_secret_999999"
    redacted = redact_secrets(raw)
    assert "sk-1234567890abcdef1234" not in redacted
    assert "tok_super_secret_987654321" not in redacted
    assert "kg_secret_999999" not in redacted
    assert mask_secret_value("sk-1234567890abcdef") == "sk-1234...cdef"
    assert mask_secret_value("[REDACTED]") == "[REDACTED]"

    json_payload = json.dumps({
        "api_key": "custom_non_sk_key_999999",
        "OPENAI_API_KEY": "custom_openai_key_888888",
        "token": "ghp_1234567890abcdefghijklmno",
        "password": "my_db_password_1234",
        "KAGGLE_API_TOKEN": "kg_tok_abcdef123456",
    })
    red_json = redact_secrets(json_payload)
    for secret in ("custom_non_sk_key_999999", "custom_openai_key_888888", "ghp_1234567890abcdefghijklmno", "my_db_password_1234", "kg_tok_abcdef123456"):
        assert secret not in red_json

    sink_redacted = redact_text("key sk-abc1234567890xyz " + json_payload)
    assert "sk-abc1234567890xyz" not in sink_redacted
    for secret in ("custom_non_sk_key_999999", "custom_openai_key_888888", "ghp_1234567890abcdefghijklmno", "my_db_password_1234", "kg_tok_abcdef123456"):
        assert secret not in sink_redacted


def test_llama_server_log_parser(tmp_path: Path):
    paths = _build_isolated_paths(tmp_path)
    parsed = parse_llama_server_log(paths.project_root / "engine" / "serving" / "logs" / "llama_server.log")
    assert parsed["available"] is True
    assert parsed["summary"]["total_model_loads"] == 1
    assert parsed["summary"]["total_completions"] == 1
    assert parsed["summary"]["avg_prompt_tps"] == 100.0
    assert parsed["summary"]["avg_eval_tps"] == 20.0
    assert parsed["summary"]["total_prompt_tokens"] == 100
    assert parsed["summary"]["total_generated_tokens"] == 40
    assert parsed["loads"][0]["n_ctx_slot"] == 4096

    missing = parse_llama_server_log(tmp_path / "does_not_exist.log")
    assert missing["available"] is False


def test_sqlite_collectors_and_reasoning_transcript(tmp_path: Path):
    paths = _build_isolated_paths(tmp_path)

    nr = collect_nine_router_telemetry(paths)
    assert nr["available"] is True
    assert nr["totals"]["total_tokens"] == 280
    assert nr["api_keys"][0]["key_masked"] != "sk-9router-super-secret-value-1234"
    assert "sk-9router-super-secret-value-1234" not in json.dumps(nr)

    ht = collect_hermes_token_ledger(paths)
    assert ht["totals"]["sessions"] == 1
    assert ht["totals"]["input_tokens"] == 350
    assert ht["totals"]["output_tokens"] == 120
    assert ht["totals"]["reasoning_tokens"] == 55

    tr = collect_hermes_session_transcript(paths, "hermes_default", "sess_01")
    assert tr["found"] is True
    assert tr["messages"][0]["reasoning"] == "Checked AST and test cases."

    missing_tr = collect_hermes_session_transcript(paths, "hermes_default", "nonexistent")
    assert missing_tr["found"] is False


def test_progress_log_tail_and_telemetry_sink(tmp_path: Path):
    paths = _build_isolated_paths(tmp_path)

    prog = parse_progress_md(paths.project_root / "PROGRESS.md")
    assert prog["exists"] is True
    assert prog["anchor"]["Active Task"] == "TASK-OBS"
    assert len(prog["handoff_logs"]) == 1

    tail = read_log_tail(paths, "hermes_agent", tail=50, query="Bearer")
    assert tail["found"] is True
    assert tail["matched_lines"] == 1
    assert "secret-bearer-token-999999" not in tail["lines"][0]

    ok = emit_telemetry_event(
        source="unit_test",
        event_type="inference_complete",
        actor="tester",
        payload={"latency_ms": 12.5, "secret": "sk-supersecretkey123456"},
        log_path=paths.telemetry_log_path,
    )
    assert ok is True
    traces = read_telemetry_traces(paths, limit=10)
    assert len(traces) == 1
    assert "sk-supersecretkey123456" not in json.dumps(traces[0])


def test_observer_fastapi_endpoints_and_ui_invariants(tmp_path: Path):
    paths = _build_isolated_paths(tmp_path)
    app = create_observer_app(paths)
    client = TestClient(app)

    # 1. Static UI & Nordic Frost invariants (zero emojis, matte dark palette)
    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "SYSTEM X-RAY // OBSERVABILITY CONSOLE" in r_home.text

    r_css = client.get("/static/styles.css")
    assert r_css.status_code == 200
    assert "#121214" in r_css.text
    assert "#38bdf8" in r_css.text.lower()

    # 2. Health & Snapshot
    assert client.get("/health").status_code == 200
    snap = client.get("/api/observer/snapshot").json()
    assert "hardware" in snap and "network" in snap and "tokens_and_speed" in snap and "agents" in snap
    assert "sk-abcdef1234567890xyz" not in json.dumps(snap)
    assert "sk-9router-super-secret-value-1234" not in json.dumps(snap)

    # 3. Sub-endpoints
    assert client.get("/api/observer/hardware").status_code == 200
    assert client.get("/api/observer/network").status_code == 200
    assert client.get("/api/observer/tokens").status_code == 200
    assert client.get("/api/observer/agents").status_code == 200
    assert client.get("/api/observer/logs?source=hermes_agent&tail=20").status_code == 200
    assert client.get("/api/observer/agent-session/hermes_default/sess_01").status_code == 200
    assert client.get("/api/observer/agent-session/hermes_default/missing").status_code == 404

    # 4. Safe Preflight Probe (0 LLM tokens)
    r_pre = client.post("/api/observer/probe/preflight", json={"model_size": "7b", "probe_wsl": False})
    assert r_pre.status_code == 200
    assert r_pre.json()["decision"]["selected_track"] == "kaggle_qlora"

    # 5. Live Inference Probe (works offline via deterministic/RAG fallback + emits trace)
    r_inf = client.post(
        "/api/observer/probe/inference",
        json={"query": "Anh A sinh ngày 01/01/2014 thực hiện hành vi trộm cắp tài sản vào ngày 01/06/2026 có chịu TNHS không?", "model_type": "3b"},
    )
    assert r_inf.status_code == 200
    inf_data = r_inf.json()
    assert inf_data["result"]["telemetry"]["archetype"] == "CRIMINAL_AGE"
    assert len(inf_data["rag"]["hits"]) >= 1

    traces = client.get("/api/observer/traces?limit=10").json()
    assert traces["count"] >= 2

    # 6. SSE single-shot stream & JSON export
    r_sse = client.get("/api/observer/stream?once=true")
    assert r_sse.status_code == 200
    assert "data: " in r_sse.text

    r_exp = client.get("/api/observer/export")
    assert r_exp.status_code == 200
    assert "attachment;" in r_exp.headers.get("content-disposition", "")


def test_observability_edge_cases_and_error_paths(tmp_path: Path):
    paths = _build_isolated_paths(tmp_path)
    # Corrupt JSONL line + blank line resilience
    paths.telemetry_log_path.write_text("{corrupt json\n\n" + json.dumps({"ts": "t1", "source": "s", "actor": "a", "event_type": "e", "status": "OK", "payload": {}}) + "\n", encoding="utf-8")
    traces = read_telemetry_traces(paths, limit=10)
    assert len(traces) == 1

    # Unknown log source & missing log file
    unknown = read_log_tail(paths, "nonexistent_source")
    assert unknown["found"] is False
    missing_log = read_log_tail(paths, "hermes_errors")
    assert missing_log["found"] is False and missing_log["total_lines"] == 0

    # Non-existent 9router db
    paths_empty = ObserverPaths.discover(
        project_root=tmp_path / "none_proj",
        working_kit_dir=tmp_path / "none_wk",
        hermes_home=tmp_path / "none_h",
        hermes_local_home=tmp_path / "none_hl",
        nine_router_dir=tmp_path / "none_nr",
        headroom_dir=tmp_path / "none_hr",
        pm2_home=tmp_path / "none_pm2",
        telemetry_log_path=tmp_path / "none_t.jsonl",
    )
    assert collect_nine_router_telemetry(paths_empty)["available"] is False
    assert collect_hermes_token_ledger(paths_empty)["totals"]["sessions"] == 0

    # Validation error paths on FastAPI probe endpoints
    app = create_observer_app(paths)
    client = TestClient(app)
    assert client.post("/api/observer/probe/preflight", json={"model_size": "99b"}).status_code == 422
    assert client.post("/api/observer/probe/inference", json={"query": ""}).status_code == 422

    # Fail-open telemetry sink when path is a directory
    bad_dir = tmp_path / "dir_collision"
    bad_dir.mkdir()
    assert emit_telemetry_event("s", "e", {}, log_path=bad_dir) is False


def test_ansi_stripping_concurrent_cpu_and_probe_stats(tmp_path: Path):
    import concurrent.futures
    import sys
    from observability.collectors.hardware import get_cpu_metrics
    from observability.collectors.tokens_and_speed import collect_telemetry_event_stats

    paths = _build_isolated_paths(tmp_path)
    llama_log = paths.project_root / "engine" / "serving" / "logs" / "llama_server.log"
    llama_log.write_text("\x1b[34m0.00.002\x1b[0m \x1b[32mI\x1b[0m srv load_model ok\n", encoding="utf-8")
    tail = read_log_tail(paths, "llama_server", tail=10)
    assert tail["lines"][0] == "0.00.002 I srv load_model ok"

    if sys.platform == "win32":
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            vals = [f.result()["utilization_pct"] for f in [pool.submit(get_cpu_metrics) for _ in range(4)]]
        assert all(v is not None for v in vals)

    app = create_observer_app(paths)
    client = TestClient(app)
    r_inf = client.post("/api/observer/probe/inference", json={"query": "Pháp luật là gì?", "model_type": "3b"})
    assert r_inf.status_code == 200
    stats = collect_telemetry_event_stats(paths)
    assert stats["inference_count"] == 1


