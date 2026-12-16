"""Bind a private Modal worker to current, authenticated coordinator evidence.

The private deployment supplies the coordinator key and its own allocation ID
through trusted configuration. The coordinator attests provider state and the
conservative research ledger. This module verifies that reply and never creates
a reservation, submits a job or loads data.
"""

from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
import re
import secrets
import time

from . import registration
from .checkpoint import _RUN_ID, canonical_json
from .scale_job import Lease, Scope, _valid_lease


_WORKSPACE = "vietlawassist-research"
_ENVIRONMENT = "vla-v3-research"
# Plan V3.1 section 6. Keep the opening threshold distinct from the live cap.
_OPEN_LIMIT = 16_808_000
_HARD_CAP = 21_010_000
# Use the same billing freshness window as the existing Modal research launcher.
_MAX_OBSERVATION_AGE = 180
_ALLOCATION_ID = re.compile(r"ap-[A-Za-z0-9]{10,64}\Z")
_SIGNATURE_DOMAIN = b"VLA/scale-coordinator/modal-observation/v1\x00"


@dataclass(frozen=True)
class AllocationEvidence:
    """Coordinator's snapshot for an existing reservation.

    Opening total includes this reservation. Other commitments at observation
    time include workspace usage and outstanding reservations attributable to
    other allocations. If the ledger cannot isolate all charges for this
    allocation, use the full conservative workspace bound. Available credit is
    the conservative amount available to cover this allocation in full.
    """

    lease: Lease
    workspace: str
    environment: str
    observed_at: int
    billing_start: int
    billing_end: int
    opening_total_microusd: int
    other_committed_microusd: int
    billed_microusd: int
    available_for_allocation_microusd: int
    active: bool
    private: bool
    hard_stop_enforced: bool
    revoked: bool


def signing_bytes(scope: Scope, challenge: str, evidence: AllocationEvidence) -> bytes:
    """Domain-separated bytes for the coordinator's Ed25519 reply."""
    return _SIGNATURE_DOMAIN + canonical_json({
        "challenge": challenge, "requested_scope": asdict(scope), "evidence": asdict(evidence),
    })


def _approved_until(evidence: AllocationEvidence, now: float) -> int | None:
    if (
        (evidence.workspace, evidence.environment) != (_WORKSPACE, _ENVIRONMENT)
        or evidence.active is not True or evidence.private is not True
        or evidence.hard_stop_enforced is not True or evidence.revoked is not False
        or any(type(stamp) is not int for stamp in (
            evidence.billing_start, evidence.observed_at, evidence.billing_end
        ))
        or not 0 <= evidence.billing_start <= evidence.observed_at <= now < evidence.billing_end
    ):
        return None
    cost = evidence.lease.authorized_cost_microusd
    if (
        any(type(amount) is not int or amount < 0 for amount in (
            evidence.opening_total_microusd, evidence.other_committed_microusd,
            evidence.billed_microusd, evidence.available_for_allocation_microusd,
        ))
        or evidence.billed_microusd != 0
        or not cost <= evidence.opening_total_microusd < _OPEN_LIMIT
        or evidence.other_committed_microusd + cost > _HARD_CAP
        or cost > evidence.available_for_allocation_microusd
    ):
        return None
    expiry = min(evidence.lease.authorized_until, evidence.billing_end,
                 evidence.observed_at + _MAX_OBSERVATION_AGE)
    return expiry if now < expiry else None


def bind_current_lease(
    *, scope: Scope, identities: dict, allocation_id: str, coordinator_public_key: bytes,
    fetch: Callable[[Scope, str], tuple[AllocationEvidence, bytes] | None],
) -> Callable[[Scope], Lease | None]:
    """Create the verifier passed as scale_job.run_frozen_arm(current_lease=...).

    The fetch adapter runs inside the private worker. It must request a signed
    response from the coordinator and use a bounded transport timeout. The
    coordinator must independently check the specific allocation, reservation,
    stop policy and billing snapshot before signing. The key and allocation ID
    come from the deployment, never from the reply or a caller's run request.
    """
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    pin = registration.registration_pin(identities)
    if (
        not isinstance(scope, Scope) or scope.arm not in ("C3", "C4")
        or type(scope.cohort_size) is not int or scope.cohort_size not in (448, 1000)
        or not isinstance(scope.attempt_id, str) or not _RUN_ID.fullmatch(scope.attempt_id)
        or scope.registration_sha256 != pin
    ):
        raise ValueError("invalid scale scope or registration")
    identity = identities[scope.arm]
    if (identity["data_digest"], identity["manifest_sha256"]) != (
        scope.release_sha256, scope.approval_sha256
    ):
        raise ValueError("registration does not bind this release and approval")
    if not (isinstance(allocation_id, str) and _ALLOCATION_ID.fullmatch(allocation_id)
            and type(coordinator_public_key) is bytes and len(coordinator_public_key) == 32
            and callable(fetch)):
        raise ValueError("invalid coordinator or allocation binding")
    key = Ed25519PublicKey.from_public_bytes(coordinator_public_key)
    budget_pin = identity["budget_receipt"]

    def current_lease(requested_scope: Scope) -> Lease | None:
        if requested_scope != scope:
            return None
        challenge = secrets.token_hex(32)
        try:
            reply = fetch(scope, challenge)
            if not isinstance(reply, tuple) or len(reply) != 2:
                return None
            evidence, signature = reply
            if (type(evidence) is not AllocationEvidence or type(evidence.lease) is not Lease
                    or type(signature) is not bytes or len(signature) != 64):
                return None
            key.verify(signature, signing_bytes(scope, challenge, evidence))
        except (InvalidSignature, OSError, TypeError, ValueError):
            return None

        now = time.time()
        lease = evidence.lease
        if lease.allocation_id != allocation_id or not _valid_lease(lease, scope, budget_pin, now):
            return None
        expiry = _approved_until(evidence, now)
        return replace(lease, authorized_until=expiry) if expiry is not None else None

    return current_lease
