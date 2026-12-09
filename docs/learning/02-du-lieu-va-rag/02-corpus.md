# Bài 2 · CSDL có tốt đến đâu?

**30–40 phút.** Trả lời ba câu riêng: tệp có đọc được không, nội dung có đúng nguồn không, và corpus có đủ để trả lời một nhóm đề không?

## Ca thực tế và bài tự kiểm

- **Ca đạt ở lượt kiểm gốc.** Điều 644 được tra theo đúng BLDS 2015 và hiển thị nguyên văn trong Edge. [Kết quả tra cứu](../phu-luc/kiem-dinh/bang-chung/browser.json)
- **Ca lỗi hoặc giới hạn.** Snapshot e67df632… thiếu khoản 3 ở Điều 134 và 174. Khoản 1 và điểm b khoản 3 Điều 173 có nội dung thiếu hoặc sai. [Đối chiếu bản ký](../../../VietLawAssist_Cloud_V2/data/canonical_2026/source_audit_2026-12-09.json)
- **Lab nhanh.** Ghi hash corpus của DB bạn mở, rồi kiểm xem Khoản 3 Điều 174 có hàng tương ứng không. Đối chiếu văn bản nguồn và ghi kết quả riêng cho từng snapshot.

## Dự đoán

DB có hơn 250 điều và phép kiểm SQLite trả về `ok`. Bạn đã đủ bằng chứng để chấp nhận sử dụng một điều cụ thể cho kỳ thi chưa? Hãy chọn ba trường cần xem trước.

## Xem mẫu và làm lab

Đếm bản ghi rồi lấy Điều 644 làm mẫu. Mở với `mode=ro` để bảo vệ corpus đang dùng.

```powershell
@'
from pathlib import Path
import sqlite3

path = Path("VietLawAssist_Cloud_V2/runtime_data/vietlaw_v2.db")
with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
    print("quick_check:", db.execute("PRAGMA quick_check").fetchone()[0])
    for table in ("articles", "article_clauses", "textbook_chunks"):
        print(table, db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    row = db.execute(
        "SELECT id, title, is_active, effective_date, source_doc FROM articles "
        "WHERE law_code = ? AND article_number = ?", ("BLDS2015", 644)
    ).fetchone()
    print(ascii(row))
'@ | py -3.11 -
```

Đọc toàn văn Điều 644 trong [nguồn đầu vào của pipeline](../../../VietLawAssist_Cloud_V2/data/canonical_2026/canonical_statutes_2026.json). Đối chiếu với văn bản gốc trong [CSDL quốc gia về văn bản pháp luật](https://vbpl.vn/) bằng số hiệu `91/2015/QH13`. Ghi rõ nguồn, phiên bản và thời điểm bạn đánh giá hiệu lực. Làm tương tự với một đoạn [giáo trình](../../../VietLawAssist_Cloud_V2/data/canonical_2026/canonical_curriculum_2026.json) và tài liệu giảng dạy tương ứng. Nếu chưa có bản gốc giáo trình hoặc DB cục bộ, đánh dấu cột cần đối chiếu là **chưa kiểm**.

## Đổi một biến

Đổi số điều từ 644 thành 651. Dùng `corpus_schema.sql` để tìm cách nối điều với các dòng khoản/điểm. Chọn ba dạng đề trong lộ trình, mỗi dạng ghi một căn cứ bạn kỳ vọng corpus có. Đánh dấu **đủ / một phần / thiếu / chưa kiểm** theo công việc câu hỏi yêu cầu.

| Mục kiểm | Nguồn và phiên bản | Có đủ nội dung cần dùng? | Bằng chứng còn thiếu |
| --- | --- | --- | --- |
| Điều 644 | | | |
| Điều 651 | | | |
| Một đoạn giáo trình | | | |

**Tự kiểm.** Giải thích vì sao giá trị `is_active` trong DB cần được đối chiếu với nguồn, và cách phân biệt thiếu toàn văn với thiếu một khoản. [Gợi ý bài 2](../phu-luc/goi-y.md#bài-2)

**Ca đạt và ca thiếu đã thấy.** Tra `BLDS2015_D644` lên hạng 1 và mở được văn bản trong Edge. Với `BLHS2015_D173`, chữ “trường hợp luật định” trong trường toàn văn thay danh sách điểm của khoản 1 ở bản ký gốc. Thêm hai hàng này vào phiếu để phân biệt kiểm cấu trúc SQLite với kiểm đủ nội dung. [Bảng chất lượng dữ liệu](../phu-luc/kiem-dinh/README.md)

Đọc sâu [schema](../../../VietLawAssist_Cloud_V2/contracts/corpus_schema.sql) và [bộ dựng DB](../../../VietLawAssist_Cloud_V2/data/build_databases.py). Sang [bài 3](03-retrieval.md) để xem dữ liệu đúng có được tìm thấy không.
