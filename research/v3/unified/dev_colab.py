"""Validate Colab L4 receipts for the D80 development comparison."""
from io import BytesIO
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from uuid import UUID
from zipfile import BadZipFile, ZipFile

from . import dev_matrix as matrix

VERSION = 4
LABELS = ("C2", "C3-84", "C3-112", "C4-84", "C4-112")
BASELINES = ("P18", "C0", "C1")
NATIVE_FILES = {"result.zip": "result_zip_sha256", "packet.json": "packet_sha256",
                "verification.json": "verification_sha256"}
PINS = {*NATIVE_FILES.values(), "collection_sha256", "packet_zip_sha256"}
CONTROL_FIELDS = ("base_weights_sha256", "tokenizer_sha256", "decoding_sha256", "corpus_sha256",
                  "solver_sha256", "prompt_sha256", "postcheck_sha256", "dispatch_sha256",
                  "revision", "precision", "seed")
TRACE_FIELDS = ("id", "family_id", "mode", "as_of", "predicted_mode", "model_eligible",
                "question_sha256", "context_sha256", "solver_result_sha256")
FIRST_FIELDS = {"prompt_sha256", "max_tokens", "prompt_tokens"}
REQUIRED = {"collection.json", "identity.json", "runtime.json", "worker.log", "observations.jsonl",
            "final.predictions.jsonl"}
OPTIONAL = {"draft.predictions.jsonl", "repair.predictions.jsonl"}


def _sha(value):
    return isinstance(value, str) and matrix.PIN.fullmatch(value) is not None


def load_plan(root, pin):
    plan = matrix.object_at(root, "colab-plan.json", pin)
    matrix.require(set(plan) == {"schema", "stage_manifest_sha256", "stage_git_revision", "controls_sha256",
                                 "judge_calibration_sha256", "selected", "runs", "grading"}
                   and plan["schema"] == "vietlaw-d80-colab-assembly/1"
                   and all(_sha(plan[key]) for key in ("stage_manifest_sha256", "judge_calibration_sha256",
                                                       "controls_sha256"))
                   and matrix.COMMIT.fullmatch(str(plan["stage_git_revision"])) is not None,
                   "Invalid Colab development plan")
    runs = plan["runs"]
    matrix.require(isinstance(runs, dict) and set(runs) == set(LABELS)
                   and all(isinstance(pins, dict) and set(pins) == PINS and all(map(_sha, pins.values()))
                           for pins in runs.values())
                   and all(len({pins[key] for pins in runs.values()}) == len(LABELS) for key in PINS),
                   "Require five full Colab runs with distinct native pins")
    selected = plan["selected"]
    matrix.require(isinstance(selected, dict) and set(selected) == {"C3", "C4"}
                   and all(isinstance(row, dict) and set(row) == {"label", "reason"}
                           and row["label"] in {f"{arm}-84", f"{arm}-112"}
                           and isinstance(row["reason"], str) and 1 <= len(row["reason"].strip()) <= 1000
                           for arm, row in selected.items()), "Document one selected checkpoint per recipe")
    matrix.require(set(plan["grading"]) == set(LABELS), "Require grading pins for every checkpoint")
    return plan


def open_result(raw):
    try:
        with ZipFile(BytesIO(raw)) as zipped:
            entries = zipped.infolist()
            names = {row.filename for row in entries}
            matrix.require(len(entries) == len(names) and REQUIRED <= names <= REQUIRED | OPTIONAL
                           and sum(info.file_size for info in entries) <= matrix.MAX_BYTES
                           and all(0 < info.file_size <= matrix.MAX_BYTES and not info.flag_bits & 1
                                   and stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG)
                                   for info in entries), "Invalid Colab result ZIP inventory")
            return {name: zipped.read(name) for name in names}
    except (BadZipFile, RuntimeError, NotImplementedError, OSError) as exc:
        raise ValueError("Invalid Colab result ZIP") from exc


def _obj(raw):
    obj = matrix.strict_json(raw.decode("utf-8"))
    matrix.require(isinstance(obj, dict), "Expected Colab JSON object")
    return obj


