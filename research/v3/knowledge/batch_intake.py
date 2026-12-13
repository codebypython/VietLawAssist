"""Inspect unsigned master packets and structurally inspect partial review returns."""

import argparse
from collections import Counter
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re

from .desk import OUTCOMES
from .intake import review_digest
from .reconcile import packets
from .recovery import check_files, checked_path, digest, load_json, no_links, require
from .returns import IDENT


TASK_COUNTS = {"K06": 882, "K07": 85}
SLOTS = ("A", "B")
PACKET_FIELDS = {"batch", "slot", "state", "approval", "queue_sha256", "academic_sha256"}
ITEM_FIELDS = {"task", "id", "item_sha256", "target", "priority", "pending"}
SOURCE_FIELDS = ("edition", "official_locator", "article_span_sha256",
                 "applicable_from", "applicable_to_exclusive", "transition_rule")
TEXT_FIELDS = {"edition", "official_locator", "transition_rule", "legal_analysis", "rights_evidence"}
REVIEW_FIELDS = TEXT_FIELDS | set(SOURCE_FIELDS) | {
    "outcome", "minutes", "person_id", "role", "signed_utc", "proof",
}
SHA = re.compile("[0-9a-f]{64}")
UTC = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z")


def load_masters(root, manifest_sha256):
    """Pin and reconstruct all 62 A/B pairs from their two pinned worklists."""
    root = Path(root)
    directory = root / "drafts/review-legal-002"
    manifest_path = checked_path(directory, "BATCHES.json")
    require(SHA.fullmatch(manifest_sha256) and digest(manifest_path) == manifest_sha256,
            "manifest binding changed")
    manifest = load_json(manifest_path)
    expected_summary = dict(items=967, slots=2, review_fields=1934, batches_per_slot=62,
                            status="PENDING_REVIEW", human_signatures=0, approved=0)
    require(review_digest({k: v for k, v in manifest.items() if k != "files"})
            == review_digest(expected_summary), "master summary changed")
    entries = manifest["files"]
    check_files(directory, entries)
    queue_path = checked_path(directory, "queue.json")
    queue = load_json(queue_path)
    relatives = "evidence/crosswalk-002/audit.json"
    academic = checked_path(root, relatives)
    queue_sha = digest(queue_path)
    academic_sha = digest(academic)
    require(queue["source_fingerprints"][relatives] == academic_sha, "academic binding changed")
    expected = packets(queue, load_json(academic)["forward"])
    require(len(expected) == 62 and Counter(row["task"] for packet in expected
                                           for row in packet["items"]) == TASK_COUNTS,
            "master task inventory")
    inventory = {"queue.json", "REVIEW.html"}
    result = []
    for slot in SLOTS:
        slot_dir = directory / slot
        require({p.name for p in slot_dir.iterdir()} == {p["batch"] + ".json" for p in expected},
                "slot file inventory changed")
        for packet in expected:
            relative = f"{slot}/{packet['batch']}.json"
            inventory.add(relative)
            master = load_json(checked_path(directory, relative))
            verified = dict(packet, slot=slot, state="PENDING", approval=False,
                            queue_sha256=queue_sha, academic_sha256=academic_sha)
            require(review_digest(master) == review_digest(verified), "master content changed")
            result.append(master)
    require(inventory == {entry["path"] for entry in entries}, "manifest file inventory changed")
    return result


def return_digest(packet, row):
    """Hash the review payload and packet header using the shared canonical JSON rules."""
    return review_digest(dict(packet={k: packet[k] for k in PACKET_FIELDS},
                              item={k: v for k, v in row.items() if k != "proof"}))


def _date(value):
    parsed = date.fromisoformat(value)
    require(parsed.isoformat() == value, "non-canonical effective date")
    return parsed


def _check_review(packet, row, now):
    for field in TEXT_FIELDS:
        value = row[field]
        require(value is None or (isinstance(value, str) and 0 < len(value.strip()) <= 32000),
                "invalid evidence text")
    span = row["article_span_sha256"]
    require(span is None or (isinstance(span, str) and SHA.fullmatch(span)), "invalid subspan digest")
    start, end = row["applicable_from"], row["applicable_to_exclusive"]
    start_date = _date(start) if start is not None else None
    if end is not None and end != "OPEN_ENDED":
        end_date = _date(end)
        require(start_date is None or start_date < end_date, "invalid effective interval")
    for field in ("person_id", "role"):
        value = row[field]
        require(value is None or (isinstance(value, str) and IDENT.fullmatch(value)),
                "invalid coded identity")
    signed = row["signed_utc"]
    require(signed is None or (isinstance(signed, str) and UTC.fullmatch(signed)
                               and datetime.fromisoformat(signed) <= now), "invalid signing time")
    amount, outcome = row["minutes"], row["outcome"]
    require(amount is None or (type(amount) in (int, float) and 0 < amount <= 1440), "invalid minutes")
    require(outcome is None or outcome in OUTCOMES[1:], "unexpected outcome")

    proof = row["proof"]
    if proof is not None:
        require(isinstance(proof, dict) and proof.keys() == {"receipt_id", "content_sha256"}
                and isinstance(proof["receipt_id"], str) and IDENT.fullmatch(proof["receipt_id"]),
                "invalid proof reference")
        require(proof["content_sha256"] == return_digest(packet, row), "content binding changed")
    complete = all(row[k] is not None for k in REVIEW_FIELDS) and outcome != "NEEDS_INFORMATION"
    return complete


