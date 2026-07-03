---
name: kaggle-qlora-gguf
description: "Turnkey SOP and reference templates for 4-bit QLoRA fine-tuning, weight merging, and GGUF Q4_K_M quantization on Kaggle GPU T4 with zero deadlocks and automatic conflict resolution."
---

# Kaggle QLoRA Fine-Tuning & GGUF Quantization SOP

Tài liệu chuẩn hóa quy trình (Standard Operating Procedure) huấn luyện mô hình ngôn ngữ lớn (LLM) bằng kỹ thuật QLoRA 4-bit và xuất xưởng định dạng GGUF Q4_K_M phục vụ suy luận CPU C++ trên hạ tầng Kaggle.

---

## 1. KIẾN TRÚC TÁCH RỜI (DECOUPLED 2-STAGE NOTEBOOK PATTERN)

Để tối ưu hóa thời gian tính toán và hạn ngạch tài nguyên trên Kaggle:

```
┌─────────────────────────────────────────────────────────────┐
│ STAGE 1: HUẤN LUYỆN QLoRA (GPU T4 x2 — 160 phút)            │
│ • Chạy nền: Save & Run All (Commit)                         │
│ • Native PyTorch isolated CLI script                        │
│ • Đầu ra: adapter_model.safetensors / vietlaw_lora.zip      │
└──────────────────────────────┬──────────────────────────────┘
                               │ Output gắn vào Input
                               ▼
┌─────────────────────────────────────────────────────────────┐
│ STAGE 2 (CHUẨN CHỦ ĐẠO): NATIVE LORA TO GGUF (CPU — 30s)    │
│ • Dùng llama.cpp convert_lora_to_gguf.py --base-model-id    │
│ • Không nạp Base weights FP16, không sợ tràn 20GB đĩa        │
│ • Đầu ra: vietlaw_lora_7b.gguf (~81MB) / 3b.gguf (~60MB)    │
│ • Phục vụ: llama-server.exe -m base.gguf --lora lora.gguf    │
└─────────────────────────────────────────────────────────────┘
```

---

## 2. NGUYÊN TẮC VÀNG CHỐNG LỖI (CRITICAL DEFENSES)

### 2.1. Chống Multi-GPU Deadlock trên Tesla T4 x2
* **Hiện tượng:** Hugging Face `Trainer` khi phát hiện 2 GPU mà không có `torchrun` sẽ tự động bọc mô hình vào `DataParallel`, gây xung đột bộ nhớ với `bitsandbytes` NF4 và treo vĩnh viễn (Silent Freeze).
* **Giải pháp:** Tách toàn bộ vòng lặp huấn luyện ra file script riêng (`train_qlora.py`) và thực thi bằng:
  ```bash
  !CUDA_VISIBLE_DEVICES=0 python /kaggle/working/train_qlora.py
  ```

### 2.2. Response Loss Masking Không Phụ Thuộc Thư Viện (Zero-Dependency)
* Không dùng `trl.DataCollatorForCompletionOnlyLM` (dễ gãy do thay đổi API).
* Tự tính độ dài prompt và gán nhãn `-100`:
  ```python
  prompt_ids = tokenizer(prompt_text, add_special_tokens=False)["input_ids"]
  full_ids = tokenizer(full_text, truncation=True, max_length=1536, add_special_tokens=False)["input_ids"]
  prompt_len = min(len(prompt_ids), len(full_ids))
  labels = [-100] * prompt_len + full_ids[prompt_len:]
  ```

### 2.3. Tránh Tràn Hạn Mức Đĩa 20GB Bằng Native LoRA SOP (Zero Disk Crash)
* **Bẫy Monolithic Merge:** Với mô hình 7B, nạp Base Model FP16 (~15GB) + lưu Merged Model (~15GB) sẽ tiêu tốn >30GB đĩa, khiến Kaggle sập ngay tại mốc 34%.
* **Giải pháp Native LoRA:** Dùng `convert_lora_to_gguf.py` với cờ `--base-model-id <repo_id>`. Công cụ chỉ đọc metadata cấu hình từ HuggingFace và chuyển đổi trực tiếp trọng số LoRA thành tệp GGUF adapter siêu nhẹ (~60MB cho 3B, ~81MB cho 7B) trong 30 giây mà không cần lưu model FP16.

