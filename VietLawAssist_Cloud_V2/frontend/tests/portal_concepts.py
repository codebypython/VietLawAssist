"""Portal/Chromium smoke test for supported DUT civil concepts. Does not grade Qwen."""

import argparse
import secrets
import shutil
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile
from io import BytesIO
from pypdf import PdfReader
from portal_e2e import (
    FRONT,
    Backing,
    client,
    expect,
    launch,
    local_server,
    prepare,
    sync_playwright,
    check_width,
)

CASES = [
    (
        "Theo Điều 116 BLDS 2015, giao dịch dân sự là gì?",
        [116],
        "hành vi pháp lý đơn phương",
        False,
    ),
    ("Tài sản là gì theo khoản 1 Điều 105 BLDS 2015?", [105], "giấy tờ có giá", False),
    ("Chiếm hữu ngay tình là gì?", [180], "có căn cứ để tin", False),
    ("Thời hiệu là gì?", [149], "thời hạn do luật quy định", False),
    ("Cầm cố và thế chấp khác nhau như thế nào?", [309, 317], "Tiêu chí", True),
    (
        "So sánh hợp đồng vay tài sản và hợp đồng mượn tài sản.",
        [463, 494],
        "Tiêu chí",
        True,
    ),
    ("Phân biệt bảo lãnh và đặt cọc theo ba tiêu chí.", [335, 328], "Tiêu chí", True),
]


def exercise(browser, root):
    admin = ("AdminDemo", secrets.token_urlsafe(20))
    student = ("LearnerQA", secrets.token_urlsafe(20))
    store = Backing()
    calls = []

    async def offline(_):
        calls.append(True)
        raise ConnectionError("No generation in this test")
        yield ""

    with local_server(root, store, admin, generate=offline) as site:
        p = client(browser, site, student, register=True)
        expect(p.locator(".overview")).to_be_visible()
        for i, (q, articles, fragment, table) in enumerate(CASES):
            p.goto(site + "/solve")
            p.locator(".composer textarea").fill(q)
            if not table and i % 2:
                p.get_by_label("Dạng bài", exact=True).select_option("GENERAL_THEORY")
            with p.expect_response("**/api/v1/chat") as response:
                p.locator(".send").click()
            res = response.value
            assert res.status == 200 and res.body().rstrip().endswith(b"data: [DONE]")
            body = p.locator(".answer-body .legal")
            expect(body).to_be_visible(timeout=4500)
            print("CASE", i + 1, "worker", len(calls), "text", body.inner_text()[:216])
            assert not calls
            expect(body).to_contain_text(fragment)
            p.wait_for_url("**/solve?review=*")
            if table:
                expect(body.locator("table")).to_have_count(1)
                assert body.locator("table th").count() >= 3
            expect(p.locator(".scope-line")).to_contain_text("Nguồn đã đối chiếu")
            answer = body.inner_text()
            assert "**" not in answer and "\ufffd" not in answer
            links = body.locator("a[href^='#cite-']")
            found = set()
            for j in range(links.count()):
                link = links.nth(j)
                link.click()
                dlg = p.get_by_role("dialog")
                expect(dlg).to_contain_text("Bản lưu cùng lời giải")
                expect(dlg).to_contain_text("Đã đối chiếu văn bản chính thức")
                expect(dlg).to_contain_text("Dân sự")
                title = dlg.get_by_role("heading").first.inner_text()
                for n in articles:
                    if f"Điều {n} ·" in title:
                        found.add(n)
                        if n == 105:
                            expect(dlg.locator("mark").first).to_contain_text(
                                "giấy tờ có giá"
                            )
                p.keyboard.press("Escape")
                if set(articles) == found:
                    break
            assert found == set(articles), (i, found, answer[:400])
            p.reload()
            expect(body).to_be_visible()
            assert body.inner_text() == answer
            p.set_viewport_size({"width": 390, "height": 844})
            check_width(p)
            if i == len(CASES) - 1:
                with p.expect_download() as download:
                    p.get_by_role("button", name="Tải Word").click()
                with ZipFile(download.value.path()) as word:
                    xml = word.read("word/document.xml").decode("utf-8")
                assert "<w:tbl>" in xml
                p.evaluate("window.print=()=>window.sentToPrinter=true")
                p.get_by_role("button", name="In hoặc lưu PDF").click()
                p.wait_for_function("window.sentToPrinter")
                pdf = PdfReader(BytesIO(p.pdf(prefer_css_page_size=True)))
                text = " ".join(" ".join(pg.extract_text() for pg in pdf.pages).split())
                for value in [xml, text]:
                    assert all(f"Điều {n}" in value for n in articles)
                    assert (
                        "**" not in value
                        and "Tiêu chí" in value
                        and "Điểm chung" in value
                    )
                print("PASS Word and PDF comparison, sources and criteria")
            p.set_viewport_size({"width": 1366, "height": 768})
            print("PASS", i + 1, articles, "links, reload and mobile")
        p.context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", required=True, type=Path)
    parser.add_argument("--corpus", required=True, type=Path)
    args = parser.parse_args()
    engine = args.engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    with (
        tempfile.TemporaryDirectory(dir=FRONT / "tests") as folder,
        sync_playwright() as pw,
    ):
        root = Path(folder)
        prepare(root, engine)
        shutil.copyfile(args.corpus.resolve(strict=True), root / "civil.db")
        browser = launch(pw)
        try:
            exercise(browser, root)
        finally:
            browser.close()
