"""Collect one D80 variant per process, with disjoint rehearsal and Modal entry points."""
from __future__ import annotations

import argparse
from collections import Counter
import asyncio
from decimal import Decimal
from pathlib import Path
import os
import subprocess
import time
from unicodedata import normalize
from uuid import uuid4

from . import dev_matrix as matrix, dev_trace, dev_worker as worker, modal_p18, stage_bundle
from .dev_matrix import digest, require
from .dev_release import json_bytes
from .judge_schema import Prediction, strict_json

DISPATCH = "b288c8b4faa2a3cbdc35a47834808c99e7a7a26aa417db3769e5b552549a5f77"
SCORING = "904e18f02b567d74a25cc57b71ff02ac487561a24b59a4e60bed3379e951dea8"
INVENTORY = "731a4fc1515257d872f354e8d81947df10712758447f70ec344891fbb6dcef52"
DIRECT = ("C0", "C1", "Oracle")
RECIPES = {"C3": "SFT", "C4": "RAFT-SFT"}
HERE = Path(__file__).resolve().parent


def pin(value):
    return digest(json_bytes(value))


def source(name):
    return digest((HERE / (name + ".py")).read_bytes().replace(b"\r\n", b"\n"))


def save(root, name, raw):
    with (root / name).open("xb") as stream:
        stream.write(raw)
    return digest(raw)


def check_baseline(root, cases):
    """The pinned P18 runner must have completed before spending on another arm."""
    artifacts = {name: matrix.pin_evidence(path) for name, path in matrix.p18_artifacts(root).items()}
    report, rows, identity = matrix.baseline_run(root, artifacts, cases, DISPATCH, receipts_root=root.parent)
    predictions = matrix.table(matrix.read(root, "judge-predictions.jsonl", report["judge_predictions_sha256"]),
                               context="P18")
    require(predictions.keys() == cases.keys() and all(
        predictions[k] == matrix.p18_baseline.judge_prediction(r, revision=identity["revision"])
        for k, r in rows.items()), "P18 predictions differ from recorded SSE")
    return artifacts


def validate_direct(row, case, arm, system_pin):
    messages = row["messages"]
    context = row["context"]
    require(row["id"] == case["id"] and row["family_id"] == case["family_id"]
            and isinstance(context, list) and len(context) <= 5
            and all(set(c) == {"text", "doc_id"} and c["text"].strip() for c in context)
            and (arm != "C0" or not context)
            and type(row["prompt_tokens"]) is int and type(row["evidence_tokens"]) is int
            and row["max_tokens"] == worker.MAX_OUTPUT and 0 < row["prompt_tokens"] <= 6144
            and 0 <= row["evidence_tokens"] <= 3072, "Invalid D80 direct input")
    worker.validate_request(str(uuid4()), 1, messages, row["max_tokens"], 3407)
    expected = {"cau_hoi": case["question"], "ngay_ap_dung": case["as_of"],
                "can_cu_truy_xuat": "\n\n---\n\n".join(c["text"] for c in context)}
    require([m["role"] for m in messages] == ["system", "user"]
            and digest(messages[0]["content"].encode()) == system_pin
            and strict_json(messages[1]["content"]) == expected, "Prompt differs from the pinned question")


def prepared(root, receipt_pin, package_pin, cases, arm):
    receipt = matrix.object_at(root, "receipt.json", receipt_pin)
    require(receipt["package_manifest_sha256"] == package_pin
            and receipt["dispatch_sha256"] == DISPATCH and receipt["scoring_sha256"] == SCORING
            and receipt["source_sha256"] == source("dev_inputs")
            and receipt["tokenizer_revision"] == worker.REVISION, "Prepared inputs differ from D80")
    rows = matrix.table(matrix.read(root, arm + ".jsonl", receipt["arms"][arm]["bytes_sha256"]), context=arm)
    require(rows.keys() == {case["id"] for case in cases}, "Incomplete arm")
    for case in cases:
        validate_direct(rows[case["id"]], case, arm, receipt["system_prompt_sha256"])
    return rows, receipt["system_prompt_sha256"]


