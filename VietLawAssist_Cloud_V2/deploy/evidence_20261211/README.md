# Bằng chứng OPS Cloud V2 ngày 11/12/2026 GMT+7

Vòng 2 hoàn tất Edge desktop/mobile giả lập và reload qua HTTPS loopback trên corpus P6-05, với cả fixture và một lượt Qwen 7B thật. [Kết quả, dữ liệu thô và lệnh tái lập](P605_BROWSER.md)

Ca thử chạy trên nhánh task/pbl6-warroom-20261211. HEAD lúc nhận việc là 07b3006239e1cca215b6068c974e9d4f01e9e79d. Các phép thử dùng bản làm việc chung, trong lúc các phần việc khác tiếp tục cập nhật. Digest image và hash từng tệp Python thực sự đóng gói nhận diện bản runtime đã đo. Hash logic corpus trong log phân biệt bản này với các snapshot cập nhật sau đó. [Danh sách thành phần image](image-manifest.txt)

## Build và gói

- Vite chạy với Node 22.19.0 và npm 10.9.3, build exit 0, 134 tệp, 2.454.245 byte. Vite báo một JS chunk 506,60 kB trước gzip.
- Docker chạy npm ci và build Vite trong Linux, cài các dependency API từ requirements-backend.txt rồi đóng image FTS. Build cuối exit 0, truyền 132,96 kB trong lượt dùng cache. Image Linux amd64 báo 84.114.191 byte. Lệnh kiểm image thấy 160 tệp ứng dụng, 2.752.566 byte, và xác nhận các nhóm runtime_data, node_modules, training, eval cùng tệp model, DB và khóa đã kiểm đều vắng khỏi payload. [Log build](docker-build.log) · [Image và manifest tệp](image-manifest.txt)
- Lượt đầu hủy khi thấy ngoại lệ bỏ qua thư mục cha trong Docker ignore khiến đầu vào phình. Bản hiện tại chỉ cho phép các file và cây nguồn cần thiết. Build context chỉ đi tới Docker Desktop cục bộ.

## Kiểm thử

| Lệnh | Exit | Kết quả |
|---|---:|---|
| npm --prefix VietLawAssist_Cloud_V2/frontend run build -- --outDir <temp>/frontend | 0 | Vite build trên Windows |
| docker buildx build --load --progress plain --tag vietlaw-cloud-v2-demo:ops-20261211 --file VietLawAssist_Cloud_V2/deploy/Dockerfile . | 0 | Build multi-stage trên Linux |
| .venv/Scripts/python.exe -m pytest -q -p no:cacheprovider VietLawAssist_Cloud_V2/tests | 0 | 144 passed, 8 cảnh báo deprecation, 183,90 giây |
| .venv/Scripts/python.exe -m pytest -q -p no:cacheprovider VietLawAssist_Cloud_V2/tests/test_deploy_packaging.py | 0 | 4 passed. [Log](pytest-deploy-packaging.log) |
| .venv/Scripts/python.exe -m pytest -q -p no:cacheprovider engine/tests | 1 | 358 passed, 1 lỗi Enterprise CDP khi đọc DevToolsActivePort. [Log](pytest-engine.log) |
| Tái kiểm riêng test_headless_browser_cdp_desktop_tablet_mobile_and_drawers với hồ sơ tạm mới | 1 | CDP kết nối được, trang Enterprise cũ không hiển thị nội dung kỳ vọng trước timeout. [Log](pytest-engine-browser-retry.log) |

## Readiness và SSE qua TLS

Hai stack Compose độc lập dùng cùng Docker image và bản sao corpus, có một fixture OpenAI-compatible trong mạng Compose. Caddy dùng CA cục bộ, client kiểm chứng CA và hostname. API, fixture và DB phiên nằm bên trong stack. Chỉ proxy bind 127.0.0.1. Probe lấy frontend và JS qua TLS, đối chiếu model, WAL và corpus, kiểm Điều 644, Basic Auth, Origin, các route vận hành và [DONE] trong SSE. Khoảng cách giữa provenance và answer bao gồm độ trễ 1,6 giây do fixture chủ động tạo, dành để phát hiện proxy buffer luồng.

