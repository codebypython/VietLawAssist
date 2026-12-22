"""Exercise a selected engine checkout and this built frontend, on disposable HTTPS only."""
import argparse
import ipaddress
import re
import secrets
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from playwright.sync_api import expect, sync_playwright
from browser_support import launch
from study_e2e import check_width

FRONT=Path(__file__).resolve().parents[1]
SHOTS=FRONT.parents[1]/"docs/product-v2/screens"
class Backing:
    def __init__(self): self.files={}
    async def get(self,k): return self.files.get(k)
    async def put(self,k,v): self.files[k]=v

def prepare(root,engine):
    shutil.copytree(FRONT/"dist",root/"VietLawAssist_Cloud_V2/frontend/dist")
    schema=engine/"VietLawAssist_Cloud_V2/contracts/corpus_schema.sql"
    with closing(sqlite3.connect(root/"civil.db")) as db,db:
        db.executescript(schema.read_text(encoding="utf-8"))
        db.execute("INSERT INTO corpus_metadata(key,value) VALUES('corpus_sha256',?)", ("0"*64,))
        db.execute("""INSERT INTO articles(id,law_code,law_name,article_number,title,content,content_norm)
                      VALUES ('TEST_1','TEST','Tài liệu mô phỏng',1,'Kiểm tra hiển thị','Nội dung thử','noi dung thu')""")
    key=ec.generate_private_key(ec.SECP256R1())
    name=x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME,"127.0.0.1")])
    now=datetime.now(timezone.utc)
    cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=1))
          .not_valid_after(now+timedelta(minutes=20)).add_extension(
          x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),critical=False)
          .sign(key,hashes.SHA256()))
    (root/"key.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    (root/"cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))

@contextmanager
def local_server(root,backing,admin,*,generate=None,loop="auto",student_web=False,guest_login=False,textbook298=None,wrap=None):
    from VietLawAssist_Cloud_V2.deploy.dashboard import Portal
    async def fixture(_):
        yield "## Kiểm thử học tập\n\n| Cột | Nội dung |\n| --- | --- |\n| A | Dữ liệu thử nghiệm |"
    worker=SimpleNamespace(generate=SimpleNamespace(remote_gen=SimpleNamespace(aio=generate or fixture)))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        origin="https://127.0.0.1:"+str(sock.getsockname()[1])
        def factory():
            extras = {} if textbook298 is None else {"textbook298":textbook298}
            return Portal(root,origin,worker,None,backing,campus=True,admin=admin,**extras)
        if student_web:
            from VietLawAssist_Cloud_V2.deploy.student_web import StudentWeb
            home = (root / "VietLawAssist_Cloud_V2/frontend/dist/homepage.html").read_text(encoding="utf-8")
            options = {"guest_login": True} if guest_login else {}
            app = StudentWeb(origin, home, factory, **options)
        else:
            app = factory()
        if wrap is not None:
            app = wrap(app)
        server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",loop=loop,access_log=False,log_level="error",
            ssl_certfile=str(root/"cert.pem"),ssl_keyfile=str(root/"key.pem")))
        th=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
        th.start()
        try:
            for _ in range(150):
                if server.started or not th.is_alive(): break
                time.sleep(.1)
            assert server.started, "local portal failed startup"
            yield origin
        finally:
            server.should_exit=True
            th.join(5)

