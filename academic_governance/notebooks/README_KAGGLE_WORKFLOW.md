# HƯỚNG DẪN HUẤN LUYỆN, XUẤT XƯỞNG GGUF & TÁI TẠO BIỂU ĐỒ CHUẨN IEEE (PHIÊN BẢN HIỆN HÀNH — 15K GOLD SFT)
### Kiến trúc Decoupled 2-Stage Native LoRA Pipeline — Qwen2.5-3B-Instruct & Qwen2.5-7B-Instruct

---

## 1. BẢNG ĐỊNH DANH TÀI NGUYÊN CHUẨN Ở PHIÊN BẢN HIỆN HÀNH

| Hạng mục | Phiên bản 3B (Mặc định Cục bộ) | Phiên bản 7B (Cloud GPU / Pro) | Ghi chú kỹ thuật |
| :--- | :--- | :--- | :--- |
| **Gói Dataset Upload Kaggle** | `academic_governance/dataset_gold/vietlaw_dataset_gold_15k_kaggle.zip` | `academic_governance/dataset_gold/vietlaw_dataset_gold_15k_kaggle.zip` | Đóng gói chung 12.000 mẫu Train, 3.000 mẫu Val, 15.000 mẫu Master, `dataset-metadata.json` và `train_qwen7b_kaggle.py` |
| **Notebook Stage 1 (QLoRA T4)** | `academic_governance/notebooks/03_qlora_vietlaw_15k_3b_stage1.ipynb` | `academic_governance/notebooks/03_qlora_vietlaw_15k_7b_stage1.ipynb` | Wrapper Turnkey đúng 2 code cell gọi tiến trình con cô lập `CUDA_VISIBLE_DEVICES=0`, tích hợp khôi phục kịch bản nhúng SHA-256 |
| **Kịch bản lõi Stage 1** | `academic_governance/scripts/train_qwen7b_kaggle.py` (`VIETLAW_MODEL_TAG=3b`) | `academic_governance/scripts/train_qwen7b_kaggle.py` (`VIETLAW_MODEL_TAG=7b`) | 4-bit NF4 QLoRA, ChatML Response Loss Masking (`-100`), EOS Pinning, `max_seq_len=2048`, `eval_batch=1`, `save_steps=50`, `SafeTimeBudget=8.5h`, `--group-by-length`, `--init-adapter` |
| **Notebook Stage 2 (GGUF LoRA)** | `academic_governance/notebooks/04_merge_and_quantize_3b_stage2.ipynb` | `academic_governance/notebooks/04_merge_and_quantize_7b_stage2.ipynb` | Chạy trên CPU Kaggle trong ~30 giây (`convert_lora_to_gguf.py`), xuất `vietlaw_lora_3b.gguf` (~60 MB) / `vietlaw_lora_7b.gguf` (~81 MB) |
| **Chuyển đổi GGUF cục bộ** | `convert_lora_local.py --model 3b` | `convert_lora_local.py --model 7b` | Chuyển `vietlaw_lora_adapter_3b.zip` / `7b.zip` sang `engine/serving/models/vietlaw_lora_<3b|7b>.gguf` |
| **Tải Base Model GGUF** | `download_base_gguf.py --model 3b` (~1.93 GB) | `download_base_gguf.py --model 7b` (~4.68 GB) | Tải mô hình gốc Q4_K_M chính thức phục vụ `llama-server.exe -m <base> --lora <adapter>` |
| **Notebook Biểu đồ Hội tụ IEEE** | `academic_governance/notebooks/05_ieee_training_dynamics_and_loss_figures.ipynb` | `academic_governance/notebooks/05_ieee_training_dynamics_and_loss_figures.ipynb` | Tái tạo trọn bộ biểu đồ động học huấn luyện, Perplexity, LR & đối sánh 3B/7B chuẩn IEEE 300 DPI (PNG + PDF) từ `loss_history.json` / `trainer_state.json` / `.zip` |
| **Notebook Biểu đồ Dataset & Benchmark IEEE** | `academic_governance/notebooks/06_ieee_dataset_and_benchmark_figures.ipynb` | `academic_governance/notebooks/06_ieee_dataset_and_benchmark_figures.ipynb` | Xuất bộ biểu đồ phân bố Stratified 15K, tỷ lệ che mặt nạ Loss Masking `-100`, Jaccard Zero-Leakage & Benchmark 300 DPI (PNG + PDF) |

