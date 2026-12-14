"""Inventory one offline Qwen2.5-7B-Instruct serving directory by bytes and structure."""

from __future__ import annotations

import argparse
from hashlib import file_digest, sha256
import json
import os
from math import prod
from pathlib import Path
import re
from stat import S_ISREG
from tempfile import NamedTemporaryFile

from VietLawAssist_Cloud_V2.training.v3.checkpoint import _assert_no_links, _assert_safe_directory, canonical_json
from VietLawAssist_Cloud_V2.training.v3.tokenizer_probe import MODEL as REPOSITORY, REVISION

SCHEMA = "vietlaw-serve-inventory-v1"
FORMATS = ("merged-16bit", "awq")
INDEX = "model.safetensors.index.json"
SINGLE = "model.safetensors"
_PIN = re.compile(r"[0-9a-f]{64}")
_MAX_HEADER = 8 * 1024**2
_MAX_CONFIG = 1024**2
_MAX_SHARDS = 128
_TOKENIZER_REQUIRED = {"tokenizer.json", "tokenizer_config.json"}

TOKENIZER_PINS = {
    "tokenizer.json": "c0382117ea329cdf097041132f6d735924b697924d6f6fc3945713e96ce87539",
    "tokenizer_config.json": "5b5d4f65d0acd3b2d56a35b56d374a36cbc1c8fa5cf3b3febbbfabf22f359583",
    "vocab.json": "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910",
    "merges.txt": "599bab54075088774b1733fde865d5bd747cbcc7a547c5bc12610e874e26f5e3",
}
GENERATION_PIN = "3a8f9087e486054c8a4a08dae2e5a3ba62e23da212b5b8c08bc42cb983c3459f"
_LICENSE_PIN = "832dd9e00a68dd83b3c3fb9f5588dad7dcf337a0db50f7d9483f310cd292e92e"
_AUX_FILES = {"chat_template.jinja", "special_tokens_map.json", "LICENSE"}
_CONFIG = {
    "architectures": ["Qwen2ForCausalLM"],
    "model_type": "qwen2",
    "vocab_size": 152064,
    "hidden_size": 3584,
    "intermediate_size": 18944,
    "num_hidden_layers": 28,
    "num_attention_heads": 28,
    "num_key_value_heads": 4,
    "max_position_embeddings": 32768,
    "max_window_layers": 28,
    "hidden_act": "silu",
    "bos_token_id": 151643,
    "eos_token_id": 151645,
    "attention_dropout": 0.0,
    "initializer_range": 0.02,
    "use_cache": True,
    "rms_norm_eps": 0.000001,
    "rope_theta": 1000000.0,
    "use_sliding_window": False,
    "tie_word_embeddings": False,
}
_EXTRA_CONFIG = {
    "attention_bias": True,
    "is_encoder_decoder": False,
    "mlp_bias": False,
    "auto_map": None,
    "custom_pipelines": None,
    "rope_scaling": None,
    "sliding_window": 131072,
}
_CONFIG_INFO = {"_name_or_path", "transformers_version"}
_DTYPES = {"bfloat16": "BF16", "float16": "F16"}
_DTYPE_BYTES = {"I32": 4, "F16": 2, "BF16": 2}
_LINEAGE = {
    "merged-16bit": {"adapter_receipt_sha256"},
    "awq": {"merged_manifest_sha256", "calibration_sha256"},
}
_PROJECTIONS = ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj")


def _is_pin(value):
    return isinstance(value, str) and _PIN.fullmatch(value) is not None


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Repeated JSON key {key}")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(f"Invalid JSON constant {value}")


def _json(raw, name):
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_reject_constant)
        if not isinstance(data, dict):
            raise ValueError("object expected")
        return data
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"Invalid JSON in {name}") from exc


def _small(path, maximum=_MAX_CONFIG):
    with path.open("rb") as stream:
        data = stream.read(maximum + 1)
    if not 0 < len(data) <= maximum:
        raise ValueError(f"Unexpected metadata file size: {path.name}")
    return data


def _artifact_stat(path):
    _assert_no_links(path)
    info = path.lstat()
    if not S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size < 1:
        raise ValueError(f"Expected a single regular artifact: {path.name}")
    return info


