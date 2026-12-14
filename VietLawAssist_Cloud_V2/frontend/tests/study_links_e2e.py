"""Verify the authored study note drawer and citation navigation in local Chromium."""
import json
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from answer_document_e2e import app
from browser_support import launch


NOTE_ID = "F-LEARNING:section:2.3.1"
TITLE = "Quan hệ pháp luật"
PASSAGE = "Quan hệ pháp luật gồm chủ thể, khách thể và nội dung quyền, nghĩa vụ."
PROMPT = "Giải thích chủ thể và khách thể của quan hệ pháp luật."


def reply(route):
    note = {"doc_id": NOTE_ID, "article_id": NOTE_ID, "doc_type": "textbook",
            "title": TITLE, "content": PASSAGE}
    provenance = {
        "session_id": "sess_authored_study_link", "mode": "GENERAL_THEORY",
        "textbook_hits": [note], "verified_parts": {"textbook_ids": [NOTE_ID]},
    }
    events = [
        {"type": "provenance", "data": provenance},
        {"type": "answer", "content": f"Đối chiếu **{NOTE_ID}** về chủ thể và khách thể."},
        {"type": "telemetry", "data": {"outcome": "answer", "mode": "GENERAL_THEORY",
                                       "turn_id": "authored-study-link", "final_provenance": provenance}},
    ]
    body = "".join("data: " + json.dumps(event, ensure_ascii=False) + "\n\n" for event in events)
    route.fulfill(body=body + "data: [DONE]\n\n", content_type="text/event-stream")


def run(browser, origin):
    with browser.new_context(viewport={"width": 390, "height": 844}) as context:
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def local_only(route):
            if urlsplit(route.request.url).hostname != "127.0.0.1":
                route.abort()
            else:
                route.continue_()

        context.route("**/*", local_only)
        page.route("**/health", lambda r: r.fulfill(json={"features": {}}))
        page.route("**/health/ready", lambda r: r.fulfill(json={"ready": True}))
        page.route("**/api/v1/chat", reply)
        page.goto(origin, wait_until="domcontentloaded")
        page.get_by_label("Đề bài hoặc câu hỏi", exact=True).fill(PROMPT)
        page.locator(".composer .send").click()

        marker = page.locator(".answer-body a[href^='#cite-']")
        expect(marker).to_have_count(1)
        marker.click()
        dialog = page.get_by_role("dialog", name="Học liệu F-LEARNING")
        expect(dialog).to_be_visible()
        expect(dialog).to_contain_text("Mục 2.3.1 · " + TITLE)
        expect(dialog).to_contain_text(PASSAGE)
        expect(dialog).to_contain_text("Học liệu dùng để giải thích lý luận.")
        assert page.evaluate("document.body.scrollWidth <= innerWidth")
        dialog.get_by_role("button", name="Về trích dẫn").click()
        expect(dialog).to_have_count(0)
        expect(marker).to_be_focused()

        page.reload(wait_until="domcontentloaded")
        marker.click()
        expect(dialog).to_contain_text(PASSAGE)
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        assert not errors, errors


if __name__ == "__main__":
    with app("index.html") as origin, sync_playwright() as playwright:
        with launch(playwright) as browser:
            run(browser, origin)
    print("PASS authored study note, saved answer, focus return, 390px", flush=True)
