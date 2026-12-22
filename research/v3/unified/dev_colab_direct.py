"""Bind each C0/C1 direct Colab output to its original D80 prompt and worker."""
from collections import Counter
from io import BytesIO
from pathlib import PurePosixPath
import stat
from zipfile import BadZipFile, ZipFile

from . import dev_collect, dev_matrix as matrix, dev_worker
from .judge_schema import Prediction


ARMS = ("C0", "C1")
PACKET_FILES = {"packet.zip": "packet_zip_sha256"}
_PACKET_LIMIT = 16 * 1024 * 1024
_PRED_FILES = {"draft.predictions.jsonl", "final.predictions.jsonl"}
_RESULT_FILES = {"collection.json", "identity.json", "runtime.json", "worker.log", "observations.jsonl", *_PRED_FILES}
_NOT_ADAPTER = {"adapter_sha256": None, "adapter_config_sha256": None}


def _valid_member(entry):
    name = entry.filename
    path = PurePosixPath(name)
    return (name == path.as_posix() and not path.is_absolute() and ".." not in path.parts
            and "\\" not in name and ":" not in name and not entry.is_dir() and not entry.flag_bits & 1
            and stat.S_IFMT(entry.external_attr >> 16) in (0, stat.S_IFREG)
            and 0 < entry.file_size <= _PACKET_LIMIT)


def _packet(folder, pins, proof, arm, plan, stage, control, dispatch, cohort, cases, prepared):
    from .dev_colab import _obj

    packet_bytes = matrix.read(folder, "packet.json", pins["packet_sha256"])
    packet = _obj(packet_bytes)
    files = packet["files"]
    required = {"colab_worker.py", "colab_gateway.py", "dispatch.jsonl", "inventory.json", "gateway-lock.txt",
                "inference-lock.txt", "C0.jsonl", "C1.jsonl"}
    matrix.require(packet["schema"] == "vla-colab-d80-packet/1" and packet["group"] == "controls"
                   and packet["arms"] == list(ARMS) and packet["acceptance_evidence"] is False
                   and packet["stage_sha256"] == plan["stage_manifest_sha256"]
                   and packet["git"] == plan["stage_git_revision"]
                   and packet["prepared_receipt_sha256"] == plan["direct_inputs_sha256"]
                   and packet["system_prompt_sha256"] == prepared["system_prompt_sha256"]
                   and packet["corpora"] == stage["corpora"] and packet["source_dispatch_sha256"] == dispatch
                   and packet["scoring_sha256"] == cohort and packet["inventory_sha256"] == dev_collect.INVENTORY
                   and packet["seed"] == 3407 and required <= files.keys()
                   and not any(name.startswith("adapter/") or name == "Oracle.jsonl" for name in files),
                   f"{arm}: direct packet differs from pinned clean development inputs")
    expected_runtime = {key: control["runtime"][key] for key in ("precision", "base_weights_sha256",
                        "tokenizer_sha256", "decoding_sha256", "revision")}
    expected_runtime.update(observed_adapter_sha256=None, observed_adapter_config_sha256=None)
    matrix.require(packet["runtime"] == expected_runtime, f"{arm}: unexpected direct model runtime")
    reported_locks = {name: files[name]["sha256"] for name in ("gateway-lock.txt", "inference-lock.txt")}
    matrix.require(packet.get("dependency_lock_sha256", reported_locks) == reported_locks,
                   f"{arm}: direct dependency lock differs from packet")
    raw_zip = matrix.read(folder, "packet.zip", pins["packet_zip_sha256"])
    try:
        with ZipFile(BytesIO(raw_zip)) as zipped:
            entries = zipped.infolist()
            members = {entry.filename for entry in entries}
            matrix.require(len(entries) == len(members) <= 256 and members == {"packet.json", *files}
                           and all(map(_valid_member, entries))
                           and sum(entry.file_size for entry in entries) <= _PACKET_LIMIT,
                           f"{arm}: invalid direct packet ZIP")
            matrix.require(zipped.read("packet.json") == packet_bytes, f"{arm}: packet manifest differs from ZIP")
            rows = {}
            for entry in entries:
                name = entry.filename
                if name == "packet.json":
                    continue
                blob = zipped.read(entry)
                matrix.require(files[name] == {"sha256": matrix.digest(blob), "size": len(blob)},
                               f"{arm}: direct packet file differs from manifest")
                if name in ("dispatch.jsonl", "C0.jsonl", "C1.jsonl"):
                    rows[name] = matrix.table(blob, context=name)
    except (BadZipFile, RuntimeError, NotImplementedError, OSError) as exc:
        raise ValueError(f"{arm}: invalid direct packet ZIP") from exc
    expected = {key: {"id": key, "family_id": case.family_id, "question": case.question, "mode": case.mode,
                      "as_of": case.as_of.isoformat() if case.as_of else None} for key, case in cases.items()}
    matrix.require(rows["dispatch.jsonl"] == expected
                   and list(rows["dispatch.jsonl"]) == control["ordered_ids"]
                   and all(list(rows[label + ".jsonl"]) == control["ordered_ids"]
                           and proof["prompts_sha256"] == files[arm + ".jsonl"]["sha256"]
                           and prepared["arms"][label]["rows"] == 80
                           and prepared["arms"][label]["bytes_sha256"] == files[label + ".jsonl"]["sha256"]
                           for label in ARMS),
                   f"{arm}: direct prompts differ from prepared D80 inputs")
    prompts = rows[arm + ".jsonl"]
    for key, prompt in prompts.items():
        dev_collect.validate_direct(prompt, expected[key], arm, packet["system_prompt_sha256"])
    # The paired check compares the two component hashes derived from the actual members.
    return {**packet, "dependency_lock_sha256": reported_locks}, expected, prompts


