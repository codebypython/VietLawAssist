"""Independent shared-laptop and history checks using only disposable loopback accounts."""
import argparse
import secrets
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from portal_e2e import FRONT, Backing, client, launch, local_server, prepare
from study_e2e import check_width


def exercise(browser, root):
    admin = ("DemoAdmin", secrets.token_urlsafe(24))
    first = ("StudyOne", secrets.token_urlsafe(24))
    second = ("StudyTwo", secrets.token_urlsafe(24))
    backing = Backing()
    with local_server(root, backing, admin) as site:
        page = client(browser, site, first, register=True)
        errors, requests = [], []
        context = page.context
        context.on("weberror", lambda e: errors.append(str(e.error)))
        context.on("request", lambda r: requests.append(r.method)
                   if urlsplit(r.url).path == "/api/v1/chat" else None)
        expect(page.locator(".overview")).to_be_visible()
        for width, height in [(360, 800), (390, 844), (768, 1024), (1920, 1080), (1366, 768)]:
            page.set_viewport_size({"width": width, "height": height})
            for scheme in ("dark", "light"):
                page.emulate_media(color_scheme=scheme, reduced_motion="reduce")
                expect(page.locator("html")).to_have_attribute("data-theme", scheme)
                expect(page.locator(".overview .example")).to_have_count(8)
                check_width(page)
        print("PASS overview at five viewport sizes, both themes and reduced motion")
        page.get_by_role("button", name="Giải đề mới").click()
        prompt = "Bạn đang sử dụng mô hình nào?"
        page.locator(".composer textarea").fill(prompt)
        page.locator(".send").click()
        expect(page.locator(".answer-body .legal")).to_contain_text("Qwen")
        page.wait_for_url("**/solve?review=*")
        saved_url = page.url
        twin = context.new_page()
        twin.goto(saved_url)
        expect(twin.locator(".question")).to_have_text(prompt)
        # A tab with an unsent draft must not retain the prior user's work after account switch.
        draft = "Bản nháp riêng cho buổi học"
        twin.locator(".composer textarea").fill(draft)
        page.locator("#account-strip form button").click()
        # The session change navigates via /dashboard. Wait for the settled
        # login forms, even when another redirect supersedes an in-flight one.
        for tab in (page, twin):
            expect(tab).to_have_url(site + "/login")
            expect(tab.locator("input[name=password]")).to_be_visible()
        expect(twin.locator(".question")).to_have_count(0)
        print("PASS logout also clears the other tab")
        page.goto(site + "/register")
        page.locator("input[name=username]").fill(second[0])
        page.locator("input[name=password]").fill(second[1])
        page.locator("input[name=confirm]").fill(second[1])
        page.locator("form button[type=submit]").first.click()
        expect(page.locator(".overview h1")).to_contain_text(second[0])
        expect(twin.locator(".question")).to_have_count(0)
        for tab in [page, twin]:
            assert prompt not in tab.locator("body").text_content()
            assert draft not in tab.locator("body").text_content()
            assert draft not in tab.evaluate("Array.from(document.querySelectorAll('textarea'), t => t.value).join(' ')")
            assert prompt not in tab.evaluate("JSON.stringify([localStorage,sessionStorage])")
        expect(page.locator(".recent button")).to_have_count(0)
        page.goto(saved_url)
        expect(page.get_by_role("alert")).to_be_visible()
        expect(page.locator(".question")).to_have_count(0)
        print("PASS same browser account switch with two tabs and private draft")
        assert requests == ["POST"], requests
        context.close()
        assert not errors, errors
        page = client(browser, site, first)
        expect(page.locator(".recent button")).to_have_count(1)
        page.locator(".recent button").first.click()
        expect(page.locator(".question")).to_have_text(prompt)
        page.locator(".session.active .icon").click()
        page.get_by_role("button", name="Xóa bài", exact=True).click()
        page.get_by_role("button", name="Xác nhận xóa", exact=True).click()
        expect(page.locator(".turn")).to_have_count(0)
        page.goto(site + "/dashboard")
        expect(page.locator(".recent")).to_contain_text("Bài đầu tiên")
        page.context.close()
    with local_server(root, backing, admin) as site:
        page = client(browser, site, first)
        expect(page.locator(".recent")).to_contain_text("Bài đầu tiên")
        page.context.close()
    print("PASS confirmed deletion persists across a new portal instance")


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--engine-root", required=True, type=Path)
    engine = args.parse_args().engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    with tempfile.TemporaryDirectory(dir=FRONT / "tests") as folder, sync_playwright() as driver:
        root = Path(folder)
        prepare(root, engine)
        browser = launch(driver)
        try:
            exercise(browser, root)
        finally:
            browser.close()
