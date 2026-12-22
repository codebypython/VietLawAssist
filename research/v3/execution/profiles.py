"""Verify the local corpus identities and controls used by E03."""

from argparse import ArgumentParser
from contextlib import closing
from datetime import date
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import subprocess
from tempfile import TemporaryDirectory


FOUNDATION_SHA = "44f2f5db6c670c2e6866373b7e626d57704a10b3"
PLAN_SHA256 = "7b07ca923d338a820d5f0506272d14569e43bb472a30c982c67e2f60d6dd44ca"
P03_RECEIPT = "coordination/03/P0.3/001/receipt.json"
P03_SHA256 = "93f259ce10d24d39d2fb01e904fea6794b055011d81a758d2a10e3ab6365d336"
REGISTRY_PATH = "03-knowledge/profiles.json"
CONVENTIONAL_SOURCES = {
    "P18": ("vietlaw-v3", "rebuilt-v18/webroot/civil.db"),
    "F-STATUTES": ("foundation", "VietLawAssist_Cloud_V2/data/canonical_2026/canonical_statutes_2026.json"),
    "QA-FOUNDATION": ("vietlaw-v3", "qa-frozen/VietLawAssist_Cloud_V2/runtime_data/vietlaw_v2.db"),
    "LAW180-HIST": ("vietlaw-v3", "historical-law180.db"),
}
CLAIM_KEYS = (
    "corpus_id", "release_id", "fixture_id", "fixture_byte_sha256", "sqlite_byte_sha256",
    "logical_sha256", "schema_version", "rights_policy_id", "source_snapshot", "code_sha",
    "counts", "purpose", "cutoff_date",
)
ABLATION_CONTROLS = {
    "cases_sha256": 64,
    "event_days_sha256": 64,
    "engine_sha": 40,
    "model_sha256": 64,
    "retrieval_recipe_sha256": 64,
    "settings_sha256": 64,
}
CORPUS_COLUMNS = {
    "articles": "id, law_code, article_number, title, content, is_active",
    "article_clauses": "clause_id, article_id, clause_number, content",
    "textbook_chunks": "chunk_id, chapter_number, chapter_title, section_title, content",
}
FTS_TABLES = {"articles_fts": "articles", "textbook_fts": "textbook_chunks"}
AUDIT_DIR = "04-execution/artifacts/E03"
P01_BASELINE_LOCK_PATH = "04-execution/artifacts/P0.1/001/baseline-lock.json"
P18_GIT_SHA = "4a366391c89bfc61ef4bcbc5906dac3357c23413"
P18_PACKAGE_SHA256 = "71a62de13d1299815affe74959f586e936513822a9cdfe2a0f3bc8dbfd022763"


class ProfileError(ValueError):
    """The supplied identity, profile, or control cannot be verified."""


def require(condition, message):
    if not condition:
        raise ProfileError(message)


