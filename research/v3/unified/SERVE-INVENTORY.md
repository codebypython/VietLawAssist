# Kiểm kê trọng số Qwen2.5-7B-Instruct phục vụ VietLawAssist V3

Dùng Python 3.11 trở lên trong worktree V3. Lệnh đọc gói Hugging Face cục bộ, kiểm tra cấu trúc rồi băm toàn bộ nội dung từng tệp. Nó không nạp trọng số vào PyTorch hoặc cần GPU và Internet. Chạy trên thư mục đã ngừng ghi. Bước gộp adapter và bước lượng tử hóa dùng chung bộ kiểm này.

## Tạo danh mục khi đóng gói

Gói 16-bit phải dùng revision gốc `a09a35458c702b33eeacc393d103063234e8bc28`. Hãy dùng SHA-256 từ biên nhận adapter đã chọn.

~~~powershell
python -B -m research.v3.unified.serve_inventory build `
    --model $mergedDirectory --manifest $mergedManifest --format merged-16bit `
    --adapter-receipt-sha256 $adapterReceiptSha256
~~~

Khi dùng AWQ, điền SHA-256 đã xác nhận của danh mục 16-bit và biên nhận hiệu chuẩn.

~~~powershell
python -B -m research.v3.unified.serve_inventory build `
    --model $awqDirectory --manifest $awqManifest --format awq `
    --merged-manifest-sha256 $mergedManifestSha256 --calibration-sha256 $calibrationSha256
~~~

Lệnh in SHA-256 của danh mục. Ghi giá trị này vào biên nhận công bố hoặc hồ sơ cấu hình đã khóa. Đặt danh mục ở ngoài thư mục trọng số, trên NTFS hoặc hệ thống tệp hỗ trợ hard link để xuất bản nguyên tử. Lệnh từ chối ghi đè danh mục hiện có.

## Xác minh bản sao trước khi nạp

~~~powershell
python -B -m research.v3.unified.serve_inventory verify `
    --model $checkedModelDirectory --manifest $manifest `
    --manifest-sha256 $independentExpectedManifestSha256
~~~

Lệnh dựng lại danh mục và yêu cầu toàn bộ byte trùng với danh mục đã khóa. Có thể gọi trực tiếp trong Python bằng `write(root, manifest, format=..., lineage=...)` và `verify(root, manifest, manifest_sha256)`.

- Cấu hình phải khớp Qwen2.5 7B, gồm 28 lớp, chiều ẩn 3.584, kích thước trung gian 18.944, 28 đầu attention, 4 đầu KV và 152.064 token.
- Gói 16-bit phải có đủ 339 tensor trọng số hoặc bias ở cùng kiểu FP16 hoặc BF16. Gói AWQ phải có đúng cấu trúc AutoAWQ GEMM 4-bit, nhóm 128, zero point bất đối xứng, phép chiếu `qweight`, `qzeros`, `scales` đúng kích thước và trọng số còn lại ở FP16.
- Dùng một tệp `model.safetensors` hoặc các shard có chỉ mục hợp lệ. Bộ kiểm đối chiếu vị trí vật lý của từng tensor, tổng byte của chỉ mục, phạm vi tensor liền mạch và toàn bộ mã băm. Gói không nhận mã Python, pickle hoặc liên kết đến tệp khác.
- Giữ nguyên `tokenizer.json`, `tokenizer_config.json` và `generation_config.json` của revision đã khóa. Có thể giữ thêm `merges.txt` và `vocab.json` theo cặp, giấy phép Apache-2.0 hoặc metadata tokenizer chuẩn Hugging Face nếu khớp nội dung đã khóa.

Đối chiếu SHA-256 của adapter và biên nhận hiệu chuẩn với hồ sơ gốc trong luồng gộp hoặc lượng tử hóa. Phép kiểm danh mục xác nhận cấu trúc và nội dung của hiện vật. Chất lượng giải đề, VRAM, độ trễ và quyết định cấu hình vẫn theo các phép đo ở mục 4.5 và 5 của kế hoạch.

Kiểm thử CPU đã tái tạo gói nhiều shard và một tệp cho cả hai định dạng. Tên tensor và tổng 15.231.233.024 byte của gói 16-bit đã khớp chỉ mục công khai đúng revision. Cần kiểm tiếp trên trọng số 7B thực tế sau khi có adapter đã chọn.
