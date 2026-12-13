"""Run the actual anonymous and authenticated routes on disposable loopback HTTPS."""

import argparse
import secrets
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn

from portal_e2e import (
    FRONT,
    Backing,
    launch,
    local_server,
    prepare,
    sync_playwright,
    expect,
)


def exercise(browser, root):
    student = ("DemoFront", secrets.token_urlsafe(20))
    admin = ("OwnerTest", secrets.token_urlsafe(20))
    loop = (
        "asyncio:SelectorEventLoop"
        if sys.platform == "win32" and hasattr(uvicorn.Config, "get_loop_factory")
        else "auto"
    )
    with local_server(root, Backing(), admin, loop=loop, student_web=True) as site:
        ctx = browser.new_context(
            ignore_https_errors=True, viewport={"width": 1366, "height": 768}
        )
        ctx.route(
            "**/*",
            lambda route: route.continue_()
            if route.request.url.startswith(site + "/")
            else route.abort(),
        )
        page = ctx.new_page()
        page.set_default_timeout(10000)
        resources = []
        errors = []
        page.on("pageerror", lambda _: errors.append("error"))
        page.on(
            "response", lambda r: resources.append((urlsplit(r.url).path, r.status))
        )
        response = page.goto(site + "/")
        assert response.status == 200 and response.request.redirected_from is None
        assert (
            response.body()
            == (
                root / "VietLawAssist_Cloud_V2/frontend/dist/homepage.html"
            ).read_bytes()
        )
        assert resources == [("/", 200)]
        expect(page.locator("details")).to_have_count(8)
        page.get_by_role("link", name="Xem đề mẫu").click()
        page.locator("summary").first.click()
        expect(page.locator("details p").first).to_be_visible()
        page.locator('header [href="/login"]').click()
        expect(page.locator("input[name=password]")).to_be_visible()
        page.goto(site + "/solve")
        page.wait_for_url(site + "/login")
        page.goto(site + "/")
        page.locator('header [href="/register"]').click()
        page.locator("input[name=username]").fill(student[0])
        page.locator("input[name=password]").fill(student[1])
        page.locator("input[name=confirm]").fill(student[1])
        page.locator("form button[type=submit]").click()
        expect(page.locator(".overview h1")).to_contain_text(student[0])
        page.goto(site + "/")
        expect(page.locator(".overview h1")).to_contain_text(student[0])
        page.get_by_role("button", name="Giải đề mới").click()
        page.locator(".composer textarea").fill("Bạn đang sử dụng mô hình nào?")
        with page.expect_response("**/api/v1/chat") as capture:
            page.locator(".send").click()
        assert capture.value.body().rstrip().endswith(b"data: [DONE]")
        page.wait_for_url("**/solve?review=*")
        body = page.locator(".answer-body .legal")
        expect(body).to_be_visible()
        original = body.inner_text()
        assert original
        page.reload()
        expect(body).to_have_text(original, use_inner_text=True)
        assert resources.count(("/api/v1/chat", 200)) == 1
        page.locator("#account-strip form button").click()
        page.wait_for_url(site + "/login")
        page.goto(site + "/")
        expect(page.locator("details")).to_have_count(8)
        assert not errors
        ctx.close()
        print(
            "PASS anonymous HTML, 8 examples, login, protected solve, registration, overview, one complete SSE, reopen and logout"
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--engine-root", required=True, type=Path)
    engine = p.parse_args().engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    with tempfile.TemporaryDirectory(dir=FRONT / "tests") as d, sync_playwright() as pw:
        root = Path(d)
        prepare(root, engine)
        browser = launch(pw)
        try:
            exercise(browser, root)
        finally:
            browser.close()
