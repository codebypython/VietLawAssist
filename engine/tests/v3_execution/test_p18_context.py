"""Synthetic measurements for P18's offline context diagnostic."""

import pytest

from research.v3.execution.p18_context import (
    DiagnosticError,
    fit_budget,
    measure_spans,
    pinned_copy,
    sha_bytes,
)


def test_evidence_presence_checks_entire_span_and_records_offset():
    spans = {"A": "START-alpha-END", "B": "START-beta-END"}
    context = "xSTART-alpha-END\n\nSTART-beta"
    evidence = measure_spans(context, spans)
    assert evidence["A"] == {
        "span_sha256": sha_bytes(spans["A"].encode()), "char_length": 15, "offset": 1,
    }
    assert evidence["B"]["offset"] is None


def test_duplicate_span_fails_instead_of_recording_ambiguous_offset():
    with pytest.raises(DiagnosticError, match="ambiguous"):
        measure_spans("duplicated and duplicated", {"required": "duplicated"})


def test_context_subtracts_full_requested_output():
    assert fit_budget(6144, 8192, 2048) == {"limit": 6144, "margin": 0, "fits": True}
    assert fit_budget(6145, 8192, 2048) == {"limit": 6144, "margin": -1, "fits": False}
    with pytest.raises(DiagnosticError, match="budget"):
        fit_budget(100, 8192, 8193)


def test_frozen_copy_checks_bytes_and_rejects_unlisted_input_shape(tmp_path):
    source = tmp_path / "source"
    package_path = "VietLawAssist_Cloud_V2/rag/pipeline.py"
    member = source / package_path
    member.parent.mkdir(parents=True)
    member.write_bytes(b"print('frozen')\n")
    receipt = {package_path: sha_bytes(member.read_bytes())}
    dest = tmp_path / "copy"
    assert pinned_copy(source, dest, receipt) == receipt
    assert member.read_bytes() == (dest / package_path).read_bytes()
    member.write_bytes(b"print('drift')\n")
    with pytest.raises(DiagnosticError, match="digest"):
        pinned_copy(source, tmp_path / "new", receipt)
    with pytest.raises(DiagnosticError, match="path"):
        pinned_copy(source, tmp_path / "unsafe", {"../out.py": "0" * 64})


def test_awq_uses_its_own_pinned_config_and_identical_tokenizer_bytes():
    from research.v3.execution.p18_context import tokenizer_files, AWQ_CONFIG

    base = {"tokenizer.json": "1" * 64, "config.json": "2" * 64}
    assert tokenizer_files(base, "instruct") == base
    assert tokenizer_files(base, "awq") == {"tokenizer.json": "1" * 64, "config.json": AWQ_CONFIG}
    assert base["config.json"] == "2" * 64
    with pytest.raises(DiagnosticError):
        tokenizer_files(base, "unknown")


def test_child_enforces_complete_pinned_inventory(tmp_path):
    from research.v3.execution.p18_context import verify_stage
    entry = tmp_path / "module.py"
    entry.write_bytes(b"ok")
    pins = {"module.py": sha_bytes(b"ok")}
    verify_stage(tmp_path, pins)
    entry.write_bytes(b"changed")
    with pytest.raises(DiagnosticError, match="digest"):
        verify_stage(tmp_path, pins)
    entry.write_bytes(b"ok")
    (tmp_path / "extra.py").write_bytes(b"unexpected")
    with pytest.raises(DiagnosticError, match="inventory"):
        verify_stage(tmp_path, pins)


def test_context_child_environment_is_offline_and_excludes_secrets(monkeypatch, tmp_path):
    from research.v3.execution.p18_context import worker_environment
    monkeypatch.setenv("CLOUD_TOKEN", "do-not-forward")
    env = worker_environment(tmp_path)
    assert "CLOUD_TOKEN" not in env
    assert env["HF_HUB_OFFLINE"] == env["TRANSFORMERS_OFFLINE"] == "1"
    assert env["CUDA_VISIBLE_DEVICES"] == "-1"
    assert env["TMP"] == str(tmp_path)
