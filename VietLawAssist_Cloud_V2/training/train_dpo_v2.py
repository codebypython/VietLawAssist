"""Kaggle T4x2 ($0) Isolated QLoRA DPO Trainer (Stage 2: C3b -> C4).

MLOps Cloud Discipline (AGENTS.md 2.4):
- Isolates GPU 0 via CUDA_VISIBLE_DEVICES=0 before any torch import.
- Uses Dual-Adapter PEFT (trainable 'policy' + frozen 'reference' both initialized from C3b) with
  ref_model=None when supported by TRL DPOConfig so C3b stays the true reference policy in 15GB VRAM.
- Self-healing glob.glob + Zip-Slip-safe discovery for DPO JSONL & Stage 1 C3b adapter.
- 20GB disk quota hygiene + 152K vocab eval OOM protection + unbuffered live heartbeat telemetry.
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
from pathlib import Path
import re
import shutil
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple
import zipfile
import zlib

DEFAULT_BASE_MODEL = os.environ.get("VIETLAW_BASE_MODEL", "Qwen/Qwen2.5-7B-Instruct")
_SCRIPT_PATH = Path(__file__).resolve()
DEFAULT_NOTEBOOK_PATH = _SCRIPT_PATH.parent / "notebooks" / "02_phase4_stage2_dpo_c4.ipynb"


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


def resolve_dpo_dataset_files(
    train_override: Optional[str] = None,
    val_override: Optional[str] = None,
    *,
    search_roots: Optional[Sequence[str]] = None,
    extract_dir: Optional[Path] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """Locate train_dpo_v2.jsonl & val_dpo_v2.jsonl, prioritizing vietlaw_v22_on_policy_dpo.zip and artifacts_v22."""
    resolved_train = train_override if (train_override and Path(train_override).is_file()) else None
    resolved_val = val_override if (val_override and Path(val_override).is_file()) else None
    roots = list(search_roots) if search_roots is not None else _default_search_roots(prefer_working=True)
    ext_dir = extract_dir or (_get_work_dir() / "extracted_phase4_data")

    def _scan(fname: str) -> Optional[str]:
        for root in roots:
            if not os.path.exists(root):
                continue
            hits = sorted(glob.glob(os.path.join(root, "**", fname), recursive=True))
            if hits:
                return hits[0]
        return None

    # 1. Prioritize Stage 1b On-Policy DPO zip whenever present (unless explicit file overrides supplied)
    if not resolved_train:
        onpol_zips: List[str] = []
        for root in roots:
            if not os.path.exists(root):
                continue
            onpol_zips.extend(glob.glob(os.path.join(root, "**", "vietlaw_v22_on_policy_dpo.zip"), recursive=True))
        for zp in sorted(dict.fromkeys(onpol_zips)):
            try:
                onpol_ext = ext_dir / "on_policy_dpo"
                with zipfile.ZipFile(zp, "r") as zf:
                    if "train_dpo_v2.jsonl" not in {Path(m).name for m in zf.namelist()}:
                        continue
                    _safe_extract_zip(zf, onpol_ext)
                hits_t = sorted(glob.glob(str(onpol_ext / "**" / "train_dpo_v2.jsonl"), recursive=True))
                hits_v = sorted(glob.glob(str(onpol_ext / "**" / "val_dpo_v2.jsonl"), recursive=True))
                if hits_t:
                    resolved_train = hits_t[0]
                    if not resolved_val and hits_v:
                        resolved_val = hits_v[0]
                    break
            except Exception:
                continue

    if not resolved_train:
        resolved_train = _scan("train_dpo_v2.jsonl")
    if not resolved_val:
        resolved_val = _scan("val_dpo_v2.jsonl")

    if not resolved_train:
        all_zips: List[str] = []
        for root in roots:
            if not os.path.exists(root):
                continue
            all_zips.extend(glob.glob(os.path.join(root, "**", "*.zip"), recursive=True))
        all_zips = sorted(
            dict.fromkeys(all_zips),
            key=lambda p: (
                0 if "vietlaw_v22_on_policy_dpo.zip" in p.lower() else 1,
                0 if "on_policy" in p.lower() else 1,
                0 if "v22" in p.lower() else 1,
                p,
            ),
        )
        for zp in all_zips:
            try:
                with zipfile.ZipFile(zp, "r") as zf:
                    if "train_dpo_v2.jsonl" not in {Path(m).name for m in zf.namelist()}:
                        continue
                    _safe_extract_zip(zf, ext_dir)
                hits_t = sorted(glob.glob(str(ext_dir / "**" / "train_dpo_v2.jsonl"), recursive=True))
                if hits_t:
                    resolved_train = hits_t[0]
                if not resolved_val:
                    hits_v = sorted(glob.glob(str(ext_dir / "**" / "val_dpo_v2.jsonl"), recursive=True))
                    if hits_v:
                        resolved_val = hits_v[0]
                if resolved_train:
                    break
            except Exception:
                continue

    return resolved_train, resolved_val


def resolve_stage1_adapter(
    adapter_override: Optional[str] = None,
    *,
    search_roots: Optional[Sequence[str]] = None,
    extract_dir: Optional[Path] = None,
) -> Optional[str]:
    """Locate Stage 1 C3b LoRA adapter directory (or extract from .zip)."""
    if adapter_override and Path(adapter_override).is_dir() and (Path(adapter_override) / "adapter_config.json").is_file():
        return str(Path(adapter_override).resolve())

    roots = list(search_roots) if search_roots is not None else _default_search_roots(prefer_working=True)
    ext_dir = extract_dir or (_get_work_dir() / "extracted_c3b_adapter")

    for root in roots:
        if not os.path.exists(root):
            continue
        hits = sorted(glob.glob(os.path.join(root, "**", "adapter_config.json"), recursive=True))
        hits = [h for h in hits if "checkpoint-" not in h]
        if hits:
            hits.sort(key=lambda h: (0 if "c3b" in h.lower() else (2 if "vietlaw_c4" in Path(h).parent.name.lower() else 1), h))
            return str(Path(hits[0]).parent)

    for root in roots:
        if not os.path.exists(root):
            continue
        zips = sorted(glob.glob(os.path.join(root, "**", "*c3b*lora*.zip"), recursive=True))
        if not zips:
            zips = sorted(glob.glob(os.path.join(root, "**", "*lora*.zip"), recursive=True))
        for zp in zips:
            try:
                with zipfile.ZipFile(zp, "r") as zf:
                    if not any(Path(n).name == "adapter_config.json" for n in zf.namelist()):
                        continue
                    _safe_extract_zip(zf, ext_dir)
                hits = sorted(glob.glob(str(ext_dir / "**" / "adapter_config.json"), recursive=True))
                if hits:
                    return str(Path(hits[0]).parent)
            except Exception:
                continue
    return None


def _load_jsonl(path: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                rows.append(json.loads(line))
    return rows


_DPO_PREFIX_RE = re.compile(r"\[DPO\]\s*", re.IGNORECASE)
_RAG_CTX_MARKERS = (
    "\n\n[CĂN CỨ PHÁP LÝ & GIÁO TRÌNH TRUY XUẤT]",
    "\n\n### Ngữ cảnh Pháp lý Đính kèm (RAG Context):",
    "\n\n### Ngữ cảnh Pháp lý",
)


def _extract_msg_text(field: Any) -> str:
    if isinstance(field, str):
        return field
    if isinstance(field, list):
        return "\n".join(str(m.get("content", "")) for m in field if isinstance(m, dict))
    return str(field or "")


def _split_think_balance(text: str) -> Tuple[bool, bool]:
    raw = text or ""
    o = raw.count("<think>")
    c = raw.count("</think>")
    if o == 0 and c == 0:
        return False, True
    if o == 1 and c == 1 and raw.index("<think>") < raw.index("</think>"):
        return True, True
    return True, False


def _measure_reply_len(text: str, tokenizer: Any = None) -> int:
    if tokenizer is not None:
        return _encode_prompt_len(text, tokenizer)
    return len(text.strip())


def validate_dpo_rows_clean(
    rows: Sequence[Dict[str, Any]],
    *,
    split_name: str = "dpo",
    enforce_v22: bool = True,
    max_length_ratio: float = 1.30,
    min_length_ratio: float = 0.75,
    tokenizer: Any = None,
) -> Dict[str, Any]:
    """Fail-fast guard rejecting '[DPO] ', identical pairs, and v2.2 <think> asymmetry or length ratio violations."""
    if not rows:
        raise ValueError(f"Empty {split_name} dataset.")
    bad_prefix_ids: List[str] = []
    bad_pair_ids: List[str] = []
    bad_think_ids: List[str] = []
    bad_ratio_ids: List[str] = []

    for idx, row in enumerate(rows):
        rid = str(row.get("id", f"{split_name}_{idx}"))
        p_txt = _extract_msg_text(row.get("prompt"))
        c_txt = _extract_msg_text(row.get("chosen"))
        r_txt = _extract_msg_text(row.get("rejected"))
        if _DPO_PREFIX_RE.search(p_txt) or _DPO_PREFIX_RE.search(c_txt) or _DPO_PREFIX_RE.search(r_txt):
            bad_prefix_ids.append(rid)
        if not c_txt.strip() or not r_txt.strip() or c_txt.strip() == r_txt.strip():
            bad_pair_ids.append(rid)
            continue

        if enforce_v22:
            c_has_think, c_bal = _split_think_balance(c_txt)
            r_has_think, r_bal = _split_think_balance(r_txt)
            if not c_bal or not r_bal or c_has_think != r_has_think:
                bad_think_ids.append(rid)
            c_len = _measure_reply_len(c_txt, tokenizer)
            r_len = _measure_reply_len(r_txt, tokenizer)
            ratio = r_len / max(1, c_len)
            if ratio < float(min_length_ratio) or ratio > float(max_length_ratio):
                bad_ratio_ids.append(f"{rid} (ratio={ratio:.3f})")

    if bad_prefix_ids:
        raise ValueError(
            f"[{split_name}] Blocked training: forbidden '[DPO]' prefix found in {len(bad_prefix_ids)} rows: {bad_prefix_ids[:10]}"
        )
    if bad_pair_ids:
        raise ValueError(
            f"[{split_name}] Blocked training: empty or identical chosen/rejected in {len(bad_pair_ids)} rows: {bad_pair_ids[:10]}"
        )
    if bad_think_ids:
        raise ValueError(
            f"[{split_name}] Blocked training (v2.2 Gate 7): <think> asymmetry or unbalanced tags in {len(bad_think_ids)} rows: {bad_think_ids[:10]}"
        )
    if bad_ratio_ids:
        raise ValueError(
            f"[{split_name}] Blocked training (v2.2 Gate 7): rejected/chosen length ratio outside [{min_length_ratio}, {max_length_ratio}] in {len(bad_ratio_ids)} rows: {bad_ratio_ids[:10]}"
        )
    return {
        "checked": len(rows),
        "dpo_prefix_clean": True,
        "pairs_valid": True,
        "enforce_v22": enforce_v22,
        "think_symmetry_valid": True,
        "length_ratio_valid": True,
    }


def _encode_prompt_len(text: str, tokenizer: Any) -> int:
    try:
        return len(tokenizer.encode(text, add_special_tokens=False))
    except TypeError:
        return len(tokenizer.encode(text))


def _render_dpo_prompt_str(prompt_msgs: Sequence[Dict[str, str]], tokenizer: Any = None) -> str:
    if tokenizer is not None and hasattr(tokenizer, "apply_chat_template"):
        try:
            rendered = tokenizer.apply_chat_template(
                list(prompt_msgs), tokenize=False, add_generation_prompt=True
            )
            if isinstance(rendered, str) and rendered:
                return rendered
        except Exception:
            pass
    parts = [
        f"<|im_start|>{m.get('role', 'user')}\n{m.get('content', '')}<|im_end|>\n"
        for m in prompt_msgs
    ]
    parts.append("<|im_start|>assistant\n")
    return "".join(parts)


def _binary_shrink_prefix(
    prefix_source: str,
    build_text_fn: Any,
    tokenizer: Any,
    max_tokens: int,
) -> str:
    """Find largest word/line-aligned prefix of `prefix_source` fitting within `max_tokens`."""
    lo, hi = 0, len(prefix_source)
    best = ""
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = prefix_source[:mid]
        if 0 < mid < len(prefix_source):
            ws = cand.rfind(" ")
            nl = cand.rfind("\n")
            snap = max(ws, nl)
            if snap >= int(mid * 0.65):
                cand = cand[:snap]
        full_txt = build_text_fn(cand.rstrip())
        if _encode_prompt_len(full_txt, tokenizer) <= max_tokens:
            best = cand.rstrip()
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def trim_dpo_prompt_messages(
    prompt_msgs: Sequence[Dict[str, str]],
    tokenizer: Any,
    max_prompt_length: int = 2048,
) -> Tuple[List[Dict[str, str]], bool]:
    """Middle-trim RAG context inside system prompt while preserving 100% of tail `user` question and SYMBOLIC_ANCHOR."""
    msgs = [{"role": str(m.get("role", "user")), "content": str(m.get("content", ""))} for m in prompt_msgs]
    if _encode_prompt_len(_render_dpo_prompt_str(msgs, tokenizer), tokenizer) <= max_prompt_length:
        return msgs, False

    sys_msg = next((m for m in msgs if m["role"] == "system"), None)
    user_indices = [i for i, m in enumerate(msgs) if m["role"] == "user"]
    last_user = msgs[user_indices[-1]] if user_indices else {"role": "user", "content": ""}
    history = [
        m for i, m in enumerate(msgs)
        if m["role"] != "system" and (not user_indices or i != user_indices[-1])
    ]

    # Step 1: Drop intermediate history turns oldest-first (in user+assistant pairs to keep valid alternation)
    while history:
        cand = ([sys_msg] if sys_msg else []) + history + [last_user]
        if _encode_prompt_len(_render_dpo_prompt_str(cand, tokenizer), tokenizer) <= max_prompt_length:
            return cand, True
        first = history.pop(0)
        if first["role"] == "user" and history and history[0]["role"] == "assistant":
            history.pop(0)

    if sys_msg is None:
        return [last_user], True

    sys_txt = sys_msg["content"]
    matched_marker = next((m for m in _RAG_CTX_MARKERS if m in sys_txt), None)
    if matched_marker is not None:
        head_sys, rag_body = sys_txt.split(matched_marker, 1)
        head_with_marker = f"{head_sys}{matched_marker}\n"
        if _encode_prompt_len(
            _render_dpo_prompt_str([{"role": "system", "content": head_with_marker}, last_user], tokenizer),
            tokenizer,
        ) <= max_prompt_length:
            kept_rag = _binary_shrink_prefix(
                rag_body.lstrip("\n"),
                lambda r: _render_dpo_prompt_str(
                    [{"role": "system", "content": (head_with_marker + r) if r else head_sys}, last_user],
                    tokenizer,
                ),
                tokenizer,
                max_prompt_length,
            )
            new_sys = (head_with_marker + kept_rag) if kept_rag else head_sys
            return [{"role": "system", "content": new_sys}, last_user], True
        base_head = head_sys
    else:
        base_head = sys_txt

    # Step 2: Preserve [SYMBOLIC_ANCHOR ...] if present while trimming verbose rubric lead
    anchor_idx = base_head.find("[SYMBOLIC_ANCHOR")
    if anchor_idx >= 0:
        rubric_lead = base_head[:anchor_idx]
        anchor_tail = base_head[anchor_idx:]
        if _encode_prompt_len(
            _render_dpo_prompt_str([{"role": "system", "content": anchor_tail}, last_user], tokenizer),
            tokenizer,
        ) <= max_prompt_length:
            kept_lead = _binary_shrink_prefix(
                rubric_lead,
                lambda r: _render_dpo_prompt_str(
                    [{"role": "system", "content": (r + "\n\n" + anchor_tail).strip()}, last_user],
                    tokenizer,
                ),
                tokenizer,
                max_prompt_length,
            )
            new_sys = (kept_lead + "\n\n" + anchor_tail).strip() if kept_lead else anchor_tail
            return [{"role": "system", "content": new_sys}, last_user], True

    # Step 3: Trim system prompt while preserving 100% of tail `user` question
    kept_sys = _binary_shrink_prefix(
        base_head,
        lambda s: _render_dpo_prompt_str([{"role": "system", "content": s}, last_user], tokenizer),
        tokenizer,
        max_prompt_length,
    )
    if not kept_sys.strip():
        return [last_user], True
    return [{"role": "system", "content": kept_sys}, last_user], True


def preprocess_dpo_rows(
    rows: Sequence[Dict[str, Any]],
    tokenizer: Any,
    max_prompt_length: int = 2048,
    *,
    enforce_v22: bool = True,
    max_length_ratio: float = 1.30,
    min_length_ratio: float = 0.75,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Validate DPO rows and middle-trim prompts so tail user questions stay 100% intact."""
    validate_dpo_rows_clean(
        rows,
        split_name="dpo",
        enforce_v22=enforce_v22,
        max_length_ratio=max_length_ratio,
        min_length_ratio=min_length_ratio,
        tokenizer=tokenizer,
    )
    processed: List[Dict[str, Any]] = []
    trimmed_count = 0
    before_max = 0
    after_max = 0
    user_preserved = 0

    for row in rows:
        p_msgs = row["prompt"]
        orig_len = _encode_prompt_len(_render_dpo_prompt_str(p_msgs, tokenizer), tokenizer)
        before_max = max(before_max, orig_len)
        new_p, was_trimmed = trim_dpo_prompt_messages(p_msgs, tokenizer, max_prompt_length=max_prompt_length)
        if was_trimmed:
            trimmed_count += 1
        new_len = _encode_prompt_len(_render_dpo_prompt_str(new_p, tokenizer), tokenizer)
        after_max = max(after_max, new_len)

        orig_user = ([m.get("content", "") for m in p_msgs if m.get("role") == "user"] or [""])[-1]
        new_user = ([m.get("content", "") for m in new_p if m.get("role") == "user"] or [""])[-1]
        if orig_user == new_user:
            user_preserved += 1

        processed.append({"prompt": new_p, "chosen": row["chosen"], "rejected": row["rejected"]})

    telemetry = {
        "total_rows": len(rows),
        "trimmed_count": trimmed_count,
        "max_prompt_tokens_before": before_max,
        "max_prompt_tokens_after": after_max,
        "user_question_preserved_pct": round(100.0 * user_preserved / max(1, len(rows)), 2),
        "max_prompt_length_limit": max_prompt_length,
    }
    return processed, telemetry


