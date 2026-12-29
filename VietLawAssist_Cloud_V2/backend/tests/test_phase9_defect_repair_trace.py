from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.ops_routes import register_ops_routes
from VietLawAssist_Cloud_V2.backend.ops_store import OpsStore
from VietLawAssist_Cloud_V2.backend.pipeline_trace import run_pipeline_trace


class _SequenceLLM:
    def __init__(self, responses: List[Any]) -> None:
        self._responses = list(responses)
        self.calls = 0

    def chat_sync(self, messages: List[Dict[str, str]], **kwargs: Any) -> str:
        idx = min(self.calls, len(self._responses) - 1)
        self.calls += 1
        item = self._responses[idx]
        if isinstance(item, Exception):
            raise item
        return str(item)


def _build_trace_app(tmp_path: Path, llm: Any):
    repo_root = Path(__file__).resolve().parents[2]
    corpus_db = repo_root / "runtime_data" / "vietlaw_v2.db"
    if not corpus_db.exists():
        pytest.skip("vietlaw_v2.db not present")
    settings = CloudV2Settings(
        vllm_model="fake-awq",
        model_first=True,
        legacy_evidence_rules=False,
        hybrid_symbolic_parser=True,
        inheritance_follow_up=True,
        v3_enabled=False,
        load_neural_models=False,
        corpus_db_path=corpus_db,
        sessions_db_path=tmp_path / "sessions.db",
        dense_index_dir=repo_root / "runtime_data" / "indices",
        frontend_dist_dir=tmp_path / "no_dist",
    )
    app = create_app(settings=settings, llm_client=llm)
    ops = OpsStore({}, {}, {}, admin_secret="super_secret_admin_123")
    register_ops_routes(app, ops)
    return app


def _step(branch: Dict[str, Any], step_id: str) -> Dict[str, Any]:
    return next(s for s in branch["steps"] if s["id"] == step_id)


def _run_blocking(fn: Any, *args: Any, **kwargs: Any):
    async def _inner():
        return fn(*args, **kwargs)

    return _inner()


def test_phase9_cjk_leak_llm_repair_and_clean_postcheck(tmp_path: Path) -> None:
    bad_draft = (
        "SAI. Theo quy định về vi phạm pháp luật thì hành vi trái pháp luật chưa chắc là vi phạm pháp luật, "
        "cần xem xét thêm lỗi và năng lực trách nhiệm pháp lý của chủ thể 法律责任 trong mọi trường hợp cụ thể."
    )
    clean_repair = (
        "SAI. Không phải mọi hành vi trái pháp luật đều là vi phạm pháp luật. "
        "Theo Điều 8 Bộ luật Hình sự 2015 và giáo trình Lý luận chung về Nhà nước và Pháp luật, để một hành vi trái pháp luật bị coi là vi phạm pháp luật "
        "thì chủ thể thực hiện hành vi đó phải có năng lực trách nhiệm pháp lý và có yếu tố lỗi (cố ý hoặc vô ý)."
    )
    app = _build_trace_app(tmp_path, _SequenceLLM([bad_draft, clean_repair]))
    with TestClient(app):
        res = asyncio.run(
            run_pipeline_trace(
                app,
                query="Nhận định Đúng hay Sai: Mọi hành vi trái pháp luật đều là vi phạm pháp luật.",
                archetype_mode="TRUE_FALSE",
                model_keys=["vietlaw-7b"],
                run_blocking=_run_blocking,
            )
        )
    s6 = _step(res["results"][0], "guardrail_repair")
    assert s6["status"] == "warning"
    assert any(i["category"] == "cjk_leak" for i in s6["detected_issues"])
    cjk_issue = next(i for i in s6["detected_issues"] if i["category"] == "cjk_leak")
    assert "法律责任" in cjk_issue["evidence_snippet"]
    assert s6["repair_actions"][0]["stage"] == "llm_self_repair"
    assert s6["repair_actions"][0]["status"] == "applied"
    assert s6["post_check"]["remaining_count"] == 0
    assert s6["before_after"]["changed"] is True
    assert "法律责任" in s6["before_after"]["before_text"]
    assert "法律责任" not in s6["before_after"]["after_text"]


