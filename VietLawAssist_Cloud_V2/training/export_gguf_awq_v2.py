"""Kaggle Stage 3 Exporter: Native LoRA GGUF (CPU 30s) / Merged GGUF Q5_K_M / Vietnamese AWQ 4-bit.

MLOps Cloud Discipline (AGENTS.md 2.4):
- Self-healing glob.glob + Zip-Slip-safe discovery for LoRA adapter (c3b/c4) & val_sft_v2.jsonl.
- Track A (`native-lora`, default): convert_lora_to_gguf.py (~81MB, 0 risk of 20GB disk overflow).
- Track B (`merged-gguf`): merge FP16 in /tmp -> convert q8_0 -> rm -rf FP16 immediately -> quantize Q5_K_M.
- Track C (`awq`): merge FP16 in /tmp -> AutoAWQ 4-bit calibrated on 128 Vietnamese legal samples -> rm -rf FP16.
"""

from __future__ import annotations

import os

os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")

import argparse
import base64
import glob
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple
import zipfile
import zlib

DEFAULT_BASE_MODEL = os.environ.get("VIETLAW_BASE_MODEL", "Qwen/Qwen2.5-7B-Instruct")
_SCRIPT_PATH = Path(__file__).resolve()
DEFAULT_NOTEBOOK_PATH = _SCRIPT_PATH.parent / "notebooks" / "03_phase4_stage3_export_gguf_awq.ipynb"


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


def _default_search_roots() -> List[str]:
    env_roots = os.environ.get("VIETLAW_SEARCH_ROOTS", "").strip()
    if env_roots:
        return [r.strip() for r in env_roots.split(os.pathsep) if r.strip()]
    roots = ["/kaggle/input", str(_get_work_dir())]
    for art_name in ("artifacts_v22", "artifacts_v21", "artifacts"):
        local_art = _SCRIPT_PATH.parent / art_name
        if local_art.is_dir():
            roots.append(str(local_art))
    return list(dict.fromkeys(roots))


def resolve_adapter_dir(
    *,
    tag: str = "c4",
    adapter_override: Optional[str] = None,
    search_roots: Optional[Sequence[str]] = None,
    extract_dir: Optional[Path] = None,
) -> Optional[str]:
    """Locate adapter_config.json matching tag ('c3b' or 'c4', incl. vietlaw_c4_lora_7b) via glob.glob or .zip."""
    if adapter_override and Path(adapter_override).is_dir() and (Path(adapter_override) / "adapter_config.json").is_file():
        return str(Path(adapter_override).resolve())

    roots = list(search_roots) if search_roots is not None else _default_search_roots()
    ext_dir = extract_dir or (_get_work_dir() / f"extracted_{tag}_adapter")
    tag_low = tag.lower().strip()
    preferred_stem = f"vietlaw_{tag_low}_lora_7b" if tag_low == "c4" else f"vietlaw_{tag_low}_sft_lora"

    def _rank(p: str) -> Tuple[int, int, int, str]:
        lp = p.lower()
        return (
            0 if preferred_stem in lp else 1,
            0 if tag_low in lp else 1,
            1 if "checkpoint-" in lp else 0,
            p,
        )

    candidates: List[str] = []
    for root in roots:
        if not os.path.exists(root):
            continue
        candidates.extend(glob.glob(os.path.join(root, "**", "adapter_config.json"), recursive=True))
    candidates = [c for c in candidates if "checkpoint-" not in c]
    if candidates:
        candidates.sort(key=_rank)
        return str(Path(candidates[0]).parent)

    zips: List[str] = []
    for root in roots:
        if not os.path.exists(root):
            continue
        for pat in (f"*{preferred_stem}*.zip", f"*{tag_low}*lora*.zip", "*lora*.zip"):
            zips.extend(glob.glob(os.path.join(root, "**", pat), recursive=True))
    zips = list(dict.fromkeys(zips))
    zips.sort(key=lambda p: (0 if preferred_stem in p.lower() else 1, 0 if tag_low in p.lower() else 1, p))
    for zp in zips:
        try:
            with zipfile.ZipFile(zp, "r") as zf:
                if not any(Path(n).name == "adapter_config.json" for n in zf.namelist()):
                    continue
                _safe_extract_zip(zf, ext_dir)
            hits = sorted(glob.glob(str(ext_dir / "**" / "adapter_config.json"), recursive=True), key=_rank)
            if hits:
                return str(Path(hits[0]).parent)
        except Exception:
            continue
    return None


