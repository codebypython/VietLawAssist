"""K06 and K07 citation evidence binding on invented metadata."""
from dataclasses import replace
from functools import partial

import pytest

from research.v3.knowledge.evidence_lookup import (
    Citation, Permission, Proof, Request, Version, claim_sha256, lookup,
)


POINT = ("article", "901", "clause", "2", "point", "đ")
TARGET = Citation("legal", "SYN-LAW", "civil", "edition-2", POINT, "a" * 64, "b" * 64)
VERSION = Version(TARGET, "2021-01-01", "2027-01-01", False, "AUTHOR")
OLDER = Version(replace(TARGET, edition_id="edition-1", file_sha256="c" * 64),
                "2018-01-01", "2021-01-01", False, "AUTHOR")
REQUEST = Request(TARGET, "2022-02-01", "2026-12-14", "read", "answer_citation", "internal_03")
CATALOGUE = Proof("REGISTRY_FIXTURE", "1" * 64)
RIGHTS = Proof("RIGHTS_FIXTURE", "2" * 64)
REVIEWERS = (Proof("RV01-FIXTURE", "3" * 64), Proof("RV02-FIXTURE", "4" * 64))
GRANT = Permission(TARGET, "read", "answer_citation", "internal_03",
                   "2022-01-01", "2027-01-01", "ALLOWED")


def synthetic_resolver(versions=(OLDER, VERSION), permission=GRANT, version=VERSION,
                       reviewers=REVIEWERS):
    trusted = {
        ("catalogue", CATALOGUE, claim_sha256("catalogue", versions)),
        ("rights", RIGHTS, claim_sha256("rights", permission)),
    }
    trusted.update(("review", reviewer, claim_sha256("review", version)) for reviewer in reviewers)
    return lambda kind, proof, digest: (kind, proof, digest) in trusted


def evaluate(request=REQUEST, versions=(OLDER, VERSION), grants=((GRANT, RIGHTS),),
             reviewers=REVIEWERS, authenticate=synthetic_resolver(), catalogue=CATALOGUE):
    return lookup(request, versions, grants, reviewers, catalogue=catalogue,
                  authenticate=authenticate)


def test_technical_match_and_half_open_temporal_boundaries():
    for day in ("2021-01-01", "2026-12-31"):
        result = evaluate(replace(REQUEST, as_of=day))
        assert result.code == "MATCHED_EVIDENCE"
        assert result.citation == TARGET
    assert evaluate(replace(REQUEST, as_of="2020-12-31")).code == "VERSION_PIN_MISMATCH"
    assert evaluate(replace(REQUEST, as_of="2027-01-01")).code == "NO_EFFECTIVE_VERSION"
    assert evaluate(replace(REQUEST, as_of="2021-1-01")).code == "INVALID_REQUEST"


@pytest.mark.parametrize("field, value, code", [
    ("source_id", "SYN-OTHER-LAW", "NO_EXACT_LOCATOR"),
    ("edition_id", "edition-1", "VERSION_PIN_MISMATCH"),
    ("scope", "criminal", "NO_EXACT_LOCATOR"),
    ("path", ("article", "901"), "NO_EXACT_LOCATOR"),
    ("path", ("article", "901", "clause", "2", "point", "d"), "NO_EXACT_LOCATOR"),
    ("file_sha256", "5" * 64, "VERSION_PIN_MISMATCH"),
    ("span_sha256", "6" * 64, "VERSION_PIN_MISMATCH"),
    ("path", ("article", "901", "point", "đ"), "INVALID_REQUEST"),
    ("scope", " civil", "INVALID_REQUEST"),
])
def test_request_requires_exact_identity(field, value, code):
    target = replace(TARGET, **{field: value})
    result = evaluate(replace(REQUEST, citation=target))
    assert (result.code, result.citation) == (code, None)


@pytest.mark.parametrize("field, value", [
    ("action", "train"), ("destination", "second_target"),
    ("purpose", "different_purpose"), ("use_on", "2021-12-31"), ("use_on", "2027-01-01"),
])
def test_rights_use_date_and_exact_scope(field, value):
    assert evaluate(replace(REQUEST, **{field: value})).code == "RIGHTS_REQUIRED"


