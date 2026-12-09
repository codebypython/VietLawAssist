"""Tests for run_ablation, external_judge, export_judge_batches, and import_judge_scores."""

from __future__ import annotations

import asyncio
from collections import Counter
import json
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List

import pytest

from VietLawAssist_Cloud_V2.eval.export_judge_batches import export_judge_batches
from VietLawAssist_Cloud_V2.eval.external_judge import (
    DEFAULT_RUBRIC_PATH,
    OFFICIAL_MODES,
    check_validity_gates,
    compute_cohens_kappa,
    compute_weighted_kappa,
    load_rubric,
    sample_spotcheck_items,
    validate_item_score,
)
from VietLawAssist_Cloud_V2.eval.freeze_holdout import DEFAULT_DB_PATH, DEFAULT_HOLDOUT_PATH
from VietLawAssist_Cloud_V2.eval.import_judge_scores import import_judge_scores
from VietLawAssist_Cloud_V2.eval.run_ablation import run_ablation_suite, select_holdout_items


class _FakeOnlineLLMClient:
    """Simulated online Cloud LLM endpoint for offline pipeline integration tests."""

    def __init__(self, *, fail_after: int = 9999) -> None:
        self.base_url = "http://fake-cloud-gpu:8000/v1"
        self.model = "Qwen/Qwen2.5-7B-Instruct-AWQ"
        self.calls = 0
        self.fail_after = fail_after

    async def check_ready(self) -> Dict[str, Any]:
        return {"ready": True, "endpoint": self.base_url, "model": self.model}

    async def stream_chat(
        self,
        *,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: int = 2048,
    ) -> AsyncIterator[Dict[str, Any]]:
        self.calls += 1
        if self.calls > self.fail_after:
            from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMError

            raise CloudLLMError("LLM_TIMEOUT", "Simulated timeout")
        yield {"type": "delta", "content": "<think>Kiểm tra căn cứ.</think>\n"}
        yield {"type": "delta", "content": f"Bài giải chuẩn Barem (temp={temperature})."}
        yield {"type": "usage", "prompt_tokens": 100, "completion_tokens": 25}
        yield {"type": "finish", "finish_reason": "stop", "done": True}


def test_select_holdout_items_mini_gate_24_and_full_100() -> None:
    data = json.loads(DEFAULT_HOLDOUT_PATH.read_text(encoding="utf-8"))
    mini = select_holdout_items(data["items"], mini_gate=True)
    assert len(mini) == 24
    counts = Counter(it["mode"] for it in mini)
    for m in OFFICIAL_MODES:
        assert counts[m] == 3
    assert sum(1 for it in mini if it.get("expect_abstain")) >= 4

    full = select_holdout_items(data["items"], mini_gate=False)
    assert len(full) == 100


def test_validity_gates_and_cohens_kappa() -> None:
    rubric = load_rubric(DEFAULT_RUBRIC_PATH)

    assert check_validity_gates(
        {"is_mock": False, "server_online": True, "raw_llm_rate": 1.0}, rubric
    )["valid"] is True

    bad_offline = check_validity_gates(
        {"is_mock": False, "server_online": False, "raw_llm_rate": 1.0}, rubric
    )
    assert bad_offline["valid"] is False

    bad_rate = check_validity_gates(
        {"is_mock": False, "server_online": True, "raw_llm_rate": 0.90}, rubric
    )
    assert bad_rate["valid"] is False

    bad_mock = check_validity_gates(
        {"is_mock": True, "server_online": True, "raw_llm_rate": 1.0}, rubric
    )
    assert bad_mock["valid"] is False

    assert compute_cohens_kappa(["PASS", "FAIL", "PASS", "PASS"], ["PASS", "FAIL", "PASS", "PASS"]) == 1.0
    assert compute_cohens_kappa(["PASS", "FAIL"], ["FAIL", "PASS"]) < 0.0
    assert compute_weighted_kappa([8.0, 6.0, 9.0, 4.0], [8.0, 6.0, 9.0, 4.0]) == 1.0


def test_validate_item_score_and_spotcheck_sampler() -> None:
    rubric = load_rubric(DEFAULT_RUBRIC_PATH)
    ok, errs = validate_item_score(
        {
            "id": "HOLD_V2_QPPL_001",
            "mode": "QPPL_STRUCTURE",
            "criteria_scores": {"gia_dinh": 3.0, "quy_dinh": 3.5, "che_tai": 3.0},
            "total_score": 9.5,
            "error_tags": ["NONE"],
        },
        "QPPL_STRUCTURE",
        rubric,
    )
    assert ok is True, errs

    bad_ok, bad_errs = validate_item_score(
        {
            "id": "HOLD_V2_QPPL_001",
            "mode": "QPPL_STRUCTURE",
            "criteria_scores": {"gia_dinh": 3.0},
            "total_score": 9.5,
            "error_tags": ["INVALID_TAG"],
        },
        "QPPL_STRUCTURE",
        rubric,
    )
    assert bad_ok is False
    assert len(bad_errs) >= 2

    data = json.loads(DEFAULT_HOLDOUT_PATH.read_text(encoding="utf-8"))
    mini = select_holdout_items(data["items"], mini_gate=True)
    sample_24 = sample_spotcheck_items(mini, ratio=0.2)
    assert len(sample_24) == 5
    sample_100 = sample_spotcheck_items(data["items"], ratio=0.2)
    assert len(sample_100) == 20


