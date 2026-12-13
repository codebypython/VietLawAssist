> Cập nhật ngày 13/12/2026. Xem [bản dùng thử và quyết định phát hành](PILOT-2026-12-13.md) để xem tình trạng web, số liệu thử tải và kịch bản sáu phút mới nhất. Phần dưới lưu mốc phát triển trước đó.

# VietLaw Cloud V2 · Bản bàn giao phiên B

Nhánh `codex/vl-product-v2` từ `94383308ef3ac013dd3dbd4b6e34759b78b92e14`. Mã đã thử tại `18d7caa2d583ec2c19bc5778c669d3ada7302d92`. Commit tài liệu nằm sau mốc này. Lấy SHA cuối từ `git rev-parse HEAD` trong worktree B hoặc `product/STATUS.json` ngoài Git. Chỉ có thay đổi giao diện, kiểm thử sản phẩm và hồ sơ.

| Trước | Hiện tại |
|---|---|
| Điều hướng kỹ thuật và thông số cố định ở màn đầu | Nhập đề ngay, tám mẫu, AUTO, hiện trạng thái qua health, thông tin kỹ thuật thu gọn |
| Đoán điều luật theo chuỗi, dễ lẫn nguồn tham khảo và nguồn khớp | Mở mã điều có trong dữ liệu, phân biệt trích dẫn đã đối soát, hiệu lực và giả định |
| Khó xác định lỗi giữa luồng, cắt lịch sử theo số lượng | Chốt khi đủ sự kiện, ngắt nhận, thử lại chủ động, cảnh báo lưu trữ và xung đột tab |
| Tác vụ mô hình trong giao diện học | Chỉ đọc tình trạng, bốn công cụ kiểm chứng tách riêng, trở về bài và giữ bản nháp |

## Khởi động

PowerShell 7 tại thư mục sau. Dùng Node 22.19, npm 10.9.3 và Python 3.11 trong lần kiểm này. Worktree B đã có node_modules và dist. Khi dựng mới, chạy `npm.cmd ci --no-audit --no-fund` trước. Không thêm phụ thuộc runtime.

```powershell
Set-Location -LiteralPath 'C:\Users\kien1\.codex\worktrees\vl-product-v2\PBL6_VietLawAssist_Unified\VietLawAssist_Cloud_V2\frontend'
```

**Mô phỏng.** Mở hai cửa sổ ở thư mục trên. Cửa sổ một chạy `py -3.11 -B tests/mock_api.py`. Cửa sổ hai chạy `npm.cmd run dev:mock`. Mở [127.0.0.1:15173](http://127.0.0.1:15173/), kiểm nhãn Mô phỏng. Vite chuyển /api và /health đến 127.0.0.1:18012. Mẫu và phản hồi chỉ để kiểm giao diện. Để diễn tập lỗi, thêm `[missing]`, `[broken]`, `[slow]` hoặc `[429]` trước đề. Dừng bằng Ctrl+C ở đúng hai cửa sổ đó.

**FastAPI khi phát triển.** Dùng backend thử riêng đã được cấp, không dùng DB phiên hay tài nguyên vận hành của A. Dừng Vite mock trước. Đặt origin của FastAPI ở shell chạy Vite, ví dụ với cổng mặc định

```powershell
$env:VITE_API_TARGET = 'http://127.0.0.1:8012'
npm.cmd run dev
```

Mở cùng địa chỉ 15173 với hồ sơ trình duyệt riêng. Kiểm tra không có nhãn Mô phỏng và mở Hệ thống. Tùy chọn này dành cho Vite dev. Giữ nguyên đường dẫn tương đối và chỉ truyền origin, không đưa khóa vào VITE_*. Production dùng `npm.cmd run build` rồi phục vụ `dist` từ cấu hình frontend_dist_dir của FastAPI trên cùng origin. Không dùng Vite preview để thay backend. Không có chuyển đổi tự động sang câu trả lời mẫu khi dịch vụ hỏng.

## Tái lập kiểm thử

Dừng hai máy chủ phát triển của B trước khi chạy tuần tự. Các bài trình duyệt tự mở và đóng máy chủ, dùng hồ sơ tạm. Bài smoke dùng FastAPI của checkout hiện hành, các thư viện backend sẵn có, FastAPI 0.119.1, Uvicorn 0.38.0, pytest 9.0.2, Playwright Python 1.61.0 và Chromium có sẵn.

```powershell
npm.cmd run typecheck
npm.cmd run build
npm.cmd test
py -3.11 -B -m pytest -p no:cacheprovider -q ../../engine/tests/test_cloud_v2_product_contract.py
py -3.11 -B tests/fastapi_smoke.py
py -3.11 -B tests/study_e2e.py
py -3.11 -B tests/recovery_e2e.py
```

Hai bài cuối cập nhật ảnh trong docs/product-v2/screens. Kiểm axe dùng bản độc lập trong node_modules để tránh tăng bundle. Sau npm ci, khôi phục từ cache có sẵn của máy bằng PowerShell 7.4 trở lên

```powershell
npm.cmd pack https://registry.npmjs.org/axe-core/-/axe-core-4.14.1.tgz --offline --ignore-scripts --pack-destination ./node_modules
tar -xOf node_modules/axe-core-4.14.1.tgz package/axe.min.js > node_modules/axe-audit.js
py -3.11 -B tests/accessibility.py
```

## Phạm vi bàn giao và quay lui

- [Kết quả](ACCEPTANCE.md) áp dụng cho máy thử, FastAPI nền và các dữ liệu xác định. Chưa đánh giá tốc độ GPU, độ chính xác luật, corpus thật hay mô hình thật. Các thử nghiệm 1.1 dùng giả lập. B-01, B-02 và B-03 đã có thay đổi từ A, cần kiểm lại ở môi trường ghép.
- A kiểm riêng cặp SHA, gateway, các cờ /health, SSE, phản hồi và khôi phục phiên, rồi ghi tổ hợp đã xác minh vào manifest. Chỉ dùng nội bộ với gateway phù hợp. V1 chưa cung cấp tài khoản hay tải đủ lịch sử từ máy chủ.
- Lịch sử phụ thuộc trình duyệt và origin. Lỗi quota hoặc xung đột tab cần xuất nháp trước khi tải lại. Khóa kiểm tra trạng thái chỉ tồn tại trong tab. Khi thiếu khóa cần đối chiếu thủ công. Tránh đưa dữ liệu thật vào bản xuất và ảnh demo.
- Nếu ghép lỗi, ngừng dùng bản ghép. Chọn lại cặp đã xác minh gần nhất trong manifest. Khi chưa có cặp nào, dùng bản nền `9438330` dựng riêng cho kiểm tra kỹ thuật hoặc dùng bản B với mock có nhãn để trình diễn giao diện. Dùng lại cả index.html và assets của cùng một bản dựng. Giữ nguyên nhánh B, DB và khóa lịch sử, xuất bài trước khi đổi bản vì giao diện cũ không đọc v3. Kiểm lại health, một lượt chat và tra cứu trước khi sử dụng. Không reset, ép merge hoặc chuyển sang mock ngầm.

[Chi tiết API](API-COMPATIBILITY.md) · [Demo 6 phút](DEMO-SCRIPT.md)
