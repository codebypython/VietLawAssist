"""Tests for Phase 4 Kaggle Turnkey Training/Export Scripts, Notebooks, Tunnel LoRA & 5-Config Ablation."""

from __future__ import annotations

import ast
import asyncio
import hashlib
import json
from pathlib import Path
import re
import zipfile

import pytest

from VietLawAssist_Cloud_V2.deploy.kaggle_llamacpp_tunnel import find_existing_lora
from VietLawAssist_Cloud_V2.eval.external_judge import DEFAULT_RUBRIC_PATH, OFFICIAL_MODES, load_rubric
from VietLawAssist_Cloud_V2.eval.freeze_holdout import DEFAULT_DB_PATH, DEFAULT_HOLDOUT_PATH
from VietLawAssist_Cloud_V2.eval.import_judge_scores import generate_ablation_summary
from VietLawAssist_Cloud_V2.eval.run_ablation import run_ablation_suite
from VietLawAssist_Cloud_V2.training.export_gguf_awq_v2 import (
    DEFAULT_NOTEBOOK_PATH as S3_NB_PATH,
    extract_vietnamese_awq_calibration,
    resolve_adapter_dir,
)
from VietLawAssist_Cloud_V2.training.train_dpo_v2 import (
    DEFAULT_NOTEBOOK_PATH as S2_NB_PATH,
    _safe_extract_zip,
    _save_flat_trained_adapter,
    build_dpo_config_kwargs,
    resolve_dpo_dataset_files,
)
from VietLawAssist_Cloud_V2.training.train_raft_sft_v2 import (
    DEFAULT_NOTEBOOK_PATH as S1_NB_PATH,
    build_sft_training_kwargs,
    resolve_sft_dataset_files,
    tokenize_chatml_messages,
)

_EMOJI_RE = re.compile("[\U0001F300-\U0001F9FF\U0001FA00-\U0001FAFF\u2600-\u27BF]", flags=re.UNICODE)


class _DummyByteTokenizer:
    """Deterministic byte-level tokenizer for testing pure-PyTorch ChatML Response Loss Masking."""

    def encode(self, text: str, add_special_tokens: bool = False):
        return [b + 1 for b in text.encode("utf-8")]


def test_chatml_response_loss_masking_and_eos_pinning() -> None:
    tok = _DummyByteTokenizer()
    msgs = [
        {"role": "system", "content": "System rubric"},
        {"role": "user", "content": "User question"},
        {"role": "assistant", "content": "Assistant full answer."},
    ]
    out = tokenize_chatml_messages(msgs, tok, max_seq_len=512)
    assert len(out["input_ids"]) == len(out["labels"]) == len(out["attention_mask"])
    assert -100 in out["labels"]
    first_sup_idx = next(i for i, v in enumerate(out["labels"]) if v != -100)
    assert all(v == -100 for v in out["labels"][:first_sup_idx])
    assert all(v != -100 for v in out["labels"][first_sup_idx:])

    eos_ids = tok.encode("<|im_end|>\n")
    assert out["input_ids"][-len(eos_ids) :] == eos_ids

    # Truncation test: EOS must still be pinned at the tail
    long_msgs = [
        {"role": "system", "content": "S " * 200},
        {"role": "user", "content": "U " * 200},
        {"role": "assistant", "content": "A " * 200},
    ]
    trunc = tokenize_chatml_messages(long_msgs, tok, max_seq_len=128)
    assert len(trunc["input_ids"]) == 128
    assert trunc["input_ids"][-len(eos_ids) :] == eos_ids
    assert any(v != -100 for v in trunc["labels"])

    # Smart middle-context trimming must preserve SYMBOLIC_ANCHOR, user question, assistant turn header, and EOS
    raft_msgs = [
        {
            "role": "system",
            "content": (
                "Rubric C2.\n\n"
                "[SYMBOLIC_ANCHOR: net_estate=1,200,000,000]\n\n"
                "[CĂN CỨ PHÁP LÝ & GIÁO TRÌNH TRUY XUẤT]\n"
                + ("Distractor textbook paragraph. " * 40)
            ),
        },
        {"role": "user", "content": "CRITICAL_USER_QUESTION_651"},
        {"role": "assistant", "content": "Short gold answer."},
    ]
    smart = tokenize_chatml_messages(raft_msgs, tok, max_seq_len=360)
    decoded = bytes([b - 1 for b in smart["input_ids"] if b > 0]).decode("utf-8", errors="ignore")
    assert "[SYMBOLIC_ANCHOR: net_estate=1,200,000,000]" in decoded
    assert "CRITICAL_USER_QUESTION_651" in decoded
    assert "<|im_start|>assistant\nShort gold answer.<|im_end|>\n" in decoded


