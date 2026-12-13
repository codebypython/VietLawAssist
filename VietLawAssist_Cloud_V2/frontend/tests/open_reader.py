"""Generate the illustrated companion from original notes, verify the text and six VOER links."""
from html import escape
from pathlib import Path
import json
from urllib.parse import quote
from pypdf import PdfReader
from playwright.sync_api import sync_playwright
from browser_support import launch

base=Path(__file__).resolve().parents[1]
notes=json.loads((base/"src/open-sections.json").read_text(encoding="utf-8"))
target=base/"src/VietLaw-on-tap.pdf"
license_url="https://creativecommons.org/licenses/by/3.0/"
html="""<!DOCTYPE html><html lang="vi"><meta charset="utf-8"><title>VietLaw · Sáu chủ đề Pháp luật đại cương</title>
<style>
@page {size:A4; margin:0}
*{box-sizing:border-box}body{margin:0;font-family:"Segoe UI",Arial,sans-serif;color:#122544}
article{height:296.75mm; break-after:page;padding:19mm 21mm 15mm;display:flex;flex-direction:column;position:relative}
article:last-child{break-after:auto}header,footer{display:flex;align-items:center;justify-content:space-between}
header{padding-bottom:17px;border-bottom:1px solid #c7d7e5;font-size:14px;font-weight:600;color:#56647b}
header b{font-size:23px;letter-spacing:-1px;color:#0b56cb}
h1{font-size:36px;line-height:1.2;letter-spacing:-1.1px;margin:10px 0 21px}
h2{color:#0b56cb;font-size:14px;text-transform:uppercase;letter-spacing:1.2px;margin:0}
p{font-size:17px;line-height:1.5;margin:0 0 12px}section{margin:4px 0 17px}
strong{display:block;font-size:17px;margin-bottom:5px}
.lead{font-size:19px;line-height:1.48;color:#263d59}
.label{display:flex;align-items:center;gap:14px;margin-top:26px}
.label span{background:#e9f0ff;border-radius:9px;padding:5px 9px;color:#1748a0;font-size:14px;font-weight:700}
aside{background:#eff4ff;border-left:4px solid #2460ba;padding:15px 21px 6px;margin:0 0 20px}
aside strong{color:#144fba}aside p{font-size:16px}
.note{margin-top:auto;border-top:1px solid #ccd7e5;padding-top:16px}
.note p,footer{color:#485b76;font-size:13px;line-height:1.52}
footer{margin-top:4px}a{color:#064db4}footer b{font-size:15px;color:#0b56cb}
</style><body>"""
assert len(notes)==6
for i,n in enumerate(notes,1):
    assert n["page"]==i and n["url"].startswith("https://voer.edu.vn/m/")
    href=n["url"]+"#:~:text="+quote(n["heading"],safe="")
    html+=f"""<article><header><b>VietLaw</b><span>PHÁP LUẬT ĐẠI CƯƠNG　/　ĐỌC THÊM</span></header>
      <div class="label"><span>0{i}</span><h2>{escape(n['group'])}</h2></div>
      <h1>{escape(n['title'])}</h1><p class="lead">{escape(n['lead'])}</p>"""
    for title,value in n["sections"]:
        html+=f"<section><strong>{escape(title)}</strong><p>{escape(value)}</p></section>"
    html+=f"""<aside><strong>Tự kiểm tra</strong><p>{escape(n['question'])}</p>
      <p><b>Gợi ý. </b>{escape(n['hint'])}</p></aside>
      <div class="note"><p>Nguồn đọc thêm · VOER, {escape(n['module'])}, cập nhật {n['date']}.<br>
      <a href="{href}">Mở mục “{escape(n['heading'])}”</a> · <a href="https://voer.edu.vn/profile/435">Hồ sơ 435</a> · <a href="{license_url}">CC BY 3.0</a></p>
      <p>VietLaw biên soạn lại phần lý thuyết và thêm bài tập. Nguồn trực tuyến không phân trang, chưa hiện tên tác giả.
      Số trang thuộc tập ôn này. Hãy kiểm tra văn bản hiện hành khi áp dụng pháp luật.</p></div>
      <footer><span>Bản ôn tập 1.0　·　13/12/2026</span><b>{i} / 6</b></footer></article>"""
with sync_playwright() as d:
    b=launch(d)
    try:
        p=b.new_page()
        p.set_content(html+"</body></html>")
        p.emulate_media(media="print")
        assert p.locator("article").evaluate_all("els => els.every(el=>el.scrollHeight<=el.clientHeight+1)")
        p.pdf(path=target,print_background=True,prefer_css_page_size=True,tagged=True,outline=True)
    finally:b.close()
doc=PdfReader(target)
assert len(doc.pages)==6
for n,page in zip(notes,doc.pages):
    text=" ".join(page.extract_text().split())
    assert n["title"] in text and "Tự kiểm tra" in text and "�" not in text,text[:360]
    links=[c.get_object()["/A"]["/URI"] for c in page["/Annots"]]
    assert license_url in links and any(url.startswith(n["url"]+"#:~:text=") for url in links)
    print("OK",n["page"],n["title"],len(links))
