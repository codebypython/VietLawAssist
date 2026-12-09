# Bài 3 · RAG tìm đúng căn cứ không?

**35–45 phút.** Đo khả năng tìm đúng văn bản trước khi chấm câu trả lời. Tuyến truy xuất có tra cứu điều được gọi đích danh, FTS5 theo từ, dense BGE-M3 theo biểu diễn ngữ nghĩa, RRF hợp nhất thứ hạng và reranker xếp lại nhóm ứng viên.

## Ca thực tế và bài tự kiểm

- **Ca đạt ở bản sửa.** HOLD_V2_QPPL_001 truy đúng BLHS2015_D123 ở hạng 1. [Top 5 bản sửa](../phu-luc/kiem-dinh/ban-sua/rag-holdout-100.json)
- **Ca lỗi hoặc giới hạn.** HOLD_V2_QHPL_001 hụt căn cứ dù đã qua định tuyến. Recall@5 của cả bộ FTS-only tăng từ 49,37% lên 54,39% và còn dưới mốc 70%. [Tổng hợp bản sửa](../phu-luc/kiem-dinh/ket-qua-ban-sua.md)
- **Lab nhanh.** Tách số ID có nhãn trong corpus khỏi số ID lọt top 5. Sau đó đọc đoạn trích để xác định đoạn nào thực sự hỗ trợ kết luận.

## Dự đoán

So sánh một câu ghi rõ “Điều 644 BLDS 2015” với “Ai vẫn được hưởng một phần di sản dù di chúc bỏ họ?”. Viết trước ID căn cứ bạn mong đợi và bước nào có thể giúp khi từ ngữ của câu hỏi khác văn bản.

## Xem mẫu và làm lab

Chạy tuyến Cloud V2 với DB cục bộ và constructor mặc định để quan sát kết quả có thể tái lập khi chưa nạp encoder/reranker. Dùng hai câu bên dưới và tự thêm một câu có số điều trùng giữa các văn bản.

```powershell
@'
from pathlib import Path
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2

store = CorpusStore(Path("VietLawAssist_Cloud_V2/runtime_data/vietlaw_v2.db"))
rag = RAGPipelineV2(store)
queries = [
    "Dieu 644 BLDS 2015",
    "Ai van duoc huong mot phan di san du di chuc bo ho?",
]
for query in queries:
    bundle = rag.retrieve(query)
    print(query)
    print([(doc.doc_id, round(doc.rrf_score, 4)) for doc in bundle.evidence[:5]])
    print(bundle.abstain.model_dump_json())
'@ | py -3.11 -
```

Nếu chưa có DB hoặc dependency, đọc fixture [truy vấn có dấu, không dấu và dạng Unicode phân rã](../../../VietLawAssist_Cloud_V2/tests/test_rag_v2.py#L80). Dùng hai ví dụ ở trên để viết trước đáp án truy xuất và ghi rằng thứ hạng thực tế còn thiếu.

## Đổi một biến và đo

Đổi một câu giữa có dấu và không dấu, hoặc bỏ tên văn bản khỏi câu có số điều. Giữ corpus và chế độ truy xuất cố định. Ghi top 5, thứ hạng căn cứ đầu tiên, số căn cứ đã tìm được và dấu hiệu từ chối. Nếu có đủ model cục bộ, thử lại cùng bộ câu với dense rồi thêm reranker theo cấu hình backend. Ghi cấu hình nào thật sự đã nạp model.

- Với mỗi truy vấn có căn cứ, **Recall@5** là số căn cứ đúng có mặt trong top 5 chia cho số căn cứ đúng đã gán nhãn. **Reciprocal rank** bằng `1 / hạng căn cứ đúng đầu tiên`, bằng 0 khi vắng mặt. **MRR** là trung bình reciprocal rank trên các truy vấn.
- Ví dụ một truy vấn cần hai căn cứ ở hạng 3 và ngoài top 5 thì Recall@5 = 1/2, reciprocal rank = 1/3. Đếm riêng truy vấn ngoài corpus để đánh giá từ chối.

**Tự kiểm.** Nếu căn cứ đúng có trong top 16 nhưng biến mất khỏi top 5 sau rerank, bạn cần lưu đoạn dấu vết nào để giải thích? [Gợi ý bài 3](../phu-luc/goi-y.md#bài-3)

**Kết quả chạy thật.** Trên 100 câu holdout với neural tắt, recall trung bình của 93 câu có căn cứ là 49,37%. QPPL đạt Recall@5 100% trên 11 câu cần trả lời, còn QHPL chỉ đạt 22,22% trên 12 câu. Lọc kết quả theo hai dạng và tìm một ca khác biệt. Lượt gốc từng từ chối `Điều 12 Luật Đất đai 2024` dù corpus có căn cứ. Thử lại để so định danh văn bản trên phiên bản bạn đang dùng. [Kết quả từng câu](../phu-luc/kiem-dinh/bang-chung/rag-holdout-100.json)

**Đào sâu.** Lấy năm ID xuất hiện đủ ở cả ba cấu hình trong lần chạy BGE-M3 thật. Tính lại Recall@5 và MRR sau từng thay đổi. Cỡ mẫu này đủ để phân tích ca, và bạn cần lấy thêm các dạng đề để đánh giá tác động chung. [Dấu vết neural](../phu-luc/kiem-dinh/bang-chung/rag-neural-sample.jsonl)

Đọc sâu [pipeline](../../../VietLawAssist_Cloud_V2/rag/pipeline.py) và [FTS của Cloud V2](../../../VietLawAssist_Cloud_V2/rag/fts_search.py). Sang [bài 4](../03-nghiep-vu-va-danh-gia/04-symbolic.md) để tách lỗi truy xuất khỏi lỗi tính.