def test_run_ablation_dry_run_marks_mock_and_offline(tmp_path: Path) -> None:
    run_dir = tmp_path / "C2_dry"
    meta = asyncio.run(
        run_ablation_suite(
            config="C2",
            output_dir=run_dir,
            holdout_path=DEFAULT_HOLDOUT_PATH,
            db_path=DEFAULT_DB_PATH,
            mini_gate=True,
            dry_run=True,
        )
    )
    assert meta["is_mock"] is True
    assert meta["server_online"] is False
    assert meta["total_items"] == 24
    assert (run_dir / "outputs.jsonl").exists()


def test_full_ablation_export_import_roundtrip_and_compare(tmp_path: Path) -> None:
    rubric = load_rubric(DEFAULT_RUBRIC_PATH)

    c1_dir = tmp_path / "C1_mini24"
    c2_dir = tmp_path / "C2_mini24"
    asyncio.run(
        run_ablation_suite(
            config="C1",
            output_dir=c1_dir,
            holdout_path=DEFAULT_HOLDOUT_PATH,
            db_path=DEFAULT_DB_PATH,
            mini_gate=True,
            llm_client=_FakeOnlineLLMClient(),
        )
    )
    c2_meta = asyncio.run(
        run_ablation_suite(
            config="C2",
            output_dir=c2_dir,
            holdout_path=DEFAULT_HOLDOUT_PATH,
            db_path=DEFAULT_DB_PATH,
            mini_gate=True,
            llm_client=_FakeOnlineLLMClient(),
        )
    )
    assert c2_meta["server_online"] is True
    assert c2_meta["raw_llm_rate"] == 1.0
    assert c2_meta["abstain_recall"] == 1.0

    def _build_fake_replies(run_dir: Path, replies_dir: Path, score_offset: float) -> None:
        manifest = export_judge_batches(run_dir=run_dir, batch_size=12)
        assert manifest["total_batches"] == 2
        assert manifest["human_spotcheck_count"] == 5

        replies_dir.mkdir(parents=True, exist_ok=True)
        rows = [
            json.loads(line)
            for line in (run_dir / "outputs.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        for b_idx, chunk in enumerate((rows[:12], rows[12:]), start=1):
            scores_list = []
            for r in chunk:
                crits = rubric["mode_rubrics"][r["mode"]]["criteria"]
                c_scores = {}
                total = 0.0
                for c in crits:
                    val = max(0.0, round(float(c["max_points"]) - score_offset, 2))
                    c_scores[c["id"]] = val
                    total += val
                scores_list.append(
                    {
                        "id": r["id"],
                        "mode": r["mode"],
                        "criteria_scores": c_scores,
                        "total_score": round(total, 2),
                        "error_tags": ["NONE"] if score_offset == 0.0 else ["INCOMPLETE_CITATIONS"],
                        "rationale": "Test score",
                    }
                )
            payload = {"batch_id": f"batch_{b_idx:02d}", "scores": scores_list}
            if b_idx == 1:
                (replies_dir / f"batch_{b_idx:02d}.json").write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            else:
                # Verify fenced markdown reply parsing works too
                (replies_dir / f"batch_{b_idx:02d}.md").write_text(
                    f"Here is the grading:\n```json\n{json.dumps(payload, ensure_ascii=False, indent=2)}\n```\n",
                    encoding="utf-8",
                )

    c1_replies = tmp_path / "replies_c1"
    c2_replies = tmp_path / "replies_c2"
    _build_fake_replies(c1_dir, c1_replies, score_offset=0.5)
    _build_fake_replies(c2_dir, c2_replies, score_offset=0.0)

    c1_report = import_judge_scores(run_dir=c1_dir, replies_dir=c1_replies)
    assert c1_report["validity_gate"]["valid"] is True

    # Fill 20% human spotcheck for C2
    spot_path = c2_dir / "judge_batches" / "human_spotcheck_template.json"
    spot_data = json.loads(spot_path.read_text(encoding="utf-8"))
    for it in spot_data["items"]:
        it["human_total_score"] = 10.0
    spot_path.write_text(json.dumps(spot_data, ensure_ascii=False, indent=2), encoding="utf-8")

    c2_report = import_judge_scores(
        run_dir=c2_dir,
        replies_dir=c2_replies,
        human_spotcheck_path=spot_path,
        compare_with_path=c1_dir / "decision_gate_report.json",
    )
    assert c2_report["validity_gate"]["valid"] is True
    assert c2_report["human_spotcheck_kappa"]["paired_count"] == 5
    assert c2_report["human_spotcheck_kappa"]["binary_kappa_at_7"] == 1.0
    md_text = (c2_dir / "decision_gate_report.md").read_text(encoding="utf-8")
    assert "C2` vs `C1" in md_text
    assert "Cohen's Kappa" in md_text


def test_blind_eval_40_integrity_and_zero_leakage() -> None:
    from VietLawAssist_Cloud_V2.eval.verify_blind_set import verify_blind_set

    summary = verify_blind_set()
    assert summary["count"] == 40
    assert summary["max_5gram_jaccard"] < 0.35
