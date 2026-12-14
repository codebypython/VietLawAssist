# Diễn tập CPU và Volume riêng của gói 005

Hai phép kiểm này dùng workspace `vietlawassist-research`, environment `vla-v3-staging` và SDK Modal 1.7.0. Dùng thông tin xác thực của workspace nghiên cứu. Trước khi chạy, kiểm tra chi phí thực tế, quota và không mở thêm job khi đạt 16,808 USD. Cả hai dùng app RPC tạm thời với `min_containers=0`, không có URL web hay GPU. Chỉ chạy khi đã có gói 005, bản sao giả đã khôi phục cùng khóa Linux. Mỗi lệnh yêu cầu thư mục kết quả mới.

~~~powershell
$out = "$HOME/.codex/vietlaw-v3/unified"
$env:MODAL_CONFIG_PATH = "$HOME/.modal-vla-v3-research.toml"
$env:MODAL_PROFILE = 'vietlawassist-research'
$env:MODAL_ENVIRONMENT = 'vla-v3-staging'
$mp = "$out/venv-p18/Scripts/python.exe"
& $mp -B -m research.v3.unified.stage_volume --home $out --output "$out/trial-volume-next"
& $mp -B -m research.v3.unified.stage_cpu --home $out --output "$out/trial-portal-next"
~~~

## Đối chiếu kho

Nguồn Windows là `restore-cloud-005/restore-001/latest-synthetic-snapshots.zip`, đã giải mã từ bản tải về. Khi Python ghi ZIP, mỗi mục ghi một byte `create_system` biểu diễn nền tảng tạo tệp. Với bản thử này, Windows ghi 0 và Linux ghi 3. Lần đầu, 3 trong 6.440 byte khác nhau và trình kiểm đã từ chối. So sánh riêng từng mục cho thấy cả ba mục có nội dung giống nhau. Lần kế tiếp tạo sẵn ZIP theo định dạng Linux, kiểm riêng hai mã băm trước khi tải lên, so SHA-256 đúng từng byte khi ghi, mở lại và xuất.

| Tệp hoặc thao tác | SHA-256 |
|---|---|
| Nguồn Windows đã giải mã | 3a76c0dc02ba4bc1c3b342335984e0722c459ce33c19984b05836a9f50aa7d8f |
| Bản Linux cục bộ, ghi Volume và đọc từ container khác | 86342dbf5c0e4dd79853dc8aed944a745bc0d92b0b84358c8d7523e8af4c61c8 |
| Biên nhận volume-002/outcome.json | 6a4d1d27529a1a9f4096baa1f18a47de306e06e3b03ae9dfc446b91aaf6ac0f1 |

Hai container CPU dùng đúng `volume_snapshots.py` và `pilot_accounts.py` của gói V3. Tiến trình đầu gọi restore và commit vào thư mục thử mới, tiến trình sau nạp lại Volume và xuất bản sao. Kiểm hai task khác nhau và ứng dụng đã dừng.

## Đối chiếu cổng web

Ảnh Linux khớp khóa của [staging](PRIVATE-STAGE.md). Bộ kiểm khởi động Portal, đăng ký 10 tài khoản giả, kiểm tra cùng UUID trên các tài khoản khác nhau, từ chối yêu cầu xung đột và khôi phục lịch sử sau khi khởi động lại Portal. Chạy 5 đợt × 10 lời chào với kho tạm của container. Không có RPC mô hình. Biên nhận `portal-001/outcome.json` có SHA-256 `a05b7e69c27e3b8e06a71db37a8f1a610e32de6c75e95abe640aa050ccba8abb`. 50/50 yêu cầu hoàn tất. Cần đo [tải giải đề trên L4](STAGE-LOAD.md) riêng.

Các phép kiểm độc lập này chưa đo thời gian quay lui public. Xem [quy trình bảo toàn bài đã lưu](ROLLBACK.md) và biên nhận ngoài Git trong `unified/rollback-006`.
