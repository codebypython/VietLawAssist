"""Build and verify isolated dependency locks from an offline wheelhouse."""

import argparse
from contextlib import closing
from dataclasses import asdict, dataclass
from email.parser import BytesParser
import hashlib
from importlib.metadata import distributions
import json
import os
from pathlib import Path
import platform
import re
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile


class EnvironmentLockError(ValueError):
    """The wheelhouse or installed interpreter differs from the lock."""


_SPEC = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)==([A-Za-z0-9][A-Za-z0-9._+!-]*)")
_HASH = re.compile(r"[0-9a-f]{64}")


def _name(value):
    return re.sub(r"[-_.]+", "-", value).lower()


@dataclass(frozen=True)
class LockedWheel:
    name: str
    version: str
    filename: str
    bytes: int
    sha256: str

    @property
    def requirement(self):
        return f"{self.name}=={self.version} --hash=sha256:{self.sha256}"


def _pins(specs):
    result = {}
    for spec in specs:
        match = _SPEC.fullmatch(spec)
        if not match:
            raise EnvironmentLockError(f"Expected exact package pin: {spec!r}")
        name, version = match.groups()
        name = _name(name)
        if name in result:
            raise EnvironmentLockError(f"Duplicate package pin: {name}")
        result[name] = version
    if not result:
        raise EnvironmentLockError("The dependency set is empty")
    return result


def _wheel_identity(path):
    try:
        with ZipFile(path) as wheel:
            members = [name for name in wheel.namelist() if name.endswith(".dist-info/METADATA")]
            if len(members) != 1:
                raise EnvironmentLockError(f"Ambiguous wheel metadata: {path.name}")
            metadata = BytesParser().parsebytes(wheel.read(members[0]), headersonly=True)
            name = metadata.get("Name")
            version = metadata.get("Version")
    except (OSError, BadZipFile, KeyError) as exc:
        raise EnvironmentLockError(f"Unreadable wheel: {path.name}") from exc
    parts = path.name.split("-", 2)
    if (
        not name or not version or len(parts) != 3
        or _name(name) != _name(parts[0]) or version != parts[1]
        or not _SPEC.fullmatch(f"{name}=={version}")
    ):
        raise EnvironmentLockError(f"Wheel filename disagrees with metadata: {path.name}")
    return _name(name), version


def lock_wheelhouse(wheelhouse, requirements):
    """Require exactly one on-disk wheel per pinned package."""
    expected = _pins(requirements)
    result = {}
    for path in sorted(wheelhouse.glob("*.whl")):
        if path.is_symlink() or not path.is_file():
            raise EnvironmentLockError(f"Wheel must be a regular file: {path.name}")
        name, version = _wheel_identity(path)
        if name in result or expected.get(name) != version:
            raise EnvironmentLockError(f"Unexpected or ambiguous wheel: {path.name}")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        result[name] = LockedWheel(name, version, path.name, path.stat().st_size, digest)
    missing = expected.keys() - result.keys()
    if missing:
        raise EnvironmentLockError("Missing wheels: " + ", ".join(sorted(missing)))
    return [result[name] for name in expected]


def assert_exact_distributions(installed, expected, bootstrap):
    installed = {_name(name): version for name, version in installed.items()}
    expected = {_name(name): version for name, version in expected.items()}
    mismatches = {
        name: {"expected": version, "actual": installed.get(name)}
        for name, version in expected.items()
        if installed.get(name) != version
    }
    extras = installed.keys() - expected.keys() - {_name(name) for name in bootstrap}
    if mismatches or extras:
        raise EnvironmentLockError(f"Distribution drift: {mismatches}, extras: {sorted(extras)}")


def cpu_only(environ):
    required = {
        "CUDA_VISIBLE_DEVICES": "-1",
        "HF_HUB_OFFLINE": "1",
        "VIETLAW_AUTO_SPAWN_DAEMON": "0",
    }
    for name, value in required.items():
        if environ.get(name) != value:
            raise EnvironmentLockError(f"CPU probe requires {name}={value}")


