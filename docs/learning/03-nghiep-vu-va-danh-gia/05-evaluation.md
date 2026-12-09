# Bài 5 · Đánh giá Mô hình & Chống Rò rỉ (`blind_eval_40`)

**Thời lượng:** 10–15 phút · **Mục tiêu:** Hiểu vì sao phải tách `holdout_v2.json` khỏi tập mù độc lập `blind_eval_40.json`, cách đo rò rỉ 5-gram Jaccard và cách chấm 3 trục không tô hồng.

## 1. Bản chất kỹ thuật & Sơ đồ trực quan

Trong ML/LLM, ngay khi bạn dùng một tập holdout để soi lỗi và chỉnh router/RAG (như `holdout_v2.json` 100 câu), tập đó đã trở thành **dev set**. Để đo khả năng tổng quát hóa thật, bắt buộc phải dựng tập mù hoàn toàn mới và khóa hash trước khi chạy model:

```mermaid
flowchart LR
    T[Train/Val v2.2 + Holdout 100 + Dev 16 = 1.581 câu] --> J{5-gram Jaccard < 0.35?}
    B[40 câu mới · 5x8 modes] --> J
    J -- Sạch rò rỉ --> H[Khóa SHA-256: blind_eval_40.sha256]
    H --> Q[Chạy 1 lượt duy nhất trên Qwen 7B]
    Q --> G[Chấm 3 trục: Kết luận · Căn cứ · Barem/10]
```

## 2. Bằng chứng thật từ M4 (`blind_eval_40` trên Qwen 7B)

| Chỉ số | Kết quả thật | Ngưỡng nghiệm thu | Đạt? |
| :--- | :---: | :---: | :---: |
| **Điểm trung bình toàn tập (40 ca)** | **8,07 / 10** | — | — |
| **Tỉ lệ đạt >= 7/10 (35 ca không từ chối)** | **28 / 35 (80,0%)** | >= 80% | Đạt biên |
| **Từ chối đúng ngoài kho (5 ca bẫy)** | **5 / 5 (100%)** | 5/5 | Đạt |
| **Lỗi nghiêm trọng (`critical_error`)** | **2 ca** (`BLIND_VPPL_01`, `BLIND_TF_03`) | **0 ca** | **CHƯA ĐẠT (FAIL)** |

> **Nguyên tắc Zero-Sycophancy:** Dù điểm trung bình là 8,07/10 và tỉ lệ >=7/10 vừa chạm 80%, cổng chất lượng `blind_eval_40` vẫn kết luận **FAIL** vì có 2 lỗi sai pháp lý nghiêm trọng. Báo cáo đầy đủ từng ca xem tại [blind40_manual_audit.md](../../../VietLawAssist_Cloud_V2/eval/acceptance/m4_qwen7b/blind40_manual_audit.md).

## 3. Thực hành 1 lệnh

```powershell
.\.venv\Scripts\python.exe docs/learning/scripts/run_lab.py --lab 5
```

Kiểm tra lại cổng chống rò rỉ tập mù bằng lệnh:

```powershell
.\.venv\Scripts\python.exe VietLawAssist_Cloud_V2/eval/verify_blind_set.py
```

## 4. Câu hỏi tự vấn (Phỏng vấn & Bảo vệ PBL6)

1. Tại sao `5-gram Jaccard < 0.35` được dùng để kiểm tra rò rỉ giữa tập mù và tập train/holdout?
2. Nếu `raw_llm_rate` đạt 91,67% trên `mini24`, điều đó đã chứng minh mô hình trả lời đúng pháp lý chưa? Tại sao?
3. Khi trình bày trước hội đồng PBL6, tại sao việc công bố thẳng `FAIL (2 critical errors)` trên tập mù lại tăng độ tin cậy kỹ thuật hơn việc giấu đi?
