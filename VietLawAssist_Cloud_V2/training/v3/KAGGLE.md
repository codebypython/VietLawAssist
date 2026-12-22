# QLoRA-SFT và RAFT-SFT trên Kaggle

Quy trình dùng Qwen2.5-7B-Instruct tại revision a09a35458c702b33eeacc393d103063234e8bc28. C3 và C4 chạy bằng hai tiến trình Python riêng. C4 thêm tối đa hai đoạn nhiễu đã kiểm chứng bằng cùng nguồn và giữ nguyên đích trả lời. Hai cấu hình được đánh giá trên cùng validation sạch. Định dạng đầu ra chính là adapter safetensors.

## Chuẩn bị dữ liệu và khóa phiên bản trên CPU

Tạo thư mục export chứa bốn tệp UTF-8 JSONL đã chuẩn hóa NFC.

| Tệp | Nội dung mỗi dòng |
|---|---|
| train.jsonl / validation.jsonl | id, family_id, source_group, task, split, question, as_of, answer, context. context là một mảng gồm source_id, span, role (support hoặc distractor), text_sha256. Nếu có kết quả solver, bổ sung solver với result, version và verification_receipt SHA-256. |
| spans.jsonl | source_id, span và text. text_sha256 của từng trích dẫn tính trên byte UTF-8 của text. |
| verification.jsonl | id, row_sha256, deterministic_pass, judge_pass, judge_model, status. status là auto_verified hoặc spot_checked. row_sha256 tính bằng qlora.digest(row) trực tiếp trên đối tượng JSON của dòng train/validation. Hai cờ đều phải là true. |

Mẫu nhiều lượt có thể thêm mảng `messages` gồm các đối tượng `role` và `content`. Mảng xen kẽ vai trò `user` và `assistant`, mở đầu bằng `user`. Hai nội dung cuối phải trùng với `question` và `answer`. Biên nhận của mẫu này cần `conversation_verified: true` sau khi rà toàn bộ hội thoại. Mã băm `row_sha256` bao gồm cả `messages`. Các lượt trước được đưa vào prompt và tính trong giới hạn token. Loss được tính trên lời đáp cuối và một token kết thúc.

Giữ D80, T80 và S32 bên ngoài thư mục này. Đưa vào split SHA-256 đã khóa trước khi sinh câu hỏi. Kiểm tra báo cáo chống rò rỉ và đối chiếu 15–20% mẫu cùng ca xung đột trước khi gửi job. Với V1, mỗi dạng có 20 train và 4 validation. Với V2, mỗi dạng có 56 train và 8 validation. Nếu chạm giới hạn token, sửa lại bài và xác minh lại. Tệp đích giữ đầy đủ câu trả lời và căn cứ chính.

Từ thư mục gốc của mã nguồn, chạy Python 3.11 với transformers 4.51.3 và tokenizers 0.21.1. Truyền thư mục sáu tệp của tokenizer Qwen đã khóa và biên nhận đã đối chiếu.

~~~bash
python VietLawAssist_Cloud_V2/training/v3/kaggle_job.py freeze \
  --export "$EXPORT" --output "$BUNDLE" \
  --tokenizer "$TOKENIZER" --tokenizer-receipt "$TOKENIZER_RECEIPT" \
  --tokenizer-receipt-sha "$TOKENIZER_RECEIPT_SHA" \
  --split-sha "$SPLIT_SHA" --system-prompt "$PROMPT" \
  --data-version V1 --seed 23
~~~

Chạy tương tự với V2 và seed 3407. Hai seed lặp 3408 và 3409 thực hiện khi đủ quota. Giữ bundle_sha256 và source_sha256 in ra để đối chiếu khi chạy. Dùng nguồn C3/C4 chung từ một bundle. Bundle chứa token và ID nguồn của train/validation. Token có thể giải mã thành nội dung gốc, nên giữ bundle và thư mục export riêng tư.

## Thiết lập Kaggle một GPU

Dùng môi trường Linux Python 3.11 với wheel torch 2.5.1+cu124, bitsandbytes 0.45.5, peft 0.15.2, accelerate 1.6.0, transformers 4.51.3, tokenizers 0.21.1. Dùng safetensors 0.5.3 và NumPy 1.26.4 cho checkpoint, cùng Jinja2 3.1.6 để chạy bước freeze. Các wheel bù chênh lệch môi trường Kaggle giữa các image. Kiểm lại phiên bản và pip check trong môi trường riêng. Tắt bộ nhớ đệm tải wheel để giữ chỗ cho weights.

