"""Reconstruct D80 selection, one-shot scores, and load results without decrypting any holdout."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from . import dev_matrix as matrix, sealed_evaluation as seal
from .comparison_contract import ArmScores, ReleaseInput, SafetyGrade
from .dev_matrix import digest, require
from .dev_release import json_bytes
from .serving_gate import ServingDecision, compare_variants


def read_doc(path, pin):
    return matrix.object_at(path.parent, path.name, pin)


def check_pairs(reference, rows):
    """Compare the request before model generation, allowing different repair counts."""
    keys = ("id", "family_id", "mode", "question_sha256", "context_sha256",
            "solver_result_sha256", "model_eligible")
    ids = [r["request_id"] for r in rows]
    require(len(reference) == len(rows) == len(set(ids)) == 80
            and set(reference) == {r["id"] for r in rows}
            and not set(ids).intersection(r["request_id"] for r in reference.values()),
            "Independent service and research requests are required")
    for row in rows:
        source = reference[row["id"]]
        require(all(row[k] == source[k] for k in keys)
                and type(row["model_eligible"]) is bool
                and row["model_eligible"] is (row["model_attempts"] > 0)
                and source["model_eligible"] is (source["model_attempts"] > 0),
                "D80 service scope, evidence or solver mismatch")


def _grade_service(folder, grading, doc, rows, cases, judge):
    from .dev_assemble import copy_stage

    stages, evidence = {}, {}
    with TemporaryDirectory() as temporary:
        for stage in matrix.STAGES:
            expected = {r["id"] for r in rows if stage == "final" or r[stage]}
            if not expected:
                require(not (grading / stage).exists(), "Grades for a missing stage")
                stages[stage] = []
                continue
            name = stage + ".predictions.jsonl"
            pins = copy_stage(folder / name, grading / stage, Path(temporary), stage)
            require(pins["predictions"] == doc["files"][name], "Changed AWQ predictions")
            stages[stage], _, _ = matrix._stage(Path(temporary), stage, pins, expected, cases,
                                               doc["cohort_sha256"], judge, doc["model_revision"])
            evidence[stage] = pins
    require(stages["draft"], "Serving run contained no observed drafts")
    return ArmScores(runtime_sha256=doc["runtime_sha256"], **stages), evidence


def prepare(config):
    """Rebuild a base-AWQ candidate from six live arms plus its own scored D80 run."""
    from . import dev_collect, serve_collect, stage_binding

    home = Path(config["home"])
    root = Path(config["matrix"])
    manifest = config["manifest_sha256"]
    runtime = config["runtime_sha256"]
    matrix_pin = config["matrix_sha256"]
    archive = home / "05-evaluation/sealed/plan3-001"
    meta = seal.verify_archive(archive, seal.PLAN3_PIN)
    development, report = matrix.assemble(root, matrix_pin)
    require(report["seed"] == 3407 and report["dispatch_sha256"] == dev_collect.DISPATCH
            and report["cohort_sha256"] == meta["d80_cohort_sha256"] == dev_collect.SCORING,
            "Unexpected development data")
    candidate = report["recommended_arm"]
    require(candidate == "C2" and report["runtimes"][candidate]["precision"] == "bf16",
            "This Portal binding can only serve a selected C2 baseline, never substitute for a winning adapter")
    binding, _ = stage_binding.verify(
        Path(config["runtime_binding"]), runtime, package=Path(config["package"]), manifest_sha256=manifest,
        lock=Path(config["lock"]), lock_sha256=config["lock_sha256"], requirements=Path(config["requirements"]),
        retention=Path(config["retention"]), retention_sha256=config["retention_sha256"])
    require(binding["arm"] == candidate and binding["precision"] == "awq", "Unexpected serving precision")
    artifacts = report["source_artifacts"]
    for arm in matrix.ARMS[1:]:
        provenance = matrix.object_at(root / arm, "provenance.json", artifacts[arm]["provenance"])
        require(provenance["package_sha256"] == manifest and provenance["worktree_dirty"] is False,
                "All variants must come from the frozen package and a clean checkout")
    folder = Path(config["collection"])
    collection_pin = config["collection_sha256"]
    doc, rows = serve_collect.verify_collection(folder, collection_pin, home=home,
                                               runtime_sha256=runtime, manifest_sha256=manifest)
    require(doc["p18"] == {k: v for k, v in artifacts["P18"].items() if k != "final"},
            "The service was not measured against the same P18 run")
    reference = matrix.table(matrix.read(root / candidate, "observations.jsonl", artifacts[candidate]["observations"]),
                             context=candidate)
    check_pairs(reference, rows)
    cases = matrix.roster(matrix.read(root, "d80.dispatch.jsonl", dev_collect.DISPATCH),
                          matrix.read(root, "d80.scoring.jsonl", dev_collect.SCORING))
    awq, pins = _grade_service(folder, Path(config["grades"]), doc, rows, cases, report["judge"])
    scores = ArmScores.model_validate(development["arms"][candidate])
    check = compare_variants(candidate, scores, awq)
    inputs = digest(json_bytes({"collection": collection_pin, "stages": pins}))
    decision = ServingDecision(development, matrix_pin, check, awq, inputs, seal.PLAN3_PIN)
    decision.lock(seal.PLAN3_PIN, selection=report)
    return archive, decision, binding, {k: v for k, v in report["judge"].items() if k != "cohort_sha256"}


def batch_lock(archive, serving):
    from .heldout_runner import BatchLock

    pin = serving.seal_sha256
    seal.verify_archive(archive, pin)
    files = seal._manifest(archive, pin)["files"]
    lock = serving.lock(pin)
    return BatchLock(scope="live", arm=lock["arm"], seal_sha256=pin,
                     t80_sha256=files["T80"]["cohort_sha256"], s32_sha256=files["S32"]["cohort_sha256"],
                     research_runtimes=lock["frozen_runtimes"], serving_runtime_sha256=lock["serving_runtime_sha256"],
                     serving_comparison_sha256=serving.sha256, development_sha256=lock["development_sha256"])


def dispatch_once(config, selection_sha256, *, output: Path, transport, read_key):
    """Use only after checking the real worker and budget. Keep the decryption key in memory."""
    from . import heldout_runner

    archive, serving, _, _ = prepare(config)
    require(serving.sha256 == selection_sha256, "Selection changed before dispatch")
    for name in ("consumed.json", heldout_runner.CLAIM_NAME):
        if (archive / name).exists() or (archive / name).is_symlink():
            raise FileExistsError("Evaluation already claimed")
    require(not archive.is_symlink() and not output.exists() and not output.is_symlink()
            and not output.resolve().is_relative_to(archive.resolve()) and output.parent.is_dir()
            and all(callable(getattr(transport, name, None))
                    for name in ("submit", "install_history", "read_own_history")),
            "An unused private output and a prepared transport are required")
    lock = batch_lock(archive, serving)
    blobs = seal.consume(archive, lock.seal_sha256, read_key(), serving.development, lock.arm,
                         lock.research_runtimes, serving=serving)
    return heldout_runner.run_once(blobs, lock, transport, output=output, claim_directory=archive)


def scored_release(archive, serving, submission, scores):
    """Require independently reassembled scores, never caller-supplied aggregates alone."""
    lock = batch_lock(archive, serving)
    require(scores["consumed_sha256"] == matrix.pin_evidence(archive / "consumed.json")
            and scores["lock"] == lock.model_dump(mode="json")
            and scores["research_report"]["locked_arm_confirmed"] is True,
            "Unconfirmed or unrelated held-out evaluation")
    awq = ArmScores.model_validate(scores["serving"])
    safety = [SafetyGrade.model_validate(row) for row in scores["safety"]]
    require(awq.runtime_sha256 == submission.runtime_sha256
            and sorted(awq.final, key=lambda r: r.id) == sorted(submission.t80, key=lambda r: r.id)
            and sorted(safety, key=lambda r: r.id) == sorted(submission.s32, key=lambda r: r.id),
            "Submitted results differ from independent held-out grading")
    return seal.verify_submission(archive, serving.seal_sha256, submission, serving=serving)


def checked_load(submission, result):
    ops = submission.operations.model_dump(mode="json")
    require(result["runtime_sha256"] == submission.runtime_sha256 and result["latency_pass"] is True
            and result["load_pass"] is True and all(ops[key] == result[key] for key in ("cold", "warm", "load")),
            "Submitted load differs from verified staging observations or failed the thresholds")


def _load(proofs, binding, runtime):
    from . import stage_load as load

    require(set(proofs) == set(load.PARTS), "Require all six load measurements")
    shards, apps = [], {}
    previous_end = 0
    for key in load.PARTS:
        record = proofs[key]
        apps[key] = record["app_id"]
        portal, worker, start, end = load.read_shard(
            Path(record["folder"]), apps[key], record["portal"], record["worker"],
            record["reservation"], record["teardown"])
        require(portal.part == key and previous_end <= start, "Staging runs overlap or are out of order")
        previous_end = end
        shards.append((portal, worker))
    return load.verify_shards(
        shards, app_ids=apps, runtime_sha256=runtime, stage_lock_sha256=binding["stage_lock_sha256"],
        manifest_sha256=binding["manifest_sha256"], observer_sha256=binding["observer_sha256"],
        retention_sha256=binding["retention_sha256"], scaledown_seconds=binding["scaledown_seconds"],
        model_revision=binding["worker"]["revision"], adapter_id=binding["worker"]["adapter_id"])


def approve(request, runtime, technical, proof, independent_pin):
    """The operator obtains this pin separately from the actual owner's decision."""
    if request is None and proof is None and independent_pin is None:
        return False
    require(proof is not None and independent_pin is not None
            and request == dict(actor="kien", runtime_sha256=runtime, approval_sha256=independent_pin)
            and read_doc(proof, independent_pin) == dict(actor="kien", decision="approve_public",
                                                        runtime_sha256=runtime, technical_sha256=technical),
            "Missing or unrelated approval")
    return True


