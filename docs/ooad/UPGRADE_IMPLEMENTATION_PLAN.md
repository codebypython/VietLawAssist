# Kế hoạch Thiết kế Nâng cấp Sản phẩm & Tối ưu Tốc độ (4 Pha Triển khai)

> **Mục tiêu:** Cải thiện rõ rệt tốc độ phản hồi thực tế trên web public (`https://kien1152005--vietlaw.us-east.modal.run`), sửa dứt điểm các lỗi dữ liệu/responsive đã phát hiện qua `/browser`, và nâng tầm toàn diện các luồng **Đăng ký/Đăng nhập**, **Mua gói/Thanh toán VietQR**, **Lịch sử học tập**, **Hỏi tiếp Thừa kế** cùng **Showcase Sức mạnh Mô hình Nhóm** trên cổng PRO/Admin.

---

## Pha 1 — Tối ưu Tốc độ Thực tế & Sửa lỗi Nền tảng (Speed First + Data/UI Fixes)

### 1.1. Chặn `/api/v1/search` đánh thức GPU 14B khi ngủ (`FTS5-fast`)
- **Mục tiêu:** Giảm độ trễ `"Tìm nguồn liên quan"` từ **35–50s (khi GPU ngủ)** xuống **< 150ms** và không phát sinh chi phí GPU từ khách vãng lai.
- **Thiết kế kỹ thuật:**
  - Trong [corpus.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/routers/corpus.py): hỗ trợ `dense_mode: "auto" | "fast" | "neural"`. Khi `dense_mode="fast"`, hoặc khi `dense_mode="auto"` mà `ops_store.get_gpu_status()["workers"]["14b"]["state"] != "ready"`, thực thi truy xuất thuần SQLite FTS5 (`CorpusStore` + `RAGPipelineV2` tắt tạm `encoder`/`reranker`) thay vì gọi RPC đánh thức `VietLaw14BWorker`.
  - Trả thêm trường `search_mode: "fts_fast" | "neural_hybrid"` để UI hiển thị minh bạch.
  - Bổ sung giới hạn tốc độ theo IP (`30` lượt/phút) cho `/api/v1/search` trong `OpsGateMiddleware`.

### 1.2. HTTP Cache-Control & Client In-Memory Cache cho Dữ liệu Tĩnh
- **Mục tiêu:** Mở `/corpus`, `/curriculum` và `StatuteDrawer` đạt **~0ms** sau lần tải đầu tiên.
- **Thiết kế kỹ thuật:**
  - Backend ([corpus.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/routers/corpus.py), [curriculum.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/routers/curriculum.py)): gắn header `Cache-Control: public, max-age=300, stale-while-revalidate=600` và `ETag` dựa trên `store.corpus_sha256` cho `/api/v1/corpus/codes`, `/api/v1/corpus/articles/{article_id}` và `/api/v1/curriculum/chapters`.
  - Frontend ([client.ts](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/frontend/src/api/client.ts)): thêm cache TTL trong bộ nhớ (`Map` có giới hạn 100 mục) cho `getCorpusCodes`, `getCurriculumChapters` và `getArticleById`.

### 1.3. Giảm tải Request thừa & Tách Chunk JS (`vite.config.ts`)
- **Mục tiêu:** Giảm thời gian tải lạnh ban đầu (`~7.1s`) và loại bỏ request dư thừa khi chuyển tab trình duyệt.
- **Thiết kế kỹ thuật:**
  - Trong `OpsAuthContext.tsx`: throttle `opsApi.me()` khi `window focus` tối thiểu `15.000ms` (trừ khi có sự kiện `vietlaw:ops-refresh` chủ động sau khi gửi đề/đăng nhập).
  - Trong `vite.config.ts`: cấu hình `build.rollupOptions.output.manualChunks` tách `vendor-react`, `vendor-markdown`, `vendor-pdf`, `vendor-docx` để trình duyệt cache độc lập và tải song song nhẹ hơn.

### 1.4. Định tuyến RAG Thông minh cho So sánh 2–4 Mô hình
- **Mục tiêu:** Khi người dùng so sánh các mô hình nhẹ (`VietLaw 7B - Tiêu chuẩn`, `VietLaw 3B - beta`, `VietLaw 7B - beta`) mà **không** chọn `VietLaw 14B - Chuyên sâu`, không đánh thức `VietLaw14BWorker`.
- **Thiết kế kỹ thuật:**
  - Trong [chat.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/routers/chat.py) (`chat_compare`): chọn `rag_for_compare` từ backend `vietlaw-14b` **chỉ khi** `"vietlaw-14b"` nằm trong `selected_keys`; ngược lại ưu tiên dùng `rag_7b` (nếu có `"vietlaw-7b"`) hoặc FTS5-fast (`RAGPipelineV2(store)`).