def byte_sha(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def json_sha(value, *, ascii=False):
    raw = json.dumps(value, ensure_ascii=ascii, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return sha256(raw.encode("utf-8")).hexdigest()


def is_hex(value, width=64):
    return isinstance(value, str) and bool(re.fullmatch(rf"[0-9a-f]{{{width}}}", value))


def require_no_links(path):
    for part in (path, *path.parents):
        stat = part.lstat()
        require(
            not part.is_symlink() and not getattr(stat, "st_file_attributes", 0) & 0x400,
            f"links are unsupported: {part.name}",
        )


def checked_file(root, relative, *, expected_sha256=None):
    path = PurePosixPath(relative)
    require(
        not path.is_absolute() and all(re.fullmatch(r"[a-zA-Z0-9_.-]+", part) for part in path.parts)
        and path.parts and ".." not in path.parts and str(path) == relative,
        "expected a normalized relative path",
    )
    target = root.absolute().joinpath(*path.parts)
    require_no_links(target)
    require(target.is_file(), "expected a regular file")
    if expected_sha256 is not None:
        require(byte_sha(target) == expected_sha256, f"byte SHA mismatch: {path.name}")
    return target


def load_verified_registry(root):
    receipt = load_json(checked_file(root, P03_RECEIPT, expected_sha256=P03_SHA256))
    require(
        (receipt["id"], receipt["owner"], receipt["state"], receipt["plan_manifest_sha256"])
        == ("P0.3", "03", "PASS", PLAN_SHA256),
        "unexpected P0.3 receipt",
    )
    declared, = [artifact for artifact in receipt["outputs"] if artifact["path"] == REGISTRY_PATH]
    registry_path = checked_file(root, REGISTRY_PATH, expected_sha256=declared["sha256"])
    require(registry_path.stat().st_size == declared["bytes"], "registry size")
    registry = load_json(registry_path)
    require(
        (registry["owner"], registry["registry_version"], registry["state"]) == ("03", 1, "AUDIT_ONLY"),
        "expected the audit-only registry",
    )
    require(set(registry["profiles"]) == set(CONVENTIONAL_SOURCES), "profile set changed")
    return registry, declared["sha256"], receipt


def run_claim(profile):
    """Project a registered profile into explicit fields for a run manifest."""
    index = profile["index"] or {}
    builder = profile["builder"] or {}
    return {
        **{field: profile[field] for field in CLAIM_KEYS},
        "index_sha256": index.get("sha256"),
        "index_kind": index.get("kind"),
        "builder_sha256": builder.get("sha256"),
        "date_policy_id": profile["date_policy"]["id"],
    }


def local_date(value, field):
    require(
        isinstance(value, str) and bool(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value)),
        f"{field} must be an ISO civil date",
    )
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise ProfileError(f"{field} is invalid") from error


def validate_run_claim(registry, claim, *, event_day=None, temporal=False):
    name = claim.get("corpus_id")
    require(isinstance(name, str) and name in registry, "unknown corpus profile")
    profile = registry[name]
    for field, pinned_value in run_claim(profile).items():
        require(field in claim and claim[field] == pinned_value, f"profile mismatch in {field}")
    day = local_date(event_day, "event day") if event_day is not None else None
    cutoff = profile["cutoff_date"]
    if temporal:
        require(
            profile["date_policy"]["approved_for_temporal_retrieval"] is True and cutoff is not None,
            "temporal retrieval requires a reviewed cutoff",
        )
        require(day is not None, "temporal retrieval requires an explicit event day")
        require(day <= local_date(cutoff, "cutoff day"), "event day is after the reviewed cutoff")
    return profile


def comparison_kind(
    registry, left, right, *, ablation_lock_sha256=None, registered_pair=None,
    left_controls=None, right_controls=None,
):
    """Reject cross-corpus comparisons unless the pair and fixed factors were registered."""
    left_profile = validate_run_claim(registry, left)
    right_profile = validate_run_claim(registry, right)
    if left_profile == right_profile:
        return "DIRECT"
    require(is_hex(ablation_lock_sha256), "different profiles require a registered corpus ablation")
    require(
        registered_pair == (left["fixture_id"], right["fixture_id"]),
        "the corpus ablation must pin the selected fixture pair",
    )
    require(
        isinstance(left_controls, dict) and left_controls == right_controls
        and set(left_controls) == set(ABLATION_CONTROLS)
        and all(is_hex(left_controls[field], width) for field, width in ABLATION_CONTROLS.items()),
        "corpus ablation requires identical pinned paired controls",
    )
    return "CORPUS_ABLATION"


def validate_document_order(metadata, ids, doc_types, active, logical_sha):
    require(is_hex(logical_sha) and metadata.get("corpus_sha256") == logical_sha, "index corpus SHA differs")
    require(
        metadata.get("doc_ids") == ids and metadata.get("doc_types") == doc_types
        and metadata.get("is_active_mask") == active
        and all(type(value) is bool for value in metadata["is_active_mask"])
        and type(metadata.get("doc_count")) is int and metadata["doc_count"] == len(ids)
        and len(ids) == len(doc_types) == len(active) == len(set(ids)),
        "index document order, mask, type or size differs from the corpus",
    )
    return json_sha(ids, ascii=True)


def open_readonly(path):
    return sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)


def inspect_fts(conn):
    """Check content and postings on a disposable in-memory copy."""
    inventory = {}
    for index, table in FTS_TABLES.items():
        schema = conn.execute("SELECT sql FROM sqlite_schema WHERE name=?", (index,)).fetchone()
        require(schema is not None and "USING fts5(" in schema[0], "expected an FTS5 index")
        source_count, = conn.execute(f"SELECT count(*) FROM {table}").fetchone()
        conn.execute(f"INSERT INTO {index}({index}, rank) VALUES ('integrity-check', 1)")
        shadow = {}
        for suffix in ("config", "data", "docsize", "idx"):
            rows = [
                [{"blob_hex": cell.hex()} if isinstance(cell, bytes) else cell for cell in row]
                for row in conn.execute(f"SELECT * FROM {index}_{suffix}")
            ]
            shadow[suffix] = {
                "rows": len(rows),
                "sha256": json_sha(sorted(rows, key=json.dumps)),
            }
        require(shadow["docsize"]["rows"] == source_count, "FTS document count differs")
        inventory[index] = {
            "rows": source_count,
            "schema_sha256": json_sha(schema[0]),
            "shadow_tables": shadow,
        }
    return {
        "kind": "fts5",
        "sha256": json_sha(inventory),
        "tables": inventory,
        "algorithm": "canonical-json-per-shadow-table-v1",
        "integrity": "ok",
        "dense_approved": False,
    }


