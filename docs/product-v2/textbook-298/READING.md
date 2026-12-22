# Giáo trình và nguồn trong Admin · Kiểm thử cục bộ ngày 13/12/2026

**Có thể xem thử trên máy Kiên. Giữ web v14 hiện hành, tắt RAG giáo trình trên production.** [Mở bản thử 4088cb0](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/product/textbook-298/review-4088cb0/Xem-Giao-Trinh.cmd) · [Học liệu](screens/reader-laptop.png) · [Điện thoại](screens/reader-mobile.png) · [Admin thử](screens/reader-admin.png)

Bản xem thử tạo tài khoản và hồ sơ Chrome tạm trên máy. Đóng cửa sổ kết thúc phiên và xóa dữ liệu thử. Qwen tắt. Có thể tìm trong học liệu, ghi chú, mở PDF cá nhân và chuyển câu hỏi theo mục sang nháp. Không gửi PDF tới máy chủ. Học liệu do dự án soạn gồm lời mở đầu và 184 mục thuộc 7 chương. Admin chỉ xem nội dung bài đã được chia sẻ.

## Các lỗi đã tái hiện và kiểm tra lại

| Thao tác | Trước sửa | Sau sửa |
|---|---|---|
| Viết ghi chú khi mạng chậm | Tìm “pháp luật” rồi gõ ở 1.1.1.3, khi máy chủ trả kết quả bị chuyển sang 2.3.2 | Giữ nguyên mục, con trỏ, ghi chú và trang mục lục kể cả sau sắp xếp. Mở lại đúng ghi chú. |
| Xóa để viết lại ghi chú duy nhất của mục đã lưu | Nhảy sang mục khác giữa lúc gõ | Giữ mục trong lúc chỉnh sửa, bỏ khỏi danh sách khi rời ô trống nếu chưa đánh dấu. Thử 11 dấu trang trên điện thoại. |
| Theo trích dẫn tới mục 2.4.1.2 | PDF đổi từ trang 75 về trang 74 | Cùng trang PDF 75, trang in 74 và cùng tọa độ tô sáng từ khung căn cứ, liên kết trong mục và nút chuyển chế độ. Dùng phản hồi mô phỏng với vị trí khớp trong PDF cá nhân thật. |
| Từ trang 298 về mục của chương 5 | Liên kết ghi 195–196 nhưng mở trang 298 | Mở trang 195, ghi chú gắn đúng vị trí. Trang 298 vẫn xem được trong trình đọc. |
| Mở PDF bên cạnh đáp án, mở lại qua học liệu và đổi chế độ | Đọc trọn tệp 32.555.958 byte và khởi tạo trình xử lý 3 lần | Đọc trọn tệp một lần và khởi tạo trình xử lý một lần cho cả chuỗi. Nút Đóng tệp giải phóng trình xử lý. Chỉ có 3 yêu cầu GET tài nguyên giao diện trong bước đọc thử. |
| Đối chiếu Admin | Ô 0 mục ở kho cơ sở cạnh 1.348 đoạn của bản 2023. Nhãn “Đang chạy” vẫn hiện khi mô hình nghỉ. | Tách hai kho, ghi rõ khi chỉ tra cứu. Phân biệt công nghệ đã tích hợp với tình trạng phục vụ. Kiểm tra báo cáo mô phỏng đúng mã băm, sai mã băm, thiếu số liệu và không chia sẻ bài. |

## Kiểm tra sản phẩm

- Máy chủ A `f5e9bf15da6fe021a0efec391c30dad34323f340`. Giao diện B `4088cb09a5709b55e6165be4bc7e56cfd25ebe7e` trên nhánh `codex/vl-product-v2`. Bản `4aa6578aa666a71ac01e4d1f0bea920b63a493d4` chứa sửa điều hướng. Chỉ ghép tài nguyên giao diện đã dựng với máy chủ ghim riêng. Bản ghép cũ `12d7f5a` giữ nguyên.
- TypeScript, dựng Vite, 99 kiểm thử Node và 35 pytest sản phẩm đạt. Một số kiểm thử Node được gọi lại trong pytest. Lệnh kiểm tra trình mở thử xác minh 150 tệp giao diện và 4 tệp hỗ trợ. PDF.js tải khi cần, Vite báo kích thước 501,34 kB trước nén và 150,11 kB gzip.
- Trang chủ trước đăng nhập, đăng ký, Tổng quan, mở lại, đăng xuất và 8 đề mẫu đạt. Kiểm tra lời giải 250 đoạn, nguồn hai chiều, sao chép, Word và PDF. Khi máy chủ chỉ trả căn cứ, giao diện nêu rõ chưa có kết luận. Bài được phục hồi với một lần gửi và giữ bản nháp mới.
- 13 lượt kiểm tra axe đạt, gồm học liệu thật, dữ liệu mô phỏng, màn hình nhỏ, Admin và phản hồi có nguồn. Tám ca khôi phục chỉ gửi câu hỏi một lần mỗi ca. HTTP 502, 504 và 503 ở các phép mô phỏng lỗi là có chủ đích.
- Khi giả lập CPU chậm 4 lần với 10 lượt trong lịch sử, thời gian từ sự kiện gõ tới khung hình tiếp theo ở phân vị 95 là 23 ms trên laptop và 20,7 ms trên điện thoại.

