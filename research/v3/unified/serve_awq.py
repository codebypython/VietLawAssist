"""Quantize the verified V3 merged Qwen release with train-only AutoAWQ calibration."""
from __future__ import annotations

import argparse
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import random
import shutil
from tempfile import TemporaryDirectory

from VietLawAssist_Cloud_V2.training.v3 import kaggle_release
from VietLawAssist_Cloud_V2.training.v3.checkpoint import (
    _assert_safe_directory, _is_digest, canonical_json,
)
from VietLawAssist_Cloud_V2.training.v3.inputs import TASKS
from VietLawAssist_Cloud_V2.training.v3.kaggle_job import QWEN_EOS_ID
from VietLawAssist_Cloud_V2.training.v3.qlora import MODEL, REVISION

from . import dev_adapter

PER_TASK = 16
SAMPLES = len(TASKS) * PER_TASK
BLOCK_TOKENS = 2048
VOCAB_SIZE = 152064
CHUNK_BYTES = 256 * 1024 ** 2
QUANT_CONFIG = {"zero_point": True, "q_group_size": 128, "w_bit": 4, "version": "GEMM"}
REQUIRED_VERSIONS = {
    "autoawq": "0.2.8",
    "torch": "2.5.1+cu124",
    "transformers": "4.47.1",
    "tokenizers": "0.21.1",
}
RECORD_VERSIONS = ("accelerate", "datasets", "huggingface-hub", "safetensors", "triton", "zstandard")
SOURCE_METADATA = (
    "generation_config.json", "merges.txt", "tokenizer.json", "tokenizer_config.json", "vocab.json",
)


def verify_model(root: Path, manifest: Path, pin: str) -> dict:
    from . import serve_inventory
    return serve_inventory.verify(root, manifest, pin)


def write_model_manifest(root: Path, manifest: Path, *, format: str, lineage: dict) -> str:
    from . import serve_inventory
    return serve_inventory.write(root, manifest, format=format, lineage=lineage)


def digest(value) -> str:
    return sha256(canonical_json(value)).hexdigest()


def valid_tokens(tokens) -> bool:
    return (len(tokens) == SAMPLES
            and all(1 <= len(seq) <= BLOCK_TOKENS
                    and all(type(token) is int and 0 <= token < VOCAB_SIZE for token in seq)
                    for seq in tokens))


def calibration(frozen, arm: str, merged_pin: str, adapter_pin: str) -> tuple[dict, list[list[int]]]:
    """Select 16 approved train families per task and bind their ordering to the frozen input."""
    if arm not in ("C3", "C4") or not all(_is_digest(pin) for pin in (merged_pin, adapter_pin, frozen.sha256)):
        raise ValueError("invalid calibration lineage")
    rows = frozen.pairs.rows
    count = len(rows)
    spot_checked = frozen.verification.get("spot_checked")
    if (frozen.recipe.version != "V2" or not count or type(spot_checked) is not int
            or spot_checked * 100 < 15 * count):
        raise ValueError("calibration requires the approved V2 training bundle")
    by_task = {task: [] for task in TASKS}
    id_set = set()
    family_splits = {}
    for row in rows:
        if row.split not in ("train", "validation") or row.task not in by_task:
            raise ValueError("unexpected row in the frozen training split")
        if not row.row_id or row.row_id in id_set or not row.family:
            raise ValueError("invalid or duplicate calibration row")
        id_set.add(row.row_id)
        if family_splits.setdefault(row.family, row.split) != row.split:
            raise ValueError("calibration scenario family spans train and validation")
        if row.split == "train":
            by_task[row.task].append(row)

    def order(row):
        return digest([frozen.recipe.seed, arm, row.task, row.family, row.row_id]), row.row_id

    families = set()
    selected = []
    for task in TASKS:
        samples = []
        for row in sorted(by_task[task], key=order):
            if row.family in families:
                continue
            samples.append(row)
            families.add(row.family)
            if len(samples) == PER_TASK:
                break
        if len(samples) != PER_TASK:
            raise ValueError(f"too few distinct training families in task {task}")
        selected.extend(samples)
    selected.sort(key=order)
    tokens = [list(getattr(row, arm.lower()).input_ids) for row in selected]
    if not valid_tokens(tokens):
        raise ValueError("calibration input IDs exceed the Qwen vocabulary or context limit")
    n_tokens = sum(map(len, tokens))
    blocks, tail = divmod(n_tokens, BLOCK_TOKENS)
    if not blocks:
        raise ValueError("calibration cannot form a complete AutoAWQ input block")
    receipt = {
        "format": 1,
        "plan": kaggle_release.PLAN,
        "repository": MODEL,
        "revision": REVISION,
        "dataset": "V2",
        "split": "train",
        "seed": frozen.recipe.seed,
        "arm": arm,
        "bundle_sha256": frozen.sha256,
        "merged_manifest_sha256": merged_pin,
        "adapter_receipt_sha256": adapter_pin,
        "tasks": dict.fromkeys(TASKS, PER_TASK),
        "samples": len(tokens),
        "tokens": n_tokens,
        "block_tokens": BLOCK_TOKENS,
        "expected_blocks": blocks,
        "tail_tokens_dropped_by_autoawq": tail,
        "ordered_tokens_sha256": digest(tokens),
        "ordered_rows_sha256": digest([row.row_id for row in selected]),
        "spot_checked_bundle_rows": spot_checked,
    }
    return receipt, tokens


