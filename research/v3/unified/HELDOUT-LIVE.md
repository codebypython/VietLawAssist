# Transport cho lượt nghiệm thu giữ kín

Bộ điều phối chạy trong tiến trình Python mới. Dùng đúng gói phục vụ và khóa runtime do RELEASE-CHECK tạo. Giữ các tiến trình nghiên cứu và staging trong workspace vietlawassist-research.

- Ba nhánh nghiên cứu dùng `heldout_portal.research_gateway`. Hàm đối chiếu lại mã băm cấu hình D80 từ package, seed 3407 và danh tính BF16 của `dev_collect.Session`. Truyền Session từ callback `dev_collect.live_run`, ID app từ `identity.json` và hạn từ `reservation.json`. Mỗi lượt gọi giữ nguyên UUID và cấu hình giải mã của worker đã nạp.
- Nhánh phục vụ dùng `heldout_portal.serving_gateway` với runtime binding, khóa Linux, requirements và retention đã niêm phong. Tham số `invoke` dùng `worker.generate.remote_gen.aio` từ lớp mà `stage_observer.register` đã gắn vào app riêng. Tham số `app_id` và `expires` phải lấy từ app và biên nhận thuê GPU. Portal gọi SSE qua chính phiên đã đăng nhập, ghi nháp và sửa từ luồng worker và bắt buộc chỉ dấu kết thúc cùng UUID. Gọi `verify_awq_admissions` trước khi đóng app để đọc nhật ký độc lập và đối chiếu toàn bộ lần gọi.
- Giữ hàm Portal trong môi trường Python riêng khi ghép với registry gói. Dùng thêm tiến trình tách biệt khi cần chọn runtime khác nhau. Không đặt secret trong lệnh, tệp kết quả hay notebook.

`VerifiedTransport(bindings=..., lock=..., manifest_sha256=...)` nhận bốn gateway theo khóa C2, C3, C4 và AWQ. Lấy `BatchLock` qua `release_check.batch_lock`. Dùng `heldout_live.dispatch_once` để kiểm bốn khóa và hạn ngay trước khi đọc khóa DPAPI. Hàm transport kiểm mã app, runtime, gói, workspace và môi trường khi gửi yêu cầu. UUID đã gửi không được dùng lần hai, kể cả khi phiên xử lý bị gián đoạn.

Hãy chạy lại một bộ giả qua đúng tiến trình riêng trước khi mở bộ kín. Bước điều phối hiện vẫn cần chia lượt thuê Modal và xác thực chính sách thay phiên. Một lease tối đa 2.400 giây có thể không đủ riêng cho 112 yêu cầu AWQ. Nhật ký quan sát worker hiện cũng giới hạn 90 lượt gọi cho mỗi container. Giữ bộ kín niêm phong cho tới khi điều phối có thể vận hành trọn 352 yêu cầu và xác nhận đóng từng lượt thuê. Bộ kiểm này chưa cung cấp trình khởi chạy phân đoạn hoặc chứng cứ Modal thật.

Portal staging dùng 10 tài khoản giả với lưu trữ snapshot trong bộ nhớ và tệp SQLite tạm. Chín tài khoản thay phiên gửi, một tài khoản chứa các đoạn lịch sử thử. Ca cô lập truy cập danh sách và nội dung lịch sử qua cookie thật của từng tài khoản giả. Mã tài khoản trong transport lấy từ phiên đã giải quyết và dùng HMAC riêng cho tiến trình. Lịch sử ca thử bị dọn trước khi tái sử dụng tài khoản.

Kiểm thử cục bộ có thể dùng `VLA_STAGE_PACKAGE` và `VLA_STAGE_PACKAGE_SHA256` để thử Portal thật với model trả lời giả. Không ghi prompt, dữ liệu sinh viên, cookie hoặc lịch sử vào log. Chỉ các dự đoán mà trình chấm cần mới đi vào thư mục kết quả riêng của heldout_runner.
