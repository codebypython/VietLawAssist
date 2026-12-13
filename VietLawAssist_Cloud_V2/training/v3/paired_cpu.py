"""Rehearse paired LoRA training with synthetic rows and a random tiny Qwen2 on CPU."""

import argparse
from dataclasses import dataclass, replace
from hashlib import sha256
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import random
import subprocess
import sys

from .checkpoint import canonical_json, read_checkpoint, write_checkpoint
from .dry_run import FakeChatTokenizer, SYSTEM, fixture_rows, synthetic_identity
from .inputs import paired_inputs
from .masking import IGNORE_INDEX, EncodedChat, pad_batch
from .tokenizer_probe import verify_assets

_ARMS = ("C3", "C4")
_SEED, _BASE_SEED, _ADAPTER_SEED = 23, 712, 541
_EPOCHS, _ACCUMULATION, _SPLIT_AT = 2, 3, 2
_TARGETS = ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj")
_CONFIG = {
    "hidden_size": 32,
    "intermediate_size": 48,
    "num_attention_heads": 4,
    "num_key_value_heads": 2,
    "num_hidden_layers": 1,
    "max_position_embeddings": 2048,
}
_RECIPE = {
    "qwen2": _CONFIG, "rank": 2, "alpha": 4, "dropout": 0.05,
    "optim": "adamw", "lr": 0.015, "eta_min": 0.0005, "clip_grad_norm": 1.0,
    "accumulation": _ACCUMULATION, "epochs": _EPOCHS, "checkpoint_at": _SPLIT_AT,
    "seed": _SEED, "base_seed": _BASE_SEED, "adapter_seed": _ADAPTER_SEED,
    "validation_prompt_variant": "clean_support_only_for_both_arms",
}
_PUBLIC_RECEIPT_SHA256 = "63cbc2466382df21d58b019f0e97cf93cd15fb58c27b6021f06c81943613901b"


def _sha(data):
    return sha256(data).hexdigest()


@dataclass(frozen=True)
class Fixture:
    inputs: dict
    vocab_size: int
    pad_id: int
    eos_id: int
    mapping_sha256: str
    fixture_sha256: str
    tokenizer_proof: dict

    def examples(self, arm, split):
        return self.inputs[arm][split]


def rehearsal_rows():
    rows, spans = fixture_rows()
    for number, row in enumerate((item for item in rows if item["split"] == "validation"), start=1):
        row["question"] = f"Bài tập kiểm tra hư cấu {number}: dữ kiện nào giúp soạn lời giải ngắn?"
        row["answer"] = f"Tình huống kiểm tra {number} cần đối chiếu mệnh đề giả định trong tài liệu kèm theo."
        for item in row["context"]:
            if item["role"] == "support":
                text = f"Tư liệu kiểm tra {number}: mô tả một điều kiện hư cấu của tình huống."
            else:
                text = f"Đoạn ngoài chủ đề {number} dành riêng cho bài kiểm tra hư cấu."
            spans[item["source_id"], item["span"]] = text
            item["text_sha256"] = _sha(text.encode("utf-8"))
    return rows, spans


