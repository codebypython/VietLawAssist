"""Verify a pinned VietLawAssist D80 matrix before repeating an experiment."""

import argparse
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import stat
import sys
from zipfile import BadZipFile, ZipFile

LABELS = ("C2", "C3-84", "C3-112", "C4-84", "C4-112")
ADAPTER_FILES = {
    "adapter/adapter_config.json": "adapter_config_sha256",
    "adapter/adapter_model.safetensors": "adapter_sha256",
}
COMMON_IDENTITIES = ("sources", "controls_sha256", "dependency_lock_sha256", "dispatch_projection_sha256", "schema")
RECORD_FIELDS = ("archive", "archive_sha256", "bytes", "packet_sha256", "adapter", "files")
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
MAX_JSON = 16 * 1024**2


class InvalidEvidence(ValueError):
    pass


class ChangedInputs(ValueError):
    pass


def require(condition, error):
    if not condition:
        raise InvalidEvidence(error)


def checked_pin(pin, label, bits=256):
    require(isinstance(pin, str) and re.fullmatch(rf"[a-f0-9]{{{bits // 4}}}", pin), f"Invalid {label} digest")
    return pin


def stream_digest(stream):
    state = sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        state.update(chunk)
    return state.hexdigest()


def digest_bytes(data):
    return sha256(data).hexdigest()


def check_path(path, *, directory=False):
    for node in (path, *path.parents):
        meta = node.lstat()
        require(not (stat.S_ISLNK(meta.st_mode) or getattr(meta, "st_file_attributes", 0) & REPARSE),
                f"Linked path component: {node}")
    predicate = path.is_dir if directory else path.is_file
    require(predicate(), f"Expected regular {'directory' if directory else 'file'}: {path}")
    return path


def under(root, relative):
    require(isinstance(relative, str) and re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", relative)
            and not set(relative.split("/")) & {".", ".."}, "Invalid relative path")
    return check_path(root.joinpath(*PurePosixPath(relative).parts))


def unique_pairs(items):
    values = dict(items)
    require(len(items) == len(values), "Duplicate JSON key")
    return values


def decode(data):
    value = json.loads(data, object_pairs_hook=unique_pairs)
    require(isinstance(value, dict), "Expected a JSON object")
    return value


def read_pinned_json(path, pin):
    require(0 < path.stat().st_size <= MAX_JSON, f"Unexpected size for {path.name}")
    data = path.read_bytes()
    require(digest_bytes(data) == checked_pin(pin, path.name), f"SHA-256 differs for {path.name}")
    return decode(data)


def check_bundle(path, row):
    with path.open("rb") as stream:
        require(path.stat().st_size == row["bytes"] and
                stream_digest(stream) == checked_pin(row["archive_sha256"], "archive"),
                f"Length or SHA-256 differs for {path.name}")
        stream.seek(0)
        with ZipFile(stream) as bundle:
            manifest = bundle.getinfo("packet.json")
            require(0 < manifest.file_size <= MAX_JSON, "Invalid packet manifest length")
            raw = bundle.read(manifest)
            require(digest_bytes(raw) == checked_pin(row["packet_sha256"], "packet"), "Packet manifest SHA-256 differs")
            data = decode(raw)
            files = data["files"]
            entries = bundle.infolist()
            require(len(files) == row["files"] and
                    sorted(i.filename for i in entries) == sorted({"packet.json", *files}) and
                    sum(i.file_size for i in entries) == row["expanded_bytes"],
                    "ZIP member names or lengths differ from the catalogue")
            for entry in entries:
                if entry is manifest:
                    continue
                info = files[entry.filename]
                require(entry.file_size == info["size"], f"ZIP member length differs for {entry.filename}")
                checked_pin(info["sha256"], entry.filename)
    require(data["schema"] == "vla-colab-d80-packet/2" and data["acceptance_evidence"] is False
            and data["adapter"] == row["adapter"], "Unexpected packet schema, evidence level, or adapter lineage")
    return data


def notebook_path(root, entry):
    path = under(root, entry["file"])
    data = read_pinned_json(path, entry["sha256"])
    first = next((c for c in data["cells"] if c["cell_type"] == "code"), None)
    require(first is not None and isinstance(first["source"], (list, str)) and
            digest_bytes("".join(first["source"]).encode("utf-8")) == checked_pin(entry["first_cell_sha256"], "first cell"),
            "Notebook first cell SHA-256 differs")
    return path