def test_dpo_save_flat_trained_adapter(tmp_path: Path) -> None:
    class _FakeDualPeftModel:
        def save_pretrained(self, out_dir: str, selected_adapters=None):
            assert selected_adapters == ["policy"]
            root = Path(out_dir)
            (root / "policy").mkdir(parents=True, exist_ok=True)
            (root / "policy" / "adapter_config.json").write_text('{"r": 16}', encoding="utf-8")
            (root / "policy" / "adapter_model.safetensors").write_bytes(b"weights")
            (root / "reference").mkdir(parents=True, exist_ok=True)
            (root / "reference" / "adapter_config.json").write_text('{"ref": true}', encoding="utf-8")

    out = tmp_path / "flat_c4"
    _save_flat_trained_adapter(_FakeDualPeftModel(), out, adapter_name="policy")
    assert (out / "adapter_config.json").exists()
    assert (out / "adapter_model.safetensors").exists()
    assert not (out / "policy").exists()
    assert not (out / "reference").exists()


def test_zip_slip_rejection_and_glob_discovery(tmp_path: Path) -> None:
    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../escape.txt", "pwned")
    with zipfile.ZipFile(evil_zip, "r") as zf:
        with pytest.raises(ValueError, match="Unsafe zip member"):
            _safe_extract_zip(zf, tmp_path / "out")

    # Test adapter tag ranking ('c3b' vs 'c4')
    c3b_dir = tmp_path / "c3b_adapter"
    c4_dir = tmp_path / "c4_adapter"
    c3b_dir.mkdir()
    c4_dir.mkdir()
    (c3b_dir / "adapter_config.json").write_text("{}", encoding="utf-8")
    (c4_dir / "adapter_config.json").write_text("{}", encoding="utf-8")
    assert Path(resolve_adapter_dir(tag="c3b", search_roots=[str(tmp_path)]) or "").name == "c3b_adapter"
    assert Path(resolve_adapter_dir(tag="c4", search_roots=[str(tmp_path)]) or "").name == "c4_adapter"

    # Test SFT & DPO zip discovery
    bundle_zip = tmp_path / "phase4_bundle.zip"
    with zipfile.ZipFile(bundle_zip, "w") as zf:
        zf.writestr("train_sft_v2.jsonl", '{"id":"1"}\n')
        zf.writestr("val_sft_v2.jsonl", '{"id":"2"}\n')
        zf.writestr("train_dpo_v2.jsonl", '{"id":"3"}\n')
        zf.writestr("val_dpo_v2.jsonl", '{"id":"4"}\n')
    t_sft, v_sft = resolve_sft_dataset_files(search_roots=[str(tmp_path)], extract_dir=tmp_path / "ext_sft")
    t_dpo, v_dpo = resolve_dpo_dataset_files(search_roots=[str(tmp_path)], extract_dir=tmp_path / "ext_dpo")
    assert t_sft and Path(t_sft).exists()
    assert v_sft and Path(v_sft).exists()
    assert t_dpo and Path(t_dpo).exists()
    assert v_dpo and Path(v_dpo).exists()


