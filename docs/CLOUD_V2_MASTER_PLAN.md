# VietLawAssist Cloud V2 — Master Design & Operations Decision

**Trạng thái:** `[OK]` Đã chốt 100% qua `/grill-me` (Ngày chốt: 2026-11-24)  
**Phạm vi:** Kiến trúc Hybrid Master V2 cho Trợ lý AI Hỗ trợ Học tập & Giải đề Pháp luật Đại cương (ĐHBK Đà Nẵng)  
**Nguyên tắc vận hành:** Solo Architect + 1 AI, triển khai tuần tự từng Phase, Default-FAIL Contract (`PROGRESS.md` + `verify_ast.py` + `pytest`).

---

## 1. Kiến trúc Tổng thể: Hybrid Master V2

Kết hợp chọn lọc những thành phần đã chứng minh tính đúng đắn trên 4 bản kế hoạch và khắc phục 3 điểm biên còn thiếu:

- **Lõi kỹ thuật (`pbl.md`):**
  - FastAPI `--workers 1` + `ThreadPoolExecutor(max_workers=2)` cho các tác vụ blocking (BGE-M3 embedding/rerank), không dùng multi-worker gây OOM hoặc race condition SQLite.
  - `ThinkStreamFSM` tách `<think>...</think>` thời gian thực.
  - Tách biệt cơ sở dữ liệu: `vietlaw_v2.db` (`?mode=ro` tại runtime, có `corpus_sha256`, `content_norm`, `UNINDEXED` metadata) và `sessions.db` (Read-Write WAL mode riêng biệt).
  - RAG V2: Exact Article Lookup -> Escaped FTS5 (`unicode61 remove_diacritics 0`) -> Exact NumPy `BAAI/bge-m3` -> `BAAI/bge-reranker-v2-m3` -> Abstain Gate.
  - Neuro-Symbolic V2: `fractions.Fraction` + thuật toán làm tròn phần dư lớn nhất (Hamilton) thuần phân số, `HeirNode` đệ quy hỗ trợ thế vị (Điều 652 BLDS), người không được hưởng / từ chối (Điều 621 / 620 BLDS), kỷ phần bắt buộc $2/3$ (Điều 644 BLDS), và `criminal_age_v2` (Điều 9, Điều 12 Khoản 2 — danh mục 28 tội danh BLHS 2015, Điều 417 BLTTHS).
- **Quản trị Contract & Tiến hóa dữ liệu (`cloud_v2_blueprint.md`):**
  - Đóng băng 5 file Contract tại `VietLawAssist_Cloud_V2/contracts/` trước khi viết code triển khai.
  - Bổ sung bảng `feedback_flywheel` và endpoint `POST /api/v1/feedback` để thu thập lỗi thực tế phục vụ vòng lặp cải tiến dữ liệu.
- **Hạ tầng Cloud thực chiến (`cloud_plan.md` — đã vá lỗi cấu hình):**
  - Tách cấu hình Docker Compose có gắn version tag cố định, hỗ trợ 2 profile: `vLLM AWQ` (`--quantization awq --enable-prefix-caching`, port `8000`) và `llama.cpp` (`Q5_K_M` CUDA cho T4).
- **3 Bản vá Điểm biên (Edge-Case Fixes) bắt buộc của Hybrid Master V2:**
  1. **Di sản ròng khi nợ chung vượt tài sản chung & trường hợp độc thân/ly hôn:**
     - Nếu có vợ/chồng (`spouse_name != None`): $\text{Phần tài sản chung} = \frac{\text{tai\_san\_chung} - \text{no\_chung\_vo\_chong}}{2}$. Khi $\text{no\_chung\_vo\_chong} > \text{tai\_san\_chung}$, giá trị âm này tự động trừ $1/2$ phần nợ chung chưa trả hết vào `tai_san_rieng` thay vì `max(0, ...)` làm sai lệch nghĩa vụ tài sản.
     - Nếu người chết độc thân hoặc đã ly hôn (`spouse_name == None`): không chia đôi `tai_san_chung` và `no_chung_vo_chong`.
  2. **Optimistic SSE `symbolic_anchor`:**
     - Trước khi stream token LLM đầu tiên cho các dạng `CIVIL_INHERIT`, `CRIMINAL_AGE`, `TRUE_FALSE` (khi có neo tất định), phát event `symbolic_anchor` khóa kết luận / bảng số học trên UI để tránh hiện tượng đảo ngược kết luận (`ĐÚNG.` -> `SAI.`) giữa màn hình khi demo trực tiếp. Event `answer_replace` chỉ dùng cho các chỉnh sửa trích dẫn hiếm gặp (`< 5%`).
  3. **Chính sách Nhiệt độ Sư phạm (`temperature`):**
     - `temperature = 0.05` cho 7 chế độ giải đề / lý thuyết chuẩn.
     - `temperature = 0.4` cho chế độ `FREE_CHAT`.

