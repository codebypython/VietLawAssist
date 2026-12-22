# Bài 1 · Dấu vết Một Câu hỏi qua Hệ thống

**Thời lượng:** 10–15 phút · **Mục tiêu:** Theo dõi trọn vẹn một request đi qua 4 nhánh đầu ra thực tế của Cloud V2 (`symbolic`, `llm`, `llm_repaired`, `clarification` / `abstain`) và khoanh vùng đúng tầng phát sinh lỗi.

## 1. Bản chất & Sơ đồ trực quan

Thay vì để LLM trả lời tự do mọi câu hỏi, Cloud V2 phân luồng câu hỏi qua 4 chốt kiểm soát cứng trước khi hiển thị cho người dùng:

```mermaid
flowchart LR
    Q[Query] --> M[Mode Router]
    M --> R[Hybrid RAG]
    R --> A{Abstain Gate}
    A -- Thiếu căn cứ --> AB[abstain]
    A -- Đủ căn cứ --> SYM{Symbolic Solver?}
    SYM -- Thiếu slot --> CL[clarification]
    SYM -- Đủ slot --> S_OUT[answer / symbolic]
    SYM -- Tự luận --> LLM[Qwen 7B]
    LLM --> GR{Citation Guardrail}
    GR -- Hợp lệ --> L_OUT[answer / llm]
    GR -- Lỗi & 1 lần sửa OK --> REP[answer / llm_repaired]
    GR -- Vẫn lỗi --> FB[fallback / evidence_only]
```

> **So sánh nhanh với Engine V1:** V1 dùng `model_registry.py` ghép nhiều bước vào một luồng dài và chỉ chạy guardrail hậu kiểm; Cloud V2 tách rạch ròi `provenance`, `symbolic_anchor`, `answer_source` và `telemetry` trên từng event SSE ([app.py](../../../VietLawAssist_Cloud_V2/backend/app.py)).

## 2. Bằng chứng thật từ đợt chạy Qwen 7B (M4)

- **Ca đạt (`BLIND_INH_03` — `answer / symbolic`):** Bà Cúc mất để lại 1,2 tỷ, con cả mất trước có 2 con đẻ. Solver tính đúng thế vị Điều 652 (`Đạt: 400tr`, `Mai: 400tr`, `Bảo: 200tr`, `Châu: 200tr`), bảo toàn di sản 100%, điểm barem **10/10**.
- **Ca tự sửa (`BLIND_QPPL_01` — `answer / llm_repaired`):** Qwen 7B nháp đầu dính lỗi trích dẫn, hệ thống tự kích hoạt đúng 1 lượt Self-Repair và sửa lại thành câu trả lời hợp lệ (**9/10**).
- **Ca giới hạn (`BLIND_INH_01` — `clarification`):** Câu hỏi dùng cụm `"anh Thành, chị Huyền"` mà bộ trích xuất regex chưa phủ hết, nên hệ thống dừng an toàn ở `clarification` thay vì tự bịa số tiền.

## 3. Thực hành 1 lệnh

```powershell
.\.venv\Scripts\python.exe docs/learning/scripts/run_lab.py --lab 1
```

**Bài tập đổi 1 biến:** Mở [blind40/outputs.jsonl](../../../VietLawAssist_Cloud_V2/eval/acceptance/m4_qwen7b/blind40/outputs.jsonl), so sánh `retrieved_ids` và `answer_source` của `BLIND_INH_03` với `BLIND_INH_01`. Xác định câu trả lời `clarification` được quyết định ở tầng nào (RAG hay Symbolic Bridge?).

## 4. Câu hỏi tự vấn (Phỏng vấn & Bảo vệ PBL6)

1. Tại sao HTTP status `200 OK` ở `/api/v1/chat` không đồng nghĩa với câu trả lời đã dùng LLM hay đạt chất lượng? Cần đọc 2 trường nào trong `telemetry`?
2. Khi một ca thừa kế rơi vào `clarification` (`BLIND_INH_01`), vì sao đây là thiết kế an toàn hơn việc để LLM tự tính?
3. Điểm khác biệt giữa `answer_source = "symbolic"`, `"llm"` và `"llm_repaired"` là gì?
