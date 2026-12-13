"""Failure injection for the student client. Uses disposable browser contexts."""
import json
from playwright.sync_api import sync_playwright, expect
from browser_support import launch
from study_e2e import app, ORIGIN, capture, check_width

def exercise(browser):
    ctx=browser.new_context(viewport={"width":1366,"height":768})
    errors=[]
    page=ctx.new_page()
    page.on("dialog",lambda dialog:dialog.accept())
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.on("console",lambda m:errors.append(m.text) if m.type=="error" and "Failed to load resource" not in m.text else None)
    page.set_default_timeout(6000)
    page.goto(ORIGIN,timeout=30000)
    field=page.get_by_label("Đề bài hoặc câu hỏi",exact=True)
    button=lambda name:page.get_by_role("button",name=name,exact=True)
    new=lambda:button("Bài mới").click()
    requests=[]
    page.on("request",lambda r:requests.append(r.post_data_json) if r.url.endswith("/api/v1/chat") else None)
    def send(q):
        field.fill(q)
        field.press("Enter")
    send("[slow] Lượt cũ")
    expect(page.locator(".waiting")).to_be_visible()
    page.locator(".composer").evaluate("e=>{e.requestSubmit();e.requestSubmit()}")
    assert len(requests)==1
    new()
    send("So sánh quy phạm và quan hệ")
    expect(page.locator(".answer-body")).to_contain_text("Bảng so sánh")
    expect(page.locator(".session i")).to_have_count(0)
    assert len(requests)==2
    expect(page.locator(".answer-body")).to_have_count(1)
    expect(page.locator(".answer-body")).to_contain_text("Bảng so sánh")
    page.get_by_title("[slow] Lượt cũ",exact=True).click()
    expect(page.locator(".answer-body")).to_contain_text("Khái niệm")
    new()
    send("[slow] Lượt ngắt")
    button("Ngắt nhận").click()
    expect(page.get_by_role("alert")).to_contain_text("trình duyệt")
    expect(field).to_have_value("[slow] Lượt ngắt")
    assert len(requests)==3
    button("Thử lại").click()
    expect(page.locator(".answer-body")).to_be_visible()
    assert len(requests)==4 and requests[-1]["messages"]==[]
    print("PASS switch while streaming, duplicate submission, cancel and explicit retry")
    for prefix,expected in [
        ("409","thay đổi"),("422","không hợp lệ"),("429","3 giây"),("500","500"),
        ("503","503"),("expired","hết hạn"),("broken","Chưa nhận đủ"),
        ("invalid","định dạng"),("error","chưa trả")]:
        new()
        q=f"[{prefix}] Chia di sản"
        send(q)
        expect(page.get_by_role("alert")).to_contain_text(expected)
        expect(field).to_have_value(q)
        if prefix=="broken":
            expect(page.locator(".answer-body")).to_have_count(0)
            capture(page,"interrupted")
        if prefix=="expired":
            button("Mở ở bài mới").click()
            expect(field).to_have_value(q)
            expect(page.locator(".turn")).to_have_count(0)
    print("PASS HTTP 409/422/429/500/503/410 and SSE broken/invalid/error")
    for prefix,expected in [("missing","Cần bổ sung"),("outside","ngoài phạm vi"),("split","Di sản ròng"),("crlf","Di sản ròng"),("xss","Di sản ròng")]:
        new()
        send(f"[{prefix}] Chia di sản")
        expect(page.locator(".turn")).to_contain_text(expected)
        assert not page.locator(".answer-body :is(script,iframe,img),.answer-body a:not([href^='#cite-']),#mock-html-marker").count()
        if prefix=="missing":
            capture(page,"clarification")
            button("Bổ sung dữ kiện").click()
            expect(field).to_be_focused()
            send("Bổ sung thừa kế")
            expect(page.locator(".answer-body")).to_have_count(2)
            assert requests[-1]["inheritance_case_action"]=="continue"
    new()
    send("Xác định tuổi")
    expect(page.locator(".proof")).to_contain_text("có điều kiện")
    page.locator(".sources button.source-row").filter(has_text="Điều 12").click()
    expect(page.get_by_role("dialog")).to_contain_text("Chưa xác minh")
    page.keyboard.press("Escape")
    print("PASS clarification, abstention, Unicode, XSS, conditional and unverified source")
    page.route("**/api/v1/chat/session/*",lambda r:r.fulfill(status=503,json={"detail":"PRIVATE"}))
    page.locator(".session.active .icon").click()
    button("Xóa bài").click()
    button("Xác nhận xóa").click()
    expect(page.get_by_role("dialog")).to_contain_text("vẫn được giữ")
    page.keyboard.press("Escape")
    expect(page.locator(".answer-body")).to_be_visible()
    page.unroute("**/api/v1/chat/session/*")
    new()
    ctx.set_offline(True)
    send("Mất mạng")
    expect(page.get_by_role("alert")).to_contain_text("Không kết nối")
    expect(field).to_have_value("Mất mạng")
    ctx.set_offline(False)
    button("Thử lại").click()
    expect(page.locator(".answer-body")).to_be_visible()
    new()
    q=("Đề dài bằng tiếng Việt, có dấu. "*600)+"\n"+"X"*1200
    send(q)
    expect(page.locator(".answer-body")).to_be_visible()
    assert requests[-1]["query"]==q
    page.set_viewport_size({"width":360,"height":800})
    check_width(page)
    print("PASS delete failure, offline/retry, long query",len(q))
    assert not errors,errors
    ctx.close()


