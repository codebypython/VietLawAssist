"""Offline review proposal checks. No identity verification or signature issuance."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import re

from .recovery import checked_path, check_files, load_json, no_links, require, publish
from .desk import OUTCOMES, prepare, validate_return

FIELDS = {"person_id", "role", "signed_utc", "minutes", "independent_solution",
          "sources", "outcome", "proof"}
IDENT = re.compile("[A-Za-z0-9][A-Za-z0-9_-]{0,95}")


def propose(template, reviews):
    values = deepcopy(template)
    require(len(template) == len(reviews), "incomplete proposal")
    for row, item in zip(values, reviews, strict=True):
        require(row["id"] == item["id"] and row["slot"] == "A", "proposal binding")
        if any(item[k] for k in ("outcome", "proof", "comment", "citation", "minutes")):
            row.update(independent_solution=item["comment"] or None, sources=item["citation"] or None,
                       minutes=item["minutes"], proof=item["proof"] or None,
                       outcome=item["outcome"] or None)
    return values


def collect(template, submissions):
    require(isinstance(submissions, list) and template and len(template) == len(submissions),
            "wrong inventory")
    result, people, proofs = {}, set(), set()
    now = datetime.now(timezone.utc)
    for original, returned in zip(template, submissions, strict=True):
        require(isinstance(returned, dict) and original.keys() == returned.keys(), "fields changed")
        require(all(original[k] == returned[k] for k in original.keys() - FIELDS), "binding changed")
        key = original["id"]
        require(key not in result, "duplicate")
        result[key] = (original["digest"], None)
        if all(returned[k] is None for k in FIELDS):
            continue
        for field in FIELDS - {"minutes"}:
            s = returned[field]
            require(isinstance(s, str) and 0 < len(s.strip()) <= 32000, "incomplete")
        require(IDENT.fullmatch(returned["person_id"]) and IDENT.fullmatch(returned["role"]),
                "use coded identities")
        minutes = returned["minutes"]
        require(type(minutes) in {int, float} and 0 < minutes <= 1440, "invalid minutes")
        stamp = returned["signed_utc"]
        require(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z", stamp)
                and datetime.fromisoformat(stamp) <= now, "invalid UTC time")
        require(returned["outcome"] in OUTCOMES[1:], "unexpected outcome")
        people.add(returned["person_id"].casefold())
        proofs.add(returned["proof"].strip().casefold())
        result[key] = (original["digest"], returned["outcome"])
    require(len(people) <= 1, "mixed reviewer identities")
    return dict(slot=template[0]["slot"], people=people, proofs=proofs, results=result,
                proposed=sum(outcome is not None for _, outcome in result.values()))


def compare(first, second):
    require((first["slot"], second["slot"]) == ("A", "B"), "slots")
    require(not first["people"] & second["people"] and not first["proofs"] & second["proofs"],
            "duplicate personnel or proofs")
    require(first["results"].keys() == second["results"].keys(), "inventory")
    adjudicate, incomplete, matching, revise = [], [], 0, []
    for key, (binding, outcome) in first["results"].items():
        other, decision = second["results"][key]
        require(other == binding, "different editions")
        if outcome is None or decision is None:
            incomplete.append(key)
        elif outcome != decision:
            adjudicate.append(key)
        else:
            matching += 1
            if outcome != "AGREE_IN_PRINCIPLE":
                revise.append(key)
    return dict(proposed=first["proposed"] + second["proposed"], matching_proposals=matching,
                incomplete=incomplete, adjudicate=adjudicate, revise=revise, verified=0,
                minutes_verified=None, release_eligible=False, substantive_comparison="HUMAN_REQUIRED")


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--compare", nargs=2, type=Path, metavar=("A", "B"))
    action.add_argument("--prepare-a", type=Path, metavar="RV01_JSON")
    parser.add_argument("--attempt")
    args = parser.parse_args()
    root = Path.home() / ".codex/vietlaw-v3/03-knowledge"
    base = root / "drafts/review-001"
    try:
        check_files(root.parent, load_json(base / "INTAKE.json")["files"])
        templates = [load_json(base / ("packet-" + slot + ".json")) for slot in ("A", "B")]

        def read_proposal(path):
            no_links(path)
            require(path.is_file() and path.stat().st_size <= 8_000_000, "size")
            return load_json(path)

        if args.compare:
            require(not args.attempt, "compare only")
            summary = compare(*(collect(t, read_proposal(path)) for t, path in
                                zip(templates, args.compare, strict=True)))
        else:
            require(re.fullmatch("[0-9]{3,8}", args.attempt or ""), "unique attempt required")
            raw = read_proposal(args.prepare_a)
            summary = validate_return(prepare(root), raw)
            draft = propose(templates[0], raw["reviews"])
            publish(root / "drafts/rv01-002" / ("proposal-A-" + args.attempt + ".json"), draft)
        print(json.dumps(summary))
        return 0
    except (TypeError, OSError, ValueError, KeyError, OverflowError, RecursionError):
        print('{"result":"REJECTED","verified":0}')
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
