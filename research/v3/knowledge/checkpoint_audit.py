"""Verify a supplied checkpoint SHA against a live, pre-release owner-03 worktree."""
import argparse
import json
from pathlib import Path
from .recovery import (BASE, PLAN, checked_path, check_files, digest,
                       load_json, require, verify, no_links)

FIRST = "280eb89b6bc2a79ba3fe1aa1383074eae1dde02e821ace4ce6aa10aaf62fafad"


def check_snapshot(base, snap, pin, head):
    no_links(snap)
    require(digest(snap) == pin, "wrong checkpoint pin")
    obj = load_json(snap)
    require(obj["owner"] == "03" and obj["foundation"] == BASE and obj["plan"] == PLAN
            and obj["head"] == head and obj["branch"] == "codex/vla-v3-knowledge"
            and obj["files"] and obj["no_cloud"] is True and obj["pre_release"] is True
            and obj["release_events"] == 0, "checkpoint mismatch")
    check_files(base, obj["files"])
    require(digest(snap) == pin, "changed checkpoint")
    return len(obj["files"])


def history(base):
    older = base / "03-knowledge/evidence/history/001"
    first = checked_path(older, "checkpoint.json")
    require(digest(first) == FIRST == digest(checked_path(
        base, "03-knowledge/evidence/checkpoint-001.json")), "checkpoint 001 mismatch")
    original = load_json(first)["files"]
    require(all(r["path"].startswith("03-knowledge/") for r in original), "history path")
    check_files(older, [dict(r, path=r["path"].split("/", 1)[1]) for r in original])
    return len(original)


def check_receipts(base, state):
    files = list((base / "coordination/03").glob("*/*/receipt.json"))
    entries = []
    for path in files:
        r = load_json(path)
        require(path.parent.name == r["attempt"] and path.parent.parent.name == r["id"]
                and r["owner"] == "03" and r["plan_manifest_sha256"] == PLAN, "receipt mismatch")
        item = state["tasks"][r["id"]]
        if r["attempt"] == item.get("attempt"):
            require(item["receipt_sha256"] == digest(path), "latest receipt changed")
        else:
            old = load_json(checked_path(base, "03-knowledge/evidence/history/001/STATE.json"))
            require(old["tasks"][r["id"]]["attempt"] == r["attempt"]
                    and old["tasks"][r["id"]]["receipt_sha256"] == digest(path), "unknown receipt")
        for part in ("inputs", "outputs"):
            check_files(base, [f for f in r[part] if not f["path"].startswith("git/")])
        for cmd in r["commands"]:
            require(digest(checked_path(base, cmd["log"])) == cmd["log_sha256"], "log changed")
        entries.append(path)
    return entries


def audit(workspace, base, sha256):
    live = verify(workspace, base)
    require(not live["dirty"], "uncommitted checkout")
    owner = base / "03-knowledge"
    n = check_snapshot(base, owner / "evidence/checkpoint-002.json", sha256, live["head"])
    previous = history(base)
    state = load_json(owner / "STATE.json")
    check_files(base, [state["suite"]])
    suite = load_json(owner / "evidence/current-suite.json")
    require(suite["head"] == live["head"] and suite["exit"] == 0
            and digest(checked_path(base, suite["log"])) == suite["log_sha256"], "suite changed")
    receipts = check_receipts(base, state)
    queue = owner / "drafts/review-legal-002"
    batches = load_json(queue / "BATCHES.json")
    check_files(queue, batches["files"])
    require(set(p.relative_to(queue).as_posix() for p in queue.rglob("*") if p.is_file())
            == {"BATCHES.json"} | {r["path"] for r in batches["files"]}, "packet inventory")
    for src, sha in load_json(queue / "queue.json")["source_fingerprints"].items():
        require(digest(checked_path(owner, src)) == sha, "source evidence drift")
    for actor in ("03", "04"):
        events = base / "coordination" / actor / "events"
        require(not list(events.rglob("*.json")), "event requires reconciliation")
    idx = load_json(owner / "RELEASE-INDEX.json")
    require(not any(idx[k] for k in ["releases", "events", "incidents"]), "review release index")
    require(not list((owner / "releases").rglob("READY.json")), "review release markers")
    return dict(live, receipts_with_history=len(receipts), checkpoint_files=n,
                prior_files=previous, packet_files=len(batches["files"]), cpu_tests=suite["test_count"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    print(json.dumps(audit(Path.cwd(), Path.home() / ".codex/vietlaw-v3", args.sha256)))
