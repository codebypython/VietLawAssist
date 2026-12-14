from collections import Counter
import json
from pathlib import Path

import pytest

from research.v3.unified import dev_matrix as matrix
from research.v3.unified import dev_collect
from research.v3.unified import judge
from research.v3.unified.judge_remote import Rubric, validate_grade
from research.v3.unified.judge_schema import Case, Prediction
from research.v3.unified.judge_sources import Source, SourceCatalog

H = matrix.digest(b"test artifact")
REV = "1" * 40
JUDGE = "gpt-independent-judge"
OWNER = "1234567890abcdef" * 2
P18_APP = "vietlaw-p18-research-" + OWNER


def put(path, value, *, lines=False):
    path.parent.mkdir(exist_ok=True, parents=True)
    raw = b"".join(map(matrix.json_bytes, value)) if lines else matrix.json_bytes(value)
    path.write_bytes(raw)
    return matrix.digest(raw)


class RecordedJudge:
    """Produce the real isolated judge serialization without a network request."""

    fixture = False

    def grade(self, case, prediction, rubric, checks, catalog, as_of, *, authored):
        wrong = prediction.answer == "Wrong answer"
        criteria = {
            row["id"]: {"score": row["max_points"], "reason": "A synthetic test criterion."}
            for row in rubric.for_case(case)
        }
        criteria[next(iter(criteria))]["score"] -= 1
        payload = {
            "id": case.id,
            "verdict": "incorrect" if wrong else "correct",
            "action": prediction.action or case.oracle.action,
            "criteria": criteria,
            "issues": [{"code": "WRONG_CONCLUSION", "serious": True, "reason": "Wrong conclusion."}] if wrong else [],
            "applicable_sources": [row.source_id for row in checks.citations if row.status == "verified"],
            "reason": "A synthetic test assessment.",
        }
        result = validate_grade(json.dumps(payload), case, rubric, checks)
        result._provider_model = JUDGE
        return result


def collect_stage(root, phase, predictions, cases, dispatch, *, catalog=None):
    ids = {row["id"]: Prediction.model_validate(row) for row in predictions}
    rubric = Rubric.load()
    catalog = catalog or SourceCatalog()
    grades = [
        judge._record(Case.model_validate(case), ids.get(case["id"]), RecordedJudge(), rubric, catalog, None)
        for case in cases
    ]
    pred_pin = put(root / f"{phase}.predictions.jsonl", predictions, lines=True)
    count = len(cases) - len(ids)
    statuses = dict(Counter(row["verification_status"] for row in grades))
    summary = {
        "dataset": "D80", "smoke": False, "graded_target": "candidate_predictions",
        "case_sha256": dispatch, "predictions_sha256": pred_pin, "corpus_sha256": [H],
        "judge_model_requested": JUDGE, "cases": len(cases), "prediction_missing": count,
        "acceptance_evidence": statuses.get("needs_review", 0) == 0, "statuses": statuses,
    }
    return {
        "predictions": pred_pin,
        "summary": put(root / f"{phase}.summary.json", summary),
        "grades": put(root / f"{phase}.grades.jsonl", grades, lines=True),
    }


