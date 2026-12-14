"""Capture and replay metadata for BLHS 2015 Article 14 and its amendment note."""

from argparse import ArgumentParser
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from xml.etree import ElementTree

from . import official, penal_audit, penal_priority, recovery, subspans


OUTPUT = "evidence/sources-017/penal"
CAPTURE_PIN = "f45066699263b1a874744d925f02c7885202a1f06e53112149ce7a3e39480e85"
ART = ("BLHS2015", 14)
TARGET = "BLHS2015:14"
PRIOR = "authority-016/penal/audit.json"
PRIOR_PIN = "08169db0af15d37f8640a8fabc1a17b32f400d769d3012e8c2fdb5cd45dd4d5d"
RULE = re.compile(
    r"Điều này được sửa đổi, bổ sung theo quy định tại khoản (\d+) Điều (\d+) của Luật số "
    r"(\d+/\d{4}/QH\d+) sửa đổi, bổ sung một số điều của Bộ luật Hình sự số (\d+/\d{4}/QH\d+), "
    r"có hiệu lực kể từ ngày (\d+) tháng (\d+) năm (\d{4})\."
)
HEX = re.compile("[0-9a-f]{64}")
HEADING = {"pdf_page": 6, "xml_text_element": 32}
END_HEADING = {"pdf_page": 7, "xml_text_element": 4}
CLAUSE_RUNS = {"1": [35, 38], "2": [39, 41], "3": [42, 43]}
CLOSED = {"citation_allowed": False, "human_verified": False,
          "train": False, "release_eligible": False}


def parse_note(text):
    match = RULE.fullmatch(official.nfc_spaces(text))
    recovery.require(match is not None, "missing whole-article amendment note")
    clause, article, instrument, source, day, month, year = match.groups()
    stated = date(int(year), int(month), int(day)).isoformat()
    recovery.require((clause, article, instrument, source, stated) == (
        "4", "1", "12/2017/QH14", penal_audit.SOURCE_NUMBER, "2018-01-01"
    ), "Article 14 note identity")
    return dict(scope="ENTIRE_ARTICLE", instrument=instrument, source_instrument=source,
                amendment_article=int(article), amendment_clause=int(clause), stated_effective_from=stated)


def clause_difference(reference, candidate):
    """Report a word window and digests without persisting the body."""
    comparison = official.compare(reference, candidate)
    result = {"status": comparison["comparison"]}
    if candidate is None:
        result["status"] = "MISSING_CANDIDATE_ARTICLE"
        return result
    official_words = official.nfc_spaces(reference).split()
    candidate_words = official.nfc_spaces(candidate).split()
    result["numeric_tokens_equal"] = (
        re.findall(r"\d+", reference) == re.findall(r"\d+", candidate)
    )
    if official_words == candidate_words:
        return result

    prefix = 0
    for official_word, candidate_word in zip(official_words, candidate_words):
        if official_word != candidate_word:
            break
        prefix += 1
    suffix = 0
    tail = min(len(official_words), len(candidate_words)) - prefix
    for offset in range(1, tail + 1):
        if official_words[-offset] != candidate_words[-offset]:
            break
        suffix += 1
    official_slice = official_words[prefix: len(official_words) - suffix]
    candidate_slice = candidate_words[prefix: len(candidate_words) - suffix]
    result["changed_words"] = {
        "start_index": prefix,
        "official_count": len(official_slice),
        "candidate_count": len(candidate_slice),
        "official_sha256": official.evidence_hash(" ".join(official_slice)),
        "candidate_sha256": official.evidence_hash(" ".join(candidate_slice)),
    }
    return result


def _poppler(program, args, pdf):
    result = subprocess.run([program, *args], input=pdf, capture_output=True, check=False, timeout=35)
    recovery.require(result.returncode == 0 and not result.stderr and bool(result.stdout),
                     "Poppler extraction failed")
    return result.stdout


def _strings(page):
    return [official.nfc_spaces("".join(run.itertext())) for run in page]


