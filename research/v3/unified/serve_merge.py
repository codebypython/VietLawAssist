"""Merge a pinned Qwen2.5-7B LoRA into a new BF16 serving directory on CPU."""

from __future__ import annotations

import argparse
from hashlib import file_digest, sha256
import json
from pathlib import Path
import shutil
import stat
import struct
import sys
from tempfile import TemporaryDirectory

from VietLawAssist_Cloud_V2.training.v3 import qlora, tokenizer_probe
from VietLawAssist_Cloud_V2.training.v3.checkpoint import (
    _assert_no_links, _assert_safe_directory, _read_file, canonical_json,
)
from . import dev_adapter
from .judge_schema import strict_json

BUFFER_BYTES = 8 * 1024**2
HEAD_LIMIT = 4 * 1024**2
ROWS = 192
LORA_PREFIX = "base_model.model."


def checked_file(path: Path) -> None:
    """Reject non-regular files and links before using a supplied path."""
    _assert_no_links(path)
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"invalid file: {path.name}")


def file_sha(path: Path) -> str:
    checked_file(path)
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def copy_pinned(source: Path, target: Path, size: int, pin: str) -> None:
    """Authenticate the bytes used by the merge as they are copied."""
    checked_file(source)
    written = 0
    digest = sha256()
    with source.open("rb") as inp, target.open("xb") as out:
        try:
            while block := inp.read(BUFFER_BYTES):
                written += len(block)
                if written > size:
                    raise ValueError(f"unexpected source size: {source.name}")
                digest.update(block)
                out.write(block)
            if (written, digest.hexdigest()) != (size, pin):
                raise ValueError(f"source size or digest mismatch: {source.name}")
        except Exception:
            out.close()
            target.unlink()
            raise


def adapter_and_tokenizer(adapter, adapter_pin, arm, seed, tokenizer, tokenizer_receipt, tokenizer_pin):
    receipt = dev_adapter.verify_adapter_receipt(adapter, adapter_pin, arm=arm, seed=seed)
    tokenizer = _assert_safe_directory(tokenizer)
    raw = _read_file(tokenizer_receipt)
    if len(raw) > 2 * 1024**2 or sha256(raw).hexdigest() != tokenizer_pin:
        raise ValueError("tokenizer receipt digest or size mismatch")
    expected = strict_json(raw.decode("utf-8"))
    if not isinstance(expected, dict):
        raise ValueError("invalid tokenizer receipt")
    if expected.get("mode") == "PUBLIC_TOKENIZER_SYNTHETIC_ROWS_CPU":
        expected = {"model": expected.get("model"), "model_revision": expected.get("revision"),
                    "asset_hashes": expected.get("assets")}
    observed = tokenizer_probe.verify_assets(tokenizer, expected)
    if qlora.digest(observed) != receipt["tokenizer_sha256"]:
        raise ValueError("tokenizer differs from the registered adapter")
    return receipt, observed


def _weights(shard: Path) -> tuple[dict, int]:
    checked_file(shard)
    with shard.open("rb") as stream:
        length = stream.read(8)
        if len(length) != 8:
            raise ValueError("missing safetensors header")
        length, = struct.unpack("<Q", length)
        if not 2 <= length <= HEAD_LIMIT:
            raise ValueError("unexpected safetensors header size")
        raw = stream.read(length)
    if len(raw) != length:
        raise ValueError("truncated safetensors header")
    header = strict_json(raw.decode("utf-8"))
    if not isinstance(header, dict):
        raise ValueError("invalid safetensors header")
    return header, 8 + length


def _positions(header: dict, size: int, layers: dict, dtype: str) -> dict:
    result = {}
    for key, (a, b) in layers.items():
        entry = header.get(key)
        if not isinstance(entry, dict) or entry.get("dtype") != dtype:
            raise ValueError(f"missing or wrong-dtype projection: {key}")
        shape, offsets = entry.get("shape"), entry.get("data_offsets")
        if (shape != [b.shape[0], a.shape[1]] or a.shape[0] != b.shape[1]
                or a.dtype != b.dtype or not a.is_floating_point()
                or a.device.type != "cpu" or b.device.type != "cpu"):
            raise ValueError(f"incompatible LoRA shapes or dtype: {key}")
        if (not isinstance(offsets, list) or len(offsets) != 2
                or any(type(n) is not int for n in offsets)
                or not 0 <= offsets[0] < offsets[1] <= size
                or offsets[1] - offsets[0] != shape[0] * shape[1] * 2):
            raise ValueError(f"invalid projection byte offsets: {key}")
        result[key] = (offsets[0], shape[0], shape[1])
    return result