def extract_vietnamese_awq_calibration(
    val_sft_path: Path,
    *,
    max_samples: int = 128,
) -> List[str]:
    """Extract up to 128 Vietnamese legal ChatML texts from val_sft_v2.jsonl for AWQ calibration."""
    if not val_sft_path.exists():
        raise FileNotFoundError(f"Calibration file not found: {val_sft_path}")
    texts: List[str] = []
    with val_sft_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            row = json.loads(line)
            msgs = row.get("messages") or []
            sys_t = next((m.get("content", "") for m in msgs if m.get("role") == "system"), "")
            usr_t = next((m.get("content", "") for m in msgs if m.get("role") == "user"), "")
            asst_t = next((m.get("content", "") for m in msgs if m.get("role") == "assistant"), "")
            chatml = (
                f"<|im_start|>system\n{sys_t}<|im_end|>\n"
                f"<|im_start|>user\n{usr_t}<|im_end|>\n"
                f"<|im_start|>assistant\n{asst_t}<|im_end|>\n"
            )
            texts.append(chatml)
            if len(texts) >= max_samples:
                break
    return texts


def _write_sha256(target: Path) -> str:
    h = hashlib.sha256()
    with target.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    digest = h.hexdigest()
    target.with_suffix(target.suffix + ".sha256").write_text(f"{digest}  {target.name}\n", encoding="utf-8")
    return digest


def _ensure_llama_cpp(work_dir: Path) -> Path:
    llama_dir = work_dir / "llama.cpp"
    if not llama_dir.exists():
        subprocess.run(
            ["git", "clone", "--depth", "1", "https://github.com/ggml-org/llama.cpp.git", str(llama_dir)],
            check=True,
        )
    return llama_dir


def export_native_lora_gguf(
    *,
    adapter_dir: str,
    tag: str,
    base_model: str,
    work_dir: Path,
) -> Dict[str, Any]:
    """Track A (CPU ~30s, ~81MB): Convert LoRA adapter directly to GGUF without FP16 merge."""
    llama_dir = _ensure_llama_cpp(work_dir)
    out_gguf = work_dir / f"vietlaw_{tag}_lora_7b.gguf"
    subprocess.run(
        [
            sys.executable,
            str(llama_dir / "convert_lora_to_gguf.py"),
            adapter_dir,
            "--outfile",
            str(out_gguf),
            "--outtype",
            "f16",
            "--base-model-id",
            base_model,
        ],
        check=True,
    )
    sha = _write_sha256(out_gguf)
    shutil.rmtree(llama_dir, ignore_errors=True)
    return {"mode": "native-lora", "gguf_path": str(out_gguf), "sha256": sha}


def _merge_adapter_to_tmp(adapter_dir: str, base_model: str, tmp_merge_dir: Path) -> None:
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    if tmp_merge_dir.exists():
        shutil.rmtree(tmp_merge_dir, ignore_errors=True)
    tmp_merge_dir.mkdir(parents=True, exist_ok=True)

    tokenizer = AutoTokenizer.from_pretrained(base_model, trust_remote_code=True)
    base = AutoModelForCausalLM.from_pretrained(
        base_model, torch_dtype=torch.float16, device_map="auto", trust_remote_code=True
    )
    merged = PeftModel.from_pretrained(base, adapter_dir).merge_and_unload()
    merged.save_pretrained(str(tmp_merge_dir), safe_serialization=True)
    tokenizer.save_pretrained(str(tmp_merge_dir))
    del merged, base
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def export_merged_gguf_q5km(
    *,
    adapter_dir: str,
    tag: str,
    base_model: str,
    work_dir: Path,
) -> Dict[str, Any]:
    """Track B: Merge FP16 in /tmp -> convert q8_0 -> purge FP16 -> quantize Q5_K_M."""
    llama_dir = _ensure_llama_cpp(work_dir)
    tmp_fp16 = Path("/tmp") / f"vla_merge_fp16_{tag}"
    q8_path = work_dir / f"vietlaw_{tag}_q8_0.gguf"
    q5_path = work_dir / f"vietlaw_{tag}_q5_k_m.gguf"

    try:
        _merge_adapter_to_tmp(adapter_dir, base_model, tmp_fp16)
        subprocess.run(
            [
                sys.executable,
                str(llama_dir / "convert_hf_to_gguf.py"),
                str(tmp_fp16),
                "--outfile",
                str(q8_path),
                "--outtype",
                "q8_0",
            ],
            check=True,
        )
    finally:
        # Mandatory 20GB quota guard: release FP16 weights immediately before quantize
        shutil.rmtree(tmp_fp16, ignore_errors=True)

    quant_bin = shutil.which("llama-quantize") or str(llama_dir / "build" / "bin" / "llama-quantize")
    if not Path(quant_bin).exists():
        subprocess.run(["cmake", "-S", str(llama_dir), "-B", str(llama_dir / "build")], check=True)
        subprocess.run(["cmake", "--build", str(llama_dir / "build"), "--target", "llama-quantize", "-j", "4"], check=True)
        quant_bin = str(llama_dir / "build" / "bin" / "llama-quantize")

    subprocess.run([quant_bin, str(q8_path), str(q5_path), "Q5_K_M"], check=True)
    q8_path.unlink(missing_ok=True)
    sha = _write_sha256(q5_path)
    shutil.rmtree(llama_dir, ignore_errors=True)
    return {"mode": "merged-gguf", "gguf_path": str(q5_path), "sha256": sha}


