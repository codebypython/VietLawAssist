# Huấn luyện V2 trên một GPU T4 của Modal

Bộ công cụ tái lập lượt nghiên cứu C3/C4 trên `vietlawassist-research`, môi trường `vla-v3-research`. Chạy từ checkout V3 với Python 3.11. Lệnh gọi Modal cần SDK 1.7.0 và profile nghiên cứu đã được cấu hình tại máy. Dùng đường dẫn tới gói V2 đã rà, khóa wheel CUDA 12.4, hồ sơ ngân sách của kỳ hiện tại và thư mục ghi bằng chứng riêng.

Tệp `modal_train.py` giữ nguyên byte của worker đã chạy. SHA-256 là `15f31d7dff97f9ff1244d95d492edbfb774afd3712c938fbd659cb40bb5bae9d`. Worker xác minh V2, seed 3407, nguồn huấn luyện, wheel, phiên bản Qwen, một T4 và CUDA 12.4 trước khi chạy. Nó chạy trong tiến trình Python độc lập và dùng thư mục thực dưới `/tmp`. Ứng dụng ghi các checkpoint đã hoàn thành sang Modal Volume và lưu mã băm từng tệp. Một checkpoint có thể được giữ ngay cả khi tiến trình điều phối mất kết nối.

## Xác minh phép thử và chuẩn bị lượt huấn luyện

Phép thử dùng C4, biên nhận thu Oracle đủ 80 ca và bằng chứng ứng dụng đã dừng. Mỗi lượt upload được cấp một mã chủ phiên riêng. Khi tính dự toán C3/C4, cung cấp SHA-256 job ghi trước khi gửi, SHA-256 phép thử từ log hoặc RPC đã đối chiếu, hồ sơ thời gian và số USD thực có thể dành cho hai lượt. Tệp đầu ra mới và được in mã băm.

~~~powershell
python -B -m research.v3.unified.modal_t4.verify_modal_probe --job $probeJob --job-sha $probeJobSha --result $probeResult --probe-sha $probeArtifactSha --bundle $bundle --timing-profile $timingProfile --provider-limit 10800 --available-usd $availableUsd --out $verified
~~~

Tạo thư mục đầu ra trước. Dùng cùng `$runId` với phép thử đã xác minh và kiểm tra cấu hình ngoại tuyến trước. Lượt `probe` dùng `--phase probe --arm C4` với đường dẫn và mã băm biên nhận Oracle. Lượt `train` dùng `--phase train --arm C3` hoặc `C4` với kết quả phép thử đã xác minh. Thời hạn của từng cấu hình phải đủ theo dự toán đã ghi nhận.

~~~powershell
$modalArgs = @('--run-id',$runId,'--arm','C3','--phase','train','--seconds',$seconds,'--prerequisite',$verified,'--pin',$verifiedSha,'--bundle',$bundle,'--wheel-lock',$lock,'--output-root',$results)
python -B -m research.v3.unified.modal_t4.launch validate @modalArgs
~~~

## Khởi chạy và thu bằng chứng

Dùng đúng profile và environment nghiên cứu. Lệnh `validate` chạy cục bộ và không cấp GPU. Lệnh `launch` mở job thực sau khi đối chiếu ví và xác nhận mọi app nghiên cứu đã dừng. Ngân sách giữ trần 21,01 USD, ngưỡng dừng mở lượt mới 16,808 USD, phần dự phòng D80 2,45 USD và phần chi phí cũ chưa cập nhật do người điều phối khai báo. Đặt `$reservedUsd` theo khoản cần giữ chỗ trên biên nhận gần nhất. Mở từng lượt tuần tự, duy trì tiến trình điều phối và giữ stdout, stderr. Đối chiếu lại trạng thái app và số liệu tính phí khi kết thúc mỗi lượt.

~~~powershell
$env:MODAL_PROFILE = 'vietlawassist-research'
$env:MODAL_ENVIRONMENT = 'vla-v3-research'
python -B -m research.v3.unified.modal_t4.launch launch @modalArgs --wallet $wallet --reserved-usd $reservedUsd
~~~

