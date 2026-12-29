from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.ops_routes import register_ops_routes
from VietLawAssist_Cloud_V2.backend.ops_store import OpsStore


class _FakeLLM:
    async def check_ready(self) -> Dict[str, Any]:
        return {"ready": True, "model": "fake-awq", "served_models": ["fake-awq"], "detail": "ok"}


def _build_app(tmp_path: Path):
    repo_root = Path(__file__).resolve().parents[2]
    corpus_db = repo_root / "runtime_data" / "vietlaw_v2.db"
    if not corpus_db.exists():
        pytest.skip("vietlaw_v2.db not present")
    settings = CloudV2Settings(
        vllm_model="fake-awq",
        model_first=True,
        legacy_evidence_rules=False,
        hybrid_symbolic_parser=True,
        v3_enabled=False,
        load_neural_models=False,
        corpus_db_path=corpus_db,
        sessions_db_path=tmp_path / "sessions.db",
        dense_index_dir=repo_root / "runtime_data" / "indices",
        frontend_dist_dir=tmp_path / "no_dist",
    )
    app = create_app(settings=settings, llm_client=_FakeLLM())
    app.state.allowed_origins = ("http://testserver",)
    ops = OpsStore({}, {}, {}, admin_secret="super_secret_admin_123")
    register_ops_routes(app, ops)
    return app, ops


def test_admin_feedback_summary_and_dashboard_benchmark(tmp_path: Path) -> None:
    app, ops = _build_app(tmp_path)
    with TestClient(app, base_url="http://testserver") as client:
        hdr = {"Origin": "http://testserver"}

        # Unauthenticated portal access -> 401
        assert client.get("/api/v1/admin/feedback-summary").status_code == 401

        # Seed a reviewer user & record a feedback entry in session_store
        ops.register_user("reviewer_demo", "ReviewPass1!", ip="127.0.0.1")
        ops.set_user_role("reviewer_demo", "reviewer", actor="super_admin")
        app.state.session_store.insert_feedback(
            session_id="sess_fb_1",
            turn_id=None,
            query="Chia thừa kế?",
            mode="CIVIL_INHERIT",
            rating=1,
            correction_note="Rất hữu ích",
        )

        # Login as reviewer -> 200 on feedback-summary & dashboard with benchmark
        r_login = client.post(
            "/api/v1/admin/login",
            json={"username": "reviewer_demo", "password": "ReviewPass1!"},
            headers=hdr,
        )
        assert r_login.status_code == 200

        r_fb = client.get("/api/v1/admin/feedback-summary")
        assert r_fb.status_code == 200
        fb = r_fb.json()["feedback_summary"]
        assert fb["total"] == 1
        assert fb["positive"] == 1
        assert fb["negative"] == 0

        r_dash = client.get("/api/v1/admin/dashboard")
        assert r_dash.status_code == 200
        dash = r_dash.json()
        assert dash["feedback_summary"]["positive"] == 1
        assert dash["benchmark"]["14b"]["qa50_mean"] == 9.44
        assert dash["benchmark"]["14b"]["hallucinations"] == 0
        assert dash["benchmark"]["retrieval"]["hit_at_5_pct"] == 99.26

        # Also verify super_admin login works
        super_client = TestClient(app, base_url="http://testserver")
        assert super_client.post(
            "/api/v1/admin/login",
            json={"password": "super_secret_admin_123"},
            headers=hdr,
        ).status_code == 200
        r_sa = super_client.get("/api/v1/admin/feedback-summary")
        assert r_sa.status_code == 200
        assert r_sa.json()["feedback_summary"]["total"] == 1
