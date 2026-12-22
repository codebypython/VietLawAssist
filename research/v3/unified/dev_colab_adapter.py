"""Verify a private Colab Free T4 V2 export before publishing one D80 adapter."""
from __future__ import annotations

import argparse
from dataclasses import asdict
from hashlib import sha256
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory

from VietLawAssist_Cloud_V2.training.v3 import kaggle_job, kaggle_release, qlora, registration
from VietLawAssist_Cloud_V2.training.v3.checkpoint import (
    _assert_safe_directory, _is_digest, canonical_json, read_checkpoint,
)
from VietLawAssist_Cloud_V2.training.v3.paired_cpu import _unpack_state
from research.v3.unified import dev_adapter as dev
from research.v3.unified.judge_schema import strict_json


ORIGIN = "colab_v2_t4"
LEASE = "vietlaw-colab-free-v2-lease/1"
COMPLETION = "vietlaw-colab-free-v2-completion/1"
READBACK = "vietlaw-colab-free-v2-readback/1"
PROVIDER = "colab"
EXTRA_PINS = {"colab_runner_sha256", "colab_completion_sha256", "colab_readback_sha256"}
_TIMING = {"seconds", "tokens_per_second", "vram_peak_bytes", "vram_reserved_bytes"}
_STATE_FILES = {dev.WEIGHTS, dev.CONFIG, "state.json", "state.safetensors"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(raw):
    return sha256(raw).hexdigest()


def identities(frozen, *, run_id, original_lease_sha256, colab_runner_sha256):
    """Use the common training identities with distinct Colab launcher provenance."""
    require(all(_is_digest(pin) for pin in (original_lease_sha256, colab_runner_sha256)),
            "A pinned Colab runner and original allocation are required")
    pair = kaggle_job.identities(frozen, run_id=run_id, budget_sha256=original_lease_sha256)
    code = qlora.digest({"training_source_sha256": kaggle_job.source_pin(),
                        "colab_runner_sha256": colab_runner_sha256})
    return {arm: {**identity, "code_sha": code} for arm, identity in pair.items()}


def _lease(value, *, bundle_pin, seed, run_id, runner_pin):
    fields = {"schema", "plan", "provider", "tier", "gpu", "bundle_sha256", "seed", "run_id",
              "training_source_sha256", "colab_runner_sha256", "allocation_evidence_sha256",
              "issued_unix", "launch_before_unix", "expires_unix", "arm_seconds"}
    expected = (LEASE, kaggle_release.PLAN, PROVIDER, "free", "T4", bundle_pin, seed, run_id,
                kaggle_job.source_pin(), runner_pin)
    require(value.keys() == fields and tuple(value[k] for k in (
        "schema", "plan", "provider", "tier", "gpu", "bundle_sha256", "seed", "run_id",
        "training_source_sha256", "colab_runner_sha256",
    )) == expected and type(value["seed"]) is int and _is_digest(value["allocation_evidence_sha256"]),
            "Colab lease does not match the pinned training request")
    times = [value[k] for k in ("issued_unix", "launch_before_unix", "expires_unix")]
    bounds = value["arm_seconds"]
    require(all(type(x) is int and x > 0 for x in times) and times[0] < times[1] <= times[2]
            and isinstance(bounds, dict) and bounds.keys() == dev.RECIPES.keys()
            and all(type(x) is int and 0 <= x <= times[2] - times[0] for x in bounds.values())
            and any(bounds.values()), "Invalid Colab allocation time bounds")
    return value


def _completion(value, *, identity, arm, bundle_pin, seed, runner_pin, pair_pin, original_pin, active_pin, lease):
    scope = dict(schema=COMPLETION, provider=PROVIDER, tier="free", run_id=identity["run_id"], arm=arm,
                 seed=seed, bundle_sha256=bundle_pin, training_source_sha256=kaggle_job.source_pin(),
                 colab_runner_sha256=runner_pin, registration_sha256=pair_pin, original_lease_sha256=original_pin,
                 active_lease_sha256=active_pin, visible_devices=1, cuda_visible_devices="0",
                 detached_process=True, exit_code=0, timeout_seconds=lease["arm_seconds"][arm])
    fields = scope.keys() | {"device", "started_unix", "finished_unix", "run_receipt_sha256",
                             "session_sha256", "resume_checkpoint_sha256"}
    require(value.keys() == fields and all(type(value[k]) is type(v) and value[k] == v for k, v in scope.items())
            and value["device"] in ("Tesla T4", "NVIDIA T4")
            and all(_is_digest(value[k]) for k in ("run_receipt_sha256", "session_sha256"))
            and (value["resume_checkpoint_sha256"] is None or _is_digest(value["resume_checkpoint_sha256"])),
            "Colab completion does not match the registered T4 process")
    start, end, limit = value["started_unix"], value["finished_unix"], value["timeout_seconds"]
    require(type(start) is int and type(end) is int and limit > 0
            and lease["issued_unix"] <= start < lease["launch_before_unix"]
            and start < end <= min(lease["expires_unix"], start + limit),
            "Colab process ran outside its allocation")
    return value


def _readback(doc, done, *, done_pin, checkpoint_pin):
    expected = dict(schema=READBACK, provider=PROVIDER, session_sha256=done["session_sha256"],
                    run_id=done["run_id"], shutdown_confirmed=True, completion_sha256=done_pin,
                    active_lease_sha256=done["active_lease_sha256"], run_receipt_sha256=done["run_receipt_sha256"],
                    checkpoint_sha256=checkpoint_pin, resume_checkpoint_sha256=done["resume_checkpoint_sha256"])
    require(doc.keys() == expected.keys() | {"readback_unix", "resume"}
            and all(type(doc[k]) is type(v) and doc[k] == v for k, v in expected.items())
            and type(doc["readback_unix"]) is int and doc["readback_unix"] >= done["finished_unix"],
            "Missing independent Colab artifact readback or shutdown confirmation")
    return doc["resume"]


def _metrics_only(row):
    return {key: value for key, value in row.items() if key not in _TIMING}


def _resume_history(root, proof, completed, done, lease, identity, plan, frozen):
    pin = done["resume_checkpoint_sha256"]
    if pin is None:
        require(proof is None and done["original_lease_sha256"] == done["active_lease_sha256"],
                "A new run requires the original active lease")
        return 0
    require(isinstance(proof, dict) and proof.keys() == {"step", "prior_finished_unix", "updates"}
            and type(proof["step"]) is int and 1 <= proof["step"] < len(plan)
            and plan[proof["step"] - 1].validate
            and type(proof["prior_finished_unix"]) is int and 0 < proof["prior_finished_unix"] <= lease["issued_unix"]
            and done["active_lease_sha256"] != done["original_lease_sha256"],
            "Resume requires a prior validation checkpoint and refreshed Colab lease")
    step = proof["step"]
    prefix = root / "prior"
    container = _assert_safe_directory(prefix)
    restored = read_checkpoint(container / f"step-{step:06d}", identity, expected_manifest_sha256=pin)
    require(restored.state_files.keys() == _STATE_FILES and restored.step == step
            and restored.epoch == plan[step - 1].epoch, "Resume checkpoint state or counters changed")
    state = strict_json(restored.state_files["state.json"].decode("utf-8"))
    require(isinstance(state, list) and len(state) == 2 and state[0] == "dict" and isinstance(state[1], list)
            and all(isinstance(pair, list) and len(pair) == 2 and isinstance(pair[0], str) for pair in state[1]),
            "Resume checkpoint lacks optimizer metadata")
    items = dict(state[1])
    require(len(items) == len(state[1]) and set(items) == {
        "numpy", "python", "torch", "cuda", "optimizer", "scheduler", "scaler", "cursor",
        "inputs", "evaluations", "updates",
    } and isinstance(items["cuda"], list) and len(items["cuda"]) == 2
            and items["cuda"][0] == "tensor" and isinstance(items["cuda"][1], str), "Resume checkpoint lacks registered CUDA optimizer state")
    try:
        cursor, input_pin, updates, evaluations = (
            _unpack_state(items[name], {}) for name in ("cursor", "inputs", "updates", "evaluations")
        )
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ValueError("Malformed deterministic resume history") from exc
    batches = qlora.partition(frozen.pairs, done["arm"], kaggle_job.QWEN_EOS_ID)
    expected_inputs = qlora.digest([[qlora._row_pin(row) for row in split] for split in (batches.train, batches.validation)]
                                   + [[asdict(s) for s in plan], "cuda", "torch.float16"])
    require(type(cursor) is int and cursor == step and input_pin == expected_inputs
            and isinstance(updates, list) and len(updates) == step and isinstance(evaluations, list)
            and all(isinstance(row, dict) for row in (*updates, *evaluations)) and evaluations,
            "Resume checkpoint cursor or history is incomplete")
    evaluations[-1] = {**evaluations[-1], "manifest_sha256": pin}
    require(isinstance(completed.get("validation"), list)
            and completed["validation"][:len(evaluations)] == evaluations, "Resumed validation prefix changed")
    names = [f"update-{i:06d}.json" for i in range(1, step + 1)]
    pins = proof["updates"]
    history = completed.get("training")
    require(isinstance(history, list) and len(history) > step and isinstance(pins, dict)
            and pins.keys() == set(names) and all(_is_digest(value) for value in pins.values()),
            "Pinned optimizer logs are required for all prior updates")
    prefix_rows = []
    for i, name in enumerate(names):
        old = dev._pinned_json(container / name, pins[name], "prior Colab update")
        dev._verify_update(old)
        require(history[i] == _metrics_only(old) == updates[i], "Resumed optimizer history changed")
        prefix_rows.append(old)
    completed["training"] = [*prefix_rows, *history[step:]]
    return step


def _verify_export(*, artifact_root, readback, readback_pin, original_lease, original_lease_pin,
                   active_lease_pin, completion_pin, colab_runner_pin, bundle, bundle_pin,
                   run_id, arm, seed, checkpoint_pin):
    dev._validate_arm_seed(arm, seed)
    require(all(_is_digest(pin) for pin in (readback_pin, original_lease_pin, active_lease_pin, completion_pin,
                                          colab_runner_pin, bundle_pin, checkpoint_pin)),
            "Every Colab artifact requires an independent SHA-256")
    root = _assert_safe_directory(artifact_root)
    require(not readback.resolve(strict=True).is_relative_to(root.resolve(strict=True)), "Colab operator readback must be stored outside the export")
    frozen = kaggle_release.read_frozen(bundle, bundle_pin, kaggle_job.QWEN_EOS_ID)
    require((frozen.recipe.version, frozen.recipe.seed, frozen.recipe.gpu, frozen.recipe.rank)
            == ("V2", seed, "T4", 16)
            and frozen.verification["spot_checked"] >= ceil(.15 * len(frozen.pairs.rows)),
            "V2 training bundle differs from the requested T4 run or owner review")
    lease_args = dict(bundle_pin=bundle_pin, seed=seed, run_id=run_id, runner_pin=colab_runner_pin)
    original = _lease(dev._pinned_json(original_lease, original_lease_pin, "original Colab lease"), **lease_args)
    lease = _lease(dev._pinned_json(root / "lease.json", active_lease_pin, "active Colab lease"), **lease_args)
    require(original["arm_seconds"][arm] > 0 and lease["issued_unix"] >= original["issued_unix"],
            "Colab active allocation predates registration")
    pair = identities(frozen, run_id=run_id, original_lease_sha256=original_lease_pin,
                      colab_runner_sha256=colab_runner_pin)
    identity = pair[arm]
    done = _completion(dev._pinned_json(root / "completion.json", completion_pin, "Colab completion"),
                       identity=identity, arm=arm, bundle_pin=bundle_pin, seed=seed, runner_pin=colab_runner_pin,
                       pair_pin=registration.registration_pin(pair), original_pin=original_lease_pin,
                       active_pin=active_lease_pin, lease=lease)
    proof = _readback(dev._pinned_json(readback, readback_pin, "Colab operator readback"),
                      done, done_pin=completion_pin, checkpoint_pin=checkpoint_pin)
    run_pin = done["run_receipt_sha256"]
    receipt = dev._pinned_json(root / "run-receipt.json", run_pin, "Colab run receipt")
    elapsed = receipt.get("elapsed_seconds")
    require(receipt.get("active_quota_receipt_sha256") == active_lease_pin and dev._nonnegative(elapsed)
            and 0 < elapsed <= min(done["timeout_seconds"], done["finished_unix"] - done["started_unix"] + 1),
            "Colab run receipt exceeds the active lease or elapsed time")
    plan = qlora.schedule(frozen.config["train"], frozen.recipe)
    cursor = _resume_history(root, proof, receipt, done, lease, identity, plan, frozen)
    chosen = dev._verify_run(receipt, frozen, pair, arm, checkpoint_pin)
    checkpoint_root = root / "prior" if cursor and chosen["step"] <= cursor else root
    restored = read_checkpoint(checkpoint_root / f"step-{chosen['step']:06d}", identity,
                               expected_manifest_sha256=checkpoint_pin)
    require(restored.state_files.keys() == _STATE_FILES and restored.step == chosen["step"]
            and restored.epoch == plan[restored.step - 1].epoch, "Selected checkpoint state or counters changed")
    data = dict(format=1, plan=kaggle_release.PLAN, origin=ORIGIN, arm=arm, seed=seed,
                training_recipe=dev.RECIPES[arm], data_version="V2", repository=qlora.MODEL, revision=qlora.REVISION,
                run_id=identity["run_id"], step=restored.step, epoch=restored.epoch,
                validation_mean_nll=chosen["mean_nll"], bundle_sha256=bundle_pin, run_receipt_sha256=run_pin,
                checkpoint_sha256=checkpoint_pin, registration_sha256=receipt["registration_sha256"],
                original_quota_sha256=original_lease_pin, active_quota_receipt_sha256=active_lease_pin,
                training_source_sha256=identity["code_sha"], tokenizer_sha256=identity["tokenizer_sha256"],
                adapter_sha256=digest(restored.state_files[dev.WEIGHTS]),
                adapter_config_sha256=digest(restored.state_files[dev.CONFIG]), colab_runner_sha256=colab_runner_pin,
                colab_completion_sha256=completion_pin, colab_readback_sha256=readback_pin,
                resume_checkpoint_sha256=done["resume_checkpoint_sha256"])
    return restored, data


def verify_exported_receipt(root, data, *, arm, seed):
    """Verify a pinned serving receipt once dev_adapter has selected the Colab origin."""
    dev._validate_arm_seed(arm, seed)
    allowed = {(s.step, s.epoch) for s in qlora.schedule(448, qlora.Recipe("V2", seed, "T4")) if s.validate}
    require(data.keys() == dev.RECEIPT_FIELDS | EXTRA_PINS | {"resume_checkpoint_sha256"}
            and type(data["format"]) is int and data["format"] == 1 and type(data["seed"]) is int
            and tuple(data[k] for k in ("origin", "plan", "arm", "seed", "training_recipe", "data_version",
                                        "repository", "revision")) == (
                ORIGIN, kaggle_release.PLAN, arm, seed, dev.RECIPES[arm], "V2", qlora.MODEL, qlora.REVISION)
            and all(_is_digest(data[k]) for k in dev.RECEIPT_PINS | EXTRA_PINS)
            and isinstance(data["run_id"], str) and data["run_id"].endswith("-" + arm)
            and type(data["step"]) is int and type(data["epoch"]) is int
            and (data["step"], data["epoch"]) in allowed and dev._nonnegative(data["validation_mean_nll"]),
            "Invalid Colab D80 adapter provenance")
    resume = data["resume_checkpoint_sha256"]
    require((resume is None and data["original_quota_sha256"] == data["active_quota_receipt_sha256"])
            or (_is_digest(resume) and data["original_quota_sha256"] != data["active_quota_receipt_sha256"]),
            "Colab receipt does not match its original allocation or resume")
    expected_source = qlora.digest({"training_source_sha256": kaggle_job.source_pin(),
                                    "colab_runner_sha256": data["colab_runner_sha256"]})
    require(expected_source == data["training_source_sha256"], "Colab training source differs")
    dev._verify_serving_files(root, data)
    return data


def intake(*, output: Path, **options):
    """Publish only the verified inference files in a fresh directory."""
    require(not output.exists() and not output.is_symlink(), "Adapter output already exists")
    restored, data = _verify_export(**options)
    output.parent.mkdir(parents=True, exist_ok=True)
    parent = _assert_safe_directory(output.parent)
    with TemporaryDirectory(dir=parent) as scratch:
        publishing = Path(scratch) / "adapter"
        publishing.mkdir()
        for name in (dev.WEIGHTS, dev.CONFIG):
            (publishing / name).write_bytes(restored.state_files[name])
        dev.validate_safetensors(publishing / dev.WEIGHTS)
        raw = canonical_json(data)
        (publishing / dev.RECEIPT_NAME).write_bytes(raw)
        verify_exported_receipt(publishing, data, arm=options["arm"], seed=options["seed"])
        reservation = parent / f".{output.name}.colab-intake.lock"
        reservation.mkdir()
        try:
            require(not output.exists() and not output.is_symlink(), "Adapter output already exists")
            publishing.rename(output)
        finally:
            reservation.rmdir()
    return digest(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ("artifact-root", "readback", "original-lease", "bundle", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    for name in ("readback-pin", "original-lease-pin", "active-lease-pin", "completion-pin",
                 "colab-runner-pin", "bundle-pin", "checkpoint-pin", "run-id"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--arm", choices=tuple(dev.RECIPES), required=True)
    parser.add_argument("--seed", type=int, required=True)
    try:
        print(intake(**vars(parser.parse_args())))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
