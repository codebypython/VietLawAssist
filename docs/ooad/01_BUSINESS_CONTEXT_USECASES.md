# Tầng 1 — Ngữ cảnh Hệ thống, Tác nhân & Bản đồ Chức năng Nghiệp vụ

---

## 1. Sơ đồ Ngữ cảnh & Ca sử dụng Tổng quát (System Context & Use Case)

```mermaid
flowchart LR
    G["Khách (Guest)"] --> UC_PUB["Tra cứu 913 điều luật\nĐọc 10 chương giáo trình\nXem bảng giá & Trạng thái"]
    G --> UC_AUTH["Đăng ký (+5 lượt) / Đăng nhập"]

    S["Học viên (FREE / PLUS / PRO)"] --> UC_SOLVE["Giải đề chuẩn barem (9 dạng)\nReading Modal (Chép tay / Nền giấy)\nXuất Word/PDF & Đánh giá"]
    S --> UC_WHATIF["Thử thay đổi dữ kiện (What-If)\nXem điều luật (StatuteDrawer)"]
    S --> UC_CMP["So sánh song song 2-4 mô hình\n(Gói PRO · TFT Stage SSE)"]
    S --> UC_HIST["Lịch sử trình duyệt theo TK\n(Sao lưu / Khôi phục JSON / Dọn)"]
    S --> UC_BILL["Xem Popover gói & ví lượt\nTạo đơn nâng cấp VietQR\nĐổi MK / Đăng xuất mọi nơi"]

    R["Giảng viên đánh giá (Reviewer)"] --> UC_CMP
    R --> UC_ANA["Xem Dashboard Analytics\n(/quan-tri-vl)"]

    T["Thành viên nhóm (Team Member)"] --> UC_CMP
    T --> UC_MYM["CRUD & Probe mô hình LoRA riêng\n(giới hạn phạm vi & chi phí)"]

    A["Quản trị viên (Super Admin)"] --> UC_OPS["Cấu hình nóng (Min/Max, Rate Limit)\nĐiều khiển GPU Warmup / Demo Mode\nDuyệt đơn · CRUD & Xóa tài khoản\nQuản trị toàn bộ Model Registry"]
```

---

## 2. Ma trận Tác nhân, Phân quyền RBAC & Gói dịch vụ SaaS

### 2.1. Phân quyền RBAC (`backend/ops/models.py`)

| Vai trò (`role`) | Nhãn hiển thị | Quyền được cấp (`ROLE_PERMISSIONS`) |
| :--- | :--- | :--- |
| `student` | Học viên | Sử dụng sản phẩm theo quyền lợi gói `FREE` / `PLUS` / `PRO` |
| `reviewer` | Giảng viên đánh giá | `view_dashboard`, `view_analytics`, `use_team_models`, `use_compare` |
| `team_member` | Thành viên nhóm | `view_dashboard`, `manage_own_models`, `use_team_models`, `use_compare` |
| `super_admin` | Quản trị viên | Toàn bộ 10 quyền (`view_dashboard`, `view_analytics`, `manage_own_models`, `manage_all_models`, `manage_users`, `manage_billing`, `manage_config`, `manage_roles`, `use_team_models`, `use_compare`) |

### 2.2. Phân tầng Gói dịch vụ SaaS (`OpsStore.get_plan_catalog`)

| Tiêu chí | `FREE` (Miễn phí) | `PLUS` (30.000đ / 30 ngày) | `PRO` (60.000đ / 30 ngày) |
| :--- | :---: | :---: | :---: |
| **Lượt hỏi / chu kỳ** | `5` lượt tặng khi ĐK | `60` lượt | `200` lượt |
| **Mô hình mặc định** | `VietLaw 7B - Tiêu chuẩn` | `VietLaw 7B - Tiêu chuẩn` | `VietLaw 14B - Chuyên sâu` |
| **Mô hình được phép** | 7B (`1` lượt) | 7B (`1` lượt) + 14B (`2` lượt) | 7B (`1` lượt) + 14B (`1` lượt) + Beta |
| **So sánh 2–4 mô hình** | Khóa | Khóa | Mở (`3` lượt/lần) |
| **Giới hạn tốc độ** | `3`/phút · `15`/giờ | `8`/phút · `60`/giờ | `15`/phút · `150`/giờ |
| **Lưu lịch sử máy** | Tối đa `10` phiên | Tối đa `50` phiên | Không giới hạn |
| **Xuất Word/PDF & .md** | Word / PDF | Word / PDF | Word / PDF + Báo cáo So sánh `.md` |

---

## 3. Danh mục 7 Miền Chức năng Nghiệp vụ & Ánh xạ Toàn bộ 42 API Endpoints

