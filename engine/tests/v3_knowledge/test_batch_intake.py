from copy import deepcopy

import pytest

from research.v3.knowledge.batch_intake import inspect_returns, return_digest

SHA = "a" * 64


def packet(slot):
    row = dict(task="K06", id="SYNTH:1", target="SYNTH:1", item_sha256=SHA,
               priority=1, pending=["SYNTHETIC"])
    for field in ("edition", "official_locator", "article_span_sha256", "applicable_from",
                  "applicable_to_exclusive", "transition_rule", "legal_analysis",
                  "rights_evidence", "outcome", "minutes", "person_id", "role",
                  "signed_utc", "proof"):
        row[field] = None
    other = dict(row, id="SYNTH:2", target="SYNTH:2")
    return dict(batch="K06-1-001", slot=slot, state="PENDING", approval=False,
                queue_sha256=SHA, academic_sha256=SHA, items=[row, other])


def returned(master, index=0, **changes):
    submission = deepcopy(master)
    row = submission["items"][index]
    submission["items"] = [row]
    row.update(edition="Example official edition", official_locator="https://example.org/a#p1",
               article_span_sha256=SHA, applicable_from="2025-01-01",
               applicable_to_exclusive="OPEN_ENDED", transition_rule="NONE",
               legal_analysis="Independent synthetic analysis.", rights_evidence="Synthetic grant.",
               outcome="AGREE_IN_PRINCIPLE", person_id="person-" + submission["slot"],
               role="law-reviewer", signed_utc="2025-01-02T00:00:00Z", minutes=5)
    row.update(changes)
    row["proof"] = dict(receipt_id=f"synthetic-{submission['slot']}-{index}",
                        content_sha256=return_digest(submission, row))
    return submission


@pytest.fixture
def masters():
    return [packet("A"), packet("B")]


def test_blank_and_partial_returns_do_not_claim_verification(masters):
    empty = inspect_returns(masters, masters)
    assert (empty["missing"], empty["verified"], empty["approved"]) == (4, 0, 0)
    summary = inspect_returns(masters, [returned(masters[0])])
    assert (summary["received"], summary["missing"], summary["paired"]) == (1, 3, 0)
    assert summary["release_eligible"] is False


def test_can_assemble_partial_returns_and_find_evidence_conflicts(masters):
    a, b = masters
    summary = inspect_returns(masters, [returned(a), returned(a, 1), returned(b),
                                       returned(b, 1, edition="Other legal version")])
    assert (summary["paired"], summary["matching"], summary["conflicting"]) == (2, 1, 1)
    assert summary["verified"] == summary["approved"] == 0


def test_detects_outcome_conflicts_and_blocks_incomplete_evidence(masters):
    a, b = masters
    summary = inspect_returns(masters, [returned(a), returned(b, outcome="DISAGREE"),
                                       returned(a, 1), returned(b, 1, rights_evidence=None)])
    assert (summary["paired"], summary["conflicting"], summary["incomplete"]) == (1, 1, 1)


@pytest.mark.parametrize("fixed_field", ["id", "target", "item_sha256", "priority", "pending"])
def test_rejects_changed_master_row_binding(masters, fixed_field):
    edited = returned(masters[0], **{fixed_field: "changed"})
    with pytest.raises(ValueError):
        inspect_returns(masters, [edited])


def test_rejects_edited_signed_payload(masters):
    edited = returned(masters[0])
    edited["items"][0]["applicable_from"] = "2025-01-02"
    with pytest.raises(ValueError, match="content binding"):
        inspect_returns(masters, [edited])


def test_rejects_same_signer_across_slots(masters):
    a, b = masters
    with pytest.raises(ValueError, match="same signer"):
        inspect_returns(masters, [returned(a), returned(b, person_id="PERSON-A")])


def test_rejects_changed_identity_between_partial_returns(masters):
    a, _ = masters
    with pytest.raises(ValueError, match="identity changed"):
        inspect_returns(masters, [returned(a), returned(a, 1, person_id="replacement")])


def test_rejects_reused_proof_even_on_different_rows(masters):
    a, _ = masters
    first, second = returned(a), returned(a, 1)
    second["items"][0]["proof"]["receipt_id"] = first["items"][0]["proof"]["receipt_id"].upper()
    with pytest.raises(ValueError, match="proof reused"):
        inspect_returns(masters, [first, second])


@pytest.mark.parametrize("change", [
    {"applicable_from": "2025-02-30"},
    {"applicable_to_exclusive": "2024-01-01"},
    {"article_span_sha256": "abc"},
])
def test_rejects_malformed_final_source_evidence(masters, change):
    with pytest.raises(ValueError):
        inspect_returns(masters, [returned(masters[0], **change)])


def test_rejects_claim_that_template_already_approved(masters):
    edited = returned(masters[0])
    edited["approval"] = True
    with pytest.raises(ValueError, match="packet binding"):
        inspect_returns(masters, [edited])
