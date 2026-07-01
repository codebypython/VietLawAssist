"""Tests for Cloud V2 deploy packaging (Docker, Compose, Kaggle Notebook, Runbooks)."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

_CLOUD_V2_ROOT = Path(__file__).resolve().parent.parent
_DEPLOY_DIR = _CLOUD_V2_ROOT / "deploy"
_EVAL_DIR = _CLOUD_V2_ROOT / "eval"

_FORBIDDEN_EMOJIS = ("🚀", "🔥", "💡", "👑", "⚔️", "🎭", "🔧", "🧠", "🥇", "🥈", "🥉")


def test_docker_compose_valid_yaml_pinned_tags_and_profiles() -> None:
    compose_path = _DEPLOY_DIR / "docker-compose.yml"
    raw = compose_path.read_text(encoding="utf-8")
    assert ":latest" not in raw, "docker-compose.yml must never use :latest tags"

    data = yaml.safe_load(raw)
    services = data["services"]
    assert "api" in services
    assert "vllm" in services
    assert "llamacpp" in services

    assert "runpod-vllm" in services["vllm"]["profiles"]
    assert "8000:8000" in services["vllm"]["ports"]
    vllm_cmd = " ".join(str(x) for x in services["vllm"]["command"])
    assert "--quantization" in vllm_cmd and "awq" in vllm_cmd
    assert "--enable-prefix-caching" in vllm_cmd

    assert "kaggle-llamacpp" in services["llamacpp"]["profiles"]
    assert "8000:8000" in services["llamacpp"]["ports"]

    api_vols = services["api"]["volumes"]
    assert any("vietlaw_v2.db:/data/corpus/vietlaw_v2.db:ro" in v for v in api_vols)
    assert any("sessions_data:/data/sessions" in v for v in api_vols)


def test_dockerfile_multistage_pinned_and_single_worker() -> None:
    df = (_DEPLOY_DIR / "Dockerfile").read_text(encoding="utf-8")
    assert ":latest" not in df
    assert "AS frontend-builder" in df
    assert "AS backend-runtime" in df
    assert "--workers" in df and '"1"' in df


def test_kaggle_notebook_valid_nbformat_4() -> None:
    nb_path = _DEPLOY_DIR / "kaggle_llamacpp_tunnel.ipynb"
    nb = json.loads(nb_path.read_text(encoding="utf-8"))
    assert nb["nbformat"] == 4
    assert len(nb["cells"]) >= 5
    joined = "\n".join("".join(c.get("source", [])) for c in nb["cells"])
    assert "CUDA_VISIBLE_DEVICES" in joined
    assert "cloudflared" in joined
    assert "llama-server" in joined
    assert "llama.cpp/.git" in joined
    assert "CUDA_cuda_driver_LIBRARY" in joined
    assert "libcuda.so" in joined
    assert "ldconfig -p" in joined
    assert "find -L" in joined
    assert "CMAKE_CUDA_ARCHITECTURES=75" in joined


def test_runbooks_and_phase3_files_have_zero_forbidden_emojis() -> None:
    targets = [
        _DEPLOY_DIR / "RUNPOD_RUNBOOK.md",
        _DEPLOY_DIR / "kaggle_llamacpp_tunnel.py",
        _EVAL_DIR / "PHASE_3B_MANUAL_GUIDE.md",
        _EVAL_DIR / "freeze_holdout.py",
        _EVAL_DIR / "run_ablation.py",
        _EVAL_DIR / "external_judge.py",
        _EVAL_DIR / "export_judge_batches.py",
        _EVAL_DIR / "import_judge_scores.py",
    ]
    for path in targets:
        text = path.read_text(encoding="utf-8")
        for emo in _FORBIDDEN_EMOJIS:
            assert emo not in text, f"Forbidden decorative emoji {emo!r} found in {path.name}"

    runbook = (_DEPLOY_DIR / "RUNPOD_RUNBOOK.md").read_text(encoding="utf-8")
    assert "Stop = $0" in runbook or "$0.00/giờ" in runbook
    assert "Failover < 5 Phút" in runbook

    guide = (_EVAL_DIR / "PHASE_3B_MANUAL_GUIDE.md").read_text(encoding="utf-8")
    for required in (
        "freeze_holdout",
        "holdout_v2.sha256",
        "kaggle_llamacpp_tunnel.ipynb",
        "run_ablation",
        "export_judge_batches",
        "import_judge_scores",
    ):
        assert required in guide
