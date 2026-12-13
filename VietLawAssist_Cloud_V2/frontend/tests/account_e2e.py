"""Version 1.2 account contract tests. Synthetic cross-page content, never access the pilot."""
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from browser_support import launch
from study_e2e import app, ORIGIN, check_width, SHOTS

def account(browser, admin=False):
    ctx=browser.new_context(viewport={"width":1366,"height":800},color_scheme="dark" if admin else "light")
    page=ctx.new_page()
    page.set_default_timeout(5000)
    page.set_default_navigation_timeout(30000)
    errors, feedback, ops=[], [], []
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.add_init_script("""document.addEventListener('DOMContentLoaded',()=>{},false);
      localStorage.setItem("vietlaw_cloud_v2_sessions_v3_mock",JSON.stringify({activeId:"old",sessions:[{id:"old",title:"Dữ liệu khác",turns:[]}]}))""")
    def shell(route):
        response=route.fetch()
        route.fulfill(response=response,body=response.text().replace('<div id="root">',
          '<div id="account-strip"><a href="/dashboard">Tổng quan</a><form method="post" action="/auth/logout"><button>Đăng xuất</button></form></div><div id="root">'))
    page.route("**/solve*",shell)
    def serve(pattern,body): page.route(pattern,lambda route:route.fulfill(json=body))
    serve("**/health",{"features":{"account_history":True,"admin_portal":True,"feedback":True,"session_status":True}})
    serve("**/health/ready",{"ready":False,"corpus_db":{"ok":True},"sessions_db":{"ok":True},"cloud_llm":{"ready":False,"detail":"Qwen chạy theo yêu cầu."}})
    serve("**/api/v1/me",{"username":"demo","role":"admin" if admin else "student","retention_days":30})
    meta={"id":5,"title":"Bài di sản","session_id":"sess_demo","updated_at":"2026-12-13T01:00:00Z","expires_at":"2027-01-12T01:00:00Z","last_turn_id":14}
    item={"query":"Câu 1","answer":"## Kết quả\n\nTheo khoản 1 Điều 651 BLDS 2015.\n\n| Người hưởng | Số tiền |\n|---|---|\n| An | 90 |","mode":"CIVIL_INHERIT",
        "telemetry":{"turn_id":14,"outcome":"answer","warnings":["Kết quả cần đối chiếu với di chúc."],"as_of":"2026-12-13",
           "final_provenance":{"verified_parts":{"source_ids":["BLDS2015_651"]},"statutory_hits":[{"doc_type":"article","article_id":"BLDS2015_651","law_code":"BLDS2015","article_number":651,"title":"Thừa kế theo pháp luật","verification_source":"https://vbpl.vn/"}]}}}
    def messages(route):
        if route.request.method=="DELETE":
            ops.append("delete")
            route.fulfill(json={"ok":True})
        else: route.fulfill(json={**meta,"turns":[item]})
    page.route("**/api/v1/conversations/5",messages)
    page.route("**/api/v1/conversations",lambda r:r.fulfill(json={"items":[] if "delete" in ops else [meta]}))
    def report(route):
        feedback.append(route.request.post_data_json)
        route.fulfill(json={"ok":True})
    page.route("**/api/v1/feedback",report)
    def op(route):
        ops.append(route.request.url.split("/")[-1])
        assert route.request.method=="POST"
        route.fulfill(json={"ok":True})
    page.route("**/api/v1/admin/accounts/*/*",op)
    def stats(route):
        assert admin
        route.fulfill(json={"accounts":[{"id":"pilot1","username":"sv1","locked":ops[-1:]==["lock"]}],
           "stats":{"requests":9,"errors":1,"warnings":2,"p95_ms":54000,"articles":713,"textbooks":0},
           "research":[{"title":"FTS","status":"live","description":"Tìm kiếm toàn văn"}],
           "experiments":[{"title":"Đo trên tập mở","status":"research","description":"Bản thử, 8 câu"}],
           "reports":[{"id":2,"created_at":"2026-12-13T01:00:00Z","message":"Xem lại câu này","query":"Đề chia sẻ","answer":"Phần đã chia sẻ"}]})
    page.route("**/api/v1/admin/overview",stats)
    button=lambda name:page.get_by_role("button",name=name,exact=True)
    page.goto(ORIGIN+"/solve?"+("admin=1" if admin else "overview=1"),wait_until="domcontentloaded")
    SHOTS.mkdir(parents=True,exist_ok=True)
    if admin:
        expect(page.locator("body")).to_contain_text("Tìm kiếm toàn văn")
        expect(page.locator("body")).to_contain_text("Đo trên tập mở")
        expect(page.locator("body")).to_contain_text("Xem lại câu này")
        expect(page.locator(".composer")).to_have_count(0)
        page.on("dialog",lambda dialog:dialog.accept())
        for name in ("Khóa","Mở khóa","Thu hồi phiên"):
            button(name).click()
        expect(page.get_by_role("status").filter(has_text="Đã thu hồi")).to_contain_text("sv1")
        expect(button("Thu hồi phiên")).to_be_enabled()
        assert ops==["lock","unlock","revoke"]
        page.screenshot(path=SHOTS/"admin-dark.png")
        page.set_viewport_size({"width":390,"height":844})
        check_width(page)
        assert not errors,errors
        ctx.close()
        print("PASS admin stats, research, consent-only report and three operations")
        return
    expect(page.locator(".overview")).to_contain_text("Bài di sản")
    expect(page.locator(".overview")).to_contain_text("30 ngày")
    expect(page.locator(".overview .example")).to_have_count(8)
    expect(page.locator("body")).not_to_contain_text("Dữ liệu khác")
    expect(page.locator(".health")).to_contain_text("Theo yêu cầu")
    page.screenshot(path=SHOTS/"overview.png")
    page.locator(".overview").get_by_text("Bài di sản",exact=True).click()
    expect(page.locator(".answer-body table")).to_contain_text("An")
    expect(page.locator(".review-note")).to_contain_text("Kết quả cần đối chiếu với di chúc.")
    expect(page.locator(".composer")).to_be_visible()
    expect(page.locator(".sources a")).to_have_attribute("href","https://vbpl.vn/")
    assert "Bài di sản" not in page.evaluate("JSON.stringify(localStorage)")
    page.reload()
    expect(page.locator(".answer-body table")).to_contain_text("An")
    page.set_viewport_size({"width":390,"height":844})
    check_width(page)
    citation=page.locator('.answer-body a[href^="#cite-"]').first
    citation.click()
    expect(page.get_by_role("dialog")).to_contain_text("Khoản được trích dẫn")
    page.keyboard.press("Escape")
    page.locator(".backrefs button").first.click()
    expect(citation).to_be_focused()
    button("Báo lỗi lời giải").click()
    expect(page.locator(".feedback input[type=checkbox]")).not_to_be_checked()
    page.locator(".feedback textarea").fill("Xem căn cứ")
    button("Gửi phản hồi").click()
    expect(page.locator(".actions")).to_contain_text("Đã phản hồi")
    assert feedback==[{"conversation_id":5,"turn_id":14,"last_turn_id":14,"turn_index":0,"message":"Xem căn cứ","share_content":False}],feedback
    page.reload()
    button("Báo lỗi lời giải").click()
    page.locator(".feedback input[type=checkbox]").check()
    page.locator(".feedback textarea").fill("Cho phép xem lượt này")
    button("Gửi phản hồi").click()
    expect(page.locator(".actions")).to_contain_text("Đã phản hồi")
    assert feedback[-1]["share_content"] is True
    field = page.locator(".composer textarea")
    unload = "() => !window.dispatchEvent(new Event('beforeunload', {cancelable:true}))"
    assert not page.evaluate(unload)
    field.fill("Nháp trước khi rời trang")
    assert page.evaluate(unload), "Missing warning on portal draft reload"
    expect(page.locator(".composer")).to_contain_text("Nháp chỉ giữ trong tab")
    assert "Nháp trước khi rời trang" not in page.evaluate("JSON.stringify([localStorage,sessionStorage])")
    field.fill("")
    assert not page.evaluate(unload)
    field.fill("Bổ sung")
    with page.expect_request("**/api/v1/chat") as request: page.locator(".composer .send").click()
    assert request.value.post_data_json["session_id"]=="sess_demo"
    assert request.value.post_data_json["messages"][1]["content"]==item["answer"]
    expect(page.locator(".answer-body")).to_have_count(2)
    page.set_viewport_size({"width":1366,"height":768})
    page.locator(".session.active .icon").click()
    button("Xóa bài").click()
    button("Xác nhận xóa").click()
    expect(page.locator(".turn")).to_have_count(0)
    assert ops==["delete"]
    page.goto(ORIGIN+"/solve?admin=1")
    expect(page.locator("body")).not_to_contain_text("Đề chia sẻ")
    expect(page.locator(".overview")).to_be_visible()
    assert not errors,errors
    ctx.close()
    print("PASS full history, source both ways, privacy, feedback, follow-up, delete and roles")

if __name__=="__main__":
    with app(),sync_playwright() as driver:
        browser=launch(driver)
        try:
            account(browser)
            account(browser,True)
        finally:
            browser.close()
