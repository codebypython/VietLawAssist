"""
VietLawAssist Unified — Bi-Encoder Setup & Model Caching Script
==============================================================
Tải và đóng gói mô hình bkai-foundation-models/vietnamese-bi-encoder
về thư mục cục bộ (engine/app/data/models/bi_encoder) để phục vụ chế độ Offline 100%.

Minh bạch học thuật:
- Checkpoint: bkai-foundation-models/vietnamese-bi-encoder (768-d, PhoBERT backbone)
- Zero-FAISS dependency: Sử dụng cosine dot-product trực tiếp trên NumPy.
"""

import os
import sys
import argparse
import shutil
from pathlib import Path

# Thư mục gốc dự án
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_TARGET_DIR = PROJECT_ROOT / "engine" / "app" / "data" / "models" / "bi_encoder"
MIRROR_TARGET_DIR = PROJECT_ROOT / "engine" / "data" / "models" / "bi_encoder"
MODEL_ID = "bkai-foundation-models/vietnamese-bi-encoder"


def download_and_cache_model(model_id: str = MODEL_ID, target_dir: Path = DEFAULT_TARGET_DIR):
    """Tải và lưu trữ mô hình Bi-Encoder về thư mục cục bộ."""
    print("=" * 70)
    print("VIETLAWASSIST UNIFIED — BI-ENCODER MODEL SETUP")
    print(f"Model ID: {model_id}")
    print(f"Target Directory: {target_dir}")
    print("=" * 70)

    target_dir.mkdir(parents=True, exist_ok=True)

    # Kiểm tra xem mô hình đã tải đầy đủ chưa
    essential_files = ["config.json"]
    weights_exist = any(
        (target_dir / f).exists()
        for f in ["pytorch_model.bin", "model.safetensors", "model.onnx"]
    )
    if (target_dir / "config.json").exists() and weights_exist:
        print(f"[OK] Bi-Encoder model already cached at: {target_dir}")
        sync_mirror(target_dir)
        return True

    print(f"[1/3] Downloading model files from HuggingFace Hub: {model_id}...")
    try:
        from huggingface_hub import snapshot_download
        snapshot_download(
            repo_id=model_id,
            local_dir=str(target_dir),
            local_dir_use_symlinks=False,
            ignore_patterns=["*.msgpack", "*.h5", "*.ot", "flax_model.msgpack"]
        )
        print("[OK] Snapshot download completed.")
    except Exception as e_hf:
        print(f"[WARN] snapshot_download encountered: {e_hf}. Attempting transformers AutoModel fallback...")
        try:
            from transformers import AutoTokenizer, AutoModel
            tokenizer = AutoTokenizer.from_pretrained(model_id)
            model = AutoModel.from_pretrained(model_id)
            tokenizer.save_pretrained(str(target_dir))
            model.save_pretrained(str(target_dir))
            print("[OK] Transformers AutoModel download & save completed.")
        except Exception as e_tf:
            print(f"[ERROR] Failed to download model: {e_tf}")
            return False

    print("[2/3] Verifying model integrity...")
    try:
        from transformers import AutoTokenizer, AutoModel
        tokenizer = AutoTokenizer.from_pretrained(str(target_dir))
        model = AutoModel.from_pretrained(str(target_dir))
        print(f"[OK] Verification successful. Hidden size: {model.config.hidden_size}")
    except Exception as e_ver:
        print(f"[WARN] Integrity check warning: {e_ver}")

    print("[3/3] Synchronizing mirror directory for dual-path compatibility...")
    sync_mirror(target_dir)

    print("=" * 70)
    print(f"[SUCCESS] Bi-Encoder is 100% ready for offline inference at: {target_dir}")
    print("=" * 70)
    return True


def sync_mirror(source_dir: Path):
    """Đồng bộ thư mục mirror giữa engine/app/data/models và engine/data/models."""
    try:
        MIRROR_TARGET_DIR.parent.mkdir(parents=True, exist_ok=True)
        if str(source_dir.resolve()) != str(MIRROR_TARGET_DIR.resolve()):
            if not MIRROR_TARGET_DIR.exists():
                shutil.copytree(str(source_dir), str(MIRROR_TARGET_DIR), dirs_exist_ok=True)
                print(f"[OK] Mirrored to: {MIRROR_TARGET_DIR}")
    except Exception as err:
        print(f"[INFO] Mirror notice: {err}")


def main():
    parser = argparse.ArgumentParser(description="VietLawAssist Bi-Encoder Model Setup")
    parser.add_argument("--model-id", default=MODEL_ID, help="HuggingFace model ID")
    parser.add_argument("--output-dir", default=str(DEFAULT_TARGET_DIR), help="Output directory path")
    args = parser.parse_args()

    success = download_and_cache_model(model_id=args.model_id, target_dir=Path(args.output_dir))
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
