"""Exercise the static eight-answer reader with the browser offline."""

from io import BytesIO
from pathlib import Path
from pypdf import PdfReader

from portal_audit import audit
from portal_e2e import FRONT, check_width, expect, launch, sync_playwright

READER = FRONT.parents[1] / "docs/product-v2/VietLaw-loi-giai.html"


def run(browser, width, theme):
    ctx = browser.new_context(
        viewport={"width": width, "height": 800}, color_scheme=theme, offline=True
    )
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on(
        "request",
        lambda r: errors.append(r.url) if not r.url.startswith("file:") else None,
    )
    page.on(
        "console", lambda m: errors.append(m.text[:210]) if m.type == "error" else None
    )
    page.goto(READER.as_uri())
    page.set_default_timeout(3500)
    page.evaluate("document.fonts.ready")
    assert not errors, errors
    expect(page.locator("#print")).to_be_visible()
    check_width(page)
    page.locator('nav a[href="#bai7"]').click()
    page.locator("#bai7 .response>summary").click()
    expect(page.locator("#bai7 td").filter(has_text="400,000,000")).to_have_count(2)
    page.locator("#bai7 .answer a").first.click()
    expect(page.locator(".source:target details")).to_have_attribute("open", "")
    page.locator(".source:target a").first.click()
    expect(page.locator(".answer a:target")).to_have_count(1)
    page.evaluate("()=>document.querySelectorAll('details').forEach(d=>d.open=true)")
    check_width(page)
    assert page.evaluate("""()=>{
        const ids=[...document.querySelectorAll('[id]')].map(n=>n.id);
        const refs=[...document.querySelectorAll('.answer a')];
        return new Set(ids).size===ids.length && refs.length>20 &&
        refs.every(a=>document.querySelector(a.hash)?.querySelector('a[href="#'+a.id+'"]'))
        && [...document.links].every(a=>a.getAttribute('href').startsWith('#')?ids.includes(a.hash.slice(1)):['vbpl.vn','datafiles.chinhphu.vn'].includes(a.hostname));
    }""")
    print(
        "source and back links",
        page.locator(".answer a").count(),
        page.locator(".source").count(),
    )
    if width in (1366, 360):
        audit(page, "offline reader " + theme)
    if width == 1366:
        page.evaluate(
            "()=>document.querySelectorAll('details').forEach(d=>d.open=false)"
        )
        pdf = PdfReader(BytesIO(page.pdf(format="A4")))
        pages = [p.extract_text() for p in pdf.pages]
        print(len(pages), [len(p) for p in pages])
        doc = " ".join(" ".join(pages).split())
        for title in page.locator(".problem").all_text_contents():
            assert title[:22] in doc, title[:22]
        assert all(
            t in doc
            for t in [
                "400,000,000",
                "Điều 119",
                "Điều 173",
                "Chế tài",
                "Câu trả lời có thể chưa chính xác",
            ]
        )
        assert "\ufffd" not in doc
        expect(page.locator("details[open]")).to_have_count(0)
    assert not errors, errors
    ctx.close()
    print("PASS", width, theme)


if __name__ == "__main__":
    with sync_playwright() as driver:
        b = launch(driver)
        try:
            for width, theme in [
                (1366, "light"),
                (360, "dark"),
                (320, "light"),
                (768, "dark"),
            ]:
                run(b, width, theme)
        finally:
            b.close()
