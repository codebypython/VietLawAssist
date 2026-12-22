# Bài 6 · Dữ liệu SFT / RAFT & DPO (v2.2)

**Thời lượng:** 10–15 phút · **Mục tiêu:** Hiểu cấu trúc dữ liệu RAFT (Retrieval-Augmented Fine-Tuning), cặp `chosen/rejected` của DPO, split theo `scenario_family_id` và 9 cổng audit chống rò rỉ.

## 1. Bản chất kỹ thuật & Sơ đồ trực quan

Fine-tune model pháp luật thất bại nặng nếu chỉ nhồi cặp `(câu hỏi, đáp án)`: model học vẹt số điều và mất khả năng dựa vào ngữ cảnh truy xuất. Cloud V2 v2.2 dùng 2 cơ chế:

```mermaid
flowchart LR
    SEED[Seeds + Corpus] --> RAFT[RAFT SFT: Căn cứ đúng + Đoạn nhiễu distractor]
    SEED --> DPO[DPO Pairs: chosen chuẩn vs rejected sai lỗi thực tế]
    RAFT --> SPLIT[Split theo scenario_family_id]
    DPO --> SPLIT
    SPLIT --> AUD[audit_training_data.py: 9 Gates]
```

- **RAFT (Retrieval-Augmented Fine-Tuning):** Đưa cả đoạn luật đúng lẫn **đoạn nhiễu (distractor)** vào prompt để dạy model đọc kỹ ngữ cảnh, bỏ qua đoạn nhiễu và tự biết từ chối khi thiếu căn cứ.
- **DPO Hard Negatives:** Cặp `chosen/rejected` được tạo theo đúng các nhóm lỗi thực tế (`HALLUCINATED_STATUTE`, `ANCHOR_DEFIANCE`, `VPPL_FAULT_CLASSIFICATION`, `INHERIT_ART644_MISAPPLICATION`).
- **Group Split (`scenario_family_id`):** Các biến thể cùng một tình huống bị khóa chung về `train` hoặc `val` — tuyệt đối không để biến thể câu hỏi xuất hiện ở cả hai bên hoặc rò sang `holdout_v2.json`.

## 2. Bằng chứng thật từ Manifest & Kiểm toán

- **Tập v2.2 (`dataset_manifest.json`):** **1.155 mẫu SFT** (`1.020 train / 135 val`, 433 họ tình huống) + **310 cặp DPO** (`267 train / 43 val`, 115 họ tình huống). Audit strict qua 9/9 cổng.
- **So sánh với bài học lỗi ở dữ liệu legacy (`engine/` V1):** Kiểm định từng phát hiện 46 mẫu legacy chứa cùng một lỗi nhãn tuổi chịu TNHS lặp lại ở cả train và val — lý do V2 bắt buộc chạy `audit_training_data.py --strict` trước mọi lần chạy GPU.

## 3. Thực hành 1 lệnh

```powershell
.\.venv\Scripts\python.exe docs/learning/scripts/run_lab.py --lab 6
```

**Bài tập đổi 1 biến:** Mở [dataset_manifest.json](../../../VietLawAssist_Cloud_V2/training/artifacts_v22/dataset_manifest.json), xem mục `dpo.error_categories` và chỉ ra 3 nhóm lỗi có số lượng cặp DPO lớn nhất dùng để sửa đúng kiểu lỗi đã thấy ở Qwen 7B gốc (`BLIND_VPPL_01`, `BLIND_TF_03`).

## 4. Câu hỏi tự vấn (Phỏng vấn & Bảo vệ PBL6)

1. Tại sao chia `train/val` ngẫu nhiên theo dòng (random split) trong dữ liệu sinh từ template lại gây ảo giác điểm val cao?
2. Ý nghĩa của việc trộn **distractor chunks** trong RAFT SFT là gì?
3. Làm thế nào `audit_training_data.py` phát hiện câu hỏi bị đảo từ để lách kiểm tra trùng lặp? (Gợi ý: kết hợp 5-gram Jaccard và BoW cosine).
