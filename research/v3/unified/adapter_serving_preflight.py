"""Read back C3/C4 serving evidence without authorizing release or opening held-out data."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

from . import dev_collect, dev_matrix as matrix, dev_worker, release_check, serve_collect
from . import serve_adapter_runtime as runtime, stage_bundle, stage_close
from .comparison_contract import ArmScores
from .dev_matrix import digest, require
from .dev_release import json_bytes
from .judge_schema import Prediction
from .serving_gate import compare_variants


FORMATS = ("detached", "merged", "awq")
SCOPE = ("app_id", "task_id", "process_id")
COLLECTION_SCHEMA = "vietlaw-adapter-serving-d80/1"
REPORT_SCHEMA = "vietlaw-adapter-serving-preflight/1"
BOOT = ("arm", "format", "artifact_manifest_sha256", "model_files_sha256", "tokenizer_sha256", "decoding_sha256")


def _pinned(value):
    return isinstance(value, str) and matrix.PIN.fullmatch(value) is not None


def _positive_window(opened, stopped, first, last):
    return (all(type(v) is int for v in (opened, stopped, first, last))
            and opened <= first < last <= stopped)


def verify_worker_logs(spec, logs, attempts, ablation_prompts):
    """Match every Portal attempt to one worker receipt and a verified Modal shutdown."""
    require(isinstance(logs, list) and bool(logs) and isinstance(attempts, list) and bool(attempts)
            and isinstance(ablation_prompts, frozenset), "Missing worker or prompt evidence")
    app_ids, process_ids, task_ids, request_ids = set(), set(), set(), set()
    calls = {}
    ranges = []
    ablation = None
    for log in logs:
        require(isinstance(log, dict) and log.keys() == {"identity", "teardown", "generations", "relay", "ablation"},
                "Unexpected adapter worker log fields")
        identity, stop = log["identity"], log["teardown"]
        fields = {key: getattr(spec, key) for key in BOOT}
        fields.update(runtime_sha256=spec.runtime_sha256, model_revision=spec.base_revision,
                      adapter_id=spec.adapter_weights_sha256,
                      active_adapter_sha256=spec.active_adapter_sha256,
                      active_adapter_config_sha256=spec.active_adapter_config_sha256)
        require(isinstance(identity, dict) and identity.keys() == fields.keys() | set(SCOPE)
                and all(identity[key] == value for key, value in fields.items()),
                "Worker boot differs from the pinned model or decoding")
        scope = {key: identity[key] for key in SCOPE}
        app, task, process = (scope[key] for key in SCOPE)
        require(isinstance(app, str) and matrix.APP_ID.fullmatch(app)
                and isinstance(task, str) and dev_worker.TASK.fullmatch(task)
                and isinstance(process, str) and 0 < len(process) <= 100
                and app not in app_ids and task not in task_ids and process not in process_ids,
                "Missing or repeated worker identity")
        app_ids.add(app)
        task_ids.add(task)
        process_ids.add(process)
        require(isinstance(stop, dict) and type(stop.get("opened_ms")) is int and type(stop.get("stopped_ms")) is int,
                "Missing Modal shutdown times")
        opened, stopped = stop["opened_ms"], stop["stopped_ms"]
        generations, control = log["generations"], log["ablation"]
        require(isinstance(generations, list) and isinstance(control, list) and bool(generations or control),
                "Missing generation or control receipts")
        relay = log["relay"]
        require(isinstance(relay, dict) and len(relay) == len(generations), "Missing or repeated RPC response")
        last = opened
        for row in generations:
            require(isinstance(row, dict) and row.keys() == runtime._FIELDS, "Unexpected generation receipt fields")
            rid = row["request_id"]
            require(all(row[key] == value for key, value in scope.items())
                    and (row["runtime_sha256"], row["seed"], row["control"]) == (spec.runtime_sha256, spec.seed, "active")
                    and type(row["seed"]) is int and runtime._request_id(rid) and rid not in request_ids
                    and row["finish_reason"] in {"stop", "length"}
                    and (row["lora_sha256"], row["lora_config_sha256"]) == (
                        spec.active_adapter_sha256, spec.active_adapter_config_sha256)
                    and _pinned(row["prompt_sha256"]) and _pinned(row["output_tokens_sha256"])
                    and _positive_window(opened, stopped, row["admitted_ms"], row["ended_ms"]),
                    "Generation differs from the approved runtime, adapter or lease")
            request_ids.add(rid)
            reply = relay.get(rid)
            require(isinstance(reply, dict) and reply.keys() == {"request_sha256", "visible_text_sha256"}
                    and all(map(_pinned, reply.values())), "Missing authenticated reply digests")
            calls[rid] = {**row, **reply}
            last = max(last, row["ended_ms"])
        if control:
            require(ablation is None and bool(ablation_prompts), "Unexpected or repeated adapter ablation")
            ablation = runtime.verify_ablation(spec, control, expected_worker=scope, expected_prompts=ablation_prompts,
                                               opened_ms=last, expires_ms=stopped)
            control_ids = {row["request_id"] for row in control}
            require(request_ids.isdisjoint(control_ids), "A generation request ID was reused for ablation")
            request_ids.update(control_ids)
            last = control[-1]["ended_ms"]
        stage_close.validate(stop, app, opened, last)
        ranges.append((opened, stopped))
    require((ablation is not None) is bool(ablation_prompts), "Required adapter ablation was not measured")
    require(len(calls) == len(attempts), "Attempt coverage differs from the worker log")
    for attempt in attempts:
        row = calls.pop(attempt.get("rpc_id"), None)
        require(row is not None and all(attempt.get(a) == row[b] for a, b in (
            ("prompt_tokens_sha256", "prompt_sha256"), ("output_tokens_sha256", "output_tokens_sha256"),
            ("request_sha256", "request_sha256"), ("visible_text_sha256", "visible_text_sha256"),
            ("finish_reason", "finish_reason"), ("worker_container_id", "task_id"), ("model_process_id", "process_id"),
        )), "Portal attempt does not match the authenticated worker receipt")
        require(_positive_window(attempt.get("started_ms"), attempt.get("ended_ms"),
                                 row["admitted_ms"], row["ended_ms"]),
                "Generation did not take place inside the observed request window")
    return app_ids, ranges, ablation


def _verify_collection(scope, spec, *, cases, dispatch_sha256, cohort_sha256, baseline, ablation_prompts):
    require(scope.keys() == {"folder", "sha256", "grades", "worker_logs"}, "Invalid serving collection specification")
    folder = Path(scope["folder"])
    doc = matrix.object_at(folder, "collection.json", scope["sha256"])
    expected = dict(schema=COLLECTION_SCHEMA, arm=spec.arm, format=spec.format, runtime_sha256=spec.runtime_sha256,
                    manifest_sha256=spec.manifest_sha256, model_revision=spec.base_revision,
                    dispatch_sha256=dispatch_sha256, cohort_sha256=cohort_sha256, p18=baseline, cases=len(cases),
                    origin="modal_l4", simulation=False, acceptance_evidence=False)
    require(doc.keys() == expected.keys() | {"files", "worker_logs"}
            and json_bytes({key: doc[key] for key in expected}) == json_bytes(expected),
            "Collection differs from frozen adapter runtime and D80 cases")
    files = doc["files"]
    require(isinstance(files, dict) and {"observations.jsonl", "draft.predictions.jsonl", "final.predictions.jsonl"} <= files.keys()
            <= {"observations.jsonl", *(stage + ".predictions.jsonl" for stage in matrix.STAGES)},
            "Missing or unexpected prediction artifacts")
    indexed = matrix.table(matrix.read(folder, "observations.jsonl", files["observations.jsonl"]), context=spec.format)
    require(indexed.keys() == cases.keys(), "Incomplete D80 serving roster")
    rows = list(indexed.values())
    for key, case in cases.items():
        row = indexed[key]
        eligible = row.get("model_eligible")
        count = row.get("model_attempts")
        require((row.get("mode"), row.get("family_id"), row.get("as_of")) == (
                    case.mode, case.family_id, case.as_of.isoformat() if case.as_of else None)
                and row.get("question_sha256") == digest(case.question.encode())
                and row.get("runtime_sha256") == spec.runtime_sha256 and row.get("origin") == "modal_l4"
                and row.get("simulation") is False and runtime._request_id(row.get("request_id"))
                and type(eligible) is bool and type(count) is int and 0 <= count <= 2
                and eligible is bool(count) and isinstance(row.get("attempts"), list) and len(row["attempts"]) == count
                and type(row.get("draft")) is bool and type(row.get("repair")) is bool
                and (not row["draft"] or count > 0) and (not row["repair"] or (row["draft"] and count == 2))
                and {"predicted_mode", "answer_source"} <= row.keys()
                and (row.get("observed_adapter_sha256"), row.get("observed_adapter_config_sha256")) == (
                    spec.active_adapter_sha256 if count else None, spec.active_adapter_config_sha256 if count else None)
                and row.get("observed_revision") == (spec.base_revision if count else None),
                "Unexpected serving observation for the frozen case")
    attempts = serve_collect._attempts(rows)
    for stage in matrix.STAGES:
        name = stage + ".predictions.jsonl"
        expected_ids = {key for key, row in indexed.items() if stage == "final" or row[stage]}
        require((name in files) is bool(expected_ids), "Prediction artifacts do not match emitted stages")
        if not expected_ids:
            continue
        preds = matrix.table(matrix.read(folder, name, files[name]), context=stage)
        require(preds.keys() == expected_ids, "Prediction records do not match emitted stages")
        for key, raw in preds.items():
            pred = Prediction.model_validate(raw)
            row = indexed[key]
            expected_source = {"draft": "llm", "repair": "llm_repaired"}.get(stage, row["answer_source"])
            require(dev_collect.pin(raw) == row.get(stage + "_sha256")
                    and pred.model_revision == spec.base_revision and pred.as_of == cases[key].as_of
                    and pred.model_attempted is bool(row["model_attempts"])
                    and pred.model_eligible is row["model_eligible"] and pred.mode == row["predicted_mode"]
                    and pred.answer_source == expected_source,
                    "Graded prediction differs from the observed serving output")
            if stage in ("draft", "repair"):
                ordinal = 0 if stage == "draft" else 1
                require(digest(pred.answer.encode()) == row["attempts"][ordinal].get("visible_text_sha256"),
                        "Graded model text differs from the authenticated reply")
    observations = scope["worker_logs"]
    require(isinstance(observations, list) and len(observations) == len(doc["worker_logs"])
            and all(set(ref) == {"path", "sha256"} for ref in observations)
            and [ref["sha256"] for ref in observations] == doc["worker_logs"],
            "Independent worker log pins differ from the collection")
    logs = [_file(ref) for ref in observations]
    app_ids, windows, control = verify_worker_logs(spec, logs, attempts, ablation_prompts)
    ids = {r["request_id"] for r in rows}
    rpc_ids = {r["request_id"] for log in logs for name in ("generations", "ablation") for r in log[name]}
    require(len(ids) == len(rows) and ids.isdisjoint(rpc_ids), "Portal and worker request IDs overlap")
    return doc, rows, ids | rpc_ids, app_ids, windows, control


def _file(ref):
    return release_check.read_doc(Path(ref["path"]), ref["sha256"])


def _reference(artifacts, root, manifest, arm):
    refs = artifacts[arm]
    origin = matrix.object_at(root / arm, "provenance.json", refs["provenance"])
    identity = matrix.object_at(root / arm, "identity.json", refs["identity"])
    require(origin["package_sha256"] == manifest and origin["worktree_dirty"] is False,
            "Serving artifacts differ from the selected research package")
    return origin, identity


def _specs(cfg, arm, manifest, origin, identity):
    paths = {}
    for name in ("base_inventory", "adapter_receipt", "merged", "awq", "worker_source"):
        ref = cfg[name]
        paths[name] = (Path(ref["path"]), ref["sha256"])
    require(paths["adapter_receipt"][1] == origin["adapter_receipt_sha256"]
            and dev_worker.file_pin(paths["worker_source"][0]) == paths["worker_source"][1],
            "Artifact pin differs from the selected research run or checked source")
    require(paths["base_inventory"][1] == dev_collect.INVENTORY,
            "Serving detached model differs from the registered base inventory")
    return runtime.bind_variants(
        arm=arm, manifest_sha256=manifest, base_inventory=paths["base_inventory"],
        adapter_receipt=paths["adapter_receipt"], research_adapter_weights_sha256=identity["observed_adapter_sha256"],
        research_adapter_config_sha256=identity["observed_adapter_config_sha256"],
        merged=(Path(cfg["merged"]["model"]), *paths["merged"]),
        awq=(Path(cfg["awq"]["model"]), *paths["awq"]), calibration_sha256=cfg["calibration_sha256"],
        worker_source_sha256=paths["worker_source"][1], decoding_sha256=cfg["decoding_sha256"],
    )


def _compare_runs(arm, reference, three):
    independently_observed = compare_variants(arm, three["detached"], three["awq"], merged=three["merged"])
    from_research = compare_variants(arm, reference, three["awq"], merged=three["merged"])
    return {"serving_formats": independently_observed, "research_reference": from_research,
            "pass": independently_observed["pass"] and from_research["pass"]}


def prepare(config):
    """Rebuild comparison from D80 artifacts. The C2 release entry point is intentionally separate."""
    root = Path(config["matrix"])
    manifest = config["manifest_sha256"]
    stage_bundle.verify(Path(config["package"]), manifest)
    development, report = matrix.assemble(root, config["matrix_sha256"])
    arm, dispatch, cohort = report["recommended_arm"], report["dispatch_sha256"], report["cohort_sha256"]
    require(arm in {"C3", "C4"} and report["seed"] == 3407 and report["all_d80_arms_graded"]
            and (dispatch, cohort) == (dev_collect.DISPATCH, dev_collect.SCORING),
            "Require a selected fine-tuned arm in the independently graded D80 matrix")
    artifacts = report["source_artifacts"]
    origin, identity = _reference(artifacts, root, manifest, arm)
    specs = _specs(config, arm, manifest, origin, identity)
    require(specs["detached"].base_revision == identity["observed_revision"]
            and specs["detached"].tokenizer_sha256 == identity["tokenizer_sha256"],
            "Serving model or tokenizer differs from D80 research")
    p18 = {key: value for key, value in artifacts["P18"].items() if key != "final"}
    cases = matrix.roster(matrix.read(root, "d80.dispatch.jsonl", dispatch), matrix.read(root, "d80.scoring.jsonl", cohort))
    reference = matrix.table(matrix.read(root / arm, "observations.jsonl", artifacts[arm]["observations"]), context=arm)
    prompt_doc = _file(config["ablation_prompts"])
    pins = prompt_doc.get("prompt_sha256")
    require(prompt_doc.keys() == {"schema", "arm", "runtime_sha256", "prompt_sha256"}
            and prompt_doc["schema"] == "vietlaw-adapter-ablation-prompts/1" and prompt_doc["arm"] == arm
            and prompt_doc["runtime_sha256"] == specs["detached"].runtime_sha256
            and isinstance(pins, list) and 0 < len(pins) <= 16 and all(map(_pinned, pins))
            and len(set(pins)) == len(pins), "Invalid precommitted ablation prompts")
    require(config["collections"].keys() == set(FORMATS), "Require three independent serving collections")
    scores, receipts, initial_prompts, comparison_apps, windows, requests = {}, {}, {}, set(), [], set()
    control = None
    for name in FORMATS:
        scope = config["collections"][name]
        doc, rows, rids, apps, leases, variant_control = _verify_collection(
            scope, specs[name], cases=cases, dispatch_sha256=dispatch, cohort_sha256=cohort, baseline=p18,
            ablation_prompts=frozenset(pins) if name == "detached" else frozenset(),
        )
        release_check.check_pairs(reference, rows)
        require(comparison_apps.isdisjoint(apps) and requests.isdisjoint(rids),
                "Serving formats reused the same app or request")
        comparison_apps.update(apps)
        requests.update(rids)
        windows.extend(leases)
        current_prompts = {r["id"]: r["attempts"][0]["prompt_tokens_sha256"] for r in rows if r["model_eligible"]}
        if name == "detached":
            initial_prompts = current_prompts
            control = variant_control
        else:
            require(current_prompts == initial_prompts, "First-attempt prompts differ across serving formats")
        scores[name], stage_pins = release_check._grade_service(Path(scope["folder"]), Path(scope["grades"]), doc,
                                                               rows, cases, report["judge"])
        receipts[name] = dict(collection_sha256=scope["sha256"], worker_logs_sha256=doc["worker_logs"],
                              stages=stage_pins)
    sorted_windows = sorted(windows)
    require(all(end <= start for (_, end), (start, _) in zip(sorted_windows, sorted_windows[1:])),
            "Serving launches used overlapping Modal leases")
    for name in matrix.ARMS:
        arm_pins = artifacts[name]
        if name == "P18":
            stopped = matrix.object_at(root / name, "close.json", arm_pins["close"])
        else:
            stale = matrix.object_at(root / name, "provenance.json", arm_pins["provenance"])
            require(stale["package_sha256"] == manifest and stale["worktree_dirty"] is False,
                    "Research matrix measured a different package")
            stopped = matrix.object_at(root / name, "close.json", arm_pins["close"])
            raw = matrix.read(root / name, "observations.jsonl", arm_pins["observations"])
            old_ids = {row["request_id"] for row in matrix.table(raw, context=name).values()}
            require(requests.isdisjoint(old_ids), "Serving reused a research request")
        require(stopped["app_id"] not in comparison_apps and stopped["time_unix"]*1000 <= sorted_windows[0][0],
                "Serving reused a research app or overlapped research")
    comparison = _compare_runs(arm, ArmScores.model_validate(development["arms"][arm]), scores)
    return dict(schema=REPORT_SCHEMA, scope="offline_adapter_serving_preflight", acceptance_evidence=False,
                arm=arm, matrix_sha256=config["matrix_sha256"], manifest_sha256=manifest,
                runtime_sha256=specs["awq"].runtime_sha256, evidence=receipts, ablation=control,
                ablation_prompts_sha256=config["ablation_prompts"]["sha256"], comparison=comparison,
                comparison_pass=comparison["pass"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("config", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        result = prepare(release_check.read_doc(args.config, args.sha256))
        with args.out.open("xb") as stream:
            stream.write(json_bytes(result))
    except (KeyError, ValueError, OSError, TypeError) as exc:
        parser.error(str(exc))
    print(digest(json_bytes(result)))
    return 0 if result["comparison_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
