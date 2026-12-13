"""The anonymous landing page must work without scripts, application assets or credentials."""

import re
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2] / "VietLawAssist_Cloud_V2/frontend"


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.ids = set()
        self.tags = []
        self.body = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        data = dict(attrs)
        assert not any(name.startswith("on") or name == "src" for name in data)
        if "id" in data:
            assert data["id"] not in self.ids
            self.ids.add(data["id"])
        if "href" in data:
            self.links.append(data["href"])

    def handle_data(self, data):
        self.body.append(data)


def test_public_homepage_is_self_contained_and_accessible():
    html = (ROOT / "public/homepage.html").read_text(encoding="utf-8")
    assert len(html.encode()) < 32000
    assert not re.search(r"@import|url\(\s*[^#]|\ufffd", html, re.I)
    assert 'lang="vi"' in html and "prefers-color-scheme: dark" in html
    page = Page()
    page.feed(html)
    assert page.tags.count("h1") == page.tags.count("main") == 1
    assert not set(page.tags).intersection(
        {"script", "iframe", "input", "object", "form"}
    )
    assert {"/login", "/register"} <= set(page.links)
    for url in page.links:
        assert url in {"/login", "/register", "/"} or (
            url.startswith("#") and url[1:] in page.ids
        )
    assert page.tags.count("summary") == page.tags.count("details") == 8
    content = " ".join(page.body)
    for term in (
        "VietLaw",
        "Pháp luật đại cương",
        "Đăng ký",
        "Đăng nhập",
        "Điều",
        "thừa kế",
    ):
        assert term in content