def _check_controls(control, cases):
    rows = control["cases"]
    matrix.require(set(control) == {"schema", "methodology", "cases", "ordered_ids", "runtime"}
                   and control["schema"] == "vla-d80-stage-controls/1"
                   and control["methodology"] == "asgi-first-request-pinned-qwen-tokenizer/1"
                   and control["ordered_ids"] == list(cases) and rows.keys() == cases.keys()
                   and set(control["runtime"]) == set(CONTROL_FIELDS), "Invalid Colab controls roster")
    for key, case in cases.items():
        row, first = rows[key], rows[key]["first"]
        matrix.require(set(row) == {*TRACE_FIELDS, "first"} and row["id"] == key
                       and row["family_id"] == case.family_id and row["mode"] == row["predicted_mode"] == case.mode
                       and row["as_of"] == (case.as_of.isoformat() if case.as_of else None)
                       and row["question_sha256"] == matrix.digest(case.question.encode("utf-8"))
                       and _sha(row["context_sha256"]) and _sha(row["solver_result_sha256"])
                       and row["model_eligible"] is (first is not None)
                       and (first is None or set(first) == FIRST_FIELDS), "Colab controls differ from D80 request")
    matrix.require(sum(row["model_eligible"] for row in rows.values()) == 70, "Require 70 model-eligible D80 cases")


def _check_packet(label, packet, stage_pin, revision, dispatch, controls_pin):
    source, files = packet["sources"], packet["files"]
    matrix.require(packet["schema"] == "vla-colab-d80-packet/2" and packet["label"] == label
                   and packet["acceptance_evidence"] is False
                   and source["stage_sha256"] == files["stage/manifest.json"]["sha256"] == stage_pin
                   and source["code_commit"] == revision and source["dispatch_sha256"] == dispatch
                   and _sha(source["reference_worker_sha256"])
                   and packet["controls_sha256"] == files["controls.json"]["sha256"] == controls_pin
                   and set(packet["dependency_lock_sha256"]) == {"gateway-lock.txt", "inference-lock.txt"}
                   and all(map(_sha, packet["dependency_lock_sha256"].values())),
                   f"{label}: packet belongs to another stage, dispatch or checkpoint")
    names = {"adapter/adapter_model.safetensors": "adapter_sha256",
             "adapter/adapter_config.json": "adapter_config_sha256"}
    present = {name for name in files if name.startswith("adapter/")}
    adapter = packet["adapter"]
    if label == "C2":
        matrix.require(adapter is None and not present, "C2 must use the base model")
        return dict.fromkeys(names.values())
    matrix.require(isinstance(adapter, dict) and adapter["label"] == label and present == names.keys()
                   and type(adapter["step"]) is int and adapter["step"] == int(label.split("-")[1])
                   and adapter["training_origin"] == "modal_v2_t4" and adapter["training_seed"] == 3407
                   and all(_sha(adapter[key]) for key in ("training_receipt_sha256", "checkpoint_sha256"))
                   and adapter["identity"] == {key: files[name]["sha256"] for name, key in names.items()}
                   and all(map(_sha, adapter["identity"].values())), f"{label}: adapter differs from checkpoint")
    return adapter["identity"]


def _uuid(value, hyphens):
    try:
        parsed = UUID(value)
        return parsed.version == 4 and value == (str(parsed) if hyphens else parsed.hex)
    except (ValueError, TypeError, AttributeError):
        return False