### Thử tải với 10 tài khoản

Máy chủ HTTPS cục bộ, 5 cửa sổ laptop và 5 cửa sổ điện thoại mô phỏng. Thử mỗi trạng thái một vòng với cùng loại bài thừa kế, số tiền khác nhau. Mô phỏng mất mô hình, dùng bộ giải tất định. Thời gian tính tới khi bảng hiện trên giao diện. Có đủ 10 luồng kết thúc và mỗi tài khoản chỉ gửi một lần. Tài khoản thứ 11 nhận HTTP 409. Admin thấy 10 tài khoản và không thấy nội dung chưa chia sẻ.

| Danh mục 2023 | Đúng bảng | Mở lại sau khởi động | Trung vị | Khoảng thời gian |
|---|---|---|---|---|
| Tắt | 10/10 | 10/10 | 1.284,5 ms | 1.006–1.728 ms |
| Bật | 10/10 | 10/10 | 1.590,5 ms | 1.266–2.199 ms |

Dùng VolumeSnapshots ghi đĩa cục bộ, mô phỏng lệnh xác nhận của Modal. Mỗi vòng ghi 33 lần. Cỡ mẫu này chưa đủ để quy chênh lệch cho danh mục. Để chạy lại, dùng biến đường dẫn theo [biên bản thử](TRIAL.md) và chạy từ thư mục frontend của B.

~~~powershell
python -B -X utf8 tests/portal_reader_navigation.py --engine-root $trial --book $book
python -B -X utf8 tests/portal_reader.py --engine-root $trial --book $book --pdf $pdf
python -B -X utf8 tests/portal_book.py --engine-root $trial
python -B -X utf8 tests/portal_book.py --engine-root $trial --book $book
python -B -X utf8 tests/portal_cohort.py --engine-root $trial --corpus $corpus --outage --volume
python -B -X utf8 tests/portal_cohort.py --engine-root $trial --corpus $corpus --outage --volume --book $book
~~~

## Phạm vi nghiệm thu và quay lui

Bản mới kiểm bằng máy chủ cục bộ, tài khoản tạm, phản hồi mô phỏng hoặc bộ giải tất định. [Đợt Qwen thật của A và C](TRIAL.md) thuộc phép đo độc lập, 64/64 lượt kết thúc và khớp sau khi mở lại. Khi bật giáo trình, kết luận đúng theo chấm bán tự động từ 9 lên 10/32, đủ toàn bộ ý từ 4 lên 6/32, chỉ trả nguồn từ 2 lên 10/32. Thời gian trung vị từ 12,79 lên 23,40 giây, P95 từ 40,93 xuống 38,13 giây. Không câu lý thuyết nào trong 14 câu đạt cả kết luận và trang. Thiếu 6 trong 15 mã điều luật cần cho bộ đo. Còn 1.323/1.348 đoạn chờ rà toàn bộ hoặc một phần.

Chưa xác minh 10 lượt đồng thời đều sinh bằng Qwen, lượt xuyên suốt trình duyệt và Qwen trên cùng bản, 80 câu độc lập hoặc lưu trữ 30 ngày trên web thật. V14 còn rủi ro mất dữ liệu sau 7 ngày không hoạt động. Chưa có hồ sơ cho phép máy chủ phân phối PDF. Ghi chú theo tài khoản và ấn bản lưu ở trình duyệt, không đồng bộ sang thiết bị khác. Chỉ mở PDF có SHA khớp. Khi tải lại phải chọn tệp lại.

Quay lui bằng cách đóng phiên thử và mở [bản ghim 7cbe6dd](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/product/textbook-298/review-7cbe6dd/Xem-Giao-Trinh.cmd). Khi dựng máy chủ thử, đặt `textbook298=None` để dùng danh mục cũ. [Cấu trúc kho, giao diện, quyền sử dụng và cách kiểm tra khi tắt](INTEGRATION.md) · [Cách chạy hồi quy](FOLLOWUP.md) · [Demo DUT](../PILOT-2026-12-13.md)

## SHA-256

| Tài sản | Mã băm |
|---|---|
| Trang chủ | `08b2a5120e403a38e66b630d76de8f4ac01f2e9809a4a714ff669b56b1c2beb7` |
| JS chính | `470be6f8f98bbe1d98357de8fb6795ff59b7617bccb130497633f85934bae37f` |
| Học liệu | `128d2fb37a8dc77ae370bd6eba2bb0f2c0569b058e027ccce4caacf744096ab4` |
| Trình đọc PDF | `5f980595050274a03b8c15894d7f8064e784cf93e38a1274cf71881e7e55aba7` |
| Admin | `01d16cb5946f6cd5b16700bece53b80f2c95eb1f41529edd42eea13c0db5e1f2` |
| Danh sách tài nguyên | `90f01619de5abdf2ad2c5f4249d9cb85c5825b0adb4365715fb82360fb3db14c` |
