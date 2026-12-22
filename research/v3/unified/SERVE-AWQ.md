# Xuất bản AWQ cho VietLawAssist V3

Quy trình này dùng cho ứng viên C3 hoặc C4 đã được chọn theo mục 4.5. Đầu vào gồm thư mục Qwen2.5-7B-Instruct hợp nhất BF16 hoặc FP16, manifest do công cụ hợp nhất tạo, biên nhận adapter và cùng gói huấn luyện V2 đính với biên nhận đó. Dùng các mã SHA-256 đã lưu lúc tạo từng biên nhận. Công cụ kiểm lại mọi đầu vào trước khi nạp mô hình. [Hợp nhất trọng số](SERVE-MERGE.md) · [Kiểm tra trọng số phục vụ](SERVE-INVENTORY.md)

## Hiệu chuẩn ngoại tuyến

Từ worktree dự án, đặt các biến đường dẫn và mã băm theo bản đã chọn. Ví dụ dưới đây chạy trong Bash với một tiến trình Python từ môi trường dự án.

~~~bash
merge_args=(
  --merged "$MERGED/model"
  --merged-manifest "$MERGED/manifest.json"
  --merged-sha256 "$MERGED_SHA256"
  --adapter-receipt "$ADAPTER_RECEIPT"
  --adapter-sha256 "$ADAPTER_RECEIPT_SHA256"
  --bundle "$APPROVED_BUNDLE"
  --arm "$SELECTED_ARM"
  --seed "$SELECTED_SEED"
)
python -B -m research.v3.unified.serve_awq calibration \
  "${merge_args[@]}" --output "$CALIBRATION_JSON"
~~~

Lệnh in SHA-256 của biên nhận hiệu chuẩn để dùng ở bước sau. Mỗi dạng bài đóng góp 16 họ tình huống riêng biệt trong tập train, tổng cộng 128 mẫu. Thứ tự được xác định bằng SHA-256 của seed, nhánh, dạng bài, họ và mã dòng. AutoAWQ nhận các token ID có sẵn của nhánh đã chọn và ghép thành khối 2.048 token. Biên nhận ghi số khối, phần đuôi AutoAWQ bỏ qua và mã băm thứ tự token. Tập validation và các bộ D80, T80, S32 nằm ngoài đầu vào hiệu chuẩn. Biên nhận không chứa câu hỏi, lời giải hoặc token ID.

## Lượng tử hóa

Dùng Linux và một GPU CUDA 12.4 trong môi trường chạy riêng. Dùng chính các bản AutoAWQ 0.2.8 và Transformers 4.47.1 mà trình xuất V2 dùng, cùng PyTorch 2.5.1+cu124 của khóa huấn luyện V3 và Tokenizers 0.21.1. AutoAWQ 0.2.8 được công bố dưới dạng source distribution, SHA-256 là `2fe6af5cbb27496113a3befaa97761b8b43ea9b6685ba5209d0ed2766c5e8dc6`. Khi chuẩn bị môi trường, khóa các phiên bản phụ thuộc, chạy `python -m pip check` và lưu bản khóa cùng biên nhận. Biên nhận lượng tử hóa tự ghi phiên bản của Accelerate, Datasets, Hugging Face Hub, Safetensors, Triton và Zstandard đang thực thi. [Phiên bản AutoAWQ](https://pypi.org/project/autoawq/0.2.8/) · [Mã AutoAWQ 0.2.8](https://github.com/casper-hansen/AutoAWQ/tree/v0.2.8)

Dùng bản hợp nhất cục bộ đã tải đầy đủ. Mô hình được nạp FP16 lên RAM, sau đó AutoAWQ chuyển từng lớp sang GPU, dùng một mẫu song song và giới hạn phần chia tính scale ở 256 MiB. Đo bộ nhớ thực tế của máy cấp phát trước khi dùng kết quả tính chi phí. Tệp đầu ra nằm trong thư mục mới trên cùng ổ đĩa với thư mục tạm, dung lượng cần đủ để giữ nguyên cả bản hợp nhất và trọng số AWQ xuất xong. Tuân thủ quota và trần ngân sách của kế hoạch trước khi mở lượt GPU.

~~~bash
CUDA_VISIBLE_DEVICES=0 python -B -m research.v3.unified.serve_awq quantize \
  "${merge_args[@]}" --calibration-sha256 "$CALIBRATION_SHA256" \
  --output "$NEW_AWQ_RELEASE"
~~~

Cấu hình xuất dùng GEMM 4 bit, nhóm 128 và zero point. Công cụ giữ nguyên tokenizer, chat template và cấu hình sinh từ bản hợp nhất, cập nhật dtype FP16 cùng cấu hình lượng tử hóa do AutoAWQ ghi. Thư mục đích chỉ xuất hiện sau khi toàn bộ trọng số vượt qua bộ xác minh. Lệnh in mã băm của `manifest.json`. Một thư mục khóa ngăn hai lần xuất chạy đồng thời vào cùng đích. Sau khi tiến trình bị ngắt cứng, xác nhận không còn tiến trình ghi trước khi dọn khóa của lượt đó.

| Tệp | Nội dung |
|---|---|
| `model/` | Trọng số Safetensors và cấu hình phục vụ |
| `manifest.json` | Mã băm và kích thước hiện vật, mã băm bản hợp nhất và biên nhận hiệu chuẩn |
| `calibration.json` | Nguồn, thứ tự mẫu và số token hiệu chuẩn |
| `quantization.json` | Phiên bản công cụ, thiết bị, cấu hình lượng tử và mã băm đầu ra |

Bước tiếp theo theo mục 4.5 là so bản AWQ với bản 16 bit theo cùng adapter trên tập phát triển. Xác nhận vLLM nạp đúng mã băm và đo độ trễ, VRAM, thông lượng cùng chất lượng trước khi chọn cấu hình staging. Kiểm thử hiện tại dùng dữ liệu tổng hợp và mô phỏng lời gọi GPU. Giá trị VRAM, tốc độ và chất lượng của bản AWQ còn cần đo bằng trọng số thật.
