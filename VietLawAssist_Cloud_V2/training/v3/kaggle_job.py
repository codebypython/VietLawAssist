"""Prepare a Plan.3 paired release locally and execute one arm in a Kaggle Python process."""
from __future__ import annotations

import argparse
from glob import glob
from hashlib import file_digest, sha256
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
from urllib.request import urlopen

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from VietLawAssist_Cloud_V2.training.v3 import kaggle_release as release
from VietLawAssist_Cloud_V2.training.v3 import qlora, registration
from VietLawAssist_Cloud_V2.training.v3.checkpoint import (
    _assert_no_links, _is_digest, _read_file, canonical_json, read_checkpoint,
)
from VietLawAssist_Cloud_V2.training.v3.tokenizer_probe import MODEL, REVISION, verify_assets


ARMS = ("C3", "C4")
PLAN_SHA256 = "13fb69c3497df7136ee42ab7bd22c263b39c192d130b7dbacd5b844bacb544ae"
QWEN_EOS_ID = 151645
PLAN_WEEKLY_SECONDS = 95_220
KAGGLE_CHECKPOINT_ROOTS = (Path("/kaggle/input"), Path("/kaggle/working"))
MIN_OUTPUT_BYTES = 2 * 1024**3


def validate_budget(value, *, bundle_sha256, now):
    if (not isinstance(value, dict) or value.get("plan") != release.PLAN
            or value.get("provider") != "kaggle-free"):
        raise ValueError("require a Kaggle free-quota receipt for plan 3.0-plan.3")
    if (not _is_digest(bundle_sha256) or value.get("bundle_sha256") != bundle_sha256
            or not _is_digest(value.get("evidence_sha256"))):
        raise ValueError("quota receipt must identify observed quota and the frozen package")
    fields = ("issued_at", "launch_before", "weekly_quota_seconds", "used_seconds",
              "other_reserved_seconds", "preflight_seconds")
    if any(type(value.get(name)) is not int or value[name] < 0 for name in fields):
        raise ValueError("invalid quota observations and time limits")
    if not value["issued_at"] <= now < value["launch_before"]:
        raise ValueError("quota receipt is expired or not yet valid")
    bounds = value.get("arm_seconds")
    if (not isinstance(bounds, dict) or bounds.keys() != set(ARMS)
            or not all(type(seconds) is int and seconds >= 0 for seconds in bounds.values())
            or not (sum(bounds.values()) or value["preflight_seconds"])):
        raise ValueError("quota receipt must list each arm and reserve a positive duration")
    ceiling = min(value["weekly_quota_seconds"], PLAN_WEEKLY_SECONDS) * 4 // 5
    if (value["used_seconds"] + value["other_reserved_seconds"]
            + sum(bounds.values()) + value["preflight_seconds"] > ceiling):
        raise ValueError("Kaggle plan would exceed the 80% stop threshold")
    return value


def find_resume(roots, identity, expected):
    """Resolve a matching immutable checkpoint across both Kaggle mount points."""
    if not _is_digest(expected):
        raise ValueError("resume requires a pinned checkpoint digest")
    matches = set()
    for root in roots:
        if not root.is_dir():
            continue
        for candidate in glob("**/adapter_config.json", root_dir=root, recursive=True):
            parent = root / Path(candidate).parent
            if not parent.name.startswith("step-"):
                continue
            try:
                manifest = _read_file(parent / "MANIFEST.json")
            except (OSError, ValueError):
                continue
            if sha256(manifest).hexdigest() == expected:
                matches.add(parent)
    if not matches:
        raise ValueError("checkpoint not found under the available Kaggle roots")
    # Multiple identical manifest copies are normal after a dataset reattachment.
    for path in sorted(matches):
        try:
            read_checkpoint(path, identity, expected_manifest_sha256=expected)
        except ValueError as exc:
            invalid = exc
        else:
            return path, expected
    raise ValueError(f"no resume checkpoint passed identity and file checks: {invalid}") from invalid


