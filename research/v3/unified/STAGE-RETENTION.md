# Thử thời gian giữ worker L4

Mục 5.1 yêu cầu thử scale-down 10, 60 và 120 giây. Mỗi cấu hình dùng một app tạm riêng trong workspace vietlawassist-research, environment vla-v3-staging. Cả ba dùng worker Qwen AWQ trên L4 từ khóa staging. Chỉ thay thời gian scale-down. Cấu hình luôn giữ min_containers=0, max_containers=1.

Mỗi app nhận chín lượt tuần tự. Lượt đầu bắt đầu khi bộ đếm của Modal báo không có worker. Khoảng cách từ khi lượt trước kết thúc đến khi bắt đầu lượt sau lần lượt là 4, 16, 25, 55, 65, 95, 108 và 132 giây. Cùng bộ câu hỏi tổng hợp, thứ tự, prompt và giới hạn sinh 192 token cho cả ba phép đo. Độ trễ bắt đầu tại tiến trình gọi RPC và kết thúc khi nhận đủ luồng. Chỉ một lần kết thúc sạch với finish_reason=stop và nội dung có chữ được tính hoàn tất. Luồng kết thúc do giới hạn token, dở dang hoặc quá giờ vẫn có trong số liệu.

Công cụ đối chiếu UUID yêu cầu với nhật ký vLLM để xác định khởi động lạnh hoặc dùng lại tiến trình. Nó chỉ ghi các mốc thời gian, ID kỹ thuật, tham số và trạng thái kết thúc. Sau lượt cuối, nó chờ Modal tự thu hồi worker, đọc nhật ký đã ghi trên Volume rồi yêu cầu dừng app. Thời gian tồn tại từ khi hook worker vào tới khi vLLM dừng là đại lượng gần đúng để so sánh chi phí giữ GPU. Hóa đơn thực tế có thể gồm thời gian dựng, lưu trữ và truyền dữ liệu.

## Chạy khi workspace đã được cấp L4

Chuẩn bị gói, Volume và bộ khóa Linux bằng [quy trình staging](PRIVATE-STAGE.md). Ghi riêng mã SHA-256 của stage_observer.py đã duyệt. Chạy tuần tự từng mức và kiểm tra số dư nghiên cứu ngay trước mỗi lượt. Không dùng hạn mức public. Lệnh từ chối khi đã chạm ngưỡng dừng mở job hoặc thời hạn còn lại không đủ cho lịch đã định. Biên nhận nằm ở thư mục mới, gồm reservation.json, trial.json và teardown.json.

~~~powershell
$common = @('--package', $package, '--sha256', $manifestSha,
            '--lock', $lock, '--lock-sha256', $lockSha,
            '--linux-requirements', $linuxRequirements, '--observer-sha256', $observerSha)
& $modalPython -B -m research.v3.unified.stage_retention live @common --credits-left $creditsLeft --window 10 --out $job10
~~~

Dùng giá trị số dư mới và thư mục đầu ra riêng cho 60 giây và 120 giây. Mỗi lượt in mã SHA-256 của trial.json và teardown.json. Giữ các mã này tại sổ vận hành độc lập. Chỉ ghép lượt đã có biên nhận xác nhận dừng app.

~~~powershell
& $python -B -m research.v3.unified.stage_retention select --trial $job10 $trialSha10 $stopSha10 `
  --trial $job60 $trialSha60 $stopSha60 --trial $job120 $trialSha120 $stopSha120 `
  --out $recommendationPath
~~~

Báo cáo so sánh trung vị độ trễ, độ trễ lạnh cao nhất, số lượt lạnh và tái sử dụng cùng thời gian tồn tại worker. Chỉ xét cấu hình hoàn thành cả chín lượt, trung vị không quá 30 giây và lượt lạnh không quá 90 giây. Trong các cấu hình đạt, chọn tổng thời gian tồn tại worker thấp nhất, sau đó ưu tiên trung vị thấp hơn và mức scale-down ngắn hơn. Mã thoát 3 nghĩa là chưa có cấu hình phù hợp. Lưu SHA-256 của báo cáo cùng biên nhận. Dùng báo cáo đã khóa để chạy đủ 20 lượt lạnh, 20 lượt ấm và 5 × 10 tài khoản qua Portal theo [quy trình thử tải](STAGE-LOAD.md). Muốn áp dụng cho runtime có model hoặc adapter khác cần đo lại đúng cấu hình đó.

## Dùng cấu hình đã đo

Khi đăng ký worker AWQ cho ứng viên C2, gọi `stage_binding.register_verified_worker(app, modal, expires_at, path, runtime_sha256, **inputs)` với chính các tệp đã dùng cho `stage_binding.verify`. Hàm đối chiếu mô hình, image và mã nguồn cục bộ với hồ sơ đã khóa trước khi truyền mức 10, 60 hoặc 120 giây cho Modal. Nếu hàm báo sai khác, dừng đăng ký và đối chiếu lại bản dựng. Các lượt thử cũ gọi trực tiếp `modal_inference.register` vẫn mặc định 10 giây.

Hàm chỉ đăng ký lớp GPU riêng. Việc chuyển lưu lượng vẫn cần đủ bằng chứng nghiệm thu và xác nhận của Kiên.

## Xác nhận kết thúc trên Modal

Mỗi lượt thử giữ worker cần hơn 2.075 giây sau khi gắn app, gồm 60 giây dự phòng để dừng và kiểm tra nhà cung cấp. Các phần đo tải với cửa sổ 120 giây cần hơn 2.175 giây cho mỗi phần cặp và hơn 1.065 giây cho phần tải. Cả hai quy trình kiểm thời hạn một lần nữa trước khi gửi yêu cầu đầu tiên. Tổng thời hạn mỗi app tối đa 2.400 giây.

Sau khi ra lệnh dừng, `stage_close.py` đối chiếu ID và tên app với danh sách trong workspace nghiên cứu và môi trường staging. Cần thấy trạng thái stopped, 0 tác vụ và mốc dừng nằm trong thời hạn. Chi phí theo đồng hồ nhà cung cấp phải hữu hạn, không giảm so với khi mở và chưa chạm ngưỡng dừng mở job mới. Số liệu có thể cập nhật trễ. Đối chiếu thêm bảng chi phí trước khi mở lượt tiếp theo. Thiếu bất kỳ bằng chứng nào thì giữ hồ sơ để điều tra, không dùng làm căn cứ chọn.

Các phép thử CPU và lưu trữ có hướng dẫn [riêng](STAGE-CPU.md).