def expected_pins(inventory, adapter=None):
    files = inventory["files"]
    adapter = adapter or {}
    return {
        "observed_revision": worker.REVISION, "precision": worker.PRECISION,
        "observed_adapter_sha256": adapter.get("adapter_sha256"),
        "observed_adapter_config_sha256": adapter.get("adapter_config_sha256"),
        "base_weights_sha256": digest(worker.canonical({k: v for k, v in files.items() if k not in worker.TOKENIZER})),
        "tokenizer_sha256": digest(worker.canonical({k: files[k] for k in worker.TOKENIZER})),
        "decoding_sha256": digest(worker.canonical({"sampling": worker.DECODING, "max_output": worker.MAX_OUTPUT})),
    }


def validate_identity(identity, expected):
    require(all(identity[k] == v for k, v in expected.items())
            and matrix.PIN.fullmatch(identity["software_sha256"]) is not None
            and worker.TASK.fullmatch(identity["worker_container_id"]) is not None,
            "Unexpected Modal worker identity")


class Session:
    """Keep model provenance for each attempt. A missing RPC receipt invalidates the run."""

    def __init__(self, identity, seed, invoke):
        self.identity = identity
        self.seed = seed
        self.invoke = invoke
        self.calls = {}

    @property
    def simulation(self):
        return self.invoke is None

    @classmethod
    def offline(cls, arm, seed):
        fake = {key + "_sha256": pin("offline:" + key)
                for key in ("software", "base_weights", "tokenizer", "decoding")}
        return cls({**fake, "worker_container_id": None, "observed_revision": None,
                    "observed_adapter_sha256": None, "observed_adapter_config_sha256": None,
                    "precision": "offline"}, seed, None)

    def generate(self, request_id, attempt, messages, max_tokens):
        worker.validate_request(request_id, attempt, messages, max_tokens, self.seed)
        require(len(self.calls.get(request_id, [])) + 1 == attempt, "Duplicate or unordered model attempt")
        start = time.monotonic()
        if self.simulation:
            text = "Lời đáp giả cho thí nghiệm. Không dùng nội dung này để giải bài."
            result = {"text": text, "finish_reason": "stop", "prompt_tokens": None, "generated_tokens": None}
        else:
            result = self.invoke(request_id, attempt, messages, max_tokens, self.seed)
            require(isinstance(result, dict) and all(result.get(k) == v and k in result
                    for k, v in self.identity.items()) and result["request_id"] == request_id
                    and type(result["attempt"]) is int and result["attempt"] == attempt
                    and type(result["seed"]) is int and result["seed"] == self.seed
                    and type(result["prompt_tokens"]) is int and 0 < result["prompt_tokens"] <= 8192 - max_tokens
                    and type(result["generated_tokens"]) is int and 0 <= result["generated_tokens"] <= max_tokens
                    and result["finish_reason"] in ("stop", "length", "abort")
                    and isinstance(result["text"], str), "Unverified generation receipt")
        self.calls.setdefault(request_id, []).append({
            "attempt": attempt, "prompt_sha256": digest(worker.canonical(messages)),
            "max_tokens": max_tokens, "text_sha256": digest(result["text"].encode()),
            "prompt_tokens": result["prompt_tokens"], "generated_tokens": result["generated_tokens"],
            "finish_reason": result["finish_reason"], "elapsed_ms": round(1000 * (time.monotonic() - start), 3),
        })
        return result["text"], None if result["finish_reason"] == "abort" else result["finish_reason"]


def direct_traces(cases, inputs, session):
    for case in cases:
        row = inputs[case["id"]]
        rid = str(uuid4())
        text, finish = session.generate(rid, 1, row["messages"], row["max_tokens"])
        if not session.simulation:
            require(session.calls[rid][0]["prompt_tokens"] == row["prompt_tokens"], "Tokenizer mismatch")
        yield {
            "id": case["id"], "family_id": case["family_id"], "mode": case["mode"], "as_of": case["as_of"],
            "request_id": rid, "predicted_mode": None, "model_attempts": 1, "model_eligible": True,
            "context": strict_json(row["messages"][1]["content"])["can_cu_truy_xuat"], "solver_result": None,
            "input_issue": row["input_issue"], "http": None, "error": None if finish else "abort",
            "status": finish or "abort", "draft": text.strip() or None, "repair": None,
            "final": text.strip() if finish else None, "answer_source": "llm" if finish and text.strip() else None,
        }


