"""Validate Golden/DEV/DPO row inventories without reading sealed benchmark data.

Proof adapters belong to the caller's custody and rights model. They must verify
independent evidence, not trust fields copied from rows, report flags, a release,
or unverified receipt IDs. This layer cannot grant human review or approval.
"""
from collections import Counter, defaultdict
from collections.abc import Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
from itertools import combinations
import json
import math
from pathlib import Path
import re
import unicodedata

from jsonschema import Draft202012Validator, FormatChecker

from .exclusions import grams, normalize
from .families import MODES
from .intake import review_digest
from .recovery import load_json, verify_plan

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}")
SHA256 = re.compile(r"[a-f0-9]{64}")
QUOTAS = {"V1": (20, 4), "V2": (56, 8), "V3": (112, 16)}
LOCAL_TZ = timezone(timedelta(hours=7))
REQUIRED_SUPPORT = {"CIVIL_INHERIT", "CRIMINAL_AGE"}
REGISTRY_FIELDS = {"id", "family_id", "source_group", "source_id", "author_id",
                   "chosen_id", "rejected_id"}
SUPPORTED_VERSIONS = {*QUOTAS, "DEV", "DPO"}
REQUIRED_SCENARIOS = {"basic", "advanced", "natural_synthetic", "missing", "ambiguous",
                      "counterfactual", "distractor", "historical", "concept_compare",
                      "follow_up", "mixed", "refuse", "clarify", "injection"}


@dataclass(frozen=True)
class VerifiedSigner:
    reviewer_id: str
    canonical_identity: str
    role: str
    independent_of_author: bool


@dataclass(frozen=True)
class Issue:
    index: int | None
    code: str


@dataclass(frozen=True)
class ValidationReport:
    issues: tuple[Issue, ...]
    counts: dict[str, int]
    mode_counts: dict[str, int]
    complete: bool
    difficulty_counts: dict[str, int] = field(default_factory=dict)
    scenario_family_counts: dict[str, int] = field(default_factory=dict)

    @property
    def ok(self):
        return self.complete and not self.issues


