"""Check independent K02 development exercises using exact rational arithmetic.

Legal propositions and recipient eligibility are authored evidence inputs. This
module checks the accounting and the review packet boundaries. It cannot
certify a label or infer legal eligibility from unrestricted facts.
"""

from datetime import date
from fractions import Fraction
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import unicodedata

HOME = Path.home() / ".codex/vietlaw-v3/03-knowledge/drafts/oracle"
SHA = re.compile(r"[0-9a-f]{64}")
RATIONAL = re.compile(r"(?:0|[1-9][0-9]*)(?:/[1-9][0-9]*)?")
HEADING = re.compile(r"^Điều (\d+)\.")
STAGES = ["net", "statutory", "mandatory", "testament", "reconciliation"]


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def case_digest(public_case):
    return hashlib.sha256(_canonical(public_case)).hexdigest()


def exercises(root=HOME):
    return json.loads((root / "exercises.json").read_text("utf-8"))


def candidate_key(root=HOME):
    return json.loads((root / "candidate-key.json").read_text("utf-8"))


def _number(value):
    if not isinstance(value, str) or not RATIONAL.fullmatch(value):
        raise ValueError("fraction format")
    result = Fraction(value)
    if str(result) != value:
        raise ValueError("fraction is not reduced")
    return result


def _vector(items):
    return {identity: _number(value) for identity, value in items.items()}


def _arithmetic(case, proof, errors):
    estate = case["estate"]
    net = sum(_number(row["asset"]) * _number(row["owned"]) for row in estate["assets"])
    net -= sum(map(_number, estate["debts"]))
    if net < 0 or any(not (0 < _number(row["owned"]) <= 1) for row in estate["assets"]):
        errors.add("INVALID_ESTATE")
    if _number(proof["net"]) != net:
        errors.add("NET")

    heads = case["lawful_branches"]
    people = {recipient for branch in heads for recipient in branch}
    if (not heads or any(not branch for branch in heads)
            or len(people) != sum(map(len, heads)) or people & set(case["excluded"])):
        errors.add("ELIGIBILITY_STRUCTURE")
        return
    statutory = net / len(heads)
    if _number(proof["statutory_share"]) != statutory:
        errors.add("STATUTORY")

    legacy = _vector(case["legacy_before_adjustment"])
    residuary = net - sum(legacy.values())
    if residuary < 0 or set(legacy) & set(case["excluded"]):
        errors.add("INVALID_TESTAMENT")
        return
    by_law = {p: residuary / len(heads) / len(branch) for branch in heads for p in branch}
    credited = {p: by_law.get(p, Fraction(0)) + legacy.get(p, Fraction(0))
                for p in people | set(legacy)}
    if _vector(proof["intestate"]) != {p: n for p, n in by_law.items() if n}:
        errors.add("INTESTATE")
    if _vector(proof["legacy_before_adjustment"]) != legacy:
        errors.add("TESTAMENT")

    protected = set(case["protected_by_644"])
    direct_heirs = {branch[0] for branch in heads if len(branch) == 1}
    if (protected and not legacy) or protected - direct_heirs:
        errors.add("ELIGIBILITY_STRUCTURE")
    minima = {p: statutory * Fraction(2, 3) for p in protected}
    topups = {p: max(Fraction(0), floor - credited.get(p, Fraction(0)))
              for p, floor in minima.items()}
    if _vector(proof["mandatory_minimum"]) != minima:
        errors.add("MANDATORY")
    if _vector(proof["top_up"]) != topups:
        errors.add("TOP_UP")

    # These fixtures use a single identified legacy as the offset, if required.
    # Multiple legacies need their own manually documented debit and legal review.
    remaining_legacy = dict(legacy)
    debit = sum(topups.values())
    if debit:
        if len(legacy) != 1:
            errors.add("DEBIT_SCOPE")
            return
        payee = next(iter(legacy))
        if debit > legacy[payee] or payee in protected:
            errors.add("DEBIT_SCOPE")
            return
        remaining_legacy[payee] -= debit
        credited[payee] -= debit
    if _vector(proof["legacy_after_adjustment"]) != remaining_legacy:
        errors.add("TESTAMENT_ADJUSTMENT")
    for p, value in topups.items():
        credited[p] += value
    final = _vector(proof["final"])
    if sum(final.values()) != net:
        errors.add("CONSERVATION")
    if final != {p: n for p, n in credited.items() if n}:
        errors.add("RECIPIENT_MISMATCH")


