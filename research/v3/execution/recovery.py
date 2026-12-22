"""Exercise the E07 backup and recovery procedure with synthetic data."""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time
import zipfile

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"VLA-E07-1\x00"
NONCE_SIZE = 12
MAX_PAYLOAD_BYTES = 16 * 1024 * 1024
FIXTURE_FILES = {
    "source.bundle",
    "environment.lock",
    "checkpoint.json",
    "run-config.json",
    "fixture-receipt.json",
    "app.sqlite3",
}


class BackupError(ValueError):
    """The backup failed integrity validation or its restore destination was unsafe."""


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json_bytes(value: dict) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode("utf-8")


def _inventory(files: dict[str, bytes]) -> dict:
    return {
        name: {"bytes": len(contents), "sha256": _sha(contents)}
        for name, contents in sorted(files.items())
    }


def seal(files: dict[str, bytes], key: bytes) -> bytes:
    """Encrypt a constrained fixture archive with a fresh AES-GCM nonce."""

    if set(files) != FIXTURE_FILES or any(type(data) is not bytes for data in files.values()):
        raise BackupError("fixture inventory does not match")
    if sum(map(len, files.values())) > MAX_PAYLOAD_BYTES:
        raise BackupError("fixture exceeds the drill size limit")
    if len(key) != 32:
        raise BackupError("a 256-bit key is required")
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_STORED) as pack:
        for name, contents in sorted(files.items()):
            pack.writestr(name, contents)
        pack.writestr("manifest.json", _json_bytes(_inventory(files)))
    nonce = os.urandom(NONCE_SIZE)
    header = MAGIC + nonce
    return header + AESGCM(key).encrypt(nonce, payload.getvalue(), header)


def _decrypt(box: bytes, key: bytes, expected_sha256: str) -> dict[str, bytes]:
    header_size = len(MAGIC) + NONCE_SIZE
    if not header_size + 16 <= len(box) <= MAX_PAYLOAD_BYTES + 16 * 1024:
        raise BackupError("invalid encrypted fixture size")
    if len(key) != 32 or not box.startswith(MAGIC):
        raise BackupError("invalid encrypted fixture header or key length")
    if _sha(box) != expected_sha256:
        raise BackupError("encrypted backup SHA-256 mismatch")
    try:
        plain = AESGCM(key).decrypt(box[len(MAGIC):header_size], box[header_size:], box[:header_size])
    except InvalidTag as error:
        raise BackupError("encrypted backup authentication failed") from error

    try:
        with zipfile.ZipFile(io.BytesIO(plain)) as pack:
            names = pack.namelist()
            if len(names) != len(FIXTURE_FILES) + 1 or set(names) != FIXTURE_FILES | {"manifest.json"}:
                raise BackupError("archive inventory does not match")
            infos = pack.infolist()
            if any(info.compress_type != zipfile.ZIP_STORED for info in infos) or (
                sum(info.file_size for info in infos) > MAX_PAYLOAD_BYTES + 8 * 1024
            ):
                raise BackupError("unsupported fixture archive")
            files = {name: pack.read(name) for name in FIXTURE_FILES}
            manifest = pack.read("manifest.json")
    except (zipfile.BadZipFile, RuntimeError) as error:
        raise BackupError("invalid fixture archive") from error
    try:
        expected = json.loads(manifest)
    except ValueError as error:
        raise BackupError("invalid fixture manifest") from error
    if not isinstance(expected, dict) or set(expected) != FIXTURE_FILES or manifest != _json_bytes(expected):
        raise BackupError("fixture manifest inventory or encoding does not match")
    for name, measured in _inventory(files).items():
        if expected[name] != measured:
            raise BackupError(f"fixture file hash or size mismatch for {name}")
    return files


def _is_link(path: Path) -> bool:
    attributes = getattr(path.lstat(), "st_file_attributes", 0)
    return path.is_symlink() or bool(attributes & 1024)  # Windows reparse point


def restore(box: bytes, destination: Path, *, key: bytes, expected_sha256: str) -> dict:
    """Validate and restore all fixture bytes into a newly created directory."""

    files = _decrypt(box, key, expected_sha256)
    for ancestor in destination.absolute().parent.parents:
        if _is_link(ancestor):
            raise BackupError("restore path has a symlink or reparse point")
    if _is_link(destination.absolute().parent):
        raise BackupError("restore parent has a symlink or reparse point")
    try:
        destination.mkdir()
    except FileExistsError as error:
        raise BackupError("restore destination already exists") from error
    created = []
    try:
        for name, contents in sorted(files.items()):
            path = destination / name
            with path.open("xb") as handle:
                created.append(path)
                handle.write(contents)
                handle.flush()
                os.fsync(handle.fileno())
        actual = _inventory({path.name: path.read_bytes() for path in created})
        if actual != _inventory(files):
            raise BackupError("restored file hash mismatch")
    except BaseException:
        for path in created:
            path.unlink()
        destination.rmdir()
        raise
    return actual


