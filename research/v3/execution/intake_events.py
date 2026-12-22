"""Validate the append-only dataset transfer event streams without writing them."""

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Callable
from pathlib import Path

from .intake import (
    ContractError, Evidence, VerifiedPackage, _EVENT_NAME, _RELEASE_ID, _exact_path,
    _json, _need, _read, _schema, _utc, sha256, verify_package,
)


@dataclass(frozen=True)
class EventFile:
    owner: str
    name: str
    raw: bytes = field(repr=False)


@dataclass(frozen=True)
class Offer:
    """Offer already authenticated by the caller against its filtered receipt."""
    release_id: str
    path: str
    manifest_sha256: str
    ready_sha256: str
    event_sha256: str
    event_id: str


@dataclass(frozen=True)
class Authorization:
    release_id: str
    manifest_sha256: str
    ready_sha256: str
    offer_event_sha256: str
    ack_event_sha256: str | None


@dataclass(frozen=True)
class _Event:
    data: dict
    digest: str

    @property
    def kind(self):
        return self.data["kind"]


def read_events(coordination: Path, release_id: str) -> tuple[EventFile, ...]:
    """Capture the exact event filenames for both owners."""
    _need(_RELEASE_ID.fullmatch(release_id), "EVENT_PATH")
    try:
        _exact_path(coordination)
        result = []
        for owner in ("03", "04"):
            directory = coordination / owner / "events" / release_id
            try:
                directory.lstat()
                _exact_path(directory)
            except FileNotFoundError:
                continue
            for path in directory.iterdir():
                _need(_EVENT_NAME.fullmatch(path.name), "EVENT_PATH")
                result.append(EventFile(owner, path.name, _read(path)))
        return tuple(result)
    except (OSError, ContractError):
        raise ContractError("EVENT_PATH") from None


def _events(files, contract, package):
    seen = {}
    by_owner = {"03": [], "04": []}
    for file in files:
        data = _json(file.raw)
        _schema(contract, "event", data)
        name = _EVENT_NAME.fullmatch(file.name)
        _need(name and data["release_id"] == package.release_id and file.owner == data["owner"]
              and (int(name.group(1)), name.group(2)) == (data["seq"], data["event_id"]), "EVENT_PATH")
        identity = (file.owner, data["event_id"])
        if identity in seen:
            _need(seen[identity] == file, "EVENT_REPLAY")
            continue
        seen[identity] = file
        event = _Event(data, sha256(file.raw))
        _need(data["manifest_sha256"] == package.digest or event.kind in {"ACK", "NACK"}, "EVENT_DIGEST")
        _need(_utc(data["timestamp"]) <= package.request.now, "UTC")
        by_owner[file.owner].append(event)
    for owner, events in by_owner.items():
        chronological = sorted(events, key=lambda item: item.data["seq"])
        by_owner[owner] = chronological
        previous = None
        for seq, event in enumerate(chronological, 1):
            _need(event.data["seq"] == seq and event.data["previous_event_sha256"] ==
                  (previous.digest if previous else None), "EVENT_CHAIN")
            _need(previous is None or _utc(previous.data["timestamp"]) <= _utc(event.data["timestamp"]),
                  "EVENT_CHAIN")
            previous = event
    return by_owner


def _publisher_state(events, package, contract, replacements):
    state, draft, ready, closure = None, None, None, None
    for event in events:
        data = event.data
        if event.kind in {"INCIDENT", "RESOLVED"}:
            continue
        if state is None:
            _need(event.kind == "DATA_DRAFT" and data["ref_event_sha256"] is None and data["seq"] == 1,
                  "EVENT_CHAIN")
            draft = event
        else:
            _need(event.kind in contract["transitions"][state], "EVENT_TRANSITION")
        if event.kind in {"READY_FOR_PILOT", "READY_FOR_TRAINING"}:
            _need(event.kind == package.status and data["ready_sha256"] == package.ready_digest
                  and data["ref_event_sha256"] == draft.digest
                  and package.ready_timestamp <= _utc(data["timestamp"]), "READY_BINDING")
            ready = event
        if event.kind in {"REJECTED", "SUPERSEDED"}:
            _need(data["ref_event_sha256"] in {None, (ready or draft).digest}, "EVENT_TRANSITION")
            if event.kind == "SUPERSEDED":
                _need(data["replacement_id"] != package.release_id and data["replacement_id"] in replacements,
                      "REPLACEMENT")
            closure = event
        state = event.kind
    _need(state != "REJECTED", "REJECTED")
    _need(ready is not None, "MISSING_READY_EVENT")
    return ready, closure