---

## 2. Hạ tầng Cloud & Ngân sách

| Hạng mục | Nền tảng | Chi phí | Ghi chú kỹ thuật |
| :--- | :--- | :--- | :--- |
| **Huấn luyện (Fine-Tuning & AWQ)** | Kaggle Notebook (`T4 x2` / `P100`) | `\$0` | Bắt buộc `!CUDA_VISIBLE_DEVICES=0` cô lập GPU tránh deadlock, 152K vocab eval OOM guard, Vietnamese AWQ calibration |
| **Dev hàng ngày & Dự phòng Demo** | Kaggle T4x2 + `llama-server` CUDA (`Q5_K_M`) + Cloudflare Tunnel | `\$0` | Tránh bẫy vLLM AWQ trên kiến trúc Turing SM 7.5 của T4 |
| **Eval chính thức & Bảo vệ Hội đồng** | RunPod On-Demand (`RTX 3090 / 4090 / L4 24GB`, `vLLM AWQ`, port `8000`) | `~\$8 - \$15` cả kỳ | Đóng gói `docker-compose.yml` pinned tags + Runbook 3 bước Start/Stop (`Stop = \$0`) |
| **Vận hành sau bảo vệ** | Tier 3: CPU VPS (`~\$5/tháng`) + Serverless GPU scale-to-zero | `~\$5/tháng` | Chuyển đổi không cần sửa kiến trúc backend |

---

## 3. Tương thích Frontend & API (5 Trang Editorial UI)

- Kế thừa toàn bộ 5 trang TypeScript + Shadcn/Radix + Claude Editorial Light (`#FAFAF9`) / Dark (`#121214`) + `@fontsource` offline từ nhánh V1 (`task/ui-governance-redesign`):
  1. `ReasoningWorkspace` — Nâng cấp bộ chọn chế độ (`AUTO` + 8 modes), xử lý 8-event SSE V2, render `symbolic_anchor`.
  2. `CorpusExplorer` — Giữ nguyên các API `/api/v1/corpus/*`.
  3. `CurriculumHub` — Giữ nguyên các API `/api/v1/curriculum/*`.
  4. `SymbolicVerifiersLab` — Hỗ trợ schema V2 (`InheritanceCaseState` + `PatchOperation[]`) song song tương thích ngược V1 `slots_override`.
  5. `SystemTelemetryOps` — Chuyển từ điều khiển daemon 3B/7B local sang giám sát Cloud `vLLM` / `llama-server`, `corpus_sha256`, `/health/ready`, `raw_llm_rate`, `ttft_p50_ms`.
- Bảo toàn tương thích 100% cho toàn bộ 19 routes V1 trong `docs/contracts/openapi.json` (18 `/api/v1/*` + `/health`) và bổ sung `/health/live`, `/health/ready`, `POST /api/v1/feedback`.

---

## 4. Phân loại Barem Chính thức ĐHBK Đà Nẵng (`AUTO` + 8 Modes)

