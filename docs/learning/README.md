# VietLawAssist Ultimate

Khóa nghiên cứu thực hành PBL6 dành cho người muốn hiểu hệ thống đủ sâu để tự đo chất lượng, chẩn đoán ca sai và giải thích một quyết định kỹ thuật. Cloud V2 là tuyến chính. Engine cục bộ được dùng để đối chiếu ở các điểm khác nhau về retrieval, solver và phục vụ mô hình.

**Bắt đầu ở [Bài 1 · Mổ một câu thừa kế](01-he-thong/01-trace.md).** Dành 20 phút cho đường ngắn hoặc 40 phút để làm cùng mentor. Phần chính của mỗi bài đi theo nhịp **dự đoán → xem mẫu → đổi một biến → giải thích kết quả**.

Mở [bảng chất lượng sản phẩm](phu-luc/kiem-dinh/README.md) để xem bằng chứng chạy thật, lỗi đã tái lập và giới hạn kiểm định. Các bài dùng lỗi thực tế để tập chẩn đoán, gồm căn cứ nhầm văn bản, solver nhận dữ kiện sai và nhãn huấn luyện legacy sai.

Sau bài 9, dùng [kịch bản demo PBL6](demo-pbl6/README.md) để tự vận hành bản thử, mở căn cứ, kiểm câu hỏi tiếp theo và đối chiếu hành vi khi model mất kết nối.

| Học phần | Bài | Sản phẩm sau buổi |
| --- | --- | --- |
| Hệ thống | [1. Từ câu hỏi đến câu trả lời](01-he-thong/01-trace.md) | Sơ đồ và bảng dấu vết của một ca sai |
| Dữ liệu và RAG | [2. Kiểm chất lượng CSDL](02-du-lieu-va-rag/02-corpus.md) | Phiếu kiểm nguồn, nội dung và độ phủ |
| Dữ liệu và RAG | [3. Đo truy xuất tiếng Việt](02-du-lieu-va-rag/03-retrieval.md) | Bảng top-k và phân tích lỗi xếp hạng |
| Nghiệp vụ và đánh giá | [4. Trích xuất, solver và barem](03-nghiep-vu-va-danh-gia/04-symbolic.md) | Thí nghiệm thay một dữ kiện |
| Nghiệp vụ và đánh giá | [5. Đánh giá và ablation](03-nghiep-vu-va-danh-gia/05-evaluation.md) | Bảng lỗi theo dạng đề và thiết kế A/B |
| Huấn luyện | [6. Chất lượng dữ liệu SFT/RAFT/DPO](04-huan-luyen/06-training-data.md) | Phiếu kiểm mẫu và đề xuất làm sạch |
| Huấn luyện | [7. QLoRA, loss và giá trị của checkpoint](04-huan-luyen/07-post-training.md) | Bảng token và thiết kế so sánh checkpoint |
| Sản phẩm | [8. API, streaming và vận hành](05-san-pham/08-serving.md) | Trace SSE và bảng chỉ số phục vụ |
| Sản phẩm | [9. Điều tra một ca mới](05-san-pham/09-capstone.md) | Biên bản nghiên cứu một trang và phần giải thích 5 phút |

## Học cùng mentor

1. Mở bài trong bảng. Nếu học trong chat, gửi số bài và thời gian bạn có. Tôi sẽ giải thích bằng đúng các tệp trong bài và dẫn từng bước của lab.
2. Giữ lại dự đoán trước khi chạy. Khi kết quả lệch dự đoán, ghi tầng sớm nhất đã có bằng chứng sai và đặt một phép thử để phân biệt hai nguyên nhân có thể.
3. Làm câu tự kiểm trước khi mở [gợi ý](phu-luc/goi-y.md). Đầu mỗi buổi tiếp theo, dành ba phút nhắc lại cách đọc một bằng chứng từ buổi trước.
4. Ghi một dòng vào [nhật ký](nhat-ky.md). Chỉnh tốc độ sau bài 1 bằng điểm vướng thực tế, chẳng hạn đọc JSON, hiểu nghiệp vụ hay chọn phép đo.

## Chuẩn bị

- Chạy lệnh PowerShell từ thư mục gốc repo. Bài 1, 5 và phần đọc mẫu của bài 6 dùng các tệp kết quả có sẵn. Có thể mở JSON bằng trình soạn thảo.
- Các lab Python dùng môi trường repo có Python 3.11, pytest và các dependency backend. Ví dụ dùng `py -3.11`. Nếu dùng venv, thay tiền tố đó bằng `& .\.venv\Scripts\python.exe` hoặc đường dẫn interpreter repo của bạn.
- Các lab chính dùng dữ liệu cục bộ, fixture hoặc kết quả đã lưu. Đo live và huấn luyện GPU nằm ở phần đào sâu. Khi thiếu DB hay đầu ra của lần chạy, ghi rõ phần bị thiếu và dùng đường đọc nguồn được chỉ trong bài.
- Ghi rõ loại bằng chứng theo [mẫu nghiên cứu](phu-luc/mau-nghien-cuu.md). Khi kiểm được một tệp hay một ca, giữ phạm vi kết luận ở đúng tệp hay ca đó.

Sau phần thực hành, mở [bản đồ đọc bài báo](phu-luc/doc-nghien-cuu.md) để nối từng kỹ thuật với bài toán trong repo.
