"""
VietLawAssist Unified — Local LoRA-to-GGUF Converter
====================================================
Chuyển đổi LoRA Adapter từ file zip (hoặc thư mục) tải về từ Kaggle
sang tệp vietlaw_lora_7b.gguf (hoặc vietlaw_lora_3b.gguf) ngay trên máy cá nhân
trong vòng 5 giây mà không cần RAM lớn hay GPU!
"""

import sys
import zipfile
import subprocess
import argparse
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SERVING_MODELS_DIR = PROJECT_ROOT / "engine" / "serving" / "models"


def _safe_extract_zip(zf: zipfile.ZipFile, dest_dir: Path) -> None:
    """Extract zip archive while rejecting Zip-Slip path traversal entries."""
    dest_root = dest_dir.resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    for member in zf.infolist():
        target_path = (dest_root / member.filename).resolve()
        if target_path != dest_root and dest_root not in target_path.parents:
            raise ValueError(f"Unsafe zip member path rejected: {member.filename}")
    zf.extractall(str(dest_root))


def _is_opposite_tag(path_obj: Path, model_tag: str) -> bool:
    other = "7b" if model_tag == "3b" else "3b"
    lp = str(path_obj).lower()
    return f"qwen{other}" in lp or f"_{other}." in lp or f"_{other}/" in lp or f"_{other}\\" in lp or lp.endswith(f"_{other}")