def export_awq_4bit(
    *,
    adapter_dir: str,
    tag: str,
    base_model: str,
    work_dir: Path,
    val_sft_path: Optional[Path] = None,
    push_to_hub: Optional[str] = None,
) -> Dict[str, Any]:
    """Track C: Merge FP16 in /tmp -> AutoAWQ 4-bit calibrated on 128 Vietnamese legal samples."""
    import transformers
    from transformers import AutoTokenizer

    try:
        from awq import AutoAWQForCausalLM
    except Exception as exc:
        raise RuntimeError(
            "Track C requires autoawq==0.2.8 with transformers==4.47.1 "
            f"(detected transformers=={getattr(transformers, '__version__', 'unknown')}). "
            f"Run: pip install -q 'transformers==4.47.1' 'autoawq==0.2.8' ({exc})"
        ) from exc

    if val_sft_path is None:
        hits: List[str] = []
        for root in _default_search_roots():
            if os.path.exists(root):
                hits.extend(glob.glob(os.path.join(root, "**", "val_sft_v2.jsonl"), recursive=True))
        hits = sorted(dict.fromkeys(hits))
        if not hits:
            raise FileNotFoundError("Missing val_sft_v2.jsonl for Vietnamese AWQ calibration")
        val_sft_path = Path(hits[0])

    calib_texts = extract_vietnamese_awq_calibration(val_sft_path, max_samples=128)
    tmp_fp16 = Path("/tmp") / f"vla_merge_fp16_{tag}"
    awq_dir = work_dir / f"vietlaw_{tag}_awq_7b"

    try:
        _merge_adapter_to_tmp(adapter_dir, base_model, tmp_fp16)
        model = AutoAWQForCausalLM.from_pretrained(str(tmp_fp16), safetensors=True, low_cpu_mem_usage=True)
        tokenizer = AutoTokenizer.from_pretrained(str(tmp_fp16), trust_remote_code=True)
        quant_config = {"zero_point": True, "q_group_size": 128, "w_bit": 4, "version": "GEMM"}
        model.quantize(tokenizer, quant_config=quant_config, calib_data=calib_texts)
        awq_dir.mkdir(parents=True, exist_ok=True)
        model.save_quantized(str(awq_dir))
        tokenizer.save_pretrained(str(awq_dir))
    finally:
        shutil.rmtree(tmp_fp16, ignore_errors=True)

    if push_to_hub:
        token = os.environ.get("HF_TOKEN", "").strip()
        if not token:
            raise RuntimeError("HF_TOKEN env var is required for --push-to-hub")
        from huggingface_hub import HfApi

        HfApi(token=token).upload_folder(folder_path=str(awq_dir), repo_id=push_to_hub, repo_type="model")

    return {"mode": "awq", "awq_dir": str(awq_dir), "calib_samples": len(calib_texts)}


