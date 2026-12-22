"""Synthetic audit receipts only. Never open review content from the test set."""
from copy import deepcopy
from datetime import date

import pytest

from research.v3.knowledge.intake import review_errors, rights_errors, review_digest

ROW = {"id": "dev1", "author_id": "author", "answer": "Căn cứ thử nghiệm."}
NOW = date(2026, 12, 14)


def signatures():
    return [{"person_id": identity, "role": "subject_expert", "signed_on": "2026-12-13",
             "outcome": "APPROVE", "content_sha256": review_digest(ROW), "proof": identity}
            for identity in ("a", "b")]


def test_digest_ignores_only_final_review():
    assert review_digest(ROW) == review_digest(dict(ROW, review={"status": "APPROVED"}))
    assert review_digest(ROW) != review_digest(dict(ROW, answer="Khác."))
    with pytest.raises(ValueError):
        review_digest(dict(ROW, answer="e\u0301"))


def test_no_promotion_by_self_assertion():
    assert review_errors(ROW, signatures(), NOW)
    assert review_errors(ROW, [], NOW)
    assert not review_errors(ROW, signatures(), NOW, verify_human=lambda _: True)
    assert review_errors(dict(ROW, question="changed"), signatures(), NOW,
                         verify_human=lambda _: True)
    for patch in [{"person_id": "a"}, {"person_id": "A"}, {"proof": "a"},
                  {"outcome": "REJECT"}, {"signed_on": "2026-12-15"},
                  {"signed_on": None}, {"proof": ""}]:
        pair = signatures()
        pair[1].update(patch)
        assert review_errors(ROW, pair, NOW, verify_human=lambda _: True)
    pair = signatures()
    for entry in pair:
        entry.update(role="assistant")
    assert review_errors(ROW, pair, NOW, verify_human=lambda _: True)


def test_rights_per_source_revision_operation_and_destination():
    source = {"source_id": "trial", "sha256": "1" * 64}
    grant = {"scope": "pilot", "expires": "2026-12-14", "target": "offline",
             "actions": {"read": "ALLOWED", "store": "ALLOWED", "train": "ALLOWED",
                         "cloud": "UNKNOWN", "distribute": "DENIED"}, "proof": "p", **source}

    def errors(sources, grants, **kwargs):
        return rights_errors(sources, grants, NOW, scope="pilot", **kwargs)

    assert errors([], [])
    assert errors([source], [grant])
    opts = {"verify_proof": lambda _: True}
    assert not errors([source], [grant], **opts)
    assert errors([source], [grant, grant], **opts)
    assert errors([source, dict(source, source_id="noise")], [grant], **opts)
    assert errors([source], [grant], target="cloud1", **opts)
    for patch in [{"expires": "2026-12-13"}, {"scope": "audit"}, {"sha256": "2" * 64},
                  {"proof": None}, {"target": "different"}, {"expires": ""}]:
        assert errors([source], [dict(grant, **patch)], **opts)
    denied = deepcopy(grant)
    denied["actions"]["train"] = "UNKNOWN"
    assert errors([source], [denied], **opts)
    cloud = dict(grant, target="cloud1")
    assert errors([source], [cloud], target="cloud1", **opts)