def _date_and_bounds(xml, layout, article):
    root = ElementTree.fromstring(xml)
    recovery.require([page.attrib["number"] for page in root.findall("page")] == ["5", "6", "7"],
                     "PDF capture bounds")
    page = root.findall("page")[1].findall("text")
    fonts = {font.attrib["id"]: int(font.attrib["size"]) for font in root.iter("fontspec")}
    text = _strings(page)
    recovery.require(len(text) == 52 and text[31] == article.title and text[32] == "7"
                     and not text[33] and not text[43] and text[44] == "6" and text[48] == "7"
                     and fonts[page[32].attrib["font"]] == 14 and fonts[page[48].attrib["font"]] == 12,
                     "heading marker and footnote differ")
    recovery.require(text[34:43] == article.lines and
                     all(fonts[page[ix].attrib["font"]] >= 20 for ix in range(34, 43)) and
                     all(fonts[page[ix].attrib["font"]] == 18 for ix in range(49, 52)),
                     "body or footnote run boundary")
    note = " ".join(text[49:52])
    layout_lines = [official.nfc_spaces(row) for row in layout.decode("utf-8").splitlines()]
    headings = [i for i, row in enumerate(layout_lines) if row == article.title + "7"]
    labels = [i for i, row in enumerate(layout_lines) if row == "7"]
    recovery.require(len(headings) == len(labels) == 1 and headings[0] < labels[0],
                     "cannot find heading and endnote in second extraction")
    layout_body = layout_lines[headings[0]+1:labels[0]]
    separator = layout_body.index("6")
    recovery.require(official.nfc_spaces(" ".join(layout_body[:separator])) == article.body
                     and official.nfc_spaces(" ".join(layout_lines[labels[0]+1:])) == note,
                     "second extraction text disagrees")
    return parse_note(note) | {"marker": 7, "pdf_page": 6, "heading_marker_xml_element": 33,
                               "label_xml_element": 49, "text_xml_elements": [50, 52],
                               "normalized_sha256": official.evidence_hash(note)}


def _candidate_spans(candidates):
    return {name: penal_priority._units(raw) for name, raw in candidates.items()}


def inputs(home, *, read_capture=True):
    """Open immutable candidate inputs and pinned prior receipts, with no network access."""
    home = Path(home)
    e = home / "evidence"
    previous = {
        "priority": penal_priority._load(e, PRIOR, PRIOR_PIN),
        "official": penal_priority._load(e, "penal-audit/audit.json", subspans.PINS["penal-audit/audit.json"]),
    }
    original = official.source_data(home.parent)
    candidates = {name: original[name][ART] for name in penal_priority.SOURCES if ART in original[name]}
    recovery.require(set(candidates) == {"F-STATUTES"}, "unexpected Article 14 candidate inventory")
    pin = penal_priority._load(e, OUTPUT.removeprefix("evidence/") + "/capture.json", CAPTURE_PIN) \
        if read_capture else None
    return pin, previous, candidates


def _prior_rows(previous):
    parent, = [row for row in previous["official"]["rows"] if row["article"] == str(ART[1])]
    rows = {row["target"]: row for row in previous["priority"]["rows"] if row["article"] == str(ART[1])}
    recovery.require(set(rows) == {TARGET, *(f"{TARGET}:{n}" for n in CLAUSE_RUNS)}
                     and parent["status"] == "PENDING_REVIEW" and parent["official_edition"] == penal_audit.EDITION
                     and parent["amendment_markers"] == [{"page": 6, "marker": 7}]
                     and not parent["extraction_flags"], "missing or inconsistent Article 14 prior receipt")
    return parent, rows


