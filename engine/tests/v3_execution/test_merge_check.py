"""Identity and numerical control tests for the offline merge verifier."""

from hashlib import sha256
from pathlib import Path
import json
import os
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from VietLawAssist_Cloud_V2.training.v3 import merge_check


def digest(data):
    return sha256(data).hexdigest()


def fake_run(root):
    config = b'{"model":"synthetic"}'
    states = {"C3": b"c3 state", "C4": b"c4 state"}
    report = {"mode": merge_check.RUN_MODE, "arms": {}}
    for arm, state in states.items():
        export = root / arm / "export"
        export.mkdir(parents=True)
        (export / "adapter_config.json").write_bytes(config)
        (export / "adapter_model.safetensors").write_bytes(state)
        report["arms"][arm] = {
            "exported_adapter_sha256": digest(state),
            "exported_adapter_bytes": len(state),
        }
    payload = json.dumps(report).encode()
    (root / "paired-cpu-report.json").write_bytes(payload)
    return digest(payload), digest(config)


class MergeIdentityTests(unittest.TestCase):
    def test_changed_or_resigned_report_fails_before_model_loading(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            fake_run(root)
            with self.assertRaisesRegex(merge_check.MergeCheckError, "run report digest"):
                merge_check.read_frozen_run(root)

    def test_tampered_config_or_swapped_arm_is_rejected(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            report_sha, config_sha = fake_run(root)
            with patch.multiple(merge_check, RUN_REPORT_SHA256=report_sha, ADAPTER_CONFIG_SHA256=config_sha):
                frozen = merge_check.read_frozen_run(root)
                self.assertEqual(set(frozen.adapter_dirs), {"C3", "C4"})
                c3 = root / "C3" / "export"
                c4 = root / "C4" / "export"
                (c3 / "adapter_model.safetensors").write_bytes((c4 / "adapter_model.safetensors").read_bytes())
                with self.assertRaisesRegex(merge_check.MergeCheckError, "C3 adapter weights"):
                    merge_check.read_frozen_run(root)
                (c3 / "adapter_model.safetensors").write_bytes(b"c3 state")
                (c3 / "adapter_config.json").write_bytes(b"forged bytes")
                with self.assertRaisesRegex(merge_check.MergeCheckError, "C3 adapter configuration"):
                    merge_check.read_frozen_run(root)

    def test_hardlinked_weights_are_rejected(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            report_sha, config_sha = fake_run(root)
            os.link(root / "C3/export/adapter_model.safetensors", root / "unlisted")
            with patch.multiple(merge_check, RUN_REPORT_SHA256=report_sha, ADAPTER_CONFIG_SHA256=config_sha):
                with self.assertRaisesRegex(merge_check.MergeCheckError, "non-regular or linked"):
                    merge_check.read_frozen_run(root)

    @unittest.skipUnless(sys.platform.startswith("linux"), "run numerical controls in the pinned Linux CPU profile")
    def test_consistent_argmax_is_stricter_than_numerical_tolerance(self):
        try:
            import torch
        except ImportError:
            self.skipTest("PyTorch is available in the isolated CPU training interpreter")
        ref = torch.tensor([[[1.00000012, 1.0], [1.0, 2.0], [4.0, 3.0]]])
        changed = torch.tensor([[[1.0, 1.00000012], [1.0, 2.0], [-4.0, -3.0]]])
        attention = torch.tensor([[1, 1, 0]])
        labels = torch.tensor([[-100, 0, -100]])
        same = merge_check.compare_logits(torch, ref, ref, attention, labels)
        self.assertEqual(same["active_argmax_agreements"], 2)
        self.assertEqual(same["supervised_next_agreements"], 1)
        self.assertTrue(same["pass"])
        mismatch = merge_check.compare_logits(torch, ref, changed, attention, labels)
        self.assertTrue(mismatch["within_tolerance"])
        self.assertEqual(mismatch["active_argmax_agreements"], 1)
        self.assertEqual(mismatch["supervised_next_agreements"], 0)
        self.assertFalse(mismatch["pass"])
        changed[0, 0, 0] = float("nan")
        with self.assertRaisesRegex(merge_check.MergeCheckError, "non-finite"):
            merge_check.compare_logits(torch, ref, changed, attention, labels)


    def test_attention_implementation_must_match_in_all_three_models(self):
        from types import SimpleNamespace

        def model(backend):
            return SimpleNamespace(config=SimpleNamespace(_attn_implementation=backend))

        backends = merge_check.require_matching_attention(
            direct=model("eager"), merged=model("eager"), reloaded=model("eager"),
        )
        self.assertEqual(backends, {"direct": "eager", "merged": "eager", "reloaded": "eager"})
        with self.assertRaisesRegex(merge_check.MergeCheckError, "attention implementation"):
            merge_check.require_matching_attention(
                direct=model("eager"), merged=model("eager"), reloaded=model("sdpa"),
            )
