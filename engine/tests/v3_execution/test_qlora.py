"""Contract, schedule and shared training-loop checks. No service or external input."""
from dataclasses import replace
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from importlib.util import find_spec

from VietLawAssist_Cloud_V2.training.v3 import qlora as q
from VietLawAssist_Cloud_V2.training.v3 import paired_cpu as tiny


class Preparation(unittest.TestCase):
    def test_approved_recipe_bounds(self):
        self.assertEqual(q.Recipe("V1", 23, "T4").dtype, "float16")
        self.assertEqual(q.Recipe("V2", 3407, "L4").dtype, "bfloat16")
        self.assertEqual(q.Recipe("V2", 3409, "L4", rank=8).alpha, 16)
        for values in [("V1", 3407, "T4"), ("V1", 23, "A100"), ("V2", 23, "L4"),
                       ("V2", 3407, "L4", 4), ("DEV", 23, "T4"), ("V2", 3407., "T4")]:
            with self.assertRaises(ValueError):
                q.Recipe(*values)

    def test_no_partial_base_or_old_adapter(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaisesRegex(ValueError, "inventory"):
                q.verify_base(root)
            for name in q.BASE_FILES:
                (root / name).write_bytes(b"fake")
            with self.assertRaisesRegex(ValueError, "base bytes"):
                q.verify_base(root)
            (root / "adapter_config.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "inventory"):
                q.verify_base(root)
            self.assertEqual(sum(size for size, digest in q.BASE_FILES.values()), 15231300546)

    def test_gate_refresh_before_loading_any_gpu_dependency(self):
        calls = []
        with TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(PermissionError, "authority"):
                q.load_fresh(Path(tmp), q.Recipe("V1", 23, "T4"), 4, lambda: calls.append(1))
            self.assertEqual(calls, [1])

    def test_exact_windows_short_tail_and_cadence(self):
        recipe = q.Recipe("V1", 23, "T4")
        plan = q.schedule(17, recipe)
        self.assertEqual([len(row.indices) for row in plan], [8, 8, 1, 8, 8, 1])
        self.assertEqual([row.step for row in plan if row.validate], [2, 3, 5, 6])
        for epoch in (1, 2):
            self.assertEqual(sorted(i for step in plan if step.epoch == epoch for i in step.indices),
                             list(range(17)))
        self.assertEqual(plan, q.schedule(17, recipe))
        self.assertEqual(len(q.schedule(160, recipe)), 40)
        self.assertEqual([s.step for s in q.schedule(160, recipe) if s.validate], [10, 20, 30, 40])
        self.assertEqual(len(q.schedule(448, q.Recipe("V2", 3407, "T4"))), 112)

    def test_best_and_patience_use_different_thresholds(self):
        self.assertEqual(q.selection([4, 3.9998, 3.9996]), (2, True))
        self.assertEqual(q.selection([4, 3.998, 3.998]), (1, False))
        self.assertEqual(q.selection([4, 4.1, 3.5]), (2, False))
        with self.assertRaises(ValueError):
            q.selection([3.9, float("nan")])

    def test_frozen_pair_cannot_hide_rejected_data_or_mask_drift(self):
        from VietLawAssist_Cloud_V2.training.v3.inputs import paired_inputs, RejectedRow
        rows, spans = tiny.rehearsal_rows()
        tokenizer = tiny.FakeChatTokenizer()
        paired = paired_inputs(rows, spans.__getitem__, tokenizer, system=tiny.SYSTEM, seed=23)
        a, b = (q.partition(paired, arm, tokenizer.eos_token_id) for arm in ("C3", "C4"))
        self.assertEqual(a.validation, b.validation)
        self.assertEqual(a.order_pin, b.order_pin)
        self.assertNotEqual(a.inputs_pin, b.inputs_pin)
        self.assertEqual(a.train[0].target_ids, b.train[0].target_ids)
        first = paired.rows[0]
        altered = replace(first.c4, labels=(1,) + first.c4.labels[1:])
        for bad in [replace(paired, rejected=(RejectedRow("bad", first.task, "train", "budget"),)),
                    replace(paired, rows=paired.rows[1:]),
                    replace(paired, rows=(replace(first, c4=altered), *paired.rows[1:]))]:
            with self.assertRaises(ValueError):
                q.partition(bad, "C3", tokenizer.eos_token_id)

    def test_no_partial_optimizer_update_on_expired_rights(self):
        with self.assertRaises(PermissionError):
            q.require_live(lambda: 1)
        with self.assertRaises(PermissionError):
            q.require_live(lambda: False)


    def test_reordered_schedule_and_changed_seed_rejected_before_model(self):
        from VietLawAssist_Cloud_V2.training.v3.inputs import paired_inputs
        rows, spans = tiny.rehearsal_rows()
        tok = tiny.FakeChatTokenizer()
        pairs = paired_inputs(rows, spans.__getitem__, tok, system=tiny.SYSTEM, seed=23)
        data = q.partition(pairs, "C4", tok.eos_token_id)
        identity = tiny.synthetic_identity("C4")
        identity["seed"] = 23
        plan = q.schedule(8, q.Recipe("V1", 23, "T4"))
        with TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "schedule"):
                q.fit(None, data.train, data.validation, plan[::-1], identity, Path(tmp), lambda: True)
            with self.assertRaisesRegex(ValueError, "schedule"):
                q.fit(None, data.train, data.validation, plan, {**identity, "seed": 3407},
                      Path(tmp), lambda: True)

@unittest.skipUnless(sys.platform.startswith("linux") and find_spec("torch") and find_spec("peft"),
                     "uses isolated train-cpu interpreter")
class SharedLoop(unittest.TestCase):
    def test_full_loop_checkpoint_and_resume(self):
        torch = tiny._cpu_runtime()
        data = tiny.prepare_fixture()
        for arm in ("C3", "C4"):
            train = data.examples(arm, "train")
            valid = data.examples(arm, "validation")
            recipe = q.Recipe("V1", 23, "T4")
            plan = q.schedule(len(train), recipe)
            def initialize():
                model, active, opt, _ = tiny._model_components(data, torch, len(plan))
                return q.Engine(model, active, opt, q.lr_schedule(opt, len(plan)), None, "cpu", None)
            state = initialize()
            identity = tiny._identity(arm, data, [list(step.indices) for step in plan])
            with TemporaryDirectory() as folder:
                root = Path(folder)
                result = q.fit(state, train, valid, plan, identity, root, lambda: True)
                self.assertEqual(result["last"]["step"], 2)
                self.assertEqual(len(result["validation"]), 2)
                self.assertTrue(all(item["target_tokens"] > 0 and item["seconds"] > 0
                                    and item["vram_peak_bytes"] is None for item in result["training"]))
                pin = result["validation"][0]["manifest_sha256"]
                fresh = initialize()
                second = root / "second"
                second.mkdir()
                resumed = q.fit(fresh, train, valid, plan, identity, second, lambda: True,
                                resume=(root / "step-000001", pin))
                self.assertEqual(resumed["training"][-1]["mean_nll"], result["training"][-1]["mean_nll"])
                for name, param in state.active.items():
                    self.assertTrue(torch.equal(param, fresh.active[name]))
                self.assertEqual(resumed["best"], result["best"])
                changed = initialize()
                with self.assertRaises(ValueError):
                    q.fit(changed, train[::-1], valid, plan, identity, second, lambda: True,
                          resume=(root / "step-000001", pin))
                with self.assertRaises(PermissionError):
                    q.fit(initialize(), train, valid, plan, identity, second, lambda: False)
                print(arm, json.dumps(result, sort_keys=True))

    def test_sliced_loss_matches_masked_full_logits_and_revocation_stops_step(self):
        torch = tiny._cpu_runtime()
        data = tiny.prepare_fixture()
        model, active, opt, scheduler = tiny._model_components(data, torch, 2)
        state = q.Engine(model, active, opt, scheduler, None, "cpu", None)
        rows = data.examples("C4", "train")
        model.eval()
        with torch.no_grad():
            for row in rows:
                expected, count = tiny._response_loss(torch, model, tiny._batch(torch, data, [row]))
                self.assertEqual(count, row.supervised_tokens)
                torch.testing.assert_close(q._loss(state, row), expected, atol=2e-4, rtol=1e-6)
        baseline = tiny._params_digest(active.items())
        auth = iter([True] * len(rows) + [False])
        with self.assertRaises(PermissionError):
            q._update(state, rows, lambda: next(auth))
        self.assertEqual(tiny._params_digest(active.items()), baseline)
        self.assertFalse(opt.state)