def read_corpus(path):
    from VietLawAssist_Cloud_V2.data.build_databases import compute_corpus_sha256

    with closing(open_readonly(path)) as conn, closing(sqlite3.connect(":memory:")) as memory:
        require(conn.execute("PRAGMA quick_check").fetchall() == [("ok",)], "SQLite quick check failed")
        require(not conn.execute("PRAGMA foreign_key_check").fetchone(), "foreign key violations")
        meta = dict(conn.execute("SELECT key, value FROM corpus_metadata"))
        conn.row_factory = sqlite3.Row
        records = {
            table: [dict(row) for row in conn.execute(f"SELECT {columns} FROM {table}")]
            for table, columns in CORPUS_COLUMNS.items()
        }
        logical = compute_corpus_sha256(records["articles"], records["textbook_chunks"], records["article_clauses"])
        require(logical == meta["corpus_sha256"], "computed logical SHA differs from corpus metadata")
        conn.backup(memory)
        index = inspect_fts(memory)
    return {
        "sqlite_byte_sha256": byte_sha(path),
        "schema_version": meta["schema_version"],
        "logical_sha256": logical,
        "counts": {table: len(rows) for table, rows in records.items()},
        "index": index,
    }


def audit_profiles(root, checkout, registry):
    observed = {}
    for name, source in CONVENTIONAL_SOURCES.items():
        profile = registry[name]
        source_identity = profile["source_snapshot"]
        require(
            (source_identity["zone"], source_identity["path"], source_identity["foundation_sha"])
            == (*source, FOUNDATION_SHA),
            f"unexpected source for {name}",
        )
        source_root = checkout if source[0] == "foundation" else root
        path = checked_file(source_root, source[1], expected_sha256=profile["fixture_byte_sha256"])
        if name == "F-STATUTES":
            seed = load_json(path)
            manifest = load_json(checked_file(
                path.parent, "seed_manifest.json", expected_sha256=profile["manifest_sha256"],
            ))
            rows = [(doc["code"], str(item["article_number"])) for doc in seed["documents"] for item in doc["articles"]]
            require(len(rows) == len(set(rows)), "duplicate statute keys")
            require(manifest["statutes_sha256"] == profile["fixture_byte_sha256"], "seed manifest bytes")
            details = {
                "counts": {"documents": len(seed["documents"]), "article_keys": len(rows)},
                "schema_version": seed["schema_version"],
                "logical_sha256": manifest["corpus_logical_sha256"],
                "sqlite_byte_sha256": None,
                "index": None,
            }
        else:
            reject_sidecars(path)
            checked_file(checkout, profile["builder"]["path"], expected_sha256=profile["builder"]["sha256"])
            details = read_corpus(path)
        for key, item in details.items():
            require(profile[key] == item, f"{name} differs in {key}")
        observed[name] = {"run_claim": run_claim(profile), "readback_status": "PASS"}
    return observed


def reject_sidecars(path):
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = path.with_name(path.name + suffix)
        require(not sidecar.exists() and not sidecar.is_symlink(), "unexpected SQLite sidecar")


def audit_archived_law180_logs(root, registry, receipt):
    info = registry["law180_regression"]
    evidence = {}
    for mode, expected_exit in (("default", 1), ("historical", 0)):
        profile = info[mode]
        matches = [
            call for call in receipt["commands"]
            if call.get("profile_mode") == profile["profile_mode"]
        ]
        require(len(matches) == 1, f"missing archived {mode} result")
        call = matches[0]
        require(call["exit"] == profile["exit"] == expected_exit, f"unexpected archived {mode} exit")
        require(call["log_sha256"] == profile["log_sha256"], f"unexpected archived {mode} log SHA")
        checked_file(root, call["log"], expected_sha256=call["log_sha256"])
        evidence[mode] = {
            "exit": expected_exit, "log": call["log"], "log_sha256": call["log_sha256"],
        }
    return {"node": info["node"], "run_owner": "03", "archive_verified": evidence}


