> Cập nhật ngày 13/12/2026. Xem [bản dùng thử và quyết định phát hành](PILOT-2026-12-13.md) để xem tình trạng web, số liệu thử tải và kịch bản sáu phút mới nhất. Phần dưới lưu mốc phát triển trước đó.

# Nghiệm thu sản phẩm B · 12/12/2026

**Kết luận.** Đủ điều kiện chuyển sang ghép thử. Mã giao diện và kiểm thử tại `18d7caa2d583ec2c19bc5778c669d3ada7302d92`. Bằng chứng từ lần cài sạch 22:24–22:26 và lần chạy lại mock lúc 22:27–22:28 GMT+7 trong [verification.txt](verification.txt). Đây là kết quả của nhánh sản phẩm. Chưa có cặp SHA đã nghiệm thu với mô hình thật tại thời điểm lập hồ sơ.

| Phạm vi | Kết quả quan sát |
|---|---|
| Cài đặt, build | npm ci từ cache theo lockfile cài 180 gói. SHA-256 của lockfile giữ nguyên. TypeScript và Vite production exit 0. JS chính 98,77 kB gzip, công cụ kiểm chứng tải riêng 15,49 kB gzip. |
| Giao thức | 22/22 Node gồm SSE, lịch sử và bằng chứng phiên. 18/18 pytest đối chiếu route, giá trị mặc định của ChatRequest trong app.py và HTTP mock. |
| Tám dạng trên mock | Đúng/Sai có kết luận, So sánh có bảng, Lý thuyết có khái niệm, Quan hệ có chủ thể, Vi phạm có cấu thành, Quy phạm có giả định, Thừa kế có bảng chia, Tuổi có điều kiện. Từng đề gửi khớp ô nhập và bản sao lời đáp khớp nguyên văn answer sau chuẩn hóa xuống dòng. |
| Luồng chính Chromium | Chuyển bài, hỏi tiếp đúng session_id và messages, gửi phản hồi đúng turn_id, ghim, đổi tên, tải lại, xác nhận xóa, xuất JSON, tra Điều 651, tìm chương, trở về bài. Không ghi nhận lỗi console, HTTP hoặc request thất bại trong luồng chính mock. |
| Phục hồi trên mock | HTTP 409, 410, 422, 429, 500, 503, offline, hủy, thử lại, thiếu [DONE], JSON hỏng, SSE error, chuyển phiên khi chờ, tải lại giữa lượt, quota và dữ liệu hỏng. Timeout được kiểm ở Node bằng thời hạn ngắn. Lỗi mạng chủ đích tách khỏi luồng chính. |
| Dữ liệu và an toàn hiển thị | UTF-8 chia từng byte, đề 20.401 ký tự, HTML không thực thi, nguồn chưa đối soát, cảnh báo thiếu dữ kiện, ngoài phạm vi, điều kiện tính và bảo toàn ký hiệu. |
| FastAPI thật tại 9438330 | Uvicorn loopback, bản dist, SQLite WAL tạm, kho thử một điều và một đoạn giáo trình, upstream giả lập, tắt mô hình neural. Qua chat SSE, tra luật, giáo trình, phản hồi, tải lại, DELETE và bốn POST kiểm chứng. Hai câu chat bổ sung khớp answer và session_id. Thừa kế trả clarification, độ tuổi trả abstain. Xác nhận vận chuyển và hiển thị, chưa xác nhận lời giải hoàn chỉnh cho hai câu này trên backend thật. |
| API 1.1 | Đối chiếu hợp đồng công bố, kiểm HTTP giả lập với hai cờ, header theo phiên, khóa trong RAM, reload, pending và complete. Chưa chạy E2E với engine mới và Caddy. |
| Khả năng tiếp cận | Enter, Shift+Enter, /, Ctrl+K, Esc, trả focus về nguồn, điều hướng quay lại, thao tác chạm giả lập, giảm chuyển động. axe-core 4.14.1 kiểm 10 trạng thái sáng, tối, bảng thoại và menu, 0 vi phạm theo các quy tắc chạy. Còn cần đánh giá độc lập bằng trình đọc màn hình, thiết bị thật và trình duyệt khác trước khi kết luận WCAG 2.2 AA. |

Chromium trên máy này ghi nhận DOMContentLoaded 173 ms cho một lần mở trang production qua loopback. Kiểm tra xác nhận chưa tải mã công cụ kiểm chứng lúc mở trang. Số đo đơn lẻ này không dự báo tốc độ mạng hoặc độ trễ AI.

## Lỗi đã tái hiện và kiểm tra lại

| Trước sửa | Sau sửa và ca bảo vệ |
|---|---|
| Thiếu sự kiện cuối hoặc nhận sai phiên vẫn có thể lọt qua trình đọc | `stream.test.mjs` từ chối lượt hỏng, kiểm anchor trước provenance và nguồn cuối |
| Tab cũ ghi đè lượt mới. DELETE đang chờ có thể khiến bài đã xóa hiện lại khi tab khác lưu | `multi_tab`, `concurrent_deletion` và ca Node đồng bộ riêng bài bị xóa, bảo toàn nháp mới |
| Lượt lỗi có đủ telemetry bị xem là lượt mới chưa nhận | `completed_error` so đúng ID, cho thử lại có xác nhận, vẫn chặn phản hồi mới chưa nhận |
| Có thể đổi dữ kiện khi kết quả cũ đang về | `pending_verification` khóa trường của công cụ đang chạy, xóa kết quả khi chỉnh đề |
| Markdown hiển thị 2*3*4 thành 234 và bỏ dấu lớn hơn | `integrity` giữ nguyên `2*3*4` và `> 18`. Mã tài liệu thiếu loại không sinh liên kết |
| Có thể giữ trích dẫn bản bị loại và khối think có thuộc tính | `history.test.mjs` kiểm lọc trước lưu, bỏ trường riêng và chỉ nhận các cột công bố |
| Esc đóng bảng nhưng mất vị trí bàn phím | `keyboard_return` kiểm focus sau đóng bảng điều luật và Tìm nhanh |

## Ảnh Chromium trên dữ liệu mô phỏng

Đã kiểm tràn ngang ở màn đầu và vùng đọc có bảng trên năm kích thước. Các bảng rộng cuộn riêng.

[360 × 800](screens/home-360.png) · [390 × 844](screens/home-390.png) · [768 × 1024](screens/home-768.png) · [1366 × 768](screens/home-1366.png) · [1920 × 1080](screens/home-1920.png)

[Thừa kế](screens/answer.png) · [So sánh](screens/comparison.png) · [Căn cứ](screens/source.png) · [Giáo trình](screens/curriculum.png) · [Kiểm chứng](screens/verify.png) · [Tối](screens/dark.png) · [Menu](screens/mobile-nav.png) · [Bảng trên điện thoại](screens/mobile-table.png) · [Thiếu dữ kiện](screens/clarification.png) · [Mất luồng](screens/interrupted.png)

[Xem cách chạy và giới hạn](RELEASE.md) · [Kịch bản bảo vệ](DEMO-SCRIPT.md)