def prepare_fixture(assets=None, expected=None):
    """Encode reviewed synthetic pairs and shrink the ID space for a tiny random LM."""
    if (assets is None) != (expected is None):
        raise ValueError("public tokenizer assets and the expected hashes are required together")
    proof = {"mode": "synthetic_chat_tokenizer"}
    if assets is None:
        tokenizer = FakeChatTokenizer()
    else:
        receipt_bytes = expected.read_bytes()
        if _sha(receipt_bytes) != _PUBLIC_RECEIPT_SHA256:
            raise ValueError("public tokenizer receipt digest does not match the independently verified E04 receipt")
        receipt = json.loads(receipt_bytes)
        hashes = verify_assets(assets, receipt)

        from transformers import AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(str(assets), local_files_only=True, trust_remote_code=False)
        template = _sha(tokenizer.chat_template.encode("utf-8"))
        if template != receipt["template_sha256"]:
            raise ValueError("public tokenizer chat template hash mismatch")
        if (tokenizer.pad_token_id, tokenizer.eos_token_id) != (receipt["padding_id"], receipt["eos_id"]):
            raise ValueError("public tokenizer special token IDs mismatch")
        proof = {
            "mode": "verified_public_qwen_tokenizer",
            "model_revision": receipt["model_revision"],
            "assets": hashes,
            "chat_template_sha256": template,
            "receipt_sha256": _sha(receipt_bytes),
        }

    rows, spans = rehearsal_rows()
    prepared = paired_inputs(rows, spans.__getitem__, tokenizer, system=SYSTEM, seed=_SEED)
    if len(prepared.rows) != 16 or prepared.rejected:
        raise ValueError("unexpected exclusions in synthetic fixture")
    original = {
        arm: {
            "train": tuple(getattr(row, arm.lower()) for row in prepared.rows if row.split == "train"),
            "validation": tuple(row.c3 for row in prepared.rows if row.split == "validation"),
        } for arm in _ARMS
    }
    observed = {tokenizer.pad_token_id, tokenizer.eos_token_id}
    for splits in original.values():
        for examples in splits.values():
            for row in examples:
                observed.update(row.input_ids)
    remap = {token: mapped for mapped, token in enumerate(sorted(observed))}

    def remap_tokens(row: EncodedChat) -> EncodedChat:
        return replace(
            row,
            input_ids=tuple(remap[token] for token in row.input_ids),
            labels=tuple(remap[token] if token != IGNORE_INDEX else IGNORE_INDEX for token in row.labels),
        )

    inputs = {
        arm: {split: tuple(map(remap_tokens, examples)) for split, examples in splits.items()}
        for arm, splits in original.items()
    }
    return Fixture(
        inputs, len(remap), remap[tokenizer.pad_token_id], remap[tokenizer.eos_token_id],
        _sha(canonical_json(sorted(remap.items()))),
        _sha(canonical_json([rows, sorted(spans.items())])), proof,
    )


def update_windows(order):
    return tuple(tuple(order[i:i + _ACCUMULATION]) for i in range(0, len(order), _ACCUMULATION))


def _schedule(count):
    rng = random.Random(_SEED)
    result = []
    for _ in range(_EPOCHS):
        order = list(range(count))
        rng.shuffle(order)
        result.extend(update_windows(order))
    return tuple(result)


def _cpu_runtime():
    import torch

    if torch.version.cuda is not None or torch.version.hip is not None:
        raise RuntimeError("the rehearsal requires a CPU build of PyTorch")
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    return torch


def _base(corpus, torch):
    from transformers import Qwen2Config, Qwen2ForCausalLM

    torch.manual_seed(_BASE_SEED)
    config = Qwen2Config(
        **_CONFIG, vocab_size=corpus.vocab_size, pad_token_id=corpus.pad_id, eos_token_id=corpus.eos_id,
        use_cache=False, tie_word_embeddings=True, attn_implementation="eager",
    )
    return Qwen2ForCausalLM(config)


def _model_components(corpus, torch, steps):
    from peft import LoraConfig, get_peft_model

    base = _base(corpus, torch)
    torch.manual_seed(_ADAPTER_SEED)
    model = get_peft_model(base, LoraConfig(
        task_type="CAUSAL_LM", r=_RECIPE["rank"], lora_alpha=_RECIPE["alpha"],
        lora_dropout=_RECIPE["dropout"], target_modules=list(_TARGETS),
        bias="none",
    ))
    active = {name: p for name, p in model.named_parameters() if p.requires_grad}
    if len(active) != 2 * len(_TARGETS) or any("lora_" not in name for name in active):
        raise ValueError("unexpected trainable PEFT parameter set")
    optimizer = torch.optim.AdamW(active.values(), lr=_RECIPE["lr"], foreach=False)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, steps, eta_min=_RECIPE["eta_min"])
    return model, active, optimizer, scheduler


def _batch(torch, corpus, rows):
    raw = pad_batch(rows, pad_token_id=corpus.pad_id)
    return {name: torch.tensor([item[name] for item in raw], dtype=torch.long) for name in raw[0]}


