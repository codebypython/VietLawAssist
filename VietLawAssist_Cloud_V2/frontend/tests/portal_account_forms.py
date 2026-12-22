"""Chromium regression for the real account templates and progressive enhancement."""
import argparse
import secrets
import sys
import tempfile
from pathlib import Path

from portal_audit import audit
from portal_e2e import Backing, check_width, expect, launch, local_server, prepare, sync_playwright


def exercise(browser, site, label, width, height, scheme, shots):
    context = browser.new_context(
        ignore_https_errors=True, locale="en-US", viewport={"width": width, "height": height},
        color_scheme=scheme,
    )
    page = context.new_page()
    page.set_default_timeout(9000)
    failures, posts = [], []
    context.route("**/*", lambda r: r.continue_() if r.request.url.startswith(site+"/") else r.abort())
    page.on("request", lambda r: posts.append(r.url.removeprefix(site)) if r.method == "POST" else None)
    page.on("pageerror", lambda _: failures.append("page error"))
    page.on("console", lambda m: failures.append("CSP") if "Content Security Policy" in m.text else None)
    name = page.locator("input[name=username]")
    pwd = page.locator("input[name=password]")
    confirm = page.locator("input[name=confirm]")
    submit = page.locator(".form button[type=submit]")
    secret = secrets.token_urlsafe(21)
    account = "HocVien" + label
    errors = page.locator(".access-error:not(:empty)")

    def check_error(control, expected):
        expect(control).to_have_attribute("aria-invalid", "true")
        expect(control).to_be_focused()
        assert control.evaluate("""(field, text) => field.getAttribute("aria-describedby")
            .split(" ").some(id=>document.getElementById(id)?.textContent.includes(text))""", expected)

    def check_view(key):
        check_width(page)
        audit(page, label+" "+key)
        if shots:
            shots.mkdir(exist_ok=True, parents=True)
            page.screenshot(path=shots/(label+"-"+key+".png"),full_page=True)

    try:
        for path in ("/login", "/register"):
            reply = page.goto(site+path)
            assert reply.status == 200
            assert "no-store" in reply.headers["cache-control"]
            assert "form-action 'self'" in reply.headers["content-security-policy"]
            expect(page.locator("form.form[data-checked=true]")).to_have_count(1)
            expect(name).to_have_accessible_name("Tên đăng nhập")
            expect(pwd).to_have_accessible_name("Mật khẩu")
            submit.click()
            check_error(name,"tên đăng nhập")
            expect(errors).to_have_count(3 if path=="/register" else 2)
            if path=="/login":
                check_view("required")
        name.fill("SV!1")
        pwd.fill("a"*7)
        confirm.fill("123")
        submit.click()
        check_error(name,"bắt đầu")
        expect(errors).to_have_count(3)
        name.fill(account)
        submit.click()
        check_error(pwd,"8 đến 128")
        pwd.fill("12345678")
        expect(page.locator(".access-tip")).to_contain_text("dễ đoán")
        reveal = page.locator(".access-reveal").first
        reveal.focus()
        reveal.press("Space")
        expect(pwd).to_have_attribute("type","text")
        expect(reveal).to_have_accessible_name("Ẩn mật khẩu")
        reveal.press("Enter")
        expect(pwd).to_have_attribute("type","password")
        assert not posts
        submit.click()
        check_error(confirm,"khớp")
        expect(pwd).to_have_value("12345678")
        check_view("mismatch")
        confirm.fill("12345678")
        expect(errors).to_have_count(0)
        pwd.fill(secret)
        expect(errors).to_have_text("Hai mật khẩu chưa khớp.")
        confirm.fill(secret)
        expect(errors).to_have_count(0)
        confirm.press("Enter")
        expect(page.locator(".overview h1")).to_contain_text(account)
        assert posts == ["/auth/register"]
        page.locator("#account-strip form button").click()
        page.wait_for_url("**/login")
        posts.clear()
        name.fill(account)
        pwd.fill("inexact")
        with page.expect_response("**/auth/login") as error:
            submit.click()
        assert error.value.status == 401
        banner = page.get_by_role("alert")
        expect(banner).to_contain_text("Tên đăng nhập hoặc mật khẩu chưa đúng")
        expect(banner).to_be_focused()
        expect(pwd).to_have_value("")
        expect(name).to_have_value(account)
        check_view("wrong-login")
        pwd.fill(secret)
        expect(banner).to_be_hidden()
        pwd.press("Enter")
        expect(page.locator(".overview h1")).to_contain_text(account)
        assert posts == ["/auth/login","/auth/login"]
        assert secret not in page.evaluate("JSON.stringify([localStorage, sessionStorage])")
        assert not failures, failures
        print("PASS",label,"inline feedback, keyboard, correction, one submission, successful sign-in")
    finally:
        context.close()


def without_javascript(browser, site):
    context = browser.new_context(ignore_https_errors=True, java_script_enabled=False)
    try:
        page=context.new_page()
        page.goto(site+"/register")
        expect(page.locator(".access-reveal")).to_have_count(0)
        page.locator("[name=username]").fill("GiuBieuMau")
        password = secrets.token_urlsafe(20)
        page.locator("[name=password]").fill(password)
        page.locator("[name=confirm]").fill(secrets.token_urlsafe(21))
        with page.expect_response("**/auth/register") as bad:
            page.locator("form button[type=submit]").click()
        assert bad.value.status==422
        expect(page.locator(".error")).to_contain_text("chưa khớp")
        expect(page.locator("[name=username]")).to_have_value("GiuBieuMau")
        expect(page.locator("[name=password]")).to_have_value("")
        page.locator("[name=password]").fill(password)
        page.locator("[name=confirm]").fill(password)
        with page.expect_response("**/auth/register") as good:
            page.locator("form button[type=submit]").click()
        assert good.value.status==303
        assert page.request.get(site+"/api/v1/me").status==200
        print("PASS registration and server mismatch with JavaScript turned off")
    finally:
        context.close()


def run(engine, shots):
    sys.path.insert(0,str(engine.resolve(strict=True)))
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
        root=Path(folder)
        prepare(root,engine)
        browser=launch(pw)
        try:
            with local_server(root, Backing(), None, student_web=True,guest_login=True,
                              loop="asyncio:SelectorEventLoop") as site:
                exercise(browser,site,"laptop",1366,768,"light",shots)
                exercise(browser,site,"phone",390,844,"dark",shots)
                without_javascript(browser,site)
        finally:
            browser.close()


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--engine-root",type=Path,required=True)
    parser.add_argument("--shots",type=Path)
    args=parser.parse_args()
    run(args.engine_root,args.shots)
