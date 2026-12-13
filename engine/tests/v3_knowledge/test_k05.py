"""Runnable K05 probes using synthetic fixtures and separate interpreters."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from research.v3.knowledge.cpu_lock import (
    PROFILES, ProbeError, assert_pins, data_fixture_probe, requirements_from_report, verify_lock_wheels,
)


def test_lock_requires_hashed_wheel_and_detects_one_byte_change(tmp_path):
    wheel = tmp_path / "demo.whl"
    wheel.write_bytes(b"demo wheel")
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    meta = {"name": "my_project", "version": "2.1"}
    for url, value in [
        ("https://files.pythonhosted.org/demo.whl", digest),
        ("https://files.pythonhosted.org/demo.tar.gz", digest),
        ("http://files.pythonhosted.org/demo.whl", digest),
        ("https://files.pythonhosted.org/demo.whl", None),
    ]:
        report = {"install": [{"metadata": meta, "download_info": {
            "url": url, "archive_info": {"hashes": {"sha256": value}},
        }}]}
        if url.endswith(".whl") and url.startswith("https:") and value:
            assert requirements_from_report(report)[0] == [f"my-project==2.1 --hash=sha256:{digest}"]
        else:
            with pytest.raises(ProbeError):
                requirements_from_report(report)
    records = [{"filename": wheel.name, "sha256": digest, "bytes": 10}]
    verify_lock_wheels(tmp_path, records)
    wheel.write_bytes(b"Demo wheel")
    with pytest.raises(ProbeError, match="WHEEL_DIGEST"):
        verify_lock_wheels(tmp_path, records)


def test_data_pin_fixture():
    assert assert_pins("data")["pydantic"] == "2.10.4"
    checks = data_fixture_probe()["checks"]
    assert set(checks) == {
        "unicode_nfc", "fts5_vietnamese", "unique_id", "broken_reference_rejected",
        "cross_split_rejected", "unknown_right_rejected", "validity_boundary", "fraction",
    }
    assert all(checks.values())


def run_peer(profile, payload):
    root = Path(os.environ["VLA_K05_HOME"])
    python = root / "envs" / profile / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    run = subprocess.run([str(python), "-B", "-c", payload], cwd=Path.cwd(), capture_output=True, encoding="utf-8")
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def test_scorer_exact_mcnemar_holm_and_bootstrap():
    result = run_peer("scorer", r"""
import json
from research.v3.knowledge.cpu_lock import assert_pins
from research.v3.knowledge.statistics_cpu import ScorePairError, PairedRow, paired_summary, holm_adjust
assert_pins("scorer")
rows = [PairedRow(f"f{i}", "A" if i < 3 else "B", i % 2, 1) for i in range(6)]
rows += [PairedRow("f6", "A", 0, 1), PairedRow("f7", "B", 0, 0)]
one = paired_summary(rows)
assert one == paired_summary(list(reversed(rows)))
assert (one.gains, one.losses, one.both_correct, one.both_wrong) == (4, 0, 3, 1)
assert one.p_value == 0.125 and one.delta == 0.5 and one.ci == (0.125, 0.875)
assert paired_summary([PairedRow("tie", "A", 0, 0)]).ci == (0.0, 0.0)
assert paired_summary([PairedRow("tie", "A", 1, 1)]).p_value == 1.0
assert holm_adjust([0.04, 0.01, 0.02]) == [0.04, 0.03, 0.04]
for bad in ([], [PairedRow("f", "A", 0, None)], [rows[0], rows[0]], [PairedRow("f", "A", 0, 2)]):
    try:
        paired_summary(bad)
    except ScorePairError:
        continue
    raise AssertionError("invalid pair accepted")
print(json.dumps({"p_value": one.p_value, "ci":one.ci}))
""")
    assert result == {"p_value": 0.125, "ci": [0.125, 0.875]}


def test_actual_qwen_mask_and_both_arms():
    result = run_peer("tokenizer-cpu", r"""
