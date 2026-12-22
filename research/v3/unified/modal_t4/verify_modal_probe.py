"""Verify Modal T4 C4 preflight artifacts and estimate both V2 training arms offline."""
from __future__ import annotations

import argparse
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from hashlib import sha256
import json
import math
from pathlib import Path
import re

from VietLawAssist_Cloud_V2.training.v3 import kaggle_job as job
from VietLawAssist_Cloud_V2.training.v3.checkpoint import _assert_no_links, read_checkpoint
from VietLawAssist_Cloud_V2.training.v3.paired_cpu import _unpack_state


BUNDLE_PIN = "013900428bdf2b0205b7f4ca2b9f6ac48ca6981c63f0e19d643317341c6484a1"
SOURCE_PIN = "58d8acec16ab903c93297ceb31b7ff83256bd08498c4f1d3b685600ff5784e23"
LOCK_PIN = "7f3490763e65f4a829e0956a193a7a5fb45f97b15e8e16bf5b7d699d9a765fc6"
PROFILE_PIN = "20bd728ae10b008a03b40e9b77e9e398ed924f7918cde1297fbd8f23c1dabaa7"
WORKSPACE = "vietlawassist-research"
ENVIRONMENT = "vla-v3-research"
PROVIDER = "modal"
USD_PER_HOUR = Decimal("1.111968")
DEFAULT_PROVIDER_LIMIT = 7200

HEX = re.compile(r"[0-9a-f]{64}")
OWNER = re.compile(r"[0-9a-f]{32}")
RUN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,92}")
STATE_MEMBERS = {"adapter_model.safetensors", "adapter_config.json", "state.safetensors", "state.json"}

JOB_SCOPE = {"run_id", "arm", "phase", "bundle_sha256", "source_sha256", "lock_sha256", "owner_tag",
             "workspace", "environment", "seed"}
JOB_FIELDS = JOB_SCOPE | {"schema", "issued_unix", "deadline_unix", "limit_seconds"}
PROBE_FIELDS = JOB_SCOPE | {
    "schema", "job_sha256", "provider", "gpu_probe", "update", "max_train_tokens", "max_validation_tokens",
    "smoke_nll", "checkpoint_sha256", "resumed_update", "resume_verified", "eligible_for_comparison",
    "device", "cuda", "visible_devices", "vram_mib", "started_unix", "finished_unix", "elapsed_seconds",
    "runner_seconds", "base_verify_seconds",
}
STATS_FIELDS = {"target_tokens", "tokens", "mean_nll", "learning_rate", "gradient_norm", "group_norms",
                "seconds", "tokens_per_second", "vram_peak_bytes", "vram_reserved_bytes"}