def merge_shard(shard: Path, layers: dict, *, scale: float, dtype: str, rows: int = ROWS) -> set[str]:
    """Update a staging copy using bounded row blocks. Preserve all untargeted bytes."""
    import torch
    from safetensors import safe_open

    if dtype not in {"BF16", "F16"} or rows < 1 or sys.byteorder != "little":
        raise ValueError("expected a CPU little-endian 16-bit merge")
    tensor_dtype = torch.bfloat16 if dtype == "BF16" else torch.float16
    header, origin = _weights(shard)
    positions = _positions(header, shard.stat().st_size - origin, layers, dtype)
    # The Rust reader independently validates the complete header and all offsets
    # before raw writes. Close the read-only mapping before reopening for writes.
    with safe_open(str(shard), framework="pt", device="cpu") as original:
        if original.metadata() != {"format": "pt"} or set(original.keys()) != header.keys() - {"__metadata__"}:
            raise ValueError("invalid PyTorch safetensors shard")
        for key, (_, height, width) in positions.items():
            tensor = original.get_slice(key)
            if tensor.get_shape() != [height, width] or tensor.get_dtype() != dtype:
                raise ValueError(f"projection metadata mismatch: {key}")

    with torch.inference_mode(), shard.open("r+b") as stream:
        for key, (start, height, width) in positions.items():
            a, b = (weight.to(torch.float32) for weight in layers[key])
            if not bool(torch.isfinite(a).all() and torch.isfinite(b).all()):
                raise ValueError(f"non-finite adapter: {key}")
            for row in range(0, height, rows):
                block_rows = min(rows, height - row)
                offset = origin + start + row * width * 2
                stream.seek(offset)
                data = bytearray(stream.read(block_rows * width * 2))
                if len(data) != block_rows * width * 2:
                    raise ValueError(f"truncated projection: {key}")
                base = torch.frombuffer(data, dtype=tensor_dtype).reshape(block_rows, width)
                combined = ((b[row:row + block_rows] @ a) * scale + base.float()).to(tensor_dtype)
                if not bool(torch.isfinite(combined).all()):
                    raise ValueError(f"non-finite merged projection: {key}")
                stream.seek(offset)
                stream.write(combined.view(torch.int16).numpy().tobytes())
    return set(positions)


def _pair_base_keys(adapter_keys: list[str]) -> dict[str, tuple[str, str]]:
    a_suffix = ".lora_A.weight"
    b_suffix = ".lora_B.weight"
    found = set(adapter_keys)
    keys = {}
    for key in sorted(found):
        if key.startswith(LORA_PREFIX) and key.endswith(a_suffix):
            projection = key[:-len(a_suffix)]
            b_key = projection + b_suffix
            if b_key not in found:
                raise ValueError(f"missing LoRA pair: {projection}")
            keys[projection.removeprefix(LORA_PREFIX) + ".weight"] = (key, b_key)
    if not keys or len(keys) * 2 != len(found):
        raise ValueError("unexpected adapter tensor names")
    return keys


def _copy_weights(base: Path, adapter_copy: Path, model: Path, scale: float) -> int:
    from safetensors import safe_open

    index = model / "model.safetensors.index.json"
    index_map = strict_json(index.read_text(encoding="utf-8")).get("weight_map")
    shards = {name for name in qlora.BASE_FILES if name.endswith(".safetensors")}
    if not isinstance(index_map, dict) or set(index_map.values()) != shards:
        raise ValueError("base shard index differs from the locked inventory")
    merged = set()
    with safe_open(str(adapter_copy), framework="pt", device="cpu") as adapter:
        keys = _pair_base_keys(adapter.keys())
        if not keys.keys() <= index_map.keys():
            raise ValueError("adapter targets are absent from the pinned base")
        for name in sorted(shards):
            size, pin = qlora.BASE_FILES[name]
            shard = model / name
            copy_pinned(base / name, shard, size, pin)
            layers = {
                key: (adapter.get_tensor(a), adapter.get_tensor(b))
                for key, (a, b) in keys.items() if index_map[key] == name
            }
            merged.update(merge_shard(shard, layers, scale=scale, dtype="BF16"))
    if merged != keys.keys():
        raise ValueError("missing merged projections")
    return len(merged)