### BC-01 — Định danh, Phiên làm việc & Bảo mật
- **UC-01 Đăng ký tài khoản mới:** Tự đăng ký (`POST /api/v1/auth/register`), giới hạn theo IP/giờ (`register_ip_hr_limit=5`), tặng lượt khởi đầu (`signup_bonus_credits=5`), mở qua `AuthWalletModal.tsx`.
- **UC-02 Đăng nhập & Khởi tạo phiên:** `POST /api/v1/auth/login` ký Cookie `vietlaw_user_session` (`HttpOnly`, `SameSite=Lax`, Token v2 kèm `token_version`), chống brute-force (`5` lần/(user+IP), `20` lần/IP trong 15 phút).
- **UC-03 Đồng bộ trạng thái phiên:** `GET /api/v1/auth/me` trả về thông tin user, gói, danh sách mô hình khả dụng, cờ tính năng và trạng thái GPU.
- **UC-04 Đổi mật khẩu & Thu hồi phiên:** `POST /api/v1/auth/change-password`, `POST /api/v1/auth/logout`, `POST /api/v1/auth/logout-all` (tăng `token_version` vô hiệu hóa mọi thiết bị cũ) tại `AccountSecurityModal.tsx`.
- **UC-05 Đánh thức GPU ngầm khi focus ô nhập:** `POST /api/v1/warmup` (cooldown 30s/worker, bật/tắt qua `auto_warmup_on_focus`).

### BC-02 — Giải đề AI Chuẩn Barem & Trải nghiệm Đọc
- **UC-06 Chọn dạng bài & Mô hình AI:** `QueryComposer.tsx` dùng `ThemedDropdown` chọn 9 dạng (`AUTO`, `TRUE_FALSE`, `GENERAL_THEORY`, `QHPL_STRUCTURE`, `VPPL_ELEMENTS`, `QPPL_STRUCTURE`, `CIVIL_INHERIT`, `CRIMINAL_AGE`, `FREE_CHAT`) và chọn 4 mô hình hoặc chế độ So sánh.
- **UC-07 Gửi đề & Nhận lời giải Streaming (SSE):** `POST /api/v1/chat` (`stream=true`) trả sự kiện tiến trình (`retrieval` → `analyzing` → `verifying` → `answering`), token văn bản (`delta`), căn cứ (`provenance`), và kết quả cuối (`done`).
- **UC-08 Đọc nhanh & Mở toàn trang (`Reading Modal`):** `AnswerDisplay.tsx` hiển thị phân tích/tóm tắt + dẫn chứng bấm được + thanh `Lời giải hoàn chỉnh` mở `SolutionReaderModal.tsx` (`A-`/`A+`, chế độ `Chép tay` giãn dòng, `Nền giấy`, sao chép Plain/HTML, xuất Word `.docx` / In PDF).
- **UC-09 Hỏi tiếp & Khôi phục phiên gián đoạn:** `GET /api/v1/chat/session/{session_id}/status` (kèm header `X-VietLaw-Session-Key`), `DELETE /api/v1/chat/session/{session_id}` (chống IDOR).
- **UC-10 Đánh giá chất lượng lời giải:** `POST /api/v1/feedback` (`rating = 1 | -1`) lưu vào bảng `feedback_flywheel` trong SQLite.
- **UC-11 Quản lý lịch sử học tập trên máy:** `AppSidebar.tsx` + `WorkspaceSessionContext.tsx` + `history.ts` cô lập khóa lưu theo tài khoản (`::u:<username>`), nén nội dung, tìm kiếm/lọc dạng bài, ghim/đổi tên/xóa, **Sao lưu (JSON)**, **Khôi phục (JSON)** và **Dọn**.

### BC-03 — So sánh Song song 2–4 Mô hình (TFT Style)
- **UC-12 Chọn 2–4 mô hình & Chạy so sánh SSE:** `POST /api/v1/chat/compare` (`stream=true`) kiểm tra gói `PRO`/Admin, pre-warm song song các worker, chạy RAG 1 lần dùng chung, chạy song song 2–4 nhánh (timeout `90s`/nhánh) và phát sự kiện `compare_init`, `retrieval_done`, `branch_done`, `compare_complete` / `compare_error`.
- **UC-13 Xem bảng thẻ so sánh & Phóng to đọc:** `CompareDisplay.tsx` tự mở `CompareStageModal.tsx` chia 2/3/4 cột ngang, cập nhật trạng thái từng thẻ theo thời gian thực, hỗ trợ `Chọn & Mở đọc toàn trang` sang `SolutionReaderModal` kèm nút quay lại bảng so sánh và xuất báo cáo `.md`.

### BC-04 — Kiểm chứng Tất định & Mô phỏng Thay đổi Dữ kiện (What-If)
- **UC-14 Thử thay đổi dữ kiện (`What-If`):** `POST /api/v1/chat/what-if` qua `WhatIfPanel.tsx`: chạy đường nhanh CPU miễn phí (`0` lượt) cho bài toán Thừa kế & Tuổi TNHS, hoặc fallback GPU (`1` lượt, tự hoàn nếu lỗi) cho dạng khác và trả về diff Trước/Sau.
- **UC-15 API Kiểm chứng nội bộ (UI tab `/verifiers` đang ẩn):** `POST /api/v1/verify/preprocess`, `/verify/inheritance`, `/verify/criminal-age`, `/verify/guardrail` (giới hạn `30` lượt/phút/IP).

