"""
VietLawAssist Unified -- Hardware Preflight & Compute-Track Router
==================================================================
Inspects local RTX 3050 4GB GPU, system RAM, WSL2/PyTorch CUDA availability,
and dataset p95 token length to route training safely between:
- 'kaggle_qlora' (Primary engine for 3B / 7B QLoRA)
- 'local_safe'   (Only for <=1.5B or WSL2 3B with short seq_len and verified CUDA)
Automatically promotes/falls back to Kaggle whenever local limits are exceeded.
"""

import argparse
import ctypes
import json
import math
import os
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
DEFAULT_TRAIN_15K = PROJECT_ROOT / "academic_governance" / "dataset_gold" / "sft_vietlaw_gold_15k_train.json"
DEFAULT_VAL_15K = PROJECT_ROOT / "academic_governance" / "dataset_gold" / "sft_vietlaw_gold_15k_val.json"
DEFAULT_TRAIN_GOLD = PROJECT_ROOT / "academic_governance" / "dataset_gold" / "sft_vietlaw_gold_train.json"
DEFAULT_TRAIN_ENRICHED = PROJECT_ROOT / "academic_governance" / "dataset_gold" / "enriched" / "sft_vietlaw_enriched_train.json"


def resolve_preferred_train_dataset() -> Path:
    """Prioritize 15K-scale enriched dataset, then 15K golden train set, then legacy fallbacks."""
    if DEFAULT_TRAIN_15K.exists():
        if DEFAULT_TRAIN_ENRICHED.exists() and DEFAULT_TRAIN_ENRICHED.stat().st_size >= DEFAULT_TRAIN_15K.stat().st_size:
            return DEFAULT_TRAIN_ENRICHED
        return DEFAULT_TRAIN_15K
    if DEFAULT_TRAIN_ENRICHED.exists():
        return DEFAULT_TRAIN_ENRICHED
    return DEFAULT_TRAIN_GOLD


@dataclass
class HardwareSnapshot:
    gpu_detected: bool
    gpu_name: str
    vram_total_mb: int
    vram_free_mb: int
    system_ram_total_mb: int
    disk_free_gb: float
    torch_cuda_available: bool
    wsl_torch_cuda_available: bool
    platform: str


@dataclass
class DatasetTokenStats:
    sample_count: int
    p50_tokens: int
    p95_tokens: int
    max_tokens: int


@dataclass
class PreflightDecision:
    selected_track: str  # "kaggle_qlora" | "local_safe"
    target_model_size: str
    recommended_seq_len: int
    recommended_batch_size: int
    recommended_grad_accum: int
    fallback_reasons: list[str]
    hardware: HardwareSnapshot
    dataset_stats: DatasetTokenStats