def _operational_proofs(config, data, binding):
    from . import release_operations, release_retrieval, stage_bundle

    package = Path(config["candidate"]["package"])
    manifest = stage_bundle.verify(package, binding["manifest_sha256"])
    reports = config["reports"]
    release_retrieval.verify(Path(reports["retrieval"]), data.retrieval, package, binding["manifest_sha256"])
    release_operations.verify(reports, data, binding, manifest)


def verify(config, *, proof=None, approval_sha256=None):
    from . import heldout_scores

    archive, serving, binding, judge = prepare(config["candidate"])
    require(serving.sha256 == config["serving_comparison_sha256"], "Serving comparison changed")
    data = ReleaseInput.model_validate(read_doc(Path(config["submission"]), config["submission_sha256"]))
    heldout = config["heldout"]
    grading = Path(heldout["grading"])
    grades = matrix.object_at(grading, "grading.json", heldout["grading_sha256"])
    require(grades["judge"] == judge, "Use the frozen judge and source catalogs")
    scores = heldout_scores.assemble(Path(heldout["run"]), heldout["receipt_sha256"], grading,
                                     heldout["grading_sha256"])
    report = scored_release(archive, serving, data, scores)
    from .heldout_runner import CLAIM_NAME
    claim = {"schema": "vietlaw-v3-heldout-claim/1", "lock": scores["lock"],
             "consumed_sha256": scores["consumed_sha256"], "expected_calls": 352}
    require(seal._read(archive / CLAIM_NAME) == json_bytes(claim), "Dispatch claim missing or changed")
    checked_load(data, _load(config["load"], binding, data.runtime_sha256))
    for key, path in config["reports"].items():
        require(key in report["evidence_sha256"] and matrix.pin_evidence(Path(path)) == report["evidence_sha256"][key],
                "Evidence file differs from the submitted report")
    required = set(report["evidence_sha256"]) - {"d80", "t80", "s32", "research", "quantization"}
    require(set(config["reports"]) == required, "Incomplete retrieval, regression or recovery evidence")
    _operational_proofs(config, data, binding)
    technical = digest(json_bytes(dict(submission=data.model_dump(mode="json", exclude={"approval"}),
                                       heldout_sha256=digest(json_bytes(scores)),
                                       load={k: {n: v for n, v in row.items() if n != "folder"}
                                             for k, row in config["load"].items()})))
    authorization = data.approval.model_dump() if data.approval else None
    approved = approve(authorization, data.runtime_sha256, technical, proof, approval_sha256)
    report.update(scope="bound_evidence", technical_sha256=technical,
                  approved_for_public=report["technical_pass"] and approved,
                  automatic_promotion=False, approval_sha256=approval_sha256,
                  receipt_sha256=heldout["receipt_sha256"], grading_sha256=heldout["grading_sha256"])
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("prepare", "verify"))
    parser.add_argument("config", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--approval", type=Path)
    parser.add_argument("--approval-sha256")
    options = parser.parse_args(argv)
    try:
        config = read_doc(options.config, options.sha256)
        if options.action == "prepare":
            require(options.approval is None and options.approval_sha256 is None, "Premature approval")
            archive, serving, _, _ = prepare(config)
            require(not (archive / "consumed.json").exists(), "Holdout already claimed")
            report = serving.record()
            code = 0
        else:
            report = verify(config, proof=options.approval, approval_sha256=options.approval_sha256)
            code = 0 if report["approved_for_public"] else 1
        raw = json_bytes(report)
        with options.out.open("xb") as stream:
            stream.write(raw)
        print(digest(raw))
        return code
    except (OSError, TypeError, ValueError, KeyError, AttributeError, RecursionError):
        print("Release evidence could not be verified. No release authorized.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
