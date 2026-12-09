# Bài 3 · Hybrid RAG Tiếng Việt & Dual-Track Quota

**Thời lượng:** 10–15 phút · **Mục tiêu:** Nắm vững 5 tầng truy xuất của Cloud V2, công thức hợp nhất thứ hạng RRF, Query Concept Expansion và Dual-Track Quota Selection.

## 1. Bản chất thuật toán & Sơ đồ trực quan

Tìm kiếm pháp luật tiếng Việt thất bại nếu chỉ dùng từ khóa (lệch từ đồng nghĩa trong tình huống đời thường) hoặc chỉ dùng vector (lệch số điều luật như `Điều 173` vs `Điều 174`). Cloud V2 kết hợp cả 3 tín hiệu:

```mermaid
flowchart LR
    Q[Câu hỏi] --> S1[1. Exact Lookup: mã luật + điều + khoản]
    Q --> EXP[Legal Concept Expansion]
    Q --> S2[2. Escaped FTS5 BM25]
    EXP --> S2
    Q --> S3[3. BGE-M3 Cosine 1024-d]
    EXP --> S3
    S1 --> RRF[4. RRF Fusion: sum 1 / 60 + rank]
    S2 --> RRF
    S3 --> RRF
    RRF --> RR[bge-reranker-v2-m3 Cross-Encoder]
    RR --> DT[5. Dual-Track Quota: 3 Luật + 2 Giáo trình]
```

- **RRF (Reciprocal Rank Fusion):** Không cộng trực tiếp điểm BM25 và cosine (khác thang đo), mà cộng $\sum \frac{1}{60 + r_i}$. Tài liệu đứng top ở cả FTS5 lẫn BGE-M3 sẽ vọt lên đầu.
- **Dual-Track Quota (M2):** Ở `QHPL_STRUCTURE` và `VPPL_ELEMENTS`, đáp án cần **cả** điều luật nội dung lẫn khung giáo trình. Nếu xếp chung một hàng, 5 slot thường bị 1 loại nuốt hết; chia quota `3 article + 2 textbook` giữ đủ hai chân nguồn.

## 2. Bằng chứng thật từ đợt đo M4

| Tập đo | FTS-only Recall@5 | Hybrid (BGE-M3 + Rerank) Recall@5 | MRR Hybrid | Từ chối (TP / FP) |
| :--- | :---: | :---: | :---: | :---: |
| `holdout_v2.json` (100 câu) | 59,23% | **71,86%** | 0,7763 | 7/7 TP · 0/93 FP |
| `blind_eval_40.json` (40 câu mới) | 65,71% | **81,90%** | 0,8286 | 5/5 TP · 0/35 FP |

- **Điểm mạnh:** Trên `blind_eval_40`, `QHPL_STRUCTURE` đạt **76,67%** (MRR 1,00), `CRIMINAL_AGE` và `TRUE_FALSE` đạt **100%**.
- **Giới hạn:** `VPPL_ELEMENTS` trên `blind_eval_40` vẫn ở **54,17%** — ví dụ `BLIND_VPPL_01` kéo nhầm `BLHS2015_D138` thay vì `D134`.

## 3. Thực hành 1 lệnh

```powershell
.\.venv\Scripts\python.exe docs/learning/scripts/run_lab.py --lab 3
```

**Bài tập đổi 1 biến:** Đọc [query_expansion.py](../../../VietLawAssist_Cloud_V2/rag/query_expansion.py) và giải thích vì sao rule cho `người chưa thành niên` phải giới hạn ngữ cảnh dân sự (`mua/bán/giao dịch`), không kích hoạt bừa khi gặp từ `"cháu"` trong vụ án hình sự.

## 4. Câu hỏi tự vấn (Phỏng vấn & Bảo vệ PBL6)

1. Tại sao phải dùng RRF `1/(60+rank)` thay vì cộng thẳng `bm25_score + cosine_score`?
2. Khi nào nên tắt `bge-reranker-v2-m3` hoặc chuyển BGE-M3 sang CPU? (Gợi ý: bài toán tranh VRAM RTX 3050 với Qwen 7B ở M4).
3. Vì sao Dual-Track Quota (`3 + 2`) giúp tăng Recall@5 cho `QHPL_STRUCTURE` mà không làm tăng `false_abstain`?
