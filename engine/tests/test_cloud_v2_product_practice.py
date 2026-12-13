"""Keep the downloadable study sheet identical to the standalone handout."""

from io import BytesIO
from pathlib import Path
from runpy import run_path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
FRONT = ROOT / "VietLawAssist_Cloud_V2/frontend/src"
DOCS = ROOT / "docs/product-v2"


def test_offline_practice_handout():
    name = "VietLaw-8-bai.html"
    sheet = (FRONT / name).read_text(encoding="utf-8")
    assert sheet == (DOCS / name).read_text(encoding="utf-8")
    assert sheet.count("<article ") == 8 and "\ufffd" not in sheet
    for api in (
        "fetch(",
        "XMLHttpRequest",
        "localStorage",
        "sessionStorage",
        "sendBeacon",
    ):
        assert api not in sheet
    package = run_path(str(FRONT.parent / "tests/package_practice.py"))
    with ZipFile(BytesIO(package["build"]())) as archive:
        assert archive.testzip() is None
        assert set(archive.namelist()) == {
            name,
            "VietLaw-8-bai.pdf",
            "VietLaw-on-tap.pdf",
            "VietLaw-huong-dan.pdf",
        }
        assert archive.read(name).decode("utf-8").replace("\r\n", "\n") == sheet
        for item in archive.namelist():
            if item.endswith(".pdf"):
                folder = FRONT if item == "VietLaw-on-tap.pdf" else DOCS
                assert archive.read(item) == (folder / item).read_bytes()


def test_self_study_answers_preserve_offline_sources_and_legal_cautions():
    import base64
    import hashlib
    import re

    doc = (DOCS / "VietLaw-loi-giai.html").read_text(encoding="utf-8")
    (script,) = re.findall("<script>(.*?)</script>", doc, re.DOTALL)
    key = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    assert "default-src 'none'" in doc and f"script-src 'sha256-{key}'" in doc
    for api in (
        "fetch(",
        "XMLHttpRequest",
        "localStorage",
        "sessionStorage",
        "sendBeacon",
    ):
        assert api not in doc
    assert "\ufffd" not in doc and "Câu trả lời có thể chưa chính xác" in doc
    assert len(re.findall('<article id="bai[1-8]">', doc)) == 8
    assert doc.count('class="warn"') == 8
    assert doc.count('class="source"') == 20
    assert doc.count('aria-label="Xem căn cứ') == 28
    assert doc.count("400,000,000</td>") == 2
    assert "Điều 119" in doc and "Điều 129" not in doc and "Điều 652" not in doc
    links = re.findall(r'href="#([^"]+)"', doc)
    targets = re.findall(r' id="([^"]+)"', doc)
    assert len(targets) == len(set(targets)) and set(links) <= set(targets)
    external = re.findall(r'href="(?!#)([^"]+)"', doc)
    assert len(external) == 20
    assert all(
        url.startswith(("https://vbpl.vn/", "https://datafiles.chinhphu.vn/"))
        for url in external
    )