def _worker(arm, receipt, packet, wrapper, stage, control, runtime):
    from .dev_colab import _check_worker_identity, _sha

    identity = _check_worker_identity(
        arm, receipt, packet, wrapper, control["runtime"], _NOT_ADAPTER,
        reference=dev_collect.source("dev_worker"),
    )
    session = dev_collect.Session(identity, 3407, None)
    expected = dev_collect.runtime(arm, stage, session, packet["system_prompt_sha256"])
    expected.update(origin="colab_l4", hosted_provider="colab", workspace=None, environment=None)
    matrix.require(runtime == expected and all(_sha(runtime[k]) for k in matrix.RUNTIME_PINS),
                   f"{arm}: direct runtime differs from the clean stage")
    return identity


def _observations(arm, rows, predictions, expected, prompts, receipt, runtime, identity):
    from .dev_colab import _uuid

    matrix.require(list(rows) == list(predictions) == list(expected),
                   f"{arm}: incomplete direct D80 observation and prediction roster")
    totals = Counter()
    for key, row in rows.items():
        case, prompt, raw = expected[key], prompts[key], predictions[key]
        pred = Prediction.model_validate(raw)
        context = dev_collect.strict_json(prompt["messages"][-1]["content"])["can_cu_truy_xuat"]
        matrix.require(
            all(row[name] == case[name] for name in ("id", "mode", "family_id", "as_of"))
            and _uuid(row["request_id"], True) and row["simulation"] is False and row["origin"] == "colab_l4"
            and row["runtime_sha256"] == receipt["files"]["runtime.json"]
            and all(row[name] == identity[name] for name in ("worker_container_id", "observed_revision",
                        "observed_adapter_sha256", "observed_adapter_config_sha256"))
            and row["model_eligible"] is True and type(row["model_attempts"]) is int and row["model_attempts"] == 1
            and row["draft"] is True and row["repair"] is False and row["answer_source"] == "llm"
            and all(row[name] is None for name in ("http", "error", "predicted_mode"))
            and row.get("attempt_capture") is None
            and row["input_issue"] == prompt["input_issue"]
            and row["question_sha256"] == matrix.digest(case["question"].encode("utf-8"))
            and row["context_sha256"] == dev_collect.pin(context)
            and row["solver_result_sha256"] == dev_collect.pin(None)
            and pred.answer.strip() and pred.model_attempted is True and pred.model_eligible is True
            and pred.model_revision == runtime["revision"] and pred.mode is None
            and pred.as_of.isoformat() == case["as_of"] and pred.answer_source == "llm" and not pred.citations
            and row["draft_sha256"] == row["final_sha256"] == dev_collect.pin(raw)
            and matrix._attempt_receipts_match(row["attempts"], 1)
            and "capture" not in row["attempts"][0],
            f"{arm}: unbound direct prediction or observation {key}",
        )
        call, = row["attempts"]
        matrix.require(call["prompt_sha256"] == matrix.digest(dev_worker.canonical(prompt["messages"]))
                       and call["prompt_tokens"] == prompt["prompt_tokens"] and call["max_tokens"] == prompt["max_tokens"]
                       and call["finish_reason"] == row["status"] in ("stop", "length"),
                       f"{arm}: worker request differs from the pinned prompt for {key}")
        totals[row["status"]] += 1
    matrix.require(dict(totals) == receipt["finish_reasons"], f"{arm}: inconsistent worker finish totals")
    return {"draft": set(expected), "repair": set(), "final": set(expected)}


