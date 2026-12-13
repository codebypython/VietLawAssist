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
