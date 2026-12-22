# VietLawAssist — kế hoạch năm ngày trước bảo vệ PBL6

Kiên phụ trách. Mốc lập kế hoạch 11/12/2026. Đây là kế hoạch và tiêu chí nghiệm thu; kết quả lịch sử có ghi nguồn riêng. D1–D5 là năm ngày làm việc tính từ lúc bắt đầu. Ngày bảo vệ và hạn nộp theo thông báo của học phần.

## 1. Quyết định phạm vi

**Bảo vệ một ứng dụng duy nhất là Cloud V2 trong repo Unified.** Sản phẩm giúp sinh viên học Pháp luật đại cương giải bài tập, kiểm tra căn cứ và nhận biết khi đề thiếu dữ kiện. Đóng góp cần chứng minh là hiệu quả của truy xuất lai và việc kết hợp LLM với bộ giải tất định trong bài tập luật Việt Nam. Đóng góp huấn luyện là một giả thuyết riêng, kiểm định bằng thí nghiệm cùng model nền. Enterprise là nền sản phẩm sau bảo vệ với tài khoản, quản trị corpus và triển khai nhiều người dùng. Giữ hai Git root và kho model dùng chung. Bản trình diễn, slide, kết quả và nhãn phiên bản phải cùng nói về Cloud V2.

| Phương án | Công và ảnh hưởng | Bằng chứng có thể bảo vệ | Quyết định |
|---|---|---|---|
| A. Bản tối thiểu | Dùng 8 giờ thao tác tổng nếu server, dữ liệu và bản nháp sẵn. Đưa baseline lên web, kiểm lại FTS/hybrid, hoàn thiện hồ sơ. | Một ứng dụng thật, đối sánh retrieval, hồ sơ vận hành, kiểm thử và giới hạn đo được. | Phương án dự phòng khi thời gian hoặc GPU thiếu. |
| B. Bản nghiên cứu | Năm ngày × 8 giờ thao tác; giữ một lượt máy chính trong trần chờ 15 giờ. Thêm đối chứng Base/C3b, sửa hai lỗi có căn cứ, chấm độc lập và diễn tập. | Bằng chứng cho cả hiệu quả retrieval và tác dụng của fine-tuning. Ứng dụng phục vụ cấu hình tốt nhất đã qua cổng. | Khuyến nghị nếu 8 giờ là ngân sách mỗi ngày. |

**Ngày 1 phải xác nhận với GVHD** tình trạng đăng ký cá nhân vì kế hoạch lớp ghi nhóm 2–3 SV; biên nhận hai báo cáo tiến độ cho thầy Thắng, xác nhận khối lượng, thời hạn và lịch lấy chữ ký trước bảo vệ. Kế hoạch ghi thiếu báo cáo tiến độ được xem như không thực hiện đồ án. Nếu thiếu, hỏi ngay cách bổ sung theo quy trình thật. Điểm quá trình 40% do GVHD chấm, bảo vệ 60% qua slide và trả lời hội đồng. Các trọng số dưới đây thuộc rubric dự kiến. [Kế hoạch học phần](<C:/Users/kien1/Downloads/Ke hoach trien khai Project 6 DA chuyen nganh 1_NNN.md>)

| Tiêu chí | Điểm | Minh chứng mang ra trình bày |
|---|---:|---|
| Cấp thiết, ứng dụng | 1 | Một bài làm sinh viên cần tự kiểm bằng điều/khoản và một tình huống phải hỏi lại. Xác định người dùng, nhu cầu, phạm vi văn bản, giới hạn hiệu lực. Nếu có người dùng thử, ghi số người và phản hồi thực. |
| Kết quả giải quyết nhiệm vụ | 3 | URL HTTPS, ứng dụng gọi API và model thật, sơ đồ triển khai, kết quả đối sánh, một lỗi có bằng chứng trước/sau, bảng kiểm thử ba lớp. |
| Am hiểu giải pháp | 2 | Kiên giải thích FTS/dense/RRF/rerank, QLoRA và loss masking, giới hạn của guardrail, chọn mẫu số, trường hợp solver đúng nhưng lời giải sai. Trả lời bằng một ca có thật. |
| Quyển báo cáo | 2 | Nhu cầu → thiết kế → dữ liệu → thí nghiệm → triển khai → kiểm thử → giới hạn. Mỗi số liệu có mẫu số, run ID và nguồn; mỗi hình có chú thích và dẫn trong bài. |
| Slide và demo | 2 | Demo trên URL thực, mở căn cứ, xem kết quả, tải lại phiên, trả lời một đề thiếu dữ kiện. Bản local và video của đúng phiên bản dự phòng sự cố mạng. Hai lượt diễn tập bấm giờ. |

