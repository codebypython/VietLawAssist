"""Open an explicit location during a pending generation against a disposable HTTPS portal."""

import argparse
import asyncio
from pathlib import Path
import secrets
import shutil
import sys
import tempfile
import threading
from urllib.parse import urlsplit, parse_qs

import uvicorn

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


def run(browser, root, *, handout=False):
    # Avoid Proactor's TLS shutdown errors in this disposable Windows server.
    loop = (
        "asyncio:SelectorEventLoop"
        if sys.platform == "win32" and hasattr(uvicorn.Config, "get_loop_factory")
        else "auto"
    )
    release = threading.Event()
    started = threading.Event()

    async def hold(_):
        started.set()
        for _ in range(900):
            if release.is_set():
                break
            await asyncio.sleep(0.1)
        yield "Phản hồi thử, không dùng làm căn cứ."

    with local_server(
        root,
        Backing(),
        ("AdminTest", secrets.token_urlsafe(20)),
        generate=hold,
        loop=loop,
    ) as site:
        p = client(
            browser, site, ("StudentQA", secrets.token_urlsafe(20)), register=True
        )
        try:
            expect(p.locator(".overview")).to_be_visible()
            p.goto(site + "/solve")
            reqs = []
            p.on("request", lambda r: reqs.append((r.method, urlsplit(r.url))))
            p.locator(".composer textarea").fill(
                "Phân tích giả định, quy định và chế tài của khoản 1 Điều 466 BLDS 2015 trong tình huống của Thanh."
            )
            p.locator(".send").click()
            expect(p.locator(".waiting")).to_be_visible()
            assert started.wait(7), "expected a slow generation"
            assert not [u for _, u in reqs if u.path.endswith("/lookup")]
            p.locator(".waiting").get_by_role(
                "button", name="Khoản 1 Điều 466 BLDS 2015"
            ).click(timeout=3500)
            d = p.get_by_role("dialog")
            expect(d).to_contain_text("Điều 466")
            expect(d.locator("mark").first).to_contain_text("1.")
            expect(d).to_contain_text("Văn bản đang có trong kho")
            assert not release.is_set()
            assert not any("Thanh" in u.query for _, u in reqs)
            assert [
                parse_qs(u.query) for _, u in reqs if u.path.endswith("/lookup")
            ] == [{"article_number": ["466"], "law_code": ["BLDS2015"]}]
            p.keyboard.press("Escape")
            expect(p.locator(".waiting")).to_be_visible()
            p.get_by_role("button", name="Tra cứu luật", exact=True).first.click()
            field = p.get_by_label("Tìm điều luật")

            def search(text):
                field.fill(text)
                field.press("Enter")

            search("Điểm a khoản 1 Điều 651 BLDS 2015")
            row = p.locator(".library .source-row")
            expect(row).to_have_count(1)
            row.first.click()
            expect(d.locator("mark").first).to_contain_text("a)")
            p.keyboard.press("Escape")
            search("Điều 9")
            expect(row).to_have_count(2)
            expect(p.locator(".library")).to_contain_text("Bộ luật Hình sự")
            expect(p.locator(".library")).to_contain_text("Bộ luật Dân sự")
            p.get_by_label("Bộ luật", exact=True).select_option("BLHS2015")
            expect(row).to_have_count(1)
            search("Khoản 1 Điều 466 BLDS")
            expect(p.locator(".library")).to_contain_text("khác với bộ luật")
            expect(row).to_have_count(0)
            p.get_by_label("Bộ luật", exact=True).select_option("")
            expect(row).to_have_count(1)
            search("Điều 2500 BLDS")
            expect(p.locator(".library")).to_contain_text("Chưa tìm thấy")
            search("Khoản 88 Điều 466 BLDS")
            expect(row).to_have_count(1)
            row.click()
            expect(d).to_contain_text("Chưa định vị được")
            expect(d.locator("mark")).to_have_count(0)
            p.keyboard.press("Escape")
            p.get_by_role("button", name="Giải đề", exact=True).first.click()
            expect(p.locator(".waiting")).to_be_visible()
            p.set_viewport_size({"width": 390, "height": 844})
            check_width(p)
            p.locator(".waiting button").first.click()
            expect(d).to_contain_text("Điều 466")
            p.keyboard.press("Escape")
            if handout:
                btn = p.get_by_role("button", name="Tải 8 bài tự học")
                sheet = (FRONT / "src/VietLaw-8-bai.html").read_text(encoding="utf-8")
                expect(btn).to_be_visible(timeout=37000)
                expect(p.locator(".waiting")).to_contain_text("30 giây")
                with p.expect_download() as current:
                    btn.click()
                assert current.value.path().read_text(encoding="utf-8") == sheet
                expect(p.locator(".waiting")).to_be_visible()
            p.locator(".stop").click()
            expect(p.locator(".turn")).to_contain_text("Đã ngắt")
            release.set()
            if handout:
                with p.expect_download() as stopped:
                    btn.click()
                assert stopped.value.path().read_text(encoding="utf-8") == sheet
                print("PASS identical handouts while pending at 30 s and after stop")
            p.locator(".query-sources button").first.click()
            expect(d.locator("mark").first).to_contain_text("1.")
            assert (
                len(
                    [
                        u
                        for method, u in reqs
                        if u.path == "/api/v1/chat" and method == "POST"
                    ]
                )
                == 1
            )
            print(
                "PASS real HTTPS lookups complete while chat is pending, same-number ambiguity, exact point, mismatch, mobile and after stop"
            )
        finally:
            release.set()
            p.context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", required=True, type=Path)
    parser.add_argument("--corpus", required=True, type=Path)
    parser.add_argument(
        "--handout",
        action="store_true",
        help="Exercise the offline sheet at 30 seconds and after stop",
    )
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
            run(browser, root, handout=args.handout)
        finally:
            browser.close()
