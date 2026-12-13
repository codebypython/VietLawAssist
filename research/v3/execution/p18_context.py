"""Compare synthetic evidence at P18 selection, prompt serialization and token accounting."""

from argparse import ArgumentParser
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
from tempfile import TemporaryDirectory


# At the pinned public AWQ revision all four tokenizer files and LICENSE
# have the same Git blob IDs as the Instruct reference. Only config differs.
AWQ_CONFIG = "ec0c1f5f875ad8bc1f78c5140c22dbdde1b55478442ad358e7a4d9ecf947a327"
WORKER_TOKEN_LIMIT = 8192
OUTPUT_TOKENS = 2048
BASELINE_PIN = "fb5c0325c8f10e2661db28199a3e722ba47bb1a8609b5f0f9b24f88f25a9eebb"
TOKENIZER_REPORT_PIN = "b3b7b6a92d9ab10316cd0475a5e5ffea7f4652b22b854d35256c9490cacba3f3"
TOKENIZER_REVISION = "a09a35458c702b33eeacc393d103063234e8bc28"
PACKAGE = "VietLawAssist_Cloud_V2"
SOURCE_DIRS = {"backend", "contracts", "data", "rag", "symbolic"}
CASE_QUERY = "Đây là câu kiểm tra đóng gói với dữ kiện giả."
TOKENIZER_REPORT = "04-execution/artifacts/E04/001/training/qwen-verified.json"
BASELINE_LOCK = "04-execution/artifacts/P0.1/001/baseline-lock.json"
WORKER_MODES = {"--synthetic-frozen", "--synthetic-tokenizer"}


class DiagnosticError(ValueError):
    """The diagnostic cannot attest the input bytes or evidence measurement."""


def sha_bytes(data):
    return sha256(data).hexdigest()


def checked_bytes(path, expected):
    if not isinstance(expected, str) or not re.fullmatch("[0-9a-f]{64}", expected):
        raise DiagnosticError("invalid digest")
    for part in (path, *path.parents):
        info = part.lstat()
        if part.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
            raise DiagnosticError("linked input path")
    if not path.is_file() or path.stat().st_nlink != 1:
        raise DiagnosticError("unexpected input file type")
    data = path.read_bytes()
    if sha_bytes(data) != expected:
        raise DiagnosticError(f"digest mismatch for {path.name}")
    return data


def pinned_copy(source, stage, manifest_files):
    """Copy the pinned Python sources only. Never copy a database or runtime fixture."""
    copied = {}
    for name, expected in sorted(manifest_files.items()):
        posix = PurePosixPath(name)
        if (
            not re.fullmatch(r"VietLawAssist_Cloud_V2(?:/[A-Za-z0-9_]+)+\.py", name)
            or posix.parts[0] != PACKAGE
            or not ((len(posix.parts) == 2 and posix.name in {"__init__.py", "qhpl_roles.py"})
                    or (len(posix.parts) > 2 and posix.parts[1] in SOURCE_DIRS))
        ):
            raise DiagnosticError("invalid Python source path")
        original = source.joinpath(*posix.parts)
        target = stage.joinpath(*posix.parts)
        data = checked_bytes(original, expected)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(data)
        if checked_bytes(target, expected) != data:
            raise DiagnosticError("copy readback differs")
        copied[name] = expected
    return copied


def measure_spans(context, spans):
    evidence = {}
    for key, span in spans.items():
        if not span or context.count(span) > 1:
            raise DiagnosticError(f"ambiguous span for {key}")
        offset = context.find(span)
        evidence[key] = {
            "span_sha256": sha_bytes(span.encode("utf-8")),
            "char_length": len(span),
            "offset": None if offset == -1 else offset,
        }
    return evidence


def fit_budget(prompt_tokens, model_limit, output_tokens):
    if (
        any(type(value) is not int for value in (prompt_tokens, model_limit, output_tokens))
        or prompt_tokens < 0 or not 0 <= output_tokens <= model_limit or model_limit <= 0
    ):
        raise DiagnosticError("invalid token budget")
    limit = model_limit - output_tokens
    return {"limit": limit, "margin": limit - prompt_tokens, "fits": prompt_tokens <= limit}


def _source_inventory(lock):
    return {
        name: digest for name, digest in lock["p18"]["files"].items()
        if name.startswith(PACKAGE + "/") and name.endswith(".py") and (
            len(name.split("/")) == 2 or name.split("/")[1] in SOURCE_DIRS
        )
    }


