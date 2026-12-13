# Tích hợp thử nghiệm giáo trình 298 trang

Bản đối chiếu ngày 13/12/2026. Phạm vi gồm trang Giáo trình, căn cứ trong lời giải và số liệu nguồn ở Admin của bản thử cô lập. Web sinh viên v14 vẫn chạy cặp 25 ở `340406d95155c9a1fc5f5fb68d347a56b8f1a796`, với máy chủ `5b20e8e9b9eb789d085424b38fa877947d414fae` và giao diện `1029875c6987768d0c2d80a0c4aec98473daf2c1`. Bản dưới đây có thể chạy trên máy phát triển. Quyết định công bố thuộc Kiên sau khi xem biên bản và lần thử quay lui. [Biên bản v14](../PILOT-2026-12-13.md)

## Phiên bản, dữ liệu và phạm vi sử dụng

| Thành phần | Định danh |
|---|---|
| Gói OCR và chỉ mục của C | Git `707599977ad9e9c6b716aaf758f05a796848c87b`, schema `textbook-c/1.0` |
| SQLite chỉ đọc của C | `D:/VietLawData/textbook-c-20261213/release/textbook.sqlite`, SHA-256 `89c1b3a598aa4243989600525a2c3f1b4f85af6139305c1792bf0095494e3cd7` |
| Học liệu do VietLawAssist biên soạn | `frontend/src/views/learning.json` dưới `VietLawAssist_Cloud_V2`, SHA-256 `f53711c5a8010fef3656ca2e8c5b3d376dc1e7b893dfb7bf68c61e6e224ffd8a` |
| Bản PDF cá nhân khớp vị trí | 298 trang, 32.555.958 byte, SHA-256 `021d8ee053e1ddbbd077003b5ee0f1f6abb8880d5a6f984b4f1a948a2ab2c5ff` |
| Máy chủ thử của A | `codex/vl-rag298`. B đã kiểm danh mục ở `07960f53e4cfa826a8406d4ef74ae33dbb778956`. A bổ sung đường thử Qwen riêng ở `aaafb47cf913cda45f687db047010d2dbc370efb`. |
| Giao diện thử của B | `codex/vl-product-v2`, nền `cf4fcbebe52f11424c1a1352411ea13ca483294a`. Ghi SHA ứng viên và cặp tích hợp đã chạy trong biên bản kiểm thử. |

Phần diễn giải và 185 ví dụ do dự án biên soạn, chưa qua thẩm định của giảng viên. Vị trí tham khảo lấy từ *Giáo trình Pháp luật đại cương*, chủ biên Nguyễn Thị Tuyết Mai, Nguyễn Minh Thu, Võ Thị Mỹ Hương và Nguyễn Thị Tuyết Nga, Nhà xuất bản Đại học Quốc gia Thành phố Hồ Chí Minh, 2023, ISBN 978-604-73-9848-5. Dẫn trang theo ấn bản này. Dấu trang, ghi chú và tiến độ lưu trong trình duyệt theo tài khoản và ấn bản. Khi hỏi AI từ mục học, trình duyệt chuẩn bị nháp theo chủ đề. Người học xác nhận câu hỏi bằng thao tác gửi thông thường.

Kiên xác nhận tài liệu được công bố hợp lệ và chọn cách đọc PDF cá nhân. Hồ sơ C chưa xác minh được quyền máy chủ phân phối bản số. Trình đọc mở tệp bằng PDF.js trên thiết bị, xác minh SHA, giữ tệp trong bộ nhớ và yêu cầu chọn lại sau khi tải lại trang. Bản có SHA khác cần đối chiếu vị trí riêng. Metadata, đề mục và bài học tự soạn là phần có thể hiển thị trong bản thử. PDF, ảnh trang, dữ liệu OCR, dữ liệu chấm kín và chỉ mục thật nằm ở vùng riêng. Việc A thử Qwen dùng phạm vi riêng do Kiên cấp, kho sách vẫn ở máy Kiên. Kết quả của lượt thử chỉ được nhận khi có hồ sơ thực thi và mã băm. [Phạm vi sử dụng](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/textbook-c/v14/RIGHTS.md) · [Hồ sơ học liệu](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/textbook-c/v14/README.md)

## SQLite và giao diện đọc

