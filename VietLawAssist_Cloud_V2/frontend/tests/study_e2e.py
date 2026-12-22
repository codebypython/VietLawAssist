"""Exercise an isolated Vite dev server and HTTP fixture on loopback."""
import json
import os
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import sync_playwright, expect
from browser_support import launch
from mock_api import create_server

FRONT = Path(__file__).resolve().parents[1]
SHOTS = FRONT.parents[1] / "docs/product-v2/screens"
ORIGIN = "http://127.0.0.1:15173"
SIZES = [(1366,768),(360,800),(390,844),(768,1024),(1920,1080)]


@contextmanager
def app():
    with create_server() as mock:
        thread=threading.Thread(target=mock.serve_forever,daemon=True)
        thread.start()
        with subprocess.Popen(["node","node_modules/vite/bin/vite.js","--mode","mock"],cwd=FRONT,
                              creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as vite:
            try:
                for _ in range(80):
                    if vite.poll() is not None:
                        raise RuntimeError("Vite port unavailable")
                    try:
                        with urlopen(ORIGIN+"/health", timeout=.5) as r:
                            if r.headers.get("X-VietLaw-Mock")=="1":
                                break
                    except OSError:
                        time.sleep(.2)
                else:
                    raise RuntimeError("Mock not ready")
                yield
            finally:
                if vite.poll() is None:
                    vite.terminate()
                mock.shutdown()
                thread.join(3)


def check_width(page):
    overflow=page.evaluate("""() => [...document.querySelectorAll('body, .page:not([hidden]),.reading,.composer,.bar, .dock, .welcome, .turn,.library,[role=dialog]')].filter(e=>e.clientWidth && e.scrollWidth>e.clientWidth+1).map(e=>[e.className,e.scrollWidth,e.clientWidth])""")
    assert not overflow, overflow


def capture(page,name):
    page.evaluate("document.fonts.ready")
    check_width(page)
    page.screenshot(path=SHOTS/(name+".png"),animations="disabled")


def run(browser):
    SHOTS.mkdir(parents=True,exist_ok=True)
    context=browser.new_context(reduced_motion="reduce",permissions=["clipboard-read","clipboard-write"])
    errors=[]
    page=context.new_page()
    page.set_default_timeout(5000)
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.on("console",lambda m:errors.append(m.text) if m.type=="error" else None)
    page.on("response",lambda r:errors.append((r.status,r.url)) if r.status>=400 else None)
    page.on("requestfailed",lambda r:errors.append((r.failure,r.url)))
    page.goto(ORIGIN,timeout=30000,wait_until="domcontentloaded")
    expect(page.locator(".mock")).to_have_text("Mô phỏng")
    expect(page.locator(".health").first).to_contain_text("Sẵn sàng")
    for w,h in SIZES:
        page.set_viewport_size({"width":w,"height":h})
        capture(page,f"home-{w}")
    print("PASS homes",errors,flush=True)
    assert not errors, errors

    page.set_viewport_size({"width":1366,"height":768})
    button=lambda name:page.get_by_role("button",name=name,exact=True)
    field=page.get_by_label("Đề bài hoặc câu hỏi",exact=True)
    def send(query):
        field.fill(query)
        page.locator(".composer .send").click()
    requests=[]
    page.on("request",lambda r: requests.append(r.post_data_json) if r.url.endswith("/api/v1/chat") else None)
    assert page.locator(".example").last.bounding_box()["y"]+page.locator(".example").last.bounding_box()["height"] <= 768
    page.keyboard.press("/")
    expect(field).to_be_focused()
    field.fill("Đề một")
    field.press("Shift+Enter")
    field.press("End")
    assert "\n" in field.input_value() and not requests
    field.fill("")
    page.keyboard.press("Control+k")
    expect(page.get_by_role("dialog")).to_be_visible()
    page.keyboard.press("Escape")
    button("Giao diện tối").click()
    page.wait_for_function("document.documentElement.dataset.theme==='dark' && !document.documentElement.classList.contains('theme-switching')")
    capture(page,"dark")
    button("Giao diện sáng").click()
    bodies=[]
    def record(route):
        response=route.fetch()
        bodies.append(response.text())
        route.fulfill(response=response)
    page.route("**/api/v1/chat",record)
    markers=["Kết luận","Bảng so sánh","Khái niệm","Chủ thể","Cấu thành","Giả định","540.000.000 đồng","Xác định tuổi"]
    for i in [0,1,2,3,4,5,7,6]:
        if i:button("Bài mới").click()
        page.locator(".example").nth(i).click()
        original=field.input_value()
        assert original
        with page.expect_response("**/api/v1/chat") as response:
            field.press("Enter")
        expect(page.locator(".answer-body")).to_contain_text(markers[i])
        frames=[json.loads(line[6:]) for line in bodies[-1].splitlines() if line.startswith("data: {")]
        raw=next(f["content"] for f in frames if f["type"]=="answer")
        button("Sao chép văn bản").click()
        expect(page.get_by_text("Đã sao chép văn bản.",exact=True)).to_be_visible()
        copied=page.evaluate("navigator.clipboard.readText()")
        assert markers[i] in copied and "**" not in copied
        assert requests[-1]["query"]==original and not requests[-1]["messages"]
        assert requests[-1]["session_id"] is None and requests[-1]["stream"]
        if i==1:
            page.locator(".reading").evaluate("e=>e.scrollTop=0")
            assert requests[-1]["archetype_mode"]=="AUTO"
            expect(page.locator("table")).to_have_count(1)
            capture(page,"comparison")
        check_width(page)
        print("PASS",i,markers[i],flush=True)

    page.unroute("**/api/v1/chat",record)
    page.locator(".reading").evaluate("e=>e.scrollTop=0")
    capture(page,"answer")
    expect(page.locator(".table-scroll")).to_contain_text("270000000")
    expect(page.locator(".sources")).to_contain_text("Trích dẫn đã đối soát")
    page.locator(".source-row").first.click()
    expect(page.get_by_role("dialog")).to_contain_text("651")
    capture(page,"source")
    page.keyboard.press("Escape")
    button("Báo lỗi lời giải").click()
    page.get_by_label("Ghi chú phản hồi").fill("Cần thêm ví dụ")
    with page.expect_request("**/feedback") as fb:
        button("Gửi phản hồi").click()
    expect(page.locator(".actions")).to_contain_text("Đã phản hồi")
    assert fb.value.post_data_json["turn_id"]==frames[-1]["data"]["turn_id"]
    sid=frames[-1]["data"]["final_provenance"]["session_id"]
    assert fb.value.post_data_json["session_id"]==sid
    page.get_by_label("Xử lý đề thừa kế").select_option("continue")
    send("Bổ sung dữ kiện")
    expect(page.locator(".answer-body")).to_have_count(2)
    assert requests[-1]["messages"]==[{"role":"user","content":original},{"role":"assistant","content":raw}]
    assert requests[-1]["session_id"]==sid and requests[-1]["inheritance_case_action"]=="continue"
    page.locator(".session.active .icon").click()
    page.get_by_label("Tên bài học").fill("Ôn tập thừa kế")
    button("Lưu tên").click()
    page.locator(".session.active .icon").click()
    button("Ghim bài").click()
    page.reload(wait_until="domcontentloaded")
    expect(page.locator(".session").first).to_contain_text("Ôn tập thừa kế")
    expect(page.locator(".answer-body")).to_have_count(2)
    button("Tra cứu luật").click()
    page.get_by_label("Tìm điều luật").fill("Điều 651")
    button("Tìm").click()
    expect(page.locator(".library .source-row")).to_have_count(1)
    page.locator(".library .source-row").click()
    expect(page.get_by_role("dialog")).to_contain_text("651")
    button("Hỏi về điều này").click()
    assert "651" in field.input_value()
    field.fill("")
    button("Giáo trình").click()
    page.get_by_label("Chọn chương").select_option("1")
    expect(page.locator(".chapters article")).to_contain_text("Thừa kế theo pháp luật")
    capture(page,"curriculum")
    button("Hỏi về mục này").click()
    assert "Thừa kế theo pháp luật" in field.input_value()
    button("Giáo trình").click()
    expect(page.get_by_label("Chọn chương")).to_have_value("1")
    page.get_by_label("Tìm giáo trình").fill("quy phạm")
    button("Tìm").click()
    expect(page.locator(".chapters article")).to_contain_text("Quy phạm")
    button("Về bài đang giải").click()
    assert "Thừa kế theo pháp luật" in field.input_value()
    page.locator(".health").click()
    expect(page.locator(".health-list")).to_contain_text("Sẵn sàng")
    button("Kiểm chứng").click()
    expect(page.get_by_role("tab",name="Độ tuổi TNHS")).to_be_visible()
    page.get_by_role("tab",name="Độ tuổi TNHS").click()
    capture(page,"verify")
    button("Về bài đang giải").click()
    for w,h in SIZES:
        page.set_viewport_size({"width":w,"height":h})
        page.locator(".answer-body table").first.scroll_into_view_if_needed()
        check_width(page)
        if w==390:
            capture(page,"mobile-table")
            button("Mở menu").click()
            expect(page.get_by_role("dialog")).to_be_visible()
            capture(page,"mobile-nav")
            page.keyboard.press("Escape")
    page.set_viewport_size({"width":1366,"height":768})
    page.locator(".session.active .icon").click()
    button("Xóa bài").click()
    button("Quay lại").click()
    button("Xóa bài").click()
    button("Xác nhận xóa").click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.locator(".history")).not_to_contain_text("Ôn tập thừa kế")
    page.keyboard.press("Alt+1")
    with page.expect_download() as download:
        button("Xuất bài JSON").click()
    exported=json.loads(download.value.path().read_text(encoding="utf-8"))
    assert exported["turns"] and "think" not in json.dumps(exported)
    assert not errors, errors
    print("PASS feedback, sources, navigation, history, mobile, console and network",flush=True)

    context.close()