### 1.5. Sửa Phân chương Giáo trình Chuẩn Đề cương PLĐC DUT
- **Vấn đề đã xác minh:** Trong `vietlaw_v2.db`, `chapter_number=3` đang bị trộn lẫn giữa `TH_CH03_*` (Nguồn gốc & Bản chất Pháp luật), `TB_CH03_*` (Quy phạm Pháp luật) và `PR_GT_PLDC_VPPL_ELEMENTS` (VPPL) dưới tiêu đề `"Chương 3: Pháp luật Dân sự - Thừa kế"`.
- **Thiết kế kỹ thuật:**
  - Chuẩn hóa bộ phân nhóm chương tại tầng API `curriculum.py` (ánh xạ theo `chunk_id` / chủ đề chuẩn đề cương 10 chương PLĐC DUT: Lý luận Nhà nước, Lý luận Pháp luật, QPPL/QHPL, VPPL/TNPL, Dân sự & Thừa kế, Hình sự, Hành chính, HNGĐ, Lao động, Phòng chống tham nhũng) — **giữ nguyên `chunk_id` và nội dung gốc** để không làm sai lệch SHA-256 kiểm chứng trong `_COURSE_REVISIONS`.

### 1.6. Hoàn thiện UI/Responsive, `StatuteDrawer` & `/telemetry`
- **Responsive Topbar & Composer (`~1000px`):** Cho phép `.bar` ẩn bớt nhãn chữ phụ trên màn hình trung bình, giữ nút `Gửi đề · X lượt` cùng hàng với 2 dropdown trong `.composer-tools`.
- **Đồng bộ Dropdown & Loading:** Đổi `<select>` ở `CorpusExplorer.tsx` (`Bộ luật`) và `CurriculumHub.tsx` (`Chọn chương`) sang `ThemedDropdown`; gộp trạng thái tải để bỏ lỗi chớp 2 dòng `Đang tải...` ở `/corpus`.
- **PlanUpgradeModal:** Đổi icon ở 2 dòng khóa (`Khóa VietLaw 14B - Chuyên sâu`, `Không có So sánh nhiều mô hình`) từ `Check` sang `Lock`.
- **StatuteDrawer:** Bổ sung nút **Sao chép Điều luật** (1 chạm) và nút **Điều trước / Điều sau** trong cùng bộ luật.
- **Trang `/telemetry`:** Hiển thị rõ trạng thái riêng của `VietLaw 7B - Tiêu chuẩn` & `VietLaw 14B - Chuyên sâu` (`Sẵn sàng` / `Đang khởi động` / `Đang nghỉ (0đ)`), kèm số liệu kho tri thức (`913` điều luật · `19` văn bản · `10` chương giáo trình).

---

## Pha 2 — Nâng tầm 4 Luồng Nghiệp vụ Cốt lõi (Auth, Billing, History & Follow-up)

### 2.1. Luồng Đăng ký, Đăng nhập & Bảo mật Phiên (`BC-01`)
- Thêm **thanh đánh giá độ mạnh mật khẩu** (Yếu / Trung bình / Mạnh) theo thời gian thực ở tab Đăng ký (`AuthWalletModal.tsx`) và form Đổi mật khẩu (`AccountSecurityModal.tsx`).
- Trong `AccountSecurityModal.tsx`: hiển thị rõ **trạng thái phiên hiện tại**, thời điểm tạo tài khoản / hoạt động gần nhất, hướng dẫn khôi phục khi phiên hết hạn (`vietlaw:expired`), và xác nhận rõ khi bấm **Đăng xuất mọi thiết bị**.

### 2.2. Luồng Mua gói, Thanh toán VietQR & Quản lý Gói (`BC-06`)
- Thiết kế lại quy trình nâng cấp trong `PlanUpgradeModal.tsx` thành **3 bước trực quan**: `1. Chọn gói` → `2. Quét mã / Chuyển khoản VietQR (sao chép 1 chạm)` → `3. Chờ xác nhận & Kích hoạt`.
- **Hủy đơn đang chờ duyệt:** Thêm `POST /api/v1/billing/orders/{order_id}/cancel` (`OpsStore.cancel_order`, chỉ cho phép chủ đơn hủy khi `status == "PENDING"`) và nút `Hủy đơn` ngay trên thẻ đơn chờ duyệt.
- **Biên lai & Lịch sử biến động ví lượt:** Hiển thị chi tiết biên lai hóa đơn và thêm tab/mục **Biến động ví lượt** (đọc từ `user.transactions`: cộng quà ĐK, trừ lượt 7B/14B/Compare, hoàn lượt lỗi, duyệt đơn).

### 2.3. Luồng Quản lý Lịch sử Học tập (`BC-02`)
- Bổ sung bộ lọc theo **Mô hình AI đã dùng** (`7B`, `14B`, `So sánh`, `Beta`) bên cạnh lọc Dạng bài và tìm từ khóa trong `AppSidebar.tsx`.
- Hiển thị thanh trạng thái đồng bộ đa tab với nút **Tải lại từ bộ nhớ (`reloadFromStorage`)** khi có xung đột giữa 2 tab, cùng thống kê dung lượng thực tế (`KB` / số phiên theo gói).

