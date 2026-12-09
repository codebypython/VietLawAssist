# Vận hành ứng viên VietLawAssist Cloud V2 trên máy local

Bản thử trên nhánh `task/cloud-v2-serverless-deploy` từ `f56d5dd`. Đối chiếu hash nguồn dữ liệu, phiên bản mã, frontend và model với hồ sơ từng lượt. Trạng thái **chưa đạt nghiệm thu local**. [Hồ sơ đánh giá](../../docs/learning/phu-luc/kiem-dinh/snapshot-134-173-174/README.md)

## Cài đặt và chuẩn bị

1. Dùng Python 3.11, Node và các phụ thuộc của dự án. Với nghiệm thu đã ghi, môi trường là `.venv` và model là `engine/serving/models/qwen2.5-3b-vietlaw-q4_k_m.gguf`. Kiểm `Get-FileHash` model trước khi so lượt chạy.
2. Dựng ứng viên trong thư mục riêng để DB phiên và DB nguồn có thể quay lui độc lập. Dùng lệnh trong hồ sơ đánh giá để dựng SQLite, FTS và BGE-M3. Trên máy RTX 3050 đã đo, xây dense index trước khi chạy llama-server để tránh tranh VRAM.
3. Dựng frontend vào thư mục riêng bằng Vite. Chạy các lệnh từ gốc repo.

```powershell
$vlaSnapshot = '<thư mục chứa vietlaw_v2.db và indices>'
$vlaRun = Join-Path $env:TEMP ('vietlaw-local-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Path $vlaRun
npm --prefix VietLawAssist_Cloud_V2/frontend run build -- --outDir "$vlaRun/frontend"
```

## Chạy trên loopback

Mở terminal chạy model. Cấu hình sau đã qua preflight và hoàn tất mini24 trên RTX 3050 sau khi cấu hình 28 lớp mất kết nối ở lượt sinh đầu tiên.

```powershell
& .\engine\serving\bin\llama-server.exe -m engine/serving/models/qwen2.5-3b-vietlaw-q4_k_m.gguf --alias quality-3b --host 127.0.0.1 --port 18372 --device CUDA0 -ngl 12 --flash-attn off -c 4096 -np 1 --no-warmup
```

Trong terminal chuẩn bị thư mục, khởi động API với DB phiên mới. Cấu hình này tương ứng phép đo trả lời FTS-only.

```powershell
$env:VIETLAW_V2_DB_PATH = "$vlaSnapshot/vietlaw_v2.db"
$env:VIETLAW_DENSE_INDEX_DIR = "$vlaSnapshot/indices"
$env:VIETLAW_SESSIONS_DB_PATH = "$vlaRun/sessions.db"
$env:VIETLAW_FRONTEND_DIST_DIR = "$vlaRun/frontend"
$env:VIETLAW_LOAD_NEURAL_MODELS = '0'
$env:VLLM_BASE_URL = 'http://127.0.0.1:18372/v1'
$env:VLLM_MODEL = 'quality-3b'
$env:VLLM_API_KEY = ''
.\.venv\Scripts\python.exe -m uvicorn VietLawAssist_Cloud_V2.backend.app:app --host 127.0.0.1 --port 18371
```

Mở ứng dụng tại [127.0.0.1:18371](http://127.0.0.1:18371). Kiểm `/health/live`, `/health/ready` và thử một lượt sinh ngắn qua model trước khi chạy bộ đề. Model có thể hiện trong `/v1/models` trước khi đã chứng minh sinh được văn bản.

```powershell
$vlaProbe = @{
  model = 'quality-3b'
  messages = @(@{role='user';content='Trả lời bằng một từ: Việt Nam.'})
  max_tokens = 8
} | ConvertTo-Json -Depth 5
$vlaGenerated = Invoke-RestMethod 'http://127.0.0.1:18372/v1/chat/completions' -Method Post -ContentType 'application/json' -Body $vlaProbe
if (-not $vlaGenerated.choices[0].message.content) { throw 'Model chưa sinh được văn bản' }
.\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.eval.benchmark_chat_quality --base-url http://127.0.0.1:18371 --mini-gate --output-dir "$vlaRun/mini24"
```

Giữ `run_meta.json`, `outputs.jsonl` và bản ghi cấu hình bên cạnh log truy xuất. Dùng [demo PBL6](../../docs/learning/demo-pbl6/README.md) để kiểm bảng thừa kế, nguồn, hỏi tiếp và trạng thái khi mất model. Có thể tắt model riêng bằng Ctrl+C trong terminal model để kiểm offline. Readiness dự kiến 503 và liveness 200 trong khi truy vấn không cần model còn hoạt động.

## Sao lưu và quay lui

- Corpus và index là cặp bất biến theo hash logic. Ghi hash tệp và giữ thư mục bản trước để rollback. Khi đối chiếu với index khác hash, loader trả lỗi hoặc backend chuyển sang chế độ truy xuất suy giảm tùy cấu hình.
- Trước sao lưu phiên local, dừng đúng backend đang ghi. Dùng SQLite Backup API để sao lưu sang tệp mới. Cách này bao gồm các giao dịch đã commit còn trong WAL.

```powershell
.\.venv\Scripts\python.exe -c "import sqlite3,sys; from pathlib import Path; src=Path(sys.argv[1]).resolve(); dst=Path(sys.argv[2]); assert not dst.exists(); a=sqlite3.connect(src.as_uri()+'?mode=ro',uri=True); b=sqlite3.connect(dst); a.backup(b); assert b.execute('PRAGMA integrity_check').fetchone()[0]=='ok'; b.close(); a.close()" "$vlaRun/sessions.db" "$vlaRun/sessions-backup.db"
```

- Để quay lui, giữ lại bản sao phiên, chọn lại frontend và mã ứng dụng theo hồ sơ phiên bản, trỏ cả hai đường dẫn corpus/index về bản trước rồi khởi động lại. Khi đổi phiên bản schema, khởi động thử với bản sao session DB. Kiểm hash trả bởi readiness, tra Điều 644 và kiểm một ca thừa kế trước khi dùng lại.
- Khi qua cổng local, tạo gói phát hành có SHA hoặc digest toàn bộ ứng viên, kiểm lại rollback trên bản sao và ghi receipt QA độc lập trước khi duyệt. Pilot cloud cần thêm phép đo tải, p95, chi phí và quyết định của Kiên.