def _query_nvidia_smi() -> tuple[bool, str, int, int]:
    smi = shutil.which("nvidia-smi")
    if not smi:
        return False, "none", 0, 0
    try:
        res = subprocess.run(
            [smi, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0 and res.stdout.strip():
            first_line = res.stdout.strip().splitlines()[0]
            parts = [p.strip() for p in first_line.split(",")]
            if len(parts) >= 3:
                return True, parts[0], int(float(parts[1])), int(float(parts[2]))
    except Exception:
        pass
    return False, "unknown", 0, 0


def _query_system_ram_mb() -> int:
    if sys.platform == "win32":
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]
        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            return int(stat.ullTotalPhys // (1024 * 1024))
    else:
        meminfo = Path("/proc/meminfo")
        if meminfo.exists():
            for line in meminfo.read_text(encoding="utf-8").splitlines():
                if line.startswith("MemTotal:"):
                    kb = int(line.split()[1])
                    return kb // 1024
    return 0


def _check_local_torch_cuda() -> bool:
    try:
        import torch  # type: ignore
        return bool(torch.cuda.is_available())
    except Exception:
        return False


def _check_wsl_torch_cuda(timeout_s: int = 6) -> bool:
    if sys.platform != "win32" or not shutil.which("wsl"):
        return False
    try:
        res = subprocess.run(
            ["wsl", "-d", "Ubuntu", "--", "python3", "-c", "import torch; print(1 if torch.cuda.is_available() else 0)"],
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        return res.returncode == 0 and res.stdout.strip().endswith("1")
    except Exception:
        return False


def collect_hardware_snapshot(probe_wsl: bool = False) -> HardwareSnapshot:
    gpu_ok, gpu_name, vram_total, vram_free = _query_nvidia_smi()
    ram_mb = _query_system_ram_mb()
    disk_free_gb = round(shutil.disk_usage(PROJECT_ROOT).free / (1024 ** 3), 2)
    torch_cuda = _check_local_torch_cuda()
    wsl_cuda = _check_wsl_torch_cuda() if probe_wsl else False
    return HardwareSnapshot(
        gpu_detected=gpu_ok,
        gpu_name=gpu_name,
        vram_total_mb=vram_total,
        vram_free_mb=vram_free,
        system_ram_total_mb=ram_mb,
        disk_free_gb=disk_free_gb,
        torch_cuda_available=torch_cuda,
        wsl_torch_cuda_available=wsl_cuda,
        platform=sys.platform,
    )


def estimate_tokens(text: str) -> int:
    """Conservative Vietnamese token count estimate (~2.8 chars/token for Qwen BPE)."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 2.8))


def compute_dataset_token_stats(dataset_path: Path) -> DatasetTokenStats:
    if not dataset_path.exists():
        return DatasetTokenStats(sample_count=0, p50_tokens=0, p95_tokens=0, max_tokens=0)
    data = json.loads(dataset_path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        return DatasetTokenStats(sample_count=0, p50_tokens=0, p95_tokens=0, max_tokens=0)

    lengths = []
    for item in data:
        total_text = f"{item.get('instruction', '')}\n{item.get('input', '')}\n{item.get('output', '')}"
        lengths.append(estimate_tokens(total_text) + 48)  # ChatML template overhead
    lengths.sort()
    n = len(lengths)
    p50 = lengths[int(0.50 * (n - 1))]
    p95 = lengths[int(0.95 * (n - 1))]
    return DatasetTokenStats(sample_count=n, p50_tokens=p50, p95_tokens=p95, max_tokens=lengths[-1])


def preflight_route(
    dataset_path: Optional[Path] = None,
    target_model_size: str = "7b",
    force_track: Optional[str] = None,
    previous_local_oom: bool = False,
    probe_wsl: bool = False,
    hardware_override: Optional[HardwareSnapshot] = None,
) -> PreflightDecision:
    """
    Decide compute track ('kaggle_qlora' vs 'local_safe') safely.
    - 7B QLoRA ALWAYS routes to Kaggle T4 (16GB VRAM) because 4GB RTX 3050 cannot fit 7B NF4 + activations.
    - 3B QLoRA routes to Kaggle T4 by default unless WSL2 CUDA is verified AND p95_tokens <= 512 AND not previous_local_oom.
    - <=1.5B can run on local_safe if CUDA is available, vram_free >= 3200 MB, p95_tokens <= 768, and not previous_local_oom.
    """
    ds_path = dataset_path or resolve_preferred_train_dataset()
    ds_stats = compute_dataset_token_stats(ds_path)
    hw = hardware_override or collect_hardware_snapshot(probe_wsl=probe_wsl)

    size_norm = target_model_size.lower().strip()
    reasons: list[str] = []

    if force_track in ("kaggle", "kaggle_qlora"):
        return PreflightDecision(
            selected_track="kaggle_qlora",
            target_model_size=size_norm,
            recommended_seq_len=1024,
            recommended_batch_size=1,
            recommended_grad_accum=16,
            fallback_reasons=["force_track=kaggle_qlora"],
            hardware=hw,
            dataset_stats=ds_stats,
        )

    if previous_local_oom:
        reasons.append("previous_local_oom=True: promoting automatically to Kaggle T4")

    if "7b" in size_norm:
        reasons.append("7B QLoRA requires ~10-14GB VRAM; local RTX 3050 (4GB) insufficient")
    elif "3b" in size_norm:
        if not hw.wsl_torch_cuda_available:
            reasons.append("3B QLoRA requires WSL2 CUDA bitsandbytes/unsloth (not verified) or >4GB VRAM; routing to Kaggle T4")
        if ds_stats.p95_tokens > 512:
            reasons.append(f"p95_tokens={ds_stats.p95_tokens} > 512 safe ceiling for 3B on 4GB VRAM")
    else:
        # <= 1.5B
        if not hw.gpu_detected or hw.vram_total_mb < 3500:
            reasons.append(f"Insufficient GPU VRAM ({hw.vram_total_mb} MB < 3500 MB)")
        elif hw.vram_free_mb > 0 and hw.vram_free_mb < 2800:
            reasons.append(f"Low free VRAM ({hw.vram_free_mb} MB < 2800 MB)")
        if not (hw.torch_cuda_available or hw.wsl_torch_cuda_available):
            reasons.append("No PyTorch CUDA runtime available in current Python or WSL2")
        if ds_stats.p95_tokens > 768:
            reasons.append(f"p95_tokens={ds_stats.p95_tokens} > 768 safe ceiling for 1.5B on 4GB VRAM")

    if force_track in ("local", "local_safe") and not previous_local_oom:
        if hw.gpu_detected and (hw.torch_cuda_available or hw.wsl_torch_cuda_available) and "7b" not in size_norm:
            seq_len = 512 if ("3b" in size_norm or ds_stats.p95_tokens > 512) else 768
            return PreflightDecision(
                selected_track="local_safe",
                target_model_size=size_norm,
                recommended_seq_len=seq_len,
                recommended_batch_size=1,
                recommended_grad_accum=16,
                fallback_reasons=reasons,
                hardware=hw,
                dataset_stats=ds_stats,
            )
        reasons.append("force_track=local_safe requested but local CUDA/VRAM requirements not met")

    if not reasons:
        seq_len = 512 if "3b" in size_norm else min(768, max(384, ds_stats.p95_tokens))
        return PreflightDecision(
            selected_track="local_safe",
            target_model_size=size_norm,
            recommended_seq_len=seq_len,
            recommended_batch_size=1,
            recommended_grad_accum=16,
            fallback_reasons=[],
            hardware=hw,
            dataset_stats=ds_stats,
        )

    return PreflightDecision(
        selected_track="kaggle_qlora",
        target_model_size=size_norm,
        recommended_seq_len=1024,
        recommended_batch_size=1,
        recommended_grad_accum=16,
        fallback_reasons=reasons,
        hardware=hw,
        dataset_stats=ds_stats,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Preflight hardware & dataset check for VietLawAssist autonomous loop")
    parser.add_argument("--dataset", type=str, default=None, help="Path to training JSON")
    parser.add_argument("--model-size", type=str, default="7b", help="Target model size: 1.5b | 3b | 7b")
    parser.add_argument("--force-track", type=str, default=None, choices=["auto", "kaggle_qlora", "local_safe"])
    parser.add_argument("--probe-wsl", action="store_true", help="Probe WSL2 Ubuntu for torch CUDA")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    args = parser.parse_args()

    ft = None if args.force_track in (None, "auto") else args.force_track
    ds_path = Path(args.dataset) if args.dataset else None
    decision = preflight_route(
        dataset_path=ds_path,
        target_model_size=args.model_size,
        force_track=ft,
        probe_wsl=args.probe_wsl,
    )

    if args.json:
        print(json.dumps(asdict(decision), ensure_ascii=False, indent=2))
    else:
        print("=" * 72)
        print("VIETLAWASSIST -- HARDWARE & TOKEN PREFLIGHT REPORT")
        print("=" * 72)
        print(f"  GPU            : {decision.hardware.gpu_name} ({decision.hardware.vram_total_mb} MB total, {decision.hardware.vram_free_mb} MB free)")
        print(f"  System RAM     : {decision.hardware.system_ram_total_mb} MB | Disk Free: {decision.hardware.disk_free_gb} GB")
        print(f"  PyTorch CUDA   : local={decision.hardware.torch_cuda_available}, wsl={decision.hardware.wsl_torch_cuda_available}")
        print(f"  Dataset Stats  : n={decision.dataset_stats.sample_count}, p50={decision.dataset_stats.p50_tokens}, p95={decision.dataset_stats.p95_tokens}, max={decision.dataset_stats.max_tokens} tokens")
        print(f"  Selected Track : {decision.selected_track} (model={decision.target_model_size}, seq_len={decision.recommended_seq_len})")
        for r in decision.fallback_reasons:
            print(f"  [REASON] {r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
