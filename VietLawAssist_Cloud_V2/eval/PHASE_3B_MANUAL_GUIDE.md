# Cẩm Nang Thao Tác Thủ Công Chặng 3B (Chi Phí $0 — Kaggle T4x2 + Box Chat)

Tài liệu này hướng dẫn từng bước để bạn tự chạy **Decision Gate Chặng 3B** (`C1` vs `C2` trên GPU thật + chấm điểm `$0` bằng Box Chat Gemini/ChatGPT/Claude) trước khi chuyển sang **Phase 4 (Fine-Tuning)**.

**Nguyên tắc bắt buộc:**
- Toàn bộ lệnh bên dưới chạy tại thư mục gốc dự án `d:\Development\DUT\ventures\PBL6_VietLawAssist_Unified` bằng **Windows PowerShell**.
- Cổng hợp lệ Decision Gate yêu cầu `server_online == true` và `raw_llm_rate >= 0.95` (không dùng `--dry-run`).

---

## Bước 1: Duyệt `holdout_v2.json` và Đóng Băng `holdout_v2.sha256`

1. Mở tệp `VietLawAssist_Cloud_V2/contracts/holdout_v2.json`, rà soát nhanh nội dung 100 câu hỏi (8 modes, 7 câu bẫy Abstain Gate, các bài tập chia thừa kế và độ tuổi TNHS).
2. Kiểm tra toàn vẹn cấu trúc và khớp 100% mã điều luật với `vietlaw_v2.db`:
   ```powershell
   .\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.eval.freeze_holdout --check-only
   ```
3. Sau khi hài lòng, chạy lệnh đánh dấu `human_verified=true` cho cả 100 câu và đóng băng ra `VietLawAssist_Cloud_V2/contracts/holdout_v2.sha256`:
   ```powershell
   .\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.eval.freeze_holdout --mark-verified --freeze
   ```
4. Xác minh lại chữ ký SHA-256:
   ```powershell
   .\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.eval.freeze_holdout --verify-freeze
   ```
   Kỳ vọng: `"matched": true`.

---

## Bước 2: Mở Kaggle Notebook T4x2 ($0) + `llama-server` + Cloudflare Tunnel

1. Truy cập Kaggle Notebooks -> Tạo Notebook mới -> **Settings**:
   - **Accelerator:** `GPU T4 x2`
   - **Internet:** `ON`
2. Upload tệp `VietLawAssist_Cloud_V2/deploy/kaggle_llamacpp_tunnel.ipynb` và chạy tuần tự từ Cell 1 đến Cell 5.
   - Notebook tự động tải `Qwen2.5-7B-Instruct-Q5_K_M.gguf`, biên dịch `llama-server` CUDA (`SM 7.5`), cô lập `CUDA_VISIBLE_DEVICES=0` tránh deadlock và mở `cloudflared` tunnel.
3. Khi Cell 5 in ra dòng:
   ```text
   [OK] ENDPOINT FOR LOCAL EVAL: https://<ten-ngau-nhien>.trycloudflare.com/v1
   ```
   Hãy copy URL đó và kiểm tra ngay từ PowerShell trên máy bạn:
   ```powershell
   $TUNNEL_URL = "https://<ten-ngau-nhien>.trycloudflare.com/v1"
   curl.exe -s "$TUNNEL_URL/models"
   ```
   Kỳ vọng: Trả về JSON chứa `"id": "Qwen/Qwen2.5-7B-Instruct-Q5_K_M"`.

---

## Bước 3: Chạy Ablation Decision Gate (`C1` và `C2`)

### Phương án khuyến nghị (Nhanh): `--mini-gate` (24 câu = 3 câu/mode)
Chạy `C1` (Base 7B Zero-shot) và `C2` (Base 7B + RAG V2 + Symbolic V2):
```powershell
$TUNNEL_URL = "https://<ten-ngau-nhien>.trycloudflare.com/v1"
$MODEL_ID   = "Qwen/Qwen2.5-7B-Instruct-Q5_K_M"

# Chạy C1 (24 câu)
.\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.eval.run_ablation --config C1 --mini-gate --endpoint $TUNNEL_URL --model $MODEL_ID

# Chạy C2 (24 câu)
.\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.eval.run_ablation --config C2 --mini-gate --endpoint $TUNNEL_URL --model $MODEL_ID
```

*Mẹo:* Nếu tunnel bị rớt giữa chừng, chỉ cần mở lại tunnel lấy `$TUNNEL_URL` mới và thêm cờ `--resume` vào cuối lệnh trên để chạy tiếp các câu còn thiếu.

*(Tùy chọn Full 100 câu)*: Bỏ cờ `--mini-gate` để chạy đủ 100 câu (`C1_full100`, `C2_full100`).