def prediction(row, stage):
    answer = row[stage]
    if not answer and stage != "final":
        return None
    source_name = {"draft": "llm", "repair": "llm_repaired"}.get(stage, row.get("answer_source"))
    action = {"scope_greeting": "greet", "model_identity": "greet", "scope_abstain": "refuse",
              "evidence_only": "limit", "retrieval_abstain": "limit",
              "clarification": "clarify", "missing_context": "clarify"}.get(source_name)
    model = Prediction(
        id=row["id"], answer=normalize("NFC", answer or ""), as_of=row["as_of"], mode=row["predicted_mode"],
        action=action, answer_source=source_name, model_revision=worker.REVISION,
        model_eligible=row.get("model_eligible"), model_attempted=bool(row["model_attempts"]),
        citations=row.get("citations", []) if stage == "final" else [],
    )
    return model.model_dump(mode="json")


def runtime(arm, manifest, session, system_pin=None):
    direct = arm in DIRECT
    files = manifest["files"]
    modules = {k: v["sha256"] for k, v in files.items() if k.endswith(".py")}
    def component(*names):
        selected = {k: v for k, v in modules.items() if Path(k).stem in names}
        require(len(selected) >= len(names), "Missing staged module")
        return pin(selected)
    postcheck_modules = ("app", "model_review", "quotation_check", "v3_chat")
    if any(Path(path).stem == "fault_review" for path in modules):
        postcheck_modules += ("fault_review",)
    ident = session.identity
    return {
        "arm": arm, "repository": worker.REPOSITORY, "revision": worker.REVISION, "seed": session.seed,
        "dispatch_sha256": DISPATCH, "precision": ident["precision"],
        "origin": "offline" if session.simulation else "modal_l4",
        "workspace": None if session.simulation else worker.WORKSPACE,
        "environment": None if session.simulation else worker.ENVIRONMENT,
        "rag": arm != "C0", "postcheck": not direct, "training_recipe": RECIPES.get(arm),
        "adapter_sha256": ident["observed_adapter_sha256"],
        **{k + "_sha256": ident[k + "_sha256"] for k in ("base_weights", "tokenizer", "software", "decoding")},
        "corpus_sha256": pin(None if arm == "C0" else manifest["corpora"]),
        "solver_sha256": pin(None if direct else modules),
        "prompt_sha256": system_pin if direct else component("app", "prompts", "evidence_packing", "v3_chat"),
        "postcheck_sha256": pin(None) if direct else component(*postcheck_modules),
    }


