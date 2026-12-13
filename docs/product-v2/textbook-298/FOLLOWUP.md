# Kiểm tra giao diện sau đợt thử giáo trình · 13/12/2026

**Sẵn sàng xem thử cục bộ. Giữ v14 công khai và tắt RAG giáo trình.** [Mở trình đọc trên máy Kiên](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/product/textbook-298/review-7cbe6dd/Xem-Giao-Trinh.cmd) · [Laptop](screens/source-desktop.png) · [Điện thoại](screens/source-mobile.png) · [Kết quả Qwen và chấm độc lập](TRIAL.md) · [Hợp đồng và quay lui](INTEGRATION.md)

Trình xem thử tạo hồ sơ Chrome và tài khoản tạm, chỉ lắng nghe trên máy. Qwen tắt. Nhóm đã tự soạn phần diễn giải, ví dụ và mục lục 7 chương gồm 184 mục cùng lời mở đầu. Trình đọc chỉ nhận bản PDF cá nhân khớp mã băm đã kiểm. Đóng cửa sổ sẽ kết thúc phiên tạm và mất ghi chú trong hồ sơ thử. Ở hồ sơ thông thường, ghi chú và tiến độ lưu trong trình duyệt theo tài khoản và ấn bản, chưa đồng bộ giữa thiết bị.

## Thay đổi có thể kiểm tra

- Tái hiện bằng Portal thật và bộ sinh mô phỏng cố tình dẫn sai. Trước sửa, phản hồi đã kết thúc với `outcome=fallback` và `answer_source=evidence_only` mang nhãn “Lời giải dự phòng”. Sau sửa, sinh viên thấy “Chỉ có căn cứ tham khảo · Chưa có kết luận”, có thể tới danh sách nguồn hoặc đưa đề vào ô soạn. Khi ô soạn đã có nháp, nút chuyển tới nháp hiện có. Không tự gửi. Nếu không có nguồn đính kèm, giao diện báo “Chưa có lời giải”. Khi các trường nguồn mâu thuẫn, giao diện cảnh báo và bỏ nhãn xác minh kết luận.
- Kiểm tra nhãn khi nhận bài, nạp lại ở điện thoại, xem chi tiết, mở Điều 651, quay lại bằng bàn phím, sao chép thường và có định dạng, PDF và DOCX. Nhãn và cảnh báo đi cùng bản xuất. Bản nháp bị loại không xuất hiện. Khi ngắt kết nối sau lúc ghi bài, khôi phục đúng nội dung và nháp mới với một yêu cầu gửi và một lần đọc chi tiết bài.
- Tái hiện hai lần đọc trọn PDF 32.555.958 byte khi chọn tệp. Sau sửa còn một lần. PDF.js dùng chính vùng nhớ đã đối chiếu SHA-256. Đổi chế độ hoặc mở lại trình đọc có thể cần đọc lại tệp trên máy. Kiểm tra mạng lúc mở và thao tác PDF chỉ thấy ba yêu cầu GET tài nguyên giao diện. Không tải PDF lên máy chủ. Gõ ghi chú khi tìm học liệu không làm chạy lại tìm kiếm toàn văn ở mỗi phím.
- Admin thấy phiên bản kho và số đoạn đang chờ kiểm. Hợp đồng thống kê chỉ có số lượt hỏi, chưa có bộ đếm riêng cho phản hồi chỉ trả căn cứ. Giữ nguyên phạm vi chia sẻ nội dung theo sự đồng ý từng lượt.

## Kết quả kiểm trên máy