def audit_mock_dense(db, index_dir, logical):
    import numpy as np

    from VietLawAssist_Cloud_V2.rag.dense_index import DenseIndex
    from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
    from VietLawAssist_Cloud_V2.tests.conftest import MockBgeM3Encoder

    with CorpusStore(db) as store:
        DenseIndex.build_from_store(store, MockBgeM3Encoder(), index_dir)
    with closing(open_readonly(db)) as conn:
        articles = conn.execute("SELECT id, is_active FROM articles ORDER BY id").fetchall()
        textbooks = conn.execute("SELECT chunk_id FROM textbook_chunks ORDER BY chunk_id").fetchall()
    ids = [article[0] for article in articles] + [chunk[0] for chunk in textbooks]
    types = ["article"] * len(articles) + ["textbook"] * len(textbooks)
    active = [bool(article[1]) for article in articles] + [True] * len(textbooks)
    meta_path = index_dir / DenseIndex.META_FILE
    vector_path = index_dir / DenseIndex.EMBEDDINGS_FILE
    metadata = load_json(meta_path)
    order_sha = validate_document_order(metadata, ids, types, active, logical)
    vectors = np.load(vector_path, allow_pickle=False)
    require(
        metadata["embedding_dim"] == 128 and vectors.shape == (len(ids), 128)
        and vectors.dtype == np.dtype("float32") and np.isfinite(vectors).all(),
        "invalid mock vector dtype, shape or values",
    )
    return {
        "mock_index_metadata_sha256": byte_sha(meta_path),
        "mock_index_vector_sha256": byte_sha(vector_path),
        "mock_index_order_sha256": order_sha,
        "mock_index_documents": len(ids),
        "mock_index_approved_for_serving": False,
    }


def replay_corpus_controls(root, checkout, registry, scratch):
    import shutil

    from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
    from VietLawAssist_Cloud_V2.tests.corpus_release import assert_law180_snapshot

    profiles = registry["profiles"]
    default_db = scratch / "default/vietlaw_v2.db"
    seed_dir = "VietLawAssist_Cloud_V2/data/canonical_2026"
    build_vietlaw_db(
        default_db,
        source_db_path=scratch / "no-source-fallback",
        schema_path=checked_file(checkout, "VietLawAssist_Cloud_V2/contracts/corpus_schema.sql"),
        canonical_statutes_path=checked_file(
            checkout, f"{seed_dir}/canonical_statutes_2026.json",
            expected_sha256=profiles["F-STATUTES"]["fixture_byte_sha256"],
        ),
        canonical_curriculum_path=checked_file(
            checkout, f"{seed_dir}/canonical_curriculum_2026.json",
            expected_sha256="045baefa097fcd732a22b678f9ea0f5adb9cd8c1add52215670dd68b5b3ecd19",
        ),
    )
    historical_db = scratch / "historical/vietlaw_v2.db"
    historical_db.parent.mkdir()
    historical_source = checked_file(
        root, "historical-law180.db",
        expected_sha256=profiles["LAW180-HIST"]["sqlite_byte_sha256"],
    )
    shutil.copyfile(historical_source, historical_db)
    catalog = {}
    for mode, db in (("default", default_db), ("historical", historical_db)):
        live = read_corpus(db)
        expected = registry["law180_regression"][mode]
        require(live["logical_sha256"] == expected["logical_sha256"], f"{mode} logical SHA")
        historical_match = live["logical_sha256"] == profiles["LAW180-HIST"]["logical_sha256"]
        require(historical_match == (mode == "historical"), "unexpected LAW180 logical identity")
        if historical_match:
            require(live["sqlite_byte_sha256"] == expected["sqlite_byte_sha256"], "LAW180 byte SHA")
            require(len(assert_law180_snapshot(db, allow_verified_d12=True)) == 335, "LAW180 snapshot counts")
        dense = audit_mock_dense(db, db.parent / "indices", live["logical_sha256"])
        for key, observed in dense.items():
            require(observed == expected[key], f"{mode} {key} differs")
        catalog[mode] = {
            "sqlite_byte_sha256": live["sqlite_byte_sha256"],
            "logical_sha256": live["logical_sha256"],
            "counts": live["counts"],
            "law180_profile_match": historical_match,
            "mock_dense": dense,
        }
    return catalog


