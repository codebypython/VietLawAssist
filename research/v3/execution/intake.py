"""Read-only verification for E04. No ACK creation, cloud use or compute authorization.

The caller authenticates evidence outside the payload. Supply fresh data and complete
local event streams before ACK, launch, resume and export. Do not cache authorization.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
import stat
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from functools import cache
from pathlib import Path
from types import MappingProxyType

from jsonschema import Draft202012Validator, FormatChecker

_HEX_DIGEST = re.compile(r"[0-9a-f]{64}")
_RELEASE_ID = re.compile(r"(dev|v[123]|dpo)_[0-9]{3,}")
_EVENT_NAME = re.compile(r"([0-9]{1,12})-([A-Za-z0-9][A-Za-z0-9_-]{0,95})\.json")
_ENVELOPE = {"MANIFEST.json", "SHA256SUMS.txt", "READY.json"}
_PRIVATE_FIELDS = {
    "api_key", "authorization", "benchmark_key", "credentials", "legacy_holdout",
    "nonce", "old_adapter", "password", "private_key", "raw_scores", "s32", "secret",
    "student_data", "student_id", "t80", "test_key", "test_nonce", "unapproved_ocr",
}
_SECRET_VALUE = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:sk-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{30,}|"
    r"AKIA[A-Z0-9]{16}|hf_[A-Za-z0-9]{25,})\b", re.ASCII,
)
_USES = {"DEV": "evaluate_dev", "V1": "pilot", "V2": "train", "V3": "train", "DPO": "preferences"}
_SEALED_SPLITS = {
    "DEV": ("development", "load"),
    "V1": ("train", "validation"),
    "V2": ("train", "validation"),
    "V3": ("train", "validation"),
    "DPO": ("preferences",),
}
_CORPORA = ("legal.sqlite", "academic.sqlite")


class ContractError(ValueError):
    """Expose only a stable reason code. Payload text and offending values stay private."""


def _need(condition, code):
    if not condition:
        raise ContractError(code)


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _exact_path(path: Path) -> Path:
    """Reject filesystem aliases and reparse points in every path component."""
    _need(".." not in path.parts, "PATH")
    path = path.absolute()
    for component in (*reversed(path.parents), path):
        if component.parent != component:
            _need(any(child.name == component.name for child in component.parent.iterdir()), "PATH")
        info = component.lstat()
        _need(not (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400), "PATH")
    return path


def _read(path: Path) -> bytes:
    try:
        before = _exact_path(path).lstat()
        _need(stat.S_ISREG(before.st_mode) and before.st_nlink == 1, "PATH")
        with path.open("rb") as stream:
            # Verify identity and type before reading. The caller controls the local store.
            opened = os.fstat(stream.fileno())
            _need(os.path.samestat(before, opened) and opened.st_nlink == 1, "PATH")
            raw = stream.read()
            after = os.fstat(stream.fileno())
            _need((opened.st_size, opened.st_mtime_ns) == (after.st_size, after.st_mtime_ns), "PATH")
        _need(os.path.samestat(after, _exact_path(path).lstat()), "PATH")
        return raw
    except OSError:
        raise ContractError("PATH") from None


def _text(raw: bytes) -> str:
    _need(bool(raw) and raw.endswith(b"\n") and not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw,
          "ENCODING")
    try:
        return raw.decode("utf-8")
    except UnicodeError:
        raise ContractError("ENCODING") from None


def _private(value):
    if isinstance(value, dict):
        _need(not any(key.casefold() in _PRIVATE_FIELDS for key in value), "FORBIDDEN_PAYLOAD")
        for child in value.values():
            _private(child)
    elif isinstance(value, list):
        for child in value:
            _private(child)
    elif isinstance(value, str):
        value.encode("utf-8", errors="strict")
        _need(not _SECRET_VALUE.search(value), "FORBIDDEN_PAYLOAD")


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        _need(key not in result, "DUPLICATE_JSON_KEY")
        result[key] = value
    return result


def _read_float(value):
    number = float(value)
    _need(math.isfinite(number), "JSON")
    return number


def _reject_constant(_value):
    raise ContractError("JSON")


def _json_string(text: str, *, inspect=True) -> dict:
    try:
        value = json.loads(text, object_pairs_hook=_pairs, parse_constant=_reject_constant, parse_float=_read_float)
        _need(isinstance(value, dict), "JSON_OBJECT")
        if inspect:
            _private(value)
        return value
    except (json.JSONDecodeError, UnicodeError, RecursionError):
        raise ContractError("JSON") from None


def _json(raw: bytes, *, inspect=True) -> dict:
    return _json_string(_text(raw), inspect=inspect)


def _rows(raw: bytes) -> list[dict]:
    return [_json_string(line) for line in _text(raw)[:-1].split("\n")]


@cache
def _validator(schema_text: str):
    return Draft202012Validator(json.loads(schema_text), format_checker=FormatChecker())


def _schema(contract: Mapping, name: str, value: dict):
    validator = _validator(json.dumps(contract["schemas"][name], sort_keys=True))
    _need(validator.is_valid(value), "SCHEMA")


def load_contract(plan_dir: Path, expected_plan_sha256: str) -> dict:
    """Load the exact contract named by an independently pinned plan manifest."""
    _need(_HEX_DIGEST.fullmatch(expected_plan_sha256), "PLAN_PIN")
    raw_manifest = _read(plan_dir / "PLAN-MANIFEST.json")
    _need(sha256(raw_manifest) == expected_plan_sha256, "PLAN_PIN")
    manifest = _json(raw_manifest, inspect=False)
    _need(manifest["status"] == "READY", "PLAN_PIN")
    raw_contract = _read(plan_dir / "DATA-CONTRACT.json")
    entry = manifest["files"]["DATA-CONTRACT.json"]
    _need(entry == {"bytes": len(raw_contract), "sha256": sha256(raw_contract)}, "PLAN_PIN")
    contract = _json(raw_contract, inspect=False)
    _need(contract["version"] == manifest["version"], "PLAN_PIN")
    for schema in contract["schemas"].values():
        Draft202012Validator.check_schema(schema)
    return contract


@dataclass(frozen=True)
class Request:
    release_id: str
    version: str
    purpose: str
    plan_sha256: str
    now: datetime
    counts: tuple[tuple[str, int], ...]
    destination: str = "internal"


@dataclass(frozen=True)
class ReviewProof:
    """Adapter output from independently authenticated human approvals."""
    content_sha256: str
    reviewers: tuple[str, ...]
    independent_reviewers: tuple[str, ...]


@dataclass(frozen=True)
class RightsProof:
    """Authenticated proof for one source revision or one authored record."""
    actions: frozenset[str]
    targets: frozenset[str]
    valid_from: datetime
    valid_until: datetime


def content_digest(row: Mapping) -> str:
    """Hash UTF-8 sorted compact JSON without the review field."""
    document = {key: value for key, value in row.items() if key != "review"}
    return sha256(json.dumps(document, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                             allow_nan=False).encode("utf-8"))


@dataclass(frozen=True)
class Evidence:
    reviews: Mapping[str, ReviewProof]
    rights: Mapping[tuple[str, str | None, str], RightsProof]
    trusted_reviewers: frozenset[str]
    validate_reports: Callable[[VerifiedPackage], bool] | None
    validate_citations: Callable[[dict, VerifiedPackage], bool] | None
    validate_tokens: Callable[[dict], bool] | None
    verify_solver: Callable[[dict], bool] | None = None
    reviewed_content_digest: Callable[[Mapping], str] = content_digest


@dataclass(frozen=True)
class VerifiedPackage:
    path: Path
    request: Request
    digest: str
    ready_digest: str
    status: str
    corpus_digest: str
    fixture_digest: str
    benchmark_commitment: str
    ready_timestamp: datetime
    row_fingerprints: Mapping[str, tuple[str, str, str, str, str]] = field(repr=False)
    files: Mapping[str, bytes] = field(repr=False)
    prerequisites: tuple[VerifiedPackage, ...] = field(default=(), repr=False)

    @property
    def release_id(self):
        return self.request.release_id

    def check_sqlite(self, filename: str, tables: Iterable[str], fts_tables: Iterable[str]):
        """Check captured bytes internally with extensions disabled and query-only enabled."""
        _need(filename in _CORPORA and filename in self.files, "SQLITE")
        try:
            with closing(sqlite3.connect(":memory:")) as conn:
                conn.execute("PRAGMA trusted_schema=OFF")
                conn.deserialize(self.files[filename])
                conn.execute("PRAGMA query_only=ON")
                _need(conn.execute("PRAGMA quick_check").fetchall() == [("ok",)], "SQLITE")
                _need(conn.execute("PRAGMA foreign_key_check").fetchone() is None, "SQLITE")
                actual = dict(conn.execute("SELECT name, sql FROM sqlite_schema WHERE type='table'"))
                _need(set(tables) <= actual.keys(), "SQLITE_ORIGIN")
                for name in fts_tables:
                    definition = actual.get(name) or ""
                    _need(re.search(r"\bUSING\s+fts5\s*\(", definition, re.IGNORECASE), "SQLITE_FTS")
        except (sqlite3.Error, AttributeError):
            raise ContractError("SQLITE") from None


def _utc(value: str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    _need(result.utcoffset() == timedelta(0), "UTC")
    return result


def _verify_envelope(path: Path, contract: Mapping, request: Request):
    try:
        resolved = _exact_path(path)
        inventory = {child.name for child in resolved.iterdir()}
    except OSError:
        raise ContractError("PATH") from None
    _need("READY.json" in inventory, "MISSING_READY_MARKER")
    filenames = contract["payload_by_version"][request.version]
    _need(inventory == filenames.keys() | _ENVELOPE, "INVENTORY")
    envelope = {name: _read(resolved / name) for name in _ENVELOPE}
    manifest, ready = (_json(envelope[name]) for name in ("MANIFEST.json", "READY.json"))
    for document in (manifest, ready):
        _need((document.get("release_id"), document.get("version")) == (request.release_id, request.version),
              "WRONG_RELEASE")
    _need(isinstance(manifest.get("files"), list), "SCHEMA")
    for entry in manifest["files"]:
        name = entry.get("path") if isinstance(entry, dict) else None
        _need(isinstance(name, str) and name in filenames, "SCHEMA")
    _need([(item.get("path"), item.get("kind")) for item in manifest["files"]] == sorted(filenames.items()),
          "INVENTORY")
    _schema(contract, "manifest", manifest)
    _schema(contract, "ready", ready)
    _need(ready["status"] == contract["release_policy"][request.version]
          and ready["permitted_uses"] == [request.purpose], "WRONG_PURPOSE")
    _need(_utc(manifest["created_at"]) <= _utc(ready["timestamp"]) <= request.now, "UTC")
    manifest_digest = sha256(envelope["MANIFEST.json"])
    _need(ready["manifest_sha256"] == manifest_digest, "MANIFEST_DIGEST")
    _need(manifest["plan_manifest_sha256"] == ready["plan_manifest_sha256"] == request.plan_sha256, "PLAN_PIN")
    files = {path: _read(resolved / path) for path in filenames}
    hashes = {name: sha256(raw) for name, raw in files.items()}
    for entry in manifest["files"]:
        _need(entry["sha256"] == hashes[entry["path"]] and entry["bytes"] == len(files[entry["path"]]),
              "PAYLOAD_DIGEST")
    sums = "".join(f"{digest}  {name}\n" for name, digest in
                   sorted((hashes | {"MANIFEST.json": manifest_digest}).items())).encode("ascii")
    _need(sums == envelope["SHA256SUMS.txt"] and sha256(sums) == ready["sha256sums_sha256"], "SUMS_DIGEST")
    _need({child.name for child in resolved.iterdir()} == inventory, "INVENTORY")
    _need(ready["rights_sha256"] == manifest["rights_sha256"] == hashes["RIGHTS-REPORT.json"]
          and manifest["quality_sha256"] == hashes["QUALITY-REPORT.json"]
          and manifest["split_sha256"] == hashes["split.json"], "REPORT_DIGEST")
    return manifest, ready, hashes, MappingProxyType(files | envelope)


def _verify_lineage(contract, request, manifest, files, hashes, dev, parent):
    if request.version == "DEV":
        _need(dev is None and manifest["dev_digest"] is None
              and manifest["commitment_scope"] == "family_registry", "DEV_REF")
        fixture = hashes["load.jsonl"]
    else:
        _need(dev is not None and dev.request.version == "DEV", "DEV_REF")
        pointer = _json(files["DEVELOPMENT-REF.json"])
        _schema(contract, "dev_ref", pointer)
        _need((pointer["release_id"], pointer["manifest_sha256"], pointer["ready_sha256"])
              == (dev.release_id, dev.digest, dev.ready_digest)
              and manifest["dev_digest"] == dev.digest, "DEV_REF")
        fixture = dev.fixture_digest
    parent_versions = {"DEV": {"DEV"}, "V1": {"V1"}, "V2": {"V1"}, "V3": {"V2"}, "DPO": {"V2"}}
    if parent is None:
        _need(manifest["parent_digest"] is None and request.version in {"DEV", "V1"}, "PARENT")
    else:
        _need(parent.release_id != request.release_id and manifest["parent_digest"] == parent.digest
              and parent.request.version in parent_versions[request.version], "PARENT")
        if request.version != "DEV":
            _need(parent.benchmark_commitment == manifest["benchmark_commitment"], "PARENT")
    if request.version == "DPO":
        corpus = parent.corpus_digest
    else:
        corpus = sha256("".join(f"{hashes[name]}\n" for name in _CORPORA).encode("ascii"))
    _need(manifest["index_sha256"] is None and manifest["fixture_sha256"] == fixture
          and manifest["corpus_sha256"] == corpus, "CORPUS_DIGEST")
    return corpus, fixture


def _review(row, evidence: Evidence):
    claim = row["review"]
    proof = evidence.reviews.get(claim["receipt"])
    _need(proof is not None, "HUMAN_REVIEW")
    claimed = set(claim["reviewers"])
    trusted = set(proof.reviewers)
    independent = set(proof.independent_reviewers) - {row.get("author_id")}
    _need(len(trusted) >= 2 and trusted == claimed and trusted <= evidence.trusted_reviewers
          and independent & trusted and proof.content_sha256 == evidence.reviewed_content_digest(row),
          "HUMAN_REVIEW")


def _right(claim, subject_id, revision, request: Request, evidence: Evidence):
    proof = evidence.rights.get((subject_id, revision, claim["proof_sha256"]))
    actions = {"read", "store"}
    if request.purpose != "evaluate_dev":
        actions.add("train")
    if request.destination != "internal":
        actions.add("cloud")
    _need(proof is not None and proof.valid_from <= request.now < proof.valid_until
          and request.destination in proof.targets and request.destination in claim["targets"]
          and actions <= proof.actions and all(claim[action] == "ALLOWED" for action in actions),
          "RIGHTS")


def _normalize(text: str) -> str:
    normalized = unicodedata.normalize("NFC", text).casefold()
    return " ".join("".join(char if char.isalnum() else " " for char in normalized).split())


def _verify_rows(contract, request, files, manifest, ready, evidence, dev, parent):
    counts = {kind: len(_rows(files[f"{kind}.jsonl"])) for kind in _SEALED_SPLITS[request.version]}
    _need(counts == ready["counts"] == manifest["counts"] == dict(request.counts), "COUNTS")
    _need(evidence.validate_reports is not None and evidence.validate_tokens is not None, "REPORT")
    modes = tuple(contract["schemas"]["ready"]["properties"]["mode_counts"]["required"])
    row_name = "preference" if request.version == "DPO" else "row"
    _need(_json(files["SCHEMA.json"], inspect=False) == contract["schemas"][row_name], "ROW_SCHEMA_PIN")
    if request.version == "DEV":
        _rows(files["qrels.jsonl"])
        _need(dev is None, "DEV_REF")
    counters = Counter()
    item_ids = {}
    split_keys = {}
    source_ids = set()
    for kind in {"train", "validation", "development", "preferences"} & counts.keys():
        for row in _rows(files[f"{kind}.jsonl"]):
            _schema(contract, row_name, row)
            key = row["id"]
            split = "train" if kind == "preferences" else kind
            _need(row["split"] == split and key not in item_ids, "SPLIT")
            _review(row, evidence)
            _right(row["rights"], key, None, request, evidence)
            if row_name == "preference":
                _need(row["chosen_id"] != row["rejected_id"]
                      and row["chosen"].strip() != row["rejected"].strip()
                      and row["chosen"].strip() and row["rejected"].strip()
                      and row["prompt_sha256"] == sha256(row["prompt"].encode("utf-8")), "PREFERENCE")
                question_hash = sha256(_normalize(row["prompt"]).encode("utf-8"))
                source_group = ""
            else:
                sources = {source["source_id"]: source for source in row["sources"]}
                _need(len(sources) == len(row["sources"])
                      and all(context["source_id"] in sources for context in row["context"]), "CITATION")
                for source_id, source in sources.items():
                    _right(source["rights"], source_id, source["version"], request, evidence)
                source_ids.update(sources)
                _need(row["answer"].strip() and row["question"].strip(), "EMPTY_TARGET")
                _need(sum(Decimal(str(entry["weight"])) for entry in row["rubric"]) == 10, "RUBRIC")
                if row["solver"] is not None:
                    _need(evidence.verify_solver is not None and evidence.verify_solver(row), "SOLVER")
                question_hash = sha256(_normalize(row["question"]).encode("utf-8"))
                source_group = row["source_group"]
            _need(evidence.validate_tokens(row), "MASKED_TARGET")
            for label, value in (("family", row["family_id"]), ("source_group", source_group),
                                 ("question", question_hash)):
                if value:
                    _need(split_keys.setdefault((label, value), split) == split, "SPLIT")
            counters[row["task"]] += 1
            item_ids[key] = (split, row["family_id"], source_group, question_hash, content_digest(row))
    _need({mode: counters[mode] for mode in modes} == ready["mode_counts"] and all(counters[mode] for mode in modes),
          "MODE_COUNTS")
    if request.version != "DPO":
        _need(source_ids <= set(ready["sources"]), "CITATION")
    if request.version == "DEV":
        _need(all(counters[mode] >= 10 for mode in modes)
              and len({item[1] for item in item_ids.values()}) == counts["development"], "MODE_COUNTS")
    if dev is not None:
        for position in (1, 2, 3):
            own = {item[position] for item in item_ids.values()} - {""}
            previous = {item[position] for item in dev.row_fingerprints.values()} - {""}
            _need(own.isdisjoint(previous), "DEV_OVERLAP")
    if parent is not None and request.version in {"V2", "V3"}:
        _verify_delta(files["delta.json"], parent.row_fingerprints, item_ids)
    return MappingProxyType(item_ids)


def _verify_delta(raw, previous, current):
    delta = _json(raw)
    shared = current.keys() & previous.keys()
    _need(all(current[key][0] == previous[key][0]
              for key in shared), "DELTA_SPLIT")
    expected = {"added": current.keys() - previous.keys(), "withdrawn": previous.keys() - current.keys(),
                "changed": {key for key in shared if current[key] != previous[key]}}
    for key, ids in expected.items():
        rows = delta.get(key)
        _need(isinstance(rows, list), "DELTA")
        actual = []
        for entry in rows:
            _need(isinstance(entry, dict) and isinstance(entry.get("id"), str)
                  and isinstance(entry.get("reason"), str) and entry["reason"].strip(), "DELTA")
            actual.append(entry["id"])
        _need(len(actual) == len(set(actual)) and set(actual) == ids, "DELTA")


def verify_package(path: Path, contract: Mapping, *, request: Request, evidence: Evidence,
                   dev: VerifiedPackage | None = None, parent: VerifiedPackage | None = None,
                   snapshot: bool = False) -> VerifiedPackage:
    """Capture and validate bytes once. A snapshot uses inputs/<release>/<digest>."""
    identity = _RELEASE_ID.fullmatch(request.release_id)
    _need(identity is not None and identity.group(1).upper() == request.version, "WRONG_RELEASE")
    _need(_USES[request.version] == request.purpose, "WRONG_PURPOSE")
    _need(_HEX_DIGEST.fullmatch(request.plan_sha256) and request.now.utcoffset() == timedelta(0), "PLAN_PIN")
    if snapshot:
        _need(path.parts[-4:-1] == ("04-execution", "inputs", request.release_id), "SNAPSHOT")
    else:
        _need(path.parts[-4:] == ("03-knowledge", "releases", request.version.lower(), request.release_id),
              "WRONG_RELEASE")
    manifest, ready, hashes, files = _verify_envelope(path, contract, request)
    digest, ready_digest = sha256(files["MANIFEST.json"]), sha256(files["READY.json"])
    if snapshot:
        _need(path.name == digest and path.parent.name == request.release_id, "SNAPSHOT")
    for filename in contract["payload_by_version"][request.version]:
        if filename.endswith(".json"):
            _json(files[filename], inspect=filename != "SCHEMA.json")
        elif filename.endswith(".md"):
            _private(_text(files[filename]))
    corpus, fixture = _verify_lineage(contract, request, manifest, files, hashes, dev, parent)
    fingerprints = _verify_rows(contract, request, files, manifest, ready, evidence, dev, parent)
    verified = VerifiedPackage(path, request, digest, ready_digest, ready["status"], corpus, fixture,
                               manifest["benchmark_commitment"], _utc(ready["timestamp"]), fingerprints, files,
                               tuple(item for item in (dev, parent) if item is not None))
    if request.version != "DPO":
        for filename in _CORPORA:
            verified.check_sqlite(filename, (), ())
    _need(set(manifest["reviewers"]) <= evidence.trusted_reviewers, "HUMAN_REVIEW")
    _need(evidence.validate_reports(verified), "REPORT")
    if request.version != "DPO":
        _need(evidence.validate_citations is not None, "CITATION")
        for kind in {"train", "validation", "development"} & manifest["counts"].keys():
            for row in _rows(files[f"{kind}.jsonl"]):
                _need(evidence.validate_citations(row, verified), "CITATION")
    return verified
