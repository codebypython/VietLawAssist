# QA độc lập ngày 11/12/2026

Candidate `ecd1136179e570e58ced6041d0536bc032d82577`. Base `907a63458c3b6cb349ea5e6329b8ff635533d8bf`. Chạy từ bản giải nén Git riêng với CPU, profile Edge riêng và cổng loopback động. Source và tiêu chí kiểm thử được giữ nguyên.

| Phép kiểm | Đạt | Trượt | Bỏ qua | Exit | Bằng chứng |
| --- | ---: | ---: | ---: | --- | --- |
| Cloud V2 từ Git LF sạch | 142 | 2 | 0 | 1 | [Log](cloud-v2-software.log) |
| Hai ca đối chứng base LF sạch | 1 | 1 | 0 | 1 | [Log](cloud-v2-base-control.log) |
| Kiểm lại ZIP Phase 4 trên candidate với fixture đúng SHA | 1 | 0 | 0 | 0 | [Log](cloud-v2-zip-fixture.log) |
| Engine liên quan trên bản sạch thiếu SQLite và index | 109 | 10 | 0 | 1 | [Log](engine-affected.log) |
| Engine liên quan sau khi khôi phục hai fixture | 119 | 0 | 0 | 0 | [Log](engine-affected-fixtures.log) |
| Enterprise CDP trong sandbox | 0 | 1 | 0 | 1 | [Log](enterprise-cdp.log) |
| Enterprise CDP ngoài sandbox, thiếu SQLite | 0 | 1 | 0 | 1 | [Log](enterprise-cdp-native.log) |
| Enterprise CDP ngoài sandbox, SQLite đúng vị trí | 1 | 0 | 0 | 0 | [Log](enterprise-cdp-fixture.log) |
| Vite build hai frontend | — | — | — | 0 cả hai | [Cloud V2](cloud-v2-frontend-build-retry.log) · [Enterprise](enterprise-frontend-build-retry.log) |
| TypeScript `tsc --noEmit` hai frontend | — | — | — | 0 cả hai | [Cloud V2](cloud-v2-typecheck.log) · [Enterprise](enterprise-typecheck.log) |

## Cổng Cloud V2

- `test_export_corpus_catalog_252_articles_71_chunks_zero_holdout_leak` đạt trên base với 1.154 hàng khoản/điểm. Candidate có 1.160 hàng sau khi bổ sung các điều khoản, trong khi assertion vẫn yêu cầu chính xác 1.154. Cổng Cloud V2 chưa đạt trên candidate.
- `test_real_phase4_artifacts_audit_and_zip_sha` trượt trên cả hai bản giải nén vì ZIP không nằm trong Git. Ca riêng qua với ZIP SHA-256 `891ba68edc25636955b5bebf26954dbeed0f1a8b8917c6bf2508c22c43cf745a`, khớp tệp SHA trong Git. Phép kiểm lại chỉ chạy ca ZIP.
- Runtime dựng từ seed Git LF trả corpus SHA-256 `1e676f00e1adb9eb911b237e57963231ca1907c28cbb19b73076eda561b6d3cd`. Bộ engine kiểm lại với index P6-05 khớp SHA đó và bản sao SQLite Enterprise. [Build corpus](lf-rebuild.log) · [Mã băm fixture](restored-fixtures.log)

## Enterprise CDP

1. Venv gốc trả exit 103 do mất interpreter. Đối chứng Python portable cho thấy nối site-packages chỉ vào sys.path của tiến trình cha khiến subprocess Uvicorn báo `No module named uvicorn`, exit 1. Ghi checkout tạm và site-packages vào `python311._pth` giúp Uvicorn khởi động. [Phiên bản và venv](versions-and-base.log) · [Đối chứng](uvicorn-subprocess-control.log)
2. Edge trong sandbox mở DevTools rồi mất websocket ở `Page.enable`. Log Edge ghi tiến trình GPU nội bộ thoát với `0xC0000022` (`ACCESS_DENIED`). [Nhật ký Edge](enterprise-edge-child.log)
3. Edge ngoài sandbox đến Đề mẫu #5. API trả lỗi SQLite `unable to open database file`. `engine/tests/conftest.py` gán `VIETLAW_DB_PATH` về `engine/data/db/law_corpus.db` trong checkout, ghi đè giá trị đặt từ shell. SQLite bị Git bỏ qua. Sau khi backup DB vào đúng vị trí, toàn bộ assertion desktop, tablet và mobile đạt. Mã Enterprise và test CDP giống base qua `git diff --exit-code`. [Stack trace](enterprise-uvicorn-no-fixture.log) · [Backup SQLite](enterprise-fixture-correct-path.log)

## Tái lập

Python 3.11.9, pytest 9.2.0, SQLite 3.45.1, Uvicorn 0.54.0, websockets 17.4, Edge 158.0.4370.61. Node 22.19.0, npm 10.9.3 và Vite 5.4.21. Dùng `PYTHONUTF8=1`, `PYTHONIOENCODING=utf-8`, `CUDA_VISIBLE_DEVICES=-1`, `VIETLAW_AUTO_SPAWN_DAEMON=0` và `VIETLAW_LOAD_NEURAL_MODELS=0`.

1. Giải nén từ `git -c core.autocrlf=false archive --format=zip -o candidate.zip ecd1136`. Cấu hình Python để tiến trình con thấy checkout tạm và site-packages. Chạy `python -m VietLawAssist_Cloud_V2.data.build_databases`.
2. Chạy `python -m pytest -q -ra --tb=short -p no:cacheprovider VietLawAssist_Cloud_V2/tests`. Fixture ZIP ở `VietLawAssist_Cloud_V2/training/artifacts/`. Lệnh và danh sách tệp kiểm thử engine ở đầu log.
3. Chạy `npm.cmd run build` và `node ./node_modules/typescript/bin/tsc --noEmit -p tsconfig.json` trong mỗi frontend với bộ phụ thuộc có lockfile khớp. Build trong sandbox bị chặn quyền đọc của esbuild và lần chạy ngoài sandbox đạt.
4. Backup SQLite Enterprise vào `engine/data/db/law_corpus.db` trong checkout tạm. Chạy `python -m pytest -vv --tb=short -p no:cacheprovider -p qa_observe --basetemp <profile-tmp> engine/tests/test_enterprise_webapp_services.py::test_headless_browser_cdp_desktop_tablet_mobile_and_drawers`. Đưa [qa_observe.py](qa_observe.py) vào đường import. Đặt `PBL6_QA_EDGE` trỏ tới Edge và `PBL6_QA_EVIDENCE` tới thư mục log. Harness chọn Edge và ghi log stdout/stderr cho hai tiến trình con.

## Quy tắc EOL

`canonical_statutes_2026.json` và `seed_manifest.json` đều là CRLF ở worktree Windows với `core.autocrlf=true`, LF trong blob Git. Nội dung khớp sau chuẩn hóa EOL. Manifest hiện lưu SHA-256 raw của bản statutes **CRLF**. Đối chiếu raw đa nền tảng bằng byte blob LF hoặc thống nhất EOL trước khi tính SHA. Build từ CRLF và LF cho cùng corpus SHA. [Số dòng và mã băm raw](eol-evidence.json)
