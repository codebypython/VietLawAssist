"""Measure unverified V1 authoring and context with the pinned Qwen tokenizer."""

from __future__ import annotations

import argparse
from hashlib import sha256
from importlib.metadata import version
from collections import Counter
from pathlib import Path

from VietLawAssist_Cloud_V2.training.v3.inputs import paired_inputs
from VietLawAssist_Cloud_V2.training.v3.tokenizer_probe import verify_assets

from .dev_release import json_bytes
from .judge_schema import digest_file
from .pilot_export import _read_object, _read_records
from .pilot_export_release import TRAINING

SYSTEM_PROMPT = (
    "Bạn là trợ giảng Pháp luật đại cương. Đối chiếu ngày áp dụng và nguồn. "
    "Nêu rõ căn cứ, ngoại lệ, giả định và phép tính khi cần."
)


def check(preview: Path, assets: Path, receipt: Path) -> dict:
    manifest = _read_object(preview / "report.json")
    if manifest.get("training_allowed") is not False:
        raise ValueError("Tokenizer diagnostic expects a V1 preview")
    for selected in TRAINING.values():
        if digest_file(preview / selected) != manifest["files_sha256"].get(selected):
            raise ValueError("Training preview has changed")
    hashes = verify_assets(assets, _read_object(receipt))
    if (version("transformers"), version("tokenizers")) != ("4.51.3", "0.21.1"):
        raise ValueError("Pinned transformers/tokenizers dependencies required")
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(str(assets), local_files_only=True, trust_remote_code=False)
    template_digest = sha256(tokenizer.chat_template.encode("utf-8")).hexdigest()
    if template_digest != _read_object(receipt)["template_sha256"]:
        raise ValueError("Pinned tokenizer template differs")
    rows = [
        row for split in ("train", "validation")
        for row in _read_records(preview / TRAINING[split + ".jsonl"])
    ]
    spans = {(row["source_id"], row["span"]): row["text"]
             for row in _read_records(preview / TRAINING["spans.jsonl"])}
    # paired_inputs validates label_method. This transient field only exercises
    # input checks and masking. No verified export can result from this program.
    inputs = paired_inputs(
        [{**row, "label_method": "auto_verified"} for row in rows], spans.__getitem__, tokenizer,
        system=SYSTEM_PROMPT, seed=manifest["seed"],
    )
    original = {row["id"]: row for row in rows}
    return {
        "purpose": "local_pending_preview_tokenizer_diagnostic", "training_allowed": False,
        "cases_sha256": manifest["files_sha256"]["cases.jsonl"],
        "preview_receipt_sha256": digest_file(preview / "report.json"),
        "tokenizer_assets": hashes,
        "tokenizer_receipt_sha256": digest_file(receipt),
        "system_prompt": SYSTEM_PROMPT,
        "system_prompt_sha256": sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest(),
        "encoded_cases": len(inputs.rows),
        "encoded_by_split": dict(Counter(row.split for row in inputs.rows)),
        "rejected": [row.__dict__ for row in inputs.rejected],
        "removed_distractors": sum(
            len(original[row.row_id]["context"]) - len(row.c4_selected) for row in inputs.rows
        ),
        "c4_contrasts": sum(row.split == "train" and row.c3.input_ids != row.c4.input_ids for row in inputs.rows),
        "max_prompt_tokens": max((row.c4.prompt_tokens for row in inputs.rows), default=0),
        "max_supervised_tokens": max((row.c4.supervised_tokens for row in inputs.rows), default=0),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", required=True, type=Path)
    parser.add_argument("--tokenizer-dir", required=True, type=Path)
    parser.add_argument("--tokenizer-receipt", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        result = check(args.preview, args.tokenizer_dir, args.tokenizer_receipt)
        data = json_bytes(result)
        with args.output.open("xb") as handle:
            handle.write(data)
    except (ValueError, OSError, KeyError) as exc:
        parser.error(str(exc))
    print(data.decode("utf-8"), end="")
    return 3 if result["encoded_cases"] != 192 or result["rejected"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
