"""Private browser tests for late catalog results, pagination and editing saved notes."""

import argparse
import gc
import hashlib
import secrets
import sys
import tempfile
from pathlib import Path

from portal_book import EXPECTED, SEARCH
from portal_e2e import (
    Backing,
    check_width,
    client,
    expect,
    launch,
    local_server,
    prepare,
    sync_playwright,
)


def exercise(browser, root, catalog):
    with local_server(
        root,
        Backing(),
        ("NotesStaff", secrets.token_urlsafe(24)),
        student_web=True,
        loop="asyncio:SelectorEventLoop",
        textbook298=catalog,
    ) as site:
        p = client(
            browser, site, ("NoteReader", secrets.token_urlsafe(24)), register=True
        )
        expect(p.locator(".overview")).to_be_visible()
        errors, posts = [], []
        p.on("pageerror", lambda e: errors.append(e.name))
        p.on(
            "request",
            lambda r: posts.append(1)
            if r.method == "POST" and "/api/v1/chat" in r.url
            else None,
        )
        p.locator(".quick-tools button").filter(has_text="Giáo trình").click()
        expect(p.locator(".book-chapters button")).to_have_count(7)
        card = p.locator(".book-card")
        title = card.locator("h2")
        current = p.locator(".book-list [aria-current=true]")
        note = p.get_by_label("Ghi chú riêng")
        box = p.get_by_label("Tìm giáo trình")
        saved = p.get_by_role("button", name="Đã lưu", exact=True)
        rows = p.locator(".book-list button")
        chapters = p.locator(".book-chapters button")

        # Hold the real, metadata-only result until a student edits a local hit.
        pending = []
        p.route(SEARCH, lambda route: pending.append(route))
        box.fill("pháp luật")
        with p.expect_request(SEARCH):
            box.press("Enter")
        expect(rows).to_have_count(8)
        # Start typing directly into the first available local lesson.
        # Later hits put it past the first eight results.
        expect(current).to_have_count(1)
        chosen = title.inner_text()
        marker = card.locator(".book-controls .eyebrow").inner_text()
        note.fill("Ghi chú khi mạng chậm")
        assert len(pending) == 1
        route = pending.pop()
        response = route.fetch()
        assert response.ok and response.json()["results"]
        route.fulfill(response=response)
        expect(p.locator(".book-reader")).not_to_contain_text("Đang tải")
        after = card.locator(".book-controls .eyebrow").inner_text()
        preserved = (
            after == marker
            and note.input_value() == "Ghi chú khi mạng chậm"
            and note.evaluate("el=>el===document.activeElement")
        )
        print(
            "Selection during slow search",
            marker,
            "->",
            after,
            "preserved",
            preserved,
            flush=True,
        )
        visible = current.count() == 1 and chosen in current.inner_text()
        print("Active row visible after reordering", visible, flush=True)
        note.press("End")
        note.press_sequentially(" 123")
        p.unroute(SEARCH)
        p.reload()
        expect(card).to_be_visible()
        persisted = (
            title.inner_text() == chosen
            and note.input_value() == "Ghi chú khi mạng chậm 123"
        )
        print(
            "Matched page in contents",
            current.count(),
            "same note after reload",
            persisted,
            flush=True,
        )

        # A note-only entry must survive selecting all text and then typing
        # its replacement, even when another saved entry can take its place.
        chapters.nth(5).click()
        rows.nth(3).click()
        preserved_title = title.inner_text()
        note.fill("Ghi chú giữ nguyên")
        chapters.nth(3).click()
        rows.nth(2).click()
        other_title = title.inner_text()
        note.fill("Bản cũ")
        saved.click()
        rows.filter(has_text=other_title).first.click()
        expect(note).to_have_value("Bản cũ")
        note.focus()
        note.press("Control+a")
        note.press("Backspace")
        p.keyboard.insert_text("Bản mới")
        kept = title.inner_text() == other_title and note.input_value() == "Bản mới"
        print("Saved-only entry after erasing and retyping", kept, flush=True)
        assert preserved and visible and persisted and kept
        expect(note).to_be_focused()
        rows.filter(has_text=preserved_title).first.click()
        expect(note).to_have_value("Ghi chú giữ nguyên")
        rows.filter(has_text=other_title).first.click()
        note.fill("")
        note.press("Tab")
        expect(rows.filter(has_text=other_title)).to_have_count(0)
        assert title.inner_text() != other_title

        # Page boundaries must follow the chosen lesson under both filters.
        p.set_viewport_size({"width": 390, "height": 844})
        p.emulate_media(color_scheme="dark")
        chapters.first.click()
        for i in range(11):
            if i == 8:
                p.get_by_role("button", name="Các mục sau").click()
            rows.nth(i % 8).click()
            p.get_by_role("button", name="Đánh dấu", exact=True).click()
        last = title.inner_text()
        saved.click()
        expect(current).to_have_count(1)
        expect(current).to_contain_text(last)
        check_width(p)
        p.get_by_role("button", name="Bỏ đánh dấu", exact=True).click()
        expect(current).to_have_count(1)
        expect(current).to_contain_text(title.inner_text())
        p.get_by_role("button", name="Xem theo chương").click()
        expect(current).to_have_count(1)
        expect(current).to_contain_text(title.inner_text())
        box.fill("pháp luật")
        with p.expect_response(SEARCH):
            box.press("Enter")
        expect(p.locator(".book-reader")).not_to_contain_text("Đang tải")
        p.get_by_role("button", name="Các mục sau").click()
        rows.nth(2).click()
        chosen = title.inner_text()
        box.fill("")
        box.press("Enter")
        expect(title).to_have_text(chosen)
        expect(current).to_contain_text(chosen)
        p.reload()
        expect(title).to_have_text(chosen)
        expect(current).to_contain_text(chosen)
        check_width(p)
        assert not posts and not errors
        p.context.close()
        print(
            "PASS active lesson, delayed search, saved edits, pagination, clearing and reload"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", type=Path, required=True)
    parser.add_argument("--book", type=Path, required=True)
    args = parser.parse_args()
    engine = args.engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    assert hashlib.sha256(args.book.read_bytes()).hexdigest() == EXPECTED
    from VietLawAssist_Cloud_V2.backend.textbook298 import Textbook298

    catalog = Textbook298.open(args.book, enabled=True, mode="catalog")
    with tempfile.TemporaryDirectory() as d, sync_playwright() as driver:
        root = Path(d)
        prepare(root, engine)
        browser = launch(driver)
        try:
            exercise(browser, root, catalog)
        finally:
            browser.close()
            gc.collect()
