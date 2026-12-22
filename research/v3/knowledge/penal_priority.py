"""Build the pending, offline BLHS priority evidence for checkpoint 016."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from . import legal, official, penal_audit, recovery, subspans


EVIDENCE = "03-knowledge/evidence"
CONSOLIDATED = "official/135-vbhn-vpqh.pdf"
PINS = {
    "admission-015/audit.json": "4cbcf02f800db9a23124166588112f9aaf385eaeef5181847f5a3f39aea6fa25",
    "official/BLHS-audit.json": "d4ab790bb8150415318e3a8da8cb7bcae1533b311fe3cd19f7f3c9b38aa823c4",
    "official-recheck/official-evidence.json": subspans.PINS["official-recheck/official-evidence.json"],
    "penal-audit/audit.json": subspans.PINS["penal-audit/audit.json"],
    "subspans-003/audit.json": "e947b05f0ce9cfc46e278e40b30f8a560e6e36050123891dba6b86ebe01d80ff",
    "time-matrix-002/audit.json": "639e629015d6d46a10ef411f24ec6f70f5f86985b8fb74c8e1a1d66cb07e2567",
}
EXPECTED = {
    "BLHS2015:9": ("1", "2"),
    "BLHS2015:10:1": (),
    "BLHS2015:10:2": (),
    "BLHS2015:11:1": (),
    "BLHS2015:11:2": (),
    "BLHS2015:14": ("1", "2", "3"),
}
SOURCES = ("F-STATUTES", "P18")
SHA = re.compile("[0-9a-f]{64}")


def _load(root, rel, pin):
    path = recovery.checked_path(root, rel)
    raw = path.read_bytes()
    recovery.require(
        sha256(raw).hexdigest() == pin and b"\r" not in raw, "evidence file changed",
    )
    return json.loads(raw.decode("utf-8"), object_pairs_hook=recovery.unique,
                      parse_float=recovery.finite,
                      parse_constant=lambda _: recovery.require(False, "nonfinite JSON"))


def _units(body):
    try:
        spans = legal.parse_structure(body)
    except ValueError:
        spans = [legal._span(body, "article", None, None, 0, len(body))]
    clauses = [span for span in spans if span.kind == "clause"]
    if [span.clause for span in clauses] != [str(i) for i in range(1, len(clauses) + 1)]:
        clauses = []
    return {
        span.clause: {
            "start_cp": span.start, "end_cp": span.end,
            "raw_sha256": span.raw_sha256,
            "normalized_sha256": official.evidence_hash(official.nfc_spaces(body[span.start:span.end])),
        }
        for span in [spans[0], *clauses]
    }


def _compare_span(reference, candidate):
    if candidate is None:
        return "MISSING_CANDIDATE_SPAN"
    if reference is None:
        return "MISSING_OFFICIAL_SPAN"
    if reference["normalized_sha256"] == candidate["normalized_sha256"]:
        return "MATCH_NFC_WHITESPACE"
    return "DIFF_NORMALIZED_SHA256"


def _digest_witness(bodies, reference_sha):
    for source in SOURCES:
        body = bodies.get(source)
        if body and official.evidence_hash(official.nfc_spaces(body)) == reference_sha:
            return source, body
    return None, None


def _receipt_span(row, article, candidate):
    pdf, actual = row["source_locator"], article["location"]
    recovery.require(
        (pdf["pdf_page"], pdf["xml_text_element"], pdf["pages"][-1])
        == (actual["pdf_page"], actual["xml_text_element"], actual["last_body_pdf_page"])
        and pdf["flags"] == article["extraction_flags"]
        and pdf["markers"] == article["amendment_markers"],
        "prior span locator mismatch",
    )
    span = row["official"]
    recovery.require(
        span["article_sha256"] == article["official_normalized_body_sha256"],
        "prior span article digest mismatch",
    )
    expected_kind = "clause" if row["target"].count(":") == 2 else "article"
    first, last = span["blocks"]
    recovery.require(
        type(first) is int and type(last) is int and 1 <= first <= last
        and type(span["start_cp"]) is int and type(span["end_cp"]) is int
        and 0 <= span["start_cp"] < span["end_cp"]
        and SHA.fullmatch(span["sha256"]) and row["kind"] == expected_kind
        and row["citation_allowed"] is False and row["review"] == "PENDING_REVIEW",
        "invalid prior official span",
    )
    match, = row["comparisons"]
    recovery.require(
        match["source_id"] == "F-STATUTES" and candidate is not None
        and all(match[key] == candidate[key] for key in
                ("start_cp", "end_cp", "raw_sha256", "normalized_sha256"))
        and (match["comparison"] == "MATCH_NFC_WHITESPACE")
        == (match["normalized_sha256"] == span["sha256"]),
        "prior span candidate mismatch",
    )
    return {
        "blocks": span["blocks"], "start_cp": span["start_cp"], "end_cp": span["end_cp"],
        "normalized_sha256": span["sha256"], "basis": "PINNED_SUBSPAN_RECEIPT",
    }


def _edition_identity(meta):
    suffix, pin = official.PDFS[penal_audit.EDITION]
    recovery.require(
        meta["url"] == official.PDF_BASE + suffix and meta["sha256"] == pin
        and type(meta["bytes"]) is int and 0 < meta["bytes"] <= official.MAX_BYTES,
        "consolidated edition identity",
    )
    return {key: meta[key] for key in ("url", "sha256", "bytes")}


def _local_pdf(root, edition, article_metadata):
    path = root / CONSOLIDATED
    recovery.no_links(path)
    if not path.exists():
        return {}
    raw = recovery.checked_path(root, CONSOLIDATED).read_bytes()
    recovery.require(
        len(raw) == edition["bytes"] and raw.startswith(b"%PDF-")
        and sha256(raw).hexdigest() == edition["sha256"], "local official PDF identity",
    )
    command = ["pdftohtml", "-f", "1", "-l", "15", "-xml", "-stdout", "-i", "-noroundcoord", "-", "-"]
    proc = subprocess.run(command, input=raw, capture_output=True, check=False, timeout=30)
    recovery.require(proc.returncode == 0 and not proc.stderr, "local official PDF extraction failed")
    articles = penal_audit.parse_pdf_xml(proc.stdout)
    recovery.require("15" in articles, "unbounded official article")
    for number, pin in official.ARTICLE_9_12_REFERENCE.items():
        recovery.require(official.evidence_hash(articles[str(number)].body) == pin,
                         "official PDF anchor mismatch")
    for number, meta in article_metadata.items():
        article = articles[number]
        recovery.require(
            official.evidence_hash(article.body) == meta["official_normalized_body_sha256"]
            and article.locator | {"last_body_pdf_page": article.pages[-1]} == meta["location"]
            and article.markers == meta["amendment_markers"]
            and sorted(article.parse_flags) == meta["extraction_flags"],
            "local PDF article or locator mismatch",
        )
    return articles


def _witness_span(raw, span, source):
    left = official.nfc_spaces(raw[:span["start_cp"]])
    start = len(left) + bool(left)
    text = official.nfc_spaces(raw[span["start_cp"]:span["end_cp"]])
    whole = official.nfc_spaces(raw)
    recovery.require(whole[start:start + len(text)] == text, "witness normalization crossed a boundary")
    return {
        "start_cp": start, "end_cp": start + len(text), "basis": "MATCHED_ARTICLE_DIGEST",
        "normalized_sha256": span["normalized_sha256"], "witness_source": source,
    }


def _row_sources(number, bodies, meta, pdf, archived, qualified):
    units = {source: _units(raw) for source, raw in bodies.items()}
    seed = units["F-STATUTES"][None]
    official_sha = meta["official_normalized_body_sha256"]
    recovery.require(SHA.fullmatch(official_sha) and meta["body_comparison"]["sha256"]
                     == seed["normalized_sha256"], "seed article digest mismatch")
    witness, raw = _digest_witness(bodies, official_sha)
    result = []
    for target, clause in qualified:
        reference = archived.get(target)
        if reference is not None:
            reference = _receipt_span(reference, meta, units["F-STATUTES"].get(clause))
        exact = None
        if pdf is not None:
            span = subspans.official_span(pdf.lines, clause)
            exact = {key: span[key] for key in ("blocks", "start_cp", "end_cp")}
            exact |= {"normalized_sha256": span["sha256"], "basis": "PINNED_LOCAL_PDF"}
        elif witness and (span := units[witness].get(clause)):
            exact = _witness_span(raw, span, witness)
        if exact is not None:
            recovery.require(reference is None or all(reference[key] == exact[key] for key in
                             ("start_cp", "end_cp", "normalized_sha256")),
                             "independent official span mismatch")
            reference = exact
        if reference is None and clause is None:
            reference = {"normalized_sha256": official_sha, "basis": "PINNED_ARTICLE_RECEIPT"}

        comparisons = {}
        for source in SOURCES:
            candidate = units.get(source, {}).get(clause)
            status = _compare_span(reference, candidate)
            if source == "F-STATUTES" and target in archived:
                status = archived[target]["comparisons"][0]["comparison"]
            elif source == "F-STATUTES" and clause is None:
                status = meta["body_comparison"]["comparison"]
            comparisons[source] = {
                "status": status if source in units else "MISSING_CANDIDATE_ARTICLE",
                "span": candidate,
            }
        result.append({
            "target": target, "article": number, "clause": clause, "edition": penal_audit.EDITION,
            "official_article_sha256": official_sha, "official_locator": meta["location"],
            "official_span": reference, "amendment_markers": meta["amendment_markers"],
            "extraction_flags": meta["extraction_flags"], "comparisons": comparisons,
            "candidate_labels": {source: [k for k in index if k] for source, index in units.items()},
            "review": "PENDING_REVIEW", "citation_allowed": False,
        })
    return result


def _admission_spans(admission, row):
    links = [link for link in admission["links"] if link["target"] == row["target"]]
    for link in links:
        recovery.require(link["eligible"] is False, "priority link already eligible")
        for item in link["candidates"]:
            source, code, article = item["version"].split(":")
            span = row["comparisons"][source]["span"]
            recovery.require(code == "BLHS2015" and article == row["article"] and span
                             and span["raw_sha256"] == item["span"], "admission candidate span mismatch")
    return {
        "bindings": sorted({item["binding"] for link in links for item in link["candidates"]}),
        "issues": sorted({issue for link in links for issue in link["issues"]}),
    }


def _amendments(official_report, penal, temporal_report):
    observed = official_report["temporal_evidence"]
    juvenile = observed["juvenile_2026_transition"]
    special = temporal_report["boundaries"]["JUVENILE_EXCEPTIONS"]
    recovery.require(
        juvenile["specified_exception_from"] in {case["date"] for case in special["cases"]},
        "conflicting juvenile exception date",
    )
    return {
        "BLHS2015:9": {
            "direct_revision": "12/2017/QH14 Điều 1 khoản 2",
            "consolidated_locator": {"pdf_page": 5, "marker": 5},
            "implementation": penal["temporal_evidence"]["2017"]["implementation"],
            "effective_from": observed["BLHS2015_2017_revision"]["effective_from"],
            "exception_review": ["DATE_OF_ACT", "MORE_LENIENT_RULE", "ARTICLE_76_REFERENCE"],
        },
        "BLHS2015:10": {"direct_revision": "NO_MARKER_IN_PINNED_EDITION"},
        "BLHS2015:11": {"direct_revision": "NO_MARKER_IN_PINNED_EDITION"},
        "BLHS2015:14": {
            "consolidated_locator": {"pdf_page": 6, "marker": 7},
            "direct_revision": "MARKER_PRESENT_EXACT_AMENDMENT_SCOPE_UNCONFIRMED",
            "exception_review": ["AGE_AT_ACT", "REFERENCED_OFFENCE", "JUVENILE_TRANSITION",
                                 "SPECIFIED_2028_EXCEPTION_REQUIRES_SCOPE_CHECK"],
        },
        "transitions": {
            "86/2025/QH15": {
                "legal_basis": "Điều 3–4",
                "general_effective_from": observed["BLHS_2025_transition"]["general_effective_from"],
                "exception_review": ["DATE_OF_ACT", "MORE_LENIENT_RULE", "PROCEDURAL_STAGE",
                                     "ARTICLE_4_CLAUSE_4"],
                "affected_age_list_articles": observed["BLHS_2025_transition"]["affected_age_list_articles"],
            },
            "59/2024/QH15": {
                "legal_basis": "Điều 177–179",
                "general_effective_from": juvenile["general_effective_from"],
                "specified_exception_from": juvenile["specified_exception_from"],
                "specified_exception": {"legal_basis": special["basis"], "articles": ["139", "162:1", "162:2"]},
                "exception_review": ["AGE_AT_ACT", "PROCEDURAL_STAGE", "SPECIFIC_TRANSITION_SCOPE"],
            },
        },
    }


def _amendment_provenance(official_report):
    instruments = {}
    for number in ("12/2017/QH14", "41/2017/QH14", "86/2025/QH15", "59/2024/QH15"):
        suffix, pin = official.PDFS[number]
        source = official_report["official_pdf"][number]
        recovery.require(source["url"] == official.PDF_BASE + suffix and source["sha256"] == pin
                         and type(source["bytes"]) is int and 0 < source["bytes"] <= official.MAX_BYTES,
                         "amendment PDF receipt mismatch")
        instruments[number] = {key: source[key] for key in ("url", "sha256", "bytes")}
    html = official_report["official_html"]["government_law86_transcription"]
    recovery.require(html["url"] == official.LAW86_HTML and SHA.fullmatch(html["sha256"]),
                     "transitional transcription receipt mismatch")
    instruments["86/2025/QH15"]["transition_transcription"] = {
        key: html[key] for key in ("url", "sha256", "bytes")
    }
    return instruments


def assemble(home, workspace):
    """Return deterministic metadata only. All source access is local and read-only."""
    home, workspace = Path(home), Path(workspace)
    recovery.verify(workspace, home)
    root = home / EVIDENCE
    loaded = {rel: _load(root, rel, pin) for rel, pin in PINS.items()}
    admission = loaded["admission-015/audit.json"]
    order = [target for target in admission["review_order"] if target.startswith("BLHS2015:")]
    recovery.require(order == list(EXPECTED), "priority admission scope changed")
    penal = loaded["penal-audit/audit.json"]
    official_report = loaded["official-recheck/official-evidence.json"]
    archive = loaded["subspans-003/audit.json"]
    legacy = loaded["official/BLHS-audit.json"]
    edition = _edition_identity(penal["source"])
    for other in (official_report["official_pdf"][penal_audit.EDITION],
                  archive["sources"]["BLHS2015"], legacy["reference"]):
        recovery.require(_edition_identity(other) == edition, "conflicting edition receipts")
    materials = official.source_data(home)
    wanted = {item.split(":")[1] for item in order}
    metadata = {row["article"]: row for row in penal["rows"] if row["article"] in wanted}
    recovery.require(set(metadata) == wanted and all(
        row["official_edition"] == penal_audit.EDITION and row["code"] == "BLHS2015"
        and row["status"] == "PENDING_REVIEW" for row in metadata.values()
    ), "priority article receipts missing")
    anchor, = [row for row in official_report["rows"]
               if row["code"] == "BLHS2015" and row["article"] == "9"]
    article_9 = metadata["9"]
    recovery.require(
        article_9["official_normalized_body_sha256"] == anchor["official_normalized_sha256"]
        == official.ARTICLE_9_12_REFERENCE[9]
        and anchor["location"]["pdf_page"] == article_9["location"]["pdf_page"]
        and anchor["comparisons"]["F-STATUTES"] == article_9["body_comparison"]
        and legacy["article_9"]["issue"] == "INCOMPLETE"
        and legacy["article_9"]["sha256"] == official.evidence_hash(materials["F-STATUTES"]["BLHS2015", 9])
        and legacy["seed_sha256"] == penal["seed"]["byte_sha256"] == penal_audit.SOURCE_DIGEST,
        "Article 9 evidence conflict",
    )
    p18_article_9 = materials["P18"].get(("BLHS2015", 9))
    recovery.require(
        p18_article_9 is not None and anchor["comparisons"]["P18"] == {
            "comparison": "MATCH_NFC_WHITESPACE",
            "sha256": official.evidence_hash(official.nfc_spaces(p18_article_9)),
        } and anchor["comparisons"]["P18"]["sha256"] == anchor["official_normalized_sha256"],
        "Article 9 P18 digest conflict",
    )
    pdf = _local_pdf(root, edition, metadata)
    archived = {row["target"]: row for row in archive["rows"] if row["target"] in order}
    grouped = {}
    for target in order:
        _, number, *clause = target.split(":")
        entries = grouped.setdefault(number, [])
        entries.append((target, clause[0] if clause else None))
        entries.extend((f"{target}:{value}", value) for value in EXPECTED[target])

    by_target = {}
    for number, qualified in grouped.items():
        key = ("BLHS2015", int(number))
        bodies = {source: materials[source][key] for source in SOURCES if key in materials[source]}
        for row in _row_sources(number, bodies, metadata[number], pdf.get(number), archived, qualified):
            target = row["target"]
            row["admission"] = _admission_spans(admission, row)
            statuses = [value["status"] for value in row["comparisons"].values()]
            row["unresolved"] = sorted({status for status in statuses if status.startswith(("DIFF_", "MISSING_"))})
            by_target[target] = row
    ordered_rows = [by_target[key] for target in order
                    for key in (target, *(f"{target}:{value}" for value in EXPECTED[target]))]
    return {
        "owner": "03", "status": "PENDING_REVIEW", "human_verified": False,
        "train": False, "release_eligible": False, "admission_priority": order,
        "rows": ordered_rows,
        "source_provenance": {
            "receipt_sha256": {f"{EVIDENCE}/{rel}": pin for rel, pin in PINS.items()},
            "official_pdf": edition | {"edition": penal_audit.EDITION,
                                       "local_pdf_available": bool(pdf)},
            "amendment_instruments": _amendment_provenance(official_report),
            "candidate_provenance": {
                "F-STATUTES": {"file_sha256": penal_audit.SOURCE_DIGEST},
                "P18": {"file_sha256": "15a9a2c3674db69ff1c85fab6bfc3776356a4cdd3ac2611c5242487f368297ef"},
            },
        },
        "summary": {
            "counts_by_official_span_basis": dict(sorted(Counter(
                row["official_span"]["basis"] if row["official_span"] else "MISSING_OFFICIAL_SPAN"
                for row in ordered_rows).items())),
            "counts_by_f_statutes_status": dict(sorted(Counter(
                row["comparisons"]["F-STATUTES"]["status"] for row in ordered_rows).items())),
        },
        "amendments": _amendments(official_report, penal, loaded["time-matrix-002/audit.json"]),
        "limits": [
            "NFC and collapsed whitespace preserve punctuation and tone placement.",
            "Candidate spans use raw codepoint offsets. Official spans use half-open normalized codepoints.",
            "A locally available article with a matching digest can witness text content. Its line boundaries "
            "come from the candidate layout unless a pinned official subspan independently agrees.",
            "The pinned subspan receipts bind archived extraction metadata. They do not re-extract the PDF.",
            "Without an edition-backed span, a candidate label identifies only the proposed review extent.",
            "Source wording, temporal applicability and rights require independent review.",
        ],
    }
