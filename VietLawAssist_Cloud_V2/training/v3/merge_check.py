"""Verify offline FP32 merge parity for the frozen synthetic RUN3 CPU adapters."""

import argparse
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISREG

from . import paired_cpu
from .checkpoint import canonical_json
from .masking import IGNORE_INDEX

RUN_MODE = "SIMULATED_DEVELOPMENT_CPU_QWEN2_LORA"
RUN_REPORT_SHA256 = "c71c9a81f55f0f246f9c894dccf4e697178e942e0868e8385fbbb641ea753493"
ADAPTER_CONFIG_SHA256 = "d93661373bc1d7778abf2c3495754453da8e4b853a52f862a6c5e2ef5e2a293a"
ARMS = ("C3", "C4")
ATOL = 1e-6
RTOL = 1e-5
GREEDY_LIMIT = 4
ATTENTION = "eager"


class MergeCheckError(ValueError):
    """Run identity, numerical parity, or serialization could not be verified."""


@dataclass(frozen=True)
class FrozenRun:
    report: dict
    adapter_dirs: dict[str, Path]
    adapter_bytes: dict[str, dict[str, bytes]]


def _sha(data):
    return sha256(data).hexdigest()


def _regular_bytes(path):
    try:
        for part in (*reversed(path.absolute().parents), path.absolute()):
            info = part.lstat()
            if part.is_symlink() or getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                raise MergeCheckError("non-regular or linked evidence path")
        if not S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise MergeCheckError("non-regular or linked evidence file")
        return path.read_bytes()
    except OSError as exc:
        raise MergeCheckError("evidence file is unavailable") from exc


def read_frozen_run(root):
    report_bytes = _regular_bytes(root / "paired-cpu-report.json")
    if _sha(report_bytes) != RUN_REPORT_SHA256:
        raise MergeCheckError("run report digest does not match the frozen RUN3")
    report = json.loads(report_bytes)
    if report.get("mode") != RUN_MODE or set(report.get("arms", ())) != set(ARMS):
        raise MergeCheckError("run report has unexpected scope or arms")

    dirs = {}
    adapters = {}
    for arm in ARMS:
        adapter_dir = root / arm / "export"
        config_name = "adapter_config.json"
        weights_name = "adapter_model.safetensors"
        config = _regular_bytes(adapter_dir / config_name)
        weights = _regular_bytes(adapter_dir / weights_name)
        if _sha(config) != ADAPTER_CONFIG_SHA256:
            raise MergeCheckError(f"{arm} adapter configuration digest mismatch")
        record = report["arms"][arm]
        if len(weights) != record["exported_adapter_bytes"] or _sha(weights) != record["exported_adapter_sha256"]:
            raise MergeCheckError(f"{arm} adapter weights digest or size mismatch")
        dirs[arm] = adapter_dir
        adapters[arm] = {config_name: config, weights_name: weights}
    return FrozenRun(report, dirs, adapters)


def compare_logits(torch, reference, candidate, attention, labels):
    """Compare logits at attended positions and the decisions that predict supervised tokens."""
    if (
        reference.ndim != 3 or reference.shape != candidate.shape or reference.shape[-1] < 2
        or attention.shape != reference.shape[:2] or labels.shape != attention.shape
    ):
        raise MergeCheckError("incompatible merge logits or mask shape")
    active = attention.eq(1)
    shifted_mask = labels[:, 1:].ne(IGNORE_INDEX)
    if bool((shifted_mask & ~(active[:, 1:] & active[:, :-1])).any()):
        raise MergeCheckError("supervised label lacks an attended predecessor")
    expected = reference[active]
    observed = candidate[active]
    if not expected.numel() or not bool(torch.isfinite(expected).all() and torch.isfinite(observed).all()):
        raise MergeCheckError("empty or non-finite logits at an attended position")

    delta = (expected - observed).abs()
    active_matches = int(expected.argmax(dim=-1).eq(observed.argmax(dim=-1)).sum())
    expected_shift = reference[:, :-1, :][shifted_mask]
    observed_shift = candidate[:, :-1, :][shifted_mask]
    if len(expected_shift) == 0:
        raise MergeCheckError("no supervised next-token decisions")
    next_matches = int(expected_shift.argmax(dim=-1).eq(observed_shift.argmax(dim=-1)).sum())
    within = bool(torch.isclose(observed, expected, rtol=RTOL, atol=ATOL).all())
    top = expected.topk(2, dim=-1).values
    return {
        "active_positions": len(expected),
        "active_argmax_agreements": active_matches,
        "supervised_next_tokens": len(expected_shift),
        "supervised_next_agreements": next_matches,
        "max_abs_logit_error": float(delta.max()),
        "mean_abs_logit_error": float(delta.mean()),
        "min_reference_top_two_margin": float((top[:, 0] - top[:, 1]).min()),
        "within_tolerance": within,
        "pass": within and active_matches == len(expected) and next_matches == len(expected_shift),
    }


