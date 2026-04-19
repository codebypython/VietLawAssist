"""
VietLawAssist Unified — Qwen2.5 (7B & 3B) QLoRA Fine-Tuning & Kaggle T4 Packaging Pipeline
===========================================================================================
MLOps Cloud Discipline for Kaggle GPU T4 x2 (16GB VRAM, 20GB Disk Quota):
1. Single-GPU Isolation: Enforces CUDA_VISIBLE_DEVICES=0 before torch import to eliminate
   DataParallel + bitsandbytes NF4 deadlock on Tesla T4 x2.
2. Self-Healing Path Discovery: Recursive glob.glob across /kaggle/input/** and /kaggle/working/**
   (including automatic .zip extraction) for 15K dataset, checkpoints, and LoRA adapters.
3. Zero-Dependency ChatML Response Loss Masking: Native PyTorch tokenization assigning -100
   to system + user prompt tokens and supervising strictly on assistant responses.
4. 20GB Disk Quota Hygiene: save_total_limit=2 + automatic cleanup of intermediate checkpoint-*
   and temporary staging directories immediately after exporting lightweight LoRA adapter (~60-81MB).
"""

import os

# Bat buoc dat CUDA_VISIBLE_DEVICES=0 truoc khi import torch de tranh deadlock DataParallel T4x2
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")

import argparse
import base64
import gc
import glob
import hashlib
import json
import shutil
import sys
import zipfile
import zlib
from pathlib import Path
from typing import Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_CANDIDATE = _SCRIPT_DIR.parent.parent
HAS_LOCAL_REPO = (_REPO_CANDIDATE / "academic_governance").is_dir() or (_REPO_CANDIDATE / "engine").is_dir()
PROJECT_ROOT = _REPO_CANDIDATE if HAS_LOCAL_REPO else _SCRIPT_DIR
GOLD_DIR = PROJECT_ROOT / "academic_governance" / "dataset_gold"
DEFAULT_15K_ZIP_PATH = GOLD_DIR / "vietlaw_dataset_gold_15k_kaggle.zip"
DEFAULT_STAGE1_7B_NOTEBOOK_PATH = (
    PROJECT_ROOT / "academic_governance" / "notebooks" / "03_qlora_vietlaw_15k_7b_stage1.ipynb"
)
DEFAULT_STAGE1_3B_NOTEBOOK_PATH = (
    PROJECT_ROOT / "academic_governance" / "notebooks" / "03_qlora_vietlaw_15k_3b_stage1.ipynb"
)
DEFAULT_STAGE1_NOTEBOOK_PATH = DEFAULT_STAGE1_7B_NOTEBOOK_PATH

MODEL_TAG = os.environ.get("VIETLAW_MODEL_TAG", "").strip().lower()
if not MODEL_TAG:
    _env_base = os.environ.get("VIETLAW_BASE_MODEL", "")
    MODEL_TAG = "3b" if "3b" in _env_base.lower() else "7b"
DEFAULT_BASE_MODEL = "Qwen/Qwen2.5-3B-Instruct" if MODEL_TAG == "3b" else "Qwen/Qwen2.5-7B-Instruct"
BASE_MODEL_NAME = os.environ.get("VIETLAW_BASE_MODEL", DEFAULT_BASE_MODEL)


def _get_working_root() -> str:
    raw = os.environ.get("VIETLAW_WORKING_DIR", "/kaggle/working").strip()
    return raw or "/kaggle/working"


def _is_filesystem_root(path_str: str) -> bool:
    try:
        resolved = Path(path_str).resolve()
        return resolved == Path(resolved.anchor)
    except Exception:
        return path_str in ("/", "\\")


