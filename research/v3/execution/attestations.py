"""Offline, proposed attestation adapter for the V3 dataset intake Evidence API.

The caller pins the trust registry from an independently authenticated source.
This module verifies signatures and bindings. Administrative key enrollment and
the authority of the underlying rights and adjudication decisions remain external.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from types import MappingProxyType

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .intake import Evidence, Request, ReviewProof, RightsProof, content_digest, sha256

_FORMAT = "vla-attestation-v1"
_TRUST_FORMAT = "vla-attestation-trust-v1"
_DOMAIN = b"VLA/offline-attestations/v1\x00"
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}")
_HEX = re.compile(r"[a-f0-9]+")
_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
_ACTIONS = frozenset({"read", "store", "train", "cloud", "distribute"})
_ROLES = frozenset({"reviewer", "rights_authority"})
_STATUSES = frozenset({"ALLOWED", "DENIED", "UNKNOWN"})
_SCOPE = {"kind", "plan_sha256", "release_id", "purpose", "subject_id", "content_sha256"}
_SIGNATURE_FIELDS = {"signer", "role", "signed_at"}


class AttestationError(ValueError):
    """A stable error code without source contents or signer metadata."""


def _acquire(condition, code):
    if not condition:
        raise AttestationError(code)


def _canonical(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def _unique_pairs(pairs):
    value = {}
    for key, entry in pairs:
        _acquire(key not in value, "JSON")
        value[key] = entry
    return value


def _read(raw, fields):
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
        _fields(value, fields)
        _acquire(raw == _canonical(value) + b"\n", "JSON")
        return value
    except AttestationError:
        raise
    except (ValueError, AttributeError, RecursionError):
        raise AttestationError("JSON") from None


def _fields(value, fields):
    _acquire(isinstance(value, dict) and set(value) == fields, "SHAPE")


def _hex(value, size=64):
    _acquire(isinstance(value, str) and len(value) == size and _HEX.fullmatch(value), "HEX")
    return value


def _identifier(value):
    _acquire(isinstance(value, str) and _ID.fullmatch(value), "IDENTIFIER")
    return value


def _revision(value):
    if value is None:
        return None
    _acquire(isinstance(value, str) and 0 < len(value) <= 160 and value.isprintable()
             and value.strip() == value, "REVISION")
    return value


def _utc(value):
    _acquire(isinstance(value, str) and _TIME.fullmatch(value), "TIME")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise AttestationError("TIME") from None


def _list(value):
    _acquire(isinstance(value, list), "SHAPE")
    return value


def _ids(items, permitted=None):
    values = frozenset(_identifier(value) for value in _list(items))
    _acquire(bool(values) and len(values) == len(items), "SHAPE")
    _acquire(permitted is None or values <= permitted, "SHAPE")
    return values


def signature_bytes(statement: dict, metadata: dict) -> bytes:
    """Build the proposed Ed25519 signing input, independent of platform newlines."""
    _fields(metadata, _SIGNATURE_FIELDS)
    return _DOMAIN + _canonical({"format": _FORMAT, "statement": statement, "signature": metadata})


def rights_subject_digest(row: dict) -> str:
    """Bind an authored row before inserting its rights proof digest and review."""
    rights = {key: value for key, value in row["rights"].items() if key != "proof_sha256"}
    return content_digest({**row, "rights": rights})


@dataclass(frozen=True)
class _Grant:
    subject_id: str
    revision: str | None
    actions: frozenset[str]
    destinations: frozenset[str]


@dataclass(frozen=True)
class _Identity:
    key: bytes
    roles: frozenset[str]
    valid_from: datetime
    valid_until: datetime
    revoked_at: datetime | None
    scopes: tuple[_Grant, ...]

    def active(self, when):
        return self.valid_from <= when < self.valid_until and (
            self.revoked_at is None or when < self.revoked_at
        )


def _grant(value):
    _fields(value, {"subject_id", "revision", "actions", "destinations"})
    return _Grant(_identifier(value["subject_id"]), _revision(value["revision"]),
                  _ids(value["actions"], _ACTIONS), _ids(value["destinations"]))


def _registry(raw, expected_sha, request):
    _acquire(isinstance(raw, bytes) and sha256(raw) == _hex(expected_sha), "TRUST_PIN")
    registry = _read(raw, {"format", "plan_sha256", "identities"})
    _acquire(registry["format"] == _TRUST_FORMAT
             and registry["plan_sha256"] == request.plan_sha256, "TRUST_SCOPE")
    identities = {}
    public_keys = set()
    for row in _list(registry["identities"]):
        _fields(row, {"id", "public_key", "roles", "valid_from", "valid_until", "revoked_at", "rights_scopes"})
        name = _identifier(row["id"])
        key = bytes.fromhex(_hex(row["public_key"]))
        roles = _ids(row["roles"], _ROLES)
        _acquire(name not in identities and key not in public_keys, "DUPLICATE_IDENTITY")
        start, end = _utc(row["valid_from"]), _utc(row["valid_until"])
        revoked = None if row["revoked_at"] is None else _utc(row["revoked_at"])
        _acquire(start < end and (revoked is None or start <= revoked), "KEY_TIME")
        scopes = tuple(_grant(item) for item in _list(row["rights_scopes"]))
        _acquire(("rights_authority" in roles) == bool(scopes), "TRUST_SCOPE")
        _acquire(len({(item.subject_id, item.revision) for item in scopes}) == len(scopes), "TRUST_SCOPE")
        identities[name] = _Identity(key, roles, start, end, revoked, scopes)
        public_keys.add(key)
    _acquire(bool(identities), "TRUST_SCOPE")
    return identities


def _envelope(raw, kind, fields, request):
    envelope = _read(raw, {"format", "statement", "signatures"})
    statement = envelope["statement"]
    _fields(statement, _SCOPE | fields)
    _acquire(envelope["format"] == _FORMAT and statement["kind"] == kind, "ATTESTATION_FORMAT")
    _acquire((statement["plan_sha256"], statement["release_id"], statement["purpose"])
             == (request.plan_sha256, request.release_id, request.purpose), "ATTESTATION_SCOPE")
    _identifier(statement["subject_id"])
    _hex(statement["content_sha256"])
    return statement, _list(envelope["signatures"])


def _signatures(statement, signatures, identities, request, allowed_roles, required_trust_role):
    approved = {}
    for signature in signatures:
        _fields(signature, _SIGNATURE_FIELDS | {"signature"})
        signer = _identifier(signature["signer"])
        role = _identifier(signature["role"])
        signed_at = _utc(signature["signed_at"])
        _acquire(signer not in approved and role in allowed_roles, "SIGNER_ROLE")
        identity = identities.get(signer)
        _acquire(identity is not None and required_trust_role in identity.roles
                 and signed_at <= request.now and identity.active(signed_at)
                 and identity.active(request.now), "UNTRUSTED_SIGNER")
        metadata = {field: signature[field] for field in _SIGNATURE_FIELDS}
        try:
            Ed25519PublicKey.from_public_bytes(identity.key).verify(
                bytes.fromhex(_hex(signature["signature"], 128)), signature_bytes(statement, metadata)
            )
        except InvalidSignature:
            raise AttestationError("INVALID_SIGNATURE") from None
        approved[signer] = (role, signed_at)
    return approved


def _review(raw, request, identities, adjudications):
    statement, signatures = _envelope(raw, "review", {"author_id", "outcome", "adjudication_sha256"}, request)
    author = _identifier(statement["author_id"])
    _acquire(statement["outcome"] == "APPROVED", "REVIEW_OUTCOME")
    adjudication = statement["adjudication_sha256"]
    _acquire(adjudication is None or _hex(adjudication) in adjudications, "ADJUDICATION")
    verified = _signatures(statement, signatures, identities, request,
                           {"author", "independent_reviewer"}, "reviewer")
    _acquire(len(verified) >= 2, "REVIEW_COUNT")
    for name, (role, _) in verified.items():
        _acquire((name == author) == (role == "author"), "REVIEW_INDEPENDENCE")
    independent = tuple(sorted(name for name in verified if name != author))
    _acquire(bool(independent), "REVIEW_INDEPENDENCE")
    proof = ReviewProof(statement["content_sha256"], tuple(sorted(verified)), independent)
    return statement["subject_id"], author, proof


def _required_actions(request):
    actions = {"read", "store"}
    if request.purpose != "evaluate_dev":
        actions.add("train")
    if request.destination != "internal":
        actions.add("cloud")
    return actions


def _rights(raw, request, identities):
    statement, signatures = _envelope(
        raw, "rights", {"revision", "basis_sha256", "decisions", "destinations", "valid_from", "valid_until"}, request,
    )
    subject, revision = statement["subject_id"], _revision(statement["revision"])
    _hex(statement["basis_sha256"])
    decisions = statement["decisions"]
    _fields(decisions, _ACTIONS)
    _acquire(all(isinstance(value, str) and value in _STATUSES for value in decisions.values()), "RIGHTS_ACTIONS")
    allowed = frozenset(action for action, value in decisions.items() if value == "ALLOWED")
    destinations = _ids(statement["destinations"])
    start, end = _utc(statement["valid_from"]), _utc(statement["valid_until"])
    _acquire(start <= request.now < end, "RIGHTS_TIME")
    _acquire(_required_actions(request) <= allowed and request.destination in destinations, "RIGHTS_SCOPE")
    verified = _signatures(statement, signatures, identities, request, {"rights_authority"}, "rights_authority")
    _acquire(len(verified) == 1, "AUTHORITY_COUNT")
    issuer, (_, signed_at) = next(iter(verified.items()))
    _acquire(signed_at < end, "RIGHTS_TIME")
    _acquire(any((subject, revision) == (rule.subject_id, rule.revision)
                 and allowed <= rule.actions and destinations <= rule.destinations
                 for rule in identities[issuer].scopes), "AUTHORITY_SCOPE")
    content = (statement["content_sha256"], decisions, destinations)
    return (subject, revision), content, RightsProof(allowed, destinations, start, end)


def evidence_from_attestations(*, request: Request, trust_bytes: bytes, expected_trust_sha256: str,
                               review_attestations, rights_attestations,
                               validate_reports, validate_citations, validate_tokens,
                               verify_solver=None, verified_adjudications=frozenset()) -> Evidence:
    """Create intake Evidence using authenticated receipts and caller-owned domain checks."""
    _acquire(all(callable(callback) for callback in (validate_reports, validate_citations, validate_tokens)),
             "MISSING_CALLBACK")
    _acquire(isinstance(request.now, datetime) and request.now.utcoffset() == UTC.utcoffset(request.now),
             "TIME")
    _hex(request.plan_sha256)
    _identifier(request.release_id)
    _identifier(request.destination)
    identities = _registry(trust_bytes, expected_trust_sha256, request)
    reviews, review_subjects, review_rows = {}, set(), {}
    for raw in review_attestations:
        subject, author, proof = _review(raw, request, identities, verified_adjudications)
        _acquire(subject not in review_subjects, "DUPLICATE_REVIEW")
        review_subjects.add(subject)
        digest = sha256(raw)
        reviews[digest] = proof
        review_rows[digest] = (subject, author)
    rights, right_subjects, right_content = {}, set(), {}
    for raw in rights_attestations:
        subject, digest, proof = _rights(raw, request, identities)
        _acquire(subject not in right_subjects, "DUPLICATE_RIGHTS")
        right_subjects.add(subject)
        key = (*subject, sha256(raw))
        rights[key] = proof
        right_content[key] = digest
    _acquire(bool(reviews) and bool(rights), "MISSING_ATTESTATIONS")

    def right_matches(key, digest, claim):
        bound = right_content.get(key)
        return bound is not None and bound == (
            digest, {action: claim[action] for action in _ACTIONS}, frozenset(claim["targets"]),
        )

    def verified_tokens(row):
        try:
            receipt = row["review"]["receipt"]
            subject = row["id"]
            review_matches = review_rows.get(receipt) == (subject, row["author_id"])
            if not review_matches or reviews[receipt].content_sha256 != content_digest(row):
                return False
            row_right = (subject, None, row["rights"]["proof_sha256"])
            if not right_matches(row_right, rights_subject_digest(row), row["rights"]):
                return False
            for source in row["sources"]:
                source_right = (source["source_id"], source["version"], source["rights"]["proof_sha256"])
                if not right_matches(source_right, source["content_sha256"], source["rights"]):
                    return False
        except (KeyError, TypeError, ValueError):
            return False
        return validate_tokens(row) is True

    return Evidence(
        reviews=MappingProxyType(reviews),
        rights=MappingProxyType(rights),
        trusted_reviewers=frozenset(name for name, identity in identities.items()
                                    if "reviewer" in identity.roles and identity.active(request.now)),
        validate_reports=lambda package: package.request == request and validate_reports(package) is True,
        validate_citations=validate_citations,
        validate_tokens=verified_tokens,
        verify_solver=verify_solver,
    )
