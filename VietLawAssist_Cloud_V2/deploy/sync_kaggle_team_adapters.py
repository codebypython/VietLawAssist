"""Download Kaggle LoRA adapters (`pbl6e` 3B & `Thanh` 7B) and upload to Modal Volume.

Usage:
  python VietLawAssist_Cloud_V2/deploy/sync_kaggle_team_adapters.py --profile pre-train
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, Tuple


ADAPTER_TARGETS: Tuple[Tuple[str, str, str, str], ...] = (
    ("nhtphmm56/pbl6e", "Qwen/Qwen2.5-3B-Instruct", "/checkpoints/team/lora_3b/pbl6e-3b", "3B"),
    ("huybong/thanh", "Qwen/Qwen2.5-7B-Instruct", "/checkpoints/team/lora_7b/thanh-7b", "7B"),
)

_REQUIRED_FILES = ("adapter_config.json", "adapter_model.safetensors")


def _run(cmd: list[str]) -> None:
    print(f"[sync] Running: {' '.join(cmd)}")
    proc = subprocess.run(cmd, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd)}")


def validate_adapter_dir(adapter_dir: Path, expected_base: str) -> Dict[str, object]:
    """Ensure adapter_config.json and adapter_model.safetensors exist and match expected base."""
    if not adapter_dir.is_dir():
        raise FileNotFoundError(f"Missing adapter directory: {adapter_dir}")
    for fname in _REQUIRED_FILES:
        fpath = adapter_dir / fname
        if not fpath.is_file() or fpath.stat().st_size == 0:
            raise FileNotFoundError(f"Missing or empty {fname} in {adapter_dir}")

    cfg = json.loads((adapter_dir / "adapter_config.json").read_text(encoding="utf-8"))
    actual_base = str(cfg.get("base_model_name_or_path") or "")
    if expected_base and actual_base != expected_base:
        raise ValueError(f"Base mismatch in {adapter_dir}: expected '{expected_base}', got '{actual_base}'")

    weights_mb = round((adapter_dir / "adapter_model.safetensors").stat().st_size / (1024 * 1024), 2)
    return {
        "base_model": actual_base,
        "r": cfg.get("r"),
        "lora_alpha": cfg.get("lora_alpha"),
        "weights_mb": weights_mb,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync Kaggle LoRA adapters to Modal Volume")
    parser.add_argument("--profile", default="pre-train", help="Modal CLI profile (default: pre-train)")
    parser.add_argument("--volume", default="vietlaw-v32-vol", help="Modal Volume name")
    parser.add_argument("--modal-bin", default=str(Path(".venv/Scripts/modal.exe")), help="Path to modal CLI")
    parser.add_argument("--work-dir", default="", help="Optional temporary download directory outside repo")
    parser.add_argument("--skip-upload", action="store_true", help="Only download & validate locally")
    args = parser.parse_args()

    modal_bin = args.modal_bin if Path(args.modal_bin).exists() else "modal"
    base_tmp = Path(args.work_dir) if args.work_dir else Path(tempfile.gettempdir()) / "vietlaw_kaggle_adapters"
    base_tmp.mkdir(parents=True, exist_ok=True)

    for kernel_slug, expected_base, remote_dir, tag in ADAPTER_TARGETS:
        local_kernel_dir = base_tmp / kernel_slug.replace("/", "_")
        local_kernel_dir.mkdir(parents=True, exist_ok=True)
        print(f"\n=== [{tag}] Downloading {kernel_slug} -> {local_kernel_dir} ===")
        _run(["kaggle", "kernels", "output", kernel_slug, "-p", str(local_kernel_dir), "--force"])

        adapter_dir = local_kernel_dir / "vietlaw_lora_adapter"
        info = validate_adapter_dir(adapter_dir, expected_base)
        print(f"[{tag}] Validated adapter: {json.dumps(info, ensure_ascii=False)}")

        if not args.skip_upload:
            print(f"[{tag}] Uploading {adapter_dir} -> {args.volume}:{remote_dir} (profile={args.profile})")
            _run([
                modal_bin,
                "--profile",
                args.profile,
                "volume",
                "put",
                "--force",
                args.volume,
                str(adapter_dir),
                remote_dir,
            ])

    print("\n[sync] Completed successfully.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"[sync] ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
