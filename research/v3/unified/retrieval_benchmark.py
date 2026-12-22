"""Compare V3 retrieval variants using a locked D80 artifact and no generator."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
from collections.abc import Callable
from datetime import date
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import re
from statistics import mean
from time import perf_counter

from VietLawAssist_Cloud_V2.backend.citation_points import cited_points
from VietLawAssist_Cloud_V2.backend.source_provenance import _verbatim_excerpt
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.dense_index import BgeM3Encoder, DenseIndex
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle, RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
from VietLawAssist_Cloud_V2.rag.reranker import BgeRerankerV2M3
from VietLawAssist_Cloud_V2.rag.unified import UnifiedRetriever
from research.v3.unified.academic import AcademicIndex
from research.v3.unified.legal_corpus import LegalCorpus


_MODES = {m.value for m in ArchetypeMode if m != ArchetypeMode.AUTO}
_STATUTE = re.compile(r"([A-Z0-9]+)(?::|_D)([0-9]+)(?:[.:]([0-9]+)(?:[.:]([a-zđ]))?)?$")
_CLAUSE_LABEL = re.compile(r"(?m)^([ \t]*)Khoản (\d+)\. ")


def _case_rows(data: bytes, *, smoke: bool) -> list[dict]:
    cases = [json.loads(line) for line in data.decode("utf-8-sig").splitlines() if line.strip()]
    if not cases or not all(isinstance(case, dict) for case in cases):
        raise ValueError("Expected D80 JSONL")
    for field in ("id", "family_id"):
        values = [case[field] for case in cases]
        if len(set(values)) != len(cases) or not all(isinstance(key, str) and key for key in values):
            raise ValueError(f"Expected unique nonempty {field} values")
    counts = Counter(case["mode"] for case in cases)
    if not set(counts) <= _MODES or (not smoke and counts != {mode: 10 for mode in _MODES}):
        raise ValueError("D80 must contain ten development families per mode")
    for case in cases:
        if not isinstance(case["question"], str) or not case["question"].strip():
            raise ValueError("Missing development question")
        if not isinstance(case["required_sources"], list) or not all(
            isinstance(source, str) and source.strip() for source in case["required_sources"]
        ):
            raise ValueError("Invalid required_sources")
    return cases


def _source_present(source: str, bundle: EvidenceBundle, doc_ids: set[str]) -> bool:
    if statute := _STATUTE.fullmatch(source):
        law, article, clause, point = statute.groups()
        if (doc_id := f"{law}_D{article}") not in doc_ids:
            return False
        if clause is None:
            return True
        match = next(doc for doc in bundle.evidence if doc.doc_id == doc_id)
        body = "\n\n".join(filter(None, (match.content, match.comparison_content)))
        body = _CLAUSE_LABEL.sub(r"\1\2. ", body)
        return bool(_verbatim_excerpt(body, int(clause), point))
    return source in doc_ids


def _expected_explicit(question: str, mode: ArchetypeMode, retriever, as_of: date) -> list[tuple]:
    """Determine exact references available independently through the legal catalog."""
    annotated = parse_legal_query(question, mode=mode)
    if not annotated.citations or annotated.out_of_corpus_law_mentioned or retriever.legal is None:
        return []
    verified = []
    points = cited_points(annotated)
    for citation in annotated.citations:
        if citation.law_code is None:
            continue
        master = f"{citation.law_code}_D{citation.article_number}"
        clause = citation.clause_number
        for point in points.get((citation.law_code, citation.article_number, clause), ()) or (None,):
            try:
                found = retriever.legal.lookup(
                    master, as_of, clause=str(clause) if clause is not None else None, point=point,
                )
            except ValueError:
                # The labelled reference date is outside the indexed window.
                continue
            if found:
                verified.append((master, clause, point, found["valid_from"]))
    return verified


def score_case(
    retriever: UnifiedRetriever, case: dict, as_of: date,
    pack: Callable[[EvidenceBundle], set[str]] | None = None,
) -> dict:
    mode = ArchetypeMode(case["mode"])
    day = date.fromisoformat(case["as_of"]) if case.get("as_of") else as_of
    question = case["question"]
    start = perf_counter()
    bundle = retriever.retrieve(question, mode=mode, as_of=day, top_k=5)
    milliseconds = (perf_counter() - start) * 1000
    top_five = set(bundle.telemetry["top_k_ids"][:5])
    query_sources = list(dict.fromkeys(case["required_sources"]))
    exact = _expected_explicit(question, mode, retriever, day)
    resolved = {
        (ref["doc_id"], ref["clause_number"], ref["point"], ref["effective_date"])
        for ref in bundle.telemetry["resolved_explicit_refs"]
    }
    packed = pack(bundle) if pack and not bundle.abstain.should_abstain else set() if pack else None
    retrieved = sorted(source for source in query_sources if _source_present(source, bundle, top_five))
    retained = [
        source for source in query_sources if _source_present(source, bundle, packed)
    ] if packed is not None else None
    expected_action = (case.get("oracle") or {}).get("action") or case.get("expected_action") or "answer"
    return {
        "id": case["id"],
        "mode": case["mode"],
        "expected_action": expected_action,
        "required_sources": query_sources,
        "found_at_5": retrieved,
        "retained_in_prompt": retained,
        "top_5": bundle.telemetry["top_k_ids"][:5],
        "required_at_runtime": bundle.telemetry["required_evidence_ids"],
        "exact_expected": len(exact),
        "exact_correct_edition": sum(reference in resolved for reference in exact),
        "should_abstain": bundle.abstain.should_abstain,
        "abstain_reason": bundle.abstain.reason.value,
        "retrieval_ms": round(milliseconds, 3),
        "stage_ms": bundle.telemetry.get("latency_ms", {}),
    }


def _micro_recall(rows: list[dict], found: str, source_select: Callable[[str], bool]) -> dict:
    applicable = [row for row in rows if row[found] is not None]
    gold = sum(sum(source_select(source) for source in row["required_sources"]) for row in applicable)
    hits = sum(sum(source_select(source) for source in row[found]) for row in applicable)
    return {"expected": gold, "found": hits, "rate": hits / gold if gold else None}


def summarize(rows: list[dict]) -> dict:
    elapsed = sorted(row["retrieval_ms"] for row in rows)
    exact_expected = sum(row["exact_expected"] for row in rows)
    exact_found = sum(row["exact_correct_edition"] for row in rows)
    judged = [row for row in rows if row["required_sources"]]
    by_store = {"legal": lambda s: _STATUTE.fullmatch(s) is not None, "academic": lambda s: not _STATUTE.fullmatch(s)}
    answer_cases = [row for row in rows if row["expected_action"] == "answer"]
    return {
        "cases": len(rows),
        "macro_recall_at_5": mean(
            len(row["found_at_5"]) / len(row["required_sources"]) for row in judged
        ) if judged else None,
        "recall_at_5": _micro_recall(rows, "found_at_5", lambda _: True),
        "retrieval_by_store": {key: _micro_recall(rows, "found_at_5", test) for key, test in by_store.items()},
        "prompt_retention": _micro_recall(rows, "retained_in_prompt", lambda _: True),
        "prompt_retention_by_store": {
            key: _micro_recall(rows, "retained_in_prompt", test) for key, test in by_store.items()
        },
        "exact_correct_edition": {
            "expected": exact_expected, "found": exact_found,
            "rate": exact_found / exact_expected if exact_expected else None,
        },
        "retrieval_abstained_answers": sum(row["should_abstain"] for row in answer_cases),
        "answer_cases": len(answer_cases),
        "p95_ms": elapsed[ceil(0.95 * len(elapsed)) - 1] if elapsed else None,
    }


def _digest(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as reader:
        while chunk := reader.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def make_retrieval_prompt_packer(directory: Path) -> Callable[[EvidenceBundle], set[str]]:
    """Conservative diagnostic using the production packer and a short retrieval-only prompt."""
    from VietLawAssist_Cloud_V2.backend.evidence_packing import PackingError, load_qwen_tokenizer, pack_evidence

    tokenizer = load_qwen_tokenizer(directory)

    def pack(bundle: EvidenceBundle) -> set[str]:
        def render(selected: EvidenceBundle) -> list[dict[str, str]]:
            return [
                {"role": "system", "content": "Soạn lời giải Pháp luật đại cương theo các căn cứ được cấp."},
                {"role": "user", "content": f"{selected.query}\\n\\n{selected.formatted_context}"},
            ]

        try:
            return set(pack_evidence(tokenizer, bundle, render=render).kept_ids)
        except PackingError:
            return set()

    return pack


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--db", type=Path, required=True, help="Dated V3 runtime SQLite")
    parser.add_argument("--academic-db", type=Path)
    parser.add_argument("--course-db", type=Path, help="Existing approved curriculum catalog. Read textbook rows only.")
    parser.add_argument("--tokenizer", type=Path, help="Measure retrieval-only prompt retention with the pinned Qwen assets.")
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--arm", choices=("lexical", "dense", "rerank"), default="lexical")
    parser.add_argument("--index", type=Path, help="BGE index pinned to the corpus and encoder")
    parser.add_argument("--build-index", action="store_true", help="Build required index and exit")
    parser.add_argument("--encoder", type=Path, help="Local Hugging Face BGE-M3 snapshot")
    parser.add_argument("--reranker", type=Path, help="Local Hugging Face cross encoder snapshot")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--max-length", type=int, default=256)
    parser.add_argument("--smoke", action="store_true", help="Allow a smaller labelled development subset")
    args = parser.parse_args()
    if args.build_index and not (args.index and args.encoder):
        parser.error("--build-index requires --index and --encoder")
    if not args.build_index and not (args.cases and args.out):
        parser.error("Measurement requires --cases and --out")
    if args.arm != "lexical" and not (args.index and args.encoder):
        parser.error("Dense and reranked arms require --index and --encoder")
    if args.arm == "rerank" and args.reranker is None:
        parser.error("The reranked arm requires --reranker")

    encoder = None
    if args.encoder:
        encoder_path = str(args.encoder.resolve(strict=True))
        encoder = BgeM3Encoder(encoder_path, device=args.device, max_length=args.max_length, batch_size=8)
    with ExitStack() as resources:
        store = resources.enter_context(CorpusStore(args.db))
        if args.build_index:
            lock_path = args.index / "build.json"
            if any((args.index / name).exists() for name in (DenseIndex.EMBEDDINGS_FILE, DenseIndex.META_FILE, "build.json")):
                parser.error("Index output already exists")
            index = DenseIndex.build_from_store(store, encoder, args.index)
            lock_path.write_text(json.dumps({
                "encoder_snapshot": args.encoder.name, "max_length": args.max_length,
                "corpus_sha256": store.corpus_sha256,
                "db_sha256": _digest(args.db),
                "embeddings_sha256": _digest(args.index / DenseIndex.EMBEDDINGS_FILE),
            }, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({"docs": index.doc_count, "index": str(args.index)}))
            return

        stack = {}
        if args.arm != "lexical":
            lock = json.loads((args.index / "build.json").read_text(encoding="utf-8"))
            if (
                lock["encoder_snapshot"] != args.encoder.name or lock["max_length"] != args.max_length
                or lock["db_sha256"] != _digest(args.db)
                or lock["embeddings_sha256"] != _digest(args.index / DenseIndex.EMBEDDINGS_FILE)
            ):
                raise ValueError("Dense index build differs from requested corpus and encoder")
            stack.update(dense_index=DenseIndex.load(args.index, store.corpus_sha256), encoder=encoder)
        if args.arm == "rerank":
            reranker_path = str(args.reranker.resolve(strict=True))
            stack["reranker"] = BgeRerankerV2M3(
                reranker_path, device=args.device, max_length=args.max_length, batch_size=4,
            )
        legal = LegalCorpus(args.db)
        academic = (
            AcademicIndex(args.academic_db, expected_sha256=_digest(args.academic_db))
            if args.academic_db else None
        )
        course_store = resources.enter_context(CorpusStore(args.course_db)) if args.course_db else None
        retriever = UnifiedRetriever(
            RAGPipelineV2(store, **stack), academic=academic, legal=legal, course_store=course_store,
        )
        pack = make_retrieval_prompt_packer(args.tokenizer) if args.tokenizer else None
        case_bytes = args.cases.read_bytes()
        cases = _case_rows(case_bytes, smoke=args.smoke)
        # A single warmup measures steady-state retrieval without model startup time.
        retriever.retrieve("Nguồn của pháp luật là gì?", mode=ArchetypeMode.GENERAL_THEORY, as_of=args.as_of)
        rows = [score_case(retriever, case, args.as_of, pack=pack) for case in cases]
        by_mode: dict[str, list[dict]] = defaultdict(list)
        for row in rows:
            by_mode[row["mode"]].append(row)
        output = {
            "evaluation": "smoke" if args.smoke else "D80",
            "arm": args.arm,
            "mode_input": "labelled",
            "as_of": args.as_of.isoformat(),
            "device": args.device if stack else None,
            "encoder_snapshot": args.encoder.name if args.encoder else None,
            "reranker_snapshot": args.reranker.name if args.reranker else None,
            "max_length": args.max_length if stack else None,
            "cases_sha256": sha256(case_bytes).hexdigest(),
            "legal_sha256": _digest(args.db),
            "retriever_sha256": _digest(Path(__file__).resolve().parents[3] / "VietLawAssist_Cloud_V2/rag/unified.py"),
            "topics_sha256": _digest(Path(__file__).resolve().parents[3] / "VietLawAssist_Cloud_V2/rag/unified_topics.py"),
            "academic_sha256": _digest(args.academic_db) if args.academic_db else None,
            "course_sha256": _digest(args.course_db) if args.course_db else None,
            "prompt_profile": "Qwen retrieval-only, no solver or history" if pack else None,
            "summary": summarize(rows),
            "by_mode": {mode: summarize(items) for mode, items in sorted(by_mode.items())},
            "rows": rows,
        }
        with args.out.open("x", encoding="utf-8") as report:
            json.dump(output, report, ensure_ascii=False, indent=2, allow_nan=False)
            report.write("\n")
        print(json.dumps(output["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()
