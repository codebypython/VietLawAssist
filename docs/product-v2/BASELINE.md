# Baseline · 12/12/2026

A công bố 94383308ef3ac013dd3dbd4b6e34759b78b92e14, HTTP v1.0.0. Worktree mới ở C:/Users/kien1/.codex/worktrees/vl-product-v2/PBL6_VietLawAssist_Unified, nhánh codex/vl-product-v2. Git root khớp và sạch lúc nhận. Repo chính có thay đổi riêng, giữ nguyên. Node 22.19, npm 10.9.3, Python 3.11. npm ci thêm 180 gói theo lock, tsc baseline exit 0.

Đã đối chiếu tài liệu Chuẩn hóa mục tiêu chương trình, DESIGN, lịch sử 38f3bf0 đến 5e5af95, app.py, contracts/api_and_sse_contract.json, Caddyfile.demo và Dockerfile. Giữ phông Việt cục bộ, chủ đề sáng tối, Radix, Markdown, client dùng đường dẫn tương đối và trang kiểm chứng. Cần thay phần điều phối vì trang đón có thông số cố định, gọi điều khiển model, suy ra mã luật bằng regex, xuất think, bỏ qua lỗi xóa và cắt lịch sử 15 phiên × 24 tin.

RED trước sửa ở tests/stream.test.mjs gồm sai action, bỏ sự kiện hỏng, thiếu answer hoặc telemetry, nhận trùng, không phát hiện phiên lệch, nhận HTML, lỗi và timeout. Chỉ hai ca cũ đạt trọn vẹn gồm thiếu DONE và HTTP 429. Sau sửa 12/12 qua.