def write_results(root, lock, cases, traces, session):
    require(lock["origin"] == ("offline" if session.simulation else "modal_l4"), "Wrong collection origin")
    files = {"runtime": save(root, "runtime.json", json_bytes(lock))}
    stages = {stage: [] for stage in matrix.STAGES}
    observed = []
    ids = set()
    def append(name, item, first):
        with (root / name).open("xb" if first else "ab") as stream:
            stream.write(json_bytes(item))

    for case, row in zip(cases, traces, strict=True):
        require(all(row[key] == case[key] for key in ("id", "family_id", "mode", "as_of")),
                "Wrong D80 projection")
        rid = row["request_id"]
        require(rid not in ids and matrix.ID.fullmatch(rid), "Invalid request identity")
        ids.add(rid)
        calls = session.calls.get(rid, [])
        require(len(calls) == row["model_attempts"] and len(calls) <= (1 if lock["arm"] in DIRECT else 2)
                and (not row["draft"] or calls) and (not row["repair"] or (row["draft"] and len(calls) == 2)),
                f"Unverified model attempt case={row['id']} calls={len(calls)} "
                f"attempts={row['model_attempts']} draft={bool(row['draft'])} repair={bool(row['repair'])}")
        if "attempt_receipts" in row:
            require([r["prompt_sha256"] for r in row["attempt_receipts"]] == [c["prompt_sha256"] for c in calls],
                    "Trace and worker prompts differ")
        diagnostics = row.get("attempt_diagnostics")
        if diagnostics is not None:
            calls = matrix.bind_attempt_capture(calls, diagnostics)
        obs = {k: row.get(k) for k in ("id", "family_id", "mode", "as_of", "request_id", "http", "status",
                                        "error", "model_eligible", "answer_source", "predicted_mode", "input_issue")}
        obs.update(origin=lock["origin"], simulation=session.simulation, runtime_sha256=files["runtime"],
                   question_sha256=digest(case["question"].encode()), context_sha256=pin(row["context"]),
                   solver_result_sha256=pin(row["solver_result"]), model_attempts=len(calls), attempts=calls,
                   draft=bool(row["draft"]), repair=bool(row["repair"]))
        if diagnostics is not None:
            obs["attempt_capture"] = dev_trace.ATTEMPT_CAPTURE
        for key in ("worker_container_id", "observed_revision", "observed_adapter_sha256",
                    "observed_adapter_config_sha256"):
            obs[key] = session.identity[key] if calls else None
        for stage in matrix.STAGES:
            pred = prediction(row, stage)
            if pred is not None:
                obs[stage + "_sha256"] = pin(pred)
                append(stage + ".predictions.jsonl", pred, not stages[stage])
                stages[stage].append(pred)
        # Commit the observation last. On interruption there is no collection.json.
        append("observations.jsonl", obs, not observed)
        observed.append(obs)
    require(set(session.calls) <= ids, "Extra worker attempt")
    files["observations"] = digest((root / "observations.jsonl").read_bytes())
    for stage, predictions in stages.items():
        files[stage] = ({"predictions": digest((root / (stage + ".predictions.jsonl")).read_bytes())}
                        if predictions else None)
    return {
        "arm": lock["arm"], "simulation": session.simulation, "acceptance_evidence": False, "files": files,
        **({"attempt_capture": dev_trace.ATTEMPT_CAPTURE}
           if all(row.get("attempt_capture") == dev_trace.ATTEMPT_CAPTURE for row in observed) else {}),
        "cases": len(observed), "stages": {k: len(v) for k, v in stages.items()},
        "http": dict(Counter(str(row["http"]) for row in observed)),
        "attempts": sum(row["model_attempts"] for row in observed),
        "eligible": sum(row["model_eligible"] is True for row in observed),
        "eligible_without_attempt": sum(row["model_eligible"] is True and not row["model_attempts"]
                                        for row in observed),
        "sources": dict(Counter(str(row["answer_source"]) for row in observed)),
    }


MIN_OPERATING_SECONDS = worker.STARTUP_TIMEOUT + worker.REQUEST_TIMEOUT + modal_p18.CLEANUP_SECONDS


def validate_max_lease_seconds(value):
    require(type(value) is int and MIN_OPERATING_SECONDS < value <= worker.MAX_LEASE,
            f"D80 max lease must be an integer in {MIN_OPERATING_SECONDS + 1}..{worker.MAX_LEASE} seconds")
    return value


def parse_max_lease_seconds(value):
    try:
        return validate_max_lease_seconds(int(value))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def lease_seconds(used, credits, *, max_seconds=None):
    spent = modal_p18.usd(str(used))
    if spent >= modal_p18.STOP_USD:
        raise ValueError("Spending stop threshold reached for research")
    ceiling = worker.MAX_LEASE
    spending_limit = modal_p18.CAP_USD
    if max_seconds is not None:
        ceiling = validate_max_lease_seconds(max_seconds)
        # Keep the opt-in reservation below the admission threshold at the current meter.
        spending_limit = modal_p18.STOP_USD
    # BF16 generations are sequential. Reserve for one L4, CPU, memory, image and cleanup.
    allowance = min(modal_p18.usd(credits), spending_limit - spent) - Decimal("0.25")
    seconds = min(ceiling, int(allowance * 3600 / Decimal("1.10")))
    require(seconds > MIN_OPERATING_SECONDS, "Insufficient budget for the worker startup and shutdown")
    return seconds


