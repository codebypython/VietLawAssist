"""Exercise a production Markdown bundle and actual PDF/DOCX files in Chromium."""
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from xml.etree import ElementTree
from zipfile import ZipFile
import subprocess

from playwright.sync_api import expect, sync_playwright
from pypdf import PdfReader
from browser_support import launch


FRONT = Path(__file__).resolve().parents[1]
WML = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
OMML = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
BUILD_FIXTURE = """
import {build} from "vite";
await build({
  logLevel: "error",
  build: {
    outDir: process.argv[1],
    emptyOutDir: true,
    rollupOptions: {input: process.argv[2]}
  }
});
"""


class FixtureStaticFiles(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


@contextmanager
def app(input_file="tests/answer-document.html"):
    with TemporaryDirectory(prefix="vietlaw-answer-test-") as output:
        subprocess.run(
            ["node", "--input-type=module", "-e", BUILD_FIXTURE, output, input_file],
            cwd=FRONT, check=True, timeout=90,
        )
        handler = partial(FixtureStaticFiles, directory=output)
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                yield f"http://127.0.0.1:{server.server_port}"
            finally:
                server.shutdown()
                thread.join(3)


def run(browser, origin):
    context = browser.new_context(
        viewport={"width": 390, "height": 844},
        permissions=["clipboard-read", "clipboard-write"],
    )
    page = context.new_page()
    alerts = []
    errors = []
    leaked = []
    page.on("dialog", lambda dialog: (alerts.append(dialog.message), dialog.dismiss()))
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("request", lambda request: leaked.append(request.url) if "/test-image" in request.url else None)
    page.goto(origin + "/tests/answer-document.html", wait_until="domcontentloaded")
    expect(page.get_by_role("heading", name="Phân tích thừa kế")).to_be_visible()
    expect(page.locator(".legal ol ul li")).to_contain_text("phần hưởng")
    expect(page.locator(".legal del")).to_contain_text("bỏ nội dung cũ")
    expect(page.locator(".legal table").first.locator("th")).to_have_count(5)
    expect(page.locator(".legal ol li table th")).to_have_count(2)
    expect(page.locator(".legal td").nth(1)).to_have_text("A | B")
    expect(page.locator(".legal math")).to_have_count(2)
    expect(page.get_by_text("> 16 tuổi", exact=True)).to_be_visible()
    expect(page.locator(".legal blockquote")).to_have_count(1)
    expect(page.locator(".legal img, .legal script")).to_have_count(0)
    expect(page.locator(".legal a[href='/test-image']")).to_have_count(0)
    expect(page.locator(".legal")).not_to_contain_text('alert("test")')
    assert not alerts and not leaked, (alerts, leaked)
    assert page.evaluate("document.body.scrollWidth <= innerWidth")
    page.get_by_role("link", name="1", exact=True).click()
    expect(page.get_by_role("heading", name="Căn cứ Điều 651")).to_be_focused()

    page.get_by_role("button", name="Sao chép văn bản").click()
    expect(page.get_by_text("Đã sao chép văn bản.")).to_be_visible()
    plain = page.evaluate("navigator.clipboard.readText()")
    assert "Nguyễn Thị Ánh\tA | B\t651\t½\t270.000.000 đồng" in plain, plain
    assert "Câu trả lời có thể chưa chính xác" in plain
    assert "https://vbpl.vn" in plain and "Không xuất" not in plain and "**" not in plain
    page.get_by_role("button", name="Sao chép có định dạng").click()
    expect(page.get_by_text("Đã sao chép có định dạng.")).to_be_visible()
    output_html = page.evaluate("""async () => {
        const [item] = await navigator.clipboard.read();
        return (await item.getType("text/html")).text();
    }""")
    assert "<table" in output_html and "<strong" in output_html
    assert "Không xuất" not in output_html and "https://vbpl.vn" in output_html

    with page.expect_download(timeout=10000) as event:
        page.get_by_role("button", name="Tải Word").click()
    download = event.value
    assert download.suggested_filename.endswith(".docx")
    with ZipFile(download.path()) as package:
        assert package.testzip() is None
        xml = ElementTree.fromstring(package.read("word/document.xml"))
        text = "".join(node.text or "" for node in xml.iter(WML + "t"))
        assert "Nguyễn Thị Ánh" in text and "Câu trả lời có thể chưa chính xác" in text
        assert "Không xuất" not in text
        row = xml.find(".//" + WML + "tr")
        assert row is not None and len(row.findall(WML + "tc")) == 5
        tables = list(xml.iter(WML + "tbl"))
        assert len(tables) == 2, "Word flattened a list item's only table"
        cells = list(list(tables[1].iter(WML + "tr"))[1].iter(WML + "tc"))
        assert ["".join(t.text or "" for t in cell.iter(WML + "t")) for cell in cells] == [
            "Lê An", "135.000.000 đồng",
        ]
        assert text.count("Lê An") == 1
        assert xml.find(".//" + OMML + "f") is not None
        assert xml.find(".//" + WML + "numPr") is not None
        bookmarks = {node.get(WML + "name") for node in xml.iter(WML + "bookmarkStart")}
        internal_hrefs = {node.get(WML + "anchor") for node in xml.iter(WML + "hyperlink")} - {None}
        assert len(internal_hrefs) == 2 and internal_hrefs <= bookmarks
        assert b"https://vbpl.vn" in package.read("word/_rels/document.xml.rels")

    page.evaluate("window.print = () => { window.__printed = true; }")
    page.evaluate("document.documentElement.dataset.theme = 'dark'")
    page.get_by_role("button", name="In hoặc lưu PDF").click()
    page.wait_for_function("window.__printed")
    expect(page.locator(".answer-print-sheet table")).to_have_count(2)
    expect(page.locator(".answer-print-sheet [data-export-anchor]")).to_have_attribute("id", "print-can-cu-1-lan-2")
    result = PdfReader(BytesIO(page.pdf(prefer_css_page_size=True, print_background=True)))
    text = " ".join(" ".join(p.extract_text().split()) for p in result.pages)
    assert "Lời giải thừa kế" in text and "Câu trả lời có thể chưa chính xác" in text, text
    assert "Nguyễn Thị Ánh" in text and "270.000.000 đồng" in text, text
    assert "Lê An" in text and "135.000.000 đồng" in text, text
    assert "Không xuất" not in text and "Sao chép có định dạng" not in text, text
    assert any("vbpl.vn" in str(ref.get_object().get("/A", {}))
               for page in result.pages for ref in page.get("/Annots", []))
    page.evaluate('window.dispatchEvent(new Event("afterprint"))')
    expect(page.locator(".answer-print-sheet")).to_have_count(0)
    assert not errors, errors
    context.close()


if __name__ == "__main__":
    with app() as origin, sync_playwright() as playwright:
        browser = launch(playwright)
        try:
            run(browser, origin)
            print("PASS Markdown, clipboard, DOCX and PDF", flush=True)
        finally:
            browser.close()
