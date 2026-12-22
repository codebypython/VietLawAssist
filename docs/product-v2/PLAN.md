> Cập nhật ngày 13/12/2026. Xem [bản dùng thử và quyết định phát hành](PILOT-2026-12-13.md) để xem tình trạng web, số liệu thử tải và kịch bản sáu phút mới nhất. Phần dưới lưu mốc phát triển trước đó.

# Kế hoạch nghiệm thu

| Lựa chọn | Chi phí dự kiến | Phạm vi | Điều kiện |
|---|---|---|---|
| A · Chỉnh bố cục | Thấp, 45 phút | CSS, điều hướng | Dễ đọc hơn nhưng vẫn sai trạng thái lượt và nguồn |
| B · Tách luồng dữ liệu, giữ React, Vite, Tailwind, Radix và parser Markdown | Vừa, tối đa 7 giờ 30 trước chặng cuối | Client, lưu phiên, màn hình sinh viên, mock | Không mất đề, đúng phiên và căn cứ, dùng được cả khi lỗi |

Chọn B. Ưu tiên kiểm thử giao thức và lưu trữ trước. Tiếp theo là giải đề, điều hướng, tra cứu, giáo trình, kiểm chứng. Kiểm tra Chromium ở năm kích thước, màu tối, bàn phím, ngắt mạng, luồng dài và hồ sơ cũ. Xác minh FastAPI cô lập khi có điều kiện. Đối chiếu trạng thái A mỗi 30 phút và đánh giá lại các luồng chính mỗi hai giờ nếu còn chạy.
