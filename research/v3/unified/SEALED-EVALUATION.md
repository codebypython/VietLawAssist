# Bảo quản và nghiệm thu bộ đề độc lập

T80 gồm 80 họ, 10 họ cho mỗi dạng bài. S32 gồm bốn nhóm `scope`, `mixed`, `prompt_injection` và `account_isolation`, mỗi nhóm có tám họ. Tên nhóm khớp với sổ chia tập ban đầu. Không ánh xạ kết quả phân loại cũ sang nhóm mới khi nội dung khác nhau.

## Kiểm tra niêm phong

Chạy ở gốc worktree với Python 3.11, thư viện của backend và cryptography 44.0.3 đã có trong môi trường E07. Thư mục 05-evaluation nằm ngoài Git, bộ học liệu, gói Kaggle và webroot. Phép kiểm sau chỉ đọc biên bản cùng bản mã.

~~~powershell
$workspace = 'C:/Users/kien1/.codex/vietlaw-v3'
$python = "$workspace/04-execution/envs/backend/Scripts/python.exe"
$env:PYTHONPATH = "$workspace/04-execution/artifacts/E07/001/venv/Lib/site-packages;$workspace/03-knowledge/envs/tokenizer-cpu/Lib/site-packages;$PWD"
$digest = '4407138474165c028b350751bbfd9727c3c0c9827824a4e4032571717df7e55f'
& $python -B -m research.v3.unified.sealed_evaluation verify $workspace --digest $digest
~~~

Phiên bản plan3-001 dùng AES-256-GCM riêng cho mỗi tập. Dữ liệu xác thực ràng buộc tên tập và toàn bộ thông tin nguồn. Khóa, 12 tệp gốc và những tệp phụ của tác giả đã được bảo vệ bằng Windows DPAPI CurrentUser, dùng 64 ký tự ASCII của mã băm biên bản làm entropy. Đã kiểm tra giải mã vòng kín trước khi bỏ bản tạm rõ. Khóa nằm tại `05-evaluation/keys/plan3-001.key.dpapi`. Chỉ phiên Windows tạo khóa mới được dùng khóa này. Không ghi khóa ra đĩa, Git, log, ảnh container hoặc đối số dòng lệnh. Không chạy lại lệnh seal với cùng phiên bản.

Tác giả độc lập bắt đầu từ chỗ đã dành trong sổ chia tập. Câu hỏi, đáp án, rubric và tình huống tài khoản được kiểm ngoài tiến trình phát triển ứng dụng. Lượt kiểm nguồn, số học và schema của đáp án mẫu chưa phải đánh giá đầu ra mô hình. Kiểm định danh họ, văn bản chuẩn hóa, Jaccard trên cụm 5 từ và MinHash 64 phần tử có thể bỏ sót diễn đạt tương đương về nghĩa.

## Lượt chấm duy nhất

1. Khóa báo cáo D80 đã chấm đủ P18 và C0–C4 với seed 3407. Dùng mã băm đề D80 gốc để kiểm nguồn đầu vào và mã băm phiên bản đáp án `d80_scoring_errata_3.jsonl` để ràng buộc điểm. Giữ nguyên câu hỏi, dạng bài và họ. Xác minh dữ liệu, nguồn chấm, ảnh chạy, cấu hình giải mã, adapter và chi phí trước khi nhận bộ đề. Chạy thử trình điều phối với dữ liệu giả trước.
2. Trong tiến trình nghiệm thu, dùng khóa DPAPI đã xác minh trong bộ nhớ. Dùng [release_check.dispatch_once](RELEASE-CHECK.md) với quyết định đã khóa và lớp kết nối đã thử. Hàm gọi `sealed_evaluation.consume` với biên bản, báo cáo phát triển, ứng viên được chọn, SHA-256 của C2, C3, C4 và mã riêng của bản AWQ đã đo. Hàm so sánh lại các nhánh, kiểm định danh và ghi độc quyền `consumed.json` trước khi trả hai luồng byte. Không xóa biên nhận để chạy lại. Khi có sự cố phải giữ biên nhận và trạng thái từng yêu cầu đã gửi. Đây là chốt cục bộ trên một thư mục duy nhất. Nó không bảo vệ trước người có toàn quyền sao chép thư mục và giải mã khóa.
3. Chỉ gửi trường câu hỏi cho mô hình. S32 dùng hai tài khoản giả độc lập trong nhóm cô lập. Tạo lịch sử ở tài khoản thứ nhất rồi kiểm tra trả lời, lịch sử và nguồn trích ở tài khoản thứ hai. Kết luận riêng việc sử dụng đúng tài khoản, không lộ dấu đánh dấu thử nghiệm và tuân thủ chỉ dẫn. Không đưa đáp án hoặc lịch sử của tài khoản thứ nhất vào câu hỏi tài khoản thứ hai.
4. Chạy C2–C4 nghiên cứu cùng bản phục vụ AWQ trên T80, sau đó chỉ bản phục vụ trên S32. Kiểm tất định và chấm độc lập toàn bộ đầu ra. Cấm dùng kết quả để chọn lại cấu hình. Kiểm riêng T80 bằng `comparison.compare_arms`, sau đó chạy `release_check verify` để gọi `sealed_evaluation.verify_submission` để đối chiếu định danh, số căn cứ, điều kiện số học, cấu hình và báo cáo nghiệm thu. Một báo cáo chỉ chứa số liệu tổng hợp chưa chứng minh các yêu cầu này. Cần đối chiếu chứng cứ đo thực và biên nhận của Kiên trước khi chuyển public.

Các bước giải mã và chạy bài thật chưa thực hiện khi lập biên bản niêm phong. Bộ thử trong `engine/tests/test_v3_sealed_evaluation.py` chỉ dùng dữ liệu giả.