def source_pin():
    folder = Path(__file__).resolve().parent
    files = ("kaggle_release.py", "kaggle_job.py", "registration.py", "qlora.py", "inputs.py", "masking.py",
             "checkpoint.py", "preflight.py", "tokenizer_probe.py", "dry_run.py", "paired_cpu.py")
    # Git worktrees may use CRLF while the same sources are transferred into Linux.
    return qlora.digest({name: sha256((folder / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
                         for name in files})


def identities(frozen, *, run_id, budget_sha256):
    pins = frozen.pins
    common = {
        "seed": frozen.recipe.seed, "code_sha": source_pin(), "model_revision": REVISION,
        "manifest_sha256": PLAN_SHA256, "data_digest": frozen.sha256,
        "rights_receipt": PLAN_SHA256,  # Plan.3 establishes research use of repository material.
        "scorer_sha256": pins["verification"], "split_sha256": pins["split"],
        "benchmark_commitment": pins["split"], "corpus_sha256": pins["spans"],
        "fixture_sha256": qlora.digest(frozen.config["inputs"]),
        "environment_sha256": qlora.digest(qlora.VERSIONS), "config_sha256": qlora.digest(frozen.config),
        "tokenizer_sha256": pins["tokenizer"], "prompt_sha256": pins["system_prompt"],
        "solver_sha256": qlora.digest([pins["train"], pins["validation"]]),
        "budget_receipt": budget_sha256, "decoding": {"do_sample": False},
    }
    return {arm: {**common, "arm": arm, "run_id": f"{run_id}-{arm}"} for arm in ARMS}


def ensure_disk(base, output, *, fetch):
    if not output.parent.is_dir():
        raise ValueError("create the output parent directory before starting the job")
    base_parent = base if base.is_dir() else base.parent
    if not base_parent.is_dir():
        raise ValueError("create the base parent directory before starting the job")
    if shutil.disk_usage(output.parent).free < MIN_OUTPUT_BYTES:
        raise ValueError("reserve at least 2 GiB for validation checkpoints and their optimizer state")
    if not fetch:
        return
    remaining = sum(size for name, (size, _) in qlora.BASE_FILES.items() if not (base / name).exists())
    on_output_filesystem = base_parent.stat().st_dev == output.parent.stat().st_dev
    required = remaining + (MIN_OUTPUT_BYTES if on_output_filesystem else 0)
    if shutil.disk_usage(base_parent).free < required:
        raise ValueError("insufficient disk space for pinned model files and training output")


def download_base(base, authorize):
    """Download allowed files from the pinned Hugging Face revision without a second cache copy."""
    if not base.exists():
        base.mkdir()
    _assert_no_links(base)
    if not base.is_dir():
        raise ValueError("base must be a directory")
    for name, (expected_size, expected_hash) in qlora.BASE_FILES.items():
        qlora.require_live(authorize)
        dest = base / name
        if dest.exists() or dest.is_symlink():
            _assert_no_links(dest)
            with dest.open("rb") as stream:
                if dest.stat().st_size == expected_size and file_digest(stream, "sha256").hexdigest() == expected_hash:
                    continue
            raise ValueError(f"base file has unexpected bytes: {name}")
        url = f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}"
        digest = sha256()
        size = 0
        temporary = None
        try:
            # Keep interrupted writes outside the final model inventory.
            with tempfile.NamedTemporaryFile(mode="wb", dir=base.parent, delete=False) as file:
                temporary = Path(file.name)
                with urlopen(url, timeout=30) as remote:
                    while block := remote.read(8 * 1024 * 1024):
                        qlora.require_live(authorize)
                        size += len(block)
                        if size > expected_size:
                            raise ValueError(f"unexpected base file size: {name}")
                        digest.update(block)
                        file.write(block)
                file.flush()
                os.fsync(file.fileno())
            if size != expected_size or digest.hexdigest() != expected_hash:
                raise ValueError(f"download did not match committed model bytes: {name}")
            temporary.rename(dest)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def _file_json(path):
    data = _read_file(path)
    return json.loads(data), sha256(data).hexdigest()


def freeze_cmd(args):
    expected, receipt = _file_json(args.tokenizer_receipt)
    if receipt != args.tokenizer_receipt_sha:
        raise ValueError("tokenizer receipt digest mismatch")
    if expected.get("mode") == "PUBLIC_TOKENIZER_SYNTHETIC_ROWS_CPU":
        expected = {
            "model": expected.get("model"), "model_revision": expected.get("revision"),
            "asset_hashes": expected.get("assets"),
        }
    assets = verify_assets(args.tokenizer, expected)
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(
        str(args.tokenizer), local_files_only=True, trust_remote_code=False, use_fast=True,
    )
    if tokenizer.eos_token_id != QWEN_EOS_ID:
        raise ValueError("unexpected Qwen tokenizer EOS")
    _, _, digest = release.freeze(
        args.export, args.output, tokenizer, system=_read_file(args.system_prompt).decode("utf-8"),
        recipe=qlora.Recipe(args.data_version, args.seed, "T4"), tokenizer_pin=qlora.digest(assets),
        split_pin=args.split_sha,
    )
    print(json.dumps({"bundle_sha256": digest, "source_sha256": source_pin()}))


def _run_scope(args):
    if ("ipykernel" in sys.modules or not sys.platform.startswith("linux")
            or os.getenv("CUDA_VISIBLE_DEVICES") != "0"):
        raise RuntimeError("launch in a standalone Linux process with CUDA_VISIBLE_DEVICES=0")
    if args.probe and args.resume_sha:
        raise ValueError("a GPU probe cannot resume a training job")
    frozen = release.read_frozen(args.bundle, args.bundle_sha, QWEN_EOS_ID)
    if frozen.verification["spot_checked"] < math.ceil(.15 * len(frozen.pairs.rows)):
        raise ValueError("complete the plan's 15% spot-check sample before training")
    budget, budget_pin = _file_json(args.quota_receipt)
    if budget_pin != args.quota_receipt_sha:
        raise ValueError("quota receipt digest mismatch")
    if source_pin() != args.source_sha:
        raise ValueError("job sources differ from the prepared code")
    validate_budget(budget, bundle_sha256=frozen.sha256, now=time.time())
    # Launch authority is refreshed for a restart, while checkpoint identity
    # keeps the original registration receipt digest.
    identity_budget = args.original_quota_sha if args.resume_sha else budget_pin
    if not _is_digest(identity_budget) or (args.original_quota_sha and not args.resume_sha):
        raise ValueError("resume needs the original quota receipt digest and a new live receipt")
    pair = identities(frozen, run_id=args.run_id, budget_sha256=identity_budget)
    pair_pin = registration.registration_pin(pair)
    resume = find_resume(KAGGLE_CHECKPOINT_ROOTS, pair[args.arm], args.resume_sha) if args.resume_sha else None
    return frozen, budget, pair, pair_pin, resume


def run_cmd(args):
    # Bound the entire allocation beginning with package preflight. Use the
    # same hard timeout in Kaggle metadata to cover uninterruptible GPU calls.
    started = time.monotonic()
    frozen, budget, pair, pair_pin, resume = _run_scope(args)
    limit = budget["preflight_seconds"] if args.probe else budget["arm_seconds"][args.arm]
    if limit <= 0:
        raise ValueError("current quota receipt allocates no time to this job")
    deadline = started + limit

    def authorize(pin, arm):
        return pin == pair_pin and arm == args.arm and time.monotonic() < deadline

    qlora.require_live(lambda: authorize(pair_pin, args.arm))
    ensure_disk(args.base, args.output, fetch=args.fetch_base)
    args.output.mkdir()
    if args.fetch_base:
        download_base(args.base, lambda: authorize(pair_pin, args.arm))
    os.environ["HF_HUB_OFFLINE"] = os.environ["TRANSFORMERS_OFFLINE"] = "1"
    if args.probe:
        return _probe_gpu(args, frozen, pair, lambda: authorize(pair_pin, args.arm))
    result = registration.run_arm(
        pairs=frozen.pairs, recipe=frozen.recipe, eos_id=QWEN_EOS_ID, arm=args.arm,
        identities=pair, expected_pin=pair_pin, authorize=authorize, root=args.output,
        base=args.base, resume=resume,
    )
    with (args.output / "run-receipt.json").open("xb") as receipt:
        receipt.write(canonical_json({**result, "active_quota_receipt_sha256": args.quota_receipt_sha,
                                      "elapsed_seconds": time.monotonic() - started}))
    print(json.dumps({"arm": args.arm, "run_id": result["run_id"], "best": result["best"]}))


def _probe_cycle(data, plan, identity, output, authorize, fresh):
    """Exercise the real optimizer, checkpoint reader and a second update on a separate probe schedule."""
    from dataclasses import replace
    import gc

    qlora.require_live(authorize)
    # Include both sources of high memory pressure. Keep the normal accumulation count.
    indices = tuple(dict.fromkeys([
        max(range(len(data.train)), key=lambda i: len(data.train[i].input_ids)),
        max(range(len(data.train)), key=lambda i: data.train[i].supervised_tokens),
        *plan[0].indices,
    ]))[:len(plan[0].indices)]
    first = replace(plan[0], indices=indices, validate=True)
    probe_plan = (first, *plan[1:])
    # This checkpoint must never be accepted by qlora.fit on the full schedule.
    inputs = qlora.digest({"probe_only": True, "inputs": data.inputs_pin, "indices": indices})
    engine = fresh()
    stats = qlora._update(engine, [data.train[i] for i in indices], authorize)
    longest = max(data.validation, key=lambda row: len(row.input_ids))
    loss = qlora._validate(engine, (longest,), authorize)
    qlora.require_live(authorize)
    checkpoint = qlora._save(engine, output, identity, first, inputs,
                             [{"step": first.step, "mean_nll": loss}],
                             [{"step": first.step, "epoch": first.epoch, **stats}])
    gpu = engine.device == "cuda"
    del engine
    gc.collect()
    if gpu:
        import torch
        torch.cuda.empty_cache()
    qlora.require_live(authorize)
    engine = fresh()
    qlora.require_live(authorize)
    cursor, results, history = qlora._resume(engine, checkpoint, identity, probe_plan, inputs)
    if (cursor != first.step or results != [{"step": first.step, "mean_nll": loss, "manifest_sha256": checkpoint[1]}]
            or len(history) != 1 or history[0]["step"] != cursor
            or history[0]["mean_nll"] != stats["mean_nll"]):
        raise ValueError("probe checkpoint did not restore training state")
    qlora.require_live(authorize)
    resumed = qlora._update(engine, [data.train[i] for i in probe_plan[cursor].indices], authorize)
    qlora.require_live(authorize)
    return {"gpu_probe": gpu and engine.device == "cuda", "arm": identity["arm"], "update": stats,
            "max_train_tokens": len(data.train[indices[0]].input_ids), "max_validation_tokens": len(longest.input_ids),
            "smoke_nll": loss, "checkpoint_sha256": checkpoint[1], "resumed_update": resumed,
            "resume_verified": True, "eligible_for_comparison": False}


def _probe_gpu(args, frozen, pair, authorize):
    data = qlora.partition(frozen.pairs, args.arm, QWEN_EOS_ID)
    plan = qlora.schedule(len(data.train), frozen.recipe)
    proof = _probe_cycle(data, plan, pair[args.arm], args.output, authorize,
                         lambda: qlora.load_fresh(args.base, frozen.recipe, len(plan), authorize))
    if not proof["gpu_probe"]:
        raise RuntimeError("probe requires a CUDA engine")
    proof.update(bundle_sha256=frozen.sha256, source_sha256=source_pin(), quota_sha256=args.quota_receipt_sha)
    with (args.output / "gpu-probe.json").open("xb") as stream:
        stream.write(canonical_json(proof))
    print(json.dumps(proof))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    freeze = commands.add_parser("freeze")
    for name in ("export", "output", "tokenizer", "tokenizer-receipt", "system-prompt"):
        freeze.add_argument(f"--{name}", type=Path, required=True)
    freeze.add_argument("--tokenizer-receipt-sha", required=True)
    freeze.add_argument("--split-sha", required=True)
    freeze.add_argument("--data-version", choices=("V1", "V2"), required=True)
    freeze.add_argument("--seed", type=int, required=True)
    run = commands.add_parser("run")
    for name in ("bundle", "quota-receipt", "base", "output"):
        run.add_argument(f"--{name}", type=Path, required=True)
    for name in ("bundle-sha", "source-sha", "quota-receipt-sha", "run-id"):
        run.add_argument(f"--{name}", required=True)
    run.add_argument("--arm", choices=ARMS, required=True)
    run.add_argument("--resume-sha")
    run.add_argument("--original-quota-sha")
    run.add_argument("--fetch-base", action="store_true")
    run.add_argument("--probe", action="store_true")
    args = parser.parse_args(argv)
    (freeze_cmd if args.command == "freeze" else run_cmd)(args)


if __name__ == "__main__":
    main()
