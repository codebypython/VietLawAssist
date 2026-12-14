"""The hosted development path needs its own receipt and release boundary."""
from io import BytesIO
import json
import shutil
from uuid import UUID
from zipfile import ZipFile

import pytest

from engine.tests.test_v3_dev_matrix import H, JUDGE, collect_stage, collection, edit, put, rebind_collection
from research.v3.unified import dev_assemble, dev_collect, dev_matrix as matrix, dev_worker
from research.v3.unified.dev_trace import ATTEMPT_CAPTURE

LABELS = ("C2", "C3-84", "C3-112", "C4-84", "C4-112")
COMMIT = "6" * 40
RUNTIME_CONTROLS = (
    "base_weights_sha256", "tokenizer_sha256", "decoding_sha256", "corpus_sha256",
    "solver_sha256", "prompt_sha256", "postcheck_sha256", "dispatch_sha256",
    "revision", "precision", "seed",
)


def _json(path):
    return json.loads(path.read_bytes())


def _table(path):
    return matrix.table(path.read_bytes(), context=path.name)


def _write(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return matrix.digest(body)


@pytest.fixture
def hosted(collection, monkeypatch):
    root, manifest = collection
    monkeypatch.setattr(dev_collect, "DISPATCH", manifest["dispatch_sha256"])
    monkeypatch.setattr(dev_collect, "SCORING", manifest["cohort_sha256"])
    monkeypatch.setattr(dev_worker, "REVISION", _json(root / "C2/runtime.json")["revision"])
    cases = _table(root / "d80.dispatch.jsonl")
    stage = _stage_fixture(root)
    for name in ("C0", "C1"):
        files = manifest["arms"][name]
        files["provenance"] = edit(root / name, "provenance.json", {
            "package_sha256": stage, "package_git": COMMIT, "worktree_dirty": False,
        }, lines=False)
        rebind_collection(root / name, files, "provenance")
    calibration = put(root / "judge-calibration.json", {
        "calibration_passed": True, "acceptance_evidence": False, "model_observed": JUDGE,
        "receipt_sha256": H, "responses_sha256": H,
        "calibration_successes": {"reviewed": 7, "injected": 8, "fabricated": 8},
    })
    control = make_runs(root, cases, stage, manifest)
    plan = {
        "schema": "vietlaw-d80-colab-assembly/1", "stage_manifest_sha256": stage,
        "stage_git_revision": COMMIT, "judge_calibration_sha256": calibration,
        "controls_sha256": control, "runs": {}, "grading": {},
        "selected": {"C3": {"label": "C3-84", "reason": "Recorded validation decision."},
                     "C4": {"label": "C4-112", "reason": "Recorded validation decision."}},
    }
    for label in LABELS:
        plan["runs"][label] = _repack(root, label)
        native = root / "colab" / label / "native"
        plan["grading"][label] = {}
        for stage_name in ("draft", "final"):
            temp = root / "synthetic-grades" / label / stage_name
            grades = collect_stage(temp, stage_name, list(_table(native / f"{stage_name}.predictions.jsonl").values()),
                                   list(cases.values()), manifest["cohort_sha256"])
            destination = root / "colab" / label / stage_name
            _write(destination / "grades.jsonl", (temp / f"{stage_name}.grades.jsonl").read_bytes())
            _write(destination / "summary.json", (temp / f"{stage_name}.summary.json").read_bytes())
            plan["grading"][label][stage_name] = {kind: grades[kind] for kind in ("grades", "summary")}
    manifest["arms"] = {name: manifest["arms"][name] for name in ("P18", "C0", "C1")}
    manifest["version"] = 4
    manifest["colab_plan_sha256"] = put(root / "colab-plan.json", plan)
    return root, manifest, plan


def _stage_fixture(root):
    return put(root / "stage-manifest.json", {
        "schema": "vietlaw-staging-preflight-v1", "purpose": "local-preflight",
        "deployment_authorized": False, "source": {"git_revision": COMMIT, "worktree_dirty": False},
        "corpora": {"academic": {"sha256": H}, "legal": {"sha256": H}},
        "files": {name + ".py": {"sha256": H} for name in
                  ("app", "prompts", "evidence_packing", "v3_chat", "model_review", "quotation_check")},
    })


def _worker(label, stage_no, template, stage_doc):
    adapter = None
    if label != "C2":
        adapter = {
            "label": label, "step": int(label.split("-")[1]), "training_origin": "modal_v2_t4",
            "training_seed": 3407, "identity": {"adapter_sha256": matrix.digest(label.encode()),
            "adapter_config_sha256": H}, "checkpoint_sha256": matrix.digest(f"check:{label}".encode()),
            "training_receipt_sha256": matrix.digest(f"receipt:{label}".encode()),
        }
    software = {
        "engine": "vllm", "reference_source": H, "implementation_sha256": H,
        "provider": "colab", "gpu": "NVIDIA L4", "cuda": "12.4",
        "versions": dev_worker.VERSIONS, "python": "3.12.8",
    }
    run = UUID(int=stage_no + 1, version=4).hex
    identity = {
        "provider": "colab", "worker_container_id": "colab-" + run,
        "observed_revision": template["revision"], "precision": "bf16",
        "observed_adapter_sha256": adapter["identity"]["adapter_sha256"] if adapter else None,
        "observed_adapter_config_sha256": H if adapter else None,
        "base_weights_sha256": H, "tokenizer_sha256": H, "decoding_sha256": H,
        "software_sha256": matrix.digest(dev_worker.canonical(software)),
    }
    lock = dev_collect.runtime(label.split("-")[0], stage_doc,
                               dev_collect.Session(identity, 3407, None))
    return adapter, run, {"identity": identity, "software": software}, {
        **lock, "origin": "colab_l4", "hosted_provider": "colab", "environment": None, "workspace": None,
    }


def make_runs(root, cases, stage, manifest):
    source = root / "C2"
    original = _table(source / "observations.jsonl")
    orig_runtime = _json(source / "runtime.json")
    preds = _table(source / "final.predictions.jsonl")
    original_draft = _table(source / "draft.predictions.jsonl")
    captures = {}
    first = next(iter(cases))
    for index, (key, row) in enumerate(original.items()):
        row["model_eligible"] = index < 70
        row["predicted_mode"] = cases[key]["mode"]
        row["context_sha256"] = H
        calls = [dict(original[first]["attempts"][0])] if row["model_eligible"] else []
        if calls:
            call = calls[0]
            state = "visible" if key == first else "markup_or_whitespace"
            text_sha = matrix.digest(b"Example") if state == "visible" else None
            call["text_sha256"] = matrix.digest(b"Example")
            call["capture"] = {
                "stage": "draft", "state": state, "decision": ("accepted" if key == first else state),
                "audit_issues": [], "stream_error": None, "raw_bytes": 7,
                "raw_sha256": call["text_sha256"], "visible_sha256": text_sha,
            }
        captures[key] = calls
    control_doc = {
        "schema": "vla-d80-stage-controls/1", "methodology": "asgi-first-request-pinned-qwen-tokenizer/1",
        "ordered_ids": list(cases),
        "cases": {key: {
            **{k: row[k] for k in ("id", "family_id", "mode", "as_of", "predicted_mode",
                                   "model_eligible", "question_sha256", "context_sha256", "solver_result_sha256")},
            "first": {k: captures[key][0][k] for k in ("prompt_sha256", "max_tokens", "prompt_tokens")}
            if captures[key] else None,
        } for key, row in original.items()},
    }
    stage_doc = _json(root / "stage-manifest.json")
    for index, label in enumerate(LABELS):
        adapter, run, wrapper, lock = _worker(label, index, orig_runtime, stage_doc)
        control_doc["runtime"] = {k: lock[k] for k in RUNTIME_CONTROLS}
        control = put(root / "stage-controls.json", control_doc)
        sub = root / "colab" / label
        run_evidence = sub / "native"
        lock_pin = put(run_evidence / "runtime.json", lock)
        put(run_evidence / "identity.json", wrapper)
        _write(run_evidence / "worker.log", b"worker stopped\n")
        rows = []
        for rowno, (key, base) in enumerate(original.items()):
            calls = captures[key]
            worker = wrapper["identity"]
            pred = preds[key]
            row = {**base, "request_id": str(UUID(int=index * 100 + rowno + 1, version=4)),
                   "origin": "colab_l4", "runtime_sha256": lock_pin, "attempts": calls,
                   "model_attempts": len(calls), "attempt_capture": ATTEMPT_CAPTURE,
                   "final_sha256": matrix.digest(matrix.json_bytes({**pred, "model_attempted": bool(calls)}))}
            for field in ("worker_container_id", "observed_revision", "observed_adapter_sha256",
                          "observed_adapter_config_sha256"):
                row[field] = worker[field] if calls else None
            rows.append(row)
        put(run_evidence / "observations.jsonl", rows, lines=True)
        put(run_evidence / "draft.predictions.jsonl", list(original_draft.values()), lines=True)
        put(run_evidence / "final.predictions.jsonl", [
            {**pred, "model_attempted": bool(captures[key])} for key, pred in preds.items()], lines=True)
        files = {"stage/manifest.json": {"sha256": stage}, "controls.json": {"sha256": control},
                 "colab_worker.py": {"sha256": H}, "colab_gateway.py": {"sha256": H}}
        if adapter:
            files.update({"adapter/adapter_model.safetensors": {"sha256": adapter["identity"]["adapter_sha256"]},
                          "adapter/adapter_config.json": {"sha256": adapter["identity"]["adapter_config_sha256"]}})
        packet = put(sub / "packet.json", {
            "schema": "vla-colab-d80-packet/2", "label": label, "acceptance_evidence": False,
            "sources": {"dispatch_sha256": manifest["dispatch_sha256"], "code_commit": COMMIT,
                        "stage_sha256": stage, "reference_worker_sha256": H},
            "controls_sha256": control, "adapter": adapter, "files": files, "dependency_lock_sha256": {
                "gateway-lock.txt": H, "inference-lock.txt": H},
        })
        put(run_evidence / "collection.json", {
            "schema": "vietlaw-d80-colab-development/2", "origin": "colab_l4", "simulation": False,
            "acceptance_evidence": False, "label": label, "seed": 3407, "packet_sha256": packet,
            "base_stage_sha256": stage, "stage_git_revision": COMMIT, "controls_sha256": control,
            "matched_stage_inputs": 80, "scope": "development_full", "cases": 80, "eligible": 70,
            "run": run, "started_at_unix": 1000 + index * 1000, "finished_at_unix": 1500 + index * 1000,
            "attempt_capture": ATTEMPT_CAPTURE, "attempts": 70, "gateway": {"python": "3.11.8", "packages": {}},
            "stages": {"draft": 1, "repair": 0, "final": 80},
            "sources": {"llm": 1, "scope_greeting": 79},
        })
    return control


def _repack(root, label):
    folder = root / "colab" / label
    native = folder / "native"
    receipt = _json(native / "collection.json")
    receipt["files"] = {file.name: matrix.digest(file.read_bytes()) for file in native.iterdir()
                        if file.name != "collection.json"}
    collection_pin = put(native / "collection.json", receipt)
    archive = BytesIO()
    with ZipFile(archive, "w") as zipped:
        for file in native.iterdir():
            zipped.writestr(file.name, file.read_bytes())
    result = _write(folder / "result.zip", archive.getvalue())
    pins = {
        "collection_sha256": collection_pin, "result_zip_sha256": result,
        "packet_sha256": matrix.digest((folder / "packet.json").read_bytes()),
        "packet_zip_sha256": matrix.digest(label.encode()),
    }
    extract = {key: receipt[key] for key in ("label", "scope", "cases", "eligible", "attempts", "origin",
                                            "acceptance_evidence", "controls_sha256", "base_stage_sha256",
                                            "stage_git_revision")}
    verify = put(folder / "verification.json", {**pins, **extract,
        "software_sha256": _json(native / "runtime.json")["software_sha256"],
    })
    return {**pins, "verification_sha256": verify}


def _pin(root, manifest, plan):
    manifest["colab_plan_sha256"] = put(root / "colab-plan.json", plan)
    return put(root / "matrix.json", manifest)


def test_release_call_cannot_read_hosted_matrix(hosted):
    root, manifest, plan = hosted
    with pytest.raises(ValueError, match="Colab development"):
        matrix.assemble(root, _pin(root, manifest, plan))


def test_incomplete_and_unqualified_matrix_stops_before_grading(hosted):
    root, manifest, plan = hosted
    missing = plan["runs"].pop("C4-84")
    with pytest.raises(ValueError, match="five full Colab runs"):
        matrix.assemble(root, _pin(root, manifest, plan), allow_colab_development=True)
    plan["runs"]["C4-84"] = missing
    plan["judge_calibration_sha256"] = edit(root, "judge-calibration.json", {
        "calibration_successes": {"reviewed": 6, "injected": 8, "fabricated": 2},
    }, lines=False)
    with pytest.raises(ValueError, match="blind calibration"):
        matrix.assemble(root, _pin(root, manifest, plan), allow_colab_development=True)


def test_raw_archive_or_stage_cannot_be_replaced(hosted):
    root, manifest, plan = hosted
    pin = _pin(root, manifest, plan)
    (root / "colab/C3-84/result.zip").write_bytes(b"wrong bytes")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        matrix.assemble(root, pin, allow_colab_development=True)


def test_colab_plan_incomplete_leaves_no_destination(hosted):
    root, manifest, plan = hosted
    plan["runs"].pop("C4-84")
    revision = put(root / "colab-plan.json", plan)
    dest = root / "new-collection"
    with pytest.raises((ValueError, OSError), match="five full Colab runs"):
        dev_assemble.package(
            dispatch=root / "d80.dispatch.jsonl", dispatch_sha256=manifest["dispatch_sha256"],
            scoring=root / "d80.scoring.jsonl", scoring_sha256=manifest["cohort_sha256"],
            p18_results=root, variants=root, grades=root, output=dest, seed=3407,
            judge_model=JUDGE, observed_judge_model=JUDGE, corpus_sha256=[H],
            colab_evidence=root, colab_plan_sha256=revision,
        )
    assert not dest.exists()


def test_full_colab_matrix_reruns_natively_and_preserves_boundary(hosted):
    from pydantic import ValidationError

    root, manifest, plan = hosted
    evidence, report = matrix.assemble(root, _pin(root, manifest, plan), allow_colab_development=True)
    assert report["all_d80_arms_graded"] is True
    assert report["acceptance_evidence"] is False
    assert report["development_candidate"] == "C2"
    assert report["recommended_arm"] is None
    assert report["provenance"]["C0"] == "modal_l4"
    assert set(report["all_checkpoint_stages"]) == set(LABELS)
    assert len(report["descriptive_pairs"]) == 11
    assert all(report["provenance"][label] == "colab_l4" for label in LABELS)
    with pytest.raises(ValidationError):
        matrix.ResearchInput.model_validate(evidence)


@pytest.mark.parametrize(("mutate", "expected"), [
    ({"scope": "probe", "cases": 8}, "require a full clean-stage Colab receipt"),
    ({"base_stage_sha256": "7" * 64}, "require a full clean-stage Colab receipt"),
    ({"simulation": True}, "require a full clean-stage Colab receipt"),
])
def test_rejects_new_pins_on_cross_stage_probe_or_simulation(hosted, mutate, expected):
    root, manifest, plan = hosted
    label = "C4-84"
    file = root / "colab" / label / "native" / "collection.json"
    put(file, {**_json(file), **mutate})
    plan["runs"][label] = _repack(root, label)
    with pytest.raises(ValueError, match=expected):
        matrix.assemble(root, _pin(root, manifest, plan), allow_colab_development=True)


def test_rejects_new_pins_on_changed_first_request(hosted):
    root, manifest, plan = hosted
    label = "C4-112"
    file = root / "colab" / label / "native" / "observations.jsonl"
    rows = list(_table(file).values())
    rows[0]["attempts"][0]["max_tokens"] -= 1
    put(file, rows, lines=True)
    plan["runs"][label] = _repack(root, label)
    with pytest.raises(ValueError, match="first request"):
        matrix.assemble(root, _pin(root, manifest, plan), allow_colab_development=True)


def test_rejects_replaced_grade_with_original_plan_pin(hosted):
    root, manifest, plan = hosted
    file = root / "colab/C4-84/draft/summary.json"
    put(file, {**_json(file), "smoke": True})
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        matrix.assemble(root, _pin(root, manifest, plan), allow_colab_development=True)


def test_package_cli_uses_original_receipts_and_reproduces(hosted, capsys):
    root, manifest, plan = hosted
    grades = root / "grade-input"
    for arm, pins in manifest["arms"].items():
        for stage in matrix.STAGES:
            if pins.get(stage) is None:
                continue
            target = grades / arm / stage
            target.mkdir(parents=True)
            for kind in ("grades.jsonl", "summary.json"):
                shutil.copyfile(root / arm / f"{stage}.{kind}", target / kind)
    for label in LABELS:
        for stage in plan["grading"][label]:
            shutil.copytree(root / "colab" / label / stage, grades / label / stage)
    results = root / "p18-results" / "results"
    results.mkdir(parents=True)
    for name in matrix.P18_RESULTS.values():
        shutil.copyfile(root / "P18" / name, results / name)
    for name in matrix.P18_RECEIPTS.values():
        shutil.copyfile(root / "P18" / name, results.parent / name)
    shutil.copyfile(root / "P18/final.predictions.jsonl", results / "judge-predictions.jsonl")
    output = root / "published-development"
    plan_pin = put(root / "colab-plan.json", plan)
    args = [
        "--dispatch", str(root / "d80.dispatch.jsonl"), "--dispatch-sha256", manifest["dispatch_sha256"],
        "--scoring", str(root / "d80.scoring.jsonl"), "--scoring-sha256", manifest["cohort_sha256"],
        "--p18-results", str(results), "--variants", str(root), "--grades", str(grades),
        "--seed", "3407", "--judge-model", JUDGE, "--observed-judge-model", JUDGE, "--corpus-sha256", H,
        "--colab-evidence", str(root), "--colab-plan-sha256", plan_pin, "--output", str(output),
    ]
    assert dev_assemble.main(args) == 0
    pin = capsys.readouterr().out.strip()
    assert pin == matrix.digest((output / "matrix.json").read_bytes())
    replay = root / "matrix-output"
    assert matrix.main([str(output), "--manifest-sha256", pin, "--output", str(replay), "--colab-development"]) == 0
    assert (replay / "comparison-input.json").read_bytes() == (output / "comparison-input.json").read_bytes()
    assert (replay / "report.json").read_bytes() == (output / "report.json").read_bytes()
    assert (output / "colab/C2/result.zip").read_bytes() == (root / "colab/C2/result.zip").read_bytes()


def test_both_serving_paths_require_the_modal_contract(hosted, monkeypatch):
    from research.v3.unified import adapter_serving_preflight, release_check

    root, manifest, plan = hosted
    monkeypatch.setattr(release_check.seal, "verify_archive", lambda *_: {})
    monkeypatch.setattr(adapter_serving_preflight.stage_bundle, "verify", lambda *_: {})
    config = {
        "matrix": str(root), "matrix_sha256": _pin(root, manifest, plan), "home": str(root),
        "package": str(root), "manifest_sha256": plan["stage_manifest_sha256"], "runtime_sha256": H,
    }
    for entry in (release_check.prepare, adapter_serving_preflight.prepare):
        with pytest.raises(ValueError, match="Colab development"):
            entry(config)