| Phép đo | Tmpfs | Named volume |
|---|---:|---:|
| HTTP → HTTPS | 308 | 308 |
| Liveness trước, trong và sau mất upstream | 200 → 200 → 200 | 200 → 200 → 200 |
| Readiness trước, trong và sau mất upstream | 200 → 503 → 200 | 200 → 503 → 200 |
| Tra Điều 644 trong lúc mất upstream | 200 | 200 |
| SSE lượt đầu, provenance → answer tính từ lúc gửi | 2.187 → 3.853 ms | 2.175 → 3.807 ms |
| Lượt ghi phiên trước và sau restart API | 6 → 0 | 6 → 6 |
| RAM API / proxy sau restart, mẫu tức thời | 49,98 / 12,52 MiB | 49,95 / 12,97 MiB |
| Exit toàn smoke | 0 | 0 |

Hai lượt SSE khi upstream ngắt đều báo LLM_UNREACHABLE và kết thúc bằng [DONE]. Proxy trả 401 khi thiếu xác thực, 403 khi Origin ghi sai và 404 cho các route vận hành đã kiểm. Các container và volume fixture được dọn sau thử.

- [Tmpfs](loopback-ephemeral.log)
- [Named volume](loopback-persistent.log)
- [Script PowerShell tái hiện](Invoke-LoopbackSmoke.ps1) · [Fixture và probe Python](smoke_demo.py)

Từ PowerShell 7 tại gốc repo, chạy lại sau khi build image và pull caddy:2.10.2-alpine. Python probe chỉ dùng thư viện chuẩn. Lệnh dùng một bản sao corpus, key thử tạo mới, port loopback và project ngẫu nhiên. Khi chạy tuần tự, cả hai có thể dùng cổng mặc định.

~~~powershell
$probe = 'VietLawAssist_Cloud_V2/deploy/evidence_20261211/Invoke-LoopbackSmoke.ps1'
$corpus = 'VietLawAssist_Cloud_V2/runtime_data/vietlaw_v2.db'
$python = (Resolve-Path '.venv/Scripts/python.exe').Path
& $probe -CorpusFile $corpus -Python $python
& $probe -CorpusFile $corpus -Python $python -Persistent
~~~

Browser localStorage theo origin là lớp riêng với DB của server. Vòng này đọc bundle và kiểm DB trong container. Vòng 2 kiểm reload bằng Edge và mô phỏng viewport di động. Thử thiết bị vật lý trên đích công bố vẫn cần thực hiện. [Vòng 2](P605_BROWSER.md) · [Quy trình đích](../DEMO_RUNBOOK.md)

## Phần cứng, mạng và cổng công bố

Windows build 26300, i5‑12450H với 12 luồng logic, khoảng 15,7 GiB khả dụng theo .NET, ổ D: còn khoảng 18 GiB, RTX 3050 Laptop GPU 4.096 MiB. Linux VM của Docker nhìn thấy 4 vCPU và khoảng 5,79 GiB. Ethernet có IPv4 gateway và link rate 1 Gb/s. Đây là số đo link NIC tại máy, chưa có mẫu thông lượng hay độ trễ từ mạng ngoài. Smoke dùng CPU và chỉ đo loopback. [Đầu ra máy và NIC](host.txt)

Trạng thái công bố là PARTIAL_PASS. Vòng 2 đã đo một câu qua upstream 7B loopback trong cửa sổ EVAL. Chứng thư ACME, mạng ngoài và phép thử tải còn chờ VM/IP/DNS demo được xác nhận quyền sử dụng. P6-03 đóng sau khi dùng URL HTTPS trên mạng ngoài để chạy bài qua model thật. [Vòng 2](P605_BROWSER.md) · [Runbook](../DEMO_RUNBOOK.md)
