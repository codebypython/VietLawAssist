"""One-arm QLoRA execution primitives for an authorized, isolated Python job.

No CLI switch grants GPU access. The coordinator must supply a live authorization
callback that checks the sealed inputs, approval, lease, meter and incidents.
Use a new process and a fresh base for each arm. Keep evaluation out of train.
"""
from __future__ import annotations

from contextlib import nullcontext
from dataclasses import asdict, dataclass
from hashlib import file_digest, sha256
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import random
import sys
import time

from .checkpoint import (
    _assert_no_links, _assert_safe_directory, _validate_identity, canonical_json,
    read_checkpoint, write_checkpoint,
)
from .inputs import TASKS
from .masking import IGNORE_INDEX, pad_batch
from .paired_cpu import _pack_state, _unpack_state
from .preflight import require_single_gpu
from .tokenizer_probe import MODEL, REVISION


# Qwen/Qwen2.5-7B-Instruct at REVISION. Weight hashes are LFS content SHA256,
# not Git pointer hashes. Keep tokenizer in its own separately verified directory.
BASE_FILES = {
    "config.json": (663, "7463bb0ea78315365e6c6b74de4e73bbcc8359dfb0c5a737584e077d42c0b03c"),
    "generation_config.json": (243, "3a8f9087e486054c8a4a08dae2e5a3ba62e23da212b5b8c08bc42cb983c3459f"),
    "model.safetensors.index.json": (27752, "624bf7c47cd12468fdc16e38a47cf4f19e0415b859a223ba3c027eed2f0e1028"),
    "model-00001-of-00004.safetensors": (3945441440, "a1333e6293854747c481288ea83b348226af178dd565c49b6f9495ba1966aba7"),
    "model-00002-of-00004.safetensors": (3864726352, "f5d25a2772cb825164a2a2c0fb6d51a87e282abf21e4dd75bc5cfb3cd0ea6185"),
    "model-00003-of-00004.safetensors": (3864726424, "8efdec4c1bc12317ae1a38dc42b595ce777738a64deea3fcb8a0a91381bcdfd5"),
    "model-00004-of-00004.safetensors": (3556377672, "1a72d403cdf0c1ec3cb7f289f17b394a01e64394c2e9b3c0f94dbce3faf879bd"),
}
TARGETS = ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj")
VERSIONS = {
    "torch": "2.5.1+cu124", "bitsandbytes": "0.45.5", "peft": "0.15.2",
    "accelerate": "1.6.0", "transformers": "4.51.3", "tokenizers": "0.21.1",
}


def digest(value):
    return sha256(canonical_json(value)).hexdigest()


def verify_base(root):
    root = _assert_safe_directory(root)
    if set(p.name for p in root.iterdir()) != BASE_FILES.keys():
        raise ValueError("unexpected base inventory")
    for name, (size, pin) in BASE_FILES.items():
        path = root / name
        _assert_no_links(path)
        if not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size != size:
            raise ValueError("invalid base bytes or links")
        with path.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != pin:
                raise ValueError("invalid base bytes")
    return digest(BASE_FILES)


@dataclass(frozen=True)
class Recipe:
    version: str
    seed: int
    gpu: str
    rank: int = 16

    def __post_init__(self):
        choices = {"V1": (23,), "V2": (3407, 3408, 3409)}
        if (type(self.seed) is not int or self.seed not in choices.get(self.version, ())
                or self.gpu not in ("L4", "T4") or type(self.rank) is not int or self.rank not in (8, 16)):
            raise ValueError("outside paired recipe")

    @property
    def dtype(self):
        return "bfloat16" if self.gpu == "L4" else "float16"

    @property
    def alpha(self):
        return 2 * self.rank


@dataclass(frozen=True)
class Update:
    indices: tuple[int, ...]
    step: int
    epoch: int
    validate: bool


def schedule(size, recipe):
    if type(size) is not int or size < 1:
        raise ValueError("empty training split")
    return _windows(size, recipe.seed)