@pytest.fixture
def collection(tmp_path, monkeypatch):
    # Mock the fixed git provenance lookup for the structural fixture.
    monkeypatch.setattr(matrix.baseline, "git_blob", lambda *_: b"worker")
    monkeypatch.setattr(matrix.baseline, "worker_profile", lambda _: {"revision": REV, "source_sha256": H})
    cases = [
        {"id": f"d80-{n:02d}", "family_id": f"family-{n:02d}", "mode": mode,
         "question": f"Example case {n}", "split": "development",
         "gold": "Example", "rubric": ["Example"], "required_sources": [],
         "oracle": {"action": "greet"}, "as_of": "2026-12-14" if n == 0 else None}
        for n, mode in enumerate(mode for mode in matrix.MODES for _ in range(10))
    ]
    dispatch = put(tmp_path / "d80.dispatch.jsonl", cases, lines=True)
    cohort = put(tmp_path / "d80.scoring.jsonl", [dict(row, gold="Scored") for row in cases], lines=True)
    files = {}
    p18 = tmp_path / "P18"
    class_id = "cs-1234567890"
    binding = {
        "class_id": class_id, "worker_source_sha256": H, "model_revision": REV,
        "profile": "vietlawassist-research", "environment": "vla-v3-research",
        "app": P18_APP, "deployment_version": 1, "expires_at_unix": 1800002400,
        "remaining_seconds": 2300,
    }
    identity = {"app": P18_APP, "owner_tag": OWNER, "workspace": binding["profile"],
                "environment": binding["environment"], "metered_start": "0.25"}
    reservation = {**identity, "credits_at_check": "10", "reserved_close_seconds": 60,
                   "expires_at_unix": binding["expires_at_unix"], "seconds": 2400,
                   "worker": {"source_sha256": H, "revision": REV}, "sdk_version": "1.7.0"}
    close = {**identity, "app_id": "ap-1234567890", "stop_confirmed": True, "stop_status": "stopped",
             "deploy_attempted": True, "deploy_completed": True, "deployed_then_stopped": True,
             "failure": None, "billing_status": "recorded", "operator_check_required": False,
             "metered_at_close_subject_to_lag": "0.50", "metered_delta_subject_to_lag": "0.25",
             "time_unix": 1800001800}
    run = {
        "bundle_sha256": matrix.baseline.BUNDLE, "d80_sha256": dispatch,
        "live_binding": binding, "started_utc": "2027-01-15T08:00:40+00:00",
        "roster": [
            {"id": row["id"], "family_id": row["family_id"],
             "question_sha256": matrix.digest(row["question"].encode())} for row in cases
        ],
    }
    observations = [
        {"id": row["id"], "mode": row["mode"], "answer": "Example", "as_of": row["as_of"],
         "model_attempted": i == 0, "answer_source": "llm" if i == 0 else "scope_greeting",
         "status": "complete", "history_saved": True,
         "rpc_calls": int(i == 0), "rpc_completed": int(i == 0)}
        for i, row in enumerate(cases)
    ]
    final = collect_stage(p18, "final", [matrix.p18_baseline.judge_prediction(r, revision=REV)
                                        for r in observations], cases, cohort)
    report = {
        "bundle_sha256": matrix.baseline.BUNDLE, "p18_git_sha": matrix.baseline.P18,
        "d80_sha256": dispatch, "worker_class_id": class_id, "worker_source_sha256": H,
        "worker_model_revision": REV, "fixture": False, "recorded_cases": 80, "acceptance_evidence": True,
        "history_saved": 80, "model_attempted": 1,
        "real_model_rpc_observed": True, "rpc_calls": 1, "rpc_completed": 1,
        "corpus_sha256": H, "judge_predictions_sha256": final["predictions"],
        "status_counts": {"complete": 80},
    }
    files["P18"] = {
        "manifest": put(p18 / "manifest.json", run), "report": put(p18 / "report.json", report),
        "observations": put(p18 / "observations.jsonl", observations, lines=True), "final": final,
        "binding": put(p18 / "binding.json", binding), "reservation": put(p18 / "reservation.json", reservation),
        "close": put(p18 / "close.json", close),
    }
    for arm_number, arm in enumerate(matrix.ARMS[1:], start=1):
        root = tmp_path / arm
        adapter = matrix.digest(arm.encode()) if arm in {"C3", "C4"} else None
        adapter_config = matrix.digest(f"config:{arm}".encode()) if adapter else None
        worker_id = f"ta-123456789{arm_number}"
        lock = {
            "arm": arm, "repository": matrix.REPOSITORY, "revision": REV, "origin": "modal_l4",
            "workspace": "vietlawassist-research", "environment": "vla-v3-research",
            "precision": "bf16", "seed": 3407, "dispatch_sha256": dispatch,
            "rag": arm != "C0", "postcheck": arm in {"C2", "C3", "C4"},
            "training_recipe": {"C3": "SFT", "C4": "RAFT-SFT"}.get(arm), "adapter_sha256": adapter,
            **dict.fromkeys(("base_weights_sha256", "tokenizer_sha256", "decoding_sha256",
                             "software_sha256", "corpus_sha256", "solver_sha256",
                             "prompt_sha256", "postcheck_sha256"), H),
        }
        lock_pin = put(root / "runtime.json", lock)
        predictions = [
            {"id": row["id"], "mode": row["mode"], "answer": "Example",
             "model_attempted": i == 0, "answer_source": "llm" if i == 0 else "scope_greeting",
             "model_revision": REV, "as_of": row["as_of"]}
            for i, row in enumerate(cases)
        ]
        emitted = collect_stage(root, "draft", predictions[:1], cases, cohort)
        final = collect_stage(root, "final", predictions, cases, cohort)
        observations = [
            {
                "id": row["id"], "family_id": row["family_id"], "mode": row["mode"], "as_of": row["as_of"],
                "request_id": f"-{arm}-req-{i:02d}", "origin": "modal_l4", "simulation": False,
                "runtime_sha256": lock_pin, "question_sha256": matrix.digest(row["question"].encode()),
                "worker_container_id": worker_id if i == 0 else None,
                "observed_revision": REV if i == 0 else None,
                "observed_adapter_sha256": adapter if i == 0 else None,
                "observed_adapter_config_sha256": adapter_config if i == 0 else None,
                "http": 200, "model_eligible": i == 0, "answer_source": pred["answer_source"],
                "attempts": ([{"attempt": 1, "prompt_sha256": H, "text_sha256": H, "max_tokens": 2048,
                               "prompt_tokens": 100, "generated_tokens": 10, "finish_reason": "stop",
                               "elapsed_ms": 10.2}] if i == 0 else []),
                "context_sha256": H if i == 0 else None, "solver_result_sha256": H,
                "model_attempts": int(i == 0), "draft": i == 0, "repair": False,
                "draft_sha256": matrix.digest(matrix.json_bytes(pred)) if i == 0 else None,
                "final_sha256": matrix.digest(matrix.json_bytes(pred)),
            }
            for i, (row, pred) in enumerate(zip(cases, predictions, strict=True))
        ]
        files[arm] = {
            "runtime": lock_pin, "draft": emitted, "repair": None, "final": final,
            "observations": put(root / "observations.jsonl", observations, lines=True),
            "provenance": put(root / "provenance.json", {
                "dispatch_sha256": dispatch, "scoring_sha256": cohort, "seed": 3407,
                "package_sha256": H, "package_git": "2" * 40, "git": "3" * 40,
                "worktree_dirty": True,
                "inputs_sha256": H if arm in {"C0", "C1"} else None,
                "adapter_receipt_sha256": matrix.digest(f"receipt:{arm}".encode()) if adapter else None,
                "sources": dict.fromkeys(("dev_matrix", "dev_trace", "dev_worker", "dev_collect",
                                          "dev_adapter", "dev_inputs", "modal_p18", "stage_bundle"), H),
                "p18": {key: pin for key, pin in files["P18"].items() if key != "final"},
            }),
        }
        owner = f"{arm_number:032x}"
        app_id = f"ap-123456789{arm_number}"
        scope = {"app": "vietlaw-d80-research-" + owner, "owner_tag": owner,
                 "workspace": lock["workspace"], "environment": lock["environment"]}
        lease_start = 1800002400 + 7200 * (arm_number - 1)
        planned = {"observed_revision": REV, "precision": "bf16",
                   "observed_adapter_sha256": adapter, "observed_adapter_config_sha256": adapter_config,
                   **dict.fromkeys(("base_weights_sha256", "tokenizer_sha256", "decoding_sha256"), H)}
        identity = {**planned, "app_id": app_id, "worker_container_id": worker_id, "software_sha256": H}
        reservation = {**scope, "seconds": 7200, "expires_at_unix": lease_start + 7200,
                       "checked_credits": "10", "metered_start": "0.50", "expected": planned,
                       "inventory_sha256": dev_collect.INVENTORY}
        close = {**scope, "app_id": app_id, "attached": True, "stop_confirmed": True,
                 "stop_status": "stopped", "tasks": 0, "billing_status": "recorded",
                 "failure": None, "operator_check_required": False,
                 "time_unix": lease_start + 3600, "metered_start": "0.50",
                 "metered_at_close_subject_to_lag": "0.75", "metered_delta_subject_to_lag": "0.25"}
        for label, value in (("reservation", reservation), ("identity", identity), ("close", close)):
            files[arm][label] = put(root / f"{label}.json", value)
        files[arm]["collection"] = put(root / "collection.json", {
            "arm": arm, "simulation": False, "acceptance_evidence": False, "cases": 80,
            "stages": {"draft": 1, "repair": 0, "final": 80}, "http": {"200": 80},
            "attempts": 1, "eligible": 1, "eligible_without_attempt": 0,
            "sources": {"llm": 1, "scope_greeting": 79}, "seed": 3407,
            "oracle_diagnostic_only": False, "provenance_sha256": files[arm]["provenance"],
            "files": {**{key: files[arm][key] for key in ("runtime", "observations")},
                      "draft": {"predictions": emitted["predictions"]},
                      "repair": None, "final": {"predictions": final["predictions"]}},
            "modal": {f"{key}.json": files[arm][key] for key in ("reservation", "identity", "close")},
        })
    return tmp_path, {
        "version": matrix.MATRIX_VERSION, "phase": "D80", "seed": 3407, "arms": files,
        "dispatch_sha256": dispatch, "cohort_sha256": cohort,
        "judge": {"requested_model": JUDGE, "observed_model": JUDGE, "corpus_sha256": [H]},
    }


