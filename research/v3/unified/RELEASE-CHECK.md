# Nghiệm thu cấu hình phục vụ

`comparison release` chỉ tính trước các chỉ số trên hồ sơ tự khai. Báo cáo đó luôn ghi `scope=unverified_preview`, không cấp quyền phát hành. Không dùng mã thoát hoặc kết quả của phép tính trong bộ nhớ để chuyển lưu lượng.

## Kiểm trước khi mở đề

Đo P18 và C0–C4 theo [DEV-COLLECT](DEV-COLLECT.md), chấm bằng cùng giám khảo và kho nguồn rồi ghép bằng [DEV-ASSEMBLE](DEV-ASSEMBLE.md). Giữ bản gốc D80 để gửi yêu cầu và bản đính chính để chấm. Ở seed 3407, so sánh C3 với C2 và C4 với C3 theo các phép kiểm đã đăng ký. Khóa cấu hình phục vụ theo kết quả D80 trước khi dùng bộ kín.

Với C2, chạy [kiểm thời gian chờ](STAGE-RETENTION.md), khóa cấu hình, rồi [đo D80 bằng worker AWQ](SERVE-COLLECT.md). Thực hiện chấm độc lập cho từng giai đoạn có đầu ra. Gói BF16 dùng seed cố định và gói AWQ dùng thiết lập thật của web. Chênh lệch bao gồm cả tác động của cách sinh và môi trường. Không suy ra riêng tác động của 4 bit từ chênh lệch này.

| Trường trong `candidate.json` | Nơi lấy |
| --- | --- |
| home | Thư mục vietlaw-v3 bên ngoài Git |
| matrix, matrix_sha256 | Thư mục DEV-ASSEMBLE và SHA-256 của matrix.json |
| package, manifest_sha256 | Thư mục ứng dụng và SHA-256 manifest.json |
| lock, lock_sha256, requirements | Tệp khóa Linux, SHA-256 của khóa và tệp requirements đã chọn |
| retention, retention_sha256 | Báo cáo chọn thời gian giữ worker và SHA-256 |
| runtime_binding, runtime_sha256 | Tệp stage_binding và SHA-256 |
| collection, collection_sha256 | Thư mục đã ghép của serve_collect và SHA-256 collection.json |
| grades | Thư mục kết quả của judge, mỗi giai đoạn draft, repair hoặc final được chấm có thư mục riêng chứa grades.jsonl và summary.json |

Dùng đường dẫn tuyệt đối trong JSON, UTF-8, SHA-256 chữ thường. Mã băm đối chiếu phải lấy từ đầu ra đã khóa của từng bước. Các lệnh sau tạo tệp mới và không triển khai ứng dụng.

~~~powershell
& $api -B -m research.v3.unified.release_check prepare $candidate --sha256 $candidatePin --out $decision
~~~

Lệnh xác minh bảng điểm và sáu biên nhận P18, nguồn gốc từng nhánh, gói thật, vòng đời worker, cấu hình sinh và căn cứ, bộ giải của từng ca. Khi C3 hoặc C4 thắng, lệnh gắn với C2 sẽ dừng. Không hạ xuống C2 để vượt qua kiểm tra. Chuẩn bị [bản gộp](SERVE-MERGE.md), [AWQ](SERVE-AWQ.md), [kiểm kê](SERVE-INVENTORY.md), xác thực worker riêng cho adapter cùng phép thử khi tháo adapter. Hàm `serving_gate.compare_variants` kiểm cả adapter rời, bản gộp và bản AWQ, báo riêng khoản giảm precision từng cặp. Bộ thu và cấu hình tải ở phiên bản hiện tại chỉ xác minh được C2 AWQ trên Modal. Cần bổ sung worker tương ứng nếu một adapter thắng.

## Một lần đo trên bộ kín

