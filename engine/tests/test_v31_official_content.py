import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from research.v3.unified import official_content as subject


HEADER = (
    '<a href="/cong-bao/cong-bao-so-642-ngay-15-12-2026-47672.htm">'
    'Công báo số 642 <span>ngày 15/12/2026</span></a>'
)
DOC_URL = "/van-ban/thong-tu-so-68-2026-tt-bnnmt-472060.htm"
DOC = f'<a href="{DOC_URL}">Thông tư số 68/2026/TT-BNNMT</a>'
GAZETTE_PAGE = (HEADER + DOC).encode("utf-8")
PDF = b"%PDF-1.7\nfixed bytes\n%%EOF"


def article(text, heading="Điều 1. Quy định"):
    return SimpleNamespace(text=text, heading=SimpleNamespace(text=heading))


def inspect(name, data, references=None, parsers=None, previous=None):
    return subject.observe(name, parsers or {}, references or {}, previous, fetch_bytes=lambda _: data)


class GazetteTests(unittest.TestCase):
    def test_filters_lookalikes_and_preserves_official_issue_date(self):
        page = (
            HEADER + DOC
            + '<a title="Bản mô tả" href="https://example.org/van-ban/example-44444.htm">Fake publication title</a>'
            + '<a href="https://congbao.chinhphu.vn@evil.example/van-ban/fake-12345.htm">Fake publication title</a>'
            + '<a href="/van-ban/cong-bo-222222.htm?fake=1">Fake publication title</a>'
            + f'<a title="Thông tư số 68/2026/TT-BNNMT có tiêu đề đầy đủ" href="{DOC_URL}">Thông tư</a>'
        )
        result = subject.collect_gazette(page.encode("utf-8"))
        self.assertEqual([d["date"] for d in result["issues"].values()], ["2026-12-15"])
        self.assertEqual(list(result["documents"]), [subject.GAZETTE + DOC_URL])
        self.assertTrue(result["documents"][subject.GAZETTE + DOC_URL]["title"].endswith("tiêu đề đầy đủ"))

    def test_reports_unrecognized_or_truncated_listing_unverified(self):
        for data in (HEADER.encode("utf-8"), DOC.encode("utf-8"), b"\xff", b"error page"):
            with self.subTest(raw=data):
                self.assertEqual(inspect("gazette_index", data)["status"], "unverified")

    def test_baseline_comparison_ignores_navigation(self):
        baseline = subject.collect_gazette(GAZETTE_PAGE)
        previous = {"inventory": baseline, "receipt": "review-1.json"}
        result = inspect("gazette_index", b"<title>UI change</title>" + GAZETTE_PAGE, previous=previous)
        self.assertEqual(result["status"], "inventory_unchanged")
        self.assertEqual(result["previous_receipt"], "review-1.json")

    def test_detects_appeared_missing_and_changed_links(self):
        baseline = subject.collect_gazette(GAZETTE_PAGE)
        baseline["documents"][subject.GAZETTE + DOC_URL]["title"] += " (old title)"
        missing_url = subject.GAZETTE + "/van-ban/nghi-dinh-cu-987654.htm"
        baseline["documents"][missing_url] = {"title": "Nghị định số đã trôi khỏi trang chủ"}
        new_url = "/van-ban/nghi-dinh-moi-456789.htm"
        new_doc = f'<a href="{new_url}">Nghị định số 850/2026/NĐ-CP</a>'
        previous = {"inventory": baseline, "receipt": "review-0.json"}
        changes = inspect("gazette_index", GAZETTE_PAGE + new_doc.encode("utf-8"), previous=previous)
        self.assertEqual(changes["status"], "inventory_changed")
        delta = changes["changes_since_previous"]["documents"]
        self.assertEqual(delta["appeared"], [subject.GAZETTE + new_url])
        self.assertEqual(delta["no_longer_visible"], [missing_url])
        self.assertEqual(delta["metadata_changed"], [subject.GAZETTE + DOC_URL])


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.paper = {1: article("Giữ nguyên dấu."), 2: article("Nội dung Điều 2.")}
        self.state = subject.article_state(self.paper)
        self.refs = {
            "civil_code": {"raw_sha256": "0"*64, **self.state},
            "labor_amendment_52": {"raw_sha256": "1"*64, **self.state},
            "penal_code": {"raw_sha256": sha256(PDF).hexdigest()},
        }

    def test_ignore_html_wrapper(self):
        result = inspect("civil_code", b"changed wrapper", self.refs, {"civil_code": lambda _: self.paper})
        self.assertEqual(result["status"], "matches_pinned")
        self.assertIs(result["raw_bytes_match_pinned"], False)
        self.assertEqual(result["changed_article_bodies_from_pinned"], [])

    def test_compare_article_digests_after_minor_wording_change(self):
        changed = {**self.paper, 2: article("Nội dung Điều 2!")}
        result = inspect("civil_code", b"changed article", self.refs, {"civil_code": lambda _: changed})
        self.assertEqual(result["status"], "candidate_change")
        self.assertEqual(result["changed_article_bodies_from_pinned"], ["2"])

    def test_compare_heading_digest_and_prior_text(self):
        changed = {**self.paper, 1: article("Giữ nguyên dấu.", heading="Điều 1. Tiêu đề mới")}
        previous = {"receipt": "review-2.json", "content_sha256": self.state["normalized_sha256"],
                    "headings_sha256": self.state["headings_sha256"]}
        result = inspect("labor_amendment_52", b"changed heading", self.refs,
                         {"labor_amendment_52": lambda _: changed}, previous)
        self.assertEqual(result["status"], "candidate_change")
        self.assertTrue(result["heading_changed_since_previous"])
        self.assertFalse(result["publication_changed_since_previous"])

    def test_compare_pinned_pdf_as_bytes(self):
        previous = {"receipt": "review-1.json", "content_sha256": sha256(PDF).hexdigest()}
        self.assertEqual(inspect("penal_code", PDF, self.refs, previous=previous)["status"], "matches_pinned")
        result = inspect("penal_code", PDF.replace(b"fixed", b"other"), self.refs, previous=previous)
        self.assertEqual(result["status"], "candidate_change")
        self.assertTrue(result["publication_changed_since_previous"])
        self.assertEqual(inspect("penal_code", b"%PDF-1.7 only a header", self.refs)["status"], "unverified")

    def test_does_not_treat_network_or_extractor_errors_as_matching(self):
        def fail(_):
            raise TimeoutError("network socket timed out")

        source = subject.observe("civil_code", {}, {}, fetch_bytes=fail)
        self.assertEqual(source["status"], "unverified")
        self.assertIn("TimeoutError", source["error"])

        def parse_failure(_):
            raise ValueError("incomplete article inventory")
        result = inspect("civil_code", b"bad markup", self.refs, {"civil_code": parse_failure})
        self.assertEqual(result["status"], "unverified")