def _windows(size, seed):
    rng = random.Random(seed)
    steps = math.ceil(size / 8)
    result = []
    for epoch in (1, 2):
        indices = list(range(size))
        rng.shuffle(indices)
        for pos in range(0, size, 8):
            evaluate = (pos // 8 + 1) in {math.ceil(steps / 2), steps}
            result.append(Update(tuple(indices[pos:pos + 8]), len(result) + 1, epoch, evaluate))
    return tuple(result)


def selection(losses):
    """Lowest NLL, then earliest step. Stop on two successive sub-threshold changes."""
    if not losses or not all(math.isfinite(x) and x >= 0 for x in losses):
        raise ValueError("invalid validation loss")
    stale, reference = 0, losses[0]
    for value in losses[1:]:
        if reference - value >= .001:
            reference, stale = value, 0
        else:
            stale += 1
    return losses.index(min(losses)), stale >= 2


@dataclass(frozen=True)
class Batches:
    train: tuple
    validation: tuple
    order_pin: str
    inputs_pin: str


def _row_pin(row):
    return digest([row.input_ids, row.labels, row.prompt_tokens, row.supervised_tokens])


def partition(pairs, arm, eos_id):
    """Consume both transforms even when training one arm. Compare under clean validation."""
    if pairs.rejected or arm not in ("C3", "C4"):
        raise ValueError("resolve exclusions and re-lock before training")
    splits = {"train": [], "validation": []}
    coverage = {key: set() for key in splits}
    identities, selections = [], []
    for row in pairs.rows:
        if row.split not in splits or row.c3.target_ids != row.c4.target_ids:
            raise ValueError("pair mismatch")
        for sample in (row.c3, row.c4):
            pad_batch([sample], pad_token_id=0)
            if (sample.target_ids[-1] != eos_id or sample.target_ids.count(eos_id) != 1
                    or len(sample.input_ids) > 2048 or sample.prompt_tokens > 1536
                    or sample.supervised_tokens > 512):
                raise ValueError("sequence budget or EOS")
        if (row.c3_selected != row.support or not set(row.support) <= set(row.c4_selected)
                or len(row.c4_selected) > len(row.support) + 2):
            raise ValueError("support lost or too many distractors")
        chosen = row.c4 if arm == "C4" and row.split == "train" else row.c3
        splits[row.split].append(chosen)
        coverage[row.split].add(row.task)
        identities.append((row.row_id, row.family, row.task, row.split, digest(chosen.target_ids)))
        selections.append((_row_pin(chosen), row.c3_selected, row.c4_selected))
    if any(tasks != set(TASKS) for tasks in coverage.values()):
        raise ValueError("incomplete task coverage")
    return Batches(tuple(splits["train"]), tuple(splits["validation"]), digest(identities), digest(selections))


def require_live(authorize):
    if not callable(authorize) or authorize() is not True:
        raise PermissionError("missing or revoked live authority")


@dataclass
class Engine:
    model: object
    active: dict
    optimizer: object
    scheduler: object
    scaler: object
    device: str
    dtype: object


def lr_schedule(optimizer, steps):
    import torch

    warmup = math.ceil(.05 * steps)

    def factor(index):
        if index < warmup:
            return (index + 1) / warmup
        phase = (index - warmup + 1) / (steps - warmup + 1)
        return (1 + math.cos(math.pi * phase)) / 2

    return torch.optim.lr_scheduler.LambdaLR(optimizer, factor)


def load_fresh(base, recipe, steps, authorize):
    """Run after the coordinator has checked a single isolated lease for this job."""
    require_live(authorize)
    if ("ipykernel" in sys.modules or sys.version_info[:2] != (3, 11)
            or not sys.platform.startswith("linux")
            or any(os.environ.get(k) != "1" for k in ("TRANSFORMERS_OFFLINE", "HF_HUB_OFFLINE"))
            or any(version(name) != pin for name, pin in VERSIONS.items())):
        raise RuntimeError("requires an isolated offline Linux training process and pinned wheels")
    verify_base(base)
    require_live(authorize)
    import torch

    require_single_gpu(visible_devices=os.environ.get("CUDA_VISIBLE_DEVICES"),
                       detected_count=torch.cuda.device_count(), world_size=int(os.getenv("WORLD_SIZE", "1")))
    if torch.cuda.get_device_name(0) not in {"T4": {"Tesla T4", "NVIDIA T4"}, "L4": {"NVIDIA L4"}}[recipe.gpu]:
        raise RuntimeError("GPU differs from declared hardware")
    if torch.version.cuda != "12.4" or (recipe.gpu == "L4" and not torch.cuda.is_bf16_supported()):
        raise RuntimeError("incompatible compute runtime")

    import bitsandbytes as bnb
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import AutoModelForCausalLM, BitsAndBytesConfig, set_seed

    set_seed(recipe.seed)
    dtype = getattr(torch, recipe.dtype)
    config = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                               bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=dtype)
    torch.cuda.reset_peak_memory_stats()
    require_live(authorize)
    model = AutoModelForCausalLM.from_pretrained(
        str(base), device_map={"": 0}, local_files_only=True, trust_remote_code=False,
        use_safetensors=True, quantization_config=config, torch_dtype=dtype, attn_implementation="sdpa",
    )
    quantized = {n: layer for n, layer in model.named_modules() if n.split(".")[-1] in TARGETS}
    if (not getattr(model, "is_loaded_in_4bit", False) or len(quantized) != 28 * len(TARGETS)
            or any(not isinstance(layer, bnb.nn.Linear4bit) or layer.compute_dtype != dtype
                   or layer.weight.quant_state.quant_type != "nf4" or not layer.weight.quant_state.nested
                   for layer in quantized.values())):
        raise RuntimeError("unexpected NF4 layout or compute dtype")
    model.config.use_cache = False
    model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True,
                                           gradient_checkpointing_kwargs={"use_reentrant": False})
    model = get_peft_model(model, LoraConfig(
        task_type="CAUSAL_LM", r=recipe.rank, lora_alpha=recipe.alpha, lora_dropout=.05,
        bias="none", target_modules=list(TARGETS),
    ))
    active = {n: p for n, p in model.named_parameters() if p.requires_grad}
    if (not model.is_gradient_checkpointing or len(active) != 2 * len(quantized)
            or any("lora_" not in n or p.dtype != torch.float32 or p.device.type != "cuda"
                   for n, p in active.items())):
        raise RuntimeError("unexpected trainable parameters")
    optimizer = bnb.optim.PagedAdamW8bit(list(active.values()), lr=1e-4)
    scaler = torch.amp.GradScaler("cuda") if recipe.gpu == "T4" else None
    return Engine(model, active, optimizer, lr_schedule(optimizer, steps), scaler, "cuda", dtype)