def storage(browser):
    key="vietlaw_cloud_v2_sessions_v3_mock"
    for name,script,warning in [
        ("corrupt",f"localStorage.setItem('{key}','{{')","Không đọc được"),
        ("quota","Storage.prototype.setItem=()=>{throw new DOMException('full','QuotaExceededError')}","đầy"),
        ("blocked","Storage.prototype.getItem=()=>{throw new DOMException('blocked','SecurityError')}","Không đọc được")]:
        page=browser.new_page()
        page.add_init_script(script)
        page.goto(ORIGIN)
        page.locator(".composer textarea").fill("So sánh")
        expect(page.get_by_role("alert")).to_contain_text(warning)
        page.locator(".send").click()
        expect(page.locator(".answer-body")).to_be_visible()
        if name=="corrupt":assert page.evaluate(f"localStorage.getItem('{key}')")=="{"
        page.close()
    print("PASS corrupt/blocked/quota storage")


def status_v11(browser):
    page=browser.new_page()
    page.route("**/health",lambda route:route.fulfill(json={"features":{"session_status":True,"inheritance_follow_up":False}}))
    page.route("**/api/v1/chat/session/*/status",lambda route:route.fulfill(json={"exists":True,"pending":True,"state":"pending","last_turn_id":1}))
    page.route("**/health/ready",lambda route:route.fulfill(status=503,json={"ready":False,"corpus_db":{"ok":True},"cloud_llm":{"ready":False}}))
    page.goto(ORIGIN)
    expect(page.locator(".health")).to_contain_text("Cần kiểm tra")
    page.get_by_label("Dạng bài",exact=True).select_option("CIVIL_INHERIT")
    page.locator(".composer textarea").fill("[broken] Chia di sản")
    with page.expect_request("**/api/v1/chat") as chat:
        page.locator(".send").click()
    expect(page.locator(".composer")).to_contain_text("chưa bật")
    assert len(chat.value.post_data_json["session_id"])==69
    with page.expect_request("**/api/v1/chat/session/*/status") as read:
        page.get_by_text("Kiểm tra lượt trên máy chủ",exact=True).click()
    expect(page.get_by_role("alert")).to_contain_text("vẫn đang xử lý")
    expect(page.get_by_role("button",name="Thử lại",exact=True)).to_be_disabled()
    expect(page.locator(".send")).to_be_disabled()
    key=read.value.headers["x-vietlaw-session-key"]
    assert key not in read.value.url and key not in page.evaluate("JSON.stringify(localStorage)")
    assert key not in chat.value.post_data and len(key)==64
    page.reload()
    expect(page.get_by_role("alert")).to_be_visible()
    expect(page.get_by_text("Kiểm tra lượt trên máy chủ",exact=True)).to_have_count(0)
    page.close()
    print("PASS optional 1.1 mocked health, status proof, session reload and readiness 503")



