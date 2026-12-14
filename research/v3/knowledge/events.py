"""In-memory rehearsal of the 3.0-plan.2 coordination rules.

Drill events and toy manifests are intentionally distinct from operational
artifacts. This module cannot write an event, verify a real release, grant a
permit, or resolve an operational incident. Import it only from test tooling.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import hashlib
import json
import re

from jsonschema import Draft202012Validator, FormatChecker


class DrillError(ValueError):
    """A compact failure code for tests and synthetic receipts."""


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _require(condition, code):
    if not condition:
        raise DrillError(code)


def _unique(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs), "JSON_DUPLICATE_KEY")
    return result


def _read(raw):
    try:
        _require(isinstance(raw, bytes) and b"\r" not in raw, "JSON_ENCODING")
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                           parse_constant=lambda _: _require(False, "JSON_CONSTANT"))
        _require(isinstance(value, dict), "JSON_OBJECT")
        return value
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DrillError("JSON_ENCODING") from exc


def _is_utc_timestamp(value):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
                        r"(?:\.[0-9]+)?(?:Z|\+00:00)", value):
        return False
    try:
        return datetime.fromisoformat(value).utcoffset() == timedelta(0)
    except ValueError:
        return False


@dataclass(frozen=True)
class ObservedCopy:
    manifest: bytes
    ready: bytes
    payload: bytes
    rights_valid: bool


@dataclass
class _Release:
    manifest: str
    draft: str
    parents: tuple[str, ...]
    state: str = "DATA_DRAFT"
    offer: str | None = None
    marker: str | None = None
    purpose: str | None = None
    ack: str | None = None
    nack: str | None = None
    incidents: set[str] = field(default_factory=set)


_READY = {"READY_FOR_PILOT", "READY_FOR_TRAINING"}
_PURPOSES = {"DEV": "evaluate_dev", "V1": "pilot", "V2": "train",
             "V3": "train", "DPO": "preferences"}
_RECHECK = {"start", "resume", "checkpoint", "finish", "export"}


class Drill:
    """Apply the observed sequence to independent streams of synthetic events.

    The caller supplies causal observations (draft precedes offer, offer precedes
    its replies). Duplicate byte-identical deliveries can appear at any point.
    Gaps and conflicting identities are sticky faults. Restart the rehearsal
    from complete ordered input after either fault.
    """

    def __init__(self, contract, *, plan_digest):
        _require(contract["version"] == "3.0-plan.2", "CONTRACT")
        self._events = Draft202012Validator(contract["schemas"]["event"],
                                            format_checker=FormatChecker())
        self._ready = Draft202012Validator(contract["schemas"]["ready"],
                                           format_checker=FormatChecker())
        self._plan = plan_digest
        self._transitions = contract["transitions"]
        self._release_policy = contract["release_policy"]
        self._heads = {}
        self._seen = {}
        self._faults = set()
        self._releases = {}

    @property
    def seen(self):
        return frozenset(self._seen)

    def next_link(self, owner, release_id):
        seq, previous = self._heads.get((owner, release_id), (0, None))
        return seq + 1, previous

    def _lineage(self, identity, seen=None):
        visited = seen if seen is not None else set()
        if identity not in visited:
            visited.add(identity)
            for parent in self._releases[identity].parents:
                self._lineage(parent, visited)
        return visited

    @staticmethod
    def _toy_manifest(copy):
        _require(isinstance(copy, ObservedCopy), "COPY_REQUIRED")
        manifest = _read(copy.manifest)
        _require(manifest.get("drill") is True, "SYNTHETIC_ONLY")
        _require(set(manifest) == {"drill", "release_id", "parent_ids", "payload_sha256"},
                 "TOY_MANIFEST")
        parents = manifest["parent_ids"]
        _require(isinstance(parents, list) and all(isinstance(item, str) for item in parents)
                 and len(set(parents)) == len(parents), "TOY_LINEAGE")
        _require(digest(copy.payload) == manifest["payload_sha256"], "PAYLOAD_DIGEST")
        return manifest

    def _copy(self, copy, identity, manifest_digest, ready_digest):
        manifest = self._toy_manifest(copy)
        _require(manifest["release_id"] == identity, "COPY_IDENTITY")
        _require(digest(copy.manifest) == manifest_digest, "MANIFEST_DIGEST")
        _require(digest(copy.ready) == ready_digest, "READY_DIGEST")
        _require(copy.rights_valid is True, "RIGHTS")
        marker = _read(copy.ready)
        _require(self._ready.is_valid(marker) and _is_utc_timestamp(marker["timestamp"]),
                 "READY_SCHEMA")
        _require("FIXTURE_ONLY" in marker["limitations"], "SYNTHETIC_ONLY")
        _require(marker["release_id"] == identity and marker["manifest_sha256"] == manifest_digest
                 and marker["plan_manifest_sha256"] == self._plan, "READY_BINDING")
        _require(marker["sha256sums_sha256"] == digest(copy.payload), "TOY_CHECKSUM_BINDING")
        return marker

    def _fault(self, condition, release_id, code):
        if not condition:
            self._faults.add(release_id)
        _require(condition, code)

    def _incident_open(self, identity):
        return any(self._releases[entry].incidents for entry in self._lineage(identity))

    def _runtime_reason(self, identity):
        lineage = self._lineage(identity)
        if lineage & self._faults:
            return "CHAIN_FAULT"
        if self._incident_open(identity):
            return "INCIDENT_OPEN"
        if any(self._releases[item].state == "REJECTED" for item in lineage - {identity}):
            return "PARENT_REJECTED"
        return None

    def ingest(self, raw, *, publisher=None, observed=None, remediation_verified=False):
        """Validate one synthetic observation. Preserve its SHA on exact input bytes."""
        row = _read(raw)
        _require(self._events.is_valid(row) and _is_utc_timestamp(row["timestamp"]),
                 "EVENT_SCHEMA")
        _require(row["event_id"].startswith("drill_"), "SYNTHETIC_ONLY")
        if publisher is not None:
            self._toy_manifest(publisher)
        key, owner, identity = row["event_id"], row["owner"], row["release_id"]
        event_hash = digest(raw)
        if key in self._seen:
            saved, previous_identity = self._seen[key]
            if event_hash != saved:
                self._faults.add(previous_identity)
            self._fault(event_hash == saved, identity, "EVENT_ID_REUSE")
            return event_hash
        next_seq, prev_hash = self.next_link(owner, identity)
        self._fault((row["seq"], row["previous_event_sha256"]) == (next_seq, prev_hash),
                    identity, "CHAIN_ORDER")
        self._apply(row, event_hash, publisher, observed, remediation_verified)
        self._seen[key] = event_hash, identity
        self._heads[owner, identity] = next_seq, event_hash
        return event_hash

    def _apply(self, row, event_hash, publisher, observed, remediation_verified):
        identity, kind = row["release_id"], row["kind"]
        previous, offered_manifest = row["ref_event_sha256"], row["manifest_sha256"]
        release = self._releases.get(identity)
        _require(kind == "SUPERSEDED" or row["replacement_id"] is None, "REPLACEMENT_UNEXPECTED")
        if kind == "DATA_DRAFT":
            _require(release is None and previous is None, "DRAFT_EXISTS")
            manifest = self._toy_manifest(publisher)
            _require(digest(publisher.manifest) == offered_manifest
                     and manifest["release_id"] == identity, "DRAFT_BINDING")
            parents = tuple(manifest["parent_ids"])
            _require(all(item in self._releases and self._releases[item].offer for item in parents),
                     "PARENT_MISSING")
            self._releases[identity] = _Release(offered_manifest, event_hash, parents)
            return

        _require(release is not None and release.manifest == offered_manifest, "EVENT_MANIFEST")
        if kind == "INCIDENT":
            release.incidents.add(event_hash)
            return
        if kind == "RESOLVED":
            _require(previous in release.incidents, "INCIDENT_REFERENCE")
            _require(remediation_verified is True, "INCIDENT_EVIDENCE")
            release.incidents.remove(previous)
            return
        if kind in {"ACK", "NACK"}:
            self._reply(row, release, observed)
            return

        _require(kind in self._transitions[release.state], "RELEASE_TRANSITION")
        if kind in _READY:
            _require(previous == release.draft, "DRAFT_REFERENCE")
            blocker = self._runtime_reason(identity)
            _require(blocker is None, blocker)
            marker = self._copy(publisher, identity, offered_manifest, row["ready_sha256"])
            _require(marker["status"] == kind == self._release_policy[marker["version"]],
                     "READY_STATUS")
            release.offer = event_hash
            release.marker = row["ready_sha256"]
            release.purpose = _PURPOSES[marker["version"]]
        else:
            expected = release.offer or release.draft
            _require(previous == expected, "RELEASE_REFERENCE")
            if kind == "SUPERSEDED":
                replacement = row["replacement_id"]
                target = self._releases.get(replacement)
                _require(replacement != identity and target is not None and target.state in _READY
                         and self._runtime_reason(replacement) is None, "REPLACEMENT_NOT_READY")
        release.state = kind

    def _reply(self, row, release, observed):
        ref, kind = row["ref_event_sha256"], row["kind"]
        _require(release.state in _READY and ref == release.offer, "OFFER_REFERENCE")
        _require(row["ready_sha256"] == release.marker, "READY_REFERENCE")
        if kind == "NACK":
            if release.nack != "TRANSFER_HASH_MISMATCH" and release.nack is not None:
                _require(row["reason_code"] != "TRANSFER_HASH_MISMATCH", "NACK_OPEN")
            release.nack = row["reason_code"]
            release.ack = None
            return
        blocker = self._runtime_reason(row["release_id"])
        _require(blocker is None, blocker)
        _require(release.nack in {None, "TRANSFER_HASH_MISMATCH"}, "NACK_OPEN")
        _require(row["observed_sha256"] == row["manifest_sha256"], "OBSERVED_DIGEST")
        self._copy(observed, row["release_id"], release.manifest, release.marker)
        release.nack = None
        release.ack = ref

    def check(self, release_id, purpose, action, observed):
        """Return synthetic reason codes, with incidents preceding routine errors."""
        _require(action in _RECHECK, "NOT_AUTHORIZED")
        release = self._releases.get(release_id)
        if self._faults and release_id in self._faults:
            return ["CHAIN_FAULT"]
        if release is None:
            return ["RELEASE_UNKNOWN"]
        blocker = self._runtime_reason(release_id)
        if blocker:
            return [blocker]
        if release.state in {"REJECTED", "DATA_DRAFT"}:
            return [release.state]
        if release.state == "SUPERSEDED" and action != "finish":
            return ["SUPERSEDED"]
        if release.purpose != purpose:
            return ["PURPOSE_MISMATCH"]
        if release.nack:
            return ["NACK_OPEN"]
        if release.ack is None or release.ack != release.offer:
            return ["ACK_REQUIRED"]
        try:
            self._copy(observed, release_id, release.manifest, release.marker)
        except DrillError as exc:
            return [str(exc)]
        return []