def _loss(engine, row):
    import torch

    x = torch.tensor([row.input_ids], dtype=torch.long, device=engine.device)
    start = row.prompt_tokens - 1
    count = row.supervised_tokens
    target = torch.tensor(row.target_ids, dtype=torch.long, device=engine.device)
    context = (torch.autocast("cuda", dtype=engine.dtype) if engine.device == "cuda" else nullcontext())
    with context:
        # Only the logits immediately preceding supervised tokens contribute.
        # Request the final suffix from Qwen2 to avoid projecting long prompts.
        output = engine.model(input_ids=x, attention_mask=torch.ones_like(x),
                              logits_to_keep=x.size(1) - start, use_cache=False)
        if output.logits.size(1) != x.size(1) - start:
            raise ValueError("runtime does not support sliced causal logits")
        logits = output.logits[0, :count].float()
        loss = torch.nn.functional.cross_entropy(logits, target, reduction="sum")
    if not bool(torch.isfinite(loss)):
        raise FloatingPointError("non-finite loss")
    return loss


def _update(engine, rows, authorize):
    import torch

    cuda = engine.device == "cuda"
    if cuda:
        torch.cuda.synchronize()
    start = time.monotonic()
    engine.model.train()
    engine.optimizer.zero_grad(set_to_none=True)
    denominator = sum(row.supervised_tokens for row in rows)
    tokens = sum(len(row.input_ids) for row in rows)
    loss_values = []
    for row in rows:
        require_live(authorize)
        loss = _loss(engine, row) / denominator
        loss_values.append(loss.detach().item())
        (engine.scaler.scale(loss) if engine.scaler else loss).backward()
    if engine.scaler:
        engine.scaler.unscale_(engine.optimizer)
    if any(p.grad is not None for p in engine.model.parameters() if not p.requires_grad):
        raise ValueError("gradient on frozen base")
    gradients = {}
    for name, p in engine.active.items():
        if p.grad is None:
            raise ValueError("missing adapter gradient")
        group = name.split(".lora_")[0].split(".")[-1]
        gradients.setdefault(group, []).append(p.grad.detach().norm())
    norms = {key: torch.stack(value).norm().item() for key, value in gradients.items()}
    if set(norms) != set(TARGETS) or not all(math.isfinite(n) and n > 0 for n in norms.values()):
        raise FloatingPointError("unobserved or invalid gradient group")
    total = torch.nn.utils.clip_grad_norm_(list(engine.active.values()), 1., error_if_nonfinite=True)
    lr = engine.optimizer.param_groups[0]["lr"]
    require_live(authorize)
    if engine.scaler:
        scale = engine.scaler.get_scale()
        engine.scaler.step(engine.optimizer)
        engine.scaler.update()
        if engine.scaler.get_scale() < scale:
            raise FloatingPointError("AMP overflow")
    else:
        engine.optimizer.step()
    engine.scheduler.step()
    if cuda:
        torch.cuda.synchronize()
    duration = time.monotonic() - start
    return dict(target_tokens=denominator, tokens=tokens, mean_nll=math.fsum(loss_values),
                learning_rate=lr, gradient_norm=float(total), group_norms=norms,
                seconds=duration, tokens_per_second=tokens / duration,
                vram_peak_bytes=torch.cuda.max_memory_allocated() if cuda else None,
                vram_reserved_bytes=torch.cuda.max_memory_reserved() if cuda else None)


