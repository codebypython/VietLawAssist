# Xác minh tải trên staging riêng

Công cụ lập lịch 20 cặp lạnh/ấm rồi chạy năm đợt tải. Trong mỗi đợt, 10 tài khoản giả đã đăng nhập gửi đồng thời, mỗi tài khoản một yêu cầu. Cả năm đợt dùng cùng 10 tài khoản này. Dùng bài tổng hợp đủ căn cứ thuộc tám dạng trong bộ thử staging. Nhật ký chỉ chứa mã yêu cầu, mã băm tài khoản, trạng thái giao thức, phiên bản mô hình và các mốc thời gian. Thông tin đăng nhập, đề bài, lời giải và cookie chỉ tồn tại trong tiến trình thử.

## Thu hai nhật ký

Mỗi app tạm trong workspace vietlawassist-research, environment vla-v3-staging có hai bộ thu. Cả hai dùng đồng hồ UTC tính theo mili giây. Lưu ID app và SHA-256 của các tệp do hai bộ thu và tiến trình điều phối ghi. Dùng sổ vận hành độc lập để đối chiếu hash sau khi thu và dùng Modal để đối chiếu ID app, thời gian và trạng thái đóng.

- **Portal** gửi bài theo giao thức SSE công khai qua phiên đăng nhập staging. Gửi UUID v4 dạng có dấu nối. Ghi lúc bắt đầu gửi và lúc nhận sự kiện hoàn tất sau xác nhận lưu bài. Mỗi mẫu ghi mã HTTP, timeout, sự kiện cuối, xác nhận lưu, đã thử gọi Qwen, model revision và adapter ID. HTTP 200 thiếu sự kiện cuối hoặc thiếu xác nhận lưu được tính là lỗi.
- **Worker** ghi ID tác vụ Modal, thời gian tác vụ bắt đầu, một mã tiến trình mới cho mỗi lần vLLM khởi động, thời điểm probe trên worker báo mô hình sẵn sàng và thời điểm tiến trình dừng. Ghi admission theo request ID được truyền qua kênh staging riêng. Giữ đúng admission đầu tiên cho mỗi yêu cầu. Các lượt sửa tiếp theo của cùng yêu cầu không tạo mẫu mới.
- **Điều phối** gọi hàm **collect** với 10 mã băm tài khoản và hạn lease đã mở. Chuẩn bị callback **wait_idle** bằng bộ quan sát thụ động xác nhận worker L4 đã thoát. Một lệnh RPC gọi **probe** có thể đánh thức worker, vì thế yêu cầu dùng số liệu lifecycle từ Modal. Callback **execute** cần kiểm phiên, gửi một yêu cầu và làm sạch dữ liệu trả về thành **Result**. Dùng kết quả lỗi thay mặt lỗi vận chuyển đã biết. Hàm **collect** chặn lease hết hạn và phân loại timeout ở thời hạn 150 giây. Dùng các kiểm soát tài nguyên và chi phí đã có trong [quy trình staging](PRIVATE-STAGE.md). Sau lượt chạy cần xác nhận app tạm đã dừng.

Mỗi cặp thành công phải đi qua một tác vụ Modal mới khởi động sau khi bắt đầu gửi yêu cầu lạnh. Cả hai lượt dùng cùng tiến trình đã sẵn sàng. Tác vụ của cặp trước phải trải qua mốc dừng tiến trình trước cặp kế tiếp. Tiến trình vLLM bị tái khởi động trong một tác vụ cũ không đáp ứng yêu cầu. Năm đợt tải phải tách thời gian. Trong mỗi đợt, 10 lần gửi phải bắt đầu trong một giây và chồng lấn trước khi nhận xong lượt đầu. Lỗi trả về sớm vẫn có trong mẫu và đợt đó không đạt nếu mất chồng lấn.

[stage_observer.py](stage_observer.py) cung cấp bộ thu cho bản AWQ gốc đã được hỗ trợ trong khóa staging. Module tạo một app RPC attached riêng và có hạn lease. Nó dùng vLLM, giới hạn song song, thời hạn xử lý và quy tắc lưu của gói đã khóa. Portal được gọi qua ASGI bằng SSE. Worker chụp thời điểm vào hook của tác vụ Modal từ lúc bắt đầu quan sát, mốc vLLM sẵn sàng và mốc tắt tiến trình. Dùng thống kê control-plane để xác nhận worker đã nghỉ. Nếu thoát bất thường hoặc chưa có nhật ký hoàn chỉnh, bộ đối chiếu sẽ từ chối lượt không đủ bằng chứng. Đường gọi này đã được thử bằng bộ thay thế ngoại tuyến. Cần chạy trên L4 để đo thời gian thật và xác minh thời gian lifecycle do Modal cung cấp.

## Chạy sáu phần theo thứ tự

Chạy [thí nghiệm chọn thời gian giữ worker](STAGE-RETENTION.md) trước. Dùng mã SHA-256 của báo cáo so sánh và giữ nguyên gói, khóa Linux, worker L4 và mã nguồn observer. Công cụ áp dụng mức 10, 60 hoặc 120 giây trong báo cáo và từ chối báo cáo có phiên bản khác hoặc không có mức đạt.

