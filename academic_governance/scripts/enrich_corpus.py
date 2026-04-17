import sqlite3
from engine.app.core.database import get_database_path

db_path = get_database_path()
print(f"Opening database at: {db_path}")

extra_content = """

ĐẶC BIỆT LƯU Ý VỀ MẶT KHÁCH QUAN CỦA VI PHẠM PHÁP LUẬT:
- Trong Mặt khách quan, chỉ có HÀNH VI TRÁI PHÁP LUẬT là dấu hiệu bắt buộc đối với mọi vi phạm pháp luật.
- Dấu hiệu HẬU QUẢ THIỆT HẠI THỰC TẾ CHO XÃ HỘI KHÔNG PHẢI là dấu hiệu bắt buộc trong mọi vi phạm pháp luật:
  + Đối với vi phạm có CẤU THÀNH HÌNH THỨC (ví dụ: hành vi tàng trữ vũ khí quân dụng trái phép, vượt đèn đỏ khi tham gia giao thông, không đội mũ bảo hiểm): Vi phạm pháp luật được coi là hoàn thành ngay khi chủ thể thực hiện hành vi trái pháp luật mà KHÔNG ĐÒI HỎI PHẢI CÓ THIỆT HẠI THỰC TẾ XẢY RA cho xã hội.
  + Đối với vi phạm có CẤU THÀNH VẬT CHẤT (ví dụ: tội trộm cắp tài sản, tội cố ý gây thương tích): Hậu quả thiệt hại thực tế xảy ra và quan hệ nhân quả mới là dấu hiệu bắt buộc.
"""

extra_misconception = """
Cạm bẫy đề thi Đúng/Sai: Nhận định 'Thiệt hại thực tế xảy ra cho xã hội là dấu hiệu bắt buộc trong mặt khách quan của vi phạm pháp luật' -> KHẲNG ĐỊNH SAI. Bởi vì đối với các vi phạm pháp luật có cấu thành hình thức, chỉ cần có hành vi trái pháp luật xảy ra là đã cấu thành vi phạm, pháp luật không bắt buộc phải có thiệt hại thực tế xảy ra cho xã hội (Ví dụ: Hành vi vượt đèn đỏ, mang súng trái phép)."""

conn = sqlite3.connect(db_path)
cur = conn.cursor()
cur.execute("SELECT content, common_misconceptions, keywords FROM textbook_theory WHERE id = 'TH_CH05_SEC03_VPPL_FOUR_ELEMENTS';")
row = cur.fetchone()

if row:
    cur_content, cur_misc, cur_kw = row
    if "CẤU THÀNH HÌNH THỨC" not in cur_content:
        new_content = cur_content + extra_content
        new_misc = cur_misc + extra_misconception
        new_kw = cur_kw + ", thiệt hại thực tế, cấu thành hình thức, cấu thành vật chất, dấu hiệu bắt buộc"
        cur.execute("""
            UPDATE textbook_theory
            SET content = ?, common_misconceptions = ?, keywords = ?
            WHERE id = 'TH_CH05_SEC03_VPPL_FOUR_ELEMENTS';
        """, (new_content, new_misc, new_kw))
        conn.commit()
        print("✓ Đã cập nhật thành công TH_CH05_SEC03_VPPL_FOUR_ELEMENTS!")
    else:
        print("✓ Đã có sẵn nội dung bổ sung!")
conn.close()
