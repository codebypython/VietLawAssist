"""Metadata journal for a frozen comparison, with an offline synthetic CLI.

The caller retains opaque output artifacts and their permissions separately.
This module never evaluates answers, reads benchmark material or grants access.
A claim is made before dispatch. If dispatch may have occurred but no terminal
record exists, leave the claim unresolved for independent reconciliation.
"""
from argparse import ArgumentParser
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re

from .evidence import ordinary, publish, require

ARMS = ("C0", "C1", "C2", "C3", "C4")
PHASES = ("draft", "checked", "final")
WITH_OUTPUT = ("answer", "refusal", "clarification", "evidence_only", "solver", "rule", "truncated")
WITHOUT_OUTPUT = ("timeout", "not_generated", "empty", "failed", "cancelled", "http_429")
PIN = re.compile("[0-9a-f]{64}")


def _hash(data):
    return sha256(data).hexdigest()


def _valid(value):
    return isinstance(value, str) and PIN.fullmatch(value) is not None


def stage(status, artifact=None):
    """Record an outcome and an opaque artifact digest or an explicit missing reason."""
    require((status in WITH_OUTPUT and _valid(artifact))
            or (status in WITHOUT_OUTPUT and artifact is None), "invalid stage")
    return {"status": status, "artifact_sha256": artifact}


def _record(arm, claim, stages, repairs):
    require(type(repairs) is int and 0 <= repairs <= int(arm not in {"C0", "C1"}),
            "unexpected repair count")
    require(type(stages) is dict and stages.keys() == set(PHASES), "invalid stages")
    clean = {}
    for name in PHASES:
        item = stages[name]
        require(type(item) is dict and item.keys() == {"status", "artifact_sha256"}, "invalid fields")
        clean[name] = stage(item["status"], item["artifact_sha256"])
    return {"claim": claim, "repairs": repairs, "stages": clean}


def _read(path):
    require(ordinary(path).is_file() and path.stat().st_nlink == 1, "unsafe journal member")
    return path.read_bytes()


def _create(path, data):
    try:
        publish(path, data)
    except FileExistsError as exc:
        raise ValueError("already reserved or recorded") from exc


@dataclass(frozen=True)
class Claim:
    reservation: Path
    result: Path
    arm: str
    pin: str

    def finish(self, stages, repairs=0):
        require(_hash(_read(self.reservation)) == self.pin, "reservation changed")
        _create(self.result, _record(self.arm, self.pin, stages, repairs))


class Journal:
    """Index one cohort. A complete journal commits all planned outcomes, including errors."""

    def __init__(self, root, run_pin, ids, arms=ARMS):
        self.root = ordinary(Path(root).absolute())
        ids, arms = tuple(ids), tuple(arms)
        require(_valid(run_pin) and ids and all(map(_valid, ids))
                and len(ids) == len(set(ids)), "invalid run or opaque ID")
        require(arms in (ARMS, ARMS + ("C5",)), "unexpected arm matrix")
        self.design = {"schema": 1, "run": run_pin, "ids": list(ids), "arms": list(arms)}
        self.path = self.root / "design.json"
        if not self.path.exists():
            require(not self.root.exists() or not any(self.root.iterdir()), "unrecognized journal")
            _create(self.path, self.design)
        self._verify_design()
        self.seal_path = self.root / "commitment.json"
        self.slots = {(arm, identity): f"{index:06d}-{arm}" for arm in arms
                      for index, identity in enumerate(ids)}

    def _verify_design(self):
        raw = _read(self.path)
        require(json.loads(raw) == self.design, "different design on resume")
        return _hash(raw)

    def _paths(self, slot):
        return self.root / (slot + ".claim.json"), self.root / (slot + ".result.json")

    def claim(self, arm, identity):
        require((arm, identity) in self.slots, "unknown arm or ID")
        require(not self.seal_path.exists(), "already sealed")
        slot = self.slots[arm, identity]
        before, after = self._paths(slot)
        require(not after.exists(), "already recorded")
        _create(before, {"design": self._verify_design(), "slot": slot})
        return Claim(before, after, arm, _hash(_read(before)))

    def _inspect(self):
        design = self._verify_design()
        stages = {arm: {phase: Counter() for phase in PHASES} for arm in self.design["arms"]}
        present = {p.name for p in self.root.iterdir()} - {self.path.name, self.seal_path.name}
        rows = {}
        pending = uncertain = 0
        for (arm, _), slot in self.slots.items():
            before, after = self._paths(slot)
            if before.name not in present:
                require(after.name not in present, "orphan result")
                pending += 1
                continue
            present.remove(before.name)
            raw = _read(before)
            require(json.loads(raw) == {"design": design, "slot": slot}, "reservation mismatch")
            if after.name not in present:
                uncertain += 1
                continue
            present.remove(after.name)
            result = _read(after)
            row = json.loads(result)
            require(type(row) is dict and row == _record(arm, _hash(raw), row.get("stages"),
                                                         row.get("repairs")), "result mismatch")
            rows[slot] = _hash(result)
            for phase, item in row["stages"].items():
                stages[arm][phase][item["status"]] += 1
        require(not present, "unexpected journal member")
        summary = {"planned": len(self.slots), "pending": pending, "uncertain": uncertain,
                   "terminal": len(rows), "by_arm": stages}
        return summary, {"design": design, "outcomes": rows}

    def summary(self):
        return self._inspect()[0]

    def seal(self):
        summary, commitments = self._inspect()
        require(summary["planned"] == summary["terminal"], "incomplete roster")
        _create(self.seal_path, commitments)
        return _hash(_read(self.seal_path))

    def verify(self, trusted_pin):
        raw = _read(self.seal_path)
        require(_hash(raw) == trusted_pin, "commitment changed")
        summary, expected = self._inspect()
        require(expected == json.loads(raw) and summary["planned"] == summary["terminal"],
                "different outcomes after seal")
        return summary


def rehearsal(root, primary, safety):
    """Generate only artificial digests and terminal statuses. No generation or scoring."""
    report = {"synthetic": True, "model_calls": 0, "benchmark_access": False, "scores": None}
    for group, count in (("primary", primary), ("safety", safety)):
        ids = [_hash(f"offline-{group}-{i}".encode()) for i in range(count)]
        pin = _hash(f"synthetic-{group}-v1".encode())
        journal = Journal(root / group, pin, ids)
        for arm in ARMS:
            for index, identity in enumerate(ids):
                trial = journal.claim(arm, identity)
                status = ("timeout", "failed", "empty", "not_generated", "answer", "refusal",
                          "evidence_only", "truncated")[index % 8]
                stages = {}
                for name in PHASES:
                    value = "solver" if status == "not_generated" and name == "final" and arm in ARMS[2:] else status
                    artifact = _hash((arm + identity + name).encode()) if value in WITH_OUTPUT else None
                    stages[name] = stage(value, artifact)
                trial.finish(stages)
        commitment = journal.seal()
        fresh = Journal(root / group, pin, ids)
        report[group] = {"commitment": commitment, "summary": fresh.verify(commitment)}
    return report


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    ordinary(args.output).mkdir()
    result = rehearsal(args.output, 80, 32)
    publish(args.output / "synthetic-summary.json", result)
    for name in ("primary", "safety"):
        print(name, result[name]["summary"]["terminal"], result[name]["commitment"])