def verify(case, proof):
    errors = set()
    try:
        day = date.fromisoformat(case["as_of"])
        if day.isoformat() != case["as_of"] or day < date(2017, 1, 1):
            errors.add("DATE_SCOPE")
        if [s["stage"] for s in proof["steps"]] != STAGES or any(
                s["points"] != 2 or not s["reason"].strip() for s in proof["steps"]):
            errors.add("RUBRIC")
        if not set(proof["refs"]) or set(case["required_articles"]) != set(proof["refs"]):
            errors.add("LEGAL_REFS")
        if case.get("missing"):
            if proof["decision"] != "clarify" or not proof["requires"].strip():
                errors.add("CLARIFICATION")
            if proof["final"] is not None:
                errors.add("UNSUPPORTED_ALLOCATION")
            conditions = case.get("scenarios", [])
            branches = proof.get("branches", [])
            if [item["condition"] for item in branches] != [x["condition"] for x in conditions]:
                errors.add("CONDITIONAL_COMPLETENESS")
            for scenario, branch in zip(conditions, branches):
                result = branch["result"]
                inputs = {**case, **scenario["changes"]}
                branch_errors = set()
                _arithmetic(inputs, result, branch_errors)
                errors.update("BRANCH_" + code for code in branch_errors)
        elif proof["decision"] != "allocate":
            errors.add("DECISION")
        else:
            _arithmetic(case, proof, errors)
    except (TypeError, ValueError, ZeroDivisionError):
        errors.add("BAD_FRACTION")
    except (KeyError, AttributeError):
        errors.add("INCOMPLETE")
    return sorted(errors)


def review_packet(slot, root=HOME):
    if slot not in {"A", "B"}:
        raise ValueError("reviewer slot must be A or B")
    items = exercises(root)
    if slot == "B":
        items = list(reversed(items))
    cases = []
    for row in items:
        public = {field: row[field] for field in ("id", "prompt", "as_of")}
        cases.append({"exercise": public, "input_sha256": case_digest(public),
                      "submission": None})
    return {"slot": slot, "status": "PENDING", "scope": "K02_DEVELOPMENT_ONLY",
            "instructions": [
                "Tự giải và ký riêng trước khi thấy lời giải gợi ý hoặc bản của người còn lại.",
                "Ghi mã người duyệt, vai trò, ngày ký, phiên bản nguồn và hash đầu vào từng ca.",
                "Nộp năm bước, từng phân số, danh sách đủ điều kiện và căn cứ. Ghi rõ dữ kiện thiếu.",
                "Giữ kết quả độc lập để phân xử bất đồng trước khi ký digest nội dung cuối.",
            ],
            "cases": cases}


class _Paragraphs(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self.open = None

    def handle_starttag(self, tag, attrs):
        if tag == "p":
            self.open = dict(attrs), []

    def handle_data(self, data):
        if self.open:
            self.open[1].append(data)

    def handle_endtag(self, tag):
        if tag == "p" and self.open:
            attrs, pieces = self.open
            text = " ".join(unicodedata.normalize("NFC", "".join(pieces)).split())
            self.rows.append((attrs, text))
            self.open = None


def parse_official(fragment, selected):
    parser = _Paragraphs()
    parser.feed(fragment)
    seen = {}
    active = None
    for attrs, text in parser.rows:
        classes = set(attrs.get("class", "").split())
        heading = HEADING.match(text) if "prov-article" in classes else None
        if heading:
            active = int(heading.group(1))
            if active not in selected:
                active = None
            elif active in seen:
                raise ValueError("duplicate article heading")
            else:
                seen[active] = []
        elif classes & {"prov-part", "prov-chapter", "prov-section", "prov-subsection"}:
            active = None
        elif text.startswith("Bộ luật này được Quốc hội") or text.startswith("Luật này được Quốc hội"):
            active = None
        if active is not None and text:
            seen[active].append((attrs.get("id"), text))
    if set(seen) != set(selected):
        raise ValueError("official article missing")
    return seen


def binding(file):
    raw = file.read_bytes()
    return {"path": file.name, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
