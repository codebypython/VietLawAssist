"""Student reader metadata only. The browser searches the bundled study notes."""
from starlette.responses import JSONResponse

SOURCE = "textbook_2023"
LEARNING_SHA = "f53711c5a8010fef3656ca2e8c5b3d376dc1e7b893dfb7bf68c61e6e224ffd8a"
PDF_SHA = "021d8ee053e1ddbbd077003b5ee0f1f6abb8880d5a6f984b4f1a948a2ab2c5ff"
TITLES = (
    "NHỮNG VẤN ĐỀ LÝ LUẬN CƠ BẢN VỀ NHÀ NƯỚC VÀ NHÀ NƯỚC CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM",
    "NHỮNG VẤN ĐỀ CƠ BẢN VỀ PHÁP LUẬT",
    "MỘT SỐ VẤN ĐỀ CƠ BẢN VỀ LUẬT HÌNH SỰ",
    "MỘT SỐ VẤN ĐỀ CƠ BẢN VỀ LUẬT DÂN SỰ",
    "MỘT SỐ VẤN ĐỀ CƠ BẢN VỀ LUẬT LAO ĐỘNG",
    "LUẬT HÔN NHÂN VÀ GIA ĐÌNH",
    "PHÁP LUẬT PHÒNG, CHỐNG THAM NHŨNG",
)
INFO = dict(mode="catalog", source_id=SOURCE, source_sha256=PDF_SHA,
            corpus_sha256=LEARNING_SHA, pages=298, chapters=len(TITLES),
            chunks=0, pending=0, rag_enabled=False, study_sections=185,
            edition=dict(title="Giáo trình Pháp luật đại cương", year=2023,
                         authors="Nguyễn Thị Tuyết Mai, Nguyễn Minh Thu, Võ Thị Mỹ Hương, Nguyễn Thị Tuyết Nga",
                         publisher="Nhà xuất bản Đại học Quốc gia Thành phố Hồ Chí Minh"))


def reader_response(path, source):
    if source != SOURCE:
        return None
    if path == "/api/v1/curriculum/chapters":
        return JSONResponse(dict(
            total_chapters=len(TITLES), total_barem_sections=0, textbook298=INFO,
            chapters=[dict(chapter_number=i, chapter_title=title, theory_units=[], barem_sections=[])
                      for i, title in enumerate(TITLES, 1)]))
    if path == "/api/v1/curriculum/search":
        return JSONResponse(dict(total=0, results=[], textbook298=INFO))
    return None