def touch_and_focus(browser):
    ctx=browser.new_context(viewport={"width":390,"height":844},has_touch=True,is_mobile=True,reduced_motion="reduce")
    page=ctx.new_page()
    page.set_default_timeout(4500)
    page.goto(ORIGIN)
    page.locator(".example").nth(6).tap()
    field=page.locator(".composer textarea")
    field.press("End")
    field.press("Enter")
    assert "\n" in field.input_value() and not page.locator(".turn").count()
    page.locator(".send").tap()
    expect(page.locator(".answer-body")).to_be_visible()
    page.locator(".source-row").first.tap()
    expect(page.get_by_role("dialog")).to_contain_text("651")
    check_width(page)
    page.get_by_role("button",name="Đóng hộp thoại").tap()
    page.get_by_role("button",name="Mở menu").tap()
    page.get_by_role("dialog").get_by_role("button",name="Giáo trình").tap()
    expect(page.locator(".chapters")).to_be_visible()
    page.go_back()
    expect(page.locator(".answer-body")).to_be_visible()
    check_width(page)
    ctx.close()
    print("PASS touch newline, send, source, mobile navigation and browser Back")

def keyboard_return(browser):
    page=browser.new_page(viewport={"width":1366,"height":768})
    page.set_default_timeout(4500)
    page.goto(ORIGIN)
    field=page.locator(".composer textarea")
    field.fill("Chia di sản")
    field.press("Enter")
    source=page.locator(".source-row").first
    source.focus()
    source.press("Enter")
    expect(page.get_by_role("dialog")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(source).to_be_focused(timeout=1200)
    page.keyboard.press("Control+k")
    expect(page.get_by_role("dialog")).to_be_visible()
    page.keyboard.press("Escape")
    expect(source).to_be_focused(timeout=1200)
    page.close()
    print("PASS keyboard return to source after closing drawer and quick search")

if __name__=="__main__":
    with app(),sync_playwright() as driver:
        browser=launch(driver)
        try:
            run(browser)
            touch_and_focus(browser)
            keyboard_return(browser)
        finally:
            browser.close()