Chuyển mã nguồn đã ghim theo cấu trúc package. Phần chạy cần VietLawAssist_Cloud_V2/__init__.py, training/__init__.py (nếu có), toàn bộ training/v3/*.py, bundle và biên nhận quota. Có thể gắn 7 tệp weights/config đã đối chiếu lên input chỉ đọc theo BASE_FILES trong qlora.py. Khi chưa gắn weights, tùy chọn --fetch-base chỉ tải bảy tệp thuộc revision đã khóa và kiểm SHA-256 trước khi nhận từng tệp. Chừa ít nhất 2 GiB cho adapter, trạng thái optimizer và biên nhận. Tránh sao chép FP16 qua hai bộ nhớ đệm hoặc gộp adapter trong lượt huấn luyện.

Trước khi mở job GPU, dùng số giây quota Kaggle thực tế để lập biên nhận mới chứa các trường sau.

~~~json
{
  "plan": "3.0-plan.3",
  "provider": "kaggle-free",
  "evidence_sha256": "<sha256 bằng chứng hạn mức thật>",
  "bundle_sha256": "<sha256 bundle>",
  "issued_at": 0,
  "launch_before": 0,
  "weekly_quota_seconds": 0,
  "used_seconds": 0,
  "other_reserved_seconds": 0,
  "preflight_seconds": 0,
  "arm_seconds": {"C3": 0, "C4": 0}
}
~~~

Thay số 0 bằng số quan sát hoặc giới hạn thực tế. Hai mốc thời gian dùng Unix UTC. Mỗi job có giới hạn thời gian của arm trong Kaggle metadata và runner. Tính quỹ đang dùng, đang giữ và dự phòng của các lượt còn lại theo cùng một nguồn quan sát. Khi một lượt kết thúc, chuyển phần đã dùng vào used_seconds và đặt phần giữ riêng của lượt đó về 0. Nếu sắp hết hoặc đã qua phanh 80%, dừng mở job. Không dùng biên nhận tổng hợp từ dữ liệu giả.

Chạy probe C4 với --probe và một thư mục output mới trước lượt dài. Kiểm tra GPU, nhóm gradient LoRA, VRAM, một lượt validation trên mẫu dài nhất và khả năng tiếp tục sau khi khôi phục checkpoint. Probe đưa mẫu train dài nhất và mẫu có nhiều token đích nhất vào nhóm tám mẫu đầu. Sau khi ghi checkpoint, tiến trình giải phóng mô hình, nạp lại base, khôi phục adapter, optimizer, scheduler, scaler và các bộ sinh số ngẫu nhiên rồi chạy thêm một bước cập nhật. Cấp thời gian cho cả hai lượt nạp. Trước khi mở lượt dài, kiểm tra cả hai cờ gpu_probe và resume_verified, hai bản ghi gradient, VRAM cùng mã băm gói chạy. Checkpoint probe có lịch riêng và bị từ chối khi tiếp tục huấn luyện chính thức. Đặt timeout job probe bằng preflight_seconds. Dùng telemetry probe cho ước lượng số giây và kiểm lại quota trước khi nộp C3/C4. Không đưa checkpoint probe vào chấm điểm hoặc phát hành.

~~~bash
CUDA_VISIBLE_DEVICES=0 python "$CODE/VietLawAssist_Cloud_V2/training/v3/kaggle_job.py" run \
  --arm C3 --run-id "$RUN_ID" --base "$BASE" --output "$C3_OUTPUT" \
  --bundle "$BUNDLE" --bundle-sha "$BUNDLE_SHA" --source-sha "$SOURCE_SHA" \
  --quota-receipt "$QUOTA_RECEIPT" --quota-receipt-sha "$QUOTA_RECEIPT_SHA"
~~~

Lệnh C4 đổi arm và output bằng job riêng. Cả hai job nạp cùng weights cơ sở và khởi tạo LoRA từ cùng seed. Dùng output chưa tồn tại trong vùng ghi của phiên. Nếu cần tiếp tục, gắn checkpoint của cùng run, truyền --resume-sha với mã SHA-256 của MANIFEST.json và --original-quota-sha với mã biên nhận ban đầu. Giữ các đối số cấu hình và run ID, tạo thư mục output mới và cấp biên nhận quota mới cho lượt chạy lại. Runner tìm checkpoint dưới cả /kaggle/input và /kaggle/working, xác minh run ID và byte của từng tệp trước khi dùng.

## Đầu ra và lựa chọn ứng viên

run-receipt.json ghi loss, số token, gradient, VRAM đỉnh và tối đa hai checkpoint tốt nhất trên validation để chuyển sang D80. Sao lưu hai ứng viên với đầy đủ manifest, xác minh hash từ bản đọc lại. Chọn theo kết quả yêu cầu của kế hoạch P4 trước khi sử dụng adapter. Giá trị loss từ probe và smoke CPU chỉ kiểm đường chạy.