def _stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _inventory_files(root):
    entries = {}
    for entry in root.iterdir():
        if entry.name in entries or len(entries) > _MAX_SHARDS + 12:
            raise ValueError("Unexpected model directory entries")
        entries[entry.name] = _artifact_stat(entry)
    min_names = {"config.json", "generation_config.json"} | _TOKENIZER_REQUIRED
    metadata = min_names | set(TOKENIZER_PINS) | _AUX_FILES
    if not min_names <= entries.keys() or ("merges.txt" in entries) != ("vocab.json" in entries):
        raise ValueError("Missing serving metadata")
    weights = set(entries) - metadata
    if weights == {SINGLE}:
        return entries, (SINGLE,)
    count = len(weights) - 1
    if INDEX not in weights or not 2 <= count <= _MAX_SHARDS:
        raise ValueError("Expected one Safetensors weight file or a complete sharded index")
    shards = tuple(f"model-{i:05d}-of-{count:05d}.safetensors" for i in range(1, count + 1))
    if set(shards) != weights - {INDEX}:
        raise ValueError("Unexpected Safetensors shard set")
    return entries, shards


def _matching_field(config, key, expected):
    actual = config.get(key)
    if type(expected) is float:
        return type(actual) in (int, float) and actual == expected
    return type(actual) is type(expected) and actual == expected


def _model_config(root, format):
    cfg = _json(_small(root / "config.json"), "config.json")
    allowed = set(_CONFIG) | set(_EXTRA_CONFIG) | _CONFIG_INFO | {
        "torch_dtype", "dtype", "quantization_config", "head_dim"
    }
    if (cfg.keys() - allowed or not all(_matching_field(cfg, key, value) for key, value in _CONFIG.items())
            or any(key in cfg and not _matching_field(cfg, key, value)
                   for key, value in _EXTRA_CONFIG.items() if key != "sliding_window")
            or not (cfg.get("sliding_window") is None or _matching_field(
                cfg, "sliding_window", _EXTRA_CONFIG["sliding_window"]))
            or any(key in cfg and not isinstance(cfg[key], str) for key in _CONFIG_INFO)):
        raise ValueError("Unexpected Qwen2.5-7B-Instruct configuration")
    head_dim = cfg["hidden_size"] // cfg["num_attention_heads"]
    if "head_dim" in cfg and not _matching_field(cfg, "head_dim", head_dim):
        raise ValueError("Unexpected Qwen2.5-7B-Instruct head dimension")
    dtype_names = [cfg[key] for key in ("torch_dtype", "dtype") if key in cfg]
    if (not dtype_names or any(not isinstance(value, str) or value not in _DTYPES for value in dtype_names)
            or len(set(dtype_names)) != 1):
        raise ValueError("Expected a single float16 or bfloat16 model dtype")
    dtype = _DTYPES[dtype_names[0]]
    quant = cfg.get("quantization_config")
    if format == "awq":
        if dtype != "F16":
            raise ValueError("Expected float16 residuals in AWQ serving weights")
        _awq_config(quant)
    elif quant is not None:
        raise ValueError("Merged 16-bit serving weights cannot contain quantization metadata")
    return cfg, dtype


def _awq_config(config):
    expected = {"bits": 4, "group_size": 128, "version": "gemm", "zero_point": True, "quant_method": "awq"}
    optional = {"backend", "do_fuse", "fuse_max_seq_len", "modules_to_fuse", "modules_to_not_convert",
                "exllama_config"}
    if (not isinstance(config, dict) or not set(config) <= set(expected) | optional
            or not all(_matching_field(config, key, value) for key, value in expected.items())
            or config.get("backend", "autoawq") != "autoawq"
            or config.get("do_fuse", False) is not False
            or config.get("fuse_max_seq_len") is not None
            or config.get("modules_to_fuse") is not None
            or config.get("exllama_config") is not None
            or config.get("modules_to_not_convert") not in (None, [], ["lm_head"])):
        raise ValueError("Expected AutoAWQ GEMM 4-bit groups of 128 with asymmetric zero points")


