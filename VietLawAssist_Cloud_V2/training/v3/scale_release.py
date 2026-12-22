"""Token-only handoff for the paired 448/1000 study.

The reviewer and the isolated overlap check sign off on the SAME inventory.
The coordinator authenticates the review receipts and the allowed cloud scope
outside this module. A digest supplied by the data author is not an approval.
Token sequences remain sensitive, even with the raw texts omitted.
"""
from dataclasses import asdict
from hashlib import sha256
import gzip
from io import BytesIO
import json
import math
import zlib

from . import qlora as q, scale_study as scale
from .checkpoint import _assert_safe_directory, _is_digest, _read_file, canonical_json
from .inputs import InputPairs, _valid_id
from .kaggle_release import MAX_RELEASE_BYTES, _decode_row, _normalized_model


def inventory(study, metadata, *, tokenizer_pin, system):
    """Bind each answer, rubric, source group and tokenized prompt to its review."""
    config = scale.pair_config(study, 1000)
    if not (_is_digest(tokenizer_pin) and isinstance(system, str) and system.strip()
            and isinstance(metadata, dict) and metadata.keys() == {r.row_id for r in study.pairs.rows}):
        raise ValueError("missing tokenizer, system or row metadata")
    rows, groups = {}, {}
    for row in study.pairs.rows:
        m = metadata[row.row_id]
        if (not isinstance(m, dict) or m.keys() != {"source_group", "history_turns", "qa_sha256", "rubric_sha256"}
                or not all(_valid_id(k) for k in (row.row_id, row.family, m["source_group"]))
                or not _is_digest(m["qa_sha256"]) or not _is_digest(m["rubric_sha256"])
                or type(m["history_turns"]) is not int or m["history_turns"] < 0 or m["history_turns"] % 2):
            raise ValueError(f"invalid review metadata for {row.row_id}")
        group = m["source_group"].casefold()
        if groups.setdefault(group, row.split) != row.split:
            raise ValueError("source group shared between training and validation")
        rows[row.row_id] = {**m, "split": row.split, "family": row.family, "task": row.task,
                            "pair_sha256": q.digest(asdict(row))}
    return {
        "format": "nested-v1", "study_sha256": config["study_sha256"],
        "tokenizer_sha256": tokenizer_pin, "system_sha256": sha256(system.encode()).hexdigest(),
        "rows": rows,
    }


def _verify_reviews(manifest, reviews, clearance):
    if (not isinstance(clearance, dict) or clearance.get("inventory_sha256") != q.digest(manifest)
            or clearance.get("covered_reference_counts") != {"T80": 80, "S32": 32, "complex100": 100}
            or clearance.get("candidate_quarantine_ids") != []
            or not all(clearance.get(k) is True for k in (
                "source_groups_verified", "same_family_semantic_review_complete", "train_allowed"))
            or not all(_is_digest(clearance.get(k)) for k in (
                "custodian_receipt_sha256", "materials_review_sha256", "open_overlap_sha256"))):
        raise ValueError("missing or mismatched clearance for the frozen inventory")
    rows = manifest["rows"]
    pending = set(rows)
    checked = 0
    receipts = set()
    target = _normalized_model(q.MODEL.split("/")[-1].removesuffix("-Instruct"))
    if not isinstance(reviews, list) or len(reviews) != len(rows):
        raise ValueError("incomplete review coverage")
    for proof in reviews:
        if not isinstance(proof, dict) or not _valid_id(proof.get("id")) or proof["id"] not in pending:
            raise ValueError("unexpected or duplicate review")
        key = proof["id"]
        pending.remove(key)
        judge = proof.get("judge_model")
        if (proof.get("row_sha256") != q.digest(rows[key]) or not _is_digest(proof.get("review_sha256"))
                or proof.get("deterministic_pass") is not True or proof.get("judge_pass") is not True
                or proof.get("status") not in ("auto_verified", "spot_checked")
                or not isinstance(judge, str) or not _normalized_model(judge) or target in _normalized_model(judge)
                or (rows[key]["history_turns"] and proof.get("conversation_verified") is not True)):
            raise ValueError(f"unverified or stale review for {key}")
        if proof["review_sha256"] in receipts:
            raise ValueError("review receipt reused across rows")
        receipts.add(proof["review_sha256"])
        checked += proof["status"] == "spot_checked"
    if pending or checked < math.ceil(.15 * len(rows)):
        raise ValueError("insufficient spot checks")


def freeze(path, study, metadata, *, tokenizer_pin, system, reviews, clearance, expected_pin, authorize):
    """Write only after local validation and a fresh authorization for this exact set."""
    manifest = inventory(study, metadata, tokenizer_pin=tokenizer_pin, system=system)
    _verify_reviews(manifest, reviews, clearance)
    approval = q.digest([manifest, reviews, clearance])
    if expected_pin != approval:
        raise ValueError("unregistered release")
    payload = {
        "format": manifest["format"], "approval": approval, "study_sha256": manifest["study_sha256"],
        "revision": q.REVISION, "recipe": asdict(study.recipe), "eos_id": study.eos_id,
        "nested": study.nested, "extra": study.extra, "rows": [asdict(row) for row in study.pairs.rows],
    }
    serialized = canonical_json(payload)
    if len(serialized) > MAX_RELEASE_BYTES:
        raise ValueError("scale release size limit")
    data = gzip.compress(serialized, compresslevel=6, mtime=0)
    if len(data) > MAX_RELEASE_BYTES:
        raise ValueError("compressed scale release size limit")
    _assert_safe_directory(path.parent)
    if not callable(authorize) or authorize(approval) is not True:
        raise ValueError("live release authorization required")
    with path.open("xb") as stream:
        stream.write(data)
    return sha256(data).hexdigest()


def load(path, expected_sha256, expected_pin):
    """Recompute both schedules on the receiving host. Training still requires a live lease."""
    if path.stat().st_size > MAX_RELEASE_BYTES:
        raise ValueError("compressed scale release size limit")
    data = _read_file(path)
    if (not _is_digest(expected_pin) or len(data) > MAX_RELEASE_BYTES
            or sha256(data).hexdigest() != expected_sha256):
        raise ValueError("scale release digest mismatch")
    try:
        with gzip.GzipFile(fileobj=BytesIO(data)) as stream:
            raw = stream.read(MAX_RELEASE_BYTES + 1)
        if len(raw) > MAX_RELEASE_BYTES:
            raise ValueError("scale release size limit")
        obj = json.loads(raw)
        if (obj.keys() != {"format", "approval", "study_sha256", "revision", "recipe", "eos_id",
                           "nested", "extra", "rows"}
                or obj["format"] != "nested-v1" or obj["revision"] != q.REVISION
                or obj["approval"] != expected_pin or canonical_json(obj) != raw):
            raise ValueError("scale release header mismatch")
        rows = tuple(map(_decode_row, obj["rows"]))
        if canonical_json([asdict(row) for row in rows]) != canonical_json(obj["rows"]):
            raise ValueError("unexpected row fields")
        study = scale.Study(InputPairs(rows, ()), tuple(obj["nested"]), tuple(obj["extra"]),
                            q.Recipe(**obj["recipe"]), obj["eos_id"])
        if scale.pair_config(study, 1000)["study_sha256"] != obj["study_sha256"]:
            raise ValueError("scale study input or schedule drift")
    except (OSError, EOFError, TypeError, AttributeError, KeyError, IndexError, zlib.error) as exc:
        raise ValueError("invalid scale release structure") from exc
    return study