| Kiểm tra | Kết quả |
|---|---|
| TypeScript, Vite production và kiểm tra mã | Đạt. 98/98 Node và 35/35 pytest sản phẩm. Một số bộ Node cũng chạy qua pytest. |
| Khả năng tiếp cận | 9 lượt axe đạt, gồm 2 giao diện chỉ có căn cứ, 4 giao diện danh mục và tìm kiếm, Admin, trang PDF và nguồn trong bài đã lưu. |
| Hiển thị và phục hồi | Nhận đủ 250 đoạn. 8 ca kết nối lại đều chỉ gửi 1 lần. Thử riêng với phản hồi chỉ có nguồn cũng giữ nguyên nháp. |
| Hồi quy nghiệp vụ | 8 dạng bài khi mô phỏng mất mô hình, mỗi dạng thử gọi một lần, giữ nhãn bộ giải dự phòng. Bổ sung nợ, chia di sản, điều kiện tuổi và liên kết điều luật đều đạt. |
| 10 tài khoản, 5 laptop và 5 điện thoại mô phỏng | Cùng bật danh mục và giả lập mất mô hình. Bảng chia di sản đúng ở 10/10 bài. Mỗi tài khoản gửi một lần, không có lỗi mạng ngoài dự kiến. Tài khoản thứ 11 bị chặn. Mở lại đúng 10/10 bài sau khi khởi động lại. |
| Thời gian tới bảng kết quả trong trình duyệt | 1.062–1.331 ms, trung vị 1.240,5 ms, độ lệch thời điểm gửi 7 ms. Bộ giải tất định xử lý. |
| Ô soạn, lịch sử giả lập 10 lượt, CPU chậm 4 lần | P95 từ sự kiện gõ đến khung hình kế tiếp là 28,9 ms ở laptop và 26,1 ms ở điện thoại. |
| Giáo trình | 185 mục, PDF tô sáng trang 74–75, trang 198 đổi chương, trang 298 không gán nhầm mục. Thử nguồn hai chiều với phản hồi mô phỏng, mở lại và cách ly ghi chú giữa hai tài khoản. |

Bản thử không dùng GPU hay thay đổi mô hình. HTTP 503 ở kiểm tra mức sẵn sàng của mô hình là dự kiến khi thử mất mô hình. Các ca 502, 504 và ngắt mạng được tạo có chủ đích. Vite cảnh báo phần PDF.js tải theo nhu cầu 501,34 kB, gzip 150,11 kB.

## Mốc và giới hạn

- Nhánh `codex/vl-product-v2`, sửa phản hồi `240dee0f93be9dc6f0ca168adc8eeea2f649d535`, trình đọc `7cbe6ddf76199e6d79d01956e717bbafa35512b6`. Máy chủ thử `f5e9bf15da6fe021a0efec391c30dad34323f340`. Bản ghép lịch sử `12d7f5a` và biên bản Qwen được giữ độc lập. Không gán số đo mô hình cho bản sửa giao diện.
- Trang chủ SHA-256 `08b2a5120e403a38e66b630d76de8f4ac01f2e9809a4a714ff669b56b1c2beb7` giữ nguyên. JS chính `e327e0617e34c3ad5742063ebdc740807092a4cb4266830783b26984953d1132`. Trình mở thử kiểm đủ danh sách và mã băm 150 tài nguyên. Đã chạy thành công với `--check`.
- Vẫn còn 1.323/1.348 đoạn cần rà. Trong đợt Qwen riêng, bật RAG khiến 10/32 câu chỉ nhận nguồn, 0/14 câu lý thuyết đúng cả kết luận và hai hệ trang. Chấm bán tự động. Chưa có kiểm định của người chấm toàn văn, chưa đủ 80 câu độc lập trên phiên bản này, chưa kiểm đồng thời 10 lượt đều phải sinh bằng Qwen. Chưa kiểm tốc độ từ trình duyệt qua Qwen thật trên cùng một lượt. Web công khai còn rủi ro mất dữ liệu sau 7 ngày không hoạt động.
- Muốn quay lui bản thử, đóng cửa sổ và dùng [trình mở đã ghim trước đó](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/product/textbook-298/Xem-Giao-Trinh.cmd). Tắt kho riêng bằng `textbook298=None` khi khởi tạo Portal. Không đổi kho luật, tài khoản hoặc dữ liệu thật. Cần Kiên duyệt trước khi thay web.

## Chạy lại

Trong thư mục frontend của B, sau khi dựng với lockfile và công cụ ở [biên bản gốc](TRIAL.md), dùng cùng biến đường dẫn tới máy chủ thử, kho luật 714 điều, kho giáo trình chỉ đọc và PDF cá nhân.

~~~powershell
python -B -X utf8 tests/portal_source_only.py --engine-root $trial --corpus $corpus
python -B -X utf8 tests/portal_reader.py --engine-root $trial --book $book --pdf $pdf
python -B -X utf8 tests/portal_cohort.py --engine-root $trial --corpus $corpus --outage --book $book
python -B -X utf8 tests/portal_model.py --engine-root $trial --corpus $corpus
foreach ($test in 'portal_delivery','portal_typing','portal_reconnect') {
    python -B -X utf8 "tests/$test.py" --engine-root $trial
    if ($LASTEXITCODE) { throw $test }
}
~~~