def extract(pdf, previous, candidates):
    """Check the pinned bytes, then collect literal clause and note witness metadata in RAM."""
    parent, _ = _prior_rows(previous)
    edition = penal_priority._edition_identity(previous["official"]["source"])
    recovery.require(len(pdf) == edition["bytes"] and sha256(pdf).hexdigest() == edition["sha256"]
                     and pdf.startswith(b"%PDF-"), "official PDF does not match the locked edition")
    xml = _poppler("pdftohtml", ["-f", "5", "-l", "7", "-xml", "-stdout", "-i",
                               "-noroundcoord", "-", "-"], pdf)
    layout = _poppler("pdftotext", ["-f", "6", "-l", "6", "-layout", "-", "-"], pdf)
    articles = penal_audit.parse_pdf_xml(xml)
    article = articles["14"]
    for number, anchor in official.ARTICLE_9_12_REFERENCE.items():
        recovery.require(official.evidence_hash(articles[str(number)].body) == anchor, "PDF extraction anchor")
    recovery.require(articles["15"].locator == END_HEADING and article.pages == [6]
                     and article.locator == HEADING and article.markers == parent["amendment_markers"]
                     and not article.parse_flags and official.evidence_hash(article.title)
                     == parent["official_normalized_title_sha256"] and official.evidence_hash(article.body)
                     == parent["official_normalized_body_sha256"], "official article drift")
    note = _date_and_bounds(xml, layout, article)
    clauses, comparisons = [], []
    units = _candidate_spans(candidates)
    for clause, runs in CLAUSE_RUNS.items():
        span = subspans.official_span(article.lines, clause)
        recovery.require(span["blocks"] == [i-34 for i in runs], "physical lines disagree")
        clauses.append({"clause": clause, **span, "pdf_xml_text_elements": runs})
        body = article.body[span["start_cp"]:span["end_cp"]]
        compared = {}
        for name in penal_priority.SOURCES:
            unit = units[name][clause] if name in units else None
            raw = candidates[name][unit["start_cp"]:unit["end_cp"]] if unit is not None else None
            compared[name] = clause_difference(body, raw) | {"candidate": unit}
        comparisons.append(compared)
    return {
        "official_pdf": edition | {"edition": penal_audit.EDITION, "pages_examined": [5, 7]},
        "xml_sha256": sha256(xml).hexdigest(),
        "page_6_layout_sha256": sha256(layout).hexdigest(),
        "locator": {"heading": HEADING, "next_heading": END_HEADING, "body_pdf_page": 6},
        "article": {"normalized_body_sha256": official.evidence_hash(article.body),
                    "normalized_title_sha256": official.evidence_hash(article.title),
                    "normalized_body_codepoints": len(article.body)},
        "clauses": clauses, "note": note, "comparisons": comparisons,
    }


