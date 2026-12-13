"""Check the self-study file without a network, model, cookies or a saved account."""

from io import BytesIO
from pathlib import Path
import argparse
import secrets
import sys
import tempfile

from pypdf import PdfReader
from portal_e2e import (
    FRONT,
    Backing,
    expect,
    launch,
    local_server,
    client,
    prepare,
    sync_playwright,
)

SOURCE = FRONT.parents[1] / "docs/product-v2/VietLaw-8-bai.html"
RIGHT = (1, 2, 0, 2, 1, 0, 2, 1)


def practice(browser, path, *, mobile, dark, screenshot=None):
    ctx = browser.new_context(
        viewport={"width": 390 if mobile else 1366, "height": 844 if mobile else 768},
        color_scheme="dark" if dark else "light",
        offline=True,
    )
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on(
        "request", lambda r: errors.append(r.url) if r.url.startswith("http") else None
    )
    page.goto(path.as_uri())
    expect(page.locator("nav a")).to_have_count(8)
    assert page.locator("fieldset").count() == 8, "Expected one exercise per topic"
    expect(page.locator("#score")).to_contain_text("0/8")
    for i, right in enumerate(RIGHT):
        page.locator("nav a").nth(i).click()
        card = page.locator("article:visible")
        expect(card).to_have_id(f"bai-{i + 1}")
        expect(card.locator(".solution")).to_be_hidden()
        options = card.get_by_role("radio")
        expect(options).to_have_count(3)
        options.nth((right + 1) % 3).check()
        expect(card.locator(".feedback")).to_contain_text("Xem lại")
        expect(page.locator("#score")).to_contain_text(f"Đúng {i}/8")
        options.nth(right).focus()
        page.keyboard.press("Space")
        expect(card.locator(".feedback")).to_contain_text("Chính xác")
        expect(page.locator("#score")).to_contain_text(f"Đúng {i + 1}/8")
        if screenshot and i == 1:
            page.screenshot(path=screenshot, full_page=True)
        card.locator(".toggle").click()
        expect(card.locator(".solution")).to_be_visible()
        assert card.locator('footer a[href*="chinhphu.vn/"]').count() >= 2
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        card.locator(".toggle").click()
    page.locator("nav a").first.click()
    expect(page.locator("article:visible")).to_have_id("bai-1")
    expect(page.get_by_role("radio").nth(RIGHT[0])).to_be_checked()
    page.get_by_role("radio").first.check()
    expect(page.locator("#score")).to_contain_text("7/8")
    page.reload()
    expect(page.locator("#score")).to_contain_text("0/8")
    assert page.evaluate("localStorage.length+sessionStorage.length") == 0
    if not mobile and not dark:
        pdf = PdfReader(BytesIO(page.pdf(prefer_css_page_size=True)))
        assert len(pdf.pages) == 8
        for p in pdf.pages:
            text = p.extract_text()
            assert "Kiểm tra nhanh" not in text and "Văn bản để đối chiếu" in text
    assert not errors, errors
    ctx.close()
    print("PASS offline", mobile, dark, "8 topics, keyboard, retries, sources, reload")


def portal(browser, root):
    with local_server(root, Backing(), ("AdminQA", secrets.token_urlsafe(20))) as site:
        page = client(
            browser, site, ("StudentZZ", secrets.token_urlsafe(20)), register=True
        )
        expect(page.locator(".overview")).to_be_visible()
        button = page.get_by_role("button", name="Tải 8 bài tự học")
        expect(button).to_be_visible()
        posts = []
        page.on(
            "request",
            lambda req: posts.append(req.method) if req.method == "POST" else None,
        )
        page.context.set_offline(True)
        with page.expect_download() as dl:
            button.click()
        assert not posts
        assert dl.value.suggested_filename == SOURCE.name
        local = root / SOURCE.name
        dl.value.save_as(local)
        assert local.read_text(encoding="utf-8") == SOURCE.read_text(encoding="utf-8")
        page.context.close()
        print("PASS Portal download after disconnect, identical to public study sheet")
        practice(browser, local, mobile=True, dark=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", type=Path)
    parser.add_argument("--screenshot", type=Path)
    args = parser.parse_args()
    with sync_playwright() as driver:
        browser = launch(driver)
        try:
            for mobile in (False, True):
                for dark in (False, True):
                    practice(
                        browser,
                        SOURCE,
                        mobile=mobile,
                        dark=dark,
                        screenshot=args.screenshot if not mobile and not dark else None,
                    )
            if args.engine_root:
                engine = args.engine_root.resolve(strict=True)
                sys.path.insert(0, str(engine))
                with tempfile.TemporaryDirectory(dir=FRONT / "tests") as directory:
                    root = Path(directory)
                    prepare(root, engine)
                    portal(browser, root)
        finally:
            browser.close()
