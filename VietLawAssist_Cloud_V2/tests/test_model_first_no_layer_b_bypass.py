"""Integration tests for Mốc 2: Model-First config, no Layer B bypass, and why_true_false context."""
from __future__ import annotations

import os
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings


def test_model_first_config_defaults(monkeypatch):
    monkeypatch.delenv("VIETLAW_MODEL_FIRST", raising=False)
    monkeypatch.delenv("VIETLAW_LEGACY_EVIDENCE_RULES", raising=False)
    cfg_default = CloudV2Settings()
    assert cfg_default.model_first is False
    assert cfg_default.legacy_evidence_rules is True

    monkeypatch.setenv("VIETLAW_MODEL_FIRST", "1")
    cfg_mf = CloudV2Settings()
    assert cfg_mf.model_first is True
    assert cfg_mf.legacy_evidence_rules is False
    assert cfg_mf.hybrid_symbolic_parser is True


def test_model_first_abstain_gate_and_why_true_false(monkeypatch):
    monkeypatch.setenv("VIETLAW_LOAD_NEURAL_MODELS", "0")
    monkeypatch.setenv("VIETLAW_V3_ENABLED", "0")
    monkeypatch.setenv("VIETLAW_MODEL_FIRST", "1")
    monkeypatch.setenv("VLLM_BASE_URL", "http://127.0.0.1:59999/v1")

    app = create_app()
    with TestClient(app) as client:
        # 1. Out-of-corpus law still triggers Chốt chặn 3 (Abstain Gate)
        resp_abstain = client.post(
            "/api/v1/chat",
            json={
                "query": "Theo Luật Doanh nghiệp 2020, công ty TNHH hai thành viên trở lên có tối đa bao nhiêu thành viên?",
                "archetype_mode": "AUTO",
                "stream": False,
            },
        )
        assert resp_abstain.status_code == 200
        assert "Chưa" in resp_abstain.text or "TỪ CHỐI" in resp_abstain.text or "Luật Doanh nghiệp" in resp_abstain.text

        # 2. Seed a TRUE_FALSE session turn and ask follow-up why_true_false
        sid = "mf-test-why-tf"
        app.state.session_store.append_turn(
            sid,
            "user",
            "Nhận định sau đúng hay sai: Mọi giao dịch dân sự do người chưa đủ 18 tuổi xác lập đều đương nhiên vô hiệu.",
            mode="TRUE_FALSE",
        )
        app.state.session_store.append_turn(
            sid,
            "assistant",
            "**SAI.** Theo Điều 21 và Điều 125 BLDS 2015, giao dịch phục vụ nhu cầu sinh hoạt hàng ngày hoặc chỉ làm phát sinh quyền không bị vô hiệu.",
            mode="TRUE_FALSE",
        )
        resp_why = client.post(
            "/api/v1/chat",
            json={
                "query": "Tại sao kết luận này đúng hoặc sai?",
                "archetype_mode": "AUTO",
                "session_id": sid,
                "follow_up_mode": "why_true_false",
                "stream": False,
            },
        )
        assert resp_why.status_code == 200
        # Offline fallback message should reflect the prior context rather than 'chưa có ngữ cảnh'
        assert "Chưa có ngữ cảnh" not in resp_why.text

        # 3. Client-side req.messages fallback when server session_store is empty
        resp_why_client = client.post(
            "/api/v1/chat",
            json={
                "query": "Tại sao kết luận này đúng hoặc sai?",
                "archetype_mode": "AUTO",
                "session_id": "ephemeral-missing-session",
                "follow_up_mode": "why_true_false",
                "messages": [
                    {"role": "user", "content": "Nhận định: Mọi hành vi trái pháp luật đều là vi phạm pháp luật."},
                    {"role": "assistant", "content": "SAI. Cần đủ 4 dấu hiệu mới cấu thành vi phạm pháp luật."},
                ],
                "stream": False,
            },
        )
        assert resp_why_client.status_code == 200
        assert "Chưa có ngữ cảnh" not in resp_why_client.text


def test_modal_v32_prod_dry_run():
    import json
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    proc = subprocess.run(
        [sys.executable, str(root / "VietLawAssist_Cloud_V2" / "deploy" / "modal_v32_prod.py"), "--dry-run"],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert payload["hf_cache"] == "/vol/hf_cache"
    assert "4/min" in payload["rate_limit"]
