"""Rehearse release, lease and checkpoint controls on synthetic inputs only."""
import argparse
import importlib.metadata
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from .evidence import REPO, digest, ordinary, publish, require, verify_handoff
from .meter import Budget, Denied, Run, Simulation, Usage

CASES = {
    "V1_V2_independent": "v1_and_v2_independent_and_restart",
    "mutated_byte_NACK": "fresh_copy_hashes_and_one_bit_mutation",
    "offer_missing": "marker_and_offer_required",
    "DEV_not_train": "dev_cannot_train",
    "key_never_shared": "schema_pair_and_hash_do_not_allow_sensitive_key",
    "wrong_digest_or_ref_ACK": "ack_field_bindings",
    "seq_gap_or_fork": "gap_fork_and_same_id_changed_bytes",
    "INCIDENT_by_03_and_04": "incident_overrules_ack_from_both_owners",
    "revoked_after_ACK": "incident_of_v1_blocks_v2",
    "supersession_without_withdrawal": "rejected_and_superseded_never_authorize_new_run",
    "forged_human_review": "forged_human_review",
    "rights_unsupported": "rights_unknown_or_expired",
    "masked_target_lost": "token_callback_rejects_mask_losing_target",
    "path_escape": "path_escape_manifest_is_rejected_before_read",
    "replay_idempotency": "event_directory_and_restart_recheck",
    "restore_hashes": "checkpoint_reloads_fresh_bytes_and_rejects_identity_drift",
    "wrong_kind_or_version": "wrong_kind_and_version",
}


def check_results(path, required):
    require(sorted(required) == sorted(CASES), "contract coverage changed")
    cases = ElementTree.parse(path).findall(".//testcase")
    names = {}
    for case in cases:
        name = case.attrib["name"]
        require(not any(case.find(k) is not None for k in ("skipped", "failure", "error")), name)
        names.setdefault(name.split("[")[0], []).append(name)
    coverage = {}
    for gate, func in CASES.items():
        matched = names.get("test_" + func, [])
        require(matched, "missing " + gate)
        if gate == "INCIDENT_by_03_and_04":
            require(all(any(f"[{owner}]" in x for x in matched) for owner in ("03", "04")),
                    "missing incident writer")
        coverage[gate] = matched
    return {"passed": len(cases), "coverage": coverage, "junit_sha256": digest(path)}


def summarize(data):
    scope = data["scope"]
    require(data["gpu_steps"] == 0 and scope["rows"] == 16 and
            scope["rejected"] == scope["target_tokens_lost"] == 0, "row or mask loss")
    require(set(data["arms"]) == {"C3", "C4"}, "incomplete pair")
    for arm, metrics in data["arms"].items():
        require(metrics["isolated_resume"] is True and metrics["resume_matches_uninterrupted"] is True
                and 0 <= metrics["next_step_loss_relative_error"] <= 0.001, "resume drift " + arm)
    return {"paired_rows": scope["rows"], "lost_target_tokens": 0, "isolated_toy_resume": True}


def _denied(fn, *args):
    try:
        fn(*args)
    except Denied:
        return True
    raise ValueError("expected denial")


def run_simulation(root):
    sim = Simulation(root)
    job = Run("sim-E04", "04", "kaggle", "T4", "pilot-C3", "a" * 64, 1, 1, 0)
    grant = Budget(job, 0, 7200, 2, 0)
    reading = Usage(10, 0, 0, 3, .75, 8, 16)
    report = dict(simulation=True, real_jobs=0, cost_usd=0)
    report["missing_cap_rejected"] = _denied(sim.acquire, job, None, reading, 10)
    token = sim.acquire(job, grant, reading, 10)
    report["contention_blocked"] = _denied(Simulation(root).acquire, job, grant, reading, 10)
    sim.heartbeat(token, reading, 11)
    report["revoked_stopped"] = _denied(sim.heartbeat, token, replace(reading, revoked=True), 12)
    _denied(sim.heartbeat, token, reading, 13)
    receipt = sim.release(token, worker_stopped=True, volumes_checked=True, billing_checked=True)
    require(sim.inspect() is None and receipt.exists(), "lease not released")
    report["release_confirmed"] = True
    return report


