# Bài 0 · Bản đồ Hệ thống VietLawAssist Cloud V2 (5 phút)

> **Mục tiêu:** Nắm toàn bộ luồng dữ liệu, 5 tầng kỹ thuật và sự khác biệt giữa **Cloud V2** (tuyến chuẩn) và **Engine V1** (tuyến cục bộ) trước khi đi vào 9 bài học chuyên sâu.

## 1. Kiến trúc tổng thể Cloud V2

```mermaid
flowchart TD
    U[Câu hỏi người dùng] --> P[Tầng 1: Query Parser & Mode Router]
    P --> R[Tầng 2: Hybrid RAG - Exact + FTS5 + BGE-M3 + RRF + Rerank]
    R --> G{Abstain Gate}
    G -- Thiếu điều / Ngoài kho --> AB[Từ chối an toàn + Nêu rõ thiếu gì]
    G -- Đủ căn cứ --> S{Tuyến Nghiệp vụ?}
    S -- Thừa kế / Tuổi TNHS --> SYM[Two-Pass Symbolic Solver: Fraction & Điều 9/12]
    SYM -- Thiếu dữ kiện --> CL[Hỏi làm rõ đúng trường thiếu]
    SYM -- Đủ dữ kiện --> ANS[Đáp án tất định từ Solver + Barem]
    S -- Tự luận / Tình huống --> LLM[Qwen 2.5 7B SSE Stream]
    LLM --> GR[Tầng 4: Citation Guardrail + Bounded 1-Turn Self-Repair]
    GR -- Hợp lệ / Đã sửa --> OUT[Trả lời + Provenance + Telemetry]
    GR -- Vẫn lỗi --> FB[Fallback: Chỉ trả căn cứ xác thực]
```

## 2. Năm tầng kỹ thuật cốt lõi

| Tầng | Thành phần chính | Nhiệm vụ kỹ sư NLP/ML/LLM | Tệp nguồn chính |
| :--- | :--- | :--- | :--- |
| **1. Dữ liệu** | SQLite Read-Only (`?mode=ro`) + `verification_status` | Lưu 263 điều luật, 1.154 khoản/điểm, 71 đoạn giáo trình; tách biệt DB phiên ghi WAL | [build_databases.py](../../VietLawAssist_Cloud_V2/data/build_databases.py) |
| **2. Truy xuất** | Exact + Escaped FTS5 + BGE-M3 + RRF + `bge-reranker-v2-m3` | Dual-Track Quota (`QHPL`/`VPPL`) + Query Concept Expansion + Abstain Gate | [pipeline.py](../../VietLawAssist_Cloud_V2/rag/pipeline.py) |
| **3. Nghiệp vụ** | Two-Pass Symbolic (`Fraction` / Hamilton, Điều 9 & 12) | Tính toán chính xác 100%, không để LLM tự cộng trừ tiền hoặc đoán tuổi | [symbolic_bridge.py](../../VietLawAssist_Cloud_V2/backend/symbolic_bridge.py) |
| **4. Kiểm chứng** | Citation Audit + Bounded Self-Repair | Xác minh điều luật trong ngữ cảnh & kho, tối đa 1 lượt tự sửa trước khi fallback | [app.py](../../VietLawAssist_Cloud_V2/backend/app.py) |
| **5. Huấn luyện & Phục vụ** | RAFT SFT + DPO + FastAPI SSE + React/Vite | Loss masking `-100` cho prompt, đo `ttft_ms`, `p95`, xử lý offline 503 | [train_raft_sft_v2.py](../../VietLawAssist_Cloud_V2/training/train_raft_sft_v2.py) |

## 3. So sánh nhanh: Cloud V2 vs Engine V1

| Tiêu chí | Engine V1 (`engine/`) | Cloud V2 (`VietLawAssist_Cloud_V2/`) | Lý do V2 thay đổi |
| :--- | :--- | :--- | :--- |
| **Cơ sở dữ liệu** | SQLite ghép chung | Tách đôi `vietlaw_v2.db` (`?mode=ro`) và `sessions.db` (`WAL`) | Chống khóa ghi đồng thời và rò rỉ dữ liệu |
| **Vector Search** | PhoBERT 768-d | BGE-M3 1024-d + `bge-reranker-v2-m3` + Dual-Track Quota | Hỗ trợ ngữ cảnh dài tiếng Việt và cân bằng luật/giáo trình |
| **Kiểm chứng & Sửa lỗi** | Guardrail hậu kiểm | Corpus Expansion + Bounded 1-Turn Self-Repair | Giảm fallback oan khi model dẫn điều đúng có trong kho |
| **Phục vụ mô hình** | `llama-server` 3B/7B cục bộ | API OpenAI-compatible (vLLM / Modal / RunPod / `llama-server`) | Dễ nâng cấp từ demo local lên pilot GPU cloud |

## 4. Chạy toàn bộ phòng lab bằng 1 lệnh

Mọi bài học 1–9 đều dùng chung môi trường `.venv` của repo qua script [run_lab.py](scripts/run_lab.py):

```powershell
.\.venv\Scripts\python.exe docs/learning/scripts/run_lab.py --lab 1
.\.venv\Scripts\python.exe docs/learning/scripts/run_lab.py --all
```