def _sentinel(fill, length):
    return (fill * (length // len(fill) + 1))[:length]


def _article(factory, index, *, length=40, fill="mẫu thử xám ",
             exact=True, score=0.0, contrast_length=0, warning=None):
    start, stop = (f"VLA_P18_SPAN_{index}_{edge}" for edge in ("START", "END"))
    body = f"{start} {_sentinel(fill, length)} {stop}"
    comparison = (
        f"VLA_P18_COMPARISON_START {_sentinel(fill, contrast_length)} VLA_P18_COMPARISON_END"
        if contrast_length else None
    )
    return factory(
        doc_id=f"SYNTHETIC_{index}", doc_type="article", law_code="SYNTHETIC",
        article_number=index, title=f"Mẫu giả {index}", content=body,
        exact_match=exact, rerank_score=score, effective_date="2026-12-14",
        comparison_content=comparison, deprecation_warning=warning,
    )


def _frozen_candidates(stage):
    sys.path.insert(0, str(stage))
    from VietLawAssist_Cloud_V2.backend import prompts
    from VietLawAssist_Cloud_V2.rag import pipeline

    for module in (prompts, pipeline):
        if not Path(module.__file__).resolve().is_relative_to(stage.resolve()):
            raise DiagnosticError("selected modules did not come from the pinned copy")
    mode = pipeline.ArchetypeMode.QPPL_STRUCTURE
    rag = pipeline.RAGPipelineV2(None)
    art = pipeline.RetrievedDoc
    base = [_article(art, 1), _article(art, 2, contrast_length=35), _article(art, 3, exact=False)]
    cases = [
        ("short_control", base, {1, 2}, [], None),
        ("later_exact_discarded", [
            _article(art, 1, length=6040),
            _article(art, 2, length=350, contrast_length=220),
            _article(art, 3, length=10, exact=False),
        ], {1, 2}, [], None),
        ("first_block_exceeds_char_budget", [
            _article(art, 1, length=6700),
        ], {1}, [], None),
        ("long_warning_outside_estimate", [
            _article(art, 1, length=3000, warning="W" * 450),
            _article(art, 2, length=3100, warning="U" * 450),
        ], {1, 2}, [], None),
        ("matched_chars_plain", [
            _article(art, 1, length=6200, fill="mẫu thử xám "),
        ], {1}, [], None),
        ("matched_chars_token_dense", [
            _article(art, 1, length=6200, fill="🧪"),
        ], {1}, [], None),
        ("history_and_anchor_token_pressure", base, {1, 2}, [
            {"role": "user", "content": _sentinel("🧪", 3700)},
        ], {"status": "VERIFIED", "units": [119, 11, 108], "case_id": "SYNTHETIC"}),
    ]
    payload = []
    for name, docs, required_numbers, history, anchor in cases:
        selected = rag._select_final_evidence(docs, mode, top_k=5, rubric_ids=set())
        before = rag._format_context(docs)
        after = rag._format_context(selected)
        missing_ids = [doc.doc_id for doc in docs if doc.exact_match and doc not in selected]
        bundle = pipeline.EvidenceBundle(
            query=CASE_QUERY, mode=mode, corpus_sha256="0" * 64, evidence=selected,
            abstain=pipeline.AbstainDecision(
                reason="PASS_EVIDENCE",
                should_abstain=False, message_vi="Đo tuần tự hóa với bằng chứng giả.",
            ),
            formatted_context=after,
        )
        messages = prompts.build_messages(
            query=CASE_QUERY, mode=mode, evidence_bundle=bundle, symbolic_anchor=anchor,
            history=history, separate_untrusted_data=True,
        )
        strict_data = json.loads(messages[1]["content"])
        if strict_data["can_cu_truy_xuat"] != after:
            raise DiagnosticError("strict prompt changed the selected evidence")
        if strict_data["ngu_canh_da_xac_minh"] != history or strict_data["ket_qua_bo_giai"] != anchor:
            raise DiagnosticError("strict prompt changed the supplied context or anchor")
        spans = {}
        for doc in docs:
            if doc.article_number not in required_numbers:
                continue
            spans[f"{doc.doc_id}/body"] = doc.content
            if doc.comparison_content:
                spans[f"{doc.doc_id}/comparison"] = doc.comparison_content
        measured = {}
        for key, context in (("candidates", before), ("selected", after),
                             ("serialized", strict_data["can_cu_truy_xuat"])):
            measured[key] = measure_spans(context, spans)
        if any(item["offset"] is None for item in measured["candidates"].values()):
            raise DiagnosticError("synthetic candidate did not contain its required span")
        payload.append({
            "case": name, "candidate_ids": [doc.doc_id for doc in docs],
            "selected_ids": [doc.doc_id for doc in selected], "omitted_exact_ids": missing_ids,
            "char_budget": rag.max_context_chars,
            "candidate_context_chars": len(before), "selected_context_chars": len(after),
            "required_spans": len(spans), "spans": measured, "messages": messages,
        })
    return payload


def tokenizer_files(pins, profile):
    if profile == "awq":
        return {**pins, "config.json": AWQ_CONFIG}
    if profile == "instruct":
        return dict(pins)
    raise DiagnosticError("unknown tokenizer profile")


def _tokenizer_metrics(payload, assets, tokenizer_report, profile):
    from transformers import AutoTokenizer

    locked = json.loads(checked_bytes(tokenizer_report, TOKENIZER_REPORT_PIN))
    if locked["revision"] != TOKENIZER_REVISION or locked["weights_loaded"]:
        raise DiagnosticError("wrong tokenizer proof scope")
    if {key: version(key) for key in locked["versions"]} != locked["versions"]:
        raise DiagnosticError("tokenizer environment differs from the pinned versions")
    if {entry.name for entry in assets.iterdir()} != set(locked["assets"]):
        raise DiagnosticError("unexpected tokenizer asset layout")
    for name, expected in tokenizer_files(locked["assets"], profile).items():
        checked_bytes(assets / name, expected)
    tokenizer = AutoTokenizer.from_pretrained(str(assets), local_files_only=True, trust_remote_code=False)
    if sha_bytes(tokenizer.chat_template.encode("utf-8")) != locked["template_sha256"]:
        raise DiagnosticError("tokenizer chat template digest mismatch")
    for case in payload:
        messages = case.pop("messages")
        serialized = json.loads(messages[1]["content"])["can_cu_truy_xuat"]
        count = len(tokenizer.apply_chat_template(messages, tokenize=True, add_generation_prompt=True))
        role_tokens = {
            msg["role"]: len(tokenizer.encode(msg["content"], add_special_tokens=False))
            for msg in messages
        }
        case["prompt_tokens"] = count
        case["message_content_tokens"] = role_tokens
        case["template_boundary_delta_tokens"] = count - sum(role_tokens.values())
        case["embedded_evidence_tokens_standalone"] = len(tokenizer.encode(serialized, add_special_tokens=False))
        case["worker_budget_model"] = fit_budget(count, WORKER_TOKEN_LIMIT, OUTPUT_TOKENS)
        case["selected_required_spans"] = sum(
            row["offset"] is not None for row in case["spans"]["selected"].values()
        )
        case["prompt_required_spans"] = sum(
            row["offset"] is not None for row in case["spans"]["serialized"].values()
        )
    return payload


def _write_json(path, report):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def worker_environment(scratch):
    keep = ("SystemRoot", "WINDIR", "PATH", "LANG")
    env = {key: os.environ[key] for key in keep if key in os.environ}
    env.update(HOME=str(scratch), USERPROFILE=str(scratch), TEMP=str(scratch), TMP=str(scratch),
               HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", CUDA_VISIBLE_DEVICES="-1",
               VIETLAW_AUTO_SPAWN_DAEMON="0", HF_HUB_DISABLE_TELEMETRY="1")
    return env


def verify_stage(stage, pins):
    found = set()
    for path in stage.rglob("*"):
        if path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & 0x400:
            raise DiagnosticError("linked stage member")
        if not path.is_dir():
            found.add(path.relative_to(stage).as_posix())
    if found != set(pins):
        raise DiagnosticError("stage inventory differs")
    for name, pin in pins.items():
        checked_bytes(stage / name, pin)


def _offline(event, args):
    if event in {"socket.connect", "socket.sendto", "socket.getaddrinfo",
                 "socket.gethostbyname", "socket.bind", "os.system", "subprocess.Popen"}:
        raise PermissionError("network and nested processes disabled")


def _run_worker(python, *arguments):
    scratch = Path(arguments[1]).absolute().parent
    subprocess.run(
        [str(python), "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()), *map(str, arguments)],
        check=True, cwd=scratch, env=worker_environment(scratch), timeout=90,
    )


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in WORKER_MODES:
        sys.addaudithook(_offline)
        if argv[0] == "--synthetic-frozen":
            _, stage, target, baseline = argv
            pins = _source_inventory(json.loads(checked_bytes(Path(baseline), BASELINE_PIN)))
            verify_stage(Path(stage), pins)
            _write_json(Path(target), _frozen_candidates(Path(stage)))
        else:
            _, frozen, assets, lock, target, profile = argv
            payload = json.loads(Path(frozen).read_bytes())
            _write_json(Path(target), _tokenizer_metrics(payload, Path(assets), Path(lock), profile))
        return
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--tokenizer-python", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--awq-assets", type=Path, help="local public AWQ tokenizer directory")
    args = parser.parse_args(argv)
    for key, expected in (("HF_HUB_OFFLINE", "1"), ("TRANSFORMERS_OFFLINE", "1"), ("CUDA_VISIBLE_DEVICES", "-1")):
        if os.environ.get(key) != expected:
            raise DiagnosticError("set CPU-only and Hugging Face offline flags")
    args.root = args.root.absolute()
    report_root = args.root / "04-execution/artifacts/diagnostics/001/context"
    if args.output.parent.resolve() != report_root.resolve() or args.output.exists():
        raise DiagnosticError("report path must be a new file in the diagnostic context directory")
    lock = json.loads(checked_bytes(args.root / BASELINE_LOCK, BASELINE_PIN))
    worker = lock["p18"]["worker"]
    if (worker["max_model_len"], worker["max_output_tokens"]) != (WORKER_TOKEN_LIMIT, OUTPUT_TOKENS):
        raise DiagnosticError("worker intent differs from the pinned budget")
    tokenizer_report = args.root / TOKENIZER_REPORT
    profile = "awq" if args.awq_assets else "instruct"
    assets = (args.awq_assets or tokenizer_report.parent / "qwen-tokenizer-assets").absolute()
    with TemporaryDirectory(dir=report_root, prefix="p18-packing-") as scratch_root:
        scratch = Path(scratch_root)
        stage, frozen, metrics = (scratch / name for name in ("frozen", "prompt.json", "metrics.json"))
        sources = pinned_copy(args.root / "rebuilt-v18/webroot", stage, _source_inventory(lock))
        if len(sources) < 10:
            raise DiagnosticError("P18 source inventory is incomplete")
        _run_worker(sys.executable, "--synthetic-frozen", stage, frozen, args.root / BASELINE_LOCK)
        _run_worker(args.tokenizer_python, "--synthetic-tokenizer", frozen, assets, tokenizer_report, metrics, profile)
        cases = json.loads(metrics.read_bytes())
    _write_json(args.output, {
        "scope": "SYNTHETIC_FROZEN_SOURCE_CONTEXT_PACKING_ONLY",
        "frozen_git": lock["p18"]["git_sha"], "baseline_lock_sha256": BASELINE_PIN,
        "bundle_sha256": lock["p18"]["bundle_sha256"],
        "source_files": sources, "public_instruct_tokenizer_revision": TOKENIZER_REVISION,
        "tokenizer_proof_sha256": TOKENIZER_REPORT_PIN,
        "tokenizer_profile": profile,
        "tokenizer_revision": worker["revision"] if args.awq_assets else TOKENIZER_REVISION,
        "asset_sha256": tokenizer_files(
            json.loads(checked_bytes(tokenizer_report, TOKENIZER_REPORT_PIN))["assets"], profile
        ),
        "worker_model": worker["model"], "worker_revision": worker["revision"],
        "max_model_len": WORKER_TOKEN_LIMIT, "requested_output_tokens": OUTPUT_TOKENS,
        "cases": cases,
        "limits": [
            "Invokes the frozen final selector and strict prompt serializer on invented candidates.",
            "Local public assets only. Live serving versions and worker-specific preprocessing remain unverified.",
            "Omitted exact evidence can reach the missing-citation gate, which was outside this measurement.",
            "Token overflow flags refer to the configured reservation. No request was made to the serving runtime.",
        ],
    })
    print(args.output)


if __name__ == "__main__":
    main()
