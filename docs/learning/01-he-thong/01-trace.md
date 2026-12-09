# Bài 1 · Từ câu hỏi đến câu trả lời

**20–40 phút.** Sau bài này, bạn có thể chỉ ra tối thiểu ba điểm cần kiểm khi một câu trả lời sai. Lab dùng dữ liệu đã lưu, sau đó có một phép đối chứng bằng solver nếu môi trường Python đã sẵn sàng.

## Ca thực tế và bài tự kiểm

- **Ca đạt ở bản sửa.** Trong HOLD_V2_INHERIT_001, bảng chia và lời giải trên Edge cùng ghi 150 triệu đồng cho từng người trong bốn người nhận. [Kiểm tra giao diện](../phu-luc/kiem-dinh/ban-sua/candidate-browser.json)
- **Ca lỗi hoặc giới hạn.** Trong W4_INH_02, JSON hợp lệ nhưng gán bà Hoa đã chết trước. Quan hệ của Quang trong đề gốc cũng cần làm rõ nếu dùng ca này để chấm nghiệp vụ. [Bản ghi trích slot](../../../VietLawAssist_Cloud_V2/eval/runs/C2_v22_slot_json33/outputs.jsonl)
- **Lab nhanh.** So một giá trị trong đề, slot và bảng chia. Khoanh điểm đầu tiên có sai khác và giải thích dữ kiện nào bạn cần hỏi lại.

## 1. Dự đoán · 5 phút

Ca `W4_INH_02` kể về ông Tuấn để lại 1,2 tỷ đồng cho hàng xóm. Đề nhắc vợ, một người con trưởng thành bị truất quyền và “cháu Quang (12 tuổi)” trong hàng thứ nhất. Nếu máy cho toàn bộ 1,2 tỷ đồng về một người, bạn cần xem trường JSON nào trước? Ghi hai giả thuyết, mỗi giả thuyết thuộc một tầng khác nhau.

## 2. Tôi làm mẫu · 10 phút

Trong Cloud V2, chat lấy căn cứ và có thể gắn kết quả tính toán vào prompt trước khi stream lời giải. Benchmark của buổi này đi theo một đường hẹp hơn, gọi model lấy JSON rồi chạy solver và đối chiếu kỳ vọng. Ta dùng benchmark để học cách chữa lỗi trích xuất trước khi xem đầy đủ HTTP/SSE ở bài 8.

```mermaid
flowchart LR
    Q[Câu hỏi tiếng Việt] --> R[Nhận dạng dạng đề và truy xuất căn cứ]
    Q --> X[Trích dữ kiện có cấu trúc]
    X --> S[Solver kiểm và tính]
    R --> P[Prompt sinh lời giải]
    S --> P
    P --> A[Câu trả lời và dấu vết phục vụ]
```

Lọc đầu vào gốc, nhãn và kết quả theo mã ca để xem đúng bốn người trong bài.

```powershell
$root = 'VietLawAssist_Cloud_V2/eval'
$cases = Get-Content "$root/slot_json_benchmark_33.json" -Raw -Encoding UTF8 | ConvertFrom-Json
$case = $cases.cases | Where-Object id -eq 'W4_INH_02'
$case.query
$case.reference_slots.heirs | Format-Table id, name, relation, age, status, is_minor
$saved = Get-Content "$root/runs/C2_v22_slot_json33/outputs.jsonl" -Encoding UTF8 |
    ForEach-Object { $_ | ConvertFrom-Json } | Where-Object id -eq 'W4_INH_02'
$saved.extracted_slots.heirs | Format-Table id, name, relation, age, status, is_minor
$summary = Get-Content "$root/runs/C2_v22_slot_json33/summary.json" -Raw -Encoding UTF8 | ConvertFrom-Json
$summary.failures | Where-Object id -eq 'W4_INH_02' | ConvertTo-Json -Depth 5
```