def _response_loss(torch, model, inputs):
    labels = inputs["labels"][:, 1:].contiguous()
    logits = model(input_ids=inputs["input_ids"], attention_mask=inputs["attention_mask"]).logits
    loss = torch.nn.functional.cross_entropy(
        logits[:, :-1, :].reshape(-1, logits.shape[-1]), labels.view(-1),
        ignore_index=IGNORE_INDEX, reduction="sum",
    )
    target_tokens = int(labels.ne(IGNORE_INDEX).sum())
    if target_tokens <= 0 or not bool(torch.isfinite(loss)):
        raise ValueError("empty or non-finite response loss")
    return loss, target_tokens


def _validation(torch, model, corpus, rows, step):
    micro_nlls = []
    tokens = 0
    model.eval()
    with torch.no_grad():
        for group in range(0, len(rows), 2):
            loss, count = _response_loss(torch, model, _batch(torch, corpus, rows[group:group + 2]))
            micro_nlls.append(float(loss))
            tokens += count
    model.train()
    if tokens != sum(row.supervised_tokens for row in rows):
        raise ValueError("validation mask dropped target tokens")
    return {"step": step, "target_tokens": tokens, "nll": math.fsum(micro_nlls) / tokens}


def _update(torch, model, active, optimizer, scheduler, corpus, rows, window, step):
    model.train()
    optimizer.zero_grad(set_to_none=True)
    expected_tokens = sum(rows[index].supervised_tokens for index in window)
    observed_tokens = 0
    losses = []
    for index in window:
        loss, tokens = _response_loss(torch, model, _batch(torch, corpus, [rows[index]]))
        # Normalize by the entire window's target count, including a short final window.
        (loss / expected_tokens).backward()
        observed_tokens += tokens
        losses.append(float(loss.detach()))
    if observed_tokens != expected_tokens:
        raise ValueError("training mask dropped target tokens")
    gradients = [param.grad for param in active.values()]
    if any(grad is None or not bool(torch.isfinite(grad).all()) for grad in gradients):
        raise ValueError("missing or non-finite LoRA gradient")
    if any(p.grad is not None for p in model.parameters() if not p.requires_grad):
        raise ValueError("frozen base parameter received a gradient")
    nonzero = sum(int(grad.count_nonzero() > 0) for grad in gradients)
    if nonzero == 0:
        raise ValueError("zero gradient for all LoRA parameters")
    grad_norm = float(torch.nn.utils.clip_grad_norm_(list(active.values()), _RECIPE["clip_grad_norm"], error_if_nonfinite=True))
    lr = optimizer.param_groups[0]["lr"]
    optimizer.step()
    scheduler.step()
    return {
        "step": step, "microbatches": len(window), "target_tokens": observed_tokens,
        "nll": math.fsum(losses) / observed_tokens, "learning_rate": lr,
        "gradient": {"l2_before_clip": grad_norm, "finite": True, "nonzero_parameters": nonzero},
    }


def _tensor_digest(value):
    tensor = value.detach().cpu().contiguous().reshape(-1).view(dtype=sys.modules["torch"].uint8)
    return {
        "shape": list(value.shape), "dtype": str(value.dtype), "sha256": _sha(bytes(tensor.tolist())),
    }


def _params_digest(parameters):
    return _sha(canonical_json({name: _tensor_digest(p) for name, p in sorted(parameters)}))


def _pack_state(value, tensors):
    torch = sys.modules["torch"]
    if isinstance(value, torch.Tensor):
        key = f"t{len(tensors)}"
        tensors[key] = value.detach().clone().contiguous()
        return ["tensor", key]
    if isinstance(value, dict):
        return ["dict", [[key, _pack_state(item, tensors)] for key, item in value.items()]]
    if isinstance(value, (tuple, list)):
        return [type(value).__name__, [_pack_state(item, tensors) for item in value]]
    if value is None or type(value) in (bool, float, int, str):
        return ["scalar", value]
    raise ValueError(f"unsupported rehearsal state: {type(value).__name__}")


def _unpack_state(encoded, tensors):
    kind, value = encoded
    if kind == "tensor":
        return tensors[value]
    if kind == "dict":
        return {key: _unpack_state(item, tensors) for key, item in value}
    if kind == "tuple":
        return tuple(_unpack_state(item, tensors) for item in value)
    if kind == "list":
        return [_unpack_state(item, tensors) for item in value]
    if kind == "scalar":
        return value
    raise ValueError("unknown checkpoint state node")


