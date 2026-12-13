from pathlib import Path

import pytest

from research.v3.execution import baseline


def test_verify_webroot_inventory_and_content(tmp_path):
    (tmp_path / "code.py").write_bytes(b"pass\n")
    expected = {"code.py": baseline.digest(b"pass\n")}
    assert baseline.verify_webroot(tmp_path, expected) == expected

    (tmp_path / "code.py").write_bytes(b"pass\r\n")
    with pytest.raises(ValueError, match="hash mismatch"):
        baseline.verify_webroot(tmp_path, expected)

    (tmp_path / "code.py").write_bytes(b"pass\n")
    (tmp_path / "extra.db").touch()
    with pytest.raises(ValueError, match="inventory mismatch"):
        baseline.verify_webroot(tmp_path, expected)


def test_verify_webroot_rejects_missing_file_and_unsafe_manifest(tmp_path):
    with pytest.raises(ValueError, match="inventory mismatch"):
        baseline.verify_webroot(tmp_path, {"missing": "0" * 64})
    with pytest.raises(ValueError, match="unsafe path"):
        baseline.verify_webroot(tmp_path, {"../outside": "0" * 64})
    with pytest.raises(ValueError, match="unsafe path"):
        baseline.verify_webroot(tmp_path, {"C:/data/file": "0" * 64})


def test_json_duplicate_keys_are_rejected(tmp_path):
    path = tmp_path / "config.json"
    path.write_bytes(b'{"files": {}, "files": {"other": 1}}')
    with pytest.raises(ValueError, match="duplicate key"):
        baseline.read_json(path)


def test_recovers_only_approved_line_ending_variants():
    assert baseline.same_source(b"a\r\nb\r\n", b"a\nb\n")
    assert not baseline.same_source(b"a\r\nb\r\n", b"a\nc\n")


def test_p18_worker_source_matches_pinned_profile():
    repo = Path(__file__).resolve().parents[3]
    profile = baseline.worker_profile(baseline.git_blob(repo, baseline.FOUNDATION, baseline.WORKER))
    assert profile["revision"] == "b25037543e9394b818fdfca67ab2a00ecc7dd641"
    assert profile["gpu"] == "L4"
    assert profile["quantization"] == "awq_marlin"
    assert profile["max_model_len"] == 8192
    assert profile["max_num_seqs"] == 4
    assert profile["max_output_tokens"] == 2048
    assert profile["max_containers"] == 1
    assert not profile["runtime_verified"]


def test_worker_declared_profile_drift_fails_closed():
    repo = Path(__file__).resolve().parents[3]
    source = baseline.git_blob(repo, baseline.FOUNDATION, baseline.WORKER)
    with pytest.raises(ValueError, match="worker declaration drift"):
        baseline.worker_profile(source.replace(b'"8192"', b'"4096"', 1))
