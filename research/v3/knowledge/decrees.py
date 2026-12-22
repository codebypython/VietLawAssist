"""Compare pinned seed rows to public Government PDFs. Keep only metadata."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import unicodedata
from urllib.request import Request, urlopen

from .official import AuditError
from .recovery import no_links, publish
from .special_laws import load_seed

DATA = "https://datafiles.chinhphu.vn/cpp/files/vbpq"
GAZETTE = "https://congbaocdn.chinhphu.vn/CongBaoCP/VanBan"
PINS = {
    "144": (DATA + "/2022/01/144.signed.pdf",
            "7baad192cc56050a3d07e1261ab04642e5ff873cd9f1969ca29234ac432e7d96"),
    "282": (DATA + "/2025/11/282-cp.signed.pdf",
            "84b0a58b766bb85826ea22e91bf78a7da3efa5c71568459fdf56bf78fe3f8750"),
    "168": (GAZETTE + "/2024/12/43733/54010-1-202575-76168-2024-nd-cp.pdf",
            "d771ae0ac2c72f03ea5d5e97f5dd463dde73d2a6be8cb0187660873f5232664d"),
    "36a": (GAZETTE + "/2024/6/42555/51486-1-2024977-97836-2024-qh15.pdf",
            "e83b092fd1e93a63d3082424bd63e7ad99afcf39ba3729f6d82ce19fe8b33690"),
    "36b": (GAZETTE + "/2024/6/42555/51422-1-2024979-98036-2024-qh15.pdf",
            "55ba152f3abe925d9a75418c3e61bc0122824db41a0d2352053dbff2c6264f8c"),
}
WINDOWS = {
    "ND1442021": ("144", "ocr", {5: (6, 6), 7: (7, 12), 15: (30, 32),
                                21: (38, 45), 54: (68, 68)}),
    "ND2822025": ("282", "ocr", {5: (5, 6), 7: (6, 13)}),
    "ND1682024": ("168", "text", {7: (18, 25)}),
    "TTATGTDB2024": ("36", "text", {9: (7, 10), 33: (6, 8)}),
}
HEADING = re.compile(r"^\s*(?:Điều|Ðiều|Diều)\s+(\d+)\.\s+(.+)\s*$")
BOUNDARY = re.compile(r"^\s*(?:Chương\s+[IVXLCDM]+\s*$|TM\.\s+CHÍNH PHỦ\b)")


@dataclass(frozen=True)
class Provision:
    title: str
    body: str


def norm(value):
    return " ".join(unicodedata.normalize("NFC", value).split())


def parse_paragraphs(lines, number, last_article):
    """Check complete-number sequences and strict document identity in fixtures."""
    if not any(number in line for line in lines[:25]):
        raise AuditError("wrong document number")
    articles = {}
    current = None
    for line in lines:
        head = HEADING.fullmatch(line)
        if head:
            current = int(head[1])
            if current in articles or not 1 <= current <= last_article:
                raise AuditError("unexpected article order")
            articles[current] = [head[2], []]
        elif BOUNDARY.match(line):
            if "CHÍNH PHỦ" in line:
                break
            current = None
        elif current is not None:
            articles[current][1].append(line)
    if list(articles) != list(range(1, last_article + 1)):
        raise AuditError("incomplete article sequence")
    return {n: Provision(title, norm(" ".join(body))) for n, (title, body) in articles.items()}


def transition_282(effect, transition):
    date = norm(effect).casefold()
    clause = norm(transition).casefold()
    if "15 tháng 12 năm 2025" not in date or "144/2021/nđ-cp" not in date:
        raise AuditError("missing repeal or start date")
    if not all(pattern in clause for pattern in (
        "xảy ra và kết thúc trước", "tại thời điểm thực hiện",
        "vẫn đang diễn ra", "tại thời điểm ban hành quyết định",
    )):
        raise AuditError("incomplete Article 70 transition branches")
    return {
        "effective_from": "2025-12-15",
        "article_14_effective_from": "2026-01-01",
        "replacement": "144/2021/NĐ-CP",
        "location": "Signed PDF p.95, Điều 69 and 70",
        "rules": {
            "finished_before_then_discovered_or_pending": "Apply provisions in force when the act occurred.",
            "started_before_and_continuing": "Apply Decree 282/2025 under Article 70(2).",
            "decision_before_and_still_under_complaint": "Apply provisions in force when the penalty decision was issued.",
        },
        "scope": "Article 70 enumerated regulated areas. Check earlier partial repeals separately.",
    }


def population(base):
    output = {}
    for doc in load_seed(base):
        code = doc["code"]
        if code in WINDOWS:
            output[code] = {int(x["article_number"]): x for x in doc["articles"]}
    if {code: set(rows) for code, rows in output.items()} != {
        code: set(spec[2]) for code, spec in WINDOWS.items()
    }:
        raise AuditError("different pinned seed population")
    return output


def pdf_bytes(spec):
    url, expected = spec
    with urlopen(Request(url, headers={"User-Agent": "VietLawAssist corpus audit"}),
                 timeout=14) as response:
        if response.url != url:
            raise AuditError("public source redirected")
        raw = response.read(8 * 1024 * 1024)
    if not raw.startswith(b"%PDF") or sha256(raw).hexdigest() != expected:
        raise AuditError("public PDF digest changed")
    return raw


def command(raw, *args):
    result = subprocess.run(args, input=raw, capture_output=True, check=True, timeout=32)
    return result.stdout


def read_page(raw, format_kind, page):
    if format_kind == "ocr":
        image = command(raw, "pdftocairo", "-png", "-gray", "-r", "140", "-f", str(page),
                        "-l", str(page), "-singlefile", "-", "-")
        payload = command(image, "tesseract", "stdin", "stdout", "-l", "vie", "--psm", "3")
    else:
        payload = command(raw, "pdftotext", "-f", str(page), "-l", str(page), "-layout",
                          "-enc", "UTF-8", "-", "-")
    return payload.decode("utf-8").splitlines()


def extract(rows, article):
    start = next((i for i, row in enumerate(rows) if (m := HEADING.fullmatch(row))
                  and int(m[1]) == article), None)
    if start is None:
        raise AuditError(f"missing heading for article {article}")
    end = next((i for i in range(start + 1, len(rows)) if (m := HEADING.fullmatch(rows[i]))
                and int(m[1]) == article + 1), None)
    if end is None:
        raise AuditError(f"missing end for article {article}")
    return HEADING.fullmatch(rows[start])[2], norm(" ".join(
        line for line in rows[start + 1:end] if not re.fullmatch(
            r"\s*(?:\d+|CÔNG BÁO.{0,180})\s*", line, flags=re.IGNORECASE
        ) and not BOUNDARY.match(line)
    ))


def audit(base):
    pinned = population(base)
    with ThreadPoolExecutor(max_workers=5) as pool:
        raw = dict(zip(PINS, pool.map(pdf_bytes, PINS.values()), strict=True))
    windows = {(key, mode, n) for code, (prefix, mode, articles) in WINDOWS.items()
               for number, (first, end) in articles.items()
               for key in [prefix+("a" if number == 9 else "b") if prefix == "36" else prefix]
               for n in range(first, end+1)}
    windows.add(("282", "ocr", 95))
    os.environ["OMP_THREAD_LIMIT"] = "1"
    windows = sorted(windows)
    with ThreadPoolExecutor(max_workers=6) as pool:
        pages = dict(zip(windows, pool.map(
            lambda key: read_page(raw[key[0]], key[1], key[2]), windows
        ), strict=True))
    output = []
    for code, (prefix, mode, articles) in WINDOWS.items():
        for number, (first, end) in articles.items():
            key = prefix+("a" if number == 9 else "b") if prefix == "36" else prefix
            lines = [line for n in range(first, end+1) for line in pages[key, mode, n]]
            complete = True
            try:
                title, text = extract(lines, number)
            except AuditError:
                complete = False
                head = next((m for line in lines if (m := HEADING.fullmatch(line))
                             and int(m[1]) == number), None)
                title = head[2] if head else ""
                text = ""
            seed = pinned[code][number]
            expected = norm(seed["full_text"])
            # Original OCR errors and text-layer wrapping require page review.
            title_differs = not norm(seed["title"]).startswith(
                f"Điều {number}. " + norm(title)
            )
            comparison = "DIFF_CONTENT"
            if not complete:
                comparison = "LOCATOR_REVIEW_REQUIRED"
            elif mode == "ocr":
                comparison = "OCR_REVIEW_REQUIRED"
            elif expected == text:
                comparison = "MATCH_NFC_WHITESPACE"
            elif text.startswith(expected):
                comparison = "DIFF_TRAILING_CLAUSE_OMITTED"
            output.append(dict(
                code=code, article=str(number), comparison=comparison,
                official_sha256=sha256(text.encode()).hexdigest() if complete else None, source_sha256=PINS[key][1],
                location=(f"PDF pages {first}–{end}, Điều {number}" if complete else
                          f"Candidate PDF pages {first}–{end}, verify Article {number} boundary"),
                url=PINS[key][0], title_review=title_differs,
                seed_sha256=sha256(expected.encode()).hexdigest(),
                limitations=["Original dated version. Applicability, amendments and transition require review.",
                             "OCR-derived fingerprint and bounds; verify visually."
                             if mode == "ocr" else "Text-layer extraction and layout require review."],
            ))
    transition_page = "\n".join(pages["282", "ocr", 95])
    records = re.split(r"(?m)^Điều 70\.", transition_page, maxsplit=1)
    if len(records) != 2:
        raise AuditError("missing Article 70")
    applicability = transition_282(*records)
    applicability["pdf_sha256"] = PINS["282"][1]
    applicability["url"] = PINS["282"][0]
    return {"task": "K06", "status": "PENDING_REVIEW", "public_artifacts": {
        code: {"url": details[0], "sha256": details[1]} for code, details in PINS.items()
    }, "transition_282": applicability, "rows": output}


def main():
    base = Path.home() / ".codex/vietlaw-v3"
    path = base / "03-knowledge/evidence/decrees-002/audit.json"
    no_links(path)
    result = audit(base)
    publish(path, result)
    print(json.dumps({"status": result["status"], "rows": len(result["rows"])}))


if __name__ == "__main__":
    main()
