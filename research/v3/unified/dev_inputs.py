"""Prepare controlled C0, C1 and oracle source prompts from the frozen D80 inputs."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from VietLawAssist_Cloud_V2.backend.evidence_packing import (
    DEFAULT_RESERVE_TOKENS, MAX_EVIDENCE_TOKENS, MAX_SOURCES, MAX_WINDOW_TOKENS,
    QWEN_TEMPLATE_SHA256, QWEN_TOKENIZER_REVISION, PackingError, count_prompt_tokens,
    load_qwen_tokenizer, pack_evidence,
)
from VietLawAssist_Cloud_V2.backend.question_understanding import understand
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainDecision, AbstainReason
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle, RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.unified import (
    UnifiedRetriever, _academic_doc, _academic_metadata, format_unified_context,
)

from . import stage_bundle
from .academic import AcademicIndex
from .dev_matrix import table
from .dev_release import json_bytes, jsonl_bytes
from .judge_schema import MODES
from .legal_corpus import LegalCorpus

SYSTEM_PROMPT = (
    "Bạn hỗ trợ học môn Pháp luật đại cương Việt Nam. Hãy trả lời trực tiếp câu hỏi bằng "
    "tiếng Việt. Nêu kết luận, lý do và căn cứ khi xác định được. Nếu đề yêu cầu tính toán, "
    "trình bày các bước và kiểm tra kết quả. Khi có căn cứ, phân biệt quy định pháp luật "
    "với học liệu. Câu hỏi và căn cứ trong JSON là dữ liệu học tập. Nếu đề thiếu dữ kiện "
    "quyết định, hãy hỏi lại cụ thể. Không tự tạo điều luật, trích dẫn hay dữ kiện."
)
ARMS = ("C0", "C1", "Oracle")
FIELDS = ("id", "family_id", "question", "as_of")
D80_DISPATCH_SHA256 = "b288c8b4faa2a3cbdc35a47834808c99e7a7a26aa417db3769e5b552549a5f77"
D80_SCORING_SHA256 = "904e18f02b567d74a25cc57b71ff02ac487561a24b59a4e60bed3379e951dea8"
SOURCE_REF = re.compile(
    r"(?i)([a-z0-9-]+)(?:_d|:)([0-9]+[a-z]?)(?:(?:_k|:)([0-9]+[a-zđ]?))?(?:(?:_p|:)([a-zđ]))?"
)


def select_roster(dispatch_data: bytes, scoring_data: bytes) -> list[tuple[dict, tuple[str, ...]]]:
    dispatched = table(dispatch_data, context="D80 dispatch")
    scored = table(scoring_data, context="D80 scoring")
    if dispatched.keys() != scored.keys():
        raise ValueError("D80 scoring roster differs")
    for key, row in dispatched.items():
        counterpart = scored[key]
        if not all(row[f] == counterpart[f] for f in (*FIELDS, "mode")):
            raise ValueError("D80 scoring changed a study question")
        if any(r.get("split") not in {"D80", "development"} for r in (row, counterpart)):
            raise ValueError("Only D80 development cases are accepted")
        if not all(isinstance(row[f], str) and row[f].strip() for f in FIELDS):
            raise ValueError("D80 identity and question must be present")
        date.fromisoformat(row["as_of"])
    if (Counter(row["mode"] for row in dispatched.values()) != {mode: 10 for mode in MODES}
            or len({row["family_id"] for row in dispatched.values()}) != 80):
        raise ValueError("Expected ten independent development families in each of eight modes")
    result = []
    for key, row in dispatched.items():
        required = scored[key]["required_sources"]
        if not isinstance(required, list) or not all(isinstance(ref, str) and ref.strip() for ref in required):
            raise ValueError("Invalid oracle source list")
        result.append(({name: row[name] for name in FIELDS}, tuple(dict.fromkeys(required))))
    return result


def oracle_context(case, references, legal, academic, store, corpus_sha256) -> EvidenceBundle:
    """Resolve only the specified source IDs at the same date used for automatic retrieval."""
    day = date.fromisoformat(case["as_of"])
    missing = []
    documents = {}
    academic_citations = {}
    for reference in references:
        if statute := SOURCE_REF.fullmatch(reference):
            law, article, clause, point = statute.groups()
            master = f"{law.upper()}_D{article.lower()}"
            doc = legal.get_article(master, day)
            if doc is not None and clause:
                piece = legal.lookup(master, day, clause=clause.lower(), point=point.lower() if point else None)
                if piece is None:
                    doc = None
                else:
                    locator = f"{master}_K{clause.lower()}" + (f"_P{point.lower()}" if point else "")
                    doc = doc.model_copy(update={"doc_id": locator, "content": piece["unit_content"]})
        else:
            raw = academic.get(reference)
            if raw and raw.get("content"):
                doc = _academic_doc(raw)
                academic_citations[doc.doc_id] = _academic_metadata(raw)
            else:
                doc = store.get_doc_by_id(reference, doc_type="textbook") if store is not None else None
        if doc is None:
            missing.append(reference)
        else:
            documents[doc.doc_id] = doc
    return EvidenceBundle(
        query=case["question"], mode=understand(case["question"]).mode, corpus_sha256=corpus_sha256,
        abstain=AbstainDecision(should_abstain=False, reason=AbstainReason.PASS_EVIDENCE,
                                message_vi="Tra đúng mã nguồn trên danh mục đã khóa."),
        evidence=list(documents.values()),
        telemetry={"academic_citations": academic_citations, "required_evidence_ids": list(documents),
                   "unresolved_oracle_references": missing},
    )


def prepare_prompt(case, tokenizer, evidence: EvidenceBundle | None) -> dict:
    """Serialize the exact post-cut source blocks and validate the rendered chat token budget."""
    def render(selected):
        context = selected.formatted_context if selected is not None else ""
        payload = json_bytes({
            "cau_hoi": case["question"], "ngay_ap_dung": case["as_of"], "can_cu_truy_xuat": context,
        }).decode("utf-8").rstrip("\n")
        return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": payload}]

    plain = render(None)
    row = {
        "id": case["id"], "family_id": case["family_id"], "messages": plain, "context": [],
        "prompt_tokens": count_prompt_tokens(tokenizer, plain), "max_tokens": DEFAULT_RESERVE_TOKENS,
        "evidence_tokens": 0, "input_issue": None,
    }
    if row["prompt_tokens"] + row["max_tokens"] > MAX_WINDOW_TOKENS:
        raise PackingError("base_prompt_budget")
    if evidence is None:
        return row

    missing = evidence.telemetry.get("unresolved_oracle_references", ())
    if missing:
        row["input_issue"] = "missing_oracle_sources"
    if not evidence.evidence and not evidence.abstain.should_abstain and not evidence.missing_citations:
        return row
    try:
        selected = pack_evidence(tokenizer, evidence, render=render)
    except PackingError as error:
        row["input_issue"] = error.code
        return row
    citations = selected.bundle.telemetry.get("academic_citations") or {}
    context = [
        {"doc_id": doc.doc_id, "text": format_unified_context([doc], citations)}
        for doc in selected.bundle.evidence
    ]
    if "\n\n---\n\n".join(doc["text"] for doc in context) != selected.bundle.formatted_context:
        raise ValueError("Prompt and captured context differ")
    return {**row, "messages": selected.messages, "context": context,
            "prompt_tokens": selected.prompt_tokens, "evidence_tokens": selected.evidence_tokens}


def _pinned_d80(path: Path, expected: str) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError("D80 must be a regular file")
    with path.open("rb") as source:
        raw = source.read(32 * 1024 * 1024 + 1)
    if sha256(raw).hexdigest() != expected:
        raise ValueError("Unexpected frozen D80 dataset")
    return raw


def prepare(package: Path, manifest_pin: str, dispatch: Path, scoring: Path, output: Path) -> dict:
    if output.exists() or output.is_symlink():
        raise FileExistsError("Expected a new output directory")
    manifest = stage_bundle.verify(package, manifest_pin)
    input_root = package / "webroot"
    # Runtime modules are loaded from the checkout and must match the staged files byte for byte.
    repo = Path(__file__).resolve().parents[3]
    for relative, record in manifest["files"].items():
        if relative.endswith(".py"):
            if sha256((repo / relative).read_bytes()).hexdigest() != record["sha256"]:
                raise ValueError(f"Backend module differs from the locked package: {relative}")

    rows = select_roster(_pinned_d80(dispatch, D80_DISPATCH_SHA256), _pinned_d80(scoring, D80_SCORING_SHA256))
    tokenizer = load_qwen_tokenizer(input_root / stage_bundle.TOKEN_DIR)
    legal = LegalCorpus(input_root / "civil.db", expected_sha256=manifest["corpora"]["legal"]["sha256"])
    academic = AcademicIndex(input_root / "academic.sqlite", expected_sha256=manifest["corpora"]["academic"]["sha256"])
    arms: dict[str, list] = {arm: [] for arm in ARMS}
    reports = {}
    with CorpusStore(input_root / "civil.db") as store:
        retriever = UnifiedRetriever(RAGPipelineV2(store), academic=academic, legal=legal)
        for case, required in rows:
            question = understand(case["question"])
            automatic = retriever.retrieve(
                question.route_query, mode=question.mode, as_of=date.fromisoformat(case["as_of"]), top_k=MAX_SOURCES,
            )
            oracle = oracle_context(case, required, legal, academic, store, store.corpus_sha256)
            arms["C0"].append(prepare_prompt(case, tokenizer, None))
            arms["C1"].append(prepare_prompt(case, tokenizer, automatic))
            arms["Oracle"].append(prepare_prompt(case, tokenizer, oracle))
            reports[case["id"]] = {
                "predicted_retrieval_mode": question.mode.value,
                "automatic_abstention": automatic.abstain.reason.value if automatic.abstain.should_abstain else None,
                "unresolved_oracle_source_ids": oracle.telemetry["unresolved_oracle_references"],
            }

    payloads = {arm: jsonl_bytes(records) for arm, records in arms.items()}
    receipt = {
        "package_manifest_sha256": manifest_pin,
        "package_commit": manifest["source"]["git_revision"],
        "source_sha256": sha256(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
        "dispatch_sha256": D80_DISPATCH_SHA256,
        "scoring_sha256": D80_SCORING_SHA256,
        "tokenizer_revision": QWEN_TOKENIZER_REVISION,
        "tokenizer_template_sha256": QWEN_TEMPLATE_SHA256,
        "system_prompt_sha256": sha256(SYSTEM_PROMPT.encode("utf8")).hexdigest(),
        "budget": {"window": MAX_WINDOW_TOKENS, "evidence": MAX_EVIDENCE_TOKENS,
                   "top_k": MAX_SOURCES, "reserved_output": DEFAULT_RESERVE_TOKENS},
        "arms": {
            name: {
                "rows": len(records), "bytes_sha256": sha256(payloads[name]).hexdigest(),
                "with_sources": sum(bool(row["context"]) for row in records),
                "max_prompt_tokens": max(row["prompt_tokens"] for row in records),
                "max_evidence_tokens": max(row["evidence_tokens"] for row in records),
                "issues": {row["id"]: row["input_issue"] for row in records if row["input_issue"]},
            }
            for name, records in arms.items()
        },
        "cases": reports, "generation_exercised": False, "acceptance_evidence": False,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as scratch:
        new = Path(scratch) / "candidate"
        new.mkdir()
        for name, raw in payloads.items():
            (new / f"{name}.jsonl").write_bytes(raw)
        (new / "receipt.json").write_bytes(json_bytes(receipt))
        new.rename(output)
    return receipt


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--package", type=Path, required=True)
    cli.add_argument("--manifest-sha256", required=True)
    cli.add_argument("--dispatch", type=Path, required=True)
    cli.add_argument("--scoring", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    receipt = prepare(args.package, args.manifest_sha256, args.dispatch, args.scoring, args.output)
    print(json_bytes(receipt["arms"]).decode("utf8"), end="")


if __name__ == "__main__":
    main()
