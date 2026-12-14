# Xác minh tải trên staging riêng

Công cụ lập lịch 20 cặp lạnh/ấm rồi chạy năm đợt đồng thời. Mỗi đợt dùng cùng 10 tài khoản giả đã đăng nhập, mỗi tài khoản gửi một yêu cầu. Dùng bài tổng hợp đủ căn cứ, vừa phải và thuộc tám dạng trong bộ thử staging. Dữ liệu thu nạp chỉ gồm mã yêu cầu, mã băm tài khoản, trạng thái giao thức, phiên bản mô hình và các mốc thời gian. Chỉ sinh mã băm tài khoản trong phạm vi mỗi lượt thử. Giữ thông tin đăng nhập, đề bài, lời giải và cookie trong tiến trình thử.

## Thu hai nhật ký

Gắn hai bộ thu vào cùng lượt thử riêng trong workspace vietlawassist-research, environment vla-v3-staging. Dùng cùng đồng hồ UTC tính theo mili giây. Ghi độc lập SHA-256 của hai tệp khi kết thúc lượt thử, cùng với ID app và hai SHA-256 đã khóa trước khi chạy. Báo cáo dùng dữ liệu do hai bộ thu phát ra. Hash kiểm toàn vẹn sau khi thu, danh tính và thời gian thực tế vẫn cần kiểm đối chiếu từ Modal và máy điều phối.

- **Portal** gửi bài theo giao thức SSE công khai qua phiên đăng nhập staging. Gửi UUID v4 dạng có dấu nối. Ghi lúc bắt đầu gửi và lúc nhận sự kiện hoàn tất sau xác nhận lưu bài. Mỗi mẫu ghi mã HTTP, timeout, sự kiện cuối, xác nhận lưu, đã thử gọi Qwen, model revision và adapter ID. HTTP 200 thiếu sự kiện cuối hoặc thiếu xác nhận lưu được tính là lỗi.
- **Worker** ghi ID tác vụ Modal, thời gian tác vụ bắt đầu, một mã tiến trình mới cho mỗi lần vLLM khởi động, thời điểm probe trên worker báo mô hình sẵn sàng và thời điểm tiến trình dừng. Ghi admission theo request ID được truyền qua kênh staging riêng. Giữ đúng admission đầu tiên cho mỗi yêu cầu. Các lượt sửa tiếp theo của cùng yêu cầu không tạo mẫu mới.
- **Điều phối** gọi hàm **collect** với 10 mã băm tài khoản và hạn lease đã mở. Chuẩn bị callback **wait_idle** bằng bộ quan sát thụ động xác nhận worker L4 đã thoát. Một lệnh RPC gọi **probe** có thể đánh thức worker, vì thế yêu cầu dùng số liệu lifecycle từ Modal. Callback **execute** cần kiểm phiên, gửi một yêu cầu và làm sạch dữ liệu trả về thành **Result**. Dùng kết quả lỗi thay mặt lỗi vận chuyển đã biết. Hàm **collect** chặn lease hết hạn và phân loại timeout ở thời hạn 150 giây. Dùng các kiểm soát tài nguyên và chi phí đã có trong [quy trình staging](PRIVATE-STAGE.md). Sau lượt chạy cần xác nhận app tạm đã dừng.

Mỗi cặp thành công phải đi qua một tác vụ Modal mới khởi động sau khi bắt đầu gửi yêu cầu lạnh. Cả hai lượt dùng cùng tiến trình đã sẵn sàng. Tác vụ của cặp trước phải trải qua mốc dừng tiến trình trước cặp kế tiếp. Tiến trình vLLM bị tái khởi động trong một tác vụ cũ không đáp ứng yêu cầu. Năm đợt tải phải tách thời gian. Trong mỗi đợt, 10 lần gửi phải bắt đầu trong một giây và chồng lấn trước khi nhận xong lượt đầu. Lỗi trả về sớm vẫn có trong mẫu và đợt đó không đạt nếu mất chồng lấn.

[stage_observer.py](stage_observer.py) cung cấp bộ thu cho bản AWQ gốc đã được hỗ trợ trong khóa staging. Module tạo một app RPC attached riêng và có hạn lease. Nó dùng vLLM, giới hạn song song, thời hạn xử lý và quy tắc lưu của gói đã khóa. Portal được gọi qua ASGI bằng SSE. Worker chụp thời điểm vào hook của tác vụ Modal từ lúc bắt đầu quan sát, mốc vLLM sẵn sàng và mốc tắt tiến trình. Dùng thống kê control-plane để xác nhận worker đã nghỉ. Nếu thoát bất thường hoặc chưa có nhật ký hoàn chỉnh, bộ đối chiếu sẽ từ chối lượt không đủ bằng chứng. Đường gọi này đã được thử bằng bộ thay thế ngoại tuyến. Cần chạy trên L4 để đo thời gian thật và xác minh thời gian lifecycle do Modal cung cấp.

Sau khi kiểm số dư nghiên cứu và chạy lệnh **check** trong quy trình staging, dùng cùng bộ khóa và chọn thư mục đầu ra mới.

```powershell
& $modalPython -B -m research.v3.unified.stage_observer @common --runtime-sha256 $runtimeSha --credits-left $creditsLeft --out $trialDirectory
```

Lệnh ghi tệp đặt chỗ, hai bản ghi độc lập khi lượt chạy hoàn tất và biên nhận dừng app. Dùng ID app từ **reservation.json** và SHA-256 của **portal.json**, **worker.json** cho lệnh xác minh bên dưới. Trần một lượt thử là 2.400 giây theo cấu hình nghiên cứu. Nếu số dư còn lại không đủ, lease hết hạn hoặc volume thiếu nhật ký thì lượt chạy dừng với bằng chứng chưa hoàn tất.

## Xác minh ngoại tuyến

Portal xuất cấu trúc **PortalCapture**, worker xuất **WorkerCapture** trong [stage_load.py](stage_load.py). Các cấu trúc xác định đầy đủ kiểu và tên trường. Dữ liệu mô phỏng phải đặt **simulated** thành **true** và bị cổng xác minh từ chối.

```powershell
& $python -B -m research.v3.unified.stage_load --portal $portalCapture --portal-sha256 $portalCaptureSha --worker $workerCapture --worker-sha256 $workerCaptureSha --runtime-sha256 $runtimeSha --stage-lock-sha256 $stageLockSha --app-id $appId --model-revision $modelRevision --out $loadReport
```

Thêm **--adapter-id** khi runtime đã khóa có adapter. Công cụ kiểm hai nguồn cùng runtime, cả 90 mã yêu cầu duy nhất, phiên bản mô hình phục vụ, 20 lần khởi động lạnh và độ phủ tài khoản. Báo cáo ghi các mảng **cold**, **warm** và **load** theo hợp đồng đánh giá phát hành. Dùng các mảng này khi cả **latency_pass** và **load_pass** đều là **true**. Mã thoát khác 0 báo chưa đạt hoặc bằng chứng không hợp lệ. Ở 50 yêu cầu tải, tỷ lệ 99% yêu cầu hoàn tất tương ứng với 50/50. Timeout và 429 luôn được tính vào mẫu số. Giữ cả hai tệp gốc, mã băm, báo cáo và bằng chứng đóng app để kiểm toán.
