"""Replay the opt-in Article 11 of Law 36/2024/QH15 from pinned public sources."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from . import law_special

ARTICLE = ("TTATGTDB2024", "11")
MASTER_ID = "TTATGTDB2024_D11"
CHECKED_THROUGH = "2026-12-14"
EVIDENCE_JOURNAL = "unified/ops-007/traffic-corpus-027/candidate-v3/verified-traffic.json"
RECEIPT_SHA256 = "3fd379f3e7264b6077c05ff7a6f21d285c12e24be60b919e047f4aa4b13f771a"
GAZETTE_NOTE = (
    "Công báo PDF trang 11, điểm c khoản 3 ghi điểu khiển. "
    "Bản CSDL Bộ Tư pháp ghi điều khiển."
)
_PDF_KEY = "36a_pdf"
_TEXT_KEY = "traffic"


def _check_gazette(gazette: Path, content: str) -> None:
    data = subprocess.run(
        ["pdftotext", "-f", "10", "-l", "12", "-layout", "-enc", "UTF-8", str(gazette), "-"],
        check=True, capture_output=True,
    ).stdout.decode("utf-8")
    page_lines = (line for line in data.splitlines() if "CÔNG BÁO/Số 977 + 978" not in line)
    heading = "Điều 11. Chấp hành báo hiệu đường bộ"
    _, marker, extracted = " ".join(" ".join(page_lines).split()).partition(heading)
    misspelling = "phía bên trái người điểu khiển giao thông"
    if not marker or extracted.count(misspelling) != 1:
        raise ValueError("Unexpected Gazette text for Article 11")
    corrected = extracted.replace(misspelling, "phía bên trái người điều khiển giao thông", 1)
    gazette_text = f"{heading} {corrected.strip()}"
    if gazette_text != " ".join(content.split()):
        raise ValueError("Article 11 differs between Gazette and Ministry text")


def build_receipt(source_dir: Path) -> dict:
    paths = {key: source_dir / law_special.SOURCES[key].filename for key in (_PDF_KEY, _TEXT_KEY)}
    raw = {key: path.read_bytes() for key, path in paths.items()}
    for key, data in raw.items():
        if sha256(data).hexdigest() != law_special.SOURCES[key].sha256:
            raise ValueError(f"Official source SHA256 changed: {paths[key].name}")
    metadata = json.loads(raw[_TEXT_KEY])["data"]
    if (metadata["docNum"], metadata["agencyName"], metadata["effFrom"][:10]) != (
        "36/2024/QH15", "Quốc hội", "2025-01-01",
    ):
        raise ValueError("Unexpected instrument or effective date for Article 11")
    paragraphs = law_special._paragraphs(_TEXT_KEY, raw[_TEXT_KEY])
    law_special._mentions(paragraphs, "Luật này có hiệu lực thi hành từ ngày 01 tháng 01 năm 2025")
    row = law_special._row(ARTICLE[0], int(ARTICLE[1]), {_TEXT_KEY: paragraphs}, _TEXT_KEY, "2025-01-01")
    row["evidence_journal"] = EVIDENCE_JOURNAL
    row["locator"]["signed_or_gazette"].update(
        pdf_pages=[10, 12], printed_pages=[85, 87], transcription_note=GAZETTE_NOTE,
    )
    _check_gazette(paths[_PDF_KEY], row["content"])
    manifest = law_special._source_manifest()
    return {
        "schema": 1, "checked_through": CHECKED_THROUGH,
        "sources": {key: manifest[key] for key in (_PDF_KEY, _TEXT_KEY)},
        "editions": [row],
    }


def receipt_bytes(receipt: dict) -> bytes:
    return (json.dumps(receipt, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def load_editions(path: Path) -> dict[tuple[str, str], list[dict]]:
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != RECEIPT_SHA256:
        raise ValueError("Traffic statute receipt digest is not approved")
    payload = json.loads(raw)
    if (payload["schema"], payload["checked_through"]) != (1, CHECKED_THROUGH):
        raise ValueError("Unknown traffic statute receipt")
    (row,) = payload["editions"]
    if (row["law"], str(row["article"])) != ARTICLE or row["evidence_journal"] != EVIDENCE_JOURNAL:
        raise ValueError("Unexpected traffic statute receipt identity")
    return {ARTICLE: [row]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw = receipt_bytes(build_receipt(args.sources))
    if sha256(raw).hexdigest() != RECEIPT_SHA256:
        raise ValueError("Replayed traffic statute receipt differs from the approved digest")
    with args.output.open("xb") as output:
        output.write(raw)


if __name__ == "__main__":
    main()