**Học từ PBL7.** Mẫu là ứng dụng trắc nghiệm Lịch sử dùng RAG sinh lời giải, tinh chỉnh LLM, rồi phục vụ qua web. Nên học cách tách bảng retrieval, bảng dữ liệu/epoch/giờ chạy/điểm test và hình nghiệp vụ; phân tích được vì sao nhóm báo cáo Qwen đạt 70% TRAIN_VAL và 55% TEST. VietLaw dùng bài tự luận, căn cứ pháp lý, lỗi nghiêm trọng và phép tính chính xác. Đối chứng cần chung đề, luật và bộ chấm. Không chuyển các tỷ lệ chính xác MCQ hay số giờ train của PBL7 thành chỉ tiêu VietLaw. [Báo cáo PBL7, chương 3–4, bảng 2, 7, 9](<C:/Users/kien1/Downloads/Baocao_PBL7.docx>)

## 2. Điểm xuất phát và việc còn thiếu

| Có thể tái sử dụng | Phải bổ sung trước khi tuyên bố đạt |
|---|---|
| Unified đang ở `07b3006`, có script audit corpus chưa track. M4 có phiếu chấm tay, 218 test đã qua, Mini24 đạt 23/24 và demo Edge. | Tạo nhánh công việc từ SHA đã kiểm tra, giữ riêng file hiện có. Xác minh build, corpus, index, model, adapter và protocol trên bản cuối. Bản demo độc lập trên đúng gói giao còn chờ xác nhận. |
| M4 dùng 263 điều, 11 điều có nhãn verified_official. Holdout100 FTS/Hybrid Recall@5 lần lượt 59,23%/71,86%. | Chốt nguồn chính thức, ngày hiệu lực và điều/khoản trọng điểm; dựng lại index khi đổi corpus. Ghi đúng phạm vi đã xác minh. |
| Blind40 có 28/35 ca ngoài bẫy đạt ≥7, 5/5 bẫy được từ chối, 2 lỗi nghiêm trọng. Điểm ngoài bẫy 273/35 = 7,80; toàn bộ 323/40 = 8,075. | Sửa nhầm Điều 134/138 BLHS và thiếu căn cứ/kết luận Khoản 5 Điều 630 BLDS. Blind40 thành tập hồi quy sau khi phân tích lỗi. Đánh giá khái quát bằng họ đề mới. |
| Training pack v2.2 có SFT 1.020 train + 135 val, DPO 267 train + 43 val; báo cáo audit dữ liệu đã lưu. Có notebook C3b, harvest, C4 và export. | Phải có log job, checkpoint, hash, phân tích lỗi và phép so Base/C3b mới kết luận về lượt train này. Đối chiếu corpus của training pack với corpus demo bằng cùng quy tắc hash và đối chiếu nội dung các điều thay đổi. |
| Có Dockerfile/Compose, frontend và API, bằng chứng local. Enterprise có pilot E5/7B và UI quản trị trên nhánh `af8613a`. | Cloud V2 cần URL và bằng chứng truy cập từ mạng ngoài, model thật và runbook tự cấu hình server. Số đo của Enterprise chỉ dùng làm tham khảo có nhãn. |

Nguồn nội bộ: [hồ sơ M4](../phu-luc/kiem-dinh/README.md) · [phiếu Blind40](../../../VietLawAssist_Cloud_V2/eval/acceptance/m4_qwen7b/blind40_manual_audit.json) · [manifest train](../../../VietLawAssist_Cloud_V2/training/artifacts_v22/dataset_manifest.json) · [runbook Kaggle](../../../VietLawAssist_Cloud_V2/training/PHASE_4B_KAGGLE_GUIDE.md) · [Compose](../../../VietLawAssist_Cloud_V2/deploy/docker-compose.yml).