def test_rights_cannot_be_replayed_or_conflict():
    modified = replace(GRANT, valid_until_exclusive=None)
    assert evaluate(grants=((modified, RIGHTS),)).code == "RIGHTS_PROOF_UNVERIFIED"
    denial = replace(GRANT, status="DENIED")
    assert evaluate(grants=((GRANT, RIGHTS), (denial, RIGHTS))).code == "RIGHTS_AMBIGUOUS"
    for status in ("UNKNOWN", "DENIED"):
        blocked = replace(GRANT, status=status)
        assert evaluate(grants=((blocked, RIGHTS),)).code == "RIGHTS_REQUIRED"
    bad_interval = replace(GRANT, valid_from="2030-01-01")
    assert evaluate(grants=((bad_interval, RIGHTS),)).code == "INVALID_RIGHTS"


def test_two_reviewers_and_separate_verified_refs():
    for reviewers, code in [
        ((), "REVIEW_REQUIRED"),
        (REVIEWERS[:1], "REVIEW_REQUIRED"),
        ((REVIEWERS[0], replace(REVIEWERS[1], principal="rv01-fixture")), "REVIEW_NOT_INDEPENDENT"),
        ((REVIEWERS[0], replace(REVIEWERS[1], receipt_sha256="3" * 64)), "REVIEW_NOT_INDEPENDENT"),
        ((REVIEWERS[0], replace(REVIEWERS[1], receipt_sha256="1" * 64)), "REVIEW_PROOF_UNVERIFIED"),
    ]:
        assert evaluate(reviewers=reviewers).code == code


def test_catalogue_authentication_and_untrusted_truthy_response():
    assert evaluate(versions=(VERSION,)).code == "CATALOGUE_UNVERIFIED"
    assert evaluate(authenticate=None).code == "CATALOGUE_UNVERIFIED"
    assert evaluate(authenticate=lambda *args: 1).code == "CATALOGUE_UNVERIFIED"
    def failed(*args):
        raise OSError("private details")
    assert evaluate(authenticate=failed).code == "CATALOGUE_UNVERIFIED"
    assert evaluate(versions=(VERSION, OLDER)).code == "MATCHED_EVIDENCE"


def test_ambiguous_intervals_and_transition_fail_closed():
    competitor = replace(OLDER, effective_until_exclusive=None)
    options = (VERSION, competitor)
    assert evaluate(versions=options, authenticate=synthetic_resolver(options)).code == "AMBIGUOUS_VERSION"
    guarded = replace(VERSION, transition_required=True)
    options = (guarded,)
    assert evaluate(versions=options, authenticate=synthetic_resolver(options)).code == "TRANSITION_REQUIRED"
    pending = replace(OLDER, effective_from=None)
    options = (VERSION, pending)
    assert evaluate(versions=options, authenticate=synthetic_resolver(options)).code == "UNKNOWN_EFFECTIVE_INTERVAL"
    invalid = replace(OLDER, effective_until_exclusive="2018-01-01")
    options = (VERSION, invalid)
    assert evaluate(versions=options, authenticate=synthetic_resolver(options)).code == "INVALID_VERSION"
    assert evaluate(versions=(VERSION, VERSION),
                    authenticate=synthetic_resolver((VERSION, VERSION))).code == "AMBIGUOUS_VERSION"


def test_signed_temporal_change_requires_new_review():
    modified = replace(VERSION, effective_from="2020-01-01")
    assert evaluate(versions=(modified,),
                    authenticate=synthetic_resolver((modified,))).code == "REVIEW_PROOF_UNVERIFIED"


def test_separate_academic_location_and_pending_proof():
    target = Citation("academic", "SYN-GUIDE", "theory", "edition-a",
                      ("page", "7", "section", "2.3"), "c" * 64, "d" * 64)
    record = replace(VERSION, citation=target)
    permission = replace(GRANT, citation=target)
    request = replace(REQUEST, citation=target)
    resolver = synthetic_resolver((record,), permission, record)
    run = partial(evaluate, versions=(record,), grants=((permission, RIGHTS),), authenticate=resolver)
    assert run(request).citation == target
    wrong = replace(target, path=("page", "3", "section", "2.3"))
    assert run(replace(request, citation=wrong)).code == "NO_EXACT_LOCATOR"
    assert run(request, reviewers=()).code == "REVIEW_REQUIRED"
