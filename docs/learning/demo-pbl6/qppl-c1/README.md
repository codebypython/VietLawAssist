# Phân tích cấu trúc quy phạm có căn cứ trên C1

Base `eb2974f6065e8f1887dc71693755d71f441750dd`. Bộ 11 đề phát triển tự soạn được khóa trước khi sửa bằng SHA-256 `8a4c9b55eda99394bc5fbac0e028f2d4dce3dc99388eda16658ac66033d41151`. Ca, mong đợi và lệnh đều nằm trong thư mục này. Không dùng đáp án Blind40 để viết quy tắc hay đánh giá.

## Đường dẫn tới evidence_only

Trace qua API thật với transport giả lập có hai mẫu. `qp-c01` gửi hai bản nháp kết thúc bình thường, cả hai dẫn một khoản không tồn tại. Audit mỗi lượt trả `UNSUPPORTED_REFERENCE`, một trích dẫn, không xác minh được. `qp-c02` có tài liệu exact nhưng cả hai bản nháp thiếu trích dẫn. Audit mỗi lượt trả `NO_CITATIONS`, nên lần sửa vẫn bị cổng hiện tại chặn. C1 trả danh sách nguồn đối chiếu ở cả hai ca. Hai cơ chế tái hiện được trên đề mới. Hồ sơ này không kết luận hai ca của B đã trải qua đúng các bản nháp giả lập trên.

## Hành vi thử

- Giữ luồng sinh và tối đa một lần self-repair. Khi lần sửa vẫn vướng cổng, dùng phương án quy tắc chỉ nếu đủ một khoản exact, còn hiệu lực, có cấu trúc tách an toàn. Đối chiếu lại trích dẫn của phương án đó với nguồn trước khi trả.
- Với mẫu hình sự, lấy đầy đủ chủ thể và điều kiện, diễn đạt cách xử sự ngầm định với phạm vi đã nêu và chép nguyên chế tài trong khoản. Với mẫu dân sự, giữ phần yêu cầu hoặc ngoại lệ nguyên văn. Nếu khoản không ghi chế tài trực tiếp, nói rõ phạm vi này và hướng đối chiếu, không suy từ khoản khác.
- Trích đoạn khớp nhưng dừng trước chế tài được phân tích tới phần đã xác minh và hỏi phần chế tài còn thiếu. Trích đoạn sai, văn bản hết hiệu lực, khoản nhiều điểm hoặc quy phạm chưa đủ cách xử sự có lời hỏi lại riêng. Điều/khoản chưa có căn cứ exact vẫn qua cổng abstain hiện có.

## Số đo riêng

| Chỉ số trên 11 fixture ASGI | C1 trước | Bản thử |
| --- | ---: | ---: |
| Giả định đúng | 1/6 | 6/6 |
| Quy định đúng | 1/6 | 6/6 |
| Chế tài đúng trong phạm vi đoạn | 1/6 | 6/6 |
| Trích dẫn đúng và được corpus xác minh | 1/6 | 6/6 |
| Tỷ lệ hỏi lại | 0/11 | 5/11 |
| Hỏi lại thừa theo nhãn phát triển | 0 | 0 |
| Chỉ hiện danh sách căn cứ | 9/11 | 0/11 |

Trong các đầu ra sau sửa có bốn câu lấy từ quy tắc CPU sau khi nháp và bản sửa giả lập đều trượt. Một ca khớp điều kiện nhưng thiếu chế tài chỉ trả phần xác định được và hỏi thêm. Ca LLM giả lập gửi câu hợp lệ đi qua nguyên luồng. Ở đây LLM đều là MockTransport. Chưa có số đo sinh từ model thật hoặc tổng quát ngoài bộ đã khóa. [Baseline và trace audit](cpu-before.json) · [Candidate](cpu-after.json)

Bộ kiểm thử liên quan đạt **137 test**, exit `0`. Không chạy test ablation dùng bộ đánh giá đã khóa. Lượt rộng ban đầu có fixture mặc định của resolver tuổi trỏ tới DB chưa dựng trong checkout. Lượt cuối dùng DB tạm thực tế cho resolver đó. Cổng đỏ phát triển có 9 trượt, 2 đạt. [Log trước sửa](tdd-red.txt) · [Log hồi quy](cpu-tests.txt)

Chạy `python -m pytest -q engine/tests/test_cloud_v2_qppl_c1_development.py` và `python docs/learning/demo-pbl6/qppl-c1/measure_qppl_dev.py --out qppl-cpu.json` với `CUDA_VISIBLE_DEVICES=-1`. Để đo baseline, truyền `--code-root` trỏ tới bản giải nén Git `eb2974f`. Script dùng đúng ASGI và transport ghi nhận, không gọi upstream mạng.

Phạm vi fallback gồm đúng một khoản đang hoạt động trong BLDS 2015 hoặc BLHS 2015 và cấu trúc câu hỗ trợ. Phân tích bản lịch sử, một điểm riêng, trích đoạn chưa rõ và quy phạm nhiều điều kiện ghép cần chỉ ra nguồn/phạm vi trước khi giải. Corpus, schema và C1 gốc giữ nguyên.
