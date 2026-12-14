# Ghép kết quả D80

Công cụ đọc lần chạy P18 và C0–C4 từ một thư mục đã khóa, rồi tạo đầu vào cho bộ so sánh thống kê hiện có. Mỗi lần ghép xử lý một seed và ghi vào thư mục mới.

    python -B -m research.v3.unified.dev_matrix <thu-muc-thu-thap> --manifest-sha256 <SHA-256-da-doi-chieu> --output <thu-muc-ket-qua-moi>

## Tệp đầu vào

| Tệp | Nguồn |
| --- | --- |
| d80.dispatch.jsonl | Bản D80 gốc từ dev/d80.jsonl |
| d80.scoring.jsonl | Bản chấm đã khóa từ regrade-legal-final-003/d80_scoring_errata_3.jsonl. Giữ nguyên câu hỏi, ID, họ, dạng và ngày áp dụng |
| matrix.json | Mã băm của dữ liệu, danh tính giám khảo và mã băm của các tệp từng nhánh |
| P18/{manifest.json,report.json,observations.jsonl} | Bản sao nguyên byte từ thư mục results do modal_p18 tạo |
| P18/{reservation.json,binding.json,close.json} | Bản sao nguyên byte từ thư mục cha của results. Các biên nhận phải khớp lượt P18 đã hoàn tất và được Modal xác nhận dừng |
| P18/final.predictions.jsonl | Bản sao nguyên byte của P18/results/judge-predictions.jsonl |
| C0 đến C4 | Mỗi nhánh có runtime.json, observations.jsonl và các dự đoán đi kèm |
| Thư mục nhánh và các tệp <giai-đoạn>.{predictions.jsonl,grades.jsonl,summary.json} | Dự đoán định dạng Prediction và kết quả từ judge --dataset D80 --live trên bản chấm, cùng thứ tự catalog nguồn |

Các khóa trong matrix.json gồm version (2), phase (D80), seed, dispatch_sha256, cohort_sha256, judge và arms. Đối tượng judge chứa requested_model, observed_model và mảng corpus_sha256. Trong arms.P18, ghi mã băm dưới các khóa manifest, report, observations, reservation, binding, close và đối tượng final. Với C0–C4, ghi mã băm dưới các khóa runtime, observations, provenance và ba đối tượng draft, repair, final. Mỗi provenance.json phải có sáu mã băm P18 từ lúc thu dữ liệu. Mỗi đối tượng giai đoạn chứa mã băm predictions, grades và summary. Dùng null khi giai đoạn không phát sinh bản văn. Mọi mã băm dùng chữ thường, băm theo byte. Ma trận phiên bản 1 cần chạy lại từ dữ liệu thu cùng biên nhận gốc để đủ chứng từ.

## Biên nhận từ ứng viên

Tệp runtime.json ghi arm, repository, revision (40 chữ số hex), precision, seed, dispatch_sha256, origin (modal_l4), workspace (vietlawassist-research), environment, hai cờ boolean rag và postcheck, cùng adapter_sha256 và training_recipe (SFT hoặc RAFT-SFT, cùng null nếu chạy base). Ghi thêm base_weights_sha256, tokenizer_sha256, decoding_sha256, software_sha256, corpus_sha256, solver_sha256, prompt_sha256 và postcheck_sha256. Dùng mã băm JSON null cho cấu hình bị tắt.

Mỗi dòng observations.jsonl ứng viên ghi:

- id, family_id, mode, question_sha256, request_id, origin, simulation (false) và runtime_sha256.
- model_attempts, worker_container_id, observed_revision, observed_adapter_sha256. Lấy danh tính mô hình và adapter từ tiến trình phục vụ. Khi không gọi mô hình, đặt ba trường worker thành null.
- context_sha256 từ bằng chứng đã đóng gói sau cắt và solver_result_sha256 từ kết quả có cấu trúc. C2–C4 phải khớp từng ca. Dùng cùng giá trị xác định cho trạng thái rỗng trên cả ba nhánh.
- Hai cờ draft và repair cho biết có bản văn ở giai đoạn đó. Với giai đoạn có đầu ra, ghi draft_sha256, repair_sha256 hoặc final_sha256 bằng SHA-256 của bản ghi dự đoán do dev_release.json_bytes tuần tự hóa. Ghi mọi ca chạy trong kết quả cuối, kể cả ca gặp lỗi. Điểm còn mâu thuẫn hoặc thiếu đánh giá độc lập chặn việc ghép.

Công cụ tạo comparison-input.json theo hợp đồng ResearchInput. Tệp report.json chứa mã băm đầu vào, số ca theo giai đoạn, số ca theo dạng, chênh lệch thành công ghép theo họ và các phép kiểm định đã đăng ký và đề xuất ở seed 3407 nếu đủ bằng chứng. P18 hiện ghi bản cuối. Việc chấm bản nháp và bản sửa của P18 cần dữ liệu mà runner hiện tại chưa ghi.

Lưu mã băm matrix.json từ lần thu đã được đối chiếu. Kiểm tra biên nhận worker, ảnh triển khai và checkpoint trước khi ghép. Mã băm phát hiện thay đổi sau khi khóa. Tính xác thực của metadata phụ thuộc nguồn cung cấp biên nhận. Định dạng C0–C4 cần được xuất từ lần chạy thật, hiện có bài kiểm cục bộ cho việc ghép và các lỗi đầu vào.
