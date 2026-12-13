"""Create a same-host encrypted snapshot of the owner-03 technical record.

Use the existing Windows CurrentUser DPAPI protection. The snapshot can be
read back for verification. The only filesystem restore uses synthetic data.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import subprocess
from uuid import uuid4
import zipfile

from .backup import (
    BackupError,
    _private_directory,
    _write,
    acl_check,
    bytes_sha,
    json_bytes,
    protect,
    rehearse,
    unprotect,
)
from .recovery import (
    PLAN,
    checked_path,
    check_git_paths,
    load_json,
    no_links,
    unique,
    verify,
)

MANIFEST = "backup-manifest.json"
ENVELOPE = "checkpoint.dpapi"
NAMESPACE = b"VLA-03 local checkpoint/1\0"
MAX_TOTAL_BYTES = 4 * 1024 * 1024
MAX_MEMBERS = 512
MAX_MANIFEST = 128 * 1024
HEAD_HASH = re.compile(r"[0-9a-f]{40}")
SAFE_COMPONENT = re.compile(r"[A-Za-z0-9_.+-]+")
GIT_PATH = re.compile(r"git/(?:research/v3/knowledge|engine/tests/v3_knowledge)/[A-Za-z0-9_./+-]+\.py")
RECEIPT_PATH = re.compile(r"coordination/03/(?:K[0-9]{2}|P0\.[0-9]+)/[0-9]{3,}/receipt\.json")
PROFILES = ("data", "scorer", "tokenizer-cpu")
LOCK_NAMES = ("requirements.txt", "environment.json", "freeze.txt", "pip-check.txt")
TECHNICAL_FILES = (
    "STATE.json", "CHECKPOINT.md", "NEXT-ACTION.md", "BLOCKERS.md",
    "DECISIONS.md", "RELEASE-INDEX.json", "QUALITY-LEDGER.jsonl", "branch-start.json",
    "backup-policy.json", "restore-fixture.json", "profiles.json", "coverage-8.json",
    "tokenizer-probe.json", "exclusions.json", "rubric.lock", "protocol.lock", "split.lock",
    "evidence/current-suite.json",
)
REDACTED_INVENTORY = "03-knowledge/inventory-rights.summary.json"
ALLOWED = (
    {f"03-knowledge/{name}" for name in TECHNICAL_FILES}
    | {f"03-knowledge/locks/{profile}/{name}" for profile in PROFILES for name in LOCK_NAMES}
    | {"02-planning/PLAN-MANIFEST.json", REDACTED_INVENTORY}
)
# The allowlist is the content boundary. These patterns also catch common
# accidental credential literals in otherwise eligible code and JSON.
SECRET_PATTERNS = (
    re.compile(rb"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----"),
    re.compile(rb"(?i)(?:gh[pousr]_[A-Za-z0-9]{28,}|github_pat_[A-Za-z0-9_]{30,}|sk-(?:proj-)?[A-Za-z0-9_-]{25,})"),
    re.compile(rb"""(?i)\b(?:api[_-]?key|access[_-]?token|client[_-]?secret|password)\b["']?\s*[:=]\s*["'][^\r\n"']{24,}["']"""),
)


def member_ok(name: str) -> bool:
    if not isinstance(name, str):
        return False
    if any(not SAFE_COMPONENT.fullmatch(part) or part.endswith(".")
           or PureWindowsPath(part).is_reserved() for part in name.split("/")):
        return False
    return bool(name in ALLOWED or GIT_PATH.fullmatch(name) or RECEIPT_PATH.fullmatch(name))


def inventory(files: dict[str, bytes]) -> dict:
    if (not files or len(files) > MAX_MEMBERS
            or len(files) != len({name.casefold() for name in files})):
        raise BackupError("invalid snapshot inventory")
    if sum(len(raw) for raw in files.values()) > MAX_TOTAL_BYTES:
        raise BackupError("snapshot exceeds the local envelope limit")
    rows = {}
    for name, raw in sorted(files.items()):
        if not member_ok(name):
            raise BackupError("member outside technical backup scope")
        if b"\0" in raw or any(pattern.search(raw) for pattern in SECRET_PATTERNS):
            raise BackupError("potential credential or binary member in snapshot")
        rows[name] = {"bytes": len(raw), "sha256": bytes_sha(raw)}
    return rows


def encode(head: str, files: dict[str, bytes], *, fixture: bool = False) -> bytes:
    if not HEAD_HASH.fullmatch(head):
        raise BackupError("invalid Git HEAD")
    index = json_bytes({"schema": 1, "kind": "owner-03-local-checkpoint",
                        "head": head, "synthetic_only": fixture, "members": inventory(files)})
    if len(index) > MAX_MANIFEST:
        raise BackupError("snapshot manifest is too large")
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(MANIFEST, index)
        for name, raw in sorted(files.items()):
            archive.writestr(name, raw)
    return NAMESPACE + stream.getvalue()