*(Toàn bộ các tệp thiết kế huấn luyện thế hệ cũ 704/880 mẫu, kịch bản merge FP16 nguyên khối và thư mục đóng gói thủ công cũ đã được dọn dẹp triệt để nhằm bảo đảm một nguồn chân lý duy nhất).*

---

## 2. VÌ SAO SỬ DỤNG WRAPPER 2 CELL CÔ LẬP + NATIVE LORA GGUF SERVING?

1. **Chống 100% Deadlock trên Kaggle GPU Tesla T4 x2:** Cell 1 kiểm tra phần cứng qua `nvidia-smi` (không `import torch` trong kernel Jupyter cha để giữ trọn 100% VRAM GPU 0); Cell 2 khởi chạy `train_qwen7b_kaggle.py` trong tiến trình con độc lập với `CUDA_VISIBLE_DEVICES=0`, triệt tiêu xung đột `DataParallel` + `bitsandbytes` NF4 trên cả bản 3B và 7B.
2. **Chống tràn VRAM 15GB & Nhầm lẫn trọng số chéo (3B vs 7B):** Đặt `per_device_train_batch_size=1`, `per_device_eval_batch_size=1`, `prediction_loss_only=True`, `max_grad_norm=0.3`; cơ chế định vị tự phục hồi phân biệt tường minh tiền tố `qwen3b` và `qwen7b` để không bao giờ nạp nhầm checkpoint khác kiến trúc.
3. **Bảo vệ ngân sách phiên 12h, Nối phiên (`checkpoint-391`) & Train kế thừa (`--init-adapter`):**
   - Bản **3B (`Qwen/Qwen2.5-3B-Instruct`)**: tiêu thụ ~5.4 GB VRAM, hoàn tất trọn vẹn 12.000 mẫu (`epochs=1.0`) trong **~3.5 – 5.0 giờ** ngay trong 1 phiên Kaggle T4 duy nhất.
   - Bản **7B (`Qwen/Qwen2.5-7B-Instruct`)**: tiêu thụ ~11.8 GB VRAM; checkpoint được lưu mỗi `50` bước (`save_total_limit=2`) và `SafeTimeBudgetCallback` chủ động dừng an toàn tại mốc **`8.5h`** (dư 3.5h–6.5h trước ngưỡng ngắt 12h–15h của Kaggle để commit sạch `/kaggle/working/`).
   - **Nối phiên từ `checkpoint-391` (hoặc bất kỳ `checkpoint-*` dở dang nào):** Gắn Output của Phiên 1 vào Input của Phiên 2 và bấm **Save & Run All**. Hệ thống tự phát hiện `checkpoint-*` mới nhất, tự động tắt `--group-by-length` khi đang `resume_from_checkpoint` để bảo toàn 100% thứ tự skip bước chính xác (trong khi lượt train mới mặc định bật `group_by_length=True` giúp tăng tốc ~30%).
   - **Train kế thừa dữ liệu mới (`--init-adapter` / `VIETLAW_INIT_ADAPTER`):** Khi cần cập nhật thêm dữ liệu mới trên nền LoRA Adapter đã huấn luyện xong (không phải train lại từ đầu 12.000 mẫu), truyền `--init-adapter <path-to-adapter-dir-or-zip>` (hoặc đặt biến môi trường `VIETLAW_INIT_ADAPTER`). Hệ thống nạp `PeftModel.from_pretrained(base_model, init_adapter_dir, is_trainable=True)` với learning rate mặc định `5e-5` (có thể ghi đè qua `--learning-rate` / `VIETLAW_LEARNING_RATE`) và tách biệt hoàn toàn với `resume_from_checkpoint`.
4. **Không tràn hạn mức đĩa 20GB của Kaggle:** Xuất trọng số Native LoRA GGUF (`vietlaw_lora_3b.gguf` ~60 MB / `vietlaw_lora_7b.gguf` ~81 MB) phục vụ `llama-server.exe` thay vì hợp nhất FP16 (>30 GB).

---

## 3. QUY TRÌNH THỰC HIỆN 4 BƯỚC TRÊN KAGGLE (ÁP DỤNG CHO CẢ 3B VÀ 7B)

