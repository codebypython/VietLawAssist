# Thu từng cấu hình D80

Mỗi lần chạy dùng một tiến trình mới. C0 là Qwen gốc. C1 bổ sung RAG tự động. Oracle cung cấp đúng các đoạn nguồn theo danh mục đối chiếu, dùng riêng để phân tích truy xuất. C2–C4 gửi câu hỏi qua API nội bộ của gói đã kiểm rồi dùng cùng một cấu hình worker. C2 dùng base, C3 dùng SFT và C4 dùng RAFT-SFT.

## Chuẩn bị

Dùng Python 3.11 với môi trường backend, tokenizer đã khóa và các thư viện nêu trong [hướng dẫn worker](DEV-WORKER.md). Riêng lệnh live cần SDK Modal 1.7.0. Khóa SHA của gói, hai bản D80, inventory và [biên nhận đầu vào](DEV-INPUTS.md) trước khi đo. Đường dẫn home trỏ tới thư mục vietlaw-v3. Không đưa câu hỏi sinh viên vào tập phát triển.

~~~powershell
$common = @('--home', $coord, '--package', $package, '--manifest-sha256', $pin, '--seed', '3407')
$direct = @('--inputs', $inputs, '--inputs-sha256', $inputReceiptSha)
& $python -B -m research.v3.unified.dev_collect offline @common --arm C1 @direct --output "$exercise/C1"
& $python -B -m research.v3.unified.dev_collect offline @common --arm C2 --output "$exercise/C2"
~~~

Ở C0, C1 và Oracle, thêm các đối số direct. Ở C2–C4, backend tự đóng gói từng đề từ bản phát hành. Mọi lượt offline đều dùng cùng phản hồi giả lạc đề, không gọi GPU, không nạp adapter. Các tệp diễn tập ghi simulation=true và origin=offline. Công cụ ghép từ chối chúng. Điểm chấm, chi phí và độ trễ của mô hình chỉ đo từ các lượt thật.

## Thu trên L4 nghiên cứu

Kiểm tra trước khi chạy và sau mỗi lượt. Dùng đúng profile vietlawassist-research và môi trường vla-v3-research. Đọc số dư khả dụng thực tế của ví nghiên cứu. Tham số credits-left nhận giá trị đó bằng USD. Chi phí đã ghi nhận trong kỳ có thể cập nhật trễ và không biểu thị số dư. Không chạy đồng thời các lượt dùng chung ngân sách. Dừng mở lượt mới từ 16,808 USD. Giữ thời gian dự phòng khi gần hết hạn.

~~~powershell
$live = @('--inventory', $inventory, '--credits-left', $availableUsd, '--p18-results', $p18Results)
& $python -B -m research.v3.unified.dev_collect live @common @live --arm C0 @direct --output "$variants/C0"
~~~

C3 và C4 yêu cầu thêm --adapter-receipt và --adapter-pin từ [công cụ tiếp nhận checkpoint](DEV-ADAPTER.md). So sánh mã băm của gói V2, mã huấn luyện, tokenizer huấn luyện và seed của hai biên nhận trước khi ghép. Phép so sánh chính dùng seed 3407. Khi kiểm độ ổn định, tách từng seed 3408 và 3409 vào thư mục riêng.

Lệnh live kiểm dữ liệu P18 thật, nguồn gốc checkpoint nếu có, dung lượng ví và workspace. Trình chạy đăng ký ứng dụng riêng giữ kết nối và yêu cầu dừng trong khối finally. Worker kiểm một L4, cấu hình BF16, mã băm các tệp trọng số, tokenizer, adapter, cùng giới hạn thời gian. Mỗi lượt xác minh lại danh tính, seed, số lần gọi, mã yêu cầu và số token. Đọc close.json để kiểm tra xác nhận dừng và đối chiếu chi phí trên Modal. Nếu chưa nhận đủ biên nhận, tách riêng thư mục lỗi và kiểm trạng thái dịch vụ trước khi mở lượt mới.

## Đọc kết quả

- provenance.json lưu phiên bản Git, dữ liệu, mã thu, gói phục vụ và đầu vào dùng cho lượt đo.
- runtime.json và observations.jsonl khóa phạm vi so sánh. Dữ liệu thu lưu mã băm prompt, ngữ cảnh đã cắt và kết quả bộ giải. Các tệp dự đoán chứa lời giải cho bài phát triển và cần giữ riêng.
- draft, repair và final có tệp dự đoán độc lập khi phát sinh. Luôn có 80 bản cuối cho lượt thu hoàn tất, gồm cả phản hồi lỗi. Nếu mất biên nhận từ worker, quá trình dừng và không phát hành collection.json. Lỗi trả về từ web vẫn nằm trong kết quả. Các nhánh không có router để trống dạng dự đoán. Chỉ bản cuối nhận các trích dẫn đã liên kết của API. Giám khảo còn kiểm trích dẫn trong câu trả lời.
- Khi hoàn tất, lưu SHA của collection.json ở nơi độc lập. Kiểm lại tính toàn vẹn của tệp và nguồn xuất. Chấm riêng những giai đoạn đã phát sinh, dùng cùng bản chấm D80 và cùng giám khảo. [Ghép bộ đã chấm](DEV-ASSEMBLE.md) để đối chiếu P18 và C0–C4. Dữ liệu thu thô chưa xác nhận chất lượng và không mở quyền phát hành.
