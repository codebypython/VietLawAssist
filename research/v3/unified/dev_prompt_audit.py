"""Measure D80 evidence in the messages the locked V3 ASGI backend sends to its worker."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

from . import dev_trace, stage_bundle
from .judge_schema import strict_json
from research.v3.execution.p18_stream import local_only

MANIFEST_SHA256 = "d532a2d49528e66157dfe78933fd8bc6aade2fbe2dbe313e9cba34e790ce677e"
DISPATCH_SHA256 = "b288c8b4faa2a3cbdc35a47834808c99e7a7a26aa417db3769e5b552549a5f77"
SCORING_SHA256 = "904e18f02b567d74a25cc57b71ff02ac487561a24b59a4e60bed3379e951dea8"
QRELS_SHA256 = "0c286d3e9783c48cbc3ba98f38eb35b2304b061e20b3a240bb8533e2269b3141"
TOKENIZER_REVISION = stage_bundle.MODEL_REVISION
WINDOW = 8192
RESERVE = 2048
HEADER = re.compile(r"\[Nguồn ([a-zA-Z0-9_:.-]+)(?: \| [^\]\r\n]+)?\]\n")
STATUTE = re.compile(
    r"([A-Z0-9]+)(?::|_D)(\d+[a-z]?)(?:(?:[.:]|_K)(\d+[a-zđ]?)(?:(?:[.:]|_P)([a-zđ]))?)?"
)
CLAUSE = re.compile(r"(?im)(?:^|\n)[ \t]*(?:Khoản[ \t]+)?(\d{1,4}[a-zđ]?)\.[ \t]+")
POINT = re.compile(r"(?im)(?:^|\n)[ \t]*(?:Điểm[ \t]+)?([a-zđ])[\).][ \t]+")


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":"),
                             sort_keys=True).encode()).hexdigest()


def source_blocks(context):
    """Parse V3-formatted blocks, omitting IDs that only appear inside their passages."""
    blocks = {}
    for block in context.split("\n\n---\n\n") if context else ():
        header = HEADER.match(block)
        if not header or header[1] in blocks or not block[header.end():].strip():
            raise ValueError("Invalid packed evidence header or duplicate source")
        blocks[header[1]] = block[header.end():]
    return blocks


def covered(blocks, reference):
    """Require the actual clause or point passage when the reference names one."""
    if not (match := STATUTE.fullmatch(reference)):
        return reference in blocks
    law, article, clause, point = match.groups()
    passage = blocks.get(f"{law}_D{article}")
    if not passage or clause is None:
        return bool(passage)
    markers = list(CLAUSE.finditer(passage))
    matching = [i for i, marker in enumerate(markers) if clause == marker[1].casefold()]
    if len(matching) != 1:
        return False
    index = matching[0]
    end = markers[index + 1].start() if index + 1 < len(markers) else len(passage)
    piece = passage[markers[index].end():end].strip()
    if not piece or point is None:
        return bool(piece)
    points = list(POINT.finditer(piece))
    for index, marker in enumerate(points):
        if marker[1].casefold() == point:
            limit = points[index + 1].start() if index + 1 < len(points) else len(piece)
            return bool(piece[marker.end():limit].strip())
    return False


class PromptObserver:
    def __init__(self, count_tokens):
        self.count_tokens = count_tokens
        self.pending_id = None
        self.initial_sha256 = None
        self.attempts = []

    def capture(self, request_id, ordinal, messages, max_tokens):
        if self.pending_id != request_id:
            if self.pending_id is not None:
                raise ValueError("Previous request still awaiting projection")
            self.pending_id = request_id
        if (ordinal not in (1, 2) or ordinal != len(self.attempts) + 1 or ordinal != len(messages) - 1
                or tuple(m.get("role") for m in messages) != ("system",) + ("user",) * ordinal
                or max_tokens != RESERVE):
            raise ValueError("Unexpected model attempt, message structure or output reserve")
        base_hash = digest(messages[:2])
        if ordinal == 1:
            self.initial_sha256 = base_hash
        else:
            repair = strict_json(messages[-1]["content"])
            if (base_hash != self.initial_sha256 or not isinstance(repair, dict)
                    or set(repair) != {"cau_hoi", "ban_nhap_can_sua", "yeu_cau_doi_chieu"}):
                raise ValueError("Repair altered the initial prompt or lacks the repair envelope")
        context, solver = dev_trace.packed_data(messages)
        decoded = strict_json(messages[1]["content"])
        trusted_history = decoded.get("ngu_canh_da_xac_minh", ())
        tokens = self.count_tokens(messages)
        if not 0 < tokens <= WINDOW - RESERVE:
            raise ValueError("Packed prompt exceeds the locked token window")
        self.attempts.append((dict(
            ordinal=ordinal, context_sha256=sha256(context.encode()).hexdigest(), prompt_sha256=digest(messages),
            prompt_tokens=tokens, reserve_tokens=max_tokens,
            trusted_history_turns=len(trusted_history) if isinstance(trusted_history, (list, dict)) else None,
            solver_anchor=bool(solver["ket_qua_bo_giai"]),
        ), source_blocks(context)))

    def project(self, request_id, required, aliases=None):
        if self.pending_id is None:
            return []
        if request_id != self.pending_id:
            raise ValueError("Observation belongs to a different request")
        attempts = []
        aliases = aliases or {}
        for metrics, blocks in self.attempts:
            direct = [key for key in required if covered(blocks, key)]
            alias_hits = {}
            for key in required:
                if key not in direct:
                    alias = next((value for value in aliases.get(key, ()) if covered(blocks, value)), None)
                    if alias is not None:
                        alias_hits[key] = alias
            attempts.append({**metrics, "sources": list(blocks), "required_matched_direct": direct,
                             "alias_matched": alias_hits,
                             "required_matched": [key for key in required if key in direct or key in alias_hits]})
        self.attempts = []
        self.pending_id = None
        self.initial_sha256 = None
        return attempts


@dataclass(frozen=True)
class Oracle:
    action: str


@dataclass(frozen=True)
class Case:
    id: str
    mode: str
    required_sources: tuple[str, ...]
    oracle: Oracle
    aliases: dict[str, tuple[str, ...]]


def project(case, row, observer):
    """Cross-check V3's declared telemetry against the observed worker calls."""
    if row["id"] != case.id or row["http"] != 200 or row.get("error"):
        raise ValueError(f"ASGI request failed for {case.id}")
    attempts = observer.project(row["request_id"], case.required_sources, getattr(case, "aliases", None))
    telemetry = row["telemetry"]
    if (type(row["model_eligible"]) is not bool or row["model_attempts"] != len(attempts)
            or bool(attempts) != bool(telemetry.get("model_attempted"))
            or bool(len(attempts) == 2) != bool(telemetry.get("self_repair_attempted"))):
        raise ValueError(f"ASGI worker and telemetry disagree for {case.id}")
    if attempts:
        packing = telemetry.get("evidence_coverage")
        initial = attempts[0]
        if (not packing or packing["kept_ids"] != initial["sources"]
                or packing["tokenizer_revision"] != TOKENIZER_REVISION
                or packing["prompt_tokens"] != initial["prompt_tokens"]
                or packing["reserve_tokens"] != RESERVE or packing["window_tokens"] != WINDOW
                or not 0 <= packing["evidence_tokens"] <= 3072):
            raise ValueError(f"ASGI packing telemetry and worker prompt differ for {case.id}")
    return dict(id=case.id, expected_mode=case.mode, predicted_mode=row["predicted_mode"],
                automatic_mode_matches=case.mode == row["predicted_mode"],
                expected_action=case.oracle.action, model_eligible=row["model_eligible"],
                outcome=row["status"], answer_source=row["answer_source"],
                fallback_reason=telemetry.get("model_fallback_reason"), required=list(case.required_sources),
                attempts=attempts)


