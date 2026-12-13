"""Measure concurrent authenticated lookups and rollback. No model or live accounts."""

import argparse
import gc
import hashlib
import json
import secrets
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

from portal_book import EXPECTED
from portal_e2e import (
    Backing,
    FRONT,
    client,
    expect,
    launch,
    local_server,
    prepare,
    sync_playwright,
)

RUNNER_SHA = "ae9cb3a454aaf8ecaf8ab5c194cc77e1f7ec08fc220f74f5a21d0325276f0e43"
RUN = """
({when,q,enabled})=>{
 window.lookup=null;
 setTimeout(async()=>{
  const start=performance.now();
  const at=Date.now();
  try{
   const url=new URL('/api/v1/curriculum/search',location.origin);
   url.searchParams.set('q',q);
   url.searchParams.set('top_k','5');
   if(enabled)url.searchParams.set('source','textbook_2023');
   const r=await fetch(url,{cache:'no-store',signal:AbortSignal.timeout(20000)});
   const {results:rows}=await r.json();
   window.lookup={at,ms:Math.round(performance.now()-start),status:r.status,
    n:rows.length,private:rows.some(x=>x.source_id==='textbook_2023' && (x.content || !x.spans?.length || x.page_verified!==false))};
  }catch{ window.lookup={at,ms:Math.round(performance.now()-start),status:0}; }
 },Math.max(0,when-Date.now()));
}
"""


def exercise(browser, root, book, questions):
    store = Backing()
    accounts = [
        ("Reader" + str(i).zfill(2), secrets.token_urlsafe(24)) for i in range(10)
    ]
    staff = ("TestOwner", secrets.token_urlsafe(24))
    for phase in ("off", "on", "rollback"):
        enabled = phase == "on"
        with local_server(
            root,
            store,
            staff,
            student_web=True,
            loop="asyncio:SelectorEventLoop",
            textbook298=book if enabled else None,
        ) as site:
            pages = []
            for i, acct in enumerate(accounts):
                p = client(
                    browser, site, acct, register=phase == "off", mobile=i % 2 == 1
                )
                expect(p.locator(".overview h1")).to_contain_text(acct[0])
                if phase == "off" and i == 0:
                    p.get_by_role("button", name="Giải đề mới").click()
                    p.locator(".composer textarea").fill(
                        "VietLaw đang sử dụng mô hình nào?"
                    )
                    p.locator(".send").click()
                    p.wait_for_url("**/solve?review=*")
                    expect(p.locator(".answer-body .legal")).to_be_visible()
                    previous = p.locator(".answer-body .legal").inner_text()
                elif phase != "off" and i == 0:
                    p.locator(".recent button").first.click()
                    expect(p.locator(".answer-body .legal")).to_be_visible()
                    assert p.locator(".answer-body .legal").inner_text() == previous
                else:
                    expect(p.locator(".recent button")).to_have_count(0)
                pages.append(p)
            cat = pages[0].request.get(site + "/api/v1/curriculum/chapters").json()
            assert bool(cat.get("textbook298")) == enabled
            if not enabled:
                assert (
                    pages[0]
                    .request.get(
                        site + "/api/v1/curriculum/chapters?source=textbook_2023"
                    )
                    .status
                    == 404
                )
            for repeat in range(1 if phase == "rollback" else 3):
                when = int(time.time() * 1000) + 1500
                for p, q in zip(pages, questions):
                    p.evaluate(RUN, dict(when=when, q=q, enabled=enabled))
                rows = []
                for p in pages:
                    p.wait_for_function("window.lookup!==null", timeout=25000)
                    rows.append(p.evaluate("window.lookup"))
                assert all(r["status"] == 200 and not r["private"] for r in rows), [
                    r["status"] for r in rows
                ]
                starts = [r["at"] for r in rows]
                latencies = [r["ms"] for r in rows]
                print(
                    json.dumps(
                        dict(
                            phase=phase,
                            run=repeat,
                            spread=max(starts) - min(starts),
                            total=len(rows),
                            with_hits=sum(r["n"] > 0 for r in rows),
                            median=statistics.median(latencies),
                            ms=latencies,
                        )
                    ),
                    flush=True,
                )
                assert max(starts) - min(starts) <= 1000
            for p in pages:
                p.context.close()
    print(
        "PASS ten accounts, preserved private answer and restored legacy API",
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("engine-root", "corpus", "book", "questions"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    engine = args.engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    from VietLawAssist_Cloud_V2.backend.textbook298 import Textbook298

    assert hashlib.sha256(args.questions.read_bytes()).hexdigest() == RUNNER_SHA
    assert hashlib.sha256(args.book.read_bytes()).hexdigest() == EXPECTED
    book = Textbook298.open(args.book, enabled=True)
    rows = [
        json.loads(line)
        for line in args.questions.read_text(encoding="utf-8-sig").splitlines()
    ]
    questions = [row["query"] for row in rows if row["mode"] == "GENERAL_THEORY"][:10]
    assert len(questions) == 10
    with (
        tempfile.TemporaryDirectory(dir=FRONT / "tests") as folder,
        sync_playwright() as driver,
    ):
        root = Path(folder)
        prepare(root, engine)
        shutil.copyfile(args.corpus, root / "civil.db")
        b = launch(driver)
        try:
            exercise(b, root, book, questions)
        finally:
            b.close()
            gc.collect()
    assert hashlib.sha256(args.book.read_bytes()).hexdigest() == EXPECTED
