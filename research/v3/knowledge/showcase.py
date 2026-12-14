"""Self-contained education display. No inference, connection or pilot material."""
from fractions import Fraction
from html import escape
from pathlib import Path
from .recovery import no_links, require, digest, load_json

HOME=Path.home()/".codex/vietlaw-v3/03-knowledge"
VIEW="drafts/demo-006/DEMO.html"
TITLES=["Quy phạm pháp luật","Quan hệ pháp luật","Vi phạm pháp luật","Thừa kế",
        "Tuổi chịu trách nhiệm hình sự","Câu hỏi đúng – sai","Pháp luật và đạo đức","Hỏi để làm rõ"]
LESSONS=[
("Một điều luật có luôn chứa đủ ba bộ phận của quy phạm?",
 "Không nhất thiết. Tìm điều kiện áp dụng, cách xử sự và chế tài. Ghi riêng phần nằm ở điều khác hoặc chưa đủ căn cứ xác định."),
("Khi mượn một chiếc xe đạp, cần phân tích những gì?",
 "Xác định bên cho mượn và bên mượn. Nêu quyền sử dụng, nghĩa vụ bảo quản và trả lại chính chiếc xe. Phân biệt vật được giao với lợi ích sử dụng."),
("Đồ vật hỏng sau khi bàn giao có đủ để quy lỗi?",
 "Chưa đủ. Cần xác định hành vi, căn cứ, lỗi và năng lực. Đối chiếu mặt khách quan, mặt chủ quan, chủ thể và khách thể. Chỉ phân loại khi đủ dữ kiện."),
("Người có tên trong di chúc luôn nhận toàn bộ phần được ghi?",
 "Sai. Trước khi chốt phải xét nghĩa vụ tài sản và người được bảo vệ bởi Điều 644. Chỉ bù phần còn thiếu, không cộng hai lần."),
("Có thể phân loại tội chỉ bằng mức án mà Tòa tuyên?",
 "Không. Xét tuổi khi thực hiện hành vi, tìm đúng khoản và mức cao nhất của khung, đối chiếu Điều 9 và Điều 12 BLHS theo phiên bản áp dụng."),
("Mọi người dưới 18 tuổi đều có cùng phạm vi tự giao dịch?",
 "Sai. Đối chiếu khoản 2 và khoản 4 Điều 21 BLDS. Trẻ dưới 6 tuổi và người từ đủ 15 đến dưới 18 tuổi có phạm vi khác nhau. Kiểm thêm loại giao dịch."),
("Một hành vi có thể vừa đúng pháp luật vừa phù hợp đạo đức?",
 "Có. Hoàn trả tiền vay đúng hạn vừa thực hiện nghĩa vụ vừa giữ chữ tín. Cần chỉ ra căn cứ pháp lý khi đánh giá nghĩa vụ."),
("Người đang giữ tài sản có được bán tài sản đó?",
 "Chưa thể kết luận từ việc đang giữ tài sản. Cần hỏi người bán là chủ sở hữu, đồng sở hữu, người mượn hay đại diện và phạm vi được phép định đoạt."),
]


def make_example():
    return {"net":360,"shares":2,"unit":"triệu đồng"}


def result(example,status):
    require(status in ("unknown","minor","adult"),"unknown legal scenario")
    if status=="unknown":
        return None
    share=Fraction(example["net"],example["shares"])
    minimum=share*Fraction(2,3)
    child=minimum if status=="minor" else Fraction(0)
    numbers=[minimum,child,example["net"]-minimum-child]
    require(all(v>=0 and v.denominator==1 for v in numbers) and sum(numbers)==example["net"],"math")
    return [int(v) for v in numbers]