def _sanitize_search_roots(candidates: list[str]) -> list[str]:
    """Filter out OS root drives (e.g. '/' when script lives at /kaggle/working/*.py) and deduplicate."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for r in candidates:
        if not r or _is_filesystem_root(r):
            continue
        norm = os.path.normpath(r)
        if norm not in seen:
            seen.add(norm)
            cleaned.append(r)
    return cleaned


def _default_search_roots(prefer_working_first: bool = False) -> list[str]:
    env_roots = os.environ.get("VIETLAW_SEARCH_ROOTS", "").strip()
    if env_roots:
        return _sanitize_search_roots([p.strip() for p in env_roots.split(os.pathsep) if p.strip()])
    work_root = _get_working_root()
    ordered = (
        [work_root, "/kaggle/input"]
        if prefer_working_first
        else ["/kaggle/input", work_root]
    )
    if HAS_LOCAL_REPO:
        ordered.append(str(PROJECT_ROOT))
    else:
        ordered.append(str(_SCRIPT_DIR))
    return _sanitize_search_roots(ordered)


def _resolve_model_tag(base_model_name: str = "", fallback_tag: Optional[str] = None) -> str:
    lower_base = (base_model_name or "").strip().lower()
    if "3b" in lower_base:
        return "3b"
    if "7b" in lower_base:
        return "7b"
    cand = (fallback_tag or os.environ.get("VIETLAW_MODEL_TAG", "") or MODEL_TAG or "7b").strip().lower()
    return "3b" if cand == "3b" else "7b"


def _is_subpath(child_path: str, parent_path: str) -> bool:
    try:
        c_res = Path(child_path).resolve()
        p_res = Path(parent_path).resolve()
        return c_res == p_res or p_res in c_res.parents
    except Exception:
        return False


def _safe_extract_zip(zf: zipfile.ZipFile, dest_dir: str) -> None:
    """Extract zip archive while rejecting Zip-Slip path traversal entries."""
    dest_root = Path(dest_dir).resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    for member in zf.infolist():
        target_path = (dest_root / member.filename).resolve()
        if target_path != dest_root and dest_root not in target_path.parents:
            raise ValueError(f"Unsafe zip member path rejected: {member.filename}")
    zf.extractall(str(dest_root))


def _ckpt_step_num(path_str: str) -> int:
    base = os.path.basename(path_str.rstrip("/\\"))
    parts = base.split("-")
    return int(parts[-1]) if parts[-1].isdigit() else -1


OUTPUT_DIR = f"{_get_working_root()}/qwen{MODEL_TAG}_vietlaw_output"
ADAPTER_DIR = f"{_get_working_root()}/qwen{MODEL_TAG}_vietlaw_adapter"
EXTRACTED_DATA_DIR = f"{_get_working_root()}/extracted_vietlaw_15k"
EXTRACTED_ADAPTER_DIR = f"{_get_working_root()}/extracted_lora"
GGUF_DIR = f"{_get_working_root()}/gguf_output"


def validate_kaggle_dataset_metadata(metadata_path: Path) -> tuple[bool, str]:
    """Kiem tra dataset-metadata.json da thay the <KAGGLE_USERNAME> hop le hay chua."""
    if not metadata_path.exists():
        return False, f"Khong tim thay tep metadata: {metadata_path}"
    try:
        data = json.loads(metadata_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return False, f"Loi JSON metadata: {exc}"

    ds_id = str(data.get("id", "")).strip()
    if not ds_id:
        return False, "Thieu truong 'id' trong dataset-metadata.json."
    lower_id = ds_id.lower()
    if "<kaggle_username>" in lower_id or "<" in ds_id or ">" in ds_id or "your-username" in lower_id:
        return False, f"Truong 'id' van chua placeholder chua thay the: '{ds_id}'. Hay doi thanh '<username>/<dataset-slug>'."
    if "/" not in ds_id:
        return False, f"Truong 'id' phai co dang '<username>/<dataset-slug>', hien tai: '{ds_id}'."
    return True, f"Hop le: {ds_id}"


def generate_kernel_metadata(
    output_dir: Path,
    kaggle_username: str,
    kernel_slug: str = "vietlawassist-qwen7b-qlora",
    dataset_slug: str = "dut-vietlaw-assist-gold-sft",
    code_file: str = "train_qwen7b_kaggle.py",
    title: str = "VietLawAssist Qwen2.5 QLoRA Trainer",
    enable_gpu: bool = True,
    enable_internet: bool = True,
) -> Path:
    """Tao tep kernel-metadata.json chuan Kaggle API CLI."""
    clean_user = kaggle_username.strip()
    if not clean_user or "<" in clean_user or ">" in clean_user:
        raise ValueError(f"kaggle_username khong hop le: '{kaggle_username}'")

    dataset_ref = dataset_slug if "/" in dataset_slug else f"{clean_user}/{dataset_slug}"
    kernel_type = "notebook" if str(code_file).strip().lower().endswith(".ipynb") else "script"
    payload = {
        "id": f"{clean_user}/{kernel_slug}",
        "title": title,
        "code_file": code_file,
        "language": "python",
        "kernel_type": kernel_type,
        "is_private": True,
        "enable_gpu": bool(enable_gpu),
        "enable_tpu": False,
        "enable_internet": bool(enable_internet),
        "dataset_sources": [dataset_ref],
        "competition_sources": [],
        "kernel_sources": [],
        "model_sources": [],
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / "kernel-metadata.json"
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def build_chatml_prompt(instruction: str, user_input: str, output: str = "") -> tuple[str, str]:
    """Tao cau truc prompt ChatML chuan xac."""
    system_text = (
        "Bạn là Trợ lý AI Pháp luật Đại cương (VietLawAssist Unified) được huấn luyện theo "
        "chuẩn mực Barem Điểm 10 của Khoa CNTT — Trường ĐH Bách Khoa (ĐH Đà Nẵng). "
        "Khi giải đề thi, bạn luôn suy luận chuyên sâu trong thẻ <think>...</think> "
        "trước khi trình bày lời giải chi tiết theo đúng cấu trúc sư phạm."
    )
    user_content = f"{instruction}\n\n{user_input}" if user_input else instruction

    prompt = f"<|im_start|>system\n{system_text}<|im_end|>\n<|im_start|>user\n{user_content}<|im_end|>\n<|im_start|>assistant\n"
    target = f"{output}<|im_end|>\n"
    return prompt, target


def tokenize_chatml_sample(
    instruction: str,
    user_input: str,
    output: str,
    tokenizer,
    max_seq_len: int = 2048,
) -> dict[str, list[int]]:
    """
    Zero-dependency native ChatML tokenization with Response Loss Masking & EOS Pinning:
    - Prompt tokens (system + user + assistant header) receive label -100.
    - Assistant completion tokens receive their ground-truth token IDs.
    - Preserves ChatML `<|im_end|>\\n<|im_start|>assistant\\n` boundary AND assistant supervision
      even if unusually long prompts require truncation.
    - Guarantees trailing `<|im_end|>\\n` EOS tokens are ALWAYS preserved even on truncated tails.
    """
    prompt_str, _ = build_chatml_prompt(instruction, user_input, output)
    eos_suffix = "<|im_end|>\n"
    turn_header = "<|im_end|>\n<|im_start|>assistant\n"
    prompt_ids = list(tokenizer.encode(prompt_str, add_special_tokens=False))
    body_ids = list(tokenizer.encode(output, add_special_tokens=False))
    eos_ids = list(tokenizer.encode(eos_suffix, add_special_tokens=False))
    turn_header_ids = list(tokenizer.encode(turn_header, add_special_tokens=False))
    if len(eos_ids) >= max_seq_len:
        eos_ids = eos_ids[: max(1, max_seq_len // 4)]

    target_ids = body_ids + eos_ids
    if len(prompt_ids) + len(target_ids) > max_seq_len and len(target_ids) > 0:
        reserved_target = min(len(target_ids), max(len(eos_ids) + 16, max_seq_len // 2))
        keep_prompt = max(1, max_seq_len - reserved_target)
        if len(prompt_ids) > keep_prompt:
            if 0 < len(turn_header_ids) < keep_prompt:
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


def _has_explicit_model_tag(path_str: str, tag: str) -> bool:
    """Detect whether a path explicitly names a specific model size ('3b' or '7b')."""
    lp = (path_str or "").lower()
    return (
        f"qwen{tag}" in lp
        or f"_{tag}." in lp
        or f"_{tag}/" in lp
        or f"_{tag}\\" in lp
        or lp.endswith(f"_{tag}")
        or f"-{tag}-" in lp
        or lp.endswith(f"-{tag}")
    )


def resolve_checkpoint_or_adapter(
    search_roots: Optional[list[str]] = None,
    extract_dir: Optional[str] = None,
    model_tag: Optional[str] = None,
) -> dict[str, Optional[str]]:
    """
    Self-healing multi-source checkpoint & adapter discovery via recursive glob.glob.
    Eliminates HFValidationError when Kaggle mounts nested folders or .zip outputs across sessions,
    and prevents cross-architecture shape mismatch (3B vs 7B) when model_tag is specified.
    """
    work_root = _get_working_root()
    roots = (
        _sanitize_search_roots(search_roots)
        if search_roots is not None
        else _default_search_roots(prefer_working_first=True)
    )
    resolved_extract_dir = extract_dir or f"{work_root}/extracted_lora"

    explicit_tag = ("3b" if str(model_tag).strip().lower() == "3b" else "7b") if model_tag else None
    opposite_tag = ("7b" if explicit_tag == "3b" else "3b") if explicit_tag else None
    preferred_tag = explicit_tag or ("3b" if (os.environ.get("VIETLAW_MODEL_TAG", "") or MODEL_TAG).strip().lower() == "3b" else "7b")

    checkpoint_dirs: list[str] = []
    adapter_dirs: list[str] = []

    for root in roots:
        if not os.path.exists(root):
            continue
        for st_file in sorted(glob.glob(os.path.join(root, "**", "trainer_state.json"), recursive=True)):
            parent = os.path.dirname(st_file)
            if opposite_tag and _has_explicit_model_tag(parent, opposite_tag):
                continue
            if os.path.basename(parent).startswith("checkpoint-") and parent not in checkpoint_dirs:
                checkpoint_dirs.append(parent)
        for ad_file in sorted(glob.glob(os.path.join(root, "**", "adapter_config.json"), recursive=True)):
            ad_parent = os.path.dirname(ad_file)
            if opposite_tag and _has_explicit_model_tag(ad_parent, opposite_tag):
                continue
            if ad_parent not in adapter_dirs:
                adapter_dirs.append(ad_parent)

    if not adapter_dirs:
        for root in roots:
            if not os.path.exists(root):
                continue
            zip_cands = sorted(
                glob.glob(os.path.join(root, "**", "*adapter*.zip"), recursive=True),
                key=lambda zp: (0 if _has_explicit_model_tag(zp, preferred_tag) else 1, zp),
            )
            for zp in zip_cands:
                if opposite_tag and _has_explicit_model_tag(zp, opposite_tag):
                    continue
                try:
                    with zipfile.ZipFile(zp, "r") as zf:
                        _safe_extract_zip(zf, resolved_extract_dir)
                    for ad_file in sorted(
                        glob.glob(os.path.join(resolved_extract_dir, "**", "adapter_config.json"), recursive=True)
                    ):
                        ad_parent = os.path.dirname(ad_file)
                        if opposite_tag and _has_explicit_model_tag(ad_parent, opposite_tag):
                            continue
                        if ad_parent not in adapter_dirs:
                            adapter_dirs.append(ad_parent)
                    if adapter_dirs:
                        break
                except Exception:
                    continue

    # Highest step wins; on equal step, matching model_tag and active working_dir win over read-only /kaggle/input
    checkpoint_dirs.sort(
        key=lambda p: (
            _ckpt_step_num(p),
            1 if _has_explicit_model_tag(p, preferred_tag) else 0,
            1 if _is_subpath(p, work_root) else 0,
            p,
        )
    )
    # Final exported adapter directories win over intermediate checkpoint-* folders
    adapter_dirs.sort(
        key=lambda p: (
            1 if os.path.basename(p).startswith("checkpoint-") else 0,
            0 if _has_explicit_model_tag(p, preferred_tag) else 1,
            0 if _is_subpath(p, work_root) else 1,
            p,
        )
    )
    return {
        "latest_checkpoint": checkpoint_dirs[-1] if checkpoint_dirs else None,
        "adapter_dir": adapter_dirs[0] if adapter_dirs else None,
    }


def resolve_dataset_files(
    train_override: Optional[str] = None,
    val_override: Optional[str] = None,
    search_roots: Optional[list[str]] = None,
    extract_dir: Optional[str] = None,
) -> tuple[Optional[str], Optional[str]]:
    """
    Self-healing recursive dataset locator prioritizing 15K golden dataset:
    1. Explicit CLI / env override.
    2. Recursive scan across /kaggle/input/**, /kaggle/working/**, and project workspace.
    3. Automatic extraction from vietlaw_dataset_gold_15k_kaggle.zip if mounted compressed.
    """
    t_cand = train_override or os.environ.get("VIETLAW_TRAIN_PATH")
    v_cand = val_override or os.environ.get("VIETLAW_VAL_PATH")
    resolved_train = t_cand if (t_cand and Path(t_cand).exists()) else None
    resolved_val = v_cand if (v_cand and Path(v_cand).exists()) else None

    roots = (
        _sanitize_search_roots(search_roots)
        if search_roots is not None
        else _default_search_roots(prefer_working_first=False)
    )
    resolved_extract_dir = extract_dir or f"{_get_working_root()}/extracted_vietlaw_15k"

    train_filenames = [
        "sft_vietlaw_gold_15k_train.json",
        "sft_vietlaw_enriched_train.json",
        "sft_vietlaw_gold_train.json",
    ]
    val_filenames = [
        "sft_vietlaw_gold_15k_val.json",
        "sft_vietlaw_gold_val.json",
    ]

    def _scan_for(filenames: list[str]) -> Optional[str]:
        for fname in filenames:
            for root in roots:
                if not os.path.exists(root):
                    continue
                matches = glob.glob(os.path.join(root, "**", fname), recursive=True)
                if matches:
                    matches.sort(
                        key=lambda p: (
                            1 if "loop_runs" in {s.lower() for s in Path(os.path.relpath(p, root)).parts} else 0,
                            0 if "dataset_gold" in {s.lower() for s in Path(os.path.relpath(p, root)).parts} else 1,
                            p,
                        )
                    )
                    return matches[0]
        return None

    if not resolved_train:
        resolved_train = _scan_for(train_filenames)
    if not resolved_val:
        resolved_val = _scan_for(val_filenames)

    if not resolved_train:
        zip_candidates: list[str] = []
        for root in roots:
            if not os.path.exists(root):
                continue
            zip_candidates.extend(sorted(glob.glob(os.path.join(root, "**", "*.zip"), recursive=True)))
        # Prioritize 15K golden dataset archives deterministically regardless of OS inode order
        zip_candidates.sort(
            key=lambda p: (
                0 if "15k" in os.path.basename(p).lower() else 1,
                0 if "vietlaw" in os.path.basename(p).lower() else 1,
                p,
            )
        )
        for zp in zip_candidates:
            try:
                with zipfile.ZipFile(zp, "r") as zf:
                    member_basenames = {Path(m).name for m in zf.namelist()}
                    if not (member_basenames & set(train_filenames)):
                        continue
                    _safe_extract_zip(zf, resolved_extract_dir)
                for fname in train_filenames:
                    m = sorted(glob.glob(os.path.join(resolved_extract_dir, "**", fname), recursive=True))
                    if m:
                        resolved_train = m[0]
                        break
                for fname in val_filenames:
                    m = sorted(glob.glob(os.path.join(resolved_extract_dir, "**", fname), recursive=True))
                    if m and not resolved_val:
                        resolved_val = m[0]
                        break
                if resolved_train:
                    break
            except Exception:
                continue

    return resolved_train, resolved_val


def cleanup_intermediate_weights(
    output_dir: Optional[str] = None,
    extra_temp_dirs: Optional[list[str]] = None,
    keep_latest_checkpoint: bool = False,
) -> dict:
    """
    Kaggle 20GB Disk Quota Hygiene:
    - When training completes (`keep_latest_checkpoint=False`), purges all intermediate Trainer
      `checkpoint-*` directories and temporary staging folders right after the LoRA adapter is archived.
    - When `SafeTimeBudgetCallback` halts mid-epoch (`keep_latest_checkpoint=True`), preserves ONLY
      the single highest-step `checkpoint-<N>` (~180-400MB in 8-bit QLoRA) while purging older
      checkpoints and temporary dataset extraction folders so Session 2 resumes seamlessly.
    """
    work_root = _get_working_root()
    eff_output_dir = output_dir if output_dir is not None else f"{work_root}/qwen{MODEL_TAG}_vietlaw_output"
    eff_temp_dirs = (
        extra_temp_dirs
        if extra_temp_dirs is not None
        else [f"{work_root}/extracted_vietlaw_15k", f"{work_root}/extracted_lora"]
    )

    removed_checkpoints = 0
    removed_temp_dirs = 0
    kept_checkpoint: Optional[str] = None

    if eff_output_dir and os.path.exists(eff_output_dir):
        ckpts = [
            p
            for p in glob.glob(os.path.join(eff_output_dir, "checkpoint-*"))
            if os.path.isdir(p)
        ]
        ckpts.sort(key=lambda p: (_ckpt_step_num(p), p))
        if keep_latest_checkpoint and ckpts:
            kept_checkpoint = ckpts[-1]
            for old_ckpt in ckpts[:-1]:
                shutil.rmtree(old_ckpt, ignore_errors=True)
                removed_checkpoints += 1
        else:
            for ckpt in ckpts:
                shutil.rmtree(ckpt, ignore_errors=True)
                removed_checkpoints += 1
            shutil.rmtree(eff_output_dir, ignore_errors=True)

    for td in eff_temp_dirs:
        if td and os.path.exists(td):
            shutil.rmtree(td, ignore_errors=True)
            removed_temp_dirs += 1

    gc.collect()
    return {
        "removed_checkpoints": removed_checkpoints,
        "removed_temp_dirs": removed_temp_dirs,
        "kept_checkpoint": kept_checkpoint,
    }


def sync_stage1_wrapper_notebook(
    notebook_path: Path = DEFAULT_STAGE1_NOTEBOOK_PATH,
    trainer_script_path: Optional[Path] = None,
    model_tag: Optional[str] = None,
) -> dict:
    """
    Build/synchronize Stage 1 2-cell turnkey Kaggle wrapper notebook (`03_qlora_vietlaw_15k_7b_stage1.ipynb`
    or `03_qlora_vietlaw_15k_3b_stage1.ipynb`) embedding a SHA-256-verified zlib+base64 self-healing copy
    of `train_qwen7b_kaggle.py`.
    """
    src_script = (trainer_script_path or Path(__file__)).resolve()
    script_bytes = src_script.read_bytes()
    script_sha256 = hashlib.sha256(script_bytes).hexdigest()
    compressed_b64 = base64.b64encode(zlib.compress(script_bytes, level=9)).decode("ascii")
    b64_chunks = [compressed_b64[i : i + 96] for i in range(0, len(compressed_b64), 96)]

    if model_tag is not None:
        eff_tag = "3b" if str(model_tag).strip().lower() == "3b" else "7b"
    else:
        eff_tag = "3b" if "3b" in notebook_path.name.lower() else "7b"

    upper_tag = eff_tag.upper()
    default_base_model = "Qwen/Qwen2.5-3B-Instruct" if eff_tag == "3b" else "Qwen/Qwen2.5-7B-Instruct"
    stage1_nb_name = f"03_qlora_vietlaw_15k_{eff_tag}_stage1.ipynb"
    stage2_nb_name = f"04_merge_and_quantize_{eff_tag}_stage2.ipynb"
    gguf_out_name = f"vietlaw_lora_{eff_tag}.gguf"
    adapter_zip_name = f"vietlaw_lora_adapter_{eff_tag}.zip"
    gguf_size_hint = "~60MB" if eff_tag == "3b" else "~81MB"
    t4_runtime_hint = (
        "`max_seq_len=2048`, `train_batch=1`, `eval_batch=1`, `grad_accum=16`, `save_steps=50`, `epochs=1.0` (~3.5-5.0h, ~5.5GB VRAM)"
        if eff_tag == "3b"
        else "`max_seq_len=2048`, `train_batch=1`, `eval_batch=1`, `grad_accum=16`, `save_steps=50`, `epochs=1.0`, `SafeTimeBudget=8.5h`"
    )

    md_lines = [
        f"# VIETLAWASSIST UNIFIED — STAGE 1: QWEN2.5-{upper_tag} QLORA 15K TURNKEY WRAPPER\n",
        "### Khoa Công nghệ Thông tin — Trường Đại học Bách Khoa (Đại học Đà Nẵng)\n",
        "\n",
        "| Hạng mục | Cấu hình Phiên bản Hiện hành (15K Gold SFT) |\n",
        "| :--- | :--- |\n",
        "| **Gói dữ liệu chuẩn Kaggle** | `academic_governance/dataset_gold/vietlaw_dataset_gold_15k_kaggle.zip` |\n",
        "| **Phân chia tập dữ liệu** | `sft_vietlaw_gold_15k_train.json` (12.000 mẫu) + `sft_vietlaw_gold_15k_val.json` (3.000 mẫu) |\n",
        "| **Kịch bản huấn luyện gốc** | `academic_governance/scripts/train_qwen7b_kaggle.py` (`CUDA_VISIBLE_DEVICES=0` cô lập) |\n",
        f"| **Mô hình nền & Kỹ thuật** | `{default_base_model}` — 4-bit NF4 QLoRA + ChatML Response Loss Masking (`-100`) + EOS Pinning |\n",
        f"| **Tham số tối ưu Tesla T4** | {t4_runtime_hint} |\n",
        f"| **Notebook Stage 2 kế tiếp** | `academic_governance/notebooks/{stage2_nb_name}` (CPU ~30s xuất `{gguf_out_name}` {gguf_size_hint}) |\n",
        "| **Notebook tái tạo biểu đồ IEEE** | `academic_governance/notebooks/05_ieee_training_dynamics_and_loss_figures.ipynb` (300 DPI PNG + PDF) |\n",
        "\n",
        "---\n",
        "### QUY TRÌNH 4 BƯỚC TURNKEY TRÊN KAGGLE (CHỐNG DEADLOCK T4x2, CHỐNG OOM & HỖ TRỢ NỐI PHIÊN)\n",
        "1. **Tạo Dataset:** Tải tệp `vietlaw_dataset_gold_15k_kaggle.zip` lên Kaggle Datasets (hoặc kéo thả 2 tệp `sft_vietlaw_gold_15k_train.json` và `sft_vietlaw_gold_15k_val.json` — Notebook có cơ chế tự khôi phục `train_qwen7b_kaggle.py` chuẩn SHA-256).\n",
        f"2. **Import Notebook:** Vào Kaggle Code -> **File -> Import Notebook** -> Chọn tệp `{stage1_nb_name}`.\n",
        "3. **Gắn Input & Cấu hình:** Bấm **+ Add Input** gắn Dataset 15K vừa tạo; bật **Accelerator: GPU T4 x2** (hoặc P100) và **Internet: ON**.\n",
        f"4. **Chạy Tự Động:** Bấm **Save Version -> Save & Run All (Commit)**. Checkpoint được lưu mỗi `50` bước (`save_total_limit=2`). Nếu chạm ngưỡng an toàn `8.5h`, hệ thống tự bảo toàn `checkpoint-*` mới nhất để nối tiếp Phiên 2 (tự tắt `--group-by-length` khi resume để giữ chuẩn thứ tự bước); hỗ trợ train kế thừa qua `VIETLAW_INIT_ADAPTER` (`lr=5e-5`). Khi hoàn tất 100%, chuyển sang `{stage2_nb_name}` hoặc tải `{adapter_zip_name}` về máy chạy `convert_lora_local.py --model {eff_tag}`.\n",
    ]

    model_bootstrap_lines = (
        [
            'os.environ.setdefault("VIETLAW_MODEL_TAG", "3b")\n',
            'if os.environ.get("VIETLAW_MODEL_TAG", "").strip().lower() == "3b":\n',
            '    os.environ.setdefault("VIETLAW_BASE_MODEL", "Qwen/Qwen2.5-3B-Instruct")\n',
            "\n",
        ]
        if eff_tag == "3b"
        else []
    )

    cell1_lines = [
        "# ==============================================================================\n",
        "# CELL 1: PREFLIGHT, CÀI ĐẶT THƯ VIỆN & ĐỊNH VỊ TỰ PHỤC HỒI TRAIN_QWEN7B_KAGGLE.PY\n",
        "# Nguyên tắc: Tuyệt đối không import torch ở tiến trình Jupyter cha để giữ 100% VRAM GPU 0\n",
        "# ==============================================================================\n",
        "import base64\n",
        "import glob\n",
        "import hashlib\n",
        "import json\n",
        "import os\n",
        "import shutil\n",
        "import subprocess\n",
        "import sys\n",
        "import time\n",
        "import zipfile\n",
        "import zlib\n",
        "from pathlib import Path\n",
        "\n",
        *model_bootstrap_lines,
        f'EMBEDDED_TRAINER_SHA256 = "{script_sha256}"\n',
        "EMBEDDED_TRAINER_ZLIB_B64 = (\n",
        *[f'    "{chunk}"\n' for chunk in b64_chunks],
        ")\n",
        "\n",
        'WORK_DIR = Path(os.environ.get("VIETLAW_WORKING_DIR", "/kaggle/working")).resolve()\n',
        "WORK_DIR.mkdir(parents=True, exist_ok=True)\n",
        'STAGED_SCRIPT = WORK_DIR / "train_qwen7b_kaggle.py"\n',
        "\n",
        "# 1. Kiểm tra GPU bằng nvidia-smi (0 MB VRAM overhead trên tiến trình Jupyter cha)\n",
        'if os.environ.get("VIETLAW_ALLOW_CPU_PREFLIGHT", "0") != "1":\n',
        '    smi_bin = shutil.which("nvidia-smi")\n',
        "    if not smi_bin:\n",
        "        raise RuntimeError(\n",
        '            "[FAIL] Không phát hiện GPU NVIDIA (nvidia-smi). "\n',
        '            "Vui lòng chọn Accelerator -> GPU T4 x2 trong mục Settings của Kaggle!"\n',
        "        )\n",
        "    smi_res = subprocess.run(\n",
        '        [smi_bin, "--query-gpu=index,name,memory.total", "--format=csv,noheader"],\n',
        "        capture_output=True,\n",
        "        text=True,\n",
        "        check=False,\n",
        "    )\n",
        "    if smi_res.returncode != 0 or not smi_res.stdout.strip():\n",
        '        raise RuntimeError(f"[FAIL] Lỗi truy vấn GPU nvidia-smi: {smi_res.stderr or smi_res.stdout}")\n',
        "    for gpu_line in smi_res.stdout.strip().splitlines():\n",
        '        print(f"[OK] Phát hiện GPU: {gpu_line.strip()}", flush=True)\n',
        "\n",
        "# 2. Cài đặt thư viện QLoRA 4-bit (khóa trần major version & bảo toàn bản torch CUDA gốc của Kaggle)\n",
        'if os.environ.get("VIETLAW_SKIP_PIP", "0") != "1":\n',
        "    pip_cmd = [\n",
        "        sys.executable,\n",
        '        "-m",\n',
        '        "pip",\n',
        '        "install",\n',
        '        "-q",\n',
        '        "--no-warn-conflicts",\n',
        '        "--upgrade",\n',
        '        "--upgrade-strategy",\n',
        '        "only-if-needed",\n',
        '        "transformers>=4.45.0,<5.0.0",\n',
        '        "peft>=0.13.0,<1.0.0",\n',
        '        "bitsandbytes>=0.44.0",\n',
        '        "accelerate>=0.34.0,<2.0.0",\n',
        '        "datasets>=2.20.0,<4.0.0",\n',
        '        "sentencepiece>=0.2.0",\n',
        '        "protobuf>=3.20.3",\n',
        "    ]\n",
        '    print("[INFO] Đang kiểm tra và cài đặt thư viện QLoRA...", flush=True)\n',
        "    last_pip_err = \"\"\n",
        "    pip_ok = False\n",
        "    for attempt in (1, 2):\n",
        "        pip_res = subprocess.run(pip_cmd, capture_output=True, text=True, check=False)\n",
        "        if pip_res.returncode == 0:\n",
        "            pip_ok = True\n",
        "            break\n",
        "        last_pip_err = (pip_res.stderr or pip_res.stdout or \"\").strip()\n",
        "        if attempt == 1:\n",
        "            time.sleep(4)\n",
        "    if pip_ok:\n",
        '        print("[OK] Thư viện QLoRA đã sẵn sàng.", flush=True)\n',
        "    else:\n",
        "        probe_res = subprocess.run(\n",
        '            [sys.executable, "-c", "import transformers, peft, bitsandbytes, accelerate, datasets"],\n',
        "            capture_output=True,\n",
        "            text=True,\n",
        "            check=False,\n",
        "        )\n",
        "        if probe_res.returncode == 0:\n",
        "            print(\n",
        '                "[WARN] Không kết nối được PyPI nhưng các gói QLoRA đã có sẵn trong image Kaggle; tiếp tục thực thi.",\n',
        "                flush=True,\n",
        "            )\n",
        "        else:\n",
        "            raise RuntimeError(\n",
        '                "[FAIL] Không thể cài đặt thư viện QLoRA qua pip! "\n',
        '                "Hãy kiểm tra mục Settings -> Internet -> bật ON trên Kaggle. "\n',
        '                f"Chi tiết: {last_pip_err}"\n',
        "            )\n",
        "\n",
        "# 3. Định vị tự phục hồi train_qwen7b_kaggle.py (Input Dataset / Zip / Repo / Embedded SHA-256 Fallback)\n",
        'custom_roots = os.environ.get("VIETLAW_SEARCH_ROOTS", "").strip()\n',
        "if custom_roots:\n",
        "    raw_roots = [r.strip() for r in custom_roots.split(os.pathsep) if r.strip()]\n",
        "else:\n",
        '    raw_roots = ["/kaggle/input", str(WORK_DIR)]\n',
        "    for anc in (Path.cwd(), Path.cwd().parent, Path.cwd().parent.parent):\n",
        "        resolved_anc = anc.resolve()\n",
        '        if resolved_anc != Path(resolved_anc.anchor) and (resolved_anc / "academic_governance").is_dir():\n',
        "            raw_roots.append(str(resolved_anc))\n",
        "\n",
        "search_roots = []\n",
        "for r in raw_roots:\n",
        "    try:\n",
        "        rp = Path(r).resolve()\n",
        "        if rp == Path(rp.anchor):\n",
        "            continue\n",
        "    except OSError:\n",
        "        pass\n",
        "    if r not in search_roots:\n",
        "        search_roots.append(r)\n",
        "\n",
        "found_script = None\n",
        "for root in search_roots:\n",
        "    if not os.path.exists(root):\n",
        "        continue\n",
        '    matches = glob.glob(os.path.join(root, "**", "train_qwen7b_kaggle.py"), recursive=True)\n',
        "    matches.sort(\n",
        "        key=lambda p: (\n",
        '            1 if "loop_runs" in {s.lower() for s in Path(os.path.relpath(p, root)).parts} else 0,\n',
        '            1 if (Path(p).parent / "stage1_preflight_manifest.json").exists() else 0,\n',
        "            0\n",
        "            if (\n",
        '                (Path(p).parent / "sft_vietlaw_gold_15k_train.json").exists()\n',
        '                or bool({"scripts", "dataset_gold"} & {s.lower() for s in Path(os.path.relpath(p, root)).parts})\n',
        '                or "15k" in p.lower()\n',
        "            )\n",
        "            else 1,\n",
        "            p,\n",
        "        )\n",
        "    )\n",
        "    for cand in matches:\n",
        "        cand_path = Path(cand).resolve()\n",
        "        if cand_path != STAGED_SCRIPT:\n",
        "            found_script = cand_path\n",
        "            break\n",
        "    if found_script:\n",
        "        break\n",
        "\n",
        'extract_dir = WORK_DIR / "extracted_vietlaw_15k"\n',
        "if not found_script:\n",
        "    zip_candidates = []\n",
        "    for root in search_roots:\n",
        "        if os.path.exists(root):\n",
        '            zip_candidates.extend(sorted(glob.glob(os.path.join(root, "**", "*.zip"), recursive=True)))\n',
        '    zip_candidates.sort(key=lambda p: (0 if "15k" in os.path.basename(p).lower() else 1, p))\n',
        "    for zp in zip_candidates:\n",
        "        try:\n",
        '            with zipfile.ZipFile(zp, "r") as zf:\n',
        '                if any(Path(n).name == "train_qwen7b_kaggle.py" for n in zf.namelist()):\n',
        "                    dest_root = extract_dir.resolve()\n",
        "                    dest_root.mkdir(parents=True, exist_ok=True)\n",
        "                    for member in zf.infolist():\n",
        "                        target_p = (dest_root / member.filename).resolve()\n",
        "                        if target_p != dest_root and dest_root not in target_p.parents:\n",
        '                            raise ValueError(f"Unsafe zip member rejected: {member.filename}")\n',
        "                    zf.extractall(dest_root)\n",
        "                    extracted_matches = sorted(\n",
        '                        glob.glob(str(extract_dir / "**" / "train_qwen7b_kaggle.py"), recursive=True)\n',
        "                    )\n",
        "                    if extracted_matches:\n",
        "                        found_script = Path(extracted_matches[0]).resolve()\n",
        '                        print(f"[OK] Đã giải nén gói dữ liệu Kaggle từ: {zp}", flush=True)\n',
        "                        break\n",
        "        except zipfile.BadZipFile:\n",
        "            continue\n",
        "\n",
        "if not found_script and STAGED_SCRIPT.exists():\n",
        "    found_script = STAGED_SCRIPT\n",
        "\n",
        'if not found_script and os.environ.get("VIETLAW_DISABLE_EMBEDDED_FALLBACK", "0") != "1":\n',
        '    explicit_train = os.environ.get("VIETLAW_TRAIN_PATH", "").strip()\n',
        "    has_attached_dataset = bool(explicit_train and Path(explicit_train).exists())\n",
        "    if not has_attached_dataset:\n",
        "        ds_patterns = (\n",
        '            "sft_vietlaw_gold_15k_train.json",\n',
        '            "sft_vietlaw_enriched_train.json",\n',
        '            "sft_vietlaw_gold_train.json",\n',
        '            "*vietlaw*.zip",\n',
        "        )\n",
        "        for root in search_roots:\n",
        "            if not os.path.exists(root):\n",
        "                continue\n",
        "            if any(glob.glob(os.path.join(root, \"**\", pat), recursive=True) for pat in ds_patterns):\n",
        "                has_attached_dataset = True\n",
        "                break\n",
        "    if has_attached_dataset:\n",
        "        recovered_bytes = zlib.decompress(base64.b64decode(EMBEDDED_TRAINER_ZLIB_B64.encode(\"ascii\")))\n",
        "        recovered_sha = hashlib.sha256(recovered_bytes).hexdigest()\n",
        "        if recovered_sha != EMBEDDED_TRAINER_SHA256:\n",
        '            raise RuntimeError("[FAIL] Lỗi kiểm tra toàn vẹn SHA-256 của kịch bản nhúng dự phòng!")\n',
        "        STAGED_SCRIPT.write_bytes(recovered_bytes)\n",
        "        found_script = STAGED_SCRIPT\n",
        "        print(\n",
        '            "[WARN] Không tìm thấy train_qwen7b_kaggle.py trong Dataset; "\n',
        '            "đã tự động khôi phục bản gốc nhúng sẵn trong Notebook (SHA-256 verified).",\n',
        "            flush=True,\n",
        "        )\n",
        "\n",
        "if not found_script or not found_script.exists():\n",
        "    raise FileNotFoundError(\n",
        '        "[FAIL] Khong tim thay train_qwen7b_kaggle.py va tap du lieu trong /kaggle/input/ hoac workspace! "\n',
        "        \"Hay bam '+ Add Input' tren Kaggle va gan goi 'vietlaw_dataset_gold_15k_kaggle.zip'.\"\n",
        "    )\n",
        "\n",
        "if found_script != STAGED_SCRIPT:\n",
        "    shutil.copy2(found_script, STAGED_SCRIPT)\n",
        'print(f"[OK] Đã sẵn sàng kịch bản huấn luyện tại: {STAGED_SCRIPT} (nguồn: {found_script})", flush=True)\n',
        "\n",
        "# 4. Gọi train_qwen7b_kaggle.py --preflight-check trong tiến trình cô lập để xác thực Dataset 15K\n",
        "effective_roots = list(search_roots)\n",
        "if extract_dir.exists() and str(extract_dir) not in effective_roots:\n",
        "    effective_roots.append(str(extract_dir))\n",
        "\n",
        "preflight_env = os.environ.copy()\n",
        'preflight_env["CUDA_VISIBLE_DEVICES"] = "0"\n',
        'preflight_env["PYTHONUNBUFFERED"] = "1"\n',
        'preflight_env["VIETLAW_WORKING_DIR"] = str(WORK_DIR)\n',
        'preflight_env["VIETLAW_SEARCH_ROOTS"] = os.pathsep.join(effective_roots)\n',
        'if preflight_env.get("VIETLAW_MODEL_TAG", "").strip().lower() == "3b":\n',
        '    preflight_env.setdefault("VIETLAW_BASE_MODEL", "Qwen/Qwen2.5-3B-Instruct")\n',
        "\n",
        'preflight_cmd = [sys.executable, str(STAGED_SCRIPT), "--preflight-check"]\n',
        'if preflight_env.get("VIETLAW_BASE_MODEL"):\n',
        '    preflight_cmd.extend(["--base-model", preflight_env["VIETLAW_BASE_MODEL"]])\n',
        "\n",
        "preflight_res = subprocess.run(\n",
        "    preflight_cmd,\n",
        "    env=preflight_env,\n",
        "    capture_output=True,\n",
        "    text=True,\n",
        '    encoding="utf-8",\n',
        '    errors="replace",\n',
        "    check=False,\n",
        ")\n",
        "if preflight_res.stdout:\n",
        "    print(preflight_res.stdout.strip(), flush=True)\n",
        "if preflight_res.returncode != 0:\n",
        "    if preflight_res.stderr:\n",
        "        print(preflight_res.stderr.strip(), file=sys.stderr, flush=True)\n",
        '    raise RuntimeError(f"[FAIL] Preflight check that bai (exit code {preflight_res.returncode}).")\n',
        "\n",
        'manifest_path = WORK_DIR / "stage1_preflight_manifest.json"\n',
        "if not manifest_path.exists():\n",
        '    raise FileNotFoundError(f"[FAIL] Thiếu tệp manifest preflight: {manifest_path}")\n',
        'preflight_info = json.loads(manifest_path.read_text(encoding="utf-8"))\n',
        "print(\n",
        '    f"[OK] Xác thực hoàn tất: train={preflight_info[\'train_count\']} mẫu | "\n',
        '    f"val={preflight_info[\'val_count\']} mẫu | model={preflight_info[\'base_model\']} | "\n',
        '    f"epochs={preflight_info[\'epochs\']} | max_seq_len={preflight_info[\'max_seq_len\']} | "\n',
        '    f"resume_ckpt={preflight_info.get(\'latest_checkpoint\') or \'None\'}",\n',
        "    flush=True,\n",
        ")\n",
    ]

    cell2_lines = [
        "# ==============================================================================\n",
        "# CELL 2: KÍCH HOẠT TIẾN TRÌNH CÔ LẬP CUDA_VISIBLE_DEVICES=0 TRAIN_QWEN7B_KAGGLE.PY\n",
        "# Tương đương CLI cô lập: CUDA_VISIBLE_DEVICES=0 python /kaggle/working/train_qwen7b_kaggle.py\n",
        "# Chống 100% DataParallel + NF4 Deadlock trên Kaggle Tesla T4 x2 & kiểm tra mã thoát\n",
        "# ==============================================================================\n",
        "import json\n",
        "import os\n",
        "import subprocess\n",
        "import sys\n",
        "import time\n",
        "from pathlib import Path\n",
        "\n",
        *model_bootstrap_lines,
        'WORK_DIR = Path(os.environ.get("VIETLAW_WORKING_DIR", "/kaggle/working")).resolve()\n',
        'STAGED_SCRIPT = WORK_DIR / "train_qwen7b_kaggle.py"\n',
        'MANIFEST_PATH = WORK_DIR / "stage1_preflight_manifest.json"\n',
        "\n",
        "if not STAGED_SCRIPT.exists():\n",
        "    raise FileNotFoundError(\n",
        '        f"[FAIL] Không tìm thấy {STAGED_SCRIPT}. Vui lòng chạy Cell 1 (Preflight) trước!"\n',
        "    )\n",
        "\n",
        "manifest = {}\n",
        "if MANIFEST_PATH.exists():\n",
        '    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))\n',
        "\n",
        f'model_tag = os.environ.get("VIETLAW_MODEL_TAG", manifest.get("model_tag", "{eff_tag}")).strip().lower() or "{eff_tag}"\n',
        "base_model = os.environ.get(\n",
        '    "VIETLAW_BASE_MODEL",\n',
        '    manifest.get("base_model", "Qwen/Qwen2.5-3B-Instruct" if model_tag == "3b" else "Qwen/Qwen2.5-7B-Instruct"),\n',
        ")\n",
        'max_seq_len = int(os.environ.get("VIETLAW_MAX_SEQ_LEN", manifest.get("max_seq_len", 2048)))\n',
        'max_train_hours = float(os.environ.get("VIETLAW_MAX_TRAIN_HOURS", manifest.get("max_train_hours", 8.5)))\n',
        'init_adapter = os.environ.get("VIETLAW_INIT_ADAPTER", manifest.get("init_adapter") or "").strip()\n',
        'learning_rate = os.environ.get("VIETLAW_LEARNING_RATE", "").strip()\n',
        'group_by_length_env = os.environ.get("VIETLAW_GROUP_BY_LENGTH", "").strip().lower()\n',
        "\n",
        "cmd = [\n",
        "    sys.executable,\n",
        "    str(STAGED_SCRIPT),\n",
        '    "--base-model",\n',
        "    str(base_model),\n",
        '    "--max-seq-len",\n',
        "    str(max_seq_len),\n",
        '    "--max-train-hours",\n',
        "    str(max_train_hours),\n",
        "]\n",
        'if init_adapter:\n',
        '    cmd.extend(["--init-adapter", init_adapter])\n',
        'if learning_rate:\n',
        '    cmd.extend(["--learning-rate", learning_rate])\n',
        'if group_by_length_env in ("1", "true", "yes", "on"):\n',
        '    cmd.append("--group-by-length")\n',
        'elif group_by_length_env in ("0", "false", "no", "off"):\n',
        '    cmd.append("--no-group-by-length")\n',
        'if manifest.get("train_path"):\n',
        '    cmd.extend(["--train-file", str(manifest["train_path"])])\n',
        'if manifest.get("val_path"):\n',
        '    cmd.extend(["--val-file", str(manifest["val_path"])])\n',
        'if os.environ.get("VIETLAW_EPOCHS"):\n',
        '    cmd.extend(["--epochs", str(os.environ["VIETLAW_EPOCHS"])])\n',
        'elif manifest.get("epochs") is not None:\n',
        '    cmd.extend(["--epochs", str(manifest["epochs"])])\n',
        "\n",
        'if os.environ.get("VIETLAW_STAGE1_DRY_RUN", "0") == "1":\n',
        '    cmd.append("--preflight-check")\n',
        "\n",
        "child_env = os.environ.copy()\n",
        'child_env["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"\n',
        'child_env["CUDA_VISIBLE_DEVICES"] = "0"\n',
        'child_env["PYTHONUNBUFFERED"] = "1"\n',
        'child_env["TOKENIZERS_PARALLELISM"] = "false"\n',
        'child_env["OMP_NUM_THREADS"] = "1"\n',
        'child_env["MKL_NUM_THREADS"] = "1"\n',
        'child_env["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"\n',
        'child_env["VIETLAW_MODEL_TAG"] = model_tag\n',
        'child_env["VIETLAW_WORKING_DIR"] = str(WORK_DIR)\n',
        'if manifest.get("search_roots") and not child_env.get("VIETLAW_SEARCH_ROOTS"):\n',
        '    child_env["VIETLAW_SEARCH_ROOTS"] = os.pathsep.join(str(r) for r in manifest["search_roots"])\n',
        "\n",
        'print("=" * 80, flush=True)\n',
        'print(f"[INFO] Khởi chạy tiến trình QLoRA cô lập (CUDA_VISIBLE_DEVICES=0): {\' \'.join(cmd)}", flush=True)\n',
        'print("=" * 80, flush=True)\n',
        "\n",
        "t0 = time.monotonic()\n",
        "with subprocess.Popen(\n",
        "    cmd,\n",
        "    env=child_env,\n",
        "    stdout=subprocess.PIPE,\n",
        "    stderr=subprocess.STDOUT,\n",
        "    text=True,\n",
        '    encoding="utf-8",\n',
        '    errors="replace",\n',
        "    bufsize=1,\n",
        ") as proc:\n",
        "    if proc.stdout is not None:\n",
        "        for line in proc.stdout:\n",
        '            print(line, end="", flush=True)\n',
        "    return_code = proc.wait()\n",
        "\n",
        "elapsed_min = (time.monotonic() - t0) / 60.0\n",
        "if return_code != 0:\n",
        "    raise RuntimeError(\n",
        '        f"[FAIL] Tien trinh train_qwen7b_kaggle.py ket thuc voi ma loi {return_code} sau {elapsed_min:.2f} phut!"\n',
        "    )\n",
        "\n",
        'if os.environ.get("VIETLAW_STAGE1_DRY_RUN", "0") != "1":\n',
        '    adapter_dir = WORK_DIR / f"qwen{model_tag}_vietlaw_adapter"\n',
        '    adapter_cfg = adapter_dir / "adapter_config.json"\n',
        '    adapter_zip = WORK_DIR / f"vietlaw_lora_adapter_{model_tag}.zip"\n',
        '    loss_json = WORK_DIR / "loss_history.json"\n',
        "\n",
        "    for req_artifact in (adapter_cfg, adapter_zip, loss_json):\n",
        "        if not req_artifact.exists():\n",
        '            raise FileNotFoundError(f"[FAIL] Thieu tep dau ra bat buoc sau huan luyen: {req_artifact}")\n',
        "\n",
        '    loss_info = json.loads(loss_json.read_text(encoding="utf-8"))\n',
        "    zip_mb = adapter_zip.stat().st_size / (1024 * 1024)\n",
        '    print("=" * 80, flush=True)\n',
        '    if loss_info.get("halted_by_time_budget") or loss_info.get("completed") is False:\n',
        "        print(\n",
        '            f"[WARN] ĐÃ TẠM DỪNG AN TOÀN THEO NGÂN SÁCH THỜI GIAN TẠI STEP "\n',
        '            f"{loss_info.get(\'global_step\', \'?\')}/{loss_info.get(\'max_steps\', \'?\')} ({elapsed_min:.2f} PHÚT).",\n',
        "            flush=True,\n",
        "        )\n",
        '        print(f"[OK] Đã bảo toàn Checkpoint nối phiên: {loss_info.get(\'resume_checkpoint\')}", flush=True)\n',
        '        print(f"[OK] Đã xuất bản chụp LoRA Adapter tạm thời: {adapter_zip} ({zip_mb:.2f} MB)", flush=True)\n',
        "        print(\n",
        '            "[INFO] Để hoàn tất phần còn lại: Gắn Output của Phiên 1 vào Input của Phiên 2 và bấm Save & Run All.",\n',
        "            flush=True,\n",
        "        )\n",
        "    else:\n",
        '        print(f"[OK] HOÀN TẤT STAGE 1 TRONG {elapsed_min:.2f} PHÚT (EXIT CODE 0).", flush=True)\n',
        '        print(f"[OK] Thư mục LoRA Adapter : {adapter_dir}", flush=True)\n',
        '        print(f"[OK] Gói nén LoRA Adapter : {adapter_zip} ({zip_mb:.2f} MB)", flush=True)\n',
        '        print(f"[OK] Lịch sử hội tụ Loss  : {loss_json}", flush=True)\n',
        '        print(f"[INFO] Bước tiếp theo (Stage 2): Gắn Output của Notebook này vào 04_merge_and_quantize_{model_tag}_stage2.ipynb", flush=True)\n',
        '        print(f"       hoặc tải {adapter_zip.name} về máy chạy: python academic_governance/scripts/convert_lora_local.py --model {model_tag}", flush=True)\n',
        '        print("[INFO] Để xuất trọn bộ biểu đồ hội tụ chuẩn IEEE 300 DPI: chạy 05_ieee_training_dynamics_and_loss_figures.ipynb", flush=True)\n',
        '    print("=" * 80, flush=True)\n',
    ]

    nb_payload = {
        "cells": [
            {"cell_type": "markdown", "metadata": {}, "source": md_lines},
            {
                "cell_type": "code",
                "execution_count": None,
                "metadata": {},
                "outputs": [],
                "source": cell1_lines,
            },
            {
                "cell_type": "code",
                "execution_count": None,
                "metadata": {},
                "outputs": [],
                "source": cell2_lines,
            },
        ],
        "metadata": {
            "kaggle": {
                "accelerator": "nvidiaTeslaT4",
                "dataSources": [],
                "isGpuEnabled": True,
                "isInternetEnabled": True,
                "language": "python",
                "sourceType": "notebook",
            },
            "kernelspec": {
                "display_name": "Python 3",
                "language": "python",
                "name": "python3",
            },
            "language_info": {"name": "python"},
        },
        "nbformat": 4,
        "nbformat_minor": 4,
    }
    notebook_path.parent.mkdir(parents=True, exist_ok=True)
    notebook_path.write_text(json.dumps(nb_payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return {
        "notebook_path": str(notebook_path),
        "model_tag": eff_tag,
        "base_model": default_base_model,
        "embedded_trainer_sha256": script_sha256,
        "size_kb": round(notebook_path.stat().st_size / 1024, 2),
    }


def sync_all_stage1_wrapper_notebooks(trainer_script_path: Optional[Path] = None) -> dict[str, dict]:
    """Synchronize both 7B and 3B Stage 1 turnkey wrapper notebooks from the single trainer script."""
    src_script = (trainer_script_path or Path(__file__)).resolve()
    info_7b = sync_stage1_wrapper_notebook(
        notebook_path=DEFAULT_STAGE1_7B_NOTEBOOK_PATH,
        trainer_script_path=src_script,
        model_tag="7b",
    )
    info_3b = sync_stage1_wrapper_notebook(
        notebook_path=DEFAULT_STAGE1_3B_NOTEBOOK_PATH,
        trainer_script_path=src_script,
        model_tag="3b",
    )
    return {"7b": info_7b, "3b": info_3b}


def package_kaggle_15k_zip(
    zip_path: Path = DEFAULT_15K_ZIP_PATH,
    gold_dir: Path = GOLD_DIR,
    sync_notebook: bool = True,
) -> dict:
    """
    Package standard Kaggle GPU T4 training bundle:
    academic_governance/dataset_gold/vietlaw_dataset_gold_15k_kaggle.zip
    containing 15K train/val/master JSONs, dataset-metadata.json, and train_qwen7b_kaggle.py.
    """
    script_self = Path(__file__).resolve()
    required_files = [
        gold_dir / "sft_vietlaw_gold_15k_train.json",
        gold_dir / "sft_vietlaw_gold_15k_val.json",
        gold_dir / "sft_vietlaw_gold_15k_master.json",
        gold_dir / "dataset-metadata.json",
        script_self,
    ]
    for fp in required_files:
        if not fp.exists():
            raise FileNotFoundError(f"Missing required artifact for Kaggle 15K bundle: {fp}")

    nb_sync_all = None
    if sync_notebook and HAS_LOCAL_REPO:
        nb_sync_all = sync_all_stage1_wrapper_notebooks(trainer_script_path=script_self)

    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for fp in required_files:
            zf.write(fp, arcname=fp.name)

    size_mb = round(zip_path.stat().st_size / (1024 * 1024), 3)
    with zipfile.ZipFile(zip_path, "r") as zf_check:
        bad_member = zf_check.testzip()
        members = zf_check.namelist()
    if bad_member is not None:
        raise RuntimeError(f"Corrupted member inside {zip_path}: {bad_member}")

    result = {
        "zip_path": str(zip_path),
        "size_mb": size_mb,
        "members": members,
    }
    if nb_sync_all:
        result["stage1_notebook"] = nb_sync_all["7b"]
        result["stage1_3b_notebook"] = nb_sync_all["3b"]
    return result


def select_default_epochs(train_sample_count: int, explicit_epochs: Optional[float] = None) -> float:
    """Smart epoch scaling for 15K dataset on single Kaggle T4 (12h session window + anti-overfitting)."""
    if explicit_epochs is not None:
        return float(explicit_epochs)
    env_ep = os.environ.get("VIETLAW_EPOCHS")
    if env_ep:
        return float(env_ep)
    if train_sample_count >= 10000:
        return 1.0
    if train_sample_count >= 5000:
        return 2.0
    return 4.0


def export_loss_history(
    log_history: list[dict],
    adapter_dir: Path,
    working_root: Path,
    base_model_name: str = BASE_MODEL_NAME,
    model_tag: str = MODEL_TAG,
    train_samples: int = 0,
    val_samples: int = 0,
    epochs: float = 1.0,
    max_seq_len: int = 2048,
    completed: bool = True,
    halted_by_time_budget: bool = False,
    global_step: int = 0,
    max_steps: int = 0,
    resume_checkpoint: Optional[str] = None,
) -> dict:
    """
    Persist training & validation loss curves before intermediate checkpoint-* directories
    are purged for 20GB Kaggle disk quota hygiene. Compatible with reconstruct_loss_curves.py.
    """
    raw_logs = list(log_history or [])
    train_loss = [
        {"step": int(entry["step"]), "loss": round(float(entry["loss"]), 4)}
        for entry in raw_logs
        if "loss" in entry and "step" in entry
    ]
    val_loss = [
        {
            "step": int(entry["step"]),
            "epoch": round(float(entry.get("epoch", idx + 1)), 2),
            "eval_loss": round(float(entry["eval_loss"]), 4),
        }
        for idx, entry in enumerate(raw_logs)
        if "eval_loss" in entry and "step" in entry
    ]
    payload = {
        "model_name": base_model_name,
        "model_tag": model_tag,
        "train_samples": int(train_samples),
        "val_samples": int(val_samples),
        "epochs": float(epochs),
        "max_seq_len": int(max_seq_len),
        "completed": bool(completed),
        "halted_by_time_budget": bool(halted_by_time_budget),
        "global_step": int(global_step),
        "max_steps": int(max_steps),
        "resume_checkpoint": resume_checkpoint,
        "train_loss": train_loss,
        "val_loss": val_loss,
        "raw_log_history": raw_logs,
    }
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    adapter_dir.mkdir(parents=True, exist_ok=True)
    (adapter_dir / "loss_history.json").write_text(serialized, encoding="utf-8")
    working_root.mkdir(parents=True, exist_ok=True)
    (working_root / "loss_history.json").write_text(serialized, encoding="utf-8")
    return payload


def resolve_group_by_length(
    explicit_flag: Optional[bool] = None,
    resume_checkpoint: Optional[str] = None,
) -> bool:
    """
    Enable `group_by_length` (~30% speedup) for fresh runs, while defaulting to False when
    resuming from a checkpoint (e.g. checkpoint-391) so step-skipping batch order stays exact.
    """
    if explicit_flag is not None:
        return bool(explicit_flag)
    env_val = os.environ.get("VIETLAW_GROUP_BY_LENGTH", "").strip().lower()
    if env_val in ("1", "true", "yes", "on"):
        return True
    if env_val in ("0", "false", "no", "off"):
        return False
    return False if resume_checkpoint else True


def select_learning_rate(
    explicit_lr: Optional[float] = None,
    init_adapter: Optional[str] = None,
) -> float:
    """Default to 5e-5 for incremental --init-adapter fine-tuning, 2e-4 for fresh QLoRA training."""
    if explicit_lr is not None:
        return float(explicit_lr)
    env_lr = os.environ.get("VIETLAW_LEARNING_RATE", "").strip()
    if env_lr:
        return float(env_lr)
    if init_adapter and str(init_adapter).strip():
        return 5e-5
    return 2e-4


def resolve_init_adapter_dir(
    init_adapter: Optional[str],
    work_root: str,
    active_tag: str,
) -> Optional[str]:
    """
    Resolve an initial LoRA adapter directory or .zip archive for incremental training (--init-adapter),
    validating adapter_config.json and rejecting cross-architecture (3B vs 7B) mismatches.
    """
    raw = (init_adapter or "").strip()
    if not raw:
        return None
    cand = Path(raw).expanduser().resolve()
    if not cand.exists():
        raise FileNotFoundError(f"Init adapter path not found: {cand}")

    resolved_dir: Optional[Path] = None
    if cand.is_file() and cand.suffix.lower() == ".zip":
        extract_target = Path(work_root) / "extracted_init_adapter"
        if extract_target.exists():
            shutil.rmtree(extract_target, ignore_errors=True)
        with zipfile.ZipFile(cand, "r") as zf:
            _safe_extract_zip(zf, str(extract_target))
        matches = sorted(glob.glob(os.path.join(str(extract_target), "**", "adapter_config.json"), recursive=True))
        if matches:
            resolved_dir = Path(matches[0]).parent
    elif cand.is_dir():
        if (cand / "adapter_config.json").exists():
            resolved_dir = cand
        else:
            matches = sorted(glob.glob(os.path.join(str(cand), "**", "adapter_config.json"), recursive=True))
            if matches:
                resolved_dir = Path(matches[0]).parent

    if not resolved_dir or not (resolved_dir / "adapter_config.json").exists():
        raise FileNotFoundError(f"Missing adapter_config.json inside init-adapter target: {cand}")

    try:
        cfg = json.loads((resolved_dir / "adapter_config.json").read_text(encoding="utf-8"))
        base_in_cfg = str(cfg.get("base_model_name_or_path", "")).lower()
        opposite_tag = "3b" if active_tag == "7b" else "7b"
        if opposite_tag in base_in_cfg:
            raise ValueError(
                f"Cross-architecture mismatch: init-adapter targets '{base_in_cfg}' but active model_tag is '{active_tag}'."
            )
    except ValueError:
        raise
    except Exception:
        pass

    return str(resolved_dir)


def run_preflight_check(
    train_file_override: Optional[str] = None,
    val_file_override: Optional[str] = None,
    base_model_name: str = BASE_MODEL_NAME,
    max_seq_len: int = int(os.environ.get("VIETLAW_MAX_SEQ_LEN", "2048")),
    epochs: Optional[float] = None,
    max_train_hours: float = float(os.environ.get("VIETLAW_MAX_TRAIN_HOURS", "8.5")),
    init_adapter: Optional[str] = None,
    learning_rate: Optional[float] = None,
    group_by_length: Optional[bool] = None,
) -> dict:
    """
    Fast zero-VRAM preflight check invoked by Cell 1 of 03_qlora_vietlaw_15k_7b_stage1.ipynb:
    resolves 15K train/val datasets, validates JSON sample integrity, checks checkpoint state,
    and writes stage1_preflight_manifest.json without initializing CUDA in the parent notebook.
    """
    work_root = Path(_get_working_root())
    train_path, val_path = resolve_dataset_files(train_file_override, val_file_override)
    if not train_path or not Path(train_path).exists():
        raise FileNotFoundError(
            "Khong tim thay tap du lieu Train (sft_vietlaw_gold_15k_train.json / sft_vietlaw_gold_train.json)!"
        )

    train_raw = json.loads(Path(train_path).read_text(encoding="utf-8"))
    if not isinstance(train_raw, list) or len(train_raw) == 0:
        raise ValueError(f"Tap du lieu Train khong hop le hoac rong: {train_path}")

    val_raw: list = []
    if val_path and Path(val_path).exists():
        val_raw = json.loads(Path(val_path).read_text(encoding="utf-8"))
        if not isinstance(val_raw, list):
            raise ValueError(f"Tap du lieu Val khong phai danh sach JSON hop le: {val_path}")

    resolved_tag = _resolve_model_tag(base_model_name)
    resolved_epochs = select_default_epochs(len(train_raw), explicit_epochs=epochs)
    eff_init_adapter = init_adapter if init_adapter is not None else os.environ.get("VIETLAW_INIT_ADAPTER")
    resolved_init = resolve_init_adapter_dir(eff_init_adapter, str(work_root), resolved_tag) if eff_init_adapter else None
    ckpt_info = {"latest_checkpoint": None} if resolved_init else resolve_checkpoint_or_adapter(model_tag=resolved_tag)
    eff_lr = select_learning_rate(explicit_lr=learning_rate, init_adapter=resolved_init)
    eff_group_by_length = resolve_group_by_length(
        explicit_flag=group_by_length,
        resume_checkpoint=ckpt_info.get("latest_checkpoint"),
    )

    manifest = {
        "status": "READY",
        "model_tag": resolved_tag,
        "base_model": base_model_name,
        "train_path": str(Path(train_path).resolve()),
        "train_count": len(train_raw),
        "val_path": str(Path(val_path).resolve()) if val_path else None,
        "val_count": len(val_raw),
        "epochs": resolved_epochs,
        "max_seq_len": int(max_seq_len),
        "max_train_hours": float(max_train_hours),
        "learning_rate": eff_lr,
        "group_by_length": eff_group_by_length,
        "init_adapter": resolved_init,
        "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES", "0"),
        "latest_checkpoint": ckpt_info.get("latest_checkpoint"),
        "working_dir": str(work_root),
        "search_roots": _default_search_roots(prefer_working_first=False),
    }
    try:
        work_root.mkdir(parents=True, exist_ok=True)
        (work_root / "stage1_preflight_manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass
    return manifest


def train(
    train_file_override: Optional[str] = None,
    val_file_override: Optional[str] = None,
    base_model_name: str = BASE_MODEL_NAME,
    max_seq_len: int = int(os.environ.get("VIETLAW_MAX_SEQ_LEN", "2048")),
    epochs: Optional[float] = None,
    resume_auto: bool = True,
    max_train_hours: float = float(os.environ.get("VIETLAW_MAX_TRAIN_HOURS", "8.5")),
    init_adapter: Optional[str] = None,
    learning_rate: Optional[float] = None,
    group_by_length: Optional[bool] = None,
):
    os.environ["CUDA_VISIBLE_DEVICES"] = os.environ.get("CUDA_VISIBLE_DEVICES", "0")
    os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"

    work_root = _get_working_root()
    active_tag = _resolve_model_tag(base_model_name)
    output_dir = f"{work_root}/qwen{active_tag}_vietlaw_output"
    adapter_dir = f"{work_root}/qwen{active_tag}_vietlaw_adapter"
    extracted_data_dir = f"{work_root}/extracted_vietlaw_15k"
    extracted_adapter_dir = f"{work_root}/extracted_lora"

    eff_init_adapter_raw = init_adapter if init_adapter is not None else os.environ.get("VIETLAW_INIT_ADAPTER")
    resolved_init_adapter = (
        resolve_init_adapter_dir(eff_init_adapter_raw, work_root, active_tag)
        if eff_init_adapter_raw
        else None
    )
    effective_lr = select_learning_rate(explicit_lr=learning_rate, init_adapter=resolved_init_adapter)

    import inspect
    import time
    import torch
    from datasets import Dataset
    from peft import LoraConfig, PeftModel, get_peft_model, prepare_model_for_kbit_training
    from transformers import (
        AutoModelForCausalLM,
        AutoTokenizer,
        BitsAndBytesConfig,
        DataCollatorForSeq2Seq,
        Trainer,
        TrainerCallback,
        TrainingArguments,
    )

    class SafeTimeBudgetCallback(TrainerCallback):
        """Gracefully halts QLoRA loop before Kaggle's 12h hard kill so ADAPTER_DIR & checkpoint survive."""

        def __init__(self, budget_hours: float):
            self.start_ts = time.monotonic()
            self.budget_sec = max(600.0, float(budget_hours) * 3600.0)
            self.halted_by_budget = False

        def on_step_end(self, args, state, control, **kwargs):
            if (time.monotonic() - self.start_ts) >= self.budget_sec:
                self.halted_by_budget = True
                print(
                    f"[WARN] Reached safe Kaggle session budget ({self.budget_sec / 3600.0:.2f}h) at step {state.global_step}; "
                    "stopping gracefully to preserve latest checkpoint & export LoRA adapter."
                )
                control.should_save = True
                control.should_training_stop = True
            return control

    print(f"[INFO] Activating 4-bit NF4 QLoRA Training for {base_model_name} (Isolated GPU 0)")
    print(f"[INFO] CUDA Available: {torch.cuda.is_available()}, Visible Devices: {torch.cuda.device_count()}")

    # 1. Self-healing dataset resolution (prioritizing 15K golden SFT dataset)
    train_path, val_path = resolve_dataset_files(train_file_override, val_file_override)
    if not train_path:
        raise FileNotFoundError(
            "Khong tim thay tap du lieu Train (sft_vietlaw_gold_15k_train.json / sft_vietlaw_gold_train.json)!"
        )
    print(f"[INFO] Resolved Train Dataset: {train_path}")
    if val_path:
        print(f"[INFO] Resolved Val Dataset  : {val_path}")

    with open(train_path, "r", encoding="utf-8") as f:
        train_raw_data = json.load(f)
    val_raw_data = []
    if val_path:
        with open(val_path, "r", encoding="utf-8") as f:
            val_raw_data = json.load(f)

    epochs = select_default_epochs(len(train_raw_data), explicit_epochs=epochs)

    print(
        f"[INFO] Loaded train={len(train_raw_data)}, val={len(val_raw_data)}, "
        f"epochs={epochs}, max_seq_len={max_seq_len}, max_train_hours={max_train_hours}"
    )

    # 2. 4-bit NF4 Double Quantization Config
    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.float16,
        bnb_4bit_use_double_quant=True,
    )

    tokenizer = AutoTokenizer.from_pretrained(base_model_name, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    tokenizer.padding_side = "right"

    model = AutoModelForCausalLM.from_pretrained(
        base_model_name,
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

    if resolved_init_adapter:
        print(
            f"[INFO] Incremental training (--init-adapter): loading trainable LoRA from {resolved_init_adapter} "
            f"(learning_rate={effective_lr})"
        )
        model = PeftModel.from_pretrained(model, resolved_init_adapter, is_trainable=True)
    else:
        peft_config = LoraConfig(
            r=16,
            lora_alpha=32,
            target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
            lora_dropout=0.05,
            bias="none",
            task_type="CAUSAL_LM",
        )
        model = get_peft_model(model, peft_config)
    model.print_trainable_parameters()

    # 3. Native ChatML Tokenization with Response Loss Masking (-100 on prompt) & EOS Pinning
    def preprocess_function(examples):
        input_ids_list = []
        attention_mask_list = []
        labels_list = []

        for inst, inp, out in zip(examples["instruction"], examples["input"], examples["output"]):
            tok = tokenize_chatml_sample(inst, inp, out, tokenizer=tokenizer, max_seq_len=max_seq_len)
            input_ids_list.append(tok["input_ids"])
            attention_mask_list.append(tok["attention_mask"])
            labels_list.append(tok["labels"])

        return {
            "input_ids": input_ids_list,
            "attention_mask": attention_mask_list,
            "labels": labels_list,
        }

    train_ds = Dataset.from_list(train_raw_data)
    tokenized_train_ds = train_ds.map(
        preprocess_function,
        batched=True,
        remove_columns=train_ds.column_names,
        desc="Tokenizing train dataset with ChatML Response Loss Masking",
    )

    tokenized_val_ds = None
    if val_raw_data:
        val_ds = Dataset.from_list(val_raw_data)
        tokenized_val_ds = val_ds.map(
            preprocess_function,
            batched=True,
            remove_columns=val_ds.column_names,
            desc="Tokenizing validation dataset",
        )

    # 4. Self-healing checkpoint resume (strictly separated from --init-adapter incremental mode)
    resume_ckpt = None
    if resolved_init_adapter:
        print("[INFO] --init-adapter mode active: skipping resume_from_checkpoint to start fresh optimizer/scheduler.")
    elif resume_auto:
        discovered = resolve_checkpoint_or_adapter(model_tag=active_tag)
        resume_ckpt = discovered.get("latest_checkpoint")
        if resume_ckpt:
            print(f"[INFO] Self-healing resume from checkpoint: {resume_ckpt}")

    is_large_ds = len(train_raw_data) >= 2000
    effective_group_by_length = resolve_group_by_length(
        explicit_flag=group_by_length,
        resume_checkpoint=resume_ckpt,
    )
    print(
        f"[INFO] Trainer config: lr={effective_lr}, group_by_length={effective_group_by_length}, "
        f"save_steps={50 if is_large_ds else 'epoch'}, save_total_limit=2"
    )

    # 5. TrainingArguments optimized for Tesla T4 15GB VRAM (Qwen2.5 152K vocab -> eval_batch=1) & 20GB Disk Quota
    ta_sig = inspect.signature(TrainingArguments.__init__).parameters
    eval_key = "eval_strategy" if "eval_strategy" in ta_sig else "evaluation_strategy"
    ta_kwargs = {
        "output_dir": output_dir,
        "per_device_train_batch_size": 1,
        "per_device_eval_batch_size": 1,
        "gradient_accumulation_steps": 16,
        "gradient_checkpointing": True,
        "gradient_checkpointing_kwargs": {"use_reentrant": False},
        "warmup_ratio": 0.03,
        "lr_scheduler_type": "cosine",
        "num_train_epochs": epochs,
        "learning_rate": effective_lr,
        "fp16": True,
        "logging_steps": 25,
        eval_key: "epoch" if tokenized_val_ds else "no",
        "save_strategy": "steps" if is_large_ds else "epoch",
        "save_total_limit": 2,
        "optim": "paged_adamw_8bit",
        "report_to": "none",
    }
    if "prediction_loss_only" in ta_sig:
        ta_kwargs["prediction_loss_only"] = True
    if "max_grad_norm" in ta_sig:
        ta_kwargs["max_grad_norm"] = 0.3
    if "remove_unused_columns" in ta_sig:
        ta_kwargs["remove_unused_columns"] = False
    if "group_by_length" in ta_sig:
        ta_kwargs["group_by_length"] = effective_group_by_length
    if is_large_ds:
        ta_kwargs["save_steps"] = 50

    training_args = TrainingArguments(**ta_kwargs)
    time_budget_cb = SafeTimeBudgetCallback(max_train_hours)

    trainer = Trainer(
        model=model,
        args=training_args,
        train_dataset=tokenized_train_ds,
        eval_dataset=tokenized_val_ds,
        data_collator=DataCollatorForSeq2Seq(
            tokenizer, pad_to_multiple_of=8, return_tensors="pt", label_pad_token_id=-100
        ),
        callbacks=[time_budget_cb],
    )

    print("[INFO] Starting QLoRA training loop...")
    trainer.train(resume_from_checkpoint=resume_ckpt)

    global_step = int(getattr(trainer.state, "global_step", 0) or 0)
    max_steps = int(getattr(trainer.state, "max_steps", 0) or 0)
    halted_early = bool(time_budget_cb.halted_by_budget) or (max_steps > 0 and global_step < max_steps)

    # If halted mid-epoch before epoch-end validation ran, capture bounded eval_loss on <=512 val samples
    if (
        halted_early
        and tokenized_val_ds is not None
        and not any("eval_loss" in x for x in (getattr(trainer.state, "log_history", []) or []))
    ):
        try:
            eval_subset = (
                tokenized_val_ds.select(range(min(512, len(tokenized_val_ds))))
                if hasattr(tokenized_val_ds, "select")
                else tokenized_val_ds
            )
            trainer.evaluate(eval_dataset=eval_subset)
        except Exception as eval_exc:
            print(f"[WARN] Post-budget quick validation skipped: {eval_exc}")

    existing_ckpts = sorted(
        [p for p in glob.glob(os.path.join(output_dir, "checkpoint-*")) if os.path.isdir(p)],
        key=lambda p: (_ckpt_step_num(p), p),
    )
    kept_ckpt_preview = existing_ckpts[-1] if (halted_early and existing_ckpts) else None

    # 6. Export lightweight LoRA Adapter, Loss History & Archive
    os.makedirs(adapter_dir, exist_ok=True)
    model.save_pretrained(adapter_dir)
    tokenizer.save_pretrained(adapter_dir)
    export_loss_history(
        log_history=list(getattr(trainer.state, "log_history", []) or []),
        adapter_dir=Path(adapter_dir),
        working_root=Path(work_root),
        base_model_name=base_model_name,
        model_tag=active_tag,
        train_samples=len(train_raw_data),
        val_samples=len(val_raw_data),
        epochs=epochs,
        max_seq_len=max_seq_len,
        completed=not halted_early,
        halted_by_time_budget=bool(time_budget_cb.halted_by_budget),
        global_step=global_step,
        max_steps=max_steps,
        resume_checkpoint=kept_ckpt_preview,
    )
    print(f"[OK] Saved LoRA Adapter & loss_history.json to {adapter_dir}")

    zip_output = f"{work_root}/vietlaw_lora_adapter_{active_tag}"
    shutil.make_archive(zip_output, "zip", adapter_dir)
    print(f"[OK] Packaged adapter archive: {zip_output}.zip")

    # 7. Purge intermediate checkpoints & temp buffers (preserving ONLY latest checkpoint on early time-budget halt)
    del trainer
    del model
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    cleanup_stats = cleanup_intermediate_weights(
        output_dir=output_dir,
        extra_temp_dirs=[extracted_data_dir, extracted_adapter_dir],
        keep_latest_checkpoint=halted_early,
    )
    print(f"[OK] Disk quota cleanup complete: {cleanup_stats}")
    print("=" * 80)
    if halted_early:
        print(
            f"[WARN] STAGE 1 PAUSED SAFELY AT STEP {global_step}/{max_steps} "
            f"(kept checkpoint: {cleanup_stats.get('kept_checkpoint')})."
        )
        print("[INFO] Attach this Kernel Output to Session 2 Input and Save & Run All to finish remaining steps.")
    else:
        print("[OK] STAGE 1 QLORA TRAINING COMPLETED CLEANLY (ZERO DISK OVERFLOW).")
        print(f"[INFO] Proceed to Stage 2: 04_merge_and_quantize_{active_tag}_stage2.ipynb (convert_lora_to_gguf.py)")
    print("=" * 80)


def main() -> int:
    parser = argparse.ArgumentParser(description="VietLawAssist Kaggle QLoRA Trainer & Packaging Utility")
    parser.add_argument("--validate-metadata", type=str, default=None, help="Validate dataset-metadata.json")
    parser.add_argument("--generate-kernel-metadata", type=str, default=None, help="Output directory for kernel-metadata.json")
    parser.add_argument("--code-file", type=str, default="train_qwen7b_kaggle.py", help="Kernel code file (.py or .ipynb)")
    parser.add_argument("--package-15k-zip", action="store_true", help="Build vietlaw_dataset_gold_15k_kaggle.zip & sync 7B/3B Stage 1 notebooks")
    parser.add_argument("--sync-stage1-notebook", action="store_true", help="Synchronize Stage 1 wrapper notebook(s)")
    parser.add_argument("--model-tag", type=str, choices=["3b", "7b"], default=None, help="Optional model tag ('3b' or '7b')")
    parser.add_argument("--preflight-check", action="store_true", help="Verify 15K dataset & write stage1_preflight_manifest.json")
    parser.add_argument("--zip-output", type=str, default=str(DEFAULT_15K_ZIP_PATH))
    parser.add_argument("--notebook-output", type=str, default=None)
    parser.add_argument("--kaggle-username", type=str, default=os.environ.get("KAGGLE_USERNAME", ""))
    parser.add_argument("--kernel-slug", type=str, default="vietlawassist-qwen7b-qlora")
    parser.add_argument("--dataset-slug", type=str, default="dut-vietlaw-assist-gold-sft")
    parser.add_argument("--train-file", type=str, default=None)
    parser.add_argument("--val-file", type=str, default=None)
    parser.add_argument("--base-model", type=str, default=BASE_MODEL_NAME)
    parser.add_argument("--max-seq-len", type=int, default=int(os.environ.get("VIETLAW_MAX_SEQ_LEN", "2048")))
    parser.add_argument("--epochs", type=float, default=None)
    parser.add_argument("--max-train-hours", type=float, default=float(os.environ.get("VIETLAW_MAX_TRAIN_HOURS", "8.5")))
    parser.add_argument(
        "--init-adapter",
        type=str,
        default=os.environ.get("VIETLAW_INIT_ADAPTER"),
        help="Path to existing LoRA adapter dir or .zip for incremental training (default lr=5e-5)",
    )
    parser.add_argument(
        "--learning-rate",
        type=float,
        default=None,
        help="Override learning rate (default: 5e-5 with --init-adapter, 2e-4 otherwise)",
    )
    parser.add_argument(
        "--group-by-length",
        dest="group_by_length",
        action="store_true",
        default=None,
        help="Group similar-length sequences (~30% speedup on fresh runs; auto-off on checkpoint resume)",
    )
    parser.add_argument(
        "--no-group-by-length",
        dest="group_by_length",
        action="store_false",
        help="Disable group_by_length batching",
    )
    args = parser.parse_args()

    if args.validate_metadata:
        ok, msg = validate_kaggle_dataset_metadata(Path(args.validate_metadata))
        print(f"[{'OK' if ok else 'FAIL'}] {msg}")
        return 0 if ok else 1

    if args.generate_kernel_metadata:
        out = generate_kernel_metadata(
            output_dir=Path(args.generate_kernel_metadata),
            kaggle_username=args.kaggle_username,
            kernel_slug=args.kernel_slug,
            dataset_slug=args.dataset_slug,
            code_file=args.code_file,
        )
        print(f"[OK] Generated kernel-metadata.json at: {out}")
        return 0

    if args.sync_stage1_notebook:
        if args.notebook_output is None and args.model_tag is None:
            nb_info = sync_all_stage1_wrapper_notebooks()
        else:
            eff_nb_out = (
                Path(args.notebook_output)
                if args.notebook_output
                else (DEFAULT_STAGE1_3B_NOTEBOOK_PATH if args.model_tag == "3b" else DEFAULT_STAGE1_7B_NOTEBOOK_PATH)
            )
            nb_info = sync_stage1_wrapper_notebook(notebook_path=eff_nb_out, model_tag=args.model_tag)
        print(f"[OK] Synced Stage 1 Wrapper Notebook(s): {json.dumps(nb_info, ensure_ascii=False)}")
        return 0

    if args.package_15k_zip:
        info = package_kaggle_15k_zip(zip_path=Path(args.zip_output))
        print(f"[OK] Packaged Kaggle 15K Bundle: {json.dumps(info, ensure_ascii=False)}")
        return 0

    if args.preflight_check:
        try:
            manifest = run_preflight_check(
                train_file_override=args.train_file,
                val_file_override=args.val_file,
                base_model_name=args.base_model,
                max_seq_len=args.max_seq_len,
                epochs=args.epochs,
                max_train_hours=args.max_train_hours,
                init_adapter=args.init_adapter,
                learning_rate=args.learning_rate,
                group_by_length=args.group_by_length,
            )
            print(f"[OK] Stage 1 Preflight Ready: {json.dumps(manifest, ensure_ascii=False)}")
            return 0
        except Exception as exc:
            print(f"[FAIL] Stage 1 Preflight Error: {exc}", file=sys.stderr)
            return 1

    train(
        train_file_override=args.train_file,
        val_file_override=args.val_file,
        base_model_name=args.base_model,
        max_seq_len=args.max_seq_len,
        epochs=args.epochs,
        max_train_hours=args.max_train_hours,
        init_adapter=args.init_adapter,
        learning_rate=args.learning_rate,
        group_by_length=args.group_by_length,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
