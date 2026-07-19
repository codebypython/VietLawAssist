# Cẩm Nang Vận Hành Phase 4B Trên Kaggle `$0` (4 Stage v2.2: `01` SFT -> `01b` On-Policy Harvest -> `02` RPO+DPO -> `03` GGUF/AWQ & Ablation 5 Cấu Hình)

Tài liệu này hướng dẫn từng bước quy trình huấn luyện **`Post-Training v2.2`** hoàn chỉnh 4 giai đoạn (`01 -> 01b -> 02 -> 03`) hoàn toàn miễn phí (`$0`) trên **Kaggle T4 x2**, xuất xưởng **`vietlaw_c3b_lora_7b.gguf`** / **`vietlaw_c4_lora_7b.gguf`** / **`vietlaw_c4_awq_7b/`**, và tổng hợp **Bảng Ablation 5 cấu hình (`C1`, `C2`, `C3a`, `C3b`, `C4`) + Cohen's Kappa**.

---

## Bước 1: Upload Gói Dữ Liệu v2.2 Lên Kaggle Datasets (`$0`)

1. Xác minh chữ ký SHA-256 gói dữ liệu cục bộ trước khi tải lên:
   ```powershell
   Get-Content VietLawAssist_Cloud_V2\training\artifacts_v22\vietlaw_cloud_v2_phase4_v22_kaggle.zip.sha256
   ```
2. Truy cập **Kaggle -> Datasets -> New Dataset (Private)**, đặt tên `vietlaw-cloud-v2-phase4`, tải lên tệp:
   - `VietLawAssist_Cloud_V2/training/artifacts_v22/vietlaw_cloud_v2_phase4_v22_kaggle.zip`
   - *(Khuyên dùng cho Stage 1b On-Policy Verifier)*: đính kèm thêm `VietLawAssist_Cloud_V2/runtime_data/vietlaw_v2.db` để verifier đối chiếu `is_active = 1` trực tiếp trên SQLite khi chạy trên Kaggle.

---

## Bước 2: Chạy Stage 1 — QLoRA RAFT SFT (`01_phase4_stage1_raft_sft_c3b.ipynb` -> `C3b`)

1. Vào **Kaggle Code -> File -> Import Notebook** -> chọn `VietLawAssist_Cloud_V2/training/notebooks/01_phase4_stage1_raft_sft_c3b.ipynb`.
2. **+ Add Input:** Gắn Dataset `vietlaw-cloud-v2-phase4`.
3. **Settings:** `Accelerator: GPU T4 x2` | `Internet: ON`.
4. *(Smoke Test 3 phút trước khi chạy full)*: Trong Cell 2 hoặc cell tạm trước Cell 2, đặt `os.environ["VIETLAW_SMOKE_STEPS"] = "2"` rồi chạy Interactive Session để kiểm tra log `[SUBSTEP]`/`[STEP]`/`[ENTROPY_GUARD]` + VRAM + export `vietlaw_c3b_sft_lora.zip` hoạt động mượt trước khi bấm **Save & Run All** (đặt `"0"` cho lần chạy chính thức).
5. Bấm **Save Version -> Save & Run All (Commit)**.
   - Cấu hình v2.2: `r=8`, `lora_alpha=16`, `lora_dropout=0.10` (7 module tuyến tính), `neftune_noise_alpha=5.0` (kèm fallback embedding noise hook nếu thiếu trong `TrainingArguments`), `max_seq_len=3072`, `epochs=1.5`, `lr=5e-5`, `eval_steps=20`, `save_steps=20`, `save_total_limit=3`, `HealthyEntropyCallback` (`[ENTROPY_GUARD]` + Kill Switch `[FAIL: ENTROPY_COLLAPSE]`) + `select_healthy_checkpoint` chọn checkpoint khỏe (`prose_eval_loss >= 0.30`) có `eval_loss` thấp nhất.
   - Đầu ra: `/kaggle/working/vietlaw_c3b_sft_lora.zip` (~42 MB) + `loss_history_sft.json` + `sft_v22_vs_v20_comparison.md` + `sft_loss_curve.png`.

---

## Bước 3: Chạy Stage 1b — Thu Hoạch DPO On-Policy Từ `C3b` (`01b_phase4_harvest_on_policy_c3b.ipynb`)

1. Import Notebook `VietLawAssist_Cloud_V2/training/notebooks/01b_phase4_harvest_on_policy_c3b.ipynb`.
2. **+ Add Input:** Gắn **cả 2 nguồn**:
   - Dataset `vietlaw-cloud-v2-phase4` (chứa `dpo_prompts_v22.jsonl`, `train_dpo_v2.jsonl`, `val_dpo_v2.jsonl`, và `vietlaw_v2.db` nếu có)
   - Output của Notebook Stage 1 (`vietlaw_c3b_sft_lora.zip`)
