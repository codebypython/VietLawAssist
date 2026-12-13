"""Account navigation while a chat owns the Portal history lock, no GPU or real data."""

import argparse
import asyncio
import gc
import secrets
import shutil
import sys
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit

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

DRAFT = "Nháp cho đề tiếp theo"


def exercise(browser, root):
    started = threading.Event()
    release = threading.Event()
    calls = []

    async def delayed(payload):
        calls.append(1)
        started.set()
        for _ in range(600):
            if release.is_set():
                break
            await asyncio.sleep(0.1)
        raise ConnectionError("simulated outage")
        yield ""

    loop = (
        "asyncio:SelectorEventLoop"
        if sys.platform == "win32" and hasattr(uvicorn.Config, "get_loop_factory")
        else "auto"
    )
    with local_server(
        root,
        Backing(),
        ("BusyOwner", secrets.token_urlsafe(20)),
        generate=delayed,
        loop=loop,
        student_web=True,
        guest_login=True,
    ) as site:
        page = client(
            browser, site, ("BusyUser", secrets.token_urlsafe(24)), register=True
        )
        ctx = page.context
        posts, errors, conflicts = [], [], []
        ctx.on("weberror", lambda _: errors.append("page"))
        ctx.on(
            "request",
            lambda req: posts.append(1)
            if req.method == "POST" and urlsplit(req.url).path == "/api/v1/chat"
            else None,
        )
        ctx.on(
            "response",
            lambda r: conflicts.append(r.status) if r.status == 409 else None,
        )
        try:
            expect(page.locator(".overview")).to_be_visible()
            page.get_by_role("button", name="Giải đề mới").click()
            editor = page.locator(".composer textarea")
            editor.fill("VietLaw đang sử dụng mô hình nào?")
            page.locator(".send").click()
            page.wait_for_url("**/solve?review=*")
            original = page.url
            expect(page.locator(".answer-body .legal")).to_have_count(1)
            page.get_by_role("button", name="Tổng quan", exact=True).first.click()
            page.get_by_role("combobox", name="Bộ đề mẫu").select_option("statute")
            page.locator(".overview .example").nth(6).click()
            page.locator(".send").click()
            expect(page.locator(".waiting")).to_be_visible()
            for _ in range(120):
                if started.is_set():
                    break
                page.wait_for_timeout(50)
            assert started.is_set()
            page.get_by_role("button", name="Tổng quan", exact=True).first.click()
            expect(page.locator(".overview")).to_be_visible()
            twin = ctx.new_page()
            twin.set_viewport_size({"width": 390, "height": 844})
            with twin.expect_response("**/api/v1/conversations/*") as response:
                twin.goto(original)
            assert response.value.status == 409
            print(
                "history conflicts",
                len(conflicts),
                "visible alerts",
                page.locator("[role=alert]:visible").count(),
                twin.locator("[role=alert]:visible").count(),
                flush=True,
            )
            expect(page.locator(".overview [role=alert]")).to_have_count(0)
            expect(
                page.locator(".overview").get_by_role("button", name="Về bài đang giải")
            ).to_be_visible()
            expect(
                twin.get_by_role("status").filter(has_text="đang được lưu")
            ).to_be_visible()
            expect(twin.locator("[role=alert]:visible")).to_have_count(0)
            check_width(twin)
            page.locator(".overview").get_by_role(
                "button", name="Về bài đang giải"
            ).click()
            expect(page.locator(".waiting")).to_be_visible()
            page.get_by_role("button", name="Tổng quan", exact=True).first.click()
            page.get_by_role("button", name="Giải đề mới").click()
            editor.fill(DRAFT)
            expect(page.locator(".send")).to_be_disabled()
            expect(
                page.locator(".composer").get_by_role("button", name="Về bài đang giải")
            ).to_be_visible()
            editor.press("Enter")
            expect(editor).to_have_value(DRAFT)
            assert len(posts) == 2
            page.set_viewport_size({"width": 390, "height": 844})
            check_width(page)
            page.locator(".composer").get_by_role(
                "button", name="Về bài đang giải"
            ).click()
            expect(page.locator(".waiting")).to_be_visible()
            page.set_viewport_size({"width": 1366, "height": 768})
            page.get_by_role("button", name="Tổng quan", exact=True).first.click()
            release.set()
            expect(page.locator(".recent button")).to_have_count(2, timeout=12000)
            expect(twin.locator(".answer-body .legal")).to_have_count(1, timeout=12000)
            expect(twin.locator(".answer-body .legal")).to_contain_text("Qwen")
            expect(page.locator(".overview [role=alert]")).to_have_count(0)
            page.locator(".desktop .session").filter(has_text=DRAFT).locator(
                "button"
            ).first.click()
            expect(editor).to_have_value(DRAFT)
            expect(page.locator(".send")).to_be_enabled()
            page.get_by_role("button", name="Tổng quan", exact=True).first.click()
            page.locator(".recent button").first.click()
            expect(page.locator(".answer-body .legal")).to_contain_text("400,000,000")
            assert len(posts) == 2 and len(calls) == 1 and not errors
            print(
                "PASS locked history recovers across tabs, current draft and original answer preserved"
            )
        finally:
            release.set()
            ctx.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, required=True)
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
            gc.collect()
