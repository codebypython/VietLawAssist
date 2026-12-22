"""Document unavailable prerequisites. No approval or release event is created."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re

from .evidence import FOUNDATION, digest, ordinary, publish, require, verify_handoff

PARENT = "4a366391c89bfc61ef4bcbc5906dac3357c23413"
NODES = ("test_inheritance_parent_and_named_heir_extraction_on_holdout_cases",
         "test_v22_prompt_hygiene_and_v3_task_a_slot_schemas")


def quarantine(history, receipt_digest):
    require(set(history) == {PARENT, FOUNDATION}, "two recorded revisions required")
    require(re.fullmatch("[a-f0-9]{64}", receipt_digest), "K02 pin")
    failures = {}
    for node in NODES:
        ids = []
        for revision in (PARENT, FOUNDATION):
            matching = [line for line in history[revision] if line.endswith("::" + node)]
            require(len(matching) == 1, "missing historical failure")
            ids.append(matching[0])
        require(ids[0] == ids[1], "different test identity")
        failures[ids[0]] = {"observed": "empty anchor", "revisions": [PARENT, FOUNDATION]}
    return {"state": "QUARANTINED", "holdout_opened": False, "failed_nodes": failures,
            "automatic_labels": False, "oracle": "pending independent legal adjudication",
            "unresolved": ["expectation", "slot extraction", "solver", "answer formatting", "custody"],
            "k02_receipt_sha256": receipt_digest, "rerun": False}


def missing_release(root, version):
    require(version in ("DEV", "V1"), "unsupported prerequisite")
    slug = version.lower()
    candidates = ordinary(root / "03-knowledge/releases" / slug)
    require(not candidates.exists() or not any(candidates.iterdir()), "inspect release candidates")
    for owner in ("03", "04"):
        events = ordinary(root / "coordination" / owner / "events")
        require(not events.exists() or not any(item.name.lower().startswith(slug + "_")
                                               for item in events.iterdir()), "inspect event chains")
    data = {"state": "BLOCKED", "release": version, "jobs": 0, "ack": False, "required": ["K12"]}
    if version == "DEV":
        data.update(required=["K09", "gpu", "meter", "rights"], load=dict(cold=0, warm=0, bursts=0))
    return data


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("task", choices=["P0.2", "E05", "E06"])
    cli.add_argument("--attempt", required=True)
    args = cli.parse_args()
    root = args.root.absolute()
    plan = verify_handoff(root)
    require(re.fullmatch("[0-9]{3}", args.attempt), "bad attempt")
    require(plan[args.task]["owner"] == "04", "wrong owner")
    if args.task == "P0.2":
        directory = ordinary(root / "coordination/03/K02")
        receipt = sorted(directory.glob("*/receipt.json"), key=lambda p: int(p.parent.name))[-1]
        row = json.loads(ordinary(receipt).read_bytes())
        require(row["owner"] == "03" and row["id"] == "K02" and row["state"] == "BLOCKED",
                "inspect latest K02 decision")
        recorded = json.loads((root / "01-foundation/regression.json").read_bytes())
        history = {recorded[key]["sha"]: recorded[key]["failed"] for key in ("control-cloud", "same-cloud")}
        result = quarantine(history, digest(receipt))
        name = "solver-audit.json"
    else:
        result = missing_release(root, "DEV" if args.task == "E05" else "V1")
        name = "missing-release.json"
    result["observed_utc"] = datetime.now(timezone.utc).isoformat()
    publish(root / "04-execution/artifacts" / args.task / args.attempt / name, result)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