3. **Settings:** `Accelerator: GPU T4 x2` | `Internet: ON`.
4. Bấm **Save Version -> Save & Run All (Commit)** (hỗ trợ `VIETLAW_SMOKE_STEPS=2` để kiểm tra nhanh trước khi chạy toàn bộ).
   - Sinh `n = 4` rollouts/prompt (`temperature = 0.75`, `top_p = 0.90`, `max_new_tokens = 1280`), chấm điểm tất định Task A (`json.loads` + Pydantic + solver exact match) & Task B (toán + `100%` trích dẫn khớp `[CĂN CỨ PHÁP LÝ]` + Barem + vệ sinh), ghép cặp `chosen_c3b` PASS với `rejected_c3b` FAIL độ chân thực cao theo Gate 7 (`<think>` đối xứng + tỷ lệ `0.75..1.30`, dán `"rejected_source": "on_policy_c3b"` + `rollout_provenance`). Các ca hòa giữ seed fallback chuẩn Gate 7 với nhãn trung thực `"off_policy_hard_negative"`.
   - Đầu ra: `/kaggle/working/vietlaw_v22_on_policy_dpo.zip` + `.sha256` (`train_dpo_v2.jsonl`, `val_dpo_v2.jsonl`, `harvest_telemetry.json`).

---

## Bước 4: Chạy Stage 2 — Contrastive RPO + DPO (`02_phase4_stage2_dpo_c4.ipynb` -> `C4`)

1. Import Notebook `VietLawAssist_Cloud_V2/training/notebooks/02_phase4_stage2_dpo_c4.ipynb`.
2. **+ Add Input:** Gắn **3 nguồn** (tối thiểu Stage 1 + Stage 1b):
   - Output của Notebook Stage 1 (`vietlaw_c3b_sft_lora.zip`)
   - Output của Notebook Stage 1b (`vietlaw_v22_on_policy_dpo.zip`) — script tự ưu tiên gói on-policy này trước mọi dataset tĩnh khác
   - Dataset `vietlaw-cloud-v2-phase4` (dự phòng khi cần)
3. **Settings:** `Accelerator: GPU T4 x2` | `Internet: ON`.
4. Bấm **Save Version -> Save & Run All (Commit)**.
   - Cấu hình v2.2: `epochs=1.0`, `lr=5e-6`, `beta=0.15`, `rpo_alpha=0.15` (tự dùng `RPODPOTrainer` fallback nếu bản TRL thiếu `rpo_alpha`), `eval_steps=10`, `save_steps=10`, `max_prompt_length=2048`, `max_length=3072`, Dual-Adapter PEFT (`policy` + frozen `reference` từ `C3b`, `ref_model=None`), kiểm tra chặt Gate 7 (`<think>` đối xứng + `0.75..1.30`) trước khi train.
   - Đầu ra: `/kaggle/working/vietlaw_c4_lora_7b.zip` + `loss_history_dpo.json`.

---

## Bước 5: Chạy Stage 3 — Xuất Xưởng GGUF (`C3b`/`C4`) & AWQ 4-bit (`03_phase4_stage3_export_gguf_awq.ipynb`)

1. Import Notebook `VietLawAssist_Cloud_V2/training/notebooks/03_phase4_stage3_export_gguf_awq.ipynb`.
2. **Track A (Mặc định cho Kaggle Eval `$0` — CPU ~30s):**
   - Gắn Output của Stage 1 (`VIETLAW_EXPORT_TAG="c3b"`, `vietlaw_c3b_sft_lora.zip`) hoặc Stage 2 (`VIETLAW_EXPORT_TAG="c4"`, `vietlaw_c4_lora_7b.zip`).
   - Chọn `Accelerator: None (CPU)`, `Internet: ON`.
   - Chạy ra `vietlaw_c3b_lora_7b.gguf` hoặc `vietlaw_c4_lora_7b.gguf` (kèm `.sha256`) — không sợ tràn đĩa 20GB.
3. **Track C (Tùy chọn cho RunPod vLLM ở Phase 5 — GPU T4 ~25m):**
   - Gắn Dataset Phase 4 v2.2 (`val_sft_v2.jsonl` hiệu chuẩn tiếng Việt) + Output Stage 2 (`vietlaw_c4_lora_7b.zip`).
   - Đặt `os.environ["VIETLAW_EXPORT_MODE"] = "awq"` và `os.environ["VIETLAW_EXPORT_TAG"] = "c4"` (Cell 1 tự ghim `transformers==4.47.1` + `autoawq==0.2.8`), xuất `vietlaw_c4_awq_7b/`.

---

## Bước 6: Chạy Eval `C3b` và `C4` Qua Kaggle Tunnel + PowerShell Cục Bộ

