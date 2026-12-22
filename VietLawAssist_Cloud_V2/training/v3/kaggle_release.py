"""Freeze verified Plan.3 training exports without carrying question text into the Kaggle job."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import gzip
from io import BytesIO
import json
from pathlib import Path
import unicodedata

from . import qlora
from .checkpoint import _assert_safe_directory, _is_digest, _read_file, canonical_json
from .inputs import InputPairs, PairedRow, paired_inputs
from .masking import EncodedChat
from .registration import pair_config
from .tokenizer_probe import MODEL, REVISION


PLAN = "3.0-plan.3"
MAX_RELEASE_BYTES = 64 * 1024 * 1024
EXPORT_FILES = ("train", "validation", "spans", "verification")


@dataclass(frozen=True)
class FrozenTraining:
    pairs: InputPairs
    recipe: qlora.Recipe
    config: dict
    pins: dict
    verification: dict
    sha256: str


def _read_jsonl(path):
    data = _read_file(path)
    try:
        records = [json.loads(line) for line in data.decode("utf-8").removesuffix("\n").split("\n")]
    except (UnicodeError, ValueError) as exc:
        raise ValueError(f"{path.name} must contain UTF-8 JSON objects") from exc
    if not records or not all(isinstance(record, dict) for record in records):
        raise ValueError(f"{path.name} must contain nonempty JSON objects")
    if any(not unicodedata.is_normalized("NFC", canonical_json(row).decode("utf-8")) for row in records):
        raise ValueError(f"{path.name} must use Unicode NFC")
    return records, sha256(data).hexdigest()


def _unique(records, key, what):
    indexed = {}
    for record in records:
        index = key(record)
        try:
            if not index or index in indexed:
                raise ValueError(f"missing or duplicate {what}")
            indexed[index] = record
        except TypeError as exc:
            raise ValueError(f"invalid {what}") from exc
    return indexed


def _normalized_model(name):
    return "".join(char for char in name.casefold() if char.isalnum())


def prepare(directory, tokenizer, *, system, recipe):
    """Verify source receipts and encode two paired inputs with the same assistant targets."""
    directory = _assert_safe_directory(directory)
    sources = {name: _read_jsonl(directory / f"{name}.jsonl") for name in EXPORT_FILES}
    rows = []
    for split in ("train", "validation"):
        for row in sources[split][0]:
            if row.get("split") != split:
                raise ValueError("row does not belong to the declared train/validation split")
            rows.append(row)
    indexed = _unique(rows, lambda row: row.get("id"), "sample ID")
    receipts = _unique(sources["verification"][0], lambda row: row.get("id"), "verification ID")
    if indexed.keys() != receipts.keys():
        raise ValueError("verification does not cover exactly the training export")
    verified = {"auto_verified": 0, "spot_checked": 0}
    judge_models = set()
    target = _normalized_model(MODEL.split("/")[-1].removesuffix("-Instruct"))
    mapped = []
    for row in rows:
        proof = receipts[row["id"]]
        status = proof.get("status")
        if (status not in verified or proof.get("row_sha256") != qlora.digest(row)
                or proof.get("deterministic_pass") is not True or proof.get("judge_pass") is not True):
            raise ValueError(f"verification failed for {row['id']}")
        if "messages" in row and proof.get("conversation_verified") is not True:
            raise ValueError(f"conversation verification required for {row['id']}")
        judge = proof.get("judge_model")
        if (not isinstance(judge, str) or not judge.strip()
                or target in _normalized_model(judge)):
            raise ValueError(f"independent judge required for {row['id']}")
        judge_models.add(judge)
        verified[status] += 1
        mapped.append({**row, "label_method": status})

    spans = _unique(
        sources["spans"][0], lambda span: (span.get("source_id"), span.get("span")), "evidence span",
    )
    if any(
        not all(isinstance(part, str) and part.strip() for part in key)
        or not isinstance(span.get("text"), str)
        or not span["text"].strip()
        for key, span in spans.items()
    ):
        raise ValueError("invalid pinned source span")
    pairs = paired_inputs(
        mapped, lambda locator: spans[locator]["text"], tokenizer, system=system, seed=recipe.seed,
    )
    if pairs.rejected:
        details = ", ".join(f"{row.row_id} ({row.reason})" for row in pairs.rejected[:10])
        raise ValueError(f"{len(pairs.rejected)} rows exceed the token budgets: {details}")
    config = pair_config(pairs, recipe, tokenizer.eos_token_id)
    summary = {**verified, "judge_models": sorted(judge_models)}
    return pairs, config, {name: pair[1] for name, pair in sources.items()}, summary


def freeze(directory, output, tokenizer, *, system, recipe, tokenizer_pin, split_pin):
    """Write a deterministic, exclusive archive containing only tokenized train/validation."""
    if not all(_is_digest(pin) for pin in (tokenizer_pin, split_pin)):
        raise ValueError("expected a verified tokenizer and a locked split digest")
    if recipe.gpu != "T4" or recipe.rank != 16:
        raise ValueError("Kaggle Plan.3 requires a T4 and LoRA rank 16")
    pairs, config, sources, summary = prepare(directory, tokenizer, system=system, recipe=recipe)
    payload = {
        "format": 1, "plan": PLAN, "revision": REVISION, "eos_id": tokenizer.eos_token_id,
        "recipe": asdict(recipe), "config": config, "rows": [asdict(row) for row in pairs.rows],
        "verification": summary,
        "pins": {**sources, "tokenizer": tokenizer_pin, "split": split_pin,
                 "system_prompt": sha256(system.encode("utf-8")).hexdigest()},
    }
    serialized = canonical_json(payload)
    if len(serialized) > MAX_RELEASE_BYTES:
        raise ValueError("training bundle exceeds size limit")
    data = gzip.compress(serialized, compresslevel=6, mtime=0)
    with output.open("xb") as stream:
        stream.write(data)
    return pairs, recipe, sha256(data).hexdigest()


def _decode_chat(field):
    if field.keys() != {"input_ids", "labels", "prompt_tokens", "supervised_tokens"}:
        raise ValueError("invalid sequence schema")
    ids, labels = tuple(field["input_ids"]), tuple(field["labels"])
    if (not all(type(token) is int and token >= 0 for token in ids)
            or not all(type(label) is int for label in labels)
            or any(type(field[key]) is not int for key in ("prompt_tokens", "supervised_tokens"))):
        raise ValueError("invalid sequence tokens")
    return EncodedChat(ids, labels, field["prompt_tokens"], field["supervised_tokens"])


def _decode_row(row):
    return PairedRow(
        row["row_id"], row["family"], row["task"], row["split"], _decode_chat(row["c3"]),
        _decode_chat(row["c4"]), *(tuple(map(tuple, row[field]))
                                   for field in ("support", "c3_selected", "c4_selected")),
    )


def read_frozen(path: Path, expected_sha256: str, eos_id: int) -> FrozenTraining:
    data = _read_file(path)
    observed = sha256(data).hexdigest()
    if observed != expected_sha256 or len(data) > MAX_RELEASE_BYTES:
        raise ValueError("training bundle digest or size mismatch")
    with gzip.GzipFile(fileobj=BytesIO(data)) as stream:
        serialized = stream.read(MAX_RELEASE_BYTES + 1)
    if len(serialized) > MAX_RELEASE_BYTES:
        raise ValueError("training bundle exceeds size limit")
    try:
        payload = json.loads(serialized)
        if (payload["format"] != 1 or payload["plan"] != PLAN or payload["revision"] != REVISION
                or payload["eos_id"] != eos_id or canonical_json(payload) != serialized):
            raise ValueError("training bundle format, plan or model mismatch")
        recipe = qlora.Recipe(**payload["recipe"])
        if recipe.gpu != "T4" or recipe.rank != 16:
            raise ValueError("training bundle requires T4 and LoRA rank 16")
        pairs = InputPairs(tuple(map(_decode_row, payload["rows"])), ())
        config = pair_config(pairs, recipe, eos_id)
        if canonical_json(config) != canonical_json(payload["config"]):
            raise ValueError("training bundle configuration mismatch")
        pins = payload["pins"]
        if pins.keys() != {*EXPORT_FILES, "tokenizer", "split", "system_prompt"} or not all(
            _is_digest(value) for value in pins.values()
        ):
            raise ValueError("training bundle has incomplete provenance")
        proof = payload["verification"]
        counts = [proof["auto_verified"], proof["spot_checked"]]
        if any(type(value) is not int or value < 0 for value in counts) or sum(counts) != len(pairs.rows):
            raise ValueError("training bundle verification counts mismatch")
    except (TypeError, AttributeError, KeyError, IndexError) as exc:
        raise ValueError("invalid training bundle structure") from exc
    return FrozenTraining(pairs, recipe, config, pins, proof, observed)
