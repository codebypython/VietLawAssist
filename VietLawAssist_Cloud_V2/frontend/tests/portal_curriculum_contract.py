"""B's browser contract test. Only the synthetic handoff example is loaded."""

import argparse
import gc
import re
import secrets
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import uvicorn
from portal_e2e import (
    FRONT,
    Backing,
    check_width,
    client,
    expect,
    launch,
    local_server,
    prepare,
    sync_playwright,
)

EXAMPLE = FRONT.parents[1] / "docs/product-v2/textbook-298/canonical.example.json"
SEARCH = "**/api/v1/curriculum/search?*"


def exercise(browser, root):
    from VietLawAssist_Cloud_V2.data.build_databases import (
        _collect_textbook_chunks_from_canonical,
    )

    (unit,) = _collect_textbook_chunks_from_canonical(EXAMPLE)
    with closing(sqlite3.connect(root / "civil.db")) as db, db:
        db.execute(
            """INSERT INTO textbook_chunks
        (chunk_id,chapter_number,chapter_title,section_title,content,content_norm,keywords)
        VALUES (:chunk_id,:chapter_number,:chapter_title,:section_title,:content,:content_norm,:keywords)""",
            unit,
        )
    loop = (
        "asyncio:SelectorEventLoop"
        if sys.platform == "win32" and hasattr(uvicorn.Config, "get_loop_factory")
        else "auto"
    )
    with local_server(
        root,
        Backing(),
        ("DemoOwner", secrets.token_urlsafe(24)),
        loop=loop,
        student_web=True,
        guest_login=True,
    ) as site:
        page = client(
            browser, site, ("DemoReader", secrets.token_urlsafe(24)), register=True
        )
        expect(page.locator(".overview")).to_be_visible()
        posts, errors = [], []
        page.on(
            "request",
            lambda req: posts.append(1)
            if req.method == "POST" and req.url.endswith("/chat")
            else None,
        )
        page.on("pageerror", lambda e: errors.append(e.name))
        with page.expect_response("**/api/v1/curriculum/chapters") as chapters:
            page.locator(".quick-tools button").filter(has_text="Giáo trình").click()
        item = chapters.value.json()["chapters"][0]["theory_units"][0]
        assert item["chunk_id"] == unit["chunk_id"]
        article = page.locator(".chapters article")
        expect(article).to_contain_text(unit["content"])
        expect(article).to_contain_text("Chưa đối chiếu số trang")
        link = article.locator("a.inline-source")
        expect(link).to_have_count(0)
        check_width(page)

        def search(phrase):
            box = page.get_by_role("textbox", name="Tìm giáo trình")
            box.fill(phrase)
            with page.expect_response(SEARCH) as response:
                box.press("Enter")
            assert parse_qs(urlsplit(response.value.url).query) == {
                "q": [phrase],
                "top_k": ["20"],
            }
            result = response.value.json()["results"][0]
            assert (
                result["chunk_id"] == unit["chunk_id"]
                and result["content"] == unit["content"]
            )
            expect(article).to_contain_text(unit["content"])

        search("tìm kiếm")
        expect(link).to_have_count(0)
        print("PASS actual local chapters and search, no invented page link")

        # Simulate future optional fields on the wire, never open the example URL.
        def enrich(route):
            res = route.fetch()
            data = res.json()
            data["results"][0].update(
                source_url="https://example.invalid/demo.pdf",
                license="DEMO",
                page=7,
                page_verified=True,
            )
            route.fulfill(response=res, json=data)

        page.route(SEARCH, enrich)
        page.set_viewport_size({"width": 390, "height": 844})
        page.emulate_media(color_scheme="dark")
        search("minh họa")
        expect(link).to_have_attribute(
            "href", "https://example.invalid/demo.pdf#page=7"
        )
        check_width(page)
        page.unroute(SEARCH, enrich)
        search("giao diện")
        expect(link).to_have_count(0)
        article.get_by_role("button", name="Hỏi về mục này").click()
        expect(page.locator(".composer textarea")).to_have_value(
            re.compile(re.escape(unit["content"]))
        )
        assert not posts and not errors
        print(
            "PASS mock page link on mobile, missing metadata clears it, ask opens draft without POST"
        )
        page.context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", type=Path, required=True)
    engine = parser.parse_args().engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    with (
        tempfile.TemporaryDirectory(dir=FRONT / "tests") as folder,
        sync_playwright() as pw,
    ):
        root = Path(folder)
        prepare(root, engine)
        browser = launch(pw)
        try:
            exercise(browser, root)
        finally:
            browser.close()
            gc.collect()