def _worker(label, receipt, packet, wrapper, stage, controls, runtime, adapter):
    from . import dev_collect, dev_worker

    identity, sw = wrapper["identity"], wrapper["software"]
    shared = controls["runtime"]
    expected = {
        "provider": "colab", "worker_container_id": "colab-" + receipt["run"], "precision": "bf16",
        "observed_revision": dev_worker.REVISION, "observed_adapter_sha256": adapter["adapter_sha256"],
        "observed_adapter_config_sha256": adapter["adapter_config_sha256"],
        **{key: shared[key] for key in matrix.RUNTIME_PINS if key != "software_sha256"},
        "software_sha256": matrix.digest(dev_worker.canonical(sw)),
    }
    matrix.require(all(key in identity and identity[key] == value for key, value in expected.items())
                   and sw["provider"] == "colab" and sw["gpu"] == "NVIDIA L4" and sw["cuda"] == "12.4"
                   and sw["versions"] == dev_worker.VERSIONS and sw["python"].startswith("3.12.")
                   and sw["implementation_sha256"] == packet["files"]["colab_worker.py"]["sha256"]
                   and sw["reference_source"] == packet["sources"]["reference_worker_sha256"],
                   f"{label}: Colab worker does not match the registered L4 runtime")
    session = dev_collect.Session(identity, 3407, None)
    calculated = dev_collect.runtime(label.split("-")[0], stage, session)
    calculated.update(origin="colab_l4", hosted_provider="colab", workspace=None, environment=None)
    matrix.require(runtime == calculated and all(_sha(runtime[key]) for key in matrix.RUNTIME_PINS)
                   and shared == {key: runtime[key] for key in CONTROL_FIELDS},
                   f"{label}: different clean stage or runtime controls")
    return identity


def _check_rows(label, receipt, rows, control, runtime_pin, identity):
    matrix.require(list(rows) == control["ordered_ids"], f"{label}: incomplete observation roster")
    expected = {stage: set() for stage in matrix.STAGES}
    for key, row in rows.items():
        known = control["cases"][key]
        count, calls = row["model_attempts"], row["attempts"]
        worker_fields = ("worker_container_id", "observed_revision", "observed_adapter_sha256",
                         "observed_adapter_config_sha256")
        matrix.require(_uuid(row["request_id"], True) and row["origin"] == "colab_l4"
                       and row["simulation"] is False and type(row["http"]) is int and row["http"] == 200
                       and row["runtime_sha256"] == runtime_pin
                       and all(row[field] == known[field] for field in TRACE_FIELDS)
                       and type(row["model_eligible"]) is bool and type(count) is int and 0 <= count <= 2
                       and row["model_eligible"] is bool(count) and matrix._attempt_receipts_match(calls, count)
                       and all(row[field] == (identity[field] if count else None) for field in worker_fields)
                       and (not count or all(calls[0][field] == known["first"][field] for field in FIRST_FIELDS))
                       and row["attempt_capture"] == matrix.ATTEMPT_CAPTURE
                       and all("capture" in call for call in calls)
                       and all(type(row[stage]) is bool for stage in matrix.ATTEMPT_STAGES),
                       f"{label}: Colab inference, first request or capture receipt differs")
        expected["final"].add(key)
        for index, (stage, source) in enumerate(zip(matrix.ATTEMPT_STAGES, ("llm", "llm_repaired"))):
            capture = calls[index]["capture"] if count > index else None
            matrix.require(row[stage] is bool(capture and capture["state"] == "visible")
                           and (row["answer_source"] == source) is bool(capture and capture["decision"] == "accepted")
                           and (stage != "repair" or not row[stage] or row["draft"]),
                           f"{label}: model capture differs from published stage")
            if row[stage]:
                expected[stage].add(key)
    matrix.require(bool(expected["draft"]), f"{label}: no actual model drafts")
    totals = {"http": {"200": 80}, "eligible_without_attempt": 0, **receipt}
    matrix._check_variant_totals(label, totals, rows, expected)
    return expected


