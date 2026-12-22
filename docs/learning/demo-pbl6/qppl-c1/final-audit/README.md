# Audit câu trả lời cuối QPPL

Nhánh `task/pbl6-qppl-final-audit-20261211`. Nền C1 `eb2974f`, phương án dự phòng QPPL ban đầu `fd2f972`. Corpus fixture `f6f419e4a4245d468ac60d22badfa05d8c4a73c4232c951a2bdfb6d01cf4f562`. SHA-256 bộ 11 đề `8a4c9b55eda99394bc5fbac0e028f2d4dce3dc99388eda16658ac66033d41151`.

## Đường trả lời

- Audit toàn bộ phương án quy tắc với danh sách nguồn truy xuất được phép. Phương án phải khớp bản dựng lại từ khoản exact còn hiệu lực, có trích dẫn trong phạm vi và qua cổng mâu thuẫn hiện có. Hai biến thể chèn trích dẫn sai và chèn chế tài sai đều rơi về câu trả lời giới hạn.
- `telemetry.guardrail` theo văn bản cuối. `rejected_draft_audits` giữ riêng kết quả bản nháp và bản sửa bị bác. Nguồn mở rộng của LLM đi cùng câu đã qua cổng. JSON, sự kiện SSE `provenance` và bản lưu SQLite cùng báo nguồn đã chọn.
- `verified_count` đếm trích dẫn khớp corpus trong phạm vi đã kiểm. `source_verification_status` lưu mức đối chiếu của tài liệu. Giao diện dùng nhãn “Khớp trong kho”, kèm mức đối chiếu văn bản chính thức. `claim_entailment=NOT_CHECKED` giữ nguyên khi chưa có phép kiểm ngữ nghĩa tổng quát.

## Tái lập và kết quả

Chạy từ gốc worktree bằng môi trường Python 3.11.9 có dependencies của repo.

```powershell
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:CUDA_VISIBLE_DEVICES = '-1'
$env:PYTHONPATH = (Get-Location).Path
python docs/learning/demo-pbl6/qppl-c1/final-audit/run_cpu_tests.py
python docs/learning/demo-pbl6/qppl-c1/measure_qppl_dev.py --out qppl-final-audit-replay.json
```

| Cổng | Kết quả | Exit |
| --- | --- | ---: |
| TDD trên `fd2f972` | 5 trượt, gồm audit cũ, nguồn SSE sai, lọt trích dẫn và thiếu audit cho nhánh lỗi | 1 |
| ASGI và hồi quy liên quan | 145 đạt, 1 loại khỏi lượt chạy vì dùng bộ đánh giá giữ kín | 0 |
| 11 ca phát triển khóa | 6/6 giả định, 6/6 quy định, 6/6 chế tài, 6/6 căn cứ; 5/11 hỏi lại, 0 hỏi lại thừa, 0 chỉ liệt kê căn cứ | 0 |
| Frontend trên bản sao tạm | TypeScript 5.8.3 và Vite 5.4.21 đạt với Node 22.19.0 | 0 |

Tám ca ASGI mới bao phủ JSON, SSE, mở lại SQLite, repair chấp nhận nguồn mở rộng, HTTP 503, khoản thiếu và hai dạng sai trong phương án dự phòng. Model dùng MockTransport trên CPU. Số đo chưa bao gồm model thật, trình duyệt thật hoặc RC. Vite cảnh báo một chunk nén mã lớn hơn 500 kB. [TDD đỏ](tdd-red.txt) · [Hồi quy CPU](cpu-tests.txt) · [Từng ca đã khóa](cpu-fixture-results.json) · [Build frontend](frontend-build.txt)

Phạm vi quy tắc tự động vẫn là một khoản BLDS 2015 hoặc BLHS 2015 có dạng câu được hỗ trợ. Audit trích dẫn chưa phân tích được mọi cách viết, cũng chưa chứng minh mọi kết luận pháp lý của model. Bản thử này giữ nguyên hai SHA nền. Có thể đối chiếu `git diff eb2974f..HEAD`, hoặc trở lại mức trước bản vá audit bằng cách revert riêng commit ngay sau `fd2f972`.
