# Nghiệp vụ tài khoản và lưu trữ · Bản ghép 18

**Phạm vi** · Thử trên máy với Chromium và cổng HTTPS tạm ngày 13/12/2026. Chưa chứng minh việc lưu 30 ngày trên Modal. [Tình trạng web công khai](PILOT-2026-12-13.md) được ghi riêng. Mọi tài khoản trong ảnh đều là dữ liệu minh họa.

## Giao diện

- [Tổng quan với cảnh báo kho hiện tại](screens/student-overview-p1-1366.png) · [Tổng quan dùng Volume trên máy](screens/student-overview-volume-1366.png) · [Giải đề ở chế độ tối](screens/student-solve-p1-1366.png).
- [Tổng quan Admin](screens/staff-p1-1366.png) · [Nghiên cứu và thực nghiệm](screens/staff-research-p1-1366.png) · [Admin trên màn hình nhỏ](screens/staff-p1-390.png).

Bảng màu dùng chung nền ngà và xanh lục của trang chủ, biến thể tối theo hệ điều hành. Trong Admin, các liên kết đưa tới danh sách tài khoản, công nghệ, thực nghiệm và phản hồi được chia sẻ. Trang chỉ dựng Markdown khi mở từng phản hồi. Máy chủ chịu trách nhiệm lọc dữ liệu theo quyền và sự đồng ý của sinh viên trước khi gửi cho trình duyệt.

## Kết quả quan sát

| Phép kiểm | Kết quả |
|---|---|
| Tài khoản | 10 tài khoản sinh viên và một Admin riêng hoạt động. Đăng ký sinh viên thứ 11 nhận 409. Sinh viên không vào được API quản trị, Admin không vào được API lịch sử riêng. |
| Chia sẻ | Cùng cuộc trò chuyện có hai lượt báo lỗi, chỉ một lượt bật đồng ý. Admin nhận đúng một báo cáo. Khi chưa mở báo cáo, số nội dung lời giải được dựng trong danh sách là 0. |
| Khóa, mở và xóa | Khóa tài khoản làm phiên cũ mất quyền. Mở khóa vẫn yêu cầu đăng nhập mới. Sau khi xóa bài và khởi động lại, cả bài lẫn phản hồi cùng mất. |
| Thời hạn | API thật trả `storage_backend=volume` với thời hạn dọn 30 ngày. Trang đăng nhập, đăng ký, Tổng quan và bài đã lưu không còn cảnh báo 7 ngày. Khi có giới hạn do ngừng truy cập, giới hạn này được ưu tiên. Với máy chủ cũ, giữ cảnh báo 7 ngày. |
| Ranh giới ngày thứ 30 | Dùng đồng hồ giả chỉ cho hàm dọn. Một giây trước hạn, bài đọc được. Đúng hạn, API trả 404, danh sách và báo cáo đều loại bài cũ. Mở lại kho mới giữ đúng bài còn hạn. Mốc dùng giờ Việt Nam. |
| Mất mô hình | Mười trình duyệt đồng thời, lệch lúc gửi 11 ms. Mỗi trình duyệt gửi một POST, nhận đủ luồng và thấy nhãn dự phòng. Trung vị hiển thị 1,225 giây, chậm nhất 1,577 giây. Khởi động lại với một đối tượng lưu trữ mới, cả 10 mở lại khớp hoàn toàn, năm màn hình di động và năm laptop. Đây là số liệu dự phòng cục bộ. |
| Tải trang | Lần đầu hai tệp chính có tổng 500.440 byte nội dung trước nén, 501.040 byte truyền trong Chromium. Khi tải lại, cả hai lấy từ bộ nhớ đệm với 0 byte truyền. Dữ liệu tài khoản, lịch sử và trang riêng có `no-store`. |
| Hồi quy | 73 ca Node, 31 ca pytest sản phẩm, TypeScript, dựng bản production. Axe kiểm 12 trạng thái. DOCX và PDF được thử với dữ liệu mở lại. |

## Tái lập

- Bản ghép `338e6b0c0c698189940222578bbfa49e2b173188` gồm máy chủ `021efa5ce392ecb5ea3e8f54f429c32f134a3994` và giao diện `ae8fa4c3bfe23ae6de88731d8f2893c2c33186ae`. Bổ sung riêng kiểm thử tại `656b96b18f422dd1312c897025afb9d8871a49c4`. SHA-256 tệp JS chính `545febe1ee1f7e83a4d34d6e10e265ab6c87d7858980078ab6f301e442387b65`.
- Chạy từ thư mục frontend của nhánh B có các kiểm thử trên. Biến môi trường VLA_TRIAL_ROOT trỏ đến bản ghép 18. DEV_VLA_DB trỏ tới bản sao kho dùng thử do A xác nhận. Kịch bản dùng dữ liệu giả, cổng loopback và đĩa tạm. Chỉ thao tác commit lên Modal được giả lập trong VolumeSnapshots. Ca mất mô hình dùng lỗi giả lập. Không cần tài khoản hay GPU thật.

```powershell
$trial = $env:VLA_TRIAL_ROOT
$env:PYTHONPATH = $trial
npm.cmd run typecheck
if ($LASTEXITCODE) { throw 'typecheck' }
npm.cmd run build
if ($LASTEXITCODE) { throw 'build' }
npm.cmd test
if ($LASTEXITCODE) { throw 'node' }
foreach ($case in 'portal_durable', 'portal_retention', 'portal_assets') {
  python -B -X utf8 "tests/$case.py" --engine-root $trial
  if ($LASTEXITCODE) { throw $case }
}
python -B -X utf8 tests/portal_cohort.py --engine-root $trial --corpus $env:DEV_VLA_DB --outage --volume
if ($LASTEXITCODE) { throw 'volume cohort' }
```

## Trước khi đổi kho công khai

Chỉ A vận hành chuyển kho. Cần xác minh danh tính quản trị riêng, hạn mức, sao lưu đối chiếu, chặn ghi và chờ các lượt đang xử lý. Đọc lại dữ liệu đã chuyển trên Volume, kiểm bằng bản chỉ đọc và chỉ cho phép một tiến trình ghi. Sau khi phát sinh dữ liệu mới, phương án quay lui cần giữ được các bản ghi này. Không phục hồi đè bằng ảnh chụp cũ. Thử nghiệm hiện tại chưa thay đổi quyền truy cập hay dữ liệu sinh viên trên web.