Giữ các tệp `job.json`, `app.json`, `call.json`, `local.json`, `rpc.json`, biên nhận ngân sách trước và sau lượt, cùng `result` và `readback.json`. Khi ứng dụng đã đóng và có đủ RPC, biên nhận ngân sách và định danh đầu vào, có thể chạy lại bước tải kết quả theo đúng đường dẫn job cũ mà không mở GPU. Dùng biên nhận readback và mã băm đã xác minh để nhập adapter vào D80.

~~~powershell
python -B -m research.v3.unified.modal_t4.launch retrieve --target $jobFolder
~~~

Nếu client mất kết nối trước khi ghi đủ biên nhận, kiểm tra app đúng ID và mã chủ phiên trong CLI Modal, đối chiếu checkpoint trên Volume và xác nhận đã đóng trước khi xử lý lượt sau. Giữ nguyên các tệp của lượt bị gián đoạn.

## Kiểm thử cục bộ

Bộ kiểm thử dùng mẫu tổng hợp, có tùy chọn đọc đúng gói V2 đã rà khi đặt `VLA_MODAL_T4_TEST_BUNDLE`. SDK Modal là tùy chọn để dựng cấu hình app cục bộ. Tệp dữ liệu, bộ khóa wheel, hồ sơ thời gian, biên nhận chi phí, kết quả huấn luyện và thông tin xác thực được cấp riêng khi chạy.

~~~powershell
$tests = Get-ChildItem engine/tests -Filter 'test_v3_modal_t4_*.py' -File | ForEach-Object FullName
python -B -m pytest -q @tests
~~~

## Khi Modal thu hồi máy

Ứng dụng lưu mỗi mốc validation sang Volume kèm đủ nhật ký thời gian, gradient và VRAM đến bước đó. Mã băm từng nhật ký cùng manifest và mã băm mốc trước được ghi vào tệp restart sau cùng. Nếu Modal phát lại cùng đầu vào trên máy khác, bộ điều phối xác minh đúng ứng dụng, chủ phiên, thành phần đã tải, job và thời hạn ban đầu. Giới hạn là ba tác vụ trong một lượt kể cả tác vụ đầu. Thời hạn vẫn tính từ lần cấp ban đầu.

Worker tiếp theo khôi phục vào thư mục tạm riêng, đọc mọi tệp và xác minh SHA-256. Bộ huấn luyện nhận thư mục đầu ra trống và điểm khôi phục đã kiểm tra. Những bước sau checkpoint chưa lưu trọn vẹn có thể phải chạy lại. Nếu đã có mốc cuối, bộ đọc đối chiếu trạng thái và nhật ký thực để hoàn tất biên nhận. Khi ứng dụng đã hoàn tất, tải lại theo đúng tác vụ cuối cùng trong RPC. Đối chiếu danh sách tác vụ trong RPC và mã băm thành phần trong local.json trước khi xuất shortlist.

Một lượt đã đóng vì lỗi cần giữ nguyên hồ sơ. Tuyệt đối không gán mã lượt mới cho checkpoint mất nhật ký, ước lượng tốc độ từng bước từ thời gian phiên hoặc cấp lại lượt khi chưa đối soát lần trước.

## Dữ liệu trả về khi tắt mạng

Worker lưu danh mục đầy đủ trong finished.json trên Volume riêng. RPC chỉ trả thông tin nhận dạng và mã băm trong envelope.json để dữ liệu vừa trong bản tin Modal. Bộ điều phối đọc lại danh mục, kiểm mã băm toàn bộ và mã băm biên nhận trước khi lưu rpc.json. Tệp này chứa danh mục đã xác minh. Nếu giao vận bị ngắt trước khi có envelope, cần đối chiếu mã băm ở log GPU với biên nhận trên Volume, kiểm ứng dụng, tác vụ và đủ tệp, lưu riêng biên bản khôi phục trước khi tiếp tục.
