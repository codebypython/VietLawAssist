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
| C0 đến C4 | Mỗi nhánh có runtime.json, provenance.json, observations.jsonl và các dự đoán đi kèm |
| C0–C4/{reservation.json,identity.json,close.json,collection.json} | Bản sao nguyên byte bốn biên nhận do dev_collect live tạo theo từng nhánh |
| Thư mục nhánh và các tệp <giai-đoạn>.{predictions.jsonl,grades.jsonl,summary.json} | Dự đoán định dạng Prediction và kết quả từ judge --dataset D80 --live trên bản chấm, cùng thứ tự catalog nguồn |

Các khóa trong matrix.json gồm version (3), phase (D80), seed, dispatch_sha256, cohort_sha256, judge và arms. Đối tượng judge chứa requested_model, observed_model và mảng corpus_sha256. Trong arms.P18, ghi mã băm dưới các khóa manifest, report, observations, reservation, binding, close và đối tượng final. Với C0–C4, ghi mã băm dưới các khóa runtime, observations, provenance, reservation, identity, close, collection và ba đối tượng draft, repair, final. Mỗi provenance.json phải có sáu mã băm P18 từ lúc thu dữ liệu. Mỗi đối tượng giai đoạn chứa mã băm predictions, grades và summary. Dùng null khi giai đoạn không phát sinh bản văn. Mọi mã băm dùng chữ thường, băm theo byte. Ma trận phiên bản 1 hoặc 2 cần được đóng gói lại từ kết quả thu có đầy đủ biên nhận gốc.

## Biên nhận từ ứng viên

Tệp runtime.json ghi arm, repository, revision (40 chữ số hex), precision (bf16), seed, dispatch_sha256, origin (modal_l4), workspace (vietlawassist-research), environment (vla-v3-research), hai cờ boolean rag và postcheck, cùng adapter_sha256 và training_recipe (SFT hoặc RAFT-SFT, cùng null nếu chạy base). Ghi thêm base_weights_sha256, tokenizer_sha256, decoding_sha256, software_sha256, corpus_sha256, solver_sha256, prompt_sha256 và postcheck_sha256. Dùng mã băm JSON null cho cấu hình bị tắt.

Bốn biên nhận phải ràng buộc cùng một lượt và cùng các tệp đã băm.

- reservation.json ghi app có tên vietlaw-d80-research- nối với owner_tag 32 chữ số hex, workspace nghiên cứu, môi trường nghiên cứu, SHA-256 inventory đã đăng ký, danh tính dự kiến, chi phí đã ghi nhận, số dư kiểm trước khi chạy và thời hạn tối đa 7.200 giây. Khoản dự trù là 0,25 USD cộng thời lượng tính theo 1,10 USD mỗi giờ.
- identity.json ghi ID app, ID tác vụ, mã băm trọng số, tokenizer, giải mã, phần mềm và adapter thực nạp. Ma trận đối chiếu biên nhận với cấu hình và các lượt gọi đã ghi.
- close.json phải khớp tên, nhãn, ID app, workspace và môi trường. Modal phải xác nhận đã dừng và số tác vụ bằng 0 trong thời hạn. Đối chiếu chi phí đầu lượt, cuối lượt và chênh lệch. Ngưỡng dừng mở lượt mới là 16,808 USD. Dùng app và worker riêng cho mỗi nhánh. Các lượt nghiên cứu phải diễn ra tuần tự sau khi P18 dừng.
- collection.json khóa mã băm provenance, runtime, observations, các dự đoán và ba biên nhận Modal. Số ca, lượt gọi, phản hồi HTTP, giai đoạn đầu ra và nguồn câu trả lời phải khớp từng bản ghi. C0–C4 cùng gói ứng dụng đã khóa. C0 và C1 cùng biên nhận đầu vào trực tiếp. C3 và C4 có biên nhận adapter riêng.

Mỗi dòng observations.jsonl ứng viên ghi:

- id, family_id, mode, question_sha256, request_id, origin, simulation (false) và runtime_sha256.
- model_attempts, danh sách attempts, worker_container_id, observed_revision, observed_adapter_sha256 và observed_adapter_config_sha256. Mỗi lần thử có thứ tự, mã băm prompt và đầu ra, số token, lý do dừng và thời gian. Khi không gọi mô hình, đặt bốn trường danh tính worker thành null.
- context_sha256 từ bằng chứng đã đóng gói sau cắt và solver_result_sha256 từ kết quả có cấu trúc. C2–C4 phải khớp từng ca. Dùng cùng giá trị xác định cho trạng thái rỗng trên cả ba nhánh.
- Hai cờ draft và repair cho biết có bản văn ở giai đoạn đó. Với giai đoạn có đầu ra, ghi draft_sha256, repair_sha256 hoặc final_sha256 bằng SHA-256 của bản ghi dự đoán do dev_release.json_bytes tuần tự hóa. Ghi mọi ca chạy trong kết quả cuối, kể cả ca gặp lỗi. Điểm còn mâu thuẫn hoặc thiếu đánh giá độc lập chặn việc ghép.

Công cụ tạo comparison-input.json theo hợp đồng ResearchInput. Tệp report.json chứa mã băm đầu vào, số ca theo giai đoạn, số ca theo dạng, chênh lệch thành công ghép theo họ và các phép kiểm định đã đăng ký và đề xuất ở seed 3407 nếu đủ bằng chứng. P18 hiện ghi bản cuối. Việc chấm bản nháp và bản sửa của P18 cần dữ liệu mà runner hiện tại chưa ghi.

Lưu mã băm matrix.json từ lần thu đã được đối chiếu. Việc ghép kiểm tính toàn vẹn và nhất quán của các biên nhận đã lưu. Nguồn của danh tính worker, ảnh triển khai và checkpoint vẫn là các lần đo trên Modal và nhật ký gốc.
