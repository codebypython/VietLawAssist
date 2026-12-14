"""Rehearse local Windows recovery with generated fixture data.

The command accepts only a new directory beneath the owner-03 P0.7 evidence root.
DPAPI CurrentUser demonstrates protected local restore on this host. It is not
the encryption or key custody plan for a backup on independent media.
"""

from __future__ import annotations

import argparse
import base64
from contextlib import closing
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path, PureWindowsPath
import re
import secrets
import sqlite3
import subprocess
from time import perf_counter
from uuid import uuid4
import zipfile

from .recovery import no_links, publish


MAX_BYTES = 4 * 1024 * 1024
MANIFEST = "envelope.json"
ROLE_NAMES = {"release", "benchmark", "fixture_key"}
SYSTEM_SID = "S-1-5-18"
FIXTURE_RIGHTS = "synthetic_local_only"


class BackupError(ValueError):
    """A backup prerequisite or verification check failed."""


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(wintypes.BYTE))]


def _blob(data: bytes):
    buffer = (wintypes.BYTE * len(data)).from_buffer_copy(data)
    return Blob(len(data), buffer), buffer


def _dpapi(data: bytes, role: str, encrypt: bool) -> bytes:
    if os.name != "nt" or role not in ROLE_NAMES or not 0 < len(data) <= MAX_BYTES * 2:
        raise BackupError("DPAPI prerequisites")
    api = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    cmd = api.CryptProtectData if encrypt else api.CryptUnprotectData
    cmd.argtypes = [
        ctypes.POINTER(Blob),
        wintypes.LPCWSTR if encrypt else ctypes.c_void_p,
        ctypes.POINTER(Blob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(Blob),
    ]
    cmd.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    src, src_buffer = _blob(data)
    purpose, purpose_buffer = _blob(("vietlaw-v3-P0.7-fixture/" + role).encode("ascii"))
    dst = Blob()
    # Context binding is public. Windows protects DPAPI key material.
    ok = cmd(ctypes.byref(src), None, ctypes.byref(purpose), None, None, 1, ctypes.byref(dst))
    if not ok:
        raise BackupError(f"DPAPI rejected envelope ({ctypes.get_last_error()})")
    try:
        return ctypes.string_at(dst.data, dst.size)
    finally:
        kernel.LocalFree(dst.data)


def protect(data: bytes, role: str) -> bytes:
    return _dpapi(data, role, True)


def unprotect(data: bytes, role: str) -> bytes:
    return _dpapi(data, role, False)


def bytes_sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _check_member(name: str):
    if (
        not isinstance(name, str)
        or re.fullmatch(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)?", name) is None
        or PureWindowsPath(name).is_reserved()
        or name.casefold() == MANIFEST
    ):
        raise BackupError("unsafe member")


def _inventory(files: dict[str, bytes]) -> dict:
    casefolded = []
    if not files or len(files) > 32 or sum(len(v) for v in files.values()) > MAX_BYTES:
        raise BackupError("inventory limits")
    for name in files:
        _check_member(name)
        casefolded.append(name.casefold())
    if len(set(casefolded)) != len(casefolded):
        raise BackupError("colliding members")
    return {
        name: {"bytes": len(raw), "sha256": bytes_sha(raw)}
        for name, raw in sorted(files.items())
    }


def json_bytes(value: dict) -> bytes:
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n").encode()


def pack(role: str, files: dict[str, bytes]) -> bytes:
    if role not in ROLE_NAMES:
        raise BackupError("envelope role")
    index = _inventory(files)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as out:
        for name in index:
            out.writestr(name, files[name])
        out.writestr(MANIFEST, json_bytes({"role": role, "schema": 1, "members": index}))
    return stream.getvalue()


def unpack(raw: bytes, role: str, names: set[str]) -> dict[str, bytes]:
    if role not in ROLE_NAMES or not 0 < len(raw) <= MAX_BYTES * 2:
        raise BackupError("envelope role or size")
    for name in names:
        _check_member(name)
    names_with_manifest = names | {MANIFEST}
    try:
        with zipfile.ZipFile(io.BytesIO(raw), "r") as src:
            members = src.infolist()
            if (
                len(members) != len(names_with_manifest)
                or {entry.filename for entry in members} != names_with_manifest
                or len({entry.filename.casefold() for entry in members}) != len(members)
                or sum(entry.file_size for entry in members) > MAX_BYTES + 16 * 1024
                or src.getinfo(MANIFEST).file_size > 16 * 1024
            ):
                raise BackupError("archive inventory mismatch")
            index = json.loads(src.read(MANIFEST))
            if index.get("schema") != 1 or index.get("role") != role:
                raise BackupError("envelope role mismatch")
            files = {name: src.read(name) for name in sorted(names)}
    except (zipfile.BadZipFile, RuntimeError, UnicodeError, json.JSONDecodeError, AttributeError) as exc:
        raise BackupError("invalid archive") from exc
    if index.get("members") != _inventory(files):
        raise BackupError("archive digest mismatch")
    return files


def _run(args, *, env=None) -> str:
    result = subprocess.run(args, capture_output=True, timeout=15, check=False, env=env)
    if result.returncode:
        raise BackupError(f"{Path(args[0]).name} exit {result.returncode}")
    return result.stdout.decode("utf-8", errors="replace")


def _user_sid() -> str:
    current = _run(["whoami.exe", "/user", "/fo", "csv", "/nh"])
    matches = re.findall(r"S-1-(?:\d+-)+\d+", current)
    if len(matches) != 1:
        raise BackupError("could not establish current Windows principal")
    return matches[0]


def acl_check(path: Path) -> bool:
    """Verify ACL entries on the real filesystem, using SID values."""
    no_links(path)
    script = """
$ErrorActionPreference='Stop'
$path = $env:VLA_P07_ACL_PATH
$isDir = [IO.Directory]::Exists($path)
$acl = if ($isDir) { [IO.Directory]::GetAccessControl($path) } else { [IO.File]::GetAccessControl($path) }
$rules = @($acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]))
$rulesOk = ($rules.Count -eq 2) -and
    (@($rules | Where-Object { $_.IdentityReference.Value -eq 'S-1-5-18' }).Count -eq 1) -and
    (@($rules | Where-Object { $_.IdentityReference.Value -eq $env:VLA_P07_ACL_OWNER }).Count -eq 1) -and
    (@($rules | Where-Object { $_.AccessControlType -ne 'Allow' -or
        $_.FileSystemRights -ne [Security.AccessControl.FileSystemRights]::FullControl }).Count -eq 0)
if ($rulesOk -and (!$isDir -or $acl.AreAccessRulesProtected)) { 'verified' }
"""
    env = dict(os.environ, VLA_P07_ACL_PATH=str(path), VLA_P07_ACL_OWNER=_user_sid())
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return _run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                env=env).strip() == "verified"