def _git(repo: Path, *args: str) -> str:
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        check=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=45,
    )
    return result.stdout.strip()


def _advance(state: dict) -> dict:
    """One integer update for the synthetic optimizer and RNG state."""

    next_rng = (97 * state["rng"] + 19) % 65537
    next_momentum = (state["momentum"] * 2 + next_rng % 31) // 3
    return {
        "step": state["step"] + 1,
        "weight": state["weight"] - next_momentum,
        "rng": next_rng,
        "momentum": next_momentum,
    }


def _fixture_db(source: Path, target: Path) -> None:
    with closing(sqlite3.connect(source)) as db, closing(sqlite3.connect(target)) as backup:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript(
            """
            PRAGMA user_version = 2;
            CREATE TABLE evolution (generation INTEGER NOT NULL);
            INSERT INTO evolution VALUES (8);
            CREATE TABLE history (id TEXT PRIMARY KEY);
            INSERT INTO history VALUES ('synthetic-after-cutover');
            CREATE TABLE sessions (id TEXT PRIMARY KEY, revoked INTEGER NOT NULL);
            INSERT INTO sessions VALUES ('synthetic-session', 1);
            CREATE TABLE recovery (id TEXT PRIMARY KEY, consumed INTEGER NOT NULL);
            INSERT INTO recovery VALUES ('synthetic-code-id', 1);
            """
        )
        db.backup(backup)


def _verify_db(restored: Path) -> dict:
    with closing(sqlite3.connect(restored)) as db:
        integrity = db.execute("PRAGMA quick_check").fetchall() == [("ok",)]
        if not integrity or db.execute("PRAGMA user_version").fetchone() != (2,):
            raise BackupError("restored application database failed integrity or schema checks")
        generation = db.execute("SELECT generation FROM evolution").fetchone()[0]
        history = db.execute("SELECT id FROM history").fetchall() == [("synthetic-after-cutover",)]
        revocation = db.execute("SELECT revoked FROM sessions").fetchall() == [(1,)]
        consumption = db.execute("SELECT consumed FROM recovery").fetchall() == [(1,)]
        if generation != 8 or not all((history, revocation, consumption)):
            raise BackupError("restored application invariants failed")
        db.execute("UPDATE evolution SET generation = 9")
        db.commit()
    with closing(sqlite3.connect(restored)) as db:
        reopened = db.execute("SELECT generation FROM evolution").fetchone()[0]
        if reopened != 9:
            raise BackupError("new write is missing after reopen")
    return {
        "restored_generation": generation,
        "readback_after_restart_generation": reopened,
        "history_preserved": history,
        "revocation_preserved": revocation,
        "recovery_code_consumption_preserved": consumption,
        "integrity_ok": integrity,
    }