def assemble(collection):
    root, manifest = collection
    pin = put(root / "matrix.json", manifest)
    return matrix.assemble(root, pin)


def edit(root: Path, name: str, updates: dict, *, lines=True) -> str:
    path = root / name
    raw = path.read_text(encoding="utf-8")
    if lines:
        value = [json.loads(line) for line in raw.splitlines()]
        value[0].update(updates)
    else:
        value = json.loads(raw)
        value.update(updates)
    return put(path, value, lines=lines)


def rebind_collection(root, files, *members):
    """Rehash the outer reference to isolate validation of receipt semantics."""
    report = json.loads((root / "collection.json").read_bytes())
    for member in members:
        if member == "provenance":
            report["provenance_sha256"] = files[member]
        elif member in {"runtime", "observations"}:
            report["files"][member] = files[member]
        elif member in {"reservation", "identity", "close"}:
            report["modal"][f"{member}.json"] = files[member]
        elif member in matrix.STAGES:
            report["files"][member] = {"predictions": files[member]["predictions"]} if files[member] else None
    files["collection"] = put(root / "collection.json", report)


def test_pairs_real_format_by_family_and_stage(collection):
    data, report = assemble(collection)
    assert data["phase"] == "D80"
    assert len(data["arms"]) == 6
    assert all(len(arm["final"]) == 80 for arm in data["arms"].values())
    assert report["stage_metrics"]["C3"]["draft"]["graded"] == 1
    assert report["stage_metrics"]["C3"]["repair"]["observed"] == 0
    assert report["all_d80_arms_graded"] and report["recommended_arm"] == "C2"
    assert report["final_per_mode"]["C3"]["CIVIL_INHERIT"] == {"cases": 10, "successes": 10}
    assert report["descriptive_pairs"]["C2-C1"]["success_delta"] == 0
    assert report["p18_worker_image_verified_by_runner"] is False