def _private_directory(path: Path):
    no_links(path)
    path.mkdir()
    _run([
        "icacls.exe", str(path), "/inheritance:r", "/grant:r",
        f"*{_user_sid()}:(OI)(CI)F", f"*{SYSTEM_SID}:(OI)(CI)F",
    ])
    if not acl_check(path):
        raise BackupError("directory ACL was not restricted")


def _write(path: Path, data: bytes):
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def restore(ciphertext: bytes, role: str, expected: set[str], destination: Path) -> dict:
    no_links(destination)
    if os.path.lexists(destination):
        raise FileExistsError(destination)
    files = unpack(unprotect(ciphertext, role), role, expected)
    stage = destination.with_name(f".stage-{uuid4().hex}")
    _private_directory(stage)
    for name, raw in files.items():
        _write(stage / name, raw)
    # Check before publishing a path and read independently from disk after rename.
    if _inventory({p.name: p.read_bytes() for p in stage.iterdir()}) != _inventory(files):
        raise BackupError("staging readback mismatch")
    stage.rename(destination)
    from_disk = _inventory({p.name: p.read_bytes() for p in destination.iterdir()})
    if from_disk != _inventory(files) or not acl_check(destination):
        raise BackupError("restored inventory or ACL mismatch")
    return from_disk


def _fixture(database: Path) -> dict:
    with closing(sqlite3.connect(database)) as db:
        db.executescript("""
        PRAGMA user_version = 1;
        PRAGMA foreign_keys = ON;
        CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE law(id TEXT PRIMARY KEY, title TEXT NOT NULL);
        CREATE TABLE clause(id TEXT PRIMARY KEY, law_id TEXT NOT NULL REFERENCES law(id));
        CREATE VIRTUAL TABLE passage USING fts5(body, tokenize='unicode61');
        INSERT INTO metadata VALUES ('rights', 'synthetic_local_only'), ('as_of', '2026-12-14');
        INSERT INTO law VALUES ('fake-law-1', 'Điều minh họa');
        INSERT INTO clause VALUES ('fake-clause-1', 'fake-law-1');
        INSERT INTO passage VALUES ('Minh họa kiểm thử phục hồi');
        """)
        db.commit()
    raw = database.read_bytes()
    row = {
        "id": "synthetic-release-demo",
        "split": "dev",
        "synthetic": True,
        "as_of": "2026-12-14",
        "citation": "fake-clause-1",
        "rights": FIXTURE_RIGHTS,
    }
    return {
        "dataset.jsonl": json_bytes(row),
        "corpus.sqlite": raw,
        "rubric.json": json_bytes({"version": 1, "points": 10, "synthetic": True}),
    }


