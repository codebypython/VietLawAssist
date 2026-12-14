# Nhận adapter đã huấn luyện để đo D80

Trình nhập nhận một checkpoint V2 nằm trong hai ứng viên validation của lượt Kaggle tương ứng. C3 dùng SFT, C4 dùng RAFT-SFT, mỗi lượt dùng một GPU T4 và cùng gói train/validation đã ghép cặp. Nhánh D80 chính thức dùng seed 3407. Hai lần lặp dùng 3408 và 3409 với gói V2 tương ứng. V1 seed 23 phục vụ thí điểm huấn luyện.

## Kiểm tra và trích xuất

Từ thư mục gốc worktree, dùng Python 3.11 trong môi trường có safetensors đã chuẩn bị cho dự án. Giữ mã băm của gói train, biên nhận quota ban đầu, biên nhận lượt chạy và manifest của checkpoint. Lấy mã băm của biên nhận và manifest từ lần đọc lại đã xác minh trên Kaggle. Khi tải bản sao về máy, đối chiếu với các mã băm đó. Với lượt tiếp tục, lấy biên nhận của lượt đã hoàn tất và giữ mã băm quota từ lần đăng ký ban đầu.

~~~powershell
python -B -m research.v3.unified.dev_adapter --arm C3 --seed 3407 --run-id $runId --bundle $frozenV2 --bundle-sha256 $frozenSha --original-quota-sha256 $originalQuotaSha --run-receipt $kaggleRunReceipt --run-receipt-sha256 $runReceiptSha --checkpoint $checkpointDir --checkpoint-sha256 $checkpointSha --output $newAdapterDir
~~~

Dùng mã run chung đã truyền cho Kaggle trước khi runner gắn hậu tố C3 hoặc C4. Chạy lại lệnh với thông số của C4 và một thư mục mới. Khi biên nhận shortlist chứa checkpoint từ một lần chạy trước do resume, truyền thư mục checkpoint của lần chạy đó và biên nhận của lần chạy hoàn tất. Giữ nguyên gói dữ liệu, mã nguồn huấn luyện, đăng ký và seed cho hai nhánh của một phép so sánh.

Lệnh kiểm đủ số mẫu, nguồn xác minh và tỷ lệ spot-check của gói V2 bằng trình đọc hiện có. Sau đó lệnh xác định lại đăng ký, kiểm lịch bước và validation, trạng thái dừng, số tham số và telemetry GPU. Manifest ràng buộc từng tệp gốc của checkpoint theo byte. Safetensors cần đúng 392 tensor LoRA FP32, đúng kích thước từng lớp Qwen 7B và cấu hình rank 16 đã đăng ký. Bộ kiểm chỉ chấp nhận checkpoint có mặt trong hai ứng viên validation và thuộc đúng nhánh, seed, revision.

## Nạp trên worker

Thư mục xuất gồm adapter_model.safetensors, adapter_config.json và receipt.json. Lệnh in SHA-256 của receipt.json để lưu riêng. Trước khi chuyển adapter vào image, nhập lại receipt.json và SHA đó qua hàm verify_adapter_receipt với đúng arm và seed. Hàm kiểm lại hai tệp phục vụ và trả adapter_sha256 cùng adapter_config_sha256 cho worker. Worker kiểm lại các tệp bắt buộc và tình trạng adapter đã nạp. Dữ liệu huấn luyện, optimizer và lịch sử lượt chạy được giữ ở kho nghiên cứu riêng.

Tính xác thực của biên nhận dựa vào nguồn mã băm được kiểm chứng khi tải kết quả Kaggle. Các kiểm tra cục bộ xác minh tính nhất quán và toàn vẹn của gói. Chất lượng ứng viên được đo sau trên D80 theo barem đã khóa.