def page():
    example=make_example()
    html=['''<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>VietLawAssist · Thử một tình huống</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f8f7f1;color:#0d3437;font:clamp(16px,1.35vw,21px)/1.48 system-ui,Arial,sans-serif}
main,header{max-width:1190px;margin:auto;padding:1.2rem 4%}header{display:flex;align-items:center;gap:1rem;justify-content:space-between;flex-wrap:wrap}
header b{font-size:1.25em}small{font-size:.78em;color:#40585a}a{color:#006659;text-underline-offset:.24em}
nav{display:flex;gap:1em;font-size:.85em;flex-wrap:wrap}h1,h2,h3,p{margin:0 0 .75em}h1,h2,h3{line-height:1.14;text-wrap:balance}
h1{font-size:clamp(2rem,4.2vw,3.4rem);letter-spacing:-.035em}h2{font-size:1.7em}section{padding:3.25rem 0;border-top:1px solid #c1d1c9}
#trial{padding:1rem 0 2rem;border:0}.eyebrow{color:#9a441b;font-size:.75em;font-weight:750;letter-spacing:.09em}
.columns{display:grid;grid-template-columns:1.03fr 1fr;gap:1.4rem}.scenario,.panel{border-radius:1.15rem;padding:clamp(1rem,2.1vw,1.7rem)}
.scenario{border:1px solid #cedad2;background:#fff}.panel{background:#073f40;color:#fff;display:none}
.panel small{color:#d4e9e2}.panel strong{color:#fbd897}.panel h3{font-size:1.3em}
.choices{display:flex;gap:.45em;flex-wrap:wrap;margin:1em 0 0}label{border:1px solid #b5ccc2;background:#f6f8f5;cursor:pointer;padding:.6em .85em;border-radius:.6em;font-size:.9em;font-weight:650}
label:hover{background:#d7ece4}input{position:absolute;opacity:0;width:1px;height:1px}
#u:checked~.columns .u,#m:checked~.columns .m,#a:checked~.columns .a{display:block}
#u:checked~.columns [for=u],#m:checked~.columns [for=m],#a:checked~.columns [for=a]{background:#036458;color:white;border-color:#036458}
input:focus-visible~.columns .choices{outline:3px solid #d58937;outline-offset:5px}
.total{display:flex;justify-content:space-between;font-weight:700;border-top:1px solid #78aaa5;padding-top:.55em}
.bar{display:flex;align-items:center;gap:.5em;font-size:.92em;margin:.6em 0}
.bar span{width:6.4em}.bar i{flex:1;background:#376564;height:.72em;border-radius:5px}
.bar i b{display:block;height:100%;background:#fbd897;border-radius:5px}
aside{border-left:4px solid #bb6325;padding-left:1em;margin:1em 0}.grid{display:grid;grid-template-columns:repeat(2,1fr);gap:.7em}
details{border:1px solid #c7d5cb;padding:1em;border-radius:.6rem;background:white}details p{margin-top:.9em}
summary{font-weight:700;cursor:pointer}summary:hover{color:#087360}.legal{padding:1.1em;background:#f3e5d0;border-radius:1em}
footer{font-size:.8em;color:#41585d;padding-bottom:2em}.answer{font-weight:700;color:#0b4f44}
@media(max-width:780px){.columns,.grid{grid-template-columns:1fr}section{padding:2em 0}}
@media print{.panel{display:block!important;background:white;color:#173c36;border:1px solid}nav,.choices{display:none}.columns{display:block}.panel strong,.panel small{color:#173c36}}
</style></head><body><header id="top"><b>VietLawAssist <small>V3.0</small></b>
<nav><a href="#trial">Thử chia thừa kế</a><a href="#source">Kiểm căn cứ</a><a href="#learn">8 mục ôn tập</a></nav>
<small>Minh họa ngoại tuyến · Chưa phát hành</small></header><main><section id="trial">
<p class="eyebrow">01 / TÌNH HUỐNG GIẢ ĐỊNH</p><h1>Đổi một dữ kiện, phần thừa kế thay đổi thế nào?</h1>
<input id="u" type="radio" name="age" checked><input id="m" type="radio" name="age"><input id="a" type="radio" name="age">
<div class="columns"><div class="scenario"><p>Di sản ròng <b>360 triệu đồng</b>. Di chúc hợp pháp dành toàn bộ cho một người bạn. Hàng thứ nhất chỉ có mẹ và một người con. Tất cả đều đủ điều kiện nhận và không từ chối.</p>
<p>Nếu đã thành niên, người con có khả năng lao động.</p><b>Tuổi con tại ngày mở thừa kế</b>
<div class="choices"><label for="u">Chưa rõ</label><label for="m">17 tuổi</label><label for="a">19 tuổi</label></div></div>
<div class="panel u"><p class="eyebrow" style="color:#fbd897">KẾT QUẢ · CẦN LÀM RÕ</p>
<h3>Ngày sinh của người con và ngày mở thừa kế là ngày nào?</h3>
<p>Chưa thể chốt phần của người con. Mỗi suất theo luật là 360 ÷ 2 = 180 triệu. Mức tối thiểu với mỗi người thuộc diện bảo vệ là ⅔ × 180 = <strong>120 triệu</strong>.</p>
<small>Chọn 17 tuổi hoặc 19 tuổi để xem hai bảng chia.</small></div>''']
    for status,cls,reason in [("minor","m","Mẹ và con chưa thành niên đều thuộc diện được bảo vệ."),
                              ("adult","a","Con thành niên có khả năng lao động. Trong giả định này chỉ mẹ có phần bắt buộc.")]:
        values=result(example,status)
        html.append(f'<div class="panel {cls}"><h3>Kết quả · triệu đồng</h3><p>{escape(reason)}</p>')
        for who,value in zip(["Mẹ","Con","Người bạn"],values,strict=True):
            html.append(f'<div class="bar"><span>{who}</span><i><b style="width:{100*value/360:.3f}%"></b></i><strong>{value}</strong></div>')
        html.append(f'<p class="total">Tổng đã chia <span>{sum(values)} / 360</span></p>'
                    '<small>Mỗi suất theo luật là 180. Mức tối thiểu là 120. Người bạn nhận phần còn lại theo di chúc.</small></div>')
    html.append('''</div><aside><small>Di sản ròng → suất theo luật → phần bắt buộc → di chúc → kiểm tổng.<br>
Căn cứ cần đối chiếu trong BLDS 2015 gồm Điều 611, 612, 615, 644 và 651. Chỉ minh họa một tình huống đơn giản.</small></aside>
</section><section id="source"><p class="eyebrow">02 / KIỂM CĂN CỨ</p><h2>Cùng nội dung, sai điểm dẫn</h2>
<div class="legal"><p><b>Điều 174 BLHS</b> · Bản dữ liệu cũ có một đơn vị mang nhãn điểm đ khoản 1. Phần nội dung trùng khớp ứng viên điểm d khoản 1 khi đối chiếu.</p>
<p class="answer">Tạm giữ trích dẫn. Kiểm tra lại trang gốc, phiên bản và ngày hiệu lực trước khi dùng.</p>
<small>Đây là phát hiện khi đối chiếu dữ liệu. Chưa xác nhận sửa văn bản.</small></div></section>
<section id="learn"><p class="eyebrow">03 / TỰ KIỂM TRA</p><h2>Tám mục ôn tập</h2>
<p>Mở từng mục để xem câu hỏi và giải thích ngắn.</p><div class="grid">''')
    for i,(title,(question,answer)) in enumerate(zip(TITLES,LESSONS,strict=True),1):
        html.append(f'<details data-lesson="{i}"><summary>{i:02} · {escape(title)}</summary>'
                    f'<p class="answer">{escape(question)}</p><p>{escape(answer)}</p></details>')
    html.append('''</div></section><footer>Ví dụ tự soạn. Trang trình diễn dùng các nhánh tính sẵn, không gọi mô hình, máy chủ hoặc dịch vụ bên ngoài.
Học liệu chưa có xác nhận chuyên môn độc lập. Không dùng làm tư vấn pháp lý. · <a href="#top">Về đầu trang</a></footer></main></body></html>''')
    return "".join(html)+"\n"


def verify_page(owner):
    path=owner/VIEW
    no_links(path)
    require(path.read_bytes()==page().encode(),"display mismatch")
    return path.stat().st_size


if __name__=="__main__":
    path=HOME/VIEW
    no_links(path)
    path.parent.mkdir(exist_ok=True)
    if not path.exists():
        with path.open("xb") as file:
            file.write(page().encode())
    print("verified",verify_page(HOME),digest(path))