### BƯỚC 1: HUẤN LUYỆN TRÊN KAGGLE (STAGE 1 — GPU T4)
1. **Tạo Dataset (dùng chung 1 lần cho cả 3B và 7B):**
   - Vào Kaggle -> **Datasets -> + New Dataset** -> Kéo thả tệp `academic_governance/dataset_gold/vietlaw_dataset_gold_15k_kaggle.zip`.
   - Đặt tên gợi ý: `dut-vietlaw-assist-gold-sft` -> Bấm **Create**.
2. **Import & Chạy Notebook Wrapper 2 Cell:**
   - Chọn bản **3B**: `academic_governance/notebooks/03_qlora_vietlaw_15k_3b_stage1.ipynb`
   - Hoặc chọn bản **7B**: `academic_governance/notebooks/03_qlora_vietlaw_15k_7b_stage1.ipynb`
   - Cột phải (**Input**): Bấm **+ Add Input** -> Chọn Dataset `dut-vietlaw-assist-gold-sft`.
   - Cột phải (**Settings**): Chọn **Accelerator: GPU T4 x2** (hoặc P100), bật **Internet: ON**.
   - Bấm **Save Version -> Save & Run All (Commit)**.

### BƯỚC 2: CHUYỂN ĐỔI LORA SANG GGUF (STAGE 2 — ~30 GIÂY)
- **Cách 2A (Trên Kaggle CPU):**
  1. Import `04_merge_and_quantize_3b_stage2.ipynb` (cho 3B) hoặc `04_merge_and_quantize_7b_stage2.ipynb` (cho 7B).
  2. Bấm **+ Add Input -> Your Work** -> Gắn Notebook Stage 1 tương ứng đã hoàn tất.
  3. Chọn **Accelerator: None (CPU)**, **Internet: ON** -> Bấm **Run All** -> Tải tệp `vietlaw_lora_3b.gguf` hoặc `vietlaw_lora_7b.gguf` đặt vào `engine/serving/models/`.
- **Cách 2B (Trực tiếp trên máy cá nhân):**
  1. Tải tệp `vietlaw_lora_adapter_3b.zip` (hoặc `vietlaw_lora_adapter_7b.zip`) từ Output Stage 1 đặt vào thư mục gốc dự án.
  2. Chạy lệnh tương ứng:
     ```powershell
     .\.venv\Scripts\python.exe academic_governance/scripts/convert_lora_local.py --model 3b
     .\.venv\Scripts\python.exe academic_governance/scripts/convert_lora_local.py --model 7b
     ```

### BƯỚC 3: TÁI TẠO TRỌN BỘ BIỂU ĐỒ CHUẨN IEEE 300 DPI (PNG + PDF)
- **Qua Jupyter / Kaggle Notebook:**
  - Chạy `05_ieee_training_dynamics_and_loss_figures.ipynb` (gắn `loss_history.json` / `trainer_state.json` / Output Stage 1 của 3B và/hoặc 7B) để xuất các biểu đồ động học huấn luyện & hội tụ.
  - Chạy `06_ieee_dataset_and_benchmark_figures.ipynb` để xuất toàn bộ biểu đồ thống kê Dataset 15K, Loss Masking, Jaccard Zero-Leakage, kiểm toán Barem và Benchmark.
- **Qua dòng lệnh CLI trên máy cá nhân:**
  ```powershell
  .\.venv\Scripts\python.exe academic_governance/scripts/reconstruct_ieee_training_figures.py --suite all
  ```

### BƯỚC 4: TẢI BASE MODEL GGUF VÀ VẬN HÀNH
1. Tải Base Model GGUF chuẩn Q4_K_M (`3b` ~1.93 GB hoặc `7b` ~4.68 GB):
   ```powershell
   .\.venv\Scripts\python.exe academic_governance/scripts/download_base_gguf.py --model 3b
   .\.venv\Scripts\python.exe academic_governance/scripts/download_base_gguf.py --model 7b
   ```
2. Khởi chạy hệ thống qua `start_all.bat` (mặc định kích hoạt 3B cục bộ ổn định; hỗ trợ chuyển sang 7B khi bật `VIETLAW_DEPLOYMENT_TIER=cloud_gpu`).
