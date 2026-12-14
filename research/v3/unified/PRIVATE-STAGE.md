# Kiểm thử staging qua RPC riêng trên Modal

Dùng một gói preflight có hash đã ghi độc lập. Môi trường chạy là workspace **vietlawassist-research** và environment **vla-v3-staging**. App tạm chỉ đăng ký một hàm RPC CPU và một lớp RPC L4. Giao diện được kiểm bằng ASGI trong hàm CPU. Mỗi lượt tạo một thư mục trạng thái riêng trên Volume staging để kiểm tra đăng nhập, lưu và đọc lại lịch sử. Mọi tài khoản và câu hỏi đều do kịch bản tạo.

## Chạy cục bộ

Tạo lại gói staging từ tài liệu [Chuẩn bị bản V3](STAGING.md). Dùng đường dẫn bộ tokenizer đã kiểm SHA-256. Nếu môi trường backend Windows thiếu thư viện tokenizer, thêm thư mục package từ môi trường tokenizer đã chuẩn bị.

```powershell
$coord = 'C:/Users/kien1/.codex/vietlaw-v3'
$python = "$coord/04-execution/envs/backend/Scripts/python.exe"
$env:PYTHONPATH = "$coord/03-knowledge/envs/tokenizer-cpu/Lib/site-packages"
& $python -B -m research.v3.unified.modal_stage local --package $package --sha256 $manifestSha --cohort 10 --rounds 5 --out $report
```

Kịch bản mở cổng đăng nhập thật từ gói đã băm và chạy năm đợt song song với 10 tài khoản giả. Hai tài khoản gửi câu khác nhau với cùng mã yêu cầu. Kịch bản mở lại ứng dụng từ tệp SQLite snapshot để kiểm tra phiên và câu đã xác nhận. Mỗi lượt thử cục bộ dùng thư mục tạm. Phép đo này chỉ kiểm giao thức, ghi dữ liệu và phục hồi.

## Khóa lượt staging Linux

Tạo danh mục đầy đủ các wheel được dùng trên Linux x86_64 Python 3.11 với tên và phiên bản cố định, mỗi gói phải có một hoặc nhiều SHA-256. Lấy các gói trực tiếp từ `webroot/requirements.txt` trong gói đã xác minh. Có thể dùng `uv pip compile --generate-hashes --python-version 3.11 --python-platform x86_64-manylinux_2_28 --no-header --no-annotate` để lập danh mục ban đầu. Chốt riêng điều kiện hệ điều hành nếu bộ giải sinh marker trong tệp. Hàm dựng kiểm tra hash tệp trước khi chạy `pip install --require-hashes --only-binary=:all:` và `pip check`. Dùng base image Python 3.11 slim-bookworm có digest từ registry và Volume staging riêng đã cấp sẵn.

Tệp khóa dùng cấu trúc sau. Thay phần ký hiệu trong ngoặc nhọn bằng thông tin đã xác minh. Tạo tệp cạnh gói, bên ngoài `webroot/`.

```json
{
  "schema": "vietlaw-private-stage-v1",
  "manifest_sha256": "<SHA256 manifest.json>",
  "workspace": "vietlawassist-research",
  "environment": "vla-v3-staging",
  "volume": "vla-v3-stage-<12 ký tự hex>",
  "volume_id": "vo-<ID xác minh trong environment staging>",
  "cpu_image": "python:3.11-slim-bookworm@sha256:<digest Linux>",
  "linux_requirements_sha256": "<SHA256 tệp khóa Linux>",
  "runner_sha256": "<SHA256 modal_stage.py>",
  "verifier_sha256": "<SHA256 stage_bundle.py>",
  "gpu": {
    "model": "Qwen/Qwen2.5-7B-Instruct-AWQ",
    "revision": "b25037543e9394b818fdfca67ab2a00ecc7dd641",
    "image": "vllm/vllm-openai@sha256:8672d9356d4f4474695fd69ef56531d9e482517da3b31feb9c975689332a4fb0",
    "worker_sha256": "db7c806a41068a96ec74ad68e800442b0237e1cc280464701ea8cea02a26c6f6",
    "adapter_id": null
  }
}
```

Ghi hash chính xác của tệp khóa. Lệnh `check` kiểm gói, mã chạy, bộ kiểm gói, model và danh mục phụ thuộc cục bộ. Lệnh `live` dành cho profile staging trên Modal SDK 1.7.0. Chỉ dùng số dư đã kiểm tra hiện tại. Workspace được xác minh lại bằng phiên đang đăng nhập. Modal kiểm tra metered cost trước khi tạo app và trước khi gọi L4. Ứng dụng dừng mở job mới tại 16,808 USD. Lượt thử dự phòng 0,30 USD cho bước dựng, lưu trữ và truyền dữ liệu. Thời hạn tối đa là 2.400 giây.

```powershell
$common = @('--package', $package, '--sha256', $manifestSha, '--lock', $lock, '--lock-sha256', $lockSha, '--linux-requirements', $linuxRequirements)
& $python -B -m research.v3.unified.modal_stage check @common
& $modalPython -B -m research.v3.unified.modal_stage live @common --credits-left $creditsLeft --cohort 2 --rounds 1 --out $trialDirectory
```

Ghi lại `reservation.json`, `result.json` và `teardown.json`. Mục `explicit_stop_confirmed` phải là `true` sau khi app vào được phạm vi thực thi. Khi máy điều phối mất kết nối, Modal dừng app attached. Bộ giải ngừng nhận lượt mới nếu thời gian còn lại không đủ. Chỉ ghi số liệu theo lượt, không ghi câu trả lời, mật khẩu hay cookie. Snapshot tổng hợp ở thư mục theo lượt trên Volume để có thể kiểm riêng khi cần.

Lượt private thử tám dạng trên API, sau đó đo nhiều tài khoản trong phạm vi giới hạn. Cần nghiệm thu trình duyệt, dữ liệu giữ kín, chất lượng lời giải và số cold start theo kế hoạch bằng các phép thử riêng. Lượt này dùng Qwen AWQ gốc đã khóa. Kết quả lưu `acceptance_evidence=false`.
