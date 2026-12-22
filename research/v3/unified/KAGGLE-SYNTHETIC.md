# Kiểm tra hạ tầng T4 bằng bộ dữ liệu giả

`kaggle_synthetic.py` chỉ nhận gói thử có SHA-256 `f95c99324bba3d2b3213c0b9e49d0055ac904a3efa3d50931658bb2e0469d25d`. Toàn bộ 192 hàng là tình huống giả tạo từ ID, không dùng dữ liệu sinh viên, đề phát triển hay bộ nghiệm thu. Bản ghi xác thực trong gói này là dữ liệu kiểm thử. Không dùng chúng làm điểm của giám khảo hoặc phiếu rà của Kiên.

Chương trình kiểm đường chạy của C4 trên Qwen2.5-7B-Instruct, revision a09a35458c702b33eeacc393d103063234e8bc28. Chỉ có hai bước cập nhật, checkpoint tạm và một lần nạp lại. Các mẫu dài nhất có 116 token train, 115 token validation và 11 token đích. Trước lượt huấn luyện, vẫn cần thực hiện phép thử đầu vào dài trên [dữ liệu V1/V2 đã duyệt](AGENT-TRAINING-EXPORT.md) theo [hướng dẫn Kaggle](../../../VietLawAssist_Cloud_V2/training/v3/KAGGLE.md). Hai thời hạn áp dụng cho thử nghiệm hạ tầng gồm 30 phút để bắt đầu và kiểm lại quota sau cài đặt, tối đa 45 phút chạy tính cả cài đặt nếu dùng lệnh dưới đây.

## Tạo một script riêng tư

Từ worktree V3, dùng Kaggle CLI 2.2.4. Xác nhận không có job đang chờ hoặc đang chạy trùng lặp. Tính số giây đã giữ chỗ cho job khác trong cùng tuần, đặt `$other` bằng số đó và `$owner` bằng tên tài khoản đã xác minh. Ước lượng bảo thủ cộng thêm 18 giây vào số giây đã dùng để bù sai số của bảng hiển thị hai chữ số thập phân. Ngưỡng dừng là 80% của giá trị nhỏ hơn giữa quota thực và 95.220 giây kế hoạch.

~~~powershell
$out = "$HOME/.codex/vietlaw-v3/unified"
$gpu = "$out/kaggle-006"
$bundle = "$out/training-smoke/synthetic-c4cce8c82c5b47b3bf889e2829702e33/test-bundle.json.gz"
$name = 'vietlaw-v3-t4-' + (Get-Date -Format yyyyMMdd-HHmmss)
$folder = "$gpu/$name"
$row = @(kaggle quota | Where-Object { $_ -match '^GPU\s+' })
if ($LASTEXITCODE -or $row.Count -ne 1) { throw 'Thiếu quota' }
$row[0].TrimEnd() | Out-File -NoClobber -Encoding utf8NoBOM -FilePath "$folder.gpu.txt"
python -B -m research.v3.unified.kaggle_synthetic --folder $folder --name $name --owner $owner `
  --evidence "$folder.gpu.txt" --wheels "$gpu/cu124-lock.txt" --bundle $bundle --limit 2700 --other $other `
  | Out-File -NoClobber -FilePath "$folder.receipt.json" -Encoding utf8NoBOM
if ($LASTEXITCODE) { throw 'Chưa tạo được gói' }
~~~

Đối chiếu lại nguồn, SHA của bootstrap.py, biên nhận, tài khoản, hạn mức và chế độ riêng tư. Tệp khóa gồm 40 gói Linux, Python 3.11 và CUDA 12.4. SHA-256 là `7f3490763e65f4a829e0956a193a7a5fb45f97b15e8e16bf5b7d699d9a765fc6`. Các wheel cài trong thư mục tạm để khớp đúng phiên bản huấn luyện. Cần đủ dung lượng cho 15,23 GB trọng số và ít nhất 2 GiB dự phòng sau khi cài thư viện.

~~~powershell
kaggle kernels push -p $folder -t 2700 --accelerator NvidiaTeslaT4
kaggle kernels status "$owner/$name"
~~~

Chỉ gửi một lần. `QUEUED` xác nhận đã nộp. Khi job kết thúc, tải kết quả bằng `kaggle kernels output`. Đối chiếu SHA-256 do script in trong log với tệp nhận được. Xác minh `vla-probe.json` bằng `kaggle_synthetic.verify`, đối chiếu mã băm nguồn, quota, runner và bộ khóa với dữ liệu đã gửi. Phải có đúng một T4 nhìn thấy được, cả bảy nhóm gradient hữu hạn dương ở cả hai bước, VRAM và cờ xác nhận khôi phục. Kiểm lại quota sau lượt chạy. Nếu hết hạn trong hàng đợi, đợi kết thúc và xác nhận lại quota trước khi tạo lượt mới. Tuyệt đối không đánh dấu đã thử GPU chỉ dựa trên trạng thái job.
