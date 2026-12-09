# Hồ sơ tái lập · 09/12/2026

## Phiên bản kiểm

Checkout `f56d5dd`, nhánh `task/cloud-v2-serverless-deploy`. Ba tệp backend Cloud V2 có thay đổi trước kiểm định. Python 3.11.9 từ gói Python NuGet đặt trong thư mục tạm và dùng dependency từ `.venv/Lib/site-packages`. Phiên chạy cô lập DB session, dùng corpus Cloud V2 thật chỉ đọc và một bản sao DB engine. Jupyter, model cloud và Kaggle nằm ngoài lần chạy trên máy này.

| Hiện vật | SHA-256 |
| --- | --- |
| Corpus logic | `e67df632f17d7924e8f7840e2b1e41270e941f393a74a62a883dfc3eb609d2b9` |
| Tệp SQLite | `0036e6715623c571e72a701167c1e0a158df89e0eb23d2edfcb98a5360ef97b9` |
| Holdout 100, khớp freeze | `1969db53aa31974736b202688f0af81770c91bd9700adb415843e8c694be6bc1` |
| 7B Q4_K_M base | `65b8fcd92af6b4fefa935c625d1ac27ea29dcb6ee14589c55a8f115ceaaa1423` |
| 7B legacy LoRA GGUF | `3312b7f2fc2eed2fb2b1a350cfd555eab02356cd295985ca60bcf9af81006aa9` |
| `backend/app.py` | `1f10ecf11c189206bf774548aeff5b8b092c034d3923a91b497ef90ca0a73a6a` |
| `backend/config.py` | `4dfa785eec652f93004375d1de52c0058e020977032633804caf111748d0bf3a` |
| `backend/llm_client.py` | `05fff2fe6bda16bb29c66ee0db78529052240ff620eb42f69fb2822229ce2f06` |

## Đường chạy đã kiểm

Lệnh khởi động model dùng RTX 3050 Laptop 4 GiB và một phần trọng số nằm trên CPU.

```powershell
& ./engine/serving/bin/llama-server.exe -m engine/serving/models/qwen2.5-7b-instruct-q4_k_m.gguf --host 127.0.0.1 --port 18088 --alias audit-7b -ngl 17 -c 4096 -np 1 --no-warmup
```

Trong terminal khác, dùng interpreter 3.11 có dependency, đặt `VLLM_BASE_URL` và `VIETLAW_SESSIONS_DB_PATH` theo phiên audit.

```powershell
$env:VLLM_BASE_URL = 'http://127.0.0.1:18088/v1'
$env:VLLM_MODEL = 'audit-7b'
$env:VLLM_API_KEY = ''
$env:VIETLAW_LOAD_NEURAL_MODELS = '0'
$env:VIETLAW_SESSIONS_DB_PATH = Join-Path $env:TEMP 'vietlaw-audit-sessions.db'
py -3.11 -m uvicorn VietLawAssist_Cloud_V2.backend.app:app --host 127.0.0.1 --port 18012 --workers 1
```

Edge headless mở bản build thật. Gửi câu hỏi về Điều 45 Luật Đất đai và quan sát từ chối, tra Điều 644 hạng 1, mở nguyên văn, vào Phòng Kiểm chứng và chạy dữ kiện cấu trúc. Ca mẫu chia 1,5 tỷ đồng thành **333.333.333 / 833.333.334 / 333.333.333**. Hai câu liên tiếp dùng chung session và lượt hai gửi hai tin nhắn lịch sử. Phép thử này xác nhận đường truyền lịch sử của UI. Chất lượng hiểu ngữ cảnh nhiều lượt cần bộ câu riêng. Các thao tác ghi nhận không có `pageerror`. Engine cục bộ mở được giao diện 7B tại 18000. Health, trạng thái model, kiểm thừa kế và tìm kiếm của engine đều trả 200. [Dấu vết giao diện](bang-chung/browser.json) · [Ảnh tra văn bản](bang-chung/ui-article.png) · [Ảnh phòng kiểm chứng](bang-chung/ui-solver.png) · [Dấu vết nhiều lượt](bang-chung/browser-followup.json) · [API engine](bang-chung/engine-smoke.json)