def adapter_options(args):
    if args.arm not in RECIPES:
        require(args.adapter_receipt is None and args.adapter_pin is None, "Base cannot use an adapter")
        return {}
    require(args.adapter_receipt is not None and args.adapter_pin, "A pinned Kaggle adapter is required")
    # Training uses checkout modules. A separate interpreter keeps them out of the staged backend.
    import sys
    script = (
        "from research.v3.unified.dev_adapter import verify_adapter_receipt; "
        "from pathlib import Path; import sys, json; "
        "data=verify_adapter_receipt(Path(sys.argv[1]),sys.argv[2],arm=sys.argv[3],seed=int(sys.argv[4])); "
        "print(json.dumps(data,allow_nan=False))"
    )
    result = subprocess.run([sys.executable, "-B", "-c", script, str(args.adapter_receipt.resolve()),
                             args.adapter_pin, args.arm, str(args.seed)], capture_output=True, timeout=90)
    require(result.returncode == 0, "Invalid Kaggle adapter or missing verification dependency")
    receipt = strict_json(result.stdout.decode("utf8"))
    return {"adapter_dir": args.adapter_receipt.parent.resolve(), "adapter_sha256": receipt["adapter_sha256"],
            "adapter_config_sha256": receipt["adapter_config_sha256"]}


POLL_DELAY = 1


async def confirm_close(app, workspace, root, receipt, attached, failure):
    app_id = app.app_id
    name = receipt["app"]
    closed = {"app": name, "app_id": app_id, "attached": attached, "failure": failure,
              "workspace": workspace.name, "environment": worker.ENVIRONMENT,
              "owner_tag": receipt["owner_tag"], "stop_confirmed": False, "stop_status": "unconfirmed",
              "tasks": None, "metered_start": receipt["metered_start"], "billing_status": "read_failed",
              "metered_at_close_subject_to_lag": None, "metered_delta_subject_to_lag": None}
    try:
        async with asyncio.timeout(42):
            if app_id:
                try:
                    async with asyncio.timeout(8):
                        await app.stop.aio()
                except Exception:
                    pass  # A lost response must still be confirmed against provider state.
                for _ in range(4):
                    records = await asyncio.to_thread(modal_p18.list_research_apps)
                    matches = modal_p18.find_apps(records, name)
                    if (len(matches) == 1 and matches[0]["app_id"] == app_id
                            and modal_p18.is_stopped(matches[0])):
                        closed.update(stop_confirmed=True, stop_status="stopped", tasks=0)
                        break
                    await asyncio.sleep(POLL_DELAY)
    except Exception:
        closed["stop_status"] = "provider_check_failed"
    try:
        async with asyncio.timeout(12):
            end = modal_p18.usd(str((await workspace.billing.summary.aio()).metered_cost))
        start = modal_p18.usd(receipt["metered_start"])
        closed["metered_at_close_subject_to_lag"] = str(end)
        if end < start:
            closed["billing_status"] = "metered_decreased"
        else:
            closed["metered_delta_subject_to_lag"] = str(end - start)
            closed["billing_status"] = "review_required" if end >= modal_p18.STOP_USD else "recorded"
    except Exception:
        closed["billing_status"] = "read_failed"
    closed["time_unix"] = int(time.time())
    closed["operator_check_required"] = (
        not closed["stop_confirmed"] or closed["billing_status"] != "recorded"
        or closed["time_unix"] > receipt["expires_at_unix"]
    )
    save(root, "close.json", json_bytes(closed))
    return closed


