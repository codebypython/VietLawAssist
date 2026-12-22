"""Compare two pinned inventories of official publications for manual legal review."""
from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
import re

from .judge_schema import strict_json
from .legal_corpus import _official_url, _pinned_bytes


_ACTIONS = frozenset({"bo_sung", "sua_doi", "thay_the", "dinh_chi", "bai_bo"})


def _day(value, field: str) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError(f"Expected YYYY-MM-DD for {field}")
    return date.fromisoformat(value)


def _url(value, field: str) -> None:
    if (not isinstance(value, str) or not value or any(c.isspace() or ord(c) < 32 for c in value)
            or not _official_url(value)):
        raise ValueError(f"Expected official HTTPS URL for {field}")


def _changed_provisions(changes, instrument: str) -> None:
    if not isinstance(changes, list):
        raise ValueError(f"Expected list of provision changes for {instrument}")
    seen = set()
    for row in changes:
        if not isinstance(row, dict) or row.keys() != {
            "article_id", "clause", "point", "action", "effective_from", "effective_to", "locator",
        }:
            raise ValueError(f"Unexpected provision fields for {instrument}")
        article, clause, point = (row[key] for key in ("article_id", "clause", "point"))
        if (not isinstance(article, str) or not re.fullmatch(r"[A-Z0-9]+_D[1-9]\d*[a-zđ]?", article)
                or (clause is not None
                    and (not isinstance(clause, str) or not re.fullmatch(r"[1-9]\d*[a-zđ]?", clause)))
                or (point is not None
                    and (clause is None or not isinstance(point, str) or not re.fullmatch(r"[a-zđ]", point)))):
            raise ValueError(f"Invalid article, clause or point for {instrument}")
        action = row["action"]
        if not isinstance(action, str) or action not in _ACTIONS:
            raise ValueError(f"Unknown action for {instrument}")
        start = _day(row["effective_from"], "effective_from")
        end = _day(row["effective_to"], "effective_to") if row["effective_to"] is not None else None
        if (end is not None and end <= start
                or not isinstance(row["locator"], str) or not row["locator"].strip()):
            raise ValueError(f"Invalid interval or proof locator for {instrument}")
        coordinate = (article, clause, point, start)
        if coordinate in seen:
            raise ValueError(f"Duplicate provision or competing action for {instrument}")
        seen.add(coordinate)


def _inventory(snapshot: dict) -> tuple[str, date, dict]:
    if (not isinstance(snapshot, dict)
            or snapshot.keys() != {"schema", "index_url", "observed_on", "entries"}
            or type(snapshot["schema"]) is not int or snapshot["schema"] != 1):
        raise ValueError("Expected a legal publication inventory, schema 1")
    index_url = snapshot["index_url"]
    _url(index_url, "index_url")
    observed = _day(snapshot["observed_on"], "observed_on")
    entries = {}
    if not isinstance(snapshot["entries"], list):
        raise ValueError("Expected list of official publications")
    for entry in snapshot["entries"]:
        if not isinstance(entry, dict) or entry.keys() != {
            "instrument", "issued_on", "url", "sha256", "changes",
        }:
            raise ValueError("Unexpected publication fields")
        key = entry["instrument"]
        if not isinstance(key, str) or not key or key != key.strip() or key in entries:
            raise ValueError("Missing or duplicate instrument")
        if _day(entry["issued_on"], "issued_on") > observed:
            raise ValueError(f"Publication date exceeds capture date for {key}")
        _url(entry["url"], "url")
        if not isinstance(entry["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"]):
            raise ValueError(f"Expected official evidence SHA256 for {key}")
        _changed_provisions(entry["changes"], key)
        entries[key] = entry
    return index_url, observed, entries


def _review_item(entry: dict | None, previous: dict | None, before: date, after: date) -> dict | None:
    if entry is None:
        return {
            "event": "missing_record", "instrument": previous["instrument"],
            "source_url": None, "source_sha256": None, "previous_source_url": previous["url"],
            "previous_source_sha256": previous["sha256"], "mapping_needed": False, "changes": [],
        }
    issued = date.fromisoformat(entry["issued_on"])
    event = ("new_publication" if previous is None else
             "changed_record" if previous != entry else "known_boundary")
    changes = []
    for row in entry["changes"]:
        start = date.fromisoformat(row["effective_from"])
        end = date.fromisoformat(row["effective_to"]) if row["effective_to"] else None
        crossed = [day.isoformat() for day in (start, end) if day is not None and before < day <= after]
        if event == "known_boundary" and not crossed:
            continue
        state = ("future" if start > after else
                 "ended" if end is not None and end <= after else "effective_date_passed")
        changes.append({
            **row, "date_state": state, "boundaries_crossed": crossed,
            "before_publication": start < issued,
        })
    if event == "known_boundary" and not changes:
        return None
    return {
        "event": event, "instrument": entry["instrument"], "issued_on": entry["issued_on"],
        "source_url": entry["url"], "source_sha256": entry["sha256"],
        "previous_source_url": previous["url"] if previous else None,
        "previous_source_sha256": previous["sha256"] if previous else None,
        "mapping_needed": not entry["changes"], "changes": changes,
    }


def compare(baseline: dict, observed: dict) -> dict:
    """Produce a review list, preserving separate publication and validity dates."""
    index_before, before, old = _inventory(baseline)
    index_after, after, new = _inventory(observed)
    if index_before != index_after or after < before:
        raise ValueError("Compare the same official index in chronological order")
    items = []
    for key in sorted(old.keys() | new.keys()):
        if item := _review_item(new.get(key), old.get(key), before, after):
            items.append(item)
    return {
        "schema": 1, "mode": "review_only", "ok_to_apply": False, "checked_through_advanced": False,
        "index_url": index_after, "baseline_observed_on": before.isoformat(),
        "observed_on": after.isoformat(), "items": items,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ("baseline", "observed"):
        parser.add_argument(f"--{name}", type=Path, required=True)
        parser.add_argument(f"--{name}-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    baseline = strict_json(_pinned_bytes(args.baseline, args.baseline_sha256).decode("utf-8"))
    observed = strict_json(_pinned_bytes(args.observed, args.observed_sha256).decode("utf-8"))
    report = compare(baseline, observed)
    report["inputs"] = {"baseline_sha256": args.baseline_sha256, "observed_sha256": args.observed_sha256}
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