@pytest.mark.parametrize(("arm", "member", "updates", "message"), [
    ("P18", "report", {"fixture": True}, "P18 is simulated"),
    ("P18", "report", {"acceptance_evidence": False}, "P18 is simulated"),
    ("P18", "observations", {"history_saved": False}, "P18 is simulated"),
    ("P18", "observations", {"rpc_calls": 2}, "P18 is simulated"),
    ("P18", "close", {"stop_confirmed": False}, "P18.*teardown"),
    ("P18", "close", {"billing_status": "review_required"}, "P18.*teardown"),
    ("P18", "close", {"owner_tag": "0" * 32}, "P18.*teardown"),
    ("P18", "close", {"metered_delta_subject_to_lag": "0.50"}, "P18.*billing"),
    ("P18", "reservation", {"seconds": 60}, "P18.*reservation"),
    ("P18", "binding", {"class_id": "cs-0123456789"}, "P18.*binding"),
    ("C1", "provenance", {"p18": {"close": H}}, "C1.*P18"),
    ("C1", "provenance", {"package_sha256": "f" * 64}, "package"),
    ("C0", "reservation", {"seconds": 7201}, "C0.*lease"),
    ("C0", "reservation", {"checked_credits": "0.3"}, "C0.*billing"),
    ("C0", "reservation", {"checked_credits": True}, "C0.*billing"),
    ("C1", "reservation", {"workspace": "public"}, "C1.*reservation"),
    ("C2", "identity", {"worker_container_id": "ta-0123456789"}, "inconsistent worker"),
    ("C2", "identity", {"observed_adapter_sha256": H}, "C2.*identity"),
    ("C4", "close", {"app_id": "ap-0123456789"}, "C4.*teardown"),
    ("C4", "close", {"tasks": True}, "C4.*teardown"),
    ("C3", "close", {"operator_check_required": True}, "C3.*teardown"),
    ("C4", "close", {"metered_at_close_subject_to_lag": "21.02"}, "C4.*billing"),
    ("C2", "close", {"metered_delta_subject_to_lag": "999"}, "C2.*billing"),
    ("C3", "collection", {"attempts": 2}, "C3.*collection"),
    ("C3", "collection", {"simulation": True}, "C3.*collection"),
    ("C0", "observations", {"simulation": True}, "inconsistent worker"),
    ("C0", "observations", {"as_of": None}, "inconsistent worker"),
    ("C0", "observations", {"as_of": "2026-12-15"}, "inconsistent worker"),
    ("C0", "observations", {"as_of": "2026-12-14T00:00:00Z"}, "inconsistent worker"),
    ("C3", "observations", {"observed_adapter_sha256": H}, "inconsistent worker"),
    ("C3", "observations", {"context_sha256": "a" * 64}, "Controlled context"),
    ("C4", "observations", {"repair": True}, "inconsistent worker"),
    ("C2", "observations", {"final_sha256": H}, "not bound"),
    ("C2", "observations", {"family_id": "a different family"}, "inconsistent worker"),
])
def test_rejects_conflicts_even_if_collection_rehashed(collection, arm, member, updates, message):
    root, manifest = collection
    lines = member == "observations"
    name = f"{member}.{'jsonl' if lines else 'json'}"
    manifest["arms"][arm][member] = edit(root / arm, name, updates, lines=lines)
    if arm != "P18" and member != "collection":
        rebind_collection(root / arm, manifest["arms"][arm], member)
    with pytest.raises(ValueError, match=message):
        assemble(collection)