def _parse_index(raw: bytes) -> dict:
    index = json.loads(raw, object_pairs_hook=unique)
    if (not isinstance(index, dict)
            or set(index) != {"schema", "kind", "head", "synthetic_only", "members"}
            or type(index["schema"]) is not int or index["schema"] != 1
            or index["kind"] != "owner-03-local-checkpoint"
            or not isinstance(index["head"], str) or not HEAD_HASH.fullmatch(index["head"])
            or type(index["synthetic_only"]) is not bool or not isinstance(index["members"], dict)):
        raise BackupError("snapshot manifest mismatch")
    return index


def decode(raw: bytes) -> tuple[dict, dict[str, bytes]]:
    if not raw.startswith(NAMESPACE) or len(raw) > MAX_TOTAL_BYTES + MAX_MANIFEST + 96 * 1024:
        raise BackupError("snapshot format or length")
    try:
        with zipfile.ZipFile(io.BytesIO(raw[len(NAMESPACE):])) as archive:
            items = archive.infolist()
            names = {row.filename for row in items}
            if (len(items) > MAX_MEMBERS + 1 or len(names) != len(items)
                    or len({name.casefold() for name in names}) != len(items)
                    or MANIFEST not in names or any(not member_ok(n) for n in names - {MANIFEST})
                    or archive.getinfo(MANIFEST).file_size > MAX_MANIFEST
                    or sum(i.file_size for i in items if i.filename != MANIFEST) > MAX_TOTAL_BYTES):
                raise BackupError("snapshot member names or sizes")
            meta = _parse_index(archive.read(MANIFEST))
            if set(meta["members"]) != names - {MANIFEST}:
                raise BackupError("snapshot member inventory mismatch")
            files = {name: archive.read(name) for name in sorted(meta["members"])}
    except BackupError:
        raise
    except (zipfile.BadZipFile, ValueError, UnicodeError, RuntimeError, OSError) as exc:
        raise BackupError("snapshot readback failed") from exc
    if meta["members"] != inventory(files):
        raise BackupError("snapshot digest or length mismatch")
    return meta, files


def _git(workspace: Path, *args: str) -> bytes:
    result = subprocess.run(["git", "--no-optional-locks", "-C", str(workspace), *args],
                            capture_output=True, check=False, timeout=30)
    if result.returncode:
        raise BackupError("could not read owner-03 Git snapshot")
    return result.stdout


def git_files(workspace: Path, head: str) -> dict[str, bytes]:
    files = {}
    for row in _git(workspace, "ls-tree", "-rz", head, "--", "research/v3/knowledge",
                    "engine/tests/v3_knowledge").rstrip(b"\0").split(b"\0"):
        kind, name = row.split(b"\t", maxsplit=1)
        mode, obj_type, oid = kind.decode("ascii").split()
        relative = name.decode("utf-8")
        check_git_paths([relative])
        target = "git/" + relative
        if mode not in {"100644", "100755"} or obj_type != "blob" or not member_ok(target):
            raise BackupError("Git contains a non-code or non-regular owner-03 path")
        # Read immutable Git blobs. Worktree buffers and untracked items never enter the snapshot.
        files[target] = _git(workspace, "cat-file", "blob", oid)
    return files


def allowed_inventory(base: Path) -> bytes:
    path = checked_path(base, "03-knowledge/inventory-rights.json")
    value = load_json(path)
    decisions = []
    for row in value["sources"]:
        rid = row["source_id"]
        if not isinstance(rid, str) or not SAFE_COMPONENT.fullmatch(rid):
            raise BackupError("invalid source ID in rights metadata")
        rights = row["rights"]
        allowed = rights["store"]
        if allowed["status"] != "ALLOWED" or "inventory_metadata" not in allowed["scope"]:
            continue
        fields = {key: rights[key]["status"] for key in ("read", "store", "train", "cloud", "distribute")}
        if not set(fields.values()) <= {"ALLOWED", "DENIED", "UNKNOWN"}:
            raise BackupError("invalid status in rights metadata")
        pin = row.get("sha256") or row["expected_sha256"]
        if not isinstance(pin, str) or not re.fullmatch(r"[a-f0-9]{64}", pin):
            raise BackupError("invalid source fingerprint in rights metadata")
        decisions.append({"source_id": rid, "source_sha256": pin, "actions": fields})
    return json_bytes({"scope": "inventory_metadata", "sources": decisions})


def collect(workspace: Path, base: Path) -> tuple[str, dict[str, bytes]]:
    no_links(workspace)
    result = verify(workspace, base)
    if result["dirty"]:
        raise BackupError("finish committing owner-03 files before capturing a snapshot")
    state = load_json(checked_path(base, "03-knowledge/STATE.json"))
    for task in ("K00", "K05", "P0.7"):
        if state["tasks"][task]["state"] != "PASS":
            raise BackupError("backup prerequisite is not verified")
    evaluation = load_json(checked_path(base, "03-knowledge/restore-fixture.json"))
    if evaluation.get("synthetic_only") is not True or evaluation.get("checks_passed") is not True:
        raise BackupError("verified synthetic restore prerequisite is missing")

    metadata = {path: checked_path(base, path).read_bytes()
                for path in sorted(ALLOWED - {REDACTED_INVENTORY})}
    metadata[REDACTED_INVENTORY] = allowed_inventory(base)
    for name, task in state["tasks"].items():
        if task["receipt_sha256"] is None:
            continue
        path = f"coordination/03/{name}/{task['attempt']}/receipt.json"
        raw = checked_path(base, path).read_bytes()
        if bytes_sha(raw) != task["receipt_sha256"]:
            raise BackupError("receipt changed during capture")
        metadata[path] = raw
    if json.loads(metadata["03-knowledge/STATE.json"]) != state or state["head"] != result["head"]:
        raise BackupError("checkpoint changed during capture")
    files = metadata | git_files(workspace, result["head"])
    if (_git(workspace, "rev-parse", "HEAD").decode("ascii").strip() != result["head"]
            or _git(workspace, "status", "--porcelain")
            or checked_path(base, "03-knowledge/STATE.json").read_bytes()
            != metadata["03-knowledge/STATE.json"]):
        raise BackupError("worktree or checkpoint changed during capture")
    return result["head"], files