### 2.4. Đường Dẫn Tự Phục Hồi (Self-Healing Storage Resolution)
* Không hardcode đường dẫn khi nạp LoRA ở Stage 2. Quét đệ quy đa nguồn (cả thư mục lồng nhau và tệp zip):
  ```python
  candidates = glob.glob("/kaggle/input/**/adapter_config.json", recursive=True)
  if not candidates:
      # Tự động trích xuất từ file zip nếu có
      zips = glob.glob("/kaggle/input/**/*.zip", recursive=True)
      if zips:
          with zipfile.ZipFile(zips[0], 'r') as z:
              z.extractall("/kaggle/working/extracted_lora")
          candidates = glob.glob("/kaggle/working/**/adapter_config.json", recursive=True)
  ADAPTER_DIR = os.path.dirname(candidates[0])
  ```

---

## 3. MẪU MÃ NGUỒN STAGE 2 CHUẨN: NATIVE LORA GGUF CONVERTER (TURNKEY 30s)

Áp dụng cho cả 3B (`Qwen/Qwen2.5-3B-Instruct`) và 7B (`Qwen/Qwen2.5-7B-Instruct`):

```python
# ==============================================================================
# CELL XUẤT XƯỞNG GGUF LORA ADAPTER (STAGE 2 — TURNKEY NATIVE LORA PIPELINE)
# Môi trường Kaggle: Accelerator: CPU | Internet: ON | Runtime: ~30 giây
# ==============================================================================
import os, sys, glob, shutil, zipfile
from pathlib import Path

# 1. Cài đặt thư viện chuyển đổi
!pip install -q -U gguf sentencepiece protobuf "transformers>=4.45.0" "peft>=0.13.0"

# 2. Clone shallow llama.cpp để lấy convert_lora_to_gguf.py
if not os.path.exists("llama.cpp"):
    !git clone --depth 1 https://github.com/ggml-org/llama.cpp.git

# 3. Định vị Adapter tự phục hồi (Self-Healing)
candidates = glob.glob("/kaggle/input/**/adapter_config.json", recursive=True)
if not candidates:
    zips = glob.glob("/kaggle/input/**/*.zip", recursive=True)
    if zips:
        with zipfile.ZipFile(zips[0], 'r') as z:
            z.extractall("/kaggle/working/extracted_lora")
        candidates = glob.glob("/kaggle/working/**/adapter_config.json", recursive=True)
    if not candidates:
        raise FileNotFoundError("🚨 Không tìm thấy adapter_config.json trong /kaggle/input/!")

ADAPTER_DIR = str(Path(candidates[0]).parent)
print(f"✓ Tìm thấy LoRA Adapter tại: {ADAPTER_DIR}")

# 4. Chuyển đổi LoRA sang GGUF (Thay đổi --base-model-id tùy 3B hay 7B)
MODEL_ID = "Qwen/Qwen2.5-7B-Instruct"  # hoặc "Qwen/Qwen2.5-3B-Instruct"
OUTPUT_GGUF = "/kaggle/working/vietlaw_lora_7b.gguf"

!python llama.cpp/convert_lora_to_gguf.py {ADAPTER_DIR} --outfile {OUTPUT_GGUF} --outtype f16 --base-model-id {MODEL_ID}

# 5. Dọn dẹp
if os.path.exists("/kaggle/working/extracted_lora"):
    shutil.rmtree("/kaggle/working/extracted_lora", ignore_errors=True)
shutil.rmtree("/kaggle/working/llama.cpp", ignore_errors=True)

print(f"🎉 XUẤT XƯỞNG THÀNH CÔNG: {OUTPUT_GGUF} ({os.path.getsize(OUTPUT_GGUF) / 1024 / 1024:.2f} MB)")
```