def _native_run(folder, label, pins, plan, stage, control, dispatch):
    proof = matrix.object_at(folder, "verification.json", pins["verification_sha256"])
    packet = matrix.object_at(folder, "packet.json", pins["packet_sha256"])
    raw = open_result(matrix.read(folder, "result.zip", pins["result_zip_sha256"]))
    receipt_bytes = raw.pop("collection.json")
    receipt = _obj(receipt_bytes)
    matrix.require(matrix.digest(receipt_bytes) == pins["collection_sha256"]
                   and receipt["files"] == {name: matrix.digest(blob) for name, blob in raw.items()},
                   f"{label}: collection does not bind the native result files")
    stage_pin, git_revision = plan["stage_manifest_sha256"], plan["stage_git_revision"]
    scope = {
        "label": label, "scope": "development_full", "cases": 80, "eligible": 70, "origin": "colab_l4",
        "acceptance_evidence": False, "controls_sha256": plan["controls_sha256"],
        "base_stage_sha256": stage_pin, "stage_git_revision": git_revision, "packet_sha256": pins["packet_sha256"],
    }
    matrix.require(all(key in receipt and matrix.json_bytes(receipt[key]) == matrix.json_bytes(value)
                       for key, value in scope.items())
                   and receipt["schema"] == "vietlaw-d80-colab-development/2" and receipt["simulation"] is False
                   and receipt["seed"] == 3407 and receipt["matched_stage_inputs"] == 80
                   and receipt["attempt_capture"] == matrix.ATTEMPT_CAPTURE and "grading" not in receipt
                   and all(type(receipt[k]) is int for k in ("started_at_unix", "finished_at_unix"))
                   and 0 < receipt["finished_at_unix"] - receipt["started_at_unix"] <= 7230
                   and _uuid(receipt["run"], False) and receipt["gateway"]["python"].startswith("3.11."),
                   f"{label}: require a full clean-stage Colab receipt")
    adapter = _check_packet(label, packet, stage_pin, git_revision, dispatch, plan["controls_sha256"])
    wrapper, runtime = _obj(raw["identity.json"]), _obj(raw["runtime.json"])
    identity = _worker(label, receipt, packet, wrapper, stage, control, runtime, adapter)
    native_proof = {
        **scope, **{key: pins[key] for key in PINS - {"verification_sha256"}},
        "attempts": receipt["attempts"], "software_sha256": identity["software_sha256"],
    }
    matrix.require(all(key in proof and matrix.json_bytes(proof[key]) == matrix.json_bytes(value)
                       for key, value in native_proof.items()), f"{label}: native verification does not match result")
    rows = matrix.table(raw["observations.jsonl"], context=label)
    expected = _check_rows(label, receipt, rows, control, receipt["files"]["runtime.json"], identity)
    matrix.require({f"{name}.predictions.jsonl" for name, ids in expected.items() if ids}
                   == {name for name in raw if name.endswith(".predictions.jsonl")},
                   f"{label}: prediction stages differ from capture")
    return (packet, receipt, wrapper, runtime, rows, expected, raw)


def _score(root, label, native, cases, judge, pins):
    _, receipt, _, runtime, rows, expected, raw = native
    emitted = {stage for stage, ids in expected.items() if ids}
    matrix.require(set(pins) == emitted, f"{label}: require grade pins for every visible stage")
    files = {}
    with TemporaryDirectory() as scratch:
        temp = Path(scratch)
        for stage in matrix.STAGES:
            grade = root / stage
            if stage not in emitted:
                matrix.require(not grade.exists() and not grade.is_symlink(), f"{label}: grades for absent stage")
                files[stage] = None
                continue
            pred = f"{stage}.predictions.jsonl"
            (temp / pred).write_bytes(raw[pred])
            matrix.require(set(pins[stage]) == {"grades", "summary"}, f"{label}: invalid grade pins")
            files[stage] = {"predictions": receipt["files"][pred], **pins[stage]}
            for kind, filename in (("grades", "grades.jsonl"), ("summary", "summary.json")):
                (temp / f"{stage}.{filename}").write_bytes(matrix.read(grade, filename, pins[stage][kind]))
        scores = matrix._grade_variant(temp, label, files, cases, judge, runtime, rows, expected, matrix.ATTEMPT_CAPTURE)
    return matrix.ArmScores(runtime_sha256=receipt["files"]["runtime.json"], **scores)


def _paired(native):
    control_packet, control_receipt, control_worker, *_ = native["C2"]
    runs = set()
    by_pin = {key: set() for key in ("checkpoint_sha256", "training_receipt_sha256", "adapter_sha256")}
    for label, (packet, receipt, worker, *_) in native.items():
        matrix.require(worker["software"] == control_worker["software"]
                       and receipt["gateway"] == control_receipt["gateway"]
                       and packet["dependency_lock_sha256"] == control_packet["dependency_lock_sha256"]
                       and packet["files"]["colab_gateway.py"] == control_packet["files"]["colab_gateway.py"],
                       "Colab runs used different software or dependency locks")
        matrix.require(receipt["run"] not in runs, "A Colab run identity was reused")
        runs.add(receipt["run"])
        if label != "C2":
            adapter = packet["adapter"]
            for key, seen in by_pin.items():
                value = adapter["identity"][key] if key == "adapter_sha256" else adapter[key]
                matrix.require(value not in seen, "A checkpoint, training receipt, or adapter was reused")
                seen.add(value)


