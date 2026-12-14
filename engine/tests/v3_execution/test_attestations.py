"""Offline intake evidence tests with ephemeral Ed25519 credentials."""

import json
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from research.v3.execution.attestations import (
    AttestationError,
    evidence_from_attestations,
    rights_subject_digest,
    signature_bytes,
)
from research.v3.execution.intake import Request, content_digest, sha256

NOW = datetime(2026, 12, 14, tzinfo=UTC)
PLAN = "1" * 64
DIGEST = "a" * 64
ISSUED = "2026-12-13T00:00:00Z"
EXPIRES = "2026-12-15T00:00:00Z"
REQUEST = Request("v1_001", "V1", "pilot", PLAN, NOW, ())
ACTIONS = ("read", "store", "train", "cloud", "distribute")
AUTH = ("grantor", "rights_authority")
AUTHOR = ("author", "author")
REVIEWER = ("reviewer", "independent_reviewer")


def encoded(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


class Claims:
    def __init__(self):
        self.keys = {name: Ed25519PrivateKey.generate() for name in ("author", "reviewer", "grantor", "other")}
        self.scope = {"plan_sha256": PLAN, "release_id": REQUEST.release_id, "purpose": REQUEST.purpose}
        self.registry = {
            "format": "vla-attestation-trust-v1", "plan_sha256": PLAN,
            "identities": [
                {"id": name, "public_key": key.public_key().public_bytes_raw().hex(),
                 "roles": ["rights_authority"] if name == "grantor" else ["reviewer"],
                 "valid_from": "2026-12-12T00:00:00Z", "valid_until": EXPIRES,
                 "revoked_at": None,
                 "rights_scopes": [
                     {"subject_id": "example", "revision": None, "actions": list(ACTIONS),
                      "destinations": ["internal", "cloud_fixture"]},
                     {"subject_id": "code", "revision": "r1", "actions": list(ACTIONS),
                      "destinations": ["internal", "cloud_fixture"]},
                 ] if name == "grantor" else []}
                for name, key in self.keys.items()
            ],
        }
        unbound_rights = dict.fromkeys(ACTIONS, "ALLOWED") | {
            "proof_sha256": "0" * 64, "targets": ["internal", "cloud_fixture"],
        }
        self.row = {
            "id": "example", "author_id": "author", "question": "Synthetic prompt",
            "answer": "Synthetic answer", "rights": unbound_rights.copy(),
            "sources": [{"source_id": "code", "version": "r1", "content_sha256": DIGEST,
                         "rights": unbound_rights.copy()}],
        }
        self.source_doc = self.grant("code", "r1", DIGEST)
        self.row["sources"][0]["rights"]["proof_sha256"] = sha256(self.source_doc)
        self.rights_doc = self.grant("example", None, rights_subject_digest(self.row))
        self.row["rights"]["proof_sha256"] = sha256(self.rights_doc)
        self.review = dict(self.scope, kind="review", subject_id="example", author_id="author",
                           content_sha256=content_digest(self.row), outcome="APPROVED",
                           adjudication_sha256=None)
        self.review_doc = self.sign(self.review, (AUTHOR, REVIEWER))
        self.row["review"] = {"status": "APPROVED", "reviewers": ["author", "reviewer"],
                              "receipt": sha256(self.review_doc), "human_reviewed": True}

    def sign(self, statement, signers, *, when=ISSUED):
        signatures = []
        for name, role in signers:
            header = {"signer": name, "role": role, "signed_at": when}
            value = self.keys[name].sign(signature_bytes(statement, header)).hex()
            signatures.append(dict(header, signature=value))
        return encoded({"format": "vla-attestation-v1", "statement": statement, "signatures": signatures})

    def grant(self, subject, revision, digest, **changes):
        statement = dict(self.scope, kind="rights", subject_id=subject, revision=revision,
                         content_sha256=digest, basis_sha256=DIGEST,
                         decisions={action: "ALLOWED" for action in ACTIONS},
                         destinations=["internal", "cloud_fixture"], valid_from=ISSUED, valid_until=EXPIRES)
        statement.update(changes)
        return self.sign(statement, (AUTH,))

    def evidence(self, **changes):
        raw = encoded(self.registry)
        parameters = {
            "request": REQUEST, "trust_bytes": raw, "expected_trust_sha256": sha256(raw),
            "review_attestations": [self.review_doc],
            "rights_attestations": [self.rights_doc, self.source_doc],
            "validate_reports": lambda package: package.digest == DIGEST,
            "validate_citations": lambda _row, _pack: True,
            "validate_tokens": lambda row: bool(row["answer"]),
        }
        return evidence_from_attestations(**(parameters | changes))


@pytest.fixture
def claims():
    return Claims()


def test_verified_adapter_feeds_intake(claims):
    evidence = claims.evidence()
    proof = evidence.reviews[sha256(claims.review_doc)]
    assert proof.content_sha256 == content_digest(claims.row)
    assert proof.reviewers == ("author", "reviewer")
    assert proof.independent_reviewers == ("reviewer",)
    assert "train" in evidence.rights["code", "r1", sha256(claims.source_doc)].actions
    assert evidence.validate_tokens(claims.row)
    assert evidence.validate_reports(SimpleNamespace(request=REQUEST, digest=DIGEST))
    assert not evidence.validate_reports(SimpleNamespace(request=replace(REQUEST, release_id="v1_002"), digest=DIGEST))
    assert evidence.validate_citations(claims.row, None)
    assert claims.evidence(request=replace(REQUEST, destination="cloud_fixture")).validate_tokens(claims.row)


@pytest.mark.parametrize("change", ["body", "signature", "timestamp", "role"])
def test_tampering_rejected(claims, change):
    document = json.loads(claims.review_doc)
    if change == "body":
        document["statement"]["content_sha256"] = "b" * 64
    else:
        field, value = {"signature": ("signature", "ff" * 64), "timestamp": ("signed_at", EXPIRES),
                        "role": ("role", "other")}[change]
        document["signatures"][0][field] = value
    with pytest.raises(AttestationError):
        claims.evidence(review_attestations=(encoded(document),))


def test_trust_pin_and_unknown_identity(claims):
    with pytest.raises(AttestationError, match="TRUST_PIN"):
        claims.evidence(expected_trust_sha256=DIGEST)
    claims.registry["identities"] = [entry for entry in claims.registry["identities"] if entry["id"] != "reviewer"]
    with pytest.raises(AttestationError, match="UNTRUSTED_SIGNER"):
        claims.evidence()


@pytest.mark.parametrize("change", ["one", "duplicate", "author_self_label", "wrong_role"])
def test_two_distinct_humans_and_one_independent(claims, change):
    choices = {
        "one": (AUTHOR,), "duplicate": (AUTHOR, AUTHOR),
        "author_self_label": (("author", "independent_reviewer"), REVIEWER),
        "wrong_role": (AUTHOR, ("grantor", "independent_reviewer")),
    }
    with pytest.raises(AttestationError):
        claims.evidence(review_attestations=[claims.sign(claims.review, choices[change])])


def test_same_public_key_cannot_represent_two_people(claims):
    claims.registry["identities"][1]["public_key"] = claims.registry["identities"][0]["public_key"]
    with pytest.raises(AttestationError, match="DUPLICATE_IDENTITY"):
        claims.evidence()


@pytest.mark.parametrize("change", ["outcome", "adjudication", "purpose", "release", "plan", "future"])
def test_review_scope_and_approved_outcome(claims, change):
    edits = {
        "outcome": {"outcome": "REJECTED"}, "adjudication": {"adjudication_sha256": DIGEST},
        "purpose": {"purpose": "train"}, "release": {"release_id": "v1_002"},
        "plan": {"plan_sha256": DIGEST}, "future": {},
    }
    signed = claims.sign(claims.review | edits[change], (AUTHOR, REVIEWER),
                         when=EXPIRES if change == "future" else ISSUED)
    with pytest.raises(AttestationError):
        claims.evidence(review_attestations=[signed])


@pytest.mark.parametrize("change", ["row", "author", "source", "revision", "subject", "receipt"])
def test_verified_receipt_cannot_be_transplanted_onto_another_row(claims, change):
    row = json.loads(json.dumps(claims.row))
    if change == "source":
        row["sources"][0]["content_sha256"] = "b" * 64
    elif change == "revision":
        row["sources"][0]["version"] = "r2"
    elif change == "receipt":
        row["review"]["receipt"] = "b" * 64
    else:
        field = {"row": "answer", "author": "author_id", "subject": "id"}[change]
        row[field] = "other"
    assert not claims.evidence().validate_tokens(row)


@pytest.mark.parametrize("change", ["expired", "denied", "destination", "draft", "invalid_window", "wrong_revision"])
def test_rights_scope_and_destination_are_enforced(claims, change):
    request = REQUEST
    args = {}
    if change == "expired":
        args["valid_until"] = "2026-12-14T00:00:00Z"
    elif change == "denied":
        args["decisions"] = {action: "UNKNOWN" if action == "train" else "ALLOWED" for action in ACTIONS}
    elif change == "destination":
        request = replace(REQUEST, destination="unknown_provider")
    elif change == "draft":
        args["purpose"] = "evaluate_dev"
    elif change == "invalid_window":
        args["valid_from"] = EXPIRES
    revision = "r2" if change == "wrong_revision" else "r1"
    bad = claims.grant("code", revision, DIGEST, **args)
    with pytest.raises(AttestationError):
        claims.evidence(request=request, rights_attestations=[claims.rights_doc, bad])


def test_revoked_key_is_rejected_even_if_receipt_predates_revocation(claims):
    claims.registry["identities"][1]["revoked_at"] = "2026-12-13T12:00:00Z"
    with pytest.raises(AttestationError, match="UNTRUSTED_SIGNER"):
        claims.evidence()


def test_ambiguous_json_and_exact_byte_pin(claims):
    # The digest identifies canonical source bytes. Pretty-printing changes the receipt.
    noncanonical = (json.dumps(json.loads(claims.review_doc), indent=2) + "\n").encode()
    duplicate = claims.review_doc.replace(b'"kind":"review"', b'"kind":"rights","kind":"review"')
    for raw in (noncanonical, duplicate, b"\xef\xbb\xbf" + claims.review_doc, b"null\n"):
        with pytest.raises(AttestationError):
            claims.evidence(review_attestations=[raw])


def test_adapter_never_replaces_other_validation_or_suppresses_denial(claims):
    evidence = claims.evidence(validate_tokens=lambda _row: False, validate_citations=lambda _row, _pack: False)
    assert not evidence.validate_tokens(claims.row)
    assert not evidence.validate_citations(claims.row, None)
    with pytest.raises(AttestationError, match="MISSING_CALLBACK"):
        claims.evidence(validate_tokens=None)


def test_full_intake_checks_real_signatures_in_synthetic_release(claims, tmp_path):
    from test_intake_contract import Fixture, PLAN_DIGEST, PLAN, encode
    from research.v3.execution.intake import load_contract, verify_package

    contract = load_contract(PLAN, PLAN_DIGEST)
    dev = Fixture(tmp_path, contract, "DEV")
    v1 = Fixture(tmp_path, contract, "V1", dev)
    request = v1.request()
    claims.scope = {"plan_sha256": request.plan_sha256, "release_id": request.release_id, "purpose": request.purpose}
    claims.registry["plan_sha256"] = request.plan_sha256
    authority = next(item for item in claims.registry["identities"] if item["id"] == "grantor")
    sources = {(source["source_id"], source["version"], source["content_sha256"])
               for row in v1.rows for source in row["sources"]}
    authority["rights_scopes"] = [
        dict(subject_id=subject, revision=revision, actions=list(ACTIONS), destinations=["internal"])
        for subject, revision in [(row["id"], None) for row in v1.rows] +
        [(subject, revision) for subject, revision, _ in sources]
    ]
    review_docs = []
    policies = {action: v1.rights[action] for action in ACTIONS}
    source_proofs = {
        (subject, revision): claims.grant(
            subject, revision, digest, decisions=policies, destinations=["internal"]
        )
        for subject, revision, digest in sources
    }
    rights_docs = list(source_proofs.values())
    for row in v1.rows:
        row["author_id"] = "author"
        for source in row["sources"]:
            raw = source_proofs[source["source_id"], source["version"]]
            source["rights"]["proof_sha256"] = sha256(raw)
        row_grant = claims.grant(row["id"], None, rights_subject_digest(row),
                                 decisions=policies, destinations=["internal"])
        rights_docs.append(row_grant)
        row["rights"]["proof_sha256"] = sha256(row_grant)
        signed = claims.sign(dict(
            claims.scope, kind="review", subject_id=row["id"], author_id=row["author_id"],
            content_sha256=content_digest(row), outcome="APPROVED", adjudication_sha256=None,
        ), (AUTHOR, REVIEWER))
        review_docs.append(signed)
        row["review"].update(reviewers=["author", "reviewer"], receipt=sha256(signed))
    for split in ("train", "validation"):
        (v1.path / f"{split}.jsonl").write_bytes(
            b"".join(encode(row) for row in v1.rows if row["split"] == split)
        )
    v1.seal(changes={"reviewers": ["author", "reviewer"]})
    evidence = claims.evidence(
        request=request, review_attestations=review_docs, rights_attestations=rights_docs,
        validate_reports=lambda package: package.digest == v1.digest,
    )
    verified = verify_package(v1.path, contract, request=request, evidence=evidence, dev=dev.package())
    assert verified.digest == v1.digest


def test_source_rights_claim_must_equal_signed_decisions(claims):
    row = claims.row
    rights = row["sources"][0]["rights"]
    rights["distribute"] = "UNKNOWN"
    row_rights = claims.grant("example", None, rights_subject_digest(row))
    row["rights"]["proof_sha256"] = sha256(row_rights)
    statement = claims.review | {"content_sha256": content_digest(row)}
    review_doc = claims.sign(statement, (AUTHOR, REVIEWER))
    row["review"]["receipt"] = sha256(review_doc)
    evidence = claims.evidence(review_attestations=[review_doc],
                               rights_attestations=[row_rights, claims.source_doc])
    assert not evidence.validate_tokens(row)
