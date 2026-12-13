# Nhận đủ câu trả lời và thống kê Admin · 13/12/2026

**Đạt kiểm thử giao diện trong môi trường riêng. Chưa đề nghị phát hành.** Trang công khai v14, kho phiên, dữ liệu luật, mô hình, bộ giải và cờ RAG giữ nguyên.

[Xem Giáo trình](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/product/textbook-298/review-f3731e8/Xem-Giao-Trinh.cmd) · [Xem Admin](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/product/textbook-298/review-f3731e8/Xem-Admin.cmd) · [Số đo từng trình duyệt](delivery.json) · [Thử nghiệm Qwen bật và tắt RAG](TRIAL.md)

Bản thử chạy trên máy của Kiên, tắt Qwen và dùng tài khoản tạm. Đóng cửa sổ để kết thúc phiên. Hai lối mở tạo phiên độc lập nên Admin bắt đầu với 0 lượt. Kho học liệu ở chế độ danh mục. Chỉ đọc PDF cá nhân trong trình duyệt. Hai lệnh mở thử đã qua kiểm tra với `--check`.

## Bản đang thử

* Giao diện `f3731e88755511909d38a635dbf6b2d512151610` và Portal `83678e8b6f2bc385a2443c8fe4f0f905b4dab1ab`. Hai phiên bản chạy cùng nhau bằng bản trích từ Git. Không nhập vào nhánh chính. SHA-256 JS chính `7dc25b446e927829a8ad833e30212f04304b74ca14e96c42004c6f50fa84b3db`, danh sách 150 tài nguyên `f56123ff03e17a2a4c35889dbd02e46bddc29e9d1005880e2486be4e2b798e57`. Trình mở đối chiếu thêm 144 tệp máy chủ và bốn tệp hỗ trợ.
* Dưới **Lượt hỏi**, Admin có thêm số lượt chỉ có căn cứ tham khảo. Máy chủ đếm nguồn cuối của lượt trợ lý còn lưu. Một lần chỉnh nháp và việc mở lại không tăng số đếm. Lỗi, cảnh báo và số phản hồi chia sẻ không dùng để suy ra chỉ số. Giá trị 0 hiện rõ. Khi thiếu trường hoặc số đếm ngoài phạm vi, giao diện ẩn dòng này. Phần còn lại của tổng lượt hỏi vẫn có thể gồm từ chối hoặc yêu cầu bổ sung dữ kiện.
* Kiểm trên cả Portal cũ và mới, hai tài khoản sinh viên thử tạo hai lượt chỉ có nguồn. Bản mới báo đúng 2 lượt sau tải lại. Admin không truy cập được lịch sử riêng. Đã thử 0, 1 và số đếm sai bằng dữ liệu mô phỏng. A kiểm riêng việc xóa bài và đếm lại.
* TypeScript, Vite, 103 kiểm thử Node và 43 pytest sản phẩm đạt. Một phần pytest gọi Node. Vite cảnh báo PDF.js tải riêng 501,34 kB trước nén. Một lần Windows ngắt kết nối với máy chủ giả lập khi thử HTTP 404. Đã bổ sung kiểm thứ tự đọc thân yêu cầu có giới hạn trước khi đóng kết nối. Bộ kiểm sản phẩm chạy lại đạt.

## Cách đo

Bộ kiểm `d043976ce017685ac00ec9775598e2c12454687c` dùng đồng hồ đơn điệu của từng trang từ lúc nhấn Gửi. Mốc đầu là lần thấy nội dung ở lượt mới. Mốc đủ là khung hình tiếp theo có nội dung khi đã hết chờ và quá trình tải bộ hiển thị đã hoàn tất. Kiểm riêng luồng có đúng một câu trả lời, một bản ghi kết quả và một dấu kết thúc. Kiểm thứ tự chữ và số trên màn hình, đối chiếu nội dung thô cùng thông tin nguồn và mã lượt trong lịch sử. Mốc đủ không đo thời gian đọc bài hay tốc độ truyền từng token. Chỉ có nguồn, cần bổ sung và chưa trả lời không đạt tiêu chí bài giải. Việc máy chủ báo nguồn là mô hình không tự xác nhận GPU đã chạy.

