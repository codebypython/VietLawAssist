"""Compare official public documents with pinned evidence and inventory gazette links."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from html import unescape
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4
import argparse
import json
import re
import sys
import time
import unicodedata


ROOT = Path(__file__).resolve().parent
GAZETTE = "https://congbao.chinhphu.vn"
CIVIL = "https://vbpl.vn/van-ban/chi-tiet/bo-luat-dan-su-so-91-2015-qh13--95942"
LABOR = "https://vbpl.vn/van-ban/chi-tiet/b92f8500-f53f-11f1-8820-8728f93350ef"
PENAL = "https://datafiles.chinhphu.vn/cpp/files/vbpq/2025/9/135-vbhn-vpqh.pdf"
SOURCES = {
    "gazette_index": GAZETTE + "/",
    "civil_code": CIVIL,
    "penal_code": PENAL,
    "labor_amendment_52": LABOR,
}
PARSER_PINS = {
    "official.py": "3175f422855c7a82f1c846487ac52e51c803c25a2e98e43a7000fdd8e3b965b3",
    "special_laws.py": "9a5283c7a36c35213bb688bce383a549be691528d3c9eb30a42852526db14afe",
}
CIVIL_JOURNAL = "3741bedac8367cf1b5e49a7377c1c7feff438665e58f4278309109f86b6a0ff5"
LABOR_JOURNAL = "747e58d31b9875bbe2e9ebbd3d7745902f514cdf14c99066c0e3bfeb38ea2879"
MAX_BYTES = 16 * 1024 * 1024
SCHEMA = 1
ISSUE_LINK = re.compile(r"/cong-bao/cong-bao-so-[a-z0-9-]+-\d+\.htm")
DOC_LINK = re.compile(r"/van-ban/[a-z0-9][a-z0-9-]*-\d+\.htm")
ISSUE_TITLE = re.compile(r"^Công báo số (.+) ngày (\d{1,2})/(\d{1,2})/(\d{4})$", re.I)
HTML_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
CIVIL_TITLE = "Bộ luật 91/2015/QH13 của Quốc hội | CSDL quốc gia về pháp luật"
LABOR_TITLE = "Luật 52/2026/QH16 của Quốc hội"


def digest(data):
    return sha256(data).hexdigest()


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def normalize(value):
    return " ".join(unicodedata.normalize("NFC", value).split())


def checked_bytes(path, expected):
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or digest(data) != expected:
        raise ValueError(f"baseline hash or size mismatch in {path.name}")
    return data


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        raise ValueError(f"redirect rejected (HTTP {code})")


def fetch(url):
    if url not in SOURCES.values():
        raise ValueError("unregistered source URL")
    request = Request(
        url,
        headers={
            "User-Agent": "VietLawAssist/1.0 Educational statutory source audit",
            "Accept-Encoding": "identity",
            "Accept": "application/pdf" if url == PENAL else "text/html",
        },
    )
    opener = build_opener(ProxyHandler({}), NoRedirect())
    with opener.open(request, timeout=12) as response:
        if (response.status != 200 or response.geturl() != url
                or response.headers.get("Content-Encoding", "identity").lower() != "identity"):
            raise ValueError("unexpected HTTP response")
        if response.headers.get_content_type() != ("application/pdf" if url == PENAL else "text/html"):
            raise ValueError("unexpected content type")
        length = response.headers.get("Content-Length")
        if length is not None and (not length.isdecimal() or int(length) > MAX_BYTES):
            raise ValueError("invalid or excessive Content-Length")
        data = response.read(MAX_BYTES + 1)
    if not data or len(data) > MAX_BYTES or (length is not None and len(data) != int(length)):
        raise ValueError("empty, truncated or excessive response")
    return data


class GazetteLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.current = None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            attrs = dict(attrs)
            self.current = (attrs.get("href") or "", attrs.get("title") or "", [])
        if tag == "br" and self.current:
            self.current[2].append(" ")

    def handle_endtag(self, tag):
        if tag == "a" and self.current:
            href, title, chunks = self.current
            self.links.append((href, normalize(title), normalize("".join(chunks))))
            self.current = None

    def handle_data(self, data):
        if self.current:
            self.current[2].append(data)


def gazette_path(href):
    split = urlsplit(href)
    if split.scheme or split.netloc:
        if split.scheme != "https" or split.netloc != "congbao.chinhphu.vn":
            return None
    if split.query or split.fragment:
        return None
    return split.path


def collect_gazette(data):
    parser = GazetteLinks()
    parser.feed(data.decode("utf-8-sig"))
    parser.close()
    groups = {"issues": {}, "documents": {}}
    for href, title, visible in parser.links:
        path = gazette_path(href)
        if path is None:
            continue
        if ISSUE_LINK.fullmatch(path):
            issue = ISSUE_TITLE.fullmatch(visible) or ISSUE_TITLE.fullmatch(title)
            if not issue:
                continue
            date = datetime(int(issue[4]), int(issue[3]), int(issue[2])).date().isoformat()
            groups["issues"][GAZETTE + path] = {"title": issue[0], "date": date}
        elif DOC_LINK.fullmatch(path):
            title = max((value for value in (title, visible) if len(value) > 15),
                        key=len, default="")
            if not title:
                continue
            key = GAZETTE + path
            previous = groups["documents"].get(key, {}).get("title", "")
            groups["documents"][key] = {"title": max((previous, title), key=len)}
    if not groups["issues"] or not groups["documents"]:
        raise ValueError("gazette issue or document links missing")
    return groups


def capture_parsers(repository):
    parser_dir = repository / "research/v3/knowledge"
    for name, expected in PARSER_PINS.items():
        checked_bytes(parser_dir / name, expected)
    from research.v3.knowledge.official import capture_blds, decode_html
    from research.v3.knowledge.special_laws import capture

    def civil_articles(body):
        page = decode_html(body)
        title = HTML_TITLE.search(page)
        if not title or normalize(unescape(title[1])) != CIVIL_TITLE:
            raise ValueError("wrong civil code document identity")
        return capture_blds(page, range(1, 690))

    def labor_articles(body):
        _, articles = capture(decode_html(body), LABOR_TITLE, 6)
        return articles

    return {"civil_code": civil_articles, "labor_amendment_52": labor_articles}


def article_state(articles):
    bodies = {str(number): article.text for number, article in articles.items()}
    return {
        "normalized_sha256": digest(json_bytes(bodies)),
        "articles_sha256": {number: digest(text.encode("utf-8")) for number, text in bodies.items()},
        "headings_sha256": digest(json_bytes({
            str(number): article.heading.text for number, article in articles.items()
        })),
    }


def reference_data(knowledge, parsers):
    evidence = json.loads(checked_bytes(
        knowledge / "03-knowledge/evidence/official-recheck/official-evidence.json", CIVIL_JOURNAL
    ))
    civil = evidence["official_html"]["VBPL-95942"]
    penal = evidence["official_pdf"]["135/VBHN-VPQH"]
    labor_dir = knowledge / "unified/legal-social"
    labor = json.loads(checked_bytes(labor_dir / "verified-v3.json", LABOR_JOURNAL))["sources"]["labor_52"]
    if (civil["url"], penal["url"], labor["url"]) != (CIVIL, PENAL, LABOR):
        raise ValueError("URL pins do not match the evidence journals")
    civil_articles = {
        row["article"]: row["official_normalized_sha256"]
        for row in evidence["rows"] if row["code"] == "BLDS2015"
    }
    if set(civil_articles) != {str(number) for number in range(1, 690)}:
        raise ValueError("civil code reference inventory is incomplete")
    labor_articles = parsers["labor_amendment_52"](checked_bytes(labor_dir / "labor-future.src", labor["sha256"]))
    return {
        "civil_code": {
            "raw_sha256": civil["sha256"],
            "normalized_sha256": civil["logical_sha256"],
            "articles_sha256": civil_articles,
        },
        "penal_code": {"raw_sha256": penal["sha256"]},
        "labor_amendment_52": {"raw_sha256": labor["sha256"], **article_state(labor_articles)},
    }


def different_articles(current, baseline):
    return sorted(
        (number for number in current.keys() | baseline.keys() if current.get(number) != baseline.get(number)),
        key=int,
    )


def inventory_delta(current, previous):
    return {
        "appeared": sorted(current.keys() - previous.keys()),
        "no_longer_visible": sorted(previous.keys() - current.keys()),
        "metadata_changed": sorted(key for key in current.keys() & previous.keys() if current[key] != previous[key]),
    }


def observe(name, parsers, references, previous=None, fetch_bytes=fetch):
    url = SOURCES[name]
    try:
        data = fetch_bytes(url)
        raw_sha = digest(data)
        result = {"url": url, "bytes": len(data), "raw_sha256": raw_sha}
        prior = previous or {}
        if name == "gazette_index":
            inventory = collect_gazette(data)
            result.update(inventory)
            prior_inventory = prior.get("inventory")
            if prior_inventory:
                delta = {group: inventory_delta(entries, prior_inventory[group]) for group, entries in inventory.items()}
                result["changes_since_previous"] = delta
                result["status"] = "inventory_changed" if any(
                    values for changes in delta.values() for values in changes.values()
                ) else "inventory_unchanged"
            else:
                result["status"] = "inventory_baseline"
        else:
            reference = references[name]
            result["expected_raw_sha256"] = reference["raw_sha256"]
            result["raw_bytes_match_pinned"] = raw_sha == reference["raw_sha256"]
            if name == "penal_code":
                if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-1024:]:
                    raise ValueError("expected a complete PDF")
                matches = result["raw_bytes_match_pinned"]
                current_sha = raw_sha
            else:
                state = article_state(parsers[name](data))
                result.update(state)
                changed = different_articles(state["articles_sha256"], reference["articles_sha256"])
                result["changed_article_bodies_from_pinned"] = changed
                result["expected_normalized_sha256"] = reference["normalized_sha256"]
                result["headings_match_pinned"] = (
                    state["headings_sha256"] == reference["headings_sha256"]
                    if "headings_sha256" in reference else None
                )
                result["heading_changed_since_previous"] = (
                    state["headings_sha256"] != prior["headings_sha256"] if "headings_sha256" in prior else None
                )
                matches = (not changed and state["normalized_sha256"] == reference["normalized_sha256"]
                           and result["headings_match_pinned"] is not False
                           and result["heading_changed_since_previous"] is not True)
                current_sha = state["normalized_sha256"]
            result["status"] = "matches_pinned" if matches else "candidate_change"
            result["publication_changed_since_previous"] = (
                current_sha != prior["content_sha256"] if "content_sha256" in prior else None
            )
        if prior:
            result["previous_receipt"] = prior["receipt"]
        return result
    except (OSError, HTTPException, EOFError, ValueError, KeyError, IndexError, TypeError, AssertionError) as exc:
        return {"url": url, "status": "unverified", "error": f"{type(exc).__name__}: {str(exc)[:180]}"}


def history(directory):
    comparisons = {}
    for path in sorted(directory.glob("review-*.json"), reverse=True):
        try:
            with path.open("rb") as stream:
                saved = json.loads(stream.read(MAX_BYTES + 1))
            if saved.get("schema") != SCHEMA:
                continue
            for name, url in SOURCES.items():
                result = saved["sources"].get(name, {})
                if (name in comparisons or result.get("url") != url
                        or result.get("status") == "unverified"):
                    continue
                if name == "gazette_index":
                    inventory = {group: result[group] for group in ("issues", "documents")}
                    if all(isinstance(entries, dict) and entries for entries in inventory.values()):
                        comparisons[name] = {"receipt": path.name, "inventory": inventory}
                else:
                    content_sha = result.get("normalized_sha256") or result.get("raw_sha256")
                    if isinstance(content_sha, str) and re.fullmatch(r"[0-9a-f]{64}", content_sha):
                        previous = {"receipt": path.name, "content_sha256": content_sha}
                        if "headings_sha256" in result:
                            previous["headings_sha256"] = result["headings_sha256"]
                        comparisons[name] = previous
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            print(f"Skipped unreadable history {path.name}: {type(exc).__name__}", file=sys.stderr)
        if len(comparisons) == len(SOURCES):
            break
    return comparisons


def main():
    cli = argparse.ArgumentParser(allow_abbrev=False)
    cli.add_argument("--output", type=Path, help="Directory outside the checkout for review receipts")
    cli.add_argument("--interval-hours", type=int, help="Repeat in the foreground at this interval (at least one hour)")
    cli.add_argument("--knowledge", type=Path, required=True, help="VietLaw V3 evidence root")
    cli.add_argument("--check", action="store_true", help="Allow HTTPS GET to exactly the four registered public URLs")
    args = cli.parse_args()
    try:
        if args.interval_hours is not None and (not args.check or not 1 <= args.interval_hours <= 8760):
            cli.error("--interval-hours requires --check and an interval of 1 to 8760 hours")
        if args.check and args.output is None:
            cli.error("--check requires --output")
        parsers = capture_parsers(ROOT.parents[2])
        references = reference_data(args.knowledge.resolve(), parsers)
    except (OSError, ValueError, KeyError, ImportError) as exc:
        print(f"Local evidence unverified ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 2
    if not args.check:
        print("Local references loaded. Add --check to compare with the registered websites.")
        return 0

    try:
        return review(report_directory(args.output), parsers, references, args.interval_hours)
    except (OSError, ValueError) as exc:
        print(f"Cannot write review receipts: {exc}", file=sys.stderr)
        return 2


def report_directory(path):
    directory = path.resolve()
    if directory.is_relative_to(ROOT.parents[2]):
        raise ValueError("Use a receipt directory outside the source checkout")
    directory.mkdir(exist_ok=True, parents=True)
    return directory


def review(directory, parsers, references, interval_hours=None):
    while True:
        status = review_once(directory, parsers, references)
        if interval_hours is None:
            return status
        if status:
            print("Cần kiểm tra biên nhận nguồn pháp luật mới nhất.", file=sys.stderr, flush=True)
        time.sleep(interval_hours * 3600)


def review_once(directory, parsers, references):
    previous = history(directory)
    started = datetime.now(timezone.utc)
    with ThreadPoolExecutor(max_workers=len(SOURCES)) as executor:
        jobs = {name: executor.submit(observe, name, parsers, references, previous.get(name)) for name in SOURCES}
        results = {name: job.result() for name, job in jobs.items()}

    receipt = {
        "schema": SCHEMA,
        "observed_at_utc": started.isoformat(timespec="seconds"),
        "sources": results,
        "coverage": "Four pinned endpoints. Gazette homepage is a limited inventory of links.",
        "corpus_modified": False,
    }
    stamp = started.strftime("%Y%m%dT%H%M%S.%fZ")
    target = directory / f"review-{stamp}-{uuid4().hex}.json"
    pending = target.with_suffix(".tmp")
    with pending.open("xb") as stream:
        stream.write(json_bytes(receipt) + b"\n")
    pending.rename(target)
    for name, result in results.items():
        print(f"{name}: {result['status']}")
    print(target, flush=True)
    if any(result["status"] == "unverified" for result in results.values()):
        return 2
    return int(any(result["status"] in {"candidate_change", "inventory_changed"} for result in results.values()))


if __name__ == "__main__":
    sys.exit(main())
