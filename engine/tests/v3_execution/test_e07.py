import hashlib
import io
import zipfile

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from research.v3.execution import recovery


def sample_files() -> dict[str, bytes]:
    return {
        "source.bundle": b"fixture bundle",
        "environment.lock": b"fixture env lock",
        "checkpoint.json": b"fixture checkpoint",
        "run-config.json": b"fixture run config",
        "fixture-receipt.json": b"fixture receipt",
        "app.sqlite3": b"fixture DB",
    }


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_round_trip_checks_every_byte_and_preserves_sources(tmp_path):
    key = AESGCM.generate_key(bit_length=256)
    files = sample_files()
    box = recovery.seal(files, key)
    assert box != recovery.seal(files, key)
    assert files["environment.lock"] not in box
    destination = tmp_path / "restore"
    assert recovery.restore(box, destination, key=key, expected_sha256=digest(box)) == {
        name: {"sha256": digest(contents), "bytes": len(contents)}
        for name, contents in files.items()
    }
    assert {file.name: file.read_bytes() for file in destination.iterdir()} == files


@pytest.mark.parametrize("error", ["wrong-key", "bad-digest", "tampered", "truncated"])
def test_rejects_invalid_envelope_without_leaving_restore(tmp_path, error):
    key = AESGCM.generate_key(bit_length=256)
    box = recovery.seal(sample_files(), key)
    expected = digest(box)
    if error == "wrong-key":
        key = AESGCM.generate_key(bit_length=256)
    elif error == "bad-digest":
        expected = "0" * 64
    elif error == "tampered":
        box = box[:-1] + bytes([box[-1] ^ 1])
        expected = digest(box)
    else:
        box = box[:15]
        expected = digest(box)
    destination = tmp_path / "restore"
    with pytest.raises(recovery.BackupError):
        recovery.restore(box, destination, key=key, expected_sha256=expected)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("unexpected", ["../outside.txt", "App.sqlite3", "foreign.bin"])
def test_seal_has_an_exact_fixture_allowlist(unexpected):
    key = AESGCM.generate_key(bit_length=256)
    with pytest.raises(recovery.BackupError):
        recovery.seal({**sample_files(), unexpected: b"disallowed"}, key)


def test_seal_rejects_missing_fixture():
    key = AESGCM.generate_key(bit_length=256)
    files = sample_files()
    del files["environment.lock"]
    with pytest.raises(recovery.BackupError):
        recovery.seal(files, key)


def test_restore_rejects_authenticated_ciphertext_with_wrong_file_inventory(tmp_path):
    key = AESGCM.generate_key(bit_length=256)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("manifest.json", b"{}")
        archive.writestr("../escaped", b"test")
    header = recovery.MAGIC + bytes(range(12))
    box = header + AESGCM(key).encrypt(header[-12:], stream.getvalue(), header)
    destination = tmp_path / "restore"
    with pytest.raises(recovery.BackupError):
        recovery.restore(box, destination, key=key, expected_sha256=digest(box))
    assert list(tmp_path.iterdir()) == []


def test_restore_rejects_authenticated_ciphertext_with_stale_inner_hash(tmp_path):
    key = AESGCM.generate_key(bit_length=256)
    files = sample_files()
    box = recovery.seal(files, key)
    cutoff = len(recovery.MAGIC) + 12
    header = box[:cutoff]
    original = AESGCM(key).decrypt(header[-12:], box[cutoff:], header)
    stream = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(original)) as old, zipfile.ZipFile(stream, "w") as new:
        for name in old.namelist():
            contents = b"tampered checkpoint" if name == "checkpoint.json" else old.read(name)
            new.writestr(name, contents)
    header = recovery.MAGIC + bytes(reversed(range(12)))
    changed = header + AESGCM(key).encrypt(header[-12:], stream.getvalue(), header)
    destination = tmp_path / "restore"
    with pytest.raises(recovery.BackupError, match="checkpoint.json"):
        recovery.restore(changed, destination, key=key, expected_sha256=digest(changed))
    assert list(tmp_path.iterdir()) == []


def test_restore_refuses_existing_destination(tmp_path):
    key = AESGCM.generate_key(bit_length=256)
    box = recovery.seal(sample_files(), key)
    marker = tmp_path / "old"
    marker.write_bytes(b"preserve")
    with pytest.raises(recovery.BackupError, match="exists"):
        recovery.restore(box, tmp_path, key=key, expected_sha256=digest(box))
    assert marker.read_bytes() == b"preserve"


def test_full_drill_uses_git_fresh_db_and_checkpoint_readback(tmp_path):
    report = recovery.run_drill(tmp_path)
    assert report["fixture_only"]
    assert report["git"]["source_sha"] == report["git"]["restored_sha"]
    assert report["git"]["bundle_verify"] == report["git"]["fsck"] == 0
    assert report["checkpoint"] == {"restored_step": 3, "next_step": 4, "matches_reference": True}
    assert report["application"]["restored_generation"] == 8
    assert report["application"]["readback_after_restart_generation"] == 9
    assert report["application"]["revocation_preserved"]
    assert report["application"]["recovery_code_consumption_preserved"]
    assert report["application"]["history_preserved"]
    assert report["application"]["integrity_ok"]
    snapshot = (tmp_path / "restored" / "app.sqlite3").read_bytes()
    assert digest(snapshot) == report["restored_inventory_before_write_check"]["app.sqlite3"]["sha256"]
    assert report["receipt_verified"]
    assert report["corruption_rejected"]
    assert report["independent_media_verified"] is False
    assert "key" not in {path.name for path in tmp_path.rglob("*")}
