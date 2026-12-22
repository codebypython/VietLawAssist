from html.parser import HTMLParser

import pytest

from research.v3.knowledge.audit_report import summary, render


class Resources(HTMLParser):
    def handle_starttag(self, tag, attrs):
        assert tag not in ("script", "iframe", "img")
        for attr, value in attrs:
            if attr in {"href", "src"}:
                assert ":" not in value and ".." not in value


def test_offline_report_uses_counts_without_sample_content():
    fixture = {"train": 20, "validation": 4, "development": 10, "test": 10}
    rows = [{"task": "A<more>", "split": split, "difficulty": "easy",
             "kind": "reservation" if split == "test" else "design",
             "issue": "HIDDEN-PROMPT-CHECK"} for split, n in fixture.items() for _ in range(n)]
    out = summary(rows)
    assert out["designs"] == 34 and out["reserved"] == 10
    assert out["difficulties"]["easy"] == 34
    assert "HIDDEN-PROMPT-CHECK" not in str(out)
    broken = rows + [dict(rows[0], split="test")]
    with pytest.raises(ValueError):
        summary(broken)


def test_inspect_local_metrics_without_publishing():
    from pathlib import Path

    root = Path.home() / ".codex/vietlaw-v3/03-knowledge"
    text = render(root)
    Resources().feed(text)
    assert "HIDDEN-PROMPT-CHECK" not in text
    assert "714" in text and "882" in text and "P0.3" in text and "K12" in text
    assert "review-001" in text and "chưa phát hành" in text.casefold()
    assert "C:/" not in text

def test_rv01_report_tracks_scope_and_current_backup():
    from pathlib import Path
    from research.v3.knowledge.audit_report import progress_002
    root = Path.home() / ".codex/vietlaw-v3/03-knowledge"
    body = progress_002(root)
    Resources().feed(body)
    assert "RV01.html" in body and "DPAPI" in body and "3-2-1" in body
    assert "85" in body and "161" in body and "0/32" in body