Sinh biên nhận runtime AWQ bằng đúng các tệp đã khóa. Ghi SHA-256 do lệnh in ra vào sổ vận hành dưới tên **runtimeSha**. Biên nhận này gắn cờ C2, gói staging, khóa Linux, ảnh vLLM, worker L4, model AWQ gốc, trạng thái không adapter, luật sinh và kết quả thí nghiệm thời gian giữ worker. Cả lệnh chạy lẫn lệnh xác minh đều tính lại nội dung để đối chiếu trước khi dùng.

```powershell
& $python -B -m research.v3.unified.stage_binding --package $package --manifest-sha256 $manifestSha `
  --lock $lock --lock-sha256 $lockSha --requirements $linuxRequirements `
  --retention $retentionReport --retention-sha256 $retentionSha --out $runtimeBinding
```

SHA-256 này là mã cấu hình của phép đo staging AWQ. Cổng phát hành yêu cầu cùng mã trong chứng cứ nghiên cứu, lượng tử hóa và vận hành. Các phép đo trên cấu hình BF16, FP16 hoặc gắn adapter có mã riêng. Chỉ tham chiếu mã AWQ cho bằng chứng đã thu với cấu hình tương ứng.

Chạy lần lượt `pairs-1`, `pairs-2`, `pairs-3`, `pairs-4`, `pairs-5`, rồi `load`. Mỗi phần có một app tạm riêng và phải đóng app trước phần tiếp theo. Năm phần đầu dùng đúng bốn cặp liên tiếp mỗi phần. Phần cuối thực hiện đủ năm đợt tải trên một app. Mỗi app đăng ký tài khoản giả trong trạng thái riêng. Mã tài khoản chỉ phục vụ đối chiếu trong app đó.

Kiểm số dư nghiên cứu trước mỗi phần và chạy **check** trong quy trình staging. Lệnh từ chối mở app khi lease không đủ và kiểm lại ngân sách sau khi app được gắn. Với mức 120 giây, các phần cặp cần hơn 2.175 giây, phần tải cần hơn 1.065 giây. Các mức này gồm thời hạn từng yêu cầu, thời gian chờ worker, 45 giây dự phòng cho mỗi lần xác nhận worker nghỉ, 90 giây cho khởi tạo và 60 giây để xác minh dừng ứng dụng cùng chi phí. Trần lease mỗi app vẫn là 2.400 giây. Khởi tạo ảnh, thao tác Modal hoặc ghi Volume chậm có thể làm gián đoạn phần đo. Giữ biên nhận của phần gián đoạn để chẩn đoán.

```powershell
$stageArgs = @('--package', $package, '--sha256', $manifestSha, '--lock', $lock,
               '--lock-sha256', $lockSha, '--linux-requirements', $linuxRequirements)
& $modalPython -B -m research.v3.unified.stage_observer @stageArgs --runtime-sha256 $runtimeSha `
  --runtime-binding $runtimeBinding `
  --retention $retentionReport --retention-sha256 $retentionSha --part pairs-1 `
  --credits-left $creditsLeft --out $partDirectory
```

Đổi tên phần ở mỗi lần chạy và đặt thư mục đầu ra mới. Lệnh in SHA-256 của **reservation.json**, **portal.json**, **worker.json** và **teardown.json** khi cả phần hoàn tất. Ghi bốn mã này cùng ID app từ **reservation.json**.

## Xác minh ngoại tuyến

Tạo tham số lặp **--part** gồm thư mục, ID app và bốn hash độc lập của từng phần. Ví dụ minh họa một mục trong sáu mục cần nhập.

```powershell
$parts = @('--part', $pair1Folder, $pair1App, $pair1PortalSha, $pair1WorkerSha, $pair1ReservationSha, $pair1StopSha)
# Thêm đúng nhóm tham số trên cho pairs-2 đến pairs-5 và load.
& $python -B -m research.v3.unified.stage_load @parts --runtime-sha256 $runtimeSha `
  --runtime-binding $runtimeBinding --package $package --lock $lock --linux-requirements $linuxRequirements `
  --stage-lock-sha256 $stageLockSha --manifest-sha256 $manifestSha --observer-sha256 $observerSha `
  --retention $retentionReport --retention-sha256 $retentionSha --model-revision $modelRevision --out $loadReport
```

Công cụ kiểm các phần liên tiếp theo biên nhận mở và đóng app, cùng runtime và cấu hình đã khóa. Nó kiểm đủ 90 mã yêu cầu duy nhất, 20 lần khởi động lạnh và đủ 10 tài khoản trong từng đợt tải. Kết quả giữ ID của cả sáu app và các mảng **cold**, **warm**, **load** theo hợp đồng đánh giá phát hành. Chỉ dùng để nghiệm thu khi cả **latency_pass** và **load_pass** đều là **true**. Ở 50 yêu cầu tải, tỷ lệ 99% yêu cầu hoàn tất tương ứng với 50/50. Timeout và 429 luôn được tính vào mẫu số. Giữ chứng từ gốc để đối chiếu. Dữ liệu mô phỏng bị từ chối. Kết quả trên L4 và vòng đời worker cần được đo trực tiếp.

Các bản ghi cũ đầy đủ từ một app tiếp tục dùng tham số **--portal**, **--worker**, **--portal-sha256**, **--worker-sha256** và **--app-id** để chẩn đoán. Báo cáo một app đánh dấu `acceptance_evidence=false`. Quy trình sáu phần hiện hỗ trợ worker AWQ gốc đã khóa. Cấu hình có adapter cần mở rộng khóa và bộ thu rồi đo lại.
