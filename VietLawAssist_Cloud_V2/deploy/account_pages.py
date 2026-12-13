"""Server-rendered account pages for the restricted VietLaw workspace."""
from __future__ import annotations
from html import escape as esc
import base64
import hashlib
from pathlib import Path
import time
import re

from starlette.responses import HTMLResponse

from .pilot_accounts import MAX_ACCOUNTS

FULL_MESSAGE = f"Nhóm dùng thử đã đủ {MAX_ACCOUNTS} tài khoản."


ICONS={
    "scale":'<path d="M12 3v17M6 21h12M3 7l9-2 9 2M5 7l-4 8q4 4 8 0L5 7m14 0-4 8q4 4 8 0l-4-8"/>',
    "book":'<path d="M12 6C9 4 6 3 2 4v15q5-1 10 2 5-3 10-2V4Q17 3 12 6v15"/>',
    "pen":'<path d="m15 5 4 4M4 20l5-1L21 7a3 3 0 0 0-4-4L5 15l-1 5zM13 21h8"/>',
    "check":'<path d="M12 2 3 6v6c0 5 5 8 9 10 4-2 9-5 9-10V6zM8 12l3 3 5-6"/>',
    "arrow":'<path d="M4 12h16m-6-6 6 6-6 6"/>',
    "clock":'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l4 2"/>',
    "exit":'<path d="M10 3H4v18h6m-1-9h12m-5-5 5 5-5 5"/>',
    "grid":'<path d="M3 3h7v7H3zm11 0h7v7h-7zM3 14h7v7H3zm11 0h7v7h-7z"/>',
    "file":'<path d="M13 3H5v18h14V9l-6-6v6h6M8 13h8m-8 4h5"/>',
    "person":'<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
}


