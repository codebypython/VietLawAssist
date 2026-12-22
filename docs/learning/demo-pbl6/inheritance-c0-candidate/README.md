# Ứng viên thừa kế C từ C0

Commit này có đúng một parent C0 `36e797eceb729b9e5a02c895bcb340fbc0d4a9c1`. Chỉ cần áp commit này lên đúng C0. Phần mã thừa kế mang theo qua `11b1309a40db5b30ec19e0a73ab2f53e9606849d` đã được gộp vào diff. Các ref riêng dưới đây dùng truy vết, không cần cherry-pick thêm.

- Tiếp tục theo phiên `16eca7bb4d7f87c842e58a09f7d78421fa731eaf`, kiểm mốc qua đời và vai quan hệ `cb22609cfa2911fe225a7dba34f79e738792cef0`.
- Phạm vi lần mở đầu `a75940dd50f3980548272a22c26abeb8434f99cc`, di sản ròng `4f085020039dbf2347fadfa97023f8c213c97e6d`, giữ nguồn qua lượt `fbbb9e8c59717f8f732295f4dacb53f575426d9e`.
- Quan hệ qua câu `01bca9f61f9fa4176e08b901ccc3e9e1f3c8653d` và T04 `11b1309a40db5b30ec19e0a73ab2f53e9606849d`.

Bản này mang tám tệp runtime thừa kế từ 11b vào C0 và phát triển tiếp `symbolic_bridge.py` cùng `inheritance_death_order.py`. Trong số đó có `backend/app.py`, `config.py`, `inheritance_continuation.py`, `inheritance_death_order.py`, `session_store.py`, `symbolic_bridge.py`, `contracts/solver_models.py` và `symbolic/inheritance_v2.py`. C0 đã gồm LAW-180 `88621e5`; seed, corpus, holdout và mã nguồn khác của C0 giữ nguyên. Corpus chạy thử có SHA `f6f419e4a4245d468ac60d22badfa05d8c4a73c4232c951a2bdfb6d01cf4f562`, 264 điều. Cờ nối lượt vẫn mặc định tắt.

## Phạm vi qua cổng

- Nhận số tiền đứng trước cụm di sản ròng trong một mệnh đề khẳng định, hoặc số tiền liền trước câu chỉ định rõ `Đây là di sản ròng`. Một mệnh đề về nợ hoặc chi phí trước nhãn ròng vẫn không làm căn cứ ròng.
- SSE hiện phần hưởng đã xác định dù trạng thái là hỏi lại. Ca fixture 924 triệu trả Cường và Thắng 462 triệu mỗi người ở lần đầu, rồi hỏi riêng dữ kiện di sản thứ hai. Cháu Quyên không vào bảng lần đầu.
- Nhận danh sách tên đứng trước cụm `là hai người con của...` và gắn với đúng chủ. Khi đề nói hai người được nêu đích danh mất cùng thời điểm, đối chiếu người con và người mở di sản trước khi xét thế vị. Mô tả chỉ cùng ngày dẫn đến hỏi lại.
- Cách diễn đạt mơ hồ về chủ thể hoặc mốc mất và bài chia đồng thời hai di sản vẫn cần làm rõ. Đo đã thực hiện trên fixture CPU, chưa phải nghiệm thu toàn bộ C0, lời giải 7B hoặc bộ chấm kín.

## Bằng chứng

- TDD phát triển mới trên C0 kèm chuỗi thừa kế trước sửa có 10 trượt, 4 đạt, exit `1`. [Log trước sửa](before.txt)
- Gate API/solver/LAW-180 có **230 đạt**, exit `0`. [Log CPU](cpu.txt)
- Chạy riêng **9 đối chứng nhiều lượt từ test phát triển**, dùng phiên bền vững, xung đột, thiếu dữ kiện, nguồn lượt, phân tách phiên, SSE và cờ gốc. [Log 9 ca](multi-turn-nine.txt)

Chạy `python -m pytest -q engine/tests/test_cloud_v2_inheritance_c_natural.py engine/tests/test_cloud_v2_inheritance_continuation.py` với `CUDA_VISIBLE_DEVICES=-1`. Dùng C0 để quay lại toàn bộ trước tích hợp; dùng cờ `VIETLAW_INHERITANCE_FOLLOW_UP=0` để giữ lối không nối lượt trong ứng viên.
