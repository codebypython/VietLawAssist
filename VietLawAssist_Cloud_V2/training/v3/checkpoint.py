"""Publish immutable checkpoint directories and verify bytes before resume."""

from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISREG
import tempfile

_MANIFEST = "MANIFEST.json"
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_CODE_REV = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}\Z")
_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL", *(f"{prefix}{i}" for prefix in ("COM", "LPT") for i in range(1, 10))
}
_SHA_FIELDS = frozenset({
    "manifest_sha256", "data_digest", "rights_receipt", "scorer_sha256", "split_sha256",
    "benchmark_commitment", "corpus_sha256", "fixture_sha256", "environment_sha256",
    "config_sha256", "tokenizer_sha256", "prompt_sha256", "solver_sha256", "budget_receipt",
})
_IDENTITY_FIELDS = _SHA_FIELDS | {"run_id", "arm", "seed", "code_sha", "model_revision", "decoding"}


class CheckpointError(ValueError):
    """The checkpoint is absent, inconsistent, or belongs to a different run."""


@dataclass(frozen=True)
class RestoredCheckpoint:
    step: int
    epoch: int
    state_files: dict[str, bytes]


def canonical_json(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")) + "\n").encode(
        "utf-8"
    )


def _is_digest(value: object) -> bool:
    return isinstance(value, str) and _DIGEST.fullmatch(value) is not None


def _validate_identity(identity: Mapping[str, object]) -> None:
    if (
        identity.keys() != _IDENTITY_FIELDS
        or not all(_is_digest(identity[key]) for key in _SHA_FIELDS)
        or not all(
            isinstance(identity[key], str) and _CODE_REV.fullmatch(identity[key]) is not None
            for key in ("code_sha", "model_revision")
        )
        or not (isinstance(identity["run_id"], str) and _RUN_ID.fullmatch(identity["run_id"]))
        or identity["arm"] not in ("C3", "C4")
        or type(identity["seed"]) is not int
        or identity["seed"] < 0
        or not isinstance(identity["decoding"], dict)
        or not identity["decoding"]
    ):
        raise CheckpointError("incomplete or invalid checkpoint identity")
    try:
        canonical_json(identity)
    except (ValueError, TypeError) as exc:
        raise CheckpointError("checkpoint identity cannot be serialized") from exc


def _assert_no_links(path: Path) -> None:
    for entry in [*reversed(path.parents), path]:
        st = entry.lstat()
        if entry.is_symlink() or getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
            raise CheckpointError("links or reparse points are outside the checkpoint directory contract")


def _assert_safe_directory(path: Path) -> Path:
    path = path.absolute()
    if ".." in path.parts:
        raise CheckpointError("unsafe checkpoint directory")
    try:
        _assert_no_links(path)
    except OSError as exc:
        raise CheckpointError("checkpoint directory is unavailable") from exc
    if not path.is_dir():
        raise CheckpointError("checkpoint path must be a directory")
    return path


def _valid_names(names: list[str]) -> bool:
    return (
        bool(names)
        and len(names) == len({n.casefold() for n in names})
        and all(
            _NAME.fullmatch(name) and not name.endswith(".") and name.casefold() != _MANIFEST.casefold()
            and name.partition(".")[0].upper() not in _WINDOWS_RESERVED
            for name in names
        )
    )


def _nonnegative(value: object) -> bool:
    return type(value) is int and value >= 0


def _write_new(path: Path, content: bytes) -> None:
    with path.open("xb") as fh:
        fh.write(content)
        fh.flush()
        os.fsync(fh.fileno())


