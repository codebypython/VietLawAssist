# Bài 7 · QLoRA, ChatML Loss Masking & DPO

**Thời lượng:** 10–15 phút · **Mục tiêu:** Hiểu chính xác token nào được tính loss khi SFT, tại sao phải cô lập `CUDA_VISIBLE_DEVICES=0` trên Kaggle T4×2, và điều kiện khoa học để kết luận fine-tune có ích.

## 1. Bản chất kỹ thuật & Sơ đồ trực quan

```mermaid
flowchart LR
    SYS["&lt;|im_start|&gt;system + user + RAG context"] -->|label = -100 · Không tính loss| LOSS[Cross-Entropy Loss]
    AST["&lt;|im_start|&gt;assistant + Lời giải chuẩn&lt;|im_end|&gt;"] -->|label = token_id · Tính loss| LOSS
```

- **Response Loss Masking (`-100`):** Trong PyTorch `CrossEntropyLoss(ignore_index=-100)`, toàn bộ phần prompt hệ thống + ngữ cảnh RAG dài hàng nghìn token được gán nhãn `-100`. Gradient **chỉ** cập nhật trên phần trả lời của `assistant` (`target_str`), tránh lãng phí dung lượng LoRA để học thuộc lòng câu hỏi.
- **Kỷ luật Kaggle GPU T4×2 (`AGENTS.md`):** Luôn chạy script Python độc lập qua `!CUDA_VISIBLE_DEVICES=0 python train_raft_sft_v2.py` để tránh deadlock đa GPU của HuggingFace `Trainer`, và giải phóng bộ nhớ FP16 trước khi lượng tử hóa GGUF Q4_K_M.
- **DPO (`train_dpo_v2.py`):** Tối ưu trực tiếp xác suất chọn `chosen` cao hơn `rejected` so với mô hình tham chiếu (`ref_model`), không cần train reward model riêng.

## 2. Bằng chứng thật & Giới hạn hiện tại

- **Đã xác minh ở mã & pipeline:** `format_chatml_prompt_and_target` và toàn bộ suite `test_phase4_v22_post_training.py` (gồm chunked CE loss và T4-safe DPO trainer) chạy qua trong `pytest`.
- **Chưa xác minh trên checkpoint thật:** Lượt huấn luyện Kaggle GPU cho `C3b`/`C4` trên tập v2.2 **chưa chạy**. Để kết luận fine-tune có ích, bắt buộc phải đo chuỗi **Base Qwen 7B → SFT → DPO** trên cùng `runtime_data/vietlaw_v2.db`, cùng tham số suy luận và cùng `blind_eval_40.json` (Base đã có baseline M4: **8,07/10**, 2 lỗi nghiêm trọng).

## 3. Thực hành 1 lệnh

```powershell
.\.venv\Scripts\python.exe docs/learning/scripts/run_lab.py --lab 7
```

## 4. Câu hỏi tự vấn (Phỏng vấn & Bảo vệ PBL6)

1. Nếu quên gán `-100` cho phần prompt RAG trong SFT, mô hình sẽ gặp vấn đề gì?
2. Tại sao sau khi lượng tử hóa sang GGUF `Q4_K_M` bắt buộc phải đánh giá lại trên `blind_eval_40.json`?
3. Dựa vào kết quả M4 của Base Qwen 7B (2 lỗi `BLIND_VPPL_01` và `BLIND_TF_03`), bạn kỳ vọng bước SFT/DPO v2.2 phải cải thiện chỉ số nào trước tiên?
