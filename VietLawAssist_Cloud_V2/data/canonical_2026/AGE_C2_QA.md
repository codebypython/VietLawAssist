# AGE-C2 · gate QA cho metadata D12

DB lịch sử LAW-180 với metadata D12 cũ giữ gate strict mặc định. DB AGE-C2 chỉ được chấp nhận qua `assert_law180_snapshot(path, allow_verified_d12=True)`. Gate kiểm đúng `verified_official` và đúng chuỗi nguồn 135/VBHN-VPQH đã duyệt của D12. Sau đó phục hồi đúng hai giá trị lịch sử trong bản sao tuple dùng để kiểm hash. ID, văn bản và mọi cột còn lại chịu cùng hash toàn hàng đóng băng. Đồng thời kiểm hash toàn hàng của D180 và hai khoản D180 trong mode AGE.

Hai DB thật đều cho 335 ID: strict với `edfebc92991b07e2720c13fcee54138e6cbb427f567875d19673ddf5933d602a`, AGE với `2d96acfd53d6bdd918178c35b864b70e8accf738a55c4c8827caeaa6c12ed644`. Strict vẫn từ chối DB AGE. Đối chứng sửa `source_doc` D12, `verification_source` D11, giá trị whitelist của D12 và metadata D180 đều bị từ chối dù đếm hàng và logical SHA lưu trong DB giữ nguyên. Log pha đỏ và thứ tự gate cũ được giữ.

## Tái lập CPU

- Runner `runtime_data/age_c2_evidence/qa_full_runner.py` nhận root checkout, thư mục evidence, tên biến thể. Nó kiểm byte SHA DB, đặt `VIETLAW_TEST_CORPUS_DB` và `VIETLAW_TEST_CORPUS_SHA256`, sao chép đúng DB vào runtime thử cô lập, không ghi vào RC.
- Windows chạy worktree AGE-C2. Git LF xuất từ chính blob của cây `e9f05a0a9aad14d6b5bd4b8ec453d3c07424cba6` bằng `git ls-tree -r -z` và `git cat-file --batch`. Lần thử `git archive` theo cấu hình Windows đổi CRLF của hai seed, nên dùng blob bytes trực tiếp.
- Mỗi lượt kiểm toàn bộ `VietLawAssist_Cloud_V2/tests` và `engine/tests/test_cloud_v2*.py`, thêm `engine/tests/test_criminal_age_solver.py`. Test dense lịch sử 334 mục chạy riêng trên bản sao B với DB, metadata và embeddings đã ghim SHA. Giữ nguyên test, benchmark và nhãn holdout.
- Archive Phase 4 v2.0/v2.1/v2.2 khớp SHA đã ghi theo thứ tự `891ba68edc25636955b5bebf26954dbeed0f1a8b8917c6bf2508c22c43cf745a`, `07c62ecda15a5a7191fb83e91bc6ea330febd1352400af0e65423566dd8b1035`, `d7ceff14131421b07a69243d62ab46bb0c37b9e9149ca0bcb796ebae349d4e01`. Loose JSON/JSONL được đối chiếu byte sau chuẩn hóa EOL với archive. Audit v2.1 đọc fixture đóng băng giải nén từ archive đã kiểm. Evidence SHA từng file nằm trong `qa_fixture_receipt_windows.json` và `qa_fixture_receipt_git_lf.json`.

Lệnh đã dùng từ root AGE-C2:

```powershell
$e = (Resolve-Path 'VietLawAssist_Cloud_V2/runtime_data/age_c2_evidence').Path
python -B -X utf8 "$e/qa_full_runner.py" (Get-Location).Path $e windows
python -B -X utf8 "$e/qa_full_runner.py" "$e/git_lf_qa_exact" $e git_lf
```

Chỉ fixture và helper test thay đổi. Logical/content của corpus và byte DB ứng viên giữ nguyên. Không đổi kết quả kỳ vọng của holdout. Hồ sơ đo CPU, không xác nhận chất lượng sinh thật.

Kết quả đã xác minh: Windows 462 pass, 1 deselected, exit 0; Git LF 462 pass, 1 deselected, exit 0. Test dense lịch sử chạy riêng ở mỗi biến thể đều 1 pass, exit 0. Chỉ test dense lịch sử bị tách khỏi suite chính, toàn bộ Cloud V2 tests được chạy. Log: qa_windows_full.log, qa_git_lf_full.log, qa_historical_windows.log, qa_historical_git_lf.log.