def _check_sqlite(directory: Path) -> dict:
    path = directory / "corpus.sqlite"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        integrity = db.execute("PRAGMA quick_check").fetchone()[0]
        foreign = db.execute("PRAGMA foreign_key_check").fetchall()
        schema = db.execute("PRAGMA user_version").fetchone()[0]
        fts_hits = db.execute("SELECT count(*) FROM passage WHERE passage MATCH ?",
                              ("phục",)).fetchone()[0]
        metadata = dict(db.execute("SELECT key, value FROM metadata"))
        row = json.loads((directory / "dataset.jsonl").read_bytes())
        target = db.execute("SELECT id FROM clause WHERE id = ?", (row["citation"],)).fetchone()
        if (integrity != "ok" or foreign or fts_hits != 1 or schema != 1 or not target
                or row["split"] != "dev" or row["synthetic"] is not True
                or row["rights"] != FIXTURE_RIGHTS or row["rights"] != metadata["rights"]
                or row["as_of"] != metadata["as_of"] or row["as_of"] != "2026-12-14"):
            raise BackupError("restored SQLite or fixture semantics mismatch")
        return {
            "quick_check": integrity, "foreign_key_violations": len(foreign), "fts_hits": fts_hits,
            "fixture_rows": 1, "user_version": schema, **metadata,
        }


def rehearse(location: Path) -> dict:
    started = perf_counter()
    _private_directory(location)
    for directory in ("original", "encrypted", "restore"):
        _private_directory(location / directory)

    original = location / "original"
    release = _fixture(original / "corpus.sqlite")
    fake_nonce = secrets.token_bytes(32)
    fixture_groups = {
        "release": release,
        "benchmark": {
            "prompts.jsonl": json_bytes({"id": "fake-benchmark-1", "text": "Ca thử giả."}),
            "rubric.json": json_bytes({"id": "fake-benchmark-1", "points": 10}),
        },
        "fixture_key": {"nonce.bin": fake_nonce},
    }
    groups = {}
    for role, files in fixture_groups.items():
        archive = location / "encrypted" / f"{role}.dpapi"
        raw = protect(pack(role, files), role)
        _write(archive, raw)
        encrypted = archive.read_bytes()
        if bytes_sha(encrypted) != bytes_sha(raw) or not acl_check(archive):
            raise BackupError("encrypted archive readback or file ACL mismatch")
        restored = location / "restore" / role
        expected = _inventory(files)
        if restore(encrypted, role, set(files), restored) != expected:
            raise BackupError("source versus restoration digest mismatch")
        groups[role] = {
            "archive_sha256": bytes_sha(encrypted), "archive_bytes": len(encrypted),
            "files_checked": len(expected),
            "restored_bytes": sum(entry["bytes"] for entry in expected.values()),
            "files": expected if role == "release" else None,
        }
    sqlite = _check_sqlite(location / "restore" / "release")
    return {
        "drill": location.name, "utc": datetime.now(timezone.utc).isoformat(),
        "synthetic_only": True, "same_machine_only": True, "status_3_2_1": "NOT_MET",
        "checks_passed": True, "groups": groups, "sqlite": sqlite,
        "acl": {"identity": "current Windows account + SYSTEM", "protected_directories": True,
                "cross_account_process_test": False, "isolates_other_sessions_same_account": False},
        "encryption": "Windows DPAPI CurrentUser, synthetic restore on original Windows profile",
        "transfer": False, "usage_scope": FIXTURE_RIGHTS,
        "wall_seconds": round(perf_counter() - started, 3),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drill-id", required=True)
    args = parser.parse_args()
    if re.fullmatch(r"[0-9]{3,}", args.drill_id) is None:
        parser.error("drill ID requires at least three digits")
    root = Path.home() / ".codex/vietlaw-v3/03-knowledge"
    evidence = root / "evidence/P0.7"
    no_links(evidence)
    if not evidence.is_dir():
        parser.error("P0.7 evidence root missing")
    report_path = root / "restore-fixture.json"
    no_links(report_path)
    if os.path.lexists(report_path):
        parser.error("restore report already exists")
    report = rehearse(evidence / ("drill-" + args.drill_id))
    publish(report_path, report)
    print(json_bytes(report).decode("utf-8").rstrip())


if __name__ == "__main__":
    main()