def multi_tab(browser):
    ctx=browser.new_context()
    first=ctx.new_page()
    first.goto(ORIGIN)
    first.locator(".composer textarea").fill("Nháp đầu")
    other=ctx.new_page()
    other.goto(ORIGIN)
    expect(other.locator(".composer textarea")).to_have_value("Nháp đầu")
    first.locator(".send").click(timeout=5000)
    expect(first.locator(".answer-body")).to_be_visible()
    other.locator(".composer textarea").fill("Soạn tiếp trên tab cũ")
    saved=first.evaluate("JSON.parse(localStorage.vietlaw_cloud_v2_sessions_v3_mock)")
    assert saved["sessions"][0]["turns"], "A stale tab erased a completed answer"
    expect(other.get_by_role("alert")).to_contain_text("tab khác")
    ctx.close()
    print("PASS stale tab cannot overwrite newer history")
    page=browser.new_page()
    page.goto(ORIGIN)
    page.locator(".composer textarea").fill("[slow] Gián đoạn")
    page.locator(".send").click()
    expect(page.locator(".waiting")).to_be_visible()
    page.reload()
    expect(page.get_by_role("alert")).to_contain_text("gián đoạn")
    expect(page.locator(".composer textarea")).to_have_value("[slow] Gián đoạn")
    page.close()
    print("PASS reload during generation")

def integrity(browser):
    page=browser.new_page()
    page.set_default_timeout(5000)
    def answer(route):
        source={"session_id":"sess_integrity","verified_parts":{"source_ids":["only_id"]},
                "statutory_hits":[{"doc_type":"article","article_id":"ref","title":"Văn bản tham khảo"}]}
        frames=[{"type":"provenance","data":source},
                {"type":"answer","content":"## Đối chiếu\n**Phép tính** 2*3*4 = 24.\n\n> 18 và < 20\n\n*Giả định* dùng để minh họa."},
                {"type":"telemetry","data":{"turn_id":2,"outcome":"answer","final_provenance":source}}]
        content="".join("data: "+json.dumps(f,ensure_ascii=False)+"\n\n" for f in frames)+"data: [DONE]\n\n"
        route.fulfill(content_type="text/event-stream",body=content)
    page.route("**/api/v1/chat",answer)
    page.goto(ORIGIN)
    page.locator(".composer textarea").fill("Công thức")
    page.locator(".send").click()
    expect(page.locator(".answer-body")).to_be_visible()
    expect(page.locator(".answer-body .legal")).to_be_visible()
    body=page.locator(".answer-body").inner_text()
    assert "2*3*4 = 24" in body and "> 18 và < 20" in body, body
    expect(page.locator(".answer-body em")).to_have_text("Giả định")
    expect(page.locator(".sources")).to_contain_text("only_id")
    expect(page.locator(".sources button")).to_have_count(1)
    page.close()
    print("PASS formula symbols preserved and no inferred article route")

def concurrent_deletion(browser):
    ctx=browser.new_context()
    page=ctx.new_page()
    page.goto(ORIGIN)
    page.locator(".composer textarea").fill("Cần xóa")
    page.locator(".send").click()
    expect(page.locator(".answer-body")).to_be_visible()
    other=ctx.new_page()
    other.goto(ORIGIN)
    expect(other.locator(".answer-body")).to_be_visible()
    pending=[]
    page.route("**/api/v1/chat/session/*",lambda route:pending.append(route))
    page.locator(".session.active .icon").click()
    page.get_by_text("Xóa bài",exact=True).click()
    with page.expect_request("**/api/v1/chat/session/*"):
        page.get_by_text("Xác nhận xóa",exact=True).click()
    other.get_by_role("button",name="Bài mới").click()
    other.locator(".composer textarea").fill("Giữ đề mới")
    expect(page.get_by_text("Lịch sử đã thay đổi",exact=False)).to_be_visible()
    pending[0].continue_()
    expect(page.get_by_role("dialog")).to_have_count(0)
    page.reload()
    expect(page.locator(".history")).to_contain_text("Giữ đề mới")
    assert "Cần xóa" not in page.locator(".history").inner_text(), "Deleted entry reappeared"
    ctx.close()
    print("PASS delete reconciled with newer draft on another tab")