def _greedy(torch, model, prompts, eos_id):
    outputs = []
    for prompt in prompts:
        current = torch.tensor([prompt], dtype=torch.long)
        emitted = []
        for _ in range(GREEDY_LIMIT):
            logits = model(input_ids=current, attention_mask=torch.ones_like(current)).logits[0, -1]
            if not bool(torch.isfinite(logits).all()):
                raise MergeCheckError("non-finite greedy generation logits")
            token = int(logits.argmax())
            emitted.append(token)
            if token == eos_id:
                break
            current = torch.cat((current, torch.tensor([[token]], dtype=torch.long)), dim=1)
        outputs.append(emitted)
    return outputs


def _write_new(path, payload):
    with path.open("xb") as file:
        file.write(payload)
        file.flush()
        os.fsync(file.fileno())


def _verify_corpus_and_initial(frozen, corpus, torch):
    source = frozen.report
    if (
        source.get("gpu") is not False or source.get("nf4") is not False or source.get("pretrained_weights") is not False
        or source["tokenizer"] != corpus.tokenizer_proof
        or source["fixture_sha256"] != corpus.fixture_sha256
        or source["compact_vocab_size"] != corpus.vocab_size
        or source["vocab_mapping_sha256"] != corpus.mapping_sha256
        or source["recipe"] != paired_cpu._RECIPE
        or source["versions"] != paired_cpu._runtime()
    ):
        raise MergeCheckError("RUN3 data, tokenizer, recipe or environment identity mismatch")
    starts = {source["arms"][arm]["initial_model_sha256"] for arm in ARMS}
    steps = source["arms"]["C3"]["updates"]
    model, _, _, _ = paired_cpu._model_components(corpus, torch, steps)
    initial = paired_cpu._params_digest(model.named_parameters())
    if starts != {initial}:
        raise MergeCheckError("random base and LoRA initial state differ from RUN3")
    return initial


def _model_digest(model):
    return paired_cpu._params_digest(model.state_dict().items())


def require_matching_attention(**models):
    backends = {name: model.config._attn_implementation for name, model in models.items()}
    if backends != {name: ATTENTION for name in ("direct", "merged", "reloaded")}:
        raise MergeCheckError("comparison requires the same eager attention implementation for all models")
    return backends


