"""Continue a registered Modal T4 run after the provider replaces its task."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import time

if __package__:
    from . import modal_train as m
else:
    # Python -I leaves the directory of this script out of sys.path.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import modal_train as m

from VietLawAssist_Cloud_V2.training.v3.checkpoint import (
    _assert_no_links, _assert_safe_directory, _is_digest, read_checkpoint,
)
from VietLawAssist_Cloud_V2.training.v3.paired_cpu import _unpack_state


TIMING = {"seconds", "tokens_per_second", "vram_peak_bytes", "vram_reserved_bytes"}
UPDATE_FIELDS = {
    "step", "epoch", "mean_nll", "learning_rate", "gradient_norm", "group_norms",
    "target_tokens", "tokens",
} | TIMING
STATE_FILES = {"adapter_config.json", "adapter_model.safetensors", "state.json", "state.safetensors"}
CHECKPOINT = re.compile(r"step-[0-9]{6}")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_admission(path, job_pin, *, initial_start, observed):
    """Validate the same frozen train job using its original start, even on a later task."""
    _assert_no_links(path)
    require(path.is_file() and path.stat().st_nlink == 1 and path.stat().st_size <= 4096,
            "Invalid Modal job document")
    raw = path.read_bytes()
    value = json.loads(raw)
    require(_is_digest(job_pin) and m.sha256(raw).hexdigest() == job_pin and isinstance(value, dict)
            and value.keys() == m.JOB_FIELDS and m.canonical_json(value) == raw,
            "Modal job bytes or registration differ")
    require(
        (value["schema"], value["workspace"], value["environment"], value["phase"], value["bundle_sha256"],
         value["source_sha256"], value["lock_sha256"], value["seed"])
        == (m.JOB_SCHEMA, m.WORKSPACE, m.ENVIRONMENT, "train", m.BUNDLE_SHA, m.SOURCE_SHA, m.LOCK_SHA, 3407)
        and type(value["seed"]) is int and value["arm"] in ("C3", "C4")
        and isinstance(value["run_id"], str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,92}", value["run_id"])
        and isinstance(value["owner_tag"], str) and re.fullmatch(r"[a-f0-9]{32}", value["owner_tag"]),
        "Replaced Modal task differs from the frozen training job",
    )
    issued, deadline, limit = (value[k] for k in ("issued_unix", "deadline_unix", "limit_seconds"))
    require(all(type(item) is int for item in (issued, deadline, limit, initial_start, observed))
            and 300 <= limit <= 43_200 and limit <= deadline - issued <= limit + 1800
            and 0 <= issued <= initial_start < min(issued + 1800, deadline - 60),
            "Invalid original Modal start or registered lease")
    effective_deadline = min(deadline, initial_start + limit)
    require(initial_start <= observed < effective_deadline, "Modal training lease has expired or not begun")
    return value, effective_deadline


def read_history(raw):
    encoded = json.loads(raw)
    require(m.canonical_json(encoded) == raw and isinstance(encoded, list) and len(encoded) == 2
            and encoded[0] == "dict" and isinstance(encoded[1], list), "Invalid training state")
    keys = [field[0] for field in encoded[1]]
    require(len(keys) == len(set(keys)), "Repeated training state fields")
    selected = {"cursor", "updates", "evaluations"}
    history = {key: _unpack_state(field, {}) for key, field in encoded[1] if key in selected}
    require(history.keys() == selected, "Missing checkpoint training history")
    return history


def update_row(path, expected, step, vram_bytes, *, stored):
    """Authenticate the common data and retain only timing measured by the producing task."""
    _assert_no_links(path)
    require(path.is_file() and path.stat().st_nlink == 1 and 0 < path.stat().st_size <= 32_768,
            "Missing or invalid optimizer telemetry file")
    raw = path.read_bytes()
    row = json.loads(raw)
    comparable = {key: item for key, item in row.items() if key not in TIMING} if stored else row
    require(isinstance(expected, dict)
            and row.keys() == UPDATE_FIELDS and m.canonical_json(row) == raw
            and m.canonical_json(comparable) == m.canonical_json(expected)
            and type(row["step"]) is int and type(row["epoch"]) is int
            and (row["step"], row["epoch"]) == (step.step, step.epoch),
            "Optimizer log differs from the training state")
    norms = row["group_norms"]
    require(isinstance(norms, dict) and norms.keys() == set(m.qlora.TARGETS)
            and all(type(item) in (int, float) and math.isfinite(item) for item in
                    (*norms.values(), row["seconds"], row["tokens_per_second"], row["mean_nll"],
                     row["learning_rate"], row["gradient_norm"]))
            and all(item > 0 for item in
                    (*norms.values(), row["seconds"], row["tokens_per_second"], row["gradient_norm"]))
            and min(row["mean_nll"], row["learning_rate"]) >= 0
            and all(type(row[key]) is int for key in ("target_tokens", "tokens", "vram_peak_bytes", "vram_reserved_bytes"))
            and 0 < row["target_tokens"] <= row["tokens"]
            and 0 < row["vram_peak_bytes"] <= row["vram_reserved_bytes"] <= vram_bytes
            and math.isclose(row["tokens_per_second"] * row["seconds"], row["tokens"], rel_tol=1e-8),
            "Invalid Modal optimizer timing or GPU memory telemetry")
    return row


@dataclass
class Prefix:
    root: Path
    checkpoint: tuple[Path, str]
    rows: list
    validation: list


def recover_prefix(root, identity, plan, vram_bytes):
    """Read a private local copy supplied by the checkpoint store."""
    root = _assert_safe_directory(root)
    entries = {p.name for p in root.iterdir()}
    if not entries:
        return None
    checkpoints = sorted(name for name in entries if CHECKPOINT.fullmatch(name))
    require(checkpoints, "Recovery directory has no complete Modal checkpoint")
    path = root / checkpoints[-1]
    _assert_safe_directory(path)
    pin = m.pin(path / "MANIFEST.json")
    saved = read_checkpoint(path, identity, expected_manifest_sha256=pin)
    cursor = saved.step
    require(type(cursor) is int and 1 <= cursor <= len(plan)
            and plan[cursor - 1].validate and saved.epoch == plan[cursor - 1].epoch
            and saved.state_files.keys() == STATE_FILES, "Recovery checkpoint is outside the validation schedule")
    expected_checkpoints = [f"step-{step.step:06d}" for step in plan[:cursor] if step.validate]
    expected_updates = [f"update-{step.step:06d}.json" for step in plan[:cursor]]
    require(checkpoints == expected_checkpoints and entries == set(checkpoints + expected_updates),
            "Recovery directory contains incomplete or out-of-schedule history")
    history = read_history(saved.state_files["state.json"])
    require(type(history["cursor"]) is int and history["cursor"] == cursor
            and isinstance(history["updates"], list) and len(history["updates"]) == cursor
            and isinstance(history["evaluations"], list) and len(history["evaluations"]) == len(checkpoints),
            "Cannot reconcile recovered optimizer and validation history")
    rows = [
        update_row(root / name, expected, step, vram_bytes, stored=True)
        for name, expected, step in zip(expected_updates, history["updates"], plan)
    ]
    evaluation = []
    for index, (name, record) in enumerate(zip(checkpoints, history["evaluations"])):
        predecessor = index < len(checkpoints) - 1
        metadata = {"step", "mean_nll", "manifest_sha256"} if predecessor else {"step", "mean_nll"}
        checkpoint_dir = _assert_safe_directory(root / name)
        recorded_pin = m.pin(checkpoint_dir / "MANIFEST.json")
        require(isinstance(record, dict) and record.keys() == metadata
                and type(record["step"]) is int and name == f"step-{record['step']:06d}"
                and (not predecessor or record["manifest_sha256"] == recorded_pin),
                "Validation history points to another Modal checkpoint")
        evaluation.append(dict(record, manifest_sha256=recorded_pin))
    m.registration.shortlist(evaluation)
    require(not any(m.qlora.selection([row["mean_nll"] for row in evaluation[:size]])[1]
                    for size in range(1, len(evaluation))), "Training continued after the registered stop")
    return Prefix(root, (path, pin), rows, evaluation)


def copy_prefix(prefix, output):
    for step in prefix.validation:
        directory = f"step-{step['step']:06d}"
        shutil.copytree(prefix.root / directory, output / directory)
    for row in prefix.rows:
        filename = f"update-{row['step']:06d}.json"
        with (prefix.root / filename).open("rb") as original, (output / filename).open("xb") as destination:
            shutil.copyfileobj(original, destination)


def resumed_rows(result, prefix, output, plan, vram_bytes):
    training = result["training"]
    validation = result["validation"]
    start = len(prefix.rows) if prefix else 0
    require(isinstance(training, list) and start < len(training) <= len(plan)
            and [row["step"] for row in validation] == [step.step for step in plan[:len(training)] if step.validate]
            and validation[-1]["step"] == len(training), "Final optimizer and validation roster differs")
    if prefix:
        require(m.canonical_json(validation[:len(prefix.validation)]) == m.canonical_json(prefix.validation)
                and m.canonical_json(training[:start]) == m.canonical_json(
                    [{key: value for key, value in row.items() if key not in TIMING} for row in prefix.rows]
                ), "Resumed execution returned an inconsistent training prefix")
    rows = prefix.rows.copy() if prefix else []
    for row, step in zip(training[start:], plan[start:]):
        rows.append(update_row(output / f"update-{step.step:06d}.json", row, step, vram_bytes, stored=False))
    if prefix:
        copy_prefix(prefix, output)
    result["training"] = rows
    return result


def terminal_result(prefix, identity, pair_pin):
    from safetensors import safe_open

    with safe_open(str(prefix.checkpoint[0] / "adapter_model.safetensors"), framework="np") as handle:
        parameters = sum(math.prod(handle.get_slice(name).get_shape()) for name in handle.keys())
    require(parameters == 40_370_176, "Terminal checkpoint has the wrong trainable parameter count")
    validation = prefix.validation
    best, early_stop = m.qlora.selection([row["mean_nll"] for row in validation])
    return dict(best=validation[best], last=validation[-1], training=prefix.rows, validation=validation,
                early_stop=early_stop, trainable_parameters=parameters, run_id=identity["run_id"],
                arm=identity["arm"], registration_sha256=pair_pin, config_sha256=identity["config_sha256"],
                dev_candidates=m.registration.shortlist(validation))


def run(job_path, base, output, resume_root, *, job_sha, initial_start):
    entered = time.monotonic()
    observed = time.time()
    m.check_process()
    value, deadline = read_admission(job_path, job_sha, initial_start=initial_start, observed=int(observed))
    monotonic_deadline = entered + (deadline - observed)
    arm = value["arm"]

    def live():
        return m.now() < deadline and time.monotonic() < monotonic_deadline

    if m.job.source_pin() != m.SOURCE_SHA or m.pin(m.ROOT / "cu124-lock.txt") != m.LOCK_SHA:
        raise ValueError("Modal image source or wheel lock has changed")
    frozen = m.release.read_frozen(m.ROOT / "bundle.zip", m.BUNDLE_SHA, m.job.QWEN_EOS_ID)
    m.verify_frozen(frozen)
    pair = m.job.identities(frozen, run_id=value["run_id"], budget_sha256=job_sha)
    pair_pin = m.registration.registration_pin(pair)
    plan = m.qlora.schedule(448, frozen.recipe)

    def authorize(digest, requested_arm):
        return digest == pair_pin and requested_arm == arm and live()

    m.prepare_output(output, value)
    m.job.ensure_disk(base, output, fetch=False)
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", TOKENIZERS_PARALLELISM="false")
    m.qlora.require_live(live)
    hardware = m.read_hardware()
    vram_bytes = hardware["vram_mib"] * 2**20
    print("Verified device", hardware["device"], "CUDA", hardware["cuda"], flush=True)
    base_started = time.monotonic()
    m.qlora.verify_base(base)
    base_verify_seconds = time.monotonic() - base_started
    m.qlora.require_live(live)
    output.mkdir()
    runner_started = time.monotonic()
    prefix = recover_prefix(resume_root, pair[arm], plan, vram_bytes)
    terminal = prefix and (len(prefix.rows) == len(plan)
                           or m.qlora.selection([row["mean_nll"] for row in prefix.validation])[1])
    print("Started", arm, "train", value["run_id"], "after step", len(prefix.rows) if prefix else 0, flush=True)
    if terminal:
        result = terminal_result(prefix, pair[arm], pair_pin)
        copy_prefix(prefix, output)
    else:
        result = m.registration.run_arm(
            pairs=frozen.pairs, recipe=frozen.recipe, eos_id=m.job.QWEN_EOS_ID, arm=arm,
            identities=pair, expected_pin=pair_pin, authorize=authorize, root=output, base=base,
            resume=prefix.checkpoint if prefix else None,
        )
        result = resumed_rows(result, prefix, output, plan, vram_bytes)
    require(result["run_id"] == pair[arm]["run_id"] and result["arm"] == arm,
            "Training result differs from the registered Modal identity")
    m.qlora.require_live(live)
    finished = time.time()
    ended = time.monotonic()
    require(initial_start < int(finished) < deadline and ended < monotonic_deadline,
            "Training result exceeds the original time reservation")
    result.update(
        schema=m.TRAIN_SCHEMA, provider="modal", job_sha256=job_sha, active_quota_receipt_sha256=job_sha,
        pair_run_id=value["run_id"], **hardware,
        **{k: value[k] for k in ("bundle_sha256", "source_sha256", "lock_sha256", "owner_tag",
                                 "workspace", "environment", "phase", "seed")},
        started_unix=initial_start, finished_unix=int(finished), elapsed_seconds=finished - initial_start,
        runner_seconds=ended - runner_started, base_verify_seconds=base_verify_seconds,
    )
    raw = m.canonical_json(result)
    with (output / "run-receipt.json").open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    pin = m.sha256(raw).hexdigest()
    print("Artifact SHA-256", pin, "run-receipt.json", flush=True)
    return result, pin


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ("job", "base", "output", "resume-root"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--job-sha", required=True)
    parser.add_argument("--initial-start", type=int, required=True)
    args = parser.parse_args(argv)
    run(args.job, args.base, args.output, args.resume_root, job_sha=args.job_sha, initial_start=args.initial_start)


if __name__ == "__main__":
    main()
