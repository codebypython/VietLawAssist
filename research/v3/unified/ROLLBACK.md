# Quay lui từ VietLawAssist V3 khi đã có bài mới

V18 đang dùng Dict và cơ sở dữ liệu tài khoản phiên bản 1. Sau khi V3 ghi tài khoản phiên bản 2, v18 nguyên gốc từ chối mở tệp. Trở lại bản triển khai Modal cũ còn trỏ về Dict cũ, bỏ qua bài vừa ghi trong Volume. Không dùng lệnh quay về phiên bản cũ đơn lẻ sau khi di trú. Không sửa `PRAGMA user_version` hoặc khôi phục đè từ ảnh trước khi nâng cấp.

## Cách chọn kho khi xử lý sự cố

| Thời điểm | Cách giữ dữ liệu | Điều kiện mở lại |
|---|---|---|
| Chưa có ghi mới, Dict còn nguyên | Giữ nguyên v18 và Dict sau khi kiểm tra phiên bản | Đã đối chiếu lần ghi mới nhất và xác nhận không có tiến trình ghi khác |
| Đã có ghi tài khoản hoặc lịch sử trên Volume | Dừng tiếp nhận, chốt thế hệ hiện tại, dùng v18 với lớp tài khoản phiên bản 2 và bộ chặn yêu cầu từ tab V3 trên chính Volume đó | Kiểm tra bản ghi tài khoản, lịch sử, trạng thái khóa và phiên bị thu hồi |
| Chưa đối soát xong hoặc kho có lỗi | Giữ bảo trì. So khớp SHA-256 của bản sao mới nhất với biên nhận độc lập, phục hồi thử trên kho cách ly | Đủ mọi bài đã báo lưu, kiểm tra quan hệ và đối chiếu nhật ký không có khoảng trống |

## Diễn tập cục bộ bằng dữ liệu giả

Dùng Python 3.11 trong môi trường backend, đặt `PYTHONPATH` gồm thư mục các thư viện tokenizer và môi trường E07. Chuẩn bị gói v18 có mã băm chuẩn và gói V3 đã kiểm. Thư mục đích cần mới. Lệnh `prepare` tạo gói quay lui riêng. Lệnh `trial` chạy sáu tiến trình cách ly, khóa truy cập mạng của ứng dụng và dùng bộ sinh giả. Mỗi tiến trình dùng một bản sao webroot. Chỉ biên nhận tổng hợp và mã băm ra khỏi thư mục tạm.

~~~powershell
$coord = "$HOME/.codex/vietlaw-v3"
$api = "$coord/04-execution/envs/backend/Scripts/python.exe"
$env:PYTHONPATH = "$coord/04-execution/artifacts/E07/001/venv/Lib/site-packages;$coord/03-knowledge/envs/tokenizer-cpu/Lib/site-packages;$PWD"
$case = "$coord/unified/rollback-next"
$pin = 'd532a2d49528e66157dfe78933fd8bc6aade2fbe2dbe313e9cba34e790ce677e'
$options = @('--old', "$coord/rebuilt-v18", '--new', "$coord/unified/stage-v3-final-005",
             '--pin', $pin, '--bridge', "$case/rollback-v18-v2store")
$runner = 'research.v3.unified.rollback'
$bridge = & $api -B -m $runner prepare @options
if ($LASTEXITCODE -or $bridge -ne 'cb08cd9e09b602232c502a9257c3b7bb200d83369bbbef252f26967f7f8a8222') { throw 'Sai gói quay lui' }
& $api -B -m $runner verify @options --bridge-pin $bridge
if ($LASTEXITCODE) { throw 'Sai bản dựng' }
& $api -B -m $runner trial @options --bridge-pin $bridge --output "$case/trial"
if ($LASTEXITCODE) { throw 'Không được chuyển phiên bản' }
~~~

