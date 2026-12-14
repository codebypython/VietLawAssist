"""Bind citation metadata to evidence supplied by a caller's trusted resolver.

This module handles no source text, signatures, identity enrollment or release
state. It has no default trusted resolver. Fixtures can exercise the matching
rules with synthetic metadata and proof references.
"""
from collections.abc import Callable
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import re
import unicodedata

from .legal import civil_date


_CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}")
_PRINCIPAL = re.compile(r"[A-Za-z][A-Za-z0-9_-]{1,63}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_ARTICLE_NUMBER = re.compile(r"[0-9]+[a-zđ]?")
_POINT = re.compile(r"[a-zđ]+")
_PAGE = re.compile(r"[1-9][0-9]*")
_ACTIONS = ("read", "store", "train", "cloud", "distribute")


@dataclass(frozen=True)
class Citation:
    kind: str
    source_id: str
    scope: str
    edition_id: str
    path: tuple[str, ...]
    file_sha256: str
    span_sha256: str


@dataclass(frozen=True)
class Version:
    citation: Citation
    effective_from: str | None
    effective_until_exclusive: str | None
    transition_required: bool
    author_id: str


@dataclass(frozen=True)
class Request:
    citation: Citation
    as_of: str
    use_on: str
    action: str
    purpose: str
    destination: str


@dataclass(frozen=True)
class Permission:
    citation: Citation
    action: str
    purpose: str
    destination: str
    valid_from: str
    valid_until_exclusive: str | None
    status: str


@dataclass(frozen=True)
class Proof:
    principal: str
    receipt_sha256: str


@dataclass(frozen=True)
class Decision:
    code: str
    citation: Citation | None = None


Authenticate = Callable[[str, Proof, str], bool]


def _matches(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _valid_path(kind, path):
    if type(path) is not tuple or not all(
            type(piece) is str and 0 < len(piece) <= 128 and piece.strip() == piece
            and unicodedata.is_normalized("NFC", piece)
            and not any(unicodedata.category(char).startswith("C") for char in piece)
            for piece in path):
        return False
    if kind == "legal":
        if len(path) not in (2, 4, 6) or path[0] != "article" or not _matches(_ARTICLE_NUMBER, path[1]):
            return False
        if len(path) >= 4 and (path[2] != "clause" or not _matches(_ARTICLE_NUMBER, path[3])):
            return False
        return len(path) != 6 or path[4] == "point" and _matches(_POINT, path[5])
    if len(path) == 2:
        return path[0] == "section" or path[0] == "page" and _matches(_PAGE, path[1])
    return len(path) == 4 and path[0] == "page" and _matches(_PAGE, path[1]) and path[2] == "section"


def _valid_citation(citation):
    return (type(citation) is Citation and citation.kind in ("legal", "academic")
            and all(_matches(_CODE, value)
                    for value in (citation.source_id, citation.scope, citation.edition_id))
            and _valid_path(citation.kind, citation.path)
            and _matches(_DIGEST, citation.file_sha256)
            and _matches(_DIGEST, citation.span_sha256))


def _valid_usage(action, purpose, destination):
    return action in _ACTIONS and _matches(_CODE, purpose) and _matches(_CODE, destination)


def _valid_proof(proof):
    return (type(proof) is Proof and _matches(_PRINCIPAL, proof.principal)
            and _matches(_DIGEST, proof.receipt_sha256))


def _json(item):
    return json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def claim_sha256(kind, record):
    """Hash the full claim and its purpose to prevent proof reuse across gates."""
    if kind == "catalogue":
        payload = sorted((asdict(version) for version in record), key=_json)
    elif kind in ("review", "rights"):
        payload = asdict(record)
    else:
        raise ValueError("unknown evidence claim")
    encoded = _json(["vla03-citation-evidence-v1", kind, payload]).encode("utf-8")
    return sha256(encoded).hexdigest()


def _verified(authenticate, kind, proof, record):
    if authenticate is None or not _valid_proof(proof):
        return False
    try:
        return authenticate(kind, proof, claim_sha256(kind, record)) is True
    except Exception:
        # The resolver owns diagnostics. Its errors can contain private metadata.
        return False


def _interval(start, end):
    first = civil_date(start)
    after_last = civil_date(end) if end is not None else None
    if after_last is not None and first >= after_last:
        raise ValueError("invalid interval")
    return first, after_last


def _inside(period, day):
    first, after_last = period
    return first <= day and (after_last is None or day < after_last)


def _locator(citation):
    return citation.kind, citation.source_id, citation.scope, citation.path


def _version_at(versions, pinned, day):
    candidates = [record for record in versions if _locator(record.citation) == _locator(pinned)]
    if not candidates:
        return "NO_EXACT_LOCATOR", None
    active = []
    for record in candidates:
        if record.effective_from is None:
            return "UNKNOWN_EFFECTIVE_INTERVAL", None
        try:
            if _inside(_interval(record.effective_from, record.effective_until_exclusive), day):
                active.append(record)
        except ValueError:
            return "INVALID_VERSION", None
    if any(record.transition_required for record in active):
        return "TRANSITION_REQUIRED", None
    if not active:
        return "NO_EFFECTIVE_VERSION", None
    if len(active) != 1:
        return "AMBIGUOUS_VERSION", None
    (record,) = active
    if record.citation != pinned:
        return "VERSION_PIN_MISMATCH", None
    return None, record


def _rights_at(grants, request, day, authenticate):
    active = []
    for entry in grants:
        if type(entry) is not tuple or len(entry) != 2 or type(entry[0]) is not Permission:
            return "INVALID_RIGHTS"
        permission, proof = entry
        if (not _valid_citation(permission.citation)
                or not _valid_usage(permission.action, permission.purpose, permission.destination)
                or permission.status not in ("ALLOWED", "DENIED", "UNKNOWN")):
            return "INVALID_RIGHTS"
        if (permission.citation, permission.action, permission.purpose, permission.destination) != (
                request.citation, request.action, request.purpose, request.destination):
            continue
        try:
            if _inside(_interval(permission.valid_from, permission.valid_until_exclusive), day):
                active.append((permission, proof))
        except ValueError:
            return "INVALID_RIGHTS"
    if len(active) > 1:
        return "RIGHTS_AMBIGUOUS"
    if not active or active[0][0].status != "ALLOWED":
        return "RIGHTS_REQUIRED"
    permission, proof = active[0]
    if not _verified(authenticate, "rights", proof, permission):
        return "RIGHTS_PROOF_UNVERIFIED"
    return None


def _reviews(version, reviewers, catalogue, authenticate):
    if len(reviewers) < 2:
        return "REVIEW_REQUIRED"
    if not all(_valid_proof(proof) for proof in reviewers):
        return "REVIEW_PROOF_UNVERIFIED"
    ids = {proof.principal.lower() for proof in reviewers}
    digests = {proof.receipt_sha256 for proof in reviewers}
    if len(ids) != len(reviewers) or len(digests) != len(reviewers):
        return "REVIEW_NOT_INDEPENDENT"
    if catalogue.receipt_sha256 in digests or not all(
            _verified(authenticate, "review", proof, version) for proof in reviewers):
        return "REVIEW_PROOF_UNVERIFIED"
    return None


def lookup(request: Request, versions: tuple[Version, ...],
           grants: tuple[tuple[Permission, Proof], ...], reviewers: tuple[Proof, ...],
           *, catalogue: Proof | None = None, authenticate: Authenticate | None = None) -> Decision:
    """Return the unique metadata match after verifying all scoped claims.

    The caller supplies the authoritative complete version inventory and a
    resolver that checks claim digests, authority, revocation, and separate
    authenticated human identities and independence for reviews. The application
    supplies the intended purpose, destination and actual date of use. These
    facts cannot be established from the hashes in this module.
    """
    if (type(request) is not Request or not _valid_citation(request.citation)
            or not _valid_usage(request.action, request.purpose, request.destination)):
        return Decision("INVALID_REQUEST")
    try:
        day_of_event, day_of_use = civil_date(request.as_of), civil_date(request.use_on)
    except ValueError:
        return Decision("INVALID_REQUEST")
    if type(versions) is not tuple or not all(
            type(record) is Version and _valid_citation(record.citation)
            and type(record.transition_required) is bool
            and _matches(_PRINCIPAL, record.author_id) for record in versions):
        return Decision("INVALID_VERSION")
    if not _verified(authenticate, "catalogue", catalogue, versions):
        return Decision("CATALOGUE_UNVERIFIED")
    failure, version = _version_at(versions, request.citation, day_of_event)
    if failure:
        return Decision(failure)
    if type(grants) is not tuple:
        return Decision("INVALID_RIGHTS")
    failure = _rights_at(grants, request, day_of_use, authenticate)
    if failure:
        return Decision(failure)
    if type(reviewers) is not tuple:
        return Decision("REVIEW_REQUIRED")
    failure = _reviews(version, reviewers, catalogue, authenticate)
    if failure:
        return Decision(failure)
    return Decision("MATCHED_EVIDENCE", version.citation)
