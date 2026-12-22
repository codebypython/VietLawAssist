"""Check the deployed merge math through a real, tiny, saved Qwen model on CPU."""
from hashlib import sha256
import importlib.util

import pytest

from research.v3.unified import serve_merge
from VietLawAssist_Cloud_V2.training.v3 import merge_check


def available(*names):
    if any(importlib.util.find_spec(name) is None for name in names):
        pytest.skip("requires the project's CPU model environment")


def test_merge_matches_peft_fp32_and_preserves_base(tmp_path):
    available("torch", "transformers", "peft", "safetensors")
    import torch
    from peft import LoraConfig, get_peft_model
    from safetensors import safe_open
    from safetensors.torch import save_file
    from transformers import Qwen2Config, Qwen2ForCausalLM

    torch.manual_seed(248)
    config = Qwen2Config(
        vocab_size=48, hidden_size=16, intermediate_size=24, num_hidden_layers=1,
        num_attention_heads=4, num_key_value_heads=2,
        use_sliding_window=False, tie_word_embeddings=False,
    )
    config._attn_implementation = "eager"
    base = Qwen2ForCausalLM(config).eval()
    rounded = {key: value.detach().bfloat16().contiguous() for key, value in base.state_dict().items()}
    base.load_state_dict(rounded)
    shard = tmp_path / "model.safetensors"
    save_file(rounded, shard, metadata={"format": "pt"})
    old_sha = serve_merge.file_sha(shard)
    before = shard.read_bytes()

    peft = get_peft_model(base, LoraConfig(
        r=2, lora_alpha=4, target_modules=["q_proj"], lora_dropout=0, bias="none",
        task_type="CAUSAL_LM",
    )).eval()
    named = peft.base_model.model.model.layers[0].self_attn.q_proj
    with torch.no_grad():
        named.lora_A.default.weight.uniform_(-0.2, 0.2)
        named.lora_B.default.weight.uniform_(-0.2, 0.2)
    adapter = (named.lora_A.default.weight.detach(), named.lora_B.default.weight.detach())
    target = "model.layers.0.self_attn.q_proj.weight"
    result = tmp_path / "output.safetensors"
    serve_merge.copy_pinned(shard, result, len(before), old_sha)
    assert serve_merge.merge_shard(result, {target: adapter}, scale=2, dtype="BF16", rows=3) == {target}

    with safe_open(result, framework="pt", device="cpu") as frozen:
        for key in rounded.keys() - {target}:
            assert torch.equal(frozen.get_tensor(key), rounded[key])
        merged_weights = {key: frozen.get_tensor(key).clone() for key in rounded}
    reference = peft.merge_and_unload(safe_merge=True).eval()
    assert torch.equal(merged_weights[target], reference.state_dict()[target].bfloat16())
    assert shard.read_bytes() == before
    reference.load_state_dict({key: value.bfloat16().float() for key, value in reference.state_dict().items()})
    restored = Qwen2ForCausalLM(config).eval()
    restored.load_state_dict(merged_weights)
    with torch.inference_mode():
        ids = torch.tensor([[3, 4, 8, 21, 33]])
        ref = reference(ids).logits
        actual = restored(ids).logits
        check = merge_check.compare_logits(torch, ref, actual, torch.ones_like(ids), ids)
    assert check["pass"] and check["max_abs_logit_error"] == 0


def test_copy_refuses_wrong_pin_without_opening_a_release(tmp_path):
    source = tmp_path / "source"
    source.write_bytes(b"absent")
    target = tmp_path / "target"
    with pytest.raises(ValueError, match="digest"):
        serve_merge.copy_pinned(source, target, 6, sha256(b"actual").hexdigest())
    assert not target.exists()
    assert source.read_bytes() == b"absent"


def test_intake_rejects_adapter_training_with_other_tokenizer(monkeypatch, tmp_path):
    (tmp_path / "adapter").mkdir()
    (tmp_path / "tokenizer").mkdir()
    original = tmp_path / "tokenizer-receipt.json"
    original.write_text("{}", encoding="utf8")
    monkeypatch.setattr(serve_merge.dev_adapter, "verify_adapter_receipt",
                        lambda *a, **k: {"tokenizer_sha256": "0" * 64})
    monkeypatch.setattr(serve_merge.tokenizer_probe, "verify_assets",
                        lambda *a, **k: {"tokenizer.json": "1" * 64})
    with pytest.raises(ValueError, match="tokenizer"):
        serve_merge.adapter_and_tokenizer(tmp_path / "adapter" / "receipt.json", "2" * 64, "C4", 3407,
                                          tmp_path / "tokenizer", original, serve_merge.file_sha(original))