def summarize(rows):
    def counts(subset, index, field="required_matched"):
        observed = [r["attempts"][index] for r in subset if len(r["attempts"]) > index]
        return dict(requests=len(subset), attempted=len(observed),
                    matched=sum(len(r.get(field, ())) for r in observed),
                    required=sum(len(r["required"]) for r in subset))

    groups = {"all": rows, "eligible": [r for r in rows if r["model_eligible"]],
              "expected_answer": [r for r in rows if r["expected_action"] == "answer"],
              "called_repair": [r for r in rows if len(r["attempts"]) == 2]}
    cohorts = {name: {"initial": counts(group, 0), "repair": counts(group, 1)}
               for name, group in groups.items()}
    for name, group in groups.items():
        cohorts[name]["initial_direct"] = counts(group, 0, "required_matched_direct")
        cohorts[name]["repair_direct"] = counts(group, 1, "required_matched_direct")
    return {**cohorts, "automatic_mode_matches": sum(r["automatic_mode_matches"] for r in rows)}


def case_aliases(bindings, required):
    aliases = {}
    if not isinstance(bindings, dict):
        raise ValueError("Expected case-specific bindings")
    for alias, canonical in bindings.items():
        if not HEADER.fullmatch(f"[Nguồn {alias}]\n") or not HEADER.fullmatch(f"[Nguồn {canonical}]\n"):
            raise ValueError("Invalid case-specific binding")
        if alias == canonical:
            continue
        if STATUTE.fullmatch(alias) or not canonical.startswith(("F-LEARNING:", "textbook_2023:")):
            raise ValueError("Invalid case-specific academic binding")
        if canonical in required:
            aliases.setdefault(canonical, []).append(alias)
    return {key: tuple(values) for key, values in aliases.items()}


