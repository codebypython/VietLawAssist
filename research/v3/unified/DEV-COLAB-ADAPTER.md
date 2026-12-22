# Nhập checkpoint Colab V2 T4

`dev_colab_adapter` xác minh export Colab Free của hai nhánh V2. Chỉ checkpoint nằm trong hai ứng viên validation của lượt huấn luyện đầy đủ mới đi tiếp. Gói xuất chứa adapter_model.safetensors, adapter_config.json và receipt.json với nguồn colab_v2_t4. Probe V1 thuộc quy trình riêng.

## Hợp đồng runner và đọc lại

- Runner dùng gói V2 đã khóa cùng `registration.run_arm`, `qlora` và `checkpoint`. Tạo identity bằng `identities(frozen, run_id=..., original_lease_sha256=..., colab_runner_sha256=...)` và đối chiếu SHA nguồn runner trước khi chạy. Cả hai nhánh dùng cùng đăng ký. run_id tại lease là ID của cặp. Các biên nhận và checkpoint dùng ID có hậu tố C3 hoặc C4.
- `lease.json` dùng JSON chính tắc và schema vietlaw-colab-free-v2-lease/1. Gồm schema, plan, provider, tier, gpu, bundle_sha256, seed, run_id, training_source_sha256, colab_runner_sha256, allocation_evidence_sha256, issued_unix, launch_before_unix, expires_unix và arm_seconds với hai khóa C3/C4. Dùng provider colab, tier free và gpu T4. Lấy `kaggle_job.source_pin()` cho mã chung của kịch bản huấn luyện đã khóa. Dùng quan sát phân bổ Colab của điều phối làm chứng cứ cấp phát. Giữ lease gốc cho đăng ký, dùng lease mới khi chạy tiếp.
- Kiểm giờ Unix và chạy tiến trình Linux riêng với CUDA_VISIBLE_DEVICES=0, đúng một NVIDIA T4 hoặc Tesla T4, cùng thời hạn cứng. Ghi run-receipt.json từ registration.run_arm, thêm active_quota_receipt_sha256 bằng SHA lease Colab đang hiệu lực và elapsed_seconds đo theo tiến trình.
- `completion.json` có schema vietlaw-colab-free-v2-completion/1 và các trường schema, provider, tier, run_id, arm, seed, bundle_sha256, training_source_sha256, colab_runner_sha256, registration_sha256, original_lease_sha256, active_lease_sha256, device, visible_devices, cuda_visible_devices, detached_process, exit_code, timeout_seconds, started_unix, finished_unix, run_receipt_sha256, session_sha256 và resume_checkpoint_sha256. Trường cuối bằng null với lượt mới. session_sha256 là mã băm định danh phiên Colab lấy lúc chạy.
- Đặt checkpoint theo thư mục step-000NNN. Khi chạy tiếp, giữ checkpoint nguồn, các ứng viên validation trước đó và mọi log `update-000NNN.json` cũ trong prior/. Checkpoint lưu lịch sử để khôi phục và lược timing/VRAM. Intake so khớp lịch sử từng bước với log gốc đã khóa.
- Điều phối đọc lại bên ngoài Colab, xác minh đóng phiên và lưu JSON chính tắc ngoài cây tải về với schema vietlaw-colab-free-v2-readback/1. Gồm schema, provider, run_id, session_sha256, shutdown_confirmed, readback_unix, completion_sha256, active_lease_sha256, run_receipt_sha256, checkpoint_sha256, resume_checkpoint_sha256 và resume. Trường resume bằng null hoặc chứa step, prior_finished_unix và updates ánh xạ đủ tên update cũ với SHA đã kiểm. Giữ các SHA ở nguồn độc lập.
- Chứng cứ phân bổ, nguồn file và sự kiện đóng phiên do điều phối xác minh. Mã băm xác minh toàn vẹn phần đã lưu. Giữ dữ liệu huấn luyện và optimizer ở kho nội bộ.

## Nạp adapter cho ma trận D80

Chạy các kiểm thử dev_colab_adapter và dev_adapter trước khi dùng tệp xuất mới. Lệnh dưới đây tạo biên nhận và hai tệp trọng số, cấu hình cho một checkpoint đã khóa. Sau khi đối chiếu độc lập SHA của receipt.json, truyền biên nhận đó vào dev_collect theo [hướng dẫn thu D80](DEV-COLLECT.md). C3 và C4 phải cùng nền tảng, cùng mã huấn luyện, cùng bộ V2 và seed.

~~~powershell
python -B -m research.v3.unified.dev_colab_adapter --artifact-root $export --readback $readback --readback-pin $readbackPin --original-lease $initialLease --original-lease-pin $initialPin --active-lease-pin $activePin --completion-pin $completionPin --colab-runner-pin $runnerPin --bundle $v2 --bundle-pin $v2Pin --run-id $pairRun --arm C3 --seed 3407 --checkpoint-pin $checkpointPin --output $newAdapter
~~~

Các trường mang hậu tố quota trong receipt.json giữ định dạng dùng chung. Giá trị Colab là SHA lease Colab. Hiệu quả adapter vẫn phải đo riêng trên D80.

## Chuyển tệp trên Colab Free

Notebook cho phép nạp tệp bằng bảng Files và tải ZIP kết quả ngay trong ô huấn luyện. Dùng Python 3.11 với bản gốc VLA-V2-Segments-010.ipynb đã khóa. Lệnh sau chỉ tạo tệp notebook mới trên máy.

~~~powershell
python -B -m research.v3.unified.colab_transfer VLA-V2-Segments-010.ipynb VLA-V2-Segments-011.ipynb
~~~

Ghi SHA-256 của notebook mới vào tham số --notebook-sha khi chuẩn bị gói và dùng chính notebook đó khi xác minh chuỗi. Hai ô xác định máy T4 và nạp launcher giữ nguyên. Mỗi phiên phải có mã phiên, thời hạn và gói riêng. Không dùng lại gói của một phiên đã ngắt.

1. Xem tình trạng GPU miễn phí trong Resources. Chỉ nhận gói sau khi ô 1 xác nhận T4. Khi nhà cung cấp báo giới hạn, dừng cấp phiên.
2. Chạy ô 2. Tải gói riêng vào /content qua Files. Khi tiếp tục từ một chặng đã xác minh, tải thêm ZIP checkpoint đã tạo bằng lệnh capsule.
3. Chạy ô 3 và nhập SHA-256 từ biên nhận. Tab cần mở để trình duyệt nhận ZIP. Ô 4 chỉ yêu cầu tải lại tệp trong phiên còn kết nối.
4. So khớp mã băm trên máy và chạy inspect-live trước khi ngắt máy. Ghi trạng thái đóng thực tế và kiểm lại chuỗi. Chỉ dùng readback đạt để cấp gói tiếp theo. ZIP chẩn đoán hoặc tệp chưa xác minh không chứng minh huấn luyện hoàn thành.

Colab Free có thể thu hồi máy trước khi xuất được ZIP. Nếu không giữ được checkpoint, ghi nhận chặng thiếu kết quả và tiếp tục từ mốc gần nhất đã kiểm tra. Với chặng đầu bị mất phải cấp lại cặp mới.
