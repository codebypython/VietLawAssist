# Xuất dữ liệu huấn luyện đã qua giám khảo Codex

Trình xuất này dành cho bộ V1/V2 của kế hoạch 3.0-plan.3 và phiếu rà 125 ca đã công bố. Nó tái chạy kiểm định tất định và kiểm mã băm của câu hỏi, phiên bản luật, nội dung gửi giám khảo, phản hồi độc lập và tokenizer. Thư mục xuất ghi đúng nguồn chấm là `independent_agent`, giữ ID phiên và mã băm từng phản hồi. Biên nhận cũng ghi rõ nhà cung cấp chưa xác thực tên mô hình qua API.

## Đối chiếu dữ liệu trên CPU

Chạy từ gốc worktree bằng Python 3.11 với môi trường tokenizer đã khóa. Lệnh sau chỉ in biên nhận. Mã nguồn, phiếu rà và bộ chấm trước đó được dùng đúng phiên bản đã khóa.

~~~powershell
$workspace = 'C:/Users/kien1/.codex/vietlaw-v3'
$python = "$workspace/04-execution/envs/backend/Scripts/python.exe"
$env:PYTHONPATH = "$workspace/03-knowledge/envs/tokenizer-cpu/Lib/site-packages;$PWD"
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
& $python -B -m research.v3.unified.agent_training_export --workspace $workspace
~~~

Khi Kiên hoàn tất [phiếu rà](/C:/Users/kien1/.codex/vietlaw-v3/unified/spot-review-final/index.html), dùng bản JSON do Kiên xuất và SHA-256 do bên tiếp nhận đã kiểm chứng. Mỗi ca có quyết định duyệt và khớp đúng mã băm của phiếu mới nhất. Ca cần sửa sẽ giữ bước xuất ở trạng thái chờ.

~~~powershell
& $python -B -m research.v3.unified.agent_training_export --workspace $workspace `
  --owner-export $reviewFile --owner-sha256 $reviewDigest `
  --output "$workspace/unified/training-release"
~~~

Thư mục đích phải mới. Hai thư mục con `V1` và `V2` có bốn tệp dữ liệu của lệnh `kaggle_job.py freeze`. Chỉ các mẫu Kiên đã duyệt được ghi `spot_checked`. Mọi mẫu còn lại đã qua hai tầng tự động và mang trạng thái `auto_verified` trong dữ liệu huấn luyện. Các kết quả chấm gốc giữ nguyên trạng thái `offline_verified`.

Dùng các mã băm file, split và tokenizer trong `release.json` để kiểm trước khi freeze. Với V1 dùng seed 23 và biên nhận tokenizer `03-knowledge/tokenizer-probe.json`. Với V2 dùng seed 3407 và biên nhận `04-execution/artifacts/E04/001/training/qwen-verified.json`. Cả hai dùng prompt `unified/v2/system.txt`. Ghép mã băm của `release.json` và gói nén do freeze in ra trong biên nhận bảo quản cục bộ. Chỉ gói token, mã chạy và các đầu vào được liệt kê trong hướng dẫn Kaggle cần đưa lên Kaggle ở chế độ riêng. [Hướng dẫn đóng gói và chạy Kaggle](../../../VietLawAssist_Cloud_V2/training/v3/KAGGLE.md)

Biên nhận xuất xác nhận dữ liệu huấn luyện. Việc chạy GPU còn cần biên nhận quota Kaggle thực tế và phép thử tài nguyên. Việc công bố cần hoàn thành các cổng đánh giá riêng của kế hoạch.
