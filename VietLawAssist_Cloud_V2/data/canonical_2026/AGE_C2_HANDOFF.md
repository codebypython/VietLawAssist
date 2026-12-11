# AGE-C2 · bàn giao tích hợp

Base `38513e9e5cafaeb336d4b943cc39ae69d41eaf0b`. Nguồn AGE `ff35009f5f40f6d411c65998bac722080c8e669a`. Port hunk mã và test từ đoạn ecd1136 → ff35009 bằng three-way, tách seed khỏi patch. Điều phối giữ worktree RC; lượt này ghi vào worktree AGE-C2 riêng.

## Seed, nguồn và EOL

Chỉ hai trường `verification_status` và `verification_source` của `BLHS2015_D12` thay đổi. Văn bản Điều 12, Điều 180, curriculum và tập khóa giữ nguyên. Nguồn Điều 12 là bản hợp nhất 135/VBHN-VPQH trang PDF 6. Test chống lệch đối chiếu 28 mục trong khoản 2 với catalogue của solver. [Audit nguồn](age_tf_source_audit.json)

| Hiện vật | SHA-256 |
| --- | --- |
| Statutes ứng viên, blob Git LF | `f691bca007ba55eb2cd1afa391121af6acae9849128bd5902945b2a853d322df` |
| Curriculum, blob Git LF | `46ee129e7296fb30a9aaabb836327fbfd676baf0a8369705bc6a4d655b92ebef` |
| Curriculum, checkout Windows CRLF | `a35e9f7084950b0c7c95f31173a28fef6286b2ef190dd27ee05bf1e7c250681e` |

Manifest trước đó ghim SHA của checkout Windows. Chuẩn hóa riêng CRLF → LF của file curriculum trong checkout cho byte trùng hoàn toàn blob Git. Manifest ứng viên ghim byte Git LF của cả hai seed. Curriculum không có diff.

## SQLite và API

Dựng hai DB trong scratch từ blob Git LF. Kiểm toàn bộ khóa và hàng. Đều có **264 điều, 1.162 khoản và 71 đoạn giáo trình**. Bảng điều chỉ khác hai cột metadata của D12. Hai bảng khoản và giáo trình khớp toàn bộ hàng. D180 khớp toàn bộ giá trị. Logical corpus SHA chung `f6f419e4a4245d468ac60d22badfa05d8c4a73c4232c951a2bdfb6d01cf4f562`. SHA nội dung hàng điều khi bỏ metadata `8ba69a824a861391231291bbaddcd89b9094d75554a2449f69ee728cba26104d`. Byte SHA của hai SQLite khác nhau, bên base `edfebc92991b07e2720c13fcee54138e6cbb427f567875d19673ddf5933d602a` và ứng viên `2d96acfd53d6bdd918178c35b864b70e8accf738a55c4c8827caeaa6c12ed644`.

Replay 23 request AGE qua FastAPI trên DB ứng viên khớp toàn bộ answer và anchor với ff35009, 0 gọi mô hình. Raw SHA `de254a8b55e971d1efa0de0bf6343e5b52263c59f3af03c1ec3e74507957dc1b`. Kiểm AST giữ nguyên 35 hàm ngoài AGE trong symbolic bridge. Mã app và các module INH chuyên biệt giữ nguyên.

## Lệnh và bằng chứng CPU

Thư mục thử `VietLawAssist_Cloud_V2/runtime_data/age_c2_evidence`. Script `build_compare_git_lf.py` lấy `git show 38513e9:<path>` và `git show :<path>` bằng subprocess bytes, dựng DB với `build_vietlaw_db`, rồi kiểm `PRAGMA integrity_check` và hash theo khóa. Chạy với `CUDA_VISIBLE_DEVICES=-1` và Python 3.11. Khi tái lập, dùng scratch mới; Git index phải chứa blob ứng viên đã stage hoặc checkout commit cuối.

Lệnh hồi quy dùng `python -m pytest -q -p no:cacheprovider`, chọn `engine/tests/test_cloud_v2*.py`, `engine/tests/test_criminal_age_solver.py` và các suite CloudV2 `test_criminal_age_v2.py`, `test_inheritance_v2.py`, `test_rag_v2.py`, `test_rag_citation_integrity.py`, `test_holdout_and_freeze.py`. Hằng DB của freeze trong tiến trình test trỏ vào DB ứng viên. Test dense lịch sử 334 mục chạy riêng từ bản sao B có DB và chỉ mục ghim SHA, với fixture và test giữ nguyên. Lần chạy đầu trong worktree sạch ghi 365 pass và một lỗi do thiếu đường dẫn runtime lịch sử. Lượt này kiểm C2 corpus và replay CPU, cùng đối chứng dense B. Kết quả không xác nhận dense index C2 mới hoặc chất lượng sinh GPU.

Xem `seed_receipt.json`, `corpus_comparison.json`, `historical_b_test.log`, `candidate_regression.log`, `c2_api_raw.jsonl` và `code_and_api_receipt.json` trong scratch.

Kết quả cuối: suite ứng viên 365 pass, 1 deselected, exit 0; test dense snapshot B chạy riêng 1 pass, exit 0. Không thay tiêu chí test lịch sử.
