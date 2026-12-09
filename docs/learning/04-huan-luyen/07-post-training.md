# Bài 7 · Từ token đến checkpoint

**40–50 phút.** Đọc được một mẫu sau tokenization, một cấu hình QLoRA và bằng chứng cần có để kết luận fine-tune cải thiện hành vi.

## Ca thực tế và bài tự kiểm

- **Ca load checkpoint đạt.** 7B base và 7B gắn LoRA legacy đều trả HTTP 200 ở cả tám câu thử. [Hồ sơ chạy model](../phu-luc/kiem-dinh/bao-cao-ky-thuat.md#huấn-luyện-và-hồ-sơ-chạy)
- **Ca lỗi hoặc giới hạn.** LoRA legacy cho kết luận khớp ở HOLD_V2_AGE_001 nhưng dẫn sai Điều 15. Cả 8/8 lượt legacy bị giới hạn 240 token. [Đầu ra legacy](../phu-luc/kiem-dinh/bang-chung/legacy-smoke.jsonl)
- **Lab nhanh.** Xem finish reason trước, chấm riêng kết luận và căn cứ rồi phác lại A/B với một biến là adapter. Ghi checkpoint v2.2 là chưa kiểm nếu thiếu trọng số có hash.

## Dự đoán

Prompt có ba token và đáp án có hai token. Hãy đánh dấu token nào sinh loss. Mô hình có được nhìn thấy prompt khi dự đoán token đầu tiên của đáp án không?

## Xem mẫu và làm lab

ChatML đánh dấu vai trò bằng template. Trong SFT của repo, phần nhãn ứng với prompt được đặt thành `-100` nên không đóng góp trực tiếp vào loss. Token đáp án vẫn được dự đoán có điều kiện trên prompt. LoRA học cập nhật hạng thấp trên các lớp đã chọn. QLoRA lượng tử hóa trọng số nền trong khi huấn luyện adapter, giúp giảm bộ nhớ.

```powershell
py -3.11 -m pytest VietLawAssist_Cloud_V2/tests/test_phase4_v22_post_training.py -q -k 'prompt_hygiene or sft_trainer_defaults'
```

Đọc `tokenize_chatml_messages`. Trên giấy, dùng `input_ids = [11, 12, 13, 21, 22]` và `labels = [-100, -100, -100, 21, 22]`. Đánh dấu các cặp logit–label sau khi dịch một vị trí cho causal LM. Đổi duy nhất giới hạn token trong ví dụ và kiểm lại token đích nào còn được học. Khi xem hàm thực tế, lưu ý quy tắc giữ phần cuối đáp án và cách cắt ngữ cảnh.

## Từ một lượt huấn luyện đến kết luận

1. Lần pipeline từ dữ liệu đã audit qua SFT, thu mẫu từ policy, DPO, đến export. Với Kaggle T4, kiểm script riêng, GPU được chọn, đường dẫn artifact và dấu vết của checkpoint.
2. Trên cùng bộ đánh giá, giữ prompt, quantization, corpus và tham số inference cố định rồi so base, SFT và DPO. Theo dõi thêm tỉ lệ JSON đúng schema, exact match, điểm barem theo mode và tỉ lệ từ chối.
3. Ghi loss train/validation, thời gian, VRAM và các ca bị cắt token khi có log. Nếu thiếu checkpoint hoặc log, ghi **chưa có bằng chứng** ở đúng ô. Dữ liệu qua audit và test script cho biết pipeline đã vượt những phép kiểm đó.

**Tự kiểm.** Validation loss giảm nhưng exact match thừa kế đứng yên. Nêu hai phép kiểm tiếp theo và bằng chứng bạn cần thu. [Gợi ý bài 7](../phu-luc/goi-y.md#bài-7)

**Kiểm provenance trước khi so checkpoint.** Adapter 7B cục bộ thuộc tuyến legacy, có log 750/750 bước và eval loss 0,0015367. Bộ v2.2 có dữ liệu và script đã kiểm, còn thiếu checkpoint C3b/C4 và phép đo tương ứng. Ba script trong ZIP Kaggle cũ hơn checkout, bốn notebook mang payload đúng phiên bản mã hiện tại. Hãy ghi riêng hash dữ liệu, mã đã chạy và trọng số trước khi so. [Hồ sơ huấn luyện](../phu-luc/kiem-dinh/bao-cao-ky-thuat.md#huấn-luyện-và-hồ-sơ-chạy)

**So sánh hai output.** Mở cùng ID `HOLD_V2_AGE_001` trong lượt base và legacy. Chấm riêng kết luận, điều luật được nêu và phần trả lời bị cắt. Thảo luận vì sao “kết luận khớp” có thể đi cùng căn cứ sai. [Base 7B](../phu-luc/kiem-dinh/bang-chung/base-smoke.jsonl) · [7B với LoRA legacy](../phu-luc/kiem-dinh/bang-chung/legacy-smoke.jsonl)

Đọc sâu [SFT](../../../VietLawAssist_Cloud_V2/training/train_raft_sft_v2.py), [DPO](../../../VietLawAssist_Cloud_V2/training/train_dpo_v2.py) và [hướng dẫn Kaggle](../../../VietLawAssist_Cloud_V2/training/PHASE_4B_KAGGLE_GUIDE.md). Sang [bài 8](../05-san-pham/08-serving.md).