B kiểm lại SHA-256 của SQLite, `quick_check = ok` và 0 lỗi khóa ngoại bằng kết nối `mode=ro&immutable=1`. Có 7 chương, 298 trang, 185 mục gồm lời mở đầu và 1.348 đoạn, trong đó 1.323 đoạn còn chờ rà toàn bộ hoặc một phần. 25 đoạn đã được C đối chiếu toàn bộ dòng với ảnh. Trạng thái `page_verified` của các đoạn dùng trên bản thử vẫn là `false`. Số liệu kiểm thử của C gồm 62 ca gói, 12 ca học liệu và 19 ca bộ chấm mô phỏng, ghi riêng trong hồ sơ bàn giao. [Mã băm và số liệu](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/textbook-c/v14/handoff-v14.json)

| Bảng | Công dụng và khóa liên kết |
|---|---|
| `edition`, `corpus_metadata` | Ấn bản, quyền, SHA của bản gốc và phiên bản schema. Phiên bản nằm ở khóa `schema_version`, còn `PRAGMA user_version` là 0. |
| `chapters`, `sections`, `pages` | Cây mục theo `section.id` và `parent`, số in có thể rỗng, số PDF bắt đầu từ 1. Trang lưu kích thước ảnh và thông tin OCR riêng. |
| `textbook_chunks`, `textbook_fts` | Chỉ mục FTS5 tìm theo tiêu đề và nội dung của đoạn. `chunk_id` ứng với `doc_id` trong API. |
| `provenance`, `spans` | Mã mục, SHA đoạn, trạng thái rà và các vị trí trên trang. Tọa độ theo pixel ảnh nguồn, gốc trên trái. |
| `unit_lines`, `lines`, `reviews` | Đối chiếu từng dòng, vùng tô sáng và nhật ký rà. |
| `concepts`, `concept_links`, `exercise_links`, `article_mentions` | Liên kết chủ đề và gợi ý điều được nhắc trong sách. Hai bảng `articles`, `article_clauses` của kho C rỗng. |

A dùng `Textbook298` gắn vào ứng dụng dưới dạng đối tượng chỉ đọc. B nạp JSON UTF-8 của C gồm `chapters[].sections[]`, với `id`, `toc_number`, khoảng PDF, diễn giải và ví dụ. Dùng `id` để nối dữ liệu và lưu vị trí. Số mục lục có thể rỗng hoặc khác mã trong thân sách. API trả 184 mục thuộc các chương, còn JSON có thêm lời mở đầu ở PDF 4. Kho luật hiện hành và cơ sở dữ liệu tài khoản, hội thoại tiếp tục dùng các đường lưu trữ riêng. [Hợp đồng A](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/engine/CONTRACT.md) · [Hợp đồng kho C](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/textbook-c/CONTRACT.md)

| Bề mặt | Hợp đồng của bản thử |
|---|---|
| `GET /api/v1/curriculum/chapters` | `textbook298` là tín hiệu mở giao diện mới. Trả 7 nhóm, mục con theo khóa `id`, hai đầu `start_pdf`, `end_pdf` đều tính vào khoảng. `textbook298.dimensions` ánh xạ trang sang `[width,height]`, `edition` chứa thông tin xuất bản. |
| `GET /api/v1/curriculum/search?q=…&source=textbook_2023` và `GET /api/v1/curriculum/units/{doc_id}` | Kết quả tra nguồn mới gồm mã mục, trang, SHA, vị trí và trạng thái rà. Trường `content` của nguồn mới để trống. Khi OFF, truy vấn nguồn mới trả 404 và danh mục mặc định trở về học liệu cũ. |
| SSE, lịch sử, phản hồi đã chia sẻ | `textbook298.hits` ghi dấu truy xuất. Một liên kết cần `prompted`, đoạn đã cấp cho mô hình và `citations` đã đối chiếu. Giao diện kiểm SHA của đoạn khớp bằng UTF-8 và khoảng `answer_start` đến `answer_end` theo UTF-16, loại trừ vị trí kết thúc. Vị trí đã biết có thể mở ở khung căn cứ và quay về nhận định. Chế độ `fixture` phục vụ kiểm giao diện với dữ liệu mô phỏng. |
| `GET /api/v1/admin/overview` | Tổng hợp mã nguồn, chế độ, hai SHA và số chương, trang, đoạn, đoạn chờ rà. Nguồn theo từng phản hồi chỉ xuất hiện trong báo cáo đã được chia sẻ cho Admin. |

