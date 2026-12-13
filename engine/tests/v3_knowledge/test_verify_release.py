"""Package validation exercises. Fake marker bytes exist only under pytest tmp."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from copy import deepcopy

import pytest

from research.v3.knowledge.recovery import PLAN, BASE, digest
from research.v3.knowledge.verify_release import (
    check_schema, contract, inspect_envelope, read_rows, check_database, verify,
)


def save(path, data):
    path.write_bytes((json.dumps(data, ensure_ascii=False) + "\n").encode())


def fake(db_path):
    with sqlite3.connect(db_path) as db:
        db.execute("create table source(id text primary key)")
        db.execute("insert into source values('probe')")
        db.execute("create virtual table articles using fts5(text)")
        db.execute("insert into articles values('Tình huống tổng hợp')")
    db.close()


def bundle(temp):
    folder = temp / "dev" / "dev_011"
    folder.mkdir(parents=True)
    rule = contract()
    files = rule["payload_by_version"]["DEV"]
    for name in files:
        file = folder / name
        if name.endswith("sqlite"):
            fake(file)
        elif name == "SCHEMA.json":
            save(file, rule["schemas"]["row"])
        else:
            save(file, {"probe": True})
    now = "2026-12-13T10:10:00Z"
    corpus = (digest(folder / "legal.sqlite") + "\n" + digest(folder / "academic.sqlite") + "\n")
    index = [dict(path=k, kind=files[k], sha256=digest(folder / k),
                  bytes=(folder / k).stat().st_size) for k in sorted(files)]
    counts = {"development": 80, "load": 1}
    m = dict(contract="3.0-plan.2", release_id=folder.name, version="DEV", parent_digest=None,
             created_at=now, foundation_sha=BASE, plan_manifest_sha256=PLAN, code_sha="2"*40,
             as_of="2026-12-13", files=index, counts=counts, dev_digest=None, index_sha256=None,
             commitment_scope="family_registry", benchmark_commitment="4"*64,
             corpus_sha256=hashlib.sha256(corpus.encode()).hexdigest(),
             fixture_sha256=digest(folder / "load.jsonl"), split_sha256=digest(folder / "split.json"),
             rights_sha256=digest(folder / "RIGHTS-REPORT.json"),
             quality_sha256=digest(folder / "QUALITY-REPORT.json"), reviewers=["A", "B"])
    save(folder / "MANIFEST.json", m)
    listing = "".join(f"{digest(f)}  {f.name}\n" for f in sorted(folder.iterdir(), key=lambda p: p.name))
    (folder / "SHA256SUMS.txt").write_bytes(listing.encode())
    modes = rule["schemas"]["ready"]["properties"]["mode_counts"]["required"]
    ready = dict(contract=m["contract"], release_id=folder.name, version="DEV", timestamp=now,
                 status="READY_FOR_PILOT", permitted_uses=["evaluate_dev"], limitations=["test"],
                 manifest_sha256=digest(folder / "MANIFEST.json"), plan_manifest_sha256=PLAN,
                 sha256sums_sha256=digest(folder / "SHA256SUMS.txt"), counts=counts,
                 sources=["fixture"], mode_counts={k: 10 for k in modes}, rights_sha256=m["rights_sha256"])
    save(folder / "READY.json", ready)
    return folder, m, ready


def test_fake_envelope_is_not_authority(tmp_path):
    folder, manifest, _ = bundle(tmp_path)
    assert inspect_envelope(folder).manifest == manifest
    with pytest.raises(ValueError):
        verify(folder)
    (folder / "load.jsonl").write_bytes(b"new\n")
    with pytest.raises(ValueError):
        inspect_envelope(folder)


@pytest.mark.parametrize("change", ["extra", "case", "hardlink", "sums", "wrong-dev", "future",
                                    "counts", "bad-date", "rev", "time"])
def test_hash_and_envelope_constraints(tmp_path, change):
    folder, manifest, marker = bundle(tmp_path)
    if change == "extra":
        (folder / "unknown.txt").write_bytes(b"?")
    elif change == "case":
        old = folder / "development.jsonl"
        old.rename(folder / "moved")
        (folder / "moved").rename(folder / "Development.jsonl")
    elif change == "hardlink":
        os.link(folder / "qrels.jsonl", tmp_path / "alias")
    elif change == "sums":
        path = folder / "SHA256SUMS.txt"
        path.write_bytes(path.read_bytes().replace(b"  ", b" "))
        marker["sha256sums_sha256"] = digest(path)
    elif change == "wrong-dev":
        marker["permitted_uses"] = ["pilot"]
    elif change == "counts":
        marker["counts"]["development"] = 81
    elif change == "rev":
        marker["plan_manifest_sha256"] = "a"*64
    elif change == "future":
        marker["timestamp"] = "2026-11-12T00:00:00Z"
    elif change == "bad-date":
        marker["timestamp"] = "2026-12-32T00:00:00Z"
    elif change == "time":
        marker["timestamp"] = "2026-12-13T14:00:00+07:00"
    save(folder / "READY.json", marker)
    with pytest.raises(ValueError):
        inspect_envelope(folder)


@pytest.mark.parametrize("blob", [b"{}\r\n", b'{"key":1,"key":1}\n', b"{}\n\n", b"[]\n",
                                  b'{"x":NaN}\n', b"\xef\xbb\xbf{}\n", b'{"x":1e999}\n'])
def test_strict_rows(tmp_path, blob):
    path = tmp_path / "probe.jsonl"
    path.write_bytes(blob)
    with pytest.raises(ValueError):
        read_rows(path)


def test_sqlite_index_and_reference(tmp_path):
    path = tmp_path / "db"
    fake(path)
    check_database(path)
    with sqlite3.connect(path) as db:
        db.execute("DELETE FROM articles_idx")
        db.execute("DELETE FROM articles_data WHERE id>10")
    db.close()
    with pytest.raises(ValueError):
        check_database(path)


def test_all_schemas_loaded(tmp_path):
    _, manifest, _ = bundle(tmp_path)
    check_schema("manifest", manifest)
    bad = deepcopy(manifest)
    bad["files"][0]["path"] = "../data"
    with pytest.raises(ValueError):
        check_schema("manifest", bad)
    for name in ("row", "event", "preference", "dev_ref", "manifest", "ready"):
        with pytest.raises(ValueError):
            check_schema(name, {})

@pytest.mark.parametrize("version,expected", [
    ("DEV", {"development": 1, "load": 1}), ("DPO", {"preferences": 1}),
    ("V1", {"train": 1, "validation": 1})])
def test_contract_version_specific_counts(tmp_path,version,expected):
    from research.v3.knowledge.verify_release import _read_payload, Envelope
    payload = contract()["payload_by_version"][version]
    for name, kind in payload.items():
        if name.endswith(".sqlite"):
            fake(tmp_path / name)
        elif name.endswith(".jsonl"):
            split = "train" if name == "preferences.jsonl" else kind
            save(tmp_path / name, dict(task="MODE",split=split,sources=[dict(source_id="S")]))
    modes = sum(expected.values()) - expected.get("load", 0)
    marker = dict(counts=expected, sources=["S"], mode_counts={"MODE":modes})
    for name in ("manifest", "ready"):
        conditions = contract()["schemas"][name]["allOf"]
        clause = next(c for c in conditions if c["if"]["properties"]["version"]["const"] == version)
        assert set(expected) == set(clause["then"]["properties"]["counts"]["required"])
    assert len(_read_payload(tmp_path,Envelope({"version":version},marker,"",""))) == modes
