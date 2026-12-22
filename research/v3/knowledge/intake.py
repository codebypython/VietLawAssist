"""Evaluate review and usage evidence without producing approvals.

The caller supplies independent verification of the complete external record
(including identity, role and authority). An ID, digest or checkbox cannot do
that. Without this trust input the only possible result is a blocked action.
"""
import hashlib
import json
import re
import unicodedata
from datetime import date


def review_digest(row):
    payload = {k: v for k, v in row.items() if k != "review"}
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(",", ":"))
    if not unicodedata.is_normalized("NFC", text):
        raise ValueError("normalize and re-review")
    return hashlib.sha256(text.encode()).hexdigest()


def _date(value):
    try:
        result = date.fromisoformat(value)
        return result if result.isoformat() == value else None
    except (TypeError, ValueError):
        return None


def review_errors(row, receipts, today, *, verify_human=None):
    """Return reason codes only. Unresolved disagreements require adjudication."""
    expected = review_digest(row)
    people, proofs, errors = set(), set(), set()
    expert = False
    author = row.get("author_id", "").casefold()
    for receipt in receipts:
        person = receipt.get("person_id")
        proof = receipt.get("proof")
        signed = _date(receipt.get("signed_on"))
        if (not isinstance(person, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", person)
                or not isinstance(proof, str) or not proof.strip() or not signed or signed > today
                or receipt.get("content_sha256") != expected
                or receipt.get("outcome") != "APPROVE"
                or verify_human is None or verify_human(receipt) is not True):
            errors.add("REVIEW_UNVERIFIED")
            continue
        key = person.casefold()
        if key in people or proof in proofs:
            errors.add("REVIEW_DUPLICATE")
        people.add(key)
        proofs.add(proof)
        if key != author and receipt.get("role") == "subject_expert":
            expert = True
    if len(people) < 2 or not expert or not author:
        errors.add("INDEPENDENT_REVIEW_REQUIRED")
    return sorted(errors)


def rights_errors(sources, grants, today, *, scope, target="offline", verify_proof=None):
    """Require a single current grant per revision, scope and destination.

    Include distractors in sources. A verified open-ended grant has expires=None.
    An omitted or malformed expiry is never interpreted as open-ended.
    """
    scopes = {"audit", "evaluate_dev", "pilot", "train", "distribute"}
    if scope not in scopes or not sources or not target:
        return ["RIGHTS_SCOPE"]
    required = {"read", "store"}
    if scope in {"pilot", "train"}:
        required.add("train")
    if target != "offline":
        required.add("cloud")
    if scope == "distribute":
        required.add("distribute")
    errors = set()
    for source in sources:
        matches = [grant for grant in grants if grant.get("scope") == scope
                   and grant.get("target") == target and source.get("source_id")
                   and grant.get("source_id") == source["source_id"]
                   and grant.get("sha256") == source.get("sha256")
                   and re.fullmatch("[a-f0-9]{64}", str(grant.get("sha256")))]
        if len(matches) != 1:
            errors.add("RIGHTS_AMBIGUOUS_OR_MISSING")
            continue
        grant = matches[0]
        expires = _date(grant.get("expires"))
        if "expires" not in grant or (grant["expires"] is not None
                                      and (not expires or expires < today)):
            errors.add("RIGHTS_DATE")
        if "valid_from" in grant:
            start = _date(grant["valid_from"])
            if not start or start > today:
                errors.add("RIGHTS_DATE")
        if not grant.get("proof") or verify_proof is None or verify_proof(grant) is not True:
            errors.add("RIGHTS_PROOF")
        for action in required:
            if grant.get("actions", {}).get(action) != "ALLOWED":
                errors.add("RIGHTS_" + action.upper())
    return sorted(errors)
