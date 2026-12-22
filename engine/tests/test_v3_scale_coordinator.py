"""Test Modal scale lease admission using ephemeral signatures and no provider calls."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from VietLawAssist_Cloud_V2.training.v3 import qlora, registration, scale_coordinator as coord, scale_job
from VietLawAssist_Cloud_V2.training.v3.dry_run import synthetic_identity


@pytest.fixture
def reserved(monkeypatch):
    config = {"study_sha256": "1" * 64}
    identities = {
        arm: {
            **synthetic_identity(arm), "run_id": f"lease-{arm}", "model_revision": qlora.REVISION,
            "seed": 3407, "config_sha256": qlora.digest(config),
            "data_digest": "2" * 64, "manifest_sha256": "3" * 64, "budget_receipt": "4" * 64,
        }
        for arm in ("C3", "C4")
    }
    scope = scale_job.Scope(
        "2" * 64, "3" * 64, registration.registration_pin(identities), 1000, "C4", "new-attempt"
    )
    lease = scale_job.Lease(
        scope=scope, budget_sha256="4" * 64, gpu="L4", provider="modal",
        allocation_id="ap-test012345", authorized_until=1100, allocation_stops_at=1140,
        quoted_cost_microusd=90, authorized_cost_microusd=100,
    )
    evidence = coord.AllocationEvidence(
        lease=lease, workspace="vietlawassist-research", environment="vla-v3-research",
        observed_at=1000, billing_start=900, billing_end=2000,
        opening_total_microusd=16_807_999, other_committed_microusd=16_807_899,
        billed_microusd=0, available_for_allocation_microusd=100,
        active=True, private=True, hard_stop_enforced=True, revoked=False,
    )
    clock = Mock(return_value=1000)
    monkeypatch.setattr(coord.time, "time", clock)
    key = Ed25519PrivateKey.generate()
    data = SimpleNamespace(
        clock=clock, scope=scope, evidence=evidence, key=key, config=config, identities=identities,
    )

    def response(requested_scope, challenge):
        assert requested_scope == scope
        return data.evidence, key.sign(coord.signing_bytes(requested_scope, challenge, data.evidence))

    data.fetch = Mock(side_effect=response)
    return data


def verifier(data, **overrides):
    return coord.bind_current_lease(**{
        "scope": data.scope, "identities": data.identities,
        "allocation_id": data.evidence.lease.allocation_id,
        "coordinator_public_key": data.key.public_key().public_bytes_raw(),
        "fetch": data.fetch, **overrides,
    })


def test_valid_response_binds_one_arm_checked_at_each_heartbeat(reserved):
    verify = verifier(reserved)
    assert verify(reserved.scope) == reserved.evidence.lease
    assert verify(reserved.scope) == reserved.evidence.lease
    assert len({args.args[1] for args in reserved.fetch.call_args_list}) == 2
    assert verify(replace(reserved.scope, attempt_id="old-attempt")) is None
    assert reserved.fetch.call_count == 2


def test_reply_signed_for_previous_challenge_cannot_be_replayed(reserved):
    verify = verifier(reserved)
    assert verify(reserved.scope)
    previous = reserved.fetch.side_effect(*reserved.fetch.call_args.args)
    reserved.fetch.side_effect = None
    reserved.fetch.return_value = previous
    assert verify(reserved.scope) is None


def test_unsigned_or_wrongly_signed_report_blocks(reserved):
    foreign = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
    assert verifier(reserved, coordinator_public_key=foreign)(reserved.scope) is None
    reserved.fetch.side_effect = None
    reserved.fetch.return_value = reserved.evidence, b""
    assert verifier(reserved)(reserved.scope) is None


@pytest.mark.parametrize("changes", [
    {"workspace": "production"}, {"environment": "main"}, {"active": False}, {"revoked": True},
    {"private": False}, {"hard_stop_enforced": 1}, {"observed_at": 819}, {"observed_at": 1001},
    {"billing_start": 1001}, {"billing_end": 1000}, {"billed_microusd": 1},
    {"opening_total_microusd": 16_808_000}, {"opening_total_microusd": 16_808_001},
    {"opening_total_microusd": 99},
    {"available_for_allocation_microusd": 99}, {"other_committed_microusd": 21_009_901},
])
def test_signed_but_ineligible_observation_fails_closed(reserved, changes):
    verify = verifier(reserved)
    reserved.evidence = replace(reserved.evidence, **changes)
    assert verify(reserved.scope) is None


@pytest.mark.parametrize("changes", [
    {"authorized_until": 1000}, {"authorized_until": 1141}, {"allocation_stops_at": 1000},
    {"quoted_cost_microusd": 101}, {"authorized_cost_microusd": False},
    {"budget_sha256": "e" * 64}, {"provider": "other"}, {"gpu": "A100"},
])
def test_signed_lease_must_match_worker_constraints(reserved, changes):
    verify = verifier(reserved)
    reserved.evidence = replace(reserved.evidence, lease=replace(reserved.evidence.lease, **changes))
    assert verify(reserved.scope) is None


def test_allocation_and_attempt_cannot_change_during_job(reserved):
    verify = verifier(reserved)
    original = reserved.evidence
    reserved.evidence = replace(original, lease=replace(original.lease, allocation_id="ap-test543210"))
    assert verify(reserved.scope) is None
    reserved.evidence = replace(original, lease=replace(
        original.lease, scope=replace(reserved.scope, attempt_id="wrong-attempt")
    ))
    assert verify(reserved.scope) is None


def test_budget_pin_registration_tampering_stops_before_transport(reserved):
    reserved.identities["C4"]["budget_receipt"] = "5" * 64
    with pytest.raises(ValueError, match="registration"):
        verifier(reserved)
    reserved.fetch.assert_not_called()


def test_transport_timeout_is_not_authorization(reserved):
    verify = verifier(reserved)
    reserved.fetch.side_effect = TimeoutError
    assert verify(reserved.scope) is None


def test_worker_denied_before_release_if_budget_invalid(reserved, monkeypatch, tmp_path):
    release = Mock()
    monkeypatch.setattr(scale_job.scale_release, "load", release)
    verify = verifier(reserved)
    reserved.evidence = replace(reserved.evidence, opening_total_microusd=16_808_001)
    with pytest.raises(PermissionError):
        scale_job.run_frozen_arm(
            scope=reserved.scope, identities=reserved.identities, current_lease=verify,
            release=Path("test-release.gz"), root=tmp_path / "attempt", base=tmp_path / "base",
        )
    release.assert_not_called()
    assert not (tmp_path / "attempt").exists()


def test_provider_stop_revokes_worker_heartbeat(reserved, monkeypatch, tmp_path):
    verify = verifier(reserved)
    recipe = SimpleNamespace(seed=3407, gpu="L4")
    monkeypatch.setattr(scale_job.scale_release, "load", Mock(return_value=SimpleNamespace(recipe=recipe)))
    monkeypatch.setattr(scale_job.scale_study, "pair_config", Mock(return_value=reserved.config))
    monkeypatch.setattr(scale_job, "ensure_disk", Mock())

    def run(**kwargs):
        assert kwargs["authorize"](reserved.scope.registration_sha256, "C4")
        reserved.evidence = replace(reserved.evidence, active=False)
        qlora.require_live(lambda: kwargs["authorize"](reserved.scope.registration_sha256, "C4"))

    monkeypatch.setattr(scale_job.scale_study, "run_arm", run)
    with pytest.raises(PermissionError):
        scale_job.run_frozen_arm(
            scope=reserved.scope, identities=reserved.identities, current_lease=verify,
            release=Path("test-release.gz"), root=tmp_path / "attempt", base=tmp_path / "base",
        )


def test_lease_end_is_bounded_by_observation_validity(reserved):
    verify = verifier(reserved)
    reserved.evidence = replace(reserved.evidence, billing_end=1040)
    assert verify(reserved.scope).authorized_until == 1040
    reserved.clock.return_value = 1040
    assert verify(reserved.scope) is None