## 3. Lịch triển khai và điểm dừng

Một mã bên dưới là một issue đề xuất, một người phụ trách (Kiên), tối đa hai ngày. Các mã chưa phải số issue GitHub. Mỗi ngày có 8 giờ chủ động ở phương án B. Job máy có thể chạy trong lúc Kiên làm tài liệu, server hoặc kiểm thử. Số giờ là phân bổ công việc; thời gian máy phải đo sau smoke.

| Ngày | Giờ của Kiên | Issue, quan hệ phụ thuộc và đầu ra cuối ngày |
|---|---|---|
| D1 | 1h hành chính và nguồn lực; 2h đóng baseline; 2h luật/tập đề; 2h server; 1h preflight Kaggle | **P6-01** xác nhận tiến độ, chữ ký, quyền dùng VM/IP/tên miền và GPU. **P6-02** chốt commit, model, manifest, barem và phân nhóm đề; lưu kết quả gốc, chuẩn bị điều/khoản chính thức và tập mới trước khi tối ưu. **P6-03** bắt đầu cài VM và chứng minh frontend → API truy cập được từ mạng khác. **P6-04** khởi động notebook 2 bước, thử lưu/nạp adapter, xác nhận input sạch, ETA và quota. **Mốc cuối ngày:** danh sách thiếu có chủ xử lý, manifest và run ID smoke. Nếu VM chưa sẵn, đặt phương án server thay thế ngay. |
| D2 | 3h sửa hai lỗi; 2h deploy; 2h chốt dữ liệu/chạy thí nghiệm; 1h viết phương pháp | **P6-05** dùng nguồn hiệu lực, sửa corpus/truy xuất/kiểm tra tính phù hợp; test câu mới cùng loại, tái tạo corpus/index rồi cố định cho mọi cấu hình. **P6-03** đóng sau khi URL HTTPS phục vụ một câu qua 7B thật. **P6-04** sau khi kiểm tra các mẫu bị ảnh hưởng bởi luật, launch C3b; **P6-06** chạy FTS/hybrid và Base với cùng corpus cuối. Ghi log trong khi máy chạy. **Mốc:** URL thật, snapshot corpus, cặp baseline, checkpoint đầu. |
| D3 | 2h xuất và nạp checkpoint; 3h chạy/chấm đối chứng; 2h E2E/thiết bị; 1h phân tích lỗi | **P6-06** nạp adapter vào đúng base; xác minh runtime báo đúng artifact. So đầu ra Base/C3b trên cùng đề; chấm ẩn. **P6-07** kiểm tra truy cập desktop và điện thoại 4G/5G, mạng chậm và một lần lỗi upstream. **Mốc:** kết quả có thể kiểm tra, bảng thắng/hòa/thua và log mạng. Nếu adapter chưa sẵn, giữ Base để hoàn tất deploy và bộ test. |
| D4 | 2h chấm hồi quy và chốt phiên bản; 2h phần cứng/khôi phục; 3h báo cáo; 1h slide | **P6-08** chọn 1 bản demo theo cổng ở mục 4; chạy lại Blind40 và các test chịu ảnh hưởng; chốt release candidate với digest. **P6-07** đóng ma trận dưới đúng cấu hình. **P6-09** ghép ảnh thật, bảng kết quả và hồ sơ triển khai vào bản DOCX sẵn có. **Mốc:** cuối D4 khóa tính năng và model; thiếu kết quả thì ghi trạng thái cùng tác động. |
| D5 | 2h hoàn thiện báo cáo; 1,5h slide; 1,5h đóng gói/thử trên môi trường sạch; 2h diễn tập; 1h ký/nộp/dự phòng | **P6-09** xuất PDF, kiểm trang, nguồn và phụ lục. **P6-10** thử dựng lại từ gói, chạy demo độc lập, diễn tập 2 lượt và 5 câu phản biện; đối chiếu 5 sản phẩm nộp, chữ ký và biên nhận. **Mốc:** một thư mục bàn giao có manifest, URL, hướng dẫn, bằng chứng và bản dự phòng khớp SHA. |

