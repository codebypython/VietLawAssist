"""Produce the private study handout from the four approved static files."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

FRONT = Path(__file__).resolve().parents[1]
DOCS = FRONT.parents[1] / "docs/product-v2"
NAME = "VietLaw-dung-thu.zip"


def build():
    exercise = "VietLaw-8-bai.html"
    sheet = (FRONT / "src" / exercise).read_text(encoding="utf-8")
    if sheet != (DOCS / exercise).read_text(encoding="utf-8"):
        raise ValueError("Different in-app and student handouts")
    out = BytesIO()
    with ZipFile(out, "w") as stream:
        for path in (
            DOCS / "VietLaw-huong-dan.pdf",
            DOCS / exercise,
            DOCS / "VietLaw-8-bai.pdf",
            FRONT / "src/VietLaw-on-tap.pdf",
        ):
            data = sheet.encode("utf-8") if path.name == exercise else path.read_bytes()
            meta = ZipInfo(path.name, (2026, 12, 13, 13, 44, 0))
            meta.create_system = 0
            stream.writestr(meta, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(out) as check:
        if check.testzip() is not None:
            raise ValueError("Invalid package")
    return out.getvalue()


if __name__ == "__main__":
    packaged = build()
    (DOCS / NAME).write_bytes(packaged)
    print(NAME, sha256(packaged).hexdigest())
