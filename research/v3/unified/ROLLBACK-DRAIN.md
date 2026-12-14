# Tạm dừng cổng web để sao lưu khi quay lui

`RollbackDrain` chạy trên cùng vòng lặp sự kiện với một Portal. Lớp bọc nhận lưu lượng từ trước khi bắt đầu bảo trì để đếm được yêu cầu đã nhận. Với `StudentWeb`, truyền đúng đối tượng này kể cả khi có lớp bọc khác ở giữa. Phương thức điều phối dùng trực tiếp từ tiến trình vận hành đã được xác thực. Lớp bọc không đăng ký đường dẫn điều khiển trên web.

~~~python
gate = RollbackDrain(
    asgi_app, portal, student_web=student_web, gpu_idle=observe_gpu_queue,
)

# Bắt đầu bảo trì trên vòng lặp sự kiện của Portal.
result = await gate.export(write_verified_snapshot, timeout=150)
~~~

`export` ngừng nhận toàn bộ HTTP với 503 và `Retry-After`, kể cả GET vì một số lượt đọc có thể dọn TTL hoặc đối soát kho. Các lượt đã nhận tiếp tục. Lớp bọc chờ khởi tạo Portal, tác vụ phát lại V3, lưu bài, cập nhật ghi chú, khóa lịch sử và giao dịch Volume. `observe_gpu_queue` là coroutine trả `True` khi đã xác nhận GPU không còn lượt đang chờ hoặc đang sinh. Lời gọi RPC bị hủy ở phía web có thể chưa kết thúc phía worker. Phải kiểm tại worker hoặc qua điểm quan sát tương đương. Mỗi lần kiểm GPU xong, lớp bọc kiểm lại trạng thái Portal trước khi gọi tác vụ xuất.

`write_verified_snapshot` đọc từ bản đã được nhà cung cấp xác nhận ghi. Tác vụ ghi vào đường dẫn tạm mới, xác minh cấu trúc và SHA-256 của bản đọc lại rồi mới công bố kết quả. Tác vụ xuất chịu chung thời hạn với quá trình chờ. Nếu lệnh trả `DrainError` hoặc bị hủy, giữ cổng đóng, kiểm kho và xem mọi đầu ra chưa được đối chiếu là bản tạm. Có thể gọi lại sau khi đối soát được trạng thái. Lớp bọc chỉ điều phối bên trong một tiến trình và yêu cầu chặn writer khác trên cùng kho trong suốt thời gian bảo trì. Sau khi xác minh bản sao, dừng writer cũ trước khi mở writer phiên bản khác.

Bộ kiểm thử cục bộ dùng tài khoản và ổ đĩa giả. Kết quả đo thời gian quay lui ở hệ thống phục vụ cần quan sát riêng trên staging.