### 2.4. Luồng Hỏi tiếp & Ghép dữ kiện Thừa kế Đa lượt (`BC-02`/`BC-04`)
- Bật `inheritance_follow_up=True` trong `modal_v32_prod.py` (kèm xử lý an toàn khi container `/tmp` khởi động lại) hoặc chỉ hiển thị bộ chọn `Bổ sung đề / Đề độc lập` khi phiên hiện tại thực sự có case thừa kế hợp lệ trên máy chủ, xóa bỏ thông báo gây nhiễu `"Máy chủ chưa bật ghép dữ kiện"` ở các lượt hỏi bình thường.

---

## Pha 3 — Cổng PRO / Quản trị & Showcase Giá trị Mô hình Nhóm (`BC-07`/`BC-03`)

### 3.1. Bảng "Hiệu năng & Bằng chứng Chất lượng Mô hình" (Model Showcase)
- **Mục tiêu:** Trình bày trực quan sức mạnh và giá trị khoa học của các mô hình nhóm huấn luyện ngay trên sản phẩm cho **Hội đồng (`reviewer`)**, **Quản trị viên (`super_admin`)**, **Thành viên nhóm (`team_member`)** và người dùng gói **PRO**.
- **Thiết kế kỹ thuật:**
  - **Backend (`ops_routes.py`):** Mở rộng dữ liệu benchmark & thêm `GET /api/v1/admin/feedback-summary` (và trường `feedback_summary` trong `/admin/dashboard` từ `SessionStore.get_feedback_summary()`), kết hợp thống kê lượt dùng theo mô hình (`7b / 14b / compare / custom`) và latency trung bình theo nhánh.
  - **Frontend (`AdminModelShowcaseSection.tsx` trong `OpsAdmin.tsx` + thẻ tóm tắt trong `PlanUpgradeModal.tsx`):**
    1. **Bảng so sánh thực nghiệm chuẩn Blind Judge:** `VietLaw 7B - Tiêu chuẩn` (`7,41/10`, `50%` đạt $\ge 8$) vs `VietLaw 14B - Chuyên sâu` (`9,45/10`, `92%` đạt $\ge 8$, **`10/10` bài Thừa kế**, **`0` bịa điều luật**) + kết quả Phase 2.1 Retrieval (`Hit@5 = 96,3%`, `Abstain F1 = 1,000`) + hồ sơ kỹ thuật của `VietLaw 3B - beta` & `VietLaw 7B - beta` (`QLoRA r=16`, XML 4 mục).
    2. **Chỉ số Chất lượng Vận hành Thực tế:** Tổng lượt hỏi, tỷ lệ hài lòng từ người dùng (`Hữu ích / Báo lỗi`), tỷ lệ `0` lỗi hệ thống.
    3. **Bộ đề Demo Chuẩn Hội đồng (1-Click Launch):** 3 tình huống mẫu đại diện (*Chia thừa kế có thế vị & trích 2/3*, *Tuổi chịu TNHS BLHS 2015*, *Nhận định Đúng/Sai lý luận*) bấm 1 lần mở thẳng sang màn hình **So sánh 2–4 mô hình** để trình diễn trực tiếp.

---

## Pha 4 — Kiểm thử Toàn phần, Đo lại KPI Tốc độ & Phát hành

### 4.1. Bảng KPI Mục tiêu Trước vs Sau Nâng cấp

| Chỉ số | Hiện tại (Đo thực tế) | Mục tiêu sau Pha 1–3 | Cách xác minh |
| :--- | :---: | :---: | :--- |
| **Tải lạnh trang chủ (`/`)** | `~7.1s` | **`< 4.0s`** (tách chunk + giảm bundle chính) | Lighthouse / `/browser` timing |
| **Tìm nguồn liên quan (`/corpus`)** | `35–50s` (nếu GPU ngủ) | **`< 150ms`** (`FTS5-fast`) | Network timing trên `/corpus` |
| **Chuyển tab Tra cứu / Giáo trình (lần 2+)** | `460–800ms` | **`< 50ms`** (HTTP + client cache) | Network timing & `/browser` |
| **Compare 7B vs Beta (không chọn 14B)** | Chờ đánh thức 14B | **Không chạm 14B** (`rag_7b` / FTS5) | Backend test + Modal logs |
| **Responsive Topbar & Composer (`~1000px`)** | Rớt 2–3 dòng | **1 hàng gọn, không tràn** | `/browser` viewport `1024x768` |
| **Kiểm thử tự động** | `240 Pytest + 186 FE` | **Toàn bộ pass + test mới cho mọi Pha** | `pytest` + `tsc` + `npm test` + `vite build` |