**Nếu 8 giờ là tổng thời gian thao tác cho cả năm ngày**, dùng phương án A ngay với D1 1h30 (hành chính, server, chốt hiện vật); D2 2h (public deploy, xác minh model, smoke Kaggle nếu server đã thông); D3 1h30 (đối sánh có sẵn, kiểm ba lớp, ghi ca lỗi); D4 1h45 (chốt số liệu, cập nhật báo cáo và slide); D5 1h15 (chạy lại, đóng gói, diễn tập và giao). Tổng 8h. Điều kiện khả thi là tái dùng DOCX, test, log và thí nghiệm cũ có định danh. Nếu phải xin VM từ đầu hoặc thiếu xác nhận học vụ, báo GVHD từ D1. Ưu tiên máy chủ, báo cáo và diễn tập; ghi rõ ca chưa sửa hoặc phép đo chưa hoàn tất.

## 4. Thiết kế thí nghiệm và ngân sách máy

| Câu hỏi | So sánh có kiểm soát | Đo và quyết định |
|---|---|---|
| Hybrid tìm căn cứ tốt hơn FTS bao nhiêu? | FTS ↔ Hybrid trên cùng bộ đề, corpus, nhãn và top 5. Ghi công thức Recall@5 của runner và mẫu số hợp lệ. | Recall@5, MRR, số câu có đủ khoản quyết định, độ trễ truy xuất. Cho xem một ca hybrid cứu được và một ca cả hai trượt. Nếu corpus đổi, đo lại cả hai trên cùng bản. |
| Huấn luyện có cải thiện lời giải ngoài tác dụng của RAG không? | C2 = Qwen2.5-7B-Instruct + RAG + solver; C3b = cùng pipeline + adapter RAFT-SFT. Cố định file base, lượng tử hóa, tokenizer/template, prompt, top-k, decoding, độ dài sinh, phiên bản solver, máy chạy. Lưu context truy xuất để phát lại, ghi nguồn trả lời từng ca. | Báo cáo cả ứng dụng và nhóm ca thực sự dùng LLM, điểm ngoài bẫy, số lỗi nghiêm trọng, độ đúng trích dẫn, hỏi lại đúng/sai, từ chối đúng/sai, TTFT và p50/p95 toàn câu. Nêu số ca, paired delta và bất định do tập nhỏ. |
| Lỗi nằm ở RAG, suy luận hay cách dựng đáp án? | Với ca sai, chạy lại cùng model với đoạn luật chuẩn do người chấm chọn. Kiểm tra tiếp các slot và bảng solver trước khi xem lời giải cuối. | Lập bảng phân loại lỗi và lưu 2–3 ca đại diện, gồm đầu vào, căn cứ, dữ kiện, kết quả tính, lời giải hiển thị, nguyên nhân và test hồi quy. |

**Bộ đề và cách chấm.** Dùng tập phát triển/validation để chọn checkpoint. Giữ hash Holdout100 và Blind40; lưu riêng mọi biến thể đã dùng để sửa. Chuẩn bị thêm 12–20 ca theo họ tình huống mới, có đề thiếu dữ kiện và ngoài kho, ghi đáp án kỳ vọng, căn cứ, tiêu chí critical trước lúc xem output. Khóa file đề và đáp án, không dùng để train/tune. Trộn A/B, che tên cấu hình, chấm theo cùng barem; Kiên có thể tự chấm ẩn và nhờ GVHD/bạn học chấm độc lập một mẫu nếu họ đồng ý. Chỉ tính độ đồng thuận giữa hai người khi có hai bộ phiếu thật. Nếu thời gian thiếu, công bố rõ phạm vi đã chấm và ghi đề đã mở thành hồi quy cho vòng sau.

