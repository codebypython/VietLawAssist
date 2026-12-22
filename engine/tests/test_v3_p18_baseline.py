from collections import Counter
import asyncio
import json
import os
import subprocess
import sys
from time import time
from types import SimpleNamespace

import pytest

from research.v3.unified import p18_baseline as runner


def dataset(path, replacements=None):
    rows = [
        {
            "id": f"dev-{i:02d}",
            "family_id": f"family-{i:02d}",
            "mode": runner.MODES[i // 10],
            "question": f"Câu mẫu phát triển {i}",
            "gold": "Gold is private",
            "required_sources": ["Secret references"],
            "rubric": ["Secret rubric"],
        }
        for i in range(80)
    ]
    for index, patch in (replacements or {}).items():
        rows[index].update(patch)
    data = "\n".join(json.dumps(row) for row in rows).encode()
    path.write_bytes(data)
    return runner.digest(data)


def test_only_questions_and_opaque_ids_are_dispatched(tmp_path):
    path = tmp_path / "d80.jsonl"
    rows = runner.read_d80(path, dataset(path))
    public = [row.dispatch() for row in rows]
    assert len(public) == 80
    assert Counter(row.mode for row in rows) == {mode: 10 for mode in runner.MODES}
    assert all(set(row) == {"id", "question"} for row in public)
    assert "Gold" not in json.dumps(public) and "Secret" not in json.dumps(public)
    with pytest.raises(ValueError, match="hash"):
        runner.read_d80(path, "0" * 64)


@pytest.mark.parametrize("replacement,pattern", [
    ({"family_id": "family-00"}, "distinct"),
    ({"mode": "FREE_CHAT"}, "ten families"),
    ({"question": "\n "}, "question"),
    ({"split": "T80"}, "development"),
])
def test_requires_independent_development_families(tmp_path, replacement, pattern):
    path = tmp_path / "d80.jsonl"
    pin = dataset(path, {1: replacement})
    with pytest.raises(ValueError, match=pattern):
        runner.read_d80(path, pin)


def test_sse_success_requires_final_answer_and_receipt():
    raw = (b'data: {"type":"answer","content":"Answer"}\n'
           b'data: {"type":"provenance","data":{"verified_parts":{"source_ids":["source1"]}}}\n'
           b'data: {"type":"telemetry","data":{"mode":"FREE_CHAT","outcome":"answer"}}\n'
           b'data: [DONE]\n')
    assert runner.result(200, raw)["status"] == "complete"
    assert runner.result(200, raw)["source_ids"] == ["source1"]
    assert runner.result(200, raw.removesuffix(b"data: [DONE]\n"))["status"] == "stream_error"
    assert runner.result(200, raw.replace(b'{"type":"answer"', b'{"type":"error"'))["status"] == "stream_error"
    assert runner.result(429, b'<html>')["status"] == "rate_limited"
    assert runner.result(500, b'')["status"] == "http_error"


def test_report_accounts_for_missing_and_excludes_fixture_from_acceptance(tmp_path):
    path = tmp_path / "d80.jsonl"
    rows = runner.read_d80(path, dataset(path))
    report = runner.summarize(rows, [{
        "id": rows[0].id, "mode": rows[0].mode, "status": "complete",
        "outcome": "answer", "model_attempted": True, "rpc_calls": 1, "history_saved": True,
        "elapsed_ms": 10, "answer_source": "llm",
    }], fixture=True)
    assert report["expected_cases"] == 80 and report["missing_cases"] == 79
    assert report["model_attempted"] == 1
    assert report["routing_macro_f1"] == pytest.approx((2 / 11) / 8)
    assert not report["acceptance_evidence"]
    assert not report["real_model_rpc_observed"]
    assert not report["legal_quality_scored"]



def test_judge_transport_projects_only_delivered_observations():
    grade = runner.judge_prediction({
        "id": "abc", "answer": "a\u0301", "mode": "FREE_CHAT",
        "answer_source": "scope_abstain", "source_ids": ["law_A"],
        "outcome": "abstain", "total_ms": 25,
    })
    assert grade["answer"] == "\u00e1"
    assert grade["action"] == "refuse"
    assert grade["citations"] == ["law_A"]
    assert "total_ms" not in grade
    assert runner.judge_prediction({"id": "failed", "answer": None})["answer"] == ""


def test_research_binding_pins_worker_and_rejects_production(tmp_path, monkeypatch):
    pin = "a" * 64
    revision = "b" * 40
    monkeypatch.setattr(runner, "git_blob", lambda *a: b"pinned source")
    monkeypatch.setattr(runner, "worker_profile", lambda _: {"source_sha256": pin, "revision": revision})
    binding = {"profile": runner.RESEARCH_WORKSPACE, "environment": runner.RESEARCH_ENVIRONMENT, "app": "vietlaw-p18-research-run",
               "class_id": "cs-01234567890", "deployment_version": 1, "worker_source_sha256": pin,
               "model_revision": revision, "expires_at_unix": int(time()) + 3600, "remaining_seconds": 1800}
    path = tmp_path / "binding.json"
    path.write_text(json.dumps(binding), encoding="utf-8")
    assert runner.live_binding(path) == binding
    path.write_text(json.dumps({**binding, "model_revision": "c" * 40}), encoding="utf-8")
    with pytest.raises(ValueError, match="model revision"):
        runner.live_binding(path)
    path.write_text(json.dumps({**binding, "app": "vietlaw-pilot-1213"}), encoding="utf-8")
    with pytest.raises(ValueError, match="dedicated"):
        runner.live_binding(path)


def test_modal_resolves_a_version_before_creating_the_worker(monkeypatch):
    seen = []
    worker = object()

    class RemoteClass:
        object_id = "cs-01234567890"

        async def verify(self):
            seen.append("hydrated")

        @property
        def hydrate(self):
            return SimpleNamespace(aio=self.verify)

        def __call__(self):
            assert seen[-1] == "hydrated"
            return worker

    def from_name(*args, **kwargs):
        seen.append((args, kwargs))
        return RemoteClass()

    monkeypatch.setenv("MODAL_PROFILE", "testing")
    async def hydrate_workspace():
        return None

    workspace = SimpleNamespace(name=runner.RESEARCH_WORKSPACE, hydrate=SimpleNamespace(aio=hydrate_workspace))
    monkeypatch.setitem(sys.modules, "modal", SimpleNamespace(
        Cls=SimpleNamespace(from_name=from_name), Workspace=SimpleNamespace(from_context=lambda: workspace)))
    binding = {"profile": runner.RESEARCH_WORKSPACE, "environment": runner.RESEARCH_ENVIRONMENT, "app": "a",
               "class_id": RemoteClass.object_id, "deployment_version": 4}
    assert asyncio.run(runner.modal_worker(binding)) is worker
    assert seen[0] == (("a", "VietLawInferenceWorker"), {"environment_name": runner.RESEARCH_ENVIRONMENT, "version": 4})
    with pytest.raises(RuntimeError, match="class does not match"):
        asyncio.run(runner.modal_worker({**binding, "class_id": "cs-wrong"}))
    workspace.name = "unrelated-workspace"
    with pytest.raises(RuntimeError, match="credentials do not resolve"):
        asyncio.run(runner.modal_worker(binding))


@pytest.mark.skipif(not os.environ.get("VLA_P18_PACKAGE"), reason="requires local v18 bundle")
def test_pinned_webroot_smoke(tmp_path):
    output = tmp_path / "p18-smoke"
    call = subprocess.run(
        [sys.executable, "-B", "-m", "research.v3.unified.p18_baseline",
         "--package", os.environ["VLA_P18_PACKAGE"], "--output", str(output)],
        capture_output=True, timeout=120,
    )
    assert call.returncode == 0, call.stderr.decode(errors="replace")
    report = json.loads((output / "report.json").read_bytes())
    assert report["bundle_files_verified"] == 309 and report["accounts_created"] == 10
    assert report["status_counts"] == {"complete": 4}
    assert report["history_saved"] == 4 and report["account_isolation_verified"]
    assert report["model_attempted"] >= 1
    assert not report["acceptance_evidence"]

    judge_rows = [json.loads(line) for line in (output / "judge-predictions.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(judge_rows) == 4 and all(row["answer"] for row in judge_rows)
    assert any(row["citations"] == ["BLDS2015_D385"] for row in judge_rows)
