# Bài 9 · Capstone: Chẩn đoán Ca Lỗi Thực tế

**Thời lượng:** 15 phút · **Mục tiêu:** Tự thực hành quy trình khoanh vùng lỗi của kỹ sư NLP/LLM trên 2 ca `critical_error` thật từ `blind_eval_40`, đặt giả thuyết và đề xuất bản sửa kèm phép thử hồi quy.

## 1. Phương pháp chẩn đoán 4 bước (5 phút trình bày)

Khi một câu trả lời sai, **không đoán mò**. Lần ngược đúng thứ tự 4 tầng:

```mermaid
flowchart LR
    T1[1. Mode Router: detected_mode có đúng không?] --> T2[2. Retrieval: retrieved_ids có điều luật đúng trong top-5 không?]
    T2 --> T3[3. Symbolic / Guardrail: trích slot hay kiểm trích dẫn có bỏ lọt không?]
    T3 --> T4[4. LLM Reasoning: có đủ điều đúng trong context nhưng model vẫn suy luận sai?]
```

## 2. Hai ca bệnh thật từ đợt chạy M4 (`blind_eval_40`)

1. **Ca A (`BLIND_VPPL_01` — Lỗi tầng Retrieval kéo theo LLM):**
   - **Đề:** *"Anh Đức ... chủ động dùng thanh sắt đánh anh Hải gây thương tật 20%."*
   - **Trace:** `detected_mode = VPPL_ELEMENTS`, `retrieved_ids = ['TH_CH05_SEC03_VPPL_FOUR_ELEMENTS', 'BLHS2015_D138', ...]`. Điều `BLHS2015_D134` (Cố ý gây thương tích) **không có trong top-5**, còn `D138` (Vô ý) lại lọt vào! Qwen 7B bám vào ngữ cảnh bị lệch nên kết luận sai sang *"vô ý theo Điều 138"*.
2. **Ca B (`BLIND_TF_03` — Lỗi thuần suy luận của LLM):**
   - **Đề:** Nhận định đúng về điều kiện hợp pháp của di chúc miệng (ít nhất 2 người làm chứng).
   - **Trace:** `retrieved_ids` **đã có `BLDS2015_D630`** ở top-3! Nhưng trong `BLDS2015_D630`, Khoản 1 nói điều kiện chung, còn Khoản 5 mới nói 2 người làm chứng cho di chúc miệng. Qwen 7B chỉ đọc Khoản 1 rồi kết luận `SAI`!

## 3. Thực hành 1 lệnh

```powershell
.\.venv\Scripts\python.exe docs/learning/scripts/run_lab.py --lab 9
```

**Bài tập tổng kết (Viết 1 trang biên bản):** Chọn 1 trong 2 ca trên và trả lời đủ 3 ý:
1. Bằng chứng nào chứng minh lỗi ở tầng RAG (`BLIND_VPPL_01`) vs tầng LLM (`BLIND_TF_03`)?
2. Nếu sửa `BLIND_VPPL_01`, cần kiểm tra lại chỉ số nào trên `holdout_v2.json` và `rag_dev_qhpl_vppl.json` để đảm bảo không làm gãy ca vô ý (`D138`)?
3. Với `BLIND_TF_03`, liệu sửa prompt hay DPO (nhấn mạnh đọc hết các khoản của điều luật trước khi kết luận `SAI`) phù hợp hơn? Nêu cách đo A/B.

## 4. Câu hỏi tự vấn cuối khóa

1. Trong hai ca lỗi ở M4, ca nào chứng minh rằng **"RAG tìm đúng điều luật chưa đủ đảm bảo câu trả lời đúng"**?
2. Làm thế nào bạn chứng minh bản sửa của mình thực sự tổng quát chứ không chỉ "học tủ" cho `BLIND_VPPL_01`?
3. Tóm tắt trong 60 giây toàn bộ bức tranh chất lượng thật của Cloud V2 hiện tại (điểm mạnh đã chứng minh và 2 giới hạn cần giải quyết ở giai đoạn tiếp theo).