**Lượt máy ưu tiên.** Dành tối đa 15 giờ chờ theo giả định bảo thủ: 0,5h preflight, 8h C3b, 1h lưu/xuất và xác minh adapter, 3,5h sinh đầu ra A/B, 2h dự phòng. Dùng một tài khoản Kaggle có quyền và quota hiện hữu cho đường chính; xác minh quota hiển thị trước khi chạy. Hai tài khoản Kiên nêu không tạo cam kết 60 GPU-giờ khả dụng. Kế hoạch đủ đường đối chứng trên một tài khoản. Các bước C3b → harvest → DPO nối tiếp; chỉ xét C4 sau khi đã có kết quả C3b, artefact tái nạp được, bản nộp/sản phẩm đã khóa và còn ngân sách riêng.

- Smoke `VIETLAW_SMOKE_STEPS=2` trước lượt thật. Chạy script riêng trên một GPU theo hướng dẫn repo. Xem thời gian/step sau khởi động, số step còn lại, VRAM, quota đĩa, số token bị cắt và số token câu trả lời thực sự nhận loss. Nếu ETA vượt cửa sổ, chốt trước một pilot nhỏ cân bằng theo dạng, lưu seed và kích thước; hoặc dùng checkpoint hợp lệ theo validation và ghi số step thực. Dừng khi mất quota/checkpoint lỗi, loss không hữu hạn hoặc không nạp lại được.
- Hồ sơ dữ liệu ghi nguồn, quyền dùng, phiên bản luật, family split, khử trùng/gần trùng, phân bố dạng bài và quy trình kiểm duyệt. Chọn mẫu audit từng dạng và toàn bộ mẫu chứa điều luật vừa sửa. Dữ liệu sinh tự động cần nhãn nguồn và trạng thái kiểm duyệt.
- Hồ sơ train ghi ngày, cấu hình Kaggle, base revision, hash dữ liệu/code, hyperparameter thực, seed, rank/alpha, LR, batch/accumulation, độ dài, loss masking, log train/val và loss theo step, lý do chọn checkpoint, OOM/lỗi và cách phục hồi, hash adapter + lệnh nạp. Không dùng đồ thị đợt adapter cũ để minh họa lượt C3b mới.
- Ghi rõ model phục vụ tại URL. Cổng tái dùng theo M4 gồm ≥28/35 câu đạt ≥7, 5/5 bẫy từ chối đúng, 0 lỗi nghiêm trọng và các cổng kỹ thuật còn xanh. Candidate mới cần giữ được các cổng đó và có lợi ích nhận ra trên đánh giá cặp. Nếu mọi cấu hình còn lỗi nghiêm trọng, giữ bản demo ổn định nhất, ghi **PARTIAL_PASS**, giới hạn phạm vi và trình bày lỗi. Kết quả trung tính hoặc âm vẫn trả lời được câu hỏi nghiên cứu.

## 5. Ứng dụng thực tế, server và kiểm thử

**Nghiệp vụ đủ cho một bản bảo vệ.** Sinh viên gửi bài tập → xem kết luận và căn cứ điều/khoản → mở văn bản nguồn → xem phép tính khi có → tải lại phiên; đề thiếu dữ kiện trả câu hỏi làm rõ. Người vận hành xác nhận model/corpus đang chạy, theo dõi lỗi, khôi phục phiên và quay lui khi thay model/index. Với đợt này, giao diện người dùng cần đọc tốt trên màn hình nhỏ, có trạng thái đang sinh, hoàn thành, mất model và bằng chứng nguồn. Định hướng thương mại có thể trình bày qua người dùng mục tiêu, quyền khai thác nội dung, chi phí trên một lời giải đạt barem và các khả năng tài khoản/quản trị ở Enterprise.

**Triển khai đề xuất.** Một VM Linux do Kiên cấu hình (VM trường hoặc VPS hiện có), reverse proxy Nginx/TLS trước frontend và FastAPI Cloud V2 trên cổng nội bộ 8012; model thật ở cùng server nếu đủ tài nguyên hoặc ở upstream xác thực. Kaggle phục vụ thí nghiệm. Phải xác minh quyền cấp phát VM/miền từ D1. Nếu chưa có VPS, dùng một máy Ubuntu do Kiên quản lý với đường HTTPS được phép và kiểm tra ngoài LAN; ghi rõ phụ thuộc đường truyền, upstream và thời gian sẵn sàng. Video, ảnh viewport, URL frontend tĩnh và readiness đơn lẻ đều chưa chứng minh được end-to-end.

