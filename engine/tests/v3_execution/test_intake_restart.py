"""Focused rejection checks for transfer recovery and lineage."""
import shutil
from dataclasses import replace

import pytest

from research.v3.execution.intake import ContractError, verify_package
from research.v3.execution.intake_events import authorize
from test_intake_contract import Fixture, contract, permit, sha, versions


def test_fresh_copy_hashes_and_one_bit_mutation(versions, tmp_path):
    dev, v1, _v2 = versions
    source = v1.package()
    snapshot = tmp_path / "04-execution/inputs" / v1.id / v1.digest
    shutil.copytree(v1.path, snapshot)
    copy = verify_package(snapshot, v1.contract, request=v1.request(), evidence=v1.evidence(),
                          dev=dev.package(), snapshot=True)
    assert {name: sha(data) for name, data in copy.files.items()} == {
        name: sha(data) for name, data in source.files.items()
    }
    events, offer = v1.events()
    check = dict(now=v1.request().now, get_evidence=lambda pkg: (v1 if pkg.release_id == v1.id else dev).evidence(),
                 lineage={dev.id: dev.events()})
    assert authorize(copy, v1.contract, events, offer, **check).manifest_sha256 == v1.digest
    train = snapshot / "train.jsonl"
    body = train.read_bytes()
    train.write_bytes(bytes([body[0] ^ 1]) + body[1:])
    with pytest.raises(ContractError, match="PAYLOAD_DIGEST"):
        authorize(copy, v1.contract, events, offer, **check)


def test_nack_must_be_cleared_by_validated_transport_retry(versions):
    _dev, v1, _v2 = versions
    (draft, ready, _), offer = v1.events()
    nack = v1.event("04", "NACK", ref=ready, observed_sha256="a" * 64)
    ack = v1.event("04", "ACK", prior=nack, ref=ready)
    with pytest.raises(ContractError, match="NACK"):
        permit(v1, [draft, ready, nack, ack], offer)
    with pytest.raises(ContractError, match="MISSING_ACK"):
        permit(v1, [draft, ready, nack], offer, transport_retries=frozenset({sha(nack.raw)}))
    assert permit(v1, [draft, ready, nack, ack], offer,
                  transport_retries=frozenset({sha(nack.raw)})).ack_event_sha256 == sha(ack.raw)


def test_incident_of_v1_blocks_v2(versions):
    dev, v1, v2 = versions
    events, offer = v1.events()
    incident = v1.event("04", "INCIDENT", prior=events[-1], ref=events[-1])
    with pytest.raises(ContractError, match="INCIDENT"):
        permit(v2, lineage={dev.id: dev.events(), v1.id: (events + [incident], offer)})
    with pytest.raises(ContractError, match="LINEAGE_OFFER"):
        permit(v2, lineage={dev.id: dev.events()})


def test_resolution_requires_verified_evidence_and_exact_incident(versions):
    _dev, v1, _v2 = versions
    events, offer = v1.events()
    draft, ready, ack = events
    incident = v1.event("04", "INCIDENT", prior=ack, ref=ack)
    fixed = v1.event("03", "RESOLVED", prior=ready, ref=incident, evidence_sha256="a" * 64)
    with pytest.raises(ContractError, match="RESOLUTION"):
        permit(v1, [draft, ready, ack, incident, fixed], offer)
    assert permit(v1, [draft, ready, ack, incident, fixed], offer,
                  resolution_evidence=frozenset({"a" * 64})).manifest_sha256 == v1.digest
    forged = v1.event("03", "RESOLVED", prior=ready, ref=draft, evidence_sha256="a" * 64)
    with pytest.raises(ContractError, match="RESOLUTION"):
        permit(v1, [draft, ready, ack, incident, forged], offer,
               resolution_evidence=frozenset({"a" * 64}))


def test_token_callback_rejects_mask_losing_target(versions):
    _dev, v1, _v2 = versions
    with pytest.raises(ContractError, match="MASKED_TARGET"):
        v1.package(evidence=v1.evidence(validate_tokens=lambda row: False))


def test_review_content_digest_is_bound(versions):
    _dev, v1, _v2 = versions
    evidence = v1.evidence()
    proofs = {key: replace(proof, content_sha256="a" * 64) for key, proof in evidence.reviews.items()}
    with pytest.raises(ContractError, match="HUMAN_REVIEW"):
        v1.package(evidence=replace(evidence, reviews=proofs))


def test_refresh_authorization_including_ancestors(versions):
    from datetime import timedelta
    from test_intake_contract import NOW

    dev, v1, v2 = versions
    package = v2.package()
    events, offer = v2.events()
    fresh = {x.id: x.evidence() for x in versions}

    def recheck(when):
        return authorize(package, v2.contract, events, offer, now=when,
                         get_evidence=lambda current: fresh[current.release_id],
                         lineage={dev.id: dev.events(), v1.id: v1.events()})

    assert recheck(NOW + timedelta(seconds=2)).manifest_sha256 == package.digest
    with pytest.raises(ContractError, match="RIGHTS"):
        recheck(NOW + timedelta(days=1))
    with pytest.raises(ContractError, match="UTC"):
        recheck(NOW - timedelta(minutes=1))
    fresh[v1.id] = replace(fresh[v1.id], rights={})
    with pytest.raises(ContractError, match="RIGHTS"):
        recheck(NOW + timedelta(seconds=3))
