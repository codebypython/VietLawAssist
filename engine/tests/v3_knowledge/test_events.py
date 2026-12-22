"""CPU-only coordination drills. All bytes and operator assertions are synthetic."""
import json
import os
from pathlib import Path

import pytest

from research.v3.knowledge.events import Drill, DrillError, ObservedCopy, digest

PLAN = Path(os.environ.get("VLA_PLAN", Path.home() / ".codex/vietlaw-v3/02-planning"))
CONTRACT = json.loads((PLAN / "DATA-CONTRACT.json").read_bytes())
STAMP = "2026-12-14T00:00:00Z"
V1, V2, V3 = "v1_001", "v2_001", "v3_001"


def encode(value):
    return (json.dumps(value, sort_keys=True) + "\n").encode()


def build(release_id, parents=()):
    version = release_id.split("_")[0].upper()
    payload = ("Synthetic input " + release_id).encode()
    manifest = encode(dict(drill=True, release_id=release_id, parent_ids=list(parents),
                           payload_sha256=digest(payload)))
    counts = {"train": 160, "validation": 32}
    uses = ["pilot"] if version == "V1" else ["train"]
    if version == "DEV":
        counts, uses = {"development": 80, "load": 1}, ["evaluate_dev"]
    state = CONTRACT["release_policy"][version]
    ready = encode(dict(
        release_id=release_id, version=version, status=state, contract=CONTRACT["version"],
        timestamp=STAMP, manifest_sha256=digest(manifest), sha256sums_sha256=digest(payload),
        plan_manifest_sha256=digest((PLAN / "PLAN-MANIFEST.json").read_bytes()),
        sources=["synthetic"], counts=counts, rights_sha256=digest(b"synthetic rights"),
        mode_counts=dict.fromkeys(
            CONTRACT["schemas"]["ready"]["properties"]["mode_counts"]["required"], 10 if version == "DEV" else 24
        ), permitted_uses=uses, limitations=["FIXTURE_ONLY"],
    ))
    return ObservedCopy(manifest, ready, payload, True)


def event(book, bundle, kind, *, owner=None, ref=None, reason="FIXTURE", **overrides):
    identity = json.loads(bundle.manifest)["release_id"]
    actor = owner or ("04" if kind in {"ACK", "NACK"} else "03")
    seq, previous = book.next_link(actor, identity)
    n = len(book.seen) + 1
    row = dict(
        event_id=f"drill_{n}", release_id=identity, owner=actor, kind=kind, seq=seq,
        previous_event_sha256=previous, ref_event_sha256=ref, manifest_sha256=digest(bundle.manifest),
        observed_sha256=digest(bundle.manifest) if kind == "ACK" else None, timestamp=STAMP,
        reason_code=reason, replacement_id=None, evidence_sha256=digest(b"drill evidence"),
        ready_sha256=digest(bundle.ready) if kind in
        {"ACK", "NACK", "READY_FOR_PILOT", "READY_FOR_TRAINING"} else None,
    )
    return encode(row | overrides)


def offer(book, bundle):
    draft = book.ingest(event(book, bundle, "DATA_DRAFT"), publisher=bundle)
    return book.ingest(event(book, bundle, json.loads(bundle.ready)["status"], ref=draft),
                       publisher=bundle)


def acknowledge(book, bundle, ready):
    return book.ingest(event(book, bundle, "ACK", ref=ready), observed=bundle)


@pytest.fixture
def book():
    return Drill(CONTRACT, plan_digest=digest((PLAN / "PLAN-MANIFEST.json").read_bytes()))


def test_v2_does_not_supersede_active_v1(book):
    first = build(V1)
    ready1 = offer(book, first)
    acknowledge(book, first, ready1)
    second = build(V2, (V1,))
    ready2 = offer(book, second)
    acknowledge(book, second, ready2)
    assert book.check(V1, "pilot", "resume", first) == []
    assert book.check(V2, "train", "start", second) == []
    assert book.check(V1, "train", "start", first) == ["PURPOSE_MISMATCH"]
    with pytest.raises(DrillError, match="NOT_AUTHORIZED"):
        book.check(V1, "pilot", "gpu", first)
    book.ingest(event(book, first, "SUPERSEDED", ref=ready1, replacement_id=V2))
    assert book.check(V1, "pilot", "finish", first) == []
    assert book.check(V1, "pilot", "resume", first) == ["SUPERSEDED"]
    assert book.check(V2, "train", "start", second) == []


def test_corrupt_copy_nack_and_recopy(book):
    bundle = build(V1)
    offer_ref = offer(book, bundle)
    corrupt = ObservedCopy(bundle.manifest, bundle.ready, bundle.payload[:-1] + b"!", True)
    with pytest.raises(DrillError, match="PAYLOAD_DIGEST"):
        book.ingest(event(book, bundle, "ACK", ref=offer_ref), observed=corrupt)
    bad_bytes = bundle.manifest[:-1] + b" "
    book.ingest(event(book, bundle, "NACK", ref=offer_ref, reason="TRANSFER_HASH_MISMATCH",
                      observed_sha256=digest(bad_bytes)))
    assert book.check(V1, "pilot", "start", corrupt) == ["NACK_OPEN"]
    acknowledge(book, bundle, offer_ref)
    assert book.check(V1, "pilot", "start", bundle) == []
    assert book.check(V1, "pilot", "export", corrupt) == ["PAYLOAD_DIGEST"]


