import hashlib
import json
import os
import sqlite3
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from research.v3.execution.intake import (
    ContractError,
    Evidence,
    Request,
    ReviewProof,
    RightsProof,
    content_digest,
    load_contract,
    verify_package,
)

from research.v3.execution.intake_events import EventFile, Offer, authorize, read_events

PLAN_DIGEST = "7b07ca923d338a820d5f0506272d14569e43bb472a30c982c67e2f60d6dd44ca"
Z = "0" * 64
PLAN = Path(os.environ.get("VLA_PLAN_DIR", "C:/Users/kien1/.codex/vietlaw-v3/02-planning"))
NOW = datetime(2026, 12, 14, 1, tzinfo=UTC)


def encode(data):
    return (json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n").encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def sqlite(path):
    with sqlite3.connect(path) as conn:
        conn.execute("create table sources(id text)")
        conn.execute("insert into sources values ('synthetic')")
        conn.execute("create virtual table chunks using fts5(chunk)")


@pytest.fixture
def contract():
    return load_contract(PLAN, PLAN_DIGEST)


class Fixture:
    def __init__(self, root, contract, version, dev=None, parent=None, row_change=None):
        self.version = version
        self.id = f"{version.lower()}_001"
        self.path = root / "03-knowledge" / "releases" / version.lower() / self.id
        self.path.mkdir(parents=True)
        self.contract = contract
        self.dev, self.parent = dev, parent
        self.splits = {"development": 80, "qrels": 80, "load": 1} if version == "DEV" else {"train": 8, "validation": 8}
        self.modes = contract["schemas"]["row"]["properties"]["task"]["enum"]
        self.proofs = {}
        self.rights = {
            "read": "ALLOWED",
            "store": "ALLOWED",
            "train": "UNKNOWN" if version == "DEV" else "ALLOWED",
            "cloud": "UNKNOWN",
            "distribute": "UNKNOWN",
            "proof_sha256": "1" * 64,
            "targets": ["internal"],
        }
        for path in ("legal.sqlite", "academic.sqlite"):
            sqlite(self.path / path)
        for path in ("QUALITY-REPORT.json", "LEAKAGE-REPORT.json", "TOKEN-REPORT.json",
                     "RIGHTS-REPORT.json", "VERIFY.json", "split.json", "rubric.json"):
            self.write(path, {"synthetic": True})
        self.write("SCHEMA.json", contract["schemas"]["row"])
        (self.path / "DATASET-CARD.md").write_bytes(b"Synthetic E04\n")
        self.rows = []
        for split, count in self.splits.items():
            entries = []
            for idx in range(count):
                if split in {"train", "validation", "development"}:
                    row = self.row(split, idx)
                    if row_change is not None:
                        row_change(row)
                    entries.append(row)
                    self.rows.append(row)
                else:
                    entries.append({"id": f"synth-{split}-{idx}"})
            (self.path / f"{split}.jsonl").write_bytes(b"".join(map(encode, entries)))
        if dev:
            self.write("DEVELOPMENT-REF.json", {
                "version": "DEV", "purpose": "evaluate_dev", "release_id": dev.id,
                "manifest_sha256": dev.digest, "ready_sha256": dev.ready_digest,
            })
        if parent:
            self.write("delta.json", {"added": [], "changed": [], "withdrawn": []})
        self.seal()

    def row(self, split, idx):
        key = f"{self.version}-{split}-{idx}"
        if self.parent:
            key = f"V1-{split}-{idx}"
        item = {
            "id": key, "family_id": f"fam-{key}", "source_group": f"group-{key}",
            "task": self.modes[idx % 8], "difficulty": "easy", "question": f"Synthetic question {key}",
            "facts": [], "assumptions": [], "missing": [], "as_of": "2026-12-14",
            "legal_refs": [], "sources": [{"source_id": "synthetic", "version": "version-1",
                "locator": "page 1", "content_sha256": Z, "kind": "authored", "rights": self.rights.copy()}],
            "context": [], "solver": None, "label_method": "manual_verified",
            "rubric": [{"item": "Point", "weight": 10}], "answer": "Synthetic response",
            "rights": self.rights.copy(), "split": split, "learning_objective": "Synthetic",
            "scenario_tags": ["basic"], "author_id": "reviewer1",
        }
        digest = sha(key.encode())
        item["review"] = {"status": "APPROVED", "reviewers": ["reviewer1", "reviewer2"],
                          "receipt": digest, "human_reviewed": True}
        self.proofs[digest] = ReviewProof(content_digest(item), ("reviewer1", "reviewer2"), ("reviewer2",))
        return item

    def write(self, path, data):
        (self.path / path).write_bytes(encode(data))

    def seal(self, changes=None, kind_wrong=False):
        payload = self.contract["payload_by_version"][self.version]
        entries = [{
            "path": path, "kind": kind, "bytes": (self.path / path).stat().st_size,
            "sha256": sha((self.path / path).read_bytes()),
        } for path, kind in sorted(payload.items())]
        if kind_wrong:
            entries[0]["kind"] = "train"
        file_sha = {item["path"]: item["sha256"] for item in entries}
        self.status = self.contract["release_policy"][self.version]
        self.use = {"DEV": "evaluate_dev", "V1": "pilot", "V2": "train"}[self.version]
        self.manifest = {
            "contract": self.contract["version"],
            "foundation_sha": self.contract["schemas"]["manifest"]["properties"]["foundation_sha"]["const"],
            "release_id": self.id, "version": self.version, "parent_digest": self.parent and self.parent.digest,
            "created_at": NOW.isoformat(), "files": entries, "counts": self.counts,
            "corpus_sha256": sha((file_sha["legal.sqlite"] + "\n" + file_sha["academic.sqlite"] + "\n").encode()),
            "fixture_sha256": self.dev.manifest["fixture_sha256"] if self.dev else file_sha["load.jsonl"],
            "index_sha256": None, "split_sha256": file_sha["split.json"],
            "rights_sha256": file_sha["RIGHTS-REPORT.json"], "quality_sha256": file_sha["QUALITY-REPORT.json"],
            "benchmark_commitment": Z, "as_of": "2026-12-14", "code_sha": "0" * 40,
            "reviewers": ["reviewer1", "reviewer2"], "plan_manifest_sha256": PLAN_DIGEST,
            "commitment_scope": "sealed_test" if self.dev else "family_registry",
            "dev_digest": self.dev and self.dev.digest,
        }
        self.manifest.update(changes or {})
        self.write("MANIFEST.json", self.manifest)
        self.digest = sha((self.path / "MANIFEST.json").read_bytes())
        file_sha["MANIFEST.json"] = self.digest
        sums = "".join(f"{digest}  {path}\n" for path, digest in sorted(file_sha.items())).encode()
        (self.path / "SHA256SUMS.txt").write_bytes(sums)
        counts = Counter(row["task"] for row in self.rows)
        self.write("READY.json", {
            "contract": self.contract["version"], "release_id": self.id, "version": self.version,
            "status": self.status, "timestamp": NOW.isoformat(), "manifest_sha256": self.digest,
            "sha256sums_sha256": sha(sums), "plan_manifest_sha256": PLAN_DIGEST, "sources": ["synthetic"],
            "counts": self.counts, "mode_counts": {mode: counts[mode] for mode in self.modes},
            "rights_sha256": file_sha["RIGHTS-REPORT.json"], "permitted_uses": [self.use],
            "limitations": ["Synthetic E04 fixture"],
        })
        self.ready_digest = sha((self.path / "READY.json").read_bytes())

    @property
    def counts(self):
        return {key: count for key, count in self.splits.items() if key != "qrels"}

    def request(self, **changes):
        counts = tuple(sorted(self.counts.items()))
        return replace(Request(self.id, self.version, self.use, PLAN_DIGEST, NOW, counts), **changes)

    def evidence(self, **changes):
        rights = RightsProof(frozenset(k for k in ("read", "store", "train", "cloud", "distribute")
                                     if self.rights[k] == "ALLOWED"), frozenset({"internal"}),
                             NOW - timedelta(days=1), NOW + timedelta(days=1))
        evidence = Evidence(
            reviews=self.proofs.copy(),
            rights={("synthetic", "version-1", self.rights["proof_sha256"]): rights,
                    **{(row["id"], None, self.rights["proof_sha256"]): rights for row in self.rows}},
            trusted_reviewers=frozenset({"reviewer1", "reviewer2"}),
            validate_reports=lambda _release: True,
            validate_citations=lambda _row, _release: True,
            validate_tokens=lambda _row: True,
        )
        return replace(evidence, **changes)

    def package(self, **changes):
        args = {
            "request": self.request(), "evidence": self.evidence(),
            "dev": self.dev and self.dev.package(), "parent": self.parent and self.parent.package(),
        }
        args.update(changes)
        return verify_package(self.path, self.contract, **args)

    def event(self, owner, kind, *, prior=None, ref=None, seq=None, **changes):
        if seq is None:
            seq = (int(prior.name.split("-")[0]) + 1) if prior else 1
        event_id = f"{owner}-{kind.lower()}-{seq}"
        item = {
            "event_id": event_id, "release_id": self.id, "owner": owner, "kind": kind, "seq": seq,
            "manifest_sha256": self.digest, "observed_sha256": self.digest if kind == "ACK" else None,
            "ready_sha256": self.ready_digest if kind != "DATA_DRAFT" else None,
            "evidence_sha256": Z, "timestamp": NOW.isoformat(), "reason_code": "synthetic",
            "replacement_id": None, "previous_event_sha256": sha(prior.raw) if prior else None,
            "ref_event_sha256": sha(ref.raw) if ref else None,
        }
        item.update(changes)
        return EventFile(owner, f"{seq:03d}-{event_id}.json", encode(item))

    def events(self):
        draft = self.event("03", "DATA_DRAFT")
        ready = self.event("03", self.status, prior=draft, ref=draft)
        ack = self.event("04", "ACK", ref=ready)
        offer = Offer(self.id, f"03-knowledge/releases/{self.version.lower()}/{self.id}",
                      self.digest, self.ready_digest, sha(ready.raw), json.loads(ready.raw)["event_id"])
        return [draft, ready, ack], offer


@pytest.fixture
def versions(tmp_path, contract):
    dev = Fixture(tmp_path, contract, "DEV")
    v1 = Fixture(tmp_path, contract, "V1", dev)
    v2 = Fixture(tmp_path, contract, "V2", dev, v1)
    return dev, v1, v2


def permit(fixture, events=None, offer=True, **kwargs):
    baseline_events, real_offer = fixture.events()
    lineage = {}
    proofs = {fixture.id: fixture.evidence()}
    queue = [fixture.dev, fixture.parent]
    while queue:
        parent = queue.pop()
        if parent is not None:
            proofs[parent.id] = parent.evidence()
            lineage[parent.id] = parent.events()
            queue.extend([parent.dev, parent.parent])
    kwargs.setdefault("lineage", lineage)
    kwargs.setdefault("now", NOW)
    kwargs.setdefault("get_evidence", lambda pkg: proofs[pkg.release_id])
    return authorize(
        fixture.package(), fixture.contract, baseline_events if events is None else events,
        real_offer if offer is True else offer, **kwargs,
    )


def test_v1_and_v2_independent_and_restart(versions):
    _, v1, v2 = versions
    events, offer = v1.events()
    assert permit(v1, events, offer).manifest_sha256 == v1.digest
    assert permit(v2).manifest_sha256 == v2.digest
    assert permit(v1, events + events[-1:], offer) == permit(v1, events, offer)
    assert permit(v1).manifest_sha256 == v1.digest


@pytest.mark.parametrize("change, code", [
    ({"version": "V1", "purpose": "pilot"}, "WRONG_RELEASE"),
    ({"purpose": "train"}, "WRONG_PURPOSE"),
])
def test_dev_cannot_train(versions, change, code):
    dev = versions[0]
    with pytest.raises(ContractError, match=code):
        dev.package(request=dev.request(**change))


@pytest.mark.parametrize("item", ["test_key.json", "DEVELOPMENT.jsonl", "Train.jsonl"])
def test_exact_inventory(versions, item):
    v1 = versions[1]
    if item == "Train.jsonl":
        (v1.path / "train.jsonl").rename(v1.path / "stage.jsonl")
        (v1.path / "stage.jsonl").rename(v1.path / item)
    else:
        (v1.path / item).write_bytes(b"rejected")
    with pytest.raises(ContractError, match="INVENTORY"):
        v1.package()


def test_mutated_payload(versions):
    v1 = versions[1]
    with (v1.path / "train.jsonl").open("ab") as out:
        out.write(b"x")
    with pytest.raises(ContractError, match="PAYLOAD_DIGEST"):
        permit(v1)


def test_marker_and_offer_required(versions):
    v1 = versions[1]
    with pytest.raises(ContractError, match="MISSING_OFFER"):
        permit(v1, offer=None)
    events, offer = v1.events()
    with pytest.raises(ContractError, match="MISSING_READY_EVENT"):
        permit(v1, [events[0]], offer)


def test_offer_path_escape(versions):
    v1 = versions[1]
    _, offer = v1.events()
    with pytest.raises(ContractError, match="OFFER_BINDING"):
        permit(v1, offer=replace(offer, path="../03-knowledge/releases/v1/v1_001"))


@pytest.mark.parametrize("field", ["ref_event_sha256", "ready_sha256", "observed_sha256", "manifest_sha256"])
def test_ack_field_bindings(versions, field):
    v1 = versions[1]
    events, _ = v1.events()
    events[-1] = v1.event("04", "ACK", ref=events[1], **{field: "f" * 64})
    with pytest.raises(ContractError, match="ACK_BINDING"):
        permit(v1, events)


@pytest.mark.parametrize("owner", ["03", "04"])
def test_incident_overrules_ack_from_both_owners(versions, owner):
    v1 = versions[1]
    events, _ = v1.events()
    prior = events[1 if owner == "03" else 2]
    incident = v1.event(owner, "INCIDENT", prior=prior, ref=prior)
    with pytest.raises(ContractError, match="INCIDENT"):
        permit(v1, events + [incident])


def test_rejected_and_superseded_never_authorize_new_run(versions):
    v1 = versions[1]
    events, _ = v1.events()
    closing = v1.event("03", "SUPERSEDED", prior=events[1], ref=events[1], replacement_id="v2_001")
    with pytest.raises(ContractError, match="SUPERSEDED"):
        permit(v1, events + [closing], replacements=frozenset({"v2_001"}))
    # An incident may follow supersession and takes priority.
    incident = v1.event("03", "INCIDENT", prior=closing, ref=closing)
    with pytest.raises(ContractError, match="INCIDENT"):
        permit(v1, events + [closing, incident], replacements=frozenset({"v2_001"}))
    closing = v1.event("03", "REJECTED", prior=events[1], ref=events[1])
    with pytest.raises(ContractError, match="REJECTED"):
        permit(v1, events + [closing])


def test_gap_fork_and_same_id_changed_bytes(versions):
    v1 = versions[1]
    events, _ = v1.events()
    with pytest.raises(ContractError, match="EVENT_CHAIN"):
        permit(v1, events + [v1.event("04", "INCIDENT", prior=events[2], seq=3)])
    with pytest.raises(ContractError, match="EVENT_REPLAY"):
        permit(v1, events + [v1.event("04", "ACK", ref=events[1], reason_code="changed")])


def test_no_ack_when_only_offer(versions):
    v1 = versions[1]
    events, _ = v1.events()
    with pytest.raises(ContractError, match="MISSING_ACK"):
        permit(v1, events[:2])
    assert permit(v1, events[:2], require_ack=False).ready_sha256 == v1.ready_digest


def test_forged_human_review(versions):
    v1 = versions[1]
    evidence = v1.evidence(trusted_reviewers=frozenset({"reviewer1"}))
    with pytest.raises(ContractError, match="HUMAN_REVIEW"):
        v1.package(evidence=evidence)
    evidence = v1.evidence(reviews={})
    with pytest.raises(ContractError, match="HUMAN_REVIEW"):
        v1.package(evidence=evidence)


def test_rights_unknown_or_expired(versions):
    v1 = versions[1]
    with pytest.raises(ContractError, match="RIGHTS"):
        v1.package(request=v1.request(destination="modal"))
    evidence = v1.evidence()
    expired = {key: replace(proof, valid_until=NOW) for key, proof in evidence.rights.items()}
    with pytest.raises(ContractError, match="RIGHTS"):
        v1.package(evidence=replace(evidence, rights=expired))


def test_schema_pair_and_hash_do_not_allow_sensitive_key(versions):
    v1 = versions[1]
    v1.write("VERIFY.json", {"test_key": "fixture-must-be-rejected"})
    v1.seal()
    with pytest.raises(ContractError, match="FORBIDDEN_PAYLOAD"):
        v1.package()


def test_wrong_kind_and_version(versions):
    v1 = versions[1]
    v1.seal(kind_wrong=True)
    with pytest.raises(ContractError, match="INVENTORY"):
        v1.package()
    v1.seal(changes={"version": "V2"})
    with pytest.raises(ContractError, match="WRONG_RELEASE"):
        v1.package()


def test_path_escape_manifest_is_rejected_before_read(versions):
    v1 = versions[1]
    entries = [dict(item) for item in v1.manifest["files"]]
    entries[0]["path"] = "../outside.txt"
    v1.seal(changes={"files": entries})
    with pytest.raises(ContractError, match="SCHEMA"):
        v1.package()


def test_sqlite_and_report_validations_are_required(versions):
    v1 = versions[1]
    checks = []
    def validate(release):
        release.check_sqlite("academic.sqlite", ("sources",), ("chunks",))
        release.check_sqlite("legal.sqlite", ("sources",), ("chunks",))
        checks.append(release.digest)
        return True
    v1.package(evidence=v1.evidence(validate_reports=validate))
    assert checks == [v1.digest]
    with pytest.raises(ContractError, match="REPORT"):
        v1.package(evidence=v1.evidence(validate_reports=None))


def test_event_directory_and_restart_recheck(versions, tmp_path):
    v1 = versions[1]
    files, offer = v1.events()
    for event in files:
        directory = tmp_path / "coordination" / event.owner / "events" / v1.id
        directory.mkdir(parents=True, exist_ok=True)
        (directory / event.name).write_bytes(event.raw)
    first = read_events(tmp_path / "coordination", v1.id)
    assert permit(v1, first, offer).manifest_sha256 == v1.digest
    assert permit(v1, read_events(tmp_path / "coordination", v1.id), offer).manifest_sha256 == v1.digest
    (tmp_path / "coordination/03/events" / v1.id / "unexpected.txt").write_bytes(b"x")
    with pytest.raises(ContractError, match="EVENT_PATH"):
        read_events(tmp_path / "coordination", v1.id)


@pytest.mark.parametrize("bad_path", ["../outside.txt", [], {"name": "MANIFEST.json"}])
def test_malformed_manifest_path_is_a_filtered_schema_error(versions, bad_path):
    v1 = versions[1]
    entries = [dict(item) for item in v1.manifest["files"]]
    entries[0]["path"] = bad_path
    v1.seal(changes={"files": entries})
    with pytest.raises(ContractError, match="SCHEMA"):
        v1.package()


def test_package_requires_owned_release_layout(versions, tmp_path):
    v1 = versions[1]
    misplaced = tmp_path / "elsewhere" / "v1" / v1.id
    with pytest.raises(ContractError, match="WRONG_RELEASE"):
        verify_package(misplaced, v1.contract, request=v1.request(), evidence=v1.evidence())


def test_rejects_non_finite_json_and_duplicate_keys(versions):
    v1 = versions[1]
    for raw, error in [(b'{"value":1e999}\n', "JSON"), (b'{"key":0,"key":1}\n', "DUPLICATE_JSON_KEY")]:
        (v1.path / "VERIFY.json").write_bytes(raw)
        v1.seal()
        with pytest.raises(ContractError, match=error):
            v1.package()
