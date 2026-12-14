
# Đo truy xuất luật và học liệu song song

Gói staging 005 thực hiện tìm điều luật và học liệu theo thứ tự, rồi kiểm tra căn cứ bắt buộc và điều kiện trả lời. Phép thử mở truy vấn học liệu trong nền cho sáu dạng bài mà gói hỗ trợ cân bằng luật và học liệu. AcademicIndex mở kết nối SQLite riêng với mode=ro và immutable=1 cho từng truy vấn. Truy xuất luật tiếp tục dùng CorpusStore và LegalCorpus của gói. Đến cổng học liệu gốc, bộ truy xuất lấy kết quả tương ứng nếu đã mở truy vấn. Khi hết luồng trống, nó gọi hàm tìm kiếm gốc. Số truy vấn chạy nền bị giới hạn theo số luồng thử.

Lời gọi bộ giải hiện nhận trực tiếp các căn cứ và kết quả kiểm ngày áp dụng từ bộ truy xuất. Các nhánh bóc quy phạm, luật kiểm chứng phép tính, làm rõ dữ kiện và xử lý câu hỏi tiếp nối đều dùng thông tin này. Vì vậy phép đo tập trung vào hai truy vấn độc lập.

## Chạy phép đo D80

Dùng một thư mục báo cáo mới và môi trường Python của backend. Chạy ở gốc worktree.

~~~powershell
$workspace = "$HOME/.codex/vietlaw-v3"
$evidence = "$workspace/unified"
$python = "$workspace/04-execution/envs/backend/Scripts/python.exe"
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:CUDA_VISIBLE_DEVICES = '-1'
& $python -B -m research.v3.unified.retrieval_parallel --package "$evidence/stage-v3-final-005" --manifest-sha256 "d532a2d49528e66157dfe78933fd8bc6aade2fbe2dbe313e9cba34e790ce677e" --cases "$evidence/regrade-legal-final-003/d80_scoring_errata_3.jsonl" --cases-sha256 "904e18f02b567d74a25cc57b71ff02ac487561a24b59a4e60bed3379e951dea8" --rounds 4 --concurrency 1 4 --out "$evidence/ops-007/parallel/d80-paired.json"
~~~

Phép đo kiểm lại gói và dữ liệu D80 trước và sau. Mỗi mức đồng thời làm nóng bằng tám dạng bài, trộn thứ tự D80 với seed cố định, đo hai cấu hình trên cùng thứ tự và luân phiên cấu hình chạy trước. Kết quả so sánh toàn bộ gói căn cứ sau khi bỏ số đo thời gian, gồm thứ tự, nội dung, điều áp dụng, trích dẫn và quyết định trả lời. Báo cáo giữ P50, P95, thời gian mỗi vòng và số truy vấn học liệu đã dùng, bỏ, đi qua luồng tuần tự hoặc bỏ qua theo dạng bài.

Đầu vào dùng dạng bài đã gán nhãn D80. Số đo phản ánh truy xuất trên CPU cục bộ với kho luật và học liệu của gói 005. Gọi Qwen, chuẩn hóa qua HTTP và thời gian GPU cần các phép đo riêng.


## Kết quả cục bộ với gói 005

Hai lần đo trên Windows 11, Core i5-12450H đã đối chiếu 640 cặp gói căn cứ và cho 640 kết quả giống nhau. Bảng dưới dùng lần đo thứ hai, với hai vòng ở mỗi mức đồng thời và chờ truy vấn nền kết thúc trước khi chuyển cấu hình.

| Yêu cầu đồng thời | Số cặp | P50 tuần tự → song song | P95 tuần tự → song song |
|---:|---:|---:|---:|
| 1 | 160 | 173,39 → 171,14 ms | 279,70 → 260,81 ms |
| 4 | 160 | 509,28 → 500,79 ms | 762,12 → 709,56 ms |

P95 giảm 6,75% và 6,90%. Thời gian xử lý toàn bộ D80 chỉ giảm khoảng 1%. Mức bốn yêu cầu đồng thời vẫn vượt 500 ms trong môi trường đo này. Phép thử vẫn ở chế độ chạy riêng để có thể đối chiếu tiếp trên Linux và tải staging thật.

Báo cáo nằm ở unified/ops-007/parallel/d80-002.json trong thư mục điều phối. SHA-256 là 87914ff65d3a239270c0eccaa42859e69bff3ce97a5edc232cb5117232a01ab2.
