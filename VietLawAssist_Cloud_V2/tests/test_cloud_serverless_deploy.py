"""Offline unit & integration tests for Cloud V2 Hybrid 3-Layer Serverless/RunPod Pack."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Dict, List

from fastapi.testclient import TestClient
import httpx
import pytest

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient
from VietLawAssist_Cloud_V2.backend.session_store import SessionStore
from VietLawAssist_Cloud_V2.deploy import bench_cloud_llm, modal_vllm, runpod_ctl
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2

_CLOUD_V2_ROOT = Path(__file__).resolve().parent.parent
_RUNTIME_CORPUS_DB = _CLOUD_V2_ROOT / "runtime_data" / "vietlaw_v2.db"
_FORBIDDEN_EMOJIS = ("🚀", "🔥", "💡", "👑", "⚔️", "🎭", "🔧", "🧠", "🥇", "🥈", "🥉")


# ---------------------------------------------------------------------------
# 1. CloudLLMClient.wake() & POST /api/v1/model/wake
# ---------------------------------------------------------------------------

def test_cloud_llm_wake_recovers_from_transient_503() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.url.path == "/v1/models"
        assert request.headers.get("Authorization") == "Bearer test-secret"
        if calls < 3:
            return httpx.Response(503, json={"detail": "Container warming up"})
        return httpx.Response(200, json={"data": [{"id": "Qwen/Qwen2.5-7B-Instruct-AWQ"}]})

    transport = httpx.MockTransport(handler)
    client = CloudLLMClient(
        "https://mock.modal.run/v1",
        "Qwen/Qwen2.5-7B-Instruct-AWQ",
        api_key="test-secret",
        wake_timeout=5.0,
        transport=transport,
    )
    res = asyncio.run(client.wake(poll_interval=0.0))
    assert res["ready"] is True
    assert res["attempts"] == 3
    assert res["served_models"] == ["Qwen/Qwen2.5-7B-Instruct-AWQ"]


def test_cloud_llm_wake_fails_fast_on_401() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(401, json={"detail": "Invalid API key"})

    client = CloudLLMClient(
        "https://mock.modal.run/v1",
        "Qwen/Qwen2.5-7B-Instruct-AWQ",
        api_key="wrong-key",
        wake_timeout=5.0,
        transport=httpx.MockTransport(handler),
    )
    res = asyncio.run(client.wake(poll_interval=0.0))
    assert res["ready"] is False
    assert res["status_code"] == 401
    assert calls == 1


def test_cloud_llm_wake_exhausts_deadline_on_timeout() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ConnectTimeout("Cold start socket timeout")

    client = CloudLLMClient(
        "https://mock.modal.run/v1",
        "Qwen/Qwen2.5-7B-Instruct-AWQ",
        wake_timeout=0.15,
        transport=httpx.MockTransport(handler),
    )
    res = asyncio.run(client.wake(timeout=0.15, poll_interval=0.02))
    assert res["ready"] is False
    assert calls >= 1


def test_backend_wake_endpoint_uses_real_cloud_client_wake(tmp_path: Path) -> None:
    if not _RUNTIME_CORPUS_DB.exists():
        pytest.skip("vietlaw_v2.db not found in runtime_data")

    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, text="Starting")
        return httpx.Response(200, json={"data": [{"id": "Qwen/Qwen2.5-7B-Instruct-AWQ"}]})

    corpus = CorpusStore(_RUNTIME_CORPUS_DB)
    sessions = SessionStore(tmp_path / "sessions_wake.db")
    rag = RAGPipelineV2(corpus)
    llm = CloudLLMClient(
        "https://mock.modal.run/v1",
        "Qwen/Qwen2.5-7B-Instruct-AWQ",
        wake_timeout=5.0,
        transport=httpx.MockTransport(handler),
    )
    settings = CloudV2Settings(
        corpus_db_path=_RUNTIME_CORPUS_DB,
        sessions_db_path=tmp_path / "sessions_wake.db",
        load_neural_models=False,
    )
    app = create_app(
        settings=settings,
        corpus_store=corpus,
        session_store=sessions,
        rag_pipeline=rag,
        llm_client=llm,
    )
    try:
        with TestClient(app) as client:
            resp = client.post("/api/v1/model/wake", json={"model_type": "cloud-v2"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is True
        assert body["attempts"] == 2
    finally:
        corpus.close()
        sessions.close()


# ---------------------------------------------------------------------------
# 2. Modal Serverless Config & Guardrails
# ---------------------------------------------------------------------------

def test_modal_vllm_rejects_t4_marlin_and_fp8_and_missing_key() -> None:
    assert ":latest" not in modal_vllm.PINNED_VLLM_IMAGE

    bad_t4 = modal_vllm.ModalVllmConfig(gpu="T4", quantization="awq_marlin")
    with pytest.raises(ValueError, match="T4"):
        modal_vllm.validate_modal_config(bad_t4)

    bad_fp8 = modal_vllm.ModalVllmConfig(gpu="A10", kv_cache_dtype="fp8")
    with pytest.raises(ValueError, match="fp8"):
        modal_vllm.validate_modal_config(bad_fp8)

    good_l4 = modal_vllm.ModalVllmConfig(gpu="L4", region="ap", kv_cache_dtype="auto")
    with pytest.raises(ValueError, match="VLLM_API_KEY"):
        modal_vllm.build_vllm_serve_command(good_l4, api_key="")

    cmd = modal_vllm.build_vllm_serve_command(good_l4, api_key="secret-123")
    assert "--enable-prefix-caching" in cmd
    assert "--enforce-eager" in cmd
    assert "--api-key" in cmd and "secret-123" in cmd


def test_modal_vllm_dry_run_cli(capsys: pytest.CaptureFixture[str]) -> None:
    rc = modal_vllm.main(["--dry-run"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["pinned_image"] == modal_vllm.PINNED_VLLM_IMAGE
    assert out["config"]["region"] == "ap"
    assert "***REDACTED***" in out["vllm_command"]


# ---------------------------------------------------------------------------
# 3. RunPod Windows CLI (runpod_ctl.py)
# ---------------------------------------------------------------------------

def test_runpod_ctl_payloads_fp8_guard_and_redaction(capsys: pytest.CaptureFixture[str], monkeypatch) -> None:
    monkeypatch.setenv("VLLM_API_KEY", "super-secret-vllm-key")
    monkeypatch.setenv("HF_TOKEN", "hf_super_secret")
    rc = runpod_ctl.main(["create", "--gpu-preset", "4090", "--dry-run"])
    assert rc == 0
    rendered = capsys.readouterr().out
    assert "super-secret-vllm-key" not in rendered
    assert "hf_super_secret" not in rendered
    parsed = json.loads(rendered)
    env_map = {e["key"]: e["value"] for e in parsed["payload"]["variables"]["input"]["env"]}
    assert env_map["VLLM_API_KEY"] == "***REDACTED***"
    assert env_map["HUGGING_FACE_HUB_TOKEN"] == "***REDACTED***"
    assert ":latest" not in parsed["payload"]["variables"]["input"]["imageName"]

    with pytest.raises(ValueError, match="fp8"):
        runpod_ctl.build_create_pod_payload(
            name="test",
            gpu_preset="3090",
            cloud_type="ALL",
            model="Qwen/Qwen2.5-7B-Instruct-AWQ",
            kv_cache_dtype="fp8",
            max_model_len=8192,
            max_num_seqs=12,
            volume_gb=30,
            container_disk_gb=25,
            vllm_api_key="k",
        )


def test_runpod_ctl_mocked_create_status_terminate(capsys: pytest.CaptureFixture[str], monkeypatch) -> None:
    monkeypatch.setenv("RUNPOD_API_KEY", "rp-key-test")
    seen_queries: List[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        q = body["query"]
        seen_queries.append(q)
        if "podFindAndDeployOnDemand" in q:
            return httpx.Response(
                200,
                json={
                    "data": {
                        "podFindAndDeployOnDemand": {
                            "id": "pod_abc123",
                            "name": "vietlaw-cloud-v2-vllm",
                            "desiredStatus": "RUNNING",
                            "imageName": runpod_ctl.PINNED_VLLM_IMAGE,
                            "costPerHr": 0.34,
                        }
                    }
                },
            )
        if "myself" in q:
            return httpx.Response(
                200,
                json={
                    "data": {
                        "myself": {
                            "pods": [
                                {"id": "pod_abc123", "desiredStatus": "RUNNING", "costPerHr": 0.34}
                            ]
                        }
                    }
                },
            )
        return httpx.Response(200, json={"data": {"podTerminate": None}})

    transport = httpx.MockTransport(handler)
    assert runpod_ctl.main(["create", "--gpu-preset", "l4"], transport=transport) == 0
    create_out = json.loads(capsys.readouterr().out)
    assert create_out["vllm_base_url"] == "https://pod_abc123-8000.proxy.runpod.net/v1"

    assert runpod_ctl.main(["status", "--pod-id", "pod_abc123"], transport=transport) == 0
    status_out = json.loads(capsys.readouterr().out)
    assert len(status_out["pods"]) == 1

    assert runpod_ctl.main(["terminate", "--pod-id", "pod_abc123"], transport=transport) == 0
    term_out = json.loads(capsys.readouterr().out)
    assert term_out["terminated"] is True
    assert len(seen_queries) == 3


def test_runpod_ctl_missing_api_key_fails_fast() -> None:
    with pytest.raises(RuntimeError, match="RUNPOD_API_KEY"):
        runpod_ctl.execute_graphql({"query": runpod_ctl.STATUS_PODS_QUERY}, api_key="")


# ---------------------------------------------------------------------------
# 4. Benchmark Tool (bench_cloud_llm.py)
# ---------------------------------------------------------------------------

def test_bench_cloud_llm_vllm_streaming_and_errors(tmp_path: Path) -> None:
    req_idx = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal req_idx
        req_idx += 1
        assert request.url.path == "/v1/chat/completions"
        if req_idx == 2:
            return httpx.Response(500, text="Simulated GPU OOM")
        sse = (
            'data: {"choices":[{"delta":{"content":"ĐÚNG. "}}]}\n\n'
            'data: {"choices":[{"delta":{"content":"Theo BLHS."}}]}\n\n'
            'data: {"choices":[],"usage":{"prompt_tokens":50,"completion_tokens":12}}\n\n'
            "data: [DONE]\n\n"
        ).encode("utf-8")
        return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})

    summary = asyncio.run(
        bench_cloud_llm.run_benchmark(
            target="vllm",
            base_url="https://mock.modal.run/v1",
            model="Qwen/Qwen2.5-7B-Instruct-AWQ",
            api_key="key",
            runs=4,
            concurrency=2,
            stream=True,
            transport=httpx.MockTransport(handler),
        )
    )
    assert summary["success_count"] == 3
    assert summary["error_count"] == 1
    assert summary["total_completion_tokens"] == 36
    assert summary["ttft_p50_ms"] is not None
    assert summary["ttft_p95_ms"] is not None
    assert summary["mean_tok_per_sec"] > 0

    out_file = tmp_path / "bench.json"
    out_file.write_text(json.dumps(summary), encoding="utf-8")
    assert out_file.is_file()


def test_bench_cloud_llm_backend_sse() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/chat"
        sse = (
            'data: {"type":"provenance","data":{"hits":[]}}\n\n'
            'data: {"type":"think","content":"Suy luận"}\n\n'
            'data: {"type":"answer","content":"ĐÚNG."}\n\n'
            'data: {"type":"telemetry","data":{"completion_tokens":18}}\n\n'
            "data: [DONE]\n\n"
        ).encode("utf-8")
        return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})

    summary = asyncio.run(
        bench_cloud_llm.run_benchmark(
            target="backend",
            base_url="http://127.0.0.1:8012",
            runs=2,
            concurrency=1,
            transport=httpx.MockTransport(handler),
        )
    )
    assert summary["success_count"] == 2
    assert summary["error_count"] == 0
    assert summary["total_completion_tokens"] == 36


# ---------------------------------------------------------------------------
# 5. Zero Forbidden Emojis Across New/Modified Files
# ---------------------------------------------------------------------------

def test_new_deploy_files_have_zero_forbidden_emojis() -> None:
    files = [
        _CLOUD_V2_ROOT / "deploy" / "modal_vllm.py",
        _CLOUD_V2_ROOT / "deploy" / "runpod_ctl.py",
        _CLOUD_V2_ROOT / "deploy" / "bench_cloud_llm.py",
        _CLOUD_V2_ROOT / "deploy" / "RUNPOD_RUNBOOK.md",
        _CLOUD_V2_ROOT / "backend" / "config.py",
        _CLOUD_V2_ROOT / "backend" / "llm_client.py",
    ]
    for path in files:
        content = path.read_text(encoding="utf-8")
        for emo in _FORBIDDEN_EMOJIS:
            assert emo not in content, f"Forbidden emoji {emo!r} in {path.name}"
