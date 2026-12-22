"""Verify the 30-day boundary and deletion from the next local snapshot."""

import argparse
from datetime import datetime, timedelta
import gc
from pathlib import Path
import secrets
import sys
import tempfile
from unittest.mock import patch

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


def exercise(browser, root):
    from VietLawAssist_Cloud_V2.deploy.volume_snapshots import VolumeSnapshots
    from VietLawAssist_Cloud_V2.deploy.campus_data import ConversationRepository

    mount = TestMount()
    admin = ("StaffTest", secrets.token_urlsafe(22))
    login = ("RetentionTest", secrets.token_urlsafe(22))

    def host():
        return local_server(
            root,
            VolumeSnapshots(root / "volume", mount),
            admin,
            student_web=True,
            loop="asyncio:SelectorEventLoop",
        )

    with host() as site:
        user = client(browser, site, login, register=True)
        expect(user.locator(".overview")).to_be_visible()
        for question in (
            "VietLaw đang sử dụng mô hình nào?",
            "Bạn được xây dựng trên mô hình nào?",
        ):
            user.get_by_role("button", name="Giải đề mới").click()
            user.locator(".composer textarea").fill(question)
            user.locator(".send").click()
            expect(user.locator(".answer-body .legal")).to_have_count(1)
            user.wait_for_url("**/solve?review=*")
            user.get_by_role("button", name="Báo lỗi lời giải").click()
            user.locator(".feedback textarea").fill("Báo cáo thử")
            user.locator(".feedback input[type=checkbox]").check()
            user.get_by_role("button", name="Gửi phản hồi").click()
            expect(user.locator(".actions").last).to_contain_text("Đã phản hồi")
            user.get_by_role("button", name="Tổng quan", exact=True).first.click()
            expect(user.locator(".overview")).to_be_visible()
        expect(user.locator(".recent button")).to_have_count(2)
        uri = site + "/api/v1/conversations"
        current, oldest = user.request.get(uri).json()["items"]

        def timestamps(row):
            return tuple(
                datetime.fromisoformat(row[key]) for key in ("updated_at", "expires_at")
            )

        stamp, end = timestamps(oldest)
        assert end - stamp == timedelta(days=30)
        assert end < timestamps(current)[1]
        assert end.utcoffset() == timedelta(hours=7)
        staff = client(browser, site, admin)
        expect(staff.locator(".report")).to_have_count(2)
        previous = mount.writes
        # Advance the clock only at the retention boundary, without changing
        # the browser clock, login cookies, machine time or session lifetime.
        original = ConversationRepository.purge

        def at(when):
            return patch.object(
                ConversationRepository,
                "purge",
                lambda repo, now: original(repo, when.timestamp()),
            )

        def ids():
            return {row["id"] for row in user.request.get(uri).json()["items"]}

        with at(end - timedelta(seconds=1)):
            assert ids() == {oldest["id"], current["id"]}
            assert user.request.get(uri + "/" + str(oldest["id"])).status == 200
        with at(end):
            assert ids() == {current["id"]}
            assert user.request.get(uri + "/" + str(oldest["id"])).status == 404
            assert mount.writes > previous
            user.get_by_role("button", name="Làm mới", exact=True).click()
            expect(user.locator(".recent button")).to_have_count(1)
            staff.get_by_role("button", name="Làm mới", exact=True).click()
            expect(staff.locator(".report")).to_have_count(1)
        user.context.close()
        staff.context.close()
        print(
            "PASS visible until one second before expiry, exact 30-day cleanup and reports"
        )
    with host() as site:
        user = client(browser, site, login)
        expect(user.locator(".recent button")).to_have_count(1)
        expect(user.locator(".recent button")).to_contain_text(current["title"])
        staff = client(browser, site, admin)
        expect(staff.locator(".report")).to_have_count(1)
        assert (
            user.request.get(site + "/api/v1/conversations/" + str(oldest["id"])).status
            == 404
        )
        print(
            "PASS deletion survives restart and the newer conversation remains available"
        )
        user.context.close()
        staff.context.close()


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