def test_cli_publishes_only_complete_model(tmp_path, monkeypatch, capsys):
    available("torch", "safetensors")
    import json
    import torch
    from safetensors import safe_open
    from safetensors.torch import save_file
    from research.v3.unified import serve_inventory as inv

    cfg = dict(inv._CONFIG, hidden_size=8, intermediate_size=16, num_hidden_layers=1,
               max_window_layers=1, vocab_size=64, num_attention_heads=2, num_key_value_heads=1,
               bos_token_id=62, eos_token_id=63, torch_dtype="bfloat16")
    monkeypatch.setattr(inv, "_CONFIG", {key: cfg[key] for key in inv._CONFIG})
    base, tokenizer, adapter = [tmp_path / name for name in ("base", "tokenizer", "adapter")]
    for folder in (base, tokenizer, adapter):
        folder.mkdir()
    (base / "config.json").write_text(json.dumps(cfg), encoding="utf8")
    (base / "generation_config.json").write_text(json.dumps({"eos_token_id": [63, 62]}), encoding="utf8")
    monkeypatch.setattr(inv, "GENERATION_PIN", serve_merge.file_sha(base / "generation_config.json"))
    assets = {}
    for name in serve_merge.tokenizer_probe.ASSETS:
        value = (name + "\n").encode()
        if name == "tokenizer_config.json":
            value = json.dumps({"chat_template": "...", "eos_token": "<end>",
                                "additional_special_tokens": ["<end>"], "added_tokens_decoder": {"63": {
                                    "content": "<end>", "special": True, "normalized": False, "lstrip": False,
                                    "rstrip": False, "single_word": False}}}).encode()
        (tokenizer / name).write_bytes(value)
        assets[name] = serve_merge.file_sha(tokenizer / name)
    monkeypatch.setattr(inv, "TOKENIZER_PINS", {key: assets[key] for key in inv.TOKENIZER_PINS})
    monkeypatch.setattr(inv, "_LICENSE_PIN", assets["LICENSE"])
    metadata = {"format": "pt"}
    specs = inv._expected_tensors(cfg, "merged-16bit", "BF16")
    target = "model.layers.0.self_attn.q_proj.weight"
    keys = list(specs)
    cut = len(keys) // 2
    index = {}
    total_size = 0
    for i, group in enumerate((keys[:cut], keys[cut:]), 1):
        name = f"model-{i:05d}-of-00002.safetensors"
        weights = {key: torch.ones(specs[key][1], dtype=torch.bfloat16) for key in group}
        save_file(weights, base / name, metadata=metadata)
        index.update(dict.fromkeys(group, name))
        total_size += sum(value.numel() * 2 for value in weights.values())
    (base / inv.INDEX).write_text(json.dumps({"weight_map": index, "metadata": {"total_size": total_size}}), encoding="utf8")
    pins = {src.name: (src.stat().st_size, serve_merge.file_sha(src)) for src in base.iterdir()}
    monkeypatch.setattr(serve_merge.qlora, "BASE_FILES", pins)

    adapter_path = adapter / serve_merge.dev_adapter.WEIGHTS
    keys = "base_model.model." + target.removesuffix(".weight")
    save_file({keys + ".lora_A.weight": torch.full((2, 8), 0.125),
               keys + ".lora_B.weight": torch.full((8, 2), 0.25)}, adapter_path, metadata=metadata)
    tokenizer_receipt = tmp_path / "tokenizer.json"
    tokenizer_receipt.write_text(json.dumps({"model": serve_merge.tokenizer_probe.MODEL,
                                            "model_revision": serve_merge.tokenizer_probe.REVISION,
                                            "asset_hashes": assets}), encoding="utf8")
    adapter_pin = "a" * 64
    monkeypatch.setattr(serve_merge.dev_adapter, "verify_adapter_receipt", lambda *a, **kw: {
        "adapter_sha256": serve_merge.file_sha(adapter_path), "tokenizer_sha256": serve_merge.qlora.digest(assets)})
    output = tmp_path / "release"
    args = ["--base", str(base), "--adapter-receipt", str(adapter / "receipt.json"),
            "--adapter-receipt-sha256", adapter_pin, "--arm", "C4", "--seed", "3407",
            "--tokenizer", str(tokenizer), "--tokenizer-receipt", str(tokenizer_receipt),
            "--tokenizer-receipt-sha256", serve_merge.file_sha(tokenizer_receipt), "--output", str(output)]

    damaged = base / index[target]
    original = damaged.read_bytes()
    damaged.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
    with pytest.raises(ValueError, match="digest"):
        serve_merge.main(args)
    assert not output.exists()
    assert not tuple(tmp_path.glob("vla-merge-*"))
    assert not tuple(tmp_path.glob("*.merging"))

    damaged.write_bytes(original)
    serve_merge.main(args)
    pin = json.loads(capsys.readouterr().out)["merged_manifest_sha256"]
    result = inv.verify(output / "model", output / "manifest.json", pin)
    assert result["lineage"] == {"adapter_receipt_sha256": adapter_pin}
    assert json.loads((output / "merge.json").read_bytes())["projection_count"] == 1
    with safe_open(output / "model" / index[target], framework="pt", device="cpu") as weights:
        assert torch.equal(weights.get_tensor(target), torch.full((8, 8), 1.125, dtype=torch.bfloat16))
    assert {name: serve_merge.file_sha(base / name) for name in pins} == {
        name: pin for name, (_, pin) in pins.items()}
    with pytest.raises(ValueError, match="already exists"):
        serve_merge.main(args)