def native_run(folder, arm, pins, plan, stage, control, dispatch, cohort, cases, prepared):
    from .dev_colab import _obj, _uuid, open_result

    proof = matrix.object_at(folder, "verification.json", pins["verification_sha256"])
    raw = open_result(matrix.read(folder, "result.zip", pins["result_zip_sha256"]))
    matrix.require(set(raw) == _RESULT_FILES, f"{arm}: require all direct result ZIP members")
    receipt_raw = raw.pop("collection.json")
    receipt = _obj(receipt_raw)
    scope = {"arm": arm, "scope": "development_full", "cases": 80, "origin": "colab_l4",
             "acceptance_evidence": False, "oracle_diagnostic_only": False,
             "stage_sha256": plan["stage_manifest_sha256"]}
    matrix.require(matrix.digest(receipt_raw) == pins["collection_sha256"]
                   and receipt["files"] == {name: matrix.digest(blob) for name, blob in raw.items()}
                   and receipt["schema"] == "vietlaw-d80-colab-direct/1" and receipt["simulation"] is False
                   and all(matrix.json_bytes(receipt[key]) == matrix.json_bytes(value) for key, value in scope.items())
                   and receipt["packet_sha256"] == pins["packet_sha256"]
                   and receipt["prepared_receipt_sha256"] == plan["direct_inputs_sha256"]
                   and all(type(receipt[k]) is int and receipt[k] == v
                           for k, v in (("seed", 3407), ("attempts", 80), ("eligible", 80)))
                   and all(type(receipt[k]) is int for k in ("started_at_unix", "finished_at_unix"))
                   and 0 < receipt["finished_at_unix"] - receipt["started_at_unix"] <= 7230
                   and _uuid(receipt["run"], False) and receipt["gateway"]["python"].startswith("3.11.")
                   and "grading" not in receipt and raw["draft.predictions.jsonl"] == raw["final.predictions.jsonl"],
                   f"{arm}: require a full, original direct development result")
    wrapper, runtime = _obj(raw["identity.json"]), _obj(raw["runtime.json"])
    proof_required = {**scope, "result_zip_sha256": pins["result_zip_sha256"],
                      "packet_zip_sha256": pins["packet_zip_sha256"],
                      "collection_sha256": pins["collection_sha256"],
                      "software_sha256": runtime["software_sha256"]}
    matrix.require(all(matrix.json_bytes(proof[key]) == matrix.json_bytes(value)
                       for key, value in proof_required.items()), f"{arm}: direct verification differs from ZIP")
    packet, expected, prompts = _packet(
        folder, pins, receipt, arm, plan, stage, control, dispatch, cohort, cases, prepared,
    )
    identity = _worker(arm, receipt, packet, wrapper, stage, control, runtime)
    observations = matrix.table(raw["observations.jsonl"], context=arm)
    predictions = matrix.table(raw["final.predictions.jsonl"], context=arm)
    emitted = _observations(arm, observations, predictions, expected, prompts, receipt, runtime, identity)
    return (packet, receipt, wrapper, runtime, observations, emitted, raw)
