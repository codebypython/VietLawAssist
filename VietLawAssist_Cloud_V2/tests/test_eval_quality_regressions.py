"""Product chat grading, resumption and inheritance comparator regressions."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from VietLawAssist_Cloud_V2.contracts.solver_models import InheritanceCaseState
from VietLawAssist_Cloud_V2.eval.benchmark_chat_quality import run_chat_quality
from VietLawAssist_Cloud_V2.eval.benchmark_slot_json_mode import DEFAULT_DATASET_PATH, _check_inheritance_expected
from VietLawAssist_Cloud_V2.eval.export_judge_batches import export_judge_batches
from VietLawAssist_Cloud_V2.eval.external_judge import load_rubric
from VietLawAssist_Cloud_V2.eval.freeze_holdout import compute_file_sha256
from VietLawAssist_Cloud_V2.eval.import_judge_scores import import_judge_scores
from VietLawAssist_Cloud_V2.eval.run_ablation import MockAblationLLMClient, run_ablation_suite


def _holdout(tmp_path: Path, items: list[dict]) -> tuple[Path, Path]:
    dataset = tmp_path / "holdout.json"
    dataset.write_text(json.dumps({"items": items}), encoding="utf-8")
    sha_path = tmp_path / "holdout.sha256"
    sha_path.write_text(compute_file_sha256(dataset), encoding="utf-8")
    return dataset, sha_path


@pytest.mark.asyncio
async def test_product_chat_uses_auto_and_grades_visible_delivery(tmp_path: Path) -> None:
    scenarios = {
        "final": ({}, "answer", "stop", True),
        "expected_clarification": ({"expect_clarification": True}, "clarification", None, True),
        "unexpected_clarification": ({}, "clarification", None, True),
        "expected_refusal": ({"expect_abstain": True}, "abstain", None, True),
        "bad_refusal": ({}, "abstain", None, True),
        "fallback": ({}, "fallback", "stop", True),
        "truncated": ({}, "answer", "length", True),
        "dropped": ({}, "answer", "stop", False),
        "empty": ({}, "empty", "stop", True),
        "unverified": ({}, "answer", None, True),
        "error": ({}, "error", None, True),
        "http_failure": ({}, "error", None, False),
        "malformed": ({}, "error", None, False),
    }
    cases = [
        {"id": key, "question": key, "mode": "FREE_CHAT", **expectations}
        for key, (expectations, _, _, _) in scenarios.items()
    ]
    dataset, sha_path = _holdout(tmp_path, cases)
    run_dir = tmp_path / "chat"

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health/ready":
            return httpx.Response(200, json={"ready": True, "cloud_llm": {"model": "fixture"}})
        assert request.url.path == "/api/v1/chat"
        body = json.loads(request.content)
        question = body["query"]
        assert body == {"query": question, "archetype_mode": "AUTO", "stream": True}
        if question == "http_failure":
            return httpx.Response(503, text="Private response never appears in output")
        if question == "malformed":
            return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text="data: {\n\n")
        _, outcome, finish_reason, done = scenarios[question]
        events = [
            {"type": "provenance", "data": {
                "mode": "FREE_CHAT",
                "session_id": "private-session-id",
                "corpus_sha256": "test-corpus",
                "statutory_hits": [{"rank": 2, "doc_id": "BLDS2015_D644"}],
                "textbook_hits": [{"rank": 1, "doc_id": "textbook-one"}],
            }},
            {"type": "think", "content": "private-raw-thought"},
            {"type": "answer", "content": "Provisional text"},
            {"type": "answer_replace", "content": "Final visible answer"},
            {"type": "telemetry", "data": {
                "outcome": outcome,
                "finish_reason": finish_reason,
                "answer_source": "llm",
                "raw_llm_used": True,
                "guardrail": {
                    "citations": [{
                        "verified": False,
                        "reason": "OUTSIDE_CONTEXT",
                        "law_code": "BLDS2015",
                        "article_number": 651,
                        "raw_text": "private-draft-text",
                    }] if outcome == "fallback" else [],
                },
            }},
        ]
        if outcome == "error":
            events.insert(0, {"type": "error", "code": "LLM_UNREACHABLE"})
        sse = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            text=sse + ("data: [DONE]\n\n" if done else ""),
        )

    async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(handler)) as client:
        meta = await run_chat_quality(
            client=client, output_dir=run_dir, holdout_path=dataset, sha_path=sha_path, is_mock=True,
        )

    serialized = (run_dir / "outputs.jsonl").read_text(encoding="utf-8")
    rows = {row["id"]: row for row in map(json.loads, serialized.splitlines())}
    assert "private-session-id" not in serialized and "private-raw-thought" not in serialized
    assert "private-draft-text" not in serialized
    assert rows["fallback"]["citation_failures"] == [{
        "law_code": "BLDS2015",
        "article_number": 651,
        "clause_number": None,
        "reason": "OUTSIDE_CONTEXT",
    }]
    assert rows["final"]["answer"] == "Final visible answer"
    assert rows["final"]["retrieved_ids"] == ["textbook-one", "BLDS2015_D644"]
    assert rows["dropped"]["outcome"] == "missing_done"
    assert rows["truncated"]["outcome"] == "truncated"
    assert rows["error"]["error_codes"] == ["LLM_UNREACHABLE"]
    assert rows["empty"]["outcome"] == "empty"
    assert rows["unverified"]["outcome"] == "unverified"
    assert rows["http_failure"]["error_codes"] == ["HTTP_503"]
    assert rows["malformed"]["error_codes"] == ["MALFORMED_SSE"]
    assert meta["operational_pass_count"] == meta["quality_scorable_count"] == 3
    assert meta["total_items"] == len(scenarios)

    manifest = export_judge_batches(run_dir=run_dir)
    assert manifest["total_items"] == len(scenarios)
    assert len(manifest["automatic_zero_ids"]) == len(scenarios) - 3
    assert "unexpected_clarification" not in Path(manifest["batch_files"][0]).read_text(encoding="utf-8")

    reply_dir = tmp_path / "replies"
    reply_dir.mkdir()
    rubric = load_rubric()
    criteria = {criterion["id"]: 0 for criterion in rubric["mode_rubrics"]["FREE_CHAT"]["criteria"]}
    scores = [
        {"id": key, "mode": "FREE_CHAT", "criteria_scores": criteria, "total_score": 0, "error_tags": ["NONE"]}
        for key in ("final", "expected_clarification", "expected_refusal")
    ]
    (reply_dir / "scores.json").write_text(json.dumps({"scores": scores}), encoding="utf-8")
    report = import_judge_scores(run_dir=run_dir, replies_dir=reply_dir)
    assert report["overall"]["total_items"] == len(scenarios)
    assert report["overall"]["automatic_zero_count"] == len(scenarios) - 3


@pytest.mark.asyncio
async def test_ablation_resume_requires_same_run_fingerprint(tmp_path: Path) -> None:
    dataset, sha_path = _holdout(tmp_path, [{"id": "one", "question": "Synthetic probe", "mode": "FREE_CHAT"}])
    args = {
        "config": "C1",
        "output_dir": tmp_path / "run",
        "holdout_path": dataset,
        "sha_path": sha_path,
        "dry_run": True,
    }
    first = await run_ablation_suite(**args)
    output = args["output_dir"] / "outputs.jsonl"
    original = output.read_bytes()
    assert (await run_ablation_suite(**args, resume=True))["run_fingerprint"] == first["run_fingerprint"]
    with pytest.raises(ValueError, match="fingerprint"):
        await run_ablation_suite(**args, resume=True, max_tokens=10)
    with pytest.raises(FileExistsError):
        await run_ablation_suite(**args)
    assert output.read_bytes() == original


@pytest.mark.asyncio
async def test_ablation_excludes_think_only_and_unfinished_streams(tmp_path: Path) -> None:
    class IncompleteClient(MockAblationLLMClient):
        async def stream_chat(self, *, messages, temperature, max_tokens):
            question = messages[-1]["content"]
            if question == "think":
                yield {"type": "delta", "content": "<think>private context</think>"}
                yield {"type": "finish", "finish_reason": "stop", "done": True}
            else:
                yield {"type": "delta", "content": "Unfinished text"}
                yield {"type": "finish", "finish_reason": "length", "done": True}

    cases = [{"id": key, "question": key, "mode": "FREE_CHAT"} for key in ("think", "truncated")]
    dataset, sha_path = _holdout(tmp_path, cases)
    run_dir = tmp_path / "run"
    meta = await run_ablation_suite(
        config="C1", output_dir=run_dir, holdout_path=dataset, sha_path=sha_path, llm_client=IncompleteClient(),
    )
    assert meta["total_items"] == 2
    assert meta["raw_llm_rate"] == 0.0
    assert meta["outcome_counts"] == {"empty": 1, "truncated": 1}
    assert "private context" not in (run_dir / "outputs.jsonl").read_text(encoding="utf-8")
    report = import_judge_scores(run_dir=run_dir, replies_dir=tmp_path / "unused-replies")
    assert report["overall"]["automatic_zero_count"] == 2


def test_inheritance_comparator_rejects_allocations_swapped_between_people() -> None:
    dataset = json.loads(DEFAULT_DATASET_PATH.read_text(encoding="utf-8"))
    case = next(item for item in dataset["cases"] if item["id"] == "W4_INH_10")
    reference = InheritanceCaseState.model_validate(case["reference_slots"])
    spouse, child, beneficiary = reference.heirs
    swapped = reference.model_copy(update={"heirs": [
        spouse, child.model_copy(update={"name": beneficiary.name}),
        beneficiary.model_copy(update={"name": child.name}),
    ]})
    assert _check_inheritance_expected(reference, case["expected"], reference_state=reference)[0]
    assert _check_inheritance_expected(swapped, case["expected"])[0]
    ok, reasons, _ = _check_inheritance_expected(swapped, case["expected"], reference_state=reference)
    assert not ok
    assert any("hùng: allocation=" in reason for reason in reasons)
