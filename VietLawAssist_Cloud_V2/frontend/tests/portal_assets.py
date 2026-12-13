"""Measure first load, reload and a chat without disabling browser HTTP caching."""

import argparse
import gc
from pathlib import Path
import secrets
import sys
import tempfile
from urllib.parse import urlsplit

from portal_e2e import (
    FRONT,
    Backing,
    expect,
    launch,
    local_server,
    prepare,
    sync_playwright,
)


def measure(page, name):
    page.evaluate("document.fonts.ready")
    items = page.evaluate("""() => performance.getEntriesByType('resource').filter(
        row => new URL(row.name).pathname.startsWith('/assets/')
    ).map(({name,transferSize,encodedBodySize,decodedBodySize}) =>
        ({file:new URL(name).pathname.split('/').pop(),wire:transferSize,
          encoded:encodedBodySize,decoded:decodedBodySize}))""")
    print(
        name,
        "assets",
        len(items),
        "transfer",
        sum(it["wire"] for it in items),
        "encoded",
        sum(it["encoded"] for it in items),
        "decoded",
        sum(it["decoded"] for it in items),
    )
    return items


def exercise(browser, site, require_compression):
    # context.route disables Chromium's HTTP cache. The server uses a local
    # origin, a temporary self-signed certificate and no third-party assets.
    ctx = browser.new_context(
        ignore_https_errors=True,
        service_workers="block",
        viewport={"width": 1366, "height": 768},
    )
    try:
        page = ctx.new_page()
        origins = set()
        page.on("request", lambda r: origins.add(urlsplit(r.url).netloc))
        page.goto(site + "/register")
        private = secrets.token_urlsafe(24)
        for field, value in (
            ("username", "StudentAsset01"),
            ("password", private),
            ("confirm", private),
        ):
            page.locator("input[name=" + field + "]").fill(value)
        page.locator("form button[type=submit]").first.click()
        expect(page.locator(".overview")).to_be_visible()
        initial = measure(page, "initial")
        assert not any(
            "LegalMarkdownBody" in asset["file"] or asset["file"].endswith(".woff2")
            for asset in initial
        )
        js_css = [asset for asset in initial if asset["file"].endswith((".js", ".css"))]
        assert len(js_css) >= 2 and all(a["wire"] > 0 for a in js_css)
        page.reload()
        expect(page.locator(".overview")).to_be_visible()
        loaded = measure(page, "reload")
        assert {x["file"] for x in loaded} == {x["file"] for x in initial}
        assert all(x["wire"] == 0 for x in loaded), loaded
        page.get_by_role("button", name="Giải đề mới").click()
        page.locator(".composer textarea").fill("Bạn đang sử dụng mô hình nào?")
        page.locator(".send").click()
        expect(page.locator(".answer-body .legal")).to_have_count(1)
        after = measure(page, "chat")
        renderer = [a for a in after if a["file"].startswith("LegalMarkdownBody-")]
        assert any(asset["file"].endswith(".js") for asset in renderer)
        assert origins == {urlsplit(site).netloc}
        for url in ("/dashboard", "/api/v1/me", "/api/v1/conversations"):
            response = page.request.get(site + url)
            assert response.status == 200 and "no-store" in response.headers.get(
                "cache-control", ""
            )
        for item in js_css + renderer:
            path = "/assets/" + item["file"]
            response = page.request.get(site + path)
            assert (
                response.status == 200
                and response.body() == (FRONT / "dist" / path[1:]).read_bytes()
            )
            assert "private" in response.headers.get("cache-control", "")
            assert "immutable" in response.headers.get("cache-control", "")
            if require_compression:
                assert response.headers.get("content-encoding") in ("gzip", "br")
                assert "accept-encoding" in response.headers.get("vary", "").lower()
                assert 0 < item["encoded"] < item["decoded"]
                original = page.request.get(
                    site + path, headers={"Accept-Encoding": "gzip;q=0, identity"}
                )
                assert not original.headers.get("content-encoding")
                assert original.body() == response.body()
        print(
            "PASS cached assets, uncached account responses and exact bytes for the renderer and shell"
        )
    finally:
        ctx.close()


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--engine-root", required=True, type=Path)
    args.add_argument("--require-compression", action="store_true")
    options = args.parse_args()
    engine = options.engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    with (
        tempfile.TemporaryDirectory(dir=FRONT / "tests") as folder,
        sync_playwright() as pw,
    ):
        root = Path(folder)
        prepare(root, engine)
        browser = launch(pw)
        try:
            with local_server(
                root,
                Backing(),
                ("DemoStaff", secrets.token_urlsafe(24)),
                student_web=True,
                loop="asyncio:SelectorEventLoop",
            ) as site:
                exercise(browser, site, options.require_compression)
        finally:
            browser.close()
            gc.collect()