def _incidents(streams, resolution_evidence):
    incidents = {event.digest: event for event in streams if event.kind == "INCIDENT"}
    cleared = set()
    for event in streams:
        if event.kind != "RESOLVED":
            continue
        data = event.data
        incident = incidents.get(data["ref_event_sha256"])
        _need(incident is not None and incident.digest not in cleared
              and data["evidence_sha256"] in resolution_evidence
              and _utc(incident.data["timestamp"]) <= _utc(data["timestamp"])
              and (incident.data["owner"] == "04" or incident.data["seq"] < data["seq"]), "RESOLUTION")
        cleared.add(incident.digest)
    _need(incidents.keys() <= cleared, "INCIDENT")


def _offer(package, ready, offer):
    _need(offer is not None, "MISSING_OFFER")
    _need(offer == Offer(package.release_id,
                         f"03-knowledge/releases/{package.request.version.lower()}/{package.release_id}",
                         package.digest, package.ready_digest, ready.digest, ready.data["event_id"]),
          "OFFER_BINDING")


def _consumer_state(events, package, ready, transport_retries):
    ack = None
    can_retry = True
    last = None
    for event in events:
        data = event.data
        if event.kind == "INCIDENT":
            continue
        last = event
        _need(data["manifest_sha256"] == package.digest and data["ready_sha256"] == package.ready_digest
              and data["ref_event_sha256"] == ready.digest
              and _utc(ready.data["timestamp"]) <= _utc(data["timestamp"]), f"{event.kind}_BINDING")
        if event.kind == "ACK":
            _need(data["observed_sha256"] == package.digest, "ACK_BINDING")
            _need(can_retry, "NACK")
            ack = event
        else:
            _need(event.kind == "NACK", "EVENT_TRANSITION")
            ack = None
            # A later ACK may clear an independently confirmed transport error.
            can_retry = can_retry and event.digest in transport_retries and data["observed_sha256"] != package.digest
    _need(last is None or last.kind != "NACK" or can_retry, "NACK")
    return ack


def _fresh(package):
    for name, old_bytes in package.files.items():
        _need(_read(package.path / name) == old_bytes, "PAYLOAD_DIGEST")
    _need({child.name for child in package.path.iterdir()} == package.files.keys(), "INVENTORY")


def authorize(package: VerifiedPackage, contract, events, offer: Offer | None, *,
              now: datetime, get_evidence: Callable[[VerifiedPackage], Evidence],
              require_ack: bool = True, replacements: frozenset[str] = frozenset(),
              resolution_evidence: frozenset[str] = frozenset(), transport_retries: frozenset[str] = frozenset(),
              lineage=None) -> Authorization:
    """Validate transfer evidence. Recheck fresh packages, rights and events at every use.

    Supply prerequisite streams and offers in lineage, keyed by release ID.
    A superseded parent can remain provenance. Incidents block descendants.
    The returned receipt carries no compute or external transfer authorization.
    """
    def inspect(current, stream, recorded_offer, *, ancestor=False):
        _need(now.utcoffset() == timedelta(0) and now >= current.request.now, "UTC")
        _fresh(current)
        proof = get_evidence(current)
        _need(isinstance(proof, Evidence), "RIGHTS")
        current = verify_package(
            current.path, contract, request=replace(current.request, now=now), evidence=proof,
            dev=next((x for x in current.prerequisites if x.request.version == "DEV"), None),
            parent=next((x for x in current.prerequisites if x.request.version != "DEV"), None),
            snapshot=current.path.parent.parent.name == "inputs",
        )
        by_owner = _events(stream, contract, current)
        _incidents((*by_owner["03"], *by_owner["04"]), resolution_evidence)
        ready, closure = _publisher_state(by_owner["03"], current, contract, replacements)
        _offer(current, ready, recorded_offer)
        _need(ancestor or closure is None, "SUPERSEDED")
        ack = _consumer_state(by_owner["04"], current, ready, transport_retries)
        if not ancestor:
            _need(not require_ack or ack is not None, "MISSING_ACK")
        return ready, ack

    ready, ack = inspect(package, events, offer)
    stack = list(package.prerequisites)
    seen = set()
    while stack:
        dependency = stack.pop()
        identity = (dependency.release_id, dependency.digest)
        if identity in seen:
            continue
        seen.add(identity)
        _need(lineage is not None and dependency.release_id in lineage, "LINEAGE_OFFER")
        stream, dependency_offer = lineage[dependency.release_id]
        inspect(dependency, stream, dependency_offer, ancestor=True)
        stack.extend(dependency.prerequisites)
    return Authorization(package.release_id, package.digest, package.ready_digest, ready.digest,
                         ack.digest if ack else None)