def capture(root, files):
    return {name: digest(ordinary(root / name)) for name in sorted(files)}


def verify_inputs(root, locked):
    require(capture(root, locked) == locked, "inputs changed during rehearsal")


def environment():
    return {dist.name: dist.version for dist in importlib.metadata.distributions()}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("--attempt", required=True)
    args = cli.parse_args()
    verify_handoff(args.root)
    require(args.attempt.isascii() and args.attempt.isdecimal() and len(args.attempt) == 3, "attempt")
    out = args.root / "04-execution/artifacts/E04" / args.attempt / "cpu"
    ordinary(out).mkdir(parents=True)
    env = dict(os.environ, VLA_PLAN_DIR=str(args.root / "02-planning"), CUDA_VISIBLE_DEVICES="-1",
               PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", VIETLAW_AUTO_SPAWN_DAEMON="0",
               TRANSFORMERS_OFFLINE="1", HF_HUB_OFFLINE="1")
    contract = json.loads((args.root / "02-planning/ACCEPTANCE.json").read_bytes())["contract_tests"]
    suites = ("e04", "meter", "training_v3", "intake_contract", "intake_restart")
    tests = [f"engine/tests/v3_execution/test_{name}.py" for name in suites]
    files = [
        *tests,
        *("research/v3/execution/" + stem + ".py" for stem in
          ("meter", "rehearsal", "evidence", "intake", "intake_events")),
        *("VietLawAssist_Cloud_V2/training/v3/" + stem + ".py" for stem in
          ("__init__", "checkpoint", "dry_run", "inputs", "masking", "preflight", "tokenizer_probe")),
    ]
    env_file = "04-execution/locks/backend-win-amd64-cp311.txt"
    handoff = [env_file, "02-planning/ACCEPTANCE.json", "02-planning/DATA-CONTRACT.json"]
    p05 = args.root / "coordination/04/P0.5"
    if p05.exists():
        handoff.extend(f.relative_to(args.root).as_posix() for f in sorted(p05.glob("*/receipt.json")))
    lock = {"mode": "synthetic_cpu", "python": sys.version, "executable_sha256": digest(Path(sys.executable)),
            "files": capture(REPO, files), "inputs": capture(args.root, handoff),
            "installed": environment()}
    publish(out / "runner.lock", lock)
    xml = out / "results.xml"
    subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                    "--junitxml", str(xml), *tests], env=env, cwd=REPO, check=True)
    results = check_results(xml, contract)
    dest = out / "toy"
    subprocess.run([sys.executable, "-B", "-m", "VietLawAssist_Cloud_V2.training.v3.dry_run",
                    "--output-dir", str(dest)], env=env, cwd=REPO, check=True, stdout=subprocess.DEVNULL)
    toy = dest / "training-dry-run.json"
    training = summarize(json.loads(toy.read_bytes()))
    with TemporaryDirectory(dir=out) as sandbox:
        meter = run_simulation(Path(sandbox))
    verify_inputs(REPO, lock["files"])
    verify_inputs(args.root, lock["inputs"])
    require(lock["installed"] == environment() and lock["executable_sha256"] == digest(Path(sys.executable)),
            "interpreter drift")
    require(json.loads((out / "runner.lock").read_bytes()) == lock, "runner lock drift")
    publish(out / "reject-fixtures.json", results)
    publish(out / "dry-run.json", {"meter": meter, "synthetic": training, "toy_sha256": digest(toy),
                                   "checks": len(results["coverage"]), "passed": results["passed"],
                                   "runner_sha256": digest(out / "runner.lock"), "live_ack": False,
                                   "model_loaded": False, "gradient_steps": 0})
    print("Verified synthetic contract cases", len(results["coverage"]))


if __name__ == "__main__":
    main()