def read_roster(dispatch, scoring, qrels):
    def checked(path, pin):
        if not path.is_file() or path.is_symlink() or path.stat().st_size > dev_trace.MAX_DISPATCH_BYTES:
            raise ValueError("Expected a regular, frozen D80 file")
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != pin:
            raise ValueError("D80 pin mismatch")
        return [strict_json(line) for line in raw.decode("utf-8-sig").splitlines() if line.strip()]

    prompts = checked(dispatch, DISPATCH_SHA256)
    gold = checked(scoring, SCORING_SHA256)
    frozen_qrels = checked(qrels, QRELS_SHA256)
    bindings = {q["id"]: q for q in frozen_qrels}
    data = {}
    for raw in gold:
        if raw.get("split") not in ("D80", "development") or raw.get("synthetic") is not True:
            raise ValueError("Expected synthetic development data")
        identity = raw["id"]
        if identity in data or raw["oracle"]["action"] not in ("answer", "greet", "clarify", "refuse"):
            raise ValueError("Invalid D80 scoring row")
        data[identity] = raw
    cases = dev_trace.validate_cases([{k: r[k] for k in dev_trace.DISPATCH_FIELDS} for r in prompts])
    if (Counter(r["mode"] for r in cases) != dict.fromkeys(dev_trace.MODES, 10)
            or len(frozen_qrels) != 80 or set(bindings) != set(data) or set(data) != {r["id"] for r in cases}):
        raise ValueError("D80 development roster mismatch")
    book = {}
    for row in cases:
        scored = data[row["id"]]
        if any(scored[k] != value for k, value in row.items()):
            raise ValueError("Scoring file changed a dispatch field")
        required = scored["required_sources"]
        if not isinstance(required, list) or any(not HEADER.fullmatch(f"[Nguồn {key}]\n") for key in required):
            raise ValueError("Invalid required source")
        mapped = bindings[row["id"]]
        if any(mapped[k] != row[k] for k in ("family_id", "as_of")):
            raise ValueError("Case-specific bindings changed a dispatch field")
        book[row["id"]] = Case(row["id"], row["mode"], tuple(dict.fromkeys(required)),
                               Oracle(scored["oracle"]["action"]),
                               case_aliases(mapped["source_bindings"], required))
    return cases, book


class ReplayFixture:
    def __init__(self, path):
        self.path = path
        self.observer = None

    def reply(self, request_id, ordinal, messages, max_tokens):
        if self.observer is None:
            from VietLawAssist_Cloud_V2.backend.evidence_packing import count_prompt_tokens, load_qwen_tokenizer
            tokenizer = load_qwen_tokenizer(self.path)
            self.observer = PromptObserver(lambda sent: count_prompt_tokens(tokenizer, sent))
        self.observer.capture(request_id, ordinal, messages, max_tokens)
        return "Theo Điều 9999 Bộ luật Dân sự, đây là văn bản giả lập.", "stop"


def run(package, dispatch, scoring, *, qrels, manifest_sha256=MANIFEST_SHA256):
    if not isinstance(manifest_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", manifest_sha256):
        raise ValueError("Use the verified lowercase SHA-256 of the package manifest")
    cases, book = read_roster(dispatch, scoring, qrels)
    worker = ReplayFixture(package / "webroot" / stage_bundle.TOKEN_DIR)
    rows = [
        project(book[row["id"]], row, worker.observer or PromptObserver(None))
        for row in dev_trace.iter_traces(package, manifest_sha256, cases, worker.reply,
                                         model_revision=TOKENIZER_REVISION)
    ]
    return dict(schema="vietlaw-d80-full-prompt-v2", evaluation="D80", synthetic_only=True,
                simulation=True, gpu=False, acceptance_evidence=False, mode="AUTO",
                package_sha256=manifest_sha256, dispatch_sha256=DISPATCH_SHA256, scoring_sha256=SCORING_SHA256,
                qrels_sha256=QRELS_SHA256, tokenizer_revision=TOKENIZER_REVISION, summary=summarize(rows), rows=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("package", "dispatch", "scoring", "qrels", "output"):
        parser.add_argument("--" + option, type=Path, required=True)
    parser.add_argument("--manifest-sha256", default=MANIFEST_SHA256,
                        help="SHA-256 of a verified staging manifest. The default is package 005.")
    args = parser.parse_args()
    if args.output.exists() or args.output.is_symlink():
        parser.error("expected a new report path")
    sys.addaudithook(local_only)
    report = run(args.package, args.dispatch, args.scoring, qrels=args.qrels, manifest_sha256=args.manifest_sha256)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps(report["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()