def _state_digest(value):
    tensors = {}
    structure = _pack_state(value, tensors)
    return _sha(canonical_json([structure, {name: _tensor_digest(t) for name, t in tensors.items()}]))


def _identity(arm, corpus, schedule):
    recorded = synthetic_identity(arm)
    training_paths = [Path(__file__).with_name(name) for name in (
        "paired_cpu.py", "masking.py", "inputs.py", "checkpoint.py", "dry_run.py", "tokenizer_probe.py",
    )]
    file_hashes = {path.name: _sha(path.read_bytes()) for path in training_paths}
    recorded.update(
        run_id=f"development-tiny-qwen2-{arm}", model_revision="0" * 40, arm=arm,
        data_digest=corpus.fixture_sha256, fixture_sha256=corpus.fixture_sha256,
        code_sha=_sha(canonical_json(file_hashes)),
        environment_sha256=_sha(canonical_json(_runtime())),
        config_sha256=_sha(canonical_json([_RECIPE, schedule])),
        tokenizer_sha256=_sha(canonical_json([corpus.tokenizer_proof, corpus.mapping_sha256])),
    )
    return recorded


def _runtime():
    return {name: version(name) for name in ("torch", "transformers", "peft", "safetensors", "tokenizers")}


def _write_state(path, torch, model, optimizer, scheduler, identity, step):
    from peft import get_peft_model_state_dict
    from safetensors.torch import save

    adapter = get_peft_model_state_dict(model)
    tensors = {}
    structure = _pack_state({
        "optimizer": optimizer.state_dict(), "scheduler": scheduler.state_dict(),
        "torch_rng": torch.random.get_rng_state(), "python_rng": random.getstate(),
        "cursor": step,
    }, tensors)
    return write_checkpoint(path, identity, step=step, epoch=0, state_files={
        "adapter.safetensors": save(adapter), "state.safetensors": save(tensors),
        "state.json": canonical_json(structure),
    })


def _snapshot(torch, optimizer, scheduler):
    return {
        "optimizer_sha256": _state_digest(optimizer.state_dict()),
        "scheduler_sha256": _state_digest(scheduler.state_dict()),
        "rng_sha256": _state_digest((torch.random.get_rng_state(), random.getstate())),
    }


def _train_range(torch, arm, corpus, schedule, model, active, optimizer, scheduler, first, last):
    train = corpus.examples(arm, "train")
    validation = corpus.examples(arm, "validation")
    trained, evaluated = [], []
    for offset in range(first, last):
        trained.append(_update(torch, model, active, optimizer, scheduler, corpus, train, schedule[offset], offset + 1))
        if offset + 1 in (3, len(schedule)):
            evaluated.append(_validation(torch, model, corpus, validation, offset + 1))
    return trained, evaluated


def _resume(corpus, arm, path, manifest_sha256, adapter_path):
    from peft import get_peft_model_state_dict, set_peft_model_state_dict
    from safetensors.torch import load, save

    torch = _cpu_runtime()
    schedule = _schedule(len(corpus.examples(arm, "train")))
    model, active, optimizer, scheduler = _model_components(corpus, torch, len(schedule))
    saved = read_checkpoint(path, _identity(arm, corpus, schedule), expected_manifest_sha256=manifest_sha256)
    if saved.step != _SPLIT_AT or saved.epoch != 0:
        raise ValueError("unexpected checkpoint step")
    structure = json.loads(saved.state_files["state.json"])
    state = _unpack_state(structure, load(saved.state_files["state.safetensors"]))
    if saved.step != state["cursor"]:
        raise ValueError("checkpoint cursor is inconsistent")
    lora = load(saved.state_files["adapter.safetensors"])
    set_peft_model_state_dict(model, lora)
    if _params_digest(lora.items()) != _params_digest(get_peft_model_state_dict(model).items()):
        raise ValueError("resumed adapter state did not load exactly")
    optimizer.load_state_dict(state["optimizer"])
    scheduler.load_state_dict(state["scheduler"])
    torch.random.set_rng_state(state["torch_rng"])
    random.setstate(state["python_rng"])
    trained, evaluated = _train_range(
        torch, arm, corpus, schedule, model, active, optimizer, scheduler, saved.step, len(schedule),
    )
    adapter = save(get_peft_model_state_dict(model))
    with adapter_path.open("xb") as file:
        file.write(adapter)
    return {
        "resumed_at": saved.step, "training": trained, "validation": evaluated,
        "final_adapter_sha256": _sha(adapter), **_snapshot(torch, optimizer, scheduler),
    }


