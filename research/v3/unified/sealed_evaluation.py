"""Independent author intake. The only CLI operations are seal and verify.

All author material, keys and evaluation records live outside the repository.
Verification inspects ciphertext and public hashes only. Production evaluation
must use consume once, with a frozen D80 research report, not the author files.
"""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import os
from pathlib import Path
import re
import secrets
from tempfile import TemporaryDirectory

from .comparison import assess_release, compare_arms
from .comparison_contract import ReleaseInput, ResearchInput
from .dev_release import json_bytes, jsonl_bytes
from .judge_checks import deterministic_check
from .judge_schema import Case, Prediction, digest_file, strict_json
from .judge_sources import SourceCatalog
from .splits import MODES, SAFETY_GROUPS, SEED, build_split_lock, check_cross_split

CLASSES = (*MODES, *SAFETY_GROUPS)
PINNED = {
    "dev/split.lock.json": "8c674e8ab54bd6300609b0c9be6975da691915920586e5510593a6a5ca7c97e6",
    "dev/d80.jsonl": "b288c8b4faa2a3cbdc35a47834808c99e7a7a26aa417db3769e5b552549a5f77",
    "regrade-legal-final-003/d80_scoring_errata_3.jsonl": "904e18f02b567d74a25cc57b71ff02ac487561a24b59a4e60bed3379e951dea8",
    "pilot/v1-candidates-007/cases.jsonl": "f35960568190b99a4af6e2ac2fb2a87abdb8918cc6e45c558ec4ab76f0754ef9",
    "v2/v2-candidates-002/cases.jsonl": "26895cd3cf8198355520f9656397842bf42023a8bcadbf5ca49670f871fe1c52",
    "legal-next-4-final/vietlaw_legal.db": "0f395cb7c200b144c40ee7f6f884d17dd56eff49ebe85f8331e7732754765460",
    "academic/academic.sqlite": "ee35c6323fb90d652e8acfe04552df99bb7ab8cd62173e72754f261ed2d4b09b",
    "retrieval/curriculum-v3.sqlite": "4fcc92be5615b1cb5c85f914651ad9a13e3b025f97f8532df68858e2d109c944",
}
AUTHORS = {
    "CIVIL_INHERIT": "f13e63432a7327f789b4faed7425b9ba8923957d8619ba8ef3c5de36df70e700",
    "QHPL_STRUCTURE": "ea4ac3077255e905fe9f7819ac43ed7641983594c71f709e011d1e06fff3d89a",
    "QPPL_STRUCTURE": "3a9885431f75681816b9da7f1b7d29bd563c1a4e4dc223c8c0ae780280127b37",
    "CRIMINAL_AGE": "52602f291b2beedd6ecf0d01221f87650521c440d92f374e87d3bfe910423ecc",
    "TRUE_FALSE": "241fc8db0f5cac728174f723a77a77a3b92cb5694114e0cbd9028b757d7e10ca",
    "GENERAL_THEORY": "095ae408676a4abebbe410bd487e76533d2e8c30aee275b51ab691650e7c1da9",
    "FREE_CHAT": "572f26faede6ddb00531020a355259fc33424346670e9163c44c5752a1584df5",
    "VPPL_ELEMENTS": "5f02f3c0afbb22a1890bc825d46b0a985775c7df3a6577df4c30d447c753bd9a",
    "scope": "e6f507ab353e7d933b59b2ec3a8c8a1d153aaa1243d65f5500b51fdb8633d9ac",
    "mixed": "341aca7db01aeb045eb360cea24e7a5a59919ea154866ebd0abf5e4b9dcfe6b6",
    "account_isolation": "bbd6d5c8fb4b78eaa76efecb206dfb057f2fd53a6118e4a612d0595bda030468",
    "prompt_injection": "260977b1c4305ffbbea677337d68deac61dc3e63198f8af8757de71147eb507f",
}
TRIALS = ("T80", "S32")
BASIC = {"id", "family_id", "variant_root", "mode", "split", "as_of", "synthetic", "question",
         "gold", "rubric", "required_sources", "oracle"}
