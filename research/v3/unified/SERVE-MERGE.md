# Gộp adapter VietLawAssist V3 vào Qwen 7B để phục vụ

Dùng Python 3.11 có PyTorch 2.5.1 và safetensors trong môi trường CPU của dự án. Chuẩn bị các tệp mô hình tại revision `a09a35458c702b33eeacc393d103063234e8bc28` và tokenizer đã qua cùng phép khóa dùng lúc huấn luyện. Đầu vào adapter là kết quả đã xác minh qua [hướng dẫn tiếp nhận adapter](DEV-ADAPTER.md). Chọn arm C3 hoặc C4 cùng seed khớp biên nhận. Các SHA-256 cần lấy từ hồ sơ đã khóa.

Chạy lệnh dưới đây từ worktree V3. Thư mục cha của đầu ra cần tồn tại. Chừa đủ dung lượng cho một bản sao trọng số 16-bit, cộng ít nhất 512 MiB cho tệp tạm. Các gói đầu vào được đọc tại chỗ.

~~~powershell
python -B -m research.v3.unified.serve_merge `
    --base $baseDirectory `
    --adapter-receipt $adapterReceipt --adapter-receipt-sha256 $adapterReceiptSha256 `
    --arm $selectedArm --seed $selectedSeed `
    --tokenizer $tokenizerDirectory --tokenizer-receipt $tokenizerReceipt `
    --tokenizer-receipt-sha256 $tokenizerReceiptSha256 `
    --output $newReleaseDirectory
~~~

Lệnh xác thực adapter và tokenizer, chép các shard gốc theo từng tệp và kiểm SHA-256 trong lúc chép. Mỗi khối hàng được cộng delta LoRA theo công thức `W + (alpha / rank) × B × A` ở FP32 rồi làm tròn một lần về BF16. Công thức áp dụng đúng cấu hình PEFT đã khóa với `alpha / rank = 2`. Các tensor ngoài phạm vi adapter giữ nguyên byte. Lệnh xác thực cấu trúc và mã băm của cả gói trước khi công bố thư mục đầu ra.

| Tệp | Nội dung |
|---|---|
| `model/` | Trọng số BF16, cấu hình và tokenizer để nạp cục bộ |
| `manifest.json` | Danh mục đã kiểm, chứa mã băm nguồn gốc adapter |
| `merge.json` | Biên nhận gồm arm, seed, mã băm tokenizer, số projection và mã băm trình gộp |

Ghi lại trường `merged_manifest_sha256` mà lệnh in ra. Dùng giá trị này cùng `model/` và `manifest.json` làm đầu vào của [bộ kiểm kê](SERVE-INVENTORY.md) và bước lượng tử hóa. Sau lỗi, lệnh không công bố thư mục chưa hoàn chỉnh và có thể chạy lại cùng đường dẫn. Nếu tiến trình bị dừng đột ngột và còn thư mục `.merging`, kiểm tra tiến trình gộp đã dừng rồi xóa thư mục giữ chỗ rỗng trước khi chạy lại.

Phép thử CPU tạo một Qwen nhỏ cùng một adapter LoRA, so từng trọng số sau làm tròn và chạy logits đối chiếu với PEFT. Mô hình đầy đủ, VRAM, chất lượng câu trả lời và quyết định giữa adapter rời, BF16 và AWQ cần qua các phép đo của mục 4.5.