TELEMETRY_FIELDS = {"seconds", "tokens_per_second", "vram_peak_bytes", "vram_reserved_bytes"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(raw):
    return sha256(raw).hexdigest()


def pin(value):
    return isinstance(value, str) and HEX.fullmatch(value) is not None


def positive(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def pinned_document(path, expected):
    _assert_no_links(path)
    require(path.is_file() and path.stat().st_nlink == 1 and 0 < path.stat().st_size <= 32768,
            f"Unexpected JSON file: {path.name}")
    raw = path.read_bytes()
    require(pin(expected) and digest(raw) == expected, f"SHA-256 mismatch: {path.name}")
    value = json.loads(raw)
    require(type(value) is dict and job.canonical_json(value) == raw, f"Expected canonical JSON: {path.name}")
    return value


def frozen_bundle(path):
    _assert_no_links(path)
    require(path.is_file() and path.stat().st_nlink == 1 and path.stat().st_size == 482896
            and job.source_pin() == SOURCE_PIN, "Expected the reviewed V2 bundle and training code")
    frozen = job.release.read_frozen(path, BUNDLE_PIN, job.QWEN_EOS_ID)
    require(frozen.recipe == job.qlora.Recipe("V2", 3407, "T4", 16) and len(frozen.pairs.rows) == 512
            and frozen.verification["spot_checked"] == 102, "Unexpected V2 split, recipe or owner review")
    return frozen


def verify_job(metadata):
    require(metadata.keys() == JOB_FIELDS and metadata["schema"] == "vietlaw-modal-t4-job/1"
            and isinstance(metadata["run_id"], str) and RUN.fullmatch(metadata["run_id"])
            and isinstance(metadata["owner_tag"], str) and OWNER.fullmatch(metadata["owner_tag"])
            and (metadata["workspace"], metadata["environment"], metadata["phase"], metadata["arm"],
                 metadata["bundle_sha256"], metadata["source_sha256"], metadata["lock_sha256"],
                 metadata["seed"]) == (WORKSPACE, ENVIRONMENT, "probe", "C4", BUNDLE_PIN, SOURCE_PIN, LOCK_PIN, 3407)
            and type(metadata["seed"]) is int, "Unexpected Modal job, training recipe or workspace")
    issued, deadline, limit = (metadata[k] for k in ("issued_unix", "deadline_unix", "limit_seconds"))
    require(all(type(v) is int for v in (issued, deadline, limit)) and 0 <= issued < deadline
            and 120 <= limit <= 3600 and limit <= deadline - issued <= limit + 1800,
            "Unexpected Modal job lease")


def probe_dimensions(frozen):
    data = job.qlora.partition(frozen.pairs, "C4", job.QWEN_EOS_ID)
    plan = job.qlora.schedule(len(data.train), frozen.recipe)
    longest_input = max(range(len(data.train)), key=lambda i: len(data.train[i].input_ids))
    longest_target = max(range(len(data.train)), key=lambda i: data.train[i].supervised_tokens)
    first = tuple(dict.fromkeys((longest_input, longest_target, *plan[0].indices)))[:len(plan[0].indices)]
    dimensions = {"max_train_tokens": len(data.train[longest_input].input_ids),
                  "max_validation_tokens": max(len(row.input_ids) for row in data.validation)}
    measured = [(sum(len(data.train[i].input_ids) for i in indices),
                 sum(data.train[i].supervised_tokens for i in indices))
                for indices in (first, plan[1].indices)]
    probe_inputs = job.qlora.digest({"probe_only": True, "inputs": data.inputs_pin, "indices": first})
    return measured, dimensions, probe_inputs


def check_update(update, expected, vram_mib):
    require(type(update) is dict and update.keys() == STATS_FIELDS and
            type(update["tokens"]) is int and type(update["target_tokens"]) is int and
            (update["tokens"], update["target_tokens"]) == expected,
            "Probe update token counts differ from the registered schedule")
    norms = update["group_norms"]
    require(type(norms) is dict and set(norms) == set(job.qlora.TARGETS) and all(map(positive, norms.values()))
            and all(positive(update[key]) for key in
                    ("gradient_norm", "mean_nll", "learning_rate", "seconds", "tokens_per_second"))
            and math.isclose(update["tokens"] / update["seconds"], update["tokens_per_second"], rel_tol=1e-8)
            and type(update["vram_peak_bytes"]) is type(update["vram_reserved_bytes"]) is int
            and 0 < update["vram_peak_bytes"] <= update["vram_reserved_bytes"] <= vram_mib * 2**20,
            "Expected positive gradients, consistent timing and valid T4 memory use")


def check_probe_state(raw, proof, probe_inputs):
    encoded = json.loads(raw)
    require(job.canonical_json(encoded) == raw and type(encoded) is list and len(encoded) == 2
            and encoded[0] == "dict" and type(encoded[1]) is list, "Invalid probe checkpoint state")
    # These four entries use scalar values throughout. The binary optimizer and RNG files
    # have already been checked against their manifest and are loaded by the GPU runner.
    keys = {"cursor", "inputs", "evaluations", "updates"}
    require(all(type(item) is list and len(item) == 2 and type(item[0]) is str for item in encoded[1]),
            "Invalid probe checkpoint state")
    selected = [item for item in encoded[1] if item[0] in keys]
    require(len(selected) == len(keys) and {key for key, value in selected} == keys,
            "Missing or duplicate probe checkpoint state entries")
    try:
        state = _unpack_state(["dict", selected], {})
    except (TypeError, KeyError, ValueError) as error:
        raise ValueError("Invalid scalar fields in the probe checkpoint state") from error
    update = {key: value for key, value in proof["update"].items() if key not in TELEMETRY_FIELDS}
    expected = {"cursor": 1, "inputs": probe_inputs, "evaluations": [{"step": 1, "mean_nll": proof["smoke_nll"]}],
                "updates": [{"step": 1, "epoch": 1, **update}]}
    require(job.canonical_json(state) == job.canonical_json(expected),
            "Probe checkpoint state differs from the registered schedule or measured update")


def verify_probe(*, metadata_path, job_sha, result, probe_sha, bundle):
    metadata = pinned_document(metadata_path, job_sha)
    verify_job(metadata)
    _assert_no_links(result)
    require(result.is_dir() and {entry.name for entry in result.iterdir()} == {"gpu-probe.json", "step-000001"},
            "Expected the probe receipt and the step-000001 checkpoint")
    proof = pinned_document(result / "gpu-probe.json", probe_sha)
    require(proof.keys() == PROBE_FIELDS and proof["schema"] == "vietlaw-modal-t4-probe/1"
            and proof["provider"] == PROVIDER and proof["job_sha256"] == job_sha
            and all(type(proof[k]) is type(metadata[k]) and proof[k] == metadata[k] for k in JOB_SCOPE),
            "Modal probe scope differs from the registered lease")
    require(proof["device"] in ("Tesla T4", "NVIDIA T4") and proof["cuda"] == "12.4"
            and type(proof["visible_devices"]) is int and proof["visible_devices"] == 1
            and type(proof["vram_mib"]) is int and 14 * 1024 <= proof["vram_mib"] <= 16 * 1024,
            "Expected one visible T4 with CUDA 12.4")
    require(proof["gpu_probe"] is True and proof["resume_verified"] is True
            and proof["eligible_for_comparison"] is False
            and pin(proof["checkpoint_sha256"]) and positive(proof["smoke_nll"]),
            "The Modal probe did not verify the checkpoint resume")
    runner, check, elapsed = (proof[k] for k in ("runner_seconds", "base_verify_seconds", "elapsed_seconds"))
    started, finished = (proof[k] for k in ("started_unix", "finished_unix"))
    require(all(map(positive, (runner, check, elapsed))) and check + runner <= elapsed + 0.05
            and type(started) is type(finished) is int
            and metadata["issued_unix"] <= started < finished <= metadata["deadline_unix"]
            and elapsed <= metadata["limit_seconds"] and abs(finished - started - elapsed) <= 2,
            "Probe timings differ from the registered window")

    frozen = frozen_bundle(bundle)
    counts, dimensions, probe_inputs = probe_dimensions(frozen)
    require(all(type(proof[key]) is int and proof[key] == value for key, value in dimensions.items()),
            "Probe did not exercise the registered longest training and validation inputs")
    updates = [proof["update"], proof["resumed_update"]]
    for update, expected in zip(updates, counts, strict=True):
        check_update(update, expected, proof["vram_mib"])
    require(sum(update["seconds"] for update in updates) < runner, "Update times exceed the runner window")
    identities = job.identities(frozen, run_id=metadata["run_id"], budget_sha256=job_sha)
    registration_sha = job.registration.registration_pin(identities)
    checkpoint = read_checkpoint(result / "step-000001", identities["C4"],
                                 expected_manifest_sha256=proof["checkpoint_sha256"])
    require(checkpoint.step == checkpoint.epoch == 1 and checkpoint.state_files.keys() == STATE_MEMBERS,
            "Probe checkpoint inventory differs from the registered step")
    check_probe_state(checkpoint.state_files["state.json"], proof, probe_inputs)
    return {
        **{key: metadata[key] for key in JOB_SCOPE},
        "schema": "vietlaw-modal-v2-probe-verified/1", "provider": PROVIDER, "verified_v2_modal_probe": True,
        "probe_sha256": probe_sha, "job_sha256": job_sha, "registration_sha256": registration_sha,
        **{key: proof[key] for key in ("device", "cuda", "visible_devices", "vram_mib", "started_unix",
                                       "finished_unix", "runner_seconds", "base_verify_seconds", "elapsed_seconds",
                                       "checkpoint_sha256", "smoke_nll")},
        **dimensions,
        "resume_verified": True, "update_rate": [row["tokens_per_second"] for row in updates],
        "update_seconds": [row["seconds"] for row in updates],
        "update_group_norms": [row["group_norms"] for row in updates],
        "vram_peak_bytes": max(row["vram_peak_bytes"] for row in updates),
        "training_completed": False, "eligible_for_comparison": False, "acceptance_evidence": False,
    }


def estimate(report, frozen, profile_path, *, provider_limit=DEFAULT_PROVIDER_LIMIT, available_usd=None):
    profile = pinned_document(profile_path, PROFILE_PIN)
    require((profile["source_sha256"], profile["bundle_sha256"]) == (SOURCE_PIN, BUNDLE_PIN)
            and report.get("schema") == "vietlaw-modal-v2-probe-verified/1"
            and report.get("verified_v2_modal_probe") is True
            and (report["source_sha256"], report["bundle_sha256"]) == (SOURCE_PIN, BUNDLE_PIN),
            "Expected the verified Modal probe and measured timing profile")
    require(type(provider_limit) is int and 0 < provider_limit <= 86400 and
            (available_usd is None or isinstance(available_usd, Decimal)
             and available_usd.is_finite() and available_usd >= 0),
            "Unexpected runtime or available funds")

    throughput = min(*report["update_rate"], profile["tokens_per_second"])
    setup_seconds = max(profile["setup_seconds"], report["elapsed_seconds"])
    expensive_validation = 2 * max(report["update_seconds"])
    arms = {}
    for arm in job.ARMS:
        data = job.qlora.partition(frozen.pairs, arm, job.QWEN_EOS_ID)
        plan = job.qlora.schedule(len(data.train), frozen.recipe)
        tokens = [sum(len(data.train[i].input_ids) for i in step.indices) for step in plan]
        validation_steps = [step.step for step in plan if step.validate]
        baseline = profile["arms"][arm]
        require(tokens == baseline["step_tokens"] and len(plan) == 112 and validation_steps == [28, 56, 84, 112],
                "Timing profile differs from the registered optimization windows")
        validation_seconds = max(baseline["validation_seconds"], expensive_validation)
        seconds = math.ceil(1.25 * (setup_seconds + sum(tokens) / throughput
                                    + len(validation_steps) * validation_seconds) + 300)
        cost = (USD_PER_HOUR * seconds / 3600).quantize(Decimal("0.0001"), rounding=ROUND_CEILING)
        arms[arm] = {
            "estimated_seconds": seconds, "estimated_usd": str(cost), "fits_provider_limit": seconds <= provider_limit,
            "updates": len(plan), "validations": len(validation_steps), "validation_steps": validation_steps,
            "total_update_tokens": sum(tokens), "estimated_validation_seconds": validation_seconds,
        }
    combined = sum(Decimal(row["estimated_usd"]) for row in arms.values())
    fits_runtime = all(row["fits_provider_limit"] for row in arms.values())
    return {
        "schema": "vietlaw-modal-v2-training-estimate/1", "probe_sha256": report["probe_sha256"],
        "timing_profile_sha256": PROFILE_PIN, "arms": arms, "assumed_usd_per_hour": str(USD_PER_HOUR),
        "combined_estimated_seconds": sum(row["estimated_seconds"] for row in arms.values()),
        "combined_estimated_usd": str(combined), "provider_limit_seconds": provider_limit,
        "reference_tokens_per_second": throughput, "reserved_setup_seconds": setup_seconds,
        "available_usd": str(available_usd) if available_usd is not None else None,
        "remaining_after_pair_usd": str(available_usd - combined) if available_usd is not None else None,
        "admissible": (fits_runtime and combined <= available_usd) if available_usd is not None else (
            None if fits_runtime else False),
        "acceptance_evidence": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--job-sha", required=True, help="SHA-256 recorded before uploading the lease")
    parser.add_argument("--result", type=Path, required=True, help="Folder containing gpu-probe.json and step-000001")
    parser.add_argument("--probe-sha", required=True, help="SHA-256 independently captured from Modal logs")
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--timing-profile", type=Path, required=True)
    parser.add_argument("--provider-limit", type=int, default=DEFAULT_PROVIDER_LIMIT)
    parser.add_argument("--available-usd", type=Decimal)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = verify_probe(metadata_path=args.job, job_sha=args.job_sha, result=args.result,
                              probe_sha=args.probe_sha, bundle=args.bundle)
        result["training_estimate"] = estimate(result, frozen_bundle(args.bundle), args.timing_profile,
                                               provider_limit=args.provider_limit, available_usd=args.available_usd)
        raw = job.canonical_json(result)
        with args.out.open("xb") as stream:
            stream.write(raw)
        print(digest(raw))
    except (KeyError, TypeError, ValueError, OSError, OverflowError, InvalidOperation) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
