"""End-to-end student password flows on a temporary local server. Never print credentials."""
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import argparse
import secrets
import sys
import tempfile

from portal_account_forms import exercise, without_javascript
from portal_audit import audit
from portal_e2e import Backing, client, expect, prepare, launch, local_server, sync_playwright, check_width
from portal_durable import TestMount


@contextmanager
def protected_server(root, store):
    from VietLawAssist_Cloud_V2.deploy import dashboard, student_web

    original = dashboard.Portal
    gateway = student_web.StudentWeb

    def portal(*args, **kwargs):
        return original(*args, public_guide=True, reader_sync=True, account_security=True, **kwargs)

    def web(*args, **kwargs):
        return gateway(*args, account_security=True, account_root=root, **kwargs)

    with patch.object(dashboard, "Portal", portal), patch.object(student_web, "StudentWeb", web):
        with local_server(root, store, None, student_web=True, guest_login=True,
                          loop="asyncio:SelectorEventLoop") as site:
            yield site


def run_case(browser, root, shots, volume):
    from VietLawAssist_Cloud_V2.deploy.dashboard import Snapshots
    from VietLawAssist_Cloud_V2.deploy.volume_snapshots import VolumeSnapshots

    mount, memory = TestMount(), Backing()
    store = Snapshots(SimpleNamespace(get=SimpleNamespace(aio=memory.get),put=SimpleNamespace(aio=memory.put)))
    user = "LangHoc" if volume else "KhoaHoc"
    password, changed, final = (secrets.token_urlsafe(24) for _ in range(3))
    case = "volume" if volume else "dict"
    saved_note = "Ghi chú sau thi"
    errors = []

    def host():
        return protected_server(root, VolumeSnapshots(root/"volume", mount) if volume else store)

    def picture(page, caption):
        check_width(page)
        assert page.locator(".access-input:visible").evaluate_all(
            """fields => fields.every(el => {
              const input=el.querySelector("input").getBoundingClientRect();
              const toggle=el.querySelector("button").getBoundingClientRect();
              return toggle.right<=input.right && toggle.left>=input.left &&
                input.width>=el.clientWidth-2 && Math.abs(input.top+input.height/2-toggle.top-toggle.height/2)<4;
            })"""
        )
        audit(page, caption)
        if shots:
            shots.mkdir(parents=True,exist_ok=True)
            page.screenshot(path=shots/(case+"-"+caption+".png"), full_page=True)

    def form(p, action):
        return p.locator('form[action="/auth/'+action+'"]')

    def send(p, action, values, expected):
        target = form(p,action)
        for field, text in values.items():
            target.locator("input[name="+field+"]").fill(text)
        with p.expect_response("**/auth/"+action) as result:
            target.locator("button[type=submit]").click()
        assert result.value.status == expected, (action, result.value.status)
        assert "no-store" in result.value.headers["cache-control"]
        p.wait_for_load_state()
        return result.value

    def security(p):
        p.locator('#account-strip a[href="/security"]').click()
        expect(p.locator(".panel h1")).to_contain_text("Bảo mật")
        expect(p.locator("form.form[data-checked=true]")).to_have_count(2)

    def issue(p, current):
        p.goto(site+"/security")
        p.get_by_role("button",name="Mã khôi phục",exact=True).click()
        send(p,"recovery-code",{"current_password":current},200)
        code = p.locator("code#recovery-code").inner_text()
        assert code and code not in p.url
        assert code not in p.evaluate("JSON.stringify([localStorage,sessionStorage])")
        assert code not in str(memory.files)
        p.get_by_role("link",name="Trở lại Bảo mật").click()
        expect(p.locator("code#recovery-code")).to_have_count(0)
        return code

    def reset(p, code, expected):
        p.goto(site+"/login")
        p.locator('a[href="/forgot"]').click()
        send(p, "reset-password", {"username":user, "recovery_code":code, "password":final, "confirm":final},expected)
        if expected==401:
            expect(p.get_by_role("alert")).to_contain_text("không đúng")
            assert all(x.input_value()=="" for x in p.locator("input[type=password]").all())
            p.locator('a[href="/login"]').click()
        else:
            expect(p.locator(".notice")).to_contain_text("đăng nhập bằng mật khẩu mới")

    with host() as site:
        first=client(browser,site,(user,password),register=True,mobile=volume)
        expect(first.locator(".overview")).to_be_visible()
        first.on("pageerror", lambda _:errors.append("security page"))
        first.get_by_role("button",name="Giải đề mới").click()
        first.locator(".composer textarea").fill("Bạn đang dùng mô hình nào?")
        first.locator(".send").click()
        first.wait_for_url("**/solve?review=*")
        answer=first.locator(".answer-body .legal").inner_text()
        assert "Qwen" in answer
        first.goto(site+"/solve?overview=1")
        first.locator(".quick-tools button").filter(has_text="Giáo trình").click()
        expect(first.locator("[data-reader-save=ready]")).to_be_visible()
        note=first.get_by_label("Ghi chú riêng")
        with first.expect_response(lambda r:r.url.endswith("/api/v1/reader") and r.request.method=="PUT") as req:
            note.fill(saved_note)
            note.blur()
        assert req.value.status==200
        expect(first.locator("[data-reader-save=ready]")).to_be_visible()
        old=client(browser,site,(user,password))
        expect(old.locator(".overview")).to_be_visible()
        security(first)
        picture(first,"security")
        change_form = form(first, "change-password")
        origin_field = change_form.locator("[name=current_password]")
        origin_field.fill("not-a-real-password")
        first.get_by_role("button",name="Mã khôi phục",exact=True).click()
        picture(first, "generate")
        expect(origin_field).to_have_value("")
        first.get_by_role("button",name="Đổi mật khẩu",exact=True).first.click()
        expect(change_form).to_be_visible()
        change={"current_password":password, "password": changed, "confirm": changed}
        send(first,"change-password",{**change,"current_password":"incorrectpw"},401)
        expect(first.get_by_role("alert")).to_be_focused()
        assert not any(x.input_value() for x in first.locator("input[type=password]").all())
        stale_code=issue(first,password)
        send(first,"change-password",change,303)
        expect(first.locator('form[action="/auth/login"]')).to_be_visible()
        expect(first.locator(".notice")).to_contain_text("đăng nhập bằng mật khẩu mới")
        picture(first,"changed")
        first.reload()
        expect(first.locator(".notice")).to_have_count(0)
        assert old.request.get(site+"/api/v1/me").status==401
        assert old.request.get(site+"/api/v1/reader").status==401
        old.context.close()
        reset(first,stale_code,401)
        send(first,"login",{"username":user,"password":changed},303)
        expect(first.locator(".overview")).to_be_visible()
        before=issue(first,changed)
        active=issue(first,changed)
        assert before!=active
        first.context.close()
        print("PASS",case,"current password required, previous sessions and previous codes revoked",flush=True)
    with host() as site:
        authed=client(browser,site,(user,changed))
        expect(authed.locator(".overview")).to_be_visible()
        guest=browser.new_context(ignore_https_errors=True, viewport={"width":390,"height":844} if volume
            else {"width":1366,"height":768},color_scheme="dark" if volume else "light")
        guest.route("**/*",lambda r:r.continue_() if r.request.url.startswith(site+"/") else r.abort())
        p=guest.new_page()
        p.on("pageerror", lambda _:errors.append("forgot page"))
        p.set_default_timeout(9000)
        p.goto(site+"/forgot")
        picture(p,"forgot")
        reset(p,before,401)
        reset(p,active,303)
        expect(p.locator('form[action="/auth/login"]')).to_be_visible()
        assert authed.request.get(site+"/api/v1/me").status==401
        reset(p,active,401)
        send(p,"login",{"username":user,"password":changed},401)
        send(p,"login",{"username":user,"password":final},303)
        expect(p.locator(".recent button")).to_have_count(1)
        p.locator(".recent button").click()
        expect(p.locator(".answer-body .legal")).to_have_text(answer)
        p.goto(site+"/solve?overview=1")
        p.locator(".quick-tools button").filter(has_text="Giáo trình").click()
        expect(p.get_by_label("Ghi chú riêng")).to_have_value(saved_note)
        assert not errors
        guest.close()
        authed.context.close()
        print("PASS",case,"restart, unique recovery, old password and sessions rejected, saved answer and note intact",flush=True)


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--engine-root",required=True,type=Path)
    parser.add_argument("--shots",type=Path)
    args=parser.parse_args()
    engine=args.engine_root.resolve(strict=True)
    sys.path.insert(0,str(engine))
    with tempfile.TemporaryDirectory() as td,sync_playwright() as pw:
        root=Path(td)
        prepare(root, engine)
        browser=launch(pw)
        try:
            with protected_server(root, Backing()) as site:
                exercise(browser,site,"laptop",1366,768,"light",args.shots)
                exercise(browser,site,"phone",390,844,"dark",args.shots)
                without_javascript(browser,site)
            for durable in (False,True):
                run_case(browser,root,args.shots,durable)
        finally:
            browser.close()
