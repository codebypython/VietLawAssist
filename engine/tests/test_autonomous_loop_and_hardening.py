"""
Comprehensive Unit & Integration Tests for Autonomous Fine-Tune Loop & Hardening
================================================================================
Verifies:
- model_registry telemetry honesty, timeout config, model_type handling, guardrail override reporting
- daemon_manager force_restart, lora/model override staging, CUDA DLL & -ngl detection
- train_qwen7b_kaggle CUDA_VISIBLE_DEVICES isolation & Kaggle metadata validation/generation
- setup_llama_server release asset selector
- hardware_preflight compute routing & automatic Kaggle fallback
- holdout_manager SHA-256 lockfile tamper rejection & zero train/val leakage
- data_enrichment MD5/Jaccard/Cosine 3-layer anti-leakage & dropbox ingestion
- cli_evaluator promotion gate & atomic staging promotion
- loop_supervisor circuit-breaker, Hermes stream-json token parser, and worker profile isolation
"""

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from academic_governance.scripts import setup_llama_server, train_qwen7b_kaggle
from academic_governance.scripts.autonomous_loop import (
    cli_evaluator,
    data_enrichment,
    hardware_preflight,
    holdout_manager,
    loop_supervisor,
)
from engine.app.services.daemon_manager import DaemonManager
from engine.app.services.model_registry import DEFAULT_LLM_TIMEOUT, DEFAULT_MAX_TOKENS, ModelRegistry


# ---------------------------------------------------------------------------
# 1. ModelRegistry Hardening & Telemetry Honesty Tests
# ---------------------------------------------------------------------------


def test_model_registry_defaults_and_timeout_config(monkeypatch):
    assert DEFAULT_LLM_TIMEOUT >= 180.0
    assert DEFAULT_MAX_TOKENS == 2048

    monkeypatch.setenv("VIETLAW_LLM_TIMEOUT", "240")
    monkeypatch.setenv("VIETLAW_MAX_TOKENS", "1024")
    reg = ModelRegistry()
    assert reg.request_timeout == 240.0
    assert reg.max_tokens == 1024


@pytest.mark.asyncio
async def test_generate_response_offline_telemetry_is_honest(monkeypatch):
    reg = ModelRegistry()
    monkeypatch.setattr(reg, "is_server_healthy", AsyncMock(return_value=False))

    res = await reg.generate_response(
        "Nhận định đúng hay sai: Mọi hành vi trái pháp luật đều là vi phạm pháp luật?",
        session_id="test_offline_1",
        model_type="3b",
    )
    tel = res["telemetry"]
    assert tel["raw_llm_used"] is False
    assert tel["is_server_online"] is False
    assert tel["fallback_reason"] == "server_offline"
    assert "GGUF llama-server" not in tel["model_source"]
    assert tel["model_source"].startswith("Statutory RAG Fallback Engine")


@pytest.mark.asyncio
async def test_generate_response_http_500_and_timeout_telemetry(monkeypatch):
    reg = ModelRegistry()
    monkeypatch.setattr(reg, "is_server_healthy", AsyncMock(return_value=True))
    monkeypatch.setattr(reg, "_ensure_requested_model", AsyncMock(return_value=(True, "3b", False)))

    class DummyClient500:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            return SimpleNamespace(status_code=500, json=lambda: {})

    monkeypatch.setattr(httpx, "AsyncClient", DummyClient500)
    res_500 = await reg.generate_response("Phân biệt quy phạm pháp luật?", session_id="t_500")
    assert res_500["telemetry"]["raw_llm_used"] is False
    assert res_500["telemetry"]["fallback_reason"] == "http_500"
    assert "GGUF" not in res_500["telemetry"]["model_source"]

    class DummyClientTimeout:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(httpx, "AsyncClient", DummyClientTimeout)
    res_to = await reg.generate_response("Phân biệt quy phạm pháp luật?", session_id="t_timeout")
    assert res_to["telemetry"]["raw_llm_used"] is False
    assert res_to["telemetry"]["fallback_reason"] == "timeout"
    assert "GGUF" not in res_to["telemetry"]["model_source"]


