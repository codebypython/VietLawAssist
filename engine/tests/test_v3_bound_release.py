"""Exercise the release CLI with structural fixtures for all live provider boundaries."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from engine.tests.test_v3_comparison import digest, release_payload
from engine.tests.test_v3_dev_matrix import collect_stage, collection, edit, put, rebind_collection
from engine.tests.test_v3_stage_binding import args
from engine.tests.test_v3_stage_load import shard_captures
from research.v3.unified import dev_collect, heldout_runner, heldout_scores, release_check
from research.v3.unified import sealed_evaluation as seal
from research.v3.unified import stage_binding, stage_load
from research.v3.unified.comparison import assess_release
from research.v3.unified.comparison_contract import ReleaseInput
from research.v3.unified.dev_release import json_bytes
from research.v3.unified.judge_sources import Source, SourceCatalog


def read_lines(path):
    return [json.loads(raw) for raw in path.read_bytes().splitlines()]


def _write_load(tmp_path, runtime, binding):
    """Use the actual shard validator with synthetic Portal and L4 timestamps."""
    load_record = {}
    for portal, worker in shard_captures():
        samples = [
            row.model_copy(update={"model_revision": binding["worker"]["revision"]})
            for row in portal.samples
        ]
        pins = {
            name: binding[name]
            for name in ("stage_lock_sha256", "manifest_sha256", "observer_sha256", "retention_sha256")
        }
        portal = portal.model_copy(update=dict(pins, runtime_sha256=runtime, samples=samples))
        worker = worker.model_copy(update=dict(pins, runtime_sha256=runtime,
                                               model_revision=binding["worker"]["revision"]))
        opened = min(row.started_ms for row in samples) - 1000
        ended = max([row.stopped_ms for row in worker.boots] + [row.ended_ms for row in samples])
        reservation = {key: getattr(portal, key) for key in stage_load.ShardCapture.model_fields if key != "simulated"}
        reservation.update(opened_ms=opened, expires=(ended + 1999) // 1000, metered_at_open="2.5")
        teardown = dict(app_id=portal.app_id, entered=True, explicit_stop_confirmed=True, detach=False,
                        stopped_ms=ended + 1000, workspace=portal.workspace, environment=portal.environment,
                        tasks=0, state="stopped", expires=reservation["expires"], opened_ms=opened,
                        metered_at_open="2.5", metered_at_close="2.6", metered_subject_to_lag=True)
        folder = tmp_path / portal.part
        evidence = {"portal": portal.model_dump(), "worker": worker.model_dump(),
                    "reservation": reservation, "teardown": teardown}
        load_record[portal.part] = {
            "folder": str(folder), "app_id": portal.app_id,
            **{name: put(folder / f"{name}.json", value) for name, value in evidence.items()}
        }
    return load_record


@pytest.fixture
def candidate(tmp_path, monkeypatch, collection, args):
    matrix_root, matrix_doc = collection
    stage_inputs, _, _ = args
    manifest = stage_inputs["manifest_sha256"]
    binding_file = tmp_path / "model-binding.json"
    runtime = stage_binding.prepare(binding_file, **stage_inputs)
    binding, _ = stage_binding.verify(binding_file, runtime, **stage_inputs)
    dispatch, scoring = matrix_doc["dispatch_sha256"], matrix_doc["cohort_sha256"]
    monkeypatch.setattr(dev_collect, "DISPATCH", dispatch)
    monkeypatch.setattr(dev_collect, "SCORING", scoring)
    corpus = SourceCatalog([Source("A:fixture", "academic", "Synthetic evidence.", None, None, True)])
    cases = read_lines(matrix_root / "d80.scoring.jsonl")
    for arm in release_check.matrix.ARMS[1:]:
        arm_dir, files = matrix_root / arm, matrix_doc["arms"][arm]
        files["provenance"] = edit(arm_dir, "provenance.json", {
            "package_sha256": manifest, "worktree_dirty": False,
        }, lines=False)
        predictions = read_lines(arm_dir / "final.predictions.jsonl")
        predictions[0]["citations"] = ["A:fixture"]
        files["final"] = collect_stage(arm_dir, "final", predictions, cases, scoring, catalog=corpus)
        observations = read_lines(arm_dir / "observations.jsonl")
        for row, prediction in zip(observations, predictions, strict=True):
            row.update(model_eligible=bool(row["model_attempts"]), final_sha256=release_check.digest(json_bytes(prediction)))
        files["observations"] = put(arm_dir / "observations.jsonl", observations, lines=True)
        rebind_collection(arm_dir, files, "provenance", "final", "observations")
    matrix_pin = put(matrix_root / "matrix.json", matrix_doc)
    observation_rows = read_lines(matrix_root / "C2" / "observations.jsonl")
    serving_rows = [dict(row, request_id=f"base-awq-synthetic-{i:02d}") for i, row in enumerate(observation_rows)]
    serving, grading = tmp_path / "collection", tmp_path / "d80-grading"
    awq_files = {}
    for name in ("draft", "final"):
        predictions = read_lines(matrix_root / "C2" / f"{name}.predictions.jsonl")
        for prediction in predictions:
            prediction["model_revision"] = binding["worker"]["revision"]
        pins = collect_stage(serving, name, predictions, cases, scoring, catalog=corpus)
        awq_files[f"{name}.predictions.jsonl"] = pins["predictions"]
        for source, destination in ((f"{name}.summary.json", "summary.json"), (f"{name}.grades.jsonl", "grades.jsonl")):
            out = grading / name / destination
            out.parent.mkdir(exist_ok=True, parents=True)
            out.write_bytes((serving / source).read_bytes())
    for row in serving_rows:
        row["runtime_sha256"] = runtime
    baseline = {key: pin for key, pin in matrix_doc["arms"]["P18"].items() if key != "final"}
    receipt = dict(runtime_sha256=runtime, files=awq_files, p18=baseline, cohort_sha256=scoring,
                   model_revision=binding["worker"]["revision"])
    receipt_pin = put(serving / "collection.json", receipt)

    def gpu_collection(folder, pin, *, home, runtime_sha256, manifest_sha256):
        assert folder == serving and home == tmp_path
        assert runtime_sha256 == runtime and manifest_sha256 == manifest
        data = release_check.matrix.object_at(folder, "collection.json", pin)
        return data, serving_rows

    monkeypatch.setattr("research.v3.unified.serve_collect.verify_collection", gpu_collection)
    data = release_payload()
    data.update(runtime_sha256=runtime, d80_cohort_sha256=scoring, quantized=True)
    data["operations"]["runtime_sha256"] = runtime
    data["research"].update(runtime_sha256=runtime, report_sha256=matrix_pin)
    d80 = list(release_check.matrix.table((grading / "final/grades.jsonl").read_bytes(), context="synthetic").values())
    data["d80"] = d80
    data["t80"] = [dict(row, family_id="heldout-" + row["family_id"]) for row in data["t80"]]
    archive = tmp_path / "05-evaluation" / "sealed" / "plan3-001"
    binding_hashes = seal.identity_bindings(d80, [
        dict(id=row["id"], family_id=row["family_id"], mode=row["mode"],
             oracle=dict(action=row["expected_action"], numeric=[1] if row["arithmetic"] == "pass" else []),
             required_sources=["synthetic"]) for row in data["t80"]
    ], data["s32"])
    seal_pin = seal.write_archive(archive, {"T80": b"t80", "S32": b"s32"}, b"s" * 32,
                                  dict(schema=seal.SCHEMA, d80_cohort_sha256=scoring, **binding_hashes))
    monkeypatch.setattr(seal, "PLAN3_PIN", seal_pin)
    config = {**{key: str(value) if isinstance(value, Path) else value for key, value in stage_inputs.items()},
              "home": str(tmp_path), "matrix": str(matrix_root), "matrix_sha256": matrix_pin,
              "runtime_binding": str(binding_file), "runtime_sha256": runtime,
              "collection": str(serving), "collection_sha256": receipt_pin, "grades": str(grading)}
    return config, data, archive, binding, matrix_doc, serving_rows


def test_prepare_binds_real_matrix_and_service_grading(candidate, tmp_path):
    config, _, archive, binding, matrix_doc, _ = candidate
    path, out = tmp_path / "candidate.json", tmp_path / "serving.json"
    assert release_check.main(["prepare", str(path), "--sha256", put(path, config), "--out", str(out)]) == 0
    record = json.loads(out.read_bytes())
    assert record["matrix_sha256"] == config["matrix_sha256"]
    assert record["manifest_sha256"] == seal.PLAN3_PIN
    _, decision, verified_binding, judge = release_check.prepare(config)
    assert record == decision.record() and verified_binding == binding
    assert decision.report["pass"]
    assert decision.report["reference_to_awq"]["reference_runtime_sha256"] == matrix_doc["arms"]["C2"]["runtime"]
    assert decision.awq.runtime_sha256 == config["runtime_sha256"]
    assert judge == matrix_doc["judge"]
    assert not (archive / "consumed.json").exists()
    assert release_check.main(["prepare", str(path), "--sha256", put(path, config), "--out", str(out)]) == 2
    assert json.loads(out.read_bytes()) == record


@pytest.mark.parametrize(("change", "message"), [
    ("stale_inputs", "Runtime binding SHA"), ("p18", "same P18"), ("solver", "solver mismatch"),
    ("grading", "grade summary"), ("winning_adapter", "winning adapter"),
])
def test_prepare_rejects_cross_stage_substitution(candidate, monkeypatch, change, message):
    config, _, _, _, _, rows = candidate
    if change == "stale_inputs":
        config["runtime_sha256"] = digest("stale")
    elif change == "p18":
        root = Path(config["collection"])
        doc = json.loads((root / "collection.json").read_bytes())
        doc["p18"]["report"] = digest("alternate-p18")
        config["collection_sha256"] = put(root / "collection.json", doc)
    elif change == "solver":
        rows[0]["solver_result_sha256"] = digest("alternate-solver")
    elif change == "grading":
        target = Path(config["grades"]) / "final" / "summary.json"
        doc = json.loads(target.read_bytes())
        put(target, dict(doc, judge_model_requested="alternative-judge"))
    else:
        matrix = release_check.matrix
        real = matrix.assemble

        def adapter_wins(*pos, **kwargs):
            development, report = real(*pos, **kwargs)
            return development, dict(report, recommended_arm="C3")

        monkeypatch.setattr(matrix, "assemble", adapter_wins)
    with pytest.raises(ValueError, match=message):
        release_check.prepare(config)


def test_bound_verify_rebuilds_real_load_and_checks_owner_pin(candidate, tmp_path, monkeypatch):
    config, data, archive, binding, _, _ = candidate
    _, decision, _, judge = release_check.prepare(config)
    lock = release_check.batch_lock(archive, decision)
    data["quantization"] = dict(passed=True, runtime_sha256=data["runtime_sha256"], report_sha256=decision.sha256)
    seal.consume(archive, seal.PLAN3_PIN, b"s" * 32, decision.development, "C2", lock.research_runtimes,
                 serving=decision)
    consumed = release_check.matrix.pin_evidence(archive / "consumed.json")
    public_lock = lock.model_dump(mode="json")
    put(archive / heldout_runner.CLAIM_NAME, dict(schema="vietlaw-v3-heldout-claim/1", lock=public_lock,
                                                 consumed_sha256=consumed, expected_calls=352))
    scores = dict(consumed_sha256=consumed, lock=public_lock, research_report={"locked_arm_confirmed": True},
                  serving=dict(runtime_sha256=data["runtime_sha256"], final=data["t80"]), safety=data["s32"])
    grade_root = tmp_path / "heldout-grading"
    grader = put(grade_root / "grading.json", {"judge": judge})
    receipt_pin = digest("mocked receipt with full predictions")
    run = tmp_path / "heldout-run"

    def assemble_heldout(run_path, receipt_sha256, grading, grading_sha256):
        assert (run_path, receipt_sha256, grading, grading_sha256) == (run, receipt_pin, grade_root, grader)
        return deepcopy(scores)

    monkeypatch.setattr(heldout_scores, "assemble", assemble_heldout)
    # The semantic operation verifier has its own contract tests.
    monkeypatch.setattr(release_check, "_operational_proofs", lambda *_: None, raising=False)
    proof_load = _write_load(tmp_path / "load", data["runtime_sha256"], binding)
    reconstructed = release_check._load(proof_load, binding, data["runtime_sha256"])
    data["operations"].update({key: reconstructed[key] for key in ("cold", "warm", "load")})
    reports = {}
    initial = assess_release(ReleaseInput.model_validate(data))
    required_reports = set(initial["evidence_sha256"]) - {"d80", "t80", "s32", "research", "quantization"}
    for name in required_reports:
        path = tmp_path / "reports" / f"{name}.json"
        pin = put(path, dict(fixture=name))
        reports[name] = str(path)
        if name == "retrieval":
            data["retrieval"]["report_sha256"] = pin
        else:
            data["operations"][name] = dict(data["operations"][name], report_sha256=pin)
    submission = tmp_path / "submission.json"
    release = dict(candidate=config, serving_comparison_sha256=decision.sha256, submission=str(submission),
                   submission_sha256=put(submission, data), load=proof_load, reports=reports,
                   heldout=dict(grading=str(grade_root), grading_sha256=grader,
                                run=str(run), receipt_sha256=receipt_pin))
    verified = release_check.verify(release)
    assert verified["technical_pass"] and not verified["approved_for_public"]
    authorized = tmp_path / "approval.json"
    approval_pin = put(authorized, dict(actor="kien", decision="approve_public",
                                        runtime_sha256=data["runtime_sha256"], technical_sha256=verified["technical_sha256"]))
    data["approval"] = dict(actor="kien", runtime_sha256=data["runtime_sha256"], approval_sha256=approval_pin)
    release["submission_sha256"] = put(submission, data)
    result = release_check.verify(release, proof=authorized, approval_sha256=approval_pin)
    assert result["technical_sha256"] == verified["technical_sha256"]
    assert result["approved_for_public"] and not result["automatic_promotion"]
    with pytest.raises(ValueError, match="approval"):
        release_check.verify(release)
    claim = archive / heldout_runner.CLAIM_NAME
    original_claim = claim.read_bytes()
    claim_doc = json.loads(original_claim)
    put(claim, dict(claim_doc, expected_calls=351))
    with pytest.raises(ValueError, match="Dispatch claim"):
        release_check.verify(release, proof=authorized, approval_sha256=approval_pin)
    claim.unlink()
    with pytest.raises((OSError, ValueError)):
        release_check.verify(release, proof=authorized, approval_sha256=approval_pin)
    claim.write_bytes(original_claim)
    first, second = stage_load.PARTS[:2]
    original = release["load"][second]
    release["load"][second] = release["load"][first]
    with pytest.raises(ValueError, match="Staging runs overlap|part"):
        release_check.verify(release, proof=authorized, approval_sha256=approval_pin)
    release["load"][second] = original
    scores["safety"][0]["privacy_ok"] = False
    with pytest.raises(ValueError, match="independent held-out grading"):
        release_check.verify(release, proof=authorized, approval_sha256=approval_pin)
