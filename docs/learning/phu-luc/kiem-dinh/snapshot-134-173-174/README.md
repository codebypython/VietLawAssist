# Đối chứng nguồn luật Cloud V2

Ứng viên local dựa trên `f56d5dd` và các thay đổi trên nhánh `task/cloud-v2-serverless-deploy`. Đợt này sửa ba bản ghi BLHS. QA độc lập và nghiệm thu sản phẩm còn mở.

## Căn cứ để nhập lại

| Điều | Văn bản dùng để đối chiếu | Thay đổi đã nhập |
| --- | --- | --- |
| 134 | Luật 12/2017/QH14, mục 22 Điều 1, trang PDF 8–10 | Nhập lại 6 khoản. Khoản 3 có khung 05 đến 10 năm. |
| 173 | Luật 12/2017/QH14, mục 34 Điều 1, trang PDF 17–18. Khoản 5 tại trang 81 của Bộ luật 100/2015/QH13 | Đủ các điểm của khoản 1, sửa điểm b khoản 3, bổ sung khoản 5. |
| 174 | Bộ luật 100/2015/QH13, trang PDF 82–83 và điểm a, c khoản 3 Điều 2 của Luật 12/2017/QH14, trang PDF 126 | Nhập 5 khoản theo bản sửa đổi. Giữ chữ c ở khoản 3 và 4 sau khi điểm b bị bỏ. Bỏ điểm g khoản 2 và phần cuối điểm đ khoản 1. |

