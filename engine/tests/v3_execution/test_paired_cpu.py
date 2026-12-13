"""Tests for the random tiny-Qwen2 CPU rehearsal."""

from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest

from VietLawAssist_Cloud_V2.training.v3 import paired_cpu


class TinyPairedCpuTests(unittest.TestCase):
    def test_true_mask_and_short_accumulation_tail(self):
        corpus = paired_cpu.prepare_fixture()
        for arm in ("C3", "C4"):
            train = corpus.examples(arm, "train")
            valid = corpus.examples(arm, "validation")
            self.assertEqual((len(train), len(valid)), (8, 8))
            self.assertEqual(paired_cpu.update_windows(list(range(len(train)))), ((0, 1, 2), (3, 4, 5), (6, 7)))
            first = train[0]
            self.assertGreater(first.prompt_tokens, 0)
            self.assertGreater(first.supervised_tokens, 1)
            self.assertTrue(all(label == -100 for label in first.labels[:first.prompt_tokens]))
            self.assertEqual(first.target_ids[-1], corpus.eos_id)
        for clean, noisy in zip(corpus.examples("C3", "train"), corpus.examples("C4", "train"), strict=True):
            self.assertEqual(clean.target_ids, noisy.target_ids)
            self.assertLess(clean.prompt_tokens, noisy.prompt_tokens)

    @unittest.skipUnless(
        sys.platform.startswith("linux") and all(find_spec(package) is not None for package in ("torch", "transformers", "peft")),
        "run the training test in the pinned WSL CPU training environment",
    )
    def test_end_to_end_resume_and_peft_reload(self):
        with TemporaryDirectory() as temp:
            report = paired_cpu.rehearse(Path(temp) / "new")
            self.assertEqual(report["mode"], "SIMULATED_DEVELOPMENT_CPU_QWEN2_LORA")
            self.assertEqual(report["pretrained_weights"], False)
            self.assertEqual(report["nf4"], False)
            self.assertEqual(report["arms"]["C3"]["initial_model_sha256"], report["arms"]["C4"]["initial_model_sha256"])
            for result in report["arms"].values():
                self.assertEqual(result["microbatches_per_update"], [3, 3, 2, 3, 3, 2])
                self.assertEqual(result["updates"], 6)
                self.assertGreater(result["adapted_vs_base_logits_max_abs"], 0)
                self.assertLessEqual(result["reloaded_vs_trained_logits_max_abs"], 1e-7)
                self.assertLessEqual(result["resume_next_loss_relative_error"], 0.001)
                self.assertLessEqual(result["resume_adapter_max_abs_error"], 1e-7)
                self.assertTrue(result["resume_optimizer_exact"])
                self.assertTrue(result["resume_rng_exact"])
                self.assertTrue(result["frozen_base_unchanged"])
                self.assertTrue(all(update["gradient"]["nonzero_parameters"] > 0 for update in result["training"]))
                self.assertTrue(all(update["gradient"]["finite"] for update in result["training"]))
                self.assertEqual(len(result["validation"]), 3)
                self.assertTrue(all(val["target_tokens"] > 0 for val in result["validation"]))
            self.assertEqual(report, json.loads((Path(temp) / "new" / "paired-cpu-report.json").read_bytes()))


    @unittest.skipUnless(
        sys.platform.startswith("linux") and all(find_spec(package) is not None for package in ("torch", "transformers", "peft")),
        "run the training test in the pinned WSL CPU training environment",
    )
    def test_short_tail_accumulation_matches_one_padded_batch(self):
        torch = paired_cpu._cpu_runtime()
        corpus = paired_cpu.prepare_fixture()
        rows = corpus.examples("C4", "train")
        window = (6, 7)
        accumulated = paired_cpu._model_components(corpus, torch, 6)
        reference = paired_cpu._model_components(corpus, torch, 6)
        for model in (accumulated[0], reference[0]):
            for module in model.modules():
                if isinstance(module, torch.nn.Dropout):
                    module.p = 0.0

        report = paired_cpu._update(torch, *accumulated, corpus, rows, window, 3)
        model, reference_params, optimizer, _ = reference
        loss, token_count = paired_cpu._response_loss(
            torch, model, paired_cpu._batch(torch, corpus, [rows[idx] for idx in window]),
        )
        (loss / token_count).backward()
        torch.nn.utils.clip_grad_norm_(list(reference_params.values()), 1.0)
        optimizer.step()
        self.assertEqual(report["target_tokens"], token_count)
        self.assertEqual(report["microbatches"], len(window))
        self.assertAlmostEqual(report["nll"], float(loss) / token_count, places=6)
        for name, param in accumulated[1].items():
            torch.testing.assert_close(param, reference_params[name], rtol=2e-5, atol=2e-7)


    def test_tokenizer_receipt_is_pinned_before_importing_transformers(self):
        import hashlib
        from types import ModuleType
        from unittest.mock import patch

        from VietLawAssist_Cloud_V2.training.v3.tokenizer_probe import ASSETS, MODEL, REVISION

        class ImportTrap(ModuleType):
            def __getattr__(self, name):
                raise AssertionError("the tokenizer stack was imported before validating its public receipt")

        with TemporaryDirectory() as temp:
            root = Path(temp)
            assets = root / "assets"
            assets.mkdir()
            hashes = {}
            for name in ASSETS:
                content = f"changed {name}".encode()
                (assets / name).write_bytes(content)
                hashes[name] = hashlib.sha256(content).hexdigest()
            forged = root / "receipt.json"
            forged.write_text(json.dumps({"model": MODEL, "model_revision": REVISION, "asset_hashes": hashes}))
            with patch.dict(sys.modules, {"transformers": ImportTrap("transformers")}):
                with self.assertRaisesRegex(ValueError, "tokenizer receipt digest"):
                    paired_cpu.prepare_fixture(assets, forged)

    def test_validation_fixture_is_distinct_and_uses_same_prompt_variant(self):
        corpus = paired_cpu.prepare_fixture()
        rows, spans = paired_cpu.rehearsal_rows()
        subsets = {split: [row for row in rows if row["split"] == split] for split in ("train", "validation")}
        for field in ("question", "answer"):
            self.assertTrue(
                {row[field] for row in subsets["train"]}.isdisjoint({row[field] for row in subsets["validation"]})
            )
        contexts = {
            split: {
                spans[item["source_id"], item["span"]] for row in subset for item in row["context"]
            }
            for split, subset in subsets.items()
        }
        self.assertTrue(contexts["train"].isdisjoint(contexts["validation"]))
        self.assertEqual(corpus.examples("C3", "validation"), corpus.examples("C4", "validation"))
        self.assertNotEqual(corpus.examples("C3", "train"), corpus.examples("C4", "train"))