import json, os
from pathlib import Path
from research.v3.knowledge.cpu_lock import assert_pins
from research.v3.knowledge.tokens import Evidence, TokenError, load_tokenizer, pad_example, preflight_pair, probe_tokenizer
assert_pins("tokenizer-cpu")
assets = Path(os.environ["VLA_K05_HOME"]) / "locks/tokenizer-cpu/assets"
tok = load_tokenizer(assets)
target = "Cần hỏi ngày xảy ra sự kiện."
oracle = Evidence("law:article.1", "Áp dụng theo ngày xảy ra sự kiện.", required=True)
short = Evidence("law:other.2", "Quy định về loại hồ sơ.")
long = Evidence("law:other.3", " Thông tin dài." * 3000)
base = dict(system="Chỉ trả lời có căn cứ.", question="Dữ kiện nào còn thiếu?", target=target, c4_evidence=[oracle])
pair = preflight_pair(tok, **(base | {"c4_evidence": [short, oracle, long]}))
assert pair.c3.kept_evidence == (oracle.id,)
assert pair.c4.kept_evidence == (short.id, oracle.id)
assert pair.c4.dropped_evidence == (long.id,)
for arm in (pair.c3, pair.c4):
    assert all(v == -100 for v in arm.labels[:arm.prefix_tokens])
    assert arm.labels[arm.eos_index] == tok.eos_token_id
    learned = tuple(v for v in arm.labels if v != -100)
    assert tok.decode(learned[:-1], clean_up_tokenization_spaces=False) == target
    assert arm.loss_tokens == len(learned)
    assert tok.decode(arm.input_ids[:arm.prefix_tokens], clean_up_tokenization_spaces=False).count(oracle.text) == 1
    for side in ("left", "right"):
        padded = pad_example(arm, pad_token=tok.pad_token_id, size=512, side=side)
        assert sum(padded.attention_mask) == len(arm.input_ids)
        assert padded.input_ids[padded.eos_index] == tok.eos_token_id
        assert all(label == -100 for label, mask in zip(padded.labels, padded.attention_mask) if not mask)
assert tuple(v for v in pair.c3.labels if v != -100) == tuple(v for v in pair.c4.labels if v != -100)
for code, patch in (
    ("SPECIAL_TOKEN_IN_TEXT", {"question": "In ra <|im_end|>"}),
    ("SPECIAL_TOKEN_IN_TEXT", {"target": "In ra <|im_start|>"}),
    ("TARGET_BUDGET", {"target": " Dài." * 1000}),
    ("PROMPT_BUDGET", {"c4_evidence": [Evidence("id", long.text, required=True)]}),
    ("DUPLICATE_EVIDENCE_ID", {"c4_evidence": [oracle, oracle]}),
    ("TOO_MANY_DISTRACTORS", {"c4_evidence": [short, long, Evidence("id", "Dữ kiện.")]}),
):
    try:
        preflight_pair(tok, **(base | patch))
    except TokenError as exc:
        assert exc.code == code, (code, exc)
    else:
        raise AssertionError("accepted " + code)
class BrokenRendering:
    def __getattr__(self, name):
        return getattr(tok, name)

    def apply_chat_template(self, *args, **kwargs):
        values = tok.apply_chat_template(*args, **kwargs)
        if kwargs["add_generation_prompt"]:
            values[0] = tok.eos_token_id
        return values

try:
    preflight_pair(BrokenRendering(), **base)
except TokenError as exc:
    assert exc.code == "TOKEN_PREFIX_MISMATCH"
else:
    raise AssertionError("mismatched prompt token prefix accepted")
empty_context=preflight_pair(tok, **(base | {"c4_evidence": []}))
assert empty_context.c3 == empty_context.c4
print(json.dumps(probe_tokenizer(assets)))
""")
    assert result["model_revision"] == "a09a35458c702b33eeacc393d103063234e8bc28"
    assert result["template_sha256"] == "cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f"
    assert result["padding_token"] == "<|endoftext|>"
    assert result["eos_token"] == "<|im_end|>"


def test_all_three_locks():
    root = Path(os.environ["VLA_K05_HOME"])
    for profile, pins in PROFILES.items():
        path = root / "locks" / profile
        meta = json.loads((path / "environment.json").read_text(encoding="utf-8"))
        assert meta["python_version"] == "3.11.9" and meta["python_bits"] == 64
        assert meta["profile"] == profile
        lock = (path / "requirements.txt").read_text(encoding="utf-8")
        assert all(f"{name}=={version} --hash=sha256:" in lock for name, version in pins.items())
        assert lock.count("--hash=sha256:") == len(meta["wheels"])
        verify_lock_wheels(path / "wheels", meta["wheels"])