def _validate(engine, rows, authorize):
    import torch

    engine.model.eval()
    with torch.no_grad():
        def losses():
            for row in rows:
                require_live(authorize)
                yield _loss(engine, row).item()
        return math.fsum(losses()) / sum(row.supervised_tokens for row in rows)


def _save(engine, root, identity, step, pin, evaluations, updates):
    import numpy as np
    import torch
    from peft import get_peft_model_state_dict
    from safetensors.torch import save

    algo, keys, pos, cached, value = np.random.get_state()
    # Timing and VRAM belong to the attempt log, not the deterministic training state.
    history = [{k: v for k, v in row.items() if k not in {
        "seconds", "tokens_per_second", "vram_peak_bytes", "vram_reserved_bytes"
    }} for row in updates]
    tensors = {}
    encoded = _pack_state({
        "numpy": [algo, keys.tolist(), pos, cached, value], "python": random.getstate(),
        "torch": torch.get_rng_state(), "cuda": torch.cuda.get_rng_state() if engine.device == "cuda" else None,
        "optimizer": engine.optimizer.state_dict(), "scheduler": engine.scheduler.state_dict(),
        "scaler": engine.scaler.state_dict() if engine.scaler else None,
        "cursor": step.step, "inputs": pin, "evaluations": evaluations, "updates": history,
    }, tensors)
    adapter = get_peft_model_state_dict(engine.model)
    return write_checkpoint(root, identity, step=step.step, epoch=step.epoch, state_files={
        "adapter_model.safetensors": save(adapter),
        "adapter_config.json": canonical_json(_peft_config(engine.model.peft_config["default"])),
        "state.safetensors": save({name: t.cpu() for name, t in tensors.items()}),
        "state.json": canonical_json(encoded),
    })


def _peft_config(config):
    cfg = config.to_dict()
    cfg.update(inference_mode=True, base_model_name_or_path=MODEL, revision=REVISION)
    return {k: sorted(v) if isinstance(v, set) else v for k, v in cfg.items()}


