# OPS-QA Cloud V2 · ca gia hạn ngày 11/12/2026

Đối chứng lấy bản base 907a634 và candidate LAW ecd1136 qua Git archive với core.autocrlf=false. Candidate sạch được phủ đúng hai file test sửa ở ca này. Corpus của cả hai bản được dựng trong Temp. Phần triển khai tái lập từ ZIP P6-10 đã khóa, với Docker build không cache và model fixture CPU. [SHA hai archive](archive-revisions.log) · [SHA hai test](test-overlay.log)

| Cổng | Kết quả | Exit |
|---|---|---:|
| Hai test nguyên trạng trên base thiếu ZIP | 1 đạt, 1 trượt | 1 |
| Hai test nguyên trạng trên candidate thiếu ZIP | 0 đạt, 2 trượt | 1 |
| Hai test nguyên trạng trên base đã nạp ZIP | 2 đạt | 0 |
| Test tập trung trên candidate được sửa | 4 đạt | 0 |
| Toàn bộ Cloud V2 trên candidate được sửa | 146 đạt, 0 trượt, 0 skip, 8 cảnh báo deprecation | 0 |
| Cài npm sạch, TypeScript, Vite | Cả ba đạt | 0 |
| Build và smoke gói P6-10 | TLS và SSE đạt, named volume giữ 6/6 lượt qua restart | 0 |

[Log full suite](cloud-v2-full.log) · [npm ci](frontend-npm-ci.log) · [TypeScript](frontend-tsc.log) · [Vite](frontend-vite.log)

## 1. Catalog P6-05 và freeze

Lệnh cũ trên base đòi đúng 1.154 hàng và đạt phép kiểm catalog. Trên candidate, tổng là 1.160. Diff SQL giữa hai corpus cho thấy thêm đúng sáu ID, giữ toàn bộ hàng cũ, đổi nội dung duy nhất ở BLHS2015_D138_K1.

| Điều và nguồn đã đối chiếu | Hàng thêm hoặc sửa |
|---|---|
| Điều 138 BLHS, 100/2015/QH13 | Thêm khoản 2, điểm a/b khoản 2 và khoản 3. Khoản 1 sửa mức cải tạo không giam giữ đến 03 năm. |
| Điều 630 BLDS, 91/2015/QH13 | Thêm khoản 4 và khoản 5. Khoản 5 giữ điều kiện làm chứng, ghi chép và xác nhận chữ ký hoặc điểm chỉ trong 05 ngày làm việc. |
| Điều 134 BLHS, Khoản 22 Điều 1 Luật 12/2017/QH14 | Giữ nguyên 32 hàng khoản/điểm, thuộc sáu khoản. |

Test mới dựng DB từ seed trong fixture, so hash logic và đúng toàn bộ counts với biên nhận P6-05, rồi so SHA hàng theo từng điều đã đối chiếu. Phép kiểm còn xác minh cùng 334 ID trong cả catalog lịch sử và bản xuất mới, freeze raw SHA của Holdout100 và kiểm rò nguyên văn câu hỏi/điểm đáp án ở cả hai catalog. Đối chứng âm thay nội dung khoản 5 Điều 630 trên bản sao SQLite, giữ nguyên số hàng và bị guard từ chối. [Biên nhận P6-05](../../../../../VietLawAssist_Cloud_V2/data/canonical_2026/p605_snapshot_2026-12-11.json) · [Diff SQL](clause-delta.log) · [Test tập trung](targeted.log)

## 2. ZIP Phase4 đóng băng

Quy tắc .gitignore:27 bỏ qua *.zip. Trên cả hai archive sạch, sidecar SHA còn nhưng ZIP vắng. Test cũ chỉ kiểm file tồn tại. Sau khi nạp ZIP cục bộ được phép, hai test nguyên trạng trên base đều đạt. Bản ZIP lịch sử 5.266.374 byte có SHA-256 891ba68edc25636955b5bebf26954dbeed0f1a8b8917c6bf2508c22c43cf745a. Stage đúng file đó vào Temp và giữ sidecar có sẵn từ Git. [Đối chứng base thiếu ZIP](old-control-base.log) · [Candidate cũ](old-control-candidate.log) · [Base sau nạp ZIP](base-restored-control.log) · [Biên nhận fixture](phase4-fixture.log)

Test mới kiểm raw SHA và tên trong sidecar, đủ 9 thành phần, CRC toàn archive và dataset manifest khớp bản đóng băng. Đối chứng âm nối thêm byte vào ZIP tổng hợp. ZIP vẫn đọc được và qua CRC, test SHA bắt sai. ZIP Phase4 là hiện vật lịch sử v2.0, khác corpus P6-05 mới. Bộ ZIP chỉ nạp từ kho đã được cấp quyền. Một lần nén lại có thể khác SHA vì ZIP writer lịch sử dùng mtime tệp nguồn. SHA đã pin quyết định tính hợp lệ của fixture lịch sử.

