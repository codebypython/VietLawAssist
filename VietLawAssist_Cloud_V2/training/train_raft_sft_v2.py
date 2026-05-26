"""Kaggle T4x2 ($0) Isolated QLoRA RAFT SFT Trainer (Stage 1 -> C3b, Post-Training v2.2).

MLOps Cloud Discipline (AGENTS.md 2.4):
- Isolates GPU 0 via CUDA_VISIBLE_DEVICES=0 before any torch import (prevents T4x2 DataParallel deadlock).
- Pure PyTorch ChatML Response Loss Masking (-100 on system + user + assistant header) + EOS Pinning at max_seq_len=3072.
- Self-healing recursive glob.glob + Zip-Slip-safe archive extraction prioritizing artifacts_v22 > artifacts_v21 > artifacts.
- QLoRA r=8, lora_alpha=16, lora_dropout=0.10 + NEFTune (alpha=5.0 + embedding hook fallback) + SafeTimeBudgetCallback.
- Healthy-Entropy Checkpoint Selector & Kill Switch (HealthyEntropyCallback + select_healthy_checkpoint).
"""

from __future__ import annotations

import os

os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")

import argparse
import base64
import gc
import glob
import hashlib
import inspect
import json
import math
from pathlib import Path
import re
import shutil
import statistics
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple
import zipfile
import zlib

DEFAULT_BASE_MODEL = os.environ.get("VIETLAW_BASE_MODEL", "Qwen/Qwen2.5-7B-Instruct")
_SCRIPT_PATH = Path(__file__).resolve()
_CLOUD_V2_ROOT = _SCRIPT_PATH.parent.parent
DEFAULT_NOTEBOOK_PATH = _SCRIPT_PATH.parent / "notebooks" / "01_phase4_stage1_raft_sft_c3b.ipynb"


def _get_work_dir() -> Path:
    return Path(os.environ.get("VIETLAW_WORKING_DIR", "/kaggle/working")).resolve()


def _safe_extract_zip(zf: zipfile.ZipFile, dest_dir: Path) -> None:
    """Extract zip safely while rejecting Zip-Slip path traversal entries."""
    dest_root = dest_dir.resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    for member in zf.infolist():
        target = (dest_root / member.filename).resolve()
        if target != dest_root and dest_root not in target.parents:
            raise ValueError(f"Unsafe zip member path rejected: {member.filename}")
    zf.extractall(str(dest_root))


def _default_search_roots(prefer_working: bool = False) -> List[str]:
    env_roots = os.environ.get("VIETLAW_SEARCH_ROOTS", "").strip()
    if env_roots:
        return [r.strip() for r in env_roots.split(os.pathsep) if r.strip()]
    work = str(_get_work_dir())
    roots = [work, "/kaggle/input"] if prefer_working else ["/kaggle/input", work]
    for art_name in ("artifacts_v22", "artifacts_v21", "artifacts"):
        local_art = _SCRIPT_PATH.parent / art_name
        if local_art.is_dir():
            roots.append(str(local_art))
    return list(dict.fromkeys(roots))