def _exclusive_write(path: Path, data: bytes) -> None:
    with path.open("xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def run_drill(workspace: Path) -> dict:
    """Back up a new Git and application fixture and verify them after restore."""

    started = time.perf_counter()
    work_repo = workspace / "fixture-source"
    work_repo.mkdir()
    _git(work_repo, "init", "--quiet", "--initial-branch=fixture")
    (work_repo / "demo.txt").write_text("Synthetic E07 repository\n", encoding="utf-8")
    _git(work_repo, "add", "demo.txt")
    _git(work_repo, "-c", "user.name=E07 Fixture", "-c", "user.email=e07@example.invalid", "commit", "-qm", "fixture")
    git_sha = _git(work_repo, "rev-parse", "HEAD")
    bundle = workspace / "source.bundle"
    _git(work_repo, "bundle", "create", str(bundle.resolve()), "refs/heads/fixture")

    snapshot = workspace / "app-backup.sqlite3"
    _fixture_db(workspace / "app-source.sqlite3", snapshot)
    initial = {"step": 0, "rng": 23, "weight": 100, "momentum": 0}
    state = initial
    for _ in range(3):
        state = _advance(state)
    lock = b"# Synthetic E07 lock fixture\nfixture-runtime==0.0.0\n"
    config = _json_bytes({"seed": 23, "source_sha": git_sha, "lock_sha256": _sha(lock), "fixture_only": True})
    checkpoint = _json_bytes({"state": state, "config_sha256": _sha(config)})
    receipt = _json_bytes(
        {
            "id": "E07-SYNTHETIC",
            "config_sha256": _sha(config),
            "checkpoint_sha256": _sha(checkpoint),
            "app_sha256": _sha(snapshot.read_bytes()),
        }
    )
    files = {
        "source.bundle": bundle.read_bytes(),
        "environment.lock": lock,
        "checkpoint.json": checkpoint,
        "run-config.json": config,
        "fixture-receipt.json": receipt,
        "app.sqlite3": snapshot.read_bytes(),
    }

    key = AESGCM.generate_key(bit_length=256)
    encrypted = seal(files, key)
    encrypted_sha256 = _sha(encrypted)
    archive_path = workspace / "synthetic-backup.vlae07"
    _exclusive_write(archive_path, encrypted)
    ciphertext = archive_path.read_bytes()
    target = workspace / "restored"
    inventory = restore(ciphertext, target, key=key, expected_sha256=encrypted_sha256)
    changed = ciphertext[:-1] + bytes([ciphertext[-1] ^ 1])
    try:
        restore(changed, workspace / "must-not-exist", key=key, expected_sha256=_sha(changed))
    except BackupError as error:
        if "authentication" not in str(error):
            raise
    else:
        raise BackupError("modified backup was restored")

    clean_bare = workspace / "bundle-verification.git"
    clean_bare.mkdir()
    _git(clean_bare, "init", "--bare", "--quiet")
    restored_bundle = str((target / "source.bundle").resolve())
    _git(clean_bare, "bundle", "verify", restored_bundle)
    checkout = workspace / "restored-code"
    _git(workspace, "clone", "--quiet", "--branch", "fixture", restored_bundle, str(checkout.resolve()))
    _git(checkout, "fsck", "--full")
    restored_sha = _git(checkout, "rev-parse", "HEAD")
    if restored_sha != git_sha:
        raise BackupError("restored Git SHA mismatch")

    restored_config = (target / "run-config.json").read_bytes()
    restored_checkpoint = (target / "checkpoint.json").read_bytes()
    if json.loads(restored_config)["lock_sha256"] != _sha((target / "environment.lock").read_bytes()):
        raise BackupError("restored environment lock does not match the run configuration")
    record = json.loads(restored_checkpoint)
    restored_state = record["state"]
    expected_next = initial
    for _ in range(4):
        expected_next = _advance(expected_next)
    next_state = _advance(restored_state)
    if record["config_sha256"] != _sha(restored_config) or next_state != expected_next:
        raise BackupError("restored checkpoint cannot continue from step 3")
    restored_receipt = json.loads((target / "fixture-receipt.json").read_bytes())
    if restored_receipt != {
        "id": "E07-SYNTHETIC",
        "config_sha256": _sha(restored_config),
        "checkpoint_sha256": _sha(restored_checkpoint),
        "app_sha256": _sha((target / "app.sqlite3").read_bytes()),
    }:
        raise BackupError("restored fixture receipt does not match")
    app_readback = workspace / "app-readback.sqlite3"
    _exclusive_write(app_readback, (target / "app.sqlite3").read_bytes())
    db_report = _verify_db(app_readback)

    return {
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "fixture_only": True,
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "archive": {"name": archive_path.name, "sha256": encrypted_sha256, "bytes": archive_path.stat().st_size},
        "restored_inventory_before_write_check": inventory,
        "git": {"source_sha": git_sha, "restored_sha": restored_sha, "bundle_verify": 0, "fsck": 0},
        "checkpoint": {"restored_step": restored_state["step"], "next_step": next_state["step"], "matches_reference": True},
        "application": db_report,
        "receipt_verified": True,
        "corruption_rejected": True,
        "independent_media_verified": False,
        "key_retention": "Ephemeral and memory-only. Re-run the fixture to generate and restore a new archive.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path, help="New local directory to hold the synthetic fixture.")
    args = parser.parse_args()
    args.workspace.mkdir()
    report = run_drill(args.workspace)
    report_path = args.workspace.parent / "restore-smoke.json"
    _exclusive_write(report_path, _json_bytes(report))
    print(report_path)


if __name__ == "__main__":
    main()