def test_rejects_byte_mutation_after_pin(collection):
    root, manifest = collection
    edit(root / "C2", "final.grades.jsonl", {"correct": False})
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        assemble(collection)


def test_rejects_missing_p18_receipt_pin(collection):
    _, manifest = collection
    del manifest["arms"]["P18"]["close"]
    with pytest.raises(ValueError, match="P18 evidence incomplete"):
        assemble(collection)


@pytest.mark.parametrize("version", [1, 2])
def test_rejects_legacy_matrix_version(collection, version):
    _, manifest = collection
    manifest["version"] = version
    with pytest.raises(ValueError, match="Complete D80 comparison"):
        assemble(collection)


def test_rejects_dispatched_question_changed_by_scoring_errata(collection):
    root, manifest = collection
    manifest["cohort_sha256"] = edit(root, "d80.scoring.jsonl", {"question": "Different question"})
    with pytest.raises(ValueError, match="errata changed the request"):
        assemble(collection)


def test_rejects_incomplete_matrix(collection):
    _, manifest = collection
    del manifest["arms"]["C3"]
    with pytest.raises(ValueError, match="all six arms"):
        assemble(collection)


def test_real_record_derives_rubric_score_and_canonical_citations(tmp_path):
    case = {
        "id": "d80-alias", "family_id": "family-alias", "mode": "GENERAL_THEORY",
        "question": "What does this provision establish?", "gold": "An explanation.",
        "required_sources": ["example:1", "example_d1"], "rubric": ["Apply provision."],
        "as_of": "2026-12-14", "oracle": {"action": "answer"},
    }
    prediction = {"id": case["id"], "mode": case["mode"], "action": "answer", "answer": "Wrong answer",
                  "model_revision": REV, "citations": ["EXAMPLE_D1"]}
    catalog = SourceCatalog([Source("EXAMPLE_D1", "academic", "Reference.", None, None, True)])
    mapping = {case["id"]: Case.model_validate(case)}
    pins = collect_stage(tmp_path, "final", [prediction], [case], H, catalog=catalog)
    record = json.loads((tmp_path / "final.grades.jsonl").read_text(encoding="utf8"))
    assert "rubric_score" not in record["independent"]
    assert record["rubric_score"] == 9 and record["citations_required"] == 1
    config = {"corpus_sha256": [H], "requested_model": JUDGE, "observed_model": JUDGE}
    grades, _, _ = matrix._stage(tmp_path, "final", pins, set(mapping), mapping, H, config, REV)
    assert grades[0].critical and not grades[0].correct and grades[0].rubric_score == 9


