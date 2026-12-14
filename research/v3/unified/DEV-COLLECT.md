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

Lệnh live kiểm dữ liệu P18 thật, nguồn gốc checkpoint nếu có, dung lượng ví và workspace. Trình chạy đăng ký ứng dụng riêng giữ kết nối và yêu cầu dừng trong khối finally. Worker kiểm một L4, cấu hình BF16, mã băm các tệp trọng số, tokenizer, adapter, cùng giới hạn thời gian. Mỗi lượt xác minh lại danh tính, seed, số lần gọi, mã yêu cầu và số token. Mỗi nhánh BF16 có tối đa 7.200 giây, gồm thời gian dựng ảnh và 60 giây dự phòng đóng ứng dụng. Công cụ giới hạn thời gian theo số dư đã kiểm, sau khi dành 0,25 USD cho chi phí khác và tính 1,10 USD mỗi giờ. Công cụ từ chối khi còn ứng dụng nghiên cứu chưa dừng. Mỗi ca đã kiểm được ghi ngay vào tệp dự đoán và quan sát. Lượt gián đoạn không có collection.json và không được ghép với lượt khác.

Đọc close.json để kiểm tra cùng ID ứng dụng, cùng tên riêng của lượt, trạng thái stopped, 0 tác vụ và mức chi phí ở thời điểm đóng. Nếu không xác minh được việc dừng hoặc số tiền đã giảm so với lúc mở, cần đối chiếu trực tiếp tài khoản trước lần tiếp theo. Nếu chưa nhận đủ biên nhận, tách riêng thư mục lỗi và kiểm trạng thái dịch vụ trước khi mở lượt mới.


### Đo P18 trước các nhánh C0–C4

Dùng môi trường Python 3.11 đã khóa SDK Modal 1.7.0 và thư viện v18. Trong Terminal cùng worktree, trỏ MODAL_CONFIG_PATH đến tệp cấu hình riêng đã thiết lập cho workspace nghiên cứu. Lấy số dư khả dụng mới nhất trước mỗi lượt.

~~~powershell
$env:MODAL_PROFILE = 'vietlawassist-research'
$env:MODAL_ENVIRONMENT = 'vla-v3-research'
& $modalPython -B -m research.v3.unified.modal_p18 --home $coord --credits-left $availableUsd --out $p18Run
~~~

Mỗi lượt tạo app RPC riêng. Lệnh xác minh workspace theo thông tin từ Modal và đối chiếu tệp thực thi P18 với Git. Tên app và nhãn sở hữu của lượt chạy nằm trong reservation.json. Nếu deploy báo lỗi hoặc mất phản hồi, trình chạy vẫn đối chiếu danh sách app trong vla-v3-research. Lệnh chỉ dừng ID ứng dụng trùng tên và nhãn của lượt đo. Trạng thái dừng đạt khi Modal báo app đã dừng và số tác vụ bằng 0. Trình chạy đọc lại mức sử dụng và ghi close.json kể cả khi deploy thất bại. Chi phí cuối kỳ có thể cập nhật trễ. Khi cần kiểm lại, đối chiếu tên, nhãn, ID và biên nhận trong workspace nghiên cứu trước khi mở lượt mới. Khi gặp payment_method_required, Modal yêu cầu hoàn tất thiết lập thanh toán tại workspace đó.

Hạn tối đa mỗi lượt gồm thời gian tạo app, khởi động và đo là 2.400 giây. Trình chạy dành 60 giây trong hạn để dừng app và đọc chi phí. Nếu chỉ còn ít thời gian hơn ngưỡng cho một yêu cầu thì dừng gửi đề mới. Giữ thư mục của lượt thiếu ca để xem số liệu đã ghi. Chỉ dùng results từ lượt đủ 80 đề hợp lệ có quan sát RPC mô hình thật cho bước ghép.

Đặt `$p18Results = Join-Path $p18Run 'results'` sau khi lệnh đo thoát thành công. Giữ `reservation.json`, `binding.json` và `close.json` gốc ở thư mục cha. Trước khi yêu cầu tài nguyên GPU, `dev_collect` đối chiếu danh tính app, worker, thời hạn, mức sử dụng và xác nhận dừng. Công cụ kiểm lại cả 80 lượt đã hoàn tất và lưu bài, mọi lượt gọi mô hình đã kết thúc và dự đoán khớp quan sát SSE. Mỗi nhánh ghi sáu mã băm của dữ liệu và biên nhận P18 vào `provenance.json`. Dùng cùng thư mục P18 cho C0–C4.

## Đọc kết quả

- provenance.json lưu phiên bản Git, dữ liệu, mã thu, gói phục vụ và đầu vào dùng cho lượt đo.
- runtime.json và observations.jsonl khóa phạm vi so sánh. Dữ liệu thu lưu mã băm prompt, ngữ cảnh đã cắt và kết quả bộ giải. Các tệp dự đoán chứa lời giải cho bài phát triển và cần giữ riêng.
- draft, repair và final có tệp dự đoán độc lập khi phát sinh. Luôn có 80 bản cuối cho lượt thu hoàn tất, gồm cả phản hồi lỗi. Nếu mất biên nhận từ worker, quá trình dừng và không phát hành collection.json. Lỗi trả về từ web vẫn nằm trong kết quả. Các nhánh không có router để trống dạng dự đoán. Chỉ bản cuối nhận các trích dẫn đã liên kết của API. Giám khảo còn kiểm trích dẫn trong câu trả lời.
- Khi hoàn tất, lưu SHA của collection.json ở nơi độc lập. Kiểm lại tính toàn vẹn của tệp và nguồn xuất. Chấm riêng những giai đoạn đã phát sinh, dùng cùng bản chấm D80 và cùng giám khảo. [Ghép bộ đã chấm](DEV-ASSEMBLE.md) để đối chiếu P18 và C0–C4. Dữ liệu thu thô chưa xác nhận chất lượng và không mở quyền phát hành.
