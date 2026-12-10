# Demo PBL6 · Kiểm tra VietLawAssist trên bản bàn giao local

[Lộ trình năm ngày trước bảo vệ, rubric, thí nghiệm và điều kiện bàn giao](KE_HOACH_5_NGAY.md)

**8–12 phút.** Người trình bày chạy ứng dụng và giải thích một ca đúng, một ca cần căn cứ đầy đủ và một tình huống mất model. Phiên Codex độc lập chạy lại đầy đủ các bước dưới đây và ghi biên bản. Hiện vật được dẫn là bằng chứng của các lần chạy trước trên nhánh công việc từ `f56d5dd`. Ghi xác nhận vào biên bản sau khi đã chạy trên bản bàn giao định danh được. Trạng thái hiện tại **chờ chạy độc lập trên bản bàn giao**.

## 1. Chuẩn bị người chạy và phiên bản

- Từ bản bàn giao, làm theo hướng dẫn khởi động kèm bản đó. Dùng model thật và DB phiên riêng cho demo. Kiểm `/health/live`, `/health/ready`, corpus SHA-256 và model đang phục vụ qua `/api/v1/model/status`. Đặt lại phiên trình duyệt và dùng chế độ `AUTO`.
- Ghi Git SHA, hash bản build frontend, hash corpus logic, hash holdout, hash model và adapter nếu có, chế độ truy xuất, trình duyệt và kích thước màn hình. Nếu dùng worktree có thay đổi, ghi digest của hiện vật và phiên bản mã đã thử. Ghi thời điểm và máy chạy.
- Chuẩn bị hai cửa sổ trình duyệt desktop và mobile. Mở Network, bật giữ log trong phiên rồi lọc các request `/api/v1/chat` và `/api/v1/corpus`. Chụp phần người dùng nhìn thấy. Khi lưu dấu vết, bỏ session ID, token và lịch sử cá nhân. Các đề dưới đây là dữ liệu tổng hợp.
- Có thể dùng [hồ sơ khởi động trên loopback](../phu-luc/kiem-dinh/bao-cao-ky-thuat.md#đường-chạy-đã-kiểm) để tái lập phiên cũ. Chỉ coi phiên là lần chạy lại của bản bàn giao sau khi các dấu phiên bản khớp.

## 2. Câu hỏi, căn cứ và điều cần quan sát

### D1 · Tự kiểm khoản chia thừa kế

> Ông A và bà B có tài sản chung là 1,2 tỷ đồng. Ông A chết không để lại di chúc. Hàng thừa kế thứ nhất còn vợ là bà B, 2 con thành niên (C1, C2) và mẹ đẻ của ông A là bà M. Hãy chia di sản thừa kế.

Theo dữ kiện bài tập, phần của ông A trong khối tài sản chung là 600 triệu đồng và di sản ròng giữ mức đó. Chia theo pháp luật cho B, C1, C2 và M, mỗi người 150 triệu đồng. Phần 600 triệu bà B vốn sở hữu độc lập với phần 150 triệu bà được thừa kế. Xem BLDS 2015 Điều 612 về phạm vi di sản, Điều 650 về chia theo pháp luật, Điều 651 về hàng và suất thừa kế và Điều 660 về phân chia. Điều 644 dùng cho đối chiếu người thừa kế không phụ thuộc nội dung di chúc, còn đề này xác định không có di chúc. [Nguồn BLDS 91/2015/QH13](https://vbpl.vn/)

- **UI.** Gửi trong Hỏi đáp & Giải đề. Kiểm đủ năm bước và số tiền cạnh từng tên. Mở X-Ray bằng nút trên workspace hoặc **Xem suy luận** dưới tin nhắn. Đối chiếu **Symbolic Anchor** với lời giải. Mở Điều 651 từ nguồn đối chiếu nếu có. Nếu nguồn thiếu, ghi rõ khả năng tự kiểm bị giới hạn và thử mở cùng điều qua **Tra cứu Pháp điển**.
- **API.** `POST /api/v1/chat` với `archetype_mode: "AUTO"` và `stream: true`. Kiểm `provenance`, `symbolic_anchor`, `answer`, `telemetry` và `[DONE]`. Kỳ vọng `mode: "CIVIL_INHERIT"`, `answer_source: "symbolic"`, `outcome: "answer"`. So theo tên và số tiền. Đánh dấu trượt nếu bảng chia theo người khác với câu trả lời, kể cả khi tổng cân.
- **Đã thấy.** Lượt trước trả 300 triệu mỗi người trong lời giải dù solver cho 150 triệu. Lượt bản sửa có 150 triệu cho từng người ở API và Edge desktop/mobile. [Trace trước sửa](../phu-luc/kiem-dinh/bang-chung/cloud-sse.jsonl) · [Kiểm Edge sau sửa](../phu-luc/kiem-dinh/ban-sua/candidate-browser.json)

### D2 · Mở nguồn rồi hỏi tiếp

> Ở bài của ông A, vì sao bà B nhận 150 triệu tiền thừa kế? Dựa vào Điều 612 và Điều 651 Bộ luật Dân sự 2015, hãy phân biệt phần bà B đã sở hữu trong tài sản chung với phần bà được thừa kế.

- **UI.** Hỏi tiếp trong chính phiên D1. Mong câu trả lời phân biệt 600 triệu sở hữu sẵn và 150 triệu thừa kế, hoặc hỏi lại dữ kiện cụ thể nếu thiếu ngữ cảnh. Mở nguồn và kiểm tên văn bản, số điều, nội dung khoản. Ghi những gì UI hiển thị nếu không đến được nguồn từ câu trả lời.
- **API.** Trong Network, kiểm request lượt hai dùng lại session và có các tin nhắn trước đó. Ghi số tin và cờ dùng lại session. Một câu đầy đủ dữ kiện có kết quả giống nhau ở phiên mới và cũ chỉ chứng minh câu đó trả lời được. Để kiểm vai trò của lịch sử, chạy đối chứng bằng câu rút gọn “Bà ấy nhận bao nhiêu tiền thừa kế và vì sao?” ở cả hai phiên. Ở phiên mới, phải hỏi lại hoặc nêu rõ thiếu ngữ cảnh. Ghi riêng kết quả chuyển lịch sử và chất lượng hiểu lịch sử.
- **Đã thấy.** Edge ở lần kiểm gốc dùng cùng session và gửi hai tin nhắn ở request lượt hai. Cả hai lượt của phép kiểm đó bị từ chối. Chất lượng nội dung D2 còn chờ kiểm. [Dấu vết hai lượt](../phu-luc/kiem-dinh/bang-chung/browser-followup.json)

### D3 · Kiểm số điều và phạm vi nguồn luật

> Phân tích cơ cấu quy phạm pháp luật của Điều 45 Luật Đất đai 2024 về điều kiện thực hiện quyền chuyển nhượng quyền sử dụng đất.

- **UI.** Trên corpus lịch sử, Điều 45 chưa có. Quan sát lời từ chối chỉ rõ điều thiếu. Mở Tra cứu Pháp điển và lấy Điều 12 để kiểm rằng Luật Đất đai 2024 vẫn có trong kho. Nếu snapshot bàn giao đã có Điều 45, mở bản đó và kiểm đủ căn cứ theo câu hỏi trước khi chấm câu trả lời. [Luật 31/2024/QH15](https://vbpl.vn/)
- **API.** `GET /api/v1/corpus/lookup?law_code=LDD2024&article_number=12` xác định đúng văn bản. Đối chiếu với `law_code=LDD2024&article_number=644`, kỳ vọng 404. Thử `law_code=BLDS2015&article_number=644&clause_number=99`, kỳ vọng 404 vì kho không có khoản này.
- **Đã thấy.** Ứng viên đã từ chối vì thiếu Điều 45 và nêu mã luật cụ thể. Phép kiểm trước đó từng giải thích nhầm rằng cả Luật Đất đai 2024 vắng mặt. [Đầu ra bản sửa](../phu-luc/kiem-dinh/ban-sua/mini24-3b/outputs.jsonl) · [Trace giao diện gốc](../phu-luc/kiem-dinh/bang-chung/browser.json)

### D4 · Một ca cần model thật và có thể phản biện

> Phân tích cơ cấu quan hệ pháp luật khi anh A (22 tuổi, nhận thức bình thường) ký hợp đồng mua một chiếc xe máy với cửa hàng B.

Kỳ vọng bài giải có chủ thể, khách thể và nội dung gồm quyền, nghĩa vụ tương ứng. Holdout ghi khả năng xác định cửa hàng B là pháp nhân, còn đề chỉ nêu tên cửa hàng. Khi chấm, ghi điểm mơ hồ này và giải thích tư cách chủ thể có điều kiện. Đối chiếu ba căn cứ có trong nhãn là Điều 16, 20 và 385 BLDS 2015. Có thể kiểm thêm Điều 430 về hợp đồng mua bán tài sản. Ghi từng căn cứ tìm được và câu trong lời giải mà căn cứ hỗ trợ. [Holdout chứa kỳ vọng và nhãn căn cứ](../../../VietLawAssist_Cloud_V2/contracts/holdout_v2.json)

- **UI.** Trước khi thử mất kết nối, gửi câu này qua model thật. Đọc bài giải và mở căn cứ hay X-Ray. Tự chấm từng thành phần theo [rubric](../../../VietLawAssist_Cloud_V2/contracts/eval_rubric_schema.json). Ghi nếu UI chỉ hiện nguồn gợi ý hoặc lời fallback.
- **API.** Kiểm `telemetry.outcome`, `telemetry.raw_llm_used` và `[DONE]`. HTTP 200 chỉ xác nhận đã nhận luồng. Nếu ca fallback, ghi nhận là chưa đạt nội dung và đối chiếu từng ID nguồn với nhãn.
- **Đã thấy.** Cả ba ca QHPL trong mini-gate 3B đã fallback. Ca này còn thiếu căn cứ trong lần đo FTS-only. Tái lập để xác định phần nào đã được sửa ở bản bàn giao. [Mini-gate](../phu-luc/kiem-dinh/ban-sua/mini24-3b/outputs.jsonl) · [Top 5](../phu-luc/kiem-dinh/ban-sua/rag-holdout-100.json)

### D5 · Mất kết nối model

- **Điều kiện.** Dùng backend thử nghiệm với DB phiên tạm và cấu hình loopback trỏ tới cổng đã xác nhận không có listener. Hoặc dừng đúng tiến trình model vừa khởi động riêng cho demo. Giữ backend, frontend và corpus ở cùng phiên bản.
- **UI.** Gửi lại câu D4 và ghi thông báo nguyên văn. Câu phải cần model và truy xuất phải qua gate để quan sát lỗi kết nối. Nếu D4 từ chối ngay ở retrieval, chọn câu cần model mà phiên online vừa gọi model thật, ví dụ HOLD_V2_THEORY_001 trong holdout. Giữ một cặp online/offline với chính câu đó. Kiểm UI có phân biệt mất model với thiếu căn cứ không. Thử mở Điều 644 qua Tra cứu và thử lại D1 để kiểm phần vẫn hoạt động khi model offline.
- **API.** `/health/live` trả 200, `/health/ready` trả 503 với `ready: false`. Ở đường chat cần model, SSE có sự kiện `error`, `outcome: "error"` và marker `[DONE]` khi luồng hoàn tất bình thường. Luồng HTTP có thể vẫn là 200. Cùng request `stream: false` phải trả 503 ở nhánh có lỗi từ model. Nếu tra cứu và solver tiếp tục chạy, ghi bằng chứng tách khỏi ca phụ thuộc model.
- **Đã thấy.** Lượt offline gốc báo `ready: true` dù model mất kết nối. Bản sửa đổi readiness. Ca UI offline trên bản bàn giao còn chờ xác nhận. [Bằng chứng offline gốc](../phu-luc/kiem-dinh/bang-chung/cloud-offline.json) · [Hồ sơ bản sửa](../phu-luc/kiem-dinh/ket-qua-ban-sua.md)
- **Kiểm API bổ sung.** Với corpus `e67df632f17d7924e8f7840e2b1e41270e941f393a74a62a883dfc3eb609d2b9`, DB phiên tạm và model trỏ đến cổng loopback đóng, liveness/readiness trả 200/503. D1 trả `answer` với nguồn `symbolic` và JSON 200. HOLD_V2_THEORY_001 trả SSE 200, `error`, `[DONE]` và JSON 503. Ba lookup của D3 lần lượt trả 200, 404 và 404. Phép kiểm dùng FastAPI TestClient với kết nối upstream thật tới cổng đóng. Giao diện và model online thuộc lượt kiểm độc lập.

## 3. Biên bản cho phiên chạy lại độc lập

Sao chép bảng này sang hồ sơ bằng chứng của lượt chạy. Gắn ảnh, câu trả lời hiển thị và tệp SSE đã bỏ thông tin phiên cho từng ca. Nếu UI và API lệch, ghi chính xác giá trị khác nhau và tầng đầu tiên cho thấy lệch.

| Ca | Desktop và mobile hiện gì | HTTP, mode, outcome và nguồn | Đã đối chiếu căn cứ/kết quả | Bằng chứng, lỗi và kết luận |
| --- | --- | --- | --- | --- |
| D1 · Bảng thừa kế | | | | |
| D2 · Hỏi tiếp và mở nguồn | | | | |
| D3 · Phạm vi căn cứ | | | | |
| D4 · QHPL qua model thật | | | | |
| D5 · Mất kết nối model | | | | |

Thêm tên phiên chạy lại, dấu phiên bản và kết quả **đạt / trượt / chưa kiểm**. Với ca ảnh hưởng đáp án, ghi mức độ và mã lỗi theo hồ sơ chất lượng. Hai câu cần trả lời khi bàn giao là **bản này còn trả sai ở đâu** và **người học có tự phát hiện được từ nguồn và dấu vết trên giao diện không**.

## 4. Phản biện sau demo

- **Tìm đúng điều đã đủ chưa?** Đọc HOLD_V2_QPPL_002: gọi được model và runner ghi đã trả lời, nhưng đáp án đặt hình phạt vào “quy định” và ghi “Chế tài: Không có”. Đọc Khoản 1 Điều 173 theo phiên bản hiệu lực để củng cố lập luận. [Đầu ra lưu](../phu-luc/kiem-dinh/ban-sua/mini24-3b/outputs.jsonl) · [Đối chiếu nguồn](../../../VietLawAssist_Cloud_V2/data/canonical_2026/source_audit_2026-12-09.json)
- **Bảo toàn tổng có đủ để tin kết quả thừa kế không?** Bảng đúng tổng vẫn có thể tráo khoản tiền giữa hai người. D1 phải so từng hàng theo danh tính. Đổi một đầu vào và giải thích phần nào thay đổi trong [lab nghiệp vụ](../03-nghiep-vu-va-danh-gia/04-symbolic.md).
- **Khi nào mở rộng thử nghiệm?** Demo đo một số hành vi quan sát được. Đánh giá sản phẩm dùng bộ đề khóa và tập chấm mù, chấm riêng kết luận, căn cứ, barem. Pilot còn phụ thuộc cổng local, đo tải và quyết định của Kiên. [Hồ sơ hiện tại](../phu-luc/kiem-dinh/ket-qua-ban-sua.md)
