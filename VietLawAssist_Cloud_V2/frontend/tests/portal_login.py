"""Start with a cold Dict guest form, then authenticate and reopen a saved conversation."""

import argparse
import gc
import secrets
import sys
import tempfile
from pathlib import Path

from portal_e2e import (
    FRONT,
    Backing,
    client,
    expect,
    launch,
    local_server,
    prepare,
    sync_playwright,
)


class MeasuredStore(Backing):
    reads = 0
    writes = 0

    async def get(self, key):
        self.reads += 1
        return await super().get(key)

    async def put(self, key, value):
        self.writes += 1
        return await super().put(key, value)


def check(browser, root):
    storage = MeasuredStore()
    account = ("GuestReader", secrets.token_urlsafe(23))
    admin = ("GuestStaff", secrets.token_urlsafe(23))

    def serve():
        return local_server(
            root,
            storage,
            admin,
            loop="asyncio:SelectorEventLoop",
            student_web=True,
            guest_login=True,
        )

    with serve() as site:
        page = client(browser, site, account, register=True)
        expect(page.locator(".overview h1")).to_contain_text(account[0])
        page.get_by_role("button", name="Giải đề mới").click()
        page.locator(".composer textarea").fill("VietLaw đang dùng mô hình nào?")
        with page.expect_response("**/api/v1/chat") as reply:
            page.locator(".send").click()
        assert reply.value.body().rstrip().endswith(b"data: [DONE]")
        page.wait_for_url("**/solve?review=*")
        body = page.locator(".answer-body .legal")
        expect(body).to_be_visible()
        original = body.inner_text()
        assert original
        page.context.close()
    assert storage.writes > 0
    storage.reads = storage.writes = 0
    with serve() as site:
        ctx = browser.new_context(
            ignore_https_errors=True, viewport={"width": 1366, "height": 768}
        )
        ctx.route(
            "**/*",
            lambda r: r.continue_()
            if r.request.url.startswith(site + "/")
            else r.abort(),
        )
        page = ctx.new_page()
        page.set_default_timeout(10000)
        submissions = []
        errors = []
        page.on("pageerror", lambda _: errors.append("page error"))
        page.on(
            "request",
            lambda r: submissions.append(r.url.removeprefix(site))
            if r.method == "POST"
            else None,
        )
        home = page.goto(site + "/")
        expect(page.locator("details")).to_have_count(8)
        home_text = home.text()
        with page.expect_response(site + "/login") as login:
            page.locator("header a[href='/login']").click()
        expect(
            page.locator("form[action='/auth/login'] input[name=username]")
        ).to_be_visible()
        for response in (home, login.value):
            assert (
                response.status == 200
                and response.headers.get("content-encoding") == "gzip"
            )
            assert "no-store" in response.headers["cache-control"]
            assert "set-cookie" not in response.headers
            text = home_text if response is home else response.text()
            assert account[0] not in text and original not in text
        assert "form-action 'self'" in login.value.headers["content-security-policy"]
        assert "7 ngày" in page.locator("body").inner_text()
        assert not storage.reads and not storage.writes
        print(
            "PASS cold guest HTML and sign-in form, compressed and not cached, zero account reads or writes"
        )
        page.locator("input[name=username]").fill(account[0])
        page.locator("input[name=password]").fill(account[1])
        page.locator("form button[type=submit]").first.click()
        expect(page.locator(".overview h1")).to_contain_text(account[0])
        assert storage.reads and storage.writes
        page.locator(".recent button").first.click()
        expect(page.locator(".answer-body .legal")).to_have_text(
            original, use_inner_text=True
        )
        assert submissions == ["/auth/login"] and not errors
        page.goto(site + "/login")
        expect(page.locator(".overview h1")).to_contain_text(account[0])
        page.locator("#account-strip form button").click()
        expect(page).to_have_url(site + "/login")
        assert page.request.get(site + "/api/v1/me").status == 401
        assert not errors
        ctx.close()
        print(
            "PASS sign-in restored the account, correct overview, complete history, no chat replay and sign-out"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", type=Path, required=True)
    engine = parser.parse_args().engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    with (
        tempfile.TemporaryDirectory(dir=FRONT / "tests") as temp,
        sync_playwright() as driver,
    ):
        root = Path(temp)
        prepare(root, engine)
        browser = launch(driver)
        try:
            check(browser, root)
        finally:
            browser.close()
            gc.collect()
