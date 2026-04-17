"""
VietLawAssist Unified — Base GGUF Model Downloader
=================================================
Tự động tải Base Model Qwen GGUF Q4_K_M chính thức từ Hugging Face
vào thư mục engine/serving/models/ để phục vụ Native LoRA Runtime.
"""

import sys
import argparse
import urllib.request
from pathlib import Path

# Đảm bảo in UTF-8
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SERVING_MODELS_DIR = PROJECT_ROOT / "engine" / "serving" / "models"

MODELS_INFO = {
    "7b": {
        "url": "https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/resolve/main/qwen2.5-7b-instruct-q4_k_m.gguf",
        "file_name": "qwen2.5-7b-instruct-q4_k_m.gguf",
        "approx_size_gb": 4.68,
        "name": "Qwen2.5-7B-Instruct (Q4_K_M)"
    },
    "3b": {
        "url": "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf",
        "file_name": "qwen2.5-3b-instruct-q4_k_m.gguf",
        "approx_size_gb": 1.93,
        "name": "Qwen2.5-3B-Instruct (Q4_K_M)"
    }
}


def download_with_progress(url: str, dest_path: Path):
    """Tải tệp lớn với thanh tiến trình trực quan."""
    print(f"[INFO] Bắt đầu tải từ: {url}")
    print(f"[INFO] Đích lưu trữ: {dest_path}")

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = dest_path.with_suffix(".download")

    class DownloadProgressBar:
        def __init__(self):
            self.last_percent = -1

        def __call__(self, block_num, block_size, total_size):
            downloaded = block_num * block_size
            if total_size > 0:
                percent = min(100, int(downloaded * 100 / total_size))
                if percent != self.last_percent and percent % 5 == 0:
                    mb_down = downloaded / (1024 * 1024)
                    mb_total = total_size / (1024 * 1024)
                    print(f"   [INFO] Tiến độ: {percent}% ({mb_down:.1f} MB / {mb_total:.1f} MB)")
                    self.last_percent = percent

    try:
        urllib.request.urlretrieve(url, temp_path, reporthook=DownloadProgressBar())
        temp_path.replace(dest_path)
        print(f"[OK] Đã tải xong thành công: {dest_path.name}")
    except Exception as e:
        if temp_path.exists():
            temp_path.unlink()
        print(f"[FAIL] Lỗi khi tải mô hình: {e}")
        print("[INFO] Bạn có thể tải thủ công bằng trình duyệt hoặc IDM theo URL trên rồi đặt vào thư mục models/.")
        sys.exit(1)


def main():
    parser = argparse.ArgumentParser(description="Tải Base Model GGUF cho VietLawAssist")
    parser.add_argument("--model", type=str, choices=["3b", "7b"], default="7b", help="Phiên bản mô hình ('3b' hoặc '7b')")
    args = parser.parse_args()

    info = MODELS_INFO[args.model]
    target_file = SERVING_MODELS_DIR / info["file_name"]

    print("=" * 80)
    print(f"  VIETLAWASSIST UNIFIED — BASE GGUF DOWNLOADER ({args.model.upper()})")
    print("=" * 80)
    print(f"• Mô hình: {info['name']}")
    print(f"• Dung lượng ước tính: ~{info['approx_size_gb']} GB")

    if target_file.exists():
        size_gb = target_file.stat().st_size / (1024**3)
        print(f"[OK] Tệp '{info['file_name']}' đã tồn tại trên đĩa ({size_gb:.2f} GB).")
        print("Không cần tải lại!")
        return

    download_with_progress(info["url"], target_file)


if __name__ == "__main__":
    main()
