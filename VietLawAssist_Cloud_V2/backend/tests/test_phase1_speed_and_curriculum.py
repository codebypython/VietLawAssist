from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.ops_routes import register_ops_routes
from VietLawAssist_Cloud_V2.backend.ops_store import OpsStore
from VietLawAssist_Cloud_V2.backend.routers.curriculum import remap_dut_chapter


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
    ops_store = OpsStore({}, {}, {}, admin_secret="super_secret_admin_123")
    register_ops_routes(app, ops_store)
    return app, ops_store, corpus_db


def test_curriculum_remap_all_77_chunks_cleanly(tmp_path: Path) -> None:
    app, _, corpus_db = _build_app(tmp_path)
    conn = sqlite3.connect(corpus_db)
    rows = conn.execute("SELECT chunk_id, chapter_number, chapter_title FROM textbook_chunks").fetchall()
    conn.close()
    assert len(rows) == 77

    mapped_chapters = {remap_dut_chapter(r[0], r[1], r[2])[0] for r in rows}
    assert mapped_chapters == set(range(10))

    with TestClient(app) as client:
        r1 = client.get("/api/v1/curriculum/chapters?source=legacy")
        assert r1.status_code == 200
        assert "max-age=300" in r1.headers.get("cache-control", "")
        etag = r1.headers.get("etag")
        assert etag

        data = r1.json()
        assert data["total_chapters"] == 10
        ch3 = next(c for c in data["chapters"] if c["chapter_number"] == 3)
        ch3_ids = {u["chunk_id"] for u in ch3["theory_units"] + ch3["barem_sections"]}
        assert "PR_GT_PLDC_CH3_INHERIT" not in ch3_ids
        assert "PR_GT_PLDC_VPPL_ELEMENTS" not in ch3_ids
        assert "PR_GT_PLDC_CH1_QPPL" in ch3_ids

        r304 = client.get("/api/v1/curriculum/chapters?source=legacy", headers={"If-None-Match": etag})
        assert r304.status_code == 304


def test_corpus_cache_headers_and_adjacent_articles(tmp_path: Path) -> None:
    app, _, _ = _build_app(tmp_path)
    with TestClient(app) as client:
        codes = client.get("/api/v1/corpus/codes")
        assert codes.status_code == 200
        assert "max-age=300" in codes.headers.get("cache-control", "")
        etag = codes.headers.get("etag")
        assert etag
        assert client.get("/api/v1/corpus/codes", headers={"If-None-Match": etag}).status_code == 304

        top_law_code = codes.json()["codes"][0]["law_code"]
        list_resp = client.get(f"/api/v1/corpus/articles?law_code={top_law_code}&limit=5")
        assert list_resp.status_code == 200
        items = list_resp.json()["items"]
        assert len(items) >= 3
        mid_id = items[1]["article_id"]

        art = client.get(f"/api/v1/corpus/articles/{mid_id}")
        assert art.status_code == 200
        art_etag = art.headers.get("etag")
        assert art_etag
        body = art.json()
        assert body["prev_article_id"] is not None
        assert body["next_article_id"] is not None
        assert body["prev_article_number"] < body["article_number"] < body["next_article_number"]
        assert client.get(f"/api/v1/corpus/articles/{mid_id}", headers={"If-None-Match": art_etag}).status_code == 304


def test_search_smart_routing_and_rate_limit_and_health(tmp_path: Path) -> None:
    app, ops_store, _ = _build_app(tmp_path)
    with TestClient(app) as client:
        ready = client.get("/health/ready")
        assert ready.status_code == 200
        rj = ready.json()
        assert rj["corpus_stats"]["articles"] > 0
        assert rj["corpus_stats"]["codes"] > 0
        assert rj["corpus_stats"]["textbook_chunks"] == 77
        assert rj["gpu_workers"] is not None

        # Default: GPU 14B sleeping -> fts_fast
        s_auto = client.post("/api/v1/search", json={"query": "thừa kế theo di chúc", "top_k": 3})
        assert s_auto.status_code == 200
        assert s_auto.json()["search_mode"] == "fts_fast"

        # Explicit neural mode
        s_neural = client.get("/api/v1/search?q=thừa+kế&top_k=3&dense_mode=neural")
        assert s_neural.status_code == 200
        assert s_neural.json()["search_mode"] == "neural_hybrid"

        # Simulate GPU 14B ready -> auto selects neural_hybrid; only 7B ready -> fts_fast
        orig_get_gpu = ops_store.get_gpu_status
        ops_store.get_gpu_status = lambda: {
            "state": "ready",
            "workers": {"14b": {"state": "ready"}, "7b": {"state": "sleeping"}},
        }
        try:
            s_ready = client.post("/api/v1/search", json={"query": "thừa kế", "top_k": 3})
            assert s_ready.status_code == 200
            assert s_ready.json()["search_mode"] == "neural_hybrid"

            ops_store.get_gpu_status = lambda: {
                "state": "ready",
                "workers": {"14b": {"state": "sleeping"}, "7b": {"state": "ready"}},
            }
            s_7b_only = client.post("/api/v1/search", json={"query": "thừa kế", "top_k": 3})
            assert s_7b_only.status_code == 200
            assert s_7b_only.json()["search_mode"] == "fts_fast"
        finally:
            ops_store.get_gpu_status = orig_get_gpu

        # Rate limit: 30/min per IP (already made 3 requests above, so 28th more hits 429)
        hit_429 = False
        for _ in range(30):
            resp = client.get("/api/v1/search?q=hợp+đồng&top_k=1&dense_mode=fast")
            if resp.status_code == 429:
                hit_429 = True
                break
        assert hit_429