def test_mlops_guards_and_notebooks_ast_zero_emoji(tmp_path: Path) -> None:
    s1_src = Path("VietLawAssist_Cloud_V2/training/train_raft_sft_v2.py").read_text(encoding="utf-8")
    s2_src = Path("VietLawAssist_Cloud_V2/training/train_dpo_v2.py").read_text(encoding="utf-8")
    s3_src = Path("VietLawAssist_Cloud_V2/training/export_gguf_awq_v2.py").read_text(encoding="utf-8")

    assert 'CUDA_VISIBLE_DEVICES' in s1_src and s1_src.index("CUDA_VISIBLE_DEVICES") < s1_src.index("import torch")
    assert 'CUDA_VISIBLE_DEVICES' in s2_src and s2_src.index("CUDA_VISIBLE_DEVICES") < s2_src.index("import torch")
    assert '"ref_model": None' in s2_src
    assert '"model_adapter_name"] = "policy"' in s2_src
    assert '"ref_adapter_name"] = "reference"' in s2_src
    assert '"per_device_eval_batch_size": 1' in s1_src
    assert '"prediction_loss_only"] = True' in s1_src
    assert '"group_by_length"] = bool(group_by_length)' in s1_src
    assert '"group_by_length"] = bool(group_by_length)' in s2_src
    assert '"save_steps": eff_save_steps' in s1_src
    assert '"save_steps": eff_save_steps' in s2_src
    assert build_sft_training_kwargs(output_dir=tmp_path / "s1", smoke_steps=0)["save_steps"] == 20
    assert build_sft_training_kwargs(output_dir=tmp_path / "s1s", smoke_steps=2)["save_steps"] == 2
    assert build_dpo_config_kwargs(output_dir=tmp_path / "s2", smoke_steps=0)["save_steps"] == 10
    assert build_dpo_config_kwargs(output_dir=tmp_path / "s2s", smoke_steps=2)["save_steps"] == 2
    assert "--smoke-steps" in s1_src and "--smoke-steps" in s2_src
    assert "[SUBSTEP]" in s1_src and "[STEP " in s1_src
    assert "[SUBSTEP]" in s2_src and "[STEP " in s2_src
    assert "shutil.rmtree(tmp_fp16" in s3_src
    assert "autoawq==0.2.8" in s3_src

    script_by_nb = {
        S1_NB_PATH: Path("VietLawAssist_Cloud_V2/training/train_raft_sft_v2.py"),
        S2_NB_PATH: Path("VietLawAssist_Cloud_V2/training/train_dpo_v2.py"),
        S3_NB_PATH: Path("VietLawAssist_Cloud_V2/training/export_gguf_awq_v2.py"),
    }
    for nb_path, script_path in script_by_nb.items():
        assert nb_path.exists(), f"Missing notebook: {nb_path}"
        raw = nb_path.read_text(encoding="utf-8")
        assert not _EMOJI_RE.search(raw), f"Emoji found in {nb_path.name}"
        assert "PYTHONUNBUFFERED" in raw, f"Missing PYTHONUNBUFFERED in {nb_path.name}"
        assert "subprocess.Popen" in raw, f"Missing subprocess.Popen streaming in {nb_path.name}"
        assert "VIETLAW_PREFER_INPUT_SCRIPT" in raw, f"Missing embedded-first guard in {nb_path.name}"
        expected_sha = hashlib.sha256(script_path.read_bytes()).hexdigest()
        assert expected_sha in raw, f"Embedded SHA-256 in {nb_path.name} out of sync with {script_path.name}"
        nb = json.loads(raw)
        code_cells = [c for c in nb["cells"] if c["cell_type"] == "code"]
        assert len(code_cells) == 2
        for cell in code_cells:
            src = "".join(cell["source"])
            py_only = "\n".join(ln for ln in src.splitlines() if not ln.lstrip().startswith("!"))
            ast.parse(py_only)

    # AWQ calibration extraction test
    val_jsonl = tmp_path / "val.jsonl"
    row = {
        "messages": [
            {"role": "system", "content": "Hệ thống"},
            {"role": "user", "content": "Câu hỏi pháp luật"},
            {"role": "assistant", "content": "Trả lời chuẩn Barem"},
        ]
    }
    val_jsonl.write_text("\n".join([json.dumps(row, ensure_ascii=False)] * 150) + "\n", encoding="utf-8")
    calib = extract_vietnamese_awq_calibration(val_jsonl, max_samples=128)
    assert len(calib) == 128
    assert "<|im_start|>assistant" in calib[0]


