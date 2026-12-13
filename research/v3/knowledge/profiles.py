"""Verify read-only source profiles for P0.3, without qualifying them for release."""
from argparse import ArgumentParser
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from VietLawAssist_Cloud_V2.data.build_databases import compute_corpus_sha256

from .recovery import AUDIT, BASE, digest, load_json, no_links, publish, require, verify_plan

SEED_DIR = "VietLawAssist_Cloud_V2/data/canonical_2026"
SQLITE_BUILDER = "VietLawAssist_Cloud_V2/data/build_databases.py"
TABLES = ("articles", "article_clauses", "textbook_chunks")
INDEXES = {"articles_fts": "articles", "textbook_fts": "textbook_chunks"}
PINNED = {
    "P18": {
        "path": "rebuilt-v18/webroot/civil.db", "release": "p18-frozen",
        "byte": "15a9a2c3674db69ff1c85fab6bfc3776356a4cdd3ac2611c5242487f368297ef",
        "logical": "802a016b81b682a0e402288747847bcac9b57a63a183d98b1e4e25027927e741",
        "counts": dict(zip(TABLES, (714, 2280, 0))), "purpose": "offline_p18_comparison",
    },
    "F-STATUTES": {
        "path": f"{SEED_DIR}/canonical_statutes_2026.json", "release": "f-seed-2026-1",
        "byte": "9ef3871bea0ac02fd86535b564cf92d643ff04f0c7259595841d547d506356dd",
        "logical": "099b0da21068d2d476949074e67573dd87053e9092b045cfc383e2df8578e3f5",
        "counts": {"documents": 17, "article_keys": 882}, "purpose": "source_research",
    },
    "QA-FOUNDATION": {
        "path": "qa-frozen/VietLawAssist_Cloud_V2/runtime_data/vietlaw_v2.db",
        "release": "foundation-qa-frozen",
        "byte": "e6287e6d7e30cbb568229c54ad2bdd9c6a5b710af8699b9f2d95b9b147eaad1e",
        "logical": "3ee90b8b8033057eb45965ff51418e8ca57180034bdf677e72801387b744e16a",
        "counts": dict(zip(TABLES, (263, 1154, 71))), "purpose": "offline_foundation_regression",
    },
    "LAW180-HIST": {
        "path": "historical-law180.db", "release": "law180-historical-frozen",
        "byte": "274ecad6d545b192d548e969160ce7d48df678f19a19ea79bcc55d95390f001f",
        "logical": "f6f419e4a4245d468ac60d22badfa05d8c4a73c4232c951a2bdfb6d01cf4f562",
        "counts": dict(zip(TABLES, (264, 1162, 71))), "purpose": "offline_law180_regression",
    },
}
DATE_POLICY = {
    "id": "v3-date-policy-unreviewed",
    "calendar": "Asia/Saigon civil day",
    "effective_intervals": "[from, until_exclusive)",
    "event_day_required": True,
    "when_missing": "clarify_or_report_applicable_branches",
    "transitions": "require_verified_applicable_rule",
    "approved_for_temporal_retrieval": False,
}


def canonical_sha(payload):
    return sha256(json.dumps(payload, ensure_ascii=False, separators=(",", ":"),
                             sort_keys=True, allow_nan=False).encode()).hexdigest()