@pytest.mark.asyncio
async def test_generate_response_chinese_and_guardrail_override_telemetry(monkeypatch):
    reg = ModelRegistry()
    monkeypatch.setattr(reg, "is_server_healthy", AsyncMock(return_value=True))
    monkeypatch.setattr(reg, "_ensure_requested_model", AsyncMock(return_value=(True, "3b", False)))

    class DummyClientChinese:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            return SimpleNamespace(
                status_code=200,
                json=lambda: {"choices": [{"message": {"content": "你好 Đây là câu trả lời bị lẫn tiếng Trung"}}]},
            )

    monkeypatch.setattr(httpx, "AsyncClient", DummyClientChinese)
    res_zh = await reg.generate_response("Thế nào là quan hệ pháp luật?", session_id="t_zh")
    assert res_zh["telemetry"]["raw_llm_used"] is False
    assert res_zh["telemetry"]["fallback_reason"] == "chinese_hallucination"
    assert "GGUF" not in res_zh["telemetry"]["model_source"]

    # Clean LLM response mentioning invalid fabricated article on TRUE_FALSE triggers guardrail overwrite
    class DummyClientBadCitation:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "choices": [
                        {
                            "message": {
                                "content": "ĐÚNG. Theo Điều 9999 Bộ luật Hình sự 2015 giả định, đây là quy định bắt buộc."
                            }
                        }
                    ]
                },
            )

    monkeypatch.setattr(httpx, "AsyncClient", DummyClientBadCitation)
    res_tf = await reg.generate_response(
        "Nhận định đúng hay sai: Mọi hành vi trái pháp luật đều là vi phạm pháp luật?",
        session_id="t_tf_override",
    )
    tel_tf = res_tf["telemetry"]
    assert tel_tf["raw_llm_used"] is True
    assert tel_tf["guardrail_overwritten"] is True
    assert tel_tf["fallback_reason"] in ("tier4_non_destructive_patch", "tier4_self_repaired")
    assert "GGUF llama-server" in tel_tf["model_source"]
    assert "HIỆU CHỈNH TẤT ĐỊNH TẦNG 4" in res_tf["answer"]
    assert "CHƯA XÁC THỰC TRONG CSDL" in res_tf["answer"]
    assert "Điều 9999" in res_tf["answer"]
    assert "SAI." in res_tf["answer"]


@pytest.mark.asyncio
async def test_stream_chat_offline_telemetry_and_model_type_respect(monkeypatch):
    reg = ModelRegistry()
    from engine.app.services import model_registry as mr_module

    # 1. Offline mode: reports mismatch without spawning process, telemetry honest
    monkeypatch.setattr(reg, "is_server_healthy", AsyncMock(return_value=False))
    monkeypatch.setattr(mr_module.daemon_manager, "active_model_type", "3b")
    events = []
    async for chunk in reg.stream_chat("Khái niệm pháp luật?", session_id="t_stream_off", model_type="7b"):
        if chunk.startswith("data: {"):
            events.append(json.loads(chunk[6:]))

    tel_events = [e["data"] for e in events if e.get("type") == "telemetry"]
    assert len(tel_events) == 1
    tel = tel_events[0]
    assert tel["raw_llm_used"] is False
    assert tel["requested_model_type"] == "7b"
    assert tel["model_mismatch"] is True
    assert "GGUF" not in tel["model_source"]

    # 2. Online mode with real daemon process: honors model_type by calling switch_model
    called = []
    monkeypatch.setattr(reg, "is_server_healthy", AsyncMock(return_value=True))
    monkeypatch.setattr(mr_module.daemon_manager, "process", MagicMock())
    monkeypatch.setattr(
        mr_module.daemon_manager,
        "get_model_spec",
        lambda mt: {"is_ready": True, "model_type": mt},
    )
    monkeypatch.setattr(
        mr_module.daemon_manager,
        "switch_model",
        lambda target, force_restart=False, **kw: called.append((target, force_restart)) or False,
    )
    is_on, req, mismatch = await reg._ensure_requested_model("7b", True)
    assert called == [("7b", True)]
    assert req == "7b" and mismatch is True and is_on is True