Kiểm đường model offline bằng backend thứ hai ở 18013 trỏ đến cổng không có model. HTTP readiness báo 200, `ready=true` và `cloud_llm.ready=false`. Chat về Điều 644 vẫn phát `LLM_UNREACHABLE` và trả anchor “Di sản ròng: 0 đ” dù câu hỏi chỉ yêu cầu tóm tắt điều luật. Theo dấu `ready` và anchor để phân biệt trạng thái kết nối, định tuyến và giá trị fallback. [Đường readiness](../../../../VietLawAssist_Cloud_V2/backend/app.py#L247) · [Dấu vết lỗi](bang-chung/cloud-offline.json)

Cloud SSE trả HTTP 200 ở **9/9 lượt** gồm một câu mỗi dạng đề và một ca từ chối. Tám lượt gọi model thật, không có sự kiện lỗi. Trên tám lượt này, thời gian từ client gửi đến đoạn answer đầu tiên p50/p95 là **19,76/64,78 giây**, tổng thời gian **74,12/125,54 giây**. TTFT từ telemetry model là **4,16/6,18 giây**. p95 nội suy tuyến tính từ mẫu nhỏ. Model dùng một slot và các phép kiểm có chạy đồng thời trên máy. Con số giúp đọc trace và so hai mốc thời gian. Đánh giá tải hay SLO cần lần chạy riêng. [Trace SSE](bang-chung/cloud-sse.jsonl)

## Chuỗi đọc mã và dữ liệu

| Mảng | Luồng đã rà | Kiểm sâu tiếp theo |
| --- | --- | --- |
| Corpus | Loader canonical → tách khoản → hash → SQL FTS → CorpusStore → lookup. Đọc nội dung, ID và metadata hệ thống cho mọi bản ghi. | Đối chiếu văn bản hợp nhất theo thời điểm của từng điều, thẩm định nội dung giáo trình và lập bảng độ phủ theo đề cương. |
| RAG | Chuẩn hóa và parser → exact → FTS/dense → hợp nhất → rerank → abstain. Đối chứng trên luật và số khoản có/không có. | Mở rộng nhãn theo khoản và chấm căn cứ thực sự hỗ trợ kết luận trên từng câu. |
| Nghiệp vụ | Dạng đề AUTO → regex/schema → solver Fraction/Hamilton hoặc tuổi → anchor → prompt → SSE. Kiểm sự khác nhau giữa đầu vào văn bản và có cấu trúc. | So từng khoản tiền theo người hưởng và thêm ca mới ngoài benchmark đã đọc. |
| Huấn luyện | Seed → split → audit → loss masking → SFT/harvest/DPO → notebook/ZIP → artefact phục vụ. Kiểm provenance và drift. | Kiểm phiên huấn luyện GPU và chấm mù trên checkpoint v2.2 khi có trọng số đúng phiên bản. |
| Đánh giá và phục vụ | Hash holdout → runner → resume → comparator/judge. Frontend → readiness → streaming → engine/corpus. | Kiểm mù barem đủ mẫu, test phiên nhiều lượt, benchmark tải và cloud trên hạ tầng thật. |

Đã parse AST **68 tệp Python, 36.305 dòng** trong backend, RAG, dữ liệu, symbolic, training, eval và `engine/app`. Ba reviewer đọc và tái lập trên đường chuyên trách, với vị trí cụ thể trong bảng phát hiện. Đây là kiểm tự động toàn tập, rà đường thực thi và kiểm nội dung có trọng điểm. Review thủ công từng dòng trong toàn repo và đối chiếu pháp lý thủ công từng bản ghi vẫn chưa hoàn thành. [Số liệu quét](bang-chung/data-scan.json)

Dựng lại corpus từ nguồn canonical vào thư mục tạm. Toàn bộ **1.332 hàng** của ba bảng so khớp theo mọi trường và hash corpus logic giữ nguyên. Chạy `freeze_holdout --check-only` trên DB thật và `--verify-freeze` trên hash đã lưu đều thành công. Các phép kiểm này xác nhận khả năng tái lập và cấu trúc holdout. [Đối chiếu sau rebuild](bang-chung/corpus-rebuild.json)

Trong phép A/B/C trên CPU, **5 câu** hoàn thành đủ exact+FTS → thêm BGE-M3 → thêm bge-reranker-v2-m3. Trên 4 câu có căn cứ, Recall@5 lần lượt **66,7% → 75,0% → 75,0%**, MRR **0,583 → 0,750 → 0,750**. Cả ba cấu hình từ chối ca Điều 45. Rerank mất khoảng 66–120 giây/câu trên máy đang làm kiểm định, kể cả lần nạp ban đầu. Dừng phép neural sau 5 cặp hoàn tất để ghi nhận so sánh nhỏ và kết quả CPU. Mẫu chỉ thuộc QPPL/QHPL, cần chạy đủ dạng đề trước khi kết luận hiệu quả của rerank. [Dấu vết từng cấu hình](bang-chung/rag-neural-sample.jsonl) · [Lệnh đo trên CPU](bang-chung/rag-ablation.py)

## Chấm chéo một số câu trả lời live

Đọc câu hỏi, dữ kiện chuẩn trong holdout và phần answer SSE. Các nhận xét sau là chấm định tính của lượt kiểm, với một ca mỗi hàng.

| Ca | Quan sát trên câu trả lời |
| --- | --- |
| `HOLD_V2_INHERIT_001` | Anchor gửi qua SSE tính di sản ròng 600 triệu và mỗi người 150 triệu. Phần trả lời của model chia toàn bộ tài sản chung 1,2 tỷ, cho 300 triệu/người. Câu trả lời còn viết mẹ không thuộc đối tượng Điều 644 dù đối tượng được liệt kê trong văn bản. Đây là ca cần chấm phép tính của solver và văn bản sinh ở hai cột riêng. |
| `HOLD_V2_AGE_001` | Kết luận cuối khớp kỳ vọng theo khoản 1. AUTO chọn `FREE_CHAT`, thiếu anchor và thiếu căn cứ Điều 9. Nhận định về mức độ cần giới hạn vào khung ở khoản 1. |
| `HOLD_V2_QHPL_001` | Có cấu trúc ba phần và đề cập giao xe/trả tiền. Phần nội dung chỉ liệt kê quyền/nghĩa vụ của anh A, không dẫn ba điều kỳ vọng. Tư cách pháp nhân của cửa hàng chưa được đề xác lập. |
| `HOLD_V2_TF_001` | Kết luận “SAI”, nêu bốn dấu hiệu và có phản ví dụ. Cách diễn đạt Điều 21 thiếu điều kiện về khả năng nhận thức hoặc điều khiển hành vi tại thời điểm xảy ra hành vi. |
| `HOLD_V2_QPPL_012` | Từ chối đúng hướng với Điều 45 chưa có. Lý do nói cả Luật Đất đai vắng mặt, trái với hai bản ghi Điều 12 và 236. |

Cả các ca HTTP thành công vẫn cần chấm nội dung. Full100 sinh văn bản và chấm mù chưa đạt điều kiện mở rộng vì đã có lỗi kết luận, lỗi căn cứ và lỗi anchor trong smoke. Holdout đã được dùng để đo truy xuất toàn bộ và giữ nguyên. [Trace SSE](bang-chung/cloud-sse.jsonl) · [Holdout gốc](../../../../VietLawAssist_Cloud_V2/contracts/holdout_v2.json)

Runner C2 đã chạy **24/24** ca với 7B base, neural retrieval tắt, tối đa 160 token sinh để kiểm đường thực thi. **5/5** ca cần từ chối đã được chặn, **19/19** ca còn lại gọi model và runner ghi 0 lỗi. Cả 19 lượt chạm giới hạn token, trong đó **12/19** chưa có nội dung ở trường `answer`. Vì vậy số này dùng để đối chiếu routing và trả về kết quả, chưa dùng để cho điểm barem. Chạy đánh giá nội dung cần ngân sách sinh đủ dài và ghi cờ hoàn tất. [Cấu hình và thống kê](bang-chung/c2-mini24-run-meta.json) · [24 đầu ra](bang-chung/c2-mini24-live.jsonl)

Đối chiếu rubric trên hai **output lịch sử** của C2. Với `HOLD_V2_QPPL_001`, tôi chấm 8,5/10, judge lưu 9/10. Hai lượt đều công nhận chế tài đủ. Tôi trừ thêm ở quy định vì câu trả lời thu hẹp nội dung cấm vào những trường hợp định khung khoản 1. Với `HOLD_V2_QHPL_001`, tôi chấm 5,5/10, judge lưu 5/10. Cả hai cùng trừ phần năng lực chủ thể. Tôi cho 3/4 ở nội dung vì đã nêu nghĩa vụ giao xe và thanh toán, còn judge cho 2/4. Đây là đối chiếu hai ca do Codex đọc và chấm, chưa có bộ chấm mù bởi người. [Output C2 lịch sử](../../../../VietLawAssist_Cloud_V2/eval/runs/C2_v2_mini24/outputs.jsonl) · [Điểm judge lưu](../../../../VietLawAssist_Cloud_V2/eval/judge_replies/C2_v2_mini24/batch_01_of_02.json)

## Chạy lại phép đo của khóa học

Chạy từ gốc repo với Python 3.11 và các dependency dự án. Chọn thư mục kết quả mới nếu muốn giữ số đo cũ.

```powershell
$auditScripts = 'docs/learning/phu-luc/kiem-dinh/bang-chung'
$env:VIETLAW_AUDIT_DIR = Join-Path $env:TEMP ('vietlaw-audit-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $env:VIETLAW_AUDIT_DIR | Out-Null
$env:PYTHONPATH = (Get-Location).Path
py -3.11 "$auditScripts/quality-rag.py"
py -3.11 "$auditScripts/data-scan.py"
py -3.11 "$auditScripts/slot-replay.py"
py -3.11 -m pytest VietLawAssist_Cloud_V2/tests -q
py -3.11 -m pytest engine/tests -q
```

Khi model base đang nghe trên cổng 18088, có thể tái lập lượt smoke 24 câu với runner:

```powershell
py -3.11 -m VietLawAssist_Cloud_V2.eval.run_ablation --config C2 --mini-gate --endpoint http://127.0.0.1:18088/v1 --model audit-7b --max-tokens 160 --output-dir (Join-Path $env:VIETLAW_AUDIT_DIR 'c2-mini24-base')
```

Các khối Python của bài 1–3 đã chạy lại trên 3.11.9 với các API hiện có. TypeScript `--noEmit` qua ở Cloud V2 và engine. Suite engine có một lỗi Chrome DevTools ở lần đầu và lỗi mất kết nối khi chạy riêng. Browser smoke khác dùng Playwright/Edge đã qua các thao tác mô tả ở trên. [Khối lệnh bài học](bang-chung/course-labs.txt) · [Cloud V2 pytest](bang-chung/pytest-cloud.txt) · [Engine pytest](bang-chung/pytest-engine.txt) · [Chạy riêng test lỗi](bang-chung/pytest-engine-browser-rerun.txt)

## Huấn luyện và hồ sơ chạy

- **Chạy lại:** `python -m VietLawAssist_Cloud_V2.training.audit_training_data --strict --artifacts-dir <bản-sao-bốn-JSONL>` trả pass. Các gate kiểm leak, ranh giới split, trích dẫn, tính toán, barem, độ dài và mẫu câu. Đây là điều kiện chất lượng của dữ liệu. [Kết quả audit](bang-chung/training-audit.json)
- **Kiểm artifact:** ZIP v2.2 đúng hash đã lưu và bốn split khớp checkout. Ba script SFT, harvest, DPO trong ZIP cũ hơn source. Bốn notebook mang payload kiểm hash khớp source khi chuẩn hóa newline và không có cell output lưu lại. Phiên bản notebook và mã đóng gói cần ghi riêng khi tái lập Kaggle. [Handoff Cloud V2](../../../../VietLawAssist_Cloud_V2/PROGRESS.md#L4)
- **Kiểm provenance:** Log PEFT legacy ghi 12.000 train, 3.000 validation, 750 bước và eval loss cuối 0,0015367. Trong dữ liệu lưu trữ, các biến thể cùng khuôn vẫn xuất hiện ở hai split. Đọc hai ví dụ Điều 174 `DUT_15K_CA_00097` và `DUT_15K_CA_02473` để thấy vì sao loss thấp vẫn có thể học lỗi nhãn. [Log huấn luyện](../../../../academic_governance/vietlaw_lora_adapter_7b/loss_history.json) · [Logic chia dữ liệu](../../../../academic_governance/scripts/generate_large_golden_dataset.py#L2601)
- **Chạy thật:** Khởi động lại llama-server với cùng base, thêm `--lora engine/serving/models/vietlaw_lora_7b.gguf` và đổi alias sang `audit-7b-legacy`. Hai lượt gọi thẳng `/v1/chat/completions` có cùng 8 câu user, seed 42, temperature 0, giới hạn 240 token và không kèm RAG. Cả hai trả HTTP 200 ở 8/8. Nhận định `HOLD_V2_TF_001` bị kết luận “ĐÚNG” ở cả hai cấu hình. Ở `HOLD_V2_AGE_001`, base dẫn Điều 45, adapter kết luận không chịu TNHS theo kỳ vọng nhưng gán quy tắc cho Điều 15. Kết quả giới hạn độ dài ở 7/8 output base và 8/8 output adapter. Đây là đối chứng nhỏ để kiểm load và đọc lỗi, chưa đủ chấm cải thiện tổng thể. [Đầu ra base](bang-chung/base-smoke.jsonl) · [Đầu ra legacy](bang-chung/legacy-smoke.jsonl)
- **Kiểm runner:** `run_ablation.py` resume theo ID ca, sau đó ghi metadata theo cấu hình hiện tại. Luôn chọn `--output-dir` mới khi đổi corpus, prompt, model hoặc adapter. Báo kết quả câu trả lời theo chất lượng nguồn, độ đúng nghiệp vụ và barem. [Resume](../../../../VietLawAssist_Cloud_V2/eval/run_ablation.py#L363) · [Metadata](../../../../VietLawAssist_Cloud_V2/eval/run_ablation.py#L404)