def fts_identity(db):
    """Verify the postings against their content, then hash the FTS5 shadow tables.

    Call only on a mutable in-memory copy of the pinned database.
    """
    inventory = {}
    for name, source in INDEXES.items():
        try:
            schema = db.execute("SELECT sql FROM sqlite_schema WHERE name=?", (name,)).fetchone()
            require(schema is not None and "USING fts5(" in schema[0], "FTS5 schema missing")
            source_count = db.execute(f"SELECT count(*) FROM {source}").fetchone()[0]
            fts_count = db.execute(f"SELECT count(*) FROM {name}_docsize").fetchone()[0]
            require(source_count == fts_count, "FTS row-count mismatch")
            db.execute(f"INSERT INTO {name}({name}, rank) VALUES ('integrity-check', 1)")
            storage = {}
            for suffix in ("config", "data", "docsize", "idx"):
                table = f"{name}_{suffix}"
                rows = [[{"blob_hex": value.hex()} if isinstance(value, bytes) else value
                         for value in row] for row in db.execute(f"SELECT * FROM {table}")]
                storage[suffix] = {
                    "rows": len(rows),
                    "sha256": canonical_sha(sorted(rows, key=lambda item: json.dumps(item))),
                }
            inventory[name] = {"rows": fts_count, "schema_sha256": canonical_sha(schema[0]),
                               "shadow_tables": storage}
        except sqlite3.DatabaseError as exc:
            raise ValueError("FTS integrity check failed") from exc
    return {"kind": "fts5", "sha256": canonical_sha(inventory), "tables": inventory,
            "algorithm": "canonical-json-per-shadow-table-v1", "integrity": "ok",
            "dense_approved": False}


def audit_database(path, pin):
    no_links(path)
    for suffix in ("-wal", "-shm", "-journal"):
        require(not path.with_name(path.name + suffix).exists(), "SQLite sidecar present")
    require(digest(path) == pin["byte"], "fixture byte SHA mismatch")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        require(db.execute("PRAGMA quick_check").fetchall() == [("ok",)], "quick_check failed")
        require(not db.execute("PRAGMA foreign_key_check").fetchone(), "foreign key violations")
        meta = dict(db.execute("SELECT key, value FROM corpus_metadata"))
        counts = {table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                  for table in TABLES}
        require(counts == pin["counts"], "SQLite row-count mismatch")
        db.row_factory = sqlite3.Row
        records = {table: [dict(row) for row in db.execute(f"SELECT * FROM {table}")]
                   for table in TABLES}
        calculated = compute_corpus_sha256(records["articles"], records["textbook_chunks"],
                                            records["article_clauses"])
        require(meta["corpus_sha256"] == pin["logical"] == calculated, "logical SHA mismatch")
        with closing(sqlite3.connect(":memory:")) as copy:
            db.backup(copy)
            index = fts_identity(copy)
    require(digest(path) == pin["byte"], "fixture byte SHA changed during verification")
    return {"sqlite_byte_sha256": pin["byte"], "schema_version": meta["schema_version"],
            "logical_sha256": calculated, "logical_algorithm": "compute_corpus_sha256@Foundation",
            "checks": {"quick_check": "ok", "foreign_key_violations": 0}, "index": index,
            "sqlite_check_version": sqlite3.sqlite_version}


def audit_seed(path, pin):
    no_links(path)
    require(digest(path) == pin["byte"], "seed byte SHA mismatch")
    seed = json.loads(path.read_text("utf-8-sig"))
    manifest_path = path.with_name("seed_manifest.json")
    no_links(manifest_path)
    require(digest(manifest_path) ==
            "98b2b1c490ebc1e38698db4e3e8861ba327fa22c73afae2e2dc5a51918ad33d5",
            "seed manifest SHA mismatch")
    manifest = json.loads(manifest_path.read_text("utf-8-sig"))
    documents = seed["documents"]
    keys = [(doc["code"], str(article["article_number"])) for doc in documents
            for article in doc["articles"]]
    require({"documents": len(documents), "article_keys": len(set(keys))} == pin["counts"]
            and len(keys) == len(set(keys)), "seed counts or keys mismatch")
    require(manifest["statutes_sha256"] == pin["byte"] and
            manifest["corpus_logical_sha256"] == pin["logical"], "seed manifest mismatch")
    require(digest(path) == pin["byte"], "seed byte SHA changed during verification")
    return {"sqlite_byte_sha256": None, "schema_version": seed["schema_version"],
            "logical_sha256": manifest["corpus_logical_sha256"],
            "logical_algorithm": "legacy-declared-seed-manifest-2026.1",
            "index": None, "sqlite_check_version": None,
            "manifest_sha256": digest(manifest_path), "checks": {"unique_article_keys": len(keys)}}


