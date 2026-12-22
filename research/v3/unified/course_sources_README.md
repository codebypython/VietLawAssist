# Danh mục học liệu cho đánh giá VietLawAssist

Công cụ kiểm tra SHA-256 của bốn tài liệu Kiên chọn rồi tạo bộ trích dẫn cục bộ. Bản văn OCR được đọc từ SQLite đã khóa SHA-256, khớp tệp PDF giáo trình năm 2023. Mã băm của từng đoạn và vị trí trên PDF được kiểm tra trước khi xuất.

| Nguồn | Đoạn tham khảo | Cặp câu hỏi và đáp án mẫu | Đoạn cần phân loại |
| --- | ---: | ---: | ---: |
| Giáo trình 2023, ISBN 978-604-73-9848-5 | 1.348 | 0 | 0 |
| Đề tự luận chia sẻ qua StuDocu, bìa ghi Học viện Chính sách và Phát triển | 0 | 16 | 0 |
| Tài liệu ôn tập chia sẻ qua StuDocu, bìa ghi Đại học Bách khoa Hà Nội | 23 | 0 | 7 |
| Tài liệu Word hướng dẫn bài tập, chưa xác thực đơn vị | 3 | 5 | 0 |

Cả bốn nguồn chưa có chứng cứ để gắn nhãn đề DUT nguyên văn. Trong 1.348 đoạn OCR, 25 đoạn có biên nhận đối chiếu bằng ảnh và 1.323 đoạn cần rà lại khi được dùng để xác lập đáp án chuẩn. Bản dựng loại dấu tải xuống và ẩn email, số điện thoại cùng số định danh khớp quy tắc. Các đoạn có tên nhân vật có thật hoặc cần xác minh bối cảnh phải được rà trước khi gửi đi. Đối với nội dung học thuật, lưu căn cứ bằng mã đoạn, trang PDF hoặc số khối Word và chỉ chuyển các trích đoạn được phép.

## Tạo và xác minh

Chạy từ Git root với Python 3.11 có sẵn pypdf 6.19.0 và python-docx 1.2.0. Chọn một thư mục đích mới ngoài thư mục tài liệu, chẳng hạn ổ D. Lệnh đọc bốn tệp và SQLite OCR, sau đó tạo năm tệp kết quả.

~~~powershell
$courseInput = 'D:/Development/DUT/ventures/Ứng dụng tích hợp AI giải đề thi Pháp Luật Đại Cương DUT/Dữ liệu về môn Pháp Luật Đại Cương'
$courseOcr = 'D:/VietLawData/textbook-c-20261213/release/textbook.sqlite'
$courseBundle = 'D:/VietLawData/vla-exams-031/course'
$coursePin = '1086272cbb6ff57b3aefe0118f73cae0b89498ac21cd6fc4067dc652f99c8cd9'

py -3.11 -B -X utf8 -m research.v3.unified.course_sources build --course-dir $courseInput --ocr-db $courseOcr --output $courseBundle
py -3.11 -B -X utf8 -m research.v3.unified.course_sources verify --bundle $courseBundle --manifest-sha256 $coursePin
~~~

Bộ dữ liệu đã có tại vị trí trên. Khi tái dựng, đổi $courseBundle sang thư mục mới và so sánh SHA-256. Hai lần dựng từ bốn nguồn đã cho cùng mã băm bản kê.

## Tra cứu và đánh giá

| Tệp | Cách dùng |
| --- | --- |
| manifest.json | Danh mục nguồn, phiên bản bộ đọc, SHA-256 và số dòng từng tệp |
| passages.jsonl | Trích đoạn học liệu cho bên soạn đáp án và bên chấm |
| questions.jsonl | Đề tham khảo với vị trí nguồn, để phát triển hoặc hiệu chuẩn sau khi kiểm tra trùng họ |
| answers.jsonl | Đáp án gốc chưa thẩm định, liên kết bằng question_id và chỉ dùng để đối chiếu ở bộ chấm |
| review.jsonl | Các vùng còn lẫn ví dụ với phần giải thích, dùng trong rà soát nội bộ |

Lệnh search tra cứu tiếng Việt có dấu hoặc không dấu và chỉ mở passages.jsonl. Mỗi kết quả giữ text_sha256, locator và cờ kiểm tra. Chọn thêm --require-ocr-image-review khi cần giới hạn kết quả OCR đến các đoạn đã có biên nhận đối chiếu bằng ảnh. Lượt soạn đáp án tham chiếu cần trích đúng đoạn và ghi lại sự thiếu hụt nếu tài liệu chưa đủ.

~~~powershell
py -3.11 -B -X utf8 -m research.v3.unified.course_sources search --bundle $courseBundle --manifest-sha256 $coursePin --query 'giả định quy định chế tài quy phạm pháp luật' --limit 8
~~~

Cờ effective_date_unverified và historical_law_reference nhắc kiểm hiệu lực qua lớp luật theo ngày. Cờ source_answer_conflict ở COURSE-EXERCISE-GUIDE:answers:M3-C1 ghi sai lệch giữa năm sinh 1974, sự kiện năm 2011 và tuổi 43 trong lời giải. Với thông tin ngày sinh hiện có, tuổi tròn chỉ có thể là 36 hoặc 37. Bảng kết quả giữ nguyên lời giải nguồn để người chấm phân xử bằng chứng.

Việc dùng dữ liệu cho bộ 100 họ cần kiểm trùng theo quy trình nghiệm thu trước khi khóa tập. Các tệp tạo ở đây thuộc lớp học liệu và không được đóng gói vào bản phục vụ web.
