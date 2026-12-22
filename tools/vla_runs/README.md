# Chạy thử nghiệm và quản lý dung lượng

Từ thư mục gốc Git, dùng Python của môi trường kiểm thử hiện có. Ví dụ PowerShell dưới đây đặt kết quả ở thư mục do người chạy chọn ngoài checkout. Dùng tên mới cho từng lượt.

~~~powershell
$run = Join-Path $env:LOCALAPPDATA ("VietLawAssist/runs/" + (Get-Date -Format "yyyyMMdd-HHmmss"))
python -B -m tools.vla_runs.managed_pytest --output $run -- -B -m pytest -q -p no:cacheprovider engine/tests/test_v31_legal_time.py
~~~

Nếu bộ hồi quy có trình chạy riêng, thay phần sau dấu `--` bằng `-B <đường-dẫn-runner.py> <tham-số-pytest>`. Trình quản lý cấp thư mục tạm mới và đặt TEMP, TMP, TMPDIR và basetemp trong đó. Ghi log, JUnit và biên nhận vào thư mục kết quả. Các đầu ra cần lưu của bộ thử nghiệm có thể dùng biến VLA_QA_EVIDENCE_DIR. Sau lượt pytest hoàn tất với mã 0 hoặc 1 và báo cáo hợp lệ, trình quản lý thu hồi dữ liệu tạm của chính lượt đó. Kiểm trường scratch_cleanup trong pytest-lifecycle.json. Khi phát hiện checkpoint, nhật ký, liên kết, lệnh bị gián đoạn hoặc báo cáo thiếu, hãy kiểm tra thư mục được giữ lại. Runner cũ gọi trực tiếp pytest sẽ tiếp tục dùng cách lưu cũ.

## Cache phụ thuộc

~~~powershell
python -B -m tools.vla_runs.tool_cache --offline npm -- config get cache
python -B -m tools.vla_runs.tool_cache --offline uv -- cache dir
python -B -m tools.vla_runs.frontend --frontend $freshFrontend --logs $newLogDir
~~~

Dùng một cache cho mỗi công cụ, hệ điều hành và kiến trúc. Có thể đặt VLA_TOOL_CACHE_ROOT. Cấu hình chỉ truyền cho tiến trình con. Bản dựng frontend yêu cầu snapshot mới có package-lock.json, chưa có node_modules và cache đã có đủ dependency. Giữ log cài đặt, kiểm thử, kiểm kiểu và build riêng. Nếu cần làm đầy cache, dùng cùng wrapper và lockfile trong môi trường có kết nối được cho phép.

## Gói đối chứng

~~~powershell
python -B -m tools.vla_runs.packet_preflight $catalogue --matrix-sha256 $matrixPin --revision $gitRevision --stage-sha256 $stagePin --controls-sha256 $controlsPin
~~~

Lấy mã băm mong đợi từ biên nhận đã xác minh độc lập. Có thể khóa thêm `--checkpoint LABEL=SHA256` và `--member MEMBER=SHA256`. Mã 0 cho phép tái dùng gói tại chỗ, mã 10 cho biết khác đầu vào và mã 2 báo chứng cứ lỗi. Không gộp lần chạy khác phiên bản. Giữ các mốc được dùng trong báo cáo, đối chứng và triển khai, gồm seed, log, cấu hình, đầu vào có mã băm, trọng số adapter và kết quả chấm. Chỉ thu hồi bản sao đã kiểm tra và không còn được tham chiếu. Các công cụ trên không xóa checkpoint cũ hay cấu hình tác vụ định kỳ.
