# Worker nghiên cứu D80 trên Modal L4

Worker Python dùng vLLM 0.6.6.post1 và Qwen2.5-7B-Instruct BF16 trên một GPU L4. C0–C4 và nhánh nhận căn cứ chuẩn dùng chung ảnh, tokenizer, giới hạn cửa sổ, chính sách giải mã và ba seed đã đăng ký. C0–C2 nhận base. C3 và C4 lần lượt nạp adapter từ hai checkpoint đã đăng ký.

## Đăng ký trong ứng dụng nghiên cứu

Điều phối tạo ứng dụng Modal riêng có thời hạn trong môi trường vla-v3-research. Kiểm lại workspace, điều kiện cấp L4, hạn mức Modal và thời lượng trước khi mở lượt chạy.

```python
from research.v3.unified import dev_worker

worker_cls = dev_worker.register(
    app, modal,
    inventory_path=inventory_path,
    inventory_sha256=inventory_sha256,
    expires=expires_at_unix_seconds,
)
with app.run(environment_name="vla-v3-research", detach=False):
    worker = worker_cls()
    identity = worker.identity.remote()
    observed = worker.generate.remote(request_id, 1, messages, 2048, 3407)
```

Khi dùng adapter, truyền thêm thư mục checkpoint cùng SHA-256 của adapter_model.safetensors và adapter_config.json bằng các trường adapter_dir, adapter_sha256 và adapter_config_sha256. Công cụ đối chiếu cả hai tập tin trước đăng ký và trong worker. vLLM nạp adapter, xác nhận ID đang giữ trong bộ nhớ và gắn đúng LoRARequest cho từng lượt. Định danh tiến trình dùng Task ID do Modal cung cấp.

Ảnh tải đúng 11 tệp theo revision a09a35458c702b33eeacc393d103063234e8bc28. Worker kiểm lại byte của từng tệp, kích thước, danh sách shard, phiên bản phần mềm cùng kiến trúc GPU trước khi phục vụ. Danh tính trả về chứa mã băm riêng cho base, tokenizer, cấu hình giải mã và phần mềm cùng checksum adapter đã kiểm. Mã băm base gồm bốn shard, config, generation config và index. Mã băm tokenizer gồm tokenizer JSON, tokenizer config, merges và vocab. Hai tập checksum dùng đối tượng inventory đã sắp khóa, JSON UTF-8 và phân cách thu gọn.

Mỗi lượt dùng tokenizer của chính vLLM để áp dụng chat template với generation prompt. Giới hạn gồm tối đa 2.048 token sinh và tổng 8.192 token. Seed hợp lệ gồm 3407, 3408 và 3409. Kết quả có finish_reason, token prompt và token đã sinh. Khi chỉ còn dưới 150 giây trước cuối lease, worker từ chối lượt mới. Deadline phải chừa đủ thời gian tải ảnh, khởi động và gọi suy luận. Sau khi kết thúc, điều phối dừng ứng dụng và đối chiếu chi phí.

Mã băm mô tả tệp đã kiểm và runtime tự báo cáo tại tiến trình Modal. Kết quả chạy SDK cục bộ kiểm wiring đăng ký. Vẫn cần thực thi trên L4 để đo thời gian khởi động, xác minh lệnh nạp adapter và kiểm độ ổn định của BF16.