def main():
    parser = argparse.ArgumentParser(description="Chuyển đổi LoRA Adapter sang GGUF tại máy local")
    parser.add_argument("--model", type=str, choices=["3b", "7b"], default="7b", help="Phiên bản mô hình ('3b' hoặc '7b')")
    parser.add_argument("--adapter_zip", type=str, default=None, help="Đường dẫn tệp zip hoặc thư mục adapter")
    parser.add_argument("--output", type=str, default=None, help="Đường dẫn tệp GGUF đầu ra tùy chọn (staging)")
    parser.add_argument("--install-deps", action="store_true", help="Tự động cài đặt phụ thuộc chuyển đổi (torch cpu, transformers) nếu thiếu")
    args = parser.parse_args()

    model_tag = args.model
    base_name = f"Qwen/Qwen2.5-{model_tag.upper()}-Instruct"
    target_lora_name = f"vietlaw_lora_{model_tag}.gguf"
    target_lora_path = Path(args.output).resolve() if args.output else (SERVING_MODELS_DIR / target_lora_name)

    print("=" * 80)
    print(f"  VIETLAWASSIST UNIFIED — LOCAL LORA TO GGUF CONVERTER ({model_tag.upper()})")
    print("=" * 80)

    # 1. Định vị Adapter (ưu tiên đúng model_tag '3b' hoặc '7b', chặn nhầm trọng số chéo)
    candidates: list = [
        args.adapter_zip,
        PROJECT_ROOT / f"vietlaw_lora_adapter_{model_tag}.zip",
        PROJECT_ROOT / f"qwen{model_tag}_vietlaw_adapter",
        PROJECT_ROOT / "academic_governance" / f"qwen{model_tag}_vietlaw_adapter",
        PROJECT_ROOT / "academic_governance" / f"vietlaw_lora_adapter_{model_tag}",
    ]
    if model_tag == "3b":
        candidates.extend(
            [
                PROJECT_ROOT / "vietlaw_lora_adapter.zip",
                PROJECT_ROOT / "academic_governance" / "vietlaw_lora_adapter",
            ]
        )

    adapter_dir = None
    for cand in candidates:
        if not cand:
            continue
        p = Path(cand)
        if not args.adapter_zip and _is_opposite_tag(p, model_tag):
            continue
        if p.is_file() and p.suffix.lower() == ".zip":
            extract_to = PROJECT_ROOT / "academic_governance" / f"vietlaw_lora_adapter_{model_tag}"
            print(f"[INFO] Đang giải nén {p.name} vào {extract_to}...")
            with zipfile.ZipFile(p, "r") as z:
                _safe_extract_zip(z, extract_to)
            adapter_dir = extract_to
            break
        elif p.is_dir() and (p / "adapter_config.json").exists():
            adapter_dir = p
            break

    if not adapter_dir or not (adapter_dir / "adapter_config.json").exists():
        # Kiểm tra đệ quy trong thư mục trích xuất
        if adapter_dir:
            sub = list(adapter_dir.glob("**/adapter_config.json"))
            if sub:
                adapter_dir = sub[0].parent
        if not adapter_dir or not (adapter_dir / "adapter_config.json").exists():
            print(f"[FAIL] Không tìm thấy LoRA Adapter cho phiên bản {model_tag.upper()}!")
            print(f"[INFO] Vui lòng tải file 'vietlaw_lora_adapter_{model_tag}.zip' từ Kaggle và đặt vào thư mục gốc dự án.")
            sys.exit(1)

    print(f"[OK] Tìm thấy LoRA Adapter tại: {adapter_dir}")

    # 2. Kiểm tra phụ thuộc cần thiết (transformers, torch)
    missing_deps = []
    try:
        import transformers
    except ImportError:
        missing_deps.append("transformers")
    try:
        import torch
    except ImportError:
        missing_deps.append("torch")

    if missing_deps:
        print(f"[WARN] Thiếu thư viện chuyển đổi: {', '.join(missing_deps)}")
        if args.install_deps:
            print("[INFO] Đang cài đặt thư viện chuyển đổi nhẹ (PyTorch CPU & Transformers)...")
            pip_torch = [
                sys.executable, "-m", "pip", "install", "-q",
                "torch", "--index-url", "https://download.pytorch.org/whl/cpu"
            ]
            r1 = subprocess.run(pip_torch)
            if r1.returncode != 0:
                print("[FAIL] Cài đặt torch thất bại.")
                sys.exit(1)
            pip_tf = [
                sys.executable, "-m", "pip", "install", "-q",
                "transformers", "peft", "sentencepiece", "protobuf"
            ]
            r2 = subprocess.run(pip_tf)
            if r2.returncode != 0:
                print("[FAIL] Cài đặt transformers thất bại.")
                sys.exit(1)
            print("[OK] Cài đặt phụ thuộc hoàn tất.")
        else:
            print("=" * 80)
            print("  CHẨN ĐOÁN LỖI THIẾU THƯ VIỆN & 2 HƯỚNG XỬ LÝ (ZERO-CONFUSION)")
            print("=" * 80)
            print("  Môi trường ảo (.venv) cục bộ được thiết kế tối giản cho Inference API,")
            print("  không chứa sẵn các gói chuyển đổi trọng số LoRA (torch, transformers).")
            print("")
            print("  HƯỚNG 1 (Khuyên dùng - Chuyển đổi trực tiếp trên máy bằng 1 cờ lệnh):")
            print(f"    .\\.venv\\Scripts\\python.exe academic_governance\\scripts\\convert_lora_local.py --model {model_tag} --install-deps")
            print("    (Script sẽ tự tải bản CPU wheel nhẹ ~160MB và thực hiện chuyển đổi ngay lập tức)")
            print("")
            print("  HƯỚNG 2 (Không cài đặt gì vào máy - Dùng Kaggle CPU 30 giây):")
            print(f"    Sử dụng notebook: academic_governance/notebooks/04_merge_and_quantize_{model_tag}_stage2.ipynb")
            print(f"    Chạy trên CPU Kaggle miễn phí, tải về tệp {target_lora_name} đặt vào engine\\serving\\models\\")
            print("=" * 80)
            sys.exit(1)

    # 3. Kiểm tra bộ chuyển đổi convert_lora_to_gguf.py từ llama.cpp
    llama_cpp_dir = PROJECT_ROOT / "llama.cpp"
    convert_script = llama_cpp_dir / "convert_lora_to_gguf.py"

    if not convert_script.exists():
        print("[INFO] Đang clone llama.cpp để lấy công cụ convert_lora_to_gguf.py...")
        res = subprocess.run(["git", "clone", "--depth", "1", "https://github.com/ggml-org/llama.cpp.git", str(llama_cpp_dir)], capture_output=True, text=True)
        if res.returncode != 0:
            print(f"[FAIL] Lỗi clone llama.cpp: {res.stderr}")
            sys.exit(1)

    # 4. Thực thi chuyển đổi với working directory là llama_cpp_dir
    target_lora_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"[INFO] Đang chuyển đổi sang {target_lora_path}...")

    cmd = [
        sys.executable,
        str(convert_script),
        str(adapter_dir),
        "--outfile", str(target_lora_path),
        "--outtype", "f16",
        "--base-model-id", base_name
    ]

    res = subprocess.run(cmd, capture_output=True, text=True, cwd=str(llama_cpp_dir))
    if res.returncode != 0:
        print(f"[FAIL] Lỗi khi chuyển đổi LoRA: {res.stderr or res.stdout}")
        sys.exit(1)

    size_mb = target_lora_path.stat().st_size / (1024 * 1024)
    print(f"[OK] Xuất xưởng thành công {target_lora_path.name} ({size_mb:.2f} MB) vào {target_lora_path.parent}!")
    print("=" * 80)


if __name__ == "__main__":
    main()
