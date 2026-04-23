"""
VietLawAssist Unified — Seed & Sync Textbook Knowledge Hub (seed_textbook_knowledge.py)
========================================================================================
Enriches law_corpus.db with:
1. 15 Textbook Principles (9 TMU Chapters + 6 Exam Archetypes)
2. 23 Granular Textbook Chunks with complete DUT/TMU Barem content and FTS5 indexing.
"""

import shutil
import sqlite3
import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DB_PATH = BASE_DIR / "data" / "db" / "law_corpus.db"
REPLICA_DB_PATH = BASE_DIR / "app" / "data" / "law_corpus.db"
CHUNKS_JSON = BASE_DIR / "data" / "textbook_chunks.json"
PRINCIPLES_JSON = BASE_DIR / "data" / "textbook_principles.json"


def seed_textbook_hub(db_path: Path = DB_PATH) -> dict:
    """Populates textbook principles and granular chunks with FTS5 search."""
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # 1. Upsert textbook_principles
    if PRINCIPLES_JSON.exists():
        with open(PRINCIPLES_JSON, "r", encoding="utf-8") as f:
            principles = json.load(f)

        for p in principles:
            pid = p.get("principleId")
            chapter = p.get("chapter", "")
            topic_code = p.get("topicCode", "GENERAL_THEORY")
            title = p.get("frameworkTitle", "")
            rules = json.dumps(p.get("rulesJson", {}), ensure_ascii=False)
            theory = p.get("theoryContent", "")
            cursor.execute(
                """
                INSERT INTO textbook_principles (id, topic_code, chapter, framework_title, rules_json, theory_content)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    topic_code=excluded.topic_code,
                    chapter=excluded.chapter,
                    framework_title=excluded.framework_title,
                    rules_json=excluded.rules_json,
                    theory_content=excluded.theory_content
                """,
                (pid, topic_code, chapter, title, rules, theory),
            )

    # 2. Create textbook_chunks and textbook_chunks_fts
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS textbook_chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chapter_number INTEGER NOT NULL,
            chapter_title TEXT NOT NULL,
            section_code TEXT NOT NULL,
            section_title TEXT NOT NULL,
            page_range TEXT,
            keywords TEXT,
            summary TEXT,
            barem_content TEXT NOT NULL,
            legal_basis TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )

    cursor.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS textbook_chunks_fts USING fts5(
            section_title,
            keywords,
            summary,
            barem_content,
            content='textbook_chunks',
            content_rowid='id'
        );
        """
    )

    # FTS5 Triggers
    cursor.executescript(
        """
        CREATE TRIGGER IF NOT EXISTS trg_textbook_chunks_ai AFTER INSERT ON textbook_chunks BEGIN
          INSERT INTO textbook_chunks_fts(rowid, section_title, keywords, summary, barem_content)
          VALUES (new.id, new.section_title, new.keywords, new.summary, new.barem_content);
        END;

        CREATE TRIGGER IF NOT EXISTS trg_textbook_chunks_ad AFTER DELETE ON textbook_chunks BEGIN
          INSERT INTO textbook_chunks_fts(textbook_chunks_fts, rowid, section_title, keywords, summary, barem_content)
          VALUES('delete', old.id, old.section_title, old.keywords, old.summary, old.barem_content);
        END;

        CREATE TRIGGER IF NOT EXISTS trg_textbook_chunks_au AFTER UPDATE ON textbook_chunks BEGIN
          INSERT INTO textbook_chunks_fts(textbook_chunks_fts, rowid, section_title, keywords, summary, barem_content)
          VALUES('delete', old.id, old.section_title, old.keywords, old.summary, old.barem_content);
          INSERT INTO textbook_chunks_fts(rowid, section_title, keywords, summary, barem_content)
          VALUES (new.id, new.section_title, new.keywords, new.summary, new.barem_content);
        END;
        """
    )

    # Populate chunks
    cursor.execute("DELETE FROM textbook_chunks")
    try:
        cursor.execute("INSERT INTO textbook_chunks_fts(textbook_chunks_fts) VALUES('rebuild')")
    except Exception:
        pass

    if CHUNKS_JSON.exists():
        with open(CHUNKS_JSON, "r", encoding="utf-8") as f:
            chunks = json.load(f)

        for chunk_idx, c in enumerate(chunks):
            kw_str = ", ".join(c.get("keywords", []))
            lb_str = ", ".join(c.get("legalBasis", []))
            cursor.execute(
                """
                INSERT INTO textbook_chunks (
                    id, chapter_number, chapter_title, section_code, section_title,
                    page_range, keywords, summary, barem_content, legal_basis
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    24 + chunk_idx,
                    c.get("chapterNumber", 1),
                    c.get("chapterTitle", ""),
                    c.get("sectionCode", ""),
                    c.get("sectionTitle", ""),
                    c.get("pageRange", ""),
                    kw_str,
                    c.get("summary", ""),
                    c.get("baremContent", ""),
                    lb_str,
                ),
            )

    # Sync enriched Chương 1 theory sections (Forms vs Types + historical counter-examples) & sync textbook_theory to FTS5
    try:
        enriched_theory_updates = {
            "TH_CH01_SEC05_STATE_FORMS": {
                "keywords": (
                    "hình thức nhà nước, hình thức chính thể, hình thức cấu trúc, chế độ chính trị, "
                    "quân chủ, cộng hòa, quân chủ lập hiến, cộng hòa tổng thống, cộng hòa đại nghị, "
                    "đơn nhất, liên bang, dân chủ, phân biệt hình thức chính thể và kiểu nhà nước, "
                    "phân biệt hình thức chính thể và hình thức cấu trúc, hàn quốc, indonesia, philippines"
                ),
                "content": (
                    "Hình thức Nhà nước là cách thức tổ chức quyền lực nhà nước và những phương pháp thực hiện quyền lực nhà nước. Hình thức nhà nước được cấu thành từ 3 yếu tố độc lập nhau:\n"
                    "1. Hình thức chính thể: Cách thức tổ chức và trình tự thành lập các cơ quan quyền lực nhà nước tối cao, mối quan hệ giữa các cơ quan này và mức độ tham gia của nhân dân vào việc thiết lập chính quyền. Gồm hai dạng chính thể chính:\n"
                    "   - Chính thể Quân chủ: Quyền lực nhà nước tối cao tập trung toàn bộ hoặc một phần vào tay người đứng đầu theo nguyên tắc thế tập (cha truyền con nối). Gồm Quân chủ tuyệt đối (chuyên chế) và Quân chủ hạn chế (quân chủ lập hiến / đại nghị như Vương quốc Anh hiện đại, Nhật Bản).\n"
                    "   - Chính thể Cộng hòa: Quyền lực nhà nước tối cao thuộc về một cơ quan do nhân dân bầu ra trong một nhiệm kỳ nhất định. Gồm Cộng hòa dân chủ (cộng hòa đại nghị như Đức, Ấn Độ; cộng hòa tổng thống như Hoa Kỳ, Hàn Quốc, Indonesia, Philippines; cộng hòa hỗn hợp như Pháp; cộng hòa XHCN như Việt Nam) và Cộng hòa quý tộc.\n"
                    "2. Hình thức cấu trúc: Cách thức phân chia nhà nước thành các đơn vị hành chính - lãnh thổ và mối quan hệ giữa trung ương với địa phương (độc lập với hình thức chính thể). Gồm:\n"
                    "   - Nhà nước đơn nhất: Có chủ quyền chung duy nhất, một hệ thống cơ quan nhà nước thống nhất, một bản hiến pháp và một hệ thống pháp luật (ví dụ: Việt Nam, Pháp, Nhật Bản, Hàn Quốc, Indonesia, Philippines).\n"
                    "   - Nhà nước liên bang: Được hợp thành từ hai hay nhiều bang/nước thành viên; có hiến pháp và hệ thống pháp luật của liên bang song song với hiến pháp, pháp luật riêng của từng bang (ví dụ: Hoa Kỳ, Liên bang Nga, Đức, Ấn Độ, Brazil).\n"
                    "3. Chế độ chính trị: Tổng thể các phương pháp, thủ đoạn mà các cơ quan nhà nước sử dụng để thực hiện quyền lực nhà nước (Chế độ dân chủ và Chế độ phản dân chủ/độc tài phát xít)."
                ),
                "key_takeaways": (
                    "- Hình thức Nhà nước gồm 3 yếu tố độc lập: Chính thể (Quân chủ / Cộng hòa: Tổng thống, Đại nghị, Hỗn hợp...) + Cấu trúc (Đơn nhất / Liên bang) + Chế độ chính trị (Dân chủ / Phản dân chủ).\n"
                    "- Hình thức chính thể và Hình thức cấu trúc là hai chiều độc lập, KHÔNG ràng buộc một-một với nhau: Chính thể Cộng hòa tổng thống tồn tại ở cả Nhà nước liên bang (như Hoa Kỳ, Brazil) lẫn Nhà nước đơn nhất (như Hàn Quốc, Indonesia, Philippines). Ngược lại, Nhà nước liên bang cũng có thể mang chính thể Cộng hòa đại nghị (Đức, Ấn Độ) hoặc Quân chủ lập hiến (Canada, Australia, Malaysia).\n"
                    "- Phân biệt rạch ròi: Hình thức chính thể (quân chủ hay cộng hòa) chỉ phản ánh cách thức tổ chức bộ máy quyền lực tối cao, KHÔNG đồng nhất với Kiểu nhà nước (bản chất giai cấp).\n"
                    "- Cùng Kiểu nhà nước Tư sản nhưng các nước có thể mang chính thể khác nhau: Hoa Kỳ (Cộng hòa tổng thống) vs Vương quốc Anh, Nhật Bản (Quân chủ lập hiến).\n"
                    "- Việt Nam có hình thức: Chính thể Cộng hòa dân chủ XHCN, Hình thức cấu trúc Đơn nhất, Chế độ chính trị Dân chủ XHCN."
                ),
                "common_misconceptions": (
                    "Điểm dễ nhầm lẫn: (1) Đồng nhất Hình thức chính thể với Hình thức cấu trúc: hai yếu tố này độc lập nhau, do đó Cộng hòa tổng thống tồn tại ở cả nhà nước liên bang (Hoa Kỳ, Brazil) lẫn nhà nước đơn nhất (Hàn Quốc, Indonesia, Philippines); tương tự nhà nước liên bang cũng có thể theo Cộng hòa đại nghị (Đức, Ấn Độ) hoặc Quân chủ lập hiến (Canada, Australia). "
                    "(2) Gọi tên hình thức chính thể (quân chủ lập hiến, cộng hòa quý tộc...) là một 'kiểu nhà nước': chính thể thuộc yếu tố tổ chức quyền lực, không phải kiểu nhà nước. "
                    "(3) Đồng nhất biến đổi chính thể với biến đổi kiểu nhà nước: Pháp năm 1792 chuyển từ quân chủ lập hiến sang cộng hòa nhưng giai cấp thống trị vẫn là tư sản nên vẫn thuộc Kiểu nhà nước Tư sản; chỉ khi gắn với cách mạng xã hội thay đổi bản chất giai cấp (Anh 1688, Nga tháng 10/1917, Việt Nam 1945) mới thay đổi kiểu nhà nước."
                ),
            },
            "TH_CH01_SEC06_STATE_TYPES": {
                "keywords": (
                    "kiểu nhà nước, hình thái kinh tế xã hội, 4 kiểu nhà nước, chủ nô, phong kiến, tư sản, xã hội chủ nghĩa, "
                    "phát triển nhảy vọt, đổi kiểu nhà nước, quân chủ sang cộng hòa, cách mạng xã hội, Pháp 1792, Anh 1688"
                ),
                "content": (
                    "Kiểu Nhà nước là tổng thể các đặc trưng cơ bản của nhà nước thể hiện bản chất giai cấp, giá trị xã hội và những điều kiện tồn tại, phát triển của nhà nước trong một hình thái kinh tế - xã hội nhất định.\n"
                    "Lịch sử nhân loại gắn liền với sự phân chia giai cấp đối kháng đã từng tồn tại 4 kiểu nhà nước cơ bản:\n"
                    "1. Kiểu Nhà nước Chủ nô: Kiểu nhà nước đầu tiên trong lịch sử, là công cụ chuyên chính của giai cấp chủ nô nhằm duy trì sự áp bức đối với giai cấp nô lệ.\n"
                    "2. Kiểu Nhà nước Phong kiến: Công cụ thống trị của giai cấp địa chủ phong kiến đối với nông dân và nông nô.\n"
                    "3. Kiểu Nhà nước Tư sản: Công cụ thống trị của giai cấp tư sản đối với giai cấp vô sản và nhân dân lao động (có thể tồn tại dưới nhiều chính thể như Cộng hòa tổng thống Hoa Kỳ hoặc Quân chủ lập hiến Anh, Nhật Bản).\n"
                    "4. Kiểu Nhà nước Xã hội chủ nghĩa: Kiểu nhà nước kiểu mới (nhà nước nửa nhà nước), mang bản chất của giai cấp công nhân và nhân dân lao động, hướng tới việc thủ tiêu áp bức giai cấp và tiến tới xã hội không còn nhà nước.\n"
                    "Quy luật phát triển và điều kiện đổi kiểu nhà nước: Sự thay thế các kiểu nhà nước diễn ra theo quy luật phát triển khách quan từ thấp đến cao thông qua các cuộc cách mạng xã hội làm thay đổi giai cấp thống trị và cơ sở kinh tế - xã hội. "
                    "Tuy nhiên, sự phát triển không nhất thiết tuần tự qua đủ 4 kiểu ở mọi quốc gia mà có thể nhảy vọt (Việt Nam từ phong kiến tiến thẳng lên XHCN bỏ qua kiểu tư sản; Hoa Kỳ từ thuộc địa lên nhà nước tư sản không qua kiểu phong kiến). "
                    "Đồng thời, việc đổi hình thức chính thể (từ quân chủ sang cộng hòa) KHÔNG tự động đồng nghĩa với đổi kiểu nhà nước nếu giai cấp thống trị và hình thái kinh tế - xã hội không thay đổi."
                ),
                "key_takeaways": (
                    "- Có 4 kiểu nhà nước lịch sử: Chủ nô -> Phong kiến -> Tư sản -> Xã hội chủ nghĩa.\n"
                    "- Tiêu chí phân định Kiểu nhà nước là bản chất giai cấp và hình thái kinh tế - xã hội, KHÔNG phải tên gọi chính thể (quân chủ hay cộng hòa).\n"
                    "- Đổi chính thể quân chủ -> cộng hòa CHỈ làm đổi kiểu nhà nước khi cuộc chuyển đổi gắn với cách mạng xã hội thay đổi giai cấp cầm quyền (như Nga 1917, Việt Nam 1945); nếu giữ nguyên giai cấp cầm quyền (Pháp 1792: quân chủ lập hiến tư sản -> Đệ nhất Cộng hòa tư sản) thì KHÔNG đổi kiểu nhà nước.\n"
                    "- Sự phát triển kiểu nhà nước có thể nhảy vọt bỏ qua một kiểu nhà nước tùy điều kiện lịch sử cụ thể."
                ),
                "common_misconceptions": (
                    "Điểm dễ nhầm lẫn: (1) Cho rằng mọi quốc gia phải tuần tự trải qua đủ cả 4 kiểu nhà nước: lịch sử ghi nhận sự phát triển nhảy vọt tùy điều kiện kinh tế - xã hội và cách mạng (Việt Nam tiến thẳng lên XHCN; Hoa Kỳ hình thành nhà nước tư sản không qua giai đoạn phong kiến). "
                    "(2) Đồng nhất sự thay đổi giữa quân chủ và cộng hòa với sự thay đổi kiểu nhà nước: chuyển đổi chính thể chỉ làm đổi kiểu nhà nước nếu đi kèm cuộc cách mạng thay đổi bản chất giai cấp nắm quyền và hình thái kinh tế - xã hội. Pháp năm 1792 đổi sang cộng hòa nhưng vẫn do giai cấp tư sản cầm quyền nên không đổi kiểu nhà nước; ngược lại Cách mạng Tư sản Anh năm 1688 giữ hình thức quân chủ (quân chủ lập hiến) nhưng đã đổi Kiểu nhà nước từ Phong kiến sang Tư sản."
                ),
            },
        }
        for tid, fields in enriched_theory_updates.items():
            existing = cursor.execute("SELECT id FROM textbook_theory WHERE id = ?", (tid,)).fetchone()
            if existing:
                wc = len(fields["content"].split())
                cursor.execute(
                    "UPDATE textbook_theory SET keywords=?, content=?, key_takeaways=?, common_misconceptions=?, word_count=? WHERE id=?",
                    (fields["keywords"], fields["content"], fields["key_takeaways"], fields["common_misconceptions"], wc, tid),
                )

        # Re-sync ALL textbook_theory rows into law_corpus_fts in deterministic order
        cursor.execute("DELETE FROM law_corpus_fts WHERE law_code = 'GIAO_TRINH_PLDC' OR doc_id LIKE 'TH_%'")
        cursor.execute(
            "SELECT id, section_title, keywords, content, key_takeaways, common_misconceptions FROM textbook_theory ORDER BY id ASC"
        )
        for tid, sec_title, kw_s, cont_s, take_s, misc_s in cursor.fetchall():
            combined_theory = (
                f"{cont_s or ''}\n"
                f"Từ khóa tra cứu: {kw_s or ''}\n"
                f"Ghi nhớ: {take_s or ''}\n"
                f"Bẫy đề thi và nhận định sai lầm: {misc_s or ''}"
            )
            cursor.execute(
                "INSERT INTO law_corpus_fts (doc_id, doc_type, law_code, article_number, title, content) VALUES (?, ?, ?, ?, ?, ?)",
                (str(tid), "THEORY", "GIAO_TRINH_PLDC", 0, f"Giáo trình PLDC: {sec_title or ''}", combined_theory),
            )
    except sqlite3.OperationalError:
        pass

    # Sync textbook_chunks into unified law_corpus_fts so HybridRetriever sparse FTS5 scores all 256 docs
    try:
        cursor.execute("DELETE FROM law_corpus_fts WHERE law_code = 'GIAO_TRINH_CHUNK' OR doc_id LIKE 'CHUNK_%'")
        cursor.execute(
            "SELECT id, chapter_title, section_title, keywords, summary, barem_content, legal_basis FROM textbook_chunks ORDER BY id ASC"
        )
        for row in cursor.fetchall():
            cid, ch_title, sec_title, kw_s, sum_s, barem_s, lb_s = row
            combined_content = (
                f"Barem Giáo trình: {ch_title} - {sec_title}\n"
                f"Tóm tắt: {sum_s or ''}\n"
                f"Nội dung chuẩn barem: {barem_s or ''}\n"
                f"Từ khóa: {kw_s or ''}\n"
                f"Căn cứ: {lb_s or ''}"
            )
            cursor.execute(
                "INSERT INTO law_corpus_fts (doc_id, doc_type, law_code, article_number, title, content) VALUES (?, ?, ?, ?, ?, ?)",
                (f"CHUNK_{cid}", "TEXTBOOK_CHUNK", "GIAO_TRINH_CHUNK", 0, f"Barem Giáo trình: {sec_title}", combined_content),
            )
    except sqlite3.OperationalError:
        pass

    conn.commit()

    cursor.execute("SELECT count(*) FROM textbook_principles")
    principles_count = cursor.fetchone()[0]
    cursor.execute("SELECT count(*) FROM textbook_chunks")
    chunks_count = cursor.fetchone()[0]
    cursor.execute("SELECT count(*) FROM textbook_chunks_fts")
    fts_count = cursor.fetchone()[0]
    try:
        cursor.execute("SELECT count(*) FROM law_corpus_fts")
        law_corpus_fts_count = cursor.fetchone()[0]
    except sqlite3.OperationalError:
        law_corpus_fts_count = 0

    conn.close()

    if Path(db_path).resolve() == DB_PATH.resolve() and REPLICA_DB_PATH.parent.exists():
        shutil.copy2(str(DB_PATH), str(REPLICA_DB_PATH))

    return {
        "textbook_principles_count": principles_count,
        "textbook_chunks_count": chunks_count,
        "textbook_chunks_fts_count": fts_count,
        "law_corpus_fts_count": law_corpus_fts_count,
    }


if __name__ == "__main__":
    result = seed_textbook_hub()
    print("Seed result:", result)