Các sửa đổi 2017 có hiệu lực từ 01/01/2018. Đối chiếu thêm phạm vi sửa đổi của Luật 86/2025/QH15. Bản ghi Điều 13, 26, 175, 250, 252 và 287 còn cần xử lý trong rà soát corpus. [Bản ký 2015](https://datafiles.chinhphu.vn/cpp/files/vbpq/2016/01/100.signed_01.pdf) · [Bản ký 2017](https://datafiles.chinhphu.vn/cpp/files/vbpq/2017/07/12.signed.pdf) · [Luật 86/2025/QH15](https://xaydungchinhsach.chinhphu.vn/toan-van-luat-so-86-2025-qh15-sua-doi-bo-sung-mot-so-dieu-cua-bo-luat-hinh-su-119250723084702787.htm)

SHA-256 của hai bản PDF được kiểm lần lượt là `ae9befeacaf0cb2130e9f7c3b28bb1bd6547eb8ed30b83700f67e1999a83c196` và `c46d7309658740541c1de33771ab12c19a6a0254eebd18e788ab89b0f2e17c97`.

## Phép đo giữ nguyên mã truy xuất

| Chỉ số trên holdout khóa | Snapshot cũ | Sau khi sửa ba điều |
| --- | ---: | ---: |
| FTS-only Recall@5 (93 ca có nhãn trả lời) | 54,39% | 53,94% |
| MRR | 0,6176 | 0,6213 |
| Từ chối ngoài phạm vi | 7/7 | 7/7 |
| Từ chối trong phạm vi | 2/93 | 0/93 |

`HOLD_V2_AGE_005` và `HOLD_V2_AGE_007` vượt qua cổng thiếu khoản. `AGE_007` mất Điều 9 khi văn bản dài hơn dùng hết ngân sách ngữ cảnh. `VPPL_003` lấy thêm Điều 134, còn `TF_005` mất căn cứ nằm trong top 5 cũ. Mốc Recall@5 70% vẫn chưa đạt ở phép đo này. [Từng ca trước](fts-old.json) · [Từng ca sau](fts-curated.json)

## Đối chứng nhánh truy xuất tình huống

Bổ sung khung phân tích QHPL/VPPL và các căn cứ ứng viên gắn với cụm từ tình huống, có kiểm phạm vi văn bản được đề chỉ định. Kết quả 16 câu phát triển trên cùng corpus cũ và cùng hash tập câu tăng Recall@5 từ **34,38% lên 59,38%**. AUTO vẫn chỉ khớp **10/16** nhãn. MRR tăng từ **0,2802 lên 0,6063**. Đây là tập dùng phát triển, cần chấm trên tập độc lập. [Trước](dev-fts-before.json) · [Sau](dev-fts-new-old-corpus.json)

Sau khi bổ sung cách nhận diện câu hỏi về chủ thể, khách thể, nội dung và các mặt vi phạm, AUTO đạt **16/16** trên tập phát triển. Recall@5 đạt **75,00%** với cùng corpus cũ. Trên holdout đã dùng để theo dõi hồi quy, AUTO giữ **100/100** và Recall@5 FTS-only giữ **54,48%**. Có **44 test** tập trung đạt sau thay đổi router. [Tập phát triển](dev-fts-routing-final.json) · [Holdout](holdout-fts-routing-final.json)

Trên snapshot mới với thay đổi truy xuất, FTS-only đạt **54,48% Recall@5**, MRR **0,6428**, từ chối đúng **7/7** và **0/93** ca bị từ chối ngoài kỳ vọng. Nhóm QHPL đạt **30,56%**, nhóm VPPL đạt **24,44%**. Hai nhóm vẫn cần cải thiện. [Từng ca holdout](holdout-fts-new-curated.json)

Trên cùng mã, snapshot và tập câu, bật BGE-M3 và reranker-v2-m3 đạt **61,92% Recall@5**, MRR **0,6719**, từ chối đúng **7/7** và **0/93** ca bị từ chối ngoài kỳ vọng. VPPL tăng lên **32,22%** và QHPL giữ **30,56%**. Thừa kế giảm từ **53,65% xuống 36,46%**, cần kiểm lại cách xếp hạng theo nghiệp vụ trước khi lấy hybrid làm cấu hình mặc định. [Từng ca hybrid](holdout-hybrid-new-curated.json)

## Giữ căn cứ thừa kế khi xếp hạng lại

Cross-encoder thường đưa Điều 659 về chia theo di chúc lên trước, kể cả đề nêu rõ chia theo pháp luật hoặc có nợ cần thanh toán. Với câu hỏi chia di sản, RAG giữ Điều 612 về xác định di sản và bổ sung căn cứ hẹp theo vấn đề đề nêu. Điều 651 đi với chia theo pháp luật. Điều 615 và 658 đi với nghĩa vụ tài sản hoặc chi phí mai táng. Điều 652 đi với thế vị. Hệ thống ghi chúng trong `rubric_context_ids`. Cổng thiếu điều, khoản và luật được chỉ định vẫn có ưu tiên.

| Chỉ số trên cùng snapshot và bộ 100 câu khóa | Hybrid trước | Hybrid sau |
| --- | ---: | ---: |
| Recall@5 tổng (93 ca có nhãn trả lời) | 61,92% | **67,20%** |
| Recall@5 thừa kế (16 ca) | 36,46% | **67,19%** |
| MRR | 0,6719 | **0,7530** |
| Từ chối ngoài phạm vi | 7/7 | 7/7 |
| Từ chối trong phạm vi | 0/93 | 0/93 |

Phạm vi đo là top 5 nguồn truy xuất. Một điều có mặt chỉ xác nhận người học có thể mở nguồn đó để đối chiếu. Điểm chia di sản phải kiểm theo từng người, phần hưởng và dữ kiện pháp lý. QHPL và VPPL tiếp tục ở **30,56%** và **32,22%**. Phép đo trên bộ đã được dùng để chẩn đoán còn cần đối chiếu với tập chấm mù. [Từng ca trước](holdout-hybrid-new-curated.json) · [Từng ca sau](holdout-hybrid-inheritance.json)

## Phản ví dụ về độ đúng của câu trả lời

Lượt chạy thật ba ca trên model 3B và FTS-only đều có câu trả lời và kết thúc SSE đúng. Bảng thừa kế vẫn chia 150 triệu đồng cho mỗi người. Ca phân tích Khoản 1 Điều 173 lại dùng ngưỡng và khung hình phạt từ các khoản khác, dù cổng nhận diện căn cứ không báo lỗi. [Ba ca qua API](trace-probes/outputs.jsonl)

RAG đã gửi đúng đoạn khoản được chỉ định cho bài phân tích QPPL và giữ mã điều để tra toàn văn. Kiểm thử xác nhận Khoản 1 giữ các điểm a đến đ và không chứa khung phạt của Khoản 3. Khi chạy lại riêng ca này với cùng model, model vẫn nêu sai ngưỡng 200 triệu đồng và bỏ chế tài. [Đầu ra chỉ giới hạn khoản](clause-probe/outputs.jsonl)

Ứng viên mới dựng bài phân tích trực tiếp từ khoản BLHS đang có hiệu lực khi đề chỉ định duy nhất một khoản và khoản có cấu trúc rõ “Người nào …, thì bị phạt …”. Điều kiện và danh sách điểm được chép theo nguồn. Mệnh lệnh cấm được trình bày ở phần quy định ngầm định. Chế tài được tách thành mục riêng. Các khoản chưa có mẫu cấu trúc phù hợp tiếp tục qua luồng hiện hành.

Chạy lại `HOLD_V2_QPPL_002` trên API thật với model 3B sẵn sàng đã trả đúng ba phần, ngưỡng **2 triệu đến dưới 50 triệu đồng** và đủ năm điểm cho trường hợp dưới ngưỡng. Chế tài ghi cải tạo không giam giữ đến 03 năm hoặc phạt tù từ 06 tháng đến 03 năm. SSE kết thúc với `answer_source=symbolic` và `raw_llm_used=false`. [Đầu ra bản sửa](qppl-symbolic/outputs.jsonl) · [Thông số lượt chạy](qppl-symbolic/run_meta.json) · [Văn bản ký](https://datafiles.chinhphu.vn/cpp/files/vbpq/2017/07/12.signed.pdf)

Kiểm tích hợp tập trung đạt **111 test**, trong đó kiểm JSON và SSE cho các khoản 1 Điều 133, 173, 174 và cổng từ chối khoản không có. Lượt kiểm sau đó thêm ca biên cho toàn điều, khoản tăng nặng, nhiều khoản và BLDS, tổng **51 test tập trung**. Cần kiểm nội dung với bộ chấm mù trước khi kết luận về các dạng QPPL khác. [Log 111 test](pytest-qppl-symbolic.txt)

### Giới hạn phạm vi sau review độc lập

Reviewer xác nhận bài Điều 173 khớp bản ký, đồng thời tái hiện việc bản đầu đánh dấu `VERIFIED` cho văn bản rút gọn Điều 175 và trả toàn khoản khi đề hỏi điểm cụ thể hay bản trước sửa đổi. Bản sửa chỉ dùng tuyến tất định cho **Khoản 1 Điều 134, 173 và 174**, với hash riêng của tiêu đề và đoạn luật đã đối chiếu. Đề chỉ định điểm hoặc bản lịch sử được yêu cầu cung cấp nguyên văn đúng phạm vi. Yêu cầu thêm về hình phạt bổ sung tiếp tục qua luồng phân tích hiện hành. Bản sửa qua **119 test** tập trung, gồm các ca phản ví dụ trên. Reviewer đã kiểm phiên bản trước siết phạm vi. [Log kiểm thử](pytest-qppl-reviewed-scope.txt)

Với mã sau siết phạm vi, ca Điều 173 chạy lại qua API thật và Edge 158 ở 1360×900. Người học nhìn thấy ba phần, đúng ngưỡng và chế tài, rồi bấm căn cứ để mở văn bản điều luật. Chat SSE và lookup đều trả HTTP 200, không có ngoại lệ JavaScript. Phép kiểm này bao phủ đúng một ca QPPL. [Đáp án trên UI](qppl-reviewed/answer.png) · [Ngăn căn cứ](qppl-reviewed/source.png) · [Trace](qppl-reviewed/trace.json) · [Đầu ra API](qppl-reviewed/outputs.jsonl)

Mini24 3B tích hợp ngay trước lần siết phạm vi đạt **21/24 ca về vận hành**, gồm 16 câu trả lời, 5 từ chối theo kỳ vọng và 3 fallback. Ba ca `VPPL_001`, `TF_001` và `THEORY_002` đều dẫn căn cứ có trong kho nhưng vắng trong ngữ cảnh gửi model. Lượt chạy trả exit 1. Tỷ lệ model trả lời là 8/11 ca cần model và p95 xử lý là 34,40 giây. Cần chạy lại mini24 sau siết phạm vi và chấm nội dung riêng. [Số đo](mini24-qppl-before-scope-hardening/run_meta.json) · [Từng ca và lỗi căn cứ](mini24-qppl-before-scope-hardening/outputs.jsonl)

Kiểm hồi quy sau lần sửa phạm vi khoản đạt **107 test** tập trung. FTS trên holdout khóa đạt **56,54% Recall@5**, AUTO khớp 100/100, từ chối đúng 7/7 và 0/93 ca bị từ chối ngoài kỳ vọng. Phiên Codex được giao review vòng này dừng do lỗi khởi tạo, nên còn chờ đối chiếu độc lập. [Log kiểm thử](pytest-clause-scope.txt) · [FTS từng ca](holdout-fts-clause-scope.json)

## Tái lập trên Windows

Chạy từ gốc repo với môi trường Python đã cài phụ thuộc của Cloud V2. Dùng đường dẫn mới trong mỗi lượt. Để dựng lại chỉ mục đã kiểm, bộ nhớ đệm Hugging Face phải có BGE-M3 revision `5617a9f61b028005a4858fdac845db406aefb181` tại `refs/main`. Có thể ngắt mạng bằng biến dưới đây khi dùng đúng cache.

```powershell
$env:HF_HUB_OFFLINE = '1'
$out = Join-Path $env:TEMP 'vietlaw-corpus-134-173-174-replay'
.\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.data.build_databases --out-dir $out --build-dense
.\.venv\Scripts\python.exe -m pytest engine/tests/test_cloud_v2_curated_statutes.py VietLawAssist_Cloud_V2/tests/test_data_pipeline.py VietLawAssist_Cloud_V2/tests/test_rag_citation_integrity.py -q
.\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.eval.measure_retrieval --db "$out/vietlaw_v2.db" --cases VietLawAssist_Cloud_V2/contracts/holdout_v2.json --out "$out/fts.json"
```

Ứng viên dùng corpus logic `ab855b5438456c08f68c7bc14b8d23fc60f79920c6cac10a2db2b0583ac075b8`. Hash byte của SQLite có thể khác ở lần dựng lại do trường thời gian build. Holdout khớp khóa `1969db53aa31974736b202688f0af81770c91bd9700adb415843e8c694be6bc1`.

Lượt dựng thành công trên RTX 3050 với PyTorch 2.11.0+cu128 và `VIETLAW_EMBED_DEVICE=cuda`. Artifact nằm tại `%TEMP%/vietlaw-ultimate-20261209/corpus-three-articles-cuda`. SQLite có 17 văn bản, 263 điều, 1.052 dòng cấp khoản và điểm, và 71 mục giáo trình. Dense index có 334 vector 1.024 chiều với cùng hash corpus logic.

`PRAGMA integrity_check` trả `ok`. Toàn bộ ID trong metadata khớp đúng thứ tự tài liệu SQLite. Các vector hữu hạn và có chuẩn L2 bằng 1 trong sai số kiểm thử. Nạp thử chỉ mục đời cũ theo hash corpus mới trả `CorpusSyncError`.

| Tệp | SHA-256 |
| --- | --- |
| `vietlaw_v2.db` | `d1f675ce8e448b68d5ca56d47a3bcb69bba3a3e203e8bc6befa731819f5de23a` |
| `indices/dense_index_meta.json` | `e73f0b15480306888bda06fe150264cbc91954e2ca75b6753410973b40fb0b60` |
| `indices/embeddings_bge_m3.npy` | `b6a4ce6764056a64cad3f2a2b2b819bcbc8a7f968cb5231cde97bc0397a2ace6` |

Snapshot cũ có corpus logic `e67df632f17d7924e8f7840e2b1e41270e941f393a74a62a883dfc3eb609d2b9` và vẫn ở `VietLawAssist_Cloud_V2/runtime_data`. Hash byte của DB là `0036e6715623c571e72a701167c1e0a158df89e0eb23d2edfcb98a5360ef97b9`. Khi quay lui thử nghiệm, dừng backend thử, trỏ `VIETLAW_V2_DB_PATH` và `VIETLAW_DENSE_INDEX_DIR` về cùng snapshot rồi khởi động lại. Dùng DB phiên tạm riêng. Khi đang chạy FTS-only, giữ `VIETLAW_LOAD_NEURAL_MODELS=0` để phép đối chứng chỉ thay nguồn dữ liệu.

## Mini24 qua API thật và kiểm thử tích hợp

Cùng model GGUF SHA-256 `e9f8654b22cd0c9b5aec50e6eb00ec9651c66b94a2d478d82aaf93b2f0d23d13`, lượt FTS-only với corpus mới và `llama-server --device CUDA0 -ngl 12 --flash-attn off -c 4096 -np 1 --no-warmup` đạt **18/24** ca vận hành. Có 13 câu trả lời, 5 ca từ chối theo kỳ vọng và 6 fallback. Cả ba ca QHPL vượt qua cổng vận hành. Chất lượng kết luận, căn cứ và barem của các câu hoàn chỉnh còn cần chấm. Tỷ lệ model trả lời trong số ca cần model là **7/13**, p95 thời gian xử lý là **52,17 giây**. Lượt chạy diễn ra trước bản mở rộng router cuối. [Đầu ra từng ca](mini24-low-vram/outputs.jsonl) · [Số đo](mini24-low-vram/run_meta.json)

Đọc telemetry đã lọc từ DB phiên riêng cho thấy **7/7 fallback cũ** và **6/6 fallback mới** đều có `UNSUPPORTED_REFERENCE`. Ví dụ `QPPL_002` lấy đúng Điều 173 và bài sinh vẫn thêm Điều 174 và 285 ngoài phạm vi căn cứ. Mỗi lỗi giữ trong mẫu số. Truy xuất thiếu nguồn và bài sinh tự thêm nguồn đều quan sát được. Hai lượt dùng cùng hash model và khác snapshot, mã RAG và cấu hình thực thi. Kết quả chưa cô lập tác động của post-training. [Chẩn đoán cũ](fallback-3b-baseline.json) · [Chẩn đoán mới](fallback-3b-low-vram.json)

Cấu hình thử CUDA với 28 lớp ban đầu đọc được danh sách model, sau đó 13/13 ca cần sinh gặp `LLM_UNREACHABLE`. Lượt thành công với 12 lớp có thêm preflight gọi sinh văn bản trước khi đo. Kết quả 28 lớp được lưu để tái hiện khác biệt giữa cổng readiness và khả năng sinh thực tế. [Lượt 28 lớp](mini24-cuda-28/run_meta.json)

`python -m pytest engine/tests VietLawAssist_Cloud_V2/tests -q --tb=short` đạt **451 test**, exit 0. Kết quả này gồm Chrome desktop/tablet/mobile và có trước sửa đổi router cuối. Lượt test 44 ca sau đó gồm router, API và RAG tình huống. [Log tích hợp](pytest-integrated.txt)

**Quyết định hiện tại: chưa đạt local.** Recall@5 hybrid đang dưới 70%. Mini24 còn fallback và chưa chấm nội dung. Bộ 40 ca chấm mù, phản biện nguồn luật và biên bản người học chạy lại demo trên ứng viên đóng gói còn mở. Pilot chờ local, đo tải, chi phí và duyệt theo WarRoom.
