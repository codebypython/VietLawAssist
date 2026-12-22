"""Unit tests for Mốc 1: Guided Repair overflow fix, Pass 2 fallback, TF regex, and Modal dry-run."""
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
    extract_tf_verdict,
    inspect_answer_defects,
    sanitize_unverified_citations,
)
from VietLawAssist_Cloud_V2.deploy.modal_v32_vllm_eval import _strip_think_safely
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "VietLawAssist_Cloud_V2" / "runtime_data" / "vietlaw_v2.db"


def test_extract_tf_verdict_handles_markdown_and_leadins():
    assert extract_tf_verdict("SAI.\nTheo Điều 12...") == "SAI"
    assert extract_tf_verdict("**ĐÚNG.**\nCăn cứ Điều 43...") == "DUNG"
    assert extract_tf_verdict("### Kết luận: **SAI**") == "SAI"
    assert extract_tf_verdict("Nhận định trên là SAI.") == "SAI"
    assert extract_tf_verdict("Nhận định này ĐÚNG.") == "DUNG"
    assert extract_tf_verdict("Không rõ đúng hay sai.") is None


def test_build_self_repair_messages_is_compact():
    orig = [
        {"role": "system", "content": "System"},
        {"role": "user", "content": "A" * 4000},
    ]
    defects = {"repair_instruction": "Thiếu Lý trí."}
    msgs = build_self_repair_messages(
        orig,
        "Bản nháp ngắn.",
        defects,
        "X" * 3200,
        allowed_doc_ids=["BLHS2015_D12", "BLHS2015_D9"],
    )
    assert len(msgs) == 4
    assert len(msgs[-1]["content"]) < 700
    assert "BLHS2015_D12" in msgs[-1]["content"]
    assert "XXXX" not in msgs[-1]["content"]


def test_criminal_age_contradiction_and_clean_sanitizer():
    store = CorpusStore(DB_PATH)
    try:
        bad_age = (
            "Theo quy định pháp luật hiện hành, đối tượng đã đủ 16 tuổi nhưng KHÔNG phải chịu "
            "trách nhiệm hình sự về hành vi trộm cắp tài sản (theo Điều 999 BLHS 2015)."
        )
        defects = inspect_answer_defects(
            bad_age,
            mode="CRIMINAL_AGE",
            store=store,
            symbolic_anchor={"liable": True},
        )
        assert defects["needs_repair"] is True
        assert defects["unverified_citations"]
        assert any("TNHS" in issue for issue in defects["barem_issues"])

        cleaned, removed = sanitize_unverified_citations(bad_age, store)
        assert removed
        assert "Điều 999" not in cleaned
        assert "trách nhiệm hình sự về hành vi trộm cắp tài sản." in cleaned
    finally:
        store.close()


def test_strip_think_safely_preserves_unclosed_content():
    assert _strip_think_safely("<think>suy nghi</think>SAI. Noi dung chinh.") == "SAI. Noi dung chinh."
    assert _strip_think_safely("<think>suy nghi dai chua dong") == "suy nghi dai chua dong"
    assert _strip_think_safely("DUNG.<think>phan du") == "DUNG."


def test_modal_vllm_eval_dry_run_m1():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "VietLawAssist_Cloud_V2" / "deploy" / "modal_v32_vllm_eval.py"), "--dry-run"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert payload["max_model_len"] == 8192
    assert payload["modes"] == ["full", "pure"]
