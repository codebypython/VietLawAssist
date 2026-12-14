"""Offline worker and D80 evidence gates for the fine-tuned serving formats."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from uuid import UUID

import pytest

from research.v3.unified import adapter_serving_preflight as check
from research.v3.unified.serve_adapter_runtime import Variant


def pin(label):
    return sha256(label.encode()).hexdigest()


def token(number):
    return str(UUID(int=number, version=4))


def spec(fmt, **changes):
    return replace(Variant(
        arm="C3", format=fmt, seed=3407, manifest_sha256=pin("package"),
        base_revision="a" * 40, image="image", artifact_manifest_sha256=pin(fmt),
        model_files_sha256=pin(fmt + " files"), tokenizer_sha256=pin("tokenizer"),
        adapter_receipt_sha256=pin("receipt"), adapter_weights_sha256=pin("adapter"),
        adapter_config_sha256=pin("adapter config"), upstream_manifest_sha256=None,
        calibration_sha256=None, worker_source_sha256=pin("worker"), decoding_sha256=pin("decode"),
        dtype="float16" if fmt == "awq" else "bfloat16",
        quantization="awq_marlin" if fmt == "awq" else None,
    ), **changes)


def candidate_run(variant, offset=0):
    scope = dict(app_id=f"ap-{offset:010}", task_id=f"ta-{offset:010}", process_id=f"process-{offset}")
    start = 10000 + offset
    stop = start + 200
    identity = dict(**scope, runtime_sha256=variant.runtime_sha256, arm=variant.arm,
                    format=variant.format, model_revision=variant.base_revision,
                    artifact_manifest_sha256=variant.artifact_manifest_sha256,
                    model_files_sha256=variant.model_files_sha256, tokenizer_sha256=variant.tokenizer_sha256,
                    decoding_sha256=variant.decoding_sha256, adapter_id=variant.adapter_weights_sha256,
                    active_adapter_sha256=variant.active_adapter_sha256,
                    active_adapter_config_sha256=variant.active_adapter_config_sha256)
    teardown = dict(app_id=scope["app_id"], workspace="vietlawassist-research", environment="vla-v3-staging",
                    state="stopped", tasks=0, explicit_stop_confirmed=True, entered=True, detach=False,
                    metered_subject_to_lag=True, opened_ms=start, stopped_ms=stop, expires=(start // 1000) + 2,
                    metered_at_open="1.00", metered_at_close="1.10")
    call = dict(**scope, runtime_sha256=variant.runtime_sha256, request_id=token(10+offset),
                prompt_sha256=pin("prompt"), seed=3407, control="active",
                lora_sha256=variant.active_adapter_sha256, lora_config_sha256=variant.active_adapter_config_sha256,
                output_tokens_sha256=pin("answer"), finish_reason="stop", admitted_ms=start+5, ended_ms=start+10)
    reply = dict(request_sha256=pin("request"), visible_text_sha256=pin("answer"))
    log = dict(identity=identity, teardown=teardown, generations=[call], ablation=[],
               relay={call["request_id"]: reply})
    attempt = dict(**reply, rpc_id=call["request_id"], prompt_tokens_sha256=call["prompt_sha256"],
                   output_tokens_sha256=call["output_tokens_sha256"], worker_container_id=scope["task_id"],
                   model_process_id=scope["process_id"], started_ms=start+1, ended_ms=start+15, finish_reason="stop")
    return log, attempt


@pytest.mark.parametrize("fmt", ["detached", "merged", "awq"])
def test_worker_exact_coverage_and_actual_adapter_use(fmt):
    variant = spec(fmt)
    log, attempt = candidate_run(variant)
    ids, lease, ablation = check.verify_worker_logs(variant, [log], [attempt], frozenset())
    assert ids == {log["identity"]["app_id"]}
    assert lease == [(log["teardown"]["opened_ms"], log["teardown"]["stopped_ms"])]
    assert ablation is None


@pytest.mark.parametrize("change", ["adapter", "model", "process", "duplicate", "missing", "generation_time",
                                     "prompt", "output", "response", "finish", "remaining_task", "unknown_receipt"])
def test_refuse_invalid_worker_evidence(change):
    variant = spec("detached")
    log, attempt = candidate_run(variant)
    call = log["generations"][0]
    if change == "adapter":
        call["lora_config_sha256"] = pin("fake")
    elif change == "model":
        log["identity"]["model_files_sha256"] = pin("fake")
    elif change == "process":
        call["process_id"] = "different"
    elif change == "duplicate":
        log["generations"].append(deepcopy(call))
    elif change == "missing":
        log["generations"].clear()
    elif change == "generation_time":
        call["ended_ms"] = log["teardown"]["stopped_ms"] + 1
    elif change == "prompt":
        attempt["prompt_tokens_sha256"] = pin("fake")
    elif change == "output":
        attempt["output_tokens_sha256"] = pin("fake")
    elif change == "response":
        attempt["visible_text_sha256"] = pin("fake")
    elif change == "finish":
        call["finish_reason"] = "length"
    elif change == "remaining_task":
        log["teardown"]["tasks"] = 1
    elif change == "unknown_receipt":
        call["unexpected"] = "field"
    with pytest.raises(ValueError):
        check.verify_worker_logs(variant, [log], [attempt], frozenset())


def test_ablation_requires_fixed_prompts_and_restored_response():
    variant = spec("detached")
    log, attempt = candidate_run(variant)
    example = log["generations"][0]
    wanted = frozenset({pin("control")})
    for i, control in enumerate(("active", "disabled", "restored")):
        row = dict(example, request_id=token(100+i), prompt_sha256=pin("control"),
                   control=control, admitted_ms=10100+i*3, ended_ms=10102+i*3)
        if control == "disabled":
            row.update(lora_sha256=None, lora_config_sha256=None, output_tokens_sha256=pin("different"))
        log["ablation"].append(row)
    *_, ablation = check.verify_worker_logs(variant, [log], [attempt], wanted)
    assert ablation["matched"] == 1 and ablation["changed"] == 1
    for modification in ("reused_request", "changed_restored", "wrong_prompt", "missing"):
        broken = deepcopy(log)
        if modification == "reused_request":
            broken["ablation"][0]["request_id"] = example["request_id"]
        elif modification == "changed_restored":
            broken["ablation"][-1]["output_tokens_sha256"] = pin("unstable")
        elif modification == "wrong_prompt":
            broken["ablation"][0]["prompt_sha256"] = pin("wrong")
        elif modification == "missing":
            broken["ablation"].clear()
        with pytest.raises(ValueError):
            check.verify_worker_logs(variant, [broken], [attempt], wanted)

@pytest.mark.parametrize("changed", ["draft_text", "eligibility", "predicted_mode", "answer_source"])
def test_readback_reconstructs_gradeable_model_text(tmp_path, changed):
    from datetime import date
    from types import SimpleNamespace
    from uuid import uuid4

    from research.v3.unified import dev_collect
    from research.v3.unified.dev_matrix import digest
    from research.v3.unified.dev_release import json_bytes

    variant = spec("merged")
    day = "2026-12-14"
    key = "fixture-row"
    case = SimpleNamespace(mode="FREE_CHAT", family_id="family-row", question="Bài thử", as_of=date.fromisoformat(day))
    log, attempt = candidate_run(variant)
    attempt.update(attempt=1, temperature=.4, max_tokens=2048, prompt_sha256=pin("messages"), error=None)
    prediction = {
        "id": key, "answer": "answer", "as_of": day, "mode": case.mode, "model_revision": variant.base_revision,
        "model_attempted": True, "model_eligible": True, "answer_source": "llm",
    }
    row = dict(id=key, mode=case.mode, family_id=case.family_id, as_of=day,
               question_sha256=digest(case.question.encode()), runtime_sha256=variant.runtime_sha256,
               origin="modal_l4", simulation=False, request_id=str(uuid4()), model_eligible=True, model_attempts=1,
               predicted_mode=case.mode, answer_source="llm",
               attempts=[attempt], draft=True, repair=False, observed_adapter_sha256=None,
               observed_adapter_config_sha256=None, observed_revision=variant.base_revision,
               draft_sha256=dev_collect.pin(prediction), final_sha256=dev_collect.pin(prediction))
    baseline = {"fixture-p18": pin("baseline")}
    sources = {}

    def put(name, doc):
        data = json_bytes(doc)
        (tmp_path / name).write_bytes(data)
        return digest(data)

    def cut_collection():
        return put("collection.json", dict(schema=check.COLLECTION_SCHEMA, arm=variant.arm, format=variant.format,
                   runtime_sha256=variant.runtime_sha256, manifest_sha256=variant.manifest_sha256,
                   model_revision=variant.base_revision, dispatch_sha256=pin("dispatch"), cohort_sha256=pin("cohort"),
                   p18=baseline, cases=1, origin="modal_l4", simulation=False, acceptance_evidence=False,
                   worker_logs=[logs["sha256"]], files=sources))

    logs = dict(path=str(tmp_path / "run.json"), sha256=put("run.json", log))
    sources.update({"observations.jsonl": put("observations.jsonl", row),
                    "draft.predictions.jsonl": put("draft.predictions.jsonl", prediction),
                    "final.predictions.jsonl": put("final.predictions.jsonl", prediction)})
    scope = dict(folder=str(tmp_path), sha256=cut_collection(), grades=str(tmp_path / "grades"), worker_logs=[logs])
    def readback():
        return check._verify_collection(scope, variant, cases={key: case}, dispatch_sha256=pin("dispatch"),
                                        cohort_sha256=pin("cohort"), baseline=baseline, ablation_prompts=frozenset())
    _, rows, *_ = readback()
    assert rows == [row]
    if changed == "draft_text":
        prediction["answer"] = "unrelated and self-consistently pinned"
    elif changed == "eligibility":
        prediction["model_eligible"] = False
    elif changed == "predicted_mode":
        prediction["mode"] = "TRUE_FALSE"
    elif changed == "answer_source":
        prediction["answer_source"] = "solver"
    row["draft_sha256"] = dev_collect.pin(prediction)
    sources["draft.predictions.jsonl"] = put("draft.predictions.jsonl", prediction)
    sources["observations.jsonl"] = put("observations.jsonl", row)
    scope["sha256"] = cut_collection()
    with pytest.raises(ValueError, match="observed serving output|authenticated reply"):
        readback()


@pytest.mark.parametrize("weaker", ["research", "detached", "merged", None])
def test_both_reference_comparisons_apply_existing_awq_thresholds(weaker):
    from engine.tests.test_v3_comparison import arm
    from research.v3.unified.comparison_contract import ArmScores

    data = {name: ArmScores.model_validate(arm(name)) for name in ("research", *check.FORMATS)}
    if weaker:
        rows = data["awq"].final[:6]
        for row in rows:
            row.citations_applicable = 0
            row.citations_recalled = 0
        for name in data.keys() - {"awq", weaker}:
            data[name].final[:6] = [row.model_copy() for row in rows]
    scores = {name: data[name] for name in check.FORMATS}
    result = check._compare_runs("C3", data["research"], scores)
    assert result["pass"] is (weaker is None)

@pytest.mark.parametrize("change", ["wrong_prompt", "reused_app", "overlapping_apps", "missing_format", None])
def test_preflight_recomputes_a_comparison_without_release_or_heldout(tmp_path, monkeypatch, change):
    from engine.tests.test_v3_comparison import arm
    from research.v3.unified.comparison_contract import ArmScores
    from research.v3.unified.dev_release import json_bytes

    stage_specs = {name: spec(name) for name in check.FORMATS}
    base_rows = [dict(id=str(i), family_id=f"family-{i}", mode="FREE_CHAT", question_sha256=pin(f"q{i}"),
                      context_sha256=pin("context"), solver_result_sha256=pin("solver"),
                      model_eligible=True, model_attempts=1, request_id=token(100+i)) for i in range(80)]
    contributions = {name: {"close": pin(name), "provenance": pin(name), "observations": pin(name)}
                     for name in check.matrix.ARMS}
    report = dict(recommended_arm="C3", dispatch_sha256=check.dev_collect.DISPATCH,
                  cohort_sha256=check.dev_collect.SCORING, seed=3407, all_d80_arms_graded=True,
                  judge={"requested_model": "independent"}, source_artifacts=contributions)
    config = dict(matrix=str(tmp_path / "matrix"), matrix_sha256=pin("matrix"),
                  package=str(tmp_path / "package"), manifest_sha256=pin("package"),
                  ablation_prompts=dict(sha256=pin("ablation")),
                  collections={name: dict(folder=name, grades=name, sha256=pin(name)) for name in check.FORMATS})
    if change == "missing_format":
        del config["collections"]["merged"]
    monkeypatch.setattr(check.stage_bundle, "verify", lambda *args: None)
    monkeypatch.setattr(check.matrix, "assemble", lambda *args: (dict(arms={"C3": arm("C3")}), report))
    monkeypatch.setattr(check, "_reference", lambda *args: ({}, dict(
        observed_revision=stage_specs["detached"].base_revision, tokenizer_sha256=pin("tokenizer"))))
    monkeypatch.setattr(check, "_specs", lambda *args: stage_specs)
    monkeypatch.setattr(check, "_file", lambda *args: dict(schema="vietlaw-adapter-ablation-prompts/1",
        arm="C3", runtime_sha256=stage_specs["detached"].runtime_sha256, prompt_sha256=[pin("ablation_prompt")]))
    monkeypatch.setattr(check.matrix, "roster", lambda *args: {r["id"]: r for r in base_rows})
    monkeypatch.setattr(check.matrix, "read", lambda *args: b"".join(json_bytes(r) for r in base_rows))
    monkeypatch.setattr(check.matrix, "object_at", lambda folder, name, _pin: (
        dict(app_id=f"ap-previous{folder.name}", time_unix=1) if name == "close.json"
        else dict(package_sha256=pin("package"), worktree_dirty=False)
    ))

    def collection(_scope, stage, **opts):
        idx = check.FORMATS.index(stage.format)
        has_control = stage.format == "detached"
        assert opts["ablation_prompts"] == (frozenset({pin("ablation_prompt")}) if has_control else frozenset())
        rows = [dict(r, request_id=token(1000*idx + 200 + i), attempts=[dict(
                prompt_tokens_sha256=pin("spliced" if change == "wrong_prompt" and idx == 2 else f"prompt{i}"))])
                for i, r in enumerate(base_rows)]
        app = f"ap-servingapp{0 if change == 'reused_app' else idx}"
        opened = 10000 + (0 if change == "overlapping_apps" else idx*500)
        return (dict(worker_logs=[pin(stage.format)]), rows, {r["request_id"] for r in rows},
                {app}, [(opened, opened+100)], dict(changed=1) if has_control else None)

    monkeypatch.setattr(check, "_verify_collection", collection)
    monkeypatch.setattr(check.release_check, "_grade_service", lambda folder, *_: (
        ArmScores.model_validate(dict(arm(folder.name), runtime_sha256=stage_specs[folder.name].runtime_sha256)),
        {"final": {"grades": pin(folder.name)}},
    ))
    if change:
        with pytest.raises(ValueError):
            check.prepare(config)
    else:
        final = check.prepare(config)
        assert final["comparison_pass"] and final["acceptance_evidence"] is False
        assert final["ablation"]["changed"] == 1 and final["runtime_sha256"] == stage_specs["awq"].runtime_sha256
        assert set(final["evidence"]) == set(check.FORMATS)