def test_phase9_llm_repair_error_recorded_and_deterministic_sanitize_cleans(tmp_path: Path) -> None:
    bad_draft = (
        "SAI. Theo Điều 8 Bộ luật Hình sự 2015 và Điều 999 BLHS 2015, "
        "mọi hành vi trái pháp luật đều phải xem xét yếu tố lỗi và năng lực trách nhiệm pháp lý của chủ thể 法律 thực hiện."
    )
    app = _build_trace_app(tmp_path, _SequenceLLM([bad_draft, RuntimeError("LLM timeout 30s")]))
    with TestClient(app):
        res = asyncio.run(
            run_pipeline_trace(
                app,
                query="Nhận định Đúng hay Sai: Mọi hành vi trái pháp luật đều là vi phạm pháp luật.",
                archetype_mode="TRUE_FALSE",
                model_keys=["vietlaw-7b"],
                run_blocking=_run_blocking,
            )
        )
    s6 = _step(res["results"][0], "guardrail_repair")
    assert any(i["category"] == "unverified_citation" for i in s6["detected_issues"])
    assert any(i["category"] == "cjk_leak" for i in s6["detected_issues"])

    llm_act = next(a for a in s6["repair_actions"] if a["stage"] == "llm_self_repair")
    assert llm_act["status"] == "error"
    assert "LLM timeout 30s" in llm_act["detail_vi"]

    san_act = next(a for a in s6["repair_actions"] if a["stage"] == "deterministic_sanitize")
    assert san_act["status"] == "applied"
    assert len(san_act["items_affected"]) >= 1
    assert s6["post_check"]["remaining_count"] == 0
    assert s6["status"] == "warning"


def test_phase9_unresolved_defect_sets_step6_error(tmp_path: Path) -> None:
    # Missing Lý trí & Ý chí in VPPL_ELEMENTS, and LLM repair also misses them
    incomplete = (
        "Hành vi vi phạm pháp luật gồm các yếu tố cấu thành cơ bản là mặt khách quan, "
        "chủ thể và khách thể theo quy định pháp luật hiện hành tại Việt Nam."
    )
    app = _build_trace_app(tmp_path, _SequenceLLM([incomplete, incomplete]))
    with TestClient(app):
        res = asyncio.run(
            run_pipeline_trace(
                app,
                query="Phân tích cấu thành vi phạm pháp luật (VPPL).",
                archetype_mode="VPPL_ELEMENTS",
                model_keys=["vietlaw-7b"],
                run_blocking=_run_blocking,
            )
        )
    s6 = _step(res["results"][0], "guardrail_repair")
    assert s6["status"] == "error"
    assert s6["post_check"]["remaining_count"] >= 1
    assert len(s6["post_check"]["remaining_issues"]) >= 1


def test_phase9_clean_draft_has_zero_issues(tmp_path: Path) -> None:
    clean = (
        "SAI. Không phải mọi hành vi trái pháp luật đều là vi phạm pháp luật. "
        "Theo Điều 8 Bộ luật Hình sự 2015 và lý luận chung về pháp luật, vi phạm pháp luật đòi hỏi hành vi trái pháp luật "
        "phải do chủ thể có năng lực trách nhiệm pháp lý thực hiện và có lỗi."
    )
    app = _build_trace_app(tmp_path, _SequenceLLM([clean]))
    with TestClient(app):
        res = asyncio.run(
            run_pipeline_trace(
                app,
                query="Nhận định Đúng hay Sai: Mọi hành vi trái pháp luật đều là vi phạm pháp luật.",
                archetype_mode="TRUE_FALSE",
                model_keys=["vietlaw-7b"],
                run_blocking=_run_blocking,
            )
        )
    s6 = _step(res["results"][0], "guardrail_repair")
    assert s6["status"] == "ok"
    assert s6["detected_issues"] == []
    assert s6["post_check"]["remaining_count"] == 0
    assert s6["before_after"] is None


def test_phase9_step3_abstain_or_missing_citations_populates_detected_issues(tmp_path: Path) -> None:
    app = _build_trace_app(tmp_path, _SequenceLLM(["Không liên quan."]))
    with TestClient(app):
        res = asyncio.run(
            run_pipeline_trace(
                app,
                query="Phân tích Điều 5 Luật Thuế giá trị gia tăng 2024 và Điều 99999 BLDS 2015.",
                archetype_mode="AUTO",
                model_keys=["vietlaw-7b"],
                run_blocking=_run_blocking,
            )
        )
    s3 = _step(res["results"][0], "rerank_abstain")
    assert s3["status"] == "warning"
    assert len(s3["detected_issues"]) >= 1
