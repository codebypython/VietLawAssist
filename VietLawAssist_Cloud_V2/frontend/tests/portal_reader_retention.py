"""Check the reader's storage notice against a local Portal, without external services."""
import argparse
import gc
from pathlib import Path
import secrets
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from portal_durable import TestMount
from portal_e2e import (
    Backing, check_width, client, expect, launch, local_server, prepare, sync_playwright,
)


def exercise(browser, root, volume):
    from VietLawAssist_Cloud_V2.deploy import dashboard
    from VietLawAssist_Cloud_V2.deploy.volume_snapshots import VolumeSnapshots

    creds = ("ReaderDemo", secrets.token_urlsafe(24))
    sample = "Ghi chú thử nghiệm riêng tư"
    admin = ("GuideStaff", secrets.token_urlsafe(24)) if volume else None
    mount = TestMount()
    memory = Backing()
    snapshot = dashboard.Snapshots(
        SimpleNamespace(
            get=SimpleNamespace(aio=memory.get), put=SimpleNamespace(aio=memory.put)
        )
    )

    def host():
        store = VolumeSnapshots(root / "volume", mount) if volume else snapshot
        return local_server(
            root, store, admin, student_web=True, loop="asyncio:SelectorEventLoop"
        )

    # Enable just the first-party guide and the reader on a private test server.
    portal = dashboard.Portal

    def with_guide(*args, **kwargs):
        return portal(*args, **kwargs, public_guide=True, reader_sync=True)

    with patch.object(dashboard, "Portal", with_guide):
        for initial in (True, False):
            with host() as site:
                page = client(browser, site, creds, register=initial)
                try:
                    overview = page.locator(".overview")
                    expect(overview).to_be_visible()
                    me = page.request.get(site + "/api/v1/me").json()
                    assert (me.get("storage_backend") == "volume") is volume
                    assert me.get("idle_expiry_days") == (None if volume else 7)
                    assert ("7 ngày" in overview.inner_text()) == (not volume)
                    page.locator(".quick-tools button").filter(has_text="Giáo trình").click()
                    ready = page.locator("[data-reader-save=ready]")
                    expect(ready).to_be_visible()
                    note = page.get_by_label("Ghi chú riêng")
                    if initial:
                        note.fill(sample)
                        note.blur()
                        expect(ready).to_be_visible()
                    expect(note).to_have_value(sample)
                    notice = page.locator(".book-notes + [role=status]")
                    expect(notice).to_contain_text("Ghi chú riêng theo tài khoản")
                    assert ("7 ngày" in notice.inner_text()) == (not volume), notice.inner_text()
                    assert "30 ngày" not in notice.inner_text()
                    assert page.request.get(site + "/api/v1/admin/overview").status == 403
                    if admin and not initial:
                        check_admin(browser, site, admin, sample)
                finally:
                    page.context.close()
    if volume:
        assert mount.writes > 0
    print("PASS", "Volume" if volume else "Dict", "reader notice, save and reopen")


def check_admin(browser, site, admin, private_note):
    staff = client(browser, site, admin)
    try:
        expect(staff.locator(".admin-row")).to_have_count(1)
        for endpoint in ("reader", "conversations"):
            assert staff.request.get(site + "/api/v1/" + endpoint).status == 403
        response = staff.request.get(site + "/api/v1/admin/overview")
        assert response.status == 200 and private_note not in response.text()
        info = response.json()["textbook298"]
        assert info["study_sections"] == 185 and info["rag_enabled"] is False
        region = staff.get_by_role("region", name="Nguồn giáo trình")
        expect(region).to_contain_text("185 mục học tập")
        for part in ("7 chương", "298 trang", "Chưa bật giáo trình cho AI"):
            expect(region).to_contain_text(part)
        expect(region).not_to_contain_text("chờ rà")
        region.locator("summary").click()
        expect(region).to_contain_text(info["corpus_sha256"])
        check_width(staff)
        staff.set_viewport_size({"width": 390, "height": 844})
        staff.emulate_media(color_scheme="dark")
        check_width(staff)
        print("PASS Admin guide metadata, private notes and history blocked")
    finally:
        staff.context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", required=True, type=Path)
    engine = parser.parse_args().engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    with sync_playwright() as pw:
        browser = launch(pw)
        try:
            for durable in (False, True):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    prepare(root, engine)
                    exercise(browser, root, durable)
                    gc.collect()
        finally:
            browser.close()
