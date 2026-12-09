# Giáo trình Thực hành Kỹ sư NLP / ML / LLM — VietLawAssist Cloud V2

Khóa học bóc tách toàn bộ hệ thống **VietLawAssist Cloud V2** theo chuẩn kỹ sư thực chiến (tập trung Cloud V2 làm chuẩn chính; chỉ đối chiếu `engine/` V1 ở những điểm kiến trúc thay đổi có chủ đích). Mỗi bài đọc 10–15 phút, đi thẳng từ **bản chất thuật toán & sơ đồ trực quan → ví dụ thật từ đợt chạy Qwen 7B (M4) → thực hành 1 lệnh → 3 câu hỏi tự vấn**.

## Bắt đầu

1. Đọc [Bài 0 · Bản đồ Hệ thống Cloud V2 (5 phút)](00-ban-do-he-thong.md) để nắm bức tranh 5 tầng.
2. Mở [Hồ sơ Kiểm định & Nghiệm thu Local (M4)](phu-luc/kiem-dinh/README.md) để xem toàn bộ số liệu thật (Holdout 100, Blind 40, Mini24, E2E D1–D5).
3. Chạy mọi bài lab bằng 1 lệnh thống nhất:

```powershell
.\.venv\Scripts\python.exe docs/learning/scripts/run_lab.py --lab 1
```

## Lộ trình 9 bài học

| Học phần | Bài học | Trọng tâm kỹ thuật |
| :--- | :--- | :--- |
| **0. Tổng quan** | [0. Bản đồ Hệ thống Cloud V2](00-ban-do-he-thong.md) | 5 tầng kiến trúc, so sánh V1 vs Cloud V2, cách chạy lab |
| **1. Hệ thống** | [1. Dấu vết Một Câu hỏi qua Hệ thống](01-he-thong/01-trace.md) | Trace `BLIND_INH_03` (`symbolic`), `BLIND_QPPL_01` (`llm_repaired`), `BLIND_INH_01` (`clarification`) |
| **2. Dữ liệu & RAG** | [2. CSDL Pháp luật & Độ minh bạch Nguồn](02-du-lieu-va-rag/02-corpus.md) | Dual-DB (`?mode=ro` vs `WAL`), `corpus_sha256`, `verified_official` vs `curated_unverified` |
| **2. Dữ liệu & RAG** | [3. Hybrid RAG Tiếng Việt & Dual-Track Quota](02-du-lieu-va-rag/03-retrieval.md) | Escaped FTS5, BGE-M3 cosine, RRF `1/(k+r)`, Reranker, Query Expansion (`81,90%` R@5 Blind 40) |
| **3. Nghiệp vụ & Eval** | [4. Two-Pass Symbolic & Bounded Self-Repair](03-nghiep-vu-va-danh-gia/04-symbolic.md) | `Fraction`/Hamilton, Điều 9/12 BLHS, Corpus Expansion & 1-Turn Self-Repair |
| **3. Nghiệp vụ & Eval** | [5. Đánh giá Mô hình & Chống Rò rỉ (Blind 40)](03-nghiep-vu-va-danh-gia/05-evaluation.md) | 5-gram Jaccard < 0.35, tách lỗi kết luận/căn cứ/barem, phân tích 2 ca `critical_error` |
| **4. Huấn luyện** | [6. Dữ liệu SFT / RAFT & DPO](04-huan-luyen/06-training-data.md) | Hard negatives, split theo `scenario_family_id`, 9 cổng audit dữ liệu v2.2 |
| **4. Huấn luyện** | [7. QLoRA, ChatML Loss Masking & DPO](04-huan-luyen/07-post-training.md) | Mask `-100` cho prompt, tách tiến trình tránh deadlock T4, quy trình so `Base -> SFT -> DPO` |
| **5. Sản phẩm** | [8. Serving SSE, Telemetry & Offline 503](05-san-pham/08-serving.md) | Streaming SSE, `ttft_ms`, p50/p95 trên RTX 3050, diễn tập mất kết nối model (D5) |
| **5. Sản phẩm** | [9. Capstone · Chẩn đoán Ca Lỗi Thực tế](05-san-pham/09-capstone.md) | Khoanh vùng lỗi từ trace `BLIND_VPPL_01` & `BLIND_TF_03` trong 5 phút |

## Phụ lục

- [Hồ sơ Kiểm định & Nghiệm thu Local (M4)](phu-luc/kiem-dinh/README.md) · [Kịch bản Demo PBL6](demo-pbl6/README.md)
- [Gợi ý tự kiểm](phu-luc/goi-y.md) · [Bản đồ đọc bài báo](phu-luc/doc-nghien-cuu.md) · [Nhật ký học tập](nhat-ky.md)