def _export_reload(torch, corpus, arm, model, dest):
    from peft import PeftModel

    held = _batch(torch, corpus, corpus.examples(arm, "validation")[:2])
    kwargs = {key: value for key, value in held.items() if key != "labels"}
    model.eval()
    with torch.no_grad():
        adapted = model(**kwargs).logits
        with model.disable_adapter():
            base_logits = model(**kwargs).logits
        model.save_pretrained(dest, safe_serialization=True)
        reloaded = PeftModel.from_pretrained(_base(corpus, torch), dest, is_trainable=False, local_files_only=True)
        reloaded.eval()
        reloaded_logits = reloaded(**kwargs).logits
    weights = dest / "adapter_model.safetensors"
    return {
        "adapted_vs_base_logits_max_abs": float((adapted - base_logits).abs().max()),
        "reloaded_vs_trained_logits_max_abs": float((reloaded_logits - adapted).abs().max()),
        "exported_adapter_sha256": _sha(weights.read_bytes()),
        "exported_adapter_bytes": weights.stat().st_size,
    }


def _resume_in_child(arm, path, sha, adapter, assets, expected):
    cmd = [
        sys.executable, "-B", "-m", "VietLawAssist_Cloud_V2.training.v3.paired_cpu",
        "--resume-dir", str(path), "--checkpoint-sha256", sha, "--arm", arm, "--resumed-adapter", str(adapter),
    ]
    if assets is not None:
        cmd.extend(("--assets", str(assets), "--expected", str(expected)))
    # On WSL, an interpreter launched from a Windows volume can spend over a
    # minute importing the pinned training stack before executing the resume.
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=240)
    if result.returncode != 0:
        raise RuntimeError(f"fresh process resume failed: {result.stderr}")
    return json.loads(result.stdout)