# ---------------------------------------------------------------------------
# 2. DaemonManager force_restart, LoRA override, and CUDA -ngl Detection
# ---------------------------------------------------------------------------


def test_daemon_manager_force_restart_kills_even_when_healthy(monkeypatch):
    dm = DaemonManager()
    stop_calls = []

    monkeypatch.setattr(dm, "is_healthy_sync", lambda timeout=0.8: True)
    monkeypatch.setattr(dm, "is_port_bound", lambda port=8088: False)
    monkeypatch.setattr(dm, "stop_daemon", lambda force_kill_port=False: stop_calls.append(force_kill_port) or True)
    monkeypatch.setattr(dm, "get_server_bin", lambda: None)  # Stop right after killing port

    dm.start_daemon(model_type="3b", force_restart=True)
    assert stop_calls == [True]


def test_daemon_manager_lora_override_and_cuda_ngl(tmp_path, monkeypatch):
    from engine.app.services import daemon_manager as dm_mod

    bin_dir = tmp_path / "bin"
    models_dir = tmp_path / "models"
    bin_dir.mkdir()
    models_dir.mkdir()

    fake_server = bin_dir / "llama-server.exe"
    fake_server.write_text("dummy", encoding="utf-8")
    (bin_dir / "ggml-cuda.dll").write_text("cuda", encoding="utf-8")

    base_3b = models_dir / "qwen2.5-3b-instruct-q4_k_m.gguf"
    base_3b.write_text("base", encoding="utf-8")
    staged_lora = models_dir / "staged_candidate_lora.gguf"
    staged_lora.write_text("lora", encoding="utf-8")

    monkeypatch.setattr(dm_mod, "BIN_DIR", bin_dir)
    monkeypatch.setattr(dm_mod, "MODELS_DIR", models_dir)
    monkeypatch.setattr(dm_mod, "BASE_DIR", tmp_path)

    dm = DaemonManager()
    assert dm.detect_cuda_support(server_bin=fake_server) is True
    assert dm.resolve_gpu_layers("3b", server_bin=fake_server) == 36
    assert dm.resolve_gpu_layers("7b", server_bin=fake_server) == 18

    # Missing lora override must fail cleanly
    assert dm.start_daemon(model_type="3b", lora_path_override=tmp_path / "missing.gguf") is False

    captured_cmds = []

    class FakePopen:
        def __init__(self, cmd, **kwargs):
            captured_cmds.append(cmd)
            self.pid = 99999

        def poll(self):
            return None

    monkeypatch.setattr(dm_mod.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(dm, "is_healthy_sync", lambda timeout=0.8: True if captured_cmds else False)
    monkeypatch.setattr(dm, "is_port_bound", lambda port=8088: False)
    monkeypatch.setattr(dm, "stop_daemon", lambda force_kill_port=False: True)

    ok = dm.start_daemon(model_type="3b", force_restart=True, lora_path_override=staged_lora)
    assert ok is True
    assert len(captured_cmds) == 1
    cmd = captured_cmds[0]
    assert "-ngl" in cmd and "36" in cmd
    assert "--lora" in cmd and str(staged_lora) in cmd
    assert str(base_3b) in cmd


# ---------------------------------------------------------------------------
# 3. Kaggle Trainer, Metadata & llama.cpp CUDA Release Selector
# ---------------------------------------------------------------------------


def test_kaggle_trainer_cuda_visible_devices_before_torch_and_metadata(tmp_path):
    src = Path(train_qwen7b_kaggle.__file__).read_text(encoding="utf-8")
    idx_cuda = src.find('CUDA_VISIBLE_DEVICES')
    idx_torch = src.find("import torch")
    assert idx_cuda != -1 and idx_torch != -1 and idx_cuda < idx_torch

    bad_meta = tmp_path / "bad-dataset-metadata.json"
    bad_meta.write_text(json.dumps({"title": "Test", "id": "<KAGGLE_USERNAME>/dut-sft"}), encoding="utf-8")
    ok, msg = train_qwen7b_kaggle.validate_kaggle_dataset_metadata(bad_meta)
    assert ok is False and "placeholder" in msg.lower()

    no_slash = tmp_path / "noslash.json"
    no_slash.write_text(json.dumps({"title": "Test", "id": "dut-sft"}), encoding="utf-8")
    ok2, _ = train_qwen7b_kaggle.validate_kaggle_dataset_metadata(no_slash)
    assert ok2 is False

    good_meta = tmp_path / "good.json"
    good_meta.write_text(json.dumps({"title": "Test", "id": "alice/dut-sft"}), encoding="utf-8")
    ok3, _ = train_qwen7b_kaggle.validate_kaggle_dataset_metadata(good_meta)
    assert ok3 is True

    kmeta = train_qwen7b_kaggle.generate_kernel_metadata(tmp_path / "kbundle", kaggle_username="alice")
    parsed = json.loads(kmeta.read_text(encoding="utf-8"))
    assert parsed["id"] == "alice/vietlawassist-qwen7b-qlora"
    assert parsed["enable_gpu"] is True


def test_setup_llama_server_selects_cuda_assets():
    release = {
        "tag_name": "b9999",
        "assets": [
            {"name": "llama-b9999-bin-win-cpu-x64.zip", "browser_download_url": "https://x/cpu.zip", "size": 100},
            {"name": "llama-b9999-bin-win-cuda-12.4-x64.zip", "browser_download_url": "https://x/cuda.zip", "size": 200},
            {"name": "cudart-llama-bin-win-cuda-12.4-x64.zip", "browser_download_url": "https://x/cudart.zip", "size": 300},
        ],
    }
    picked = setup_llama_server.select_cuda_assets_from_release(release, backend="cuda", cuda_version="12.4")
    names = [a["name"] for a in picked]
    assert "llama-b9999-bin-win-cuda-12.4-x64.zip" in names
    assert "cudart-llama-bin-win-cuda-12.4-x64.zip" in names


# ---------------------------------------------------------------------------
# 4. Hardware Preflight & Holdout Integrity & Anti-Leakage Enrichment
# ---------------------------------------------------------------------------


def test_hardware_preflight_routing_matrix(tmp_path):
    train_json = tmp_path / "train.json"
    short_sample = [{"instruction": "Hỏi", "input": "Pháp luật là gì?", "output": "Pháp luật là hệ thống quy tắc xử sự."}]
    train_json.write_text(json.dumps(short_sample, ensure_ascii=False), encoding="utf-8")

    hw_ok = hardware_preflight.HardwareSnapshot(
        gpu_detected=True,
        gpu_name="NVIDIA GeForce RTX 3050 Laptop GPU",
        vram_total_mb=4096,
        vram_free_mb=3800,
        system_ram_total_mb=16384,
        disk_free_gb=20.0,
        torch_cuda_available=True,
        wsl_torch_cuda_available=False,
        platform="win32",
    )

    # 7B ALWAYS routes to Kaggle
    dec_7b = hardware_preflight.preflight_route(dataset_path=train_json, target_model_size="7b", hardware_override=hw_ok)
    assert dec_7b.selected_track == "kaggle_qlora"

    # 1.5B with CUDA & short seq routes to local_safe
    dec_15b = hardware_preflight.preflight_route(dataset_path=train_json, target_model_size="1.5b", hardware_override=hw_ok)
    assert dec_15b.selected_track == "local_safe"

    # previous_local_oom promotes back to kaggle_qlora
    dec_oom = hardware_preflight.preflight_route(
        dataset_path=train_json,
        target_model_size="1.5b",
        previous_local_oom=True,
        hardware_override=hw_ok,
    )
    assert dec_oom.selected_track == "kaggle_qlora"


def test_holdout_integrity_and_tamper_detection(tmp_path):
    holdout_file = tmp_path / "test_holdout.json"
    sha_file = tmp_path / "test_holdout.sha256"

    out_path, digest = holdout_manager.initialize_holdout(force=True, holdout_path=holdout_file, sha_path=sha_file)
    assert out_path == holdout_file and len(digest) == 64

    items = holdout_manager.verify_holdout_integrity(holdout_path=holdout_file, sha_path=sha_file)
    assert len(items) == 25

    inner = holdout_manager.get_eval_subset(tier="inner", inner_size=25, holdout_path=holdout_file, sha_path=sha_file)
    assert len(inner) == 25
    assert len({x["archetype"] for x in inner}) == 5

    # Tampering must raise ValueError
    holdout_file.write_text(holdout_file.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        holdout_manager.verify_holdout_integrity(holdout_path=holdout_file, sha_path=sha_file)


def test_anti_leakage_index_and_dropbox_enrichment(tmp_path):
    val_q = "Nhận định sau đây đúng hay sai: Mọi hành vi trái pháp luật đều là vi phạm pháp luật?"
    idx = data_enrichment.AntiLeakageIndex([val_q])

    assert idx.check_leakage(val_q) == (True, "md5_exact_match")
    near_dup = "Nhận định sau đây đúng hay sai: Mọi hành vi trái pháp luật có phải đều là vi phạm pháp luật không?"
    leaked, reason = idx.check_leakage(near_dup)
    assert leaked is True and reason is not None and ("jaccard" in reason or "cosine" in reason)
    clean_leaked, clean_reason = idx.check_leakage(
        "Hãy phân biệt lỗi cố ý trực tiếp và cố ý gián tiếp trong Bộ luật Hình sự 2015."
    )
    assert clean_leaked is False and clean_reason == "clean"

    # Sandbox dropbox + enrichment without touching gold train/val
    dropbox = tmp_path / "exam_dropbox"
    dropbox.mkdir()
    (dropbox / "holdout_exams").mkdir()
    (dropbox / "exam1.txt").write_text(
        "Câu 1: Phân biệt hành vi tuân thủ pháp luật và sử dụng pháp luật trong lý luận chung về pháp luật?\n"
        "Trả lời: Tuân thủ pháp luật là kiềm chế không làm điều pháp luật cấm; sử dụng pháp luật là thực hiện quyền chủ thể.",
        encoding="utf-8",
    )
    # Place a forbidden holdout exam inside holdout_exams/ and verify it is ignored
    (dropbox / "holdout_exams" / "secret.txt").write_text(
        "Câu 1: Bí mật holdout không được nạp vào tập train?\nTrả lời: ĐÚNG.",
        encoding="utf-8",
    )

    out_train = tmp_path / "enriched_train.json"
    audit_path = tmp_path / "audit.json"
    audit = data_enrichment.run_enrichment(
        count_per_archetype=1,
        seed=99,
        dropbox_dir=dropbox,
        output_train_path=out_train,
        audit_path=audit_path,
    )
    assert audit["accepted_new_count"] >= 1
    enriched_data = json.loads(out_train.read_text(encoding="utf-8"))
    assert all("Bí mật holdout" not in x.get("input", "") for x in enriched_data)


# ---------------------------------------------------------------------------
# 5. CLI Evaluator Promotion Gate, Supervisor Circuit-Breaker & Worker Profile
# ---------------------------------------------------------------------------


def test_promotion_gate_and_atomic_promote(tmp_path):
    bad_report = {
        "success": True,
        "chinese_count": 1,
        "avg_citation_precision": 0.95,
        "pass_rate": 0.90,
        "raw_llm_rate": 1.0,
    }
    approved, reasons = cli_evaluator.evaluate_promotion_gate(bad_report, baseline_pass_rate=0.80)
    assert approved is False and any("chinese" in r for r in reasons)

    fallback_heavy = {
        "success": True,
        "chinese_count": 0,
        "avg_citation_precision": 0.98,
        "pass_rate": 0.92,
        "raw_llm_rate": 0.40,
    }
    approved2, reasons2 = cli_evaluator.evaluate_promotion_gate(fallback_heavy, require_live_llm=True, min_raw_llm_rate=0.80)
    assert approved2 is False and any("raw_llm_rate" in r for r in reasons2)

    good_report = {
        "success": True,
        "chinese_count": 0,
        "avg_citation_precision": 0.96,
        "pass_rate": 0.88,
        "raw_llm_rate": 0.96,
    }
    approved3, reasons3 = cli_evaluator.evaluate_promotion_gate(good_report, baseline_pass_rate=0.84)
    assert approved3 is True and reasons3 == []

    staged = tmp_path / "staging" / "cand.gguf"
    staged.parent.mkdir()
    staged.write_text("gguf-candidate", encoding="utf-8")
    prod = tmp_path / "prod.gguf"
    dest = cli_evaluator.promote_staged_artifact(staged, prod)
    assert dest.read_text(encoding="utf-8") == "gguf-candidate"


def test_loop_supervisor_stream_parser_circuit_breaker_and_worker_profile(tmp_path):
    # Real Hermes stream-json schema (`tokens` + `text`)
    real_stream = "\n".join(
        [
            json.dumps({"type": "system", "subtype": "init", "session_id": "sess_real_01"}),
            json.dumps({"type": "text", "text": "Intermediate chunk"}),
            json.dumps(
                {
                    "type": "result",
                    "session_id": "sess_real_01",
                    "exit_code": 0,
                    "text": "Applied real fix",
                    "tokens": {"input": 120, "output": 45, "total": 165},
                }
            ),
        ]
    )
    parsed_real = loop_supervisor.parse_hermes_stream_json(real_stream)
    assert parsed_real["session_id"] == "sess_real_01"
    assert parsed_real["input_tokens"] == 120
    assert parsed_real["output_tokens"] == 45
    assert parsed_real["total_tokens"] == 165
    assert parsed_real["final_text"] == "Applied real fix"

    # Legacy usage/content schema fallback
    legacy_stream = "\n".join(
        [
            json.dumps({"type": "init", "session_id": "sess_abc"}),
            json.dumps({"type": "assistant", "content": "Applied fix", "usage": {"input_tokens": 120, "output_tokens": 45}}),
            json.dumps({"type": "result", "usage": {"input_tokens": 30, "output_tokens": 15}}),
        ]
    )
    parsed = loop_supervisor.parse_hermes_stream_json(legacy_stream)
    assert parsed["session_id"] == "sess_abc"
    assert parsed["input_tokens"] == 150
    assert parsed["output_tokens"] == 60
    assert parsed["total_tokens"] == 210
    assert parsed["final_text"] == "Applied fix"

    # Dry-run command must NOT include unsupported `--run-budget` alongside `--format stream-json`
    dry_cmd = loop_supervisor.invoke_hermes_worker(
        prompt_text="Fix TRUE_FALSE weak archetype",
        work_dir=tmp_path,
        dry_run=True,
    )
    assert dry_cmd["success"] is True
    assert "--run-budget" not in dry_cmd["command"]
    assert "--format" in dry_cmd["command"] and "stream-json" in dry_cmd["command"]

    state_file = tmp_path / "loop_state.json"
    state_file.write_text(
        json.dumps({"cycle": 2, "consecutive_failures": 2, "last_error": "Kaggle timeout"}),
        encoding="utf-8",
    )
    res_cb = loop_supervisor.run_autonomous_loop(
        max_cycles=1,
        dry_run=True,
        skip_hermes=True,
        update_progress=False,
        state_path=state_file,
    )
    assert res_cb["status"] == "CIRCUIT_BREAKER_TRIPPED"

    # Verify headless Hermes worker profile excludes 10-role-quan-su.md and uses Karpathy + Default-FAIL rules
    worker_dir = Path.home() / ".hermes" / "profiles" / "worker"
    soul = worker_dir / "SOUL.md"
    cfg = worker_dir / "config.yaml"
    assert soul.exists() and cfg.exists()
    soul_text = soul.read_text(encoding="utf-8")
    assert "QUÂN SƯ" not in soul_text.upper() or "10-role-quan-su" not in soul_text
    assert "QUÂN SƯ ĐA CHIẾN LƯỢC" not in soul_text
    assert "BẠN LÀ QUÂN SƯ" not in soul_text.upper()
    assert "KARPATHY" in soul_text.upper()
    assert "DEFAULT-FAIL" in soul_text.upper()
    cfg_text = cfg.read_text(encoding="utf-8")
    assert "combo-worker-code" in cfg_text
    assert "run_budget_seconds" in cfg_text


def test_kaggle_3b_bundle_and_staging_isolation(tmp_path):
    from academic_governance.scripts.autonomous_loop import kaggle_runner

    bundle_3b = kaggle_runner.prepare_kaggle_kernel_bundle(
        kernel_dir=tmp_path / "k3b",
        kaggle_username="tester",
        model_tag="3b",
    )
    script_3b = (bundle_3b / "train_qwen7b_kaggle.py").read_text(encoding="utf-8")
    assert 'os.environ.get("VIETLAW_MODEL_TAG", "3b")' in script_3b
    assert "Qwen/Qwen2.5-3B-Instruct" in script_3b

    conv_script = PROJECT_ROOT / "academic_governance" / "scripts" / "convert_lora_local.py"
    assert "--output" in conv_script.read_text(encoding="utf-8")
    runner_text = (PROJECT_ROOT / "academic_governance" / "scripts" / "autonomous_loop" / "kaggle_runner.py").read_text(
        encoding="utf-8"
    )
    assert '"--output"' in runner_text


def test_cli_evaluator_accepts_statutory_solver_true_false_and_vppl():
    from academic_governance.scripts.autonomous_loop import cli_evaluator
    from engine.app.services.solvers.statutory_solver import statutory_solver

    tf_ans_sai = statutory_solver.solve_true_false(
        "Nhận định sau đây đúng hay sai: Thời hiệu truy cứu trách nhiệm hình sự đối với mọi tội phạm là 5 năm."
    )
    res_tf = cli_evaluator.score_single_response(
        {"sample_id": "TF_1", "archetype": "TRUE_FALSE", "expected_conclusion": "SAI", "required_keywords": ["điều", "bộ luật hình sự"]},
        {
            "answer": tf_ans_sai,
            "telemetry": {"guardrail": {"status": "PASSED", "precision": 1.0}},
        },
    )
    assert res_tf["passed"] is True, res_tf

    vppl_ans = statutory_solver.solve_vppl_situation(
        "A biết rõ hành vi trộm cắp tài sản là vi phạm pháp luật nhưng vẫn cố ý thực hiện để chiếm đoạt tài sản. Hãy phân tích các yếu tố cấu thành vi phạm pháp luật."
    )
    res_vppl = cli_evaluator.score_single_response(
        {"sample_id": "VPPL_1", "archetype": "SITUATION_VPPL", "required_keywords": ["chủ thể", "khách thể"]},
        {
            "answer": vppl_ans,
            "telemetry": {"guardrail": {"status": "PASSED", "precision": 1.0}},
        },
    )
    assert res_vppl["passed"] is True, res_vppl


def test_model_registry_guardrail_and_math_override_telemetry_and_messages_fallback(monkeypatch):
    import asyncio
    from engine.app.services.model_registry import model_registry

    async def mock_healthy():
        return True

    monkeypatch.setattr(model_registry, "is_server_healthy", mock_healthy)

    # 1. generate_response() with messages fallback & guardrail overwrite must report Fallback (not GGUF llama-server)
    class FakePostResp:
        status_code = 200

        def json(self):
            return {
                "choices": [
                    {
                        "message": {
                            "content": "Theo Điều 9999 Bộ luật Hình sự 2015 giả định hoàn toàn không tồn tại trong corpus pháp luật, mức phạt là 999 năm tù."
                        }
                    }
                ]
            }

    class FakeStreamResp:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def aiter_lines(self):
            yield "data: " + json.dumps({"choices": [{"delta": {"content": "Mô hình trả lời sơ bộ dài hơn năm mươi ký tự nhưng bỏ qua phép tính di sản."}}]})
            yield "data: [DONE]"

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *args, **kwargs):
            return FakePostResp()

        def stream(self, *args, **kwargs):
            return FakeStreamResp()

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    out = asyncio.run(
        model_registry.generate_response(
            query="",
            session_id="test_guardrail_session",
            messages=[
                {"role": "user", "content": "Nhắc lại khái niệm pháp luật."},
                {"role": "user", "content": "Theo Điều 9999 Bộ luật Hình sự 2015 giả định, nhận định này đúng hay sai?"},
            ],
            model_type="3b",
        )
    )
    assert out["telemetry"]["is_server_online"] is True
    assert out["telemetry"]["raw_llm_used"] is True
    assert out["telemetry"]["guardrail_overwritten"] is True
    assert out["telemetry"]["fallback_reason"] in ("tier4_non_destructive_patch", "tier4_self_repaired")
    assert "CHƯA XÁC THỰC TRONG CSDL" in out["answer"]
    assert "GGUF llama-server" in out["telemetry"]["model_source"]

    # 2. stream_chat() INHERIT_MATH Tầng 4 phải giữ văn bản LLM nhưng gắn khối đính chính số học AST
    async def collect_stream():
        events = []
        async for ev_line in model_registry.stream_chat(
            query="",
            session_id="test_stream_math_session",
            messages=[
                {
                    "role": "user",
                    "content": "Ông A mất để lại di sản 900 triệu đồng không có di chúc. Vợ là bà B và 2 con C, D còn sống. Hãy chia thừa kế theo pháp luật.",
                }
            ],
            model_type="3b",
        ):
            if ev_line.startswith("data: ") and "[DONE]" not in ev_line:
                events.append(json.loads(ev_line[6:]))
        return events

    stream_events = asyncio.run(collect_stream())
    tel = [e["data"] for e in stream_events if e.get("type") == "telemetry"][-1]
    assert tel["raw_llm_used"] is True
    assert tel["guardrail_overwritten"] is True
    assert tel["fallback_reason"] == "tier4_non_destructive_patch"
    assert "HIỆU CHỈNH TẤT ĐỊNH TẦNG 4" in tel["postprocessed_answer"]
    assert "300,000,000" in tel["postprocessed_answer"] or "300.000.000" in tel["postprocessed_answer"]
    assert "Mô hình trả lời sơ bộ dài hơn năm mươi ký tự" in tel["postprocessed_answer"]
    assert "GGUF llama-server" in tel["model_source"]


def test_daemon_manager_restarts_when_active_lora_differs(monkeypatch):
    from engine.app.services.daemon_manager import daemon_manager

    saved_mode = daemon_manager.active_model_type
    saved_lora = daemon_manager.active_lora_path
    saved_proc = daemon_manager.process
    calls = []

    monkeypatch.setattr(
        daemon_manager,
        "get_model_spec",
        lambda m: {"mode": "lora", "is_ready": True, "base_gguf": "b.gguf", "lora_path": "prod_lora.gguf"},
    )
    monkeypatch.setattr(daemon_manager, "is_healthy_sync", lambda: True)
    monkeypatch.setattr(daemon_manager, "stop_daemon", lambda **kwargs: None)
    monkeypatch.setattr(
        daemon_manager,
        "start_daemon",
        lambda *args, **kwargs: calls.append(kwargs) or True,
    )
    try:
        daemon_manager.active_model_type = "3b"
        daemon_manager.active_lora_path = "staging/candidate_vietlaw_lora_3b.gguf"
        daemon_manager.process = object()
        ok = daemon_manager.switch_model("3b", force_restart=False)
        assert ok is True
        assert len(calls) == 1
        assert calls[0]["force_restart"] is True
    finally:
        daemon_manager.active_model_type = saved_mode
        daemon_manager.active_lora_path = saved_lora
        daemon_manager.process = saved_proc


def test_template_loop_supervisor_hermes_flags_and_schema(tmp_path):
    import importlib.util

    tpl_path = Path(r"D:\Working-kit\templates\autonomous-finetune-loop\loop_supervisor.py")
    tpl_dir = str(tpl_path.parent)
    sys.path.insert(0, tpl_dir)
    try:
        spec = importlib.util.spec_from_file_location("tpl_loop_supervisor", str(tpl_path))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        if tpl_dir in sys.path:
            sys.path.remove(tpl_dir)

    stream = "\n".join(
        [
            json.dumps({"type": "system", "session_id": "s_tpl"}),
            json.dumps({"type": "result", "text": "Done", "tokens": {"input": 50, "output": 20, "total": 70}}),
        ]
    )
    parsed = mod.parse_hermes_stream_json(stream)
    assert parsed["total_tokens"] == 70
    assert parsed["final_text"] == "Done"
    assert "--run-budget" not in tpl_path.read_text(encoding="utf-8")