def sync_notebook(notebook_path: Path = DEFAULT_NOTEBOOK_PATH) -> Dict[str, Any]:
    """Generate clean 2-cell Turnkey Kaggle Notebook embedding SHA-256-verified export_gguf_awq_v2.py."""
    src_bytes = _SCRIPT_PATH.read_bytes()
    src_sha = hashlib.sha256(src_bytes).hexdigest()
    b64_str = base64.b64encode(zlib.compress(src_bytes, level=9)).decode("ascii")
    b64_chunks = [b64_str[i : i + 96] for i in range(0, len(b64_str), 96)]

    cell1_lines = [
        "# CELL 1: FAIL-FAST PINNED DEPS & EMBEDDED-FIRST STAGING EXPORT_GGUF_AWQ_V2.PY\n",
        "import base64, glob, hashlib, importlib, os, shutil, subprocess, sys, zlib\n",
        "from pathlib import Path\n\n",
        f'EMBEDDED_SHA256 = "{src_sha}"\n',
        "EMBEDDED_ZLIB_B64 = (\n",
        *[f'    "{c}"\n' for c in b64_chunks],
        ")\n\n",
        'WORK_DIR = Path(os.environ.get("VIETLAW_WORKING_DIR", "/kaggle/working")).resolve()\n',
        "WORK_DIR.mkdir(parents=True, exist_ok=True)\n",
        'STAGED = WORK_DIR / "export_gguf_awq_v2.py"\n',
        'EXPORT_MODE = os.environ.get("VIETLAW_EXPORT_MODE", "native-lora")\n\n',
        'if os.environ.get("VIETLAW_SKIP_PIP", "0") != "1":\n',
        "    if EXPORT_MODE == \"awq\":\n",
        "        subprocess.run([\n",
        '            sys.executable, "-m", "pip", "install", "-q", "--no-warn-conflicts",\n',
        '            "transformers==4.47.1", "autoawq==0.2.8", "peft>=0.13.0,<0.16.0",\n',
        '            "accelerate>=0.34.0,<1.6.0", "sentencepiece>=0.2.0", "protobuf>=3.20.3"\n',
        "        ], check=True)\n",
        "    else:\n",
        "        subprocess.run([\n",
        '            sys.executable, "-m", "pip", "install", "-q", "--no-warn-conflicts",\n',
        '            "gguf>=0.10.0", "sentencepiece>=0.2.0", "protobuf>=3.20.3",\n',
        '            "transformers>=4.46.0,<4.52.0", "peft>=0.13.0,<0.16.0"\n',
        "        ], check=True)\n\n",
        'for pkg in ("transformers", "peft"):\n',
        "    mod = importlib.import_module(pkg)\n",
        '    print(f"[DEP] {pkg}=={getattr(mod, \'__version__\', \'unknown\')}", flush=True)\n\n',
        'raw = zlib.decompress(base64.b64decode(EMBEDDED_ZLIB_B64.encode("ascii")))\n',
        "if hashlib.sha256(raw).hexdigest() != EMBEDDED_SHA256:\n",
        '    raise RuntimeError("[FAIL] Embedded SHA-256 mismatch!")\n',
        "STAGED.write_bytes(raw)\n",
        'if os.environ.get("VIETLAW_PREFER_INPUT_SCRIPT", "0") == "1":\n',
        '    found = glob.glob("/kaggle/input/**/export_gguf_awq_v2.py", recursive=True)\n',
        "    if found:\n",
        "        shutil.copy2(found[0], STAGED)\n",
        '        print(f"[INFO] Overrode staged script from input: {found[0]}", flush=True)\n',
        'print(f"[OK] Staged {STAGED} sha256={hashlib.sha256(STAGED.read_bytes()).hexdigest()[:12]}", flush=True)\n',
    ]
    cell2_lines = [
        "# CELL 2: CHỌN CHẾ ĐỘ XUẤT XƯỞNG & STREAM LOG UNBUFFERED\n",
        "# Mặc định: VIETLAW_EXPORT_MODE='native-lora' (CPU ~30s), VIETLAW_EXPORT_TAG='c4' (hoặc 'c3b')\n",
        "import os, subprocess, sys\n",
        "from pathlib import Path\n\n",
        'WORK_DIR = Path(os.environ.get("VIETLAW_WORKING_DIR", "/kaggle/working")).resolve()\n',
        'STAGED = WORK_DIR / "export_gguf_awq_v2.py"\n',
        'mode = os.environ.get("VIETLAW_EXPORT_MODE", "native-lora")\n',
        'tag = os.environ.get("VIETLAW_EXPORT_TAG", "c4")\n',
        "env = os.environ.copy()\n",
        'env["PYTHONUNBUFFERED"] = "1"\n',
        'env["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"\n',
        'env["CUDA_VISIBLE_DEVICES"] = env.get("CUDA_VISIBLE_DEVICES", "0")\n',
        'env["TOKENIZERS_PARALLELISM"] = "false"\n',
        'env["OMP_NUM_THREADS"] = "1"\n',
        'env["MKL_NUM_THREADS"] = "1"\n\n',
        'cmd = [sys.executable, "-u", str(STAGED), "--mode", mode, "--tag", tag]\n',
        'print("[RUN]", " ".join(cmd), flush=True)\n',
        "proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, env=env)\n",
        "assert proc.stdout is not None\n",
        "for line in proc.stdout:\n",
        '    print(line, end="", flush=True)\n',
        "rc = proc.wait()\n",
        "if rc != 0:\n",
        '    raise RuntimeError(f"[FAIL] Stage 3 export failed with exit code {rc}")\n',
        'print("[OK] Stage 3 export completed cleanly.", flush=True)\n',
    ]

    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
        "cells": [
            {
                "cell_type": "markdown",
                "id": "phase4-s3-hdr",
                "metadata": {},
                "source": [
                    "# VietLawAssist Cloud V2.2 — Stage 3: Export GGUF (`Q5_K_M` / Native LoRA) & Vietnamese AWQ\n\n",
                    "- **Inputs:** Stage 1 (`vietlaw_c3b_sft_lora.zip`) hoặc Stage 2 (`vietlaw_c4_lora_7b.zip`), kèm Dataset v2.2 (`val_sft_v2.jsonl` cho Track C AWQ).\n",
                    "- **Track A (CPU 30s):** `VIETLAW_EXPORT_MODE='native-lora'` -> `vietlaw_c3b_lora_7b.gguf` / `vietlaw_c4_lora_7b.gguf`.\n",
                    "- **Track B (`VIETLAW_EXPORT_MODE='merged-gguf'`):** Merge FP16 `/tmp` -> `Q5_K_M` (~5.4 GB).\n",
                    "- **Track C (`VIETLAW_EXPORT_MODE='awq'`, GPU T4):** `transformers==4.47.1` + `autoawq==0.2.8` trên 128 mẫu pháp lý tiếng Việt.\n",
                ],
            },
            {"cell_type": "code", "execution_count": None, "id": "phase4-s3-c1", "metadata": {}, "outputs": [], "source": cell1_lines},
            {"cell_type": "code", "execution_count": None, "id": "phase4-s3-c2", "metadata": {}, "outputs": [], "source": cell2_lines},
        ],
    }
    notebook_path.parent.mkdir(parents=True, exist_ok=True)
    notebook_path.write_text(json.dumps(nb, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {"notebook": str(notebook_path), "script_sha256": src_sha}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Stage 3 Export GGUF / AWQ.")
    parser.add_argument("--mode", choices=["native-lora", "merged-gguf", "awq"], default="native-lora")
    parser.add_argument("--tag", choices=["c3b", "c4"], default="c4")
    parser.add_argument("--adapter-dir", type=str, default=None)
    parser.add_argument("--base-model", type=str, default=DEFAULT_BASE_MODEL)
    parser.add_argument("--val-sft", type=Path, default=None)
    parser.add_argument("--push-to-hub", type=str, default=None)
    parser.add_argument("--preflight-check", action="store_true")
    parser.add_argument("--sync-notebook", action="store_true")
    args = parser.parse_args(argv)

    if args.sync_notebook:
        print(json.dumps(sync_notebook(), ensure_ascii=False, indent=2))
        return 0

    work_dir = _get_work_dir()
    work_dir.mkdir(parents=True, exist_ok=True)
    ad_dir = resolve_adapter_dir(tag=args.tag, adapter_override=args.adapter_dir)
    if not ad_dir:
        raise FileNotFoundError(f"Cannot locate adapter_config.json or *lora*.zip for tag '{args.tag}'")

    if args.preflight_check:
        print(json.dumps({"status": "READY", "mode": args.mode, "tag": args.tag, "adapter_dir": ad_dir}, indent=2))
        return 0

    if args.mode == "native-lora":
        res = export_native_lora_gguf(adapter_dir=ad_dir, tag=args.tag, base_model=args.base_model, work_dir=work_dir)
    elif args.mode == "merged-gguf":
        res = export_merged_gguf_q5km(adapter_dir=ad_dir, tag=args.tag, base_model=args.base_model, work_dir=work_dir)
    else:
        res = export_awq_4bit(
            adapter_dir=ad_dir,
            tag=args.tag,
            base_model=args.base_model,
            work_dir=work_dir,
            val_sft_path=args.val_sft,
            push_to_hub=args.push_to_hub,
        )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