def rehearse(output, assets=None, expected=None, *, fresh_process=False):
    corpus = prepare_fixture(assets, expected)

    from peft import get_peft_model_state_dict
    from safetensors.torch import load

    torch = _cpu_runtime()
    schedule = _schedule(len(corpus.examples("C3", "train")))
    output.mkdir()
    summary = {
        "mode": "SIMULATED_DEVELOPMENT_CPU_QWEN2_LORA", "pretrained_weights": False, "nf4": False, "gpu": False,
        "versions": _runtime(), "recipe": _RECIPE, "fixture_sha256": corpus.fixture_sha256,
        "compact_vocab_size": corpus.vocab_size, "vocab_mapping_sha256": corpus.mapping_sha256,
        "tokenizer": corpus.tokenizer_proof, "same_schedule": [list(window) for window in schedule],
        "arms": {}, "fresh_process": fresh_process,
    }
    for arm in _ARMS:
        dest = output / arm
        dest.mkdir()
        random.seed(_SEED)
        model, active, optimizer, scheduler = _model_components(corpus, torch, len(schedule))
        all_parameters = sum(p.numel() for p in model.parameters())
        initial = _params_digest(model.named_parameters())
        base_before = _params_digest((name, p) for name, p in model.named_parameters() if not p.requires_grad)
        baseline_val = _validation(torch, model, corpus, corpus.examples(arm, "validation"), 0)
        first, _ = _train_range(torch, arm, corpus, schedule, model, active, optimizer, scheduler, 0, _SPLIT_AT)
        path, manifest_sha = _write_state(dest, torch, model, optimizer, scheduler, _identity(arm, corpus, schedule), _SPLIT_AT)
        later, validation = _train_range(
            torch, arm, corpus, schedule, model, active, optimizer, scheduler, _SPLIT_AT, len(schedule),
        )
        continuous = _snapshot(torch, optimizer, scheduler)
        base_after = _params_digest((name, p) for name, p in model.named_parameters() if not p.requires_grad)
        resumed_adapter = dest / "resumed-adapter.safetensors"
        if fresh_process:
            resumed = _resume_in_child(arm, path, manifest_sha, resumed_adapter, assets, expected)
        else:
            resumed = _resume(corpus, arm, path, manifest_sha, resumed_adapter)
        resumed_bytes = resumed_adapter.read_bytes()
        if resumed["final_adapter_sha256"] != _sha(resumed_bytes):
            raise ValueError("returned resume adapter hash disagrees with saved weights")
        restored = load(resumed_bytes)
        final_adapter = get_peft_model_state_dict(model)
        if restored.keys() != final_adapter.keys():
            raise ValueError("adapter parameter names differ after resume")
        max_abs = max(float((p - final_adapter[name]).abs().max()) for name, p in restored.items())
        next_error = abs(later[0]["nll"] - resumed["training"][0]["nll"]) / max(1e-6, abs(later[0]["nll"]))
        export = _export_reload(torch, corpus, arm, model, dest / "export")
        stats = {
            "initial_model_sha256": initial, "frozen_base_unchanged": base_before == base_after,
            "parameter_count": all_parameters, "trainable_parameters": sum(p.numel() for p in active.values()),
            "updates": len(schedule), "microbatches_per_update": [len(window) for window in schedule],
            "training": first + later, "validation": [baseline_val, *validation],
            "checkpoint": path.relative_to(output).as_posix(), "checkpoint_manifest_sha256": manifest_sha,
            "resume_optimizer_exact": resumed["optimizer_sha256"] == continuous["optimizer_sha256"],
            "resume_scheduler_exact": resumed["scheduler_sha256"] == continuous["scheduler_sha256"],
            "resume_rng_exact": resumed["rng_sha256"] == continuous["rng_sha256"],
            "resume_entire_trace_exact": later == resumed["training"] and validation == resumed["validation"],
            "resume_next_loss_relative_error": next_error, "resume_adapter_max_abs_error": max_abs,
            **export,
        }
        if (
            not all(stats[name] for name in (
                "frozen_base_unchanged", "resume_optimizer_exact", "resume_scheduler_exact",
                "resume_rng_exact", "resume_entire_trace_exact",
            ))
            or max_abs > 1e-7 or next_error > 0.001
            or stats["adapted_vs_base_logits_max_abs"] <= 0
            or stats["reloaded_vs_trained_logits_max_abs"] > 1e-7
        ):
            raise ValueError(f"{arm} failed resume or adapter reload parity")
        summary["arms"][arm] = stats
    if len({arm["initial_model_sha256"] for arm in summary["arms"].values()}) != 1:
        raise ValueError("C3 and C4 initial model states differ")
    with (output / "paired-cpu-report.json").open("xb") as file:
        file.write(canonical_json(summary))
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output-dir", type=Path)
    mode.add_argument("--resume-dir", type=Path)
    parser.add_argument("--assets", type=Path)
    parser.add_argument("--expected", type=Path)
    parser.add_argument("--fresh-process", action="store_true")
    parser.add_argument("--arm", choices=_ARMS)
    parser.add_argument("--checkpoint-sha256")
    parser.add_argument("--resumed-adapter", type=Path)
    args = parser.parse_args(argv)
    required = {"CUDA_VISIBLE_DEVICES": "-1", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    if any(os.environ.get(name) != value for name, value in required.items()):
        parser.error("set CPU-only and both Hugging Face offline environment flags")
    if args.resume_dir:
        if not (args.arm and args.checkpoint_sha256 and args.resumed_adapter):
            parser.error("resume requires --arm, --checkpoint-sha256 and --resumed-adapter")
        report = _resume(
            prepare_fixture(args.assets, args.expected), args.arm, args.resume_dir,
            args.checkpoint_sha256, args.resumed_adapter,
        )
    else:
        report = rehearse(args.output_dir, args.assets, args.expected, fresh_process=args.fresh_process)
    print(json.dumps(report, ensure_ascii=True, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