def validate_baseline_lock(lock, p18_profile):
    foundation = lock["foundation"]
    require(
        foundation["sha"] == FOUNDATION_SHA and foundation["account_schema"] == 2,
        "P18 compatibility requires the foundation Git and schema pin",
    )
    p18 = lock["p18"]
    require(
        (p18["git_sha"], p18["account_schema"], p18["files_verified"], p18["bundle_sha256"])
        == (P18_GIT_SHA, 1, 309, P18_PACKAGE_SHA256),
        "P18 package or schema pin differs",
    )
    corpus = p18["corpus"]
    fixture_sha = p18_profile["fixture_byte_sha256"]
    require(
        corpus["path"] == "civil.db"
        and p18["files"].get("civil.db") == fixture_sha == corpus["sha256"]
        and corpus["articles"] == p18_profile["counts"]["articles"]
        and corpus["clauses"] == p18_profile["counts"]["article_clauses"],
        "P18 corpus does not match the verified package and registry",
    )
    return {
        "git_sha": p18["git_sha"],
        "bundle_sha256": p18["bundle_sha256"],
        "files_verified": p18["files_verified"],
        "account_schema": p18["account_schema"],
        "fixture_byte_sha256": fixture_sha,
    }


def publish_report(path, result):
    pending = path.with_name(f"{path.name}.pending")
    with pending.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.link(pending, path)
    finally:
        pending.unlink()


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--output", default="compatibility.json", help="new JSON filename inside the attempt")
    parser.add_argument("--attempt", default="001")
    parser.add_argument("--baseline-lock-sha256", help="P0.1 baseline-lock digest from its evidence receipt")
    args = parser.parse_args(argv)
    require(bool(re.fullmatch(r"[0-9]{3}", args.attempt)), "invalid E03 attempt")
    require(bool(re.fullmatch(r"[a-z][a-z0-9-]*\.json", args.output)), "invalid output filename")
    root = args.root.absolute()
    out = root / AUDIT_DIR / args.attempt
    require_no_links(out)
    checkout = Path(__file__).resolve().parents[3]
    ref = subprocess.run(
        ["git", "merge-base", "--is-ancestor", FOUNDATION_SHA, "HEAD"],
        cwd=checkout, check=False,
    )
    require(ref.returncode == 0, "checkout does not descend from foundation")
    subprocess.run(
        ["git", "diff", "--quiet", FOUNDATION_SHA, "--",
         "VietLawAssist_Cloud_V2/contracts/corpus_schema.sql",
         "VietLawAssist_Cloud_V2/data/build_databases.py",
         "VietLawAssist_Cloud_V2/data/text_norm.py",
         "VietLawAssist_Cloud_V2/rag/dense_index.py",
         "VietLawAssist_Cloud_V2/rag/fts_search.py",
         "VietLawAssist_Cloud_V2/tests/conftest.py",
         "VietLawAssist_Cloud_V2/tests/corpus_release.py",
         "VietLawAssist_Cloud_V2/data/canonical_2026"],
        cwd=checkout, check=True,
    )
    registry, registry_sha, receipt = load_verified_registry(root)
    profiles = audit_profiles(root, checkout, registry["profiles"])
    baseline_binding = None
    if args.baseline_lock_sha256 is not None:
        require(is_hex(args.baseline_lock_sha256), "invalid P0.1 baseline lock SHA-256")
        baseline = checked_file(root, P01_BASELINE_LOCK_PATH, expected_sha256=args.baseline_lock_sha256)
        baseline_binding = {
            **validate_baseline_lock(load_json(baseline), registry["profiles"]["P18"]),
            "path": P01_BASELINE_LOCK_PATH,
            "sha256": args.baseline_lock_sha256,
        }
    archive = audit_archived_law180_logs(root, registry, receipt)
    with TemporaryDirectory(dir=out, prefix="corpus-control-") as directory:
        replay = replay_corpus_controls(root, checkout, registry, Path(directory))
    result = {
        "status": "CORPUS_COMPATIBILITY_VERIFIED",
        "p0_3_receipt_sha256": P03_SHA256,
        "registry_sha256": registry_sha,
        "foundation_sha": FOUNDATION_SHA,
        "profiles": profiles,
        "p0_1_baseline_lock": baseline_binding,
        "law180": {
            "04_corpus_only_replay": replay,
            "03_catalog_node_archive": archive,
        },
        "sqlite_version": sqlite3.sqlite_version,
        "limitations": [
            "All four profiles remain audit-only. No temporal or serving coverage is certified.",
            "The default SQLite byte hash includes a build timestamp. Compare logical hashes.",
            "Catalog node archive carries 03 custody. The 04 replay excludes its holdout assertions.",
            "Worker runtime remains outside this CPU audit.",
        ],
    }
    publish_report(out / args.output, result)
    print(out / args.output)


if __name__ == "__main__":
    main()
