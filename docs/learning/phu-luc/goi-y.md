# Gợi ý sau khi tự làm

## Bài 1

JSON đã lưu gán bà Hoa là `PREDECEASED` dù đề nói còn vợ. Đây là lỗi trích xuất quan sát được ngay. Model còn gán Quang vào vai trò cháu thừa kế thế vị, còn nhãn tham chiếu xem Quang là con chưa thành niên. Nếu theo nhãn, có ba suất theo luật và phần bắt buộc của mỗi người đủ điều kiện là `2/3 × 1/3 = 2/9`. Đối chứng bằng slot tham chiếu kiểm đường solver với dữ kiện đã chọn. Muốn đo riêng ảnh hưởng của từng trường, chỉ sửa tình trạng của bà Hoa ở lượt thứ nhất, rồi mới kiểm quan hệ của Quang với một đề viết rõ.

## Bài 2

`quick_check` kiểm cấu trúc tệp SQLite. Để kiểm nội dung, đối chiếu văn bản gốc, phiên bản và thời điểm hiệu lực. Nếu điều có trong DB nhưng thiếu điểm mà lời giải cần, ghi độ phủ một phần đối với câu hỏi đó.

## Bài 3

Lưu ứng viên và rank trước/sau rerank, ID văn bản, nguồn, score, cấu hình và truy vấn sau chuẩn hóa. Căn cứ có trong pool nhưng rơi khỏi top 5 sau khi bật rerank là bằng chứng cần kiểm cách xếp hạng hoặc bước chọn kết quả cuối.

## Bài 4

Điểm barem về cấu trúc giảm. Test solver với slot đã duyệt kiểm kết quả từng người và bảo toàn tổng. Trong ca sửa tuổi, vợ vẫn thuộc diện kiểm phần bắt buộc. Quang trưởng thành và khỏe mạnh không còn thuộc nhóm con chưa thành niên.

## Bài 5

Precision là `5 / (5 + 8) ≈ 38,5%`. Recall là `5 / (5 + 0) = 100%`. Chấm câu có căn cứ và câu phải từ chối thành hai nhóm để thấy chi phí của từ chối quá mức.

## Bài 6

Mô hình có thể nhớ cùng một khuôn và suy ra đáp án từ những chi tiết quen thuộc. Gom theo họ trước khi chia tập. Đối chiếu thêm trùng gần qua nội dung và biến thể, nhất là giữa train và holdout.

## Bài 7

Hai label 21 và 22 đóng góp loss. Logit ở vị trí token 13 dự đoán token 21. Kiểm exact match theo từng trường như quan hệ, vai trò và phần di sản. Kiểm tiếp token budget, lỗi nhãn và độ phủ của tập đánh giá. Loss tổng hợp và exact match nghiệp vụ đo hai thứ ở hai mức khác nhau.

## Bài 8

So mốc nhận request, bắt đầu/kết thúc retrieval, gửi tới model và nhận token đầu tiên. Sau đó đối chiếu thời gian ghi ra SSE ở server với thời gian giao diện nhận. Mỗi cặp mốc cho biết thời gian nằm ở đoạn nào.
