"""Unit and integration tests for Step 1: Gold TF verdicts, RAG recall, Guided Self-Repair & vLLM Eval dry-run."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("VIETLAW_V3_ENABLED", "0")
os.environ.setdefault("VIETLAW_LOAD_NEURAL_MODELS", "0")

from VietLawAssist_Cloud_V2.backend.guided_repair import (
    build_self_repair_messages,
    compute_verifiable_reward,
    inspect_answer_defects,
    sanitize_unverified_citations,
)
from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "VietLawAssist_Cloud_V2" / "runtime_data" / "vietlaw_v2.db"
CONTRACTS_DIR = ROOT / "VietLawAssist_Cloud_V2" / "contracts"


def test_true_false_gold_verdicts_sidecar_integrity():
    sidecar = json.loads((CONTRACTS_DIR / "true_false_gold_verdicts.json").read_text(encoding="utf-8"))
    verdicts = sidecar["verdicts"]
    assert len(verdicts) == 18

    answerable_tf_ids = set()
    for fname in ("blind_eval_40.json", "holdout_v2.json"):
        data = json.loads((CONTRACTS_DIR / fname).read_text(encoding="utf-8"))
        for item in data["items"]:
            if item["mode"] == "TRUE_FALSE" and not item.get("expect_abstain"):
                answerable_tf_ids.add(item["id"])

    assert set(verdicts.keys()) == answerable_tf_ids
    assert all(v in {"DUNG", "SAI"} for v in verdicts.values())


def test_fts_plus_expansion_key_evidence_rate_cpu():
    store = CorpusStore(DB_PATH)
    rag = RAGPipelineV2(store)
    hits = 0
    total = 0
    try:
        for fname in ("blind_eval_40.json", "holdout_v2.json"):
            data = json.loads((CONTRACTS_DIR / fname).read_text(encoding="utf-8"))
            for item in data["items"]:
                if item.get("expect_abstain"):
                    continue
                exp = [c for c in (item.get("expected_citations") or []) if not c.startswith("TB_")]
                if not exp:
                    continue
                total += 1
                mode = detect_archetype_mode(item["question"], "AUTO")
                bundle = rag.retrieve(item["question"], mode=mode, top_k=5)
                got = {d.doc_id for d in bundle.evidence}
                if any(c in got for c in exp):
                    hits += 1
    finally:
        store.close()

    assert total == 128
    assert hits / total >= 0.85, f"Expected >= 0.85 FTS key_evidence_rate, got {hits}/{total}"


def test_guided_repair_and_rlvr_reward():
    store = CorpusStore(DB_PATH)
    try:
        bad_vppl = "Phần 1: Hành vi trái pháp luật theo Điều 999 BLHS 2015. Phần 2: Khách thể bị xâm phạm."
        defects = inspect_answer_defects(bad_vppl, mode="VPPL_ELEMENTS", store=store)
        assert defects["needs_repair"] is True
        assert defects["unverified_citations"]
        assert any("Lý trí" in msg for msg in defects["barem_issues"])
        assert any("Ý chí" in msg for msg in defects["barem_issues"])

        repair_msgs = build_self_repair_messages(
            [{"role": "user", "content": "Phân tích VPPL"}],
            bad_vppl,
            defects,
            "[1] Điều 173 BLHS 2015: Tội trộm cắp tài sản...",
        )
        assert len(repair_msgs) == 3
        assert "Điều 999" in repair_msgs[-1]["content"]

        cleaned, removed = sanitize_unverified_citations(bad_vppl, store)
        assert removed
        post_audit = inspect_answer_defects(cleaned, mode="VPPL_ELEMENTS", store=store)
        assert post_audit["unverified_citations"] == []

        good_tf = (
            "SAI.\n\nCăn cứ Điều 12 Bộ luật Hình sự 2015, người từ đủ 16 tuổi trở lên phải chịu "
            "trách nhiệm hình sự về mọi tội phạm, còn người từ đủ 14 tuổi đến dưới 16 tuổi chỉ chịu "
            "trách nhiệm hình sự về tội phạm rất nghiêm trọng hoặc đặc biệt nghiêm trọng thuộc khoản 2 Điều 12."
        )
        reward_good = compute_verifiable_reward(
            good_tf,
            mode="TRUE_FALSE",
            store=store,
            expected_verdict="SAI",
            retrieved_doc_ids={"BLHS2015_D12"},
        )
        reward_bad = compute_verifiable_reward(
            bad_vppl,
            mode="VPPL_ELEMENTS",
            store=store,
        )
        assert reward_good["r_citation"] == 1.0
        assert reward_good["total_reward"] > reward_bad["total_reward"]
    finally:
        store.close()


def test_modal_vllm_eval_dry_run():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "VietLawAssist_Cloud_V2" / "deploy" / "modal_v32_vllm_eval.py"), "--dry-run"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert payload["gpu"] == "L4"
    assert "bge-m3" in payload["hybrid_rag"]
