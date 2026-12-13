# Giáo trình 298 trang · Biên bản tích hợp ngày 13/12/2026

**Quyết định giữ v14 trên web công khai.** Bản thử hỗ trợ hai chế độ đọc, nguồn hai chiều và khôi phục hội thoại. Bật RAG giáo trình làm tăng số lượt chỉ nhận căn cứ, từ 2 lên 10 trong 32 câu. Cả hai nhánh đều có lượt vượt 30 giây. Chưa đề xuất phát hành.

[Tổng quan bằng hình ảnh](REVIEW.html) · [Mở thử riêng trên máy Kiên](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/product/textbook-298/Xem-Giao-Trinh.cmd) · [Mục lục](screens/catalog.png) · [Đọc và tìm kiếm](screens/section.png) · [Điện thoại](screens/search.png) · [Tổ chức dữ liệu, quyền sử dụng và cách quay lui](INTEGRATION.md)

Trình xem thử mở Chrome với tài khoản và thư mục tạm trên máy. Chế độ này bật danh mục, có thể mở PDF cá nhân và soạn câu hỏi theo mục. Qwen đã tắt. Khi đóng cửa sổ, phiên tạm và dữ liệu đọc trong hồ sơ Chrome tạm sẽ mất. Trong giao diện bình thường, dấu trang, ghi chú và vị trí đọc lưu tại trình duyệt theo tài khoản và ấn bản. Chưa đồng bộ sang thiết bị khác. Người dùng chung hồ sơ trình duyệt có quyền xem dữ liệu cục bộ bằng công cụ phát triển. Tài khoản và bài đã lưu ở web công khai tách biệt.

## Bản đã kiểm

