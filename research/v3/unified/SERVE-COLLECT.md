# Đo C2 AWQ qua Portal trên D80

Lệnh thu gửi 80 đề phát triển đã khóa qua đúng Portal, bộ định tuyến AUTO, lớp đóng gói căn cứ, bộ giải, hậu kiểm và kênh RPC của web staging. Mỗi phần dùng 10 tài khoản giả mới, mỗi câu dùng một tài khoản. Cách này giữ giới hạn của Portal và tránh lẫn tác động của lịch sử với chất lượng lời giải. Chỉ năm trường điều phối của đề được đưa đến phiên staging. Đáp án chuẩn, barem và bộ đề niêm phong ở ngoài phiên.

## Diễn tập cục bộ

Dùng môi trường Python 3.11 của backend và các thư viện tokenizer đã khóa như hướng dẫn thu D80. Mỗi lần gọi dùng tiến trình riêng để nhập mã Portal từ gói đã đối chiếu.

~~~powershell
& $python -B -m research.v3.unified.serve_collect offline --home $coord --package $package --manifest-sha256 $packageSha --part 1 --out "$artifact/offline-1"
~~~

Biên nhận ghi `simulation=true`, runtime và worker để trống. Các dự đoán dùng phản hồi giả đi qua đúng giao thức truyền của Portal. Lệnh ghép từ chối mọi phần như vậy.

## Đo Modal L4

Chỉ chạy sau khi thu đủ P18 và đối soát dừng app, chọn mức giữ container và khóa danh tính AWQ bằng `stage_binding`. Dùng Modal SDK 1.7.0, profile `vietlawassist-research`, môi trường `vla-v3-staging`. Lấy số dư khả dụng và kiểm tra app trước từng phần. Chạy tuần tự để tôn trọng giới hạn 21,01 USD và ngừng mở lượt mới khi đã dùng 16,808 USD. Lệnh kiểm lại thu chi khi vào app và dành 60 giây để dừng. Mỗi phần yêu cầu dung lượng đủ cho 1.705–1.815 giây tùy mức giữ container.

~~~powershell
$locked = @('--home', $coord, '--package', $package, '--manifest-sha256', $packageSha,
  '--lock', $stageLock, '--lock-sha256', $stageLockSha, '--linux-requirements', $requirements,
  '--retention', $retention, '--retention-sha256', $retentionSha,
  '--runtime-binding', $binding, '--runtime-sha256', $runtimeSha, '--p18-results', $p18)
& $python -B -m research.v3.unified.serve_collect live @locked --credits-left $balance --part 1 --out "$artifact/part-1"
~~~

Lặp cho phần 2–8 với thư mục riêng, đọc lại số dư trước mỗi phần. Lưu SHA-256 của `shard.json` do lệnh in ra. Một app riêng cho mỗi phần, không endpoint công khai, không container giữ thường trực. Trình đọc nối mã RPC riêng cho từng lần soạn hoặc sửa với thời điểm hoạt động vLLM trong nhật ký worker. Chỉ gắn công việc vào revision AWQ khóa và ID task quan sát được. Một lời gọi thiếu dấu nhận của worker làm phần đo thiếu bằng chứng. Khi đo dở giữ nguyên đầu ra chẩn đoán, kiểm app đã dừng trước khi thử lại.

## Ghép và chuyển chấm D80

~~~powershell
$parts = @()
for ($i = 1; $i -le 8; $i++) { $parts += @('--shard', "$i", "$artifact/part-$i", $shardSha[$i]) }
& $python -B -m research.v3.unified.serve_collect assemble --home $coord --manifest-sha256 $packageSha --runtime-sha256 $runtimeSha --out "$artifact/collection" @parts
~~~

`collection.json` khóa danh tính AWQ, gói web, cả tám phần và sáu biên nhận P18. `observations.jsonl` giữ ID đề, họ, mã băm đề, ngữ cảnh sau cắt, kết quả bộ giải và lời giải từng giai đoạn. Mỗi lần gọi có mã băm prompt, cấu hình độ dài và nhiệt độ, loại kết thúc, thời điểm bắt đầu và kết thúc, ID task và vLLM. Công cụ giữ đủ 80 dòng cuối để các ca lỗi vẫn đi vào mẫu chấm. `draft.predictions.jsonl`, `repair.predictions.jsonl` và `final.predictions.jsonl` dùng hợp đồng của bộ chấm D80. Giữ dự đoán và biên nhận trong thư mục nghiên cứu.

`verify_collection(folder, collection_sha256, home=coord, runtime_sha256=runtime_sha, manifest_sha256=package_sha)` trả biên nhận đã kiểm và các dòng theo thứ tự D80. Trình ghép điểm sử dụng mã ở `files["final.predictions.jsonl"]` và revision ở `model_revision`. Tệp nguồn phải qua chấm độc lập trước khi đánh giá mức thay đổi chất lượng.

Phép so AWQ với bản BF16 kiểm tra chất lượng của toàn cấu hình phục vụ. Worker AWQ giữ cấu hình production với nhiệt độ theo dạng bài và seed để trống. Phép đo đối chứng BF16 dùng seed đã đăng ký. Các mức retention và bằng chứng chất lượng riêng không thay kết quả thử tải hoặc T80/S32.
