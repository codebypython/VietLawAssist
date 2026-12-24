# 🏛️ VietLawAssist Unified: Hệ Thống AI Suy Luận Pháp Lý & Ôn Thi Chuẩn Barem DUT
### *Đồ án Chuyên ngành PBL6 — Khoa Công nghệ Thông tin — Trường ĐH Bách Khoa (ĐH Đà Nẵng)*

[![DUT Capstone](https://img.shields.io/badge/DUT-PBL6%20Capstone-0052cc.svg)](https://dut.udn.vn)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI%200.110+-009688.svg)](https://fastapi.tiangolo.com)
[![React 18](https://img.shields.io/badge/Frontend-React%2018%20%2B%20Vite-61dafb.svg)](https://react.dev)
[![GGUF CPU](https://img.shields.io/badge/Inference-GGUF%20C%2B%2B%20AVX2%20(22%20tok%2Fs)-ff6f00.svg)](https://github.com/ggerganov/llama.cpp)
[![PyTest](https://img.shields.io/badge/TDD-54%20Tests%20Passed-brightgreen.svg)](https://pytest.org)

---

## 1. TỔNG QUAN ĐỀ TÀI (EXECUTIVE SUMMARY)
Môn học **Pháp luật Đại cương (PLĐC)** tại ĐH Bách Khoa đòi hỏi sinh viên giải quyết các bài tập tình huống tuân thủ chặt chẽ theo **barem chấm thi từng bước** của Bộ môn. Các mô hình AI tổng quát thương mại thường gặp 3 lỗi nghiêm trọng:
1. **Ảo giác số hiệu điều luật (Statutory Hallucination):** Bịa đặt số điều luật hoặc viện dẫn luật hết hiệu lực.
2. **Sai lệch số học chia thừa kế:** LLM tính nhầm phân số $2/3$ suất thừa kế theo luật (Điều 644 BLDS 2015).
3. **Mơ hồ trong cấu thành vi phạm pháp luật:** Bỏ quên việc bóc tách bắt buộc 2 thành tố **Lý trí** và **Ý chí** trong Mặt chủ quan, dẫn đến mất 50% điểm số barem.

**VietLawAssist Unified** là giải pháp kết hợp giữa **Suy luận Ngôn ngữ Sâu (DeepSeek-style `<think>` CoT)** và **Động cơ Toán Tất định (Deterministic AST Math Sandbox)**:
- **Two-Pass Hybrid Engine:** Pass 1 trích xuất dữ kiện ra JSON và chạy giải thuật thừa kế 6 bước trong Python AST Sandbox an toàn ($< 0.5\text{ms}$) $\to$ Pass 2 nạp kết quả chuẩn vào Prompt sinh lời giải.
- **Offline-First C++ Serving:** Phục vụ mô hình nén GGUF `Qwen2.5-3B-Q4_K_M` bằng `llama-server.exe` trên CPU (~22 tokens/s, 0 VRAM, không cần Internet).
- **Citation Guardrail:** Quét Regex đối soát trực tiếp CSDL SQLite WAL mode, đảm bảo **100% Citation Precision**.
- **Dual-Presentation UI:** Giao diện kép gồm Chatbot người dùng (Accordion tự động gom khối `<think>`) và Route `/demo` Split-Screen giám sát vi mô 4 tầng phục vụ Hội đồng chấm thi.

---

## 2. KIẾN TRÚC PHÂN TẦNG HỆ THỐNG (4-TIER ARCHITECTURE)

```text
┌────────────────────────────────────────────────────────────────────────┐
│               VIETLAWASSIST UNIFIED SYSTEM ARCHITECTURE                │
├────────────────────────────────────────────────────────────────────────┤
│ TẦNG 4: CITATION GUARDRAIL & DUAL-PRESENTATION                         │
│   ├── Client App: React 18 + Vite (Accordion <think> Stream Demuxing)   │
│   ├── Defense Dashboard: Route /demo Split-Screen (Telemetry 4 Tầng)   │
│   └── Citation Guardrail: Regex bóc tách + SQL đối soát thực thể CSDL  │
├────────────────────────────────────────────────────────────────────────┤
│ TẦNG 3: TWO-PASS REASONING & MODEL REGISTRY                            │
│   ├── Pass 1: Entity & Slot Extractor (InheritanceSlots JSON)          │
│   ├── AST Symbolic Sandbox: Giải thuật 6 bước Điều 644/651 BLDS 2015   │
│   ├── Pass 2: Ground-Truth Prompt Assembly                             │
│   └── Model Registry: C++ llama-server.exe (GGUF CPU) / Cloud API      │
├────────────────────────────────────────────────────────────────────────┤
│ TẦNG 2: HYBRID RETRIEVAL (SPARSE & DENSE)                              │
│   ├── Sparse Search: BM25 Okapi trên trường content_tokenized (PyVi)   │
│   ├── Dense Search: PhoBERT-base-v2 FAISS FlatIP (Vector Cosine)       │
│   └── Reciprocal Rank Fusion: Hợp nhất thứ hạng RRF (k = 60)           │
├────────────────────────────────────────────────────────────────────────┤
│ TẦNG 1: DUAL-CORPUS DATA ENGINEERING & STORAGE                         │
│   ├── Statutory Corpus: 5 Bộ luật cốt lõi (BLDS, BLHS, XLVPHC, PCTN, HP│
│   ├── Theory Corpus: Giáo trình Lý luận Nhà nước & Pháp luật           │
│   └── SQLite Engine: Chế độ WAL Mode, FTS5 tokenizer unicode61         │
└────────────────────────────────────────────────────────────────────────┘
```

---

## 3. CẤU TRÚC THƯ MỤC DỰ ÁN

* **`engine/` (Mã nguồn Thực thi):**
  - `app/`: FastAPI Backend (Routers, Core Config, Guardrail, Services, AST Sandbox).
  - `serving/`: Binary `llama-server.exe` và mô hình GGUF nén 4-bit.
  - `data/`: CSDL SQLite `law_corpus.db` và các chỉ mục BM25 / FAISS.
  - `frontend/`: Giao diện React 18 SPA.
  - `tests/`: Bộ kiểm thử tự động 54 PyTests (Pass 100%).
  - `load_tests/`: Kịch bản kiểm thử chịu tải Artillery.
* **`academic_governance/` (Quản trị Báo cáo Học thuật):**
  - `notebooks/`: Chuỗi 4 Kaggle Notebooks khoa học (EDA, Baseline, QLoRA, GGUF Eval).
  - `dataset_gold/`: Tập 880 mẫu SFT Vàng (Leakage = 0%, có `<think>` Lý trí/Ý chí).
  - `figures/`: Kho biểu đồ vector độ phân giải cao 300 DPI.
  - `reports/`: Bản thảo Markdown và file Word `.docx` tự động biên dịch chuẩn Bách Khoa.
  - `slides/`: Slide thuyết trình bảo vệ 16:9 Marp Markdown.
  - `scripts/`: Script tự động Docs-as-Code (`build_report_docx.py`).
  - `defense_playbook/`: Bộ 50 câu hỏi phản biện & đáp án mẫu chuẩn kỹ sư.

---

## 4. HƯỚNG DẪN KHỞI CHẠY 1-CLICK (QUICKSTART)

### Yêu cầu Tiên quyết:
- Hệ điều hành: Windows 10/11 64-bit.
- Python 3.10 trở lên.
- Node.js 18+ (nếu cần build lại frontend).

### Bước 1: Thiết lập môi trường tự động
Chạy tệp batch khởi tạo:
```powershell
.\setup_system.bat
```

### Bước 2: Chạy toàn bộ hệ thống
Khởi động đồng thời Serving AI (cổng 8088), FastAPI Backend (cổng 8000), và Frontend (cổng 5173):
```powershell
.\run_all.bat
```

### Bước 3: Truy cập ứng dụng
- **Giao diện Sinh viên ôn thi:** `http://localhost:5173`
- **Giao diện Hội đồng chấm thi (/demo):** `http://localhost:5173/demo`
- **Tài liệu API Swagger:** `http://localhost:8000/docs`

---

## 4. CẬP NHẬT PHIÊN BẢN CLOUD V2 — M5 (`v5.0-m5-14b`, 2026-12-24)
- **Kiến trúc Serving (`VietLawAssist_Cloud_V2`):** `Qwen2.5-14B-Instruct` SFT-M5 lượng tử hóa **AWQ 4-bit** (`9.533,1 MB`) chạy qua `vLLM awq_marlin` đồng cư cùng **Hybrid RAG (`BGE-M3` + `BGE-Reranker-v2-M3` + SQLite FTS5 `277` điều luật)** trên 1 GPU L4 24 GB (`min_containers=0`).
- **Tầng Toán-Logic Tất định (Phase 5A):** Bộ kết xuất 5 bước thừa kế tất định (`render_verified_inheritance_5step`), hỗ trợ thế vị (Điều 652), thai nhi rẽ 2 trường hợp (Điều 613 + khoản 1 Điều 660), di chúc một phần bằng tiền + bù Điều 644, và xử lý điều luật không chia khoản (Điều 19 BLDS 2015).
- **Kết quả Blind Judge thực tế:**
  - **QA-50 (50 câu thực tế):** Điểm TB **`9,45 / 10`**, **`92,0%` (`46/50`)** đạt $\ge 8/10$, **`98,0%`** đúng kết luận & đủ căn cứ, **`0`** bịa điều luật, `CIVIL_INHERIT` **`10,00 / 10` (`10/10`)**.
  - **140-case (`blind_eval_40` + `holdout_v2`):** Điểm TB **`9,04 / 10`**, **`90,0%` (`126/140`)** đạt $\ge 8/10$, **`100%`** nhận diện đúng dạng bài, **`0`** bịa điều luật sau hậu kiểm, **`0`** sai số thừa kế.
