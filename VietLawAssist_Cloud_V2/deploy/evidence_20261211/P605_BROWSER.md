# Kiểm thử Edge qua HTTPS trên ứng viên P6-05

Compose chạy Caddy 2.10.2 và Cloud V2 FTS trong Docker Desktop. Corpus gắn chỉ đọc, DB phiên tạo mới bằng tmpfs. Edge headless dùng hồ sơ tạm, viewport desktop 1440×900 và viewport di động 390×844 có mô phỏng chạm. Client kiểm CA cục bộ và hostname bằng TLS, sau đó ghim khóa của đúng chứng thư lá đã xác minh cho hồ sơ tạm. Browser đi qua Basic Auth. Phép reload chờ ứng dụng tự ghi lượt vừa hoàn thành vào localStorage, rồi xác minh trang mới phục hồi câu hỏi, lời giải và nguồn. Probe đếm POST chat và kiểm luôn số bản ghi trong DB phiên. [Script trình duyệt](Probe-CloudV2Browser.mjs) · [Script Compose](Invoke-LoopbackSmoke.ps1)

## Danh tính ứng viên

- Image Linux amd64 SHA-256 2380cdaad8bbfd129d48aebc31191e57708c70926b04de3f6c71b5a32836cd77, 84.114.836 byte. Build exit 0. [Build](p605-docker-build.log) · [Manifest tệp Python trong image](p605-image.txt)
- SQLite SHA-256 6da5ca0d1c654703f9dae8bd40f33285776fe7707d01d810aafe08294cb0e89d. Corpus logic 1e676f00e1adb9eb911b237e57963231ca1907c28cbb19b73076eda561b6d3cd. Tệp đầu vào và readiness của API trong container đều khớp biên nhận. [Biên nhận LAW của EVAL](../../eval/overnight_20261211/law_snapshot_final_received.json)
- EVAL cấp 04:19:42–04:29:42 GMT+7 cho local-7b. Lượt OPS bắt đầu lúc 04:23:41, sau khi fixture đã exit 0. Container API kết nối đến upstream loopback có sẵn qua host.docker.internal. Cấu hình giữ nguyên bind của model. [Biên nhận model](../../eval/overnight_20261211/model_handoff.json) · [Log Qwen](p605-browser-qwen.log)

## Trình duyệt với fixture

Edge 158.0.4370.61 hiển thị lời giải, mở Điều 644 qua API (HTTP 200) và phục hồi phiên sau reload ở cả hai viewport. Mobile có chiều rộng nội dung đúng 390 px. Browser nhận dữ liệu SSE sau 130 ms và hoàn tất sau 1.756 ms, gồm độ trễ 1,6 giây do fixture. Có một POST chat, hai lượt trong DB sau reload và 0 ngoại lệ trang. Exit 0. [Dữ liệu thô](p605-browser-fixture.json) · [Log](p605-browser-fixture.log)

## Trình duyệt với Qwen 7B thật

| Kiểm | Kết quả |
|---|---|
| Model và readiness | local-7b, Qwen2.5-7B-Instruct Q4_K_M base theo biên nhận EVAL. Readiness 200 trên đúng corpus P6-05. |
| HTTPS và SSE | HTTP 200, provenance đầu sau 143 ms, TTFT mô hình 11.762,73 ms, hoàn tất và có [DONE] sau 24.949 ms. Telemetry ghi answer_source=llm và raw_llm_used=true. |
| Nguồn Điều 644 | Lời giải nêu 2/3 suất theo pháp luật và dẫn Điều 644. Mở ngăn nguyên văn trong Edge, API trả 200 cho BLDS2015_D644. |
| Desktop và mobile | Cả 1440×900 và 390×844 phục hồi câu hỏi, lời giải và nguồn sau reload. Mobile không tràn ngang. Có một POST chat, hai lượt trong DB và 0 ngoại lệ trang. |
| Thời điểm | Hoàn tất 04:24:21 GMT+7, exit 0. Stack OPS đã dọn. Upstream của EVAL tiếp tục do EVAL quản lý. |

Câu trả lời còn thiếu điều kiện áp dụng khi người thuộc diện bảo vệ bị bỏ khỏi di chúc hoặc được hưởng dưới 2/3 suất. Kết quả này xác nhận đường vận hành trên một câu học tập. Cổng chất lượng nội dung dùng bộ đánh giá riêng. [SSE, nguồn và reload](p605-browser-qwen.json) · [Log thực thi](p605-browser-qwen.log)

## Lệnh tái lập

Dùng PowerShell 7, Node 22 và Edge. Từ gốc repo, build image sau khi chốt mã nguồn. Dùng Docker context cục bộ đã được phép.

~~~powershell
docker buildx build --load --progress plain -t vietlaw-cloud-v2-demo:p605-20261211 -f VietLawAssist_Cloud_V2/deploy/Dockerfile .
$evalDir = 'VietLawAssist_Cloud_V2/eval/overnight_20261211'
$ev = (Resolve-Path 'VietLawAssist_Cloud_V2/deploy/evidence_20261211').Path
$law = Get-Content "$evalDir/law_snapshot_final_received.json" -Raw | ConvertFrom-Json
if ((Get-FileHash -LiteralPath $law.corpus_db).Hash.ToLowerInvariant() -ne $law.database_file_sha256) {
    throw 'LAW snapshot checksum mismatch'
}
$cfg = @{
    CorpusFile = $law.corpus_db
    ExpectedCorpusSha = $law.corpus_sha256
    Python = (Resolve-Path '.venv/Scripts/python.exe').Path
    Image = 'vietlaw-cloud-v2-demo:p605-20261211'
    BrowserExecutable = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
}
& "$ev/Invoke-LoopbackSmoke.ps1" @cfg -HttpPort 28180 -TlsPort 28543 -BrowserEvidence "$ev/p605-browser-fixture.json"
~~~

Chạy một câu qua model sau khi ca fixture đạt và EVAL cấp một cửa sổ mới còn đủ thời gian. Cổng model vẫn giữ loopback.

~~~powershell
$handoff = Get-Content "$evalDir/model_handoff.json" -Raw | ConvertFrom-Json
$now = [DateTimeOffset]::Now
if ($handoff.status -ne 'READY_FOR_OPS' -or $handoff.corpus_sha256 -ne $law.corpus_sha256 -or
    $now -lt ([DateTimeOffset]$handoff.available_from) -or
    $now.AddMinutes(4) -gt ([DateTimeOffset]$handoff.window_ends)) {
    throw 'No current EVAL window for this corpus'
}
& "$ev/Invoke-LoopbackSmoke.ps1" @cfg -HttpPort 28181 -TlsPort 28544 -BrowserEvidence "$ev/p605-browser-qwen.json" -QwenLoopback ([uri]$handoff.upstream) -QwenModel $handoff.model
~~~

## Đích demo và mạng ngoài

Tài liệu PBL6 để VM trường, IP, DNS và quyền truy cập ở cổng P6-01. RunPod có bước cấp tài nguyên tính phí. Kaggle và Modal là các đường inference phụ thuộc phiên và hạn mức. Chưa tìm thấy hồ sơ xác nhận một máy chủ web riêng của VietLaw, tên miền hoặc tuyến mạng trường khả dụng cho OPS ca này. Caddy bind loopback và dùng CA cục bộ. Chứng thư ACME, truy cập từ mạng ngoài và thử trên điện thoại vật lý qua 4G/5G còn chờ đích được cấp. [Kế hoạch PBL6](../../../docs/learning/demo-pbl6/KE_HOACH_5_NGAY.md) · [Runbook hạ tầng](../RUNPOD_RUNBOOK.md)
