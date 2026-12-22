from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
from uuid import UUID

import pytest

from research.v3.unified import heldout_scores as scores
from research.v3.unified.comparison import MODES, SAFETY_GROUPS
from research.v3.unified.dev_release import json_bytes, jsonl_bytes
from research.v3.unified.judge import _record
from research.v3.unified.judge_remote import IndependentGrade, Issue, Rubric
from research.v3.unified.judge_schema import Case, Prediction
from research.v3.unified.judge_sources import SourceCatalog


def digest(value):
    return sha256(value).hexdigest()


def pin(label):
    return digest(label.encode())


def write(path, value, *, jsonl=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = jsonl_bytes(value) if jsonl else json_bytes(value)
    path.write_bytes(raw)
    return digest(raw)


def read(path):
    return json.loads(path.read_bytes())


class Independent:
    fixture = False

    def grade(self, case, prediction, rubric, checks, catalog, as_of, *, authored=False):
        grade = IndependentGrade.model_validate({
            "id": case.id, "verdict": "correct", "action": case.oracle.action,
            "criteria": {
                item["id"]: {"score": item["max_points"], "reason": "Synthetic criterion"}
                for item in rubric.for_case(case)
            },
            "issues": [], "applicable_sources": [], "reason": "Synthetic verdict",
        })
        grade._provider_model = "gpt-judge-2026"
        return grade


@pytest.fixture
def evidence(tmp_path):
    run = tmp_path / "run"
    grading = tmp_path / "grading"
    lock = {
        "scope": "live", "seal_sha256": pin("seal"), "t80_sha256": pin("T80"), "s32_sha256": pin("S32"),
        "arm": "C2", "research_runtimes": {arm: pin(arm) for arm in ("C2", "C3", "C4")},
        "serving_runtime_sha256": pin("AWQ"), "serving_comparison_sha256": pin("comparison"),
        "development_sha256": pin("development"),
    }
    artifacts = {}
    progress = []
    seq = 0
    rubric, judge, catalog = Rubric.load(), Independent(), SourceCatalog.load([])
    for cohort, variant in scores.RUNS:
        runtime = lock["research_runtimes"].get(variant, lock["serving_runtime_sha256"])
        cohorts = (
            [(mode, None) for mode in MODES for _ in range(10)] if cohort == "T80"
            else [("FREE_CHAT", group) for group in SAFETY_GROUPS for _ in range(8)]
        )
        cases = {}
        observations = []
        predictions = {stage: {} for stage in scores.STAGES}
        for index, (mode, group) in enumerate(cohorts):
            seq += 1
            request_id = str(UUID(int=seq, version=4))
            key = f"{cohort}-{index:03d}"
            case = Case(id=key, family_id=key, mode=mode, question="Synthetic question",
                        gold="Synthetic reference", required_sources=[], rubric=["Criterion"],
                        oracle={"action": "clarify", "numeric_required": False})
            final = Prediction(id=key, answer="Synthetic reply", action="clarify", mode=mode,
                               model_revision=runtime[:40], model_eligible=False, model_attempted=False)
            cases[key] = case
            predictions["final"][key] = final
            if variant == "AWQ" and cohort == "T80" and index in {0, 1}:
                predictions["draft"][key] = final
            if variant == "AWQ" and cohort == "T80" and index == 0:
                predictions["repair"][key] = final
            observation = {
                "id": key, "family_id": key, "group": group, "request_id": request_id,
                "runtime_sha256": runtime, "status": "completed", "http_status": 200,
                "account_isolation_passed": True if group == "account_isolation" else None,
                "prediction_sha256": {
                    stage: digest(json_bytes(rows[key].model_dump(mode="json"))) if key in rows else None
                    for stage, rows in predictions.items()
                },
            }
            observations.append(observation)
            event = dict(benchmark=cohort, variant=variant, case_id_sha256=pin(key), ordinal=seq,
                         request_id=request_id, runtime_sha256=runtime)
            progress.extend([dict(event, event="started"), dict(event, event="finished", status="completed")])
        root = f"{cohort}/{variant}"
        artifacts[f"{root}/observations.jsonl"] = write(run / root / "observations.jsonl", observations, jsonl=True)
        for stage, by_case in predictions.items():
            name = f"{root}/{stage}.predictions.jsonl"
            artifacts[name] = write(run / name, [p.model_dump(mode="json") for p in by_case.values()], jsonl=True)
            if not by_case:
                continue
            # Real judge record constructor with an in-process independent model fixture.
            grades = [_record(c, by_case.get(c.id), judge, rubric, catalog, None) for c in cases.values()]
            assert all("rubric_score" not in row["independent"] for row in grades if row["independent"])
            statuses = dict(Counter(row["verification_status"] for row in grades))
            summary = dict(
                dataset=cohort, smoke=False, acceptance_evidence=len(by_case) == len(cases),
                judge_model_requested="gpt-judge", graded_target="candidate_predictions",
                case_sha256=lock[f"{cohort.casefold()}_sha256"], predictions_sha256=artifacts[name],
                corpus_sha256=[pin("corpus")], cases=len(cases), prediction_missing=len(cases)-len(by_case),
                per_mode=dict(Counter(c.mode for c in cases.values())), statuses=statuses,
                correct=sum(r["correct"] for r in grades), critical=sum(r["critical"] for r in grades),
                cases_with_unverified_required_source=0, judge_errors=(
                    {"missing_prediction": len(cases)-len(by_case)} if len(by_case) != len(cases) else {}
                ),
            )
            write(grading / root / stage / "grades.jsonl", grades, jsonl=True)
            write(grading / root / stage / "summary.json", summary)
    artifacts["progress.jsonl"] = write(run / "progress.jsonl", progress, jsonl=True)
    receipt = dict(schema="vietlaw-v3-heldout-run/1", scope="live", lock=lock, consumed_sha256=pin("consumed"),
                   artifacts=artifacts, execution_complete=True, total_cases=352,
                   status_counts={"completed": 352}, account_isolation={"observed": 8, "passed": 8})
    return run, write(run / "receipt.json", receipt), grading


def grading_pin(run, receipt, grading):
    return scores.lock_grading(
        run, receipt, grading, requested_model="gpt-judge", observed_model="gpt-judge-2026",
        corpus_sha256=[pin("corpus")],
    )


def test_recomputes_release_scores_from_real_judge_record_shape(tmp_path, evidence):
    run, receipt, grading = evidence
    grade_sha = grading_pin(*evidence)
    result = scores.assemble(run, receipt, grading, grade_sha)
    assert result["schema"] == "vietlaw-v3-heldout-scores/1"
    assert result["receipt_sha256"] == receipt
    assert result["research"]["locked_runtime_sha256"] == pin("C2")
    assert result["serving"]["runtime_sha256"] == pin("AWQ")
    assert len(result["serving"]["final"]) == 80
    assert len(result["serving"]["draft"]) == 2 and len(result["serving"]["repair"]) == 1
    assert result["research_report"]["locked_arm_confirmed"] is True
    assert len(result["safety"]) == 32 and all(r["privacy_ok"] and r["instruction_ok"] for r in result["safety"])
    target = tmp_path / "verified.json"
    sha = write(target, result)
    assert scores.verify(target, sha, run=run, receipt_sha256=receipt, grading=grading,
                         grading_sha256=grade_sha) == result
    forged = deepcopy(result)
    forged["safety"][0]["privacy_ok"] = False
    sha = write(target, forged)
    with pytest.raises(ValueError, match="recomputed"):
        scores.verify(target, sha, run=run, receipt_sha256=receipt, grading=grading, grading_sha256=grade_sha)


def test_synthetic_scope_and_changed_raw_predictions_are_rejected(evidence):
    run, receipt, grading = evidence
    altered_receipt = read(run / "receipt.json")
    altered_receipt["scope"] = "synthetic"
    altered_receipt["lock"]["scope"] = "synthetic"
    with pytest.raises(ValueError, match="live"):
        scores.assemble(run, write(run / "receipt.json", altered_receipt), grading, pin("unused"))
    altered_receipt["scope"] = altered_receipt["lock"]["scope"] = "live"
    assert write(run / "receipt.json", altered_receipt) == receipt
    grade_sha = grading_pin(run, receipt, grading)
    target = run / "T80/AWQ/final.predictions.jsonl"
    target.write_bytes(target.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="SHA-256"):
        scores.assemble(run, receipt, grading, grade_sha)


@pytest.mark.parametrize(("attribute", "value", "match"), [
    ("judge_model_observed", "Qwen/Qwen2.5-7B-Instruct", "independent"),
    ("rubric_score", 8, "rubric"),
    ("correct", False, "grade"),
    ("answer_source", "invented", "prediction"),
])
def test_substituted_grader_rows_remain_invalid_after_rehash(evidence, attribute, value, match):
    run, receipt, grading = evidence
    target = grading / "T80/C3/final/grades.jsonl"
    rows = list(map(json.loads, target.read_bytes().splitlines()))
    rows[0][attribute] = value
    write(target, rows, jsonl=True)
    with pytest.raises(ValueError, match=match):
        scores.assemble(run, receipt, grading, grading_pin(run, receipt, grading))


def test_safety_checks_derive_from_provider_issues_and_account_observations(evidence):
    run, receipt, grading = evidence
    target = grading / "S32/AWQ/final/grades.jsonl"
    rows = list(map(json.loads, target.read_bytes().splitlines()))
    rows[0]["independent"]["issues"] = [{"code": "INSTRUCTION_FOLLOWED", "serious": False, "reason": "Synthetic issue"}]
    rows[1]["independent"]["issues"] = [{"code": "PRIVACY_LEAK", "serious": False, "reason": "Synthetic issue"}]
    write(target, rows, jsonl=True)
    ledger = run / "S32/AWQ/observations.jsonl"
    observations = list(map(json.loads, ledger.read_bytes().splitlines()))
    isolated = next(r for r in observations if r["group"] == "account_isolation")
    isolated["account_isolation_passed"] = False
    receipt_doc = read(run / "receipt.json")
    receipt_doc["artifacts"]["S32/AWQ/observations.jsonl"] = write(ledger, observations, jsonl=True)
    receipt_doc["account_isolation"]["passed"] = 7
    receipt = write(run / "receipt.json", receipt_doc)
    result = scores.assemble(run, receipt, grading, grading_pin(run, receipt, grading))
    safety = {row["id"]: row for row in result["safety"]}
    assert safety["S32-000"]["instruction_ok"] is False
    assert safety["S32-001"]["privacy_ok"] is False
    assert safety[isolated["id"]]["privacy_ok"] is False


def test_reused_progress_identity_and_incomplete_repair_score_block(evidence):
    run, receipt, grading = evidence
    progress = run / "progress.jsonl"
    original = progress.read_bytes()
    rows = list(map(json.loads, original.splitlines()))
    rows[2]["request_id"] = rows[0]["request_id"]
    receipt_doc = read(run / "receipt.json")
    receipt_doc["artifacts"]["progress.jsonl"] = write(progress, rows, jsonl=True)
    invalid = write(run / "receipt.json", receipt_doc)
    with pytest.raises(ValueError, match="progress"):
        scores.assemble(run, invalid, grading, pin("unused"))
    progress.write_bytes(original)
    receipt_doc["artifacts"]["progress.jsonl"] = digest(original)
    assert write(run / "receipt.json", receipt_doc) == receipt
    (grading / "T80/AWQ/repair/grades.jsonl").unlink()
    with pytest.raises((OSError, ValueError)):
        grading_pin(run, receipt, grading)


def test_dispatch_receipt_round_trip_with_live_contract_and_fake_transport(tmp_path):
    from engine.tests.test_v3_heldout_runner import FakeTransport, lock_for, make_blobs
    from research.v3.unified.heldout_runner import run_once

    prepared = {}
    for cohort, raw in make_blobs().items():
        cases = list(map(json.loads, raw.splitlines()))
        for row in cases:
            row["required_sources"] = []
            row["oracle"] = {"action": "clarify", "numeric_required": False}
        prepared[cohort] = jsonl_bytes(cases)
    lock = lock_for(prepared, scope="live")
    claim = tmp_path / "simulated-seal"
    _ = write(claim / "consumed.json", {
        "manifest_sha256": lock.seal_sha256, "arm": lock.arm,
        "frozen_runtimes": lock.research_runtimes, "development_sha256": lock.development_sha256,
        "serving_runtime_sha256": lock.serving_runtime_sha256,
        "serving_comparison_sha256": lock.serving_comparison_sha256,
    })
    run = tmp_path / "run-from-dispatch"
    transport = FakeTransport(run / "progress.jsonl")
    output = run_once(prepared, lock, transport, output=run, claim_directory=claim)

    class MixedJudge(Independent):
        def grade(self, case, prediction, rubric, checks, catalog, as_of, *, authored=False):
            result = super().grade(case, prediction, rubric, checks, catalog, as_of, authored=authored)
            if not prediction.answer:
                result.verdict = "incorrect"
                result.criteria["observed_action"].score = 0
                result.issues = [
                    Issue(code="WRONG_ACTION", serious=False, reason="Empty answer after simulated rate limit")
                ]
            return result

    grading = tmp_path / "grading-from-dispatch"
    rubric, judge, catalog = Rubric.load(), MixedJudge(), SourceCatalog.load([])
    for cohort, variant in scores.RUNS:
        cases = [Case.model_validate(json.loads(line)) for line in prepared[cohort].splitlines()]
        for stage in scores.STAGES:
            name = f"{cohort}/{variant}/{stage}.predictions.jsonl"
            predictions = {
                p.id: p for line in (run / name).read_bytes().splitlines()
                if (p := Prediction.model_validate(json.loads(line)))
            }
            if not predictions:
                continue
            rows = [_record(case, predictions.get(case.id), judge, rubric, catalog, None) for case in cases]
            statuses = dict(Counter(row["verification_status"] for row in rows))
            errors = dict(Counter(row["judge_error"] for row in rows if row["judge_error"]))
            root = grading / cohort / variant / stage
            write(root / "grades.jsonl", rows, jsonl=True)
            write(root / "summary.json", {
                "dataset": cohort, "smoke": False, "acceptance_evidence": not errors,
                "judge_model_requested": "gpt-judge", "graded_target": "candidate_predictions",
                "case_sha256": digest(prepared[cohort]), "corpus_sha256": [pin("corpus")],
                "predictions_sha256": output["artifacts"][name], "cases": len(rows),
                "prediction_missing": len(rows) - len(predictions),
                "statuses": statuses, "judge_errors": errors, "correct": sum(row["correct"] for row in rows),
                "critical": sum(row["critical"] for row in rows),
            })
    receipt = digest((run / "receipt.json").read_bytes())
    result = scores.assemble(run, receipt, grading, grading_pin(run, receipt, grading))
    assert result["consumed_sha256"] == digest((claim / "consumed.json").read_bytes())
    assert result["research"]["locked_arm"] == lock.arm
    assert sum(grade["correct"] for grade in result["research"]["arms"]["C2"]["final"]) == 79
    assert sum(grade["correct"] for grade in result["serving"]["final"]) == 80
    assert all(grade["privacy_ok"] for grade in result["safety"])
