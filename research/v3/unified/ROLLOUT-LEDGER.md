# Sổ yêu cầu trong hai đợt thử nghiệm VietLawAssist V3

Khởi tạo `PilotLedger` khi bật theo dõi thử nghiệm trên Portal. Cấu hình danh sách gồm 2 hoặc 10 mã tài khoản nội bộ, mã SHA-256 runtime và khóa HMAC bí mật từ 32 byte tạo ngẫu nhiên. Chọn tệp SQLite ghi bền dành riêng cho Portal. Trong hai đợt, dùng cùng tệp, khóa và runtime để giữ mã tài khoản ổn định và khử yêu cầu lặp qua ranh giới đợt. Mở lại ledger với danh sách 10 tài khoản sau khi chuyển đợt. Đợt sau phải bao gồm đúng hai tài khoản đầu. Kiểm tra thứ tự và danh sách bằng hợp đồng `rollout_monitor.Observation`.

## Tích hợp nhận yêu cầu

1. Gọi `begin(account_id, request_uuid, at=timestamp, timeout_seconds=...)` sau khi xác thực, xác minh cấu trúc và nhận diện yêu cầu học tập thuộc đợt. Gọi trước cổng giới hạn tốc độ để đếm HTTP 429. Chuyển UUID theo dạng chuẩn chữ thường. Phương thức trả `None` nếu tài khoản nằm ngoài danh sách.
2. Cùng UUID của cùng tài khoản dùng một mã HMAC. Khi nhận lại, trạng thái `pending` hoặc `terminal` giữ thời điểm và thời hạn từ lần nhận đầu. Luồng phát hiện kết nối lại cũng phải dùng đúng UUID và tài khoản. Việc ghi nhận ở ledger độc lập với kế hoạch thực thi và cơ chế chống gửi trùng của Portal.
3. Gọi `finish(admission, at=timestamp, status=..., http_status=..., trace=...)` khi quan sát được kết quả cuối. SSE chỉ hoàn tất khi có phản hồi cuối và dấu `[DONE]`. Lượt đứt kết nối có thể chờ kết quả xác thực của lần kết nối lại trước hạn. Dùng `error` khi máy chủ báo lỗi rõ ràng. Ngay tại hạn, yêu cầu đang chờ được tính là `timeout`. Kết quả đến sau hạn và kết quả trùng không sửa dòng đã kết thúc.
4. Nếu thao tác ghi nhận thất bại, giữ luồng trả lời của Portal. Nếu còn ghi được vào ledger, gọi `mark_capture_failed(at=...)` với thời điểm nhận lần đầu. Nếu SQLite mất kết nối hoặc mất tệp, đối soát khoảng trống từ nguồn quan sát độc lập trước khi báo cáo. Chỉ ghi mã lỗi vận hành an toàn.
5. Dùng một Portal ghi vào cơ sở dữ liệu tại một thời điểm. Công cụ mở giao dịch SQLite ngắn cho mỗi thao tác. Nếu sử dụng Modal Volume, triển khai với một container ghi duy nhất và quy trình commit/đọc lại đã xác minh để dữ liệu sống qua lần thay container.

SQLite chứa mã HMAC của tài khoản, mã HMAC của yêu cầu, thời điểm, trạng thái, mã HTTP và các cờ từ `project_trace`. Giữ khóa riêng và quyền truy cập tệp ở môi trường vận hành. Không đưa định danh gốc, IP, phiên đăng nhập, câu hỏi, câu trả lời hoặc trường telemetry chưa duyệt vào hồ sơ. Các mã HMAC cho phép đối chiếu giữa các đợt và vẫn thuộc dữ liệu vận hành nội bộ.

## Đối soát cửa sổ đã đóng

Gọi `build_wave` với `opens_at`, `observed_until`, `now` có múi giờ. Chỉ lượt có thời điểm nhận lần đầu trong khoảng từ `opens_at` đến trước `observed_until` được đưa vào đợt. Tiến trình có thể tiếp tục quan sát các lượt đó sau khi đóng cửa sổ. Bản xuất tạm giữ `capture_complete=False` khi còn lượt chưa đến hạn. Lượt chưa có kết quả tại hạn được bổ sung dưới dạng timeout với độ trễ bằng thời hạn gốc.

Truyền `ingress_count` là số yêu cầu hợp lệ duy nhất của các tài khoản trong cửa sổ, đã được đối soát độc lập tại điểm nhận yêu cầu. Dùng `None` nếu còn thiếu số đếm độc lập hoặc chưa xác minh được khoảng trống quan sát. Sao chép số lượt từ chính ledger sẽ bỏ qua trường hợp Portal chưa ghi nhận được một yêu cầu hợp lệ. `capture_complete` chỉ bật khi số lượt khớp đối soát, tất cả lượt có kết quả và không có dấu hiệu mất quan sát trong cửa sổ.

Chuyển `Wave` đã được xác thực vào `rollout_monitor.Observation` cùng biên bản Kiên duyệt, kết quả rà sự cố và hóa đơn. Đây là các đầu vào riêng từ quy trình vận hành. Báo cáo diễn tập dùng phạm vi `synthetic`. Lệnh tổng hợp ngoại tuyến và cách đọc khuyến nghị nằm trong [ROLLOUT-MONITOR.md](ROLLOUT-MONITOR.md).
