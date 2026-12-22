"""Read-only owner 03 preflight. Never issues approvals, event files or markers."""
import argparse
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3

from jsonschema import Draft202012Validator, FormatChecker

from .recovery import (PLAN, checked_path, digest, finite, load_json, no_links,
                       require, unique, verify_plan)


@dataclass(frozen=True)
class Envelope:
    manifest: dict
    marker: dict
    manifest_sha256: str
    marker_sha256: str


def contract():
    root = Path.home() / ".codex/vietlaw-v3/02-planning"
    verify_plan(root)
    return load_json(root / "DATA-CONTRACT.json")


def _utc(text):
    if not isinstance(text, str) or not re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)", text):
        return False
    try:
        datetime.fromisoformat(text)
        return True
    except ValueError:
        return False


def _date(text):
    try:
        return date.fromisoformat(text).isoformat() == text
    except (ValueError, TypeError):
        return False


def check_schema(name, obj, *, rule=None):
    schema = (rule or contract())["schemas"][name]
    formats = FormatChecker()
    formats.checks("date-time")(_utc)
    formats.checks("date")(_date)
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=formats)
    require(validator.is_valid(obj), "invalid schema")


def read_rows(path):
    no_links(path)
    rows = []
    with path.open("rb") as fp:
        for line in fp:
            require(line.endswith(b"\n") and b"\r" not in line, "invalid line ending")
            obj = json.loads(line.decode("utf8"), object_pairs_hook=unique, parse_float=finite,
                             parse_constant=lambda _: require(False, "nonfinite"))
            require(isinstance(obj, dict), "non-object")
            rows.append(obj)
    require(rows, "empty jsonl")
    return rows


def check_database(path):
    """Source remains immutable. FTS5 integrity command executes on a RAM copy."""
    no_links(path)
    try:
        with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro&immutable=1",
                                     uri=True)) as db, closing(sqlite3.connect(":memory:")) as clone:
            for con in (db, clone):
                con.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)],
                    "sqlite integrity")
            require(not db.execute("PRAGMA foreign_key_check").fetchone(), "foreign key")
            objects = db.execute("SELECT type, name, sql FROM sqlite_schema").fetchall()
            require(all(t in {"table", "index"} for t, _, _ in objects), "sqlite object")
            fts = []
            for typ, name, sql in objects:
                if typ == "table" and sql and re.match(r"CREATE\s+VIRTUAL\s+TABLE", sql, re.I):
                    require(re.search(r"\bUSING\s+fts5\s*\(", sql, re.I) and
                            re.fullmatch("[a-zA-Z_][a-zA-Z_0-9]*", name), "unsupported table")
                    fts.append(name)
            require(fts, "missing FTS5")
            db.backup(clone)
            for name in fts:
                require(db.execute(f'SELECT 1 FROM "{name}" LIMIT 1').fetchone(), "empty index")
                clone.execute(f'''INSERT INTO "{name}"("{name}",rank) VALUES ('integrity-check',1)''')
    except sqlite3.Error:
        raise ValueError("invalid database") from None


def _inventory(root, names):
    no_links(root)
    require(root.is_dir() and set(os.listdir(root)) == set(names), "inventory")
    files = {}
    for name in names:
        member = checked_path(root, name)
        require(member.stat().st_nlink == 1, "alias")
        files[name] = digest(member)
    return files