## 3. SHA và CRLF/LF

Seed statutes trong worktree có CRLF và hash 7e823976… như manifest. Git blob và clean archive LF có hash 6f896286…. Hai bản text có cùng hash sau khi chuẩn hóa EOL và dựng lại đúng corpus logic 1e676f00…. Holdout100 và ZIP được kiểm theo byte gốc của sidecar. Kiểm tra hash logic corpus và checksum raw trả lời hai câu hỏi khác nhau. [Byte và số dòng](sha-eol.json) · [Dựng base](rebuild-base.log) · [Dựng candidate](rebuild-candidate.log)

## 4. Lệnh kiểm từ sạch

Chạy trong PowerShell từ gốc kho. Chọn thư mục Temp mới và một Python 3.11 có pytest cùng phụ thuộc kiểm thử đã được cấp. Tạo archive cho base hoặc candidate bằng SHA tương ứng. Hai test cần phủ nằm trong danh sách bên dưới. Chụp hash file sau phủ trước khi chạy. Lượt kiểm dùng Python 3.11.9, SQLite 3.45.1 và pytest 9.2.0.

~~~powershell
$clean = '<thư mục Temp mới>'
$archive = Join-Path $env:TEMP '<tên archive mới>.tar'
git -c core.autocrlf=false archive --format=tar --output $archive ecd1136179e570e58ced6041d0536bc032d82577 -- VietLawAssist_Cloud_V2 pyproject.toml
New-Item -ItemType Directory -Path $clean
tar.exe -xf $archive -C $clean
$changed = @(
  'VietLawAssist_Cloud_V2/tests/test_phase4_data_and_audit.py',
  'VietLawAssist_Cloud_V2/tests/test_phase4_v21_anti_memorization.py'
)
foreach ($file in $changed) {
  Copy-Item -LiteralPath $file -Destination (Join-Path $clean $file)
  Get-FileHash -LiteralPath (Join-Path $clean $file)
}
$zip = 'VietLawAssist_Cloud_V2/training/artifacts/vietlaw_cloud_v2_phase4_kaggle.zip'
$pin = (Get-Content -LiteralPath (Join-Path $clean "$zip.sha256") -Raw).Trim().Split()[0]
if ((Get-FileHash -LiteralPath $approvedZip).Hash.ToLowerInvariant() -ne $pin) { throw 'Wrong Phase4 fixture' }
Copy-Item -LiteralPath $approvedZip -Destination (Join-Path $clean $zip)
Push-Location $clean
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:CUDA_VISIBLE_DEVICES = '-1'
$env:VIETLAW_LOAD_NEURAL_MODELS = '0'
$env:VIETLAW_AUTO_SPAWN_DAEMON = '0'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:OMP_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
python -m VietLawAssist_Cloud_V2.data.build_databases
python -m pytest -q -ra --tb=short -p no:cacheprovider VietLawAssist_Cloud_V2/tests
Pop-Location
~~~

Đặt approvedZip thành đường dẫn đã được duyệt tại máy nội bộ. Đối chứng nguyên trạng dùng selectors trong log và chạy ở hai cây chưa phủ test. Với frontend, tạo thư mục riêng từ archive, chạy npm ci --no-audit --no-fund, node ./node_modules/typescript/bin/tsc --noEmit -p tsconfig.json và npm run build.

## 5. Tái lập handoff P6-10

Xác minh ZIP P6-10 với handoff.py verify và SHA-256 016ad241ddf4797557466c8429d2c520a1c14d870e18d715c915772738902f8d. Giải nén vào thư mục mới và giữ corpus được cấp ở staging riêng. Dùng Docker build --no-cache trên cây giải nén. Smoke volume đi qua HTTPS loopback tại 28744 với model fixture CPU, kiểm readiness khi ngắt upstream, SSE, Điều 644 và restart API. Phép đo thuộc vận hành local của gói bàn giao. [Xác minh ZIP](handoff-verify.log) · [Log cài/build](handoff-docker-build.log) · [Digest image](handoff-image.txt) · [Log khởi động](handoff-volume.log)

Readiness chuyển 200 → 503 → 200, liveness và tra Điều 644 vẫn 200 khi ngắt fixture. SSE kết thúc đúng ở cả ba pha. Named volume giữ 6/6 hàng lượt sau restart. Kết thúc lúc 12:06:04 GMT+7, exit 0. Project Compose thử đã được dọn.

~~~powershell
docker buildx build --no-cache --load --progress plain --tag vietlaw-p610:opsqa-clean --file VietLawAssist_Cloud_V2/deploy/Dockerfile .
& 'VietLawAssist_Cloud_V2/deploy/evidence_20261211/Invoke-LoopbackSmoke.ps1' -CorpusFile $approvedCorpus -Python $python -Image 'vietlaw-p610:opsqa-clean' -HttpPort 28381 -TlsPort 28744 -Persistent
~~~
