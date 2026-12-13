"""Exercise private feedback and accounts on a local, restartable VolumeSnapshots store."""

import argparse
import gc
import secrets
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

from portal_e2e import (
    FRONT,
    check_width,
    client,
    expect,
    launch,
    local_server,
    prepare,
    sync_playwright,
)


class TestMount:
    """The actual archive lives in the test directory. Only Modal commit is replaced."""

    def __init__(self):
        self.writes = 0
        self.commit = SimpleNamespace(aio=self.publish)

    async def publish(self):
        self.writes += 1


def exercise(browser, root):
    from VietLawAssist_Cloud_V2.deploy.volume_snapshots import VolumeSnapshots

    mount = TestMount()
    admin = ("TestStaff", secrets.token_urlsafe(24))
    student = ("Learner01", secrets.token_urlsafe(24))

    def host():
        store = VolumeSnapshots(root / "volume", mount)
        return local_server(
            root, store, admin, student_web=True, loop="asyncio:SelectorEventLoop"
        )

    with host() as site:
        page = client(browser, site, student, register=True)
        expect(page.locator(".overview")).to_be_visible()
        me = page.request.get(site + "/api/v1/me").json()
        assert me["role"] == "student" and me["retention_days"] == 30
        assert page.request.get(site + "/api/v1/admin/overview").status == 403

        # Older test engines have real volume snapshots but no storage indicator yet.
        def durable(route):
            real = route.fetch()
            route.fulfill(
                response=real, json={**real.json(), "storage_backend": "volume"}
            )

        assert not me.get("idle_expiry_days")
        if "storage_backend" not in me:
            page.route("**/api/v1/me", durable)
            page.reload()
        expect(page.locator(".overview")).to_contain_text("30 ngày")
        seven = "7 ngày" in page.locator(".overview").inner_text()
        accent = page.locator(".overview .primary").evaluate(
            "e => getComputedStyle(e).backgroundColor"
        )
        print(
            "profile",
            "native" if "storage_backend" in me else "simulated storage_backend",
            "seven-day warning",
            seven,
            "primary",
            accent,
        )
        page.get_by_role("button", name="Giải đề mới").click()
        for i in range(2):
            prompt = [
                "Bạn đang sử dụng mô hình nào?",
                "VietLaw đang sử dụng mô hình nào?",
            ][i]
            page.locator(".composer textarea").fill(prompt)
            page.locator(".send").click()
            expect(page.locator(".answer-body .legal")).to_have_count(i + 1)
            page.wait_for_url("**/solve?review=*")
            turn = page.locator(".turn").last
            turn.get_by_role("button", name="Báo lỗi lời giải").click()
            box = page.locator(".feedback input[type=checkbox]")
            expect(box).not_to_be_checked()
            page.locator(".feedback textarea").fill(
                "SharedExample" if i else "NotSharedExample"
            )
            if i:
                box.check()
            page.get_by_role("button", name="Gửi phản hồi").click()
            expect(turn.locator(".actions").last).to_contain_text("Đã phản hồi")
        first = page.locator(".answer-body .legal").first.inner_text()
        expect(page.locator(".reading")).to_contain_text("Dự kiến xóa")
        warning = "không truy cập" in page.locator(".reading").inner_text()
        page.context.close()
    assert mount.writes > 0 and (root / "volume" / "snapshots.zip").is_file()
    with host() as site:
        page = client(browser, site, student)
        expect(page.locator(".recent button")).to_have_count(1)
        page.locator(".recent button").first.click()
        expect(page.locator(".answer-body .legal")).to_have_count(2)
        assert first == page.locator(".answer-body .legal").first.inner_text()
        staff = client(browser, site, admin)
        staff.on("dialog", lambda d: d.accept())
        expect(staff.locator(".admin-row")).to_have_count(1)
        assert staff.request.get(site + "/api/v1/conversations").status == 403
        shared = staff.request.get(site + "/api/v1/admin/overview").json()["reports"]
        assert (
            len(shared) == 1
            and shared[0]["message"] == "SharedExample"
            and shared[0]["query"] == prompt
        )
        report = staff.locator(".report")
        expect(report).to_have_count(1)
        expect(staff.locator(".admin-page")).not_to_contain_text("NotSharedExample")
        rendered = report.locator(".prose-text").count()
        print("initial shared questions mounted", rendered)
        report.locator("summary").click()
        expect(report.locator(".prose-text")).to_have_text(prompt)
        expect(report.locator(".legal")).to_be_visible()
        report.locator("summary").click()
        expect(report.locator(".prose-text")).to_have_count(0)
        expect(report.locator(".legal")).to_have_count(0)
        staff.get_by_role("link", name="Nghiên cứu", exact=True).click()
        expect(staff.locator("#research")).to_be_in_viewport()
        check_width(staff)
        staff.locator(".admin-row").get_by_role(
            "button", name="Khóa", exact=True
        ).click()
        expect(staff.locator(".admin-row")).to_contain_text("Đã khóa")
        assert page.request.get(site + "/api/v1/me").status == 401
        staff.locator(".admin-row").get_by_role(
            "button", name="Mở khóa", exact=True
        ).click()
        expect(staff.locator(".admin-row")).to_contain_text("Đang hoạt động")
        assert page.request.get(site + "/api/v1/me").status == 401
        page.context.close()
        staff.context.close()
        print(
            "PASS isolated snapshot restart, consent, role separation, lock and unlock"
        )
        assert not seven and not warning and rendered == 0
        assert accent == "rgb(16, 101, 84)"
    with host() as site:
        page = client(browser, site, student)
        page.locator(".recent button").first.click()
        expect(page.locator(".answer-body .legal")).to_have_count(2)
        page.locator(".session.active .icon").click()
        page.get_by_role("button", name="Xóa bài", exact=True).click()
        page.get_by_role("button", name="Xác nhận xóa", exact=True).click()
        expect(page.locator(".turn")).to_have_count(0)
        page.context.close()
    with host() as site:
        page = client(browser, site, student)
        expect(page.locator(".recent")).to_contain_text("Bài đầu tiên")
        staff = client(browser, site, admin, mobile=True)
        expect(staff.locator(".admin-row")).to_have_count(1)
        expect(staff.locator(".report")).to_have_count(0)
        check_width(staff)
        page.context.close()
        staff.context.close()
        print(
            "PASS restored unlocked account, no deleted history or stale feedback after restart"
        )


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--engine-root", required=True, type=Path)
    engine = args.parse_args().engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    with (
        tempfile.TemporaryDirectory(dir=FRONT / "tests") as folder,
        sync_playwright() as driver,
    ):
        root = Path(folder)
        prepare(root, engine)
        browser = launch(driver)
        try:
            exercise(browser, root)
        finally:
            browser.close()
            gc.collect()