def _verified(folder: Path) -> tuple[dict, dict[str, bytes]]:
    no_links(folder)
    if not folder.is_dir() or {i.name for i in folder.iterdir()} != {ENVELOPE} or not acl_check(folder):
        raise BackupError("snapshot folder inventory or ACL mismatch")
    target = folder / ENVELOPE
    no_links(target)
    node = target.lstat()
    if (not stat.S_ISREG(node.st_mode) or node.st_nlink != 1
            or node.st_size > (MAX_TOTAL_BYTES + MAX_MANIFEST) * 2 or not acl_check(target)):
        raise BackupError("snapshot file type, size or ACL mismatch")
    ciphertext = target.read_bytes()
    meta, members = decode(unprotect(ciphertext, "release"))
    result = {
        "utc": datetime.now(timezone.utc).isoformat(),
        "archive": folder.name,
        "head": meta["head"],
        "files": len(members),
        "plaintext_bytes": sum(len(raw) for raw in members.values()),
        "ciphertext_bytes": len(ciphertext),
        "sha256": bytes_sha(ciphertext),
        "synthetic_only": meta["synthetic_only"],
        "full_readback": True,
        "acl_ok": True,
        "protection": "Windows DPAPI CurrentUser. Directory restricted to current user and SYSTEM.",
        "key_custodian": "RV01",
        "rv01_separate_dpapi_control": False,
        "media_3_2_1": "NOT_MET",
        "independent_media": False,
        "cross_account_restore_tested": False,
        "same_account_session_isolation": False,
        "release_exception": False,
        "release_eligible": False,
    }
    return result, members


def verify_archive(folder: Path) -> dict:
    return _verified(folder)[0]


def create(folder: Path, head: str, files: dict[str, bytes], *, fixture: bool = False) -> dict:
    no_links(folder)
    if os.name != "nt":
        raise BackupError("Windows DPAPI and atomic no-clobber directory rename required")
    if os.path.lexists(folder):
        raise FileExistsError(folder)
    encoded = encode(head, files, fixture=fixture)
    staging = folder.with_name(f".staging-{uuid4().hex}")
    try:
        _private_directory(staging)
        _write(staging / ENVELOPE, protect(encoded, "release"))
        first, first_members = _verified(staging)
        if first_members != files:
            raise BackupError("readback did not match source snapshot")
        no_links(folder)
        staging.rename(folder)
        final, final_members = _verified(folder)
        if final["sha256"] != first["sha256"] or final_members != files:
            raise BackupError("published snapshot readback mismatch")
        return final
    finally:
        # Clean up our exclusively named staging directory only.
        if staging.exists():
            no_links(staging / ENVELOPE)
            (staging / ENVELOPE).unlink(missing_ok=True)
            staging.rmdir()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group(required=True)
    for action in ("create", "verify", "rehearse"):
        actions.add_argument("--" + action, type=str, metavar="ID")
    opts = parser.parse_args()
    action, attempt = next((action, name) for action, name in vars(opts).items() if name)
    if re.fullmatch(r"[0-9]{3,8}", attempt) is None:
        parser.error("ID requires 3 to 8 digits")
    base = Path.home() / ".codex/vietlaw-v3"
    directory = base / "03-knowledge"
    if action == "rehearse":
        verify(Path.cwd(), base)
        root = directory / "evidence/backup-002"
        no_links(root)
        drill = root / ("recovery-drill-" + attempt)
        report = rehearse(drill)
        report.update(key_custodian="RV01", rv01_separate_dpapi_control=False, release_eligible=False)
        fixtures = {
            "git/research/v3/knowledge/example.py": b"def synthetic_check():\n    return True\n",
            "03-knowledge/STATE.json": json_bytes({"synthetic_only": True}),
        }
        report["checkpoint_envelope"] = create(drill / "checkpoint", "0" * 40, fixtures, fixture=True)
    else:
        root = directory / "backups"
        target = root / ("local-" + attempt)
        no_links(target)
        if action == "create":
            head, files = collect(Path.cwd(), base)
            root.mkdir(exist_ok=True)
            report = create(target, head, files)
        else:
            report = verify_archive(target)
    print(json_bytes(report).decode().rstrip())


if __name__ == "__main__":
    main()