| # | Mã Mode | Tên & Yêu cầu Barem bắt buộc |
| :-: | :--- | :--- |
| 1 | `QPPL_STRUCTURE` | Cấu trúc Quy phạm pháp luật: **Giả định** (ai, hoàn cảnh nào) / **Quy định** (cách xử sự, phát hiện cả **quy định ngầm**) / **Chế tài** (biện pháp Nhà nước hoặc `"không có"`). |
| 2 | `QHPL_STRUCTURE` | Cơ cấu Quan hệ pháp luật: **Chủ thể** (chứng minh đủ `Năng lực pháp luật` + `Năng lực hành vi` $\Rightarrow$ `Năng lực chủ thể đầy đủ` cho từng bên) / **Nội dung** (`Quyền` & `Nghĩa vụ` từng bên) / **Khách thể**. |
| 3 | `VPPL_ELEMENTS` | Vi phạm pháp luật 3 phần: (1) Xác định VPPL (4 dấu hiệu); (2) Cấu thành 4 mặt (Khách quan: hành vi, hậu quả, QHNQ, thời gian, địa điểm, hung khí; Chủ quan: lỗi + chứng minh, động cơ, mục đích; Chủ thể; Khách thể); (3) Loại VPPL (Hình sự / Hành chính / Dân sự / Quy chế tổ chức). |
| 4 | `CIVIL_INHERIT` | Chia thừa kế 5 bước chuẩn Barem (`Fraction` + Hamilton, Điều 621/620/644/651/652 BLDS 2015, nợ chung vượt tài sản chung, độc thân/ly hôn, bảng tổng kết). |
| 5 | `CRIMINAL_AGE` | Tuổi chịu TNHS (Điều 9 phân loại tội phạm, Điều 12 Khoản 1 & 2 danh mục 28 tội danh BLHS 2015, Điều 417 BLTTHS). |
| 6 | `TRUE_FALSE` | Nhận định Đúng/Sai: Kết luận dòng 1 (`ĐÚNG.`/`SAI.`) -> Căn cứ pháp lý/lý luận -> Giải thích bản chất & Phản ví dụ. |
| 7 | `GENERAL_THEORY` | Lý thuyết chung / So sánh các khái niệm, nguyên lý Nhà nước & Pháp luật. |
| 8 | `FREE_CHAT` | Hỏi đáp & ôn tập tự do (`temperature = 0.4`, tuân thủ Abstain Gate). |

### Chuẩn Đánh giá & Ablation 5 Cấu hình
- **Tập Holdout (`holdout_v2.json`):** $\ge 100$ câu phân tầng qua đủ 8 modes, được người dùng kiểm duyệt thủ công và đóng băng bằng `holdout_v2.sha256` trước khi fine-tuning.
- **Ablation 5 cấu hình:** `C1` (Base 7B Zero-shot), `C2` (Base 7B + RAG V2 + Symbolic V2 — No-FT Baseline), `C3a` (V1 Legacy), `C3b` (SFT-only LoRA), `C4` (V2 Full).
- **Chấm điểm & Hợp lệ:** `external_judge.py` dùng rubric riêng theo từng mode trong `eval_rubric_schema.json` + kiểm tra chéo 20% thủ công (Cohen's Kappa). Cổng bắt buộc: `server_online == true` và `raw_llm_rate >= 0.95`.

---

## 5. Lộ trình Triển khai Tuần tự 6 Phase

- **Phase 0:** Vệ sinh Git (`task/ui-governance-redesign` -> `archive/v1-monolith-final`), khởi tạo `VietLawAssist_Cloud_V2/` và đóng băng 5 file Contracts.
- **Phase 1:** Data Pipeline (`vietlaw_v2.db`, `sessions.db`), RAG V2 (Exact + FTS5 + BGE-M3 + Reranker + Abstain Gate) & Neuro-Symbolic V2 (`inheritance_v2`, `criminal_age_v2`) + `pytest`.
- **Phase 2:** Backend Core (FastAPI `--workers 1`), SSE V2 8 events, 8-mode prompts & port toàn bộ 5 trang Frontend TypeScript + `tsc --noEmit` + `npm run build` + CDP E2E.
- **Phase 3:** Đóng gói Cloud (`docker-compose.yml` RunPod + Kaggle `$0` Backup), chốt `holdout_v2.json` ($\ge 100$ câu) + `holdout_v2.sha256`, chạy **[DECISION GATE]** No-FT Baseline (`C1`, `C2`, `C3a`) và phân tích lỗi trước khi sinh dữ liệu fine-tuning.
- **Phase 4:** Sinh RAFT (`3K-4.5K` đủ 8 modes) + DPO (`500-1K`) -> Fine-tuning QLoRA & AWQ trên Kaggle (`$0`) -> Chạy `C3b`, `C4` -> Bảng Ablation 5 cấu hình + 20% Human Spot-Check (Cohen's Kappa).
- **Phase 5:** Diễn tập bảo vệ live trên RunPod + failover `< 5 phút` sang Kaggle `$0` + tài liệu chuyển sang Tier 3.