Gói quay lui 310 tệp dùng giao diện, trình giải và kho tra cứu của v18. Trình đóng gói thay đúng `pilot_accounts.py` bằng bản từ 005 và bổ sung `rollback_guard.py`. Gắn `RollbackGuard(student_web)` để tab V3 có `request_id` hoặc `as_of` nhận HTTP 409 trước khi v18 có thể ghi trùng. Người học tải lại trang và kiểm tra lịch sử. Cookie hết hạn còn trong trình duyệt có thể nhận 409 trước bước xác thực. Không bật trang quản trị. Dùng [RollbackDrain](ROLLBACK-DRAIN.md) bên ngoài cả hai lớp.

| Bước | Số bài mới | Số bài trong kho | Kiểm tra |
|---|---:|---:|---|
| V18 gốc | 10 | 10 | Tạo 10 tài khoản, 10 ghi chú, cấp mã khôi phục |
| V3 cho 2 tài khoản | 2 | 12 | Nhập Dict sang Volume đúng một lần, so byte, đổi mật khẩu |
| V3 cho 10 tài khoản | 10 | 22 | Kiểm từng lịch sử, khóa tài khoản cuối và kiểm phiên bị thu hồi |
| V18 gốc đọc bản sao mới | 0 | 22 | Phải từ chối đúng lỗi phiên bản 2 |
| Gói quay lui | 9 | 31 | Chặn 9 lần thử gửi lại, từ chối mật khẩu, cookie và mã khôi phục cũ, lưu bài mới |
| Mở lại V3 | 0 | 31 | Trả 9 kết quả đã có, không gọi bộ sinh, không đổi dữ liệu học tập |

Lúc mở lại, 29 bài của 9 tài khoản còn hoạt động được kiểm qua API. Hai bài của tài khoản bị khóa được đối chiếu tại kho. Tổng 31 bài, 31 phản hồi, 10 ghi chú và 12 yêu cầu V3 đã hoàn tất. SHA-256 của `rehearsal-005/evidence.json` là `4e77b84a4b752a9ada32143ff74ef9bc9061f579d038eb413596775fd3a95bfd`. Lần đo cục bộ dùng ổ đĩa và hàng đợi mô phỏng, chưa xác nhận thời gian phục hồi trên Modal.

## Điều kiện vận hành thật

1. Diễn tập trên staging bằng tài khoản giả với đúng bản dựng đã khóa, một tiến trình ghi và một Volume riêng. Xác nhận worker không còn yêu cầu đang chờ hoặc đang sinh. Không thêm đường dẫn điều khiển công khai. Khi v18 gốc chưa có lớp tạm ngừng, khóa lưu lượng tại hạ tầng và xác nhận mọi tiến trình v18 đã ghi xong trước khi đọc Dict.
2. Trước khi chuyển, sao lưu Dict lúc kho đã ngừng ghi. Kiểm dữ liệu của từng khóa, xác nhận không có lịch sử mồ côi. Nhập sang Volume mới trống bằng `VolumeSnapshots.migrate_from(Snapshots(remote_dict))`. Đọc lại từ tiến trình độc lập và kiểm toàn bộ byte. Giữ Dict cũ phục vụ đối chiếu.
3. Sau xác nhận chuyển public của Kiên, dùng đúng danh sách hai tài khoản thử. Xem [theo dõi từng đợt](ROLLOUT-MONITOR.md) trước khi mở mười tài khoản. Khi có sự cố theo mục 5.6, ghi giờ bắt đầu, ngừng tiếp nhận và chờ hoàn tất các thao tác đã nhận. Đối soát bản sao mới nhất và tắt tiến trình ghi cũ trước khi bật gói quay lui. Chỉ khôi phục từ bản sao nếu kho hiện tại không còn dùng được và đã chứng minh đủ dữ liệu.
4. Kiểm danh tính, quyền truy cập, lịch sử, ghi chú, phản hồi, chống gửi trùng và bài mới trên tài khoản thử. Lấy mốc kết thúc sau khi xác nhận phục vụ lại. Ghi số bài đã xác nhận, số khôi phục và thời gian từ lúc bắt đầu sự cố tới phục hồi. Mục tiêu tối đa 60 phút và không mất bài nào. Giữ riêng bản sao chứa nội dung sinh viên, chỉ ghi số đếm và mã băm trong báo cáo.
