# Chuẩn bị bản V3 để kiểm thử staging

Lệnh dưới đây tạo bản dựng cục bộ với mã nguồn backend, giao diện đã biên dịch, SQLite đã đối chiếu kiểm toán và tokenizer Qwen đã xác minh SHA-256. Dùng thư mục đầu ra mới cho mỗi lần tạo. Từ thư mục gốc của worktree V3, chạy bằng Python 3.11 trong môi trường backend.

```powershell
$coord = "$HOME/.codex/vietlaw-v3"
$python = "$coord/04-execution/envs/backend/Scripts/python.exe"
$package = "$coord/unified/stage-preflight"
& $python -B -m research.v3.unified.stage_bundle prepare --repo . --output $package `
   --legal "$coord/unified/legal-next-4-final/vietlaw_legal.db" `
   --academic "$coord/unified/academic/academic.sqlite" `
   --tokenizer "$coord/03-knowledge/locks/tokenizer-cpu/assets"
```

Mỗi SQLite cần báo cáo xây dựng đi kèm tên `audit.json`. Giao diện được dựng lại trong thư mục tạm bằng `npm ci --offline`, `npm run typecheck` và `npm run build`. Cần sẵn Node.js, npm và cache cho đúng package-lock. Ghi SHA-256 ở dòng cuối vào hồ sơ kiểm thử độc lập và dùng nó để xác minh lần sau.

```powershell
& $python -B -m research.v3.unified.stage_bundle verify $package <SHA-256-đã-ghi>
```

Chỉ `webroot/` chứa tệp chạy. `manifest.json` ghi trạng thái Git, băm riêng từng tệp, môi trường staging, băm đầu vào giao diện và các phiên bản dữ liệu. Gói chứa nội dung ôn tập đang được giao diện tải và các kho chỉ đọc. Tài khoản giả, khóa truy cập và cơ sở dữ liệu phiên phải cấp riêng khi chạy staging.

## Kiểm tra riêng trước khi chuyển phiên bản

Dùng [quy trình staging RPC](PRIVATE-STAGE.md) với mã băm của đúng bản dựng. Phần kiểm tra Linux dùng ảnh Debian 12, Python 3.11.18 và khóa 33 wheel được kiểm tra SHA-256. Mỗi lần thay đổi gói cần xác minh lại cả manifest, cấu hình và Volume riêng. Bản thử nghiệm cục bộ có thể kiểm tra cổng đăng nhập, lịch sử, phân quyền và khôi phục. Chỉ lượt chạy thật trên L4 mới đo được chất lượng và độ trễ Qwen.

Web v18 vẫn dùng cấu hình hiện hành. Chỉ chuyển sau khi đạt các cổng nghiệm thu, có kết quả diễn tập khôi phục và Kiên xác nhận theo mục 5.6 của kế hoạch V3.