def test_incident_after_ack_blocks_transitive_derivatives(book):
    first, second, third = build(V1), build(V2, (V1,)), build(V3, (V2,))
    refs = [offer(book, item) for item in (first, second, third)]
    for item, ref in zip((first, second, third), refs, strict=True):
        acknowledge(book, item, ref)
    book.ingest(event(book, first, "SUPERSEDED", ref=refs[0], replacement_id=V2))
    incident = book.ingest(event(book, first, "INCIDENT", owner="04", reason="LEAK_03_04"))
    for item, identity, purpose in [(first, V1, "pilot"), (second, V2, "train"),
                                    (third, V3, "train")]:
        for action in ("start", "resume", "checkpoint", "export", "finish"):
            assert book.check(identity, purpose, action, item) == ["INCIDENT_OPEN"]
    with pytest.raises(DrillError, match="INCIDENT_REFERENCE"):
        book.ingest(event(book, first, "RESOLVED", ref=refs[0]))
    with pytest.raises(DrillError, match="INCIDENT_EVIDENCE"):
        book.ingest(event(book, first, "RESOLVED", ref=incident))
    book.ingest(event(book, first, "RESOLVED", ref=incident), remediation_verified=True)
    assert book.check(V1, "pilot", "resume", first) == ["SUPERSEDED"]


@pytest.mark.parametrize("patch,code", [
    ({"owner": "03"}, "EVENT_SCHEMA"),
    ({"event_id": "real_001"}, "SYNTHETIC_ONLY"),
    ({"previous_event_sha256": "a" * 64, "seq": 3}, "CHAIN_ORDER"),
    ({"event_id": "drill_1"}, "EVENT_ID_REUSE"),
    ({"ref_event_sha256": "a" * 64}, "OFFER_REFERENCE"),
    ({"ready_sha256": "a" * 64}, "READY_REFERENCE"),
    ({"observed_sha256": "a" * 64}, "OBSERVED_DIGEST"),
    ({"timestamp": "impossible"}, "EVENT_SCHEMA"),
])
def test_ack_deny_rules(book, patch, code):
    bundle = build(V1)
    ready = offer(book, bundle)
    defaults = dict(ref_event_sha256=ready)
    with pytest.raises(DrillError, match=code):
        book.ingest(event(book, bundle, "ACK", **(defaults | patch)), observed=bundle)
    expected = "CHAIN_FAULT" if code in {"EVENT_ID_REUSE", "CHAIN_ORDER"} else "ACK_REQUIRED"
    assert book.check(V1, "pilot", "start", bundle) == [expected]


def test_replay_idempotent_and_content_nack_not_bypassed(book):
    bundle = build(V1)
    ready = offer(book, bundle)
    ack = event(book, bundle, "ACK", ref=ready)
    assert book.ingest(ack, observed=bundle) == book.ingest(ack)
    book.ingest(event(book, bundle, "NACK", ref=ready, reason="RIGHTS_WITHDRAWN"))
    with pytest.raises(DrillError, match="NACK_OPEN"):
        acknowledge(book, bundle, ready)
    book.ingest(event(book, bundle, "REJECTED", ref=ready))
    assert book.check(V1, "pilot", "finish", bundle) == ["REJECTED"]


def test_rights_must_be_checked_again_and_markers_must_bind_offer(book):
    bundle = build(V1)
    ready = offer(book, bundle)
    withdrawn = ObservedCopy(bundle.manifest, bundle.ready, bundle.payload, False)
    with pytest.raises(DrillError, match="RIGHTS"):
        book.ingest(event(book, bundle, "ACK", ref=ready), observed=withdrawn)
    acknowledge(book, bundle, ready)
    assert book.check(V1, "pilot", "checkpoint", withdrawn) == ["RIGHTS"]
    marker = json.loads(bundle.ready)
    marker["limitations"].append("CHANGED")
    altered = ObservedCopy(bundle.manifest, encode(marker), bundle.payload, True)
    assert book.check(V1, "pilot", "checkpoint", altered) == ["READY_DIGEST"]


def test_cloud_or_release_mode_unavailable_and_real_manifest_refused(book):
    bundle = build("dev_001")
    marker = offer(book, bundle)
    acknowledge(book, bundle, marker)
    assert book.check("dev_001", "train", "start", bundle) == ["PURPOSE_MISMATCH"]
    assert book.check("dev_001", "evaluate_dev", "start", bundle) == []
    real = json.loads(bundle.manifest)
    real["drill"] = False
    with pytest.raises(DrillError, match="SYNTHETIC_ONLY"):
        book.ingest(event(book, bundle, "INCIDENT"), publisher=ObservedCopy(
            encode(real), bundle.ready, bundle.payload, True))
