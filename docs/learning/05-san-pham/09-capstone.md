# Bài 9 · Điều tra một ca mới

**45–60 phút.** Tự chọn ca, tìm nguyên nhân có bằng chứng và bảo vệ quyết định trong 5 phút. Tôi sẽ đóng vai người phản biện và yêu cầu một phép thử có thể bác bỏ kết luận của bạn.

## Ca thực tế và bài tự kiểm

- **Ca đối chứng đạt.** Đưa case_state chuẩn của W4_INH_09 vào API, solver xác định 500 triệu thuộc Nhà nước. [Hai lượt kiểm API](../phu-luc/kiem-dinh/bang-chung/verification-api.json)
- **Ca lỗi hoặc giới hạn.** Cùng ca trên bản kiểm gốc, câu hỏi tự nhiên sinh hai người nhận 250 triệu dù đề xác định không còn người thừa kế hợp lệ. Hai phép chia đều bảo toàn tổng. [Phân tích ca](../03-nghiep-vu-va-danh-gia/04-symbolic.md)
- **Lab nhanh.** Lấy một câu ngoài ví dụ này. Viết hai giả thuyết, đổi đúng một thành phần và chỉ ra một dấu vết có thể bác bỏ mỗi giả thuyết.

## Chọn và đo

1. Chọn một ca từ output đã lưu mà bạn chưa đọc kỹ, hoặc viết một câu mới cùng dạng với dữ kiện rõ. Ghi câu hỏi, kết quả kỳ vọng, nguồn và lý do kỳ vọng.
2. Lập hai giả thuyết cạnh tranh. Có thể là thiếu căn cứ trong DB, RAG bỏ sót, trích sai dữ kiện, solver sai, diễn giải sai barem, nhãn mơ hồ hoặc lỗi phục vụ.
3. Chọn một đối chứng. Ví dụ giữ nguyên câu hỏi và model, cấp căn cứ chuẩn vào prompt để xem truy xuất có phải nút thắt. Hoặc đưa slot đã duyệt vào solver và so với slot model sinh.
4. Chạy baseline và đối chứng nếu môi trường hỗ trợ. Nếu dùng output lịch sử, ghi bước nào đã tái lập và bước nào mới là thiết kế thí nghiệm.
5. Điền [biên bản một trang](../phu-luc/mau-nghien-cuu.md). Nêu một phép đo hoặc ca mới có thể làm bạn đổi kết luận.

## Barem khóa học

| Tiêu chí | Điểm tối đa | Đạt tối đa khi |
| --- | --- | --- |
| Đáp án kỳ vọng | 2 | Có nguồn hoặc quy tắc, chỉ rõ dữ kiện và giả định |
| Dấu vết | 2 | Chỉ được tầng đầu tiên có bằng chứng sai |
| Đối chứng | 2 | Có baseline, đúng một thay đổi và chỉ số hợp với giả thuyết |
| Tái lập | 2 | Ghi đủ đầu vào, phiên bản, lệnh hoặc đường dẫn kết quả |
| Diễn giải | 2 | Kết luận đúng phạm vi và nói được điều gì sẽ bác bỏ nó |

Mục tiêu của buổi là 8/10, trong đó cả **Dấu vết** và **Đối chứng** phải có điểm. Sau khi trình bày, cập nhật đúng một việc cần học lại hoặc kiểm tiếp trong [nhật ký](../nhat-ky.md).

**Mẫu để tập trước.** Từ `W4_INH_09`, đổi phương thức nhập từ câu hỏi sang dữ kiện cấu trúc và kiểm phần chia. Sau đó chọn ca của riêng bạn mà bảng phát hiện chưa phân tích. Dùng ca mẫu để kiểm bố cục biên bản và giữ kết luận của ca mới độc lập. [Bảng phát hiện](../phu-luc/kiem-dinh/README.md)