def inspect_envelope(root):
    """Prove physical layout, schema and cross-file hashes, never authority."""
    rule = contract()
    version = root.parent.name.upper()
    require(version in rule["payload_by_version"] and root.parent.name == version.lower(),
            "version directory")
    require(re.fullmatch(version.lower() + r"_[0-9]{3,}", root.name)
            and int(root.name.split("_")[1]) > 0, "release path")
    kinds = rule["payload_by_version"][version]
    names = [*kinds, "MANIFEST.json", "READY.json", "SHA256SUMS.txt"]
    fingerprints = _inventory(root, names)
    manifest = load_json(root / "MANIFEST.json")
    marker = load_json(root / "READY.json")
    check_schema("manifest", manifest, rule=rule)
    check_schema("ready", marker, rule=rule)
    for meta in [manifest, marker]:
        require(meta["plan_manifest_sha256"] == PLAN and meta["release_id"] == root.name
                and meta["version"] == version, "identity")
    require(marker["counts"] == manifest["counts"] and
            marker["rights_sha256"] == manifest["rights_sha256"], "marker summary")
    require(datetime.fromisoformat(marker["timestamp"]) >=
            datetime.fromisoformat(manifest["created_at"]), "time order")
    require(len({x.casefold() for x in manifest["reviewers"]}) ==
            len(manifest["reviewers"]), "duplicate reviewers")
    require(marker["manifest_sha256"] == fingerprints["MANIFEST.json"] and
            marker["sha256sums_sha256"] == fingerprints["SHA256SUMS.txt"], "marker digest")
    require(manifest["index_sha256"] is None, "unexpected external index")
    require(manifest["commitment_scope"] == ("family_registry" if version == "DEV"
                                             else "sealed_test"), "commitment scope")
    entries = [dict(path=k, kind=kinds[k], bytes=(root / k).stat().st_size,
                    sha256=fingerprints[k]) for k in sorted(kinds, key=str.encode)]
    require(entries == manifest["files"], "manifest inventory")
    lines = "".join(f"{fingerprints[k]}  {k}\n"
                    for k in sorted([*kinds, "MANIFEST.json"], key=str.encode))
    require((root / "SHA256SUMS.txt").read_bytes() == lines.encode(), "checksum inventory")
    for key, name in (("rights", "RIGHTS-REPORT.json"), ("quality", "QUALITY-REPORT.json"),
                      ("split", "split.json")):
        require(manifest[key + "_sha256"] == fingerprints[name], "report hash")
    if version != "DPO":
        corpus = fingerprints["legal.sqlite"] + "\n" + fingerprints["academic.sqlite"] + "\n"
        require(manifest["corpus_sha256"] == sha256(corpus.encode()).hexdigest(), "corpus digest")
    if version == "DEV":
        require(manifest["fixture_sha256"] == fingerprints["load.jsonl"], "load digest")
    else:
        ref = load_json(root / "DEVELOPMENT-REF.json")
        check_schema("dev_ref", ref, rule=rule)
        require(manifest["dev_digest"] == ref["manifest_sha256"], "DEV reference")
    expected = rule["schemas"]["preference" if version == "DPO" else "row"]
    require(load_json(root / "SCHEMA.json") == expected, "row schema drift")
    for path in kinds:
        if path.endswith(".json"):
            require(isinstance(load_json(root / path), (dict, list)), "invalid payload")
    card = (root / "DATASET-CARD.md").read_bytes()
    require(not card.startswith(b"\xef\xbb\xbf") and b"\r" not in card and
            card.decode("utf8").strip(), "invalid card")
    require(_inventory(root, names) == fingerprints, "changed during read")
    return Envelope(manifest, marker, fingerprints["MANIFEST.json"], fingerprints["READY.json"])


def _read_payload(root, envelope):
    version = envelope.manifest["version"]
    files = contract()["payload_by_version"][version]
    rows = []
    counts = {}
    for name, kind in files.items():
        if name.endswith(".sqlite"):
            check_database(root / name)
        if not name.endswith(".jsonl"):
            continue
        records = read_rows(root / name)
        if kind == "qrels":
            continue
        counts[kind] = len(records)
        if kind == "load":
            continue
        split = "train" if kind == "preferences" else kind
        require(all(r.get("split") == split for r in records), "wrong split")
        rows.extend(records)
    require(counts == envelope.marker["counts"] and all(
        type(n) is int for n in envelope.marker["counts"].values()), "counts")
    mode_counts = Counter(r["task"] for r in rows)
    require(mode_counts == Counter(envelope.marker["mode_counts"]) and all(
        type(n) is int for n in envelope.marker["mode_counts"].values()), "mode counts")
    if version != "DPO":
        sources = {s["source_id"] for r in rows for s in r["sources"]}
        require(sources == set(envelope.marker["sources"]), "source inventory")
    return rows


def _development_folder(release_id):
    require(isinstance(release_id,str) and re.fullmatch(r"dev_[0-9]{3,}",release_id)
            and int(release_id[4:])>0,"development path")
    return Path.home()/".codex/vietlaw-v3/03-knowledge/releases/dev"/release_id


def _comparison_views(row):
    from .open_exposure import forms
    from .leakage import words, _grams
    text=row.get("question",row.get("prompt"))
    items=forms(text)
    require(items,"missing development text")
    keys={tuple(words(key,[])) for key in items}
    answers={tuple(words(row[k])) for k in ("answer","chosen","rejected") if k in row}
    require(answers and all(answers) and all(keys),"empty comparison")
    identities={(k,row[k].casefold()) for k in ("id","family_id","source_group") if k in row}
    return identities,keys,[_grams(x) for x in keys if len(x)>=5],answers


def check_development_split(rows,dev_rows,binding,verify_claim):
    """Check actual dev and candidate rows in RAM; no private test material."""
    from .leakage import POLICY,exact_score
    from .intake import review_digest
    from .row_checks import _proof
    require(rows and dev_rows,"empty inventory")
    reference=[(_comparison_views(x),review_digest(x)) for x in dev_rows]
    for row in rows:
        identity,masked,grams,answers=_comparison_views(row)
        for (other,questions,shingles,responses),peer in reference:
            require(not (identity & other or masked & questions or answers & responses),
                    "development overlap")
            score=max((exact_score(x,y) for x in grams for y in shingles),default=0)
            require(score<POLICY["jaccard"],"development overlap")
            if score>=POLICY["manual_from"]:
                pair=sha256((review_digest(row)+"\n"+peer+"\n").encode()).hexdigest()
                require(_proof(verify_claim,"development_overlap_review",
                               dict(binding,pair_sha256=pair)) is True,"development comparison")