| Giao diện | Danh mục | Tình huống | Trung vị đầu (ms) | Trung vị đủ (ms) | Đủ chậm nhất (ms) | Chờ hàng đợi tối đa (ms) | Mở lại |
|---|---|---|---:|---:|---:|---:|---:|
| f3731e8 | Có | Sinh mô phỏng | 1.417,9 | 1.418,75 | 2.035,7 | 1.062 | 10/10 |
| f3731e8 | Có | Mất mô hình | 925,4 | 927 | 1.230 | 0 | 10/10 |
| 09cef82 | Tắt | Mất mô hình | 871,8 | 873,8 | 1.209,4 | 16 | 10/10 |
| 09cef82 | Tắt | Sinh mô phỏng | 1.540 | 1.541,7 | 2.146,7 | 1.203 | 10/10 |
| 09cef82 | Có | Sinh mô phỏng | 1.494,2 | 1.495,6 | 2.082 | 1.094 | 10/10 |
| 09cef82 | Có | Mất mô hình | 1.053,8 | 1.055,75 | 1.438,2 | 0 | 10/10 |

Mỗi dòng là một lượt chạy cục bộ riêng với 10 tài khoản, 5 khung laptop và 5 khung điện thoại. Mỗi tài khoản gửi một lần và có một lần gọi bộ sinh thử. Bộ sinh mô phỏng đợi 500 ms rồi thêm đoạn cuối riêng sau 100 ms. Khi mô phỏng mất mô hình, bài chia thừa kế do bộ giải dự phòng xử lý. Dùng HTTPS, kho phiên tạm và mô phỏng lưu Volume trên máy. Máy chủ khởi động lại trước khi đăng nhập và kiểm từng lịch sử. Tài khoản thứ 11 nhận HTTP 409. Không phát hiện lỗi mạng ngoài dự kiến ở các nhóm này. Bốn dòng cuối chạy với Portal f5e9bf1 và tài nguyên 09cef82 đã đối chiếu SHA. Hai dòng đầu là bản mới có thống kê Admin. Cỡ mẫu và thứ tự chạy không đủ để so tốc độ giữa các bản. Bật danh mục không cấp đoạn sách cho mô hình.

**Các ca bổ sung.** Trên bản mới, xác minh 250 đoạn, bảng, công thức, đoạn cuối và nháp. Trì hoãn dấu kết thúc không tạo mốc hoàn tất sớm. Khi mất dấu đó sau khi máy chủ ghi bài, giao diện phục hồi từ lịch sử và giữ đúng một POST. Kiểm riêng xuất Word và PDF khi chỉ trả nguồn, khung căn cứ, trang đăng nhập và trang chủ, 7 chương, phân quyền và khả năng truy cập. Trên bản 09cef82 đã chạy lại 11 ca nối lại, 5 ca lỗi tải giao diện Markdown và 8 dạng bài khi giả lập mất mô hình.

## Ba lời đáp Qwen đã lưu

[Biên bản A](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/engine/2026-12-13-v21/PAIR12-UI-REPLAY.json) có SHA-256 `b16cdde11aba8414d66fee861958482547e840bbb20706e75cc7ecf2fbafcfcf`. Đã đối chiếu với [hồ sơ cặp 12](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/engine/2026-12-13-v21/qwen-cap-12.json). Nội dung cuối sinh bằng Qwen trong lần chạy trước. A dựng lại luồng SSE trên máy riêng với giao diện 09cef82 và Portal 50fcd06. Cả 3/3 mẫu khớp SHA-256 ở nguồn, trên đường truyền, sau tải lại và sau đăng nhập lại khi khởi động lại máy chủ. Mỗi mẫu có một POST thành công, hiện đủ ký tự cuối khi cuộn. Kiểm 3 công thức KaTeX và 2 số thứ tự. Một yêu cầu phụ bị hủy, A tái hiện với GET. Mẫu thứ ba có mâu thuẫn pháp lý đã biết. Chưa đo suy luận trực tiếp bằng bản Admin mới.

## Giới hạn và quay lui

Thử nghiệm RAG riêng của A và C cho 64/64 lượt lưu khớp. Bật RAG làm số lượt chỉ có căn cứ tăng từ 2 lên 10 trên 32, lời cuối do Qwen soạn giảm từ 21 xuống 13. Không câu nào trong 14 câu lý thuyết vừa đúng kết luận vừa dẫn đúng cả hai hệ trang. P95 đến hết luồng khi bật là 38,13 giây. Chưa chứng minh thời gian tới lời giải đầu dưới 30 giây cho 10 lượt Qwen đồng thời. Chưa kiểm tra lưu thực 30 ngày hay 80 đề độc lập. Lỗi phân loại một cách hỏi tên mô hình vẫn còn. [Các giới hạn khôi phục](RECOVERY.md) vẫn áp dụng.

Để quay lui, đóng bản thử và dùng [bản 09cef82](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/product/textbook-298/review-09cef82/Xem-Giao-Trinh.cmd). Không sao chép kho thử vào môi trường công khai. Cờ RAG mặc định tắt. Chưa có thay đổi dữ liệu cần hoàn tác trên v14.