def prepare(*, merged: Path, merged_manifest: Path, merged_sha256: str,
            adapter_receipt: Path, adapter_sha256: str, bundle: Path, arm: str, seed: int
            ) -> tuple[dict, list[list[int]]]:
    upstream = verify_model(merged, merged_manifest, merged_sha256)
    if (upstream.get("format") != "merged-16bit"
            or upstream.get("lineage") != {"adapter_receipt_sha256": adapter_sha256}):
        raise ValueError("merged model lineage differs from the requested adapter")
    receipt = dev_adapter.verify_adapter_receipt(adapter_receipt, adapter_sha256, arm=arm, seed=seed)
    frozen = kaggle_release.read_frozen(bundle, receipt["bundle_sha256"], QWEN_EOS_ID)
    if frozen.sha256 != receipt["bundle_sha256"] or frozen.recipe.seed != seed:
        raise ValueError("calibration bundle differs from the adapter's registered training run")
    return calibration(frozen, arm, merged_sha256, adapter_sha256)


def runtime_versions() -> dict[str, str]:
    dependencies = {package: version(package) for package in (*REQUIRED_VERSIONS, *RECORD_VERSIONS)}
    if any(dependencies[name] != release for name, release in REQUIRED_VERSIONS.items()):
        raise ValueError("AutoAWQ requires its pinned export environment")
    return dependencies


def _restore_serving_metadata(source: Path, output: Path) -> None:
    # AutoAWQ writes only its own quantization metadata plus a rewritten HF config.
    # Retain all verified Qwen settings and change only the precision and quantization fields.
    settings = json.loads((source / "config.json").read_bytes())
    generated = json.loads((output / "config.json").read_bytes())
    if not isinstance(generated.get("quantization_config"), dict):
        raise ValueError("AutoAWQ did not emit quantization metadata")
    settings["quantization_config"] = generated["quantization_config"]
    for field in ("torch_dtype", "dtype"):
        if field in settings:
            settings[field] = "float16"
    (output / "config.json").write_bytes(canonical_json(settings))
    for name in SOURCE_METADATA:
        shutil.copyfile(source / name, output / name)
    for name in ("LICENSE", "chat_template.jinja", "special_tokens_map.json"):
        if (source / name).is_file():
            shutil.copyfile(source / name, output / name)