Giáo trình được ưu tiên làm tài liệu học thuật cho câu hỏi lý thuyết. Kết luận pháp lý dựa trên văn bản còn hiệu lực tại ngày làm bài. OCR luôn mang `is_current_law=false` và được xử lý như dữ liệu tham khảo. Barem DUT, bộ giải tất định và quy trình kiểm căn cứ luật vẫn thuộc luồng gốc.

## Chạy thử và quay lui

1. Dùng checkout cô lập ghim đúng SHA giao diện và máy chủ. Kiểm `git status`, SHA SQLite và SHA học liệu trước khi chạy. Chỉ dùng tệp luật và dữ liệu tài khoản thử trong thư mục tạm riêng. Giữ kho C ở đường dẫn riêng đã ghim SHA.
2. Cờ mặc định tắt qua `Textbook298.open(path, enabled=False)` hoặc `textbook298=None`. Bản thử danh mục chọn rõ `Textbook298.open(path, enabled=True, mode="catalog")` và truyền vào `Portal(..., campus=True, textbook298=book)`. Đây là cờ ở điểm khởi tạo, không cần đổi cấu hình cloud hoặc ghi vào SQLite. Đường `private_modal` do A chạy trong môi trường riêng qua `create_app` với bộ gọi mô hình của phiên thử. Chế độ thử trên máy cá nhân được giữ tắt theo phạm vi vận hành hiện tại.
3. Từ thư mục `VietLawAssist_Cloud_V2/frontend` chạy `npm.cmd run build`. Dùng `tests/portal_book.py --engine-root <checkout-máy-chủ> --book <SQLite-C>` để thử danh mục thật. Bỏ `--book` để chạy ca mô phỏng. `tests/portal_reader.py` nhận thêm `--pdf` và tự kiểm mở tệp cục bộ. `tests/portal_book_cohort.py` nhận `--corpus`, `--book`, `--questions` và `--engine-root`, luân phiên OFF, ON, OFF trên cùng bộ tài khoản thử. Dùng Python 3.11, Playwright và Chromium đã cài. Kho câu hỏi cho runner giữ ở vùng riêng. [Quy trình đánh giá](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/textbook-c/v14/EVALUATION.md)
4. Để quay lui, dừng runner riêng nếu đang chạy, khởi động lại máy chủ thử với `textbook298=None` và giữ nguyên kho luật, tài khoản, lịch sử và thư mục dữ liệu. Kiểm danh mục cũ, 404 đối với yêu cầu giáo trình mới, bài cũ mở lại được và tải trang đầu đúng. Nếu cần bỏ cả bản build giao diện, dựng lại từ SHA v14 trong checkout riêng. Giữ SQLite đã xác minh để đối chiếu và dùng một đường dẫn mới cho từng bản phát hành dữ liệu.
5. Ghi cặp SHA, kết quả OFF và ON, biên bản quay lui và giới hạn còn lại trước khi đưa ứng viên cho Kiên. Kết quả tìm kiếm hoặc kiểm bằng fixture được ghi riêng với chất lượng, độ đầy đủ, thời gian sinh, khả năng phục hồi và tải đồng thời của Qwen thật.

## Quyền sửa đổi và bàn giao

| Phiên | Phạm vi |
|---|---|
| A · `codex/vl-rag298` | `backend/**`, `deploy/**`, `rag/**`, `symbolic/**`, `contracts/**`, `data/**` dưới `VietLawAssist_Cloud_V2`, kiểm thử máy chủ, AI và hạ tầng. |
| B · `codex/vl-product-v2` | `VietLawAssist_Cloud_V2/frontend/**`, `engine/tests/test_cloud_v2_product_*.py`, `docs/product-v2/**`, kiểm thử và hồ sơ vận hành giao diện. |
| C · `codex/vl-textbook-c-20261213` | OCR, bản đối chiếu trang, kho FTS5, học liệu tự biên soạn, bộ chấm và dữ liệu thử trong môi trường C. |

Hồ sơ phối hợp nằm ở `C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2`. B giữ hợp đồng giao diện trong `product/textbook-298/`, A giữ hợp đồng và nhật ký trong `engine/`, C giữ manifest và tài liệu trong `textbook-c/v14/`. Hai đầu ra Qwen gửi C qua đường dẫn cục bộ kèm SHA và cấu hình. Kho đầy đủ và dữ liệu riêng giữ tại vị trí của phiên phụ trách. [Mốc bàn giao trước thử](README.md)