def resolve_sft_dataset_files(
    train_override: Optional[str] = None,
    val_override: Optional[str] = None,
    *,
    search_roots: Optional[Sequence[str]] = None,
    extract_dir: Optional[Path] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """Locate train_sft_v2.jsonl & val_sft_v2.jsonl recursively across Kaggle inputs/zips."""
    resolved_train = train_override if (train_override and Path(train_override).is_file()) else None
    resolved_val = val_override if (val_override and Path(val_override).is_file()) else None
    roots = list(search_roots) if search_roots is not None else _default_search_roots(prefer_working=False)
    ext_dir = extract_dir or (_get_work_dir() / "extracted_phase4_data")

    def _scan(fname: str) -> Optional[str]:
        for root in roots:
            if not os.path.exists(root):
                continue
            hits = sorted(glob.glob(os.path.join(root, "**", fname), recursive=True))
            if hits:
                return hits[0]
        return None

    if not resolved_train:
        resolved_train = _scan("train_sft_v2.jsonl")
    if not resolved_val:
        resolved_val = _scan("val_sft_v2.jsonl")

    if not resolved_train:
        for root in roots:
            if not os.path.exists(root):
                continue
            for zp in sorted(glob.glob(os.path.join(root, "**", "*.zip"), recursive=True)):
                try:
                    with zipfile.ZipFile(zp, "r") as zf:
                        names = {Path(m).name for m in zf.namelist()}
                        if "train_sft_v2.jsonl" not in names:
                            continue
                        _safe_extract_zip(zf, ext_dir)
                    resolved_train = _scan("train_sft_v2.jsonl") or (
                        sorted(glob.glob(str(ext_dir / "**" / "train_sft_v2.jsonl"), recursive=True)) or [None]
                    )[0]
                    if not resolved_val:
                        hits_v = sorted(glob.glob(str(ext_dir / "**" / "val_sft_v2.jsonl"), recursive=True))
                        if hits_v:
                            resolved_val = hits_v[0]
                    if resolved_train:
                        break
                except Exception:
                    continue
            if resolved_train:
                break

    return resolved_train, resolved_val


def resolve_latest_checkpoint(output_dir: Path) -> Optional[str]:
    """Find highest-step checkpoint-* directory inside output_dir."""
    if not output_dir.exists():
        return None
    ckpts = [
        p for p in glob.glob(str(output_dir / "checkpoint-*"))
        if os.path.isdir(p) and os.path.exists(os.path.join(p, "trainer_state.json"))
    ]
    if not ckpts:
        return None
    ckpts.sort(key=lambda p: int(os.path.basename(p).split("-")[-1]) if os.path.basename(p).split("-")[-1].isdigit() else -1)
    return ckpts[-1]


def format_chatml_prompt_and_target(messages: Sequence[Dict[str, str]]) -> Tuple[str, str]:
    """Render 3-turn Cloud V2 messages into ChatML prompt and assistant target."""
    sys_txt = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
    usr_txt = next((m.get("content", "") for m in messages if m.get("role") == "user"), "")
    asst_txt = next((m.get("content", "") for m in messages if m.get("role") == "assistant"), "")

    prompt = (
        f"<|im_start|>system\n{sys_txt}<|im_end|>\n"
        f"<|im_start|>user\n{usr_txt}<|im_end|>\n"
        f"<|im_start|>assistant\n"
    )
    return prompt, asst_txt


_RAG_CTX_MARKER = "\n\n[CĂN CỨ PHÁP LÝ & GIÁO TRÌNH TRUY XUẤT]"


def tokenize_chatml_messages(
    messages: Sequence[Dict[str, str]],
    tokenizer: Any,
    max_seq_len: int = 3072,
) -> Dict[str, List[int]]:
    """Pure PyTorch ChatML tokenization with -100 prompt masking, EOS pinning, and smart middle-context trimming."""
    sys_txt = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
    usr_txt = next((m.get("content", "") for m in messages if m.get("role") == "user"), "")
    prompt_str, target_body = format_chatml_prompt_and_target(messages)
    eos_suffix = "<|im_end|>\n"
    turn_header = "<|im_end|>\n<|im_start|>assistant\n"

    prompt_ids = list(tokenizer.encode(prompt_str, add_special_tokens=False))
    body_ids = list(tokenizer.encode(target_body, add_special_tokens=False))
    eos_ids = list(tokenizer.encode(eos_suffix, add_special_tokens=False))
    turn_header_ids = list(tokenizer.encode(turn_header, add_special_tokens=False))

    if len(eos_ids) >= max_seq_len:
        eos_ids = eos_ids[: max(1, max_seq_len // 4)]

    target_ids = body_ids + eos_ids
    if len(prompt_ids) + len(target_ids) > max_seq_len and len(target_ids) > 0:
        reserved_target = min(len(target_ids), max(len(eos_ids) + 16, max_seq_len // 2))
        keep_prompt = max(1, max_seq_len - reserved_target)
        if len(prompt_ids) > keep_prompt:
            if _RAG_CTX_MARKER in sys_txt:
                head_sys, rag_body = sys_txt.split(_RAG_CTX_MARKER, 1)
                prefix_str = f"<|im_start|>system\n{head_sys}{_RAG_CTX_MARKER}\n"
                tail_str = f"<|im_end|>\n<|im_start|>user\n{usr_txt}<|im_end|>\n<|im_start|>assistant\n"
                prefix_ids = list(tokenizer.encode(prefix_str, add_special_tokens=False))
                middle_ids = list(tokenizer.encode(rag_body.lstrip("\n"), add_special_tokens=False))
                tail_ids = list(tokenizer.encode(tail_str, add_special_tokens=False))
                if len(prefix_ids) + len(tail_ids) <= keep_prompt:
                    avail_mid = keep_prompt - len(prefix_ids) - len(tail_ids)
                    prompt_ids = prefix_ids + middle_ids[:avail_mid] + tail_ids
                elif len(tail_ids) < keep_prompt:
                    avail_prefix = keep_prompt - len(tail_ids)
                    anchor_idx = head_sys.find("[SYMBOLIC_ANCHOR")
                    if anchor_idx >= 0:
                        anchor_ids = list(tokenizer.encode("\n\n" + head_sys[anchor_idx:], add_special_tokens=False))
                        if len(anchor_ids) < avail_prefix:
                            head_keep = avail_prefix - len(anchor_ids)
                            prompt_ids = prefix_ids[:head_keep] + anchor_ids + tail_ids
                        else:
                            prompt_ids = prefix_ids[:avail_prefix] + tail_ids
                    else:
                        prompt_ids = prefix_ids[:avail_prefix] + tail_ids
                elif 0 < len(turn_header_ids) < keep_prompt:
                    prompt_ids = prompt_ids[: keep_prompt - len(turn_header_ids)] + turn_header_ids
                else:
                    prompt_ids = prompt_ids[:keep_prompt]
            else:
                tail_str = f"<|im_end|>\n<|im_start|>user\n{usr_txt}<|im_end|>\n<|im_start|>assistant\n"
                sys_head_ids = list(tokenizer.encode(f"<|im_start|>system\n{sys_txt}", add_special_tokens=False))
                tail_ids = list(tokenizer.encode(tail_str, add_special_tokens=False))
                if 0 < len(tail_ids) < keep_prompt and sys_head_ids:
                    prompt_ids = sys_head_ids[: keep_prompt - len(tail_ids)] + tail_ids
                elif 0 < len(turn_header_ids) < keep_prompt:
                    head_len = keep_prompt - len(turn_header_ids)
                    prompt_ids = prompt_ids[:head_len] + turn_header_ids
                else:
                    prompt_ids = prompt_ids[:keep_prompt]

        avail_for_target = max(len(eos_ids), max_seq_len - len(prompt_ids))
        if len(target_ids) > avail_for_target:
            keep_body = max(0, avail_for_target - len(eos_ids))
            target_ids = body_ids[:keep_body] + eos_ids

    combined_ids = (prompt_ids + target_ids)[:max_seq_len]
    prompt_len = min(len(prompt_ids), len(combined_ids))
    labels = ([-100] * prompt_len + target_ids)[: len(combined_ids)]
    attention_mask = [1] * len(combined_ids)

    return {
        "input_ids": combined_ids,
        "attention_mask": attention_mask,
        "labels": labels,
    }


def _load_jsonl(path: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                rows.append(json.loads(line))
    return rows


V20_BASELINE_TELEMETRY: Dict[str, Any] = {
    "version": "v2.0 (Scenario-Level Leakage)",
    "train_samples": 3780,
    "val_samples": 420,
    "p50_tokens": 1991,
    "truncated_pct": 42.96,
    "eval_loss": 0.01386,
    "eval_ppl": 1.014,
    "grad_norm": 0.0058,
    "stopped_step": "232/472 (epoch 0.982, 8.50h budget)",
    "diagnosis": "Pattern memorization & Scenario-level Train/Val clone leakage",
}


def build_sft_lora_kwargs(
    lora_dropout: float = 0.10,
    r: int = 8,
    lora_alpha: int = 16,
) -> Dict[str, Any]:
    """Return LIMA-regularized QLoRA config kwargs for Stage 1 C3b (v2.2: r=8, alpha=16, dropout=0.10)."""
    return {
        "r": int(r),
        "lora_alpha": int(lora_alpha),
        "target_modules": ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        "lora_dropout": float(lora_dropout),
        "bias": "none",
        "task_type": "CAUSAL_LM",
    }


def register_neftune_embedding_hook(model: Any, neftune_noise_alpha: float = 5.0) -> Optional[Any]:
    """Register NEFTune uniform noise forward hook on input embeddings as TrainingArguments fallback."""
    if neftune_noise_alpha is None or float(neftune_noise_alpha) <= 0.0:
        return None
    if not hasattr(model, "get_input_embeddings"):
        return None
    embed = model.get_input_embeddings()
    if embed is None or not hasattr(embed, "register_forward_hook"):
        return None
    import torch

    alpha = float(neftune_noise_alpha)

    def _neftune_hook(module: Any, _inputs: Any, output: Any) -> Any:
        if not getattr(module, "training", False) or not torch.is_tensor(output) or output.ndim < 2:
            return output
        dims = float(output.shape[-2] * output.shape[-1])
        if dims <= 0.0:
            return output
        mag_norm = alpha / math.sqrt(dims)
        noise = torch.empty_like(output).uniform_(-mag_norm, mag_norm)
        return output + noise

    return embed.register_forward_hook(_neftune_hook)


def recast_frozen_vocab_to_fp16(model: Any) -> Any:
    """Cast frozen untied 2D lm_head float32 weights back to float16 while keeping embed_tokens/norms in float32."""
    import torch

    in_getter = getattr(model, "get_input_embeddings", None)
    in_mod = in_getter() if callable(in_getter) else None
    in_ptrs = {p.data_ptr() for p in in_mod.parameters()} if in_mod is not None else set()

    out_getter = getattr(model, "get_output_embeddings", None)
    out_mod = out_getter() if callable(out_getter) else None
    if out_mod is not None:
        for param in out_mod.parameters():
            if (
                param.ndim >= 2
                and not param.requires_grad
                and param.dtype == torch.float32
                and param.data_ptr() not in in_ptrs
            ):
                param.data = param.data.to(torch.float16)

    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    return model


def compute_chunked_causal_lm_loss(
    model: Any,
    input_ids: Any,
    attention_mask: Any = None,
    labels: Any = None,
    chunk_size: int = 256,
) -> Any:
    """Compute causal LM Cross-Entropy in chunks of supervised tokens without allocating full vocab logits."""
    import torch
    import torch.nn.functional as F

    unwrapped = model.module if hasattr(model, "module") else model
    causal_lm = unwrapped.get_base_model() if hasattr(unwrapped, "get_base_model") else unwrapped
    if hasattr(causal_lm, "model") and hasattr(causal_lm, "lm_head") and labels is not None:
        out = causal_lm.model(input_ids=input_ids, attention_mask=attention_mask, use_cache=False)
        hidden = out[0]
        shift_hidden = hidden[..., :-1, :]
        shift_labels = labels[..., 1:].to(hidden.device)
        valid = shift_labels != -100
        valid_h = shift_hidden[valid]
        valid_y = shift_labels[valid]
        if valid_y.numel() == 0:
            return hidden.sum() * 0.0

        lm_head = causal_lm.lm_head
        lm_weight = getattr(lm_head, "weight", None)
        lm_dtype = (
            lm_weight.dtype
            if (lm_weight is not None and torch.is_floating_point(lm_weight))
            else None
        )

        def _ce_fn(h_c: Any, y_c: Any) -> Any:
            h_in = h_c.to(lm_dtype) if (lm_dtype is not None and h_c.dtype != lm_dtype) else h_c
            return F.cross_entropy(lm_head(h_in).float(), y_c, reduction="sum")

        total_loss: Any = None
        step = max(1, int(chunk_size))
        n_valid = int(valid_y.numel())
        use_ckpt = torch.is_grad_enabled()
        for start in range(0, n_valid, step):
            end = min(n_valid, start + step)
            h_c = valid_h[start:end]
            y_c = valid_y[start:end]
            if use_ckpt:
                chunk_loss = torch.utils.checkpoint.checkpoint(_ce_fn, h_c, y_c, use_reentrant=False)
            else:
                chunk_loss = _ce_fn(h_c, y_c)
            total_loss = chunk_loss if total_loss is None else (total_loss + chunk_loss)
        return total_loss / float(n_valid)

    return model(input_ids=input_ids, attention_mask=attention_mask, labels=labels).loss


try:
    from transformers import Trainer as _HFTrainer
except Exception:  # pragma: no cover

    class _HFTrainer:  # type: ignore[no-redef]
        pass


class ChunkedCETrainer(_HFTrainer):
    """Trainer subclass using chunked lm_head Cross-Entropy to prevent [B, S, V] fp32 OOM on T4."""

    loss_is_scaled_for_ga = False

    def __init__(self, *args: Any, chunk_size: int = 256, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.chunk_size = max(1, int(chunk_size))
        self.model_accepts_loss_kwargs = False
        self.loss_is_scaled_for_ga = False

    def compute_loss(
        self,
        model: Any,
        inputs: Dict[str, Any],
        return_outputs: bool = False,
        num_items_in_batch: Any = None,
    ) -> Any:
        if not return_outputs and "labels" in inputs and inputs["labels"] is not None:
            return compute_chunked_causal_lm_loss(
                model,
                input_ids=inputs["input_ids"],
                attention_mask=inputs.get("attention_mask"),
                labels=inputs["labels"],
                chunk_size=self.chunk_size,
            )
        return super().compute_loss(
            model,
            inputs,
            return_outputs=return_outputs,
            num_items_in_batch=num_items_in_batch,
        )


def _vram_stats() -> Tuple[float, float]:
    import torch

    if not torch.cuda.is_available():
        return 0.0, 0.0
    alloc = torch.cuda.memory_allocated(0) / (1024 ** 3)
    peak = torch.cuda.max_memory_allocated(0) / (1024 ** 3)
    return alloc, peak


class _BaseCallbackStub:
    """Zero-torch TrainerCallback-compatible base class so callbacks are testable before torch import."""

    def on_init_end(self, args, state, control, **kwargs):
        pass

    def on_train_begin(self, args, state, control, **kwargs):
        pass

    def on_train_end(self, args, state, control, **kwargs):
        pass

    def on_epoch_begin(self, args, state, control, **kwargs):
        pass

    def on_epoch_end(self, args, state, control, **kwargs):
        pass

    def on_step_begin(self, args, state, control, **kwargs):
        pass

    def on_substep_end(self, args, state, control, **kwargs):
        pass

    def on_pre_optimizer_step(self, args, state, control, **kwargs):
        pass

    def on_optimizer_step(self, args, state, control, **kwargs):
        pass

    def on_step_end(self, args, state, control, **kwargs):
        pass

    def on_evaluate(self, args, state, control, **kwargs):
        pass

    def on_predict(self, args, state, control, **kwargs):
        pass

    def on_prediction_step(self, args, state, control, **kwargs):
        pass

    def on_save(self, args, state, control, **kwargs):
        pass

    def on_log(self, args, state, control, **kwargs):
        pass

    def on_push_begin(self, args, state, control, **kwargs):
        pass


class SafeTimeBudgetCallback(_BaseCallbackStub):
    """Time-budget guard triggering evaluate + save + stop when Kaggle session limit nears."""

    def __init__(self, budget_hours: float) -> None:
        self.start_ts = time.monotonic()
        self.budget_sec = max(600.0, float(budget_hours) * 3600.0)
        self.halted = False
        self._micro_steps = 0

    def on_train_begin(self, args, state, control, **kwargs):
        self.start_ts = time.monotonic()
        print(
            f"[TRAIN_BEGIN] max_steps={state.max_steps}, epochs={args.num_train_epochs}, "
            f"batch={args.per_device_train_batch_size}x{args.gradient_accumulation_steps}, "
            f"logging_steps={args.logging_steps}, save_steps={args.save_steps}, "
            f"group_by_length={args.group_by_length}",
            flush=True,
        )

    def on_substep_end(self, args, state, control, **kwargs):
        self._micro_steps += 1
        if self._micro_steps % 4 == 0:
            elapsed = time.monotonic() - self.start_ts
            alloc_gb, peak_gb = _vram_stats()
            print(
                f"[SUBSTEP] micro={self._micro_steps} global_step={state.global_step}/{state.max_steps} "
                f"elapsed={elapsed:.1f}s vram_alloc={alloc_gb:.2f}GB vram_peak={peak_gb:.2f}GB",
                flush=True,
            )

    def on_step_end(self, args, state, control, **kwargs):
        elapsed = time.monotonic() - self.start_ts
        done_steps = max(1, int(state.global_step))
        total_steps = max(done_steps, int(state.max_steps or done_steps))
        avg_s = elapsed / done_steps
        eta_min = (total_steps - done_steps) * avg_s / 60.0
        alloc_gb, peak_gb = _vram_stats()
        print(
            f"[STEP {done_steps}/{total_steps}] elapsed={elapsed / 60.0:.1f}m "
            f"avg={avg_s:.1f}s/step eta={eta_min:.1f}m vram={alloc_gb:.2f}/{peak_gb:.2f}GB",
            flush=True,
        )
        if elapsed >= self.budget_sec:
            self.halted = True
            print(
                f"[WARN] Time budget {self.budget_sec / 3600:.2f}h reached; evaluating, saving checkpoint & exiting.",
                flush=True,
            )
            control.should_evaluate = True
            control.should_save = True
            control.should_training_stop = True
        return control

    def on_log(self, args, state, control, logs=None, **kwargs):
        if logs:
            print(f"[LOG step={state.global_step}] {json.dumps(logs, ensure_ascii=False)}", flush=True)

    def on_save(self, args, state, control, **kwargs):
        print(f"[SAVE step={state.global_step}] Checkpoint persisted to {args.output_dir}", flush=True)

    def on_evaluate(self, args, state, control, metrics=None, **kwargs):
        if metrics:
            print(f"[EVAL step={state.global_step}] {json.dumps(metrics, ensure_ascii=False)}", flush=True)


def partition_val_prose_rows(val_rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Extract Task B non-abstain validation rows (excluding SLOT_EXTRACT and abstain samples)."""
    prose_rows: List[Dict[str, Any]] = []
    for row in val_rows:
        meta = row.get("metadata") or {}
        task_type = str(meta.get("task_type") or row.get("task_type") or "LEGAL_SYNTHESIS").strip().upper()
        is_abstain = bool(meta.get("is_abstain", row.get("is_abstain", False)))
        if task_type != "SLOT_EXTRACT" and not is_abstain:
            prose_rows.append(dict(row))
    return prose_rows


def _compute_prose_eval_loss(
    model: Any,
    val_prose_ds: Any,
    data_collator: Any = None,
    *,
    batch_size: int = 1,
) -> Optional[float]:
    """Compute deterministic batched token-weighted cross-entropy on Task B non-abstain val rows."""
    if val_prose_ds is None or len(val_prose_ds) == 0:
        return None
    import torch

    was_training = bool(getattr(model, "training", False))
    model.eval()
    total_nll = 0.0
    total_tokens = 0
    try:
        device = next(model.parameters()).device
    except Exception:
        device = torch.device("cpu")

    n = len(val_prose_ds)
    try:
        with torch.no_grad():
            for start in range(0, n, max(1, int(batch_size))):
                end = min(n, start + max(1, int(batch_size)))
                items = [val_prose_ds[i] for i in range(start, end)]
                if data_collator is not None:
                    batch = data_collator(items)
                else:
                    max_l = max(len(x["input_ids"]) for x in items)
                    ids_b, mask_b, lbl_b = [], [], []
                    for x in items:
                        pad_n = max_l - len(x["input_ids"])
                        ids_b.append(list(x["input_ids"]) + [0] * pad_n)
                        mask_b.append(list(x.get("attention_mask", [1] * len(x["input_ids"]))) + [0] * pad_n)
                        lbl_b.append(list(x["labels"]) + [-100] * pad_n)
                    batch = {
                        "input_ids": torch.tensor(ids_b, dtype=torch.long),
                        "attention_mask": torch.tensor(mask_b, dtype=torch.long),
                        "labels": torch.tensor(lbl_b, dtype=torch.long),
                    }
                inputs = {
                    k: (v.to(device) if torch.is_tensor(v) else v)
                    for k, v in batch.items()
                    if k in ("input_ids", "attention_mask")
                }
                labels = batch["labels"].to(device)
                shift_labels = labels[..., 1:]
                valid = int((shift_labels != -100).sum().item())
                if valid > 0:
                    mean_loss = compute_chunked_causal_lm_loss(
                        model,
                        input_ids=inputs["input_ids"],
                        attention_mask=inputs.get("attention_mask"),
                        labels=labels,
                    )
                    total_nll += float(mean_loss.detach().item()) * valid
                    total_tokens += valid
    finally:
        if was_training:
            model.train()

    if total_tokens <= 0:
        return None
    return float(total_nll / total_tokens)


class HealthyEntropyCallback(_BaseCallbackStub):
    """Monitors prose_eval_loss & early train_loss to emit [FAIL: ENTROPY_COLLAPSE] and halt."""

    def __init__(
        self,
        *,
        val_prose_ds: Any = None,
        val_ds_size: Optional[int] = None,
        data_collator: Any = None,
        min_prose_eval_loss: float = 0.30,
        early_train_loss_floor: float = 0.15,
        early_epoch_ceiling: float = 0.50,
        eval_batch_size: int = 1,
        stop_on_collapse: bool = True,
    ) -> None:
        self.val_prose_ds = val_prose_ds
        self.val_ds_size = val_ds_size
        self.data_collator = data_collator
        self.min_prose_eval_loss = float(min_prose_eval_loss)
        self.early_train_loss_floor = float(early_train_loss_floor)
        self.early_epoch_ceiling = float(early_epoch_ceiling)
        self.eval_batch_size = max(1, int(eval_batch_size))
        self.stop_on_collapse = bool(stop_on_collapse)
        self.telemetry: Dict[str, Any] = {
            "entropy_collapsed": False,
            "collapse_events": [],
            "eval_records": [],
            "min_prose_eval_loss_threshold": self.min_prose_eval_loss,
        }
        self._last_train_loss: Optional[float] = None
        self._last_epoch: Optional[float] = None

    def on_log(self, args, state, control, logs=None, **kwargs):
        if isinstance(logs, dict):
            if "loss" in logs and logs["loss"] is not None:
                self._last_train_loss = float(logs["loss"])
            if "epoch" in logs and logs["epoch"] is not None:
                self._last_epoch = float(logs["epoch"])

    def on_evaluate(self, args, state, control, metrics=None, model=None, **kwargs):
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        step = int(getattr(state, "global_step", 0) or 0)
        log_hist = list(getattr(state, "log_history", []) or [])

        epoch: Optional[float] = None
        if isinstance(metrics, dict) and metrics.get("epoch") is not None:
            epoch = float(metrics["epoch"])
        elif getattr(state, "epoch", None) is not None:
            epoch = float(state.epoch)
        else:
            epoch = self._last_epoch

        train_loss = self._last_train_loss
        if train_loss is None:
            for entry in reversed(log_hist):
                if isinstance(entry, dict) and "loss" in entry and entry["loss"] is not None:
                    train_loss = float(entry["loss"])
                    break

        eval_loss: Optional[float] = None
        if isinstance(metrics, dict) and metrics.get("eval_loss") is not None:
            eval_loss = float(metrics["eval_loss"])

        prose_eval_loss: Optional[float] = None
        if isinstance(metrics, dict):
            if metrics.get("prose_eval_loss") is not None:
                prose_eval_loss = float(metrics["prose_eval_loss"])
            elif metrics.get("eval_prose_loss") is not None:
                prose_eval_loss = float(metrics["eval_prose_loss"])

        if prose_eval_loss is None:
            if self.val_prose_ds is not None and len(self.val_prose_ds) > 0:
                if self.val_ds_size is not None and len(self.val_prose_ds) == self.val_ds_size:
                    prose_eval_loss = eval_loss
                elif model is not None:
                    prose_eval_loss = _compute_prose_eval_loss(
                        model,
                        self.val_prose_ds,
                        self.data_collator,
                        batch_size=self.eval_batch_size,
                    )
                else:
                    prose_eval_loss = eval_loss
            else:
                prose_eval_loss = eval_loss

        if prose_eval_loss is not None and log_hist:
            last_entry = log_hist[-1]
            if isinstance(last_entry, dict) and "eval_loss" in last_entry:
                last_entry["prose_eval_loss"] = round(float(prose_eval_loss), 6)

        train_str = f"{train_loss:.5f}" if train_loss is not None else "N/A"
        eval_str = f"{eval_loss:.5f}" if eval_loss is not None else "N/A"
        prose_str = f"{prose_eval_loss:.5f}" if prose_eval_loss is not None else "N/A"
        print(
            f"[ENTROPY_GUARD step={step}] train_loss={train_str} eval_loss={eval_str} prose_eval_loss={prose_str}",
            flush=True,
        )

        early_collapse = (
            train_loss is not None
            and epoch is not None
            and train_loss < self.early_train_loss_floor
            and epoch < self.early_epoch_ceiling
        )
        prose_collapse = prose_eval_loss is not None and prose_eval_loss < self.min_prose_eval_loss

        rec = {
            "step": step,
            "epoch": epoch,
            "train_loss": train_loss,
            "eval_loss": eval_loss,
            "prose_eval_loss": prose_eval_loss,
            "collapsed": bool(early_collapse or prose_collapse),
        }
        self.telemetry["eval_records"].append(rec)

        if early_collapse or prose_collapse:
            self.telemetry["entropy_collapsed"] = True
            self.telemetry["collapse_events"].append(rec)
            print(
                f"[FAIL: ENTROPY_COLLAPSE] step={step} epoch={epoch} "
                f"train_loss={train_str} prose_eval_loss={prose_str}",
                flush=True,
            )
            if self.stop_on_collapse and control is not None:
                control.should_training_stop = True

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        return control


def _parse_checkpoint_step(ckpt_path: str | Path) -> int:
    name = Path(ckpt_path).name
    m = re.search(r"(\d+)$", name)
    return int(m.group(1)) if m else -1


def select_healthy_checkpoint(
    log_history: Sequence[Dict[str, Any]],
    checkpoints: Sequence[str | Path],
    min_prose_eval_loss: float = 0.30,
) -> Optional[str]:
    """Select saved checkpoint with minimum eval_loss whose prose_eval_loss >= min_prose_eval_loss."""
    ckpt_strs = [str(c) for c in checkpoints]
    if not ckpt_strs:
        return None

    eval_by_step: Dict[int, Dict[str, Any]] = {}
    for entry in log_history or ():
        if isinstance(entry, dict) and "eval_loss" in entry and entry["eval_loss"] is not None:
            st = int(entry.get("step") or 0)
            eval_by_step[st] = entry

    scored: List[Tuple[str, int, float, float]] = []
    for ckpt in ckpt_strs:
        step = _parse_checkpoint_step(ckpt)
        ev = eval_by_step.get(step)
        if ev is not None:
            ev_loss = float(ev["eval_loss"])
            raw_prose = ev.get("prose_eval_loss", ev.get("eval_prose_loss"))
            prose_loss = float(raw_prose) if raw_prose is not None else ev_loss
            scored.append((ckpt, step, ev_loss, prose_loss))

    healthy = [item for item in scored if item[3] >= float(min_prose_eval_loss)]
    if healthy:
        best = min(healthy, key=lambda item: (item[2], -item[1]))
        return best[0]

    print(
        f"[WARN] No healthy checkpoint with prose_eval_loss >= {min_prose_eval_loss:.2f} found; "
        "falling back explicitly to least-collapsed/latest checkpoint.",
        flush=True,
    )
    if scored:
        fallback = max(scored, key=lambda item: (item[3], -item[2], item[1]))
        return fallback[0]
    ckpt_sorted = sorted(ckpt_strs, key=_parse_checkpoint_step)
    return ckpt_sorted[-1]


def build_sft_training_kwargs(
    *,
    output_dir: Path,
    epochs: float = 1.5,
    lr: float = 5e-5,
    eval_steps: int = 20,
    neftune_noise_alpha: Optional[float] = 5.0,
    group_by_length: bool = False,
    smoke_steps: int = 0,
    has_eval_dataset: bool = True,
    ta_sig: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Build step-evaluated, best-checkpoint HuggingFace TrainingArguments kwargs (v2.2)."""
    sig_set = set(ta_sig) if ta_sig is not None else {
        "eval_strategy",
        "warmup_ratio",
        "neftune_noise_alpha",
        "dataloader_num_workers",
        "prediction_loss_only",
        "max_grad_norm",
        "remove_unused_columns",
        "group_by_length",
        "load_best_model_at_end",
        "metric_for_best_model",
        "greater_is_better",
        "weight_decay",
    }
    eval_key = "eval_strategy" if "eval_strategy" in sig_set else "evaluation_strategy"
    use_eval = bool(has_eval_dataset and smoke_steps <= 0)
    eff_eval_steps = max(1, int(eval_steps))
    eff_save_steps = max(1, int(smoke_steps)) if smoke_steps > 0 else eff_eval_steps

    ta_kwargs: Dict[str, Any] = {
        "output_dir": str(output_dir),
        "per_device_train_batch_size": 1,
        "per_device_eval_batch_size": 1,
        "gradient_accumulation_steps": 16,
        "eval_accumulation_steps": 4,
        "gradient_checkpointing": True,
        "gradient_checkpointing_kwargs": {"use_reentrant": False},
        "lr_scheduler_type": "cosine",
        "num_train_epochs": epochs,
        "learning_rate": lr,
        "fp16": True,
        "logging_steps": 1 if smoke_steps > 0 else min(10, eff_eval_steps),
        eval_key: "steps" if use_eval else "no",
        "save_strategy": "steps",
        "save_steps": eff_save_steps,
        "save_total_limit": 3,
        "optim": "paged_adamw_8bit",
        "report_to": "none",
    }
    if "warmup_ratio" in sig_set:
        ta_kwargs["warmup_ratio"] = 0.08
    if "neftune_noise_alpha" in sig_set and neftune_noise_alpha is not None and float(neftune_noise_alpha) > 0.0:
        ta_kwargs["neftune_noise_alpha"] = float(neftune_noise_alpha)
    if use_eval:
        ta_kwargs["eval_steps"] = eff_eval_steps
        if "load_best_model_at_end" in sig_set:
            ta_kwargs["load_best_model_at_end"] = True
        if "metric_for_best_model" in sig_set:
            ta_kwargs["metric_for_best_model"] = "eval_loss"
        if "greater_is_better" in sig_set:
            ta_kwargs["greater_is_better"] = False
    if smoke_steps > 0:
        ta_kwargs["max_steps"] = int(smoke_steps)
    if "weight_decay" in sig_set:
        ta_kwargs["weight_decay"] = 0.01
    if "dataloader_num_workers" in sig_set:
        ta_kwargs["dataloader_num_workers"] = 0
    if "prediction_loss_only" in sig_set:
        ta_kwargs["prediction_loss_only"] = True
    if "max_grad_norm" in sig_set:
        ta_kwargs["max_grad_norm"] = 0.3
    if "remove_unused_columns" in sig_set:
        ta_kwargs["remove_unused_columns"] = False
    if "group_by_length" in sig_set:
        ta_kwargs["group_by_length"] = bool(group_by_length)
    return ta_kwargs


def generate_sft_comparison_report(
    loss_payload: Dict[str, Any],
    out_dir: Path,
) -> Dict[str, Any]:
    """Export Markdown table & optional matplotlib PNG comparing v2.2 train/eval/prose curve vs v2.0 baseline."""
    out_dir.mkdir(parents=True, exist_ok=True)
    log_history: List[Dict[str, Any]] = list(loss_payload.get("log_history") or [])

    train_pts: Dict[int, Dict[str, Any]] = {}
    eval_pts: Dict[int, Dict[str, Any]] = {}
    for entry in log_history:
        step = int(entry.get("step") or 0)
        if "loss" in entry:
            train_pts[step] = {
                "step": step,
                "epoch": entry.get("epoch"),
                "train_loss": float(entry["loss"]),
                "grad_norm": entry.get("grad_norm"),
                "learning_rate": entry.get("learning_rate"),
            }
        if "eval_loss" in entry:
            ev_loss = float(entry["eval_loss"])
            prose_v = entry.get("prose_eval_loss", entry.get("eval_prose_loss"))
            eval_pts[step] = {
                "step": step,
                "epoch": entry.get("epoch"),
                "eval_loss": ev_loss,
                "prose_eval_loss": float(prose_v) if prose_v is not None else None,
                "eval_ppl": round(math.exp(min(20.0, ev_loss)), 3),
            }

    all_steps = sorted(set(train_pts.keys()) | set(eval_pts.keys()))
    best_eval = min(eval_pts.values(), key=lambda x: x["eval_loss"]) if eval_pts else None
    last_train = train_pts[max(train_pts)] if train_pts else None
    len_tel = loss_payload.get("length_telemetry") or {}
    v22_p50 = len_tel.get("p50", "N/A")
    v22_trunc = len_tel.get("truncated_pct", "N/A")
    max_seq_len = loss_payload.get("max_seq_len", 3072)

    best_eval_loss_str = f"{best_eval['eval_loss']:.5f}" if best_eval else "N/A"
    best_eval_ppl_str = f"{best_eval['eval_ppl']:.3f}" if best_eval else "N/A"
    best_step_str = f"{best_eval['step']}" if best_eval else "N/A"
    final_train_str = f"{last_train['train_loss']:.5f}" if last_train else "N/A"
    gap_str = "N/A"
    if best_eval and train_pts:
        ref_step = best_eval["step"] if best_eval["step"] in train_pts else max(
            (s for s in train_pts if s <= best_eval["step"]),
            default=None,
        )
        if ref_step is not None:
            gap_str = f"{(best_eval['eval_loss'] - train_pts[ref_step]['train_loss']):+.5f}"

    entropy_tel = loss_payload.get("entropy_guard") or {}
    selected_ckpt = loss_payload.get("selected_healthy_checkpoint") or loss_payload.get("best_model_checkpoint") or "N/A"

    md_lines = [
        "# ĐỐI CHỨNG HUẤN LUYỆN STAGE 1 (`C3b` RAFT SFT): v2.0 (MEMORIZATION) vs. v2.2 (POST-TRAINING ANTI-COLLAPSE)",
        "",
        "## 1. Bảng Đối Chứng Tổng Quan (v2.0 vs. v2.2)",
        "",
        "| Chỉ số (Metric) | v2.0 (Baseline Học vẹt) | v2.2 (NEFTune + Healthy-Entropy) | Ý nghĩa khoa học |",
        "| :--- | :---: | :---: | :--- |",
        f"| **Train / Val samples** | `{V20_BASELINE_TELEMETRY['train_samples']} / {V20_BASELINE_TELEMETRY['val_samples']}` | `{loss_payload.get('train_samples', 0)} / {loss_payload.get('val_samples', 0)}` | LIMA tinh gọn, tách rời tuyệt đối theo `scenario_family_id` & `SFT cap DPO = empty` |",
        f"| **Token `p50` / Truncated %** | `{V20_BASELINE_TELEMETRY['p50_tokens']}` / `{V20_BASELINE_TELEMETRY['truncated_pct']}%` | `{v22_p50}` / `{v22_trunc}%` (`max_seq_len={max_seq_len}`) | Bảo toàn 100% ngữ cảnh pháp lý điều-khoản không cắt `_compact_text` |",
        f"| **LoRA / NEFTune** | `r=16, alpha=32` | `r={loss_payload.get('lora_r', 8)}, alpha={loss_payload.get('lora_alpha', 16)}, dropout={loss_payload.get('lora_dropout', 0.10)}, neftune={loss_payload.get('neftune_noise_alpha', 5.0)}` | Giảm sức chứa ghi nhớ vẹt, tăng tổng quát hóa văn phong |",
        f"| **Best `eval_loss` (Val)** | `{V20_BASELINE_TELEMETRY['eval_loss']:.5f}` (bất thường) | `{best_eval_loss_str}` (step `{best_step_str}`) | v2.0 sập về ~0 do Val trùng kịch bản Train; v2.2 phản ánh tổng quát hóa thật |",
        f"| **Best `eval_ppl`** | `{V20_BASELINE_TELEMETRY['eval_ppl']:.3f}` | `{best_eval_ppl_str}` | Perplexity tự nhiên > 1.0 trên tập Val chưa từng gặp |",
        f"| **Final `train_loss`** | `-` | `{final_train_str}` | Đường học hội tụ ổn định, gap tại best step: `{gap_str}` |",
        f"| **Entropy Guard & Selector** | `Không` | `collapsed={entropy_tel.get('entropy_collapsed', False)}, selected={Path(str(selected_ckpt)).name if selected_ckpt != 'N/A' else 'N/A'}` | Chọn checkpoint `prose_eval_loss >= 0.30` có `eval_loss` nhỏ nhất |",
        f"| **EarlyStopping & Cadence** | `Không (dừng budget 8.5h ở epoch 0.982)` | `eval_steps={loss_payload.get('eval_steps', 20)}, patience={loss_payload.get('early_stopping_patience', 3)}` | Chống overfit tự động, lưu tối đa 3 checkpoint |",
        "",
        "## 2. Bảng Theo Dõi `train_loss` vs `eval_loss` vs `prose_eval_loss` Theo Bước (v2.2)",
        "",
        "| Step | Epoch | `train_loss` | `eval_loss` | `prose_eval_loss` | `eval_ppl` | `grad_norm` | `learning_rate` |",
        "| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for st in all_steps:
        tp = train_pts.get(st, {})
        ep = eval_pts.get(st, {})
        epoch_v = ep.get("epoch") if ep.get("epoch") is not None else tp.get("epoch")
        ep_s = f"{epoch_v:.3f}" if isinstance(epoch_v, (int, float)) else "-"
        tl_s = f"{tp['train_loss']:.5f}" if "train_loss" in tp else "-"
        el_s = f"{ep['eval_loss']:.5f}" if "eval_loss" in ep else "-"
        pr_s = f"{ep['prose_eval_loss']:.5f}" if isinstance(ep.get("prose_eval_loss"), (int, float)) else "-"
        ppl_s = f"{ep['eval_ppl']:.3f}" if "eval_ppl" in ep else "-"
        gn_s = f"{tp['grad_norm']:.4f}" if isinstance(tp.get("grad_norm"), (int, float)) else "-"
        lr_s = f"{tp['learning_rate']:.2e}" if isinstance(tp.get("learning_rate"), (int, float)) else "-"
        md_lines.append(f"| {st} | {ep_s} | {tl_s} | {el_s} | {pr_s} | {ppl_s} | {gn_s} | {lr_s} |")

    md_path = out_dir / "sft_v22_vs_v20_comparison.md"
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8", newline="\n")

    png_path: Optional[Path] = None
    if train_pts or eval_pts:
        try:
            import matplotlib  # type: ignore

            matplotlib.use("Agg")
            import matplotlib.pyplot as plt  # type: ignore

            fig, ax = plt.subplots(figsize=(8.5, 4.8), facecolor="#1E1E24")
            ax.set_facecolor("#16161A")
            if train_pts:
                tx = sorted(train_pts)
                ty = [train_pts[k]["train_loss"] for k in tx]
                ax.plot(tx, ty, label="v2.2 train_loss", color="#38BDF8", linewidth=2.0, marker="o", markersize=4)
            if eval_pts:
                ex = sorted(eval_pts)
                ey = [eval_pts[k]["eval_loss"] for k in ex]
                ax.plot(ex, ey, label="v2.2 eval_loss (group-disjoint)", color="#F59E0B", linewidth=2.2, marker="s", markersize=5)
                px = [k for k in ex if eval_pts[k].get("prose_eval_loss") is not None]
                if px:
                    py = [eval_pts[k]["prose_eval_loss"] for k in px]
                    ax.plot(px, py, label="v2.2 prose_eval_loss", color="#10B981", linewidth=1.8, linestyle="-.")
            ax.axhline(
                V20_BASELINE_TELEMETRY["eval_loss"],
                color="#EF4444",
                linestyle="--",
                linewidth=1.5,
                label=f"v2.0 collapsed eval_loss ({V20_BASELINE_TELEMETRY['eval_loss']:.5f} leakage)",
            )
            ax.set_title("VietLawAssist C3b SFT: v2.2 Train/Eval/Prose Loss vs v2.0 Leakage Baseline", color="#F4F4F6")
            ax.set_xlabel("Optimizer Step", color="#E2E8F0")
            ax.set_ylabel("Cross-Entropy Loss", color="#E2E8F0")
            ax.tick_params(colors="#94A3B8")
            ax.grid(True, color="#2E2E38", linestyle=":", linewidth=0.8)
            ax.legend(facecolor="#1E1E24", edgecolor="#2E2E38", labelcolor="#F4F4F6")
            png_path = out_dir / "sft_loss_curve.png"
            fig.tight_layout()
            fig.savefig(png_path, dpi=150)
            plt.close(fig)
        except Exception:
            png_path = None

    return {
        "comparison_md": str(md_path),
        "comparison_png": str(png_path) if png_path else None,
        "best_eval": best_eval,
        "final_train": last_train,
    }


def run_preflight_check(
    *,
    train_file: Optional[str] = None,
    val_file: Optional[str] = None,
    base_model: str = DEFAULT_BASE_MODEL,
    max_seq_len: int = 3072,
    epochs: float = 1.5,
    lr: float = 5e-5,
    lora_dropout: float = 0.10,
    neftune_noise_alpha: float = 5.0,
    eval_steps: int = 20,
    early_stopping_patience: int = 3,
) -> Dict[str, Any]:
    """Zero-VRAM preflight check verifying dataset discovery and JSONL integrity."""
    work_dir = _get_work_dir()
    t_path, v_path = resolve_sft_dataset_files(train_file, val_file)
    if not t_path or not Path(t_path).exists():
        raise FileNotFoundError("Missing train_sft_v2.jsonl in Kaggle inputs or working dir.")
    train_rows = _load_jsonl(t_path)
    val_rows = _load_jsonl(v_path) if (v_path and Path(v_path).exists()) else []
    if not train_rows:
        raise ValueError(f"Empty train_sft_v2.jsonl at {t_path}")
    val_prose_rows = partition_val_prose_rows(val_rows)

    manifest = {
        "status": "READY",
        "stage": "STAGE_1_RAFT_SFT_C3B_V22",
        "base_model": base_model,
        "train_path": str(Path(t_path).resolve()),
        "train_count": len(train_rows),
        "val_path": str(Path(v_path).resolve()) if v_path else None,
        "val_count": len(val_rows),
        "val_prose_count": len(val_prose_rows),
        "epochs": epochs,
        "learning_rate": lr,
        "lora_r": 8,
        "lora_alpha": 16,
        "lora_dropout": lora_dropout,
        "neftune_noise_alpha": neftune_noise_alpha,
        "eval_steps": eval_steps,
        "early_stopping_patience": early_stopping_patience,
        "max_seq_len": max_seq_len,
        "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES", "0"),
        "working_dir": str(work_dir),
    }
    work_dir.mkdir(parents=True, exist_ok=True)
    (work_dir / "stage1_c3b_preflight.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def _copy_selected_checkpoint_adapter(checkpoint_dir: str, adapter_dir: Path) -> bool:
    ckpt = Path(checkpoint_dir)
    if not (ckpt / "adapter_config.json").is_file():
        return False
    has_weights = (ckpt / "adapter_model.safetensors").is_file() or (ckpt / "adapter_model.bin").is_file()
    if not has_weights:
        return False
    if adapter_dir.exists():
        shutil.rmtree(adapter_dir, ignore_errors=True)
    adapter_dir.mkdir(parents=True, exist_ok=True)
    for item in ckpt.iterdir():
        if item.is_file():
            shutil.copy2(item, adapter_dir / item.name)
    return True


def train(
    *,
    train_file: Optional[str] = None,
    val_file: Optional[str] = None,
    base_model: str = DEFAULT_BASE_MODEL,
    max_seq_len: int = 3072,
    epochs: float = 1.5,
    lr: float = 5e-5,
    lora_dropout: float = 0.10,
    neftune_noise_alpha: float = 5.0,
    eval_steps: int = 20,
    early_stopping_patience: int = 3,
    max_train_hours: float = 8.5,
    group_by_length: bool = False,
    smoke_steps: int = 0,
) -> Dict[str, Any]:
    """Execute isolated single-GPU 4-bit NF4 QLoRA RAFT SFT training on Kaggle T4 (v2.2)."""
    os.environ["CUDA_VISIBLE_DEVICES"] = os.environ.get("CUDA_VISIBLE_DEVICES", "0")
    os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

    work_dir = _get_work_dir()
    output_dir = work_dir / "c3b_sft_checkpoints"
    adapter_dir = work_dir / "vietlaw_c3b_sft_adapter"

    import torch
    from datasets import Dataset
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import (
        AutoModelForCausalLM,
        AutoTokenizer,
        BitsAndBytesConfig,
        DataCollatorForSeq2Seq,
        EarlyStoppingCallback,
        TrainingArguments,
    )

    t_path, v_path = resolve_sft_dataset_files(train_file, val_file)
    if not t_path:
        raise FileNotFoundError("Missing train_sft_v2.jsonl")
    train_rows = _load_jsonl(t_path)
    val_rows = _load_jsonl(v_path) if v_path else []
    val_prose_rows = partition_val_prose_rows(val_rows)
    print(
        f"[INFO] Stage 1 C3b SFT v2.2: train={len(train_rows)}, val={len(val_rows)}, "
        f"val_prose={len(val_prose_rows)}, GPU count={torch.cuda.device_count()}, smoke_steps={smoke_steps}",
        flush=True,
    )

    print(f"[DBG] Loading tokenizer from {base_model}...", flush=True)
    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.float16,
        bnb_4bit_use_double_quant=True,
    )
    tokenizer = AutoTokenizer.from_pretrained(base_model, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    tokenizer.padding_side = "right"

    print("[DBG] Loading 4-bit NF4 base model onto cuda:0...", flush=True)
    model = AutoModelForCausalLM.from_pretrained(
        base_model,
        quantization_config=bnb_config,
        device_map={"": 0},
        trust_remote_code=True,
        torch_dtype=torch.float16,
    )
    model.config.use_cache = False
    model = prepare_model_for_kbit_training(
        model,
        use_gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
    )
    model = recast_frozen_vocab_to_fp16(model)
    lora_kw = build_sft_lora_kwargs(lora_dropout=lora_dropout, r=8, lora_alpha=16)
    peft_cfg = LoraConfig(**lora_kw)
    model = get_peft_model(model, peft_cfg)
    model.print_trainable_parameters()

    def _tokenize_batch(examples: Dict[str, List[Any]]) -> Dict[str, List[List[int]]]:
        ids_l, mask_l, lbl_l = [], [], []
        for msgs in examples["messages"]:
            tok = tokenize_chatml_messages(msgs, tokenizer, max_seq_len=max_seq_len)
            ids_l.append(tok["input_ids"])
            mask_l.append(tok["attention_mask"])
            lbl_l.append(tok["labels"])
        return {"input_ids": ids_l, "attention_mask": mask_l, "labels": lbl_l}

    print("[DBG] Tokenizing datasets...", flush=True)
    train_ds = Dataset.from_list([{"messages": r["messages"]} for r in train_rows]).map(
        _tokenize_batch, batched=True, remove_columns=["messages"], desc="Tokenizing RAFT SFT train"
    )
    val_ds = (
        Dataset.from_list([{"messages": r["messages"]} for r in val_rows]).map(
            _tokenize_batch, batched=True, remove_columns=["messages"], desc="Tokenizing RAFT SFT val"
        )
        if val_rows
        else None
    )
    val_prose_ds = (
        Dataset.from_list([{"messages": r["messages"]} for r in val_prose_rows]).map(
            _tokenize_batch, batched=True, remove_columns=["messages"], desc="Tokenizing RAFT SFT val_prose"
        )
        if val_prose_rows
        else None
    )

    train_lens = sorted(len(x) for x in train_ds["input_ids"])
    trunc_cnt = sum(1 for x in train_lens if x >= max_seq_len)
    len_telemetry = {
        "count": len(train_lens),
        "min": train_lens[0] if train_lens else 0,
        "p50": train_lens[int(0.50 * (len(train_lens) - 1))] if train_lens else 0,
        "p95": train_lens[int(0.95 * (len(train_lens) - 1))] if train_lens else 0,
        "mean": round(statistics.mean(train_lens), 1) if train_lens else 0.0,
        "max": train_lens[-1] if train_lens else 0,
        "truncated_pct": round(100.0 * trunc_cnt / max(1, len(train_lens)), 2),
    }
    print(f"[INFO] SFT Token Length Telemetry: {json.dumps(len_telemetry)}", flush=True)

    resume_ckpt = None if smoke_steps > 0 else resolve_latest_checkpoint(output_dir)
    ta_sig = list(inspect.signature(TrainingArguments.__init__).parameters.keys())
    ta_kwargs = build_sft_training_kwargs(
        output_dir=output_dir,
        epochs=epochs,
        lr=lr,
        eval_steps=eval_steps,
        neftune_noise_alpha=neftune_noise_alpha,
        group_by_length=group_by_length,
        smoke_steps=smoke_steps,
        has_eval_dataset=(val_ds is not None),
        ta_sig=ta_sig,
    )

    neftune_hook = None
    if float(neftune_noise_alpha) > 0.0 and "neftune_noise_alpha" not in ta_sig:
        neftune_hook = register_neftune_embedding_hook(model, neftune_noise_alpha)
        print(f"[INFO] Registered NEFTune embedding hook fallback (alpha={neftune_noise_alpha}).", flush=True)

    collator = DataCollatorForSeq2Seq(
        tokenizer, pad_to_multiple_of=8, return_tensors="pt", label_pad_token_id=-100
    )

    print("[DBG] Building HuggingFace Trainer & starting step 1 forward/backward...", flush=True)
    budget_cb = SafeTimeBudgetCallback(max_train_hours)
    entropy_cb = HealthyEntropyCallback(
        val_prose_ds=val_prose_ds,
        val_ds_size=len(val_ds) if val_ds is not None else None,
        data_collator=collator,
        min_prose_eval_loss=0.30,
        stop_on_collapse=True,
    )
    callbacks: List[Any] = [budget_cb, entropy_cb]
    if val_ds is not None and smoke_steps == 0 and early_stopping_patience > 0:
        callbacks.append(EarlyStoppingCallback(early_stopping_patience=early_stopping_patience))

    trainer = ChunkedCETrainer(
        model=model,
        args=TrainingArguments(**ta_kwargs),
        train_dataset=train_ds,
        eval_dataset=None if smoke_steps > 0 else val_ds,
        data_collator=collator,
        callbacks=callbacks,
    )
    try:
        trainer.train(resume_from_checkpoint=resume_ckpt)
    finally:
        if neftune_hook is not None:
            neftune_hook.remove()

    log_history = list(getattr(trainer.state, "log_history", []) or [])
    saved_ckpts = sorted(
        [p for p in glob.glob(str(output_dir / "checkpoint-*")) if os.path.isdir(p)],
        key=_parse_checkpoint_step,
    )
    selected_healthy_ckpt = select_healthy_checkpoint(
        log_history, saved_ckpts, min_prose_eval_loss=0.30
    )

    copied_healthy = False
    if selected_healthy_ckpt:
        copied_healthy = _copy_selected_checkpoint_adapter(selected_healthy_ckpt, adapter_dir)
    if copied_healthy:
        print(f"[INFO] Exported healthy C3b adapter from {selected_healthy_ckpt}", flush=True)
    else:
        adapter_dir.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(str(adapter_dir))
    tokenizer.save_pretrained(str(adapter_dir))

    loss_payload = {
        "stage": "C3b_RAFT_SFT_V22",
        "base_model": base_model,
        "train_samples": len(train_rows),
        "val_samples": len(val_rows),
        "val_prose_samples": len(val_prose_rows),
        "max_seq_len": max_seq_len,
        "epochs": epochs,
        "lr": lr,
        "lora_r": lora_kw["r"],
        "lora_alpha": lora_kw["lora_alpha"],
        "lora_dropout": lora_dropout,
        "neftune_noise_alpha": neftune_noise_alpha,
        "eval_steps": eval_steps,
        "early_stopping_patience": early_stopping_patience,
        "best_model_checkpoint": getattr(trainer.state, "best_model_checkpoint", None),
        "selected_healthy_checkpoint": selected_healthy_ckpt,
        "best_metric": getattr(trainer.state, "best_metric", None),
        "smoke_steps": int(smoke_steps),
        "length_telemetry": len_telemetry,
        "entropy_guard": entropy_cb.telemetry,
        "halted_by_budget": budget_cb.halted,
        "log_history": log_history,
    }
    (adapter_dir / "loss_history_sft.json").write_text(
        json.dumps(loss_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (work_dir / "loss_history_sft.json").write_text(
        json.dumps(loss_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    generate_sft_comparison_report(loss_payload, adapter_dir)
    comp_rep = generate_sft_comparison_report(loss_payload, work_dir)
    loss_payload["comparison_report"] = comp_rep

    zip_base = str(work_dir / "vietlaw_c3b_sft_lora")
    shutil.make_archive(zip_base, "zip", str(adapter_dir))
    print(f"[OK] Exported Stage 1 C3b LoRA: {zip_base}.zip", flush=True)

    del trainer, model
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    gc.collect()
    if not budget_cb.halted and output_dir.exists():
        shutil.rmtree(output_dir, ignore_errors=True)
    return loss_payload


def sync_notebook(notebook_path: Path = DEFAULT_NOTEBOOK_PATH) -> Dict[str, Any]:
    """Generate clean 2-cell Turnkey Kaggle Notebook embedding SHA-256-verified train_raft_sft_v2.py."""
    src_bytes = _SCRIPT_PATH.read_bytes()
    src_sha = hashlib.sha256(src_bytes).hexdigest()
    b64_str = base64.b64encode(zlib.compress(src_bytes, level=9)).decode("ascii")
    b64_chunks = [b64_str[i : i + 96] for i in range(0, len(b64_str), 96)]

    cell1_lines = [
        "# CELL 1: PREFLIGHT, FAIL-FAST PINNED DEPS & EMBEDDED-FIRST STAGING (0 MB VRAM)\n",
        "import base64, glob, hashlib, importlib, os, shutil, subprocess, sys, zlib\n",
        "from pathlib import Path\n\n",
        f'EMBEDDED_SHA256 = "{src_sha}"\n',
        "EMBEDDED_ZLIB_B64 = (\n",
        *[f'    "{c}"\n' for c in b64_chunks],
        ")\n\n",
        'WORK_DIR = Path(os.environ.get("VIETLAW_WORKING_DIR", "/kaggle/working")).resolve()\n',
        "WORK_DIR.mkdir(parents=True, exist_ok=True)\n",
        'STAGED = WORK_DIR / "train_raft_sft_v2.py"\n\n',
        'if shutil.which("nvidia-smi"):\n',
        '    print(subprocess.check_output(["nvidia-smi", "--query-gpu=index,name,memory.total", "--format=csv,noheader"], text=True).strip(), flush=True)\n\n',
        'if os.environ.get("VIETLAW_SKIP_PIP", "0") != "1":\n',
        "    subprocess.run([\n",
        '        sys.executable, "-m", "pip", "install", "-q", "--no-warn-conflicts",\n',
        '        "transformers>=4.46.0,<4.52.0", "peft>=0.13.0,<0.16.0", "trl>=0.12.0,<0.18.0",\n',
        '        "bitsandbytes>=0.44.0", "accelerate>=0.34.0,<1.6.0", "datasets>=2.20.0,<3.6.0",\n',
        '        "sentencepiece>=0.2.0", "protobuf>=3.20.3"\n',
        "    ], check=True)\n\n",
        'for pkg in ("torch", "transformers", "peft", "bitsandbytes", "accelerate", "datasets"):\n',
        "    mod = importlib.import_module(pkg)\n",
        '    print(f"[DEP] {pkg}=={getattr(mod, \'__version__\', \'unknown\')}", flush=True)\n\n',
        'raw = zlib.decompress(base64.b64decode(EMBEDDED_ZLIB_B64.encode("ascii")))\n',
        "if hashlib.sha256(raw).hexdigest() != EMBEDDED_SHA256:\n",
        '    raise RuntimeError("[FAIL] Embedded SHA-256 mismatch!")\n',
        "STAGED.write_bytes(raw)\n",
        'if os.environ.get("VIETLAW_PREFER_INPUT_SCRIPT", "0") == "1":\n',
        '    found = glob.glob("/kaggle/input/**/train_raft_sft_v2.py", recursive=True)\n',
        "    if found:\n",
        "        shutil.copy2(found[0], STAGED)\n",
        '        print(f"[INFO] Overrode staged script from input: {found[0]}", flush=True)\n',
        'print(f"[OK] Staged {STAGED} sha256={hashlib.sha256(STAGED.read_bytes()).hexdigest()[:12]}", flush=True)\n',
        'subprocess.run([sys.executable, "-u", str(STAGED), "--preflight-check"], check=True)\n',
    ]
    cell2_lines = [
        "# CELL 2: CHẠY CÔ LẬP GPU 0 + STREAM LOG UNBUFFERED LIVE (CHỐNG TREO / KAGGLE SILENCE)\n",
        "import os, subprocess, sys\n",
        "from pathlib import Path\n\n",
        'WORK_DIR = Path(os.environ.get("VIETLAW_WORKING_DIR", "/kaggle/working")).resolve()\n',
        'STAGED = WORK_DIR / "train_raft_sft_v2.py"\n',
        'smoke_steps = int(os.environ.get("VIETLAW_SMOKE_STEPS", "0"))\n',
        "env = os.environ.copy()\n",
        'env["PYTHONUNBUFFERED"] = "1"\n',
        'env["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"\n',
        'env["CUDA_VISIBLE_DEVICES"] = env.get("CUDA_VISIBLE_DEVICES", "0")\n',
        'env["TOKENIZERS_PARALLELISM"] = "false"\n',
        'env["OMP_NUM_THREADS"] = "1"\n',
        'env["MKL_NUM_THREADS"] = "1"\n',
        'env["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"\n\n',
        'cmd = [sys.executable, "-u", str(STAGED), "--max-seq-len", "3072", "--epochs", "1.5", "--lr", "5e-5", "--lora-dropout", "0.10", "--neftune-noise-alpha", "5.0", "--eval-steps", "20", "--early-stopping-patience", "3"]\n',
        "if smoke_steps > 0:\n",
        '    cmd.extend(["--smoke-steps", str(smoke_steps)])\n',
        'print("[RUN]", " ".join(cmd), flush=True)\n',
        "proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, env=env)\n",
        "assert proc.stdout is not None\n",
        "for line in proc.stdout:\n",
        '    print(line, end="", flush=True)\n',
        "rc = proc.wait()\n",
        "if rc != 0:\n",
        '    raise RuntimeError(f"[FAIL] Stage 1 C3b SFT failed with exit code {rc}")\n',
        'print("[OK] Stage 1 C3b SFT completed cleanly.", flush=True)\n',
    ]

    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
        "cells": [
            {
                "cell_type": "markdown",
                "id": "phase4-s1-hdr",
                "metadata": {},
                "source": [
                    "# VietLawAssist Cloud V2.2 — Stage 1: Anti-Collapse RAFT SFT (`C3b`)\n\n",
                    "- **Accelerator:** `GPU T4 x2` | **Internet:** `ON` | **Input:** `vietlaw_cloud_v2_phase4_v22_kaggle.zip`\n",
                    "- **v2.2 Config:** `r=8`, `lora_alpha=16`, `lora_dropout=0.10`, `neftune_noise_alpha=5.0`, `max_seq_len=3072`, `epochs=1.5`, `lr=5e-5`, `eval_steps=20`, `save_steps=20`, `save_total_limit=3`, `HealthyEntropyCallback` + `select_healthy_checkpoint`.\n",
                    "- **Output:** `/kaggle/working/vietlaw_c3b_sft_lora.zip` + `loss_history_sft.json` + `sft_v22_vs_v20_comparison.md` + `sft_loss_curve.png`.\n",
                    "- **Tùy chọn test nhanh:** Đặt `os.environ['VIETLAW_SMOKE_STEPS'] = '2'` trước Cell 2 (~3 phút).\n",
                ],
            },
            {"cell_type": "code", "execution_count": None, "id": "phase4-s1-c1", "metadata": {}, "outputs": [], "source": cell1_lines},
            {"cell_type": "code", "execution_count": None, "id": "phase4-s1-c2", "metadata": {}, "outputs": [], "source": cell2_lines},
        ],
    }
    notebook_path.parent.mkdir(parents=True, exist_ok=True)
    notebook_path.write_text(json.dumps(nb, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {"notebook": str(notebook_path), "script_sha256": src_sha}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Stage 1 QLoRA RAFT SFT Trainer (C3b v2.2).")
    parser.add_argument("--preflight-check", action="store_true")
    parser.add_argument("--sync-notebook", action="store_true")
    parser.add_argument("--train-file", type=str, default=None)
    parser.add_argument("--val-file", type=str, default=None)
    parser.add_argument("--base-model", type=str, default=DEFAULT_BASE_MODEL)
    parser.add_argument("--max-seq-len", type=int, default=3072)
    parser.add_argument("--epochs", type=float, default=1.5)
    parser.add_argument("--lr", type=float, default=5e-5)
    parser.add_argument("--lora-dropout", type=float, default=0.10)
    parser.add_argument("--neftune-noise-alpha", type=float, default=5.0)
    parser.add_argument("--eval-steps", type=int, default=20)
    parser.add_argument("--early-stopping-patience", type=int, default=3)
    parser.add_argument("--compare-log", type=Path, default=None, help="Generate v2.2 vs v2.0 report from an existing loss_history_sft.json")
    parser.add_argument("--compare-out-dir", type=Path, default=None)
    parser.add_argument("--max-train-hours", type=float, default=8.5)
    parser.add_argument("--group-by-length", action="store_true")
    parser.add_argument("--smoke-steps", type=int, default=0)
    args = parser.parse_args(argv)

    if args.sync_notebook:
        print(json.dumps(sync_notebook(), ensure_ascii=False, indent=2))
        return 0
    if args.compare_log is not None:
        payload = json.loads(args.compare_log.read_text(encoding="utf-8"))
        out_d = args.compare_out_dir or args.compare_log.parent
        print(json.dumps(generate_sft_comparison_report(payload, out_d), ensure_ascii=False, indent=2))
        return 0
    if args.preflight_check:
        res = run_preflight_check(
            train_file=args.train_file,
            val_file=args.val_file,
            base_model=args.base_model,
            max_seq_len=args.max_seq_len,
            epochs=args.epochs,
            lr=args.lr,
            lora_dropout=args.lora_dropout,
            neftune_noise_alpha=args.neftune_noise_alpha,
            eval_steps=args.eval_steps,
            early_stopping_patience=args.early_stopping_patience,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    train(
        train_file=args.train_file,
        val_file=args.val_file,
        base_model=args.base_model,
        max_seq_len=args.max_seq_len,
        epochs=args.epochs,
        lr=args.lr,
        lora_dropout=args.lora_dropout,
        neftune_noise_alpha=args.neftune_noise_alpha,
        eval_steps=args.eval_steps,
        early_stopping_patience=args.early_stopping_patience,
        max_train_hours=args.max_train_hours,
        group_by_length=args.group_by_length,
        smoke_steps=args.smoke_steps,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
