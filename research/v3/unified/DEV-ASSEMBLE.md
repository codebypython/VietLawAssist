# Đóng gói kết quả so sánh D80

Dùng công cụ này sau khi thu kết quả D80 thật trên Modal L4 và chấm bằng mô hình độc lập. Mỗi lần đóng gói xử lý một seed. Công cụ đọc biên nhận từ sáu nhánh P18 và C0–C4. Kết quả Oracle dùng riêng cho chẩn đoán truy xuất.

Truyền thư mục `results` do `modal_p18` tạo vào `--p18-results`. Giữ `reservation.json`, `binding.json` và `close.json` gốc ở thư mục cha. Thư mục `--variants` chứa các thư mục con `C0` đến `C4`. Mỗi nhánh giữ nguyên các tệp `runtime.json`, `observations.jsonl`, `provenance.json`, `final.predictions.jsonl` và bốn biên nhận `reservation.json`, `identity.json`, `close.json`, `collection.json` từ `dev_collect live`. Công cụ nhận ma trận phiên bản 3. Dùng đúng một app và một worker riêng cho mỗi nhánh, chờ xác nhận app đã dừng và số tác vụ bằng 0 trước khi mở nhánh tiếp theo. Bằng chứng trong `provenance.json` của cả năm nhánh phải có cùng sáu mã băm với lượt P18 được ghép. Nếu worker có bản nháp hoặc bản sửa, thư mục đó có thêm `draft.predictions.jsonl` hoặc `repair.predictions.jsonl`.

Chấm từng tệp dự đoán bằng `judge --live --dataset D80` với cùng bản câu hỏi đã hiệu đính, mô hình giám khảo và danh mục nguồn theo cùng thứ tự. Đặt đầu ra vào `--grades` theo cấu trúc `<nhánh>/<giai đoạn>/`. Với P18, đầu vào chấm là `results/judge-predictions.jsonl` và đầu ra ở `P18/final/`. Công cụ chấm ghi `grades.jsonl` và `summary.json` trong mỗi thư mục giai đoạn. Bản nháp và bản sửa có thể trả mã thoát 3 khi một số ca không phát sinh văn bản. Công cụ đối chiếu danh sách ca thiếu với biên nhận quan sát và vẫn yêu cầu đánh giá độc lập đầy đủ cho mọi ca đã phát sinh văn bản.

~~~powershell
python -B -m research.v3.unified.dev_assemble `
    --dispatch $dispatch --dispatch-sha256 $dispatchSha256 `
    --scoring $scoring --scoring-sha256 $scoringSha256 `
    --p18-results $p18Results --variants $variantRoot --grades $judgeRoot `
    --seed 3407 --judge-model $judgeModel --observed-judge-model $observedJudgeModel `
    --corpus-sha256 $legalSha256 --corpus-sha256 $academicSha256 `
    --output $newCollection
~~~

Truyền mã băm đã xác nhận của hai tệp D80, và một đối số `--corpus-sha256` cho mỗi danh mục theo thứ tự dùng với `judge --corpus`. Lấy `--observed-judge-model` từ trường `judge_model_observed` của các bản chấm thật.

Công cụ sao chép nguyên byte các tệp đầu vào rồi gọi `dev_matrix.assemble` để kiểm toàn bộ hợp đồng. Biên nhận mô phỏng, điểm chưa giải quyết, sai danh tính giám khảo, sai SHA-256, app chưa xác nhận dừng và giai đoạn thiếu đầu ra sẽ chặn việc tạo thư mục đích. Khi thành công, lệnh in SHA-256 của `matrix.json` và lưu kèm `comparison-input.json` cùng `report.json`. Để tái kiểm độc lập, dùng SHA-256 đã lưu với lệnh trong [hướng dẫn ghép D80](DEV-MATRIX.md). Biên nhận từ worker và giám khảo cần được lưu tại lần chạy thật để đối chiếu nguồn gốc với kết quả đóng gói.
