# DESIGN.md - VietLawAssist Unified (PBL6)

## 1. Aesthetic Direction & Dual Theme
- **End-User Web App (`engine/frontend/` & `VietLawAssist_Cloud_V2/frontend/`):** Mặc định **`Academic Editorial Warm Light`** (nền giấy ấm `#FAFAF9`, thanh bên `#F5F5F4`, bề mặt `#FFFFFF`, viền `#E7E5E4`, chữ `#18181B` / `#52525B`, nhấn xanh pháp lý `#1D4ED8`). Hỗ trợ chuyển sang **`Nordic Frost Matte Dark`** (`[data-theme="dark"]`, `#121214` / `#1E1E24`, nhấn `#38BDF8`) lưu qua `localStorage`, điều khiển thống nhất bằng `darkMode: ["selector", '[data-theme="dark"]']` trong `tailwind.config.js` và lớp `.theme-switching` chặn flash chuyển tiếp 150ms khi đổi giao diện.
- **Semantic Tokens:** `success` (`#059669` Light / `#34D399` Dark), `warning` (`#D97706` Light / `#FBBF24` Dark), `danger` (`#DC2626` Light / `#F87171` Dark).
- **Internal Ops Dashboard (`observability/`):** Giữ nguyên **`Nordic Frost Matte Dark`**.
- **Single Source of Truth:** Toàn bộ màu sắc đi qua `tokens.json` và biến CSS `--color-frost-*` trong `src/index.css`. Cấm hardcode mã hex trong component/view `.ts` / `.tsx`.

## 2. Structural & Interactive Craft (`freemodel.in` Baseline)
- **Architectural Hairline Grid & Interactive Spotlight (`.fm-arch-grid`, `.fm-fx-field`, `.fm-fx-spotlight`):** Lưới `56px x 56px` kết hợp ma trận chấm `24px x 24px` theo vùng sáng con trỏ (`--mx`, `--my`) cho vùng Hero / Header phân hệ.
- **Border Glow & Spinning Conic Ring (`.fm-glow-card`, `.fm-ring-border`, `.fm-card-lift`):** Viền cảm ứng con trỏ `1.5px` dùng `mask-composite: exclude` và vòng quét conic `--fm-angle` cho dải định tuyến 5 chặng / composer nổi.
- **Micro-Interactions & Progress (`.fm-btn-shine`, `.fm-arrow-nudge`, `.fm-scroll-progress`, `.fm-hairline-row`):** Quét sáng nút chính, dịch mũi tên `3px`, thanh tiến trình đọc tài liệu `2px`, vạch nhấn trái khi hover hàng bảng hairline.
- **Pointer FX & Custom Cursor (`pointerFx.ts`, `CursorAura.tsx`):** Engine `requestAnimationFrame` đơn luồng (read-before-write, tối đa 40 phần tử), tự ẩn trên thiết bị cảm ứng (`hover: none`, `pointer: coarse`) và `prefers-reduced-motion`; bật/tắt qua Command Palette (`vietlaw_cursor_fx_v1`).
- **Command Ergonomics (`CommandPalette.tsx`):** `Ctrl+K` / `Cmd+K`, `Alt+1..5` chuyển phân hệ, `/` focus ô nhập liệu chính, `Alt+X` bật/tắt bảng X-Ray.
- **Radix Entrance Motion:** Chỉ dùng animation mở `[data-state="open"]` (`.fm-dialog-content`, `.fm-drawer-right`, `.fm-drawer-left`, `.fm-toast-in`), không trễ unmount đóng dialog/drawer.

## 3. Typography & Shape Language
- **Fonts:** `Inter` cho UI/bảng biểu/điều hướng, `Cambria` / `Times New Roman` / `Source Serif 4` cho bài giải pháp lý & nguyên văn điều luật (`15px leading-7`, bảo đảm kerning dấu tiếng Việt trên Windows đồng thời đóng gói offline `@fontsource/source-serif-4`), `JetBrains Mono` (`tabular-nums`) cho mã Python AST, số liệu tài chính và điểm số RAG.
- **Hình khối hiện đại:** Composer nổi `rounded-2xl`, Card/Panel `rounded-xl`, Button/Input/Tab `rounded-lg`, Citation/Filter Pills `rounded-full`.

## 4. Anti-Slop Rules & Accessibility (WCAG 2.1 AA)
- Cấm gradient cầu vồng/neon, glassmorphism trên vùng đọc văn bản pháp lý, thẻ KPI giả, và emoji trang trí.
- Dùng **Functional 1.5px Stroke Icons (`lucide-react`, 16–20px)** cho điều hướng và hành động.
- Modal/Dialog/Sheet/CommandPalette dùng `@radix-ui/react-dialog`, Tabs dùng `@radix-ui/react-tabs`.
- Đủ 4 trạng thái biên (`Loading Skeleton`, `Empty + CTA`, `Error + Retry`, `Overflow`), hỗ trợ `prefers-reduced-motion`, `@media (hover: none)`, `font-size: 16px` cho input/textarea trên mobile chống iOS zoom, kiểm chứng tại `1440x900` và `390x844` (Light & Dark) với `0` console errors.