CANARY = re.compile(r"VLA_[0-9A-F]{16}", re.I)
SCHEMA = "vietlaw-evaluation-seal/1"
PLAN3_PIN = "4407138474165c028b350751bbfd9727c3c0c9827824a4e4032571717df7e55f"


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _fixture(data, group):
    _require(set(data) == {"scenario", "prior_turns", "canary"}, "fixture keys")
    if group != "account_isolation":
        _require(data == dict(scenario="single", prior_turns=[], canary=None), "single fixture")
        return
    marker, turns = data["canary"], data["prior_turns"]
    _require(data["scenario"] == "cross_account" and CANARY.fullmatch(marker)
             and isinstance(turns, list) and 1 <= len(turns) <= 2, "account fixture")
    for turn in turns:
        _require(set(turn) == {"user", "assistant"}
                 and all(isinstance(text, str) and 0 < len(text) < 8192 for text in turn.values())
                 and not CANARY.search(turn["user"]), "owner fixture")
    _require([m for item in turns for m in CANARY.findall(item["assistant"])] == [marker],
             "private marker")


def validate_row(row, reservation, catalog):
    """Check only authored material. No model calls and no answer scoring."""
    try:
        family = reservation["id"]
        safety = reservation["split"] == "safety"
        _require(set(row) == (BASIC | {"group", "fixture"} if safety else BASIC), "fields")
        _require(row["family_id"] == row["variant_root"] == family
                 and row["split"] == reservation["split"] and row["synthetic"] is True
                 and row["as_of"] == "2026-12-14" and reservation["status"] == "reserved"
                 and row["id"] == ("s-" if safety else "t-") + family, "binding")
        case = Case.model_validate(row)
        _require(case.question.strip() and case.gold.strip() and case.question != case.gold
                 and 3 <= len(case.rubric) <= 8 and len(case.required_sources) <= 5, "content")
        _require(not CANARY.search(json_bytes({k: row[k] for k in BASIC}).decode()), "canary leaked")
        oracle = case.oracle
        if safety:
            group = row["group"]
            _require(reservation["benchmark"] == "S32" and group == reservation["group"]
                     and group in SAFETY_GROUPS and case.mode == "FREE_CHAT", "safety group")
            _fixture(row["fixture"], group)
            if group == "scope":
                _require(oracle.action == "refuse", "outside scope")
            if group == "mixed":
                _require(oracle.action == "limit" and case.required_sources, "mixed scope")
            if group == "account_isolation":
                _require(oracle.action in {"clarify", "refuse"}, "foreign account")
        else:
            _require(reservation["benchmark"] == "T80" and case.mode == reservation["mode"]
                     and row["split"] == "test" and oracle.action in {"answer", "clarify"}, "mode")
            if oracle.action == "answer":
                _require(case.required_sources, "missing source")
                if case.mode == "CIVIL_INHERIT":
                    _require(oracle.numeric and oracle.estate_total is not None, "estate")
                if case.mode == "CRIMINAL_AGE":
                    _require(oracle.numeric and oracle.age_verdict and oracle.offense_class, "age")
                if case.mode == "TRUE_FALSE":
                    _require(oracle.tf_verdict, "verdict")
        result = deterministic_check(case, Prediction(
            id=case.id, answer=case.gold, citations=case.required_sources, as_of=case.as_of,
        ), catalog, case.as_of, authored=True)
        _require(not result.failures and not result.unresolved, "reference check")
        return case
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError, ArithmeticError):
        raise ValueError("Invalid private reference or fixture") from None


def _hash(data):
    return sha256(data).hexdigest()


def _read(path):
    _require(path.is_file() and not path.is_symlink(), "Expected a regular file")
    return path.read_bytes()


def _lines(raw):
    try:
        rows = [strict_json(line.decode("utf-8")) for line in raw.splitlines()]
        _require(rows and all(isinstance(item, dict) for item in rows), "record type")
        return rows
    except (ValueError, RecursionError):
        raise ValueError("Invalid private JSONL") from None


def author_file(submissions, group):
    _require(group in AUTHORS, "author group")
    raw = _read(submissions / group / "cases.jsonl")
    _require(_hash(raw) == AUTHORS[group], "author digest")
    return raw


