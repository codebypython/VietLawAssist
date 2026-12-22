"""Preserve validation boundaries across Modal task preemption.

A single writer publishes blobs and update telemetry before the marker that commits
them. The caller owns Modal Volume commit/reload and must use the private, resolved
mount path. Only recovery hashes all of the already committed large tensor files.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISDIR, S_ISREG
from tempfile import TemporaryDirectory


_MARKER = re.compile(r"restart-([0-9]{6})\.json\Z")
_CHECKPOINT = re.compile(r"step-([0-9]{6})\Z")
_TASK = re.compile(r"ta-[a-zA-Z0-9-]{1,124}\Z")
_PIN = re.compile(r"[0-9a-f]{64}\Z")
_MEMBERS = {"adapter_config.json", "adapter_model.safetensors", "state.json", "state.safetensors"}
_MANIFEST = "MANIFEST.json"
_SCHEMA = "vietlaw-modal-t4-restart/1"
_METADATA_LIMIT = 1_048_576


@dataclass(frozen=True)
class _Boundary:
    step: int
    pin: str
    manifest_sha256: str
    updates: tuple[str, ...]
    manifest: dict


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _absolute(path):
    result = Path(path).absolute()
    _require(".." not in result.parts, f"Unsafe restart path: {result}")
    return result


def _info(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    _require(not path.is_symlink() and not getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT,
             f"Linked restart file or directory: {path}")
    return info


def _directory(path, *, create=False):
    for component in [*reversed(path.parents), path]:
        info = _info(component)
        if info is None:
            if not create:
                return False
            component.mkdir(exist_ok=True)
            info = _info(component)
        _require(info is not None and S_ISDIR(info.st_mode), f"Not a restart directory: {component}")
    return True


def _distinct(first, second):
    _require(not first.is_relative_to(second) and not second.is_relative_to(first),
             "Restart folders must be separate")


def _ordinary_file(path):
    info = _info(path)
    _require(info is not None and S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size > 0,
             f"Missing or invalid restart file: {path}")
    return info


def _json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))
            + "\n").encode("utf-8")


def _metadata(path):
    _require(_ordinary_file(path).st_size <= _METADATA_LIMIT, f"Restart metadata too large: {path}")
    raw = path.read_bytes()
    try:
        parsed = json.loads(raw)
        _require(isinstance(parsed, dict) and raw == _json_bytes(parsed), f"Noncanonical restart JSON: {path}")
    except (TypeError, ValueError) as error:
        raise ValueError(f"Invalid restart JSON: {path}") from error
    return parsed, raw, sha256(raw).hexdigest()


def _number(value):
    return type(value) is int and 1 <= value <= 999999


def _scan(path, pattern):
    results = {}
    for item in path.iterdir():
        if _info(item) is None:
            continue
        match = pattern.fullmatch(item.name)
        if match is not None:
            step = int(match[1])
            _require(_number(step), f"Invalid restart step: {item}")
            results[step] = item
    return sorted(results.items())


def _manifest(path, step, job_sha, expected_pin=None):
    _require(_directory(path), f"Missing restart checkpoint: {path}")
    row, raw, pin = _metadata(path / _MANIFEST)
    _require(row.keys() == {"format", "step", "epoch", "identity", "files"} and
             type(row["format"]) is int and row["format"] == 1 and
             type(row["step"]) is int and row["step"] == step and _number(row["epoch"]) and
             isinstance(row["identity"], dict) and row["identity"].get("budget_receipt") == job_sha and
             isinstance(row["files"], dict) and row["files"].keys() == _MEMBERS and
             {entry.name for entry in path.iterdir()} == _MEMBERS | {_MANIFEST} and
             (expected_pin is None or pin == expected_pin),
             f"Invalid manifest for restart step {step}")
    for name, member in row["files"].items():
        _require(isinstance(member, dict) and member.keys() == {"bytes", "sha256"} and
                 type(member["bytes"]) is int and _ordinary_file(path / name).st_size == member["bytes"] and
                 _matches(_PIN, member["sha256"]), f"Invalid restart checkpoint member: {name}")
    return row, raw, pin


def _read_boundaries(store, job_sha):
    previous_step = 0
    previous_pin = None
    identity = None
    result = []
    for step, marker in _scan(store, _MARKER):
        record, _, marker_pin = _metadata(marker)
        _require(record.keys() == {"schema", "job_sha256", "step", "task_id", "manifest_sha256",
                                  "previous_sha256", "updates"} and record["schema"] == _SCHEMA and
                 record["job_sha256"] == job_sha and type(record["step"]) is int and record["step"] == step and
                 _matches(_TASK, record["task_id"]) and record["previous_sha256"] == previous_pin and
                 _matches(_PIN, record["manifest_sha256"]) and isinstance(record["updates"], list) and
                 len(record["updates"]) == step - previous_step and
                 all(_matches(_PIN, pin) for pin in record["updates"]),
                 f"Invalid restart boundary marker at step {step}")
        manifest, _, _ = _manifest(store / f"step-{step:06d}", step, job_sha, record["manifest_sha256"])
        _require(identity is None or manifest["identity"] == identity, "Changed restart checkpoint identity")
        result.append(_Boundary(step, marker_pin, record["manifest_sha256"], tuple(record["updates"]), manifest))
        previous_step, previous_pin, identity = step, marker_pin, manifest["identity"]
    return result


def _write(path, raw):
    with path.open("xb") as output:
        output.write(raw)
        output.flush()
        os.fsync(output.fileno())


def _copy_member(source, destination, descriptor):
    """Verify large members while copying, with constant memory use."""
    fingerprint = sha256()
    length = 0
    with source.open("rb") as existing, destination.open("xb") as output:
        for block in iter(lambda: existing.read(4 * 1024 * 1024), b""):
            fingerprint.update(block)
            output.write(block)
            length += len(block)
        output.flush()
        os.fsync(output.fileno())
    _require(length == descriptor["bytes"] and fingerprint.hexdigest() == descriptor["sha256"],
             f"Changed restart member: {source}")


def _copy_checkpoint(source, destination, row, manifest_raw):
    destination.mkdir()
    for name, descriptor in row["files"].items():
        _copy_member(source / name, destination / name, descriptor)
    _write(destination / _MANIFEST, manifest_raw)


def _update(path, step, pin=None):
    value, raw, observed = _metadata(path)
    _require(type(value.get("step")) is int and value["step"] == step and _number(value.get("epoch")) and
             (pin is None or observed == pin), f"Changed restart telemetry: {path}")
    return value, raw, observed


def _update_name(step):
    return f"update-{step:06d}.json"


def _verify_prefix(store, source, boundaries):
    previous = 0
    for entry in boundaries:
        for step, pin in enumerate(entry.updates, start=previous + 1):
            name = _update_name(step)
            _update(store / name, step, pin)
            if source is not None and _info(source / name) is not None:
                _update(source / name, step, pin)
        previous = entry.step


def _publish_uncommitted(source, destination, staging):
    # A preempted writer may have published this path without its boundary marker.
    # Move only the uncommitted path aside before publishing the new attempt.
    if _info(destination) is not None:
        destination.rename(staging / (".abandoned-" + destination.name))
    source.rename(destination)


def snapshot(source, store, job_sha, task_id) -> int:
    """Persist every newly completed boundary and return the highest pinned step."""
    _require(_matches(_PIN, job_sha) and _matches(_TASK, task_id), "Invalid restart job or worker identity")
    source, store = _absolute(source), _absolute(store)
    _distinct(source, store)
    source_exists = _directory(source)
    store_exists = _directory(store)
    boundaries = _read_boundaries(store, job_sha) if store_exists else []
    committed = {entry.step: entry for entry in boundaries}
    last = boundaries[-1] if boundaries else None
    cursor = last.step if last else 0
    # The runner adds the old prefix to its output before publishing the final receipt.
    # A periodic snapshot may see old telemetry or checkpoint directories mid-copy.
    finished = source_exists and _info(source / "run-receipt.json") is not None
    _verify_prefix(store, source if finished else None, boundaries)
    if not source_exists:
        return cursor
    for step, checkpoint in _scan(source, _CHECKPOINT):
        if step <= cursor:
            _require(step in committed, f"Unexpected older restart checkpoint at step {step}")
            if finished:
                _manifest(checkpoint, step, job_sha, committed[step].manifest_sha256)
            continue
        manifest, raw, pin = _manifest(checkpoint, step, job_sha)
        _require(last is None or last.manifest["identity"] == manifest["identity"], "Changed restart identity")
        _directory(store, create=True)
        with TemporaryDirectory(prefix=".restart-incomplete-", dir=store) as name:
            staging = Path(name)
            _copy_checkpoint(checkpoint, staging / checkpoint.name, manifest, raw)
            updates = []
            for number in range(cursor + 1, step + 1):
                update_name = _update_name(number)
                value, update_raw, update_pin = _update(source / update_name, number)
                _require(number != step or value["epoch"] == manifest["epoch"], "Restart checkpoint epoch mismatch")
                _write(staging / update_name, update_raw)
                updates.append(update_pin)
            marker = _json_bytes(dict(schema=_SCHEMA, job_sha256=job_sha, step=step, task_id=task_id,
                                      manifest_sha256=pin, previous_sha256=last.pin if last else None,
                                      updates=updates))
            marker_name = f"restart-{step:06d}.json"
            _write(staging / marker_name, marker)
            for entry_name in (checkpoint.name, *(_update_name(number) for number in range(cursor + 1, step + 1))):
                _publish_uncommitted(staging / entry_name, store / entry_name, staging)
            _require(_info(store / marker_name) is None, f"Restart marker already exists at step {step}")
            (staging / marker_name).rename(store / marker_name)
        last = _Boundary(step, sha256(marker).hexdigest(), pin, tuple(updates), manifest)
        cursor = step
    return cursor


def recover(store, destination, job_sha) -> int:
    """Restore all pinned checkpoint directories and optimizer logs through the last marker."""
    _require(_matches(_PIN, job_sha), "Invalid restart job identity")
    store, destination = _absolute(store), _absolute(destination)
    _distinct(store, destination)
    destination_exists = _directory(destination)
    _require(not destination_exists or not any(destination.iterdir()), "Restart destination must be empty")
    boundaries = _read_boundaries(store, job_sha) if _directory(store) else []
    if not boundaries:
        _directory(destination, create=True)
        return 0
    _directory(destination.parent, create=True)
    previous = 0
    with TemporaryDirectory(prefix=".restart-restore-", dir=destination.parent) as name:
        staging = Path(name) / "result"
        staging.mkdir()
        for entry in boundaries:
            checkpoint = store / f"step-{entry.step:06d}"
            manifest, raw, _ = _manifest(checkpoint, entry.step, job_sha, entry.manifest_sha256)
            _copy_checkpoint(checkpoint, staging / checkpoint.name, manifest, raw)
            for step, pin in enumerate(entry.updates, start=previous + 1):
                name = _update_name(step)
                value, raw, _ = _update(store / name, step, pin)
                _require(step != entry.step or value["epoch"] == manifest["epoch"], "Restart checkpoint epoch mismatch")
                _write(staging / name, raw)
            previous = entry.step
        if destination_exists:
            destination.rmdir()
        staging.rename(destination)
    return previous