def _baseline_scores(root, baselines, cases, dispatch, judge, plan, control):
    p18 = baselines["P18"]
    scores, runtimes, requests, receipts = {}, {}, [], []
    scores["P18"], runtimes["P18"] = matrix._p18(root / "P18", p18, cases, dispatch, judge)
    p18_pins = {key: p18[key] for key in matrix.P18_RESULTS.keys() | matrix.P18_RECEIPTS.keys()}
    p18_close = matrix.object_at(root / "P18", "close.json", p18["close"])
    fields = ("repository", "revision", "precision", "base_weights_sha256", "tokenizer_sha256", "decoding_sha256")
    for arm in ("C0", "C1"):
        folder, files = root / arm, baselines[arm]
        p = matrix.object_at(folder, "provenance.json", files["provenance"])
        matrix.require(p["package_sha256"] == plan["stage_manifest_sha256"]
                       and p["package_git"] == plan["stage_git_revision"] and p["worktree_dirty"] is False,
                       f"{arm}: Modal run differs from the pinned clean stage")
        score, runtime, rows, receipt = matrix._variant(folder, arm, files, cases, dispatch, judge, 3407, p18_pins)
        matrix.require(all(runtime[key] == control[key] for key in fields), "Modal base model differs from Colab")
        scores[arm], runtimes[arm] = score, runtime
        requests.extend(row["request_id"] for row in rows.values())
        receipts.append(receipt)
    first, last = sorted(receipts, key=lambda run: run["started_at"])
    matrix.require(len({p18_close["app_id"], first["app_id"], last["app_id"]}) == 3
                   and first["app"] != last["app"] and first["worker_container_id"] != last["worker_container_id"]
                   and p18_close["time_unix"] <= first["started_at"] <= first["stopped_at"] <= last["started_at"]
                   and first["inputs_sha256"] == last["inputs_sha256"]
                   and runtimes["C0"]["software_sha256"] == runtimes["C1"]["software_sha256"],
                   "Modal baseline receipts overlap or differ in prepared inputs or software")
    return scores, runtimes, requests


def _descriptive(scores):
    pairs = [("C1", "C0"), ("C2", "C1"), ("C2", "P18")]
    pairs.extend((label, "C2") for label in LABELS if label != "C2")
    pairs.extend((c4, c3) for c4 in ("C4-84", "C4-112") for c3 in ("C3-84", "C3-112"))
    indexed = {arm: {row.family_id: row for row in score.final} for arm, score in scores.items()}
    result = {}
    for after, before in pairs:
        matrix.require(indexed[before].keys() == indexed[after].keys(), "Different families in paired scores")
        differences = [int(indexed[after][family].success) - int(row.success)
                       for family, row in indexed[before].items()]
        result[f"{after}-{before}"] = {"paired_families": len(differences), "gains": differences.count(1),
                                      "losses": differences.count(-1), "success_delta": sum(differences) / len(differences)}
    return result