def run_preflight_check(
    *,
    train_file: Optional[str] = None,
    val_file: Optional[str] = None,
    init_adapter: Optional[str] = None,
    base_model: str = DEFAULT_BASE_MODEL,
    epochs: float = 1.0,
    lr: float = 5e-6,
    beta: float = 0.15,
    rpo_alpha: float = 0.15,
    eval_steps: int = 10,
    max_prompt_length: int = 2048,
    max_length: int = 3072,
    enforce_v22: bool = True,
) -> Dict[str, Any]:
    """Zero-VRAM preflight check for Stage 2 DPO v2.2."""
    work_dir = _get_work_dir()
    t_path, v_path = resolve_dpo_dataset_files(train_file, val_file)
    if not t_path or not Path(t_path).exists():
        raise FileNotFoundError("Missing train_dpo_v2.jsonl")
    c3b_dir = resolve_stage1_adapter(init_adapter)
    if not c3b_dir:
        raise FileNotFoundError("Missing Stage 1 C3b LoRA adapter (adapter_config.json or vietlaw_c3b_sft_lora.zip)")

    train_rows = _load_jsonl(t_path)
    val_rows = _load_jsonl(v_path) if (v_path and Path(v_path).exists()) else []
    train_clean = validate_dpo_rows_clean(train_rows, split_name="train_dpo", enforce_v22=enforce_v22)
    val_clean = validate_dpo_rows_clean(val_rows, split_name="val_dpo", enforce_v22=enforce_v22) if val_rows else {"checked": 0}
    manifest = {
        "status": "READY",
        "stage": "STAGE_2_DPO_C4_V22",
        "base_model": base_model,
        "init_adapter": c3b_dir,
        "train_path": str(Path(t_path).resolve()),
        "train_count": len(train_rows),
        "val_path": str(Path(v_path).resolve()) if v_path else None,
        "val_count": len(val_rows),
        "epochs": epochs,
        "learning_rate": lr,
        "beta": beta,
        "rpo_alpha": rpo_alpha,
        "eval_steps": eval_steps,
        "max_prompt_length": max_prompt_length,
        "max_length": max_length,
        "output_archive": "vietlaw_c4_lora_7b.zip",
        "train_clean": train_clean,
        "val_clean": val_clean,
        "ref_model": None,
        "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES", "0"),
    }
    work_dir.mkdir(parents=True, exist_ok=True)
    (work_dir / "stage2_c4_preflight.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def resolve_latest_dpo_checkpoint(output_dir: Path) -> Optional[str]:
    """Find highest-step checkpoint-* directory inside DPO output_dir."""
    if not output_dir.exists():
        return None
    ckpts = [
        p
        for p in glob.glob(str(output_dir / "checkpoint-*"))
        if os.path.isdir(p) and os.path.exists(os.path.join(p, "trainer_state.json"))
    ]
    if not ckpts:
        return None
    ckpts.sort(
        key=lambda p: int(os.path.basename(p).split("-")[-1]) if os.path.basename(p).split("-")[-1].isdigit() else -1
    )
    return ckpts[-1]


def _save_flat_trained_adapter(
    model: Any,
    adapter_dir: Path,
    adapter_name: str = "policy",
    best_checkpoint: Optional[str] = None,
) -> None:
    """Save only the best trained LoRA adapter and flatten PEFT subfolder so adapter_config.json is at root."""
    adapter_dir.mkdir(parents=True, exist_ok=True)
    if best_checkpoint:
        ckpt_path = Path(best_checkpoint)
        for cand in (ckpt_path / adapter_name, ckpt_path):
            has_cfg = (cand / "adapter_config.json").is_file()
            has_weights = (cand / "adapter_model.safetensors").is_file() or (cand / "adapter_model.bin").is_file()
            if has_cfg and has_weights:
                for item in cand.iterdir():
                    if item.is_file():
                        shutil.copy2(item, adapter_dir / item.name)
                ref_sub = adapter_dir / "reference"
                if ref_sub.is_dir():
                    shutil.rmtree(ref_sub, ignore_errors=True)
                print(f"[INFO] Exported best checkpoint adapter from {cand}", flush=True)
                return

    try:
        model.save_pretrained(str(adapter_dir), selected_adapters=[adapter_name])
    except TypeError:
        model.save_pretrained(str(adapter_dir))

    sub_dir = adapter_dir / adapter_name
    if sub_dir.is_dir():
        for item in list(sub_dir.iterdir()):
            dst = adapter_dir / item.name
            if dst.exists():
                if dst.is_dir():
                    shutil.rmtree(dst, ignore_errors=True)
                else:
                    dst.unlink()
            shutil.move(str(item), str(dst))
        shutil.rmtree(sub_dir, ignore_errors=True)

    ref_sub = adapter_dir / "reference"
    if ref_sub.is_dir():
        shutil.rmtree(ref_sub, ignore_errors=True)


def _vram_stats() -> Tuple[float, float]:
    import torch

    if not torch.cuda.is_available():
        return 0.0, 0.0
    return (
        torch.cuda.memory_allocated(0) / (1024 ** 3),
        torch.cuda.max_memory_allocated(0) / (1024 ** 3),
    )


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
            f"[TRAIN_BEGIN] stage=C4_DPO max_steps={state.max_steps}, epochs={args.num_train_epochs}, "
            f"batch={args.per_device_train_batch_size}x{args.gradient_accumulation_steps}, "
            f"logging_steps={args.logging_steps}, save_steps={args.save_steps}",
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


def _chunked_sequence_logps_and_stats(
    model: Any,
    input_ids: Any,
    attention_mask: Any,
    labels: Any,
    *,
    chunk_size: int = 256,
    average_log_prob: bool = False,
    label_pad_token_id: int = -100,
) -> Tuple[Any, Any, Any, Any]:
    """Compute sequence logps, sum of valid token logits, valid token count, and token NLL via chunked lm_head."""
    import torch
    import torch.nn.functional as F

    unwrapped = model.module if hasattr(model, "module") else model
    causal_lm = unwrapped.get_base_model() if hasattr(unwrapped, "get_base_model") else unwrapped
    if hasattr(causal_lm, "model") and hasattr(causal_lm, "lm_head"):
        out = causal_lm.model(input_ids=input_ids, attention_mask=attention_mask, use_cache=False)
        hidden = out[0]
        shift_hidden = hidden[..., :-1, :]
        shift_labels = labels[..., 1:].to(hidden.device)
        loss_mask = shift_labels != label_pad_token_id
        safe_labels = shift_labels.masked_fill(~loss_mask, 0)

        lm_head = causal_lm.lm_head
        lm_weight = getattr(lm_head, "weight", None)
        lm_dtype = (
            lm_weight.dtype
            if (lm_weight is not None and torch.is_floating_point(lm_weight))
            else None
        )

        def _chunk_fn(h_c: Any, y_c: Any, m_c: Any) -> Tuple[Any, Any]:
            h_in = h_c.to(lm_dtype) if (lm_dtype is not None and h_c.dtype != lm_dtype) else h_c
            logits_c = lm_head(h_in).float()
            log_probs_c = F.log_softmax(logits_c, dim=-1)
            tok_logp_c = torch.gather(log_probs_c, dim=-1, index=y_c.unsqueeze(-1)).squeeze(-1)
            m_float = m_c.float()
            row_logp_c = (tok_logp_c * m_float).sum(dim=-1)
            mean_logit_sum_c = (logits_c.mean(dim=-1) * m_float).sum()
            return row_logp_c, mean_logit_sum_c

        seq_len = int(shift_labels.shape[1])
        step = max(1, int(chunk_size))
        sum_logps: Any = None
        total_mean_logit_sum: Any = None
        use_ckpt = torch.is_grad_enabled()
        for start in range(0, seq_len, step):
            end = min(seq_len, start + step)
            h_c = shift_hidden[:, start:end, :]
            y_c = safe_labels[:, start:end]
            m_c = loss_mask[:, start:end]
            if use_ckpt:
                row_lp_c, m_sum_c = torch.utils.checkpoint.checkpoint(
                    _chunk_fn, h_c, y_c, m_c, use_reentrant=False
                )
            else:
                row_lp_c, m_sum_c = _chunk_fn(h_c, y_c, m_c)
            sum_logps = row_lp_c if sum_logps is None else (sum_logps + row_lp_c)
            total_mean_logit_sum = m_sum_c if total_mean_logit_sum is None else (total_mean_logit_sum + m_sum_c)

        if sum_logps is None:
            zero_vec = hidden[:, 0, 0] * 0.0
            zero_scalar = hidden.sum() * 0.0
            return zero_vec, zero_scalar, zero_scalar, zero_scalar

        valid_per_row = loss_mask.sum(dim=-1).float()
        total_valid = valid_per_row.sum()
        seq_logps = (sum_logps / valid_per_row.clamp(min=1.0)) if average_log_prob else sum_logps
        nll_loss = -sum_logps.sum() / total_valid.clamp(min=1.0)
        return seq_logps, total_mean_logit_sum, total_valid, nll_loss

    outputs = model(input_ids=input_ids, attention_mask=attention_mask)
    logits = outputs.logits if hasattr(outputs, "logits") else outputs[0]
    shift_logits = logits[..., :-1, :].float()
    shift_labels = labels[..., 1:].to(shift_logits.device)
    loss_mask = shift_labels != label_pad_token_id
    safe_labels = shift_labels.masked_fill(~loss_mask, 0)
    log_probs = F.log_softmax(shift_logits, dim=-1)
    tok_logp = torch.gather(log_probs, dim=-1, index=safe_labels.unsqueeze(-1)).squeeze(-1)
    m_float = loss_mask.float()
    sum_logps = (tok_logp * m_float).sum(dim=-1)
    valid_per_row = m_float.sum(dim=-1)
    total_valid = valid_per_row.sum()
    seq_logps = (sum_logps / valid_per_row.clamp(min=1.0)) if average_log_prob else sum_logps
    total_mean_logit_sum = (shift_logits.mean(dim=-1) * m_float).sum()
    nll_loss = -sum_logps.sum() / total_valid.clamp(min=1.0)
    return seq_logps, total_mean_logit_sum, total_valid, nll_loss


def _compute_chosen_nll_from_batch(model: Any, batch: Dict[str, Any], chunk_size: int = 256) -> Any:
    import torch
    import torch.nn.functional as F

    if "chosen_input_ids" in batch and "chosen_labels" in batch:
        input_ids = batch["chosen_input_ids"]
        attn = batch.get("chosen_attention_mask")
        labels = batch["chosen_labels"]
    elif "prompt_input_ids" in batch and "chosen_input_ids" in batch:
        p_ids = batch["prompt_input_ids"]
        c_ids = batch["chosen_input_ids"]
        input_ids = torch.cat([p_ids, c_ids], dim=1)
        p_mask = batch.get("prompt_attention_mask", torch.ones_like(p_ids))
        c_mask = batch.get("chosen_attention_mask", torch.ones_like(c_ids))
        attn = torch.cat([p_mask, c_mask], dim=1)
        if "chosen_labels" in batch:
            c_lbl = batch["chosen_labels"]
        else:
            c_lbl = c_ids.masked_fill(c_mask == 0, -100)
        p_lbl = torch.full_like(p_ids, -100)
        labels = torch.cat([p_lbl, c_lbl], dim=1)
    else:
        return None

    unwrapped = model.module if hasattr(model, "module") else model
    causal_lm = unwrapped.get_base_model() if hasattr(unwrapped, "get_base_model") else unwrapped
    if hasattr(causal_lm, "model") and hasattr(causal_lm, "lm_head"):
        out = causal_lm.model(input_ids=input_ids, attention_mask=attn, use_cache=False)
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

    outputs = model(input_ids=input_ids, attention_mask=attn)
    logits = outputs.logits if hasattr(outputs, "logits") else outputs[0]
    shift_logits = logits[..., :-1, :].contiguous()
    shift_labels = labels[..., 1:].contiguous().to(shift_logits.device)
    if int((shift_labels != -100).sum().item()) == 0:
        return shift_logits.sum() * 0.0
    return F.cross_entropy(
        shift_logits.view(-1, shift_logits.size(-1)),
        shift_labels.view(-1),
        ignore_index=-100,
        reduction="mean",
    )


def create_rpo_dpo_trainer_class(base_cls: Any) -> Any:
    """Create RPODPOTrainer subclass adding rpo_alpha * chosen_nll_loss when TRL lacks rpo_alpha."""

    class _RPODPOTrainer(base_cls):
        def __init__(self, *args: Any, rpo_alpha: float = 0.15, **kwargs: Any) -> None:
            self.rpo_alpha = float(rpo_alpha)
            super().__init__(*args, **kwargs)

        def get_batch_loss_metrics(self, model: Any, batch: Dict[str, Any], train_eval: str = "train"):
            loss, metrics = super().get_batch_loss_metrics(model, batch, train_eval=train_eval)
            if self.rpo_alpha > 0.0:
                if hasattr(self, "compute_chosen_nll_loss"):
                    chosen_nll = self.compute_chosen_nll_loss(model, batch)
                else:
                    chosen_nll = _compute_chosen_nll_from_batch(model, batch)
                if chosen_nll is not None:
                    loss = loss + self.rpo_alpha * chosen_nll
                    if isinstance(metrics, dict):
                        prefix = "eval_" if train_eval == "eval" else ""
                        try:
                            val = float(chosen_nll.detach().mean().cpu())
                        except Exception:
                            val = float(chosen_nll)
                        metrics[f"{prefix}rpo_nll_loss"] = val
            return loss, metrics

    _RPODPOTrainer.__name__ = "RPODPOTrainer"
    return _RPODPOTrainer


def create_t4_safe_dpo_trainer_class(base_cls: Any) -> Any:
    """Create T4SafeDPOTrainer subclass handling OOM in concatenated_forward and clearing CUDA cache on eval."""

    class _T4SafeDPOTrainer(base_cls):
        def evaluate(self, *args: Any, **kwargs: Any) -> Any:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
            try:
                return super().evaluate(*args, **kwargs)
            finally:
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()

        def prediction_step(self, *args: Any, **kwargs: Any) -> Any:
            import torch

            try:
                return super().prediction_step(*args, **kwargs)
            finally:
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()

        def _extract_side_tensors(
            self,
            batch: Dict[str, Any],
            side: str,
            device: Any,
        ) -> Tuple[Any, Any, Any]:
            import torch

            label_pad = int(getattr(self, "label_pad_token_id", -100))
            ids_key = f"{side}_input_ids"
            mask_key = f"{side}_attention_mask"
            lbl_key = f"{side}_labels"

            if "prompt_input_ids" in batch and lbl_key not in batch:
                p_ids = batch["prompt_input_ids"].to(device)
                p_mask = batch.get("prompt_attention_mask", torch.ones_like(p_ids)).to(device)
                s_ids = batch[ids_key].to(device)
                s_mask = batch.get(mask_key, torch.ones_like(s_ids)).to(device)
                full_ids = torch.cat([p_ids, s_ids], dim=1)
                full_mask = torch.cat([p_mask, s_mask], dim=1)
                p_lbl = torch.full_like(p_ids, label_pad)
                s_lbl = s_ids.masked_fill(s_mask == 0, label_pad)
                full_lbl = torch.cat([p_lbl, s_lbl], dim=1)
            else:
                full_ids = batch[ids_key].to(device)
                full_mask = batch.get(mask_key, torch.ones_like(full_ids)).to(device)
                full_lbl = batch[lbl_key].to(device)

            max_len = getattr(self, "max_length", None)
            if isinstance(max_len, int) and max_len > 0 and full_ids.shape[1] > max_len:
                if getattr(self, "truncation_mode", "keep_end") == "keep_start":
                    full_ids = full_ids[:, :max_len]
                    full_mask = full_mask[:, :max_len]
                    full_lbl = full_lbl[:, :max_len]
                else:
                    full_ids = full_ids[:, -max_len:]
                    full_mask = full_mask[:, -max_len:]
                    full_lbl = full_lbl[:, -max_len:]
            return full_ids, full_mask, full_lbl

        def _sequential_concatenated_forward(
            self,
            model: Any,
            batch: Dict[str, Any],
            *,
            is_ref_model: bool = False,
            chunk_size: int = 256,
        ) -> Any:
            import contextlib
            import torch

            accel = getattr(self, "accelerator", None)
            if accel is not None and hasattr(accel, "device"):
                device = accel.device
            else:
                try:
                    device = next(model.parameters()).device
                except Exception:
                    device = torch.device("cpu")

            loss_type = getattr(self, "loss_type", "sigmoid")
            is_ipo = (loss_type == "ipo") or (
                isinstance(loss_type, (list, tuple, set)) and "ipo" in loss_type
            )
            label_pad = int(getattr(self, "label_pad_token_id", -100))

            ref_ctx = (
                self.null_ref_context()
                if (is_ref_model and hasattr(self, "null_ref_context"))
                else contextlib.nullcontext()
            )
            grad_ctx = torch.no_grad() if is_ref_model else contextlib.nullcontext()

            def _run_side(side: str) -> Tuple[Any, Any, Any]:
                full_ids, full_mask, full_lbl = self._extract_side_tensors(batch, side, device)
                bs = int(full_ids.shape[0])
                logp_parts = []
                logit_sum_acc: Any = None
                valid_acc: Any = None
                nll_num_acc: Any = None
                for idx in range(bs):
                    row_lp, row_lsum, row_val, row_nll = _chunked_sequence_logps_and_stats(
                        model,
                        full_ids[idx : idx + 1],
                        full_mask[idx : idx + 1],
                        full_lbl[idx : idx + 1],
                        chunk_size=chunk_size,
                        average_log_prob=is_ipo,
                        label_pad_token_id=label_pad,
                    )
                    logp_parts.append(row_lp)
                    logit_sum_acc = row_lsum if logit_sum_acc is None else (logit_sum_acc + row_lsum)
                    valid_acc = row_val if valid_acc is None else (valid_acc + row_val)
                    row_nll_sum = row_nll * row_val.clamp(min=1.0)
                    nll_num_acc = row_nll_sum if nll_num_acc is None else (nll_num_acc + row_nll_sum)
                all_lp = torch.cat(logp_parts, dim=0)
                mean_logits = logit_sum_acc / valid_acc.clamp(min=1.0)
                side_nll = nll_num_acc / valid_acc.clamp(min=1.0)
                return all_lp, mean_logits, side_nll

            with ref_ctx, grad_ctx:
                chosen_logps, mean_chosen_logits, chosen_nll = _run_side("chosen")
                rejected_logps, mean_rejected_logits, _ = _run_side("rejected")

            if getattr(self, "_concatenated_forward_returns_tuple", False):
                return (chosen_logps, rejected_logps, mean_chosen_logits, mean_rejected_logits)

            output: Dict[str, Any] = {
                "chosen_logps": chosen_logps,
                "rejected_logps": rejected_logps,
                "mean_chosen_logits": mean_chosen_logits,
                "mean_rejected_logits": mean_rejected_logits,
            }
            args_rpo = getattr(getattr(self, "args", None), "rpo_alpha", None)
            self_rpo = getattr(self, "rpo_alpha", None)
            if args_rpo is not None or self_rpo is not None or "rpo" in str(loss_type).lower():
                output["nll_loss"] = chosen_nll
            return output

        def concatenated_forward(
            self,
            model: Any,
            batch: Dict[str, Any],
            *args: Any,
            **kwargs: Any,
        ) -> Any:
            import torch

            oom_triggered = False
            try:
                return super().concatenated_forward(model, batch, *args, **kwargs)
            except RuntimeError as exc:
                pair_bs = 0
                if isinstance(batch, dict):
                    if "prompt_input_ids" in batch:
                        pair_bs = int(batch["prompt_input_ids"].shape[0])
                    elif "chosen_input_ids" in batch:
                        pair_bs = int(batch["chosen_input_ids"].shape[0])
                concat_bs = pair_bs * 2
                if "out of memory" in str(exc).lower() and concat_bs >= 2:
                    import traceback

                    if exc.__traceback__ is not None:
                        traceback.clear_frames(exc.__traceback__)
                    oom_triggered = True
                else:
                    raise

            if oom_triggered:
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
                is_ref = bool(kwargs.get("is_ref_model", False))
                print(
                    "[WARN] DPO concatenated_forward OOM on concatenated batch; "
                    "running sequential chunked chosen/rejected passes.",
                    flush=True,
                )
                return self._sequential_concatenated_forward(model, batch, is_ref_model=is_ref)

    _T4SafeDPOTrainer.__name__ = "T4SafeDPOTrainer"
    return _T4SafeDPOTrainer


class _StubDPOBase:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.args = kwargs.get("args")
        self.model = kwargs.get("model")

    def get_batch_loss_metrics(self, model: Any, batch: Dict[str, Any], train_eval: str = "train"):
        raise NotImplementedError("Requires TRL DPOTrainer or subclass override")

    def concatenated_forward(self, model: Any, batch: Dict[str, Any], *args: Any, **kwargs: Any):
        raise NotImplementedError("Requires TRL DPOTrainer or subclass override")


RPODPOTrainer = create_rpo_dpo_trainer_class(_StubDPOBase)
T4SafeDPOTrainer = create_t4_safe_dpo_trainer_class(RPODPOTrainer)


def build_dpo_config_kwargs(
    *,
    output_dir: Path,
    epochs: float = 1.0,
    lr: float = 5e-6,
    beta: float = 0.15,
    rpo_alpha: Optional[float] = 0.15,
    max_prompt_length: int = 2048,
    max_length: int = 3072,
    eval_steps: int = 10,
    group_by_length: bool = False,
    smoke_steps: int = 0,
    has_eval_dataset: bool = True,
    dual_adapter_mode: bool = True,
    dpo_sig: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Build DPOConfig kwargs with RPO anchor, step evaluation, best-checkpoint loading, and 3072 budget."""
    if dpo_sig is None:
        try:
            from trl import DPOConfig

            sig_params: Sequence[str] = list(inspect.signature(DPOConfig.__init__).parameters)
        except Exception:
            sig_params = (
                "eval_strategy",
                "warmup_ratio",
                "rpo_alpha",
                "load_best_model_at_end",
                "metric_for_best_model",
                "greater_is_better",
                "dataloader_num_workers",
                "max_prompt_length",
                "max_length",
                "prediction_loss_only",
                "remove_unused_columns",
                "group_by_length",
                "model_adapter_name",
                "ref_adapter_name",
            )
    else:
        sig_params = dpo_sig
    dpo_sig_set = set(sig_params)

    eval_key = "eval_strategy" if "eval_strategy" in dpo_sig_set else "evaluation_strategy"
    use_eval = bool(has_eval_dataset and smoke_steps <= 0)
    eff_eval_steps = max(1, int(eval_steps))
    eff_save_steps = max(1, int(smoke_steps)) if smoke_steps > 0 else eff_eval_steps

    cfg_kwargs: Dict[str, Any] = {
        "output_dir": str(output_dir),
        "per_device_train_batch_size": 1,
        "per_device_eval_batch_size": 1,
        "gradient_accumulation_steps": 16,
        "eval_accumulation_steps": 4,
        "gradient_checkpointing": True,
        "gradient_checkpointing_kwargs": {"use_reentrant": False},
        "num_train_epochs": epochs,
        "learning_rate": lr,
        "lr_scheduler_type": "cosine",
        "fp16": True,
        "logging_steps": 1 if smoke_steps > 0 else min(10, eff_eval_steps),
        eval_key: "steps" if use_eval else "no",
        "save_strategy": "steps",
        "save_steps": eff_save_steps,
        "save_total_limit": 3,
        "optim": "paged_adamw_8bit",
        "report_to": "none",
        "beta": beta,
    }
    if "warmup_ratio" in dpo_sig_set:
        cfg_kwargs["warmup_ratio"] = 0.1
    if "rpo_alpha" in dpo_sig_set and rpo_alpha is not None and float(rpo_alpha) > 0.0:
        cfg_kwargs["rpo_alpha"] = float(rpo_alpha)
    if use_eval:
        cfg_kwargs["eval_steps"] = eff_eval_steps
        if "load_best_model_at_end" in dpo_sig_set:
            cfg_kwargs["load_best_model_at_end"] = True
        if "metric_for_best_model" in dpo_sig_set:
            cfg_kwargs["metric_for_best_model"] = "eval_loss"
        if "greater_is_better" in dpo_sig_set:
            cfg_kwargs["greater_is_better"] = False
    if smoke_steps > 0:
        cfg_kwargs["max_steps"] = int(smoke_steps)
    if "dataloader_num_workers" in dpo_sig_set:
        cfg_kwargs["dataloader_num_workers"] = 0
    if "max_prompt_length" in dpo_sig_set:
        cfg_kwargs["max_prompt_length"] = max_prompt_length
    if "max_length" in dpo_sig_set:
        cfg_kwargs["max_length"] = max_length
    if "prediction_loss_only" in dpo_sig_set:
        cfg_kwargs["prediction_loss_only"] = True
    if "remove_unused_columns" in dpo_sig_set:
        cfg_kwargs["remove_unused_columns"] = False
    if "group_by_length" in dpo_sig_set:
        cfg_kwargs["group_by_length"] = bool(group_by_length)
    if dual_adapter_mode:
        cfg_kwargs["model_adapter_name"] = "policy"
        cfg_kwargs["ref_adapter_name"] = "reference"
    return cfg_kwargs


def train(
    *,
    train_file: Optional[str] = None,
    val_file: Optional[str] = None,
    init_adapter: Optional[str] = None,
    base_model: str = DEFAULT_BASE_MODEL,
    epochs: float = 1.0,
    lr: float = 5e-6,
    beta: float = 0.15,
    rpo_alpha: float = 0.15,
    max_prompt_length: int = 2048,
    max_length: int = 3072,
    eval_steps: int = 10,
    early_stopping_patience: int = 3,
    max_train_hours: float = 8.5,
    group_by_length: bool = False,
    smoke_steps: int = 0,
    enforce_v22: bool = True,
) -> Dict[str, Any]:
    """Execute isolated single-GPU 4-bit Dual-Adapter QLoRA RPO+DPO (C3b -> C4) with ref_model=None."""
    os.environ["CUDA_VISIBLE_DEVICES"] = os.environ.get("CUDA_VISIBLE_DEVICES", "0")
    os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

    work_dir = _get_work_dir()
    output_dir = work_dir / "c4_dpo_checkpoints"
    adapter_dir = work_dir / "vietlaw_c4_lora_7b_adapter"

    import torch
    from datasets import Dataset
    from peft import PeftModel, prepare_model_for_kbit_training
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, EarlyStoppingCallback
    from trl import DPOConfig, DPOTrainer

    t_path, v_path = resolve_dpo_dataset_files(train_file, val_file)
    c3b_dir = resolve_stage1_adapter(init_adapter)
    if not t_path or not c3b_dir:
        raise FileNotFoundError("Missing train_dpo_v2.jsonl or Stage 1 C3b adapter")

    train_rows = _load_jsonl(t_path)
    val_rows = _load_jsonl(v_path) if v_path else []
    validate_dpo_rows_clean(train_rows, split_name="train_dpo", enforce_v22=enforce_v22)
    if val_rows:
        validate_dpo_rows_clean(val_rows, split_name="val_dpo", enforce_v22=enforce_v22)
    print(
        f"[INFO] Stage 2 C4 RPO+DPO v2.2: train={len(train_rows)}, val={len(val_rows)}, "
        f"beta={beta}, rpo_alpha={rpo_alpha}, init_adapter={c3b_dir}, smoke_steps={smoke_steps}",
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
    tokenizer.padding_side = "left"

    print("[DBG] Loading 4-bit NF4 base model & Dual-Adapter C3b PEFT...", flush=True)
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

    dpo_sig = inspect.signature(DPOConfig.__init__).parameters
    dual_adapter_mode = "model_adapter_name" in dpo_sig and "ref_adapter_name" in dpo_sig
    model = PeftModel.from_pretrained(model, c3b_dir, adapter_name="policy", is_trainable=True)
    if dual_adapter_mode:
        model.load_adapter(c3b_dir, adapter_name="reference", is_trainable=False)
        model.set_adapter("policy")
        print("[INFO] Dual-Adapter DPO enabled: model_adapter='policy', ref_adapter='reference' (C3b frozen).", flush=True)
    else:
        print("[WARN] TRL DPOConfig lacks ref_adapter_name; using implicit adapter disable fallback.", flush=True)

    trimmed_train_rows, train_trim_tel = preprocess_dpo_rows(
        train_rows, tokenizer, max_prompt_length=max_prompt_length, enforce_v22=enforce_v22
    )
    print(f"[INFO] DPO Train Prompt Middle-Trimming Telemetry: {json.dumps(train_trim_tel)}", flush=True)
    train_ds = Dataset.from_list(trimmed_train_rows)

    val_trim_tel: Optional[Dict[str, Any]] = None
    if val_rows:
        trimmed_val_rows, val_trim_tel = preprocess_dpo_rows(
            val_rows, tokenizer, max_prompt_length=max_prompt_length, enforce_v22=enforce_v22
        )
        print(f"[INFO] DPO Val Prompt Middle-Trimming Telemetry: {json.dumps(val_trim_tel)}", flush=True)
        val_ds = Dataset.from_list(trimmed_val_rows)
    else:
        val_ds = None

    resume_ckpt = None if smoke_steps > 0 else resolve_latest_dpo_checkpoint(output_dir)
    use_eval = bool(val_ds is not None and smoke_steps <= 0)
    cfg_kwargs = build_dpo_config_kwargs(
        output_dir=output_dir,
        epochs=epochs,
        lr=lr,
        beta=beta,
        rpo_alpha=rpo_alpha,
        max_prompt_length=max_prompt_length,
        max_length=max_length,
        eval_steps=eval_steps,
        group_by_length=group_by_length,
        smoke_steps=smoke_steps,
        has_eval_dataset=val_ds is not None,
        dual_adapter_mode=dual_adapter_mode,
        dpo_sig=list(dpo_sig),
    )

    print("[DBG] Building TRL DPOTrainer & starting step 1...", flush=True)
    budget_cb = SafeTimeBudgetCallback(max_train_hours)
    dpo_callbacks: List[Any] = [budget_cb]
    if use_eval and early_stopping_patience > 0:
        dpo_callbacks.append(EarlyStoppingCallback(early_stopping_patience=early_stopping_patience))
    trainer_sig = inspect.signature(DPOTrainer.__init__).parameters
    tok_key = "processing_class" if "processing_class" in trainer_sig else "tokenizer"
    trainer_kwargs: Dict[str, Any] = {
        "model": model,
        "ref_model": None,  # PEFT Dual-Adapter / implicit reference saves ~5GB VRAM on T4
        "args": DPOConfig(**cfg_kwargs),
        "train_dataset": train_ds,
        "eval_dataset": None if smoke_steps > 0 else val_ds,
        tok_key: tokenizer,
        "callbacks": dpo_callbacks,
    }
    rpo_fallback_used = False
    if "rpo_alpha" in dpo_sig or float(rpo_alpha) <= 0.0:
        safe_cls = create_t4_safe_dpo_trainer_class(DPOTrainer)
        trainer = safe_cls(**trainer_kwargs)
    else:
        rpo_fallback_used = True
        print(f"[WARN] TRL DPOConfig lacks rpo_alpha; using RPODPOTrainer fallback (rpo_alpha={rpo_alpha}).", flush=True)
        rpo_cls = create_rpo_dpo_trainer_class(DPOTrainer)
        safe_cls = create_t4_safe_dpo_trainer_class(rpo_cls)
        trainer = safe_cls(**trainer_kwargs, rpo_alpha=rpo_alpha)
    trainer.train(resume_from_checkpoint=resume_ckpt)

    best_ckpt = getattr(trainer.state, "best_model_checkpoint", None)
    _save_flat_trained_adapter(model, adapter_dir, adapter_name="policy", best_checkpoint=best_ckpt)
    tokenizer.save_pretrained(str(adapter_dir))

    zip_base = str(work_dir / "vietlaw_c4_lora_7b")
    loss_payload = {
        "stage": "C4_DPO_V22",
        "base_model": base_model,
        "init_adapter": c3b_dir,
        "dual_adapter_mode": dual_adapter_mode,
        "rpo_fallback_used": rpo_fallback_used,
        "train_samples": len(train_rows),
        "val_samples": len(val_rows),
        "epochs": epochs,
        "lr": lr,
        "beta": beta,
        "rpo_alpha": float(rpo_alpha),
        "eval_steps": eval_steps,
        "max_prompt_length": max_prompt_length,
        "max_length": max_length,
        "output_zip": f"{zip_base}.zip",
        "best_model_checkpoint": best_ckpt,
        "best_metric": getattr(trainer.state, "best_metric", None),
        "prompt_trim_telemetry": {"train": train_trim_tel, "val": val_trim_tel},
        "smoke_steps": int(smoke_steps),
        "halted_by_budget": budget_cb.halted,
        "log_history": list(getattr(trainer.state, "log_history", []) or []),
    }
    (adapter_dir / "loss_history_dpo.json").write_text(json.dumps(loss_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    (work_dir / "loss_history_dpo.json").write_text(json.dumps(loss_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    shutil.make_archive(zip_base, "zip", str(adapter_dir))
    print(f"[OK] Exported Stage 2 C4 LoRA: {zip_base}.zip (rpo_alpha={rpo_alpha})", flush=True)

    del trainer, model
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    gc.collect()
    if not budget_cb.halted and output_dir.exists():
        shutil.rmtree(output_dir, ignore_errors=True)
    return loss_payload


def sync_notebook(notebook_path: Path = DEFAULT_NOTEBOOK_PATH) -> Dict[str, Any]:
    """Generate clean 2-cell Turnkey Kaggle Notebook embedding SHA-256-verified train_dpo_v2.py."""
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
        'STAGED = WORK_DIR / "train_dpo_v2.py"\n\n',
        'if shutil.which("nvidia-smi"):\n',
        '    print(subprocess.check_output(["nvidia-smi", "--query-gpu=index,name,memory.total", "--format=csv,noheader"], text=True).strip(), flush=True)\n\n',
        'if os.environ.get("VIETLAW_SKIP_PIP", "0") != "1":\n',
        "    subprocess.run([\n",
        '        sys.executable, "-m", "pip", "install", "-q", "--no-warn-conflicts",\n',
        '        "transformers>=4.46.0,<4.52.0", "peft>=0.13.0,<0.16.0", "trl>=0.12.0,<0.18.0",\n',
        '        "bitsandbytes>=0.44.0", "accelerate>=0.34.0,<1.6.0", "datasets>=2.20.0,<3.6.0"\n',
        "    ], check=True)\n\n",
        'for pkg in ("torch", "transformers", "peft", "trl", "bitsandbytes", "accelerate", "datasets"):\n',
        "    mod = importlib.import_module(pkg)\n",
        '    print(f"[DEP] {pkg}=={getattr(mod, \'__version__\', \'unknown\')}", flush=True)\n\n',
        'raw = zlib.decompress(base64.b64decode(EMBEDDED_ZLIB_B64.encode("ascii")))\n',
        "if hashlib.sha256(raw).hexdigest() != EMBEDDED_SHA256:\n",
        '    raise RuntimeError("[FAIL] Embedded SHA-256 mismatch!")\n',
        "STAGED.write_bytes(raw)\n",
        'if os.environ.get("VIETLAW_PREFER_INPUT_SCRIPT", "0") == "1":\n',
        '    found = glob.glob("/kaggle/input/**/train_dpo_v2.py", recursive=True)\n',
        "    if found:\n",
        "        shutil.copy2(found[0], STAGED)\n",
        '        print(f"[INFO] Overrode staged script from input: {found[0]}", flush=True)\n',
        'print(f"[OK] Staged {STAGED} sha256={hashlib.sha256(STAGED.read_bytes()).hexdigest()[:12]}", flush=True)\n',
        'subprocess.run([sys.executable, "-u", str(STAGED), "--preflight-check"], check=True)\n',
    ]
    cell2_lines = [
        "# CELL 2: CHẠY CÔ LẬP GPU 0 DUAL-ADAPTER RPO+DPO (C3b -> C4) + STREAM LOG LIVE\n",
        "import os, subprocess, sys\n",
        "from pathlib import Path\n\n",
        'WORK_DIR = Path(os.environ.get("VIETLAW_WORKING_DIR", "/kaggle/working")).resolve()\n',
        'STAGED = WORK_DIR / "train_dpo_v2.py"\n',
        'smoke_steps = int(os.environ.get("VIETLAW_SMOKE_STEPS", "0"))\n',
        "env = os.environ.copy()\n",
        'env["PYTHONUNBUFFERED"] = "1"\n',
        'env["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"\n',
        'env["CUDA_VISIBLE_DEVICES"] = env.get("CUDA_VISIBLE_DEVICES", "0")\n',
        'env["TOKENIZERS_PARALLELISM"] = "false"\n',
        'env["OMP_NUM_THREADS"] = "1"\n',
        'env["MKL_NUM_THREADS"] = "1"\n',
        'env["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"\n\n',
        'cmd = [sys.executable, "-u", str(STAGED), "--epochs", "1.0", "--lr", "5e-6", "--beta", "0.15", "--rpo-alpha", "0.15", "--eval-steps", "10", "--max-prompt-length", "2048", "--max-length", "3072", "--early-stopping-patience", "3"]\n',
        "if smoke_steps > 0:\n",
        '    cmd.extend(["--smoke-steps", str(smoke_steps)])\n',
        'print("[RUN]", " ".join(cmd), flush=True)\n',
        "proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, env=env)\n",
        "assert proc.stdout is not None\n",
        "for line in proc.stdout:\n",
        '    print(line, end="", flush=True)\n',
        "rc = proc.wait()\n",
        "if rc != 0:\n",
        '    raise RuntimeError(f"[FAIL] Stage 2 C4 DPO failed with exit code {rc}")\n',
        'print("[OK] Stage 2 C4 DPO completed cleanly.", flush=True)\n',
    ]

    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
        "cells": [
            {
                "cell_type": "markdown",
                "id": "phase4-s2-hdr",
                "metadata": {},
                "source": [
                    "# VietLawAssist Cloud V2.2 — Stage 2: On-Policy RPO + Contrastive DPO (`C3b` -> `C4`)\n\n",
                    "- **Accelerator:** `GPU T4 x2` | **Internet:** `ON` | **Inputs:** Stage 1b Output (`vietlaw_v22_on_policy_dpo.zip`) + Stage 1 Output (`vietlaw_c3b_sft_lora.zip`)\n",
                    "- **v2.2 Config:** `epochs=1.0`, `lr=5e-6`, `beta=0.15`, `rpo_alpha=0.15` (kèm `RPODPOTrainer` fallback), `eval_steps=10`, `save_steps=10`, `max_prompt_length=2048`, `max_length=3072`, Gate 7 `<think>` symmetry & length ratio `0.75..1.30`.\n",
                    "- **Output:** `/kaggle/working/vietlaw_c4_lora_7b.zip` + `loss_history_dpo.json`\n",
                    "- **Tùy chọn test nhanh:** Đặt `os.environ['VIETLAW_SMOKE_STEPS'] = '2'` trước Cell 2 (~3 phút).\n",
                ],
            },
            {"cell_type": "code", "execution_count": None, "id": "phase4-s2-c1", "metadata": {}, "outputs": [], "source": cell1_lines},
            {"cell_type": "code", "execution_count": None, "id": "phase4-s2-c2", "metadata": {}, "outputs": [], "source": cell2_lines},
        ],
    }
    notebook_path.parent.mkdir(parents=True, exist_ok=True)
    notebook_path.write_text(json.dumps(nb, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {"notebook": str(notebook_path), "script_sha256": src_sha}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Stage 2 QLoRA RPO+DPO Trainer (C3b -> C4 v2.2).")
    parser.add_argument("--preflight-check", action="store_true")
    parser.add_argument("--sync-notebook", action="store_true")
    parser.add_argument("--train-file", type=str, default=None)
    parser.add_argument("--val-file", type=str, default=None)
    parser.add_argument("--init-adapter", type=str, default=None)
    parser.add_argument("--base-model", type=str, default=DEFAULT_BASE_MODEL)
    parser.add_argument("--epochs", type=float, default=1.0)
    parser.add_argument("--lr", type=float, default=5e-6)
    parser.add_argument("--beta", type=float, default=0.15)
    parser.add_argument("--rpo-alpha", type=float, default=0.15)
    parser.add_argument("--max-prompt-length", type=int, default=2048)
    parser.add_argument("--max-length", type=int, default=3072)
    parser.add_argument("--eval-steps", type=int, default=10)
    parser.add_argument("--early-stopping-patience", type=int, default=3)
    parser.add_argument("--max-train-hours", type=float, default=8.5)
    parser.add_argument("--group-by-length", action="store_true")
    parser.add_argument("--smoke-steps", type=int, default=0)
    parser.add_argument("--no-v22-gate7", action="store_true")
    args = parser.parse_args(argv)

    if args.sync_notebook:
        print(json.dumps(sync_notebook(), ensure_ascii=False, indent=2))
        return 0
    if args.preflight_check:
        res = run_preflight_check(
            train_file=args.train_file,
            val_file=args.val_file,
            init_adapter=args.init_adapter,
            base_model=args.base_model,
            epochs=args.epochs,
            lr=args.lr,
            beta=args.beta,
            rpo_alpha=args.rpo_alpha,
            eval_steps=args.eval_steps,
            max_prompt_length=args.max_prompt_length,
            max_length=args.max_length,
            enforce_v22=not args.no_v22_gate7,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    train(
        train_file=args.train_file,
        val_file=args.val_file,
        init_adapter=args.init_adapter,
        base_model=args.base_model,
        epochs=args.epochs,
        lr=args.lr,
        beta=args.beta,
        rpo_alpha=args.rpo_alpha,
        max_prompt_length=args.max_prompt_length,
        max_length=args.max_length,
        eval_steps=args.eval_steps,
        early_stopping_patience=args.early_stopping_patience,
        max_train_hours=args.max_train_hours,
        group_by_length=args.group_by_length,
        smoke_steps=args.smoke_steps,
        enforce_v22=not args.no_v22_gate7,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
