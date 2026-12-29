# VietLawAssist — Trợ lý AI Ôn thi & Giải đề Pháp luật Đại cương Chuẩn Barem DUT

**Đồ án Chuyên ngành PBL6 — Khoa Công nghệ Thông tin — Trường ĐH Bách Khoa (ĐH Đà Nẵng)**

[![Live Demo](https://img.shields.io/badge/Live%20Demo-Modal%20Cloud-059669.svg)](https://kien1152005--vietlaw.us-east.modal.run)
[![Models](https://img.shields.io/badge/Models-Qwen2.5%2014B%20%26%207B%20AWQ-2563eb.svg)](https://huggingface.co/Qwen)
[![Backend](https://img.shields.io/badge/Backend-FastAPI%20Pure%20ASGI-009688.svg)](https://fastapi.tiangolo.com)
[![Frontend](https://img.shields.io/badge/Frontend-React%2018%20%2B%20Vite-61dafb.svg)](https://react.dev)
[![Tests](https://img.shields.io/badge/Tests-248%20Pytest%20%2B%20194%20Frontend-brightgreen.svg)](#6-hướng-dẫn-cài-đặt-kiểm-thử--triển-khai)

> **Trải nghiệm trực tiếp (Live Web):** https://kien1152005--vietlaw.us-east.modal.run  
> Người dùng mới có thể **tự đăng ký tài khoản miễn phí (`FREE`, tặng 5 lượt)** ngay trên trang chủ, hoặc liên hệ nhóm để nhận tài khoản demo theo phân tầng (`demo_free`, `demo_plus`, `demo_pro`) khi chấm thi.

---

## 1. Tổng quan & Điểm đột phá kỹ thuật

Môn **Pháp luật Đại cương (PLĐC)** tại ĐH Bách Khoa Đà Nẵng yêu cầu lời giải tuân thủ chặt chẽ **barem chấm thi từng bước**, trích dẫn chính xác điều luật còn hiệu lực và tính toán đúng phân số thừa kế. **VietLawAssist (Cloud V2)** giải quyết triệt để các điểm yếu của LLM tổng quát bằng 6 lớp kỹ thuật cốt lõi:

1. **Hybrid RAG Pháp lý chuyên sâu (`913` điều luật · `19` văn bản + `77` mục giáo trình / `10` chương DUT):**
   - Kết hợp **SQLite FTS5** (từ khóa chính xác điều/khoản) + **Dense Retrieval (`BAAI/bge-m3`)** + **Cross-Encoder Reranker (`BAAI/bge-reranker-v2-m3`)**, giúp kéo đúng căn cứ pháp lý quyết định vào ngữ cảnh.
   - Hỗ trợ tìm kiếm thông minh **`FTS5-fast` (`~17–32ms` khi GPU 14B nghỉ)**, phân tầng minh bạch **19 văn bản luật** (trọng tâm PLĐC / bổ trợ đề thi / hết hiệu lực đối chiếu), `ETag`/`Cache-Control` (`304 Not Modified`), bộ nhớ đệm client `TtlCache` và điều hướng `← Điều trước / Điều sau →` kèm nút sao chép 1 chạm trong `StatuteDrawer`.
2. **Tầng Toán-Logic Tất định (Deterministic Symbolic Engine):**
   - **Thừa kế (`CIVIL_INHERIT`, BLDS 2015):** Bộ giải 5 bước tất định (`render_verified_inheritance_5step`) hỗ trợ thừa kế thế vị (Điều 652), thai nhi rẽ 2 trường hợp (Điều 613 & Khoản 1 Điều 660), di chúc một phần bằng tiền và trích bắt buộc $2/3$ suất (Điều 644) — **0% sai số số học**; tích hợp **hỏi tiếp ghép dữ kiện đa lượt (`inheritance_follow_up`)** và mô phỏng **Thử thay đổi dữ kiện (`What-If`)**.
   - **Tuổi chịu TNHS (`CRIMINAL_AGE`, BLHS 2015):** Đối chiếu tự động Điều 9 (Phân loại tội phạm) & Điều 12 (Độ tuổi & danh mục tội phạm).
3. **True Token Streaming (Pure ASGI) + Hậu kiểm Chống bịa luật:**
   - Middleware `OpsGateMiddleware` thuần ASGI giải phóng từng token SSE ngay khi vLLM sinh (**TTFT ~2,9s khi warm**), tự động lọc khối `<think>...</think>`, sau đó chạy `Citation Guardrail` đối soát CSDL SQLite và `Guided Self-Repair` 1 bước ở cuối luồng để khóa cứng **0 bịa điều luật**.
4. **Kiến trúc Thương mại hóa SaaS & 2 Worker GPU L4 Độc lập (`@modal.concurrent`):**
   - Tách riêng `VietLaw 14B - Chuyên sâu` (`m5_14b_awq`, `min_containers=0`, `max_inputs=6`) và `VietLaw 7B - Tiêu chuẩn` (`m4_v2_awq`, `min_containers=0`, `max_inputs=10`) — người dùng gói `FREE` chạy 7B không đánh thức container 14B, tối ưu chi phí vận hành serverless (`$0` khi rảnh).
   - 3 gói dịch vụ: **`FREE` (`0đ`)** · **`PLUS` (`30.000đ/30 ngày`)** · **`PRO` (`60.000đ/30 ngày`)**, hỗ trợ tạo đơn nâng cấp VietQR 3 bước (kèm hủy đơn chờ duyệt, hóa đơn & tab **Biến động ví lượt**), duyệt đơn 1-click, Popover thông tin gói & ví lượt trực quan, bảng điều khiển `/quan-tri-vl` đầy đủ CRUD tài khoản, **Chỉ số đánh giá mô hình & Kịch bản kiểm thử nhanh**, **Panel kiểm tra luồng 7 bước (`Đầu vào / Xử lý / Đầu ra`)** cho 1 hoặc 2–4 mô hình, nhật ký hệ thống tiếng Việt chuẩn **Rich Royal**, kiểm soát ngưỡng Min/Max, đồng bộ autoscaler nóng và thống kê **MRR / GPU Unit Economics**.
5. **Trải nghiệm Đọc, So sánh 2–4 Mô hình (SSE Realtime) & Lưu lịch sử theo Tài khoản:**
   - **Chọn mô hình & Dạng bài bằng Custom Dropdown đồng bộ giao diện:** Hỗ trợ 4 mô hình (`VietLaw 3B - beta`, `VietLaw 7B - beta`, `VietLaw 7B - Tiêu chuẩn`, `VietLaw 14B - Chuyên sâu`, chọn mượt giữ mở menu & commit khi đóng) cùng chế độ **So sánh nhiều mô hình (2–4)** qua worker Multi-LoRA độc lập (`modal_team_lora.py`, scale-to-zero), kèm hộp thoại mô tả & xác nhận trước khi tải tệp (`.html`, `.docx`, `.json`).
   - **Reading Modal (`Lời giải hoàn chỉnh`) & Bảng So sánh Kiểu Thẻ:** Trình bày phân tích/tóm tắt + dẫn chứng luật bấm được ngay trong luồng chat, mở **Reading Modal ~90%** tối ưu cho đọc và chép tay (`A-`/`A+`, `Chép tay`, `Nền giấy`, xuất Word/PDF); khi so sánh 2–4 mô hình sẽ mở **Stage So sánh kiểu thẻ** cập nhật realtime qua SSE (`asyncio.as_completed`) và cho phép phóng to từng lời giải.
   - **Lịch sử trình duyệt cô lập theo tài khoản:** Lưu gọn theo từng tài khoản (`localStorage` riêng biệt + nén dữ liệu thông minh), hỗ trợ lọc theo từ khóa, dạng bài & mô hình AI, đồng bộ đa tab (`Tải lại từ bộ nhớ`), **Sao lưu / Khôi phục JSON** và dọn dẹp cục bộ trên máy dùng chung.
6. **Bảo mật Xác thực, Phân quyền RBAC & Chống SSRF/Injection:**
   - Tách biệt khóa ký phiên (`SESSION_SIGNING_SECRET`) khỏi thông tin đăng nhập quản trị (`ADMIN_SECRET` / `ADMIN_PASSWORD_HASH` PBKDF2); Token v2 kèm `token_version` hỗ trợ thu hồi phiên tức thì khi đổi mật khẩu hoặc đăng xuất mọi thiết bị (có xác nhận 2 bước và thanh đánh giá độ mạnh mật khẩu).
   - Chống brute-force đăng nhập & giới hạn tốc độ đăng ký theo IP, bảo vệ CSRF đồng bộ (`Sec-Fetch-Site` + `Origin`/`Referer` + `X-Requested-With`), header `Content-Security-Policy`, phân quyền 4 vai trò RBAC (`student`, `reviewer`, `team_member`, `super_admin`), kiểm tra chặt cấu hình Admin (`AdminConfigPatch` + `extra="forbid"`), chặn SSRF/DNS-rebinding & HTTP redirect khi probe mô hình ngoài, lưu bền vững quyền sở hữu phiên chat qua `modal.Dict` và tắt mặc định `allow_demo_seed` trên môi trường thật.

---

## 2. Kiến trúc Hệ thống

```mermaid
flowchart LR
    U["Người dùng / Hội đồng<br/>(React 18 + Vite SPA)"] -->|SSE Stream / REST| W["FastAPI Web Container<br/>(Pure ASGI OpsGateMiddleware)"]
    W -->|"FREE / 7B"| W7["VietLaw7BWorker (Modal L4)<br/>M4-v2 AWQ + BGE-M3 + Reranker"]
    W -->|"PLUS / PRO / 14B"| W14["VietLaw14BWorker (Modal L4)<br/>M5 14B AWQ + BGE-M3 + Reranker"]
    W -->|"Team LoRA / Compare 2-4"| WT["Team Multi-LoRA Workers (T4 / L4-A10G)<br/>Dynamic 3B & 7B Adapters"]
    W -->|"Thừa kế / Tuổi TNHS"| SYM["Symbolic Sandbox<br/>(AST + BLDS/BLHS Rules)"]
    W -->|"Truy xuất & Đối soát"| DB[("SQLite FTS5 + Dense Index<br/>913 Điều luật & 77 Mục giáo trình")]
    W -->|"Ví lượt / Đơn hàng / Analytics"| OPS[("OpsStore<br/>Modal Dict (Parallel RPC)")]
```

---

## 3. Kết quả Đánh giá Thực nghiệm (Blind Judge: 7B vs 14B)

| Bộ đánh giá | Chỉ số | VietLaw 7B (`M4-v2 AWQ`) | VietLaw 14B (`M5 AWQ`) | Ghi chú |
| :--- | :--- | :---: | :---: | :--- |
| **QA-50** (50 câu thực tế) | Điểm trung bình | `7,41 / 10` | **`9,44 / 10`** | Tăng `+2,03` điểm |
| **QA-50** | Tỷ lệ bài đạt $\ge 8/10$ | `50,0%` | **`94,0%` (`47/50`)** | Vượt ngưỡng $\ge 90\%$ |
| **QA-50** | Đúng kết luận & đủ căn cứ | — | **`98,0%`** | `10/10` bài Thừa kế đạt $\ge 8/10$ (`9,95/10`) |
| **140-case** (`blind_eval_40` + `holdout_v2`) | Điểm trung bình | — | **`9,04 / 10`** | — |
| **140-case** | Tỷ lệ bài đạt $\ge 8/10$ | `57,9%` | **`90,0%` (`126/140`)** | Nhận diện đúng dạng bài **`100%`** |
| **An toàn pháp lý & Số học** | Bịa điều luật / Sai số thừa kế | `0` (sau hậu kiểm) | **`0` / `0`** | Khóa cứng bởi Guardrail + Symbolic |

> **Đánh giá Phase 10 (`14B_M5_PLUS_10AB`) trên bộ kiểm thử mở rộng (`150` Retrieval + `145` LLM E2E + `QA-50`):**  
> - **Retrieval (`hybrid_rerank`, 150 câu):** `Hit@5 = 99,26%` · `Recall@5 = 88,68%` (`CASE_STUDY_SCENARIO: 78,89%`) · `Abstain F1 = 1,000` (`15/15` OOS, `0` False Abstain).  
> - **LLM E2E (`14B`, 145 mẫu):** Điểm Blind Judge **`8,32 / 10`** (`75,9%` đạt $\ge 8$đ), **`93,8%`** đúng kết luận, **`0`** bịa luật (Guardrail), **`0`** rò rỉ CJK, **`0`** False Abstain.  
> - **QA-50 (`14B`):** Điểm trung bình **`9,44 / 10` (`94,0%` đạt $\ge 8$đ)**, Thừa kế **`9,95 / 10`** (`10/10` đạt $\ge 8$đ).

---

## 4. Minh họa Giao diện Sản phẩm (Đã cập nhật Pha 1–3)

### Trang chủ Giải đề, Dropdown 9 Dạng bài & 4 Mô hình AI
![Giao diện Trang chủ và chọn mô hình VietLawAssist](docs/screenshots/01_workspace_home.png)

### Tra cứu 913 Điều luật, Drawer Chi tiết & Điều hướng Điều trước / Điều sau
![Giao diện Tra cứu luật và StatuteDrawer](docs/screenshots/02_corpus_drawer.png)

### Giáo trình PLĐC Chuẩn hóa 10 Chương (ĐHBK Đà Nẵng)
![Giao diện Giáo trình 10 chương sạch](docs/screenshots/05_curriculum_10_chapters.png)

### Phân tầng Gói dịch vụ SaaS, Đối chứng Blind Judge & Thanh toán VietQR 3 bước
![Modal gói dịch vụ SaaS FREE PLUS PRO và VietQR 3 bước](docs/screenshots/03_saas_pricing_modal.png)

### Giám sát Hạ tầng Serverless (`/telemetry`: 2 Worker 7B/14B & Kho tri thức)
![Trang Trạng thái hệ thống và Worker GPU](docs/screenshots/04_system_telemetry.png)

---

## 5. Cấu trúc Thư mục Dự án

```text
VietLawAssist/
├── VietLawAssist_Cloud_V2/
│   ├── backend/          # FastAPI, Pure ASGI OpsGateMiddleware, OpsStore, Symbolic Bridge, Guardrail
│   ├── contracts/        # Pydantic schemas chuẩn cho bài toán & kết quả
│   ├── data/             # Bộ điều luật chuẩn hóa canonical_2026
│   ├── deploy/           # Script triển khai Modal Serverless (modal_v32_prod.py, modal_team_lora.py)
│   ├── eval/             # Bộ đánh giá acceptance, Blind Judge & benchmark
│   ├── frontend/         # React 18 + TypeScript + Vite SPA + Xuất Word (.docx) / PDF
│   ├── rag/              # SQLite FTS5 + BGE-M3 Dense Index + BGE-Reranker
│   ├── symbolic/         # Bộ giải tất định Thừa kế (BLDS 2015) & Tuổi TNHS (BLHS 2015)
│   ├── tests/            # Bộ kiểm thử Pytest (Backend, Symbolic, SaaS, Team Registry, Auth/RBAC)
│   └── training/         # Pipeline huấn luyện QLoRA SFT / On-Policy DPO / AWQ
├── docs/
│   ├── ooad/             # Tài liệu OOAD 5 tầng (Use Cases, Activity, State, ER/Class, Sequence & Kế hoạch nâng cấp)
│   └── screenshots/      # Ảnh minh họa giao diện sản phẩm thực tế
├── pyproject.toml        # Cấu hình gói & Pytest
└── README.md
```

> **Tài liệu Kiến trúc & OOAD:** Xem đầy đủ sơ đồ nghiệp vụ, luồng kỹ thuật và kế hoạch 4 pha tại [docs/ooad/README.md](docs/ooad/README.md).  

> *Lưu ý:* Toàn bộ mã nguồn phiên bản V1 (GGUF CPU `engine/`, tài liệu nghiên cứu `research/`, `academic_governance/`) được lưu trữ nguyên vẹn tại Git tag `v1-legacy-archive`.

---

## 6. Hướng dẫn Cài đặt, Kiểm thử & Triển khai

### Yêu cầu môi trường
- Python `>= 3.10`, Node.js `>= 18`
- Tài khoản Modal (nếu triển khai GPU Serverless)

### Chạy kiểm thử tự động (Backend + Frontend)
```powershell
# Backend Pytest
python -m pytest VietLawAssist_Cloud_V2/tests VietLawAssist_Cloud_V2/backend/tests -q

# Frontend Typecheck, Unit Tests & Production Build
cd VietLawAssist_Cloud_V2/frontend
npm install
npx tsc --noEmit
npm run test
npm run build
```

### Triển khai lên Modal Cloud
```powershell
modal deploy VietLawAssist_Cloud_V2/deploy/modal_v32_prod.py

# (Tùy chọn) Triển khai Team Multi-LoRA Workers trên profile tách biệt
modal deploy VietLawAssist_Cloud_V2/deploy/modal_team_lora.py
```
