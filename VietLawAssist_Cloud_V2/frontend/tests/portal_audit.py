"""Check access screens and export a reopened answer with a disposable HTTPS portal."""

import argparse
import hashlib
import secrets
import sys
import tempfile
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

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
from pypdf import PdfReader


def audit(page, label):
    page.evaluate("document.fonts.ready")
    if not page.evaluate("typeof axe==='object'"):
        page.evaluate(
            "() => { "
            + (FRONT / "node_modules/axe-audit.js").read_text(encoding="utf-8-sig")
            + "\n }"
        )
    page.wait_for_function(
        "!document.documentElement.classList.contains('theme-switching')"
    )
    problems = page.evaluate(
        """async()=>{const r=await axe.run({runOnly:{type:"tag",values:["wcag2a","wcag2aa","wcag21a","wcag21aa","wcag22aa"]}});return r.violations.map(v=>[v.id,v.nodes.length,v.nodes[0].target,v.nodes[0].failureSummary.slice(0,185)])}"""
    )
    assert not problems, (label, problems)
    print("PASS axe", label)


def go(browser, origin):
    ctx = browser.new_context(
        ignore_https_errors=True,
        viewport={"width": 1366, "height": 768},
        color_scheme="light",
        reduced_motion="reduce",
    )
    ctx.route(
        "**/*",
        lambda r: r.continue_()
        if r.request.url.startswith(origin + "/")
        else r.abort(),
    )
    page = ctx.new_page()
    page.set_default_timeout(12000)
    for path in ["/", "/login", "/register"]:
        reply = page.goto(origin + path)
        print("html", path, reply.status, hashlib.sha256(reply.body()).hexdigest()[:15])
        for scheme, width, height in [("light", 1366, 768), ("dark", 390, 844)]:
            page.set_viewport_size({"width": width, "height": height})
            page.emulate_media(color_scheme=scheme)
            check_width(page)
            audit(page, path + scheme)
            if path == "/":
                expect(page.locator(".topics span")).to_have_count(8)
                page.screenshot(
                    path=(FRONT.parents[1] / "docs/product-v2/screens")
                    / ("intro-" + scheme + ".png"),
                    full_page=True,
                )
    ctx.close()
    p = client(
        browser, origin, ("TestStudent", secrets.token_urlsafe(24)), register=True
    )
    expect(p.locator(".overview .example")).to_have_count(8)
    audit(p, "overview")
    p.locator(".quick-tools button").filter(has_text="Giáo trình").click()
    expect(p.locator(".open-reader .read-page")).to_be_visible()
    audit(p, "reader")
    p.locator(".desktop").get_by_role("button", name="Tổng quan", exact=True).click()
    p.get_by_role("button", name="Giải đề mới").click()
    p.locator(".composer textarea").fill("Bạn được phát triển từ mô hình gì?")
    p.locator(".send").click()
    expect(p.locator(".answer-body .legal")).to_contain_text("Qwen")
    p.wait_for_url("**/solve?review=*")
    p.reload(wait_until="domcontentloaded")
    expect(p.locator(".answer-body .legal")).to_contain_text("Qwen")
    audit(p, "reopened")
    with p.expect_download() as result:
        p.get_by_role("button", name="Tải Word").click()
    with ZipFile(result.value.path()) as doc:
        body = doc.read("word/document.xml").decode()
        assert "Qwen" in body and "VietLaw" in body and "nhóm phát triển" in body
    p.evaluate("window.print=()=>window.sentToPrinter=true")
    p.get_by_role("button", name="In hoặc lưu PDF").click()
    p.wait_for_function("window.sentToPrinter")
    pdf = PdfReader(BytesIO(p.pdf(prefer_css_page_size=True)))
    content = " ".join(row.extract_text() for row in pdf.pages)
    assert "Qwen" in content and "VietLaw" in content and "Đăng xuất" not in content, (
        content[:100]
    )
    p.evaluate("window.dispatchEvent(new Event('afterprint'))")
    print("PASS DOCX + PDF from reopened portal data")
    p.locator(".answer-action-buttons").last.wait_for()
    p.get_by_role("button", name="Báo lỗi lời giải").click()
    audit(p, "feedback")
    p.context.close()
    staff = client(browser, origin, admin, mobile=True)
    expect(staff.locator(".admin-page .admin-row")).to_have_count(1)
    check_width(staff)
    audit(staff, "admin-mobile")
    staff.set_viewport_size({"width": 1366, "height": 768})
    staff.emulate_media(color_scheme="light")
    audit(staff, "admin-desktop")
    staff.context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", type=Path, required=True)
    engine = parser.parse_args().engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    with (
        tempfile.TemporaryDirectory(dir=FRONT / "tests") as d,
        sync_playwright() as driver,
    ):
        root = Path(d)
        prepare(root, engine)
        admin = ("AuditAdmin", secrets.token_urlsafe(24))
        browser = launch(driver)
        try:
            with local_server(root, Backing(), admin) as origin:
                go(browser, origin)
        finally:
            browser.close()