class HistoryAndTransportTests(unittest.TestCase):
    def test_last_valid_value_for_each_source_survives_failed_run(self):
        def write(root, revision, status):
            (root / f"review-{revision}.json").write_text(json.dumps({
                "schema": 1, "sources": {"penal_code": {
                    "status": status, "url": subject.PENAL,
                    "raw_sha256": "d" * 64 if status == "matches_pinned" else None,
                }},
            }), encoding="utf-8")

        with TemporaryDirectory() as folder:
            root = Path(folder)
            write(root, 1, "matches_pinned")
            write(root, 2, "unverified")
            (root / "review-3.tmp").write_text("pending")
            self.assertEqual(subject.history(root)["penal_code"], {
                "receipt": "review-1.json", "content_sha256": "d"*64,
            })

    def test_unlisted_url_and_redirects_rejected_before_payload(self):
        with patch.object(subject, "build_opener") as opener:
            with self.assertRaisesRegex(ValueError, "unregistered"):
                subject.fetch(subject.PENAL + "?private=1")
            opener.assert_not_called()
        with self.assertRaisesRegex(ValueError, "redirect rejected"):
            subject.NoRedirect().redirect_request(None, None, 301, "", {}, subject.CIVIL)


class PeriodicReviewTests(unittest.TestCase):
    def test_default_is_single_review(self):
        with patch.object(subject, "review_once", return_value=1) as run:
            self.assertEqual(subject.review(None, None, None), 1)
            run.assert_called_once_with(None, None, None)

    def test_periodic_review_survives_a_network_failure_and_records_changes(self):
        with patch.object(subject, "review_once", side_effect=[2, 1]) as run:
            with patch.object(subject.time, "sleep", side_effect=[None, KeyboardInterrupt()]) as wait:
                with self.assertRaises(KeyboardInterrupt):
                    subject.review(None, None, None, 24)
                self.assertEqual(run.call_count, 2)
                self.assertEqual([call.args for call in wait.call_args_list], [(86400,), (86400,)])

    def test_no_receipts_in_the_source_checkout(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            subject.report_directory(subject.ROOT / "runs")


if __name__ == "__main__":
    unittest.main()