async def live_run(root, inventory, seed, credits, adapter, collect, *, max_lease_seconds=None,
                   limit_worker_resources=False):
    modal_p18.validate_workspace(os.getenv("MODAL_PROFILE"), os.getenv("MODAL_ENVIRONMENT"))
    expected = expected_pins(worker.read_inventory(inventory, INVENTORY), adapter)
    import modal
    workspace = modal.Workspace.from_context()
    async with asyncio.timeout(25):
        await workspace.hydrate.aio()
        modal_p18.validate_workspace(workspace.name, worker.ENVIRONMENT)
        records = await asyncio.to_thread(modal_p18.list_research_apps)
        require(all(modal_p18.is_stopped(row) for row in records), "Research app still active")
        cost = modal_p18.usd(str((await workspace.billing.summary.aio()).metered_cost))
    seconds = lease_seconds(cost, credits, max_seconds=max_lease_seconds)
    # Bound controller time even if the launcher's wall clock moves backwards.
    loop = asyncio.get_running_loop()
    deadline = loop.time() + seconds - modal_p18.CLEANUP_SECONDS
    expires = int(time.time()) + seconds
    owner = uuid4().hex
    name = "vietlaw-d80-research-" + owner
    app = modal.App(name, include_source=False, tags={"vietlaw-d80-run": owner})
    cls = worker.register(app, modal, inventory_path=inventory, inventory_sha256=INVENTORY,
                          expires=expires, limit_worker_resources=limit_worker_resources, **adapter)
    reservation = {"app": name, "workspace": workspace.name, "environment": worker.ENVIRONMENT,
                   "expires_at_unix": expires, "metered_start": str(cost), "checked_credits": credits,
                   "owner_tag": owner, "inventory_sha256": INVENTORY, "seconds": seconds, "expected": expected}
    if max_lease_seconds is not None:
        reservation["max_lease_seconds"] = max_lease_seconds
    if limit_worker_resources:
        reservation["worker_limits"] = {"cpu_cores": worker.CPU_CORES, "memory_mib": worker.MEMORY_MIB}
    save(root, "reservation.json", json_bytes(reservation))
    started = False
    failure = "collection_failed"
    try:
        wall_remaining = expires - time.time() - modal_p18.CLEANUP_SECONDS
        if min(wall_remaining, deadline - loop.time()) < worker.STARTUP_TIMEOUT + worker.REQUEST_TIMEOUT:
            raise TimeoutError("D80 research lease cannot cover startup after registration")
        async with asyncio.timeout_at(min(deadline, loop.time() + wall_remaining)):
            async with app.run.aio(detach=False, environment_name=worker.ENVIRONMENT):
                started = True
                remote = cls()
                worker.lease(expires, worker.STARTUP_TIMEOUT + worker.REQUEST_TIMEOUT + modal_p18.CLEANUP_SECONDS)
                async with asyncio.timeout(worker.STARTUP_TIMEOUT + 15):
                    identity = await remote.identity.remote.aio()
                validate_identity(identity, expected)
                save(root, "identity.json", json_bytes({"app_id": app.app_id, **identity}))

                def invoke(*args):
                    if deadline - loop.time() < worker.REQUEST_TIMEOUT:
                        raise TimeoutError("D80 research lease cannot cover another model request")
                    worker.lease(expires, worker.REQUEST_TIMEOUT + modal_p18.CLEANUP_SECONDS)
                    call = asyncio.run_coroutine_threadsafe(remote.generate.remote.aio(*args), loop)
                    try:
                        return call.result(timeout=worker.REQUEST_TIMEOUT + 10)
                    finally:
                        call.cancel()

                report = await asyncio.to_thread(collect, Session(identity, seed, invoke))
        failure = None
    except TimeoutError:
        failure = "lease_or_rpc_timeout"
        raise
    finally:
        close = await confirm_close(app, workspace, root, reservation, started, failure)
    require(not close["operator_check_required"], "Unconfirmed provider state or budget. Check close.json")
    return report