def build_registry(base, foundation):
    verify_plan(base / "02-planning")
    audit = base / "01-foundation"
    require(digest(audit / "MANIFEST.json") == AUDIT, "wrong foundation audit")
    manifest = json.loads((audit / "MANIFEST.json").read_text("utf-8-sig"))
    legacy_receipt = audit / "historical-law180.json"
    require(digest(legacy_receipt) == manifest["files"][legacy_receipt.name]["sha256"],
            "LAW180 receipt changed")
    require(json.loads(legacy_receipt.read_text("utf-8-sig"))["sha256"] == PINNED["LAW180-HIST"]["byte"],
            "LAW180 receipt SHA mismatch")
    rights_path = base / "03-knowledge/inventory-rights.json"
    rights = load_json(rights_path)
    require(rights["foundation_sha"] == BASE, "rights snapshot does not pin foundation")
    sources = {row["source_id"]: row for row in rights["sources"]}
    profiles = {}
    for name, pin in PINNED.items():
        rights_row = sources[name]
        require(rights_row["pin_status"] == "VERIFIED" and
                rights_row["expected_sha256"] == pin["byte"], "source inventory differs")
        seed = name == "F-STATUTES"
        path = (foundation if seed else base) / pin["path"]
        details = audit_seed(path, pin) if seed else audit_database(path, pin)
        profiles[name] = {
            "corpus_id": name, "release_id": pin["release"],
            "fixture_id": f"{name.lower()}@{pin['byte'][:16]}",
            "rights_policy_id": f"K01-{name}@{digest(rights_path)}",
            "source_snapshot": {"zone": "foundation" if seed else "vietlaw-v3", "path": pin["path"],
                                "foundation_sha": BASE},
            "fixture_byte_sha256": pin["byte"], "counts": pin["counts"],
            "purpose": pin["purpose"], "code_sha": BASE,
            "builder": None if seed else {"path": SQLITE_BUILDER, "reference": "foundation-code",
                                         "sha256": digest(foundation / SQLITE_BUILDER)},
            "cutoff_date": None, "date_policy": DATE_POLICY.copy(),
            "cutoff_status": "historical_fixture_without_reviewed_cutoff",
            **details,
        }
    return {"owner": "03", "registry_version": 1, "state": "AUDIT_ONLY",
            "source_date_limits": "Publication metadata only. Review date coverage in K06.",
            "profiles": profiles}


def compare(left, right, *, paired_ablation=False):
    """Label the contrast based on identity. The caller verifies paired other factors."""
    keys = ("corpus_id", "release_id", "fixture_id", "fixture_byte_sha256", "sqlite_byte_sha256",
            "schema_version", "logical_sha256", "index", "date_policy", "cutoff_date",
            "code_sha", "counts", "rights_policy_id", "sqlite_check_version")
    require(all(all(key in profile for key in keys) for profile in (left, right)), "profile missing fields")
    if all(left[key] == right[key] for key in keys):
        return "DIRECT"
    return "CORPUS_ABLATION_ONLY" if paired_ablation else "DISTINCT_PROFILE"


def main():
    args = ArgumentParser(description=__doc__)
    args.add_argument("--write", action="store_true", help="write the immutable first registry")
    opts = args.parse_args()
    base = Path.home() / ".codex/vietlaw-v3"
    foundation = base.parent / "worktrees/vla-v3-foundation/PBL6_VietLawAssist_Unified"
    registry = build_registry(base, foundation)
    if opts.write:
        publish(base / "03-knowledge/profiles.json", registry)
    print(json.dumps({"profiles": {k: {"rows": p["counts"], "index": p["index"]["sha256"] if p["index"]
                   else None} for k, p in registry["profiles"].items()}}))


if __name__ == "__main__":
    main()