def completed_error(browser):
    page=browser.new_page()
    page.route("**/health",lambda r:r.fulfill(json={"features":{"session_status":True}}))
    page.goto(ORIGIN,wait_until="networkidle")
    page.locator(".composer textarea").fill("[error] Lượt đã nhận")
    page.locator(".send").click()
    check=page.get_by_text("Kiểm tra lượt trên máy chủ",exact=True)
    expect(check).to_be_visible()
    ident=page.evaluate("JSON.parse(localStorage.vietlaw_cloud_v2_sessions_v3_mock).sessions[0].turns[0].telemetry.turn_id")
    page.route("**/api/v1/chat/session/*/status",lambda r:r.fulfill(json={"exists":True,"pending":False,"state":"complete","last_turn_id":ident}))
    check.click()
    expect(page.get_by_role("alert")).to_contain_text("trên máy chủ.")
    assert page.get_by_role("button",name="Thử lại").is_enabled(), "Known error is not an unseen answer"
    page.unroute("**/api/v1/chat/session/*/status")
    page.route("**/api/v1/chat/session/*/status",lambda r:r.fulfill(json={"exists":True,"pending":False,"state":"complete","last_turn_id":ident+2}))
    check.click()
    expect(page.get_by_role("alert")).to_contain_text("lượt trùng")
    expect(page.get_by_role("button",name="Thử lại")).to_be_disabled()
    page.close()
    print("PASS known failed turn can retry, unseen response blocked")

def pending_verification(browser):
    page=browser.new_page()
    page.goto(ORIGIN+"/verifiers")
    page.get_by_role("tab",name="Độ tuổi TNHS").click()
    pending=[]
    page.route("**/verify/criminal-age",lambda r:pending.append(r))
    with page.expect_request("**/verify/criminal-age"):
        page.locator(".lab form:visible button[type=submit]").click()
    field=page.locator("#age-input")
    locked=field.is_disabled()
    if not locked:
        field.fill("Dữ kiện đã đổi")
    pending[0].continue_()
    page.wait_for_load_state("networkidle")
    assert locked, "Form editable while a different input is being checked"
    expect(page.locator(".lab .legal")).to_be_visible()
    field.fill("Đề mới")
    expect(page.locator(".lab .legal")).to_have_count(0)
    page.close()
    print("PASS verifier inputs bound to submitted request")

def diagnostics(browser):
    page=browser.new_page()
    errors=[]
    page.on("pageerror",lambda error:errors.append(str(error)))
    page.goto(ORIGIN+"/verifiers")
    page.set_default_timeout(5000)
    for tab,route in [("Thừa kế","inheritance"),("Độ tuổi TNHS","criminal-age"),("Trích dẫn","guardrail"),("Sửa OCR","preprocess")]:
        page.get_by_role("tab",name=tab,exact=True).click()
        with page.expect_response("**/verify/"+route) as result:
            page.locator(".lab form:visible button[type=submit]").first.click()
        assert result.value.ok
        page.wait_for_load_state("networkidle")
        check_width(page)
        assert not errors, errors
        assert "ngoại lệ hiển thị" not in page.locator(".lab").inner_text()
        page.set_viewport_size({"width":360,"height":800})
        check_width(page)
        page.set_viewport_size({"width":1366,"height":768})
        print("PASS verify",tab)
    page.close()

if __name__=="__main__":
    with app(),sync_playwright() as driver:
        browser=launch(driver)
        try:
            multi_tab(browser)
            integrity(browser)
            pending_verification(browser)
            completed_error(browser)
            concurrent_deletion(browser)
            diagnostics(browser)
            exercise(browser)
            storage(browser)
            status_v11(browser)
        finally:
            browser.close()