def _check(catalog, catalog_pin, *, revision, stage, controls, labels, expected_checkpoints, expected_members):
    path = check_path(Path(catalog).absolute())
    root = path.parent
    matrix = read_pinned_json(path, catalog_pin)
    require(matrix["acceptance_evidence"] is False, "Expected development evidence")
    labels = tuple(labels)
    require(labels and len(labels) == len(set(labels)) and set(labels) <= set(LABELS), "Invalid label roster")
    requested = {"revision": checked_pin(revision, "Git", 160), "stage_manifest_sha256": checked_pin(stage, "stage"),
                 "controls_sha256": checked_pin(controls, "controls")}
    observed = {key: checked_pin(matrix[key], key, 160 if key == "revision" else 256) for key in requested}
    drift = [key for key in requested if requested[key] != observed[key]]
    if drift:
        raise ChangedInputs("Changed " + ", ".join(drift))
    missing = set(labels) - matrix["packets"].keys()
    if missing:
        raise ChangedInputs("No pinned archive for " + ", ".join(sorted(missing)))
    require(set(expected_checkpoints) <= set(labels) - {"C2"}, "Expect a checkpoint only for a selected LoRA label")
    common_files = None
    common_identity = None
    verified = {}
    for label in labels:
        row = matrix["packets"][label]
        archive = under(root, row["archive_relative_path"])
        index = under(root, row["index_relative_path"])
        require(archive.parent == index.parent and archive.name == row["archive"] and index.name == "build.json",
                f"Archive and build receipt paths differ for {label}")
        receipt_sha = matrix["packet_indexes"][index.parent.name]
        receipt = read_pinned_json(index, receipt_sha)
        require(receipt["packets"][label] == {key: row[key] for key in RECORD_FIELDS}
                and receipt["acceptance_evidence"] is False, f"Build receipt differs for {label}")
        packet = check_bundle(archive, row)
        require(packet["label"] == label and receipt["sources"] == packet["sources"]
                and packet["sources"]["code_commit"] == revision and packet["sources"]["stage_sha256"] == stage
                and receipt["controls_sha256"] == packet["controls_sha256"] == controls,
                f"Packet provenance differs for {label}")
        files = packet["files"]
        selected_adapter = set(files) & set(ADAPTER_FILES)
        adapter = packet["adapter"]
        if label == "C2":
            require(adapter is None and not selected_adapter, "C2 unexpectedly contains an adapter")
        else:
            require(adapter["label"] == label and adapter["step"] == int(label.split("-")[1])
                    and selected_adapter == set(ADAPTER_FILES), "Adapter label, checkpoint step or files are invalid")
            for field in ("checkpoint_sha256", "training_receipt_sha256"):
                checked_pin(adapter[field], field)
            for destination, key in ADAPTER_FILES.items():
                require(files[destination]["sha256"] == adapter["identity"][key], "Adapter file SHA-256 differs")
            if label in expected_checkpoints and adapter["checkpoint_sha256"] != checked_pin(
                    expected_checkpoints[label], f"{label} checkpoint"):
                raise ChangedInputs(f"Changed checkpoint for {label}")
        shared = {key: value for key, value in files.items() if key not in ADAPTER_FILES}
        identity = {field: packet[field] for field in COMMON_IDENTITIES}
        require(len(shared) == matrix["byte_verified_common_members"] == row["shared_members"],
                f"Common member count differs for {label}")
        if common_files is not None:
            require(common_files == shared and common_identity == identity,
                    f"Common inputs differ across selected archives at {label}")
        common_files, common_identity = shared, identity
        for name, desired in expected_members.items():
            require(name not in ADAPTER_FILES, "Expect a checkpoint for adapter identity")
            if shared.get(name, {}).get("sha256") != checked_pin(desired, name):
                raise ChangedInputs(f"Changed pinned member {name}")
        verified[label] = dict(archive=str(archive), bytes=row["bytes"], archive_sha256=row["archive_sha256"],
                               packet_sha256=row["packet_sha256"], index_sha256=receipt_sha, adapter=adapter)
    notebook = notebook_path(root, matrix["notebook"])
    return dict(status="reuse", catalogue=str(path), catalogue_sha256=catalog_pin, revision=revision,
                stage_manifest_sha256=stage, controls_sha256=controls, packets=verified, notebook=str(notebook),
                notebook_sha256=matrix["notebook"]["sha256"], new_archive_bytes=0, acceptance_evidence=False,
                rebuild_copy_bytes=sum(row["bytes"] for row in verified.values()))


def check_matrix(catalog, catalog_pin, *, revision, stage, controls, labels=LABELS,
                 expected_checkpoints=None, expected_members=None):
    try:
        return _check(catalog, catalog_pin, revision=revision, stage=stage, controls=controls, labels=labels,
                      expected_checkpoints=expected_checkpoints or {}, expected_members=expected_members or {})
    except (BadZipFile, OSError, KeyError, TypeError, AttributeError, json.JSONDecodeError, UnicodeError) as exc:
        raise InvalidEvidence(f"Missing or malformed experiment evidence: {exc}") from exc


def key_values(items):
    result = {}
    for item in items:
        key, separator, value = item.partition("=")
        require(separator and key and key not in result, "Expected unique key=sha256 pairs")
        result[key] = checked_pin(value, key)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("catalogue", type=Path)
    for name in ("matrix-sha256", "revision", "stage-sha256", "controls-sha256"):
        parser.add_argument("--"+name, required=True)
    parser.add_argument("--label", choices=LABELS, action="append")
    parser.add_argument("--checkpoint", metavar="LABEL=SHA256", action="append", default=[])
    parser.add_argument("--member", metavar="MEMBER=SHA256", action="append", default=[])
    args = parser.parse_args()
    try:
        result = check_matrix(args.catalogue, args.matrix_sha256, revision=args.revision,
                              stage=args.stage_sha256, controls=args.controls_sha256, labels=args.label or LABELS,
                              expected_checkpoints=key_values(args.checkpoint), expected_members=key_values(args.member))
        code = 0
    except ChangedInputs as exc:
        result, code = dict(status="different_inputs", detail=str(exc)), 10
    except InvalidEvidence as exc:
        result, code = dict(status="invalid_evidence", detail=str(exc)), 2
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