def inspect_returns(masters, submissions=()):
    """Combine partial returns and report evidence conflicts without verifying signatures."""
    by_packet = {(packet["batch"], packet["slot"]): packet for packet in masters}
    originals = {(batch, slot): {row["id"]: row for row in packet["items"]}
                 for (batch, slot), packet in by_packet.items()}
    subjects = {(row["task"], row["id"]) for packet in masters for row in packet["items"]}
    packet_people, proof_ids, received = {}, set(), {}
    now = datetime.now(timezone.utc)
    for packet in submissions:
        require(isinstance(packet, dict) and packet.keys() == PACKET_FIELDS | {"items"},
                "invalid packet fields")
        batch, slot = packet["batch"], packet["slot"]
        packet_key = (batch, slot)
        master = by_packet.get(packet_key)
        require(master is not None and review_digest({k: packet[k] for k in PACKET_FIELDS})
                == review_digest({k: master[k] for k in PACKET_FIELDS}), "packet binding changed")
        require(isinstance(packet["items"], list)
                and len(packet["items"]) <= len(master["items"]), "invalid returned inventory")
        seen = set()
        for row in packet["items"]:
            require(isinstance(row, dict) and row.keys() == ITEM_FIELDS | REVIEW_FIELDS,
                    "invalid item fields")
            original = originals[packet_key].get(row["id"])
            require(original is not None and review_digest({k: row[k] for k in ITEM_FIELDS})
                    == review_digest({k: original[k] for k in ITEM_FIELDS}), "item binding changed")
            key = (row["task"], row["id"], slot)
            require(key not in seen, "duplicate row in return")
            seen.add(key)
            if all(row[k] is None for k in REVIEW_FIELDS):
                continue
            require(key not in received, "duplicate returned row")
            complete = _check_review(packet, row, now)
            person, role = row["person_id"], row["role"]
            if person is not None and role is not None:
                identity = (person.casefold(), role.casefold())
                require(packet_people.setdefault(packet_key, identity) == identity,
                        "packet identity changed")
                other_slot = "B" if slot == "A" else "A"
                other = packet_people.get((batch, other_slot))
                require(other is None or other[0] != identity[0], "same signer across slots")
            if row["proof"] is not None:
                receipt = row["proof"]["receipt_id"].casefold()
                require(receipt not in proof_ids, "proof reused")
                proof_ids.add(receipt)
            conclusion = (row["outcome"], *(row[k] for k in SOURCE_FIELDS))
            received[key] = (complete, conclusion)

    paired = matching = revision_required = 0
    conflicts = []
    for task, subject in sorted(subjects):
        a = received.get((task, subject, "A"))
        b = received.get((task, subject, "B"))
        if a is None or b is None or not (a[0] and b[0]):
            continue
        paired += 1
        if a[1] != b[1]:
            conflicts.append(dict(task=task, id=subject))
        else:
            matching += 1
            revision_required += a[1][0] != "AGREE_IN_PRINCIPLE"
    assignments = sum(len(p["items"]) for p in masters)
    return dict(assignment_count=assignments, received=len(received),
                missing=assignments - len(received),
                incomplete=sum(not complete for complete, _ in received.values()),
                paired=paired, matching=matching, conflicting=len(conflicts),
                adjudication=conflicts, revision_required=revision_required,
                verified=0, approved=0, release_eligible=False,
                substantive_comparison="HUMAN_REQUIRED")


def _read_return(path):
    no_links(path)
    require(path.is_file() and path.stat().st_size <= 2_000_000, "return size")
    return load_json(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.home() / ".codex/vietlaw-v3/03-knowledge")
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--return-packet", type=Path, action="append", default=[])
    args = parser.parse_args()
    try:
        masters = load_masters(args.root, args.manifest_sha256)
        submissions = (_read_return(path) for path in args.return_packet) if args.return_packet else masters
        summary = inspect_returns(masters, submissions)
        print(json.dumps(dict(summary, master_manifest_sha256=args.manifest_sha256,
                              batches_per_slot=len(masters) // 2, tasks=TASK_COUNTS)))
    except (TypeError, OSError, ValueError, KeyError, OverflowError, RecursionError):
        print('{"result":"REJECTED","verified":0,"approved":0,"release_eligible":false}')
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
