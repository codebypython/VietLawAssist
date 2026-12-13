"""Record the historical regression runs and the scope of their dispositions."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re

from .baseline import FOUNDATION, P18, ROOT, _git, digest, read_json

AUDIT_MANIFEST = "cacd978026aadee4b95254e6c16667956927fc1f2336c5e8b534719ba86cc22d"
LEGACY_DATA = "academic_governance/dataset_gold/"
CLOUD_QA = "VietLawAssist_Cloud_V2/runtime_data/"
DENSE_NODE = (
    "engine/tests/test_cloud_v2_curated_statutes.py::"
    "test_runtime_data_db_and_dense_index_are_synced"
)
BROWSER_NODE = (
    "engine/tests/test_enterprise_webapp_services.py::"
    "test_headless_browser_cdp_"
)
STATE = {0: "PASS", 1: "FAIL", 124: "TIMEOUT"}

REPLACEMENTS = {
    "test_model_wake_stop_and_recommended_3b_profile":
        ("LEGACY_3B_RUNTIME", "E11", "Warmup, health and model identity for a pinned V3 worker"),
    "test_enterprise_spa_routes_and_aesthetic_compliance":
        ("LEGACY_FRONTEND", "E14", "Cloud V2 routes and tested mobile and desktop views"),
    "test_external_server_ctx_detection_switch_noop_placement_guide_and_v4_security":
        ("LEGACY_3B_RUNTIME", "E11", "Runtime context-window capability and compatibility"),
    "test_daemon_per_slot_8192_ctx_lora_inspection_and_chat_model_preservation":
        ("LEGACY_3B_RUNTIME", "E11", "Versioned adapter load and base rollback checks"),
    "test_honest_four_tier_hardening_regression_gates":
        ("LEGACY_DENSE_DEPENDENCY", "E09", "Independent evidence completeness and routing"),
    "test_criminal_age_out_of_catalog_reasoning_and_true_false_negation_and_fts_sync":
        ("LEGACY_EXPECTATION_UNRESOLVED", "E09", "Independent age, true/false and FTS development tests"),
    "test_auditor_rejects_vppl_modality_contradiction_and_qhpl_missing_actor_and_verifies_full_15k_coverage":
        ("LEGACY_FIXTURE_OR_SAMPLE_COUNT", "E06", "Versioned data contract and independent QA"),
    "test_reviewer_stage1_embedded_recovery_multisession_resume_vram_and_stage2_parity":
        ("LEGACY_NOTEBOOK_OR_SCRIPT", "E08", "Fresh QLoRA cut and checkpoint-resume preflight"),
    "test_3b_stage1_and_stage2_notebooks_end_to_end_and_cross_model_isolation":
        ("LEGACY_NOTEBOOK_OR_SCRIPT", "E11", "Separate base and adapter artifact identity"),
    "test_ieee_figure_reconstruction_engine_and_standalone_notebooks_end_to_end":
        ("LEGACY_NOTEBOOK_OR_SCRIPT", "E18", "Figures and reports derived from recorded runs"),
    "test_honest_quality_hardening_incremental_adapter_safety_cap_and_ieee_provenance":
        ("LEGACY_NOTEBOOK_OR_SCRIPT", "E08", "Fresh-base training, preflight and provenance"),
}


def parse_counts(summary: str) -> dict[str, int]:
    counts = {}
    statuses = {"passed", "failed", "skipped", "deselected", "xfailed", "xpassed", "errors"}
    for piece in summary.split(" in ", 1)[0].split(","):
        match = re.fullmatch(r"\s*(\d+) (\w+)\s*", piece)
        if not match or match[2] not in statuses:
            raise ValueError(f"malformed pytest summary: {summary!r}")
        if match[2] in counts:
            raise ValueError(f"duplicate result type: {match[2]}")
        counts[match[2]] = int(match[1])
    return counts


def collect_run(name, run, *, fixtures, input_name, source=None):
    log_hash = run.get("log_sha256", run.get("sha256"))
    if not isinstance(log_hash, str) or not re.fullmatch("[a-f0-9]{64}", log_hash):
        raise ValueError(f"{name}: missing log SHA-256")
    exit_code = run["exit"]
    summary = run.get("summary", run.get("counts"))
    counts = parse_counts(summary) if summary is not None else None
    lines = run.get("failed", run.get("failure_nodes", []))
    failed = [entry.removeprefix("FAILED ") for entry in lines if entry.startswith("FAILED ")]
    if counts is not None and len(failed) != counts.get("failed", 0):
        raise ValueError(f"{name}: expects {counts.get('failed', 0)} failed nodes")
    if len(failed) != len(set(failed)):
        raise ValueError(f"{name}: repeated failed node")
    return {
        "id": name,
        "source": run.get("sha", source),
        "exit": exit_code,
        "state": STATE[exit_code],
        "seconds": run.get("seconds"),
        "counts": counts,
        "recorded_summary": summary,
        "failed_nodes": failed,
        "other_error_signals": [entry.split(": ", 1)[0] for entry in lines if entry.startswith("ERROR ")],
        "targets": run.get("targets", run.get("command", [])[2:]),
        "fixtures": fixtures,
        "log_sha256": log_hash,
        "provenance": input_name,
        "rerun_here": False,
    }


def archive_inventory(repo: Path) -> dict:
    paths = ("academic_governance/notebooks", "academic_governance/scripts",
             "engine/serving", "engine/app/services/daemon_manager.py", "engine/tests")
    pinned = _git(repo, "ls-tree", "-rz", FOUNDATION, "--", *paths).decode()
    archive = {}
    for entry in pinned.strip("\0").split("\0"):
        meta, name = entry.split("\t", 1)
        _, kind, object_id = meta.split()
        notebook = name.startswith("academic_governance/notebooks/") and name.endswith(".ipynb")
        kaggle_script = name.startswith("academic_governance/scripts/") and any(
            marker in name for marker in ("15k", "train", "merge", "quant", "figure")
        )
        runtime = name.startswith("engine/serving/") or name.endswith("/daemon_manager.py")
        tests = name.startswith("engine/tests/") and name.endswith((
            "test_15k_dataset_and_kaggle_packaging.py", "test_dataset_integrity.py",
            "test_enterprise_webapp_services.py", "test_cloud_v2_curated_statutes.py",
        ))
        if kind == "blob" and (notebook or kaggle_script or runtime or tests):
            archive[name] = {
                "git_ref": FOUNDATION, "git_object": object_id,
                "classification": "regression retained" if tests else "archival",
            }
    return dict(sorted(archive.items()))


def _audited_data(root, names):
    manifest = root / "MANIFEST.json"
    if digest(manifest.read_bytes()) != AUDIT_MANIFEST:
        raise ValueError("foundation audit manifest drift")
    expected = read_json(manifest)["files"]
    loaded = {}
    for name in names:
        path = root / name
        if digest(path.read_bytes()) != expected[name]["sha256"]:
            raise ValueError(f"archived evidence drift: {name}")
        loaded[name] = read_json(path)
    return loaded


def create_matrix(vla_root: Path, repo: Path = ROOT) -> dict:
    records = _audited_data(vla_root / "01-foundation", [
        "legacy-repeat.json", "regression.json", "backend-test-evidence.json",
        "qa-inputs.json", "historical-law180.json",
    ])
    qa = records["qa-inputs.json"]
    backend = records["backend-test-evidence.json"]
    archive_sources = records["legacy-repeat.json"]
    regression = records["regression.json"]
    historical = records["historical-law180.json"]
    legacy_corpus = {path: sha for path, sha in qa.items()
                     if path.endswith("/law_corpus.db")}
    archive_15k = {path: sha for path, sha in qa.items() if path.startswith(LEGACY_DATA)}
    dense = {path: sha for path, sha in qa.items() if path.startswith(CLOUD_QA)}
    cloud = {path: sha for path, sha in qa.items() if path.startswith((
        CLOUD_QA, "VietLawAssist_Cloud_V2/training/artifacts/",
    )) and "/indices/" not in path}

    runs = {}
    for name, obj, source, fixtures, evidence in [
        ("legacy-control", archive_sources["legacy-control"], P18, legacy_corpus | archive_15k, "legacy-repeat.json"),
        ("legacy-api", archive_sources["legacy-api"], FOUNDATION, legacy_corpus, "legacy-repeat.json"),
        ("legacy-extra", regression["legacy-extra"], FOUNDATION, legacy_corpus | archive_15k | dense, "regression.json"),
        ("control-cloud", regression["control-cloud"], P18, cloud, "regression.json"),
        ("same-cloud", regression["same-cloud"], FOUNDATION, cloud, "regression.json"),
        ("product-final", regression["product-final"], FOUNDATION, {}, "regression.json"),
    ]:
        runs[name] = collect_run(name, obj, fixtures=fixtures, input_name=evidence, source=source)

    for name in (
        "candidate-engine", "engine-legacy-local", "engine-legacy-local-with-corpus",
        "engine-legacy-dataset", "engine-legacy-dataset-with-corpus",
    ):
        obj = backend[name]
        fixtures = {"legacy_corpus": obj["legacy_corpus_sha256"]} if "legacy_corpus_sha256" in obj else {}
        if "fixture_sha256" in obj:
            fixtures["declared_fixture_sha256"] = obj["fixture_sha256"]
        runs[name] = collect_run(name, obj, fixtures=fixtures, input_name="backend-test-evidence.json",
                                 source=backend["source"]["candidate"])

    if runs["legacy-control"]["failed_nodes"] != runs["legacy-extra"]["failed_nodes"]:
        raise ValueError("P18/F legacy failures differ from the reported matched cohort")
    if runs["control-cloud"]["failed_nodes"] != runs["same-cloud"]["failed_nodes"]:
        raise ValueError("P18/F Cloud QA failures differ from the reported matched cohort")

    api = runs["legacy-api"]
    api["selection"] = {"deselected": 1, "selector": "not headless_browser_cdp",
                        "reason": "historical browser test starts its own legacy service"}
    issues = {}
    for run in runs.values():
        for node in run["failed_nodes"]:
            issue = issues.setdefault(node, {"runs": []})
            issue["runs"].append(run["id"])
    for node, issue in issues.items():
        test_name = node.split("::")[-1]
        if test_name in REPLACEMENTS:
            category, owner_task, proposed = REPLACEMENTS[test_name]
        elif test_name == historical["target"].split("::")[-1]:
            category, owner_task, proposed = ("HISTORICAL_CORPUS_MISMATCH", "E03", "Match fixture by SHA and keep the default red result")
        elif node in runs["same-cloud"]["failed_nodes"]:
            category, owner_task, proposed = ("INHERITANCE_QUARANTINE", "P0.2", "Independent K02 adjudication and locked reproduction")
        else:
            category, owner_task, proposed = ("HISTORICAL_VARIANT_DEPENDENCY", "P0.4", "Retain original test and exact fixture scope")
        issue.update(category=category, owner="04", owner_task=owner_task,
                     proposed_verification=proposed, verification_exit=None,
                     old_test_disposition="retain")

    return {
        "version": "3.0-plan.2",
        "scope": "classify previously recorded runs, preserve historic tests and fixture identities",
        "runs": runs,
        "failure_index": issues,
        "archives": archive_inventory(repo),
        "legacy_data_digests_only": archive_15k,
        "line_endings": backend["legacy_notebook_line_endings"],
        "separate_law180_control": {
            "state": STATE[historical["exit"]], "rerun_here": False,
            "target": historical["target"], "fixture_sha256": historical["sha256"],
            "log_sha256": historical["log"],
        },
        "dense": {
            "node": DENSE_NODE,
            "record": "passed in recorded legacy-extra run with matching 334-vector index",
            "fixtures": dense,
            "role": "optional ablation following a versioned index and approved dev comparison",
        },
        "retired_for_v3": ["legacy 15K dataset/pipeline", "legacy 3B llama-server runtime"],
        "default_v3_retrieval": "exact and FTS",
        "broad_engine_pass": False,
        "research_score_includes_legacy": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vla_root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    matrix = create_matrix(args.vla_root)
    with args.output.open("x", encoding="utf-8", newline="\n") as target:
        json.dump(matrix, target, ensure_ascii=False, indent=2)
        target.write("\n")
    print(f"{len(matrix['runs'])} recorded runs, {len(matrix['failure_index'])} distinct failed nodes")


if __name__ == "__main__":
    main()