def client(browser,origin,creds,register=False,mobile=False):
    ctx=browser.new_context(ignore_https_errors=True,viewport={"width":390 if mobile else 1366,"height":844 if mobile else 768},
                            color_scheme="dark" if mobile else "light")
    ctx.route("**/*",lambda route:route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
    page=ctx.new_page()
    page.set_default_timeout(7000)
    page.on("response",lambda response:print("HTTP",response.status,re.sub(r"/session/[^/]+", "/session/...", urlsplit(response.url).path)) if response.status>=400 else None)
    page.on("pageerror",lambda error:print("pageerror",type(error).__name__))
    if register:
        page.goto(origin)
        expect(page.locator('a[href="/register"]').first).to_be_visible()
    page.goto(origin+("/register" if register else "/login"))
    page.locator("input[name=username]").fill(creds[0])
    page.locator("input[name=password]").fill(creds[1])
    if register:page.locator("input[name=confirm]").fill(creds[1])
    page.locator("form button[type=submit]").first.click()
    return page

def exercise(browser,root):
    backing=Backing()
    admin=("AdminDemo",secrets.token_urlsafe(20))
    student=("SinhVien01",secrets.token_urlsafe(20))
    with local_server(root,backing,admin) as site:
        page=client(browser,site,student,register=True)
        expect(page.locator(".overview")).to_be_visible()
        check_width(page)
        SHOTS.mkdir(parents=True,exist_ok=True)
        page.screenshot(path=SHOTS/"portal-student.png")
        page.locator(".quick-tools button").filter(has_text="Giáo trình").click()
        expect(page.locator(".open-reader .units button")).to_have_count(6)
        page.get_by_role("button",name="Bốn mặt của vi phạm pháp luật").click()
        expect(page.locator(".open-reader article")).to_contain_text("Mặt chủ quan")
        expect(page.locator(".open-reader .read-page")).to_have_attribute("href",re.compile(r"^blob:.*#page=6$"))
        import hashlib
        digest=page.locator(".read-page").evaluate("""async a => {
          const bytes=await (await fetch(a.href)).arrayBuffer();
          return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)), x=>x.toString(16).padStart(2,'0')).join('')
        }""")
        assert digest==hashlib.sha256((FRONT/"src/VietLaw-on-tap.pdf").read_bytes()).hexdigest()
        print("PASS six reading topics, textbook page link and PDF hash")
        page.screenshot(path=SHOTS/"portal-reader.png")
        page.locator(".desktop").get_by_role("button",name="Tổng quan",exact=True).click()
        page.get_by_role("button",name="Giải đề mới").click()
        prompt="Bạn đang sử dụng mô hình nào?"
        page.locator(".composer textarea").fill(prompt)
        with page.expect_request("**/api/v1/chat") as post: page.locator(".send").click()
        assert post.value.post_data_json["session_id"].startswith("sess_")
        answer=page.locator(".answer-body .legal")
        expect(answer).to_contain_text("Qwen")
        original=answer.inner_text()
        assert "AWQ" in original and prompt not in page.evaluate("JSON.stringify(localStorage)")
        page.wait_for_url("**/solve?review=*")
        review=urlsplit(page.url).query
        page.reload()
        expect(answer).to_have_text(original)
        page.get_by_role("button",name="Báo lỗi lời giải").click()
        page.locator(".feedback textarea").fill("Kiểm tra mô tả")
        expect(page.locator(".feedback input[type=checkbox]")).not_to_be_checked()
        page.get_by_role("button",name="Gửi phản hồi").click()
        expect(page.locator(".actions").first).to_contain_text("Đã phản hồi")
        other=client(browser,site,("SinhVien02",secrets.token_urlsafe(20)),register=True,mobile=True)
        expect(other.locator(".overview")).to_be_visible()
        check_width(other)
        other.goto(site+"/solve?"+review)
        expect(other.get_by_role("alert")).to_be_visible()
        assert original not in other.locator("body").inner_text()
        other.context.close()
        staff=client(browser,site,admin)
        expect(staff.locator(".admin-page .admin-row")).to_have_count(2)
        assert original not in staff.locator("body").text_content()
        check_width(staff)
        staff.screenshot(path=SHOTS/"portal-admin.png")
        staff.context.close()
        page.locator(".composer textarea").fill("Hãy viết một bài hát về món phở.")
        page.locator(".send").click()
        refusal=page.locator(".answer-body .legal").last
        expect(refusal).to_have_text("Đây là câu hỏi nằm ngoài phạm vi của tôi. Tôi là mô hình được thiết kế để cung cấp các câu trả lời đúng barem chấm điểm của các bài thi môn Pháp Luật Đại Cương, tôi chỉ có khả năng giải đáp các vấn đề liên quan đến môn Pháp Luật Đại Cương.")
        expect(page.locator(".turn").last.locator(".sources,.review-note,.callout")).to_have_count(0)
        page.locator("#account-strip form button").click()
        page.wait_for_url("**/login")
        page.context.close()
        print("PASS real portal registration, scope identity, reload, consent off, isolation and logout")
    with local_server(root,backing,admin) as site:
        page=client(browser,site,student,mobile=True)
        page.locator(".recent button").first.click()
        expect(page.locator(".answer-body .legal").first).to_have_text(original)
        check_width(page)
        page.get_by_role("button",name="Báo lỗi lời giải").first.click()
        page.locator(".feedback textarea").fill("Chia sẻ thử")
        page.locator(".feedback input[type=checkbox]").check()
        page.get_by_role("button",name="Gửi phản hồi").click()
        expect(page.locator(".actions").first).to_contain_text("Đã phản hồi")
        staff=client(browser,site,admin)
        expect(staff.locator(".admin-page .report")).to_contain_text("Chia sẻ thử")
        staff.locator(".report summary").first.click()
        expect(staff.locator(".report .legal")).to_have_text(original)
        staff.on("dialog",lambda d:d.accept())
        staff.locator(".admin-row").filter(has_text=student[0]).get_by_role("button",name="Thu hồi phiên").click()
        expect(staff.locator(".admin-page .callout")).to_contain_text("Đã thu hồi")
        # Clearing the login epoch may replace an in-flight navigation. Verify the
        # server-side revocation first, then wait for the final document and form.
        assert page.request.get(site + "/api/v1/me").status == 401
        page.evaluate("() => { setTimeout(() => location.reload(), 0) }")
        expect(page).to_have_url(site + "/login")
        expect(page.locator("form input[name=password]")).to_be_visible()
        assert prompt not in page.locator("body").inner_text()
        page.context.close()
        staff.context.close()
        print("PASS snapshot reload in second server, consent on, only shared turn visible and revocation")

if __name__=="__main__":
    args=argparse.ArgumentParser()
    args.add_argument("--engine-root",required=True,type=Path)
    engine=args.parse_args().engine_root.resolve(strict=True)
    sys.path.insert(0,str(engine))
    with tempfile.TemporaryDirectory(dir=FRONT/"tests") as folder, sync_playwright() as driver:
        root=Path(folder)
        prepare(root,engine)
        browser=launch(driver)
        try:exercise(browser,root)
        finally:browser.close()
