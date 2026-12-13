"""Read a user-selected local PDF. Never copy, log or export its pages."""

import argparse
import gc
import json
import hashlib
import re
import secrets
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from portal_book import EXPECTED, audit
from portal_e2e import (
    FRONT,
    Backing,
    client,
    expect,
    launch,
    local_server,
    prepare,
    sync_playwright,
    check_width,
)


def run(b, root, book, pdf, shots):
    admin = ("ReadAdmin", secrets.token_urlsafe(20))
    student = ("ReadFirst", secrets.token_urlsafe(20))
    with local_server(
        root,
        Backing(),
        admin,
        student_web=True,
        loop="asyncio:SelectorEventLoop",
        textbook298=book,
    ) as site:
        p = client(b, site, student, register=True)
        p.set_default_timeout(12000)
        errors = []
        network = []
        p.on("pageerror", lambda e: errors.append(e.name))
        p.on("request", lambda r: network.append((r.method, urlsplit(r.url).path)))
        expect(p.locator(".overview")).to_be_visible()
        p.locator(".quick-tools button").filter(has_text="Giáo trình").click()
        expect(p.locator(".book-reader")).to_be_visible()
        reader_url = p.url
        assert not [r for r in network if "worker" in r[1]]
        guide = json.loads(
            (FRONT / "src/views/learning.json").read_text(encoding="utf-8-sig")
        )
        assert sum(len(c["sections"]) for c in guide["chapters"]) == 185
        for i, ch in enumerate(guide["chapters"]):
            p.locator(".book-chapters button").nth(i).click()
            expect(p.locator(".study-body")).to_have_text(ch["sections"][0]["study"])
            expect(p.locator(".study-example")).to_contain_text(
                ch["sections"][0]["example"]
            )
        p.locator(".book-chapters button").nth(1).click()
        note = p.get_by_label("Ghi chú riêng")
        note.fill("Ghi chú của tài khoản 1")
        p.get_by_role("button", name="Đánh dấu", exact=True).click()
        p.reload()
        expect(note).to_have_value("Ghi chú của tài khoản 1")
        p.get_by_role("button", name="Đã lưu", exact=True).click()
        expect(p.locator(".book-list button")).to_have_count(1)
        p.get_by_role("button", name="Xem theo chương").click()
        name = p.get_by_label("Tìm giáo trình")
        prompt = guide["chapters"][0]["sections"][0]["example"]
        name.fill(prompt)
        with p.expect_response("**/api/v1/curriculum/search?*"):
            name.press("Enter")
        expect(p.locator(".study-example")).to_contain_text(prompt)
        expect(p.locator(".book-card h2")).to_have_text(
            guide["chapters"][0]["sections"][0]["title"]
        )
        name.fill("co y gian tiep")
        name.press("Enter")
        card = p.locator(".book-card")
        expect(card.locator(".book-location")).to_contain_text("PDF 74")
        expect(card.locator(".study-body")).to_be_visible()
        expect(card.locator(".study-example")).to_be_visible()
        expect(card.locator(".book-controls").first).to_contain_text("2.4.1.2")
        check_width(p)
        if shots:
            p.screenshot(path=shots / "learning.png")
            card.evaluate("(el)=>el.scrollIntoView({block:'start'})")
            p.screenshot(path=shots / "section.png")
        card.locator(".book-location").click()
        file = p.locator(".pdf-local input[type=file]")
        file.set_input_files(
            {
                "name": "mismatch.pdf",
                "mimeType": "application/pdf",
                "buffer": b"%PDF-1.4\n",
            }
        )
        expect(p.locator(".pdf-local [role=alert]")).to_be_visible()
        expect(p.locator(".pdf-local canvas")).to_have_count(0)
        p.evaluate("""() => {
            const read = File.prototype.arrayBuffer;
            window.reads = 0;
            File.prototype.arrayBuffer = function(...args) {
                if (this.size === 32555958) window.reads++;
                return read.apply(this,args);
            };
        }""")
        before = len(network)
        file.set_input_files(pdf)
        canvas = p.locator(".pdf-local canvas")
        try:
            expect(canvas).to_have_attribute(
                "aria-label", "Trang PDF 74", timeout=18000
            )
        except Exception:
            print(
                "browser errors",
                errors,
                "requests",
                network[before:],
                "status",
                p.locator(".pdf-local").inner_text()[:200],
            )
            raise
        expect(p.locator(".pdf-focus")).to_be_visible()
        assert p.locator(".pdf-focus").evaluate("""el=>{
          const a=el.getBoundingClientRect(),b=el.parentElement.getBoundingClientRect();
          return a.width>5 && a.height>1 && a.top>=b.top-1 && a.bottom<=b.bottom+1
        }""")
        assert canvas.evaluate(
            """el=>{const ctx=el.getContext('2d');return ctx.getImageData(0,0,el.width,el.height).data.some((c,i)=>i%4===0&&c<125)}"""
        )
        count = p.evaluate("window.reads")
        print("Full file reads on select", count, flush=True)
        assert count == 1
        w = canvas.bounding_box()["width"]
        p.get_by_role("button", name="Phóng to").click()
        p.wait_for_function(
            "w=>document.querySelector('.pdf-local canvas')?.getBoundingClientRect().width>w*1.2",
            arg=w,
        )
        p.get_by_role("button", name="Thu nhỏ").click()
        p.get_by_role("button", name="Trang sau").click()
        expect(canvas).to_have_attribute("aria-label", "Trang PDF 75")
        expect(p.locator(".pdf-focus")).to_be_visible()
        p.get_by_role("button", name="Trang trước").click()
        expect(canvas).to_have_attribute("aria-label", "Trang PDF 74")
        num = p.get_by_label("Số trang PDF")
        num.fill("198")
        num.press("Enter")
        expect(canvas).to_have_attribute("aria-label", "Trang PDF 198")
        expect(card.locator(".book-controls").first).to_contain_text("Chương 5")
        expect(p.locator(".book-chapters [aria-current]")).to_contain_text("5")
        expect(p.locator(".book-list button[aria-current]")).to_have_count(1)
        expect(note).to_have_value("")
        num.fill("298")
        num.press("Enter")
        expect(canvas).to_have_attribute("aria-label", "Trang PDF 298")
        expect(p.get_by_role("button", name="Trang sau")).to_be_disabled()
        expect(card.get_by_role("button", name="Hỏi về mục này")).to_have_count(0)
        # The final page has no lesson. A link back to the previous lesson
        # must never open that unmapped page or attach its number to a note.
        p.get_by_role("button", name="Học liệu điện tử").click()
        expect(card.locator(".book-controls").first).to_contain_text("Chương 5")
        label = card.locator(".book-location").inner_text()
        related = {int(x) for x in re.findall(r"PDF (\d+)", label)}
        assert related and 298 not in related
        note.fill("Trang của mục trong chương 5")
        progress = p.evaluate("""() => Object.keys(localStorage)
          .filter(k => k.startsWith('vietlaw.reader.1.'))
          .map(k => JSON.parse(localStorage.getItem(k)))
          .find(s => s.notes[s.id] === 'Trang của mục trong chương 5')?.pdf""")
        assert progress in related
        card.locator(".book-location").click()
        expect(canvas).to_be_visible()
        actual = int(canvas.get_attribute("aria-label").split()[-1])
        print(
            "Unmapped PDF -> study -> linked page",
            actual,
            "allowed",
            sorted(related),
            flush=True,
        )
        assert actual in related
        num.fill("75")
        num.press("Enter")
        expect(canvas).to_have_attribute("aria-label", "Trang PDF 75")
        check_width(p)
        audit(p, "pdf on device")
        assert all(
            method == "GET" and path.startswith("/assets/")
            for method, path in network[before:]
        ), network[before:]
        assert not errors
        print(
            "PASS 185 sections, notes, highlight 74–75, zoom, page 298, PDF client only, assets",
            len(network[before:]),
            flush=True,
        )
        # Use real geometry and the real literal matcher. This answer is an
        # in-memory excerpt fixture and is never saved, printed or sent to AI.
        from VietLawAssist_Cloud_V2.backend.textbook298 import Textbook298

        candidate = Textbook298.open(args.book, enabled=True, mode="offline")
        material = candidate.select("cố ý gián tiếp")
        assert material
        found = None

        for meta, phrase in material:
            for match in re.finditer(r"[\wÀ-ỹ]+(?: +[\wÀ-ỹ]+){5,10}", phrase):
                text = match.group(0)
                result = candidate.trace(material, text + ".")
                if (
                    result["citations"]
                    and result["citations"][0]["section"] == "2.4.1.2"
                    and result["citations"][0]["spans"][0]["pdf"] == 75
                ):
                    found = result
                    break
            if found:
                break
        assert found and found["citations"]
        cite = found["citations"][0]
        target = cite["spans"][0]["pdf"]
        post = []

        def intercept(route):
            post.append(1)
            sid = route.request.post_data_json["session_id"]
            prov = {"session_id": sid, "textbook298": found, "answer_source": "llm"}
            records = [
                {"type": "provenance", "data": prov},
                {"type": "answer", "content": text + "."},
                {
                    "type": "telemetry",
                    "data": {
                        "final_provenance": prov,
                        "turn_id": 1,
                        "outcome": "answer",
                        "answer_source": "llm",
                    },
                },
            ]
            value = (
                "".join("data: " + json.dumps(s) + "\n\n" for s in records)
                + "data: [DONE]\n\n"
            )
            route.fulfill(body=value, content_type="text/event-stream")

        p.route("**/api/v1/chat", intercept)
        card.get_by_role("button", name="Hỏi về mục này").click()
        expect(p.locator(".composer textarea")).to_have_value(re.compile("2.4.1.2"))
        expect(p.locator(".book-reader canvas")).to_have_count(0)
        p.locator(".send").click()
        inline = p.locator(".answer-body a[href^='#cite-']")
        expect(inline).to_have_count(1)
        inline.click()
        panel = p.get_by_role("dialog")
        panel.get_by_role("button", name="Mở PDF cạnh lời giải").click()
        expect(panel.locator(".pdf-local canvas")).to_have_attribute(
            "aria-label", f"Trang PDF {target}"
        )
        expect(panel.locator(".pdf-focus").first).to_be_visible()
        bounds = panel.bounding_box()
        answer_bounds = p.locator(".answer-body").bounding_box()
        assert answer_bounds["x"] + answer_bounds["width"] <= bounds["x"] + 1
        assert p.locator(".pdf-local canvas").count() == 1
        assert (
            abs(bounds["x"] + bounds["width"] - p.viewport_size["width"]) < 2
            and bounds["width"] <= p.viewport_size["width"] * 0.6
        )
        assert (
            panel.locator("mark").inner_text()
            == (text + ".")[cite["answer_start"] : cite["answer_end"]]
        )
        panel.get_by_role("button", name="Về nhận định").click()
        expect(inline).to_be_focused()
        assert len(post) == 1
        print(
            "PASS simulated response, actual local match and PDF sidebar, return focus",
            target,
            flush=True,
        )
        p.goto(reader_url)
        p.get_by_role("button", name="Đọc giáo trình nguyên bản").click()
        expect(file).to_be_visible()
        expect(p.locator(".pdf-local")).to_contain_text("trang 75")

        def replay(route):
            row = dict(
                query="Thử nguồn",
                answer=text + ".",
                mode="GENERAL_THEORY",
                telemetry=dict(
                    turn_id=1,
                    outcome="answer",
                    answer_source="llm",
                    final_provenance=dict(
                        textbook298={**found, "mode": "private_modal"}
                    ),
                ),
            )
            route.fulfill(
                json=dict(
                    id=46,
                    session_id="sess_" + "6" * 64,
                    title="Mở lại bài",
                    last_turn_id=1,
                    turns=[row],
                )
            )

        p.route("**/api/v1/conversations/46", replay)
        p.goto(site + "/solve?review=46")
        expect(inline).to_have_count(1)
        inline.click()
        panel.get_by_role("button", name="Mở PDF cạnh lời giải").click()
        expect(panel.locator("input[type=file]")).to_be_visible()
        # Count full-file reads and PDF workers across the drawer, the lesson
        # and both view switches. Track counts only, never document bytes.
        p.evaluate("""() => {
            window.readerCounts = {reads: 0, opens: 0, closes: 0};
            const read = File.prototype.arrayBuffer;
            File.prototype.arrayBuffer = function(...args) {
                if (this.size === 32555958) window.readerCounts.reads++;
                return read.apply(this,args);
            };
            const WorkerBase = window.Worker;
            window.Worker = class extends WorkerBase {
                constructor(...args) {
                    super(...args);
                    this.pdf = String(args[0]).includes("pdf.worker");
                    if (this.pdf) window.readerCounts.opens++;
                }
                terminate() {
                    if (this.pdf) window.readerCounts.closes++;
                    return super.terminate();
                }
            };
        }""")
        panel.locator("input[type=file]").set_input_files(pdf)
        expect(panel.locator(".pdf-focus").first).to_be_visible(timeout=18000)
        audit(p, "saved citation")
        styles = "nodes => nodes.map(el=>el.style.cssText)"
        expected_boxes = panel.locator(".pdf-focus").evaluate_all(styles)
        assert expected_boxes and target == 75
        panel.get_by_role("button", name="Mở mục 2.4.1.2 trong học liệu").click()
        expect(card.locator(".book-controls").first).to_contain_text("2.4.1.2")
        expect(card.locator(".study-body")).to_be_visible()
        print(
            "Expected PDF",
            target,
            "lesson locator",
            card.locator(".book-location").text_content(),
            flush=True,
        )
        card.locator(".book-location").click()
        expect(canvas).to_have_attribute("aria-label", f"Trang PDF {target}")
        expect(card.locator(".pdf-focus").first).to_be_visible()
        assert card.locator(".pdf-focus").evaluate_all(styles) == expected_boxes
        p.get_by_role("button", name="Học liệu điện tử").click()
        expect(card.locator(".book-location")).to_contain_text("PDF 75")
        p.get_by_role("button", name="Đọc giáo trình nguyên bản").click()
        expect(canvas).to_have_attribute("aria-label", "Trang PDF 75")
        expect(card.locator(".pdf-focus").first).to_be_visible()
        assert card.locator(".pdf-focus").evaluate_all(styles) == expected_boxes
        print(
            "PASS exact PDF page and same highlight via sidebar, lesson link and mode switch"
        )
        counts = p.evaluate("window.readerCounts")
        print("Reader session after view switches", counts, flush=True)
        assert counts == {"reads": 1, "opens": 1, "closes": 0}
        card.get_by_role("button", name="Đóng tệp").click()
        expect(card.locator("input[type=file]")).to_be_visible()
        expect(card.locator("canvas")).to_have_count(0)
        p.wait_for_function("window.readerCounts.closes===1")
        print("PASS close unloads PDF and releases worker")
        p.get_by_role("button", name="Trở về lời giải", exact=True).click()
        expect(inline).to_be_focused()
        assert len(post) == 1 and not errors
        print(
            "PASS restored synthetic private_modal trace, local PDF, exact lesson and return to claim",
            flush=True,
        )
        p.locator("#account-strip button").click()
        p.goto(site + "/register")
        password = secrets.token_urlsafe(24)
        for field, value in (
            ("username", "ReadNext"),
            ("password", password),
            ("confirm", password),
        ):
            p.locator("input[name=" + field + "]").fill(value)
        p.locator("form button[type=submit]").first.click()
        expect(p.locator(".overview")).to_contain_text("ReadNext")
        p.locator(".quick-tools button").filter(has_text="Giáo trình").click()
        expect(note).to_have_value("")
        p.get_by_role("button", name="Đã lưu", exact=True).click()
        expect(p.locator(".book-list button")).to_have_count(0)
        expect(p.locator(".book-reader")).to_contain_text("Chưa có mục đã lưu")
        print("PASS separate account, no stored PDF and exact reading progress")
        p.context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for k in ("engine-root", "pdf", "book"):
        parser.add_argument("--" + k, required=True, type=Path)
    parser.add_argument("--shots", type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(args.engine_root.resolve(strict=True)))
    from VietLawAssist_Cloud_V2.backend.textbook298 import Textbook298

    assert hashlib.sha256(args.book.read_bytes()).hexdigest() == EXPECTED
    assert (
        hashlib.sha256(args.pdf.read_bytes()).hexdigest()
        == "021d8ee053e1ddbbd077003b5ee0f1f6abb8880d5a6f984b4f1a948a2ab2c5ff"
    )
    book = Textbook298.open(args.book, enabled=True)
    if args.shots:
        args.shots.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as d, sync_playwright() as pw:
        root = Path(d)
        prepare(root, args.engine_root)
        b = launch(pw)
        try:
            run(b, root, book, args.pdf, args.shots)
        except Exception as exc:
            import traceback

            traceback.clear_frames(exc.__traceback__)
            raise
        finally:
            b.close()
            gc.collect()