def _expected_tensors(config, format, dtype):
    hidden = config["hidden_size"]
    vocab = config["vocab_size"]
    intermediate = config["intermediate_size"]
    head = hidden // config["num_attention_heads"]
    kv = config["num_key_value_heads"] * head
    shapes = ((hidden, hidden), (kv, hidden), (kv, hidden), (hidden, hidden),
              (intermediate, hidden), (intermediate, hidden), (hidden, intermediate))
    tensors = {
        "model.embed_tokens.weight": (dtype, (vocab, hidden)),
        "lm_head.weight": (dtype, (vocab, hidden)),
        "model.norm.weight": (dtype, (hidden,)),
    }
    for layer in range(config["num_hidden_layers"]):
        prefix = f"model.layers.{layer}"
        for name in ("input_layernorm", "post_attention_layernorm"):
            tensors[f"{prefix}.{name}.weight"] = dtype, (hidden,)
        for position, (projection, (out_features, in_features)) in enumerate(zip(_PROJECTIONS, shapes, strict=True)):
            section = "self_attn" if position < 4 else "mlp"
            stem = f"{prefix}.{section}.{projection}"
            if position < 3:
                tensors[f"{stem}.bias"] = dtype, (out_features,)
            if format == "awq":
                tensors[f"{stem}.qweight"] = "I32", (in_features, out_features // 8)
                tensors[f"{stem}.qzeros"] = "I32", (in_features // 128, out_features // 8)
                tensors[f"{stem}.scales"] = "F16", (in_features // 128, out_features)
            else:
                tensors[f"{stem}.weight"] = dtype, (out_features, in_features)
    return tensors


def _tensor_map(path, info, expected, mapped):
    with path.open("rb") as stream:
        prefix = stream.read(8)
        size = int.from_bytes(prefix, "little")
        if len(prefix) != 8 or not 2 <= size <= _MAX_HEADER or size + 8 >= info.st_size:
            raise ValueError(f"Invalid Safetensors header size in {path.name}")
        header = stream.read(size)
    if not header.startswith(b"{") or len(header) != size:
        raise ValueError(f"Missing Safetensors header in {path.name}")
    data = _json(header, path.name)
    metadata = data.pop("__metadata__", None)
    if metadata is not None and metadata != {"format": "pt"}:
        raise ValueError(f"Unexpected Safetensors format metadata in {path.name}")
    if not data or len(data) > len(expected):
        raise ValueError(f"Unexpected tensor count in {path.name}")
    ranges = []
    for name, desc in data.items():
        if name in mapped or name not in expected or not isinstance(desc, dict) or desc.keys() != {
            "dtype", "shape", "data_offsets"
        }:
            raise ValueError(f"Unexpected or duplicate tensor in {path.name}: {name}")
        dtype, shape = expected[name]
        offsets = desc["data_offsets"]
        dimensions = desc["shape"]
        if (desc["dtype"] != dtype or not isinstance(dimensions, list) or tuple(dimensions) != shape
                or any(type(axis) is not int for axis in dimensions)
                or not isinstance(offsets, list) or len(offsets) != 2 or any(type(n) is not int for n in offsets)):
            raise ValueError(f"Unexpected tensor layout in {path.name}: {name}")
        start, end = offsets
        if not (0 <= start < end) or end - start != prod(shape) * _DTYPE_BYTES[dtype]:
            raise ValueError(f"Invalid tensor byte range in {path.name}: {name}")
        ranges.append((start, end))
    position = 0
    for start, end in sorted(ranges):
        if start != position:
            raise ValueError(f"Non-contiguous Safetensors payload in {path.name}")
        position = end
    if size + 8 + position != info.st_size:
        raise ValueError(f"Unexpected Safetensors payload size in {path.name}")
    mapped.update(dict.fromkeys(data, path.name))
    return position


def _token_value(value, decoder):
    if isinstance(value, str):
        return value
    if isinstance(value, dict) and isinstance(value.get("content"), str):
        authored = {key: entry for key, entry in value.items() if key != "__type"}
        if value.get("__type", "AddedToken") == "AddedToken" and authored == decoder.get(value["content"]):
            return value["content"]
    raise ValueError("Unexpected tokenizer special token")


def _check_tokenizer_metadata(folder, files):
    for name, pin in TOKENIZER_PINS.items():
        if name in files and files[name]["sha256"] != pin:
            raise ValueError(f"Tokenizer artifact drift: {name}")
    if files["generation_config.json"]["sha256"] != GENERATION_PIN:
        raise ValueError("Generation config differs from the locked Qwen2.5 revision")
    if "LICENSE" in files and files["LICENSE"]["sha256"] != _LICENSE_PIN:
        raise ValueError("License differs from the locked model")
    if "chat_template.jinja" not in files and "special_tokens_map.json" not in files:
        return
    cfg = _json(_small(folder / "tokenizer_config.json"), "tokenizer_config.json")
    if ("chat_template.jinja" in files
            and _small(folder / "chat_template.jinja").decode("utf-8") != cfg.get("chat_template")):
        raise ValueError("External chat template differs from the locked Qwen2.5 template")
    if "special_tokens_map.json" in files:
        tokens = _json(_small(folder / "special_tokens_map.json"), "special_tokens_map.json")
        names = {"bos_token", "eos_token", "pad_token", "unk_token", "additional_special_tokens"}
        decoder = {token["content"]: token for token in cfg["added_tokens_decoder"].values()}
        for key, value in tokens.items():
            if key not in names or cfg.get(key) is None:
                raise ValueError("Unexpected serving special token mapping")
            if key == "additional_special_tokens":
                if not isinstance(value, list) or [_token_value(item, decoder) for item in value] != cfg[key]:
                    raise ValueError("Additional special tokens differ from the locked revision")
            elif _token_value(value, decoder) != cfg[key]:
                raise ValueError("Special token differs from the locked revision")


def build(root: Path, *, format: str, lineage: dict) -> dict:
    """Validate the standard Qwen2 tensor layout and read the complete artifact bytes."""
    if format not in FORMATS:
        raise ValueError("Unsupported serving weight format")
    if (not isinstance(lineage, dict) or lineage.keys() != _LINEAGE[format]
            or not all(_is_pin(value) for value in lineage.values())):
        raise ValueError(f"Invalid {format} lineage")
    root = _assert_safe_directory(root)
    snapshot, shards = _inventory_files(root)
    config, dtype = _model_config(root, format)
    expected = _expected_tensors(config, format, dtype)
    mapped = {}
    payload = sum(_tensor_map(root / name, snapshot[name], expected, mapped) for name in shards)
    if mapped.keys() != expected.keys():
        raise ValueError("Incomplete Qwen2.5-7B-Instruct tensor inventory")
    if INDEX in snapshot:
        index = _json(_small(root / INDEX), INDEX)
        metadata = index.get("metadata")
        if (not isinstance(metadata, dict) or type(metadata.get("total_size")) is not int
                or metadata["total_size"] != payload or index.get("weight_map") != mapped):
            raise ValueError("Safetensors index differs from physical shard contents")
    files = {}
    for name, original in sorted(snapshot.items()):
        path = root / name
        with path.open("rb") as stream:
            digest = file_digest(stream, "sha256").hexdigest()
        files[name] = {"size": original.st_size, "sha256": digest}
    _check_tokenizer_metadata(root, files)
    current, _ = _inventory_files(root)
    if current.keys() != snapshot.keys() or any(_stamp(current[name]) != _stamp(snapshot[name]) for name in snapshot):
        raise ValueError("Serving directory changed while reading model artifacts")
    tokens = {name: files[name] for name in sorted(TOKENIZER_PINS) if name in files}
    return dict(schema=SCHEMA, model=REPOSITORY, base_revision=REVISION, format=format, dtype=dtype,
                lineage=dict(lineage), files=files, tensor_count=len(mapped), payload_bytes=payload,
                tokenizer_sha256=sha256(canonical_json(tokens)).hexdigest())


def _manifest_path(root, manifest):
    target = manifest.absolute()
    _assert_safe_directory(target.parent)
    if target.is_relative_to(_assert_safe_directory(root)):
        raise ValueError("Write the serving manifest outside the model directory")
    return target


def write(root: Path, manifest: Path, *, format: str, lineage: dict) -> str:
    """Create a new manifest and return its SHA-256 for the caller to record independently."""
    target = _manifest_path(root, manifest)
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    raw = canonical_json(build(root, format=format, lineage=lineage))
    stream = NamedTemporaryFile(dir=target.parent, prefix=".serve-inventory-", suffix=".tmp", delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, target)
    finally:
        temporary.unlink()
    return sha256(raw).hexdigest()


def verify(root: Path, manifest: Path, manifest_sha256: str) -> dict:
    """Rebuild the manifest and match it byte-for-byte against the independently pinned original."""
    if not _is_pin(manifest_sha256):
        raise ValueError("A separate SHA-256 manifest pin is required")
    target = _manifest_path(root, manifest)
    _artifact_stat(target)
    raw = _small(target)
    if sha256(raw).hexdigest() != manifest_sha256:
        raise ValueError("Serving manifest pin mismatch")
    document = _json(raw, target.name)
    if document.get("schema") != SCHEMA or document.get("format") not in FORMATS:
        raise ValueError("Invalid serving manifest format")
    actual = build(root, format=document["format"], lineage=document.get("lineage"))
    if canonical_json(actual) != raw:
        raise ValueError("Serving manifest differs from the model artifacts")
    return actual


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    seal = commands.add_parser("build")
    check = commands.add_parser("verify")
    for command in (seal, check):
        command.add_argument("--model", type=Path, required=True)
        command.add_argument("--manifest", type=Path, required=True)
    seal.add_argument("--format", choices=FORMATS, required=True)
    for option in ("adapter-receipt-sha256", "merged-manifest-sha256", "calibration-sha256"):
        seal.add_argument("--" + option)
    check.add_argument("--manifest-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            values = vars(args)
            lineage = {key: values[key] for key in set().union(*_LINEAGE.values()) if values[key] is not None}
            print(write(args.model, args.manifest, format=args.format, lineage=lineage))
        else:
            result = verify(args.model, args.manifest, args.manifest_sha256)
            print(canonical_json(result).decode("utf-8"))
    except (OSError, ValueError) as exc:
        parser.exit(2, f"Serving inventory: {exc}\n")


if __name__ == "__main__":
    main()
