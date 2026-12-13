import pytest
from copy import deepcopy
from research.v3.knowledge.reconcile import merge, group_by_evidence, verify_calendar


def sample():
    def base(article, kind, dates="NOT_COMPARABLE"):
        return dict(code="BLHS2015", article=article, alignment=kind,
                    dates=dates, priority=2, publishable=False)
    def row(article):
        return dict(code="BLHS2015", article=article, comparison="MATCH_NFC_WHITESPACE",
                    location="p.2", official_sha256="e"*64,
                    url="https://vbpl.vn/d.pdf", limitations=["unverified"])
    return [base("91", "OFFICIAL_BODY_ABSENT"), base("1", "NO_PIN"),
            base("12", "DIFF_CONTENT", "DIFFERENT_INHERITED_FIELDS")], {
                "sector-002": [row("1")], "time-matrix-002": [row("91"), row("12")]}


def test_non_destructive_reconciliation():
    prior, doc = sample()
    saved = deepcopy(prior)
    result = merge(prior, doc)
    assert prior == saved
    assert result["keys"] == 3 and result["new_locators"] == 1
    assert result["date_checks"] == 1 and result["historical_locators"] == 1
    assert result["publishable"] == 0
    assert len(group_by_evidence(result["records"])) == 2
    assert [x["alignment"] for x in result["records"] if x["article"] == "91"] == ["OFFICIAL_BODY_ABSENT"]
    assert all(x["publishable"] is False for x in result["records"])


def test_gaps_remain_pending():
    prior, doc = sample()
    doc["sector-002"][0].update(comparison="NO_PIN", location=None, official_sha256=None)
    r = merge(prior, doc)
    assert r["new_locators"] == 0 and r["unresolved_keys"] == ["BLHS2015:1"]


@pytest.mark.parametrize("case", ["dup", "extra", "wrong", "missing", "asserted", "url", "digest", "shift"])
def test_fail_closed(case):
    prior, doc = sample()
    row = doc["sector-002"][0]
    if case == "dup":
        doc["sector-002"].append(row)
    if case == "extra":
        prior.append(prior[0])
    if case == "wrong":
        row["article"] = 55
    if case == "missing":
        doc["time-matrix-002"].pop()
    if case == "asserted":
        row["publishable"] = True
    if case == "url":
        row["url"] = "https://vbpl.vn.fake.invalid"
    if case == "digest":
        row["official_sha256"] = "A"*64
    if case == "shift":
        doc["sector-002"][0],doc["time-matrix-002"][0] = doc["time-matrix-002"][0],row
    with pytest.raises(ValueError):
        merge(prior, doc)


def test_boundary_triplet():
    cells = [{"date": d, "check": "pending"} for d in ("2024-02-28","2024-02-29","2024-03-01")]
    assert verify_calendar({"leap":{"cases":cells}}) == 3
    cells.reverse()
    with pytest.raises(ValueError):
        verify_calendar({"leap":{"cases":cells}})

def test_binding_batches_independent():
    from research.v3.knowledge.reconcile import packets
    rows, doc = sample()
    queue = merge(rows,doc)
    pointers = [{"pointer_id":"test", "target":"BLHS2015:91", "gaps":["MISSING_EFFECTIVE_DATE"]}]
    pages = packets(queue, pointers, width=2)
    assert sum(len(p["items"]) for p in pages) == 4
    assert len({i["item_sha256"] for page in pages for i in page["items"]}) == 4
    assert all(len(p["items"]) <= 2 and len({i["task"] for i in p["items"]}) == 1 for p in pages)
    assert all(i["outcome"] is None for page in pages for i in page["items"])
    with pytest.raises(ValueError):
        packets(queue,pointers*2)


def test_table_and_labels():
    from research.v3.knowledge.reconcile import worklist
    prior, doc = sample()
    doc["sector-002"][0]["limitations"] = ["<script>"]
    q = merge(prior, doc)
    q["calendar"] = {}
    text = worklist(q)
    assert "<script>" not in text and "&lt;script&gt;" in text and "HISTORICAL_ONLY" in text



def test_decree_windows():
    from research.v3.knowledge.reconcile import decree_cases
    entry = dict(effective_from="2025-12-15", article_14_effective_from="2026-01-01",
                 replacement="144/2021/NĐ-CP", rules={"a":1,"b":2,"c":3}, pdf_sha256="f"*64)
    cases = decree_cases({"transition_282":entry})
    assert verify_calendar(cases) == 6
    assert cases["ND282_ART14"]["cases"][0]["date"] == "2025-12-31"
    entry["article_14_effective_from"] = entry["effective_from"]
    with pytest.raises(ValueError):
        decree_cases({"transition_282":entry})