1. Mở `VietLawAssist_Cloud_V2/deploy/kaggle_llamacpp_tunnel.ipynb` trên Kaggle (`GPU T4 x2`, `Internet: ON`), gắn thêm Dataset/Output chứa `vietlaw_c3b_lora_7b.gguf` hoặc `vietlaw_c4_lora_7b.gguf`.
2. Đặt biến `GGUF_LORA_FILE = "vietlaw_c3b_lora_7b.gguf"` (lượt 1 cho `C3b`) hoặc `"vietlaw_c4_lora_7b.gguf"` (lượt 2 cho `C4`) và chạy lấy `$TUNNEL_URL`.
3. Trên **Windows PowerShell** tại gốc repo, chạy kiểm thử nhanh `--mini-gate` (24 câu) hoặc full 100 câu (bỏ `--mini-gate`) cùng benchmark Task A JSON mode (`slot_json_benchmark_33.json`):
   ```powershell
   $TUNNEL_URL = "https://<ten-ngau-nhien>.trycloudflare.com/v1"
   $MODEL_ID   = "Qwen/Qwen2.5-7B-Instruct-Q5_K_M"

   # Đánh giá C3b (SFT-only)
   .\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.eval.run_ablation --config C3b --mini-gate --load-neural-models --endpoint $TUNNEL_URL --model $MODEL_ID --adapter-tag vietlaw_c3b_lora_7b

   # Đánh giá C4 (SFT + On-Policy RPO+DPO)
   .\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.eval.run_ablation --config C4 --mini-gate --load-neural-models --endpoint $TUNNEL_URL --model $MODEL_ID --adapter-tag vietlaw_c4_lora_7b

   # Benchmark Task A Slot JSON Extraction (33 cases)
   .\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.eval.benchmark_slot_json_mode --config C4 --endpoint $TUNNEL_URL --model $MODEL_ID
   ```

---

## Bước 7: Chấm Box Chat (`$0`), 20% Human Spot-Check & Tổng Hợp Bảng Ablation 5 Cấu Hình

1. Xuất batch chấm điểm cho `C3b` và `C4`:
   ```powershell
   .\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.eval.export_judge_batches --run-dir VietLawAssist_Cloud_V2/eval/runs/C3b_mini24 --batch-size 12
   .\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.eval.export_judge_batches --run-dir VietLawAssist_Cloud_V2/eval/runs/C4_mini24 --batch-size 12
   ```
2. Chấm qua Box Chat, lưu JSON vào `VietLawAssist_Cloud_V2/eval/judge_replies/{C3b_mini24,C4_mini24}/batch_01_of_02.json` & `batch_02_of_02.json`.
3. Điền cột `"human_total_score"` (thang `0..10`) cho 20% mẫu trong:
   - `VietLawAssist_Cloud_V2/eval/runs/C2_v2_mini24/judge_batches/human_spotcheck_template.json`
   - `VietLawAssist_Cloud_V2/eval/runs/C4_mini24/judge_batches/human_spotcheck_template.json`
4. Nhập điểm từng cấu hình (kèm `--human-spotcheck` và `--compare-with`):
   ```powershell
   .\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.eval.import_judge_scores --run-dir VietLawAssist_Cloud_V2/eval/runs/C3b_mini24 --replies-dir VietLawAssist_Cloud_V2/eval/judge_replies/C3b_mini24 --compare-with VietLawAssist_Cloud_V2/eval/runs/C2_v2_mini24/decision_gate_report.json
   .\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.eval.import_judge_scores --run-dir VietLawAssist_Cloud_V2/eval/runs/C4_mini24 --replies-dir VietLawAssist_Cloud_V2/eval/judge_replies/C4_mini24 --human-spotcheck VietLawAssist_Cloud_V2/eval/runs/C4_mini24/judge_batches/human_spotcheck_template.json --compare-with VietLawAssist_Cloud_V2/eval/runs/C2_v2_mini24/decision_gate_report.json
   ```
5. Tổng hợp **Bảng Ablation 5 cấu hình (`C1`, `C2`, `C3a`, `C3b`, `C4`) + Cohen's Kappa**:
   ```powershell
   .\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.eval.import_judge_scores --ablation-summary VietLawAssist_Cloud_V2/eval/runs/C1_mini24/decision_gate_report.json VietLawAssist_Cloud_V2/eval/runs/C2_v2_mini24/decision_gate_report.json VietLawAssist_Cloud_V2/eval/runs/C3b_mini24/decision_gate_report.json VietLawAssist_Cloud_V2/eval/runs/C4_mini24/decision_gate_report.json --summary-out VietLawAssist_Cloud_V2/eval/runs/ablation_summary
   ```
   Mở `VietLawAssist_Cloud_V2/eval/runs/ablation_summary/ablation_5config_report.md` để đưa vào báo cáo bảo vệ Hội đồng.
