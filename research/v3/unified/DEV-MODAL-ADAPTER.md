# Nhập adapter V2 đã huấn luyện trên Modal T4

Cổng nhập dùng biên nhận hoàn tất Modal và hai kết quả validation tốt nhất của từng arm đã đăng ký. Tệp xuất phục vụ D80 gồm trọng số, cấu hình PEFT và biên nhận phục vụ có nguồn modal_v2_t4. Hai lượt C3 và C4 dùng cùng mã cặp và bộ dữ liệu V2. Mỗi lượt có một job và mã băm riêng.

## Lưu ba nguồn độc lập

- Tệp job.json có JSON chính tắc. Giữ bản cục bộ đã dùng để cấp lượt Modal và SHA-256 đã kiểm. Hạn khởi động là 30 phút kể từ issued_unix. Lượt train có limit_seconds từ 300 đến 43.200, còn deadline_unix trong khoảng issued_unix cộng limit_seconds đến issued_unix cộng limit_seconds cộng 1.800. Cấp tài nguyên và phanh ngân sách nằm ở bộ điều phối.
- Tải run-receipt.json cùng step-* từ đúng task. Đối chiếu mã băm của tệp run với kết quả hàm Modal hoặc log đúng task. Chọn checkpoint có manifest_sha256 trong dev_candidates của biên nhận. Lưu giá trị đã đối chiếu từ biên nhận được nhà cung cấp trả về.
- Tạo readback.json bên ngoài thư mục tải kết quả. Dùng canonical_json của training/v3/checkpoint.py. Ghi app_id, task_id và trường started_unix, finished_unix đã đối chiếu với run-receipt.json. Kiểm trạng thái app đáp ứng stopped và 0 tác vụ, ghi stopped_unix từ quan sát provider rồi ghi observed_unix sau khi đối chiếu. Giữ bản ghi provider gốc, sau đó khóa SHA-256 của readback.json để đưa vào CLI.

Các trường readback gồm schema vietlaw-modal-t4-readback/1, provider modal, workspace vietlawassist-research, environment vla-v3-research, owner_tag, job_sha256, arm, run_id, app_id, task_id, status completed, run_receipt_sha256, observed_unix, started_unix, finished_unix, stopped_unix, provider_state stopped, tasks 0, billed_cost_usd, metered_start_usd và metered_end_usd. Ba giá trị USD là chuỗi thập phân theo số liệu Modal. run_id là mã cặp trong job, trước hậu tố -C3 hoặc -C4. Các trường thời gian là giây Unix nguyên. Tiến trình nhập yêu cầu billed bằng 0, metered_start dưới 16,808 USD, metered_end từ mức trước lượt tới tối đa 21,01 USD.

## Nhập và dùng với D80

~~~powershell
python -B -m research.v3.unified.dev_modal_adapter --artifact-root $download --job $job --job-pin $jobSha --readback $proof --readback-pin $proofSha --bundle $bundle --bundle-pin $bundleSha --run-id $pairId --arm C3 --seed 3407 --checkpoint-pin $validationManifestSha --output $adapter
~~~

Lệnh in SHA-256 của $adapter/receipt.json. Dùng đường dẫn và mã băm này cho hai tham số --adapter-receipt và --adapter-pin trong dev_collect. Thư mục xuất cần mới và nằm ngoài dữ liệu tải về. Tiến trình D80 đọc và xác minh lại biên nhận cùng hai tệp phục vụ.

Kiểm thử dùng dữ liệu mô phỏng và kích thước tensor nhỏ. Dữ liệu đó chỉ dùng cho kiểm tra cổng nhập.

## Xuất hai checkpoint mỗi lượt

Sau khi tải toàn bộ kết quả, dùng `dev_modal_pair.export_shortlist` từ Python 3.11. Đối số `directory` là thư mục `<run_id>/C3-train` hoặc `<run_id>/C4-train`, có đủ `job.json`, `readback.json`, `after.json`, `rpc.json` và thư mục `result`. Đối số `log` trỏ đến stdout nguyên vẹn của một lần chạy trình điều phối, gồm dòng `Lease` và `Readback`. Truyền `expected_job_pin` lấy từ mã băm đã lưu lúc cấp lượt và `app_id` đã đối chiếu với Modal. `bundle` là tệp V2 đã khóa. `output` cần là thư mục mới trong thư mục cha đã tồn tại.

~~~python
from research.v3.unified.dev_modal_pair import export_shortlist, check_sequence

report, pin = export_shortlist(
    directory=training_dir, log=controller_log, bundle=v2_bundle, output=shortlist_dir,
    arm=arm, run_id=pair_id, app_id=observed_app_id, expected_job_pin=registered_job_sha256,
)
~~~

`shortlist.json` giữ mã băm từng biên nhận adapter trong `candidates`, toàn bộ mốc validation và số tiền còn phải dự phòng trong `reserve_usd`. Công cụ đối chiếu mã chủ phiên, ID ứng dụng và tác vụ, trạng thái đóng, chi phí và từng manifest. Nếu một trong hai checkpoint lỗi, cả thư mục xuất chưa được công bố. Trước lượt mới cần đối chiếu trực tiếp ngân sách và danh sách ứng dụng trên Modal, cộng khoản dự phòng của lượt trước vào số chi được ghi nhận.

Để kiểm cặp, gọi `check_sequence(c3_job, c4_job, stopped_unix=c3_report["stopped_unix"])` với hai đối tượng `job.json` đã xác minh. Hai nhánh phải cùng dữ liệu, mã nguồn, khóa wheel, seed và run ID. Mỗi nhánh có chủ phiên riêng. Hoàn tất huấn luyện chỉ cho phép đưa hai checkpoint của mỗi nhánh vào đánh giá D80.
