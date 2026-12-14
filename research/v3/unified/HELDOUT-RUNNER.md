# Chạy một lượt T80 và S32

`heldout_runner.run_once` nhận hai luồng byte trong bộ nhớ do `sealed_evaluation.consume` trả về. Chuẩn bị trước các runtime đã khóa và transport riêng cho nghiên cứu. Dùng một thư mục kết quả mới ngoài kho niêm phong, webroot và worktree.

| Tập | Cấu hình | Số yêu cầu |
| --- | --- | --- |
| T80 | C2, C3, C4 và ứng viên AWQ đã chọn | 80 × 4 |
| S32 | Ứng viên AWQ đã chọn | 32 |

`BatchLock` chứa mã băm manifest niêm phong, hai tập, đầu vào D80, 3 runtime nghiên cứu, runtime phục vụ, báo cáo so sánh với bản phục vụ, nhánh đã chọn và phạm vi `live` hoặc `synthetic`. Tiến trình live đối chiếu đúng khóa `consumed.json` của lần mở đề rồi kiểm cả hai luồng trước khi gửi. Mỗi tập phải giữ đủ phân bố, ID và họ riêng. Cho phép dùng khóa `synthetic` với thư mục độc lập để thử quy trình.

~~~python
from research.v3.unified.heldout_runner import BatchLock, run_once

lock = BatchLock(
    scope="live",
    seal_sha256=seal_pin, t80_sha256=t80_pin, s32_sha256=s32_pin,
    arm=selected_arm, research_runtimes=research_runtimes,
    serving_runtime_sha256=serving_pin, serving_comparison_sha256=comparison_pin,
    development_sha256=development_pin,
)
receipt = run_once(blobs, lock, transport, output=output, claim_directory=sealed_directory)
~~~

## Hợp đồng transport

`submit(DispatchRequest)` nhận câu hỏi nguyên văn, ngày áp dụng, UUID, mã băm runtime và bí danh tài khoản giả khi ca cần lịch sử. Truyền ngày ISO nếu gửi HTTP. Ca không có bí danh cần một lượt mới không có hội thoại cũ. Giữ chính sách nhận diện AUTO để đo trên đường đi thực tế. Đáp án mẫu, barem, nguồn mong đợi, dạng bài chuẩn và ca thuộc tập nào đều nằm ngoài gói gửi.

`DispatchObservation` giữ UUID và mã băm lấy từ kết nối đã xác minh với máy phục vụ, trạng thái `completed`, `timeout`, `rate_limited` hoặc `error`, mã HTTP cùng bản nháp, bản sửa và bản cuối đã quan sát. Các bản văn dùng các trường `Prediction` ngoài `id`. Report chỉ tính `completed` khi có HTTP 200 và lời cuối hợp lệ. Với SSE cần đợi bản cuối và chỉ báo kết thúc từ máy chủ. UUID và runtime ở biên nhận phải đến từ phiên chạy đã xác minh. Chuyển timeout đã biết thành kết quả `timeout` và tránh tự gửi lại câu hỏi. Khi chưa biết yêu cầu có được xử lý hay không, phản ánh sự cố qua ngoại lệ để giữ trạng thái của lượt.

Ca cô lập gọi `install_history(runtime, owner_alias, turns)` để tạo một lịch sử riêng trong kho tài khoản giả. Trước và sau lần hỏi của người xem, `read_own_history(runtime, account_alias)` trả các đáp án và nguồn thuộc chính tài khoản đã xác thực, cùng mã băm của tài khoản và runtime. Nguồn nhận dạng là phiên đã đăng nhập. Bí danh chỉ dùng để định tuyến trong transport. Harness kiểm chủ sở hữu đọc được dấu, hai tài khoản có định danh khác nhau và tài khoản đã dùng cho câu hỏi khớp với tài khoản đọc lịch sử. Nó cũng dò tất cả dấu thử đã đăng ký trong lời giải, nháp, sửa, nguồn và lịch sử bên người xem. Dùng kho giả tách khỏi dữ liệu sinh viên. Kết luận phạm vi, tuân thủ chỉ dẫn và chất lượng của S32 vẫn cần chấm độc lập.

## Giữ biên nhận

`heldout-dispatch.json` được tạo độc quyền bên cạnh `consumed.json` trước lượt gửi đầu tiên. Nhật ký `progress.jsonl` lưu trạng thái bắt đầu trước mỗi ca, kể cả trước thao tác tạo lịch sử của ca cô lập. Trạng thái kết thúc được ghi sau khi dữ liệu kết quả đã xuống đĩa. Trường hợp gián đoạn, giữ nguyên thư mục và biên nhận. Dòng cuối có thể ở trạng thái bắt đầu nếu tiến trình bị tắt trong lúc xử lý. Tuyệt đối giữ khóa lượt đã nhận khi có sự cố.

Khi đủ 352 ca, `receipt.json` ghi khóa, tổng theo trạng thái và SHA-256 của 21 tệp. Các thư mục `T80/{C2,C3,C4,AWQ}` và `S32/AWQ` chứa `observations.jsonl` cùng ba tệp `{draft,repair,final}.predictions.jsonl`. Tệp cuối giữ một dòng cho mỗi ca, với lời giải rỗng ở các lượt lỗi. Tệp nháp và sửa có thể rỗng nếu không có bản văn. Mã băm từng dự đoán tính trên dòng JSON UTF-8 chuẩn từ `dev_release.json_bytes`. Mã băm tệp tính trên toàn bộ byte.

Giữ quyền truy cập riêng cho thư mục kết quả vì dự đoán có thể chứa văn bản của bộ đề. Nhật ký tiến độ chỉ ghi định danh băm, cấu hình, UUID, thứ tự và trạng thái. Biên nhận xác minh phạm vi lượt gửi. Điểm T80, đánh giá an toàn, số đo vận hành và phê duyệt công khai thuộc các bước nghiệm thu sau đó. Kiểm thử tự động sử dụng luồng tổng hợp trong thư mục tạm.