def _flush_directory(path: Path) -> None:
    if os.name != "nt":
        descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def write_checkpoint(
    root: Path, identity: dict[str, object], *, step: int, epoch: int, state_files: Mapping[str, bytes],
) -> tuple[Path, str]:
    root = _assert_safe_directory(root)
    _validate_identity(identity)
    if not _nonnegative(step) or not _nonnegative(epoch):
        raise CheckpointError("checkpoint counters must be nonnegative integers")
    if not all(isinstance(name, str) for name in state_files) or not _valid_names(list(state_files)):
        raise CheckpointError("invalid checkpoint state file name or inventory")
    if not all(isinstance(data, bytes) and data for data in state_files.values()):
        raise CheckpointError("checkpoint state must be nonempty bytes")

    name = f"step-{step:06d}"
    dest = root / name
    reservation = root / f".{name}.lock"
    try:
        reservation.mkdir()
    except FileExistsError as exc:
        raise CheckpointError("checkpoint writer reservation already exists") from exc
    staging = None
    try:
        if dest.exists() or dest.is_symlink():
            raise CheckpointError("checkpoint step already exists")
        staging = Path(tempfile.mkdtemp(prefix=f".{name}-", dir=root))
        descriptors = {}
        for member, data in sorted(state_files.items()):
            _write_new(staging / member, data)
            descriptors[member] = {"sha256": sha256(data).hexdigest(), "bytes": len(data)}
        manifest = canonical_json({
            "format": 1, "identity": identity, "step": step, "epoch": epoch, "files": descriptors,
        })
        _write_new(staging / _MANIFEST, manifest)
        manifest_sha256 = sha256(manifest).hexdigest()
        read_checkpoint(staging, identity, expected_manifest_sha256=manifest_sha256)
        _flush_directory(staging)
        staging.rename(dest)
        staging = None
        _flush_directory(root)
        return dest, manifest_sha256
    finally:
        if staging is not None:
            shutil.rmtree(staging)
        reservation.rmdir()


def _read_file(path: Path) -> bytes:
    try:
        _assert_no_links(path)
        file_stat = path.stat()
        if file_stat.st_nlink != 1:
            raise CheckpointError("checkpoint entry has multiple hard links")
        if S_ISREG(file_stat.st_mode):
            return path.read_bytes()
    except OSError as exc:
        raise CheckpointError("checkpoint file is unavailable") from exc
    raise CheckpointError("checkpoint entry is not a regular file")


def read_checkpoint(
    path: Path, identity: dict[str, object], *, expected_manifest_sha256: str,
) -> RestoredCheckpoint:
    path = _assert_safe_directory(path)
    _validate_identity(identity)
    manifest_bytes = _read_file(path / _MANIFEST)
    if not _is_digest(expected_manifest_sha256) or sha256(manifest_bytes).hexdigest() != expected_manifest_sha256:
        raise CheckpointError("checkpoint manifest digest mismatch")
    try:
        manifest = json.loads(manifest_bytes)
        valid = isinstance(manifest, dict) and manifest.keys() == {"format", "identity", "step", "epoch", "files"}
        valid = valid and type(manifest["format"]) is int and manifest["format"] == 1
        if not valid or canonical_json(manifest) != manifest_bytes:
            raise CheckpointError("unsupported or noncanonical checkpoint manifest")
    except (UnicodeError, ValueError, TypeError) as exc:
        raise CheckpointError("invalid checkpoint manifest") from exc
    if canonical_json(manifest["identity"]) != canonical_json(identity):
        raise CheckpointError("checkpoint run identity mismatch")
    if not _nonnegative(manifest["step"]) or not _nonnegative(manifest["epoch"]):
        raise CheckpointError("invalid checkpoint counters")
    if not path.name.startswith(".") and path.name != f"step-{manifest['step']:06d}":
        raise CheckpointError("checkpoint directory step mismatch")
    files = manifest["files"]
    if not isinstance(files, dict) or not _valid_names(list(files)):
        raise CheckpointError("invalid checkpoint manifest inventory")
    if {item.name for item in path.iterdir()} != {_MANIFEST, *files}:
        raise CheckpointError("checkpoint inventory mismatch")
    state_files = {}
    for name, meta in files.items():
        if (
            not isinstance(meta, dict) or meta.keys() != {"sha256", "bytes"}
            or not _is_digest(meta["sha256"]) or not _nonnegative(meta["bytes"]) or meta["bytes"] == 0
        ):
            raise CheckpointError("invalid checkpoint member descriptor")
        data = _read_file(path / name)
        if len(data) != meta["bytes"] or sha256(data).hexdigest() != meta["sha256"]:
            raise CheckpointError(f"checkpoint member digest mismatch: {name}")
        state_files[name] = data
    return RestoredCheckpoint(manifest["step"], manifest["epoch"], state_files)