def _resume(engine, source, identity, plan, inputs):
    import numpy as np
    import torch
    from peft import get_peft_model_state_dict, set_peft_model_state_dict
    from safetensors.torch import load

    path, expected = source
    saved = read_checkpoint(path, identity, expected_manifest_sha256=expected)
    state = _unpack_state(json.loads(saved.state_files["state.json"]), load(saved.state_files["state.safetensors"]))
    if (not 1 <= saved.step < len(plan) or state["cursor"] != saved.step
            or saved.epoch != plan[saved.step-1].epoch or state["inputs"] != inputs):
        raise ValueError("checkpoint does not match input order or schedule")
    adapter = load(saved.state_files["adapter_model.safetensors"])
    set_peft_model_state_dict(engine.model, adapter)
    restored = get_peft_model_state_dict(engine.model)
    if restored.keys() != adapter.keys() or any(not torch.equal(t.cpu(), adapter[k]) for k, t in restored.items()):
        raise ValueError("restored adapter differs")
    engine.optimizer.load_state_dict(state["optimizer"])
    engine.scheduler.load_state_dict(state["scheduler"])
    if engine.scaler:
        engine.scaler.load_state_dict(state["scaler"])
    np.random.set_state(tuple(state["numpy"]))
    random.setstate(state["python"])
    torch.set_rng_state(state["torch"])
    if engine.device == "cuda":
        torch.cuda.set_rng_state(state["cuda"])
    state["evaluations"][-1]["manifest_sha256"] = expected
    return saved.step, state["evaluations"], state["updates"]


def fit(engine, train, validation, plan, identity, root, authorize, *, resume=None, study=None):
    """Train one sealed input sequence. Every boundary produces a verified immutable checkpoint."""
    require_live(authorize)
    _validate_identity(identity)
    _assert_safe_directory(root)
    if not (train and validation and plan and plan[-1].validate):
        raise ValueError("incomplete plan")
    if study is not None:
        from .scale_study import validate_fit
        validate_fit(study, train, validation, plan, identity)
    elif plan != _windows(len(train), identity["seed"]):
        raise ValueError("unexpected sample schedule or seed")
    for row in (*train, *validation):
        pad_batch([row], pad_token_id=0)
        if IGNORE_INDEX in row.target_ids:
            raise ValueError("masked response")
    pin = digest([[_row_pin(r) for r in split] for split in (train, validation)] +
                 [[asdict(s) for s in plan], engine.device, str(engine.dtype)])
    cursor, metrics, updates = _resume(engine, resume, identity, plan, pin) if resume else (0, [], [])
    if study is None and metrics and selection([m["mean_nll"] for m in metrics])[1]:
        raise ValueError("resume after stopping condition")
    for step in plan[cursor:]:
        if (root / f"update-{step.step:06d}.json").exists():
            raise ValueError("unreconciled optimizer step")
        row = _update(engine, [train[i] for i in step.indices], authorize)
        updates.append({"step": step.step, "epoch": step.epoch, **row})
        # Preserve measured telemetry outside the checkpoint even if the job stops.
        with (root / f"update-{step.step:06d}.json").open("xb") as log:
            log.write(canonical_json(updates[-1]))
            log.flush()
            os.fsync(log.fileno())
        if step.validate:
            mean = _validate(engine, validation, authorize)
            metrics.append({"step": step.step, "mean_nll": mean})
            index, stop = selection([m["mean_nll"] for m in metrics])
            require_live(authorize)
            _, sha = _save(engine, root, identity, step, pin, metrics, updates)
            metrics[-1]["manifest_sha256"] = sha
            # Only the separately registered scale study uses a fixed endpoint.
            # The historical V1/V2 protocol retains its patience and restart checks.
            if study is not None:
                stop = False
            if stop:
                break
    return {"best": metrics[index], "last": metrics[-1], "training": updates,
            "validation": metrics, "early_stop": stop,
            "trainable_parameters": sum(p.numel() for p in engine.active.values())}
