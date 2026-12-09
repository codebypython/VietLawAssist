# Bài 6 · Dữ liệu SFT, RAFT và DPO

**35–45 phút.** Hiểu mỗi dạng mẫu dạy một hành vi gì và tìm dấu hiệu kết quả đánh giá có thể bị rò rỉ.

## Ca thực tế và bài tự kiểm

- **Kiểm dữ liệu đạt.** Bốn split v2.2 gồm 1.155 mẫu SFT và 310 cặp DPO qua audit strict trên snapshot e67df632…. [Kết quả audit](../phu-luc/kiem-dinh/bang-chung/training-audit.json)
- **Ca lỗi hoặc giới hạn.** Hai mẫu legacy DUT_15K_CA_00097 và DUT_15K_CA_02473 cùng mang lỗi áp dụng Điều 174 cho tuổi chịu TNHS. [Đối chiếu nhãn legacy](../phu-luc/kiem-dinh/bao-cao-ky-thuat.md#huấn-luyện-và-hồ-sơ-chạy)
- **Lab nhanh.** Đối chiếu hai mẫu với danh mục Khoản 2 Điều 12 BLHS. Ghi riêng lỗi nhãn và dấu hiệu trùng họ câu xuyên split.

## Dự đoán

Nếu một mẫu train và một mẫu validation chỉ đổi tên nhân vật hoặc số tiền, mô hình có thể đạt điểm cao trong tình huống nào? Hãy vẽ cách bạn sẽ gom chúng thành một họ câu hỏi.

## Xem mẫu và làm lab

SFT dạy mô hình sinh đáp án mẫu. Trong bài toán có truy xuất, RAFT ghép câu hỏi với căn cứ hữu ích và có thể có đoạn nhiễu. DPO dùng hai cách trả lời cho cùng đầu vào để ưu tiên câu đạt yêu cầu hơn. Trong repo, bạn sẽ gặp nhóm trích slot và nhóm viết lời giải pháp lý.

```powershell
$dir = 'VietLawAssist_Cloud_V2/training/artifacts_v22'
$manifest = Get-Content "$dir/dataset_manifest.json" -Raw -Encoding UTF8 | ConvertFrom-Json
$manifest.sft | ConvertTo-Json -Depth 5
$manifest.dpo | ConvertTo-Json -Depth 5
foreach ($file in 'train_sft_v2.jsonl', 'train_dpo_v2.jsonl') {
    if (Test-Path "$dir/$file") {
        Get-Content "$dir/$file" -TotalCount 1 -Encoding UTF8 |
            ConvertFrom-Json | ConvertTo-Json -Depth 8
    }
}
```

Với mẫu SFT, tìm câu hỏi, căn cứ, đoạn gây nhiễu nếu có và phần assistant cần học. Với cặp DPO, ghi một lý do cụ thể khiến đáp án được ưu tiên, chẳng hạn trích đúng khoản hoặc bảo toàn số tiền. Nếu thiếu JSONL cục bộ, đọc manifest và [seed mẫu](../../../VietLawAssist_Cloud_V2/training/raw_seeds/README.md), rồi dùng fixture trong test compiler để làm cùng thao tác.

## Đổi một biến

Trên bản nháp, sửa đúng một điểm trong mẫu: thay căn cứ, đổi số tiền hoặc chuyển tóm tắt luật sang lời giải. Chấm lại bằng bốn câu hỏi.

1. Phần trả lời còn suy ra được từ đầu vào và căn cứ không?
2. Đáp án DPO còn thể hiện một ưu tiên có thể giải thích không?
3. Mẫu biến thể thuộc họ nào? Họ đó có xuất hiện ở hơn một split không?
4. Nếu cắt theo giới hạn token, còn giữ được đầu ra cần học không?

Mở [audit đã lưu](../../../VietLawAssist_Cloud_V2/training/artifacts_v22/audit_report.json), chọn một gate và đọc test làm thay đổi dữ liệu để gate phát hiện lỗi. Ghi phạm vi gate thực sự kiểm.

**Tự kiểm.** Vì sao chia train và validation ngẫu nhiên theo từng dòng có thể làm đẹp số đo khi dữ liệu có nhiều biến thể? [Gợi ý bài 6](../phu-luc/goi-y.md#bài-6)

**Hai bộ dữ liệu đã kiểm.** V2.2 qua audit strict trên 1.465 dòng. Tất cả 310 cặp DPO ghi nguồn negative là `off_policy_hard_negative`. Trong bộ legacy, cùng lỗi Điều 174 xuất hiện ở 40 mẫu train và 6 mẫu validation. Lần hai ID trong hồ sơ kiểm định rồi đối chiếu danh mục khoản 2 Điều 12. [Kiểm định dữ liệu](../phu-luc/kiem-dinh/README.md)

Đọc sâu [compiler](../../../VietLawAssist_Cloud_V2/training/compile_human_llm_seeds.py) và [auditor](../../../VietLawAssist_Cloud_V2/training/audit_training_data.py). Sang [bài 7](07-post-training.md).