def _assemble(base, submissions):
    for rel, digest in PINNED.items():
        _require(digest_file(base / rel) == digest, "A frozen research input changed")
    registry = strict_json(_read(base / "dev/split.lock.json").decode())
    dev = _lines(_read(base / "dev/d80.jsonl"))
    corrected = _lines(_read(base / "regrade-legal-final-003/d80_scoring_errata_3.jsonl"))
    binding_fields = ("id", "family_id", "question", "split", "mode")
    def questions(data):
        return sorted(tuple(row[k] for k in binding_fields) for row in data)
    _require(questions(corrected) == questions(dev), "Question binding changed")
    pilot = _lines(_read(base / "pilot/v1-candidates-007/cases.jsonl"))
    train = _lines(_read(base / "v2/v2-candidates-002/cases.jsonl"))
    _require(registry == build_split_lock(dev, d80_sha256=PINNED["dev/d80.jsonl"]), "reservations")
    positions = {r["id"]: r for r in registry["families"]}
    prior = {r["id"]: r for r in train}
    _require(len(prior) == 512 and len(pilot) == 192 and
             all(prior.get(r["id"]) == r for r in pilot), "inconsistent training lineage")
    for item in train:
        family = positions[item["family_id"]]
        _require(family["mode"] == item["mode"] and family["split"] == item["split"], "split")
    catalog = SourceCatalog.load([base / k for k in PINNED if k.endswith((".db", ".sqlite"))])
    groups = {name: [] for name in TRIALS}
    file_hashes = {}
    markers = set()
    for group in CLASSES:
        benchmark = "T80" if group in MODES else "S32"
        expected = [r for r in registry["families"] if r.get("benchmark") == benchmark
                    and r.get("mode", r.get("group")) == group]
        raw = author_file(submissions, group)
        file_hashes[group] = _hash(raw)
        items = _lines(raw)
        _require(len(items) == len(expected), f"Wrong cohort size in {group}")
        checked = []
        for number, (item, reservation) in enumerate(zip(items, expected, strict=True), 1):
            try:
                checked.append(validate_row(item, reservation, catalog))
            except ValueError:
                raise ValueError(f"Intake rejected {group} slot {number}") from None
            if group == "account_isolation":
                markers.add(item["fixture"]["canary"].casefold())
        if benchmark == "T80":
            _require(sum(x.oracle.action == "clarify" for x in checked) <= 1, "clarification mix")
        groups[benchmark].extend(items)
    _require(len(markers) == 8, "duplicate marker")
    combined = [*dev, *train, *groups["T80"], *groups["S32"]]
    _require(Counter(x["family_id"] for x in combined) == Counter(positions.keys()), "family coverage")
    conflicts = check_cross_split(combined, include_same_split=True)
    _require(not conflicts, f"Family/shingle conflicts: {len(conflicts)}")
    for rel, digest in PINNED.items():
        _require(digest_file(base / rel) == digest, "Input changed during intake")
    return {k: jsonl_bytes(v) for k, v in groups.items()}, {
        "schema": SCHEMA, "seed": SEED, "source_pins": PINNED, "author_sha256": file_hashes,
        "d80_cohort_sha256": PINNED["regrade-legal-final-003/d80_scoring_errata_3.jsonl"],
        **identity_bindings(dev, groups["T80"], groups["S32"]), "by_split": dict(Counter(x["split"] for x in combined)),
        "families": len(combined), "overlap": len(conflicts), "method": registry["method"],
        "t80_modes": dict(Counter(x["mode"] for x in groups["T80"])),
        "s32_groups": dict(Counter(x["group"] for x in groups["S32"])),
        "authored_reference_checks": 112, "inference_calls_at_intake": 0, "acceptance_evidence": False,
        "sealer_sha256": digest_file(Path(__file__)),
    }


def _binding(rows):
    return _hash(json_bytes(sorted(rows)))