def verify_development(root,envelope,rows,binding,verify_claim):
    """Read only the named immutable DEV, including for a staged train build."""
    ref=load_json(root/"DEVELOPMENT-REF.json")
    check_schema("dev_ref",ref)
    folder=_development_folder(ref["release_id"])
    no_links(folder)
    dev=verify(folder,verify_claim=verify_claim)
    require(dev.manifest["version"]=="DEV" and dev.manifest["release_id"]==ref["release_id"]
            and dev.manifest_sha256==envelope.manifest["dev_digest"]==ref["manifest_sha256"]
            and dev.marker_sha256==ref["ready_sha256"]
            and dev.manifest["fixture_sha256"]==envelope.manifest["fixture_sha256"],"wrong DEV")
    binding.update(dev_manifest_sha256=dev.manifest_sha256,dev_ready_sha256=dev.marker_sha256)
    check_development_split(rows,_read_payload(folder,dev),binding,verify_claim)
    require(inspect_envelope(folder)==dev,"changed DEV")
    return dev


def verify(root, *, verify_claim=None):
    """Full gate accepts only a separately trusted owner-side evidence resolver.

    The CLI imports no package code or callback. Until a real signature and
    custody verification service has been selected, it must decline approval.
    """
    from .row_checks import validate_rows
    envelope = inspect_envelope(root)
    m = envelope.manifest
    metadata = load_json(root / "VERIFY.json")
    require(metadata.get("code_sha") == m["code_sha"] and
            metadata.get("module") == "research.v3.knowledge.verify_release",
            "descriptor")
    rows = _read_payload(root, envelope)
    validation = validate_rows(rows, m["version"], verify_claim=verify_claim)
    require(validation.ok, "row evidence missing or invalid")
    require(verify_claim is not None, "external attestation required")
    binding = {"manifest_sha256": envelope.manifest_sha256,
               "ready_sha256": envelope.marker_sha256,
               "plan_manifest_sha256": PLAN, "release_id": m["release_id"],
               "purpose": envelope.marker["permitted_uses"], "code_sha": m["code_sha"],
               "commitment": m["benchmark_commitment"], "version": m["version"]}
    gates = ["approved_code", "source_index_and_spans", "rubric_and_reports", "active_rights",
             "independent_signatures", "backup_readback", "split_and_custody", "prior_incidents"]
    from .open_exposure import load_registry
    binding["open_registry_sha256"]=load_registry().identity
    dev=None
    if m["version"] == "DEV":
        gates.append("development_qrels_and_synthetic_load")
    else:
        dev=verify_development(root,envelope,rows,binding,verify_claim)
        gates.extend(["dev_reference_readback", "sealed_commitment"])
    if m["version"] in {"V2", "V3", "DPO"}:
        require(m["parent_digest"], "missing parent")
        gates.append("parent_and_delta")
    if m["version"] in {"V3", "DPO"}:
        gates.append("optional_approval")
    for gate in gates:
        require(verify_claim(gate, dict(binding)) is True, "package evidence missing")
    if dev is not None:
        require(inspect_envelope(_development_folder(dev.manifest["release_id"]))==dev,
                "changed DEV")
    require(inspect_envelope(root) == envelope, "package changed")
    return envelope


def main():
    parser = argparse.ArgumentParser(description="Offline read-only owner-03 verifier")
    parser.add_argument("--release", required=True, type=Path)
    parser.add_argument("--inspect-envelope", action="store_true",
                        help="Check bytes and layout only. Cannot authorize release.")
    args = parser.parse_args()
    try:
        root = args.release.absolute()
        no_links(root)
        # Do not allow a supplied staging path to select the private vault.
        home = Path.home() / ".codex/vietlaw-v3/03-knowledge"
        require(".." not in root.parts and root.parent.parent in
                (home / "releases", home / "drafts/staging"), "unexpected root")
        item = inspect_envelope(root) if args.inspect_envelope else verify(root)
    except (ValueError, TypeError, KeyError, AttributeError, OSError, RecursionError, OverflowError):
        print('{"result":"DENIED","authorization":false}')
        return 1
    print(json.dumps(dict(result="ENVELOPE_ONLY" if args.inspect_envelope else "CHECKED",
                          manifest_sha256=item.manifest_sha256, authorization=False)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