Dùng [quy trình niêm phong](SEALED-EVALUATION.md). Trước khi mở khóa, xác minh đủ ngân sách và kiểm tra [lớp kết nối](HELDOUT-RUNNER.md) với dữ liệu giả trên đúng các tiến trình đã khóa. Trong tiến trình có quyền truy cập khóa, gọi `release_check.dispatch_once(config, selection_sha256, output=..., transport=..., read_key=...)`. config là nội dung candidate.json, selection_sha256 là mã băm in bởi prepare. read_key là hàm không tham số giải mã DPAPI vào bộ nhớ theo hướng dẫn niêm phong. Không đưa khóa vào tham số dòng lệnh, tệp điểm hoặc container.

Trình chạy yêu cầu 352 kết quả, gồm ba nhánh nghiên cứu và một cấu hình phục vụ trên 80 ca, cùng 32 ca an toàn trên cấu hình phục vụ. Giữ nguyên hai biên nhận consumed.json và heldout-dispatch.json kể cả khi có lỗi. Không dùng T80 để chọn lại ứng viên. Thực hiện [chấm hai tầng](HELDOUT-SCORES.md) và giữ mã băm của lượt chạy cùng của grading.json.

## Đối chiếu hồ sơ vận hành

Tạo tệp kiểm với các trường sau.

- `candidate` giữ nguyên đối tượng JSON ở bước prepare, `serving_comparison_sha256` lấy từ quyết định.
- `submission` và `submission_sha256` trỏ tới tệp ReleaseInput và mã băm. Dùng mã phục vụ cho runtime, mã matrix.json cho research.report_sha256 và mã quyết định cho quantization.report_sha256. Đặt quantized bằng true. Lấy D80 từ điểm AWQ, T80 và S32 từ phần serving.final và safety của heldout_scores.
- `heldout` gồm run, receipt_sha256, grading và grading_sha256 của [bộ chấm](HELDOUT-SCORES.md).
- `load` có sáu mục pairs-1 đến pairs-5 và load theo [STAGE-LOAD](STAGE-LOAD.md). Mỗi mục có folder, app_id cùng bốn mã băm portal, worker, reservation và teardown. Giữ nguyên thứ tự mẫu do stage_load xuất.
- `reports` ánh xạ từng tên retrieval, ttl, history_reconnect, browser_e2e, restore, regression_backend, regression_typecheck, regression_frontend và build tới tệp bằng chứng.

[Truy xuất](RELEASE-RETRIEVAL.md) dùng cùng gói. TTL lấy từ storage_drill chạy trên Volume mô phỏng với đúng webroot. Mỗi kiểm thử và bản dựng cần JSON ghi check, git_revision, manifest_sha256, exit_code, passed và log_sha256 của tệp .log cùng tên. Trình kiểm đọc lại mã băm log và mã thoát mà công cụ ghi nhận. Nguồn phát sinh biên nhận phải do người vận hành xác minh.

Trình duyệt, khôi phục kết nối và quay lui cần bản ghi đo thật với manifest_sha256, runtime_sha256 và acceptance_evidence. Dùng các trường chi tiết của release_operations.py. Không đổi nhãn một lượt mô phỏng sang lượt thật. Bản ghi quay lui phải cho biết số lần ghi đã xác nhận và đã phục hồi, số bị mất, kết quả Git, ba mã băm và thời gian từ lúc bắt đầu sự cố đến khi phục vụ lại.

~~~powershell
& $api -B -m research.v3.unified.release_check verify $check --sha256 $checkPin --out $technicalReport
~~~

Mã 2 báo thiếu hoặc sai hồ sơ. Mã 1 báo chưa đủ điều kiện public, kể cả khi technical_pass đúng và đang chờ xác nhận. Khi có xác nhận thực tế của Kiên theo mục 5.6, lưu biên nhận quyết định riêng với actor bằng kien, decision bằng approve_public, runtime_sha256 và technical_sha256 từ hồ sơ vừa kiểm. Cập nhật phần approval trong ReleaseInput và mã băm tệp có liên quan. Truyền thêm `--approval` và `--approval-sha256` lấy từ nguồn xác nhận độc lập. Mã băm phát hiện thay đổi nội dung, không xác thực danh tính người duyệt. Mã 0 của verify cho phép người vận hành xem xét mở đợt hai tài khoản. Lệnh không thay đổi web public. Theo dõi riêng [hai đợt](ROLLOUT-MONITOR.md).
