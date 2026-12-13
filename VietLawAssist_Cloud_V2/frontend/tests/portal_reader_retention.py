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
    Backing, client, expect, launch, local_server, prepare, sync_playwright,
)


def exercise(browser, root, volume):
    from VietLawAssist_Cloud_V2.deploy import dashboard
    from VietLawAssist_Cloud_V2.deploy.volume_snapshots import VolumeSnapshots

    creds = ("ReaderDemo", secrets.token_urlsafe(24))
    sample = "Ghi chú thử nghiệm riêng tư"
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
            root, store, None, student_web=True, loop="asyncio:SelectorEventLoop"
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
                finally:
                    page.context.close()
    if volume:
        assert mount.writes > 0
    print("PASS", "Volume" if volume else "Dict", "reader notice, save and reopen")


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
