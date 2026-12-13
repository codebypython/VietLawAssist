# VietLawAssist V3.0 · Điểm vào mã nguồn

Nhánh ổn định cục bộ codex/vla-v3-foundation kế thừa V15 Beta Modal v18 tại 4a366391c89bfc61ef4bcbc5906dac3357c23413. Bắt đầu từ đây và 01-foundation/START-HERE.md bên ngoài Git. Không cần tiếp tục phiên cũ. Chưa phát hành V3.

## Hai ngữ cảnh kiểm thử

- Phát triển và chạy pytest trên mã Git. Cây này hỗ trợ thử nghiệm giáo trình và tài khoản schema 2. Giữ nguyên để test các chế độ cũ.
- Kiểm hồi quy sản phẩm đã phát hành bằng tools/vla_v18.py và tools/v18.lock.json. Hai tệp backend/app.py và backend/study_scope.py lấy từ 6f3131c, deploy/pilot_accounts.py từ 4791cc5. Các tệp nguồn còn lại lấy từ 4a36639. Cần lịch sử Git đầy đủ. Mỗi tệp phải khớp SHA-256 trước khi tạo thư mục kết quả. Không dùng công cụ này để triển khai.

## Tái lập ngoại tuyến

Dùng Python 3.11, Node 22.19 và npm 10.9.3. Đặt VLA_INPUTS trỏ tới v18-inputs chứa civil.db và 78 asset theo đường dẫn khóa. VLA_OUTPUT trỏ tới thư mục mới bên ngoài checkout. Dùng checkout Windows sạch với core.autocrlf=true và cache npm đã nạp.

~~~powershell
Push-Location VietLawAssist_Cloud_V2/frontend
npm ci --offline --no-audit --no-fund
npm run typecheck
npm test
npm run build
Pop-Location
py -3.11 -B tools/vla_v18.py $env:VLA_OUTPUT $env:VLA_INPUTS
py -3.11 -B -m pytest -q engine/tests/test_vla_v18_foundation.py
~~~

Dừng khi lệnh trả lỗi. Kết quả chuẩn gồm 309 tệp, digest 71a62de13d1299815affe74959f586e936513822a9cdfe2a0f3bc8dbfd022763. Giữ civil.db riêng với corpus QA runtime_data/vietlaw_v2.db. Dùng tài khoản giả và bộ sinh mô phỏng. Xem BASELINE.md bên ngoài Git để chạy lại.

## Chỉ mục

| Tài liệu | Phạm vi |
|---|---|
| AGENTS.md, pyproject.toml, các lockfile | Quy tắc làm việc và cấu hình kiểm thử |
| V3-FOUNDATION.md, tools/v18.lock.json | Mốc khởi đầu và gói phát hành |
| README.md, PROGRESS.md, VietLawAssist_Cloud_V2/PROGRESS.md | Hướng dẫn và trạng thái lịch sử, cần đối chiếu theo phiên bản |
| docs/learning/demo-pbl6, deploy/evidence_20261211 trong Cloud V2, AUDIT_REPORT*.md | Chứng cứ cũ. Giữ nguyên để truy xuất, không dùng để phân công hay gọi dịch vụ |