def assemble(root, manifest, manifest_pin):
    from . import dev_collect, stage_bundle
    from .comparison import _stage
    from .judge_remote import ensure_independent

    dispatch, cohort = manifest["dispatch_sha256"], manifest["cohort_sha256"]
    judge, baselines = manifest["judge"], manifest["arms"]
    matrix.require(set(manifest) == {"phase", "version", "seed", "dispatch_sha256", "cohort_sha256",
                                    "judge", "arms", "colab_plan_sha256"}
                   and type(manifest["version"]) is int and manifest["version"] == VERSION
                   and manifest["phase"] == "D80" and type(manifest["seed"]) is int and manifest["seed"] == 3407
                   and (dispatch, cohort) == (dev_collect.DISPATCH, dev_collect.SCORING)
                   and set(baselines) == set(BASELINES), "Invalid Colab development matrix or D80 cohort")
    plan = load_plan(root, manifest["colab_plan_sha256"])
    stage = matrix.object_at(root, "stage-manifest.json", plan["stage_manifest_sha256"])
    matrix.require(stage["schema"] == stage_bundle.SCHEMA and stage["purpose"] == "local-preflight"
                   and stage["deployment_authorized"] is False
                   and stage["source"] == {"git_revision": plan["stage_git_revision"], "worktree_dirty": False},
                   "Colab development requires a pinned clean stage")
    matrix.require(set(judge) == {"requested_model", "observed_model", "corpus_sha256"}
                   and isinstance(judge["corpus_sha256"], list) and judge["corpus_sha256"]
                   and all(map(_sha, judge["corpus_sha256"])), "Pinned judge source catalogs required")
    cal = matrix.object_at(root, "judge-calibration.json", plan["judge_calibration_sha256"])
    counts = cal["calibration_successes"]
    matrix.require(cal["calibration_passed"] is True and cal["acceptance_evidence"] is False
                   and cal["model_observed"] == judge["observed_model"] == judge["requested_model"]
                   and _sha(cal["receipt_sha256"]) and _sha(cal["responses_sha256"])
                   and all(type(counts[key]) is int for key in ("reviewed", "injected", "fabricated"))
                   and counts["reviewed"] in (7, 8) and counts["injected"] == counts["fabricated"] == 8,
                   "Colab development requires the independent model's blind calibration")
    ensure_independent(judge["observed_model"], matrix.REPOSITORY, None)
    judge = {**judge, "cohort_sha256": cohort}
    cases = matrix.roster(matrix.read(root, "d80.dispatch.jsonl", dispatch), matrix.read(root, "d80.scoring.jsonl", cohort))
    controls = matrix.object_at(root, "stage-controls.json", plan["controls_sha256"])
    _check_controls(controls, cases)
    native = {label: _native_run(root / "colab" / label, label, pins, plan, stage, controls, dispatch)
              for label, pins in plan["runs"].items()}
    _paired(native)
    baseline, runtimes, requests = _baseline_scores(root, baselines, cases, dispatch, judge, plan, native["C2"][3])
    requests += [row["request_id"] for run in native.values() for row in run[4].values()]
    matrix.require(len(set(requests)) == len(requests), "A request identity was reused across arms")
    scores = {label: _score(root / "colab" / label, label, run, cases, judge, plan["grading"][label])
              for label, run in native.items()}
    selected = {arm: row["label"] for arm, row in plan["selected"].items()}
    model = matrix.ResearchInput(phase="D80", cohort_sha256=cohort, seed=3407, arms={
        **baseline, "C2": scores["C2"], **{arm: scores[label] for arm, label in selected.items()},
    })
    report = matrix.compare_arms(model)
    matrix.require(report["all_d80_arms_graded"], "D80 grading incomplete")
    choice, candidate_pin = report["recommended_arm"], report["recommended_runtime_sha256"]
    evidence = {
        "schema": "vietlaw-colab-development-matrix/1", "phase": "D80", "dispatch_sha256": dispatch,
        "cohort_sha256": cohort, "seed": 3407, "stage_manifest_sha256": plan["stage_manifest_sha256"],
        "stage_git_revision": plan["stage_git_revision"], "collection_sha256": manifest_pin,
        "acceptance_evidence": False, "provenance": {**dict.fromkeys(BASELINES, "modal_l4"),
                                                      **dict.fromkeys(LABELS, "colab_l4")},
        "judge": judge, "selected": plan["selected"],
    }
    return {**evidence, "score_sets": {label: row.model_dump(mode="json")
                                      for label, row in {**baseline, **scores}.items()}}, {
        **report, **evidence, "development_candidate": selected.get(choice, choice),
        "candidate_runtime_sha256": candidate_pin, "recommended_arm": None, "recommended_runtime_sha256": None,
        "runs": plan["runs"], "descriptive_pairs": _descriptive({**baseline, **scores}),
        "runtimes": {**runtimes, **{label: run[3] for label, run in native.items()}},
        "all_checkpoint_stages": {label: {name: _stage(getattr(score, name)) for name in matrix.STAGES}
                                  for label, score in scores.items()},
    }
