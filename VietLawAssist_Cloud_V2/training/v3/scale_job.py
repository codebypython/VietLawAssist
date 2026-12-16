"""Worker entry point for a released 448/1000 QLoRA arm.

The private worker supplies a trusted verifier backed by the coordinator and
the provider allocation. The verifier authenticates a current observation,
including the privacy of the allocation, its hard timeout and the cost cap.
This module has no CLI or file-based bypass and does not submit allocations.
"""

from dataclasses import dataclass
import json
from pathlib import Path
import time
from typing import Callable

from . import qlora, registration, scale_release, scale_study
from .checkpoint import _assert_safe_directory, _is_digest, _RUN_ID, canonical_json
from .kaggle_job import ensure_disk


@dataclass(frozen=True)
class Scope:
    release_sha256: str
    approval_sha256: str
    registration_sha256: str
    cohort_size: int
    arm: str
    attempt_id: str


@dataclass(frozen=True)
class Lease:
    """Authenticated authority and current reserved charges for one allocation."""

    scope: Scope
    budget_sha256: str
    gpu: str
    provider: str
    allocation_id: str
    authorized_until: int
    allocation_stops_at: int
    quoted_cost_microusd: int
    authorized_cost_microusd: int


def _valid_lease(lease, scope, budget_sha256, now):
    return (
        isinstance(lease, Lease)
        and lease.scope == scope
        and lease.budget_sha256 == budget_sha256
        and lease.provider == "modal"
        and isinstance(lease.allocation_id, str)
        and bool(lease.allocation_id.strip())
        and lease.gpu in ("L4", "T4")
        and type(lease.authorized_until) is int
        and type(lease.allocation_stops_at) is int
        and now < lease.authorized_until <= lease.allocation_stops_at
        and type(lease.quoted_cost_microusd) is int
        and type(lease.authorized_cost_microusd) is int
        and 0 <= lease.quoted_cost_microusd <= lease.authorized_cost_microusd
    )


def run_frozen_arm(
    *,
    scope: Scope,
    release: Path,
    identities: dict,
    current_lease: Callable[[Scope], Lease | None],
    root: Path,
    base: Path,
    resume=None,
):
    """Load a pinned release and start one arm in an isolated Modal worker.

    Each verifier invocation must yield a fresh authenticated lease or None if
    revoked. The budget commitment is the selected arm's registered receipt.
    The provider is responsible for enforcing the allocation's hard stop even
    during a blocking CUDA call. QLoRA checks the actual device, offline
    environment and model bytes, then rechecks the lease throughout training.
    """
    if (
        not isinstance(scope, Scope)
        or not all(_is_digest(pin) for pin in (
            scope.release_sha256, scope.approval_sha256, scope.registration_sha256
        ))
        or type(scope.cohort_size) is not int
        or scope.cohort_size not in (448, 1000)
        or scope.arm not in ("C3", "C4")
        or not isinstance(scope.attempt_id, str)
        or not _RUN_ID.fullmatch(scope.attempt_id)
    ):
        raise ValueError("invalid scale attempt scope")
    if not callable(current_lease):
        raise PermissionError("an authenticated coordinator lease is required")

    identities = json.loads(canonical_json(identities))
    pin = registration.registration_pin(identities)
    identity = identities[scope.arm]
    if (
        pin != scope.registration_sha256
        or identity["data_digest"] != scope.release_sha256
        or identity["manifest_sha256"] != scope.approval_sha256
    ):
        raise ValueError("registration does not bind the release and its approval")
    budget_pin = identity["budget_receipt"]
    first = current_lease(scope)
    now = time.time()
    if not _valid_lease(first, scope, budget_pin, now):
        raise PermissionError("missing, expired, or unbudgeted scale lease")
    hard_deadline = time.monotonic() + first.allocation_stops_at - now

    def authorize(pair_pin, arm):
        if pair_pin != pin or arm != scope.arm or time.monotonic() >= hard_deadline:
            return False
        current = current_lease(scope)
        return (
            _valid_lease(current, scope, budget_pin, time.time())
            and time.monotonic() < hard_deadline
            and current.allocation_id == first.allocation_id
            and current.allocation_stops_at == first.allocation_stops_at
            and current.authorized_cost_microusd == first.authorized_cost_microusd
            and current.gpu == first.gpu
        )

    study = scale_release.load(release, scope.release_sha256, scope.approval_sha256)
    qlora.require_live(lambda: authorize(pin, scope.arm))
    if study.recipe.gpu != first.gpu:
        raise PermissionError("allocation hardware differs from the study recipe")
    config = scale_study.pair_config(study, scope.cohort_size)
    if qlora.digest(config) != identity["config_sha256"] or study.recipe.seed != identity["seed"]:
        raise ValueError("registered scale configuration does not match the release")

    _assert_safe_directory(root.parent)
    ensure_disk(base, root, fetch=False)
    qlora.require_live(lambda: authorize(pin, scope.arm))
    root.mkdir()
    return scale_study.run_arm(
        study=study, size=scope.cohort_size, arm=scope.arm, identities=identities,
        expected_pin=pin, authorize=authorize, root=root, base=base, resume=resume,
    )
