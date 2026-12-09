"""Verify integrity, corpus grounding, and zero leakage of blind_eval_40.json."""

from __future__ import annotations

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import sys
import unicodedata

ROOT = Path(__file__).resolve().parent.parent
BLIND_PATH = ROOT / "contracts" / "blind_eval_40.json"
BLIND_SHA_PATH = ROOT / "contracts" / "blind_eval_40.sha256"
DB_PATH = ROOT / "runtime_data" / "vietlaw_v2.db"
HOLDOUT_PATH = ROOT / "contracts" / "holdout_v2.json"
DEV_RAG_PATH = ROOT / "eval" / "rag_dev_qhpl_vppl.json"
TRAIN_DIR = ROOT / "training" / "artifacts_v22"


def _norm_words(text: str) -> list[str]:
    return re.findall(r"\w+", unicodedata.normalize("NFC", text).casefold())


def _jaccard_5gram(a: str, b: str) -> float:
    wa, wb = _norm_words(a), _norm_words(b)
    ga = set(zip(wa, wa[1:], wa[2:], wa[3:], wa[4:])) if len(wa) >= 5 else set()
    gb = set(zip(wb, wb[1:], wb[2:], wb[3:], wb[4:])) if len(wb) >= 5 else set()
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / len(ga | gb)


def verify_blind_set() -> dict:
    raw = BLIND_PATH.read_bytes()
    payload = json.loads(raw.decode("utf-8"))
    items = payload["items"]
    assert len(items) == 40, f"Expected 40 items, got {len(items)}"
    modes = Counter(item["mode"] for item in items)
    assert len(modes) == 8 and all(c == 5 for c in modes.values()), f"Bad mode balance: {modes}"

    with sqlite3.connect(f"{DB_PATH.resolve().as_uri()}?mode=ro", uri=True) as con:
        active_ids = {
            r[0] for r in con.execute("SELECT id FROM articles WHERE is_active = 1").fetchall()
        } | {r[0] for r in con.execute("SELECT chunk_id FROM textbook_chunks").fetchall()}

    for item in items:
        if not item.get("expect_abstain"):
            for cid in item["expected_citations"]:
                assert cid in active_ids, f"{item['id']}: citation {cid} missing or inactive in DB"

    ref_questions: list[tuple[str, str]] = []
    for p in (HOLDOUT_PATH, DEV_RAG_PATH):
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            for row in data.get("items", []):
                ref_questions.append((f"{p.name}:{row.get('id')}", row.get("question", "")))
    if TRAIN_DIR.exists():
        for jf in sorted(TRAIN_DIR.glob("*_v2.jsonl")):
            for line in jf.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                msgs = row.get("messages") or []
                if isinstance(msgs, list) and msgs:
                    q = next((m["content"] for m in reversed(msgs) if m.get("role") == "user"), "")
                else:
                    q = str(row.get("prompt") or "")
                if q:
                    ref_questions.append((f"{jf.name}:{row.get('id')}", q))

    max_jacc = 0.0
    worst_pair = None
    for item in items:
        q = item["question"]
        nq = " ".join(_norm_words(q))
        for ref_id, rq in ref_questions:
            if nq == " ".join(_norm_words(rq)):
                raise AssertionError(f"Exact duplicate with {ref_id} for {item['id']}")
            j = _jaccard_5gram(q, rq)
            if j > max_jacc:
                max_jacc = j
                worst_pair = (item["id"], ref_id, round(j, 4))
            if j >= 0.35:
                raise AssertionError(f"Leakage Jaccard={j:.4f} between {item['id']} and {ref_id}")

    digest = sha256(raw).hexdigest()
    if "--freeze" in sys.argv:
        BLIND_SHA_PATH.write_text(f"{digest}  blind_eval_40.json\n", encoding="utf-8")
    elif BLIND_SHA_PATH.exists():
        expected = BLIND_SHA_PATH.read_text(encoding="utf-8").split()[0]
        assert digest == expected, f"Blind set hash mismatch: {digest} != {expected}"

    return {
        "count": len(items),
        "modes": dict(modes),
        "sha256": digest,
        "ref_corpus_checked": len(ref_questions),
        "max_5gram_jaccard": round(max_jacc, 4),
        "worst_pair": worst_pair,
    }


if __name__ == "__main__":
    print(json.dumps(verify_blind_set(), ensure_ascii=False, indent=2))