def icon(name):
    return ('<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        +ICONS[name]+'</svg>')


def brand():
    return '<a class="brand" href="/"><i>'+icon("scale")+'</i>VietLaw</a>'


def illustration():
    # Original courthouse drawing, with perspective steps and a rising moon.
    columns="".join(f'<g transform="translate({x} 0)"><path d="M-12 126h24l-3 7H-9Z M-7 133H7l2 75H-9Z M-10 208h20l3 6h-26Z"/><path d="M-3 138v65m6-65v65"/></g>' for x in (96,144,192,240,288,336))
    return f"""<svg class="court" aria-hidden="true" viewBox="0 0 440 254" fill="none">
    <circle cx="265" cy="124" r="101" fill="#efd194"/>
    <g stroke="#f7e3ba" stroke-width="1.2" opacity=".64">
    <path d="M0 199Q112 140 224 184T440 158 M0 183Q60 194 115 151T440 192 M6 214h428 M22 221h396"/>
    <path d="M25 104h45m-31-7h46m273-31h35m-42 7h64"/>
    <circle cx="265" cy="124" r="114" stroke-dasharray="2 5"/></g>
    <g stroke="#f7e3ba" fill="#123e36" stroke-width="1.8" stroke-linejoin="round">
    <path d="M71 120h289v96H71Z M56 111 216 45 376 111v7H56Z"/>
    <path d="m80 107 136-54 136 54zm-16 12h304v7H64Z"/>
    {columns}
    <path d="M62 215h308v7H62z M51 222h330v7H51z M39 229h354v7H39z M25 236h382v7H25z"/>
    <path d="M216 69v31m-11 0h22m-29-22 18-4 18 4m-36 0-7 14q7 5 14 0zm36 0-7 14q7 5 14 0z"/>
    <path d="M9 243h414M31 249h369"/>
    </g></svg>"""


CSS = """
*{box-sizing:border-box}body{margin:0;background:#f6f8f6;color:#1a312c;font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
h1,h2,h3,p{margin:0}a{color:#116750;text-decoration:none}a:hover{text-decoration:underline}
button,input{font:inherit}button,a{touch-action:manipulation}button{cursor:pointer}
:focus-visible{outline:3px solid #c4923f;outline-offset:3px}.icon{height:21px;width:21px;flex:none;vertical-align:middle}
.brand,.btn,.out,.menu,.row,.top,.mark,.jump,.logo,.side,.course,.clock{display:flex;align-items:center}
.brand{font-size:24px;font-weight:750;letter-spacing:-.9px;gap:10px;line-height:1;color:inherit}
.brand i,.unit,.avatar,.historyIcon{display:grid;place-items:center;flex:none}
.brand i{width:39px;height:39px;border-radius:12px;background:#165948;color:white}
.brand .icon{width:26px;height:26px}.brand:hover,.btn:hover,.jump:hover,.card:hover{text-decoration:none}
.entry{min-height:100svh;display:grid;place-items:center;padding:32px 5vw;background:#f1f4ee}
.pair{width:min(100%,1020px);display:grid;grid-template-columns:46% 54%;border-radius:26px;overflow:hidden;background:#fff;border:1px solid #dce6df;box-shadow:0 12px 64px #12382b0e}
.cover{background:#103f36;display:flex;flex-direction:column;gap:28px;padding:46px;color:#fffaf0}
.cover .brand i{background:#f7e8c7;color:#114238}.cover .slogan{margin:auto 0 0;font:normal 44px/1.14 Georgia,serif;letter-spacing:-1.4px}
.cover .slogan em{color:#f5db9f;font-weight:normal}.cover p{color:#c5d9d1;font-size:16px;max-width:340px}
.court{width:100%;height:auto;display:block}.panel{padding:56px clamp(25px,6vw,76px);display:flex;flex-direction:column;justify-content:center;min-height:574px}
.panel h1,.welcome h1{font-size:32px;font-weight:700;letter-spacing:-1.05px;line-height:1.25;overflow-wrap:anywhere}
.muted,.small,small{color:#60746c}.muted{margin-top:8px}.small,small{font-size:13px}.form{margin:23px 0 18px}
.field{display:block;font-weight:600;font-size:14px;margin:0 0 18px}.field input{display:block;width:100%;padding:12px 14px;border:1px solid #c9d5d0;background:white;border-radius:10px;margin-top:7px;font-weight:400;font-size:16px;color:#1a312c}
.field input:focus{outline:2px solid #96c4b5;outline-offset:1px}.field small{font-weight:400;margin-top:5px;display:block}
.btn{display:inline-flex;justify-content:center;gap:12px;border:0;background:#155c4b;color:#fff;padding:12px 20px;border-radius:10px;font-weight:650}
.btn:hover{background:#104739}.btn .icon{width:18px}.form .btn{width:100%;margin-top:6px;min-height:48px}
.error{margin:14px 0 -3px;border-radius:10px;padding:10px 14px;color:#922f23;background:#fff2ee}
.swap{font-size:14px;text-align:center}.swap a{font-weight:700}.panel footer{margin-top:24px;border-top:1px solid #e6ebe8;padding-top:18px;text-align:center}
.top{height:76px;padding:0 max(4vw,calc((100% - 1120px)/2));gap:30px;border-bottom:1px solid #dbe5df;background:white}
.top form{margin:0}.menu{margin-left:auto;gap:16px}.avatar{border-radius:50%;width:36px;height:36px;background:#e4f1eb;color:#226451;font-size:17px;font-weight:700}
.out{gap:8px;font-size:14px;padding:8px 4px;font-weight:600;border:0;background:none;color:#425851}
.out:hover{color:#983927}.out .icon{width:18px}.clock{gap:7px;font-size:13px;color:#5c726a}
.clock .icon{width:16px}.area{width:min(92%,1120px);margin:36px auto 0;padding-bottom:34px}
.welcome{display:flex;align-items:center;justify-content:space-between;margin-bottom:26px;gap:12px}
.cards{display:grid;grid-template-columns:1.5fr 1fr 1fr;gap:16px}
.card,.box{border:1px solid #dce5df;background:white;border-radius:18px;overflow:hidden;color:inherit}
.card{display:flex;position:relative;flex-direction:column;align-items:flex-start;gap:10px;min-height:234px;padding:24px;transition:box-shadow .2s,border-color .2s}
.card:hover{border-color:#7aaa96;box-shadow:0 6px 21px #174c3c0e}.card h2{font-size:23px;letter-spacing:-.65px}.card p{color:#5a7169;max-width:260px;font-size:14px;margin-top:-5px}
.unit{background:#e7f2ed;color:#11624d;border-radius:12px;width:43px;height:43px;margin-bottom:6px}.unit .icon{width:24px;height:24px}
.amber .unit{color:#8b5a15;background:#f9efd9}
.card.primary{background:#103f36;color:#fffaf1;border-color:#103f36}.primary .unit{background:#25564a;color:#f4dcab}.primary p{color:#d7e8e0;max-width:64%}
.jump{font-weight:650;gap:10px;font-size:14px;margin-top:auto;color:#16624d}.primary .jump{color:#f7dda6}.jump .icon{width:17px}
.primary .court{width:60%;position:absolute;right:-19%;bottom:4%;opacity:.86}
.section{display:grid;grid-template-columns:1.8fr 1fr;gap:20px;margin-top:24px}.box{padding:22px 24px}
.box h2{font-size:19px;letter-spacing:-.45px;display:flex;gap:10px;align-items:center;margin-bottom:12px}
.num{margin-left:auto;font-size:13px;color:#527368;font-weight:500;letter-spacing:0}
.course{border-top:1px solid #edf0ef;gap:12px;justify-content:space-between;min-height:43px;color:#445d54;font-size:14px}
.course b{color:#183c31;font-weight:650;white-space:nowrap}.empty{text-align:center;padding:22px 8px}
.empty b{display:block;margin:8px 0 4px}.empty .icon{color:#618475;width:34px;height:34px}
.row{border-top:1px solid #e7eeea;gap:12px;min-height:63px;padding:8px 0;color:#213f36}
.row .label{overflow:hidden;white-space:nowrap;text-overflow:ellipsis}.row small{margin-left:auto;white-space:nowrap}.row .icon{color:#3b7762}
.bottom{margin-top:22px;font-size:13px;color:#61786f}.reading{white-space:pre-wrap;overflow-wrap:anywhere;max-width:900px}
.reading h2{margin:22px 0 8px}.reading p{padding-bottom:18px;border-bottom:1px solid #e3eae6;line-height:1.8}
@media(max-width:920px){.card{padding:20px}.cards{grid-template-columns:1.15fr 1fr 1fr;gap:12px}.primary .court{display:none}.primary p{max-width:100%}.section{grid-template-columns:1.4fr 1fr}.cover{padding:32px}.cover .slogan{font-size:36px}.panel{padding:40px 28px}}
@media(max-width:720px){.entry{padding:0;background:white;place-items:start center}.pair{display:block;max-width:540px;border:0;box-shadow:none;border-radius:0}
.cover{position:relative;padding:27px 24px;gap:0;overflow:hidden;height:126px;justify-content:center}.cover .court{position:absolute;right:-40px;bottom:-5px;width:210px}.cover .slogan,.cover p{display:none}
.panel{min-height:0;padding:34px 24px}.panel h1,.welcome h1{font-size:26px}.cards,.section{display:flex;flex-direction:column;gap:12px}.section{margin-top:16px}
.top{height:64px;gap:8px;padding:0 5%}.brand{font-size:22px}.top .avatar{display:none}.out{font-size:13px}
.area{width:90%;margin:25px auto 0}.welcome{align-items:start;flex-direction:column;gap:8px;margin-bottom:18px}
.card{display:grid;grid-template-columns:auto 1fr auto;gap:4px 14px;min-height:0;padding:18px}.card h2{font-size:19px}.card p{grid-column:2;font-size:13px;margin:0}.card .unit{grid-row:1/3;margin:0}.card .jump{grid-column:3;grid-row:1/3;font-size:0;gap:0;align-self:center;margin:0}
.card .jump .icon{width:19px}.box{padding:18px}.box h2{font-size:18px}.row small{font-size:11px}.course{font-size:13px}
}
"""


def security_available():
    from importlib.util import find_spec
    return find_spec(".student_credentials", __package__) is not None


def entry_assets(root):
    """Read only the two operator-bundled enhancements. Forms also work without them."""
    if root is None:
        return "", ""
    dist = Path(root) / "VietLawAssist_Cloud_V2/frontend/dist"

    def read(ext, tag):
        try:
            text = (dist / ("account-entry." + ext)).read_text("utf8")
        except (OSError, UnicodeError):
            return ""
        if "</" + tag in text.lower() or "\x00" in text:
            return ""
        return text

    return read("css", "style"), read("js", "script")


def page(title,body,status=200,*,assets=("", "")):
    css, js = assets
    script = ""
    policy = "default-src 'none'; base-uri 'none'; form-action 'self'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'none'"
    if js:
        digest = base64.b64encode(hashlib.sha256(js.encode("utf8")).digest()).decode("ascii")
        policy += f"; script-src 'sha256-{digest}'"
        script = f"<script>{js}</script>"
    return HTMLResponse(f"""<!doctype html><html lang="vi"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1"><title>{esc(title)} · VietLaw</title>
    <link rel="icon" href="data:,"><style>{CSS}{css}</style></head><body>{body}{script}</body></html>""",
    status,headers={"Content-Security-Policy":policy})


def history_notice(volume):
    if volume:
        return "Lịch sử được giữ tối đa 30 ngày từ lần cập nhật cuối. Hãy tải bài cần giữ."
    return "Lịch sử có thể mất sau 7 ngày không truy cập. Hãy tải bài cần giữ."


def entry(reg=False,error="",status=200,name="",full=False,*,volume=False,
          account_security=False,assets=("", ""),notice=""):
    confirmation = f'<p class="notice" role="status">{esc(notice)}</p>' if notice else ""
    forgot = ('<p class="swap"><a href="/forgot">Quên mật khẩu?</a></p>'
              if account_security and not reg else "")
    action = "register" if reg else "login"
    title = "Tạo tài khoản" if reg else "Đăng nhập"
    lead = "Lưu bài làm và xem lại lời giải của bạn." if reg else "Tiếp tục học Pháp luật đại cương trên VietLaw."
    other = ('Đã có tài khoản? <a href="/login">Đăng nhập</a>' if reg else
             'Chưa có tài khoản? <a href="/register">Đăng ký</a>')
    hint = '<small>3–32 ký tự, bắt đầu bằng chữ hoặc số.</small>' if reg else ""
    minlength='minlength="8"' if reg else ""
    confirm = f"""<label class="field">Nhập lại mật khẩu<input required type="password" name="confirm"
        autocomplete="new-password" maxlength="128" {minlength}></label>""" if reg else ""
    warning = error or (FULL_MESSAGE if reg and full else "")
    alert = f'<p class="error" role="alert">{esc(warning)}</p>' if warning else ""
    return page(title,f"""<main class="entry"><div class="pair"><section class="cover">{brand()}
        <div class="slogan">Hiểu luật.<br><em>Vững lập luận.</em></div>
        <p>Từ tình huống thực tế đến điều luật, luyện cách giải thích từng kết luận.</p>
        {illustration()}</section>
        <section class="panel"><h1>{title}</h1><p class="muted">{lead}</p>{confirmation}{alert}
        <form method="post" action="/auth/{action}" class="form">
        <label class="field">Tên đăng nhập<input required name="username" autocomplete="username"
        autocapitalize="none" spellcheck="false" maxlength="32" value="{esc(name,quote=True)}">{hint}</label>
        <label class="field">Mật khẩu<input required type="password" name="password"
        autocomplete="{'new-password' if reg else 'current-password'}" {minlength} maxlength="128">
        {'<small>Ít nhất 8 ký tự. Hãy dùng mật khẩu riêng cho bản thử.</small>' if reg else ''}</label>
        {confirm}<button class="btn" type="submit">{'Đăng ký' if reg else 'Đăng nhập'} {icon('arrow')}</button>
        </form>{forgot}<p class="swap">{other}</p>
        <footer class="small">Bản dùng thử cho nhóm {MAX_ACCOUNTS} người · Chỉ dùng tình huống giả định.
        <br>{history_notice(volume)}</footer>
        </section></div></main>""",status,assets=assets)


def security(*, guards=None, name="", error="", status=200, code=None, assets=("", "")):
    alert = f'<p class="error" role="alert">{esc(error)}</p>' if error else ""
    new = """<label class="field">Mật khẩu mới<input required type="password" name="password"
        minlength="8" maxlength="128" autocomplete="new-password"><small>8–128 ký tự</small></label>
        <label class="field">Nhập lại mật khẩu mới<input required type="password" name="confirm"
        minlength="8" maxlength="128" autocomplete="new-password"></label>"""
    if code is not None:
        # Remove the one-time value before a page can enter the back/forward cache.
        assets = (assets[0], assets[1] + """
;window.addEventListener("pagehide", () => {
  const value = document.getElementById("recovery-code");
  if (value) value.textContent = "";
});
""")
        title = "Mã khôi phục mới"
        content = f"""<p class="muted">Lưu mã này ở nơi riêng tư. Mã chỉ hiện lần này, dùng được một lần
            và thay thế mã cũ. Ai có tên đăng nhập và mã này có thể đặt lại mật khẩu của bạn.</p>
            <p style="overflow-wrap:anywhere;margin:16px 0"><code id="recovery-code">{esc(code)}</code></p>
            <a href="/security">Trở lại Bảo mật</a>"""
    elif guards is None:
        title = "Đặt lại mật khẩu"
        content = f"""<p class="muted">Dùng mã đã tạo trong Bảo mật. Nếu chưa có mã hoặc đã mất mã,
            bạn không thể tự đặt lại mật khẩu tại đây.</p>{alert}
            <form method="post" action="/auth/reset-password" class="form">
            <label class="field">Tên đăng nhập<input required name="username" autocomplete="username"
              autocapitalize="none" spellcheck="false" maxlength="32"></label>
            <label class="field">Mã khôi phục<input required name="recovery_code" type="password"
              autocomplete="off" autocapitalize="none" spellcheck="false" maxlength="128"></label>
            {new}<button class="btn" type="submit">Đặt lại mật khẩu</button></form>
            <p class="swap"><a href="/login">Trở lại đăng nhập</a></p>"""
    else:
        title = "Bảo mật tài khoản"

        def form(action, caption, extra=""):
            return f"""<form method="post" action="{action}" class="form">
                <input type="hidden" name="account_session" value="{guards[action]}">
                <label class="field">Mật khẩu hiện tại<input required type="password" name="current_password"
                  maxlength="128" autocomplete="current-password"></label>
                {extra}<button class="btn" type="submit">{caption}</button></form>"""

        content = f"""<p class="muted">{esc(name)} · <a href="/dashboard">Trở lại Tổng quan</a></p>{alert}
            <h2>Đổi mật khẩu</h2><p class="small">Sau khi đổi hoặc đặt lại, mọi thiết bị phải đăng nhập lại.
            Mã khôi phục cũ cũng hết hiệu lực.</p>
            {form("/auth/change-password", "Đổi mật khẩu", new)}
            <h2>Mã khôi phục</h2><p class="small">Hãy tạo và cất riêng mã trước khi quên mật khẩu.
            Mỗi lần tạo mã mới, mã trước đó sẽ hết hiệu lực.</p>
            {form("/auth/recovery-code", "Tạo mã khôi phục mới")}"""
    return page(title, f"""<main class="entry"><div class="pair"><section class="cover">{brand()}
        {illustration()}</section><section class="panel"><h1>{title}</h1>{content}</section></div></main>""",
        status, assets=assets)


def nav(name):
    return f"""<header class="top">{brand()}<div class="menu"><span class="avatar">{esc(name[0].upper())}</span>
    <form action="/auth/logout" method="post"><button type="submit" class="out">{icon("exit")}Đăng xuất</button></form>
    </div></header>"""


def dashboard(name, rows, expires):
    def card(path,typ,label,text,link,style=""):
        art=illustration() if style=="primary" else ""
        return f"""<a class="card {style}" href="{path}"><span class="unit">{icon(typ)}</span>
            <h2>{label}</h2><p>{text}</p><span class="jump">{link} {icon('arrow')}</span>{art}</a>"""
    actions = (card("/solve","pen","Giải đề","Nhập tình huống để xem lập luận và căn cứ pháp lý.","Bắt đầu","primary")+
        card("/corpus","book","Tra cứu luật","Tìm điều khoản trong 4 văn bản pháp luật.","Mở thư viện")+
        card("/verifiers","check","Kiểm chứng","Kiểm tra thừa kế, độ tuổi, trích dẫn và lỗi OCR.","Chọn công cụ","amber"))
    entries="".join(f'<a class="row" href="/review/{rid}">{icon("file")}<span class="label">{esc(title)}</span>'
        f'<small>{esc(stamp)}</small>{icon("arrow")}</a>' for rid,title,stamp in rows)
    if not entries:
        entries=f'<div class="empty">{icon("book")}<b>Chưa có bài làm</b><p class="small">Bài đã gửi sẽ xuất hiện ở đây để bạn xem lại.</p></div>'
    laws="".join(f'<div class="course"><span>{label}</span><b>{n} điều</b></div>' for label,n in (
        ("Dân sự 2015",689),("Hình sự 2015",16),("Lao động 2019",1),("Ban hành VBQPPL 2025",7)))
    access = "AI chạy theo nhu cầu"
    if expires is not None:
        end = time.strftime("%H:%M ngày %d/%m", time.gmtime(expires + 25200))
        access = f"Dùng thử đến {end} (GMT+7)"
    return page("Tổng quan",nav(name)+f"""<main class="area">
    <section class="welcome"><div><h1>Chào {esc(name)}!</h1><p class="muted">Hôm nay bạn muốn học gì?</p></div>
    <span class="clock">{icon("clock")}{access}</span></section>
    <div class="cards">{actions}</div>
    <div class="section"><section class="box"><h2>{icon('clock')}Bài làm gần đây</h2>{entries}</section>
    <section class="box"><h2>Kho luật<span class="num">713 điều</span></h2>{laws}</section></div>
    <p class="bottom">Sau thời gian nghỉ, Qwen2.5-7B có thể cần khoảng một phút để trả lời câu đầu.
    Hãy đối chiếu căn cứ trước khi dùng lời giải.</p></main>""")


def review(name, turns):
    body="".join(f'<h2>{"Câu hỏi" if role=="user" else "Lời giải"}</h2><p>{esc(text)}</p>' for role,text in turns)
    return page("Xem bài",nav(name)+f'<main class="area reading"><a href="/dashboard">← Tổng quan</a>'
        f'<h1>Bài đã làm</h1><section class="box">{body}</section></main>')

CSS += """
:root{color-scheme:light dark;--ink:#132e29;--paper:#f4f6f5;--sheet:#fff;--border:#d4dfd9;--sub:#4c655b;--accent:#09684f}
body,.entry{background:var(--paper);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
.pair,.panel,.field input{background:var(--sheet);color:var(--ink);border-color:var(--border)}
.panel footer{border-color:var(--border)}.panel .muted,.panel small,.panel .small{color:var(--sub)}
.panel a,.tour a.signin{color:var(--accent)}
.tour{width:min(1120px,91%);margin:auto;padding:0 0 42px}
.tour header,.tour nav,.actions,.topics span,.topichead{display:flex;align-items:center}
.tour header,.topichead{justify-content:space-between}
.tour header{padding:19px 0 28px}.tour nav,.actions{gap:21px}
.tour a.signin{font-weight:600}.tour nav .btn{padding:10px 19px}
.spread{display:grid;grid-template-columns:1.1fr .9fr;align-items:center;padding:clamp(32px,5vw,68px);
  border-radius:28px;background:radial-gradient(ellipse at 85% 54%,#21554c,transparent 52%),#0c362f;color:#fff}
.spread .court{margin:auto;max-width:450px}
.spread h1{font-size:clamp(36px,4.8vw,61px);line-height:1.08;letter-spacing:-.048em;font-weight:650;margin:22px 0}
.spread h1 em{font-family:Georgia,serif;font-weight:400;color:#ffdc9b}
.spread p{max-width:42ch;color:#daebe4;font-size:clamp(16px,1.45vw,18px);line-height:1.62}
.spread .eyebrow{font-size:12px;letter-spacing:.15em;font-weight:650;color:#ffdc9b}
.actions{margin-top:28px}.actions a{color:white}.actions .btn{background:#fff8ea;color:#123a31}
.actions .btn:hover{background:#ffdc9b}
.topichead{margin:36px 0 18px}.topichead h2{font-size:24px;letter-spacing:-.03em}.topichead p,.tour footer{color:var(--sub)}
.topics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}
.topics span{border-radius:15px;background:var(--sheet);border:1px solid var(--border);gap:11px;padding:19px 15px;
  font-size:15px;font-weight:600}
.topics i{font-style:normal;font-weight:600;font-size:13px;color:var(--accent);font-variant-numeric:tabular-nums}
.tour footer{margin-top:26px;max-width:90ch;font-size:14px;line-height:1.65}
@media(max-width:960px){.topics{grid-template-columns:1fr 1fr}.topichead p{display:none}}
@media(max-width:700px){.spread{grid-template-columns:1fr;padding:28px 23px}.spread .court{width:75%;margin:18px auto 0}
.tour nav{gap:10px}.tour nav .btn{padding:8px 12px}.tour .brand{font-size:19px;gap:7px}
.tour header{padding-bottom:18px}.tour .brand i{width:32px;height:32px}.tour .brand .icon{width:21px}
.tour nav,.actions{font-size:14px}.actions{flex-wrap:wrap;gap:15px}.topics{gap:8px}.topics span{padding:13px 10px;gap:7px;font-size:14px;align-items:baseline}
.spread h1{font-size:clamp(28px,8.6vw,44px)}.topichead{margin-top:25px}}
@media(max-width:370px){.tour nav .btn{display:none}.topics{grid-template-columns:1fr}}
@media(prefers-color-scheme:dark){
:root{--ink:#e8f3f0;--paper:#111817;--sheet:#1d2927;--border:#384945;--sub:#b5c8c1;--accent:#8cdebf}
.entry .error{background:#492727;color:#ffc4b3}.panel .btn,.tour nav .btn,.tour .brand i{background:#16705b}
.spread{box-shadow:inset 0 0 0 1px #38564f}.panel input:focus{outline-color:var(--accent)}
}
"""


def landing(*,volume=False):
    labels = ("Đúng hay sai", "So sánh", "Giải thích", "Quan hệ pháp luật",
              "Vi phạm pháp luật", "Quy phạm pháp luật", "Tuổi chịu trách nhiệm hình sự", "Chia thừa kế")
    topics = "".join(f"<span><i>{i:02d}</i>{label}</span>" for i, label in enumerate(labels, 1))
    return page("Học Pháp luật đại cương", f"""<main class="tour">
    <header>{brand()}<nav><a class="signin" href="/login">Đăng nhập</a>
    <a class="btn" href="/register">Đăng ký</a></nav></header>
    <section class="spread"><div><div class="eyebrow">PHÁP LUẬT ĐẠI CƯƠNG · DUT</div>
    <h1>Đọc tình huống.<br><em>Hiểu căn cứ.</em></h1>
    <p>Luyện giải đề theo từng bước, mở điều luật ngay cạnh lời giải và xem lại bài đã làm trên mọi thiết bị.</p>
    <div class="actions"><a class="btn" href="/register">Tạo tài khoản {icon("arrow")}</a>
    <a href="#dang-bai">Xem dạng bài</a></div></div>{illustration()}</section>
    <section id="dang-bai"><div class="topichead"><h2>Tám dạng bài luyện tập</h2>
    <p>Tự nhận diện dạng bài hoặc chọn khi nhập đề</p></div>
    <div class="topics">{topics}</div></section>
    <footer>Bản dùng thử cho {MAX_ACCOUNTS} sinh viên. Chỉ nhập tình huống giả định. {history_notice(volume)}
    VietLaw hỗ trợ học tập. Hãy kiểm tra nguồn và hiệu lực văn bản trước khi dùng kết quả.</footer></main>""")