def build(*, base: Path, adapter_receipt: Path, adapter_receipt_sha256: str, arm: str, seed: int,
          tokenizer: Path, tokenizer_receipt: Path, tokenizer_receipt_sha256: str, output: Path) -> str:
    """Publish the verified artifact atomically after the merge and final inventory."""
    from . import serve_inventory

    receipt, assets = adapter_and_tokenizer(adapter_receipt, adapter_receipt_sha256, arm, seed,
                                             tokenizer, tokenizer_receipt, tokenizer_receipt_sha256)
    base = _assert_safe_directory(base)
    observed = {p.name: p for p in base.iterdir()}
    if observed.keys() - {"manifest.json"} != qlora.BASE_FILES.keys():
        raise ValueError("unexpected base inventory")
    output = output.absolute()
    _assert_safe_directory(output.parent)
    if output.exists() or output.is_symlink():
        raise ValueError("merge output already exists")
    total = sum(size for size, _ in qlora.BASE_FILES.values())
    if shutil.disk_usage(output.parent).free < total + 512 * 1024**2:
        raise ValueError("insufficient disk space for the 16-bit model and staging files")
    reservation = output.with_name(output.name + ".merging")
    reservation.mkdir()
    try:
        with TemporaryDirectory(prefix="vla-merge-", dir=output.parent) as scratch:
            stage = Path(scratch) / "release"
            model = stage / "model"
            model.mkdir(parents=True)
            for name, (size, pin) in qlora.BASE_FILES.items():
                if not name.endswith(".safetensors"):
                    copy_pinned(base / name, model / name, size, pin)
            for name, pin in assets.items():
                if name != "config.json":
                    src = tokenizer / name
                    copy_pinned(src, model / name, src.stat().st_size, pin)
            adapter_source = adapter_receipt.parent / dev_adapter.WEIGHTS
            adapter_copy = Path(scratch) / "adapter.safetensors"
            copy_pinned(adapter_source, adapter_copy, adapter_source.stat().st_size, receipt["adapter_sha256"])
            # dev_adapter has validated rank/alpha and the exact tensor/config files.
            count = _copy_weights(base, adapter_copy, model, scale=2.0)
            lineage = {"adapter_receipt_sha256": adapter_receipt_sha256}
            manifest = stage / "manifest.json"
            pin = serve_inventory.write(model, manifest, format="merged-16bit", lineage=lineage)
            serve_inventory.verify(model, manifest, pin)
            details = {"schema": "vietlaw-serve-merge-v1", "mode": "cpu-16bit-merge",
                       "adapter_receipt_sha256": adapter_receipt_sha256, "arm": arm, "seed": seed,
                       "model_manifest_sha256": pin, "projection_count": count, "dtype": "BF16",
                       "base_inventory_sha256": qlora.digest(qlora.BASE_FILES),
                       "tokenizer_sha256": receipt["tokenizer_sha256"],
                       "runner_sha256": file_sha(Path(__file__))}
            (stage / "merge.json").write_bytes(canonical_json(details))
            if output.exists() or output.is_symlink():
                raise ValueError("merge output already exists")
            stage.rename(output)
    finally:
        reservation.rmdir()
    return pin


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("base", "adapter-receipt", "tokenizer", "tokenizer-receipt", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    for name in ("adapter-receipt-sha256", "tokenizer-receipt-sha256"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--arm", choices=("C3", "C4"), required=True)
    parser.add_argument("--seed", type=int, required=True)
    pin = build(**vars(parser.parse_args(argv)))
    print(json.dumps({"merged_manifest_sha256": pin}))


if __name__ == "__main__":
    main()