def _read_requirements(path, with_hashes):
    pins = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if with_hashes:
            pin, sep, digest = line.partition(" --hash=sha256:")
            if not sep or not _HASH.fullmatch(digest):
                raise EnvironmentLockError(f"Missing exact SHA-256: {line}")
            pins.append(pin)
        else:
            pins.append(line)
    return pins


def _backend_probe():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from starlette.responses import StreamingResponse

    app = FastAPI()

    @app.get("/fixture")
    def inspect_fixture():
        yield_result = "data: kiểm tra\n\n".encode()
        return StreamingResponse(iter([yield_result]), media_type="text/event-stream")

    with TemporaryDirectory(prefix="vla04-cpu-fixture-") as state:
        with closing(sqlite3.connect(Path(state) / "fixture.db")) as conn, conn:
            mode = conn.execute("pragma journal_mode=WAL").fetchone()[0]
            conn.execute("create table artifact(value text)")
            conn.execute("insert into artifact values(?)", ("kiểm tra",))
        with closing(sqlite3.connect(Path(state) / "fixture.db")) as reopened:
            assert reopened.execute("select value from artifact").fetchone() == ("kiểm tra",)
    with TestClient(app) as client, client.stream("GET", "/fixture") as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert b"".join(response.iter_bytes()) == "data: kiểm tra\n\n".encode()
    assert mode == "wal"
    return {"sqlite_version": sqlite3.sqlite_version, "wal": True, "asgi_sse_utf8": True}


def _ml_probe(profile):
    import accelerate
    import bitsandbytes
    import peft
    import torch
    import transformers
    from tokenizers import Tokenizer
    from tokenizers.models import WordLevel
    from tokenizers.pre_tokenizers import Whitespace
    from transformers import LlamaConfig, LlamaForCausalLM, PreTrainedTokenizerFast

    torch.set_num_threads(1)
    torch.manual_seed(23)
    codec = Tokenizer(WordLevel({"[UNK]": 0, "[EOS]": 1, "luật": 2, "dân": 3, "sự": 4}, unk_token="[UNK]"))
    codec.pre_tokenizer = Whitespace()
    tokenizer = PreTrainedTokenizerFast(tokenizer_object=codec, eos_token="[EOS]", unk_token="[UNK]")
    tokenizer.chat_template = (
        "{% for message in messages %}{{ message['content'] }} "
        "{% if message['role'] == 'assistant' %}{{ eos_token }}{% endif %}{% endfor %}"
    )
    prompt = [{"role": "user", "content": "luật"}]
    tokens = tokenizer.apply_chat_template(
        [*prompt, {"role": "assistant", "content": "dân sự"}], tokenize=True
    )
    prefix = tokenizer.apply_chat_template(prompt, tokenize=True, add_generation_prompt=True)
    assert tokens[:len(prefix)] == prefix
    assert tokens[-1] == tokenizer.eos_token_id and len(tokens) > len(prefix) + 1
    ids = torch.tensor([tokens])
    labels = ids.clone()
    labels[:, :len(prefix)] = -100
    model = LlamaForCausalLM(
        LlamaConfig(
            vocab_size=5, hidden_size=16, intermediate_size=32,
            num_hidden_layers=1, num_attention_heads=2, num_key_value_heads=2,
            bos_token_id=0, eos_token_id=1, pad_token_id=0, use_cache=False,
        )
    )
    lora = peft.LoraConfig(r=2, lora_alpha=4, lora_dropout=0.05, target_modules=["q_proj", "v_proj"])
    model = peft.get_peft_model(model, lora)
    adapter_roundtrip = None
    if profile == "train":
        model.train()
        loss = model(input_ids=ids, labels=labels).loss
        loss.backward()
        active = [parameter for parameter in model.parameters() if parameter.requires_grad]
        assert active and all(p.grad is not None and torch.isfinite(p.grad).all() for p in active)
        assert any(torch.count_nonzero(p.grad) for p in active)
        assert all(p.grad is None for p in model.parameters() if not p.requires_grad)
    else:
        model.eval()
        assert all(not layer.training for layer in model.modules())
        with torch.inference_mode():
            unadapted = model(input_ids=ids).logits
            for name, parameter in model.named_parameters():
                if "lora_B" in name:
                    parameter.fill_(0.05)
            output = model(input_ids=ids, labels=labels)
            assert not torch.allclose(unadapted, output.logits)
            loss = output.loss
            with TemporaryDirectory(prefix="vla04-cpu-adapter-") as scratch:
                model.save_pretrained(scratch, safe_serialization=True)
                assert (Path(scratch) / "adapter_model.safetensors").is_file()
                torch.manual_seed(23)
                clone = LlamaForCausalLM(model.config)
                loaded = peft.PeftModel.from_pretrained(clone, scratch).eval()
                torch.testing.assert_close(loaded(input_ids=ids).logits, output.logits)
                adapter_roundtrip = True
    assert torch.isfinite(loss)
    return {
        "profile": profile, "torch_version": torch.__version__, "torch_cuda_build": torch.version.cuda,
        "accelerate_import": bool(accelerate), "bitsandbytes_import": bool(bitsandbytes),
        "peft_import": bool(peft), "transformers_import": bool(transformers),
        "synthetic_tokenizer_and_mask": True, "finite_adapter_gradient": profile == "train",
        "adapter_forward": True, "adapter_roundtrip": adapter_roundtrip,
        "cuda_device_tested": False, "bnb_nf4_tested": False,
    }