def test_tunnel_lora_lookup_and_5config_ablation_summary(tmp_path: Path) -> None:
    assert find_existing_lora("") is None

    rubric = load_rubric(DEFAULT_RUBRIC_PATH)
    assert rubric["validity_gates"]["ablation_configs"] == ["C1", "C2", "C3a", "C3b", "C4"]

    rep_paths = []
    for cfg, mean_sc in (("C4", 9.25), ("C1", 2.688), ("C3b", 8.45), ("C2", 7.0), ("C3a", 5.8)):
        p = tmp_path / f"{cfg}_report.json"
        payload = {
            "config": cfg,
            "scope": "mini-gate-24",
            "model": "Qwen/Qwen2.5-7B-Instruct-Q5_K_M",
            "validity_gate": {"valid": True, "reasons": []},
            "overall": {
                "total_items": 24,
                "mean_score": mean_sc,
                "median_score": mean_sc,
                "pass_at_7_rate": 0.95 if cfg == "C4" else 0.5,
                "pass_at_8_rate": 0.90 if cfg == "C4" else 0.3,
            },
            "abstain_gate": {"precision": 1.0, "recall": 1.0 if cfg != "C1" else 0.0},
            "per_mode": {m: {"mean_score": mean_sc} for m in OFFICIAL_MODES},
            "error_taxonomy": {
                "ranked_errors": [{"error_code": "INCOMPLETE_CITATIONS", "count": 1 if cfg == "C4" else 8, "rate": 0.0417}]
            },
            "human_spotcheck_kappa": (
                {
                    "paired_count": 20,
                    "binary_kappa_at_7": 0.91,
                    "four_band_kappa": 0.85,
                    "quadratic_weighted_kappa": 0.93,
                    "mean_absolute_error": 0.25,
                }
                if cfg in ("C2", "C4")
                else None
            ),
            "run_telemetry": {"ttft_p50_ms": 2100.0, "ttft_p95_ms": 2900.0},
        }
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        rep_paths.append(p)

    out_dir = tmp_path / "summary"
    summary = generate_ablation_summary(rep_paths, out_dir)
    assert [c["config"] for c in summary["configs"]] == ["C1", "C2", "C3a", "C3b", "C4"]
    md = (out_dir / "ablation_5config_report.md").read_text(encoding="utf-8")
    assert "C1" in md and "C4" in md and "Cohen's Kappa" in md
    assert "9.250" in md

    # Verify run_ablation records adapter_tag and adapter_sha256 in run_meta.json
    c4_dir = tmp_path / "C4_dry"
    meta = asyncio.run(
        run_ablation_suite(
            config="C4",
            output_dir=c4_dir,
            holdout_path=DEFAULT_HOLDOUT_PATH,
            db_path=DEFAULT_DB_PATH,
            mini_gate=True,
            dry_run=True,
            adapter_tag="vietlaw_c4_lora_7b",
            adapter_sha256="abc123",
        )
    )
    assert meta["adapter_tag"] == "vietlaw_c4_lora_7b"
    assert meta["adapter_sha256"] == "abc123"

    meta = asyncio.run(
        run_ablation_suite(
            config="C4",
            output_dir=tmp_path / "c4_meta",
            holdout_path=DEFAULT_HOLDOUT_PATH,
            db_path=DEFAULT_DB_PATH,
            mini_gate=True,
            dry_run=True,
            adapter_tag="vietlaw_c4_lora_7b",
            adapter_sha256="deadbeef",
        )
    )
    assert meta["adapter_tag"] == "vietlaw_c4_lora_7b"
    assert meta["adapter_sha256"] == "deadbeef"