def run_autoawq(source: Path, output: Path, tokens: list[list[int]], seed: int) -> dict:
    dependencies = runtime_versions()
    os.environ.update(HF_HUB_OFFLINE="1", HF_DATASETS_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                      HF_HUB_DISABLE_TELEMETRY="1", TOKENIZERS_PARALLELISM="false")

    import torch
    from awq import AutoAWQForCausalLM
    from transformers import AutoTokenizer

    if torch.version.cuda != "12.4" or not torch.cuda.is_available() or torch.cuda.device_count() != 1:
        raise RuntimeError("the AutoAWQ export requires one visible CUDA 12.4 GPU")
    torch.manual_seed(seed)
    random.seed(seed)
    processor = AutoTokenizer.from_pretrained(str(source), trust_remote_code=False, local_files_only=True)
    model = AutoAWQForCausalLM.from_pretrained(
        str(source), trust_remote_code=False, local_files_only=True, safetensors=True,
        torch_dtype=torch.float16, device_map={"": "cpu"}, use_cache=True,
    )
    model.quantize(
        processor, quant_config=QUANT_CONFIG.copy(), calib_data=tokens, split="train",
        max_calib_samples=SAMPLES, max_calib_seq_len=BLOCK_TOKENS, n_parallel_calib_samples=1,
        max_chunk_memory=CHUNK_BYTES,
    )
    model.save_quantized(str(output), safetensors=True, shard_size="5GB")
    _restore_serving_metadata(source, output)
    return {
        "quantizer": "AutoAWQ",
        "dependencies": dependencies,
        "gpu": torch.cuda.get_device_name(0),
        "cuda": torch.version.cuda,
        "dtype": "float16",
        "quantization": QUANT_CONFIG,
        "calibration_parallel_samples": 1,
        "chunk_bytes": CHUNK_BYTES,
    }


def publish(source: Path, output: Path, receipt: dict, tokens: list[list[int]],
            calibration_sha256: str) -> dict:
    if digest(receipt) != calibration_sha256 or not valid_tokens(tokens):
        raise ValueError("calibration pin or tokens mismatch")
    if digest(tokens) != receipt["ordered_tokens_sha256"]:
        raise ValueError("calibration tokens do not match the pinned receipt")
    parent = _assert_safe_directory(output.parent)
    destination = parent / output.name
    if parent.is_relative_to(source.resolve()):
        raise ValueError("calibration output must be outside the merged model")
    reservation = parent / f".{output.name}.lock"
    reservation.mkdir()
    try:
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(destination)
        with TemporaryDirectory(dir=parent, prefix=".awq-") as work:
            release = Path(work) / "release"
            release.mkdir()
            model = release / "model"
            facts = run_autoawq(source, model, tokens, receipt["seed"])
            (release / "calibration.json").write_bytes(canonical_json(receipt))
            manifest_sha256 = write_model_manifest(model, release / "manifest.json", format="awq", lineage={
                "merged_manifest_sha256": receipt["merged_manifest_sha256"], "calibration_sha256": calibration_sha256,
            })
            facts.update(format=1, calibration_sha256=calibration_sha256, manifest_sha256=manifest_sha256,
                         merged_manifest_sha256=receipt["merged_manifest_sha256"], gpu_benchmark=False)
            (release / "quantization.json").write_bytes(canonical_json(facts))
            if destination.exists() or destination.is_symlink():
                raise FileExistsError(destination)
            release.rename(destination)
    finally:
        reservation.rmdir()
    return facts


def main(argv: list[str] | None = None) -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    for command in ("calibration", "quantize"):
        parser = commands.add_parser(command)
        for name in ("merged", "merged-manifest", "adapter-receipt", "bundle", "output"):
            parser.add_argument("--" + name, type=Path, required=True)
        for name in ("merged-sha256", "adapter-sha256"):
            parser.add_argument("--" + name, required=True)
        parser.add_argument("--arm", choices=("C3", "C4"), required=True)
        parser.add_argument("--seed", type=int, required=True)
        if command == "quantize":
            parser.add_argument("--calibration-sha256", required=True)
    args = vars(cli.parse_args(argv))
    command, output = args.pop("command"), args.pop("output")
    calibration_sha256 = args.pop("calibration_sha256", None)
    try:
        receipt, tokens = prepare(**args)
        if command == "calibration":
            parent = _assert_safe_directory(output.parent)
            with (parent / output.name).open("xb") as stream:
                stream.write(canonical_json(receipt))
            print(digest(receipt))
        else:
            result = publish(args["merged"], output, receipt, tokens, calibration_sha256)
            print(result["manifest_sha256"])
    except (ValueError, OSError, RuntimeError, ImportError) as exc:
        cli.exit(1, f"AWQ export: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
