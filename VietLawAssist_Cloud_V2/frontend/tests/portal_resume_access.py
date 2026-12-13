"""Change access between index and detail GETs, using only local test accounts."""

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import gc
from pathlib import Path
import secrets
import sys
import tempfile
from urllib.parse import urlsplit

from portal_durable import TestMount
from portal_e2e import (
    FRONT,
    client,
    expect,
    launch,
    local_server,
    prepare,
    sync_playwright,
)
from portal_stall import DRAFT, QUESTION


def exercise(browser, root, engine, scenario):
    from VietLawAssist_Cloud_V2.deploy.volume_snapshots import VolumeSnapshots

    admin = ("ResumeStaff", secrets.token_urlsafe(24))
    student = ("ResumeStudent", secrets.token_urlsafe(24))
    mount = TestMount()
    store = VolumeSnapshots(root / "source", mount)
    options = dict(
        student_web=True, guest_login=False, loop="asyncio:SelectorEventLoop"
    )
    with ExitStack() as stack:
        site = stack.enter_context(local_server(root, store, admin, **options))
        p = client(browser, site, student, register=True)
        stack.callback(p.context.close)
        p.on("dialog", lambda d: d.accept())
        expect(p.locator(".overview")).to_contain_text("30 ngày")
        errors, posts, held, details = [], [], [], []
        p.on("pageerror", lambda e: errors.append(e.name))

        def capture(route):
            posts.append(route.request.method)
            response = route.fetch()
            assert response.status == 200 and response.body().rstrip().endswith(
                b"data: [DONE]"
            )
            held.append(route)

        def wait_detail(count):
            # Playwright can report the request before dispatching its route.
            for _ in range(100):
                if len(details) >= count:
                    return
                p.wait_for_timeout(20)
            raise AssertionError("missing paused detail request")

        def pause(route):
            assert route.request.method == "GET"
            details.append(route)

        p.get_by_role("button", name="Giải đề mới").click()
        p.route("**/api/v1/chat", capture)
        p.locator(".composer textarea").fill(QUESTION)
        p.locator(".send").click()
        for _ in range(160):
            if held:
                break
            p.wait_for_timeout(50)
        assert len(held) == 1
        expect(p.locator(".waiting")).to_be_visible()
        p.locator(".composer textarea").fill(DRAFT)
        p.route("**/api/v1/conversations/*", pause)
        with p.expect_request("**/api/v1/conversations/*"):
            p.reload(wait_until="domcontentloaded")
        wait_detail(1)
        held[0].abort()
        assert len(details) == 1
        detail = details[0]
        path = urlsplit(detail.request.url).path
        assert path.startswith("/api/v1/conversations/")
        expect(p.locator(".answer-body")).to_have_count(0)

        if scenario == "revoke":
            staff = client(browser, site, admin)
            stack.callback(staff.context.close)
            staff.on("dialog", lambda d: d.accept())
            staff.get_by_role("button", name="Thu hồi phiên").click()
            expect(staff.locator("body")).to_contain_text("Đã thu hồi phiên của")
            response = detail.fetch()
            assert response.status == 401
            detail.fulfill(response=response)
            expect(p.get_by_role("link", name="Đăng nhập lại")).to_be_visible()
            assert QUESTION not in p.locator("body").inner_text()
            assert DRAFT not in p.locator("body").inner_text()
            expect(p.locator(".composer, .answer-body")).to_have_count(0)
            p.get_by_role("link", name="Đăng nhập lại").click()
            expect(p.locator("input[name=username]")).to_be_visible()
            p.goto(site + "/register")
            password = secrets.token_urlsafe(24)
            for name, value in (
                ("username", "AnotherStudent"),
                ("password", password),
                ("confirm", password),
            ):
                p.locator("input[name=" + name + "]").fill(value)
            p.locator("form button[type=submit]").first.click()
            expect(p.locator(".overview")).to_contain_text("AnotherStudent")
            expect(p.locator(".recent button")).to_have_count(0)
            p.get_by_role("button", name="Giải đề mới").click()
            expect(p.locator(".composer textarea")).to_have_value("")
            expect(p.locator(".answer-body")).to_have_count(0)
        elif scenario == "delete":
            twin = p.context.new_page()
            twin.goto(site + "/dashboard")
            twin.locator(".recent button").first.click()
            expect(twin.locator(".answer-body .legal")).to_be_visible()
            twin.get_by_role("button", name="Báo lỗi lời giải").click()
            twin.locator(".feedback textarea").fill("Test shared before delete")
            twin.locator(".feedback input[type=checkbox]").check()
            twin.get_by_role("button", name="Gửi phản hồi").click()
            expect(twin.locator(".actions").last).to_contain_text("Đã phản hồi")
            staff = client(browser, site, admin)
            stack.callback(staff.context.close)
            expect(staff.locator(".report")).to_have_count(1)
            twin.locator(".session.active .icon").click()
            twin.get_by_role("button", name="Xóa bài", exact=True).click()
            twin.get_by_role("button", name="Xác nhận xóa", exact=True).click()
            expect(twin.locator(".turn")).to_have_count(0)
            response = detail.fetch()
            assert response.status == 404
            detail.fulfill(response=response)
            p.get_by_role("button", name="Về Tổng quan", exact=True).first.click()
            expect(p.locator(".recent")).to_contain_text("Bài đầu tiên")
            expect(p.locator(".answer-body")).to_have_count(0)
            staff.get_by_role("button", name="Làm mới", exact=True).click()
            expect(staff.locator(".report")).to_have_count(0)
        else:
            # Leave the first Portal idle. Route the retry to a second Portal
            # with a fresh working directory and a restored local volume.
            recovered = root / "recovered"
            recovered.mkdir()
            prepare(recovered, engine)
            backup = root / "snapshot.zip"
            target = VolumeSnapshots(root / "target", TestMount())
            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(asyncio.run, store.write_backup(backup)).result()
                pool.submit(asyncio.run, target.restore_backup(backup)).result()
            host = stack.enter_context(
                local_server(recovered, target, admin, **options)
            )
            with p.expect_request("**/api/v1/conversations/*"):
                detail.fulfill(status=409, json={})
            wait_detail(2)
            assert len(details) == 2 and urlsplit(details[1].request.url).path == path
            response = p.request.get(host + path)
            assert response.status == 200
            if scenario == "mismatch":
                data = response.json()
                sid = data["session_id"]
                data["session_id"] = "sess_" + ("1" if sid[5] != "1" else "0") + sid[6:]
                details[1].fulfill(response=response, json=data)
                expect(
                    p.get_by_role("button", name="Về Tổng quan", exact=True).first
                ).to_be_visible()
                expect(p.locator(".answer-body")).to_have_count(0)
            else:
                details[1].fulfill(response=response)
                expect(p.locator(".answer-body .legal")).to_contain_text("Qwen")
                expect(p.locator(".question")).to_have_text(QUESTION)
                p.wait_for_url("**/solve?review=*")
                assert p.evaluate("history.state") is None
        assert posts == ["POST"] and not errors
        assert len(details) == (2 if scenario in ("restore", "mismatch") else 1)
        print("PASS", scenario, "one chat POST, detail GETs", len(details), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", type=Path, required=True)
    parser.add_argument(
        "--scenario", choices=["revoke", "delete", "restore", "mismatch"]
    )
    args = parser.parse_args()
    engine = args.engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    with sync_playwright() as pw:
        browser = launch(pw)
        try:
            for scenario in (
                [args.scenario]
                if args.scenario
                else ["revoke", "delete", "restore", "mismatch"]
            ):
                with tempfile.TemporaryDirectory(dir=FRONT / "tests") as folder:
                    root = Path(folder)
                    prepare(root, engine)
                    try:
                        exercise(browser, root, engine, scenario)
                    finally:
                        gc.collect()
        finally:
            browser.close()