def reconcile(capture, previous, candidates):
    """Validate captured extents against the receipts and immutable candidate corpus."""
    parent, priors = _prior_rows(previous)
    edition = penal_priority._edition_identity(previous["official"]["source"])
    article = capture["article"]
    recovery.require(capture["official_pdf"] == edition | {"edition": penal_audit.EDITION, "pages_examined": [5, 7]}
                     and capture["locator"] == {"heading": HEADING, "next_heading": END_HEADING, "body_pdf_page": 6}
                     and article["normalized_body_sha256"] == parent["official_normalized_body_sha256"]
                     and article["normalized_title_sha256"] == parent["official_normalized_title_sha256"]
                     and all(HEX.fullmatch(capture[key]) for key in ("xml_sha256", "page_6_layout_sha256")),
                     "capture parent binding")
    note = capture["note"]
    recovery.require(note == {"scope": "ENTIRE_ARTICLE", "instrument": "12/2017/QH14",
                              "source_instrument": penal_audit.SOURCE_NUMBER, "amendment_article": 1,
                              "amendment_clause": 4, "stated_effective_from": "2018-01-01",
                              "marker": 7, "pdf_page": 6, "heading_marker_xml_element": 33,
                              "label_xml_element": 49, "text_xml_elements": [50, 52],
                              "normalized_sha256": note["normalized_sha256"]}
                     and HEX.fullmatch(note["normalized_sha256"]), "footnote scope or coordinates drift")
    old = _candidate_spans(candidates)
    full = priors[TARGET]
    recovery.require(full["comparisons"]["F-STATUTES"]["span"] == old["F-STATUTES"][None]
                     and full["comparisons"]["P18"]["span"] is None
                     and full["official_span"]["start_cp"] == 0
                     and full["official_span"]["end_cp"] == article["normalized_body_codepoints"],
                     "whole article extent")
    rows = []
    cursor = 0
    for (clause, expected_runs), span, comparisons in zip(
        CLAUSE_RUNS.items(), capture["clauses"], capture["comparisons"], strict=True
    ):
        target = f"{TARGET}:{clause}"
        recovery.require(span["clause"] == clause and span["start_cp"] == cursor
                         and type(span["end_cp"]) is int and cursor < span["end_cp"]
                         and span["article_sha256"] == article["normalized_body_sha256"]
                         and HEX.fullmatch(span["sha256"]) and span["pdf_xml_text_elements"] == expected_runs
                         and span["blocks"] == [i-34 for i in expected_runs]
                         and priors[target]["official_span"] is None, "clause extent detached")
        cursor = span["end_cp"] + 1
        seed = comparisons["F-STATUTES"]
        candidate = old["F-STATUTES"][clause]
        recovery.require(set(comparisons) == set(penal_priority.SOURCES)
                         and comparisons["P18"] == {"status": "MISSING_CANDIDATE_ARTICLE", "candidate": None}
                         and priors[target]["comparisons"]["F-STATUTES"]["span"] == candidate == seed["candidate"]
                         and seed["numeric_tokens_equal"] is True, "candidate span changed")
        if clause == "1":
            delta = seed["changed_words"]
            recovery.require(seed["status"] == "DIFF_CONTENT" and delta["candidate_count"] == 2
                             and delta["official_count"] == 3
                             and candidate["normalized_sha256"] != span["sha256"], "clause 1 delta")
            raw = candidates["F-STATUTES"][candidate["start_cp"]:candidate["end_cp"]]
            start = delta["start_index"]
            words = official.nfc_spaces(raw).split()
            recovery.require(type(start) is int and 0 <= start <= len(words)-2
                             and official.evidence_hash(" ".join(words[start:start+2])) == delta["candidate_sha256"]
                             and HEX.fullmatch(delta["official_sha256"]), "clause 1 delta window")
            reason = "WORDING_DIFF_IN_CLAUSE_1_EXCEPTION"
        else:
            recovery.require(seed["status"] == "MATCH_NFC_WHITESPACE" and "changed_words" not in seed
                             and span["sha256"] == candidate["normalized_sha256"], "missing or false match")
            reason = "MATCH_AFTER_NORMALIZATION"
        rows.append({"target": target, "official": span, "comparisons": comparisons,
                     "finding": reason, "status": "PENDING_REVIEW", **CLOSED})
    recovery.require(cursor == article["normalized_body_codepoints"] + 1, "incomplete clause coverage")
    return {
        "scope": TARGET, "owner": "03", "status": "PENDING_REVIEW", **CLOSED,
        "official_pdf": capture["official_pdf"], "locator": capture["locator"], "article": article,
        "extractor_evidence": {key: capture[key] for key in ("xml_sha256", "page_6_layout_sha256")},
        "note": note, "rows": rows,
        "pins": {"capture_sha256": CAPTURE_PIN, "prior_priority_sha256": PRIOR_PIN,
                 "prior_official_sha256": subspans.PINS["penal-audit/audit.json"]},
        "coordinate_system": "half-open NFC collapsed body codepoints, inclusive one-based PDF XML element indexes",
        "limits": ["Footnote proves its stated amendment scope and date. Case-specific applicability needs review.",
                   "The amended edition identifies exact clauses. Source-use rights and independent review remain pending.",
                   "Offline replay validates pinned metadata and candidate spans. Fresh extraction uses the fixed public PDF."],
    }


def verify(home, workspace):
    """Replay one pinned metadata capture against the locked sources without using a network."""
    home, workspace = Path(home), Path(workspace)
    recovery.verify(workspace, home.parent)
    capture, previous, candidates = inputs(home)
    return reconcile(capture, previous, candidates)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="compare a fresh in-memory PDF extraction")
    args = parser.parse_args()
    home = Path.home() / ".codex/vietlaw-v3/03-knowledge"
    workspace = Path.cwd()
    result = verify(home, workspace)
    if args.fetch:
        capture, previous, candidates = inputs(home)
        url = result["official_pdf"]["url"]
        recovery.require(extract(official.fetch(url), previous, candidates) == capture,
                         "fresh capture differs from pinned metadata")
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
