
# Xác minh truy xuất D80 trước nghiệm thu

Lệnh này chạy truy xuất từ bản gói staging đã khóa trên CPU, sử dụng đúng kho luật, học liệu và tokenizer trong gói. Lệnh dùng 80 ca phát triển D80 đã công bố. Ngày hiệu lực lấy từ từng ca. Tóm tắt giữ số đếm nguồn trước và sau bộ đóng gói prompt và P95 theo từng lượt có làm nóng một lần. Phép đo dùng prompt ngắn có cấu hình đóng gói chuẩn. Đo prompt thật qua Portal được ghi riêng trong DEV-PROMPT-AUDIT.md.

Chạy bằng Python 3.11 của backend và môi trường tokenizer đã khóa, từ thư mục gốc worktree. Với gói phát hành mới, chọn thư mục và lấy mã SHA-256 đã niêm phong của chính gói đó.

~~~powershell
$vlaCoord = "$HOME/.codex/vietlaw-v3"
$vlaEvidence = "$vlaCoord/unified"
$vlaPython = "$vlaCoord/04-execution/envs/backend/Scripts/python.exe"
$vlaPackage = "$vlaEvidence/stage-v3-final-005"
$vlaManifest = (Get-Content -LiteralPath "$vlaPackage.pin" -Raw).Trim()
$env:PYTHONPATH = "$vlaCoord/03-knowledge/envs/tokenizer-cpu/Lib/site-packages;$PWD"
$env:PYTHONUTF8 = '1'
& $vlaPython -B -m research.v3.unified.release_retrieval `
    --package $vlaPackage --manifest-sha256 $vlaManifest `
    --dispatch "$vlaEvidence/dev/d80.jsonl" `
    --qrels "$vlaEvidence/dev/d80_corpus_qrels.jsonl" `
    --output "$vlaEvidence/ops-007/rag/release-rag-005-next"
~~~

Giữ nguyên bốn tệp đầu ra trong cùng một thư mục. Trường reports.retrieval của cấu hình phát hành trỏ tới retrieval.json. Chép đối tượng trong retrieval-input.json vào trường retrieval của ReleaseInput. Cổng phát hành đối chiếu lại gói staging, tái dựng số liệu từ đúng 80 dòng và xác minh nội dung hai tệp đăng ký d80.jsonl và d80_corpus_qrels.jsonl theo mã băm đã khóa.

Báo cáo chẩn đoán trước đây sử dụng một tệp SQLite học liệu riêng. Cả 71 đoạn học liệu trong tệp đó trùng ID và nội dung với các đoạn trong civil.db của gói 005. Báo cáo nghiệm thu dùng trực tiếp civil.db và academic.sqlite trong webroot. Vì ứng dụng không gắn kho bổ sung nên dùng đúng hai cơ sở dữ liệu giúp phép đo khớp cấu hình truy xuất của Portal. Gói 007 cần chạy lại lệnh sau khi đóng gói để số liệu mang đúng mã băm của bản mới.