def parse(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = cli.add_subparsers(dest="action", required=True)
    for name in ("offline", "live"):
        p = actions.add_parser(name, allow_abbrev=False)
        p.add_argument("--home", required=True, type=Path)
        p.add_argument("--package", required=True, type=Path)
        p.add_argument("--manifest-sha256", required=True)
        p.add_argument("--arm", required=True, choices=(*DIRECT, "C2", "C3", "C4"))
        p.add_argument("--seed", type=int, choices=sorted(worker.SEEDS), default=3407)
        p.add_argument("--inputs", type=Path)
        p.add_argument("--inputs-sha256")
        p.add_argument("--output", required=True, type=Path)
        if name == "live":
            p.add_argument("--inventory", type=Path, required=True)
            p.add_argument("--credits-left", required=True)
            p.add_argument("--max-lease-seconds", type=parse_max_lease_seconds,
                           help="Wall-time cap including the shutdown reserve. Keep credits-left at the checked balance.")
            p.add_argument("--limit-worker-resources", action="store_true",
                           help=f"Set worker CPU and RAM limits to {worker.CPU_CORES} cores and {worker.MEMORY_MIB} MiB.")
            p.add_argument("--p18-results", type=Path, required=True)
            p.add_argument("--adapter-receipt", type=Path)
            p.add_argument("--adapter-pin")
    return cli.parse_args(argv)


def execute(args):
    arm, package_pin = args.arm, args.manifest_sha256
    manifest = stage_bundle.verify(args.package, package_pin)
    require(manifest["source"]["worktree_dirty"] is False
            and manifest["model"]["expected_revision"] == worker.REVISION, "Unexpected package revision")
    home = args.home / "unified"
    cohort = matrix.roster(matrix.read(home / "dev", "d80.jsonl", DISPATCH),
                           matrix.read(home / "regrade-legal-final-003", "d80_scoring_errata_3.jsonl", SCORING))
    cases = dev_trace.validate_cases([c.model_dump(mode="json", include=dev_trace.DISPATCH_FIELDS)
                                      for c in cohort.values()])
    baseline = system = inputs = None
    if arm in DIRECT:
        require(args.inputs and args.inputs_sha256, "Pinned inputs required for this arm")
        inputs, system = prepared(args.inputs, args.inputs_sha256, package_pin, cases, arm)
    else:
        require(args.inputs is None and args.inputs_sha256 is None, "Pack prompts in the staged backend")
    if args.action == "live":
        baseline = check_baseline(args.p18_results, cohort)
        adapter = adapter_options(args)
        worker.read_inventory(args.inventory, INVENTORY)
    else:
        require(args.action == "offline", "Unknown execution mode")
    del cohort
    repo = HERE.parents[2]
    git = lambda *options: subprocess.check_output(["git", *options], cwd=repo, text=True).strip()
    provenance = {"package_sha256": package_pin, "package_git": manifest["source"]["git_revision"],
                  "scoring_sha256": SCORING, "dispatch_sha256": DISPATCH, "seed": args.seed,
                  "git": git("rev-parse", "HEAD"), "worktree_dirty": bool(git("status", "--porcelain")),
                  "sources": {k: source(k) for k in ("dev_matrix", "dev_trace", "dev_worker",
                              "dev_collect", "dev_adapter", "dev_inputs", "modal_p18", "stage_bundle")},
                  "inputs_sha256": args.inputs_sha256, "p18": baseline,
                  "adapter_receipt_sha256": getattr(args, "adapter_pin", None)}
    args.output.mkdir(parents=True, exist_ok=False)
    save(args.output, "provenance.json", json_bytes(provenance))

    def collect(session):
        cfg = runtime(arm, manifest, session, system)
        if arm in DIRECT:
            rows = direct_traces(cases, inputs, session)
        else:
            rows = dev_trace.iter_traces(args.package, package_pin, cases, session.generate,
                                         model_revision=worker.REVISION, adapter_id=cfg["adapter_sha256"])
        try:
            return write_results(args.output, cfg, cases, rows, session)
        finally:
            rows.close()

    if args.action == "live":
        report = asyncio.run(live_run(
            args.output, args.inventory, args.seed, args.credits_left, adapter, collect,
            max_lease_seconds=args.max_lease_seconds, limit_worker_resources=args.limit_worker_resources,
        ))
    else:
        report = collect(Session.offline(arm, args.seed))
    stage_bundle.verify(args.package, package_pin)
    report.update(provenance_sha256=pin(provenance), seed=args.seed, oracle_diagnostic_only=arm == "Oracle")
    if args.action == "live":
        report["modal"] = {f: digest((args.output / f).read_bytes()) for f in
                           ("reservation.json", "identity.json", "close.json")}
    return save(args.output, "collection.json", json_bytes(report)), report


def main():
    checksum, report = execute(parse())
    print(json_bytes({"collection_sha256": checksum, **report}).decode(), end="")


if __name__ == "__main__":
    main()