def _measure_arm(torch, arm, frozen, corpus, base, validation, dest):
    from peft import PeftModel
    from transformers import Qwen2ForCausalLM

    dest.mkdir()
    snapshot = dest / "verified-adapter"
    snapshot.mkdir()
    for name, data in frozen.adapter_bytes[arm].items():
        _write_new(snapshot / name, data)
    direct = PeftModel.from_pretrained(deepcopy(base), snapshot, is_trainable=False, local_files_only=True)
    direct.eval()
    direct_before = _model_digest(direct)
    merged = deepcopy(direct).merge_and_unload(safe_merge=True).eval()
    if any("lora_" in name for name, _ in merged.named_parameters()):
        raise MergeCheckError(f"{arm} merge left live LoRA layers")

    merged_path = dest / "merged"
    merged_path.mkdir()
    merged.save_pretrained(merged_path, safe_serialization=True)
    model_files = {path.name: _sha(_regular_bytes(path)) for path in sorted(merged_path.iterdir())}
    if "model.safetensors" not in model_files or any(name.endswith(".bin") for name in model_files):
        raise MergeCheckError(f"{arm} merged artifact is not a safetensors export")
    reloaded = Qwen2ForCausalLM.from_pretrained(
        merged_path, local_files_only=True, use_safetensors=True, torch_dtype=torch.float32,
        attn_implementation=ATTENTION,
    ).eval()
    backends = require_matching_attention(direct=direct, merged=merged, reloaded=reloaded)

    batch = paired_cpu._batch(torch, corpus, validation)
    model_args = {key: batch[key] for key in ("attention_mask", "input_ids")}
    prompt_ids = [row.input_ids[:row.prompt_tokens] for row in validation]
    with torch.inference_mode():
        logits = {name: model(**model_args).logits for name, model in (
            ("direct", direct), ("merged", merged), ("reloaded", reloaded), ("adapter_free", base),
        )}
        comparisons = {
            key: compare_logits(
                torch, logits[ref], logits[obs], batch["attention_mask"], batch["labels"],
            )
            for key, ref, obs in (
                ("direct_vs_merged", "direct", "merged"),
                ("direct_vs_reloaded", "direct", "reloaded"),
                ("merged_vs_reloaded", "merged", "reloaded"),
                ("adapter_free_negative", "direct", "adapter_free"),
            )
        }
        greedy = {name: _greedy(torch, model, prompt_ids, corpus.eos_id) for name, model in (
            ("direct", direct), ("merged", merged), ("reloaded", reloaded),
        )}
    unmodified_direct = direct_before == _model_digest(direct)
    reloaded_same_parameters = _model_digest(merged) == _model_digest(reloaded)
    if not (
        all(comparisons[name]["pass"] for name in ("direct_vs_merged", "direct_vs_reloaded", "merged_vs_reloaded"))
        and not comparisons["adapter_free_negative"]["within_tolerance"]
        and greedy["direct"] == greedy["merged"] == greedy["reloaded"]
        and unmodified_direct and reloaded_same_parameters
    ):
        raise MergeCheckError(f"{arm} failed frozen CPU merge, reload or negative-control verification")
    return {
        "input_adapter_sha256": frozen.report["arms"][arm]["exported_adapter_sha256"],
        "merged_files": model_files,
        "attention_implementations": backends,
        "direct_model_unchanged": unmodified_direct,
        "merged_tensor_digests_match_reload": reloaded_same_parameters,
        "comparisons": comparisons,
        "greedy_compact_token_ids": greedy,
        "greedy_decisions_match": True,
        "greedy_eight_prompts": len(prompt_ids) == 8,
    }


def verify_merge(run_path, assets, expected, dest):
    # Freeze identity and bytes before importing a model runtime or creating output.
    frozen = read_frozen_run(run_path)
    corpus = paired_cpu.prepare_fixture(assets, expected)
    torch = paired_cpu._cpu_runtime()
    initial_sha = _verify_corpus_and_initial(frozen, corpus, torch)
    validation = corpus.examples("C3", "validation")
    if len(validation) != 8 or validation != corpus.examples("C4", "validation"):
        raise MergeCheckError("RUN3 arms lack eight common validation examples")
    base = paired_cpu._base(corpus, torch).eval()
    base_before = _model_digest(base)
    dest.mkdir()
    arms = {arm: _measure_arm(torch, arm, frozen, corpus, base, validation, dest / arm) for arm in ARMS}
    if base_before != _model_digest(base):
        raise MergeCheckError("the adapter-free reference base was mutated")
    report = {
        "mode": "SIMULATED_DEVELOPMENT_CPU_FP32_MERGE_PARITY",
        "pretrained_weights": False,
        "gpu": False,
        "quantization": False,
        "runtime": paired_cpu._runtime(),
        "input_run_report_sha256": RUN_REPORT_SHA256,
        "input_adapter_config_sha256": ADAPTER_CONFIG_SHA256,
        "fixture_sha256": corpus.fixture_sha256,
        "vocab_mapping_sha256": corpus.mapping_sha256,
        "validation_prompt_variant": "clean_support_only_for_both_arms",
        "validation_rows": len(validation),
        "validation_supervised_tokens": sum(row.supervised_tokens for row in validation),
        "max_greedy_new_tokens_per_prompt": GREEDY_LIMIT,
        "initial_model_sha256": initial_sha,
        "reference_base_sha256": base_before,
        "reference_base_unchanged": True,
        "safe_merge": True,
        "allclose": {"atol": ATOL, "rtol": RTOL, "argmax_mismatch_budget": 0},
        "code_sha256": _sha(Path(__file__).read_bytes()),
        "arms": arms,
    }
    _write_new(dest / "merge-report.json", canonical_json(report))
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--expected", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    required = {"CUDA_VISIBLE_DEVICES": "-1", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    if any(os.environ.get(name) != value for name, value in required.items()):
        parser.error("set CPU-only and both Hugging Face offline environment flags")
    report = verify_merge(args.run, args.assets, args.expected, args.output_dir)
    print(json.dumps(report, ensure_ascii=True, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
