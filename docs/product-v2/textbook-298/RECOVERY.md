# Phục hồi câu trả lời đã lưu · 13/12/2026

[Chạy thử cục bộ](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/product/textbook-298/review-09cef82/Xem-Giao-Trinh.cmd) · [Bản đọc và quản trị](READING.md) · [Đo Qwen thật riêng](TRIAL.md)

## Những gì đã thay đổi

* Sau gián đoạn mạng hoặc tải lại trang, nếu lịch sử chưa có cuộc trò chuyện, giao diện kiểm tra lại sau 0,5 giây, 1 giây và 2 giây. Chỉ truy vấn lịch sử đã đăng nhập. Khi thấy bản ghi duy nhất, giao diện kiểm tra mã hội thoại trong bài trước khi hiện. Dừng khi gặp mã trùng, hết quyền, hủy thao tác hoặc hết lượt tìm. Với trạng thái máy chủ bận hay lỗi mạng, cơ chế chờ riêng vẫn áp dụng.
* Khi chính người dùng bấm **Thử lại** cùng câu hỏi và xác nhận, giao diện thay hàng lỗi chưa có mã máy chủ và chưa có câu trả lời. Lúc tìm câu bị ngắt, các lượt đã có mã vẫn phải khớp thứ tự, câu hỏi và mã lượt. Chỉ nhận đúng một lời đáp kế tiếp đã hoàn tất. Không gửi lại câu hỏi tự động.
* Không lưu văn bản, bản nháp, mã cấp quyền hoặc toàn bộ định danh phiên vào dấu điều hướng. Một bản nháp đang gõ trong tab được giữ khi lấy lại câu trả lời. Tải lại toàn bộ trang vẫn mất nháp chưa gửi. Nếu máy chủ chưa lưu, đã xóa hoặc cập nhật quá chậm, có thể chưa khôi phục được bài. Có thể kiểm tra lại trong Tổng quan.

## Bằng chứng trước và sau

Ở bản trước, hai lần trả danh sách rỗng tạm thời khiến ca tải lại và ca mất kết nối đều không có bài hiển thị sau 8,5–9 giây. Trong ca hỏi tiếp, mô phỏng HTTP 429 cho lần đầu, xác nhận thử lại, đợi Portal ghi bài rồi ngắt kết nối. Màn hình chỉ hiện một câu trả lời dù máy chủ đã lưu hai câu. Đơn vị kiểm thử đối chiếu lịch sử cũng thất bại.

Máy chủ ghim `f5e9bf15da6fe021a0efec391c30dad34323f340`, giao diện `09cef8292d821b3ea51c9a9390f65870f21e0837` trong nhánh riêng. TypeScript, dựng Vite, 101 kiểm thử Node và 36 pytest sản phẩm đạt. Một số pytest gọi lại Node. Vite còn cảnh báo gói PDF.js tải riêng 501,34 kB trước nén.

| Bộ kiểm trên trình duyệt | Kết quả |
|---|---|
| portal_reconnect | 11/11. Bao gồm 2 ca thử lại khi ở cùng tab và sau mở lại bài. Nội dung khớp phản hồi Portal, giữ nháp, không có lần gửi thứ ba. 9 ca còn lại mỗi ca gửi một lần. |
| portal_reload | 8/8. Hai danh sách rỗng trước khi có bài, máy chủ bận, không có bài, trùng dấu điều hướng, sai phiên, đổi tài khoản và rời cuộc trò chuyện. |
| portal_resume_access | 4/4. Thu hồi, xóa, khôi phục từ bản ghi đĩa và dữ liệu không khớp. |
| portal_retry | 3/3. Chờ ghi xong, tải lại thành phần hiển thị và hủy lúc đang kiểm tra. |
| portal_entry, portal_delivery, portal_source_only | Trang chủ, 8 ví dụ, tài khoản, Tổng quan, 250 đoạn, phản hồi chỉ có nguồn, bản nháp, xuất Word và PDF. |
| portal_stall, ca old | Mạng đứng và lịch sử ban đầu cũ. Mở lại đúng lời giải sau 15,536 giây, 2 lần đọc chi tiết và 1 lần gửi. |
| portal_cohort | 10/10 tài khoản, mỗi tài khoản nhận đúng bảng chia di sản và mở lại được sau khởi động lại. Trung vị 877,5 ms đến ô dữ liệu đầu tiên. Xem [phép đo tới cuối bài](DELIVERY.md). Có 5 cửa sổ laptop và 5 điện thoại, có danh mục, mô phỏng mất mô hình. VolumeSnapshots cục bộ với lệnh xác nhận Modal mô phỏng. |

**Phạm vi** · Kiểm tra truyền nhận và lưu trữ bằng Chromium, HTTPS cục bộ, dữ liệu thử dùng một lần. Câu hỏi thử “Mô hình mà VietLaw đang sử dụng là gì?” nhận câu từ chối ngoài phạm vi từ máy chủ. So sánh nội dung hiển thị với đúng dữ liệu máy chủ đã gửi. Đã ghi nhận vấn đề phân loại, giữ nguyên cơ chế sinh và bộ giải. Chưa kiểm chứng Qwen thật với 10 người đồng thời.

**Quay lui** · Đóng bản thử và mở [bản 4088cb0](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/product/textbook-298/review-4088cb0/Xem-Giao-Trinh.cmd). Gói thử không mang theo PDF hay SQLite. Web công khai v14 và dữ liệu đang phục vụ giữ nguyên. RAG giáo trình tắt trên production.

SHA-256 JS chính `a4565998badeb634fb57fe37ba9857d4bc277564facb72da0f1646ed36459cba`. SHA-256 danh sách 150 tài nguyên `df2766b45f657d5d5d5750689c572f497a9ff6835d85cc33ade5a1f4cfff1fd1`.