def run_probe(profile, requirements):
    cpu_only(os.environ)
    if sys.prefix == sys.base_prefix:
        raise EnvironmentLockError("Run the probe in the profile's dedicated virtual environment")
    if not sys.flags.optimize == 0:
        raise EnvironmentLockError("CPU probe requires assertions enabled")
    pinned = _pins(_read_requirements(requirements, with_hashes=True))
    installed = {}
    for item in distributions():
        name = _name(item.metadata["Name"])
        if name in installed:
            raise EnvironmentLockError(f"Duplicate installed distribution: {name}")
        installed[name] = item.version
    bootstrap = {"pip", "setuptools", "wheel"}
    assert_exact_distributions(installed, pinned, bootstrap)
    subprocess.run([sys.executable, "-m", "pip", "check"], check=True, stdout=sys.stderr)
    details = _backend_probe() if profile == "backend" else _ml_probe(profile)
    return {
        "python": platform.python_version(), "platform": platform.platform(), "machine": platform.machine(),
        "interpreter": sys.executable, "packages": pinned,
        "bootstrap_packages": {name: installed[name] for name in sorted(bootstrap & installed.keys())},
        "lock_sha256": hashlib.sha256(requirements.read_bytes()).hexdigest(), **details,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    lock = commands.add_parser("lock")
    lock.add_argument("wheelhouse", type=Path)
    lock.add_argument("pins", type=Path)
    lock.add_argument("requirements", type=Path)
    lock.add_argument("inventory", type=Path)
    probe = commands.add_parser("probe")
    probe.add_argument("profile", choices=("backend", "train", "eval"))
    probe.add_argument("requirements", type=Path)
    args = parser.parse_args()
    if args.command == "lock":
        items = lock_wheelhouse(args.wheelhouse, _read_requirements(args.pins, with_hashes=False))
        with args.requirements.open("x", encoding="utf-8", newline="\n") as lock_file:
            lock_file.writelines(f"{item.requirement}\n" for item in items)
        with args.inventory.open("x", encoding="utf-8", newline="\n") as evidence:
            json.dump([asdict(item) for item in items], evidence, indent=2)
            evidence.write("\n")
    else:
        print(json.dumps(run_probe(args.profile, args.requirements), indent=2))


if __name__ == "__main__":
    main()
