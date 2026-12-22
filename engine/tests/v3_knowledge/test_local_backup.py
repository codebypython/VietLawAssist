"""Owner-03 backup reuses Windows ACL and protection with generated fixtures."""
import io
import os
import zipfile

import pytest

from research.v3.knowledge import backup, local_backup


FILES = {
    "git/research/v3/knowledge/generated.py": b"def sample():\n    return 42\n",
    "03-knowledge/STATE.json": b'{"synthetic_only":true}\n',
}
HEAD = "a" * 40


@pytest.mark.parametrize("path", [
    "../STATE.json",
    "03-knowledge\\STATE.json",
    "03-knowledge/drafts/packet.json",
    "03-knowledge/sealed/prompt.jsonl",
    "03-knowledge/archives/data.db",
    "03-knowledge/locks/data/wheels/pkg.whl",
    "03-knowledge/locks/data/environment.json:ads",
    "coordination/04/K00/001/receipt.json",
    "git/research/v3/knowledge/../question.py",
    "git/research/v3/knowledge/test.py.",
    "git/research/v3/knowledge/CON.py",
    "git/research/v3/knowledge/example.jsonl",
])
def test_archive_refuses_paths_outside_backup_scope(path):
    with pytest.raises(backup.BackupError):
        local_backup.encode(HEAD, {path: b"content"})


def test_encoded_manifest_binds_full_payload_and_identity():
    encoded = local_backup.encode(HEAD, FILES)
    meta, observed = local_backup.decode(encoded)
    assert meta["head"] == HEAD
    assert observed == FILES

    with zipfile.ZipFile(io.BytesIO(encoded)) as source:
        manifest = source.read(local_backup.MANIFEST)
    fake = io.BytesIO()
    with zipfile.ZipFile(fake, "w") as receiver:
        receiver.writestr(local_backup.MANIFEST, manifest)
        for path, raw in FILES.items():
            receiver.writestr(path, raw.replace(b"42", b"41"))
    with pytest.raises(backup.BackupError):
        local_backup.decode(local_backup.NAMESPACE + fake.getvalue())


def test_tokens_rejected_without_logging_value():
    token = "synthetic-" + "A9Ab" * 12
    path = "git/research/v3/knowledge/generated.py"
    with pytest.raises(backup.BackupError) as failure:
        local_backup.encode(HEAD, {path: ('api_key = "' + token + '"').encode()})
    assert token not in str(failure.value)


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI profile needed")
def test_disk_readback_acl_tampering_and_exclusive_create(tmp_path):
    folder = tmp_path / "local"
    report = local_backup.create(folder, HEAD, FILES, fixture=True)
    encrypted = folder / local_backup.ENVELOPE
    assert report["files"] == 2
    assert report["synthetic_only"] is True
    assert report["acl_ok"] and report["full_readback"]
    assert report["key_custodian"] == "RV01"
    assert report["rv01_separate_dpapi_control"] is False
    assert report["media_3_2_1"] == "NOT_MET"
    assert report["release_eligible"] is False
    assert local_backup.verify_archive(folder)["sha256"] == report["sha256"]
    with pytest.raises(FileExistsError):
        local_backup.create(folder, HEAD, FILES, fixture=True)
    raw = encrypted.read_bytes()
    encrypted.write_bytes(raw[:len(raw)//2] + bytes([raw[len(raw)//2] ^ 1]) + raw[len(raw)//2+1:])
    with pytest.raises(backup.BackupError):
        local_backup.verify_archive(folder)


def test_reject_git_symlink_mode(monkeypatch, tmp_path):
    monkeypatch.setattr(local_backup, "_git", lambda _, *args:
                        b"120000 blob " + b"a" * 40 + b"\tresearch/v3/knowledge/link.py\0")
    with pytest.raises(backup.BackupError):
        local_backup.git_files(tmp_path, HEAD)
