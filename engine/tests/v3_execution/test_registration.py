"""Pair registration is a consistency check only. All identities in this file are synthetic."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from VietLawAssist_Cloud_V2.training.v3 import qlora as q
from VietLawAssist_Cloud_V2.training.v3 import registration as r
from VietLawAssist_Cloud_V2.training.v3.dry_run import FakeChatTokenizer, SYSTEM, synthetic_identity
from VietLawAssist_Cloud_V2.training.v3.paired_cpu import rehearsal_rows
from VietLawAssist_Cloud_V2.training.v3.inputs import paired_inputs


def examples(recipe):
    rows, spans = rehearsal_rows()
    tok = FakeChatTokenizer()
    pairs = paired_inputs(rows, spans.__getitem__, tok, system=SYSTEM, seed=recipe.seed)
    repeats = (20, 4) if recipe.version == "V1" else (56, 8)
    expanded = tuple(replace(row, row_id=f"{row.row_id}-{n}", family=f"{row.family}-{n}")
                     for row in pairs.rows for n in range(repeats[row.split == "validation"]))
    return replace(pairs, rows=expanded), tok.eos_token_id


def identities(recipe, config_pin):
    base = {**synthetic_identity("C3"), "model_revision": q.REVISION, "seed": recipe.seed,
            "config_sha256": config_pin}
    return {arm: {**base, "arm": arm, "run_id": "synthetic-" + arm} for arm in ("C3", "C4")}


class Registration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recipe = q.Recipe("V1", 23, "T4")
        cls.pairs, cls.eos = examples(cls.recipe)
        cls.lock = r.pair_config(cls.pairs, cls.recipe, cls.eos)
        cls.ids = identities(cls.recipe, q.digest(cls.lock))
        cls.pin = r.registration_pin(cls.ids)

    def test_identical_observations_and_validation_with_distinct_train_contexts(self):
        for version, seed, expected in (("V1", 23, (160, 32, 40)), ("V2", 3407, (448, 64, 112))):
            recipe = q.Recipe(version, seed, "L4")
            data, eos = examples(recipe)
            lock = r.pair_config(data, recipe, eos)
            self.assertEqual((lock["train"], lock["validation"], lock["updates"]), expected)
            self.assertEqual(lock["boundaries"], [expected[2] * i // 4 for i in range(1, 5)])
            self.assertNotEqual(lock["inputs"]["C3"], lock["inputs"]["C4"])
            self.assertEqual(lock["recipe"]["gpu"], "L4")
            self.assertEqual(lock["distractor_counts"]["0"], 0)
            self.assertNotIn(data.rows[0].row_id, str(lock))

    def test_unbalanced_dropped_duplicate_and_overlapping_family_rejected(self):
        first, *rest = self.pairs.rows
        for rows in [rest, [*rest, rest[0]], [replace(first, task=rest[-1].task), *rest],
                     [replace(first, family=rest[-1].family), *rest]]:
            with self.assertRaises(ValueError):
                r.pair_config(replace(self.pairs, rows=tuple(rows)), self.recipe, self.eos)

    def test_missing_context_contrast_is_visible(self):
        same = tuple(replace(row, c4=row.c3, c4_selected=row.c3_selected) for row in self.pairs.rows)
        with self.assertRaisesRegex(ValueError, "contrast"):
            r.pair_config(replace(self.pairs, rows=same), self.recipe, self.eos)

    def test_pair_checks_all_common_fields_even_with_new_registration_hash(self):
        for field, replacement in (("run_id", self.ids["C3"]["run_id"]), ("seed", 3407),
                                   ("arm", "C3"), ("model_revision", "b" * 40),
                                   ("tokenizer_sha256", "c" * 64), ("decoding", {"temp": 1}),
                                   ("config_sha256", "d" * 64)):
            altered = {**self.ids, "C4": {**self.ids["C4"], field: replacement}}
            with self.subTest(field=field), self.assertRaises(ValueError):
                r.registration_pin(altered)

    def launch(self, root, **overrides):
        kwargs = dict(pairs=self.pairs, recipe=self.recipe, eos_id=self.eos, arm="C4",
                      identities=self.ids, expected_pin=self.pin, authorize=lambda pin, arm: True,
                      root=root, base=root / "unavailable")
        return r.run_arm(**{**kwargs, **overrides})

    def test_mismatched_seal_context_recipe_or_revocation_never_loads(self):
        altered = replace(self.pairs, rows=self.pairs.rows[::-1])
        changed = identities(self.recipe, q.digest(self.lock))
        changed["C4"]["rights_receipt"] = changed["C3"]["rights_receipt"] = "a" * 64
        with TemporaryDirectory() as tmp, patch.object(q, "load_fresh") as load:
            for change in [dict(expected_pin="c" * 64), dict(identities=changed), dict(pairs=altered),
                           dict(recipe=replace(self.recipe, gpu="L4")), dict(recipe=replace(self.recipe, rank=8)),
                           dict(authorize=lambda pin, arm: False)]:
                with self.subTest(change=list(change)), self.assertRaises((PermissionError, ValueError)):
                    self.launch(Path(tmp), **change)
            load.assert_not_called()

    def test_before_load_and_after_load_lease_checks_are_bound_to_pair_and_arm(self):
        calls = []
        def approve_once(pin, arm):
            calls.append((pin, arm))
            return len(calls) == 1
        with TemporaryDirectory() as tmp, patch.object(q, "load_fresh") as load, patch.object(q, "fit") as fit:
            with self.assertRaises(PermissionError):
                self.launch(Path(tmp), authorize=approve_once)
            self.assertEqual(calls, [(self.pin, "C4")] * 2)
            self.assertEqual(load.call_args.args[2], 40)
            fit.assert_not_called()

    def test_candidates_limited_to_two_with_earlier_tie_break(self):
        def row(step, loss):
            return dict(step=step, mean_nll=loss, manifest_sha256=q.digest(step))
        vals = [row(10, 1.1), row(20, .8), row(30, .8), row(40, .9)]
        self.assertEqual(r.shortlist(vals), vals[1:3])
        for bad in ([], vals[::-1], [*vals, vals[-1]], [row(1, float("nan"))],
                    [dict(vals[0], manifest_sha256="missing")]):
            with self.assertRaises(ValueError):
                r.shortlist(bad)
