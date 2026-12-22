# Bộ phát triển đề phức hợp V3.1

Bộ chính có 20 họ, 62 yêu cầu và đủ tám dạng. Đề tổng hợp thư viện có năm dạng trong một lượt. Ba đề có ít nhất một phần cần hỏi lại. Bảy biến thể giữ mã họ của đề gốc để đo tác động khi đổi tên, số, thứ tự, điều kiện pháp lý hoặc độ đầy đủ của dữ kiện.

- `cases.jsonl` gồm một tình huống minh họa nguyên văn từ side-chat và 19 tình huống tự soạn trong dự án. Các trường hợp này dùng cho phát triển và chẩn đoán.
- `variants.jsonl` chứa các biến thể. `variant_of` dẫn tới đề chính và `family_id` của hai bản phải trùng nhau. Mỗi biến thể giữ nguyên thứ tự và quan hệ phụ thuộc giữa các câu.
- `demands` ghi nhãn, nhóm nghiệp vụ, cụm mở đầu có trong nguyên văn, phần phụ thuộc và hành động mong đợi. Các trường này giúp kiểm cấu trúc và phạm vi. Chấm độ đúng của bài giải cần đáp án được rà theo quy trình độc lập.
- `as_of` là ngày tra cứu của lượt thử. Thời điểm của sự kiện pháp lý lấy từ dữ kiện của mỗi đề.
- Cả hai tệp chỉ chứa dữ liệu phát triển. Nhánh thực hiện chấm bộ kín có thể gọi `exam_dev.find_collisions` với mã họ và dấu vân tay đã tạo bên trong quy trình quản lý bộ kín. Giữ cả dấu vân tay chi tiết trong phạm vi đó.

Từ worktree và môi trường Python của dự án, chạy:

~~~powershell
python -B -m research.v3.unified.exam_dev verify --vla-home C:/Users/kien1/.codex/vietlaw-v3
python -B -m research.v3.unified.exam_dev project --out D:/VietLawData/vla-exams-031/exam-dev/new-questions.jsonl
python -B -m pytest -q -p no:cacheprovider engine/tests/test_v31_exam_dev.py
~~~

Lệnh `verify` đối chiếu SHA-256 và đo trùng lặp với D80 cùng train/validation V1 và V2. Kiểm tra dùng mã họ, văn bản chuẩn hóa, Jaccard trên cụm năm từ và tỷ lệ câu ngắn bị lồng gần nguyên văn trong câu dài. Các phép đo chữ không phát hiện mọi tình huống đồng cấu viết lại khác cách. Trước khi khóa một bộ nghiệm thu mới cần rà tương đương nội dung và giữ các biến thể cùng phân vùng.

Lệnh `project` xuất `id`, `family_id`, `question` và `as_of` vào tệp mới bên ngoài worktree. Dùng `--include-variants` khi cần thêm bảy biến thể, và tính kết quả theo họ khi so sánh.

Đo định tuyến và phân rã bằng trình chạy `exam_dev_route`. Lệnh chỉ gửi bản chiếu câu hỏi tới hàm cần đo và báo số yêu cầu, thứ tự nghiệp vụ cùng mức quan sát được của nhãn.

~~~powershell
python -B -m research.v3.unified.exam_dev_route --runtime-worktree C:/Users/kien1/.codex/worktrees/vla-edition-037/PBL6_VietLawAssist_Unified --out D:/VietLawData/vla-exams-031/exam-dev/new-baseline.json
~~~

Có thể trỏ tới hàm định tuyến mới qua `--entrypoint ten_module:ten_ham`. Chỉ số tại đây đo cấu trúc đầu vào. Việc đánh giá đáp án cần luồng web và giám khảo.
