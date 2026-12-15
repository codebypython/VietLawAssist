"""Browser regression for multipart metadata on a built frontend with a local fixture."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread
import time
from urllib.parse import urlsplit
from xml.etree import ElementTree
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright
from pypdf import PdfReader

from browser_support import launch
from mock_api import BY_ID, FixtureHandler

BUILD = Path(__file__).resolve().parents[1] / "dist"
FIRST = "Câu 1. 🧮 Tính phần di sản còn lại. " + "Dữ kiện kiểm thử theo dòng trong đề. " * 140
SECOND = "Câu 2. Xem xét quan hệ pháp luật theo tình huống."
QUERY = FIRST.rstrip() + "\n\n" + SECOND
SINGLE = "Giao dịch dân sự là gì?"
SOURCE = "BLDS2015_651"
AS_OF = "2025-06-20"
ANSWER = """## Câu 1

Bảng phân bổ minh họa theo Điều 651 BLDS 2015.

| Người hưởng | Giá trị |
| --- | --- |
| A | 30.000.000 đồng |

## Câu 2

Cần bổ sung dữ kiện về chủ thể.
"""


class Handler(FixtureHandler, SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(BUILD), **kwargs)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/v1/me":
            self.json_response({"username": "NguoiThu", "role": "student", "retention_days": 7})
        elif path == "/api/v1/conversations":
            self.json_response({"items": [self.server.record] if self.server.record else []})
        elif path == "/api/v1/conversations/1":
            self.json_response(self.server.record)
        elif path == "/health":
            self.json_response({
                "service": "VietLaw test", "status": "healthy", "features": {"account_history": True},
            })
        elif path in {"/", "/solve", "/dashboard"}:
            raw = (BUILD / "index.html").read_text(encoding="utf-8").replace(
                '<div id="root">', '<div id="account-strip"></div><div id="root">', 1,
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        elif path.startswith(("/api/", "/health")):
            super().do_GET()
        else:
            SimpleHTTPRequestHandler.do_GET(self)

    def chat(self, body):
        query = body["query"]
        if query not in {QUERY, SINGLE}:
            return self.fail(422, "Đề không khớp nội dung đã dán.")
        self.server.posts.append(query)
        multipart = query == QUERY
        hits = [
            {**BY_ID[SOURCE], "as_of": "2026-12-15", "content": "Phiên bản khác ngày dùng trong bài."},
            {**BY_ID[SOURCE], "as_of": AS_OF, "content": "Nội dung tại ngày áp dụng cho Câu 1."},
        ] if multipart else []
        sid = "sess_exam_ui" if multipart else "sess_legacy_ui"
        request_id = body.get("request_id")
        provenance = {
            "session_id": sid, "request_id": request_id, "answer_source": "llm", "statutory_hits": hits,
        }
        if multipart:
            provenance["exam"] = {"version": 1, "complete": False, "parts": [
                {
                    "label": "Câu 1", "mode": "CIVIL_INHERIT", "status": "answer", "source": "symbolic",
                    "start": 0, "end": len(FIRST.rstrip()), "source_ids": [SOURCE], "as_of": AS_OF,
                    "depends_on": [],
                },
                {
                    "label": "Câu 2", "mode": "QHPL_STRUCTURE", "status": "clarification", "source": "clarification",
                    "start": QUERY.index(SECOND), "end": len(QUERY), "source_ids": [], "depends_on": ["Câu 1"],
                },
            ]}
        answer = ANSWER if multipart else "Giao dịch dân sự là hành vi pháp lý."
        telemetry = {
            "outcome": "answer", "answer_source": "llm", "turn_id": 8, "request_id": request_id,
        }
        if multipart:
            self.server.record = {
                "id": 1, "session_id": sid, "title": "Đề hai câu", "last_turn_id": 8,
                "updated_at": datetime.now(timezone.utc).isoformat(), "expires_at": "2099-01-01T00:00:00+00:00",
                "turns": [{"query": query, "answer": answer, "request_id": request_id,
                           "telemetry": telemetry, "provenance": provenance}],
            }
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def send(frame):
            self.wfile.write(("data: " + json.dumps(frame, ensure_ascii=False) + "\n\n").encode())
            self.wfile.flush()

        send({"type": "progress", "data": {"stage": "exam", "message": "Đang giải Câu 1/2", "elapsed_ms": 4}})
        if multipart:
            time.sleep(0.8)
        send({"type": "provenance", "data": {"session_id": sid}})
        send({"type": "answer", "content": answer})
        send({"type": "telemetry", "data": {**telemetry, "final_provenance": provenance}})
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


@contextmanager
def serve():
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.model_ready = True
        server.posts = []
        server.record = None
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server, "http://127.0.0.1:" + str(server.server_port)
        finally:
            server.shutdown()
            thread.join(5)


def assert_export(page, destination):
    word_button = page.get_by_role("button", name="Tải Word")
    expect(word_button).to_be_enabled()
    with page.expect_download() as download:
        word_button.click()
    word = destination / "exam.docx"
    download.value.save_as(word)
    with ZipFile(word) as archive:
        assert archive.testzip() is None
        doc = ElementTree.fromstring(archive.read("word/document.xml"))
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    word_text = " ".join(item.text for item in doc.findall(".//w:t", ns) if item.text)
    assert doc.find(".//w:tbl", ns) is not None

    page.get_by_role("button", name="In hoặc lưu PDF").click()
    page.wait_for_function("window.examPrinted === true")
    pdf = destination / "exam.pdf"
    page.pdf(path=pdf, prefer_css_page_size=True, print_background=True)
    pdf_text = " ".join(p.extract_text() for p in PdfReader(pdf).pages)
    for output in (word_text, pdf_text):
        assert output.index("Câu 1") < output.index("Câu 2")
        assert "30.000.000 đồng" in output
        assert "Mục lục lời giải" not in output


def assert_outline(page, mobile=False):
    outline = page.get_by_role("navigation", name="Mục lục lời giải")
    expect(outline).to_be_visible()
    expect(page.get_by_text("Đã trả lời 1/2 câu, ý.", exact=True)).to_be_visible()
    expect(outline.get_by_text("Cần thêm dữ kiện", exact=True)).to_be_visible()
    first = outline.locator(".exam-parts > li").nth(0)
    expect(first.get_by_text("Đối chiếu ngày", exact=False)).not_to_be_visible()
    first.get_by_text("Chi tiết", exact=False).click()
    expect(first.get_by_text("20/06/2025", exact=False)).to_be_visible()
    expect(first.get_by_text("Câu 1. 🧮", exact=False)).to_be_visible()
    first.get_by_role("button", name="Điều 651", exact=False).click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_text("Nội dung tại ngày áp dụng cho Câu 1.", exact=True)).to_be_visible()
    expect(dialog.get_by_text("Phiên bản khác ngày dùng trong bài.", exact=True)).to_have_count(0)
    page.keyboard.press("Escape")
    inline = page.locator(".answer-body a[href^='#cite-']").first
    expect(inline).to_be_visible()
    inline.click()
    expect(dialog.get_by_text("Nội dung tại ngày áp dụng cho Câu 1.", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    heading = page.locator(".answer-body").get_by_role("heading", name="Câu 2", exact=True)
    outline.get_by_role("button", name="Câu 2", exact=True).focus()
    page.keyboard.press("Enter")
    expect(heading).to_be_focused()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if mobile:
        assert not page.evaluate("""() => [...document.querySelectorAll('.turn,.exam-outline,.exam-part-detail')]
            .filter(e=>e.clientWidth && e.scrollWidth>e.clientWidth+1)
            .map(e=>[e.className,e.scrollWidth,e.clientWidth])""")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)

    with serve() as (server, origin), sync_playwright() as driver, launch(driver) as browser:
        desktop = browser.new_context(viewport={"width": 1366, "height": 768})
        desktop.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
        page = desktop.new_page()
        page.add_init_script("""window.print = () => { window.examPrinted = true; };
            document.addEventListener("DOMContentLoaded", () => {
                const observer = new MutationObserver(() => {
                    if (document.querySelector(".waiting [role=status]")?.textContent.includes("Đang giải Câu 1/2"))
                        window.examProgressSeen = true;
                });
                observer.observe(document.body, { subtree: true, childList: true, characterData: true });
            });
        """)
        page.goto(origin + "/solve")
        page.get_by_role("textbox", name="Đề bài hoặc câu hỏi").fill(QUERY)
        page.locator(".composer .send").click()
        assert_outline(page)
        assert page.evaluate("window.examProgressSeen === true")
        assert server.posts == [QUERY]
        assert_export(page, args.out)
        page.get_by_role("navigation", name="Mục lục lời giải").scroll_into_view_if_needed()
        page.screenshot(path=args.out / "desktop.png")
        desktop.close()

        mobile = browser.new_context(viewport={"width": 390, "height": 844}, color_scheme="dark")
        mobile.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
        page = mobile.new_page()
        page.goto(origin + "/solve?review=1")
        assert_outline(page, mobile=True)
        assert server.posts == [QUERY]
        page.get_by_role("navigation", name="Mục lục lời giải").scroll_into_view_if_needed()
        page.screenshot(path=args.out / "mobile-saved.png")
        mobile.close()

        page = browser.new_page()
        page.goto(origin + "/solve")
        page.get_by_role("textbox", name="Đề bài hoặc câu hỏi").fill(SINGLE)
        page.locator(".composer .send").click()
        expect(page.locator(".answer-body")).to_contain_text("Giao dịch dân sự là hành vi pháp lý.")
        expect(page.get_by_role("navigation", name="Mục lục lời giải")).to_have_count(0)
        assert server.posts == [QUERY, SINGLE]
        print("PASS multipart SSE, Unicode and long input, dated sources, keyboard navigation, Word and PDF, saved history, mobile and legacy reply")


if __name__ == "__main__":
    main()
