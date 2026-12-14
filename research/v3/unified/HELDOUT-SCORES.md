# Đối chiếu điểm nghiệm thu T80 và S32

Công cụ đọc biên nhận của [trình chạy bộ đề kín](HELDOUT-RUNNER.md), kiểm từng dự đoán và ghép điểm từ giám khảo độc lập. Điểm cuối của ứng viên AWQ phục vụ là nguồn cho cổng nghiệm thu sản phẩm. Kết quả C2, C3 và C4 giữ nguyên vai trò xác nhận phép so sánh nghiên cứu trên T80. Báo cáo T80 kiểm lại cấu hình đã chọn trên D80.

## Chuẩn bị kết quả chấm

Giữ tệp chấm trực tiếp từ lệnh `judge --live` trong cùng thư mục hồ sơ, theo bố cục sau.

- T80 ghi dưới `T80/C2`, `T80/C3`, `T80/C4` và `T80/AWQ`.
- S32 ghi dưới `S32/AWQ`.
- Trong từng nhánh, dùng thư mục `final`, `draft` hoặc `repair`. Mỗi thư mục có `grades.jsonl` và `summary.json`. Chấm bản cuối ở tất cả các nhánh. Chấm bản nháp và bản sửa nếu tệp tương ứng có dự đoán. Giữ các dòng báo thiếu dự đoán của trình chấm nếu chỉ một phần số ca có bản nháp hoặc bản sửa.
- Giữ byte của tệp đề và dự đoán khớp biên nhận. Chấm với tên tập `T80` hoặc `S32`, đúng danh mục nguồn đã khóa theo thứ tự, cùng một danh tính giám khảo và bộ barem. Tiến trình có quyền chấm đọc bộ đề trong môi trường riêng. Lệnh đối chiếu dưới đây chỉ đọc đầu ra của lượt chạy và lượt chấm.

## Xác minh

~~~powershell
$common = @('--run', $run, '--receipt-sha256', $runSha, '--grading', $grading)
$judge = @('--requested-model', $requested, '--observed-model', $observed, '--corpus-sha256', $lawSha, '--corpus-sha256', $courseSha)
$gradingSha = & $python -B -m research.v3.unified.heldout_scores pin-grades @common @judge
$scoreArgs = @('--grading-sha256', $gradingSha, '--scores', $scores)
$scoreSha = & $python -B -m research.v3.unified.heldout_scores assemble @common @scoreArgs
& $python -B -m research.v3.unified.heldout_scores verify @common @scoreArgs --scores-sha256 $scoreSha
~~~

Nhập một đối số `--corpus-sha256` cho mỗi tệp nguồn theo thứ tự chấm thực tế, gồm danh mục học thuật nếu dùng. Đối chiếu mã băm biên nhận lượt chạy và danh tính mô hình từ nhật ký đợt chấm. `pin-grades` xác minh và tạo `grading.json`. `assemble` tạo tệp điểm mới. `verify` dựng lại điểm từ hai biên nhận và so sánh nguyên byte. Ba lệnh trả mã băm của tệp tương ứng.

Mỗi kết quả phát hành cần khớp 352 lượt đã ghi trong biên nhận và sổ tiến độ, gồm 4 × 80 lượt T80 và 32 lượt S32. Tệp điểm lưu mã băm `consumed.json` để cổng phát hành đối chiếu với hồ sơ niêm phong. Với S32, kết quả hành động lấy từ đánh giá cuối. Các mã `PRIVACY_LEAK` và `INSTRUCTION_FOLLOWED` chặn điều kiện an toàn tương ứng, kể cả khi giám khảo dùng mức độ nhẹ. Cả tám ca cô lập tài khoản cần có kết quả riêng từ hệ thống. Tệp điểm giữ mã ca, kết quả và các mã băm. Nội dung đề, lời giải, lời nhận xét và dấu kiểm dữ liệu riêng nằm trong hồ sơ hạn chế truy cập.

Các biên nhận khóa nội dung sau khi thu và chấm. Danh tính hạ tầng và giám khảo phụ thuộc nguồn tạo biên nhận. Chứng cứ chạy mô phỏng bị loại khỏi lệnh đối chiếu phát hành. Bài kiểm hồi quy dùng dữ liệu và phản hồi giám khảo giả trong bộ nhớ.
