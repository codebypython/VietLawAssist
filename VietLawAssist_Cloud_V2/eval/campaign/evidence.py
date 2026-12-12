"""Bindings and joint DUT grading shared by the offline verifier and report."""
from hashlib import sha256
import re


def digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def lock_questions(rows):
    """Accept only question text and a distinct opaque ID. Keep exact UTF-8."""
    if not isinstance(rows, list) or not rows:
        raise ValueError("Empty or invalid question set")
    ids, hashes, slots = set(), set(), []
    for row in rows:
        if not isinstance(row, dict) or row.keys() != {"id", "question"}:
            raise ValueError("Unexpected question fields")
        key, question = row["id"], row["question"]
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key) or key in ids:
            raise ValueError("Invalid or duplicate ID")
        if not isinstance(question, str) or not question.strip() or len(question) > 18000:
            raise ValueError("Invalid question")
        fingerprint = digest(question)
        if fingerprint in hashes:
            raise ValueError("Duplicate text")
        slots.append({"id": key, "input_sha256": fingerprint})
        ids.add(key)
        hashes.add(fingerprint)
    return slots


def verify_answer(row, slot, run_id, stored):
    """The caller must read the exact assistant turn from the server-side SQLite file."""
    text = row.get("answer")
    source = row.get("answer_source")
    receipt = row.get("readback") or {}
    if not isinstance(text, str) or not text.strip() or stored != text:
        return False
    if not all(row.get(k) is True for k in ("done", "transport_ok", "attempted")):
        return False
    if not all(row.get(k) is False for k in ("missing", "timeout")) or row.get("error_codes"):
        return False
    if not source or source == "unavailable" or run_id != row.get("run_id"):
        return False
    if any(row.get(k) != slot[k] for k in ("id", "input_sha256")):
        return False
    if not (receipt.get("session_id") and receipt.get("status") == "match"
            and receipt["session_id"] == (row.get("provenance") or {}).get("session_id")
            and receipt.get("stored_sha256") == row.get("final_sha256") == digest(text)):
        return False
    if source in {"llm", "llm_repaired"}:
        return (row.get("successful_model_posts") or 0) > 0
    return source != "symbolic" or bool(row.get("symbolic_anchor"))


def metrics(groups, a, b, verified):
    """Compute intersection counts. Unavailable answers always contribute zero."""
    if not groups or "all" in groups.values() or not set(verified) <= groups.keys():
        raise ValueError("Bad cohort")
    for ballot in (a, b):
        if not set(verified) <= ballot.keys() <= groups.keys():
            raise ValueError("Incomplete or foreign ballot")
        for item in ballot.values():
            if not (type(item.get("score")) in (int, float) and 0 <= item["score"] <= 10
                    and type(item.get("legal")) is bool and type(item.get("critical")) is bool):
                raise ValueError("Invalid ballot fields")
            if item["score"] == 10 and (not item["legal"] or item["critical"]):
                raise ValueError("Inconsistent perfect score")
    report = {}
    for group in ["all", *sorted(set(groups.values()))]:
        keys = [k for k, g in groups.items() if group in ("all", g)]
        n = len(keys)
        pairs = [(a[k], b[k]) for k in keys if k in verified]
        mean_a, mean_b = (sum(pair[i]["score"] for pair in pairs) / n for i in (0, 1))
        critical = sum(x["critical"] or y["critical"] for x, y in pairs)
        perfect = sum(x["score"] == y["score"] == 10 for x, y in pairs)
        report[group] = dict(
            n=n, verified=len(pairs), legal=sum(x["legal"] and y["legal"] for x, y in pairs),
            ge8=sum(min(x["score"], y["score"]) >= 8 for x, y in pairs), perfect=perfect,
            critical=critical, mean_a=mean_a, mean_b=mean_b, mean=(mean_a + mean_b) / 2,
            passed=not critical and 5 * perfect >= 4 * n,
        )
    report["all"]["passed"] = all(section["passed"] for section in report.values())
    return report