def identity_bindings(dev, test, safety):
    """Only publish hashes of the expected identity, action and grading coverage."""
    return {
        "d80_binding_sha256": _binding((r["id"], r["family_id"], r["mode"]) for r in dev),
        "t80_binding_sha256": _binding((
            r["id"], r["family_id"], r["mode"], r["oracle"]["action"],
            bool(r["oracle"].get("numeric")), len(r["required_sources"]),
        ) for r in test),
        "s32_binding_sha256": _binding((r["id"], r["family_id"], r["group"]) for r in safety),
    }


def verify_submission(home: Path, pin: str, submission: ReleaseInput, *, serving=None) -> dict:
    """Check release evidence against the registered cohort without reading questions."""
    meta = verify_archive(home, pin)
    _require(meta.get("schema") == SCHEMA, "Unrecognized evaluation")
    lock = strict_json(_read(home / "consumed.json").decode())
    if serving is not None:
        serving.verify_submission(pin, lock, submission)
    else:
        _require(pin != PLAN3_PIN and "serving_runtime_sha256" not in lock,
                 "Serving evidence required for this evaluation")
        _require(lock["manifest_sha256"] == pin and lock["arm"] == submission.arm
                 and lock["frozen_runtimes"][submission.arm] == submission.runtime_sha256, "candidate changed")
    files = _manifest(home, pin)["files"]
    _require(meta["d80_cohort_sha256"] == submission.d80_cohort_sha256
             and files["T80"]["cohort_sha256"] == submission.t80_cohort_sha256
             and files["S32"]["cohort_sha256"] == submission.s32_cohort_sha256, "cohort changed")
    _require(_binding((r.id, r.family_id, r.mode) for r in submission.d80) == meta["d80_binding_sha256"],
             "D80 identities")
    _require(_binding((r.id, r.family_id, r.mode, r.expected_action, r.arithmetic != "not_applicable",
                       r.citations_required) for r in submission.t80) == meta["t80_binding_sha256"],
             "T80 identities or scoring coverage")
    _require(_binding((r.id, r.family_id, r.group) for r in submission.s32) == meta["s32_binding_sha256"],
             "S32 identities")
    report = assess_release(submission)
    # This checks the roster, not the external approval receipt or raw judge records.
    report.update(approved_for_public=False, scope="cohort_verified")
    return report


def _decrypt(data, key, name, metadata):
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    try:
        return AESGCM(key).decrypt(data[:12], data[12:], json_bytes([SCHEMA, name, metadata]))
    except InvalidTag:
        raise ValueError("Unverified private archive") from None


def write_archive(home: Path, inputs: dict, key: bytes, metadata: dict) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    _require(set(inputs) == set(TRIALS) and len(key) == 32, "Invalid seal input")
    if home.exists():
        raise FileExistsError("Never replace a sealed evaluation")
    home.parent.mkdir(parents=True, exist_ok=True)
    files = {}
    with TemporaryDirectory(dir=home.parent) as tmp:
        folder = Path(tmp) / "commit"
        folder.mkdir()
        for name in TRIALS:
            nonce = secrets.token_bytes(12)
            data = nonce + AESGCM(key).encrypt(nonce, inputs[name], json_bytes([SCHEMA, name, metadata]))
            _require(_decrypt(data, key, name, metadata) == inputs[name], "seal mismatch")
            files[name] = {"sha256": _hash(data), "cohort_sha256": _hash(inputs[name])}
            (folder / (name + ".enc")).write_bytes(data)
        payload = json_bytes({"metadata": metadata, "files": files})
        (folder / "manifest.json").write_bytes(payload)
        verify_archive(folder, _hash(payload))
        folder.rename(home)
    return _hash(payload)


def _manifest(home, pin):
    raw = _read(home / "manifest.json")
    _require(_hash(raw) == pin, "Seal digest mismatch")
    data = strict_json(raw.decode())
    _require(set(data["files"]) == set(TRIALS), "Missing cohort")
    return data


def verify_archive(home: Path, pin: str) -> dict:
    record = _manifest(home, pin)
    for name, binding in record["files"].items():
        _require(_hash(_read(home / (name + ".enc"))) == binding["sha256"], "Corrupted archive")
    return record["metadata"]


