# QPPL · Phạm vi xác nhận lịch hình phạt

Nền `96b353c9bd007c82330135b417ede218742d1723`. Cổng mới chỉ đối chiếu lịch phạt đứng riêng dưới Quy định với lịch phạt được phát biểu khẳng định dưới Chế tài. Nếu cả một danh sách nằm sau phủ định, tiền đề hay ngoại lệ chưa tách được, cổng không dùng danh sách đó làm chứng cứ lặp. Một lịch phạt khẳng định ở câu độc lập vẫn được dùng khi câu phủ định khác phạm vi. Cổng giữ nguyên đoạn có quy tắc xử sự thật, kể cả khi đoạn đó dẫn lại chế tài.

Nhận thêm tiêu đề đậm có gạch, danh sách đánh số, “bị phạt” và dải có gạch ngang với hai mốc đều ghi đơn vị. Chữ ký giữ phân biệt mức tối đa một phía và khoảng hai phía. Cổng vẫn bỏ lọt “50 triệu đồng” đối chiếu “50.000.000 đồng”, dải chỉ ghi đơn vị ở mốc cuối, danh sách pha dấu phẩy và điều kiện/ngoại lệ cần suy luận qua nhiều câu. Phạm vi phủ định phụ thuộc vào ranh giới câu và danh sách nhận diện được. Trường hợp chưa xác định không bị gắn lỗi lặp. Cổng này không xác nhận đáp án đúng luật hay thay đổi hậu quả pháp lý.

## Bằng chứng

- Đỏ trên nền `96b353c` gồm **14 trượt, 9 đạt**, exit 1. Test kiểm phủ định, ngoại lệ, điều kiện, markdown và 4 lượt AUTO JSON/SSE.
- Cổng liên quan sau sửa gồm **72 đạt**, exit 0. Gồm các test QPPL và kiểm toàn vẹn trích dẫn Cloud V2. Lượt mở rộng đầu tiên có 9 lỗi ở suite guardrail Engine cũ vì worktree thiếu `engine/data/db/law_corpus.db`. Cổng Cloud dựng corpus fixture riêng.
- Chạy lại 10 fixture review cũ. Các ca gạch ở tiêu đề, mục đánh số, khoảng có gạch và dạng bị động được repair. Ca phủ định không phát sinh repair vì lý do lặp. Hai đối chứng có hành vi đúng vẫn giữ câu đầu. Cả hai arm review cũ được giữ theo SHA của receipt, không ghi lại.
- Replay chính câu hiện hành từ Cloud v4 QPPL_02 đã lộ. Cũ 1 POST. Mã mới 2 POST cho cả JSON và SSE, hiển thị câu sửa fixture và đọc lại SQLite nguyên văn cùng audit. Sửa ở đây do fixture cung cấp. Chất lượng một lần sinh hoặc repair thật vẫn chưa đo. Exit 0. SHA receipt `739bfde61dcece72ce0fe22e648b0a32ea1cbf779c57c488e1082f001f55a299`. [Biên nhận](replay.json)

## Tái lập trong worktree của bản sửa

Dùng Python có phụ thuộc FastAPI, HTTPX, Pydantic và pytest. Khi cần, `--extra-site` thêm vị trí package còn thiếu cho replay. `$main` trỏ đến checkout điều phối chứa hai kịch bản kiểm cũ. Chỉ mở những dòng đã duyệt từ bản v4.

~~~powershell
$diag = 'docs/learning/demo-pbl6/ca-20261212/diagnostics/qppl-schedule-scope-20261212'
$main = 'D:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/docs/learning/demo-pbl6/ca-20261212/diagnostics'
$raw = "$env:USERPROFILE/.codex/vietlaw-private/quality-20261212/results/cloud-paired-v4/v4/cloud-paired/baseline"
python -B -X utf8 -m pytest -q engine/tests/test_cloud_v2_qppl_schedule_scope.py engine/tests/test_cloud_v2_qppl_final_audit.py engine/tests/test_cloud_v2_qppl_c1_development.py VietLawAssist_Cloud_V2/tests/test_rag_citation_integrity.py
python -B -X utf8 "$diag/replay.py" --review "$main/qppl-section-review" --v4-replay "$main/qppl-v4/replay.py" --capture "$raw" --out "$env:TEMP/qppl-scope-repeat.json"
~~~