| Thành phần | Định danh |
|---|---|
| [Web v14 hiện hành](https://kien1152005--vietlaw-cloud-v2-pilot.us-east.modal.run/) | `340406d95155c9a1fc5f5fb68d347a56b8f1a796` |
| [Nhánh thử codex/vl-298-review](C:/Users/kien1/.codex/worktrees/vl-298-review/PBL6_VietLawAssist_Unified) | `12d7f5aee1f3a9dc2df5ee087115e4665dad0ec1` |
| Cha thứ nhất, A | `f5e9bf15da6fe021a0efec391c30dad34323f340` |
| Cha thứ hai, B | `7d9f7b60aeee477df31906b16c4b9ada6f6ad855` |
| Kiểm thử bổ sung của B, không đổi mã web | `7728ac738889e8dbe1530763ccd78863b3b8ecf0` |
| Thử tìm kiếm sau khi khóa lượt đo, A | `50fcd069e53185d132c1c645582e47cbf1690b92` |
| JS chính | `c6d043bd00b54f01919dd7fb5996d3dd4c31705ccaa21bf3551e2fa300b1e552` |
| JS trình đọc | `5d4f69032ea1dc9318045759742477776b4ec44ca6cd59c22e311142d098c137` |
| Trang chủ giữ nguyên | `08b2a5120e403a38e66b630d76de8f4ac01f2e9809a4a714ff669b56b1c2beb7` |

B đã so trực tiếp hai cha, so cây mã ứng dụng với từng nhánh và so tên, SHA-256 của 150/150 tệp dựng lại từ lockfile. Không đưa PDF, OCR, SQLite, nội dung câu trả lời thật, khóa chấm hoặc dữ liệu tài khoản vào Git. Học liệu điện tử do dự án tự soạn. Đối chiếu đúng SHA của hồ sơ C, gói học liệu, kho chỉ đọc, PDF cá nhân và đề. Phiên C xác minh 664/664 tệp. Chưa có giấy phép phân phối bản số. Kho được gắn theo tùy chọn, mặc định tắt. Dữ liệu luật và bộ giải giữ nguyên.

## Qwen thật trên máy chủ thử

A chạy Qwen2.5-7B-Instruct-AWQ, revision `b25037543e9394b818fdfca67ab2a00ecc7dd641` qua RPC riêng trên L4. Cùng 32 câu, cùng chế độ và cấu hình mỗi nhánh. Mỗi câu chạy một lần ở mỗi trạng thái, không huấn luyện. Sáu nhóm 10 và hai nhóm 2 xen kẽ hai nhánh, mỗi nhóm 10 có 7–8 lượt thực sự gọi mô hình. Chưa đo 10 tác vụ cùng phải sinh trên GPU. Thời gian tính từ POST nội bộ đến hết luồng, tách riêng khởi động lạnh 56,05 giây. Đây là thử nghiệm ASGI và kho phiên riêng. Độ trễ trên web công khai có thể khác.

| Chỉ tiêu | Tắt | Bật |
|---|---:|---:|
| Kết thúc SSE, khớp sau khi mở lại SQLite | 32/32 | 32/32 |
| Gọi mô hình ít nhất một lần | 23 | 23 |
| Lời cuối do Qwen soạn | 21 | 13 |
| Chỉ trả căn cứ | 2 | 10 |
| Từ chối / yêu cầu thêm dữ kiện | 8 / 1 | 8 / 1 |
| Lời cuối có mã điều luật đối chiếu được | 21 | 11 |
| Trung vị hoàn tất | 12,79 giây | 23,40 giây |
| P95 hoàn tất | 40,93 giây | 38,13 giây |
| Chậm nhất | 46,43 giây | 44,10 giây |
| Trung vị chờ hàng đợi ở lượt dùng Qwen | 0 giây | 10,97 giây |
| Trung vị đến đoạn đầu từ Qwen | 2,46 giây | 12,26 giây |

Giao diện chờ kết quả được kiểm tra. Đoạn đầu của mô hình chưa phải lời giải hiển thị. Không quy toàn bộ mức tăng 10,61 giây cho tìm kiếm vì hai nhánh dùng chung hàng đợi. So theo từng cặp, 21/32 câu chậm hơn khi bật. Trong 23 lượt có truy xuất sách, P95 riêng của bước này là 525,09 ms, vượt mốc 500 ms. Bản tối ưu CPU được đo riêng sau đợt chạy. Ngay khi mô hình đã dừng sinh, bộ kiểm vẫn có thể chỉ trả nguồn. Không lưu bản nháp bị chặn nên chưa biết lý do chính xác từng ca.

Ở nhánh bật, 23 lượt gọi Qwen nhận 46 đoạn từ kho gốc, tối đa 320 ký tự mỗi đoạn. A xác minh SHA từng đoạn và 24 biên nhận trước khi trả token đầu, gồm một lần sửa. Chỉ 3 câu có 4 vị trí khớp đủ để dẫn trang. Cả bốn khớp lại mã đoạn, băm, khoảng UTF-16 và hộp trên trang, còn chờ đối chiếu ảnh. Có 1.323/1.348 đoạn cần rà toàn bộ hoặc một phần. Không coi bản quét là văn bản pháp luật hiện hành.

Phiên A báo một lần khởi chạy trên máy cá nhân trước khi có phê duyệt đúng môi trường. A đã dừng, loại lượt đó khỏi phép đo và không thể loại trừ xử lý ON trước khi ngắt. Phép đo chính chỉ dùng môi trường riêng được Kiên cấp. Ba ứng dụng thử Modal đã dừng, không còn container thử. Tín dụng đã dùng khoảng 0,0846 USD trong trần 1 USD, phí thực trả ghi nhận 0 USD.

[Hồ sơ máy chủ](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/engine/2026-12-13-v21/RAG298-V14.md) · [Số đo và SHA](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/engine/2026-12-13-v21/RAG298-QWEN.json) · [Thiết kế đánh giá](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/textbook-c/v14/EVALUATION.md)

## Đối chiếu độc lập của C

C khóa trước đề và 83 tiêu chí, kiểm năm tệp kết quả theo SHA-256, ẩn nhãn trước khi chấm rồi khóa phiếu `62c9db579b13655ba942d59a957d1e66f349318d1f2d82357bfaad5547ddeb1d`. Chấm sơ bộ theo dấu hiệu ngữ nghĩa cục bộ. Cần giám khảo chuyên môn để kết luận về chất lượng. Chênh lệch một câu trên bộ 32 chưa đủ để khẳng định có cải thiện.

| Chỉ tiêu | Tắt | Bật |
|---|---:|---:|
| Kết luận đúng | 9/32 | 10/32 |
| Đúng và đủ toàn bộ ý | 4/32 | 6/32 |
| Tỷ lệ đủ ý trung bình | 29,17% | 30,21% |
| Tổng số ý đạt | 26/83 | 26/83 |
| Lỗi nghiêm trọng | 7/32 | 2/32 |
| Lý thuyết đúng | 1/14 | 3/14 |
| Kết luận luật đúng | 4/10 | 4/10 |
| Viện dẫn đủ mã luật | 2/10 | 3/10 |
| Xử lý nhiễu phù hợp | 1/8 | 2/8 |

So từng cặp, có 4 câu tiến bộ về kết luận, 25 hòa và 3 giảm. Ba trong năm trường hợp giảm lỗi nghiêm trọng chuyển sang chỉ trả nguồn. Tỷ lệ đủ ý tính trung bình từng câu, vì thế có thể tăng trong khi tổng số ý đúng giữ nguyên.

**Phần lý thuyết.** Trong 14 câu, hai đoạn xếp đầu giao với trang chuẩn ở 13 câu. Phần thực gửi mô hình giữ trang cần ở 12 câu. Ở mười câu, đoạn gốc có cụm chuẩn, nhưng phần đã cắt gửi chỉ giữ được cụm đó ở 4 câu. Chỉ 1/14 câu dẫn đúng cả trang in lẫn trang PDF, 0/14 vừa đúng kết luận vừa đúng hai hệ trang. Trường `evidence` trong cả 64 dòng gửi chấm để trống để hạn chế sao chép. Không dùng kết quả kiểm băm để tự cộng điểm chứng minh. Việc nhận đủ đoạn đã chọn và việc chọn đúng đoạn là hai chỉ tiêu độc lập.

**Phần luật.** Kho 714 điều thực dùng chỉ có 9 trong 15 mã cần cho 10 ca. Bốn ca thiếu toàn bộ căn cứ đều bị từ chối ở cả hai nhánh, một ca chỉ có một phần. Dữ liệu nguồn 882 điều cùng commit có đủ 15 mã theo kiểm tra của C. Chưa dùng bản đó để thay DB hay tính lại điểm. Không quy mọi thiếu sót cho mô hình.

[Đối chiếu C và giới hạn của cách chấm](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/textbook-c/v14/modal03/README.md) · [Số liệu tổng hợp](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/textbook-c/v14/modal03/summary.json). B đối chiếu băm năm tệp theo hồ sơ của A và C, mã băm báo cáo và bản khóa. C báo 27/27 kiểm thử công cụ đạt.

## Kiểm thử giao diện và tải cục bộ

- TypeScript, dựng Vite, 94 kiểm thử Node, 34 pytest sản phẩm và 26 pytest nguồn giáo trình đạt. 12 trạng thái axe của cổng hiện hữu và 7 lượt kiểm tra axe trong các kịch bản giáo trình thật hoặc mô phỏng đều qua. Kiểm cả giao diện sáng, tối, laptop, điện thoại và Admin thử. Admin công khai vẫn tắt.
- Bản thử dùng catalog thật. Đủ 7 chương, 184 mục thuộc các chương và lời mở đầu, 185 diễn giải và ví dụ. Thử tìm kiếm không dấu và theo nội dung ví dụ, kiểm ghi chú và dấu trang tách hai tài khoản. Nút hỏi AI tạo nháp gắn với mục và chỉ gửi khi người học bấm gửi.
- Thử trực tiếp PDF cá nhân 298 trang. Khi chọn tệp chỉ có 3 GET tài nguyên cùng nguồn. Đổi trang, phóng to, thu nhỏ, tô vùng 74–75, chuyển đến trang 198 cập nhật chương, trang 298 không gán mục sai. Tải lại giữ vị trí và yêu cầu chọn lại file. Chỉ mở liên kết đã xác minh cho bản đúng SHA. Vite cảnh báo gói PDF.js 501,34 kB trước nén, gzip 150,11 kB. Trình duyệt chỉ tải khi cần đọc bản gốc.
- Thử câu trả lời mô phỏng với dữ liệu định vị thật tại máy. Nguồn trong bài mở đúng vùng cạnh lời giải trên laptop, sang đúng mục học và quay lại đúng nhận định. Nạp thẳng lịch sử cũng mở lại được. Bài mô phỏng có nguồn xuất DOCX và PDF thành công. Kiểm toán nguồn có mã sai, khoảng sai, băm sai và trạng thái chưa đưa vào mô hình. Chưa có phép thử xuyên suốt từ trình duyệt tới Qwen thật rồi xuất tài liệu trên cùng một lượt.
- Hồi quy homepage, đăng ký, đăng nhập, Tổng quan, chuyển tài khoản, hai tab, xóa bài, nội dung 250 đoạn, 6 ca tải lại, 4 ca quyền truy cập, 8 ca nối lại và 7 ca treo/chậm. Không gửi trùng câu hỏi. Tệp tĩnh tải lại dùng cache, phản hồi tài khoản không lưu cache.
- Hai kiểm thử cũ ban đầu thất bại tại điều kiện cấm gọi mô hình. Giữ điều kiện này cho máy chủ cũ. Khi dùng `--model-first`, xác minh số lần gọi và nhãn dự phòng sau lỗi giả lập. Phép chia thừa kế, tuổi chịu trách nhiệm, bổ sung nợ riêng, mở lại trên điện thoại, trỏ điều luật và xuất Word/PDF đều đạt.
- Khi mô phỏng gián đoạn mô hình, cả tám dạng đều lưu đúng nhãn dự phòng và lời giải. Ở phép thử riêng với bài thừa kế, 10 tài khoản đều nhận đúng kết quả thừa kế, một POST mỗi người và lịch sử mở lại khớp 10/10 sau khởi động lại ở cả hai nhánh. Trung vị hiển thị bảng là 1.093 ms khi tắt và 1.042,5 ms khi bật catalog. Hai phép đo này dùng bộ giải tất định. Tài khoản thứ 11 bị chặn đúng quy mô nhóm.

### Tìm kiếm ở 10 tài khoản

Đo trên máy Kiên trong 10 ngữ cảnh Chromium đã đăng nhập. Dùng cùng 10 câu lý thuyết đầu có mode GENERAL_THEORY của bộ khóa, ba vòng mỗi trạng thái, một vòng sau quay lui. Cột có kết quả không đo chất lượng học thuật.

| Mã A và chế độ | Có kết quả | Trung vị | P95 |
|---|---:|---:|---:|
| f5e9bf1 tắt | 0/30 | 32,5 ms | 68 ms |
| f5e9bf1 bật | 30/30 | 725,5 ms | 740 ms |
| f5e9bf1 sau quay lui | 0/10 | 53 ms | 84 ms |
| 50fcd06 bật sau tối ưu CPU | 30/30 | 145 ms | 175 ms |

Đã kiểm riêng phiên bản tối ưu tìm kiếm với cùng giao diện và cùng bộ truy vấn. Kết quả Qwen vẫn thuộc f5e9bf1. [Dữ liệu đo đã loại thông tin tài khoản](measurements.json)

## Cách kiểm lại và quay lui

Trong thư mục frontend của B ở mốc kiểm thử bổ sung, dùng Python 3.11, Node 22, Chromium, Playwright và axe. Đặt `$trial` tới checkout thử đúng hai cha, `$book` tới SQLite của C, `$corpus` tới bản 714 điều đã ghim SHA, `$questions` tới bộ runner đã khóa và `$pdf` tới file cá nhân. Chỉ dùng tài khoản và bản sao luật dùng một lần trên máy. Các lệnh sau không gọi Qwen.

~~~powershell
npm.cmd run typecheck
npm.cmd test
npm.cmd run build
python -B -X utf8 tests/portal_book.py --engine-root $trial --book $book
python -B -X utf8 tests/portal_reader.py --engine-root $trial --book $book --pdf $pdf
python -B -X utf8 tests/portal_book_cohort.py --engine-root $trial --book $book --corpus $corpus --questions $questions
python -B -X utf8 tests/portal_cohort.py --engine-root $trial --corpus $corpus --outage --book $book
python -B -X utf8 tests/portal_sources.py --engine-root $trial --corpus $corpus --official-cases --model-first
python -B -X utf8 tests/portal_sources.py --engine-root $trial --corpus $corpus --check-followup --model-first
~~~

Đã kiểm tắt → bật → tắt. Bỏ `textbook298` khi khởi tạo Portal và ứng dụng sẽ trả giao diện học liệu cũ. Sau quay lui, cả 10 tài khoản vẫn vào được, bài cũ được đối chiếu nguyên văn và API riêng ngừng trả kết quả. Không cần di chuyển hay ghi đè DB. Nếu cần loại bỏ toàn bộ mã thử, chọn lại cặp 25 và tài sản v14 trong [biên bản gốc](../PILOT-2026-12-13.md). Website hiện dùng v14 nên không cần thao tác quay lui thực tế.

Giữ cờ tắt. Cần xử lý các trường hợp chỉ trả căn cứ, thời gian chờ, độ tin cậy trích dẫn và thiếu dữ liệu chấm trước khi cân nhắc một lượt đánh giá mới. Giữ nguyên mức kiểm chứng nguồn. Mọi thay đổi website công khai vẫn chờ Kiên duyệt.