@pytest.mark.parametrize("tamper", [
    {"correct": False},
    {"critical": True},
    {"rubric_score": 10.0},
    {"citations_emitted": 3},
    {"observed_action": "refuse"},
    {"independent": {"rubric_score": 9.0}},
])
def test_grade_aggregate_matches_independent_and_deterministic_evidence(collection, tamper):
    root, manifest = collection
    manifest["arms"]["P18"]["final"]["grades"] = edit(root / "P18", "final.grades.jsonl", tamper)
    with pytest.raises(ValueError, match="unresolved, simulated or mismatched grade"):
        assemble(collection)


def test_manifest_rejects_unrelated_observed_judge_model(collection):
    _, manifest = collection
    manifest["judge"]["observed_model"] = "unrelated-provider-model"
    with pytest.raises(ValueError, match="Judge identity mismatch"):
        assemble(collection)



def test_rejects_close_replaced_without_repinning_collection(collection):
    root, manifest = collection
    closed = json.loads((root / "C2/close.json").read_bytes())
    manifest["arms"]["C2"]["close"] = edit(root / "C2", "close.json",
                                             {"time_unix": closed["time_unix"] + 1}, lines=False)
    with pytest.raises(ValueError, match="C2.*collection"):
        assemble(collection)


def test_rejects_same_modal_app_id_across_arms(collection):
    root, manifest = collection
    pins = manifest["arms"]["C2"]
    for member in ("identity", "close"):
        pins[member] = edit(root / "C2", f"{member}.json", {"app_id": "ap-1234567891"}, lines=False)
        rebind_collection(root / "C2", pins, member)
    with pytest.raises(ValueError, match="Modal app was reused"):
        assemble(collection)



def test_rejects_overlapping_modal_allocations(collection):
    root, manifest = collection
    pins = manifest["arms"]["C1"]
    pins["reservation"] = edit(root / "C1", "reservation.json",
                               {"expires_at_unix": 1800012500}, lines=False)
    pins["close"] = edit(root / "C1", "close.json", {"time_unix": 1800008500}, lines=False)
    for member in ("reservation", "close"):
        rebind_collection(root / "C1", pins, member)
    with pytest.raises(ValueError, match="allocations overlap"):
        assemble(collection)


def test_rejects_absent_pinned_variant_receipt(collection):
    _, manifest = collection
    del manifest["arms"]["C3"]["collection"]
    with pytest.raises(ValueError, match="C3.*incomplete Modal receipts"):
        assemble(collection)