1. Lưu OS/image/version, CPU/RAM/đĩa/GPU, bước cài runtime, cấu hình webserver/DNS/TLS, ports, firewall, cách triển khai service, log, khởi động lại và rollback. Chỉ công khai chức năng cần cho sinh viên; quản trị/model control giới hạn quyền truy cập. Dùng dữ liệu demo đã ẩn danh.
2. Build theo Compose/Dockerfile hiện có. Build context là gốc repo: rà kích thước và file cần loại trước khi upload. Mount corpus/index đúng phiên bản và volume phiên. Compose mặc định tắt neural, phải chủ động chọn cấu hình phù hợp, xác minh neural thực sự nạp nếu demo ghi Hybrid. Theo dõi RAM cho BGE/reranker; nếu phải dùng FTS ghi đúng cấu hình ở UI, báo cáo và phép đo. Giữ streaming qua proxy, kiểm tra health/live, health/ready và một bài gọi model thật.
3. Từ laptop và điện thoại dùng mạng di động, mở cùng URL HTTPS, gửi đề, quan sát SSE, mở căn cứ và tải lại phiên. Ghi thời gian, thiết bị/mạng, HTTP status, model ID, nguồn câu trả lời, số liệu trễ, ảnh/video và artifact SHA. Khởi động lại service rồi chạy lại một ca. Dự phòng một bản local đã làm nóng và một đoạn quay đúng release.

| Lớp kiểm thử | Ca bắt buộc trên bản chốt | Dấu hiệu đạt và bằng chứng |
|---|---|---|
| Phần mềm | Unit phép tính/thừa kế, biên tuổi, số điều/khoản; tích hợp API–RAG–LLM–phiên; E2E điện thoại; hồi quy hai lỗi trọng điểm; ngoài kho và thiếu dữ kiện. | Log test có lệnh, exit code và SHA; kiểm tra câu cuối với barem và bảng solver; reload giữ đúng phiên; ca âm có đáp án kỳ vọng. Liên kết use case → test → raw result → lỗi còn mở. |
| Phần cứng | Ghi CPU/RAM/VRAM/đĩa lúc rỗi, nạp và sinh; cold/warm; 1 người và một đợt nhỏ 2–3 người trên hạ tầng được phép. | Báo số lượt, peak memory, OOM, TTFT, tổng độ trễ, tỉ lệ hoàn tất. Mục tiêu demo đề xuất: ba lượt liên tiếp hoàn tất, không OOM, có trạng thái chờ và không mất kết quả. Chốt ngưỡng độ trễ từ pilot trước khi đo bản cuối. |
| Mạng | HTTPS ngoài LAN, DNS/chứng thư, SSE qua proxy, mất upstream, ngắt mạng ở client rồi kết nối lại. | Phản hồi sống theo luồng, readiness phản ánh lỗi, giao diện thông báo rõ, solver/tra cứu còn hoạt động theo khả năng; sau phục hồi gửi lại thành công, kiểm tra tính toàn vẹn phiên. Lưu log proxy/API đã lược thông tin định danh. |

## 6. Quản lý solo, hồ sơ nộp và diễn tập

**Nguồn trạng thái.** Board quản lý Backlog → Ready → In progress → In review → Done. Kiên là assignee; một issue đang sửa, job GPU chạy nền ghi trong cùng handoff với job ID. Ready có ngày đích D1–D5, đầu vào và DoD. Một issue/nhánh/PR, commit thời điểm thật. Kiên review diff, test đúng SHA và quyết định merge. Kiểm tra độc lập của chat khác ghi như biên bản kiểm chứng. Giữ bằng chứng nghiên cứu có thể đọc lại mà không cần lịch sử chat.

