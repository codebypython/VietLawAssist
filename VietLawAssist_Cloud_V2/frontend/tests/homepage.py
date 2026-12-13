"""Render the homepage and verify theme, layout and keyboard access without external requests."""

from pathlib import Path
from portal_audit import FRONT, audit, check_width, launch, sync_playwright, expect


def check(browser, source, capture=None):
    for theme, width, height in (
        ("light", 1366, 768),
        ("dark", 390, 844),
        ("dark", 1280, 720),
        ("light", 320, 680),
    ):
        context = browser.new_context(
            viewport=dict(width=width, height=height), color_scheme=theme
        )
        page = context.new_page()
        extra = []

        def serve(route):
            if route.request.url == "https://study.test/":
                route.fulfill(
                    content_type="text/html; charset=utf-8", body=source.read_bytes()
                )
            else:
                extra.append(route.request.url)
                route.abort()

        page.route("**/*", serve)
        page.goto("https://study.test/")
        check_width(page)
        for href in ("/login", "/register"):
            link = page.locator(f'header a[href="{href}"]')
            expect(link).to_be_visible()
            assert link.bounding_box()["y"] < 100
        assert page.locator("main a").first.bounding_box()["y"] < height
        if capture and width in (1366, 390):
            page.screenshot(path=capture / f"landing-{width}.png", full_page=True)
        for summary in page.locator("summary").all():
            summary.focus()
            page.keyboard.press("Enter")
            expect(summary.locator("..")).to_have_attribute("open", "")
            check_width(page)
            page.keyboard.press("Enter")
        label = f"home {theme} {width}"
        audit(page, label)
        assert not extra, extra
        context.close()


if __name__ == "__main__":
    import sys

    with sync_playwright() as pw:
        browser = launch(pw)
        try:
            check(
                browser,
                FRONT / "public/homepage.html",
                Path(sys.argv[1]) if len(sys.argv) > 1 else None,
            )
        finally:
            browser.close()