Tôi sẽ dừng ở ba câu hỏi. JSON có đọc được không? Dữ kiện có diễn đạt đúng đề không? Kết quả có đúng với dữ kiện đã xác nhận không? Hồ sơ lần chạy ghi ca này qua schema nhưng bỏ Điều 644 và cho toàn bộ di sản về người hưởng di chúc. Đó là quan sát để bắt đầu điều tra.

## 3. Bạn đối chứng · 15 phút

Chạy đoạn sau để xem trường liên quan trong JSON model đã sinh và đưa bộ dữ kiện tham chiếu vào solver. Quan sát `art_644_applied` và từng người nhận. Nếu thiếu dependency, lấy `reference_slots` và kết quả kỳ vọng từ bước trên để thực hiện phép đối chiếu trên giấy.

```powershell
@'
import json
from pathlib import Path
from VietLawAssist_Cloud_V2.contracts.solver_models import InheritanceCaseState
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import solve_inheritance

root = Path("VietLawAssist_Cloud_V2/eval")
case_id = "W4_INH_02"
cases = json.loads((root / "slot_json_benchmark_33.json").read_text(encoding="utf-8"))
case = next(item for item in cases["cases"] if item["id"] == case_id)
with (root / "runs/C2_v22_slot_json33/outputs.jsonl").open(encoding="utf-8") as rows:
    row = next(item for item in map(json.loads, rows) if item["id"] == case_id)
for label, slots in (("model", row["extracted_slots"]), ("reference", case["reference_slots"])):
    state = InheritanceCaseState.model_validate(slots)
    result = solve_inheritance(state)
    print(label, "art_644_applied:", result.art_644_applied)
    for heir in state.heirs:
        print(heir.id, heir.relation.value, heir.status.value)
    print([(item.heir_id, item.amount_vnd) for item in result.allocations])
'@ | py -3.11 -
```

Ghi ba hàng vào vở.

| Chỗ kiểm | Câu hỏi |
| --- | --- |
| Đề → JSON model | Model hiểu quan hệ của Quang và tình trạng của bà Hoa ra sao? Trường nào cho thấy điều đó? |
| Đề → nhãn tham chiếu | “Cháu” có đủ để xác nhận Quang là con của người mất? Dữ kiện nào cần bổ sung để xác định cách hiểu? |
| Nhãn tham chiếu → solver | Khi ép đầu vào theo nhãn, Điều 644 và phần được chia đổi thế nào? Kết quả này kiểm được giả thuyết nào? |

Từ buổi này, giữ hai cách nhìn cạnh nhau: **khớp benchmark** và **phù hợp với dữ kiện trong đề**. Nếu nhãn đặt một giả định mà đề chưa bảo đảm, ghi nhận giả định đó và kiểm bằng một ca mới có quan hệ gia đình viết rõ.

**Đối chứng đã chạy.** Giữ JSON gốc và chỉ sửa bà Hoa từ `PREDECEASED` thành `ALIVE`. Phần của bà đổi từ 0 thành 400 triệu và Điều 644 được áp dụng. Với toàn bộ slot tham chiếu, bà Hoa và Quang mỗi người nhận 266.666.667 đồng. Phép thử thứ nhất cô lập đúng một lỗi, còn phép thử thứ hai cho biết kết quả theo giả định của nhãn. [Bảng kiểm định](../phu-luc/kiem-dinh/README.md)

## 4. Giải thích lại · 5 phút

Trong 60 giây, mô tả cách phân biệt câu trả lời sai do trích dữ kiện, do solver và do nhãn. Thêm một dòng vào [nhật ký](../nhat-ky.md), rồi tự kiểm bằng [gợi ý bài 1](../phu-luc/goi-y.md#bài-1).

Đọc sâu theo thứ tự [entry point chat](../../../VietLawAssist_Cloud_V2/backend/app.py#L274) → [runner của benchmark](../../../VietLawAssist_Cloud_V2/eval/benchmark_slot_json_mode.py) → [Two-Pass của engine cục bộ](../../../engine/app/services/two_pass_engine.py). Bài tiếp theo là [kiểm CSDL](../02-du-lieu-va-rag/02-corpus.md).