Mỗi cuối ngày ghi một hàng: `Ngày | issue | trạng thái | đầu ra và SHA | giờ thao tác/GPU thực | chỉ số thay đổi | rủi ro | việc đầu ngày sau`. Trước khi đổi chat, cập nhật Handoff Anchor trong PROGRESS.md: repo/branch/HEAD, file đang sửa, run/phiên Kaggle và checkpoint cuối, lệnh cuối + exit code, artifact, quyết định còn mở và đúng một hành động tiếp.

> Prompt tiếp nhận: Đọc PROGRESS.md và kế hoạch năm ngày trong docs/learning/demo-pbl6. Đối chiếu git status -sb, HEAD, log job cùng SHA hiện vật. Tiếp tục issue đang làm từ hành động kế tiếp. Nếu board khác trạng thái thật, đối chiếu run hoặc Git trước khi chạy lại. Ghi kết quả và điểm bàn giao.

**Nhật ký lỗi và suy luận ứng dụng.** Mỗi lỗi có mã ca, đầu vào ẩn danh, output quan sát, căn cứ đã truy xuất, slot và kết quả solver, điều/khoản chuẩn, nguyên nhân có bằng chứng, commit sửa, test xác nhận và giới hạn còn lại. Đây là dấu vết kiểm toán đủ cho hội đồng tái hiện đáp án. Lưu riêng run cũ và run mới.

| Thành phần nộp | Kiểm tra D5 |
|---|---|
| Báo cáo và phụ lục | Tái sử dụng [DOCX hiện có](../../../academic_governance/reports/Bao_Cao_Do_An_VietLawAssist_Unified.docx). Có phương pháp, mô tả dữ liệu/huấn luyện, server và ba lớp kiểm thử, kết quả có mẫu số, ablation, ca sai, nguồn luật, hạn chế, trích dẫn và phần việc cá nhân. Xuất PDF và đọc lại trang có hình/bảng. |
| Slide | Khoảng 9–11 slide: nhu cầu và đóng góp, kiến trúc, dữ liệu, phương pháp, thí nghiệm, kết quả, lỗi tiêu biểu, deploy và kiểm thử, demo, giới hạn. Một bảng so sánh và một sơ đồ Kiên tự giải thích được. |
| Mã nguồn | Một SHA hoặc tag được Kiên chốt, lockfile, cấu hình mẫu, hướng dẫn khởi động đúng Cloud V2 và bộ test. Thử trên môi trường khác hoặc checkout sạch. |
| Dữ liệu và model | Manifest nguồn luật/bộ đề/split/hash, quyền chia sẻ, raw logs đã lược thông tin riêng, bản chấm, phiên bản base và adapter hoặc cách lấy hợp lệ. Kiểm thử nạp lại bằng chính hướng dẫn. |
| Chương trình chạy | URL, hướng dẫn, user flow, tài khoản demo nếu dùng, thông tin release, quy trình server, video dự phòng, bằng chứng mạng ngoài. Lưu biên bản nộp và chữ ký ở nơi riêng. |

**Diễn tập 8–10 phút**, chỉnh theo thời lượng nhà trường. 1 phút nêu bài toán, 2 phút giải thích dữ liệu/kiến trúc, 2 phút đo và phân tích một ca sai, 3 phút cho một bài có trích dẫn và một ca hỏi lại, thời gian còn lại cho vận hành/giới hạn. Chuẩn bị câu trả lời: RAG giúp ở đâu và vẫn trượt thế nào? Làm sao biết cải thiện do SFT? Vì sao dùng Fraction? Khi upstream hỏng, người dùng thấy gì? Với 252 điều chưa xác minh, hệ thống cam kết được đến đâu? Dùng [kịch bản D1–D5](README.md) và [bộ câu phản biện](../../../academic_governance/defense_playbook/50_grill_questions_and_answers.md).

**Việc Ready đầu tiên: P6-01.** Trong giờ đầu, Kiên xác minh hai báo cáo tiến độ/chữ ký/đăng ký cá nhân, quyền truy cập một server tự cấu hình, quota Kaggle và số giờ thao tác thực. Ghi kết quả vào handoff, chọn phương án A hoặc B, rồi đóng baseline P6-02. Chỉ ghi đã hoàn tất khi có bằng chứng cho từng mục.