Kiểm tra nhanh `run_meta.json` sau khi chạy:
```powershell
Get-Content VietLawAssist_Cloud_V2\eval\runs\C2_mini24\run_meta.json
```
Xác nhận `"server_online": true` và `"raw_llm_rate" >= 0.95`.

---

## Bước 4: Xuất Batch Markdown và Chấm Điểm Bằng Box Chat ($0)

1. Xuất batch cho `C1` và `C2` (mặc định 12 câu/file -> mỗi cấu hình 2 file Markdown):
   ```powershell
   .\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.eval.export_judge_batches --run-dir VietLawAssist_Cloud_V2/eval/runs/C1_mini24 --batch-size 12
   .\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.eval.export_judge_batches --run-dir VietLawAssist_Cloud_V2/eval/runs/C2_mini24 --batch-size 12
   ```
2. Đường dẫn các file batch cần mở:
   - **C1:**
     - `VietLawAssist_Cloud_V2/eval/runs/C1_mini24/judge_batches/batch_01_of_02.md`
     - `VietLawAssist_Cloud_V2/eval/runs/C1_mini24/judge_batches/batch_02_of_02.md`
   - **C2:**
     - `VietLawAssist_Cloud_V2/eval/runs/C2_mini24/judge_batches/batch_01_of_02.md`
     - `VietLawAssist_Cloud_V2/eval/runs/C2_mini24/judge_batches/batch_02_of_02.md`
3. Mở từng file `.md`, copy toàn bộ nội dung dán vào **Box Chat (Gemini / ChatGPT / Claude)**. Box Chat sẽ trả về **1 khối JSON**.
4. Tạo thư mục lưu kết quả trả về và dán từng khối JSON vào đúng tệp tương ứng:
   ```powershell
   New-Item -ItemType Directory -Force -Path VietLawAssist_Cloud_V2/eval/judge_replies/C1_mini24 | Out-Null
   New-Item -ItemType Directory -Force -Path VietLawAssist_Cloud_V2/eval/judge_replies/C2_mini24 | Out-Null
   ```
   Lưu thành:
   - `VietLawAssist_Cloud_V2/eval/judge_replies/C1_mini24/batch_01.json`
   - `VietLawAssist_Cloud_V2/eval/judge_replies/C1_mini24/batch_02.json`
   - `VietLawAssist_Cloud_V2/eval/judge_replies/C2_mini24/batch_01.json`
   - `VietLawAssist_Cloud_V2/eval/judge_replies/C2_mini24/batch_02.json`
5. *(Chấm chéo 20% thủ công để tính Cohen's Kappa)*: Mở `VietLawAssist_Cloud_V2/eval/runs/C2_mini24/judge_batches/human_spotcheck_template.json`, tự điền trường `"human_total_score"` (thang 0..10) cho 5 câu mẫu.

---

## Bước 5: Tổng Hợp Báo Cáo Decision Gate & Error Taxonomy

1. Nhập điểm `C1`:
   ```powershell
   .\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.eval.import_judge_scores `
     --run-dir VietLawAssist_Cloud_V2/eval/runs/C1_mini24 `
     --replies-dir VietLawAssist_Cloud_V2/eval/judge_replies/C1_mini24
   ```
2. Nhập điểm `C2` (kèm so sánh Delta với `C1` và Cohen's Kappa từ 20% spot-check):
   ```powershell
   .\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.eval.import_judge_scores `
     --run-dir VietLawAssist_Cloud_V2/eval/runs/C2_mini24 `
     --replies-dir VietLawAssist_Cloud_V2/eval/judge_replies/C2_mini24 `
     --human-spotcheck VietLawAssist_Cloud_V2/eval/runs/C2_mini24/judge_batches/human_spotcheck_template.json `
     --compare-with VietLawAssist_Cloud_V2/eval/runs/C1_mini24/decision_gate_report.json
   ```
3. Mở tệp báo cáo kết quả:
   - `VietLawAssist_Cloud_V2/eval/runs/C2_mini24/decision_gate_report.md`

### Điều Kiện Chốt Để Mở Đoạn Chat Phase 4 (Fine-Tuning)
- [ ] `holdout_v2.sha256` đã được tạo và khớp `verify-freeze`.
- [ ] `Validity Gate` của cả `C1` và `C2` đạt `PASS` (`server_online == true`, `raw_llm_rate >= 0.95`, `is_mock == false`).
- [ ] `C2` có điểm trung bình cao hơn `C1` và `Abstain Gate` hoạt động đúng (nếu `Abstain` sai nhiều, sửa ngưỡng RAG trước khi sang Phase 4).
- [ ] Có bảng `Error Taxonomy` trong `decision_gate_report.md` làm cơ sở nhắm mục tiêu sinh dữ liệu RAFT/DPO ở Phase 4.