def _unique_objects(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("DUPLICATE_FIELD")
    return result


def _finite(text):
    result = float(text)
    if not math.isfinite(result):
        raise ValueError("JSON_NUMBER")
    return result


def parse_rows(raw: bytes):
    """Parse canonical UTF-8 JSONL framing. Never echo source bytes or decoder output."""
    if not isinstance(raw, bytes) or b"\r" in raw or not raw.endswith(b"\n"):
        raise ValueError("JSONL_FRAMING")
    if raw.startswith(b"\xef\xbb\xbf"):
        raise ValueError("JSONL_FRAMING")
    try:
        return [json.loads(line.decode("utf-8"), object_pairs_hook=_unique_objects,
                           parse_float=_finite, parse_constant=_finite)
                for line in raw[:-1].split(b"\n")]
    except (UnicodeError, ValueError, RecursionError):
        raise ValueError("JSONL_RECORD") from None


def _json_safety(value):
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeError:
            return "TEXT_UTF8"
        if not unicodedata.is_normalized("NFC", value):
            return "TEXT_NFC"
        if not value.strip():
            return "EMPTY_TEXT"
    elif isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                return "JSON_TYPE"
            issue = _json_safety(key) or _json_safety(item)
            if issue:
                return issue
    elif isinstance(value, list):
        for item in value:
            issue = _json_safety(item)
            if issue:
                return issue
    elif type(value) is float:
        if not math.isfinite(value):
            return "JSON_NUMBER"
    elif value is not None and type(value) not in (int, bool):
        return "JSON_TYPE"
    return None


def _id_format(row):
    """Anchor full values. Python's regex dollar can accept a final newline."""
    for field in REGISTRY_FIELDS.intersection(row):
        if not ID.fullmatch(row[field]):
            return False
    for name in ("legal_refs", "reviewers"):
        values = row.get("legal_refs", []) if name == "legal_refs" else row["review"][name]
        if any(not ID.fullmatch(item) for item in values):
            return False
    return all(ID.fullmatch(item["source_id"])
               for key in ("context", "sources") for item in row.get(key, []))


def _hash_fields(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key.endswith("_sha256") or key in {"receipt", "verification_receipt"}:
                if not isinstance(child, str) or not SHA256.fullmatch(child):
                    return False
            # Solver arithmetic is validated by its signed receipt using its own schema.
            if key != "result" and not _hash_fields(child):
                return False
    elif isinstance(value, list):
        return all(_hash_fields(child) for child in value)
    return True


def _proof(adapter, kind, claim):
    if adapter is None:
        return None
    try:
        return adapter(kind, deepcopy(claim))
    except Exception:
        # Evidence service failure is denial. Exception text may contain private records.
        return None


def _check_review(row, prove, fail):
    signers = prove("review", reviewer_ids=row["review"]["reviewers"],
                    receipt_sha256=row["review"]["receipt"], author_id=row.get("author_id"))
    if not isinstance(signers, (list, tuple)) or not all(
            isinstance(signer, VerifiedSigner) for signer in signers):
        return fail("REVIEW")
    aliases = [signer.reviewer_id for signer in signers]
    people = {signer.canonical_identity.strip().casefold() for signer in signers
              if isinstance(signer.canonical_identity, str) and signer.canonical_identity.strip()}
    author = row.get("author_id", "").casefold()
    if (len(aliases) < 2 or len(people) != len(aliases)
            or not all(isinstance(alias, str) for alias in aliases)
            or sorted(aliases) != sorted(row["review"]["reviewers"])
            or len({alias.casefold() for alias in aliases}) != len(aliases)
            or not all(isinstance(signer.role, str) and signer.role.strip() for signer in signers)
            or not any(signer.independent_of_author is True
                       and signer.reviewer_id.casefold() != author for signer in signers)):
        fail("REVIEW")


def _check_rights(rights, source, actions, target, prove, fail):
    if target not in rights["targets"] or any(rights[action] != "ALLOWED" for action in actions):
        fail("RIGHTS_ACTION")
    if prove("rights", source=source, required_actions=sorted(actions),
             declared_grant=rights, proof_sha256=rights["proof_sha256"]) is not True:
        fail("RIGHTS_PROOF")


def _check_refs(row, prove, fail):
    sources = {}
    for source in row["sources"]:
        key = source["source_id"].casefold()
        if key in sources:
            fail("SOURCE_AMBIGUOUS")
        sources[key] = source
    refs = set(row["legal_refs"])
    if len(refs) != len(row["legal_refs"]):
        fail("LEGAL_REF")
    spans, support = set(), set()
    for context in row["context"]:
        sid = context["source_id"]
        source = sources.get(sid.casefold())
        span = (sid, context["span"])
        if source is None or source["source_id"] != sid or span in spans:
            fail("CONTEXT")
            continue
        spans.add(span)
        if context["role"] == "support" and source["kind"] == "legal":
            support.add(sid)
        if prove("citation", source=source, span=context["span"], role=context["role"],
                 text_sha256=context["text_sha256"], as_of=row["as_of"]) is not True:
            fail("CITATION")
    if not refs.issubset(support) or (row["task"] in REQUIRED_SUPPORT and not row["missing"]
                                       and not refs):
        fail("LEGAL_REF")
    if row["legal_refs"] and prove("legal_refs", legal_refs=row["legal_refs"],
                                    supporting_spans=[x for x in row["context"] if x["source_id"] in refs
                                                      and x["role"] == "support"],
                                    as_of=row["as_of"]) is not True:
        fail("LEGAL_REF")


def _check_content(row, version, prove, fail):
    if version == "DPO":
        if (row["chosen_id"].casefold() == row["rejected_id"].casefold()
                or normalize(row["chosen"]) == normalize(row["rejected"])
                or hashlib.sha256(row["prompt"].encode()).hexdigest() != row["prompt_sha256"]):
            fail("PREFERENCE")
        if prove("preference_parent", family_id=row["family_id"], task=row["task"],
                 prompt_sha256=row["prompt_sha256"], chosen_id=row["chosen_id"],
                 rejected_id=row["rejected_id"], error_type=row["error_type"]) is not True:
            fail("PREFERENCE_PARENT")
    else:
        _check_refs(row, prove, fail)
        rubric = row["rubric"]
        if (sum(Decimal(str(item["weight"])) for item in rubric) != 10
                or len({normalize(item["item"]) for item in rubric}) != len(rubric)
                or any(not normalize(item["item"]) for item in rubric)):
            fail("RUBRIC")
        tags = set(row["scenario_tags"])
        if row["missing"] and not tags & {"missing", "ambiguous", "clarify"}:
            fail("MISSING_LABEL")
        if row["label_method"] == "solver_verified":
            solver = row["solver"]
            if prove("solver", version_id=solver["version"], receipt_sha256=solver["verification_receipt"],
                     required_gates=["K02", "P0.2", "E09"], independent_arithmetic=True) is not True:
                fail("SOLVER")
    if prove("row_quality", schema="preference" if version == "DPO" else "row",
             arithmetic=True, rubric=True, no_pii=True, original_provenance=True) is not True:
        fail("ROW_QUALITY")
    if prove("token", exact_template=True, prompt_max=1536,
             target_with_eos_max=512, total_max=2048,
             required_arms=("DPO",) if version == "DPO" else ("C3", "C4"),
             response_only_loss=True, preserve_required_evidence=True) is not True:
        fail("TOKEN")


def _similarity(a, b):
    return len(a & b) / max(1, len(a | b))


def _overlap(entries, report):
    prepared = []
    for i, row, prove in entries:
        question = normalize(row.get("question", row.get("prompt", "")))
        if not question:
            report(i, "QUESTION_OVERLAP")
        masked = re.sub(r"\d+", "number", question)
        answer = normalize(row.get("answer", row.get("chosen", "")))
        prepared.append((i, row, prove, question, masked, grams(question), grams(masked), grams(answer)))
    for left, right in combinations(prepared, 2):
        i, a, prove, qa, ma, ga, gma, aa = left
        j, b, _, qb, mb, gb, gmb, ab = right
        if a["family_id"].casefold() == b["family_id"].casefold() and a["split"] == b["split"]:
            continue
        if qa == qb or ma == mb or max(_similarity(ga, gb), _similarity(gma, gmb)) >= .8:
            for k in (i, j):
                report(k, "QUESTION_OVERLAP")
            continue
        near = max(_similarity(ga, gb), _similarity(gma, gmb)) >= .7
        # Within this open inventory, proof can resolve shared law/rubric boilerplate.
        # A separate custody check covers masked entities, graphs and private overlaps.
        if (near or aa & ab) and prove("overlap_review", peer_sha256=review_digest(b),
                                      question_near=near, shared_answer_ngrams=bool(aa & ab)) is not True:
            for k in (i, j):
                report(k, "OVERLAP_REVIEW")


def _quotas(version, entries, data, report):
    rows = [row for _, row, _ in entries]
    if version == "DEV":
        distinct = {row["family_id"].casefold() for row in rows}
        if len(rows) != len(distinct) or len(distinct) != data["version_minima"]["DEV"]["distinct_families"]:
            report(None, "FAMILY_QUOTA")
        per_mode = data["version_minima"]["DEV"]["per_mode"]
        for mode in MODES:
            subset = [r for r in rows if r["task"] == mode]
            if len(subset) < per_mode:
                report(None, "MODE_QUOTA")
            missing = [r for r in subset if r["missing"] and
                       {"clarify", "missing", "ambiguous"}.intersection(r["scenario_tags"])]
            exceptions = [r for r in subset if not r["missing"] and
                          {"counterfactual", "distractor"}.intersection(r["scenario_tags"])]
            ordinary = [r for r in subset if not r["missing"] and r not in exceptions]
            if not missing:
                report(None, "MISSING_COVERAGE")
            if not exceptions or len(ordinary) < 8:
                report(None, "BENCHMARK_COVERAGE")
    elif version == "DPO":
        if (len(rows) < 100 or len({r["family_id"].casefold() for r in rows}) < 50
                or len({r["task"] for r in rows}) < 6):
            report(None, "MODE_QUOTA")
    else:
        per_mode = Counter((row["task"], row["split"]) for row in rows)
        n_train, n_validation = QUOTAS[version]
        if any(per_mode[mode, "train"] != n_train or per_mode[mode, "validation"] != n_validation
               for mode in MODES):
            report(None, "MODE_QUOTA")
        lower, upper = data["version_sizes"][version]
        if not lower <= len(rows) <= upper:
            report(None, "FAMILY_QUOTA")
        if len(rows) != len({row["family_id"].casefold() for row in rows}):
            report(None, "FAMILY_QUOTA")


def validate_rows(rows, version, *, plan_dir=None, verify_claim=None, today=None,
                  target="offline", release=True, distribute=False) -> ValidationReport:
    """Validate candidate rows and return reason codes with zero-based row indices.

    verify_claim(kind, claim) checks independently obtained, signed evidence
    against the supplied fields and returns True for assertions, or a sequence of
    VerifiedSigner for review. The adapter must check canonical human identity,
    outcome, date, role, authority and evidence validity. The row digest is the
    unsigned NFC JSON digest from intake.review_digest. The batch isolation
    assertion binds the ordered inventory of unsigned row digests to the separate
    family registry, legacy/private custody coverage and release target. The
    adapter must use the real token and citation evidence for the exact row.
    Use release=False to check a subset during drafting. The result is then
    incomplete even if the subset passes. No filesystem writes occur.
    """
    if (not isinstance(rows, Sequence) or isinstance(rows, (str, bytes, bytearray))
            or not isinstance(version, str) or version not in SUPPORTED_VERSIONS
            or not isinstance(target, str)
            or not target or target.strip() != target or type(release) is not bool
            or type(distribute) is not bool or (today is not None and type(today) is not date)):
        return ValidationReport((Issue(None, "INPUT"),), {}, {}, False)
    day = (today or datetime.now(LOCAL_TZ).date()).isoformat()
    plan = Path(plan_dir) if plan_dir is not None else Path.home() / ".codex/vietlaw-v3/02-planning"
    try:
        verify_plan(plan)
        contract = load_json(plan / "DATA-CONTRACT.json")
        data = load_json(plan / "ACCEPTANCE.json")["data"]
        schema = contract["schemas"]["preference" if version == "DPO" else "row"]
        Draft202012Validator.check_schema(schema)
    except (OSError, ValueError, KeyError):
        return ValidationReport((Issue(None, "PLAN"),), {}, {}, False)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    issues = set()
    splits = {key: 0 for key in ("train", "validation", "development", "test")}
    modes = {mode: 0 for mode in MODES}
    entries = []
    ids = {}
    partition = defaultdict(list)
    allowed_splits = {"development"} if version == "DEV" else {"train"} if version == "DPO" else {
        "train", "validation"}
    scope = "evaluate_dev" if version == "DEV" else "dpo" if version == "DPO" else "train_internal"

    def report(index, code):
        issues.add(Issue(index, code))

    for index, row in enumerate(rows):
        try:
            problem = _json_safety(row)
            if problem:
                report(index, problem)
                continue
            if not validator.is_valid(row):
                report(index, "SCHEMA")
                continue
        except (ValueError, RecursionError):
            report(index, "SCHEMA")
            continue
        if not _id_format(row) or not _hash_fields(row):
            report(index, "ID_FORMAT")
            continue
        if row["split"] not in allowed_splits:
            report(index, "SPLIT")
        row_sha = review_digest(row)

        def fail(code, index=index):
            report(index, code)

        def prove(kind, row_sha=row_sha, **fields):
            return _proof(verify_claim, kind, dict(fields, row_sha256=row_sha, version=version,
                                                  scope=scope, target=target, today=day))

        ident = row["id"].casefold()
        if ident in ids:
            fail("DUPLICATE_ID")
            report(ids[ident], "DUPLICATE_ID")
        ids[ident] = index
        for key in ("family_id", "source_group"):
            if key in row:
                partition[key, row[key].casefold()].append((row["split"], index))
        splits[row["split"]] += 1
        modes[row["task"]] += 1

        actions = {"read", "store"}
        if row["split"] in {"train", "validation"}:
            actions.add("train")
        if target != "offline":
            actions.add("cloud")
        if distribute:
            actions.add("distribute")
        _check_rights(row["rights"], None, actions, target, prove, fail)
        for source in row.get("sources", []):
            _check_rights(source["rights"], source, actions, target, prove, fail)
        _check_review(row, prove, fail)
        _check_content(row, version, prove, fail)
        if prove("isolation", family_id=row["family_id"], source_group=row.get("source_group"),
                 split=row["split"], check_legacy=True, check_masked_entities=True,
                 check_graph_components=True, check_private_overlap=True) is not True:
            fail("ISOLATION")
        entries.append((index, row, prove))
    for members in partition.values():
        if len({split for split, _ in members}) > 1:
            for _, index in members:
                report(index, "CROSS_SPLIT")
    from .open_exposure import check_entries
    exposure=check_entries(entries,report)
    _overlap(entries, report)
    difficulty = {key: 0 for key in ("easy", "medium", "hard")}
    scenario_families = defaultdict(set)
    for _, row, _ in entries:
        if "difficulty" in row:
            difficulty[row["difficulty"]] += 1
        for tag in row.get("scenario_tags", []):
            scenario_families[tag].add(row["family_id"].casefold())
    if release:
        _quotas(version, entries, data, report)
        if version in {"V1", "V2"} and REQUIRED_SCENARIOS - scenario_families.keys():
            report(None, "SCENARIO_COVERAGE")
        hashes = [review_digest(row) for _, row, _ in entries]
        if _proof(verify_claim, "inventory_isolation", dict(row_sha256=hashes,
                  family_registry=True, distinct_legacy_and_private=True, open_registry_sha256=exposure,
                  version=version, scope=scope, target=target, today=day)) is not True:
            report(None, "ISOLATION")
    return ValidationReport(tuple(sorted(issues, key=lambda item: (
        -1 if item.index is None else item.index, item.code))), splits, modes, release,
        difficulty, {tag: len(families) for tag, families in sorted(scenario_families.items())})