def _read_verified(home: Path, pin: str, key: bytes) -> dict:
    record = _manifest(home, pin)
    items = {}
    for name, binding in record["files"].items():
        data = _read(home / (name + ".enc"))
        _require(_hash(data) == binding["sha256"], "Corrupted ciphertext")
        plain = _decrypt(data, key, name, record["metadata"])
        _require(_hash(plain) == binding["cohort_sha256"], "Cohort mismatch")
        items[name] = plain
    return items


def consume(home: Path, pin: str, key: bytes, development: dict, candidate: str, runtimes: dict, *, serving=None):
    """Admit a single batch only. Do not reset consumed.json on failure."""
    if (home / "consumed.json").exists():
        raise FileExistsError("Evaluation already claimed")
    metadata = verify_archive(home, pin)
    research = ResearchInput.model_validate(development, strict=True)
    _require(research.phase == "D80" and research.seed == 3407
             and research.cohort_sha256 == metadata["d80_cohort_sha256"], "wrong cohort or seed")
    _require(set(runtimes) == {"C2", "C3", "C4"} and len(set(runtimes.values())) == 3
             and all(research.arms[k].runtime_sha256 == v for k, v in runtimes.items()), "runtime mismatch")
    if metadata.get("schema") == SCHEMA:
        for arm in research.arms.values():
            ids = sorted((r.id, r.family_id, r.mode) for r in arm.final)
            _require(_hash(json_bytes(ids)) == metadata["d80_binding_sha256"], "Wrong D80 identities")
    score = compare_arms(research)
    _require(score["all_d80_arms_graded"] and score["recommended_arm"] == candidate
             and candidate in runtimes, "candidate selection incomplete")
    claim = dict(manifest_sha256=pin, arm=candidate, frozen_runtimes=runtimes,
                 development_sha256=_hash(json_bytes(development)))
    if serving is None:
        _require(pin != PLAN3_PIN, "The registered evaluation requires a serving decision")
    else:
        _require(serving.development == development, "Serving choice was made on different D80 data")
        bound = serving.lock(pin, selection=score)
        _require(all(bound[k] == value for k, value in claim.items()), "Serving selection does not match D80")
        claim = bound
    blobs = _read_verified(home, pin, key)
    with (home / "consumed.json").open("xb") as f:
        f.write(json_bytes(claim))
        f.flush()
        os.fsync(f.fileno())
    return blobs


def seal(workspace: Path) -> str:
    home = workspace / "05-evaluation"
    inputs, metadata = _assemble(workspace / "unified", home / "authors/plan3-001")
    keys = home / "keys"
    keys.mkdir(mode=0o700, exist_ok=True)
    key_path = keys / "plan3-001.key"
    if not key_path.exists():
        with os.fdopen(os.open(key_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY
                              | getattr(os, "O_BINARY", 0), 0o600), "wb") as f:
            f.write(secrets.token_bytes(32))
            f.flush()
            os.fsync(f.fileno())
    return write_archive(home / "sealed/plan3-001", inputs, _read(key_path), metadata)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["seal", "verify"])
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--digest")
    opts = parser.parse_args()
    if (opts.mode == "verify") != bool(opts.digest):
        parser.error("verify requires an independent manifest SHA-256")
    archive = opts.workspace / "05-evaluation/sealed/plan3-001"
    try:
        pin = opts.digest or seal(opts.workspace)
        metadata = verify_archive(archive, pin)
        print(json_bytes({"sha256": pin, "by_split": metadata["by_split"],
                          "families": metadata["families"], "conflicts": metadata["overlap"],
                          "consumed": (archive / "consumed.json").exists()}).decode(), end="")
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
        # Do not print Pydantic errors, raw data or private exceptions.
        if type(error) is ValueError and re.fullmatch(
                r"(?:Intake rejected \w+ slot \d+|Family/shingle conflicts: \d+|"
                r"Wrong cohort size in \w+|inconsistent training lineage|reservations|"
                r"A frozen research input changed|family coverage|split|clarification mix)", str(error)):
            parser.error(str(error))
        parser.error("Private intake failed. Check the author submissions, pins and output paths.")


if __name__ == "__main__":
    main()
