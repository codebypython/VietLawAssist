# Execution · kiểm chứng CPU

Làm việc trong cây tích hợp V3, với Python 3.11 riêng. Nguồn chuẩn là 3.0-plan.2. Kiểm cả kế hoạch, biên nhận và Git trước khi tiếp tục. Các lệnh dưới đây dùng PowerShell. Thay `003` bằng số attempt mới chưa dùng.

~~~powershell
$v = Join-Path $HOME '.codex/vietlaw-v3'
$e = Join-Path $v '04-execution'
$py = Join-Path $e 'envs/backend/Scripts/python.exe'
$qa = Join-Path $e 'artifacts/QA/001/tools/Scripts/python.exe'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:VIETLAW_AUTO_SPAWN_DAEMON='0'
$env:CUDA_VISIBLE_DEVICES='-1'
$env:HF_HUB_OFFLINE='1'
$env:TRANSFORMERS_OFFLINE='1'
$env:VLA_PLAN_DIR=Join-Path $v '02-planning'
git status --short --branch
& $py -B -m research.v3.execution.evidence $v
& $qa -B -m pytest -q -p no:cacheprovider engine/tests/v3_execution
& $qa -B -m research.v3.execution.rehearsal $v --attempt 003
~~~

- `evidence` kiểm lại digest kế hoạch, 29 tệp, 42 tệp kiểm toán, cây biên nhận và tổ tiên Git. Chỉ mục cục bộ giúp phát hiện thay đổi. SHA không chứng thực danh tính người ký. Trước mỗi hành động, đối chiếu thêm HEAD với STATE, tình trạng thu hồi và bằng chứng bên ngoài.
- `baseline` kiểm P18, F, 309 tệp, ba ngoại lệ và mã worker riêng. Không mở DB người dùng. `profiles` xác minh bốn cấu hình corpus ở chế độ chỉ đọc. `legacy` phân loại log lịch sử. `preconditions` chỉ ghi nhận điều kiện thiếu. Nếu đã có sự kiện hoặc gói dữ liệu, phải chuyển sang kiểm tiếp nhận.
- `rehearsal` dùng dữ liệu giả, kiểm 17 nhóm ca, khóa tệp nguồn, chạy bộ kiểm thử, mô phỏng quyền dùng tài nguyên và khôi phục bài toán đồ chơi trên CPU. `recovery` kiểm phục hồi cục bộ bằng khóa dùng một lần và cơ sở dữ liệu giả. Không tái dùng bản sao hoặc khóa diễn tập cho tài sản thật.
- `intake` nhận bằng chứng đã được kiểm tra độc lập qua `Evidence`. Đọc lại luồng của cả hai chủ sở hữu bằng `read_events` ngay trước từng thao tác. Truyền thời gian UTC hiện tại và hàm lấy lại bằng chứng còn hiệu lực của từng gói cho `authorize`. Việc nhận bản thực còn cần tích hợp xác thực chữ ký, quyền, phiên bản luật, chỉ mục, kiểm token và báo cáo. Không dùng fixture trong test cho mục đích này.
- Mô phỏng `meter` không cấp quyền GPU. Trước mỗi lần chạy thật cần đối soát nhà cung cấp, cấp phép có phạm vi, kiểm quota và dừng job khi trạng thái thay đổi. Xác minh checkpoint thật và tính tái lập trong E08. Giữ D80, T80, S32 và key theo phân quyền của 03.
- `artifacts/QA/001/verified.json` giữ từng lượt kiểm thử web, kể cả lỗi. Hai kịch bản trông đợi không gọi worker mâu thuẫn với cờ `model_first` ở campus. Giữ kiểm thử cũ và đối chiếu hành vi sau E05. Khi chạy lại trình duyệt, dùng bản sao dùng một lần vì `portal_audit.py` tạo ảnh dưới `docs`.

Các kiểm thử cục bộ không cho phép đổi website, huấn luyện, chuyển dữ liệu, triển khai hoặc phê duyệt phát hành. Đọc `04-execution/CHECKPOINT.md` và `BLOCKERS.md` để biết bằng chứng và điều kiện tiếp tục.
