"""Synthetic accounts only. Exercise readiness, scope and recovery on loopback."""
import re
from playwright.sync_api import sync_playwright, expect
from browser_support import launch
from study_e2e import app, ORIGIN, check_width

def lifecycle(browser):
    page = browser.new_page(viewport={"width": 1366, "height": 768}, color_scheme="dark")
    health, posted = [], []
    page.on("request", lambda req: posted.append(req.post_data_json) if req.url.endswith("/api/v1/chat") else None)
    page.route("**/health", lambda route: health.append(route))
    page.goto(ORIGIN, wait_until="domcontentloaded",timeout=30000)
    page.set_default_timeout(5000)
    field = page.locator(".composer textarea")
    field.fill("[broken] Kiểm tra Điều 644")
    field.press("Enter")
    expect(page.locator(".send")).to_be_disabled(timeout=1200)
    assert not posted and health, "Sent before capabilities"
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    page.emulate_media(color_scheme="light")
    expect(page.locator("html")).to_have_attribute("data-theme", "light")
    for pending in health[:-1]: pending.fulfill(json={"features":{}})
    health[-1].fulfill(json={"features":{"session_status":True,"feedback":False}})
    page.locator(".send").click()
    check=page.get_by_text("Kiểm tra lượt trên máy chủ", exact=True)
    expect(check).to_be_visible()
    assert len(posted)==1 and re.fullmatch("sess_[a-f0-9]{64}",posted[0]["session_id"])
    page.route("**/api/v1/chat/session/*/status", lambda route:route.fulfill(status=503,json={}))
    check.click()
    expect(page.get_by_text("Không đọc được trạng thái",exact=False)).to_be_visible()
    expect(page.locator(".send")).to_be_disabled()
    assert len(posted)==1
    page.get_by_role("button",name="Bài mới",exact=True).click()
    field.fill("Chia di sản theo Điều 644")
    field.press("Enter")
    expect(page.locator(".answer-body")).to_be_visible()
    expect(page.get_by_role("button",name="Hữu ích")).to_have_count(0)
    page.set_viewport_size({"width":390,"height":844})
    check_width(page)
    page.close()
    print("PASS slow health, status outage, single POST, hidden feedback, automatic theme")

def expired(browser):
    page = browser.new_page()
    page.route("**/health",lambda route:route.fulfill(status=401,json={}))
    page.goto(ORIGIN)
    page.locator(".composer textarea").fill("Bài đang soạn")
    expect(page.locator('a[href="/login"]')).to_be_visible()
    expect(page.locator(".send")).to_be_disabled()
    page.close()
    print("PASS expired account")

if __name__=="__main__":
    with app(),sync_playwright() as driver:
        browser=launch(driver)
        try:
            lifecycle(browser)
            expired(browser)
        finally:
            browser.close()