### BC-05 — Kho Luật & Giáo trình Pháp luật Đại cương
- **UC-16 Lọc & Tìm kiếm kho 913 điều luật:** `CorpusExplorer.tsx` gọi `GET /api/v1/corpus/codes` (19 bộ luật), `GET /api/v1/corpus/articles`, `GET /api/v1/corpus/lookup` (Điều/Khoản/Điểm chính xác) và `GET|POST /api/v1/search` (`Tìm nguồn liên quan`).
- **UC-17 Đọc điều luật chi tiết (`StatuteDrawer`):** `GET /api/v1/corpus/articles/{article_id}` mở drawer trượt ngang, đánh dấu từ khóa trong điều luật, liên kết tới `vbpl.vn` và nút `Hỏi về điều này`.
- **UC-18 Học theo 10 chương Giáo trình:** `CurriculumHub.tsx` gọi `GET /api/v1/curriculum/chapters`, `GET /api/v1/curriculum/search`, `GET /api/v1/curriculum/units/{doc_id}` và nút `Hỏi về mục này`.

### BC-06 — Gói dịch vụ SaaS, Ví lượt & Thanh toán VietQR
- **UC-19 Xem thông tin gói đăng ký & ví lượt:** `SubscriptionInfoPopover.tsx` ở thanh trên cùng hiển thị Ngày đăng ký, Ngày hết hạn, Còn lại / Đã dùng (thanh tiến độ) và danh sách quyền lợi gói hiện tại.
- **UC-20 Xem bảng giá, Tạo đơn nâng cấp & Hóa đơn:** `PlanUpgradeModal.tsx` gọi `GET /api/v1/billing/plans`, `GET /api/v1/billing/orders`, `POST /api/v1/billing/orders` sinh mã đơn `VLA-YYYYMMDD-XXXX` + mã VietQR mô phỏng; khóa nút `PLUS` khi đang ở gói `PRO` và đánh dấu `Gói hiện tại`.

### BC-07 — Quản trị Vận hành, Model Registry & Hạ tầng Cloud
- **UC-21 Đăng nhập cổng quản trị (`/quan-tri-vl`):** `POST /api/v1/admin/login`, `POST /api/v1/admin/logout`, `GET /api/v1/admin/me` (Cookie `SameSite=Strict`, chống brute-force `5` lần/15 phút/IP).
- **UC-22 Xem Dashboard & Unit Economics:** `GET /api/v1/admin/dashboard` + `GET /api/v1/admin/export` (tải snapshot JSON) tại `AdminAnalyticsSection.tsx` & `AdminLogsSection.tsx`.
- **UC-23 Điều khiển GPU & Cấu hình nóng:** `POST /api/v1/admin/warmup`, `POST /api/v1/admin/demo-mode` (cùng cron `check_demo_mode_expiry` mỗi 5 phút), `PATCH /api/v1/admin/config` (dùng `AdminConfigPatch` + `AdminConfigRules.ts`, đồng bộ `scaledown_window` ngay với Modal autoscaler).
- **UC-24 Duyệt / Từ chối đơn nâng cấp:** `GET /api/v1/admin/orders`, `POST /api/v1/admin/orders/{order_id}/review` (cộng lượt + cấp gói 30 ngày + xuất hóa đơn nguyên tử).
- **UC-25 Quản trị Tài khoản (Full CRUD):** `GET /api/v1/admin/users`, `POST /api/v1/admin/users`, `POST /api/v1/admin/users/{username}/topup`, `POST /api/v1/admin/users/{username}/plan`, `POST /api/v1/admin/users/{username}/role`, `PATCH /api/v1/admin/users/{username}`, `POST /api/v1/admin/users/{username}/revoke-sessions`, `DELETE /api/v1/admin/users/{username}`, `POST /api/v1/admin/seed-demo-accounts`.
- **UC-26 Quản trị Model Registry & Probe kết nối (chống SSRF):** `GET /api/v1/admin/models`, `POST /api/v1/admin/models`, `DELETE /api/v1/admin/models/{model_id}`, `POST /api/v1/admin/models/{model_id}/probe`.
- **UC-27 Giám sát trạng thái công khai (`/telemetry`):** `SystemTelemetryOps.tsx` gọi `GET /health/live`, `GET /health/ready`, `GET /health`, `GET /api/v1/model/status`, `GET /api/v1/telemetry`.
- **UC-28 Điều khiển Worker nội bộ (Admin-only):** `POST /api/v1/model/switch`, `/model/wake`, `/model/stop`.
