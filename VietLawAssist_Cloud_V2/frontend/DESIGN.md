# VietLaw Cloud V2 · Giao diện học tập

## Bố cục

Màn đầu dành cho việc nhập đề bằng tiếng Việt. Đặt ô nhập và AUTO phía trên tám mẫu. Chọn mẫu điền đề để người học kiểm tra trước khi gửi. Khi có lời đáp, đưa ô hỏi tiếp xuống dưới vùng đọc. Giữ nút xuất bài và đổi giao diện trên thanh công cụ. Thanh bên gồm Bài mới, bốn chức năng học tập, lịch sử trên máy và trạng thái hệ thống.

Lấy cảm hứng từ cửa sổ tài liệu macOS với thanh bên màu dịu, một hành động chính màu xanh, đường viền mảnh và bảng phụ. Đặt độ rộng cột lời giải tối đa 820 px. Ở 940 px trở xuống, chuyển thanh bên thành menu. Bảng rộng cuộn độc lập theo chiều ngang. Dưới 700 px ưu tiên nhập liệu cỡ 16 px và giảm nhãn phụ. Nút mở điều luật hiển thị bảng bên trên bài đang đọc, giữ nguyên vị trí cuộn.

## Chữ và màu

Dùng Inter cho điều hướng, Source Serif 4 cho văn bản dài và JetBrains Mono cho số liệu. Nạp phông cục bộ. Đặt bảng màu sáng và tối trong `tokens.json`, đối chiếu biến màu tại `src/index.css`. Quy tắc bố cục nằm trong `src/study.css`. Xanh dương cho thao tác chính, xanh lá cho phần đã đối soát, hổ phách cho cảnh báo và đỏ cho hành động phá hủy. Luôn kèm chữ mô tả. Nút chuyển giao diện lưu lựa chọn trên thiết bị.

## Hành vi và tiếp cận

- Enter gửi trên bàn phím máy tính, Shift+Enter xuống dòng. Trên thiết bị cảm ứng dùng nút gửi. Tôn trọng quá trình gõ tiếng Việt.
- Ctrl/Cmd+K tìm bài và chức năng. Alt+1…5 chuyển màn hình, / tập trung ô nhập, Esc đóng bảng. Giữ đường viền khi dùng bàn phím, trả focus về nguồn sau khi đóng bảng. Tab tới bảng để cuộn. Hỗ trợ giảm chuyển động.
- Hiển thị tiến độ theo sự kiện thực nhận. Lỗi, chờ, thiếu dữ kiện, nội dung dự phòng và lời đáp hoàn chỉnh có thông báo riêng. Nhãn “Mô phỏng” luôn hiện ở môi trường thử.
- Chỉ dùng mã tài liệu công bố để mở nguồn. Đối soát trích dẫn, hiệu lực văn bản và kiểm chứng phép tính là ba thông tin riêng. Để chi tiết kỹ thuật trong phần mở rộng. Tránh đưa khóa, suy luận, dữ liệu vận hành nội bộ lên màn hình hoặc bản xuất.

[Ảnh và phạm vi kiểm thử](../../docs/product-v2/ACCEPTANCE.md)
